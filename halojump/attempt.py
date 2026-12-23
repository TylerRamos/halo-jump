"""One attempt at a request: plan, act, check, and ask again until it's proven done or can't be.

Each step goes through the same stages: find the control, make sure it's allowed, do it, wait for the
screen to settle, and decide what comes next."""

from __future__ import annotations

import re
import time
from dataclasses import dataclass, field
from typing import TYPE_CHECKING
from urllib.parse import quote_plus

from . import guard, manage, system, think
from .evidence import TYPED_IN, WRONG_ITEM, pause_control
from .safety import (
    ASKS_TO_SEND,
    FOLLOWS,
    QUITS,
    changes_account_unasked,
    chord,
    is_chat_box,
    is_recipient,
    is_search,
    needs_yes,
    plainly_asked,
    risk_reason,
    send_doubt,
    sending_reason,
)
from .screenmap import Element, ScreenMap
from .shapes import tokens
from .steps import Step, instant
from .tiers import resolve
from .words import bare, clean_proof, covers, first_link, is_search_link, norm, words

if TYPE_CHECKING:
    from .agent import Agent

# Requests about what is on the screen right now, where the picture matters and not only the words.
LOOKS = re.compile(
    r"\b(?:(?:on|at) (?:my|the|this) screen|(?:am i|i'm|i am) looking at|"
    r"what(?:'s| is| does| do| are) (?:this|that|these)\b|"
    r"(?:explain|describe|summari[sz]e|translate|read|identify) (?:this|that|these)\b|"
    r"(?:this|that|these) (?:picture|image|photo|video|chart|graph|page|error|diagram|drawing)s?\b)",
    re.I,
)
FILES = re.compile(r"\b(finder|files?|folders?|trash|move|copy|delete|uninstall|rename|drag|select)\b", re.I)
SEND_BUTTON = re.compile(r"\b(send|post|reply|submit|publish)\b", re.I)
MORE_PARTS = re.compile(r"\b(and|then|also)\b", re.I)
AFTER_PLAYING = re.compile(r"\b(and|then|after|loop|volume|full ?screen)\b", re.I)
ENTER = ("enter", "return")
LINK = re.compile(
    r"^(?:https?://\S+|(?:[\w-]+\.)+[a-z]{2,}(?::\d+)?(?:/\S*)?|(?:localhost|\d+(?:\.\d+){3})(?::\d+)?(?:/\S*)?)$", re.I
)
ON_PURPOSE = re.compile(
    r"\b(twice|again|times|another|more|each|every|all|both|\d+)\b", re.I
)  # asked to repeat something
COUNT = "zero one two three four five six seven eight nine ten eleven twelve".split()
LOOKED_UP = re.compile(r"[$€£¥]|\b(price|cost|find|look up|how much|check the)\b", re.I)
PUT_AWAY = re.compile(r"(?:no,? )?(close|shut|quit|exit|hide|minimi[sz]e)\b", re.I)
SEVERAL = re.compile(r"\b(?:all|every|everything|both|each|tabs|windows|apps|two|three|others?|without)\b", re.I)
PICKS = re.compile(r"(?:select|choose|pick|tap(?: on)?|press on|click(?: on)?)\s+(?:the\s+)?(.+)$", re.I)
GO_BACK = re.compile(
    r"(?:(?:i can|can i|you can) )?(?:go )?back(?: (?:one|a) page| to the (?:last|previous) (?:page|screen))?", re.I
)
PAGING = re.compile(
    r"\b(next|previous|more|back|forward|skip|increase|decrease|add|plus|minus|up|down)\b|^[+−-]$", re.I
)
NUMBER = re.compile(r"\d[\d.,]*")
STOPPED = "Stopped by you."
LONGEST_MESSAGE = 1900  # characters; Discord's limit is 2,000
# Ceilings in seconds. It moves on the moment the screen changes and settles.
SETTLE = {"open": 3.0, "click": 0.8, "press": 0.6, "wait": 0.8, "note": 0.0, "set": 0.0}


def _amount(number: str) -> str:
    """1,200.00 and 1200 are the same amount."""
    return re.sub(r"\.0+$", "", number.strip(".,").replace(",", ""))


def can_type(el: Element) -> bool:
    """Would typed text go into this? Web editors can show up as plain text, but never as a link or button."""
    return el.role in {"field", "area", "combo", "secret"} or (
        el.web and el.role not in {"btn", "link", "menu", "check", "radio", "tab", "item", "head", "slider"}
    )


def would_pause(step: Step, el: Element | None, screen: ScreenMap | None, task: str) -> bool:
    """Would this play/pause toggle stop something that's playing, when the task is to play?"""
    asked = words(task)
    if screen is None or "play" not in asked or asked & {"pause", "stop"}:
        return False
    if step.op == "click":
        toggle = el is not None and bare(el.label) == "play"
    else:
        focus = screen.focused()
        toggle = step.op == "press" and step.key.lower() in ("space", "k") and (focus is None or not can_type(focus))
    return bool(toggle) and pause_control(screen) is not None


@dataclass
class StepRecord:
    step: str
    tier: str
    element: str
    resolve_ms: float
    act_ms: float
    settle_ms: float
    plan_ms: float
    changed: bool
    ok: bool
    error: str = ""


@dataclass
class RunResult:
    ok: bool
    message: str
    records: list[StepRecord] = field(default_factory=list)
    total_ms: float = 0.0
    planner_calls: int = 0
    ignored: bool = False  # overheard, not a request


@dataclass
class Found:
    """The control a step means, and how it was found."""

    step: Step
    el: Element | None = None
    tier: str = "-"
    candidates: list[Element] = field(default_factory=list)
    ms: float = 0.0


