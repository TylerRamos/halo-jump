from halojump.agent import Agent
from halojump.backends.base import Backend
from halojump.evidence import Evidence
from halojump.screenmap import Element, ScreenMap
from halojump.steps import Step, instant
from halojump.tiers import resolve


def els(*specs):
    out = []
    for i, (role, label) in enumerate(specs):
        out.append(Element(role, label, bbox=(10, 40 * i, 80, 30)))
    return out


# ---------------------------------------------------------------- tiers
def test_exact_match():
    e = els(("btn", "Send"), ("btn", "Save"), ("field", "To"))
    r = resolve("the Send button", e)
    assert r.tier == "exact" and r.element.label == "Send"


def test_fuzzy_match():
    e = els(("btn", "Compose new message"), ("btn", "Archive"), ("btn", "Delete"))
    r = resolve("compose", e)
    assert r.tier == "fuzzy" and r.element.label == "Compose new message"


def test_ambiguous_goes_to_next_tier():
    e = els(("btn", "Save as"), ("btn", "Save all"), ("btn", "Save copy"))
    r = resolve("save", e)
    assert r.element is None and r.tier == "none" and r.candidates


def test_short_real_labels_survive():
    e = els(("field", "To"), ("field", "Subject"))
    assert resolve("To", e, want_text_input=True).element.label == "To"
    assert resolve("the To field", e).element.label == "To"


def test_safari_duckduckgo_tie_break():
    # Real Safari map: the page's search box vs Safari's address bar.
    page_box = Element("combo", "Search with DuckDuckGo", bbox=(300, 300, 500, 40), focused=True, web=True)
    address = Element(
        "field", "smart search field showing a secure address", "https://duckduckgo.com", bbox=(200, 50, 600, 30)
    )
    radio = Element("radio", "Search", "checked", bbox=(300, 360, 60, 20), web=True)
    r = resolve("Search", [address, page_box, radio], want_text_input=True)
    assert r.element is page_box
    page_box.focused = False  # still wins on the name prefix
    assert resolve("Search", [address, page_box, radio], want_text_input=True).element is page_box


def test_text_input_preference():
    e = els(("btn", "Search"), ("field", "Search"))
    r = resolve("search", e, want_text_input=True)
    assert r.element.role == "field"


def test_instant_commands():
    assert instant("click Send")[0].target == "Send"
    s = instant('type "hello world" into Search')[0]
    assert (s.op, s.text, s.target) == ("type", "hello world", "Search")
    assert instant("press cmd+enter")[0].key == "cmd+enter"
    assert instant("scroll up")[0].direction == "up"
    assert instant("open Safari")[0].text == "Safari"
    assert instant("please click the Compose button.")[0].target == "the Compose button"


def test_open_only_shortcuts_obvious_targets():
    assert instant("open Safari")[0].text == "Safari"
    assert instant("open Google Chrome")[0].text == "Google Chrome"
    assert instant("open youtube.com/results?search_query=lofi")[0].op == "open"
    assert instant("open spotify:search:drake")[0].op == "open"
    assert instant("open a new message") is None
    assert instant("open my latest email from john") is None


def test_multi_part_goes_to_planner():
    assert instant("click Send and then archive it") is None
    assert instant("email John that I'm late") is None


# ---------------------------------------------------------------- screen map
def test_stable_ids_and_diff():
    a = ScreenMap("Mail", "Inbox", els(("btn", "Compose"), ("field", "Search")))
    b_elements = els(("btn", "Compose"), ("field", "Search"))
    b_elements[1].value = "john"
    b_elements.append(Element("btn", "Send", bbox=(10, 400, 80, 30)))
    b = ScreenMap("Mail", "Inbox", b_elements, previous=a)
    assert a.elements[0].id == b.elements[0].id
    d = b.diff(a)
    assert "~ #" in d and '"john"' in d and "+ #" in d and "Send" in d
    assert a.signature() != b.signature()


def test_text_map_is_compact():
    m = ScreenMap("Mail", "New Message", els(("btn", "Send"), ("field", "To"), ("area", "Body")))
    text = m.text()
    assert 'btn "Send"' in text and len(text) < 200


# ---------------------------------------------------------------- agent loop
class FakeBackend(Backend):
    name = "fake"

    def __init__(self, elements):
        self.elements = elements
        self.actions = []
        self.prev = None

    def snapshot(self, previous=None):
        m = ScreenMap(
            "Fake", "Win", [Element(e.role, e.label, e.value, e.bbox) for e in self.elements], previous or self.prev
        )
        self.prev = m
        return m

    def click(self, el):
        self.actions.append(("click", el.label))
        if el.label == "Compose":
            self.elements.append(Element("field", "To", bbox=(10, 300, 80, 30)))
            self.elements.append(Element("area", "Body", bbox=(10, 340, 80, 30)))
            self.elements.append(Element("btn", "Send", bbox=(10, 380, 80, 30)))
        if el.label.startswith("Send"):
            self.elements.append(Element("text", "Message sent", bbox=(10, 420, 80, 30)))

    def type_text(self, el, text):
        self.actions.append(("type", el.label if el else None, text))
        for e in self.elements:
            if el and e.label == el.label:
                e.value = text

    def press(self, key):
        self.actions.append(("press", key))

    def scroll(self, direction):
        self.actions.append(("scroll", direction))

    def open(self, target):
        self.actions.append(("open", target))

    def wait_for_change(self, before, timeout=1.5, interval=0.05, settle=0.0):
        return self.snapshot(before)


