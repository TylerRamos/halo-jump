from test_core import ChatBackend, FakeBackend, SearchOnlyPlanner, VideoSite, els

from halojump import think
from halojump.agent import Agent
from halojump.lessons import Lessons, corrects
from halojump.memory import Memory
from halojump.screenmap import Element
from halojump.steps import Step


def test_only_real_work_gets_a_plan():
    for task in (
        "play rain sounds on youtube",
        "open notes",
        "message riley on discord compare the best plans and book it",
        "open spotify and play drake",
        "pause it",
    ):
        assert not think.is_hard(task), task
    for task, apps in (
        ("find the cheapest flight to Miami and put it in Notes", 1),
        ("compare the prices of these two laptops for me", 0),
        ("open Notes, find my groceries, then add milk and send it", 1),
        ("copy it from Notes and paste it in Mail", 2),
    ):
        assert think.is_hard(task, apps), task


class Shop(FakeBackend):
    """A price to read in one place, and a note to write it in."""

    def __init__(self):
        super().__init__(els(("text", "Flight AA12 $230"), ("area", "Note body")))


class Goals(SearchOnlyPlanner):
    def __init__(self, fail_first=False):
        super().__init__()
        self.fail_first, self.goal, self.models = fail_first, "", []

    def start(self, task):
        self.goal, self.calls = task, 0

    def next(self, screen, note="", image=None, model=None):
        self.calls += 1
        self.notes.append(note)
        self.models.append(model)
        self.last_proof = self.last_expect = ""
        if self.goal.startswith("Find"):
            if self.fail_first:
                self.fail_first = False
                return [], True, "The site is down."
            if self.calls == 1:
                return [Step("note", text="Flight AA12 $230")], False, ""
            self.last_proof = "Flight AA12 $230"
            return [], True, "Found it."
        if self.calls == 1:
            return [Step("type", target="Note body", text="Flight AA12 $230")], False, ""
        self.last_proof = "Flight AA12 $230"
        return [], True, "Written."


def _hard(monkeypatch, plans, planner):
    asked = []

    def goals(task, planner, model, context="", done=None, failed="", notes=None, timeout=15.0):
        asked.append((list(done or []), failed, list(notes or [])))
        return list(plans.pop(0))

    monkeypatch.setattr(think, "goals", goals)
    be = Shop()
    a = Agent(be, planner=planner, log=False, out=lambda s: None, confirm=lambda q: True)
    a.thinker = "strong"
    return be, a.run("find the cheapest flight to Miami and put it in my notes"), asked


def test_a_hard_request_is_done_goal_by_goal_with_notes(monkeypatch):
    p = Goals()
    be, res, asked = _hard(
        monkeypatch, [["Find the cheapest flight and note it", "Write the noted flight in Notes"]], p
    )
    assert res.ok, res.message
    assert ("type", "Note body", "Flight AA12 $230") in be.actions
    second = next(n for n in p.notes if "Done so far" in n)
    assert "Notes: Flight AA12 $230" in second and "bigger request" in second


def test_a_failed_goal_is_planned_again(monkeypatch):
    be, res, asked = _hard(
        monkeypatch,
        [["Find it on site A", "Write it in Notes"], ["Find it on site B", "Write it in Notes"]],
        Goals(True),
    )
    assert res.ok and len(asked) == 2 and "site is down" in asked[1][1]
    be, res, asked = _hard(monkeypatch, [["Find it on site A", "Write it in Notes"], []], Goals(True))
    assert not res.ok and "Got through 0 of 2" in res.message


def test_the_stronger_model_takes_over_when_the_quick_one_is_wrong():
    class Wrong(SearchOnlyPlanner):
        models = []

        def next(self, screen, note="", image=None, model=None):
            self.models.append(model)
            self.last_proof = "Not on screen at all"
            return [], True, "Done!"

    p = Wrong()
    a = Agent(FakeBackend(els(("btn", "Compose"))), planner=p, log=False, out=lambda s: None)
    a.thinker = "strong"
    assert not a.run("tidy up my inbox").ok
    assert p.models[0] is None and p.models[1] == "strong"


