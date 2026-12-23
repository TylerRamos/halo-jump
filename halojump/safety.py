"""Safety: ask before risky actions, and an emergency stop."""

from __future__ import annotations

import re
import threading
import time

from .screenmap import Element
from .steps import Step

RISKY = re.compile(
    r"\b(send|submit|delete|remove|erase|trash|empty|buy|purchase|pay|payment|subscribe|checkout|check out|order|place order|"
    r"confirm|transfer|withdraw|publish|post|tweet|share|sign|accept|agree|install|uninstall|format|"
    r"unsubscribe|cancel subscription|close account|log ?out|sign ?out|discard|deactivate|donate|place (?:a )?bid|reserve|"
    r"book now|upgrade|renew|factory reset|reset all|authorize|grant access|allow access|revoke|unfriend|block|"
    r"leave (?:server|group|channel)|merge|deploy)\b",
    re.I,
)
# Asked about in every mode, full auto included: these cost money or can't be taken back.
ALWAYS_ASK = re.compile(
    r"\b(buy|purchase|pay|payment|checkout|check out|order|transfer|withdraw|subscribe|delete|remove|erase|trash|"
    r"empty|uninstall|format|close account|deactivate|donate|place (?:a )?bid|factory reset|reset all|unlabeled spot|"
    r"delete key|log out key)\b",
    re.I,
)
MODES = ("manual", "ask", "auto")  # every step / only risky steps / only money and deletions


def needs_yes(mode: str, risk: str | None, step: Step, risky_on: str, words: str) -> str | None:
    """What to ask about before this step, or None to go ahead. `risky_on` is the control it acts on."""
    if risk and (mode != "auto" or ALWAYS_ASK.search(risky_on)):
        return risk
    if mode == "manual" and step.op in ("click", "type", "press", "open", "set"):
        return words
    return None


KEY_NAMES = {
    "command": "cmd", "meta": "cmd", "super": "cmd", "⌘": "cmd", "control": "ctrl", "⌃": "ctrl", "option": "alt", "opt": "alt",
    "⌥": "alt", "⇧": "shift", "return": "enter", "⏎": "enter", "backspace": "delete", "del": "delete", "⌫": "delete",
    "forwarddelete": "delete", " ": "space", "esc": "escape",
}  # fmt: skip


def chord(key: str) -> frozenset[str]:
    """The keys pressed together, however they're spelled or ordered: "Return+Command" is cmd and enter."""
    parts = [p.strip().lower() or p for p in re.split(r"[+\s-]+", key.strip()) if p]
    return frozenset(KEY_NAMES.get(p, p) for p in parts)


# Send, quit, delete, empty the Trash, log out.
RISKY_KEYS = {
    chord(k) for k in ("cmd+enter", "ctrl+enter", "cmd+shift+d", "cmd+q", "cmd+delete", "cmd+shift+delete",
                       "cmd+alt+delete", "cmd+alt+shift+delete", "cmd+shift+q", "cmd+alt+shift+q")
}  # fmt: skip


CHAT_BOX = re.compile(r"\b(message|messages|reply|comment|chat|tweet|post|imessage)\b", re.I)


def is_search(el: Element | None) -> bool:
    """ "Search Book Club", "Find or start a conversation": Enter there looks something up, and sends nothing."""
    return el is not None and bool(
        re.match(r"(?:search|find|filter|quick switcher|jump to|where would you like)\b", el.label.strip(), re.I)
    )


def is_chat_box(el: Element | None) -> bool:
    """A box where Enter sends what you typed to other people (or a web form), not a new line."""
    if el is None or el.role not in ("field", "area", "combo") or is_search(el):
        return False
    return bool(CHAT_BOX.search(el.label)) or (el.role == "area" and el.web)


RECIPIENT = re.compile(
    r"\b(?:message|text|dm|msg|tell|ask|reply to|write to)\s+(@?[\w.'-]+)(?=\s+(?!to\b|in\b)\S)", re.I
)


def is_recipient(text: str, asked: str) -> bool:
    """ "message Skyler hi": is this "Skyler", the person, rather than "hi", the message?"""
    said = text.strip().lstrip("@").lower()
    return bool(said) and said in {n.lstrip("@").lower() for n in RECIPIENT.findall(asked)}


# Buttons that change your account in small ways nobody would notice until later.
KEEPS = re.compile(
    r"^(?:un)?(?:like|follow|subscribe|favou?rite|repost|retweet|upvote|downvote)(?: (?:this|song|video|post|channel|artist))?$"
    r"|^(?:add|save) to (?:your |my )?(?:liked|library|favou?rites|playlist|watch later|wishlist|collection)|^remove from\b",
    re.I,
)
WANTS_KEPT = re.compile(  # "like this song", but not the "like" in "no, like, do it on Spotify"
    r"\b(?:un)?(?:follow|subscribe|favou?rite|repost|retweet|upvote|downvote|heart|add|save|remove)\b"
    r"|\b(?:un)?like (?:this|that|the|it|my|his|her|their)\b|\bliked\b",
    re.I,
)


def changes_account_unasked(label: str, asked: str) -> bool:
    return bool(KEEPS.match(label.strip())) and not WANTS_KEPT.search(asked)