class FakePlanner:
    """Plans by element label so the test doesn't depend on hashed ids."""

    def __init__(self, proof="Message sent"):
        self.calls = 0
        self.last_ms = 5.0
        self.last_proof = ""
        self.proof = proof

    def start(self, task):
        self.calls = 0

    def next(self, screen, note=""):
        self.calls += 1
        if self.calls == 1:
            return [Step("click", target="Compose")], False, ""
        if self.calls == 2:
            return (
                [
                    Step("type", target="To", text="john@acme.com"),
                    Step("type", target="Body", text="Running late"),
                    Step("click", target="Send button"),
                ],
                False,
                "",
            )
        self.last_proof = self.proof
        return [], True, "Sent."


def test_instant_run_needs_no_planner():
    be = FakeBackend(els(("btn", "Compose"), ("btn", "Archive")))
    res = Agent(be, planner=None, log=False, out=lambda s: None).run("click Compose")
    assert res.ok and be.actions == [("click", "Compose")] and res.planner_calls == 0


def test_planned_run_with_confirm():
    be = FakeBackend(els(("btn", "Compose"), ("btn", "Archive")))
    asked = []
    agent = Agent(be, planner=FakePlanner(), log=False, out=lambda s: None, confirm=lambda q: asked.append(q) or True)
    res = agent.run("email john that I'm running late")
    assert res.ok, res.message
    assert ("click", "Send") in be.actions and asked and "Send" in asked[0]
    assert all(r.tier in ("exact", "fuzzy") for r in res.records)


def test_declined_confirm_stops_before_send():
    be = FakeBackend(els(("btn", "Compose"), ("btn", "Archive")))
    agent = Agent(be, planner=FakePlanner(), log=False, out=lambda s: None, confirm=lambda q: False)
    res = agent.run("email john that I'm running late")
    assert not res.ok and ("click", "Send") not in be.actions


def test_not_found_without_planner():
    be = FakeBackend(els(("btn", "Compose")))
    res = Agent(be, planner=None, log=False, out=lambda s: None).run("click Teleport")
    assert not res.ok and "Teleport" in res.message


def test_press_and_focused_type_skip_screen_reads():
    be = FakeBackend(els(("btn", "Compose"), ("field", "To")))
    be.elements[1].focused = True
    reads = []
    original = be.snapshot
    be.snapshot = lambda previous=None: reads.append(1) or original(previous)
    be.focused_element = lambda: Element("field", "To", focused=True)
    agent = Agent(be, log=False, out=lambda s: None)
    assert agent.run("press enter").ok
    assert agent.run('type "hello"').ok
    assert reads == []  # neither command read the screen
    assert ("press", "enter") in be.actions and ("type", "To", "hello") in be.actions


def test_merge_texts_joins_widget_fragments():
    from halojump.screenmap import merge_texts

    parts = [
        Element("text", "37", bbox=(100, 50, 16, 20)),
        Element("text", "°", bbox=(117, 50, 6, 20)),
        Element("text", "46", bbox=(160, 50, 16, 20)),
        Element("text", "°", bbox=(177, 50, 6, 20)),
        Element("text", "Humidity", bbox=(100, 90, 60, 18)),
        Element("text", ":", bbox=(161, 90, 4, 18)),
        Element("text", "77%", bbox=(168, 90, 30, 18)),
        Element("btn", "Dismiss", bbox=(300, 90, 60, 20)),
    ]
    labels = [e.label for e in merge_texts(parts)]
    assert labels == ["37°", "46°", "Humidity: 77%", "Dismiss"]


def test_position_clicks_are_checked_by_target():
    from halojump.safety import risk_reason

    assert risk_reason(Step("click", target="Play button", x=10, y=10), None) is None
    assert "Send" in risk_reason(Step("click", target="Send button", x=10, y=10), None)
    assert "unlabeled" in risk_reason(Step("click", x=10, y=10), None)  # model didn't say: ask


def test_long_maps_keep_every_control():
    elements = [Element("text", f"note {i}", bbox=(0, i * 10, 50, 10)) for i in range(300)]
    elements += [Element("btn", f"Play song {i}", bbox=(0, 4000 + i * 10, 50, 10)) for i in range(200)]
    m = ScreenMap("Spotify", "Search", elements)
    text = m.text(max_lines=250)
    assert all(f'"Play song {i}"' in text for i in range(200))  # all controls survive
    assert "plain text not shown" in text and text.count("\n") <= 255


def test_done_without_real_proof_is_not_ok():
    be = FakeBackend(els(("btn", "Compose"), ("btn", "Archive")))
    agent = Agent(
        be, planner=FakePlanner(proof="Message sent to John"), log=False, out=lambda s: None, confirm=lambda q: True
    )
    res = agent.run("email john that I'm running late")
    assert not res.ok and "Couldn't confirm" in res.message


