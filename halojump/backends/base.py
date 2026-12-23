"""What every backend provides: read the screen as a ScreenMap, and act on elements."""

from __future__ import annotations

import time
from dataclasses import dataclass

from ..screenmap import Element, ScreenMap


@dataclass
class Shot:
    """A screenshot of the target window, and how to map its pixels back to the screen."""

    jpeg: bytes
    width: int
    height: int
    origin: tuple[float, float] = (0.0, 0.0)  # screen position of the image's top-left corner
    scale: float = 1.0  # screen points per image pixel

    def to_screen(self, x: float, y: float) -> tuple[int, int]:
        return int(self.origin[0] + x * self.scale), int(self.origin[1] + y * self.scale)


class Backend:
    name = "base"

    def snapshot(self, previous: ScreenMap | None = None) -> ScreenMap:
        raise NotImplementedError

    def click(self, el: Element) -> None:
        raise NotImplementedError

    def type_text(self, el: Element | None, text: str) -> None:
        raise NotImplementedError

    def click_with_mouse(self, el: Element) -> bool:
        """A real click where it is, for controls that say yes to being pressed and do nothing. False if there's no such thing."""
        return False

    def choose(self, menu: Element, option: str) -> str:
        """Pick an option of a list some other way, when clicking it had no effect. Says what it tried."""
        return ""

    def press(self, key: str) -> None:
        raise NotImplementedError

    def scroll(self, direction: str) -> None:
        raise NotImplementedError

    def open(self, target: str) -> None:
        raise NotImplementedError

    def close(self) -> None:
        pass

    def screenshot(self) -> Shot | None:
        """The target window as a JPEG, for apps the text map can't read. None if unavailable."""
        return None

    def click_at(self, x: float, y: float, shot: Shot) -> None:
        """Click a point given in screenshot pixels."""
        raise NotImplementedError

    def begin_watch(self) -> None:
        """Called right before an action. Backends with change events reset them here."""

    def focused_element(self) -> Element | None:
        """The element with keyboard focus. Backends can do this without a full read."""
        return self.snapshot().focused()

    def warm(self, app: str, launch: bool = False) -> None:
        """Get an app ready in the background, without bringing it forward."""

    def set_control(self, name: str, value: str) -> str:
        """Change something about the computer itself, like dark mode, and say how it is now."""
        raise RuntimeError(f"{name} can't be changed here")

    def current_app(self) -> str:
        """Name of the app that keys would go to."""
        return ""

    manages_windows = False  # can it do what manage.py understands?

    def running_apps(self) -> list[str]:
        """Names of the apps that are open."""
        return []

    private_ok = False  # did the user ask for an incognito or private window?

    def use_app(self, name: str) -> bool:
        """Work in this app from now on. False if this backend can't switch apps."""
        return False

    def new_task(self) -> None:
        """A new request starts: forget which app the last one opened, and follow what's in front."""

    def wait_for_change(
        self, before: ScreenMap | None, timeout: float = 1.5, interval: float = 0.0, settle: float = 0.0
    ) -> ScreenMap:
        """Re-read until the screen differs from `before`, then until two reads in a row
        match (it stopped moving). No fixed pauses: `timeout` is only a ceiling."""
        deadline = time.monotonic() + timeout
        current = self.snapshot(before)
        if before is not None:
            sig = before.signature()
            while current.signature() == sig and time.monotonic() < deadline:
                current = self.snapshot(before)
            if current.signature() == sig:
                return current  # nothing changed within the ceiling
        while time.monotonic() < deadline:  # changed: read until stable
            nxt = self.snapshot(current)
            if settled(current, nxt):
                return nxt
            current = nxt
        return current

    def wait_until(
        self, predicate, timeout: float = 1.5, previous: ScreenMap | None = None, quiet: float | None = None
    ) -> ScreenMap:
        """Re-read until predicate(screen) is true, or the ceiling passes. With `quiet`, also give up
        once nothing has changed for that long: whatever we want isn't on its way."""
        moved = time.monotonic()
        deadline = time.monotonic() + timeout
        current = self.snapshot(previous)
        while not predicate(current) and time.monotonic() < deadline:
            nxt = self.snapshot(current)
            if quiet is not None:
                if not settled(current, nxt):
                    moved = time.monotonic()
                elif time.monotonic() - moved > quiet:
                    return nxt
            current = nxt
        return current


def settled(a: ScreenMap, b: ScreenMap) -> bool:
    """Has the screen stopped changing in ways that matter? Pages with a running clock, an ad or a
    playing video are never identical twice, so compare which things are there, not every value."""
    if a.signature() == b.signature():
        return True
    x, y = ({(e.role, e.label) for e in m.elements} for m in (a, b))
    if min(len(x), len(y)) < 30:
        return False  # small screens: every change counts
    return len(x & y) >= 0.94 * len(x | y)


def normalize_key(key: str) -> list[str]:
    """'cmd+shift+a' -> ['cmd', 'shift', 'a'] with common spellings unified."""
    aliases = {
        "command": "cmd",
        "control": "ctrl",
        "option": "alt",
        "opt": "alt",
        "return": "enter",
        "esc": "escape",
        "backspace": "delete",
        "del": "delete",
    }
    return [aliases.get(p.strip().lower(), p.strip().lower()) for p in key.split("+") if p.strip()]