def test_what_counts_as_a_correction():
    for t in (
        "No, the other one",
        "not in incognito",
        "that's not what I asked",
        "I meant Riley",
        "no I said jazz",
        "you opened the wrong one",
    ):
        assert corrects(t), t
    for t in ("no problem", "play nothing else matters", "open notes", "now play jazz", "note this down"):
        assert not corrects(t), t


def test_a_correction_is_remembered_and_the_wrong_way_forgotten(tmp_path):
    seen = []

    class P(SearchOnlyPlanner):
        def next(self, screen, note="", image=None, model=None):
            seen.append(note)
            return [], True, "ok"

    mem = Memory(tmp_path / "m.json")
    yt = "https://www.youtube.com/results?search_query=rain+sounds"
    mem.put("play rain sounds on youtube", [Step("open", text=yt), Step("click", target="Rain Sounds")], "Pause")
    assert mem.get("play jazz on youtube")
    a = Agent(VideoSite(), planner=P(), log=False, out=lambda s: None, memory=mem)
    a.lessons = Lessons(tmp_path / "l.json")
    a.run("play rain sounds on youtube")
    a.run("no, not that one, use the ten hour one")
    assert "correcting what you just did" in seen[-1] and "Steps:" in seen[-1]
    assert mem.get("play rain sounds on youtube") is None and mem.get("play jazz on youtube") is None
    later = Agent(VideoSite(), planner=P(), log=False, out=lambda s: None, memory=mem)
    later.lessons = Lessons(tmp_path / "l.json")
    later.run("play some rain sounds")
    assert "ten hour one" in seen[-1] and "corrected you before" in seen[-1]
    later.run("open my calendar")
    assert "ten hour one" not in seen[-1]  # nothing to do with it


def test_a_title_is_never_carried_into_another_request():
    from halojump import shapes

    yt = Step("open", text="https://www.youtube.com/results?search_query=fireplace+noises")
    k, rec = shapes.learn(
        "play some fireplace noises on YouTube",
        [
            yt,
            Step("click", target="fireplace noises 10 hours"),
            Step("click", target="Fireplace 10 Hours (4K) (No Ads) 10 hours"),
        ],
        "Pause (k)",
    )
    steps, _ = shapes.fill("play jazz on YouTube", {k: rec})
    assert [s.target for s in steps] == ["", "jazz"]
    assert (
        shapes.learn(
            "play some fireplace noises on YouTube",
            [yt, Step("click", target="Cozy Winter Cabin with Snow and Wind")],
            "Pause",
        )
        is None
    )


def test_a_sent_message_needs_no_last_question():
    class P(SearchOnlyPlanner):
        def next(self, screen, note="", image=None, model=None):
            self.calls += 1
            return [Step("type", target="Message @riley", text="this a test"), Step("press", key="enter")], False, ""

    a = Agent(ChatBackend(), planner=P(), log=False, out=lambda s: None, confirm=lambda q: True)
    res = a.run("message riley this a test")
    assert res.ok and res.planner_calls == 1


def test_a_search_becomes_its_address_next_time(tmp_path):
    class Site(VideoSite):
        url = ""

        def snapshot(self, previous=None):
            m = super().snapshot(previous)
            m.url = self.url
            return m

        def open(self, target):
            FakeBackend.open(self, target)
            self.elements.append(Element("combo", "Search", bbox=(5, 60, 90, 20), web=True))

        def press(self, key):
            super().press(key)
            self.url = "https://www.youtube.com/results?search_query=rain+sounds"
            self.elements.append(
                Element("link", "Relaxing Rain Sounds for Sleep 10 hours", bbox=(5, 120, 90, 20), web=True)
            )

    class P(SearchOnlyPlanner):
        def next(self, screen, note="", image=None, model=None):
            self.calls += 1
            if self.calls == 1:
                return (
                    [
                        Step("open", text="https://www.youtube.com"),
                        Step("type", target="Search", text="rain sounds"),
                        Step("press", key="enter"),
                    ],
                    False,
                    "",
                )
            return [Step("click", target="Relaxing Rain Sounds for Sleep 10 hours")], False, ""

    mem = Memory(tmp_path / "m.json")
    a = Agent(Site(), planner=P(), log=False, out=lambda s: None, memory=mem)
    a.lessons = None
    assert a.run("play some rain sounds on youtube").ok
    steps, _ = mem.get("play jazz on youtube")
    assert [s.op for s in steps] == ["open", "click"] and steps[0].text.endswith("search_query=jazz")