def test_typing_needs_a_text_box_with_focus():
    be = FakeBackend(els(("btn", "Compose"), ("btn", "Archive")))  # focus on nothing typeable
    res = Agent(be, planner=None, log=False, out=lambda s: None).run('type "hello"')
    assert not res.ok and not any(a[0] == "type" for a in be.actions)


def test_queued_steps_run_back_to_back():
    class Planned(FakePlanner):
        def next(self, screen, note=""):
            self.calls += 1
            if self.calls == 1:  # three predictable steps in one answer
                return (
                    [
                        Step("click", target="Compose"),
                        Step("type", target="To", text="john@acme.com"),
                        Step("click", target="Send button"),
                    ],
                    False,
                    "",
                )
            self.last_proof = "Message sent"
            return [], True, "Sent."

    be = FakeBackend(els(("btn", "Compose"), ("btn", "Archive")))
    waits = []
    be.wait_for_change = lambda before, timeout=1.5, interval=0, settle=0: waits.append(1) or be.snapshot(before)
    res = Agent(be, planner=Planned(), log=False, out=lambda s: None, confirm=lambda q: True).run("email john")
    assert res.ok and res.planner_calls == 2
    assert len(waits) == 1  # waited once, before asking the planner again, not after every step


def test_step_extractor_reads_steps_as_they_complete():
    from halojump.planner import StepExtractor

    ex = StepExtractor()
    text = '{"steps": [{"op":"click","id":"a1"}'
    assert ex.feed(text) == [{"op": "click", "id": "a1"}]
    text += ', {"op":"type","id":"b2","text":"he said \\"hi\\" {not a step}"}'
    assert ex.feed(text) == [{"op": "type", "id": "b2", "text": 'he said "hi" {not a step}'}]
    text += '], "done": false, "say": "{x}"}'
    assert ex.feed(text) == []  # braces inside strings and outside "steps" are ignored


def test_step_accepts_common_alternative_keys():
    s = Step.from_dict({"action": "click", "element_id": "#a1b2c3"})
    assert s.op == "click" and s.element_id == "a1b2c3"


def test_leaked_tool_call_wrapper_is_read():
    from halojump.planner import Planner, StepExtractor, StepStream

    raw = '\n<parameter name="steps">[{"op":"click","id":"#863e4a"},{"op":"type","text":"hi"}]</parameter>\n</invoke>'
    assert [d["op"] for d in StepExtractor().feed(raw)] == ["click", "type"]
    st = StepStream()
    Planner._finish_text(Planner.__new__(Planner), st, raw + '<parameter name="done">false</parameter>', 0.0)
    assert st.count == 2 and st.status_seen and st.done is False


def test_ids_survive_layout_shifts():
    a = ScreenMap(
        "Spotify",
        "Search",
        [
            Element("btn", "Play", bbox=(10, 100, 40, 20), region="Top result"),
            Element("btn", "Play", bbox=(10, 300, 40, 20), region="Songs"),
        ],
    )
    moved = [
        Element("btn", "Play", bbox=(10, 400, 40, 20), region="Top result"),  # results loaded, layout moved
        Element("btn", "Play", bbox=(10, 700, 40, 20), region="Songs"),
    ]
    b = ScreenMap("Spotify", "Search", moved, previous=a)
    assert [e.id for e in a.elements] == [e.id for e in b.elements]
    assert a.elements[0].id != a.elements[1].id  # twins in different sections stay distinct
    twins = ScreenMap("x", "y", [Element("btn", "Play", bbox=(0, 0, 9, 9)), Element("btn", "Play", bbox=(0, 50, 9, 9))])
    assert len({e.id for e in twins.elements}) == 2  # identical twins numbered by order


class ExpectPlanner(FakePlanner):
    """Gives all steps at once and says what success will look like."""

    def __init__(self):
        super().__init__()
        self.last_expect = ""

    def next(self, screen, note=""):
        self.calls += 1
        if self.calls == 1:
            self.last_expect = "Running late"
            return (
                [
                    Step("open", text="Mail"),
                    Step("click", target="Compose"),
                    Step("type", target="Body", text="Running late"),
                ],
                False,
                "",
            )
        self.last_proof = "Running late"
        return [], True, "Done."


def test_expected_text_finishes_without_another_planner_call():
    be = FakeBackend(els(("btn", "Compose")))
    planner = ExpectPlanner()
    res = Agent(be, planner=planner, log=False, out=lambda s: None, confirm=lambda q: True).run("note running late")
    assert res.ok and planner.calls == 1 and res.planner_calls == 1, res.message


def test_expected_text_already_on_screen_is_not_trusted():
    be = FakeBackend(els(("btn", "Compose"), ("text", "Running late")))
    planner = ExpectPlanner()
    res = Agent(be, planner=planner, log=False, out=lambda s: None, confirm=lambda q: True).run("note running late")
    assert res.ok and planner.calls == 2  # had to ask again: the text was there before the steps


