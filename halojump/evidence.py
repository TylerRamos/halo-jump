"""What counts as proof that a request was really carried out.

Models like to say they're done. A model may quote anything on the screen as proof, so this keeps track of
what we put there ourselves (typed text, searches), what was sent, and which item was started, and judges
the claim against that."""

from __future__ import annotations

import re
from dataclasses import dataclass
from urllib.parse import unquote_plus

from .safety import ASKS_TO_SEND, is_chat_box
from .screenmap import Element, ScreenMap
from .steps import Step
from .words import COMMAND, MEDIA, bare, covers, is_search_link, norm, words

WRONG_ITEM = (
    "Something is playing, but nothing on screen says it's what was asked for: a plain Play button resumes "
    "whatever was loaded before. Start the matching result itself, using its own play control or row."
)
UNSENT = (
    "The message is only typed, not sent. Check it says what they asked for, then send it (usually Enter). If it's "
    "wrong, type the right text first."
)
ONLY_TYPED = (
    '"{}" is just the text you typed or searched for, so it does NOT show the task happened. A search is not the '
    "finish: do the remaining step now (open or play the matching result, for example), then prove it with text the "
    "action itself caused. If you already did it, don't repeat it: quote different evidence."
)
NOT_THERE = (
    'Your proof "{}" is not on the current screen, so the task is NOT confirmed done. Keep working toward the goal, '
    "or quote exact on-screen text that proves it."
)
NOT_OPENED = (
    "You haven't opened {} in this task, and it isn't on screen. What's showing was there before, so it proves nothing. "
    "Open that address first."
)
ONLY_A_CHOICE = (
    '"{}" is only the name of something you can click, and it is still there to be clicked. That does NOT show it was done. '
    "Click it if you haven't, then prove it with text that appeared because of it."
)
LINKS = re.compile(r"https?://[^\s,;\"'<>]+", re.I)
TYPED_IN = ("field", "combo", "area")


@dataclass
class Typed:
    """Text we put on screen. Seeing it again proves nothing."""

    raw: str
    role: str
    id: str = ""
    chat: bool = False
    held: bool = False  # it was seen sitting in its box

    @property
    def words(self) -> set[str]:
        return words(self.raw)

    @property
    def text(self) -> str:
        return norm(self.raw) if self.role != "link" else ""