LONG = " ".join(f"Sentence {i} of a long document." for i in range(170))  # about 5,400 characters


class Chat(ChatBackend):
    def press(self, key):
        self.actions.append(("press", key))
        text, self.elements[0].value = self.elements[0].value, ""
        if text:
            self.elements.append(Element("text", text[:60], bbox=(10, 500 + len(self.elements), 80, 30)))


def test_a_description_is_written_in_full_and_sent_in_parts(monkeypatch):
    class P(SearchOnlyPlanner):
        def next(self, screen, note="", image=None, model=None):
            self.calls += 1
            return (
                [
                    Step("write", target="Message @riley", text="the full text of the Declaration of Independence"),
                    Step("press", key="enter"),
                ],
                False,
                "",
            )

    monkeypatch.setattr(think, "compose", lambda what, *a, **k: LONG.strip())
    be, asked = Chat(), []
    a = Agent(be, planner=P(), log=False, out=lambda s: None, confirm=lambda q: asked.append(q) or True)
    res = a.run("message Riley the full declaration of independence")
    typed = [x[2] for x in be.actions if x[0] == "type"]
    assert res.ok and len(typed) == 3 and " ".join(typed).split() == LONG.split() and max(map(len, typed)) <= 1900
    assert be.actions.count(("press", "enter")) == 3 and len(asked) == 1  # one yes covers the whole message
    monkeypatch.setattr(think, "compose", lambda *a, **k: "")
    be = Chat()
    assert (
        not Agent(be, planner=P(), log=False, out=lambda s: None)
        .run("message Riley the full declaration of independence")
        .ok
    )
    assert not be.actions  # half a document is never typed


def test_a_correction_is_never_typed_and_a_draft_is_not_done(monkeypatch):
    class P(SearchOnlyPlanner):
        def next(self, screen, note="", image=None, model=None):
            self.calls += 1
            self.notes.append(note)
            self.last_proof = self.last_expect = ""
            if self.calls == 1:
                self.last_expect = "No like the full declaration of independence please"
                return (
                    [Step("type", target="Message @riley", text="No like the full declaration of independence please")],
                    False,
                    "",
                )
            if self.calls == 2:
                return (
                    [Step("write", target="Message @riley", text="the full text of the Declaration of Independence")],
                    False,
                    "",
                )
            if self.calls == 3:
                self.last_proof = "When in the Course"
                return [], True, "Done."
            return [Step("press", key="enter")], False, ""

    monkeypatch.setattr(think, "compose", lambda *a, **k: "When in the Course of human events.")
    be, p = Chat(), P()
    a = Agent(be, planner=p, log=False, out=lambda s: None, confirm=lambda q: True)
    a.recent, a.recent_at = (
        [("message Riley on discord the declaration of independence", "done", "Message sent.")],
        __import__("time").time(),
    )
    res = a.run("No like the full declaration of independence please")
    assert "Never type it" in p.notes[1] and "only typed, not sent" in p.notes[3]
    assert [x for x in be.actions if x[0] == "type"] == [
        ("type", "Message @riley", "When in the Course of human events.")
    ]
    assert be.actions[-1] == ("press", "enter") and res.ok, res.message


def test_rules_are_only_sent_when_a_request_needs_them():
    from halojump.planner import EXTRA, SYSTEM, Planner

    p = Planner("http://127.0.0.1:9", "m", warm=False)

    def sent(task):
        p.start(task)
        assert p.messages[0]["content"] == SYSTEM  # identical every time, so it can be cached
        return {k for k, v in EXTRA.items() if v in p.messages[1]["content"]}

    assert sent("open notes") == set() and sent("play jazz") == {"media"}
    assert sent("message Riley hi") == {"message"} and sent("no, message Riley hi") == {"message", "fix"}
    assert len(SYSTEM) < 2300


def test_pieces_break_where_a_person_would():
    text = "\n\n".join(f"Paragraph {i}. " + "word " * 100 for i in range(8))
    parts = think.pieces(text)
    assert all(p.startswith("Paragraph") and len(p) <= 1900 for p in parts) and " ".join(parts).split() == text.split()