def test_memory_replays_a_verified_plan_with_no_model(tmp_path):
    from halojump.memory import Memory

    mem = Memory(tmp_path / "m.json")
    first = ExpectPlanner()
    res = Agent(
        FakeBackend(els(("btn", "Compose"))),
        planner=first,
        log=False,
        out=lambda s: None,
        confirm=lambda q: True,
        memory=mem,
    ).run("Note  running late")
    assert res.ok and Memory(tmp_path / "m.json").get("note running late")
    second = ExpectPlanner()
    be = FakeBackend(els(("btn", "Compose")))
    res = Agent(
        be, planner=second, log=False, out=lambda s: None, confirm=lambda q: True, memory=Memory(tmp_path / "m.json")
    ).run("note running late")
    assert res.ok and second.calls == 0 and res.planner_calls == 0, res.message
    assert ("type", "Body", "Running late") in be.actions


def test_memory_hands_over_to_planner_when_replay_drifts(tmp_path):
    from halojump.memory import Memory

    mem = Memory(tmp_path / "m.json")
    mem.put("note running late", [Step("click", target="Teleport")], "Running late")
    planner = ExpectPlanner()
    res = Agent(
        FakeBackend(els(("btn", "Compose"))),
        planner=planner,
        log=False,
        out=lambda s: None,
        confirm=lambda q: True,
        memory=mem,
    ).run("note running late")
    assert res.ok and planner.calls >= 1, res.message


class MusicBackend(FakeBackend):
    """A player: searching lists results; only clicking the result's Play starts the song."""

    def __init__(self):
        super().__init__(els(("combo", "Search")))

    def type_text(self, el, text):
        super().type_text(el, text)
        self.elements.append(Element("text", "Lord Knows", bbox=(10, 500, 80, 30)))
        self.elements.append(Element("btn", "Play Lord Knows by Drake", bbox=(100, 500, 80, 30)))

    def click(self, el):
        super().click(el)
        if el.label.startswith("Play "):
            self.elements.append(Element("btn", "Pause", bbox=(10, 900, 80, 30)))


class SearchOnlyPlanner:
    """Claims success after only searching, the way the real model did."""

    def __init__(self):
        self.notes, self.last_ms, self.last_proof, self.last_expect = [], 1.0, "", ""

    def start(self, task):
        self.calls = 0

    def next(self, screen, note="", image=None, model=None):
        self.calls += 1
        self.notes.append(note)
        if self.calls == 1:
            self.last_expect = "Lord Knows"
            return (
                [
                    Step("click", target="Search"),
                    Step("type", target="Search", text="Lord Knows Drake"),
                    Step("press", key="enter"),
                ],
                False,
                "",
            )
        if self.calls == 2:
            self.last_expect, self.last_proof = "", "Lord Knows"
            return [], True, "Playing."
        if self.calls == 3:
            self.last_proof, self.last_expect = "", "Pause"
            return [Step("click", target="Play Lord Knows by Drake")], False, ""
        raise AssertionError("should have finished")


def test_searching_does_not_count_as_playing():
    be, planner = MusicBackend(), SearchOnlyPlanner()
    res = Agent(be, planner=planner, log=False, out=lambda s: None, confirm=lambda q: True).run(
        "play lord knows by drake"
    )
    assert res.ok and res.message == "Playing Lord Knows by Drake.", res.message
    assert ("click", "Play Lord Knows by Drake") in be.actions
    assert "only submitted a search" in planner.notes[1] and "NOT show the task" in planner.notes[2]


def test_follow_up_knows_the_earlier_request():
    be = MusicBackend()
    agent = Agent(be, planner=SearchOnlyPlanner(), log=False, out=lambda s: None, confirm=lambda q: True)
    agent.run("play lord knows by drake")
    follow = SearchOnlyPlanner()
    agent.planner, agent.backend = follow, MusicBackend()
    agent.run("actually play it again")
    assert "play lord knows by drake" in follow.notes[0]


def test_memory_skips_plans_that_depend_on_the_moment(tmp_path):
    from halojump.memory import Memory

    mem = Memory(tmp_path / "m.json")
    mem.put("pause it", [Step("press", key="k")], "Play")
    mem.put("pause spotify", [Step("open", text="Spotify"), Step("press", key="space")], "Play")
    assert not mem.data
    (tmp_path / "old.json").write_text(
        '{"can you pause it": {"steps": [{"op": "press", "key": "k"}], "proof": "Pause"}}'
    )
    assert Memory(tmp_path / "old.json").get("can you pause it") is None


def test_stop_does_not_wait_for_a_slow_model():
    import time as _t

    from halojump.planner import Planner

    p = Planner("http://127.0.0.1:9", "m", warm=False)
    p._run = lambda stream, body: _t.sleep(5)
    p.start("x")
    p.should_stop = lambda: True
    t = _t.perf_counter()
    steps, done, say = p.next("screen")
    assert done and not steps and "Stopped" in say and _t.perf_counter() - t < 1


def test_made_up_ids_stop_the_plan_instead_of_being_hunted():
    from halojump.planner import StepStream

    st = StepStream()
    for s in (Step("press", key="enter"), Step("click", element_id="<id_of_Play_button>"), Step("press", key="tab")):
        st.put(s)
    st.finished.set()
    assert [s.op for s in st] == ["press"]


def test_empty_answer_is_asked_again():
    class Blank(ExpectPlanner):
        blanks = 0

        def next(self, screen, note=""):
            if not self.blanks:
                self.blanks = 1
                return [], False, ""
            return super().next(screen, note)

    be = FakeBackend(els(("btn", "Compose")))
    res = Agent(be, planner=Blank(), log=False, out=lambda s: None, confirm=lambda q: True).run("note running late")
    assert res.ok, res.message


