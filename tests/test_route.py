from halojump import route
from halojump.safety import send_doubt
from halojump.screenmap import Element


class NoModel:
    model, url, headers, reasoning = "m", "http://127.0.0.1:9/x", {}, ""


def test_clear_words_need_no_model():
    for text, want in (
        ("Stop.", "stop"),
        ("never mind", "stop"),
        ("no, the other one", "replace"),
        ("Actually play Drake", "replace"),
        ("then pause it", "next"),
        ("okay", "ignore"),
        ("", "ignore"),
    ):
        assert route.decide(text, "play jazz", [], False) == want, text


def test_no_answer_from_the_model_never_loses_a_request():
    assert route.decide("message riley hello", "play jazz", [], False, NoModel(), timeout=0.2) == "next"


def test_a_request_made_by_name_is_not_ignored(monkeypatch):
    monkeypatch.setattr(route, "ask", lambda *a: "ignore")
    assert route.decide("turn it up", "play jazz", [], True, NoModel()) == "next"
    assert route.decide("turn it up", "play jazz", [], False, NoModel()) == "ignore"


def test_doubtful_messages_are_checked():
    riley = Element("area", "Message @riley")
    assert not send_doubt("message riley on discord this is a test", "this is a test", riley, "Discord")
    assert send_doubt("message peter on discord this is a test", "this is a test", riley, "Discord")
    assert send_doubt(
        "message peter on discord this is a test I mean riley", "this is a test I mean Riley", riley, "Discord"
    )
