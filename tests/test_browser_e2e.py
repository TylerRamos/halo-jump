"""End-to-end in a real (headless) Chromium: instant commands, then a planned task
through a fake OpenAI-compatible planner server. Skipped if Playwright's browser is missing."""

import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

pytest.importorskip("playwright")

from halojump.agent import Agent  # noqa: E402
from halojump.planner import Planner  # noqa: E402

PAGE = """<!DOCTYPE html><html><head><title>Mailbox</title></head><body>
<nav aria-label="Folders"><a href="#">Inbox</a> <a href="#">Sent</a></nav>
<main><h1>Inbox</h1><button id="compose">Compose</button>
<form id="f" hidden aria-label="New message">
  <label>To <input id="to"></label>
  <label>Subject <input id="subj"></label>
  <textarea aria-label="Message body" id="body"></textarea>
  <button type="button" id="send">Send</button>
</form><p id="status"></p></main>
<script>
document.getElementById('compose').onclick = () => { document.getElementById('f').hidden = false; };
document.getElementById('send').onclick = () => {
  document.getElementById('status').textContent = 'SENT to ' + document.getElementById('to').value +
    ': ' + document.getElementById('body').value;
  document.getElementById('f').hidden = true;
};
</script></body></html>"""


@pytest.fixture()
def browser(tmp_path):
    from halojump.backends.browser import BrowserBackend

    page = tmp_path / "mail.html"
    page.write_text(PAGE)
    try:
        b = BrowserBackend(start_url=page.as_uri(), headless=True, profile=str(tmp_path / "profile"))
    except Exception as exc:  # no browser installed
        pytest.skip(f"browser unavailable: {exc}")
    yield b
    b.close()


def quiet(_):
    pass


def test_instant_commands_in_browser(browser):
    agent = Agent(browser, log=False, out=quiet, confirm=lambda q: True)
    assert agent.run("click Compose").ok
    assert agent.run('type "amy@example.com" into To').ok
    assert agent.run('type "Hi Amy" into the Message body').ok
    assert agent.run("click Send").ok
    assert browser.page.inner_text("#status") == "SENT to amy@example.com: Hi Amy"


class FakePlannerServer(BaseHTTPRequestHandler):
    """Speaks just enough of /chat/completions. Picks elements by label from the screen text."""

    calls = 0

    def log_message(self, *a):
        pass

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        screen = body["messages"][-1]["content"]
        FakePlannerServer.calls += 1

        def id_of(label):
            for line in screen.splitlines():
                if f'"{label}"' in line and line.lstrip("~+ ").startswith("#"):
                    return line.lstrip("~+ ").split()[0][1:]
            return None

        if "SENT to" in screen:
            reply = {"steps": [], "done": True, "say": "Email sent.", "proof": "SENT to bob@example.com"}
        elif id_of("Compose") and not id_of("To"):
            reply = {"steps": [{"op": "click", "id": id_of("Compose")}], "done": False}
        elif id_of("To"):
            reply = {
                "steps": [
                    {"op": "type", "id": id_of("To"), "text": "bob@example.com"},
                    {"op": "type", "id": id_of("Message body"), "text": "Running 10 min late"},
                    {"op": "click", "id": id_of("Send")},
                ],
                "done": False,
            }
        else:
            reply = {"steps": [], "done": True, "say": "Email sent.", "proof": "SENT to bob@example.com"}
        out = json.dumps({"choices": [{"message": {"content": json.dumps(reply)}}]}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(out)))
        self.end_headers()
        self.wfile.write(out)


def test_planned_task_in_browser(browser):
    server = HTTPServer(("127.0.0.1", 0), FakePlannerServer)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    planner = Planner(f"http://127.0.0.1:{server.server_port}/v1", "fake-model")
    asked = []
    agent = Agent(browser, planner=planner, log=False, out=quiet, confirm=lambda q: asked.append(q) or True)
    res = agent.run("email bob that I'm running late")
    server.shutdown()
    assert res.ok, res.message
    assert browser.page.inner_text("#status") == "SENT to bob@example.com: Running 10 min late"
    assert asked and "Send" in asked[0]
    assert res.planner_calls == 3


def test_unreachable_planner_gives_clear_error():
    from halojump.planner import Planner, PlannerError

    p = Planner("http://127.0.0.1:9/v1", "x")
    p.start("task")
    with pytest.raises(PlannerError, match="Can't reach the model"):
        p.next("screen")