class ChatBackend(FakeBackend):
    def __init__(self):
        super().__init__(els(("area", "Message @riley")))

    def press(self, key):
        super().press(key)
        text = self.elements[0].value
        self.elements[0].value = ""
        self.elements.append(Element("text", text, bbox=(10, 500, 80, 30)))


class ChatPlanner(SearchOnlyPlanner):
    def next(self, screen, note="", image=None, model=None):
        self.calls += 1
        if self.calls == 1:
            return [Step("type", target="Message @riley", text="this a test"), Step("press", key="enter")], False, ""
        self.last_proof = "this a test"
        return [], True, "Sent."


def test_enter_in_a_chat_asks_first_and_shows_the_text():
    be, asked = ChatBackend(), []
    res = Agent(
        be, planner=ChatPlanner(), log=False, out=lambda s: None, confirm=lambda q: asked.append(q) or False
    ).run("message riley this a test")
    assert not res.ok and "this a test" in asked[0] and "riley" in asked[0]
    assert not any(a[0] == "press" for a in be.actions)
    be = ChatBackend()
    res = Agent(be, planner=ChatPlanner(), log=False, out=lambda s: None, confirm=lambda q: True).run(
        "message riley this a test"
    )
    assert res.ok, res.message


def test_menu_bar_alone_does_not_count_as_readable():
    m = ScreenMap("Discord", "Discord", [Element("menu", f"M{i}", region="menu bar") for i in range(9)])
    assert len(m.actionable()) == 9 and not m.controls()


def test_a_message_is_never_sent_twice():
    """The model can't see its message and tries again, as it did with Discord."""

    class Again(ChatPlanner):
        def next(self, screen, note="", image=None, model=None):
            self.calls += 1
            self.notes.append(note)
            return [Step("type", target="Message @riley", text="this a test"), Step("press", key="enter")], False, ""

    class Hidden(ChatBackend):  # sent text never shows up in the screen map
        def press(self, key):
            self.actions.append(("press", key))
            self.elements[0].value = ""

    be, asked, planner = Hidden(), [], Again()
    res = Agent(be, planner=planner, log=False, out=lambda s: None, confirm=lambda q: asked.append(q) or True).run(
        "message riley this a test and then tell me"
    )
    assert res.ok and len(asked) == 1 and be.actions.count(("press", "enter")) == 1, (res.message, be.actions)
    assert "never send it again" in planner.notes[1]


def test_shortcut_then_typing_waits_for_the_search_box():
    class Slow(FakeBackend):
        reads = 0

        def press(self, key):
            super().press(key)
            self.opened = True

        def snapshot(self, previous=None):
            if getattr(self, "opened", False):
                self.reads += 1
                if self.reads == 3:  # the switcher takes a moment to open
                    self.elements[0].focused = False
                    self.elements.append(Element("combo", "Quick switcher", bbox=(10, 600, 80, 30), focused=True))
            m = ScreenMap(
                "Fake",
                "Win",
                [Element(e.role, e.label, e.value, e.bbox, focused=e.focused) for e in self.elements],
                previous,
            )
            return m

    class P(FakePlanner):
        def next(self, screen, note=""):
            self.calls += 1
            if self.calls == 1:
                return [Step("press", key="cmd+k"), Step("type", text="Riley")], False, ""
            return [], True, "stop"

    be = Slow([Element("area", "Message #chat", bbox=(10, 10, 80, 30), focused=True)])
    Agent(be, planner=P(proof=""), log=False, out=lambda s: None, confirm=lambda q: True).run("find riley")
    assert ("type", "Quick switcher", "Riley") in be.actions


def test_typing_never_goes_to_a_link():
    from halojump.attempt import can_type

    assert not can_type(Element("link", "Learn more", web=True)) and can_type(Element("area", "Body"))


def _chat(mode, allow=True):
    be, asked, events = ChatBackend(), [], []
    a = Agent(be, planner=ChatPlanner(), log=False, out=lambda s: None, confirm=lambda q: asked.append(q) or allow)
    a.mode, a.on_event = mode, events.append
    return a.run("message riley this a test"), asked, events


def test_modes_change_how_much_it_asks():
    manual, ask, auto = _chat("manual"), _chat("ask"), _chat("auto")
    assert manual[0].ok and ask[0].ok and auto[0].ok
    assert (len(manual[1]), len(ask[1]), len(auto[1])) == (2, 1, 0)
    assert [e["text"] for e in ask[2] if "text" in e][:3] == [
        "Thinking",
        "Typing \u201cthis a test\u201d",
        "Pressing enter",
    ]


def test_full_auto_still_asks_about_money_and_deleting():
    for label in ("Buy now", "Delete chat", "Place order"):
        asked = []
        a = Agent(
            FakeBackend(els(("btn", label))),
            planner=None,
            log=False,
            out=lambda s: None,
            confirm=lambda q: asked.append(q) or False,
        )
        a.mode = "auto"
        assert not a.run(f"click {label}").ok and asked, label


