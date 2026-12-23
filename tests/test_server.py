import json
import threading
import time
import urllib.error
import urllib.request

from halojump.agent import RunResult
from halojump.server import Engine, start_http, write_token


class FakeKill:
    def __init__(self):
        self.stopped = threading.Event()

    def poll(self):
        return self.stopped.is_set()


class FakeAgent:
    def __init__(self):
        self.out = print
        self.confirm = lambda q: True
        self.answers = []

    def run(self, task):
        self.out(f"  ✓ doing {task}")
        self.answers.append(self.confirm('Halo Jump wants to click "Send".'))
        return RunResult(True, "Done.")


def _call(port, path, token, body=None):
    req = urllib.request.Request(
        f"http://127.0.0.1:{port}{path}",
        method="POST" if body is not None else "GET",
        data=json.dumps(body).encode() if body is not None else None,
        headers={"X-Halo-Token": token, "Content-Type": "application/json"},
    )
    return urllib.request.urlopen(req, timeout=5)


def test_engine_runs_streams_and_asks(tmp_path):
    token = write_token(tmp_path / "t")
    assert (tmp_path / "t").stat().st_mode & 0o077 == 0
    agent, ks = FakeAgent(), FakeKill()
    engine = Engine(agent, ks)
    stop = threading.Event()
    threading.Thread(target=engine.work, args=(stop,), daemon=True).start()
    httpd = start_http(engine, 0, token, {"model": "m"})
    port = httpd.server_address[1]
    try:
        assert json.load(_call(port, "/health", token))["model"] == "m"
        events = []
        with _call(port, "/run", token, {"task": "say hi"}) as r:
            for line in r:
                ev = json.loads(line)
                events.append(ev)
                if ev["type"] == "confirm":
                    _call(port, "/confirm", token, {"id": ev["id"], "allow": False}).read()
        kinds = [e["type"] for e in events]
        assert kinds == ["log", "confirm", "done"] and events[-1]["ok"]
        assert agent.answers == [False]
    finally:
        stop.set()
        httpd.shutdown()


def test_engine_refuses_without_token(tmp_path):
    token = write_token(tmp_path / "t")
    engine = Engine(FakeAgent(), FakeKill())
    httpd = start_http(engine, 0, token, {})
    port = httpd.server_address[1]
    try:
        try:
            _call(port, "/run", "wrong", {"task": "x"})
            assert False, "should refuse"
        except urllib.error.HTTPError as e:
            assert e.code == 403
        assert engine.jobs.empty()
    finally:
        httpd.shutdown()


def test_new_message_replaces_the_running_task(tmp_path):
    class Slow(FakeAgent):
        def run(self, task):
            t = time.monotonic()
            while task == "first" and time.monotonic() - t < 5:
                if ks.poll():
                    return RunResult(False, "Stopped by you.")
                time.sleep(0.01)
            return RunResult(True, f"did {task}")

    token = write_token(tmp_path / "t")
    ks = FakeKill()
    engine = Engine(Slow(), ks)
    stop = threading.Event()
    threading.Thread(target=engine.work, args=(stop,), daemon=True).start()
    httpd = start_http(engine, 0, token, {})
    port = httpd.server_address[1]
    out = {}

    def go(name):
        with _call(port, "/run", token, {"task": name}) as r:
            out[name] = [json.loads(x) for x in r][-1]

    try:
        a = threading.Thread(target=go, args=("first",))
        a.start()
        time.sleep(0.2)
        go("second")
        a.join(3)
        assert out["first"]["message"] == "Stopped by you." and out["second"]["message"] == "did second"
    finally:
        stop.set()
        httpd.shutdown()


def test_nothing_is_sent_until_the_sentence_is_finished(tmp_path):
    """ "message riley I'm building an open source" ... "project": the first half must never go out."""
    sent, drafts = [], []

    class Talks(FakeAgent):
        recent = []
        hold = cancelled = None

        def run(self, task):
            self.recent.append(task)
            if self.hold(1):
                drafts.append(task)
                if self.hold(2):
                    sent.append(task)
                    return RunResult(True, "Sent.")
            return RunResult(False, "Stopped by you.")

    token = write_token(tmp_path / "t")
    agent = Talks()
    engine = Engine(agent, FakeKill())
    stop = threading.Event()
    threading.Thread(target=engine.work, args=(stop,), daemon=True).start()
    httpd = start_http(engine, 0, token, {})
    port = httpd.server_address[1]
    out = {}

    def go(text, seq):
        with _call(port, "/run", token, {"task": text, "live": {"seq": seq, "phase": 0}}) as r:
            out[seq] = [json.loads(x) for x in r][-1]

    try:
        first = threading.Thread(target=go, args=("message riley open source", 5))
        first.start()
        time.sleep(0.15)
        assert not drafts  # still talking
        _call(port, "/phase", token, {"seq": 5, "phase": 1}).read()
        time.sleep(0.15)
        assert drafts == ["message riley open source"] and not sent  # paused: a draft, nothing sent
        second = threading.Thread(target=go, args=("message riley open source project", 6))
        second.start()
        first.join(2)
        assert out[5]["type"] == "replaced"
        _call(port, "/phase", token, {"seq": 5, "phase": 2}).read()  # late news about the old words
        time.sleep(0.15)
        assert not sent
        _call(port, "/phase", token, {"seq": 6, "phase": 2}).read()
        second.join(2)
        assert sent == ["message riley open source project"] and out[6]["ok"]
        assert agent.recent == ["message riley open source project"]
    finally:
        stop.set()
        httpd.shutdown()