def test_model_race_scores_against_fake_server():
    """Fake model that always answers right: the race should report 3/3 per run."""
    from halojump import modelbench

    class Right(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            screen = body["messages"][-1]["content"]
            pick = None
            for want, op in (
                ('"Search with DuckDuckGo"', "type"),
                ('"Play Marvins Room by Drake"', "click"),
                ('field "To"', "type"),
            ):
                for line in screen.splitlines():
                    if want in line:
                        pick = {"op": op, "id": line.split()[0][1:], "text": "x"}
                        break
                if pick:
                    break
            out = json.dumps({"choices": [{"message": {"content": json.dumps({"steps": [pick], "done": False})}}]})
            self.send_response(200)
            self.send_header("Content-Length", str(len(out)))
            self.end_headers()
            self.wfile.write(out.encode())

    server = HTTPServer(("127.0.0.1", 0), Right)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    rows = modelbench.run(f"http://127.0.0.1:{server.server_port}/v1", "k", ["fake"], runs=1, out=lambda s: None)
    server.shutdown()
    assert rows[0]["correct"] == 3 and rows[0]["valid"] == 3


CANVAS_PLAYER = """<!DOCTYPE html><html><head><title>Player</title></head><body style="margin:0">
<canvas id="c" width="600" height="300"></canvas><p id="s"></p>
<script>
const c = document.getElementById('c'), g = c.getContext('2d');
g.fillStyle = '#1db954'; g.fillRect(400, 200, 120, 50); g.fillStyle = '#fff'; g.font = '20px sans-serif';
g.fillText('Play', 440, 232);
c.addEventListener('click', e => {
  if (e.offsetX >= 400 && e.offsetX <= 520 && e.offsetY >= 200 && e.offsetY <= 250)
    document.getElementById('s').textContent = 'PLAYING Marvins Room';
});
</script></body></html>"""


def test_screenshot_fallback_clicks_canvas_button(browser, tmp_path):
    page = tmp_path / "player.html"
    page.write_text(CANVAS_PLAYER)
    browser.open(page.as_uri())
    seen = {"models": [], "images": 0}

    class Vision(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            seen["models"].append(body["model"])
            last = body["messages"][-1]["content"]
            text = last if isinstance(last, str) else " ".join(p.get("text", "") for p in last)
            has_image = isinstance(last, list) and any(p.get("type") == "image_url" for p in last)
            seen["images"] += has_image
            if "PLAYING" in text:
                reply = {"steps": [], "done": True, "say": "Playing.", "proof": "PLAYING Marvins Room"}
            elif has_image:
                reply = {"steps": [{"op": "click", "x": 460, "y": 225, "target": "Play button"}], "done": False}
            else:
                reply = {"steps": [], "done": True, "say": "I can't see a play button."}
            out = json.dumps({"choices": [{"message": {"content": json.dumps(reply)}}]}).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(out)))
            self.end_headers()
            self.wfile.write(out)

    server = HTTPServer(("127.0.0.1", 0), Vision)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    planner = Planner(f"http://127.0.0.1:{server.server_port}/v1", "text-model")
    agent = Agent(browser, planner=planner, log=False, out=quiet, confirm=lambda q: True, vision_model="vision-model")
    res = agent.run("play the song")
    server.shutdown()
    assert res.ok, res.message
    assert "PLAYING Marvins Room" in browser.page.inner_text("#s")
    assert seen["images"] >= 1 and seen["models"][0] == "vision-model"
    assert any(r.tier == "vision" for r in res.records)


def test_no_vision_model_means_no_screenshot(browser, tmp_path):
    page = tmp_path / "player.html"
    page.write_text(CANVAS_PLAYER)
    browser.open(page.as_uri())
    agent = Agent(browser, planner=None, log=False, out=quiet, vision_model=None)
    assert agent._screenshot_for(browser.snapshot()) is None


def test_blind_position_click_is_skipped_then_retried_with_screenshot(browser, tmp_path):
    page = tmp_path / "player.html"
    page.write_text(CANVAS_PLAYER)
    browser.open(page.as_uri())
    calls = []

    class Guesser(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            last = body["messages"][-1]["content"]
            has_image = isinstance(last, list)
            text = last if isinstance(last, str) else " ".join(p.get("text", "") for p in last)
            calls.append(has_image)
            if "PLAYING" in text:
                reply = {"steps": [], "done": True, "say": "PLAYING shown.", "proof": "PLAYING Marvins Room"}
            else:  # always answers with a position, screenshot or not
                reply = {"steps": [{"op": "click", "x": 460, "y": 225, "target": "Play button"}], "done": False}
            out = json.dumps({"choices": [{"message": {"content": json.dumps(reply)}}]}).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(out)))
            self.end_headers()
            self.wfile.write(out)

    server = HTTPServer(("127.0.0.1", 0), Guesser)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    planner = Planner(f"http://127.0.0.1:{server.server_port}/v1", "m")
    agent = Agent(
        browser, planner=planner, log=False, out=quiet, confirm=lambda q: True, vision_model="v", vision_below=0
    )  # map never counts as thin: first call has no image
    res = agent.run("play the song")
    server.shutdown()
    assert res.ok, res.message
    assert calls[0] is False and calls[1] is True  # blind guess skipped, then a screenshot was sent
    assert "PLAYING" in browser.page.inner_text("#s")