def test_play_is_not_pressed_when_something_already_plays():
    m = ScreenMap(
        "Chrome",
        "YouTube",
        [
            Element("btn", "Pause (k)", bbox=(1, 1, 9, 9)),
            Element("btn", "Play (k)", bbox=(1, 20, 9, 9)),
            Element("btn", "Play Lord Knows", bbox=(1, 40, 9, 9)),
        ],
    )
    by = {e.label: e for e in m.elements}
    from halojump.attempt import would_pause as pause

    assert pause(Step("press", key="k"), None, m, "play fire noises") and pause(
        Step("click"), by["Play (k)"], m, "play fire noises"
    )
    assert not pause(Step("click"), by["Play Lord Knows"], m, "play lord knows")
    assert not pause(Step("press", key="k"), None, m, "pause it")


def test_a_page_with_a_running_clock_counts_as_settled():
    from halojump.backends.base import settled

    def page(clock, extra=0):
        return ScreenMap(
            "Chrome",
            "YouTube",
            [Element("link", f"Video {i}", bbox=(1, i * 9, 9, 9)) for i in range(60 + extra)]
            + [Element("text", clock, bbox=(1, 900, 9, 9))],
        )

    assert settled(page("0:01"), page("0:02")) and not settled(page("0:01"), page("0:01", extra=20))


def test_each_step_waits_for_its_moment_in_the_sentence():
    class P(ChatPlanner):
        def next(self, screen, note="", image=None, model=None):
            self.calls += 1
            if self.calls == 1:
                return (
                    [
                        Step("open", text="Discord"),
                        Step("type", target="Message @riley", text="this a test"),
                        Step("press", key="enter"),
                    ],
                    False,
                    "",
                )
            self.last_proof = "this a test"
            return [], True, "Sent."

    def needs(mode, allow=True):
        be, waits = ChatBackend(), []
        a = Agent(be, planner=P(), log=False, out=lambda s: None, confirm=lambda q: True)
        a.mode, a.named_apps = mode, lambda task: ["Discord"]
        a.hold = lambda need: waits.append(need) or allow
        return a.run("message riley on discord this a test"), waits, be

    assert needs("auto")[1] == [0, 1, 2]  # full auto: sending waits until they've finished
    assert needs("ask")[1] == [0, 1, 1]  # the card asks, so it can come up right away
    assert needs("manual")[1] == [1, 1, 1]
    res, _, be = needs("auto", allow=False)
    assert not res.ok and not be.actions


def test_a_lone_look_goes_straight_to_a_screenshot():
    class P(SearchOnlyPlanner):
        def next(self, screen, note="", image=None, model=None):
            self.calls += 1
            self.notes.append(image is not None)
            return ([Step("look")], False, "") if self.calls == 1 else ([], True, "can't")

    from halojump.backends.base import Shot

    be = FakeBackend(els(*[("btn", f"B{i}") for i in range(20)]))
    be.screenshot = lambda: Shot(b"x", 10, 10, (0, 0), 1.0)
    p = P()
    Agent(be, planner=p, log=False, out=lambda s: None, vision_model="v").run("find it")
    assert p.notes == [False, True]


class PlayerBackend(FakeBackend):
    """Like Spotify: a player bar with a plain Play that resumes the last song, and results with their own."""

    def __init__(self, results_after=0):
        super().__init__(
            [
                Element("combo", "What do you want to play?", bbox=(100, 10, 300, 30)),
                Element("text", "Marvins Room", bbox=(10, 900, 80, 20)),
                Element("btn", "Play", bbox=(400, 900, 30, 30)),
            ]
        )
        self.results_after, self.reads, self.searched = results_after, 0, False

    def type_text(self, el, text):
        super().type_text(el, text)
        self.searched = True

    def snapshot(self, previous=None):
        if self.searched:
            self.reads += 1
            if self.reads == self.results_after + 1:
                self.elements += [
                    Element("btn", "Play As It Was by Harry Styles", bbox=(100, 200, 30, 30)),
                    Element("btn", "Play Watermelon Sugar by Harry Styles", bbox=(100, 260, 30, 30)),
                ]
        return super().snapshot(previous)

    def click(self, el):
        self.actions.append(("click", el.label))
        if el.label.startswith("Play"):
            self.elements = [e for e in self.elements if e.label != "Play"] + [
                Element("btn", "Pause", bbox=(400, 900, 30, 30))
            ]
            if el.label != "Play":
                self.elements[1] = Element("text", el.label[5:], bbox=(10, 900, 80, 20))


class PlainPlay(SearchOnlyPlanner):
    """Asks for the plain Play button, as the real model did."""

    def next(self, screen, note="", image=None, model=None):
        self.calls += 1
        self.notes.append(note)
        if self.calls == 1:
            self.last_expect = "Pause"
            return (
                [Step("type", text="As It Was Harry Styles"), Step("press", key="enter"), Step("click", target="Play")],
                False,
                "",
            )
        self.last_expect, self.last_proof = "", "Pause"
        return [], True, "Playing."


def _play(be, planner, task="Can you play as it was by Harry Styles"):
    return Agent(be, planner=planner, log=False, out=lambda s: None, confirm=lambda q: True).run(task)


def test_plays_the_song_asked_for_not_the_last_one():
    for late in (0, 3):  # results may still be loading
        be = PlayerBackend(results_after=late)
        res = _play(be, PlainPlay())
        assert res.ok and be.actions[-1] == ("click", "Play As It Was by Harry Styles"), (late, be.actions)
        assert res.planner_calls == 1  # found the search box and the song without asking again


