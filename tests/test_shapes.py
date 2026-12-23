from test_core import ChatBackend, SearchOnlyPlanner, VideoSite

from halojump import shapes
from halojump.agent import Agent
from halojump.memory import Memory
from halojump.steps import Step

YT = "https://www.youtube.com/results?search_query="


def test_learns_the_gap_and_fills_it():
    k, rec = shapes.learn(
        "Can you play some rain sounds on YouTube please",
        [Step("open", text=YT + "rain+sounds"), Step("click", target="Relaxing Rain Sounds for Sleep")],
        "Pause (k)",
    )
    assert k == "play {} on youtube"
    steps, proof = shapes.fill("play lo-fi hip hop on YouTube", {k: rec})
    assert (
        steps[0].text == YT + "lo-fi+hip+hop"
        and steps[1].target == "lo-fi hip hop"
        and steps[1].about
        and proof == "Pause (k)"
    )
    for no in (
        "play it again on youtube",
        "play drake on spotify",
        "play jazz and then message riley hi on youtube",
        "play on youtube",
    ):
        assert shapes.fill(no, {k: rec}) is None, no


def test_messages_keep_their_words_and_their_person():
    k, rec = shapes.learn(
        "message Riley on Discord this is a test",
        [
            Step("open", text="Discord"),
            Step("type", target="Message @riley", text="this is a test"),
            Step("press", key="enter"),
        ],
        "this is a test",
    )
    assert k == "message riley on discord {}"
    steps, _ = shapes.fill("Can you message Riley on Discord I'll be late, sorry!", {k: rec})
    assert steps[1].text == "I'll be late, sorry!" and steps[1].target == "Message @riley"
    assert shapes.fill("message Peter on Discord hello there", {k: rec}) is None


def test_the_app_can_be_left_out_once_it_is_known():
    def learned(app):
        return shapes.learn(
            f"message Riley on {app} hello there",
            [
                Step("open", text=app),
                Step("type", target="Message @riley", text="hello there"),
                Step("press", key="enter"),
            ],
            "hello there",
        )

    one = dict([learned("Discord")])
    steps, _ = shapes.fill("message Riley see you soon", one)
    assert steps[0].text == "Discord" and steps[1].text == "see you soon"
    assert shapes.fill("message Riley on Slack see you soon", one) is None
    assert (
        shapes.fill("message Riley see you soon", dict([learned("Discord"), learned("Slack")])) is None
    )  # which one? ask the model


def test_the_model_is_told_what_is_open_and_what_worked(tmp_path):
    seen = []

    class P(SearchOnlyPlanner):
        def next(self, screen, note="", image=None, model=None):
            seen.append(note)
            return [], True, "x"

    be = ChatBackend()
    be.running_apps = lambda: ["Discord", "Spotify"]
    Agent(be, planner=P(), log=False, out=lambda s: None, memory=_chat_memory(tmp_path)).run(
        "let riley know about dinner"
    )
    assert "Discord, Spotify" in seen[0] and "message riley on discord ..." in seen[0]


def test_nothing_is_learned_from_words_the_model_made_up():
    assert (
        shapes.learn(
            "tell Riley on Discord I'm late",
            [Step("open", text="Discord"), Step("type", target="Message @riley", text="Running behind, there soon")],
            "Running behind",
        )
        is None
    )


def test_the_second_video_needs_no_model(tmp_path):
    class Once(SearchOnlyPlanner):
        total = 0

        def next(self, screen, note="", image=None, model=None):
            Once.total += 1
            return [Step("open", text=YT + "rain+sounds"), Step("click", target="Rain Sounds")], False, ""

    for task, want in (
        ("play some rain sounds on YouTube", "Relaxing Rain Sounds for Sleep 10 hours"),
        ("play sleep rain on YouTube", "Relaxing Rain Sounds for Sleep 10 hours"),
    ):
        be = VideoSite()
        res = Agent(be, planner=Once(), log=False, out=lambda s: None, memory=Memory(tmp_path / "m.json")).run(task)
        assert res.ok and be.actions[-1] == ("click", want), res.message
    assert Once.total == 1 and "sleep+rain" in be.actions[0][1]


def _chat_memory(tmp_path):
    mem = Memory(tmp_path / "m.json")
    mem.put(
        "message riley on discord this is a test",
        [
            Step("open", text="Discord"),
            Step("type", target="Message @riley", text="this is a test"),
            Step("press", key="enter"),
        ],
        "this is a test",
    )
    return mem


def test_a_learned_message_is_sent_once_with_the_new_words(tmp_path):
    be = ChatBackend()
    a = Agent(
        be,
        planner=SearchOnlyPlanner(),
        log=False,
        out=lambda s: None,
        confirm=lambda q: False,
        memory=_chat_memory(tmp_path),
    )
    a.mode = "auto"
    res = a.run("message riley on discord see you at eight")
    assert (
        res.ok
        and res.planner_calls == 0
        and be.actions[1:] == [("type", "Message @riley", "see you at eight"), ("press", "enter")]
    )
    a.backend = ChatBackend()
    a.mode, asked = "ask", []
    a.confirm = lambda q: asked.append(q) or False
    assert not a.run("message riley on discord see you at nine").ok and len(asked) == 1  # still asks when it should


def test_a_learned_message_never_goes_to_another_chat(tmp_path):
    class Stops(SearchOnlyPlanner):
        def next(self, screen, note="", image=None, model=None):
            return [], True, "wrong chat"

    be = ChatBackend()
    be.elements[0].label = "Message @rileyn"
    a = Agent(be, planner=Stops(), log=False, out=lambda s: None, confirm=lambda q: True, memory=_chat_memory(tmp_path))
    a.mode = "auto"
    assert not a.run("message riley on discord see you at eight").ok
    assert not any(x[0] == "type" for x in be.actions)