def sending_reason(step: Step, element: Element | None, typed_in: Element | None, typed: str) -> str | None:
    """Enter in a chat box sends the message, so it needs a yes, with the text shown."""
    if step.op == "press" and "enter" in chord(step.key) and is_chat_box(typed_in):
        where = f' in "{typed_in.label[:60]}"' if typed_in.label else ""
        return f'send "{typed[:200]}"{where}'
    return None


# Spoken corrections. They change the request; they're never part of a message.
CORRECTION = re.compile(
    r"\b(i mean|i meant|scratch that|no wait|wait no|or rather|correction|actually no|no actually)\b", re.I
)


def send_doubt(task: str, text: str, box: Element | None, window: str) -> bool:
    """Is there reason to check with the user before sending, even in full auto? Yes if the message holds a
    spoken correction, or if nothing about this chat matches anyone or anything the request names."""
    if CORRECTION.search(text):
        return True
    where = f"{box.label if box is not None else ''} {window}".lower()
    message = set(re.findall(r"\w+", text.lower()))
    common = {
        "message",
        "send",
        "text",
        "tell",
        "the",
        "this",
        "that",
        "and",
        "can",
        "you",
        "chat",
        "say",
        "with",
        "for",
        "please",
        "could",
        "reply",
        "comment",
        "post",
        "direct",
        "messages",
    }
    names = {w for w in re.findall(r"\w+", task.lower()) if len(w) > 2} - common - message
    apps = {"discord", "slack", "whatsapp", "telegram", "messages", "teams", "signal", "messenger", "instagram"}
    return not any(n in where for n in names - apps)


QUITS = re.compile(r"\b(?:quit|close|exit|shut)\b(?!.*\b(?:tab|window|page|popup|dialog|pop-up)\b)", re.I)
FOLLOWS = re.compile(r"\b(again|same|that|it|them|him|her|another)\b", re.I)  # points at an earlier request
ASKS_TO_SEND = re.compile(r"\b(message|text|dm|tell|send|reply|email|say|ask|write|post|comment)\b", re.I)


def plainly_asked(task: str, text: str) -> bool:
    """Did the words themselves ask for this very message? Then an always-on microphone is no reason to doubt it."""
    said, wrote = set(re.findall(r"\w+", task.lower())), set(re.findall(r"\w+", text.lower()))
    return bool(ASKS_TO_SEND.search(task) and wrote) and len(wrote & said) >= 0.8 * len(wrote)


def risk_reason(step: Step, element: Element | None, asked_to_quit: bool = False) -> str | None:
    """Why this step needs a yes from the user, or None."""
    if step.op == "set" and step.target.lower() in ("wi-fi", "wifi") and step.text.lower() == "off":
        return "turn Wi-Fi off (only simple requests work until it's back on)"
    if step.op == "click" and element is not None and RISKY.search(element.label):
        return f'click "{element.label}"'
    # Clicking by position: judge by what the model says it is clicking. If it says nothing, ask.
    blind = step.op == "click" and element is None and step.x is not None
    if blind and (not step.target or RISKY.search(step.target)):
        return f"click {step.target or 'an unlabeled spot'} at ({step.x:.0f},{step.y:.0f})"
    if step.op == "press" and chord(step.key) in RISKY_KEYS:
        if chord(step.key) == {"cmd", "q"} and asked_to_quit:
            return None  # they said so, and apps ask about unsaved work themselves
        return f"press {step.key}"
    return None


def ask_terminal(question: str) -> bool:
    try:
        return input(f"\n  ⚠  {question}  Go ahead? [y/N] ").strip().lower() in {"y", "yes"}
    except EOFError:
        return False


class KillSwitch:
    """Emergency stop.

    macOS: hold Esc. Checked between steps by asking macOS whether the Esc key is
    down right now: no background keyboard thread, which on recent macOS can abort
    the whole process when it sees the agent's own key presses.
    Elsewhere: press Esc twice within 0.6 s (pynput). Ctrl+C always works.
    """

    def __init__(self):
        self.stopped = threading.Event()
        self._last = 0.0
        self._listener = None
        self._quartz = None
        self.hint = "Ctrl+C to stop"

    def start(self) -> bool:
        import platform

        if platform.system() == "Darwin":
            try:
                import Quartz

                self._quartz = Quartz
                self.hint = "hold Esc to stop"
                return True
            except Exception:
                return False
        try:
            from pynput import keyboard
        except Exception:
            return False

        def on_press(key):
            if key == keyboard.Key.esc:
                now = time.monotonic()
                if now - self._last < 0.6:
                    self.stopped.set()
                self._last = now

        try:
            self._listener = keyboard.Listener(on_press=on_press)
            self._listener.daemon = True
            self._listener.start()
            self.hint = "Esc Esc to stop"
            return True
        except Exception:
            return False

    def poll(self) -> bool:
        """True if the user asked to stop."""
        if self._quartz is not None and not self.stopped.is_set():
            Q = self._quartz
            try:
                if Q.CGEventSourceKeyState(Q.kCGEventSourceStateHIDSystemState, 53):  # 53 = Esc
                    self.stopped.set()
            except Exception:
                pass
        return self.stopped.is_set()

    def stop(self) -> None:
        if self._listener is not None:
            self._listener.stop()