def test_another_song_playing_is_not_success():
    be = PlayerBackend(results_after=10**6)  # the results never show up
    res = _play(be, PlainPlay())
    assert not res.ok, res.message


def test_vague_requests_accept_any_item_that_was_picked():
    be = PlayerBackend()
    be.elements.append(Element("btn", "Pause", bbox=(400, 900, 30, 30)))
    evidence = Evidence("play something to put me in my feels")
    assert evidence.wrong_item("Pause", be.snapshot())  # only a plain Play was pressed: that's whatever was on before
    evidence.picked = ["Marvins Room"]
    assert not evidence.wrong_item("Pause", be.snapshot())


def test_a_late_answer_is_asked_again_and_the_first_reply_wins():
    import time as _t

    from halojump.planner import Planner

    p = Planner("https://openrouter.ai/api/v1", "openai/gpt-oss-120b:nitro", warm=False)
    p._firsts = [0.1]
    sent = []

    def run(stream, body):
        sent.append(body)
        _t.sleep(5 if len(sent) == 1 else 0.05)
        if not stream.abandoned:
            stream.put(Step("press", key="enter"))
        stream.finished.set()

    p._run = run
    p.start("x")
    t = _t.perf_counter()
    steps, done, _ = p.next("screen")
    assert steps.pop(0).key == "enter" and _t.perf_counter() - t < 1.5
    assert len(sent) == 2 and sent[1]["model"] == "openai/gpt-oss-120b" and sent[1]["provider"] == {"sort": "latency"}


def test_overheard_words_do_nothing_and_never_send_by_themselves():
    class Not(ChatPlanner):
        last_ignore = True

        def next(self, screen, note="", image=None, model=None):
            assert "always on" in note
            return [], True, ""

    be = ChatBackend()
    a = Agent(be, planner=Not(), log=False, out=lambda s: None)
    a.unsure = True
    res = a.run("so I told her we should go")
    assert res.ignored and not a.recent and not be.actions

    asked = []
    a = Agent(
        ChatBackend(), planner=ChatPlanner(), log=False, out=lambda s: None, confirm=lambda q: asked.append(q) or True
    )
    a.unsure, a.mode = True, "auto"
    assert a.run("message riley this a test").ok and not asked  # said in so many words: full auto just sends it
    a.backend, a.planner = ChatBackend(), ChatPlanner()
    assert a.run("riley should hear about the party").ok and len(asked) == 1  # nobody asked to send that


def test_a_spoken_correction_is_explained_and_checked():
    notes, asked = [], []

    class P(ChatPlanner):
        def next(self, screen, note="", image=None, model=None):
            notes.append(note)
            self.calls += 1
            return (
                [Step("type", target="Message @riley", text="this is a test I mean Riley"), Step("press", key="enter")],
                False,
                "",
            )

    a = Agent(ChatBackend(), planner=P(), log=False, out=lambda s: None, confirm=lambda q: asked.append(q) or False)
    a.mode = "auto"
    assert not a.run("message Peter this is a test I mean Riley").ok
    assert "corrected themselves" in notes[0] and len(asked) == 1


def test_a_named_app_is_opened_without_asking_the_model():
    class P(ChatPlanner):
        def next(self, screen, note="", image=None, model=None):
            self.notes.append(note)
            return super().next(screen, note)

    be, used, p = ChatBackend(), [], P()
    be.use_app = lambda name: used.append(name) or True
    a = Agent(be, planner=p, log=False, out=lambda s: None, confirm=lambda q: True)
    a.destination = lambda task: "Discord"
    assert a.run("message riley on discord this a test").ok
    assert used == ["Discord"] and "already open" in p.notes[0]
    a.mode, be2 = "manual", ChatBackend()
    be2.use_app = lambda name: used.append(name) or True
    a.backend, a.planner = be2, P()
    a.run("message riley on discord this a test")
    assert used == ["Discord"]  # manual: nothing happens without a yes


def test_a_dead_shortcut_never_puts_a_search_in_the_message_box():
    class P(ChatPlanner):
        def next(self, screen, note="", image=None, model=None):
            self.calls += 1
            self.notes.append(note)
            return (
                ([Step("press", key="ctrl+k"), Step("type", text="girl")], False, "")
                if self.calls == 1
                else ([], True, "can't")
            )

    be, p = ChatBackend(), P()
    be.elements[0].focused = True
    be.press = lambda key: be.actions.append(("press", key))
    snap = be.snapshot

    def with_focus(previous=None):
        m = snap(previous)
        m.elements[0].focused = True
        return m

    be.snapshot = with_focus
    Agent(be, planner=p, log=False, out=lambda s: None, confirm=lambda q: True).run("message girl on discord hello")
    assert not any(a[0] == "type" for a in be.actions) and "opened nothing" in p.notes[1]


def test_do_it_again_repeats_the_message_without_doubt():
    asked = []
    a = Agent(
        ChatBackend(), planner=ChatPlanner(), log=False, out=lambda s: None, confirm=lambda q: asked.append(q) or True
    )
    a.mode, a.unsure = "auto", True
    assert a.run("message riley this a test").ok
    a.backend, a.planner = ChatBackend(), ChatPlanner()
    assert a.run("do it again").ok and not asked


