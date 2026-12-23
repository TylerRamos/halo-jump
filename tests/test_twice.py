"""Doing things twice: a message typed into Discord's quick search, then again into the chat, and the whole
detour learned and repeated the next time."""

import pytest
from test_core import FakeBackend, els

from halojump.agent import Agent
from halojump.memory import Memory
from halojump.steps import Step


class QuickSearch(FakeBackend):
    """cmd+k opens a search box. Enter opens the first result, once there is one."""

    def __init__(self, results_after=0):
        super().__init__(els(("btn", "Friends")))
        self.enters_needed, self.sent = 1 + results_after, []

    def _box(self):
        return self.elements[-1]

    def press(self, key):
        super().press(key)
        box = self._box()
        if key == "cmd+k":
            self.elements = els(("btn", "Friends"), ("combo", "Quick Switcher"))
            self._box().focused = True
        elif box.role == "combo":
            self.enters_needed -= 1
            if self.enters_needed <= 0:
                self.elements = els(("btn", "Friends"), ("area", "Message @riley"))
                self._box().focused = True
        elif box.role == "area" and box.value:
            self.sent.append(box.value)
            self.elements.insert(0, els(("text", box.value))[0])
            box.value = ""

    def snapshot(self, previous=None):
        m = super().snapshot(previous)
        for new, old in zip(m.elements, self.elements, strict=True):
            new.focused = old.focused
        return m


class Planner:
    last_ms, last_proof, calls = 1.0, "", 0

    def start(self, task):
        self.last_proof = ""

    def next(self, screen, note="", **_):
        self.calls += 1
        self.note = note
        if "Message @riley" in screen and self.calls > 1:
            return [Step("type", target="Message @riley", text="on my way"), Step("press", key="enter")], False, ""
        if self.calls > 1:
            return [], True, "Can't open the chat."
        keys = [Step("open", text="Chat"), Step("press", key="cmd+k"), Step("type", text="riley")]
        return (
            [*keys, Step("press", key="enter"), Step("type", text="on my way"), Step("press", key="enter")],
            False,
            "",
        )


def run(be, memory=None, planner=None):
    agent = Agent(
        be, planner=planner or Planner(), log=False, out=lambda s: None, confirm=lambda q: True, memory=memory
    )
    return agent.run("message riley on my way")


@pytest.mark.parametrize("results_after", [0, 1])
def test_the_message_never_lands_in_the_search_box(results_after):
    be = QuickSearch(results_after)
    res = run(be)
    typed = [a for a in be.actions if a[0] == "type"]
    assert res.ok and be.sent == ["on my way"], res.message
    assert typed == [("type", "Quick Switcher", "riley"), ("type", "Message @riley", "on my way")]


def test_a_search_that_opens_nothing_types_nothing_more():
    be, planner = QuickSearch(results_after=9), Planner()
    res = run(be, planner=planner)
    assert not res.ok and [a[2] for a in be.actions if a[0] == "type"] == ["riley"]
    assert "still in the search box" in planner.note


def test_a_detour_is_not_learned(tmp_path):
    class Detour(Planner):
        """Types into the wrong box first, as happened before."""

        def next(self, screen, note="", **_):
            self.calls += 1
            box = "Search" if self.calls == 1 else "Message @riley"
            return (
                [Step("open", text="Chat"), Step("type", target=box, text="on my way")]
                + ([Step("press", key="enter")] if self.calls > 1 else []),
                False,
                "",
            )

    class Chat(QuickSearch):
        def __init__(self):
            super().__init__()
            self.elements = els(("field", "Search"), ("area", "Message @riley"))

    memory = Memory(tmp_path / "m.json")
    be = Chat()
    assert run(be, memory, Detour()).ok and be.sent == ["on my way"]
    assert not memory.data and not memory.shapes
