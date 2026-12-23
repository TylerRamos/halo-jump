"""Steps the agent runs, and the instant parser that turns simple commands into
steps with no model call ("click Send", "type hello into Search", "press enter")."""

from __future__ import annotations

import re
from dataclasses import dataclass

OPS = {"click", "type", "press", "scroll", "open", "wait", "look", "note", "write", "set", "done"}


@dataclass
class Step:
    op: str  # click | type | press | scroll | open | wait | look | done
    target: str = ""  # words naming the element ("Send button")
    text: str = ""  # text to type, app/url to open, or message for done
    key: str = ""  # key chord for press, e.g. "cmd+enter"
    direction: str = "down"  # for scroll
    element_id: str = ""  # set when the planner picked an element by id
    x: float | None = None  # click by position on the attached screenshot, in image pixels
    y: float | None = None
    series: bool = False  # another piece of a long message that was already allowed
    about: bool = False  # target says what the item is about, not what's written on it

    def describe(self) -> str:
        if self.op == "click":
            if self.x is not None:
                return f"click {self.target or 'point'} at ({self.x:.0f},{self.y:.0f})"
            return f"click {self.target or '#' + self.element_id}"
        if self.op == "type":
            where = f" into {self.target}" if self.target else ""
            return f'type "{self.text[:40]}"{where}'
        if self.op == "press":
            return f"press {self.key}"
        if self.op == "scroll":
            return f"scroll {self.direction}"
        if self.op in ("open", "note", "write"):
            return f"{self.op} {self.text}"
        if self.op == "set" and self.target in ("window", "media"):
            return self.text
        if self.op == "set":
            return f"set {self.target} to {self.text}"
        return self.op

    @classmethod
    def from_dict(cls, d: dict) -> Step:
        op = str(d.get("op") or d.get("action") or d.get("command") or "").lower()
        if "id" not in d:
            for alt in ("element_id", "element", "target_id"):
                if isinstance(d.get(alt), str) and d[alt].lstrip("#").isalnum():
                    d = {**d, "id": d[alt]}
                    break
        if op == "set":
            d = {
                **d,
                "target": d.get("target") or d.get("name") or d.get("control"),
                "text": str(d.get("text") if d.get("text") is not None else d.get("value", "")),
            }
        if op not in OPS:
            raise ValueError(f"unknown op {op!r}")
        return cls(
            op=op,
            target=str(d.get("target", "") or ""),
            text=str(d.get("text", "") or ""),
            key=str(d.get("key", "") or ""),
            direction=str(d.get("direction", "down") or "down"),
            element_id=str(d.get("id", "") or "").lstrip("#"),
            x=_num(d.get("x")),
            y=_num(d.get("y")),
            about=d.get("about") is True,
        )


def doing(step: Step, label: str = "") -> str:
    """The step as a person would say it while doing it."""
    name = (step.target or label).strip()[:60]
    if step.op == "click":
        return f"Clicking {name}" if name else "Clicking"
    if step.op == "type":
        return f"Typing \u201c{step.text[:60]}\u201d"
    if step.op == "press":
        return f"Pressing {step.key}"
    if step.op == "write":
        return f"Writing {step.text[:60]}"
    if step.op == "note":
        return f"Noting {step.text[:60]}"
    if step.op == "set" and step.target in ("window", "media"):
        return step.text.capitalize()
    if step.op == "set":
        return f"Setting {name} to {step.text}"
    if step.op == "scroll":
        return f"Scrolling {step.direction}"
    if step.op == "open":
        host = re.match(r"https?://(?:www\.)?([^/?#]+)", step.text)
        return f"Opening {host.group(1) if host else step.text.split(':', 1)[0][:60]}"
    return "Checking the screen"


def _num(v):
    try:
        return float(v) if v is not None else None
    except (TypeError, ValueError):
        return None


_QUOTED = r"[\"'“‘](?P<text>.+?)[\"'”’]"
PATTERNS = [
    (re.compile(r"^(?:double[- ])?click(?: on)? (?P<target>.+)$", re.I), "click"),
    (re.compile(r"^(?:tap|press|hit|select|choose) (?:on )?(?P<target>.+?) (?:button|link|tab)$", re.I), "click"),
    (re.compile(rf"^type {_QUOTED}(?: (?:in|into) (?P<target>.+))?$", re.I), "type"),
    (re.compile(r"^type (?P<text>.+?) (?:in|into) (?P<target>.+)$", re.I), "type"),
    (re.compile(rf"^(?:fill|set) (?P<target>.+?) (?:with|to) {_QUOTED}$", re.I), "type_rev"),
    (
        re.compile(
            r"^(?:press|hit) (?P<key>(?:(?:cmd|command|ctrl|control|alt|option|shift)\+)*"
            r"(?:enter|return|tab|escape|esc|space|delete|backspace|up|down|left|right|[a-z0-9]))$",
            re.I,
        ),
        "press",
    ),
    (re.compile(r"^scroll(?: (?P<direction>up|down|left|right))?$", re.I), "scroll"),
    (re.compile(r"^(?:open|launch|go to|visit) (?P<text>.+)$", re.I), "open"),
]


def instant(command: str) -> list[Step] | None:
    """Steps for a command simple enough to need no planner, or None."""
    cmd = command.strip().rstrip(".!").strip()
    cmd = re.sub(r"^(?:please|can you|could you)\s+", "", cmd, flags=re.I)
    cmd = re.sub(r"(?:\s+(?:please|for me|real quick|on my (?:mac|computer|laptop)))+$", "", cmd, flags=re.I)
    cmd = re.sub(r"^(open|pull|bring) up\s+(?:my\s+)?", "open ", cmd, flags=re.I)
    if not cmd or " and " in cmd or " then " in cmd or "," in cmd:
        return None  # multi-part: the planner handles it
    for pattern, op in PATTERNS:
        m = pattern.match(cmd)
        if not m:
            continue
        g = m.groupdict()
        if op == "click":
            return [Step("click", target=g["target"])]
        if op in ("type", "type_rev"):
            return [Step("type", target=(g.get("target") or ""), text=g["text"])]
        if op == "press":
            return [Step("press", key=g["key"].lower())]
        if op == "scroll":
            return [Step("scroll", direction=(g.get("direction") or "down").lower())]
        if op == "open":
            target = g["text"].strip()
            # Only obvious targets go straight through: a web address, an app link, or a short app name
            # ("Safari", "Google Chrome"). "open a new message" is a task for the planner.
            looks_direct = "." in target or ":" in target or len(target.split()) <= 2
            if not looks_direct or target.lower().startswith(("a ", "an ", "the ", "my ", "some ")):
                return None
            return [Step("open", text=target)]
    return None