def test_a_busy_model_hands_over_to_a_backup():
    import httpx

    from halojump.planner import Planner, PlannerError

    asked, said = [], []

    def server(request):
        import json as _j

        model = _j.loads(request.content)["model"]
        asked.append(model)
        if model in busy:
            return httpx.Response(429, json={"error": {"message": "rate-limited upstream"}})
        return httpx.Response(
            200, json={"choices": [{"message": {"content": '{"steps":[{"op":"press","key":"enter"}]}'}}]}
        )

    p = Planner("https://openrouter.ai/api/v1", "picked/one", warm=False)
    p.client, p.hedge, p.notice = httpx.Client(transport=httpx.MockTransport(server)), False, said.append
    busy = {"picked/one"}
    p.start("x")
    steps, _, _ = p.next("screen")
    assert steps.pop(0).key == "enter" and asked == ["picked/one", "openai/gpt-oss-20b"] and "busy" in said[0]
    p.next("screen")
    assert asked[-1] == "openai/gpt-oss-20b" and len(asked) == 3  # doesn't bother the busy one again for a while
    p._resting = {}
    busy = {"picked/one", "openai/gpt-oss-20b", "openai/gpt-oss-120b", "anthropic/claude-haiku-5.5"}
    p.start("y")
    try:
        p.next("screen")
        assert False
    except PlannerError as exc:
        assert "busy right now" in str(exc) and "{" not in str(exc)


def test_a_model_that_never_answers_cannot_freeze_a_task():
    import time as _t

    from halojump.planner import Planner, PlannerError

    p = Planner("https://openrouter.ai/api/v1", "openai/gpt-oss-120b", warm=False)
    p.stuck_after, p.give_up_after, p._firsts = 0.8, 1.5, [0.1]
    asked = []

    def stuck(stream, body):
        asked.append(body["model"])
        if body["model"] == works:
            stream.put(Step("press", key="enter"))
            stream.finished.set()
        _t.sleep(5)

    p._run, works = stuck, "openai/gpt-oss-20b"
    p.start("x")
    t = _t.perf_counter()
    steps, _, _ = p.next("screen")
    assert steps.pop(0).key == "enter" and _t.perf_counter() - t < 1.4 and asked[-1] == works
    p._resting, works, p._thread = {}, "none", None
    p.start("y")
    t = _t.perf_counter()
    try:
        p.next("screen")
        assert False
    except PlannerError as exc:
        assert "isn't answering" in str(exc) and _t.perf_counter() - t < 2.5


class VideoSite(FakeBackend):
    """A results page that takes a moment to load, then a video that starts by itself."""

    def __init__(self):
        super().__init__(
            [
                Element("radio", "(10) Rain sounds from yesterday - YouTube", bbox=(5, 5, 90, 20)),
                Element("text", "Discord", bbox=(5, 60, 90, 20)),
            ]
        )
        self.reads = None

    def snapshot(self, previous=None):
        if self.reads is not None:
            self.reads += 1
            if self.reads == 4:
                self.elements[1:] = [
                    Element("btn", "Search", bbox=(5, 60, 90, 20), web=True),
                    Element("link", "Sponsored rain sounds app", bbox=(5, 90, 90, 20), web=True),
                    Element("link", "Relaxing Rain Sounds for Sleep 10 hours", bbox=(5, 120, 90, 20), web=True),
                ]
        m = ScreenMap(
            "Chrome", "Win", [Element(e.role, e.label, e.value, e.bbox, web=e.web) for e in self.elements], previous
        )
        return m

    def open(self, target):
        super().open(target)
        self.reads = 0

    def wait_for_change(self, before, timeout=1.5, interval=0.0, settle=0.0):
        from halojump.backends.base import Backend

        return Backend.wait_for_change(self, before, timeout, interval, settle)

    def click(self, el):
        self.actions.append(("click", el.label))
        self.elements.append(Element("btn", "Pause (k)", bbox=(5, 300, 30, 30), web=True))


def test_a_video_plays_with_one_model_call():
    class P(SearchOnlyPlanner):
        def next(self, screen, note="", image=None, model=None):
            self.calls += 1
            return (
                [
                    Step("open", text="https://www.youtube.com/results?search_query=rain+sounds"),
                    Step("click", target="Rain Sounds - 10 Hours"),
                ],
                False,
                "",
            )

    be = VideoSite()
    res = _play(be, P(), "Can you play some Rain Sounds on YouTube please")
    assert res.ok and res.planner_calls == 1, res.message
    assert be.actions[-1] == ("click", "Relaxing Rain Sounds for Sleep 10 hours")


def test_private_windows_only_when_asked():
    be = FakeBackend(els(("btn", "Compose")))
    a = Agent(be, planner=None, log=False, out=lambda s: None)
    for task, want in (
        ("play rain sounds on youtube", False),
        ("open youtube in incognito", True),
        ("do it on my main chrome account not an incognito browser", False),
    ):
        a.run("click Compose")
        be.private_ok = None
        a.planner = None
        a.run(task)
        assert be.private_ok is want, task