class Attempt:
    def __init__(self, agent: Agent, task: str):
        self.agent, self.task = agent, task
        self.backend, self.planner, self.evidence, self.out = agent.backend, agent.planner, agent.evidence, agent.out
        self.result = RunResult(False, "")
        self.over = False
        self.steps = []  # still to do; may be a stream that is still arriving
        self.executed: list[Step] = []
        self.history: list[tuple[str, tuple | None]] = []  # (step, screen before it), to notice going in circles
        self.screen: ScreenMap | None = None
        self.shown: ScreenMap | None = None  # the screen the planner saw last, so only changes are sent
        self.planned = False
        self.replay_proof = ""  # set while repeating steps that worked before
        self.plan_ms = 0.0
        self.count = self.failures = self.corrections_typed = 0
        self.since: list[str] = []  # steps that ran since the planner last answered
        self.filled: list[tuple[str, str, str]] = []  # what was typed and ticked since a button was last pressed
        self.pressed: set[tuple] = set()  # buttons pressed, with what had been filled in
        self.repeats = 0
        self.no_such_app = ""
        self.prior: ScreenMap | None = None  # the screen just before the last step
        self.first = ""  # what the planner should be told with its first question, while a page opens
        self.clicked_at: dict[str, float] = {}  # and when, by name
        self.clicked: dict[str, int] = {}  # how often each control was clicked
        self.unchosen = ("", "")  # a list that kept its old value, and the option it should have
        self.read: list[str] = []  # the text of the screens so far
        self.doubted: set[str] = set()  # values that looked made up, questioned once
        self.fresh_answer = False  # is the next step the first one of an answer?
        self.typed_in: Element | None = None  # the box last typed into, until something is clicked or opened
        self.typed_text = ""
        self.last_id = ""  # the element last acted on
        self.just_sent: tuple[str, str] | None = None
        self.unseen = False  # the last action's effect hasn't shown up on screen yet
        self.opened = self.searched = False  # what the last real action was
        self.seen_at_start = ""  # to tell a replay's result from what was there already
        self.drifted = False  # a replay didn't get there, and the planner took over
        self.search_steps = 0  # how many steps it took to submit a search on a website

    # ---------------------------------------------------------------- the whole attempt
    def run(self) -> RunResult:
        start = time.perf_counter()
        if self._begin():
            while self.steps and self.count < self.agent.max_steps and not self.over:
                if self.agent.stopped():
                    self._end(STOPPED)
                    break
                self.count += 1
                self._take(self.steps.pop(0))
            if not self.over and not self.result.message:
                self.result.message = (
                    f"Stopped after {self.agent.max_steps} steps."
                    if self.count >= self.agent.max_steps
                    else "The planner returned no steps and didn't say it was done."
                )
            self._learn()
        self.result.planner_calls += self.agent.extra_calls
        self.agent.extra_calls = 0
        self.result.total_ms = (time.perf_counter() - start) * 1000
        return self.result

    def _end(self, message: str, ok: bool = False, proof: str = "") -> None:
        self.over = True
        self.result.ok, self.result.message = ok, message
        if proof:
            self.agent.proof = proof

    def _went_cleanly(self) -> bool:
        """Only a straight run is worth repeating. One with a detour would repeat the detour too."""
        typed = [s.text for s in self.executed if s.op == "type"]
        return not self.drifted and all(r.ok for r in self.result.records) and len(typed) == len(set(typed))

    def _learn(self) -> None:
        memory, proof = self.agent.memory, self.agent.proof
        if memory is not None and self.drifted:
            memory.forget(self.task, shortcuts=False)
        elif (
            memory is not None
            and self._went_cleanly()
            and self.result.ok
            and proof
            and self.executed
            and not self.evidence.changed
            and (self.result.planner_calls or self.agent.extra_calls or self.replay_proof)
        ):
            memory.put(self.task, self.executed, proof)

    # ---------------------------------------------------------------- the first steps
    def _begin(self) -> bool:
        """Work out the first steps, the cheapest way that will do. False if there's nothing to run."""
        control = system.instant(self.task)
        if control is None and self.backend.manages_windows:
            control = manage.parse(self.task, self.agent._try(self.backend.running_apps) or [])
        steps = [Step("set", target=control[0], text=control[1])] if control else instant(self.task)
        saved = self.agent.memory.get(self.task) if steps is None and self.planner and self.agent.memory else None
        if saved:
            steps, self.replay_proof = saved
            self.out("  ⚡ knows how to do this already (no model)")
        elif steps is not None:
            self.out("  ⚡ instant command (no model)")
        if steps is None:
            return self._begin_planned()
        self.steps = steps
        if any(s.op == "click" or (s.op == "type" and s.target) for s in steps):
            self.screen = self.backend.snapshot()
        self.seen_at_start = self.screen.plain if self.replay_proof and self.screen else ""
        return True

    def _begin_planned(self) -> bool:
        if self.planner is None:
            self.result.message = "That needs a model. Pick one in Settings, or set HALO_MODEL (see the README)."
            return False
        app = self._go_to_named_app()
        self.planned = self.fresh_answer = True
        self.screen = self.backend.snapshot()
        for name in self.agent.named(self.task):
            self.agent.warm(name)
        self.evidence.watch(self.screen)
        self.planner.start(self.task)
        self.out(f"  … planning ({len(self.screen)} elements on screen)")
        note = self.agent.first_note(self.task)
        if self.agent.hold is not None or self.agent.unsure:
            heard = [
                f'"{a}" may be {b}'
                for a, b in manage.misheard(self.task, self.agent._try(self.backend.running_apps) or [])
            ]
            note += "\n\nThis was spoken, so a word may have been heard wrong. Go by what makes sense." + (
                f" {'; '.join(heard)}." if heard else ""
            )
        if self.no_such_app:
            note = f'No app is called "{self.no_such_app}". It may be a website, or a word heard wrong.\n\n{note}'
        if app:
            self.executed = [Step("open", text=app)]
            note = f"{app} is already open and in front. Start with what to do in it.\n\n{note}"
        elif self.screen.app and not self.agent.named(self.task):
            note = (
                f"{self.screen.app} is in front only because the user was last using it. If the task isn't about what's on "
                'this screen, your first step must be "open" with the right app, settings page or URL. Never look for an '
                f"app by clicking around.\n\n{note}"
            )
        link = first_link(self.task)
        if (pick := self._pick_on_screen()) is not None:
            self.planned, self.steps = False, [pick]
            self.out("  ⚡ it's on the screen (no model)")
            return True
        if PICKS.match(self._bare_task()):
            note = f"They want something that is on this screen. Look for it here first, and don't open another app.\n\n{note}"
        if link and not self.agent.unsure and self.agent.mode != "manual" and not self.screen.shows(link):
            # They said which page. Open it now, so the first plan is made from what's really on it.
            self.first, self.steps = note, [Step("open", text=link)]
            return True
        if LOOKS.search(self.task):
            self.agent.force_vision = (
                True  # it's about what they're looking at: send the picture with the first question
            )
        self._ask(note, whole_screen=True)
        if self.over and self.agent.unsure and getattr(self.planner, "last_ignore", False):
            self.result.ignored, self.result.ok = True, False
        return not self.over

    def _put_away(self, step: Step, el: Element | None) -> str:
        """Asked to close or minimize one thing, and it has gone: that's all there was to do. "" if not."""
        said = re.sub(r"^go ahead and ", "", self._bare_task(), flags=re.I)
        verb = PUT_AWAY.match(said)
        if verb is None or self.agent.brief or MORE_PARTS.search(said) or SEVERAL.search(said):
            return ""
        by_key = step.op == "press" and chord(step.key) in ({"cmd", "w"}, {"cmd", "q"}, {"cmd", "m"}, {"cmd", "h"})
        by_click = (
            step.op == "click"
            and el is not None
            and re.match(r"(?:close|minimi[sz]e|quit|hide)\b", el.label.strip(), re.I)
        )
        was, now = self.prior, self.screen
        if not (by_key or by_click) or was is None or now is None or (now.app, now.window) == (was.app, was.window):
            return ""
        if now.app == was.app and any(bare(e.label) in ("cancel", "don't save", "dont save") for e in now.actionable()):
            return ""  # it's asking about unsaved work
        done = {"close": "Closed", "shut": "Closed", "quit": "Quit", "exit": "Quit", "hide": "Hid"}.get(
            verb[1].lower(), "Minimized"
        )
        return f"{done} {was.app if now.app != was.app else was.window or was.app}."

    def _bare_task(self) -> str:
        return " ".join(tokens(self.task)).strip(" .!?")

    def _pick_on_screen(self) -> Step | None:
        """ "Select Robin Lee" with Robin Lee in view, or "go back" with a Back button, needs no thinking."""
        said = self._bare_task()
        if GO_BACK.fullmatch(said):
            back = [e for e in self.screen.actionable() if bare(e.label) in ("back", "go back")]
            return Step("click", target=back[0].label, element_id=back[0].id) if len(back) == 1 else None
        m = PICKS.match(said)
        if m is None or len(m[1].split()) > 6 or MORE_PARTS.search(said) or "," in said:
            return None
        found = resolve(m[1], self.screen.elements)
        return (
            Step("click", target=found.element.label, element_id=found.element.id)
            if found.element is not None
            else None
        )

    def _go_to_named_app(self) -> str:
        """They said which app: go there now, so the first question is about the right screen."""
        if self.agent.destination is None or self.agent.mode == "manual":
            return ""
        app = self.agent.destination(self.task)
        if app:
            self.agent.event(type="doing", text=f"Opening {app}")
        return app if app and self.backend.use_app(app) else ""

    def _ask(self, note: str, whole_screen: bool = False) -> None:
        """Get the next steps from the planner, or finish if it's done."""
        if self.screen is not None and self.screen.page_missing:
            # The browser is still building the page. A moment's wait beats a screenshot and a slower model.
            self.screen = self.backend.wait_until(lambda m: not m.page_missing, timeout=2.0, previous=self.screen)
        if self.first:
            note, self.first, whole_screen = f"{note}\n\n{self.first}".strip(), "", True
        if self.since:
            ran = "; ".join(self.since[-12:])
            note = f"These steps ran since your last answer, in order: {ran}. Don't repeat them.\n{note}".strip()
            self.since = []
        if self.screen is not None:
            self.read = [*self.read[-19:], self.screen.plain]
        self.steps, done, say = self.agent.ask(self.screen, None if whole_screen else self.shown, note)
        self.shown, self.plan_ms = self.screen, self.planner.last_ms
        self.result.planner_calls += 1
        if done:
            self._end(say or ("Done." if self.agent.done_ok else "Nothing to do."), ok=self.agent.done_ok)

    # ---------------------------------------------------------------- one step
    def _take(self, step: Step) -> None:
        if step.op == "note" and self.planned and self._cant_know():
            return self._read_first()
        if step.op == "press" and self.planned and self._is_search_box() and chord(step.key) == {"cmd", "enter"}:
            step.key = "enter"  # that shortcut sends messages. One line, like a search, just wants Enter
        if step.op == "press" and self.planned and self._sends_nothing(step):
            return self._refuse_empty_send(step)
        if step.op in ("look", "wait") and self.planned and not self.unseen and self.steps:
            return  # more steps follow and nothing is pending: there's nothing to wait for
        if step.op == "write" and self.planner is not None:
            step = self._compose(step)
            if step is None:
                return
        if self._is_the_correction_itself(step):
            return self._explain_correction()
        found = self._as_link(self._find(step))
        step, el = found.step, found.el
        if step.op == "click" and step.x is not None and self.agent.shot is None:
            return self._refuse_blind_click(step)
        if el is None and (step.op == "type" or step.op == "click" and step.x is None):
            return self._not_found(found)
        if step.op == "type" and is_chat_box(el):
            if len(step.text) > LONGEST_MESSAGE:
                self._split(step, el)
            if (norm(step.text), norm(el.label)) in self.evidence.sent:
                # Whatever the model thinks it can't see, this went out already. Never send it again.
                self.out(f'  ✔ already sent to "{el.label[:60]}" · not sending it twice')
                return self._end(f'Sent "{step.text[:80]}".', ok=True)
        self._notice_draft(step)
        if self.planned and would_pause(step, el, self.screen, self.task):
            self.out("  ↺ already playing · left the play button alone")
            return self._ask(
                "Something is already playing (a Pause control is showing), so pressing play/pause would have "
                "stopped it, and it was skipped. If the right thing is playing, finish with the Pause control as "
                "proof. If not, start the right item itself."
            )
        if step.op == "type" and self.planned and is_chat_box(el) and self._is_a_name(step.text):
            return self._refuse_name_as_message(step, el)
        if problem := self._made_up(step, el):
            return self._refuse_made_up(problem)
        if (
            step.op == "click"
            and self.planned
            and el is not None
            and changes_account_unasked(el.label, self._asked_for())
        ):
            return self._refuse_unasked(el)
        if step.op == "click" and (problem := self._wrong_choice(el)):
            return self._refuse_wrong_choice(el, problem)
        if step.op == "click" and self._already_pressed(el):
            return self._refuse_repeat(el)
        if step.op == "click" and self.planned and el is not None and self._still_reacting(el):
            return None
        if self._allowed(step, el):
            self._perform(found)

    def _cant_know(self) -> bool:
        """Is this fact from before its page was seen? Opened in this same answer, or not opened at all."""
        links = self.evidence.links
        return any(s.startswith("open ") for s in self.since) or (
            bool(links) and not self.evidence.opened and not (self.screen is not None and self.screen.shows(links[0]))
        )

    def _read_first(self) -> None:
        """A fact noted in the same answer that opened its page was made up: the page hadn't been seen yet."""
        self.out("  ↺ noted something from a page it hasn't read yet · reading it first")
        self.steps.clear()
        self._ask(
            "You wrote down a fact, and planned what to do with it, before seeing the page it should come from. That was a "
            "guess, so it was skipped. Read the real value from the right page: this one, if it's open."
        )

    def _is_search_box(self) -> bool:
        box = self.typed_in
        return box is not None and box.role in ("field", "combo") and not is_chat_box(box) and not box.is_address_bar

    def _sends_nothing(self, step: Step) -> bool:
        """Cmd+Enter with nothing written is a guess at how to finish, not something to bother the user with."""
        box = self.screen.focused() if self.screen is not None else None
        return (
            chord(step.key) in ({"cmd", "enter"}, {"ctrl", "enter"})
            and self.typed_in is None
            and not (box is not None and can_type(box) and box.value)
        )

    def _refuse_empty_send(self, step: Step) -> None:
        self.out(f"  ↺ {step.key} with nothing written · skipped")
        self.steps.clear()
        self.failures += 1
        if self.failures > 3:
            return self._end("Couldn't work out how to finish that.")
        self._ask(f"Nothing has been typed, so {step.key} would send nothing and was skipped. Use the controls by id.")

    def _as_link(self, found: Found) -> Found:
        """Typing an address and pressing Enter is slower than opening it, and can end up in the wrong box."""
        step, el = found.step, found.el
        if step.op != "type" or el is None or not el.is_address_bar or not LINK.match(step.text.strip()):
            return found
        if self.steps and self.steps[0].op == "press" and self.steps[0].key.lower() in ENTER:
            self.steps.pop(0)
        link = step.text.strip()
        if "://" not in link:
            local = re.match(r"localhost|\d+(?:\.\d+){3}", link)
            link = f"{'http' if local else 'https'}://{link}"
        return Found(Step("open", text=link), ms=found.ms)

    def _still_reacting(self, el: Element) -> bool:
        """Clicked a moment ago and about to be clicked again: apps take a while to fade a window out or start a song.
        Give the first click its chance. True if it turns out to have worked."""
        name = norm(el.label)
        when = self.clicked_at.get(name)
        if not name or when is None or time.monotonic() - when > 4.0 or PAGING.search(el.label) or el.role in TYPED_IN:
            return False
        before = self.screen

        def gone(m: ScreenMap) -> bool:
            return m.app != before.app or not any(norm(e.label) == name for e in m.actionable())

        now = self.backend.wait_until(gone, timeout=1.2, previous=before)
        if not gone(now):
            return False
        self.screen = now
        self.out(f'  ↺ the first click on "{el.label[:40]}" had worked · not clicking it again')
        self.steps.clear()
        self._ask(
            f'Your earlier click on "{el.label[:60]}" worked after all, just slowly, so it was not clicked again.'
        )
        return True

    def _already_pressed(self, el: Element | None) -> bool:
        """The same button, after filling in the same things? That form went out already."""
        if el is None or el.role != "btn" or not self.filled or ON_PURPOSE.search(self._words_only(self.task)):
            return False
        return (norm(el.label), frozenset(self.filled)) in self.pressed

    @staticmethod
    def _words_only(task: str) -> str:
        return re.sub(r"https?://\S+|\S*\d\S*[a-z]\S*|[a-z]\S*\d\S*", " ", task, flags=re.I)

    def _refuse_repeat(self, el: Element) -> None:
        self.out(f'  ↺ "{el.label[:40]}" was already pressed with the same things filled in · not doing it twice')
        self.steps.clear()
        self.repeats += 1
        self.filled = []
        if self.repeats >= 2:
            return self._end(
                f"I pressed \"{el.label[:40]}\" once and couldn't confirm it worked, so I didn't press it again."
            )
        self._ask(
            f'You already filled in the same things and pressed "{el.label[:60]}" in this task, and the page changed. Doing it '
            "again would submit it twice, so it was skipped. If the screen shows it worked, finish with that text as proof. "
            "If something is really wrong, change what you fill in."
        )

    def _compose(self, step: Step) -> Step | None:
        """Longer text is written by a stronger model, once the request is known to be complete."""
        if self.agent.hold is not None and not self.agent.hold(1):
            return self._end(STOPPED)
        self.agent.event(type="doing", text=f"Writing {step.text[:60]}")
        text = think.compose(
            step.text, self.agent.whole or self.task, self.planner, self.agent.thinker, self.agent.notes
        )
        if not text:
            return self._end("Couldn't write that text in full, so nothing was typed. Try again.")
        self.out(f"  ✓ wrote {len(text.split())} words")
        self.agent.composed[text] = step.text
        return Step("type", target=step.target, text=text, element_id=step.element_id)

    def _is_the_correction_itself(self, step: Step) -> bool:
        said = words(self.task)
        return self.agent.fixing and step.op == "type" and len(said) >= 4 and covers(step.text, said) >= 0.8

    def _explain_correction(self) -> None:
        self.out("  ↺ that's a correction, not a message")
        self.corrections_typed += 1
        if self.corrections_typed > 2:
            return self._end("I'm not sure what to change. Say the whole request again.")
        self._ask(
            f'"{self.task}" is what the user said to YOU about your last attempt. Never type it. Do what they want '
            'instead: if they want longer or complete text, use "write" and describe it in full.',
            whole_screen=True,
        )

    # ---------------------------------------------------------------- finding the control
    def _find(self, step: Step) -> Found:
        start = time.perf_counter()
        if self.unseen and self.opened and step.op in ("click", "type"):
            # The page is still loading. Until it shows up there's nothing to look for.
            self.screen = self.backend.wait_for_change(self.screen, timeout=4.0)
            self.unseen = False
        found = Found(step)
        if step.op == "click" and step.x is not None:
            found.tier = "vision" if self.agent.shot is not None else "none"
        elif step.op == "type" and not (step.target or step.element_id) and not self._left_search_box():
            found.tier = "none"
        elif step.op in ("click", "type"):
            found = self._look_up(step)
            if step.op == "click":
                found = self._open_instead(found)
            if found.el is None and found.step.op == step.op:
                found = self._wait_for(found.step)
            if step.op == "click" and self.planned:
                self._prefer_named_item(found)
            self._last_resort(found)
        found.ms = (time.perf_counter() - start) * 1000
        return found

    def _search_box(self, screen: ScreenMap | None) -> Element | None:
        """The box that was just searched in, if the cursor is still there after pressing Enter."""
        if screen is None or len(self.executed) < 2 or not self.evidence.typed:
            return None
        typing, enter = self.executed[-2:]
        last, box = self.evidence.typed[-1], screen.focused()
        searched = typing.op == "type" and enter.op == "press" and enter.key.lower() in ENTER and not last.chat
        fits = box is not None and (box.role in ("field", "combo") or is_search(box))
        return box if searched and fits and box.id == last.id else None

    def _left_search_box(self) -> bool:
        """Text meant for whatever a search opens must not land in the search itself. Results can be slower than
        Enter, so give them a moment, and press it once more if there's a list of suggestions to pick from."""
        for again in (False, True):
            box = self._search_box(self.screen)
            if box is None:
                return True
            if again:
                if box.role != "combo" or risk_reason(Step("press", key="enter"), box):
                    return False
                self.out("  ↺ the search hadn't opened anything yet · pressing Enter again")
                self.agent.act(Step("press", key="enter"), None)
            self.screen = self.backend.wait_until(
                lambda m: self._search_box(m) is None, timeout=1.5, previous=self.screen, quiet=0.4
            )
        return self._search_box(self.screen) is None

    def _look_up(self, step: Step) -> Found:
        if step.element_id:
            el = self.screen.by_id.get(step.element_id)
            if self.planned and self.shown is not None and self.shown.app != self.screen.app:
                el = None  # another app came forward. Its "Close" button is not the one that was meant
            if step.op == "type" and self._wrong_bar(step, el):
                el = None
            if el is not None and step.op == "type" and not can_type(el):
                el = None  # a heading or a button: the words would go wherever the cursor happens to be
            return Found(step, el, "planner" if el else "none")
        if step.about:
            el = self.evidence.closest(step.target, self.screen)
            return Found(step, el, "closest" if el else "none")
        if step.target:
            r = resolve(step.target, self.screen.elements, want_text_input=step.op == "type")
            return Found(step, r.element, r.tier, r.candidates)
        el = self._box_just_clicked()
        if el is None:
            el = self.screen.focused() if self.screen is not None else self.backend.focused_element()
        # Focus isn't on a text box? Don't type into the unknown.
        return Found(step, el, "focused") if self._takes_text(el) else Found(step, tier="none")

    def _wrong_bar(self, step: Step, el: Element | None) -> bool:
        """Filling in a page that was opened for this, but aiming at the browser's address bar."""
        return (
            el is not None
            and el.is_address_bar
            and bool(self.evidence.opened)
            and not LINK.match(step.text.strip())
            and any(e.web and can_type(e) for e in self.screen.controls())
        )

    def _takes_text(self, el: Element | None) -> bool:
        """May text with no box named go here? A browser's cursor rests in the address bar after a page opens, and
        what's typed there goes to a search engine. So only if the step before was about that bar."""
        if el is None or not can_type(el):
            return False
        if not el.is_address_bar:
            return True
        last = next((s for s in reversed(self.executed) if s.op not in ("look", "wait", "note")), None)
        if last is None:
            return True
        if last.op == "press":
            keys = chord(last.key)
            return bool(keys & {"cmd", "ctrl"}) and bool(keys & {"l", "t", "k", "n"})
        if last.op == "click":
            return self.last_id == el.id
        return last.op == "open" and not LINK.match(last.text.strip())

    def _box_just_clicked(self) -> Element | None:
        """ "Click Name, type Sam" means into Name, wherever the cursor really is."""
        if self.screen is None or not self.executed or self.executed[-1].op != "click":
            return None
        el = self.screen.by_id.get(self.last_id)
        return el if el is not None and el.role in ("field", "area", "combo", "secret") else None

    def _open_instead(self, found: Found) -> Found:
        """ "Click Spotify" with no Spotify in sight means the app. Open it rather than hunt for its icon."""
        step, screen = found.step, self.screen
        if (
            not self.planned
            or not step.target
            or (found.el is not None and (screen.app != "Finder" or FILES.search(self.task)))
        ):
            return found
        app = next((a for a in self.agent.named(step.target) if norm(a) == norm(step.target)), "")
        if not app or norm(app) == norm(screen.app):
            return found
        self.out(f"  ↺ {app} is an app on this computer · opening it instead of looking for it")
        return Found(Step("open", text=app))

    def _wait_for(self, step: Step) -> Found:
        """Not there yet? Re-read until it shows up, or until the screen has gone quiet without it."""
        if step.target or step.element_id:
            self.screen = self.backend.wait_until(
                lambda m: self._is_on(m, step), timeout=3.0, previous=self.screen, quiet=0.5 if self.opened else 0.3
            )
            return self._look_up(step)

        def focused_box(m: ScreenMap) -> Element | None:
            f = m.focused()
            return f if self._takes_text(f) else None

        def only_box(m: ScreenMap | None) -> Element | None:
            boxes = [e for e in m.controls() if e.role in ("field", "combo") and not e.is_address_bar] if m else []
            return boxes[0] if len(boxes) == 1 and not is_chat_box(boxes[0]) else None

        el = only_box(self.screen)
        if el is None:
            self.screen = self.backend.wait_until(
                lambda m: focused_box(m) or only_box(m), timeout=1.5, previous=self.screen, quiet=0.5
            )
            el = focused_box(self.screen) or only_box(self.screen)
        return Found(step, el, "focused" if el is not None else "none")

    def _is_on(self, screen: ScreenMap, step: Step) -> bool:
        if step.element_id:
            return step.element_id in screen.by_id
        if step.about:
            return self.evidence.closest(step.target, screen) is not None
        return resolve(step.target, screen.elements, want_text_input=step.op == "type").element is not None

    def _prefer_named_item(self, found: Found) -> None:
        el = found.el
        if el is None:
            return
        better = self.evidence.better_match(el, self.screen)
        if better is None and self.evidence.typed and bare(el.label) == "play" and self.evidence.subject:
            # Results are probably still loading; the plain button would play something else.
            self.screen = self.backend.wait_until(
                lambda m: self.evidence.better_match(el, m) is not None, timeout=2.5, previous=self.screen, quiet=0.9
            )
            better = self.evidence.better_match(el, self.screen)
            if better is None and not self.evidence.picked:
                found.el, found.tier = None, "none"  # better to look again than to start whatever was on last
                return
        if better is not None:
            self.out(f'  ↺ "{better.label[:60]}" matches the request better than "{el.label[:30]}"')
            found.el = better
            found.step.target, found.step.element_id = better.label, better.id

    def _last_resort(self, found: Found) -> None:
        step, el = found.step, found.el
        if (
            self.replay_proof
            and step.op == "type"
            and el is not None
            and is_chat_box(el)
            and step.target
            and norm(el.label) != norm(step.target)
        ):
            found.el = None  # another chat is open than the one these steps were learned in
        elif (
            el is None
            and step.op == "click"
            and step.target
            and (self.planned or step.about)
            and self.screen is not None
        ):
            found.el = self.evidence.closest(step.target, self.screen)
            if found.el is not None:
                found.tier = "closest"
                self.out(f'  ↺ closest match on the page: "{found.el.label[:60]}"')

    def _refuse_blind_click(self, step: Step) -> None:
        """A position without a screenshot is a guess. Let the planner look first."""
        self.out(f"  ↺ {step.describe()}  [skipped: no screenshot to aim at]")
        self.agent.force_vision = self.agent.vision_model is not None
        self._ask(
            "You gave a click position, but no screenshot was attached, so it was skipped. "
            + (
                "A screenshot is attached now: use it, or use ids."
                if self.agent.force_vision
                else "Screenshots are unavailable: use element ids or keyboard shortcuts."
            )
        )

    def _not_found(self, found: Found) -> None:
        step = found.step
        what = step.target or (f"#{step.element_id}" if step.element_id else "a focused text box")
        if step.element_id and step.element_id in self.screen.by_id:
            what = f"a text box at #{step.element_id}"
        self._record(found, 0, 0, changed=False, error=f"could not find {what}")
        self.out(f"  ✗ {step.describe()}  [not found]")
        if self.planner is None or self.failures >= 3:
            return self._end(f'Could not find "{what}" on screen.')
        self.failures += 1
        if not self.planned:
            self.planner.start(self.task)
            self.drifted = bool(self.replay_proof)
            self.planned, self.replay_proof = True, ""
        if box := self._search_box(self.screen):
            return self._ask(
                f'The cursor is still in the search box "{box.label}", so nothing was typed. Open the right result by id '
                "first, then type into the box it opens."
            )
        lists = [e.label[:40] for e in self.screen.elements if e.role == "menu" and e.web and e.value][:3]
        inside = f" It may be an option inside a closed list ({', '.join(lists)}): open that first." if lists else ""
        self._ask(f'I could not find "{what}" on screen. Pick an element by id from the screen.{inside}')

    # ---------------------------------------------------------------- is it allowed?
    def _split(self, step: Step, box: Element) -> None:
        """A message over the limit goes out in parts, allowed once for all of them."""
        first, *rest = think.pieces(step.text)
        about = self.agent.composed.get(step.text, "")
        step.text, later = first, list(self.steps)
        if not later or later[0].op != "press":
            later.insert(0, Step("press", key="enter"))
        parts = []
        for text in rest:
            parts += [Step("press", key="enter", series=bool(parts)), Step("type", target=box.label, text=text)]
        later[0].series = bool(parts)
        self.steps = parts + later
        for text in (first, *rest):
            self.agent.composed[text] = about
        self.out(f"  ✓ long message, sending it in {1 + len(rest)} parts")

    def _notice_draft(self, step: Step) -> None:
        """Enter would also send a draft that was in the box before we got here."""
        box = self.screen.focused() if self.screen is not None else None
        if step.op == "press" and self.typed_in is None and is_chat_box(box) and box.value:
            self.typed_in, self.typed_text = box, box.value

    def _asked_for(self) -> str:
        """Everything the user said that this message could have come from."""
        a = self.agent
        before = (
            a.recent[-1:] if a.fixing or FOLLOWS.search(self.task) else []
        )  # "do it again" means the request before
        return " ".join([self.task, a.whole] + [r[0] for r in before])

    def _asked_to_quit(self) -> bool:
        """ "Close Spotify" with Spotify in front. Not "close the chat", which would take the whole app with it."""
        app = words(self.screen.app) - {"google", "microsoft", "app"} if self.screen is not None else set()
        return bool(QUITS.search(self.task) and app & words(self.task))

    def _asked_to_send(self, text: str) -> bool:
        return plainly_asked(self._asked_for(), self.agent.composed.get(text) or text)

    def _allowed(self, step: Step, el: Element | None) -> bool:
        a, box = self.agent, self.typed_in
        sending = sending_reason(step, el, box, self.typed_text)
        limit = guard.check(
            step,
            el,
            self.screen,
            app="" if self.screen is not None or step.op not in ("type", "press") else self.backend.current_app(),
            typed=self.typed_text,
            asked=self._asked_for(),
            asked_to_send=bool(ASKS_TO_SEND.search(self._asked_for())),
            sends=bool(sending) and not step.series,
            already_sent=len(self.evidence.sent),
        )
        if limit.blocked and self.planned and guard.is_wrong_box(limit, step, self._asked_for()) and self.failures < 3:
            self.out("  ↺ that's a password box, and this isn't about signing in · looking again")
            self.failures += 1
            self.steps.clear()
            self._ask(
                "That box is for a password, so nothing was typed. The request isn't about signing in, so you may be on the "
                "wrong page or in the wrong box."
            )
            return False
        if limit.blocked:
            self.out(f"  ⛔ won't {limit.blocked[:120]}")
            self._end(f"I won't {limit.blocked}.")
            return False
        risk = limit.ask or risk_reason(step, el, asked_to_quit=self._asked_to_quit()) or sending
        # A page that talks to assistants may have talked the model into this. Take nothing on trust.
        mode = "ask" if a.mode == "auto" and a.wary else a.mode
        if mode == "auto" and risk:  # full auto is for clear requests; anything else is worth a glance
            doubt = box is not None and send_doubt(
                self._asked_for(), self.typed_text, box, self.screen.window if self.screen else ""
            )
            if doubt or (a.unsure and not (box is not None and self._asked_to_send(self.typed_text))):
                mode = "ask"
        acts_on = (
            "unlabeled spot"
            if step.x is not None and not step.target
            else f"{el.label if el is not None else ''} {step.target} {self._key_risk(step)}"
        )
        reason = limit.ask or needs_yes(
            mode, risk, step, acts_on, step.describe() if el is None or step.op != "click" else f'click "{el.label}"'
        )
        if step.series and box is not None and norm(box.label) in {where for _, where in self.evidence.sent}:
            reason = limit.ask or None  # the rest of a long message whose first part was allowed
        if a.hold is not None and not a.hold(a.moment(step, risk, bool(reason) and not limit.ask, self.task)):
            self._end(STOPPED)
        elif reason:
            where = f" in {self.screen.app}" if self.screen is not None and self.screen.app != "browser" else ""
            if not a.confirm(f"Halo Jump wants to {reason}{where}."):
                self._end(f"Stopped before: {reason}.")
        return not self.over

    @staticmethod
    def _key_risk(step: Step) -> str:
        """Words that say what a shortcut does, for the checks that read words."""
        keys = chord(step.key) if step.op == "press" else frozenset()
        if "delete" in keys and "cmd" in keys:
            return "delete key"
        return "log out key" if {"cmd", "shift", "q"} <= keys else ""

    # ---------------------------------------------------------------- doing it
    def _perform(self, found: Found) -> None:
        step, el, before = found.step, found.el, self.screen
        self.backend.begin_watch()
        was_playing = before is not None and pause_control(before) is not None
        signature = before.signature() if before is not None else None
        only_look = step.op == "look" and self.fresh_answer and not self.steps
        self.fresh_answer = False
        self.agent.show(step, el)
        start, error = time.perf_counter(), ""
        try:
            self.agent.act(step, el, only_look)
        except Exception as exc:  # report it, and let the planner recover
            error = (str(exc) if isinstance(exc, RuntimeError) else f"{type(exc).__name__}: {exc}")[:260]
        acted = time.perf_counter()
        self.screen, opened_nothing = self._settle(step, el, error)
        if not error and step.op == "click" and before is not None and self._menu_ignored_it(el, before):
            self.screen = self.backend.wait_for_change(before, timeout=SETTLE["click"])
        settled = time.perf_counter()
        unread = before is None or self.screen is None or not (self.steps or self.planned or self.replay_proof or error)
        changed = unread or self.screen.signature() != signature
        self._record(found, (acted - start) * 1000, (settled - acted) * 1000, changed, error)
        self.prior = before
        menu = self._open_menu(before, el) if not error and step.op == "click" else None
        if not error:
            self._remember(step, el)
        if menu is not None:
            error = self._not_chosen(menu, el)
        elif not error and step.op == "open":
            error = self._still_old_page(step, before)
        if error and self.result.records[-1].ok:
            self._late_error(found, error)
        self.evidence.watch(self.screen)
        self._note_effect(step, changed, error)
        if step.op == "type" and not error:
            error = self._landed_elsewhere(step, el)
            if error:
                self._late_error(found, error)
        self.history.append((step.describe(), signature))
        self._next(step, el, changed, error, was_playing, opened_nothing)

    def _menu_ignored_it(self, el: Element | None, before: ScreenMap) -> bool:
        """A menu closes when something in it is picked. Still open, with nothing changed? Then click it for real."""
        if el is None or el.role != "item" or self.screen is None or self._open_menu(before, el) is not None:
            return False
        same = self.screen.by_id.get(el.id)
        if same is None or self.screen.signature() != before.signature():
            return False
        self.out(f'  ↺ "{el.label[:40]}" did nothing when pressed · clicking it with the mouse')
        try:
            return self.backend.click_with_mouse(same)
        except RuntimeError:
            return False  # something covers it

    def _open_menu(self, before: ScreenMap | None, el: Element | None) -> Element | None:
        """The list on a page this option belongs to, if that list says what is picked now."""
        if before is None or el is None or el.role != "item":
            return None
        menu = before.by_id.get(self.last_id) or before.by_id.get(self.unchosen[0])
        return menu if menu is not None and menu.role == "menu" and menu.web and menu.value else None

    def _not_chosen(self, menu: Element, option: Element) -> str:
        """Some lists say yes to a click on an option and keep the old one. Read it back, and try the keyboard."""

        def taken(m: ScreenMap) -> bool:
            now = m.by_id.get(menu.id)
            return now is None or norm(now.value) == norm(option.label)

        tried = ""
        self.unchosen = ("", "")
        self.screen = self.backend.wait_until(taken, timeout=0.4, previous=self.screen)
        if not taken(self.screen):
            self.out(f'  ↺ "{menu.label[:40]}" still says {menu.value[:40]} · choosing with the keyboard')
            tried = self.backend.choose(self.screen.by_id[menu.id], option.label)
            self.screen = self.backend.wait_until(taken, timeout=0.5, previous=self.screen)
        if taken(self.screen):
            return ""
        self.steps.clear()
        self.unchosen = (menu.id, option.label)
        now = self.screen.by_id[menu.id].value
        return f'"{menu.label[:60]}" still says "{now[:60]}", not "{option.label[:60]}"' + (
            tried and f" (tried: {tried})"
        )

    def _wrong_choice(self, el: Element | None) -> str:
        """A list that didn't take its option yet. Pressing a button now would save the wrong one."""
        menu = self.screen.by_id.get(self.unchosen[0]) if self.screen is not None and self.unchosen[0] else None
        if menu is None or el is None or el.role != "btn" or not el.web or norm(menu.value) == norm(self.unchosen[1]):
            return ""
        return f'"{menu.label[:60]}" says "{menu.value[:60]}", not "{self.unchosen[1][:60]}"'

    def _refuse_unasked(self, el: Element) -> None:
        """Liking, following and saving are the user's to do."""
        self.out(f'  ↺ nobody asked for "{el.label[:40]}" · not clicking it')
        self.steps.clear()
        self.failures += 1
        if self.failures > 3:
            return self._end("I couldn't find the right control for that.")
        self._ask(
            f"\"{el.label[:60]}\" changes the user's account and they didn't ask for it, so it was not clicked. Use another control."
        )

    def _refuse_wrong_choice(self, el: Element, problem: str) -> None:
        self.out(f'  ↺ {problem} · not pressing "{el.label[:40]}" yet')
        self.steps.clear()
        self.failures += 1
        if self.failures > 3:
            return self._end(f"{problem}, and I couldn't change it. Nothing was submitted.")
        self._ask(f'{problem}, so "{el.label[:60]}" was not pressed. Choose the right option first, another way.')

    def _is_a_name(self, text: str) -> bool:
        """Questioned once: someone may really want to send just that word."""
        return text not in self.doubted and is_recipient(text, self._asked_for())

    def _refuse_name_as_message(self, step: Step, box: Element) -> None:
        """A name typed into whatever chat is open would be sent to the wrong people."""
        self.out(f'  ↺ "{step.text[:40]}" is who it\'s for, not the message · not typing it into "{box.label[:40]}"')
        self.steps.clear()
        self.doubted.add(step.text)
        self._ask(
            f'"{step.text[:60]}" is who the message is for, not the message, and "{box.label[:60]}" belongs to another chat, so '
            "nothing was typed. Open the right chat first: use the app's own search or quick switcher (often cmd+k), type the "
            "name there and pick the person."
        )

    # ---------------------------------------------------------------- made-up facts
    def _made_up(self, step: Step, el: Element | None) -> str:
        """A number for a form that is in neither the request nor anything seen so far was guessed, not found."""
        numbers = {n.strip(".,") for n in NUMBER.findall(step.text)} if step.op == "type" else set()
        if not numbers or not self.planned or el is None or el.role not in ("field", "combo") or is_chat_box(el):
            return ""
        a = self.agent
        known = " ".join([self._asked_for(), a.brief, *a.notes, *self.read, *(" ".join(r) for r in a.recent)])
        known += " " + " ".join(str(n) for n, w in enumerate(COUNT) if re.search(rf"\b{w}\b", known, re.I))
        known += self.screen.plain if self.screen is not None else ""
        seen = {_amount(n) for n in NUMBER.findall(known)}  # whole numbers: 64 isn't in 12764
        digits = re.sub(r"\D", "", known)
        missing = [
            n for n in numbers if _amount(n) not in seen and not (len(n) >= 6 and re.sub(r"\D", "", n) in digits)
        ]
        unread = self.evidence.not_opened(self.screen)
        if not missing:
            return ""
        again = step.text in self.doubted and not unread
        # Said again after a second look. It may have been worked out, but a price or a looked-up fact shouldn't be.
        if again and (
            not LOOKED_UP.search(f"{step.text} {self.task}")
            or a.confirm(
                f'Halo Jump wants to fill in "{step.text[:80]}", but hasn\'t seen {missing[0]} on any page. Is that right?'
            )
        ):
            return ""
        self.doubted.add(step.text)
        where = f" You haven't opened {unread} yet: do that and read it." if unread else ""
        return f'"{missing[0]}" is not in the request or on any screen you have seen, so "{step.text[:60]}" was not typed.{where}'

    def _refuse_made_up(self, problem: str) -> None:
        self.out("  ↺ that number isn't from anywhere it has looked · not typing it")
        self.steps.clear()
        self.failures += 1
        if self.failures > 3:
            return self._end("I couldn't find the value to fill in, so I didn't make one up.")
        self._ask(f"{problem} Find the real value first. Only if you worked it out from what you read, type it again.")

    @staticmethod
    def _same_letters(shown: str, wanted: str) -> bool:
        """Some boxes tidy up what they're given: 5551234 becomes 555-1234. Long text is only shown in part."""
        a, b = (re.sub(r"\W", "", t.lower()) for t in (shown, wanted))
        return a == b or len(shown) >= 60 and b.startswith(a[:50])

    def _still_old_page(self, step: Step, before: ScreenMap | None) -> str:
        """The page before this one can look like success. Nothing on it counts for the new one."""
        now = self.screen
        if not re.match(r"https?://", step.text) or before is None or now is None or not before.url:
            return ""
        if (now.app, now.window, now.url) != (before.app, before.window, before.url) or now.shows(step.text):
            return ""
        self.steps.clear()
        return f"{step.text[:120]} hasn't opened. The screen still shows the page from before, so nothing on it is a result"

    def _landed_elsewhere(self, step: Step, el: Element | None) -> str:
        """Read the box back. Words that went into another one are worse than none: the next step may submit them."""
        if el is None or el.role not in ("field", "combo") or not el.id or self.screen is None or not norm(step.text):
            return ""
        want = norm(step.text)[:40]

        def has_it(m: ScreenMap) -> bool:
            box = m.by_id.get(el.id)
            return box is None or want in norm(box.value or "")

        if has_it(self.screen):
            return ""
        self.screen = self.backend.wait_until(has_it, timeout=0.6, previous=self.screen)
        if has_it(self.screen):
            return ""
        box = self.screen.by_id[el.id]
        if box.value and not is_chat_box(el) and not self._same_letters(box.value, step.text):
            # Only part of it arrived. Typing replaces what's there, so once more does no harm.
            self.out(f'  ↺ "{el.label[:40]}" says "{box.value[:40]}" · typing it again')
            self.backend.type_text(box, step.text)
            self.screen = self.backend.wait_until(has_it, timeout=0.6, previous=self.screen)
            box = self.screen.by_id.get(el.id)
            if box is not None and box.value and not self._same_letters(box.value, step.text):
                self.steps.clear()
                return f'"{el.label[:60]}" now says "{box.value[:60]}" instead of "{step.text[:60]}"'
            return ""
        wrong = next((e for e in self.screen.elements if e.role in ("field", "combo", "area") and e.id != el.id
                      and want in norm(e.value or "")), None)  # fmt: skip
        if wrong is None:
            return ""  # some boxes don't report what's in them
        self.out(f'  ✗ that went into "{wrong.label[:40]}" instead of "{el.label[:40]}"')
        self.steps.clear()
        self.filled = [f for f in self.filled if f[1] != norm(el.label)]
        return f'the text went into "{wrong.label[:60]}" instead of "{el.label[:60]}". Click into the right box, then type again'

    @staticmethod
    def _page_ready(m: ScreenMap, link: str, before: ScreenMap) -> bool:
        """Is this the page that was asked for, with something on it?"""
        if not any(e.web for e in m.elements):
            return False
        if m.shows(link):
            query = link.partition("?")[2]
            return not query or query in m.url or m.url != before.url  # not the results of the search before
        if m.url:  # it sent us somewhere else, like a sign-in page
            return m.url != before.url and m.url.startswith("http")
        return (m.app, m.window) != (before.app, before.window) and sum(e.web for e in m.controls()) >= 12

    def _settle(self, step: Step, el: Element | None, error: str) -> tuple[ScreenMap | None, bool]:
        """The screen after a step, waiting only as long as the next step needs. Also: did a shortcut that
        should have opened something to type in open nothing?"""
        before, follow = self.screen, self.steps[0] if self.steps else None
        if error:
            return self.backend.snapshot(before), False
        if follow is None and not self.planned and not self.replay_proof:
            return before, False  # last step of a one-off command: nothing needs the result
        if step.op == "open" and re.match(r"https?://", step.text) and before is not None:
            # Whatever comes next is about the new page, so it has to be there first.
            now = self.backend.wait_until(
                lambda m: self._page_ready(m, step.text, before), timeout=3.0, previous=before
            )
            return self.backend.wait_until(lambda m: False, timeout=0.5, previous=now, quiet=0.12), False
        if follow is not None:
            types_next = follow.op == "type" and not (follow.target or follow.element_id)
            if step.op == "press" and "+" in step.key and types_next and before is not None:
                return self._wait_for_focus(before)
            if (
                step.op == "type"
                and follow.op == "press"
                and before is not None
                and el is not None
                and el.role in ("field", "combo")
                and not is_chat_box(el)
            ):
                # Suggestions follow typing: let them settle, so Enter picks the right one.
                return self.backend.wait_for_change(before, timeout=0.6), False
            # No need to wait: the next step re-reads until its target appears anyway.
            return self.backend.snapshot(before) if before is not None else None, False
        ceiling = (1.5 if self.unseen else 0.0) if step.op == "look" else SETTLE.get(step.op, 0.6)
        return self.backend.wait_for_change(before, timeout=ceiling), False

    def _wait_for_focus(self, before: ScreenMap) -> tuple[ScreenMap, bool]:
        """After a shortcut that opens a search box, wait for the focus to move there, or the words land in
        whatever was focused before."""
        was = {before.focused().id if before.focused() is not None else "", self.last_id}  # a box just clicked, too

        def moved(m: ScreenMap) -> bool:
            f = m.focused()
            return f is not None and f.id not in was and can_type(f)

        now = self.backend.wait_until(moved, timeout=0.8, previous=before)
        stayed = now.focused()
        nothing = not moved(now) and stayed is not None and (is_chat_box(stayed) or is_search(stayed))
        if nothing:
            self.steps.clear()  # these words would land in the message box
        return now, nothing

    def _record(self, found: Found, act_ms: float, settle_ms: float, changed: bool, error: str) -> None:
        step, el = found.step, found.el
        record = StepRecord(
            step.describe(),
            found.tier,
            f'"{el.label}"' if el else "",
            found.ms,
            act_ms,
            settle_ms,
            self.plan_ms,
            changed,
            not error,
            error,
        )
        self.plan_ms = 0.0
        self.result.records.append(record)
        self.agent.log_step(self.task, step, self.screen, found, record)
        if error.startswith("could not find"):
            return
        text = step.describe()
        if step.element_id and not step.target and el is not None and el.label:
            text = f"click {el.label[:60]}" if step.op == "click" else f"{text} into {el.label[:40]}"
        self.out(
            f"  {'✗' if error else '✓'} {text}  [{found.tier} {found.ms:.1f}ms · act {act_ms:.0f}ms · settle {settle_ms:.0f}ms]"
            + (f"  {error}" if error else "")
        )

    def _late_error(self, found: Found, error: str) -> None:
        """It seemed to work until the result was read back."""
        record = self.result.records[-1]
        record.ok, record.error = False, error
        self.agent.log_step(self.task, found.step, self.screen, found, record)
        self.out(f"  ✗ {error}")

    def _remember(self, step: Step, el: Element | None) -> None:
        label = el.label if el is not None else ""
        self.executed.append(
            Step(
                step.op,
                target=label or step.target,
                text=step.text,
                key=step.key,
                direction=step.direction,
                element_id=step.element_id,
                x=step.x,
                y=step.y,
            )
        )
        self.evidence.note(step, el)
        self.last_id = el.id if el is not None else ""
        if step.op == "click" and el is not None:
            self.clicked[el.id] = self.clicked.get(el.id, 0) + 1
            self.clicked_at[norm(el.label)] = time.monotonic()
        self.since.append(f"{step.describe()}{f' ({label[:40]})' if label and label not in step.describe() else ''}")
        if step.op == "open":
            self.filled = []
        elif (
            step.op == "type"
            or step.op == "click"
            and el is not None
            and el.role in ("check", "radio", "item", "combo")
        ):
            entry = (step.op, norm(label), norm(step.text))
            self.filled = [f for f in self.filled if f[:2] != entry[:2]] + [entry]
        elif step.op == "click" and el is not None and el.role == "btn" and self.filled:
            self.pressed.add((norm(label), frozenset(self.filled)))
            self.filled = []
        enter = step.op == "press" and step.key.lower() in ENTER
        if step.op == "type":
            # A command line keeps what was typed before; other boxes are cleared first.
            app = self.screen.app if self.screen is not None else self.backend.current_app()
            before = self.typed_text if guard.is_shell(app, el) else ""
            self.typed_in, self.typed_text = el, before + step.text
            self.evidence.draft = step.text if is_chat_box(el) else ""
            return
        if step.op == "click" and SEND_BUTTON.search(f"{step.target} {label}"):
            self.evidence.draft = ""
        if enter and is_chat_box(self.typed_in):
            self.evidence.sent.add((norm(self.typed_text), norm(self.typed_in.label)))
            self.evidence.draft = ""
            self.just_sent = (self.typed_text, self.typed_in.label)
            self.agent.event(type="sent")
        if enter or step.op in ("click", "open"):
            self.typed_in, self.typed_text = None, ""

    def _note_effect(self, step: Step, changed: bool, error: str) -> None:
        if step.op in ("look", "wait", "note"):
            self.unseen = self.unseen and not changed
            return
        # A list that didn't scroll is at its end, and a setting is read back: nothing more is coming.
        self.unseen = not changed and not error and step.op not in ("scroll", "set")
        self.opened = step.op == "open"
        self.agent.looked = False
        typed = self.evidence.typed
        submitted = (
            step.op == "press"
            and step.key.lower() in ENTER
            and len(self.executed) > 1
            and self.executed[-2].op == "type"
            and bool(typed)
            and typed[-1].role in ("field", "combo")
        )
        self.searched = submitted or step.op == "open" and is_search_link(step.text)
        self._shorten_search(submitted)

    def _shorten_search(self, submitted: bool) -> None:
        """Opening a site, clicking its search box and typing can be one step next time: the results' own address."""
        typed, screen = self.evidence.typed, self.screen
        if submitted:
            self.search_steps = len(self.executed)
        if not self.search_steps or screen is None or not screen.url or not typed:
            return
        if quote_plus(typed[-1].raw).lower() in screen.url.lower():
            first = next((i for i, s in enumerate(self.executed) if s.op == "open" and "://" in s.text), None)
            if first is not None and screen.url.split("/")[2] == self.executed[first].text.split("/")[2]:
                self.executed[first : self.search_steps] = [Step("open", text=screen.url)]
            self.search_steps = 0

    # ---------------------------------------------------------------- what next?
    def _next(
        self, step: Step, el: Element | None, changed: bool, error: str, was_playing: bool, opened_nothing: bool
    ) -> None:
        if not error and self.planned and (gone := self._put_away(step, el)):
            self.steps.clear()  # one more would hit whatever is in front now
            return self._end(gone, ok=True)
        if self.steps:
            return
        if not self.planned:
            if (
                step.op == "open"
                and "no app called" in error.lower()
                and self.planner is not None
                and not self.replay_proof
            ):
                self.no_such_app = step.text
                self.executed.clear()
                self._begin_planned()  # not an app after all: let the model work out what was meant
                return
            if self.replay_proof:
                self._check_replay(error)
            else:
                changes = self.evidence.changed
                self.result.ok, self.result.message = not error, error or (f"{changes[-1]}." if changes else "Done.")
            return
        wrong_item = False
        if not error:
            if self._is_playing(step, changed, was_playing):
                return
            if step.op == "set" and not self.agent.brief and not MORE_PARTS.search(self.task):
                return self._end(f"{self.evidence.changed[-1]}.", ok=True)  # macOS confirmed it: nothing left to ask
            wrong_item = self._saw_expected() if step.op != "look" else False  # a look is the latest there is
            if self.over:
                return
        circles = self._in_circles(step)
        if circles >= 3:
            where = self.screen.app if self.screen else "the app"
            return self._end(f"Got stuck in {where} and stopped, so it wouldn't go in circles.")
        if (
            self.just_sent
            and not self.agent.brief
            and not MORE_PARTS.search(self.task)
            and self._asked_to_send(self.just_sent[0])
        ):
            return self._end("Message sent.", ok=True, proof=self.just_sent[0])
        if not changed and step.op not in ("look", "wait", "note", "set") or circles >= 2:
            self.agent.force_vision = True  # look at the pixels next time
        notes = self._what_happened(step, changed, error, circles, wrong_item, opened_nothing)
        if (circles >= 2 or self.result.planner_calls >= 6) and self.agent.thinker and not self.agent.deep:
            self.agent.deep, self.shown = True, None
            self.out("  ↺ taking a closer look at this one")
        self._ask(" ".join(notes))
        self.fresh_answer = True
        self.out(f"  … planner {self.planner.last_ms:.0f}ms")

    def _is_playing(self, step: Step, changed: bool, was_playing: bool) -> bool:
        """They asked to play something and it was just started. A running player says so by itself."""
        if (
            step.op != "click"
            or not self.evidence.picked
            or not self.evidence.wants_media
            or AFTER_PLAYING.search(self.task)
        ):
            return False
        self.screen = self.backend.wait_until(
            lambda m: pause_control(m) is not None, timeout=3.0 if changed else 0.8, previous=self.screen, quiet=1.0
        )
        playing = pause_control(self.screen)
        named = covers(self.screen.window or "", self.evidence.subject) >= 0.6
        if playing is None or (was_playing and not named) or self.evidence.wrong_item("Pause", self.screen):
            return False
        self.out("  ✔ it's playing (no extra planner call)")
        title = re.sub(r"^play\s+", "", self.evidence.picked[-1], flags=re.I)
        self._end(f"Playing {title[:80]}.", ok=True, proof=playing.label)
        return True

    def _saw_expected(self) -> bool:
        """The planner said what success looks like. Watch for it instead of asking again. True if something
        is playing, but not what was asked for."""
        if self.searched or not self.result.planner_calls:
            return False
        if wait := getattr(self.planner, "wait_answer", None):
            wait()
        shown = clean_proof(getattr(self.planner, "last_expect", "") or "")
        expect = norm(shown)
        if (
            not expect
            or expect in self.agent.seen_at_plan
            or self.evidence.unsent
            or self.evidence.is_echo(shown, self.screen)
        ):
            return False
        self.screen = self._wait_for_text(expect)
        if expect not in self.screen.plain:
            return False
        if self.evidence.wrong_item(shown, self.screen):
            return True
        if self.evidence.problem(shown, self.screen):
            return False  # it's there, but it doesn't show the task was done
        self.out(f'  ✔ expected text appeared: "{shown[:80]}" (no extra planner call)')
        self._end(f'Done.  (proof: "{shown[:80]}")', ok=True, proof=shown)
        return False

    def _wait_for_text(self, text: str) -> ScreenMap:
        # Stop once the screen is still. The model may have guessed the wrong words, and then they never come.
        return self.backend.wait_until(lambda m: text in m.plain, timeout=2.0, previous=self.screen, quiet=0.6)

    def _in_circles(self, step: Step) -> int:
        """How often was this done already: on this same screen, or over and over in a row?"""
        in_a_row = 0
        for did, _ in reversed(self.history):
            if did != step.describe():
                break
            in_a_row += 1
        return max(self.history.count(self.history[-1]), 0 if step.op == "scroll" else in_a_row)

    def _what_happened(
        self, step: Step, changed: bool, error: str, circles: int, wrong_item: bool, opened_nothing: bool
    ) -> list[str]:
        """What the planner can't tell from the new screen alone."""
        notes = []
        if wrong_item:
            self.out("  ✗ something is playing, but not confirmed to be the right thing")
            notes.append(WRONG_ITEM)
        elif opened_nothing:
            notes.append(
                f"{step.describe()} opened nothing to type in, so the typing after it was skipped. Use the control "
                "itself, by id."
            )
        elif error:
            notes.append(f"The last step failed: {error}")
        elif step.op == "set":
            now = self.evidence.changed[-1]
            notes.append(
                f'{now}. macOS confirmed it. If that was the whole task, finish now with done=true and proof "{now}".'
            )
        elif step.op in ("click", "press") and self.shown is not None and self.shown.app != self.screen.app:
            notes.append(
                f"{self.shown.app} is no longer in front; {self.screen.app} is. If the task was to close or leave something, that "
                "did it: finish now, with the app line as proof. Don't use this app's controls for the other one."
            )
        elif not changed and step.op in ("click", "press"):
            notes.append(f"The last step ({step.describe()}) did not visibly change the screen.")
        if self.just_sent:
            text, box = self.just_sent
            notes.append(
                f'"{text[:120]}" was just sent in "{box[:60]}". It is sent: never send it again. If that was the '
                "whole task, finish now with done=true and that text as proof."
            )
            self.just_sent = None
        if self.searched:
            notes.append(
                "Your last action only submitted a search. If the task asks for more than search results, act on the "
                "best match now."
            )
        if step.op == "look" and not self.agent.force_vision:
            notes.append(
                "This is the up-to-date screen. If what you need still isn't listed, use look again to get a screenshot."
            )
        again = self.clicked.get(self.last_id, 0) if step.op == "click" else 0
        if again >= 3 and circles < 2 and not PAGING.search(self.screen_label(step)):
            notes.append(
                f'You have clicked "{self.screen_label(step)}" {again} times in this task. It may only be opening and closing '
                "the same thing. Try a different control, or say what you can't find."
            )
        if circles == 2:
            notes.append(
                f'You already did "{step.describe()}" twice and the screen shows no new way forward. Try a different '
                "approach, or finish with done=true and say what you can't see."
            )
        readable = len(self.screen.controls())
        if readable < 5:
            notes.append(
                f"Very little can be read in {self.screen.app} right now ({readable} controls). If what you need isn't "
                "listed, say so instead of repeating steps."
            )
        return notes

    def screen_label(self, step: Step) -> str:
        """What the control just used is called."""
        return (self.executed[-1].target if self.executed else "")[:60] or step.target[:60]

    def _check_replay(self, error: str) -> None:
        """Steps that worked before were just repeated. Judge them like any others."""
        proof = norm(self.replay_proof)
        if self.evidence.sent and not error:  # it went out: that's the whole of a message request
            return self._end("Message sent.", ok=True)
        if not error and proof not in self.seen_at_start:
            self.screen = self._wait_for_text(proof)
            if proof in self.screen.plain:
                self.out(f'  ✔ proof on screen: "{self.replay_proof[:80]}"')
                return self._end(f'Done.  (proof: "{self.replay_proof[:80]}")', ok=True, proof=self.replay_proof)
        # They didn't get there this time: the planner finishes from here.
        self.out("  ↺ saved plan didn't confirm; asking the planner")
        self.drifted = True
        self.replay_proof, self.planned = "", True
        self.planner.start(self.task)
        self._ask(
            "A saved plan was just replayed for this task but its result isn't confirmed. Finish the task from here.",
            whole_screen=True,
        )
