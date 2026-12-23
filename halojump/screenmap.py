"""The screen map: what is on screen, as a short list of elements instead of pixels.

Every backend (macOS accessibility, browser page) produces Elements. The map
gives each one a stable id, renders a compact text form for models, and diffs
two maps so later steps only send what changed.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from functools import cached_property, lru_cache
from typing import Any

from .words import norm

# Short role names keep the text map small.
ROLE_ALIASES = {
    "AXButton": "btn",
    "button": "btn",
    "AXMenuButton": "btn",
    "AXPopUpButton": "menu",
    "AXTextField": "field",
    "AXSearchField": "field",
    "AXSecureTextField": "secret",
    "textbox": "field",
    "searchbox": "field",
    "AXTextArea": "area",
    "textarea": "area",
    "AXLink": "link",
    "link": "link",
    "AXCheckBox": "check",
    "checkbox": "check",
    "AXRadioButton": "radio",
    "radio": "radio",
    "AXMenuItem": "item",
    "AXMenuBarItem": "menu",
    "menuitem": "item",
    "AXTab": "tab",
    "tab": "tab",
    "AXComboBox": "combo",
    "combobox": "combo",
    "select": "combo",
    "AXSlider": "slider",
    "slider": "slider",
    "AXCell": "cell",
    "AXRow": "row",
    "option": "item",
    "AXStaticText": "text",
    "AXHeading": "head",
    "heading": "head",
    "AXImage": "img",
    "img": "img",
}

ACTIONABLE = {
    "btn",
    "menu",
    "field",
    "secret",
    "area",
    "link",
    "check",
    "radio",
    "item",
    "tab",
    "combo",
    "slider",
    "cell",
    "row",
}


ADDRESS_BAR = re.compile(r"\baddress\b.*\bsearch\b|\bsearch\b.*\b(?:address|url|website)\b|\bsmart search\b|^url", re.I)


def _place(link: str) -> str:
    """An address without the parts that don't say which page it is."""
    return re.sub(r"^(?:https?://)?(?:www\.)?", "", link.strip()).split("#")[0].split("?")[0].rstrip("/").lower()


def short_role(role: str) -> str:
    return ROLE_ALIASES.get(role, role.removeprefix("AX").lower()[:8] or "el")


