"""Local engine for the menu-bar app.

Listens on 127.0.0.1 only. Every request must carry the secret from ~/.halojump/server.token
(readable only by you) in an X-Halo-Token header. Browsers can't add that header to a
cross-site request without a CORS preflight, which this server never approves, so a web
page can't drive your computer through it.

Endpoints:
  GET  /health                     -> {"ok": true, "model": ..., "busy": bool}
  POST /run      {"task": "..."}   -> stops any running task, then newline-delimited JSON events until the task ends:
                                      {"type":"log","text"}  {"type":"confirm","id","text"}
                                      {"type":"doing","text"}  {"type":"point","x","y","press"}
                                      {"type":"done","ok","message","seconds","calls","steps"}
                                      {"type":"error","text"}
                 with "live": {"seq": n, "phase": p} for speech that is still going on
                 with "unsure": true for words an always-on microphone picked up
  POST /route    {"text", "running", "queued", "sure"} -> {"do": next | replace | stop | ignore}
  POST /phase    {"seq": n, "phase": p} -> how finished the sentence is: 0 talking, 1 pausing, 2 done
  POST /confirm  {"id": n, "allow": bool}
  GET  /models                     -> {"models": [...], "current": id}  (what your provider offers)
  POST /model    {"model": id}     -> switch models now and remember it
  POST /mode     {"mode": m}       -> manual (ask every step), ask (risky steps), auto (money and deletions)
  POST /key      {"key": "..."}    -> save the API key (never returned or logged)
  GET  /permissions                -> {"accessibility", "screen", "app"}
  POST /permissions {"ask": name}  -> show macOS's own permission prompt
  POST /stop                       -> stops the running task (same as holding Esc)

Tasks run on the main thread (macOS delivers app-list updates there); the HTTP server runs
on its own thread and hands tasks over.
"""

from __future__ import annotations

import json
import os
import queue
import secrets
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

TOKEN_PATH = Path.home() / ".halojump" / "server.token"


def write_token(path: Path = TOKEN_PATH) -> str:
    token = secrets.token_urlsafe(32)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(token)
    os.chmod(path, 0o600)
    return token


def whole(value) -> int:
    try:
        return max(0, int(value))
    except (TypeError, ValueError):
        return 0


class Engine:
    def __init__(self, agent, killswitch=None, setup=None):
        self.setup = setup  # .models() .set_model(id) .set_key(key) .info(): see cli.Setup
        self.agent, self.ks = agent, killswitch
        self.jobs: queue.Queue = queue.Queue()
        self.busy = threading.Event()
        self.slot = threading.Lock()  # one task at a time
        self.pending: dict[int, dict] = {}
        self._ids = 0
        self.words = threading.Condition()
        self.seq, self.phase = 0, 2
        self._emit = None

    # ---- runs on the main thread
    def work(self, stop: threading.Event | None = None) -> None:
        while stop is None or not stop.is_set():
            try:
                task, emit, finished, live, unsure = self.jobs.get(timeout=0.2)
            except queue.Empty:
                continue
            try:
                self.agent.unsure = unsure
                self._run(task, emit, live)
            finally:
                finished.set()

    def _run(self, task: str, emit, live: int | None = None) -> None:
        from .planner import PlannerError

        self._emit = emit
        if self.ks is not None:
            self.ks.stopped.clear()
        self.agent.out = lambda s: emit({"type": "log", "text": str(s).strip()})
        self.agent.confirm = self.confirm
        self.agent.on_event = emit
        self.agent.hold = (lambda need: self.hold(need, live)) if live is not None else None
        self.agent.cancelled = (lambda: self.seq != live) if live is not None else None
        t = time.perf_counter()
        try:
            res = self.agent.run(task)
            if live is not None and not self.hold(1, live):  # half a sentence can't be "done" or "failed"
                if self.agent.recent:
                    self.agent.recent.pop()  # an unfinished version of a request isn't an earlier request
                return emit({"type": "replaced"})
            if getattr(res, "ignored", False):
                return emit({"type": "ignored"})
            emit(
                {
                    "type": "done",
                    "ok": bool(res.ok),
                    "message": res.message,
                    "seconds": round(time.perf_counter() - t, 2),
                    "calls": res.planner_calls,
                    "steps": len(res.records),
                }
            )
        except PlannerError as exc:
            emit({"type": "error", "text": str(exc)})
        except Exception as exc:  # report it to the app instead of killing the engine
            emit({"type": "error", "text": f"{type(exc).__name__}: {exc}"[:300]})
        finally:
            self._emit = None
            self.agent.on_event = self.agent.hold = self.agent.cancelled = None
            for slot in list(self.pending.values()):
                slot["event"].set()

    def confirm(self, question: str) -> bool:
        """Ask the app. No answer within 2 minutes, or a stop, means no."""
        emit = self._emit
        if emit is None:
            return False
        self._ids += 1
        cid = self._ids
        slot = {"event": threading.Event(), "allow": False}
        self.pending[cid] = slot
        emit({"type": "confirm", "id": cid, "text": question})
        deadline = time.monotonic() + 120
        try:
            while time.monotonic() < deadline and not slot["event"].wait(0.1):
                if self.ks is not None and self.ks.poll():
                    return False
            return bool(slot["allow"])
        finally:
            self.pending.pop(cid, None)

    # ---- called from HTTP threads
    def answer(self, cid: int, allow: bool) -> bool:
        slot = self.pending.get(cid)
        if slot is None:
            return False
        slot["allow"] = allow
        slot["event"].set()
        return True

    # ---- live speech: the same request arrives again and again as the sentence grows
    def heard(self, seq: int, phase: int) -> None:
        with self.words:
            if seq >= self.seq:  # late news about older words is ignored
                self.seq, self.phase = seq, phase
                self.words.notify_all()

    def hold(self, need: int, seq: int) -> bool:
        """Wait until the speaker is at least this far along. False if newer words replaced this request."""
        with self.words:
            while self.seq == seq and self.phase < need:
                if self.ks is not None and self.ks.poll():
                    return False
                self.words.wait(0.05)
            return self.seq == seq

    def stop(self) -> None:
        if self.ks is not None:
            self.ks.stopped.set()
        for slot in list(self.pending.values()):
            slot["allow"] = False
            slot["event"].set()