def test_streaming_starts_step_one_before_the_answer_finishes(browser):
    import time as _t

    marks = {}

    class Streamer(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        calls = 0

        def log_message(self, *a):
            pass

        def do_HEAD(self):  # warm-up request
            self.send_response(200)
            self.send_header("Content-Length", "0")
            self.end_headers()

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            assert body.get("stream") is True
            screen = body["messages"][-1]["content"]
            Streamer.calls += 1

            def id_of(label):
                for line in screen.splitlines():
                    if f'"{label}"' in line and line.lstrip("~+ ").startswith("#"):
                        return line.lstrip("~+ ").split()[0][1:]

            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Connection", "close")
            self.end_headers()

            def send(text):
                chunk = {"choices": [{"delta": {"content": text}}]}
                self.wfile.write(f"data: {json.dumps(chunk)}\n\n".encode())
                self.wfile.flush()

            if Streamer.calls == 1:
                send('{"steps": [')
                send(json.dumps({"op": "click", "id": id_of("Compose")}))  # step 1 complete here
                _t.sleep(0.8)  # the model is "still writing"
                marks["rest_sent"] = _t.perf_counter()
                send('], "done": false, "say": ""}')
            elif "SENT to" in screen:
                send(json.dumps({"steps": [], "done": True, "say": "ok", "proof": "SENT to amy@example.com"}))
            else:
                send('{"steps": [' + json.dumps({"op": "type", "id": id_of("To"), "text": "amy@example.com"}))
                send(", " + json.dumps({"op": "click", "id": id_of("Send")}) + '], "done": false}')
            self.wfile.write(b"data: [DONE]\n\n")
            self.wfile.flush()

    server = HTTPServer(("127.0.0.1", 0), Streamer)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    original_click = browser.click

    def timed_click(el):
        marks.setdefault("first_click", _t.perf_counter())
        original_click(el)

    browser.click = timed_click
    planner = Planner(f"http://127.0.0.1:{server.server_port}/v1", "m")
    agent = Agent(browser, planner=planner, log=False, out=quiet, confirm=lambda q: True)
    res = agent.run("email amy")
    server.shutdown()
    assert res.ok, res.message
    assert marks["first_click"] < marks["rest_sent"]  # acted while the model was still writing
    assert "SENT to amy@example.com" in browser.page.inner_text("#status")


def test_unreadable_stream_falls_back_to_plain_request(browser):
    seen = []

    class Odd(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_HEAD(self):
            self.send_response(200)
            self.send_header("Content-Length", "0")
            self.end_headers()

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            seen.append(body.get("stream"))
            screen = body["messages"][-1]["content"]
            if body.get("stream"):  # a stream with no readable content
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.send_header("Connection", "close")
                self.end_headers()
                self.wfile.write(b'data: {"choices":[{"delta":{"role":"assistant"}}]}\n\ndata: [DONE]\n\n')
                return
            if "Compose" in screen and "SENT" not in screen and len(seen) <= 2:
                cid = next(l.split()[0][1:] for l in screen.splitlines() if '"Compose"' in l and l.startswith("#"))
                reply = json.dumps({"op": "click", "id": cid}) + "\n" + '{"done":false}'
            else:
                reply = json.dumps({"done": True, "say": "opened", "proof": "To"})
            out = json.dumps({"choices": [{"message": {"content": reply}}]}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(out)))
            self.end_headers()
            self.wfile.write(out)

    server = HTTPServer(("127.0.0.1", 0), Odd)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    planner = Planner(f"http://127.0.0.1:{server.server_port}/v1", "m")
    agent = Agent(browser, planner=planner, log=False, out=quiet, confirm=lambda q: True)
    res = agent.run("open a new message")
    server.shutdown()
    assert res.ok, res.message
    assert seen[0] is True and seen[1] is False and all(s is False for s in seen[1:])  # stopped streaming