@dataclass
class Element:
    role: str  # short role, e.g. "btn"
    label: str  # visible name: title, description, placeholder or text
    value: str = ""  # current value of fields, checkboxes
    bbox: tuple[int, int, int, int] = (0, 0, 0, 0)  # x, y, w, h in screen points
    region: str = ""  # nearest heading or container label, for context
    focused: bool = False
    enabled: bool = True
    handle: Any = field(default=None, repr=False, compare=False)  # backend object used to act
    web: bool = False  # inside a web page (browser or Electron app): type with real keystrokes
    id: str = ""  # stable id, filled in by ScreenMap

    @property
    def actionable(self) -> bool:
        return self.role in ACTIONABLE

    @property
    def is_address_bar(self) -> bool:
        return self.role in ("field", "combo") and not self.web and bool(ADDRESS_BAR.search(self.label))

    @property
    def center(self) -> tuple[int, int]:
        x, y, w, h = self.bbox
        return (x + w // 2, y + h // 2)

    def key(self) -> str:
        """Identity from what the element is, not where it is: survives scrolling and layout shifts.
        Identical twins (same role, label and section) are told apart by order, in ScreenMap."""
        return f"{self.role}|{self.label.strip().lower()}|{self.region.lower()}"

    def line(self) -> str:
        text = f'#{self.id} {self.role} "{self.label}"'
        if self.value:
            text += f' = "{self.value[:60]}"'
        if self.focused:
            text += " *focused"
        if not self.enabled:
            text += " (disabled)"
        return text


@lru_cache(maxsize=16384)  # most of a screen is the same from one read to the next
def _hash(key: str) -> str:
    return hashlib.blake2s(key.encode(), digest_size=3).hexdigest()


def merge_texts(elements: list[Element], gap: int = 14) -> list[Element]:
    """Join text pieces that sit side by side on one line ("37" "°" -> "37°").
    Widgets often split one reading into many tiny text nodes."""
    out: list[Element] = []
    for el in elements:
        prev = out[-1] if out else None
        if prev is not None and prev.role == "text" and el.role == "text" and prev.region == el.region:
            px, py, pw, ph = prev.bbox
            x, y, w, h = el.bbox
            same_line = abs((py + ph / 2) - (y + h / 2)) <= max(6, min(ph, h) / 2)
            if same_line and -2 <= x - (px + pw) <= gap and len(prev.label) + len(el.label) < 160:
                glue = "" if (el.label[:1] in "°%:.,)" or prev.label[-1:] in "($") else " "
                prev.label = (prev.label + glue + el.label).strip()
                prev.bbox = (px, min(py, y), x + w - px, max(py + ph, y + h) - min(py, y))
                continue
        out.append(el)
    return out


class ScreenMap:
    """Elements of one screen state, with stable ids across updates."""

    def __init__(self, app: str, window: str, elements: list[Element], previous: ScreenMap | None = None):
        self.app = app
        self.window = window
        self.url = ""  # address of the page being shown, in a browser
        self.page_missing = False  # a web page is showing, but its contents could not be read
        self.elements: list[Element] = []
        self._assign_ids(elements, previous)
        self.by_id = {e.id: e for e in self.elements}

    def _assign_ids(self, elements: list[Element], previous: ScreenMap | None) -> None:
        def keyed(items):
            seen: dict[str, int] = {}
            out = []
            for e in items:
                k = e.key()
                seen[k] = seen.get(k, 0) + 1
                out.append((f"{k}#{seen[k]}" if seen[k] > 1 else k, e))
            return out

        old = {k: e.id for k, e in keyed(previous.elements)} if previous else {}
        used = set()
        for k, el in keyed(elements):
            el_id = old.get(k)
            if el_id is None or el_id in used:
                el_id = _hash(k)
                n = 0
                while el_id in used:  # rare collision: same key twice on one screen
                    n += 1
                    el_id = _hash(f"{k}#{n}")
            used.add(el_id)
            el.id = el_id
            self.elements.append(el)

    def shows(self, link: str) -> bool:
        """Is this the page at that address? If the page doesn't say, go by the address bar."""
        bar = next((e.value for e in self.elements if e.is_address_bar and e.value), "")
        here = self.url or bar
        return bool(here) and _place(here) == _place(link)

    def actionable(self) -> list[Element]:
        return [e for e in self.elements if e.actionable and e.enabled]

    def controls(self) -> list[Element]:
        """Controls inside the window. The menu bar is always there, even when the app can't be read."""
        return [e for e in self.actionable() if e.region != "menu bar" and not e.region.startswith("menu: ")]

    def focused(self) -> Element | None:
        return next((e for e in self.elements if e.focused), None)

    def text(self, max_lines: int = 400) -> str:
        """Compact text map, grouped by region, for the planner.

        Over the limit, loose text goes first: every control (button, link, field, row...)
        and heading is kept, so the planner never loses the thing it needs to click."""
        keep = self.elements
        if len(keep) > max_lines:
            important = [e for e in keep if e.role != "text"]
            room = max(0, max_lines - len(important))
            texts = [e for e in keep if e.role == "text"][:room]
            chosen = {id(e) for e in important[:max_lines]} | {id(e) for e in texts}
            keep = [e for e in self.elements if id(e) in chosen]
        lines = [f'app: {self.app} | window: "{self.window}"']
        region = None
        for el in keep:
            if el.region != region:
                region = el.region
                if region:
                    lines.append(f"## {region}")
            lines.append(el.line())
        if len(keep) < len(self.elements):
            lines.append(f"... {len(self.elements) - len(keep)} more lines of plain text not shown")
        return "\n".join(lines)

    @cached_property
    def plain(self) -> str:
        """Everything on it, ready for loose comparison with words.norm()."""
        return norm(self.text(max_lines=10_000))

    def signature(self) -> str:
        """Cheap fingerprint to tell whether anything changed."""
        h = hashlib.blake2s(digest_size=8)
        h.update(f"{self.app}|{self.window}".encode())
        for e in self.elements:  # content only: windows that move or animate still count as settled
            h.update(f"{e.role}|{e.label}|{e.value}|{e.focused}|{e.enabled}".encode())
        return h.hexdigest()

    def diff(self, before: ScreenMap) -> str:
        """Lines added (+), changed (~) and removed (-) since `before`."""
        old = before.by_id
        out = []
        if (self.app, self.window) != (before.app, before.window):
            out.append(f'~ app: {self.app} | window: "{self.window}"')
        for e in self.elements:
            prev = old.get(e.id)
            if prev is None:
                out.append("+ " + e.line())
            elif (prev.value, prev.focused, prev.enabled) != (e.value, e.focused, e.enabled):
                out.append("~ " + e.line())
        for i in old:
            if i not in self.by_id:
                out.append(f"- #{i}")
        return "\n".join(out)

    def __len__(self) -> int:
        return len(self.elements)