class Evidence:
    def __init__(self, task: str = "", app_words: set[str] = frozenset(), asked: str = "", fixing: bool = False):
        self.asked = asked or task  # the whole request, and the one it corrects
        self.fixing = fixing
        self.typed: list[Typed] = []
        self.picked: list[str] = []  # labels of the items clicked
        self.sent: set[tuple[str, str]] = set()  # (text, box) that went out to someone
        self.changed: list[str] = []  # Mac settings read back after a change: "Dark mode is on"
        self.draft = ""  # a message typed but not sent
        self.opened: list[str] = []  # addresses opened
        self.focus_on(task, app_words)

    def focus_on(self, task: str, app_words: set[str] = frozenset()) -> None:
        """Start judging this task, which may be one part of a bigger request."""
        self.task_words = words(task)
        # "play As It Was by Harry Styles on Spotify" -> as it was harry styles
        self.subject = self.task_words - COMMAND - app_words
        self.typed, self.picked = [], []
        self.links = [link.rstrip(".)") for link in LINKS.findall(task)]

    # ---- keeping track
    def note(self, step: Step, el: Element | None) -> None:
        if step.op == "open":
            self.opened.append(step.text.rstrip("/"))
        if step.op == "type":
            self.typed.append(Typed(step.text, el.role if el else "", el.id if el else "", is_chat_box(el)))
        elif step.op == "open" and is_search_link(step.text):
            self.typed.append(Typed(unquote_plus(step.text), "link"))
        elif step.op == "click" and el is not None and el.role not in (*TYPED_IN, "tab", "menu"):
            self.picked.append(el.label)

    def watch(self, screen: ScreenMap | None) -> None:
        if screen is not None:  # a page that was open already counts as opened
            self.opened += [
                k for k in (link.rstrip("/") for link in self.links) if k not in self.opened and screen.shows(k)
            ]
        for t in self.typed if screen is not None else ():
            el = screen.by_id.get(t.id) if t.id else None
            if el is not None and t.text and t.text in norm(el.value or ""):
                t.held = True

    # ---- judging a claim
    def problem(self, proof: str, screen: ScreenMap) -> str:
        """Why this proof doesn't hold, as a note for the model. "" if it does."""
        if norm(proof) not in screen.plain or not words(proof):  # "$" is on the page, and says nothing
            return NOT_THERE.format(proof)
        if unopened := self.not_opened(screen):
            return NOT_OPENED.format(unopened)
        if self.is_echo(proof, screen):
            return ONLY_TYPED.format(proof)
        if self.only_a_choice(proof, screen):
            return ONLY_A_CHOICE.format(proof)
        return WRONG_ITEM if self.wrong_item(proof, screen) else ""

    def only_a_choice(self, proof: str, screen: ScreenMap) -> bool:
        """An option in an open menu, or the very button that was just pressed. Both are there before anything happens."""
        said = norm(proof)
        found = [e for e in screen.elements if said in norm(f"{e.label} {e.value}")]
        if not found or said in norm(screen.window or ""):
            return False
        if all(e.role == "item" for e in found):
            return True
        pressed = {norm(p) for p in self.picked}
        return not self.wants_media and said in pressed and all(e.role in ("item", "btn") for e in found)

    def not_opened(self, screen: ScreenMap | None) -> str:
        """An address in the request that nobody has been to yet."""
        for link in self.links:
            if link.rstrip("/") not in self.opened and not (screen is not None and screen.shows(link)):
                return link
        return ""

    def confirmed(self, proof: str) -> bool:
        """Known without looking: we pressed send ourselves, or macOS confirmed the setting."""
        said = norm(proof)
        known = [text for text, _ in self.sent] + [norm(c) for c in self.changed]
        return any(k and k in said or said in k for k in known)

    def is_echo(self, proof: str, screen: ScreenMap) -> bool:
        """Only words we typed or searched for: the search box, or a list of results. Text written into a
        document is real, and so is a message whose box emptied after sending."""
        said = words(proof)
        for t in self.typed:
            if not said or not said <= t.words:
                continue
            if t.chat:  # sent only if it shows up outside the box it was typed in
                if not any(t.text and t.text in norm(e.label) for e in screen.elements if e.role not in TYPED_IN):
                    return True
            elif t.role in ("field", "combo", "link"):
                el = screen.by_id.get(t.id) if t.id else None
                if not (t.held and el is not None and t.text not in norm(el.value or "")):
                    return True
        return False

    def wrong_item(self, proof: str, screen: ScreenMap) -> bool:
        """A bare "Pause" shows that something is playing, not that it's what was asked for. Believe it only if
        a particular item was picked, or the player or window title names it."""
        if self.fixing or not self.subject or not self.wants_media or bare(proof) not in ("pause", "play"):
            return False
        if any(len(words(p)) >= 2 for p in self.picked) or covers(screen.window or "", self.subject) >= 0.6:
            return False
        for control in (e for e in screen.controls() if bare(e.label) == bare(proof)):
            beside = " ".join(
                e.label for e in screen.elements if abs(e.center[1] - control.center[1]) < 60 and e.role not in TYPED_IN
            )
            if covers(beside, self.subject) >= 0.6:
                return False
        return True

    @property
    def unsent(self) -> bool:
        """They asked to send something, and it's still sitting in the box."""
        return bool(
            self.draft
            and ASKS_TO_SEND.search(self.asked)
            and not re.search(r"\b(draft|don't send|do not send|just type)\b", self.asked, re.I)
        )

    # ---- finding the right thing, not just the right kind of thing
    @property
    def wants_media(self) -> bool:
        return bool(self.task_words & MEDIA)

    def better_match(self, el: Element | None, screen: ScreenMap) -> Element | None:
        """Asked to press a plain "Play" while the list has "Play As It Was by Harry Styles": that's the one."""
        if el is None or not self.subject or self.subject & words(el.label) or not bare(el.label):
            return None
        start = bare(el.label) + " "
        same_kind = [e for e in screen.controls() if e.label.lower().startswith(start)]
        best = max(same_kind, key=lambda e: covers(e.label, self.subject), default=None)
        return best if best is not None and covers(best.label, self.subject) >= 0.6 else None

    def closest(self, target: str, screen: ScreenMap) -> Element | None:
        """The model named a result before seeing the list, so the title is a guess. Take the first result on
        the page that's about what was asked for."""
        if self.fixing or not self.wants_media:
            return None
        wanted = {w for w in words(target) - COMMAND if not w.isdigit()} or self.subject
        found = [
            e
            for e in screen.elements
            if e.web
            and e.role in ("link", "btn", "row", "cell", "item")
            and len(words(e.label)) >= 3
            and not re.search(r"\b(search|sponsored|filter|ad)\b", e.label, re.I)
            and max(covers(e.label, wanted), covers(e.label, self.subject)) >= 0.6
        ]
        # A result's own Play button starts it; its title may only open a page about it.
        return next((e for e in found if e.label.lower().startswith("play ")), found[0] if found else None)


def pause_control(screen: ScreenMap) -> Element | None:
    """A Pause button means something is playing."""
    return next((e for e in screen.controls() if bare(e.label) == "pause"), None)