def make_handler(engine: Engine, token: str, info: dict):
    class Handler(BaseHTTPRequestHandler):
        server_version = "Halo Jump"

        def log_message(self, *args):  # quiet
            pass

        def _authorized(self) -> bool:
            if secrets.compare_digest(self.headers.get("X-Halo-Token", ""), token):
                return True
            self._json(403, {"error": "bad token"})
            return False

        def _json(self, code: int, obj: dict) -> None:
            data = json.dumps(obj).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def _body(self) -> dict:
            try:
                n = min(int(self.headers.get("Content-Length") or 0), 100_000)
                obj = json.loads(self.rfile.read(n) or b"{}")
                return obj if isinstance(obj, dict) else {}
            except (ValueError, OSError):
                return {}

        def do_GET(self):
            if not self._authorized():
                return
            if self.path == "/health":
                extra = engine.setup.info() if engine.setup else {}
                return self._json(200, {"ok": True, "busy": engine.busy.is_set(), **info, **extra})
            if self.path == "/permissions":
                from . import permissions

                return self._json(200, permissions.status())
            if self.path == "/models" and engine.setup:
                try:
                    return self._json(200, engine.setup.models())
                except Exception as exc:
                    return self._json(502, {"error": f"Couldn't load the model list. {exc}"[:200]})
            self._json(404, {"error": "not found"})

        def do_POST(self):
            if not self._authorized():
                return
            body = self._body()
            if self.path == "/stop":
                engine.stop()
                return self._json(200, {"ok": True})
            if self.path == "/permissions":
                from . import permissions

                permissions.request(str(body.get("ask", "")))
                return self._json(200, permissions.status())
            if self.path in ("/model", "/key", "/mode") and engine.setup:
                value = str(body.get(self.path[1:], "")).strip()
                if not value or len(value) > 400 or any(c.isspace() for c in value):
                    return self._json(400, {"error": "That doesn't look right."})
                try:
                    getattr(engine.setup, "set_" + self.path[1:])(value)
                except ValueError as exc:
                    return self._json(400, {"error": str(exc)})
                return self._json(200, {"ok": True, **engine.setup.info()})
            if self.path == "/confirm":
                try:
                    cid = int(body.get("id", 0))
                except (TypeError, ValueError):
                    cid = 0
                return self._json(200, {"ok": engine.answer(cid, bool(body.get("allow")))})
            if self.path == "/route":
                from . import route

                queued = [str(q) for q in body.get("queued") or [] if isinstance(q, str)]
                return self._json(
                    200,
                    {
                        "do": route.decide(
                            str(body.get("text", ""))[:500],
                            str(body.get("running", ""))[:500],
                            queued,
                            bool(body.get("sure")),
                            getattr(engine.agent, "planner", None),
                        )
                    },
                )
            if self.path == "/phase":
                seq, phase = whole(body.get("seq")), whole(body.get("phase"))
                engine.heard(seq, min(2, phase))
                return self._json(200, {"ok": True})
            if self.path != "/run":
                return self._json(404, {"error": "not found"})
            task = str(body.get("task", "")).strip()
            if not task:
                return self._json(400, {"error": "empty task"})
            live = body.get("live") if isinstance(body.get("live"), dict) else None
            seq = whole(live.get("seq")) if live else None
            if seq is not None:
                engine.heard(seq, min(2, whole(live.get("phase"))))  # also ends the version before it
            elif engine.busy.is_set():
                engine.heard(engine.seq + 1, 2)
            if not engine.slot.acquire(timeout=0.4 if seq is not None else 0):
                engine.stop()  # a new message replaces the running task; the agent keeps the context
                if not engine.slot.acquire(timeout=8):
                    return self._json(409, {"error": "busy"})
            if seq is not None and seq != engine.seq:  # newer words arrived while this one waited
                engine.slot.release()
                return self._json(200, {"type": "replaced"})
            engine.busy.set()
            try:
                self.send_response(200)
                self.send_header("Content-Type", "application/x-ndjson")
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                lock = threading.Lock()

                def emit(obj: dict) -> None:
                    with lock:
                        try:
                            self.wfile.write((json.dumps(obj) + "\n").encode())
                            self.wfile.flush()
                        except OSError:
                            pass  # the app went away; the task still finishes

                finished = threading.Event()
                engine.jobs.put((task, emit, finished, seq, bool(body.get("unsure"))))
                finished.wait()
            finally:
                engine.busy.clear()
                engine.slot.release()

    return Handler


def start_http(engine: Engine, port: int, token: str, info: dict) -> ThreadingHTTPServer:
    httpd = ThreadingHTTPServer(("127.0.0.1", port), make_handler(engine, token, info))
    httpd.daemon_threads = True
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd
