"""macOS backend: reads apps through the Accessibility API (no screenshots) and
acts on elements directly, falling back to synthetic mouse/keyboard events.

Needs: pip install pyobjc-framework-ApplicationServices pyobjc-framework-Quartz
       pyobjc-framework-Cocoa
and Accessibility permission for your terminal app:
System Settings > Privacy & Security > Accessibility.
"""

from __future__ import annotations

import os
import re
import subprocess
import time

from ..screenmap import Element, ScreenMap, merge_texts, short_role
from .base import Backend, Shot, normalize_key

TERMINALS = {
    "Terminal",
    "iTerm2",
    "Warp",
    "Ghostty",
    "Alacritty",
    "kitty",
    "WezTerm",
    "Hyper",
    "Tabby",
    "Code",
    "Visual Studio Code",
    "Cursor",
    "Claude",
    "Halo Jump",
}  # Halo Jump = our own menu-bar app
PRIVATE_TITLE = re.compile(r"\((incognito|inprivate|private)[^)]*\)\s*$|\[inprivate\]|\bprivate browsing\b", re.I)
PRIVATE_BADGE = re.compile(r"^(you.re )?(incognito|inprivate|private)( browsing| mode| window)?(\s*\(?\d+.*)?$", re.I)
BROWSERS = {
    "com.apple.Safari",
    "com.apple.SafariTechnologyPreview",
    "com.google.Chrome",
    "com.google.Chrome.canary",
    "company.thebrowser.Browser",
    "company.thebrowser.dia",
    "com.brave.Browser",
    "com.microsoft.edgemac",
    "org.mozilla.firefox",
    "org.mozilla.firefoxdeveloperedition",
    "com.operasoftware.Opera",
    "com.vivaldi.Vivaldi",
    "com.kagi.kagimacOS",
    "app.zen-browser.zen",
    "org.chromium.Chromium",
    "net.imput.helium",
}
LINK_APPS = {
    "spotify": "Spotify",
    "music": "Music",
    "slack": "Slack",
    "discord": "Discord",
    "notion": "Notion",
    "obsidian": "Obsidian",
    "vscode": "Visual Studio Code",
    "zoommtg": "zoom.us",
    "facetime": "FaceTime",
    "maps": "Maps",
    "mailto": "Mail",
    "sms": "Messages",
    "tel": "FaceTime",
}
CHEAP = ["AXRole", "AXChildren", "AXPosition", "AXSize"]
DETAIL = ["AXSubrole", "AXTitle", "AXDescription", "AXValue", "AXPlaceholderValue", "AXFocused", "AXEnabled", "AXHelp"]
# Plain layout boxes: no labels worth reading. Most nodes on a web page are these.
PLAIN = {
    "AXGroup",
    "AXScrollArea",
    "AXSplitGroup",
    "AXLayoutArea",
    "AXList",
    "AXGenericElement",
    "AXSection",
    "AXDiv",
    "AXParagraph",
    "AXCell",
    "AXColumn",
}
ATTRS = [
    "AXRole",
    "AXSubrole",
    "AXTitle",
    "AXDescription",
    "AXValue",
    "AXPlaceholderValue",
    "AXPosition",
    "AXSize",
    "AXFocused",
    "AXEnabled",
    "AXChildren",
    "AXHelp",
]
CONTAINERS = {
    "AXSheet": "dialog",
    "AXDialog": "dialog",
    "AXToolbar": "toolbar",
    "AXGroup": "",
    "AXScrollArea": "",
    "AXSplitGroup": "",
    "AXTabGroup": "tabs",
    "AXOutline": "list",
    "AXTable": "table",
    "AXList": "list",
    "AXWebArea": "page",
    "AXPopover": "popover",
    "AXMenu": "menu",
    "AXForm": "form",
    "AXLandmarkNavigation": "nav",
    "AXLandmarkMain": "main",
}
SKIP_ROLES = {
    "AXUnknown",
    "AXLayoutArea",
    "AXLayoutItem",
    "AXMatte",
    "AXGrowArea",
    "AXSplitter",
    "AXRuler",
    "AXScrollBar",
    "AXValueIndicator",
    "AXBusyIndicator",
    "AXProgressIndicator",
}

KEYCODES = {
    "a": 0,
    "s": 1,
    "d": 2,
    "f": 3,
    "h": 4,
    "g": 5,
    "z": 6,
    "x": 7,
    "c": 8,
    "v": 9,
    "b": 11,
    "q": 12,
    "w": 13,
    "e": 14,
    "r": 15,
    "y": 16,
    "t": 17,
    "1": 18,
    "2": 19,
    "3": 20,
    "4": 21,
    "6": 22,
    "5": 23,
    "=": 24,
    "9": 25,
    "7": 26,
    "-": 27,
    "8": 28,
    "0": 29,
    "]": 30,
    "o": 31,
    "u": 32,
    "[": 33,
    "i": 34,
    "p": 35,
    "enter": 36,
    "l": 37,
    "j": 38,
    "'": 39,
    "k": 40,
    ";": 41,
    "\\": 42,
    ",": 43,
    "/": 44,
    "n": 45,
    "m": 46,
    ".": 47,
    "tab": 48,
    "space": 49,
    "`": 50,
    "delete": 51,
    "escape": 53,
    "left": 123,
    "right": 124,
    "down": 125,
    "up": 126,
}


class AccessibilityError(RuntimeError):
    pass


class MacBackend(Backend):
    name = "macos"

    def __init__(
        self,
        app: str | None = None,
        max_nodes: int = 3000,
        budget_s: float = 0.6,
        max_texts: int = 60,
        need_permission: bool = True,
    ):
        import AppKit
        import ApplicationServices as AS  # noqa: N812
        import Quartz

        self.AS, self.AppKit, self.Q = AS, AppKit, Quartz
        if need_permission and not AS.AXIsProcessTrusted():
            raise AccessibilityError(
                "Halo Jump needs Accessibility permission. Open System Settings > Privacy & Security > Accessibility, "
                "turn on your terminal app (Terminal, iTerm2, ...), then run again."
            )
        self._need_permission = need_permission
        self.app_name = self._default_app = app
        self.find_app = lambda said: ""  # "chrome" -> "Google Chrome", filled in at startup
        self.pages: dict[str, str] = {}  # System Settings pages, filled in at startup
        self.schemes: dict[str, str] = {}  # link scheme -> installed app name, filled in at startup
        self._wont_come = (0, 0.0)  # an app macOS wouldn't bring forward, and until when not to insist
        self.max_nodes, self.budget_s, self.max_texts = max_nodes, budget_s, max_texts
        try:  # no single accessibility call may block longer than this (default is 6 s)
            AS.AXUIElementSetMessagingTimeout(AS.AXUIElementCreateSystemWide(), 0.6)
        except Exception:
            pass
        self._app = None  # NSRunningApplication
        self._url = ""
        self._web_apps: dict[int, bool] = {}
        self._web_ready: set[int] = set()  # pids whose page we've read, or waited long enough for
        self._web_retry: dict[
            int, tuple[float, float]
        ] = {}  # pid -> when to try its tree again, and the wait after that
        self._last_full: dict[int, float] = {}  # pid -> when its contents could last be read
        self._thin_since: dict[int, float] = {}  # pid -> since when it has shown nothing
        self._web_enabled: set[int] = set()  # pids whose accessibility tree we switched on
        self._just_launched = False  # Halo Jump opened the app itself: give it time to show a window
        self.stats = {"nodes_read": 0, "batched": 0, "one_by_one": 0}
        self._observer = None  # AXObserver for the current app: change events instead of polling
        self._observer_pid = None
        self._events = 0

    # ------------------------------------------------------------- targeting
    def _pump(self, seconds: float = 0.0) -> None:
        """Let AppKit process events. Without a run loop, a command-line process never
        sees apps that launched after it started."""
        try:
            Foundation = __import__("Foundation")
            Foundation.NSRunLoop.currentRunLoop().runUntilDate_(
                Foundation.NSDate.dateWithTimeIntervalSinceNow_(seconds)
            )
        except Exception:
            time.sleep(seconds)

    def warm(self, app: str, launch: bool = False) -> None:
        """Start an app behind your windows if it's closed, and have a web-based one (Discord, Slack,
        Spotify) build its accessibility tree now, so its first read doesn't have to wait."""
        found = self._running(app)
        if found is None and launch:
            subprocess.run(["/usr/bin/open", "-g", "-a", app], check=False, capture_output=True, timeout=3)
            found = self._running(app)
        if found is not None and self._draws_web(found):
            self._enable_web_access(found, self.AS.AXUIElementCreateApplication(found.processIdentifier()))

    def new_task(self) -> None:
        if not self.AS.AXIsProcessTrusted():
            raise AccessibilityError("Halo Jump needs the Accessibility permission. Open Settings here and allow it.")
        self.app_name = self._default_app

    def _running(self, name: str):
        want = name.lower().removesuffix(".app")
        self._pump(0)
        apps = list(self.AppKit.NSWorkspace.sharedWorkspace().runningApplications())
        names = [(a, (a.localizedName() or "").lower()) for a in apps]
        for a, n in names:  # exact name first
            if n == want:
                return a
        for a, n in names:  # then "chrome" -> "Google Chrome", "vscode"-style partials
            if want in n and a.activationPolicy() == 0:  # 0 = regular app with a Dock icon
                return a
        # Fresh lookup by process name, in case AppKit's list is still stale.
        try:
            out = subprocess.run(
                ["pgrep", "-ix", name.removesuffix(".app")], capture_output=True, text=True, timeout=2
            ).stdout.split()
            if out:
                return self.AppKit.NSRunningApplication.runningApplicationWithProcessIdentifier_(int(out[0]))
        except Exception:
            pass
        return None

    def _front_app(self):
        """Frontmost app with a normal window that isn't a terminal or editor running Halo Jump."""
        Q = self.Q
        infos = (
            Q.CGWindowListCopyWindowInfo(
                Q.kCGWindowListOptionOnScreenOnly | Q.kCGWindowListExcludeDesktopElements, Q.kCGNullWindowID
            )
            or []
        )
        for info in infos:  # ordered front to back
            if info.get("kCGWindowLayer", 1) != 0:
                continue
            owner = info.get("kCGWindowOwnerName", "")
            if owner in TERMINALS or owner in ("Window Server", "Dock"):
                continue
            pid = info.get("kCGWindowOwnerPID")
            app = self.AppKit.NSRunningApplication.runningApplicationWithProcessIdentifier_(pid)
            if app is not None:
                return app
        return self.AppKit.NSWorkspace.sharedWorkspace().frontmostApplication()

    def _target(self):
        if self.app_name:
            app = self._running(self.app_name)
            if app is None:
                subprocess.run(["open", "-a", self.app_name], check=False)
                self._just_launched = True
                deadline = time.monotonic() + 5.0  # ceiling for a cold app launch
                while time.monotonic() < deadline:
                    self._pump(0.02)  # let macOS deliver the launch, then check again
                    app = self._running(self.app_name)
                    if app is not None:
                        break
            if app is None:
                raise AccessibilityError(f"Could not find or open the app {self.app_name!r}")
            self._app = app
        else:
            self._app = self._front_app()
        return self._app

    def _in_front(self) -> bool:
        """Is the target app in front? The app itself answers in microseconds; ask macOS only if it doesn't."""
        try:
            root = self.AS.AXUIElementCreateApplication(self._app.processIdentifier())
            err, front = self.AS.AXUIElementCopyAttributeValue(root, "AXFrontmost", None)
            if err == 0:
                return bool(front)
        except Exception:
            pass
        return self._frontmost_pid() == self._app.processIdentifier()

    def _bring_forward(self) -> None:
        """Through Accessibility, which macOS always honors, unlike activation requests from the background."""
        try:
            root = self.AS.AXUIElementCreateApplication(self._app.processIdentifier())
            self.AS.AXUIElementSetAttributeValue(root, "AXFrontmost", True)
        except Exception:
            pass

    def current_app(self) -> str:
        return self._target().localizedName() or ""

    def running_apps(self) -> list[str]:
        self._pump(0)
        apps = self.AppKit.NSWorkspace.sharedWorkspace().runningApplications()
        names = [a.localizedName() for a in apps if a.activationPolicy() == 0]
        return sorted({n for n in names if n and n not in TERMINALS})

    # ---- private windows: only when asked for
    def _windows(self, app) -> list:
        root = self.AS.AXUIElementCreateApplication(app.processIdentifier())
        err, windows = self.AS.AXUIElementCopyAttributeValue(root, "AXWindows", None)
        return list(windows or []) if err == 0 else []

    def _is_private(self, window) -> bool:
        """Browsers say so in the window title, or with a badge in the toolbar."""
        if PRIVATE_TITLE.search(self._text(self._attrs(window, ["AXTitle"]).get("AXTitle"))):
            return True
        stack, seen = [window], 0
        while stack and seen < 150:
            el = stack.pop()
            seen += 1
            a = self._attrs(el, ["AXRole", "AXTitle", "AXDescription", "AXChildren"])
            role = self._text(a.get("AXRole"))
            if role == "AXWebArea":
                continue  # the page can say anything; only the browser's own controls count
            label = self._text(a.get("AXTitle")) or self._text(a.get("AXDescription"))
            if role in ("AXButton", "AXPopUpButton", "AXMenuButton") and PRIVATE_BADGE.match(label):
                return True
            stack.extend(a.get("AXChildren") or [])
        return False

    def _leave_private(self, app) -> bool:
        """Links open in the browser's latest window. If that's a private one and nobody asked for private,
        switch to a normal window first. False if there's no normal window to switch to."""
        if self.private_ok or not self.is_browser(app):
            return True
        try:
            root = self.AS.AXUIElementCreateApplication(app.processIdentifier())

            def focused():
                err, w = self.AS.AXUIElementCopyAttributeValue(root, "AXFocusedWindow", None)
                return w if err == 0 else None

            now = focused()
            if now is None or not self._is_private(now):
                return True
            normal = next((w for w in self._windows(app) if not self._is_private(w)), None)
            if normal is None:
                return False
            self.AS.AXUIElementSetAttributeValue(normal, "AXMinimized", False)
            self.AS.AXUIElementSetAttributeValue(root, "AXFrontmost", True)
            self.AS.AXUIElementPerformAction(normal, "AXRaise")
            self.AS.AXUIElementSetAttributeValue(normal, "AXMain", True)
            deadline = time.monotonic() + 0.6
            while time.monotonic() < deadline:
                w = focused()
                if w is not None and not self._is_private(w):
                    return True
                self._pump(0.01)
            return False
        except Exception:
            return True

    def _wait_for_window(self, name: str, ceiling: float = 8.0) -> None:
        """An app can be running with nothing to see. Move on the moment it has a window, ask for one again if
        it doesn't, and say so if none comes, instead of taking its name in the menu bar for success."""
        start, asked, app = time.monotonic(), False, None
        while time.monotonic() - start < ceiling:
            app = self._running(name)
            if app is not None:
                root = self.AS.AXUIElementCreateApplication(app.processIdentifier())
                err, windows = self.AS.AXUIElementCopyAttributeValue(root, "AXWindows", None)
                if err == 0 and windows:
                    return
                if err == -25211:  # no Accessibility permission: can't tell
                    return
                if not asked and time.monotonic() - start > 2.0:
                    asked = True
                    subprocess.run(["open", "-a", name], check=False)
            self._pump(0.05)
        raise RuntimeError(
            f"{name} is running but hasn't opened a window. It may be stuck: quit it and try again."
            if app is not None
            else f"{name} didn't start."
        )

    def _open_in_browser(self, app, url: str = "") -> None:
        """Open an address in this browser, or just make sure a normal window is up."""
        bundle = self._bundle(app)
        if self._leave_private(app):
            if url:
                subprocess.run(["open", "-b", bundle, url], check=False)
        elif "safari" in bundle.lower() or "mozilla" in bundle.lower():
            subprocess.run(["open", "-b", bundle, *([url] if url else [])], check=False)
        else:  # Chromium browsers: ask the running one for a new, normal window
            subprocess.run(["open", "-n", "-b", bundle, "--args", "--new-window", *([url] if url else [])], check=False)

    def use_app(self, name: str) -> bool:
        """Work in this app now: bring it forward, or start it if it's closed."""
        app = self._running(name)
        if app is None:
            self.open(name)
            return True
        self.app_name, self._app = name, app
        try:
            root = self.AS.AXUIElementCreateApplication(app.processIdentifier())
            err, windows = self.AS.AXUIElementCopyAttributeValue(root, "AXWindows", None)
            if err == 0 and not windows:  # running with every window closed: opening it brings one back
                self.open(name)
                return True
        except Exception:
            pass
        self._bring_forward()
        if self.is_browser(app):
            self._open_in_browser(app)
        return True

    def _frontmost_pid(self) -> int | None:
        """The app in front right now. LaunchServices (lsappinfo) is always current; AppKit's answer can
        be stale in a command-line process, which has no main run loop. (Same approach as Freefall #236.)"""
        try:
            asn = subprocess.run(
                ["/usr/bin/lsappinfo", "front"], capture_output=True, text=True, timeout=1
            ).stdout.strip()
            if asn:
                info = subprocess.run(
                    ["/usr/bin/lsappinfo", "info", "-only", "pid", asn], capture_output=True, text=True, timeout=1
                ).stdout
                m = re.search(r'"pid"\s*=\s*(\d+)', info)
                if m:
                    return int(m.group(1))
        except Exception:
            pass
        self._pump(0)
        try:
            return int(self.AppKit.NSWorkspace.sharedWorkspace().frontmostApplication().processIdentifier())
        except Exception:
            return None

    def _activate(self) -> bool:
        """Bring the target app to the front and confirm it. True if it's in front. Keys go to the app itself either
        way, so when macOS won't have it, that's found out once and not waited for before every key."""
        if self._app is None:
            return False
        if self._in_front():
            return True
        pid = self._app.processIdentifier()
        self._bring_forward()
        stuck = self._wont_come[0] == pid and time.monotonic() < self._wont_come[1]
        came = self._came(0.05 if stuck else 0.25)
        if came or stuck:
            return came
        self._app.activateWithOptions_(self.AppKit.NSApplicationActivateIgnoringOtherApps)
        if self._came(0.15):
            return True
        bundle = self._bundle(self._app)
        if bundle and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9.\-]*", bundle):
            for cmd in (
                ["/usr/bin/open", "-b", bundle],  # quick: LaunchServices brings it forward
                ["osascript", "-e", f'tell application id "{bundle}" to activate'],  # last resort
            ):
                subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                if self._came(0.5):
                    return True
        self._wont_come = (pid, time.monotonic() + 20)
        return False

    def _came(self, seconds: float) -> bool:
        """Is it in front within this time? Accessibility is asked first; LaunchServices gets the last word."""
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            if self._in_front():
                return True
            self._pump(0.005)
        return self._frontmost_pid() == self._app.processIdentifier()

    def _post_to_app(self, ev) -> None:
        """Keyboard and scroll events go straight to the target app's process, so they can't land
        in whatever window happens to be in front (like your terminal)."""
        Q = self.Q
        pid = self._app.processIdentifier() if self._app is not None else None
        if pid is not None and hasattr(Q, "CGEventPostToPid"):
            Q.CGEventPostToPid(pid, ev)
            return
        if pid is not None and self._frontmost_pid() != pid:
            raise AccessibilityError(
                f"{self._app.localizedName()} isn't in front, so Halo Jump didn't type "
                "(the keys would have gone to another app)."
            )
        Q.CGEventPost(Q.kCGHIDEventTap, ev)

    def _window_owner_at(self, x: float, y: float) -> int | None:
        """pid of the frontmost normal window under a screen point."""
        Q = self.Q
        infos = (
            Q.CGWindowListCopyWindowInfo(
                Q.kCGWindowListOptionOnScreenOnly | Q.kCGWindowListExcludeDesktopElements, Q.kCGNullWindowID
            )
            or []
        )
        for i in infos:  # front to back
            if i.get("kCGWindowLayer", 1) != 0:
                continue
            b = i.get("kCGWindowBounds") or {}
            if b.get("X", 0) <= x <= b.get("X", 0) + b.get("Width", 0) and b.get("Y", 0) <= y <= b.get("Y", 0) + b.get(
                "Height", 0
            ):
                return i.get("kCGWindowOwnerPID")
        return None

    # ------------------------------------------------------------- reading
    def _attrs(self, el, names=None) -> dict:
        AS = self.AS
        names = names or ATTRS
        self.stats["nodes_read"] += 1
        try:
            err, values = AS.AXUIElementCopyMultipleAttributeValues(el, names, 0, None)
            if err == 0 and values is not None:
                self.stats["batched"] += 1
                out = {}
                for name, v in zip(names, values):
                    # Missing attributes come back as AXValue error objects; drop them.
                    if v is not None and "AXValueRef" in type(v).__name__ and name not in ("AXPosition", "AXSize"):
                        continue
                    out[name] = v
                return out
        except Exception:
            pass
        self.stats["one_by_one"] += 1
        out = {}
        for name in names:
            try:
                err, v = AS.AXUIElementCopyAttributeValue(el, name, None)
                if err == 0:
                    out[name] = v
            except Exception:
                continue
        return out

    def _point(self, v, kind):
        try:
            ok, val = self.AS.AXValueGetValue(v, kind, None)
            return val if ok else None
        except Exception:
            return None

    def _bbox(self, a: dict) -> tuple[int, int, int, int] | None:
        pos, size = a.get("AXPosition"), a.get("AXSize")
        if pos is None or size is None:
            return None
        p = self._point(pos, self.AS.kAXValueCGPointType)
        s = self._point(size, self.AS.kAXValueCGSizeType)
        if p is None or s is None:
            return None
        return int(p.x), int(p.y), int(s.width), int(s.height)

    @staticmethod
    def _text(v) -> str:
        if v is None:
            return ""
        if isinstance(v, (str, int, float, bool)):
            return str(v)
        try:
            return str(v) if "NSString" in type(v).__name__ or "unicode" in type(v).__name__.lower() else ""
        except Exception:
            return ""

    # ------------------------------------------------------------- web content
    def _bundle(self, app) -> str:
        try:
            return str(app.bundleIdentifier() or "")
        except Exception:
            return ""

    def is_browser(self, app=None) -> bool:
        app = app or self._app
        return app is not None and self._bundle(app) in BROWSERS

    def _draws_web(self, app) -> bool:
        """Is this app a web page in a window (Discord, Slack, Spotify, VS Code, Notion...)? Told by the
        engine it ships with, not by name. Those build their accessibility tree only once asked."""
        pid = app.processIdentifier()
        if pid not in self._web_apps:
            found = self.is_browser(app)
            try:
                frameworks = os.path.join(str(app.bundleURL().path()), "Contents", "Frameworks")
                found = found or any(re.search(r"electron|chromium", n, re.I) for n in os.listdir(frameworks))
            except Exception:
                pass
            self._web_apps[pid] = found
        return self._web_apps[pid]

    def _enable_web_access(self, app, root) -> bool:
        """Chromium browsers and Electron apps (Chrome, Arc, Brave, Edge, Slack, Discord,
        VS Code, Notion...) only build their accessibility tree when an assistive app asks.
        Firefox listens to AXEnhancedUserInterface instead. Returns True the first time."""
        pid = app.processIdentifier()
        if pid in self._web_enabled:
            return False
        self._web_enabled.add(pid)
        AS = self.AS
        try:  # the result can't be trusted: Electron may report failure even when this worked
            AS.AXUIElementSetAttributeValue(root, "AXManualAccessibility", True)
        except Exception:
            pass
        if "mozilla" in self._bundle(app).lower():
            try:
                AS.AXUIElementSetAttributeValue(root, "AXEnhancedUserInterface", True)
            except Exception:
                pass
        return True

    def _descendant_text(self, el, max_nodes: int = 12) -> str:
        """Label for icon-only links and buttons: the first text found a few levels down."""
        names = ["AXRole", "AXValue", "AXTitle", "AXDescription", "AXChildren"]
        stack, seen = list(reversed(list(self._attrs(el, ["AXChildren"]).get("AXChildren") or []))), 0
        parts = []
        while stack and seen < max_nodes:
            node = stack.pop()
            seen += 1
            a = self._attrs(node, names)
            t = (
                self._text(a.get("AXValue"))
                if self._text(a.get("AXRole")) == "AXStaticText"
                else (self._text(a.get("AXTitle")) or self._text(a.get("AXDescription")))
            )
            if t.strip():
                parts.append(t.strip())
                if sum(len(p) for p in parts) > 60:
                    break
            stack.extend(reversed(list(a.get("AXChildren") or [])))
        return " ".join(parts)[:80]

    # ------------------------------------------------------------- reading
    def _menu_bar(self, root, elements: list[Element]) -> None:
        """Top menu bar items, plus the items of a menu that is open right now."""
        AS = self.AS
        try:
            err, bar = AS.AXUIElementCopyAttributeValue(root, "AXMenuBar", None)
        except Exception:
            return
        if err != 0 or bar is None:
            return
        for item in list(self._attrs(bar).get("AXChildren") or [])[1:]:  # skip the Apple menu
            a = self._attrs(item)
            name = self._text(a.get("AXTitle"))
            box = self._bbox(a) or (0, 0, 0, 0)
            if not name:
                continue
            elements.append(Element("menu", name, "", box, "menu bar", False, a.get("AXEnabled") is not False, item))
            try:
                err, selected = AS.AXUIElementCopyAttributeValue(item, "AXSelected", None)
            except Exception:
                selected = False
            if not selected:
                continue
            for menu in a.get("AXChildren") or []:
                for mi in self._attrs(menu).get("AXChildren") or []:
                    ma = self._attrs(mi)
                    label = self._text(ma.get("AXTitle"))
                    if label:
                        elements.append(
                            Element(
                                "item",
                                label,
                                "",
                                self._bbox(ma) or box,
                                f"menu: {name}",
                                False,
                                ma.get("AXEnabled") is not False,
                                mi,
                            )
                        )

    def _walk(self, window, wa, max_nodes: int, budget_s: float, max_texts: int) -> list[Element]:
        wbox = self._bbox(wa) or (0, 0, 100000, 100000)
        self._url = ""
        elements: list[Element] = []
        texts = 0
        seen = 0
        deadline = time.monotonic() + budget_s
        # (element, region, depth, inside_actionable): text inside a link/button is its label, not a separate line
        stack = [(window, "", 0, False, False)]
        while stack and seen < max_nodes and time.monotonic() < deadline:
            el, region, depth, inside, web = stack.pop()
            seen += 1
            a = wa if el is window else self._attrs(el, CHEAP)
            role = self._text(a.get("AXRole"))
            if role in SKIP_ROLES:
                continue
            box = self._bbox(a)
            if box is not None and el is not window:
                x, y, w, h = box
                if (
                    w <= 1
                    or h <= 1
                    or x + w < wbox[0]
                    or y + h < wbox[1]
                    or x > wbox[0] + wbox[2]
                    or y > wbox[1] + wbox[3]
                ):
                    continue  # off-screen or scrolled out of view
            if el is not window and role not in PLAIN:
                a.update(self._attrs(el, DETAIL))
            elif el is not window and role == "AXCell":
                a.update(self._attrs(el, ["AXValue", "AXTitle", "AXDescription"]))
            title_t = self._text(a.get("AXTitle"))
            desc = self._text(a.get("AXDescription"))
            value = self._text(a.get("AXValue"))
            placeholder = self._text(a.get("AXPlaceholderValue"))
            help_t = self._text(a.get("AXHelp"))

            child_region = region
            if role in CONTAINERS:
                name = title_t or desc
                kind = CONTAINERS[role]
                if kind in ("dialog", "page") or name:
                    child_region = (f"{kind}: {name}" if kind and name else kind or name)[:50]

            sr = "secret" if self._text(a.get("AXSubrole")) == "AXSecureTextField" else short_role(role)
            child_inside = inside
            child_web = web or role == "AXWebArea"
            if role == "AXWebArea" and not web and not self._url:
                try:
                    err, url = self.AS.AXUIElementCopyAttributeValue(el, "AXURL", None)
                    self._url = (
                        str(url.absoluteString() if hasattr(url, "absoluteString") else url) if err == 0 and url else ""
                    )
                except Exception:
                    pass
            if el is not window and box is not None:
                if sr == "text":
                    label = value or title_t or desc
                    if label and not inside and texts < max_texts and len(label) <= 200:
                        texts += 1
                        elements.append(Element("text", label.strip()[:160], bbox=box, region=region, handle=el))
                elif sr in {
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
                    "head",
                }:
                    label = title_t or desc or placeholder or help_t
                    if sr in {"check", "radio"}:
                        val = "checked" if value in ("1", "True") else ""
                    elif sr == "secret":
                        val = "••••" if value else ""
                    elif sr in {"field", "area", "combo"}:
                        val = value[:80]
                    elif role == "AXPopUpButton":  # what's picked now
                        val = value[:80] if value != (title_t or desc) else ""
                    else:
                        val = ""
                    if sr in {"cell", "row"} and not label:
                        label = value[:80]
                    if not label and sr in {"btn", "link", "item", "tab", "head", "cell", "row", "menu"}:
                        label = self._descendant_text(el)
                    if label or sr in {"field", "area", "combo"}:
                        elements.append(
                            Element(
                                sr,
                                label.strip()[:80],
                                val,
                                box,
                                region,
                                bool(a.get("AXFocused")),
                                a.get("AXEnabled") is not False,
                                el,
                                web=web,
                            )
                        )
                    if sr in {"btn", "link", "head", "tab", "item", "menu"}:
                        child_inside = True
            children = a.get("AXChildren") or []
            if depth < 60:
                for child in reversed(list(children)):
                    stack.append((child, child_region, depth + 1, child_inside, child_web))
        return elements

    def snapshot(self, previous: ScreenMap | None = None) -> ScreenMap:
        AS = self.AS
        app = self._target()
        pid = app.processIdentifier()
        root = AS.AXUIElementCreateApplication(pid)
        self._enable_web_access(app, root)
        window = None
        errors = []
        deadline = time.monotonic() + (3.0 if self._just_launched else 0.5)  # ceilings, not waits
        while True:
            err, window = AS.AXUIElementCopyAttributeValue(root, "AXFocusedWindow", None)
            if err != 0 or window is None:
                errors.append(err)
                err2, windows = AS.AXUIElementCopyAttributeValue(root, "AXWindows", None)
                window = windows[0] if err2 == 0 and windows else None
                if window is None:
                    errors.append(err2 if err2 != 0 else "empty")
            if window is not None:
                break
            busy = -25204 in errors[-2:]  # kAXErrorCannotComplete: the app is busy, not windowless
            if not (self._just_launched or busy) or time.monotonic() > deadline:
                break
            self._pump(0.01)  # let macOS deliver events, then ask again
        self._just_launched = False
        app_name = app.localizedName() or "app"
        elements: list[Element] = []
        title = "(no window found)"
        if window is not None:
            web = self.is_browser(app)
            max_nodes = self.max_nodes * 3 if web else self.max_nodes
            budget = self.budget_s * 2.5 if web else self.budget_s
            max_texts = self.max_texts * 2 if web else self.max_texts
            wa = self._attrs(window)
            try:  # a window minimized to the Dock has nothing to read or click: bring it back
                err, small = AS.AXUIElementCopyAttributeValue(window, "AXMinimized", None)
                if err == 0 and bool(small):
                    AS.AXUIElementSetAttributeValue(window, "AXMinimized", False)
                    self._pump(0.02)
                    wa = self._attrs(window)
            except Exception:
                pass
            title = self._text(wa.get("AXTitle"))
            elements = self._walk(window, wa, max_nodes, budget, max_texts)

            def thin(els):  # nothing much yet, or a browser whose page hasn't been built yet
                return not any(e.web for e in els)

            draws_web = self._draws_web(app) and not self._bundle(app).startswith("com.apple.")
            # Chromium also switches the tree off again when nobody has read it for a while. The app then looks empty, so
            # ask for it anew, but not on every read: some windows really have nothing in them.
            again, pause = self._web_retry.get(pid, (0.0, 5.0))
            now = time.monotonic()
            if draws_web and thin(elements):
                since = self._thin_since.setdefault(pid, now)  # a page that's loading is empty too, but not for long
            else:
                since = now
                self._thin_since.pop(pid, None)
            idle = now - self._last_full.get(pid, now) > 60  # nobody has read it for a while: that's when it stops
            blank = now - since > (2.0 if self.is_browser(app) else 0.6)
            asleep = pid in self._web_ready and thin(elements) and (idle or blank) and now >= again
            if asleep:
                for value in (False, True):  # it's only noticed when it changes
                    try:
                        AS.AXUIElementSetAttributeValue(root, "AXManualAccessibility", value)
                        AS.AXUIElementSetAttributeValue(root, "AXEnhancedUserInterface", value)
                    except Exception:
                        pass
            if asleep or draws_web and pid not in self._web_ready and thin(elements):
                # The tree was just switched on and may still be building. Chromium-based apps
                # (Chrome, Spotify, Slack...) can take a second; some only answer to the older
                # AXEnhancedUserInterface switch. Re-read until it's there and stops growing (ceiling 4 s).
                try:
                    AS.AXUIElementSetAttributeValue(root, "AXEnhancedUserInterface", True)
                except Exception:
                    pass
                deadline = time.monotonic() + (2.5 if asleep else 4.0)
                last = -1
                while time.monotonic() < deadline:
                    self._pump(0.02)
                    wa = self._attrs(window)  # what's in it now, not when we started waiting
                    elements = self._walk(window, wa, max_nodes, budget, max_texts)
                    if not thin(elements) and len(elements) == last:
                        break
                    last = len(elements)
                if asleep and thin(elements):
                    self._web_retry[pid] = (time.monotonic() + pause, min(60.0, pause * 2))
            if draws_web and not thin(elements):
                self._web_retry.pop(pid, None)
                self._thin_since.pop(pid, None)
                self._last_full[pid] = time.monotonic()
            if draws_web:
                self._web_ready.add(pid)  # waited once; after this a missing page means use a screenshot
        else:
            codes = {
                -25204: "app busy / not responding to accessibility",
                -25211: "accessibility not enabled",
                -25205: "no window attribute",
                "empty": "no windows open",
                -25202: "invalid element",
            }
            last = errors[-1] if errors else "empty"
            title = f"(no window found: {codes.get(last, last)}. Is the window on another desktop or minimized?)"
        elements.sort(key=lambda e: (e.bbox[1] // 20, e.bbox[0]))  # reading order
        elements = merge_texts(elements)
        self._menu_bar(root, elements)
        screen = ScreenMap(app_name, title, elements, previous)
        screen.url = self._url if window is not None else ""
        # Only the toolbar could be read, not the page: the agent needs to look at a picture instead.
        screen.page_missing = window is not None and self._draws_web(app) and not any(e.web for e in elements)
        return screen

    # ------------------------------------------------------------- change events
    NOTIFICATIONS = (
        "AXFocusedUIElementChanged",
        "AXValueChanged",
        "AXTitleChanged",
        "AXFocusedWindowChanged",
        "AXWindowCreated",
        "AXUIElementDestroyed",
        "AXCreated",
        "AXLayoutChanged",
        "AXSelectedChildrenChanged",
        "AXLoadComplete",
        "AXRowCountChanged",
        "AXMenuOpened",
        "AXMenuClosed",
        "AXSelectedTextChanged",
        "AXSheetCreated",
        "AXExpandedChanged",
    )

    def _ensure_observer(self) -> bool:
        """Subscribe to the app's accessibility notifications, once per app."""
        # Opt-in until proven on more Macs: a callback the Python bridge doesn't accept
        # aborts the whole process, which no try/except can catch.
        if os.environ.get("HALO_EVENTS") != "1":
            return False
        app = self._app or self._target()
        pid = app.processIdentifier()
        if self._observer is not None and self._observer_pid == pid:
            return True
        try:
            AS = self.AS
            import CoreFoundation as CF
            import objc

            @objc.callbackFor(AS.AXObserverCreate)
            def callback(observer, element, notification, refcon):
                self._events += 1

            err, observer = AS.AXObserverCreate(pid, callback, None)
            if err != 0 or observer is None:
                return False
            root = AS.AXUIElementCreateApplication(pid)
            added = 0
            for n in self.NOTIFICATIONS:
                try:
                    if AS.AXObserverAddNotification(observer, root, n, None) == 0:
                        added += 1
                except Exception:
                    continue
            if not added:
                return False
            CF.CFRunLoopAddSource(
                CF.CFRunLoopGetCurrent(), AS.AXObserverGetRunLoopSource(observer), CF.kCFRunLoopDefaultMode
            )
            self._callback = callback  # keep a reference so it isn't garbage-collected
            self._observer, self._observer_pid = observer, pid
            return True
        except Exception:
            self._observer = None
            return False

    def _run_loop(self, seconds: float) -> None:
        try:
            import CoreFoundation as CF

            CF.CFRunLoopRunInMode(CF.kCFRunLoopDefaultMode, seconds, False)
        except Exception:
            self._pump(seconds)

    def begin_watch(self) -> None:
        """Call right before acting: start counting change events from zero."""
        if self._ensure_observer():
            self._run_loop(0)  # drain anything that happened before
            self._events = 0

    def wait_for_change(self, before, timeout: float = 1.5, interval: float = 0.0, settle: float = 0.0):
        if self._observer is None:
            if before is None:
                return self.snapshot(None)
            return super().wait_for_change(before, timeout, interval, settle)
        deadline = time.monotonic() + timeout
        while self._events == 0 and time.monotonic() < deadline:  # wait for the first change
            self._run_loop(0.01)
        if self._events:
            # Then until the app goes quiet for 60 ms (pages fire bursts of events), at most 0.6 s.
            quiet_until = time.monotonic() + 0.06
            hard_stop = time.monotonic() + 0.6
            seen = self._events
            while time.monotonic() < min(quiet_until, hard_stop):
                self._run_loop(0.01)
                if self._events != seen:
                    seen = self._events
                    quiet_until = time.monotonic() + 0.06
        return self.snapshot(before)

    def focused_element(self) -> Element | None:
        """The element with keyboard focus, in one call instead of reading the whole window."""
        AS = self.AS
        app = self._target()
        root = AS.AXUIElementCreateApplication(app.processIdentifier())
        self._enable_web_access(app, root)
        try:
            err, el = AS.AXUIElementCopyAttributeValue(root, "AXFocusedUIElement", None)
        except Exception:
            return None
        if err != 0 or el is None:
            return None
        a = self._attrs(el)
        hidden = self._text(a.get("AXSubrole")) == "AXSecureTextField"
        role = "secret" if hidden else short_role(self._text(a.get("AXRole")))
        label = (
            self._text(a.get("AXTitle"))
            or self._text(a.get("AXDescription"))
            or self._text(a.get("AXPlaceholderValue"))
        )
        e = Element(
            role,
            label[:80],
            "" if hidden else self._text(a.get("AXValue"))[:80],
            self._bbox(a) or (0, 0, 0, 0),
            "",
            True,
            a.get("AXEnabled") is not False,
            el,
            web=self.is_browser(app),
        )
        e.id = "focused"
        return e

    # ------------------------------------------------------------- screenshots
    def screenshot(self) -> Shot | None:
        """Capture only the target app's front window. Needs Screen Recording permission."""
        Q, AK = self.Q, self.AppKit
        try:
            if hasattr(Q, "CGPreflightScreenCaptureAccess") and not Q.CGPreflightScreenCaptureAccess():
                if hasattr(Q, "CGRequestScreenCaptureAccess"):
                    Q.CGRequestScreenCaptureAccess()  # shows the macOS prompt once
                raise AccessibilityError(
                    "Screenshots need Screen Recording permission: System Settings > Privacy & Security > "
                    "Screen Recording > turn on your terminal app, then quit and reopen it."
                )
        except AccessibilityError:
            raise
        except Exception:
            pass
        app = self._app or self._target()
        pid = app.processIdentifier()
        infos = (
            Q.CGWindowListCopyWindowInfo(
                Q.kCGWindowListOptionOnScreenOnly | Q.kCGWindowListExcludeDesktopElements, Q.kCGNullWindowID
            )
            or []
        )

        def area(i):
            b = i.get("kCGWindowBounds") or {}
            return float(b.get("Width", 0)) * float(b.get("Height", 0))

        wins = [i for i in infos if i.get("kCGWindowOwnerPID") == pid and i.get("kCGWindowLayer", 1) == 0]
        # Skip popups, tooltips and status bubbles: they're tiny windows of the same app.
        real = [
            i
            for i in wins
            if (i.get("kCGWindowBounds") or {}).get("Width", 0) >= 200
            and (i.get("kCGWindowBounds") or {}).get("Height", 0) >= 150
        ]
        if not real:
            return None
        # Front-to-back order: prefer the frontmost real window, unless a much bigger one sits right behind it.
        win = real[0]
        if len(real) > 1 and area(real[1]) > 4 * area(win):
            win = real[1]
        b = win.get("kCGWindowBounds") or {}
        img = Q.CGWindowListCreateImage(
            Q.CGRectNull,
            Q.kCGWindowListOptionIncludingWindow,
            win["kCGWindowNumber"],
            Q.kCGWindowImageBoundsIgnoreFraming | Q.kCGWindowImageNominalResolution,
        )
        if img is None:
            return None
        rep = AK.NSBitmapImageRep.alloc().initWithCGImage_(img)
        jpeg_type = getattr(AK, "NSBitmapImageFileTypeJPEG", getattr(AK, "NSJPEGFileType", 3))
        data = rep.representationUsingType_properties_(jpeg_type, {AK.NSImageCompressionFactor: 0.6})
        pw, ph = int(Q.CGImageGetWidth(img)), int(Q.CGImageGetHeight(img))
        scale = float(b.get("Width", pw)) / pw if pw else 1.0
        return Shot(bytes(data), pw, ph, (float(b.get("X", 0)), float(b.get("Y", 0))), scale)

    def click_at(self, x: float, y: float, shot: Shot) -> None:
        self._mouse_click(*shot.to_screen(x, y))

    # ------------------------------------------------------------- acting
    def _perform(self, el: Element, action: str) -> bool:
        try:
            err = self.AS.AXUIElementPerformAction(el.handle, action)
        except Exception:
            return False
        # Opening a menu blocks the call until the menu closes, so it "times out" (-25204)
        # even though it worked. Don't treat that as failure, or we'd click it a second time.
        return err == 0 or (err == -25204 and el.role in {"menu", "item", "combo"})

    def _set(self, el: Element, attr: str, value) -> bool:
        try:
            return self.AS.AXUIElementSetAttributeValue(el.handle, attr, value) == 0
        except Exception:
            return False

    def _mouse_click(self, x: int, y: int) -> None:
        Q = self.Q
        self._activate()
        pid = self._app.processIdentifier() if self._app is not None else None
        owner = self._window_owner_at(x, y)
        if pid is not None and owner is not None and owner != pid:
            raise AccessibilityError(
                f"Another app's window is on top of {self._app.localizedName()} at "
                f"({x},{y}), so Halo Jump didn't click there."
            )
        for kind in (Q.kCGEventMouseMoved, Q.kCGEventLeftMouseDown, Q.kCGEventLeftMouseUp):
            ev = Q.CGEventCreateMouseEvent(None, kind, (x, y), Q.kCGMouseButtonLeft)
            Q.CGEventPost(Q.kCGHIDEventTap, ev)
            time.sleep(0.01)  # input pacing: apps can drop mouse events fired back-to-back

    def click(self, el: Element) -> None:
        if el.role in {"field", "area", "combo", "secret"} and self._set(el, "AXFocused", True):
            return  # pressing a text box does nothing in Chrome, and what's typed next would go elsewhere
        if el.web and el.role in {"row", "cell"} and el.bbox[2] > 0 and el.bbox[3] > 0:
            # Web apps (Spotify, Discord) say yes to being "selected" or pressed here and then do nothing.
            # A real click works, as long as nothing else covers the spot.
            pid = self._app.processIdentifier() if self._app is not None else None
            if pid is not None and self._window_owner_at(*el.center) == pid:
                return self._mouse_click(*el.center)
        elif el.role in {"row", "cell"} and not el.web and self._set(el, "AXSelected", True):
            return
        if self._perform(el, "AXPress"):
            return
        self._mouse_click(*el.center)

    def click_with_mouse(self, el: Element) -> bool:
        if el.bbox[2] <= 0 or el.bbox[3] <= 0:
            return False
        self._mouse_click(*el.center)
        return True

    def choose(self, menu: Element, option: str) -> str:
        """Pick from a list on a web page with the keyboard, as a person would. Returns what was tried, for the log.
        The letters go one key at a time: Chrome's lists ignore text that arrives in one piece."""

        def value() -> str:
            return self._text(self._attrs(menu.handle, ["AXValue"]).get("AXValue")).strip().lower()

        def taken() -> bool:
            deadline = time.monotonic() + 0.4
            while value() != option.strip().lower():
                if time.monotonic() > deadline:
                    return False
                self._pump(0.02)
            return True

        def spell() -> None:
            for letter in option:
                self._letters(letter)

        self._activate()
        if self._list_is_open(menu.handle):
            self._key(KEYCODES["escape"])
            self._pump(0.1)
        tried = []
        if self._set(menu, "AXFocused", True) and self._attrs(menu.handle, ["AXFocused"]).get("AXFocused"):
            spell()  # the cursor is on the list, so these keys can't go anywhere else
            tried.append("typed its name")
            if taken():
                return tried[0]
        try:
            self._mouse_click(*menu.center)
        except AccessibilityError:
            return "; ".join([*tried, "something covers the list"])
        self._pump(0.15)
        if not self._list_is_open(menu.handle):
            return "; ".join([*tried, "a click didn't open it"])
        spell()
        self._key(KEYCODES["enter"])
        taken()
        return "; ".join([*tried, "opened it and typed its name"])

    def _list_is_open(self, handle, depth: int = 0) -> bool:
        """Its options only take up room on the screen while it's open."""
        for child in list(self._attrs(handle, ["AXChildren"]).get("AXChildren") or [])[:50]:
            a = self._attrs(child, CHEAP)
            box = self._bbox(a)
            if self._text(a.get("AXRole")) == "AXMenuItem" and box is not None and box[2] > 1 and box[3] > 1:
                return True
            if depth < 2 and self._list_is_open(child, depth + 1):
                return True
        return False

    def _key(self, code: int, flags: int = 0) -> None:
        Q = self.Q
        for down in (True, False):
            ev = Q.CGEventCreateKeyboardEvent(None, code, down)
            if flags:
                Q.CGEventSetFlags(ev, flags)
            self._post_to_app(ev)
            time.sleep(0.005)

    def _type_events(self, text: str) -> None:
        for line_no, line in enumerate(text.split("\n")):
            if line_no:
                self._key(KEYCODES["enter"])
            for i in range(0, len(line), 16):
                self._letters(line[i : i + 16])

    def _letters(self, text: str) -> None:
        Q = self.Q
        for down in (True, False):
            ev = Q.CGEventCreateKeyboardEvent(None, 0, down)
            Q.CGEventKeyboardSetUnicodeString(ev, len(text), text)
            self._post_to_app(ev)
        time.sleep(0.01)

    def type_text(self, el: Element | None, text: str) -> None:
        if el is not None:
            self._set(el, "AXFocused", True)
            # Real keystrokes for normal-length text: web pages and many native fields (Safari's address
            # bar, search boxes) show a value set behind their back but don't act on it. Setting the value
            # directly is only worth it for long text, where typing would take a while.
            if el.role != "secret" and not el.web and len(text) > 400 and self._set(el, "AXValue", text):
                try:
                    err, now = self.AS.AXUIElementCopyAttributeValue(el.handle, "AXValue", None)
                    if err == 0 and self._text(now) == text:
                        return  # set directly, no keystrokes needed
                except Exception:
                    pass
            self._activate()
            if not self._set(el, "AXFocused", True):
                self._mouse_click(*el.center)
            self._key(KEYCODES["a"], self.Q.kCGEventFlagMaskCommand)  # replace what's there
        else:
            if self._app is None:
                self._target()
            self._activate()
        # Long text and text with line breaks is pasted: it's instant, and in a chat box a typed line
        # break would send the message half finished.
        if (len(text) > 200 or "\n" in text) and self._paste(text):
            return
        if "\n" in text and (el is None or el.web):
            raise RuntimeError("Couldn't paste that. Typing it could send it line by line, so nothing was typed.")
        self._type_events(text)

    def _paste(self, text: str) -> bool:
        """Through the clipboard, which gets its own text back afterwards."""
        try:
            board = self.AppKit.NSPasteboard.generalPasteboard()
            kind = self.AppKit.NSPasteboardTypeString
            before = board.stringForType_(kind)
            board.clearContents()
            if not board.setString_forType_(text, kind):
                return False
            ours = board.changeCount()
            self._key(KEYCODES["v"], self.Q.kCGEventFlagMaskCommand)
            time.sleep(0.15 + min(0.6, len(text) / 20000))  # the app reads the clipboard when it gets to it
            if before is not None and board.changeCount() == ours:
                board.clearContents()
                board.setString_forType_(before, kind)
            return True
        except Exception:
            return False

    def press(self, key: str) -> None:
        Q = self.Q
        parts = normalize_key(key)
        flags = 0
        for mod, mask in (
            ("cmd", Q.kCGEventFlagMaskCommand),
            ("shift", Q.kCGEventFlagMaskShift),
            ("alt", Q.kCGEventFlagMaskAlternate),
            ("ctrl", Q.kCGEventFlagMaskControl),
        ):
            if mod in parts:
                flags |= mask
        keys = [p for p in parts if p not in {"cmd", "shift", "alt", "ctrl"}]
        if not keys or keys[-1] not in KEYCODES:
            raise ValueError(f"unknown key {key!r}")
        if self._app is None:
            self._target()
        self._activate()
        self._key(KEYCODES[keys[-1]], flags)

    def scroll(self, direction: str) -> None:
        Q = self.Q
        self._activate()
        dy, dx = {"up": (5, 0), "down": (-5, 0), "left": (0, 5), "right": (0, -5)}.get(direction, (-5, 0))
        ev = Q.CGEventCreateScrollWheelEvent(None, Q.kCGScrollEventUnitLine, 2, dy, dx)
        self._post_to_app(ev)

    def set_control(self, name: str, value: str) -> str:
        from .. import system

        if name == "media":
            return self._media(value)
        if name == "window":
            verb, _, app = value.partition(" ")
            return self._manage(verb, app)
        return system.change(name, value)

    manages_windows = True

    def _media(self, what: str) -> str:
        """The play, next and previous keys on the keyboard. They reach whatever is playing, in any app."""
        key = {"pause": 16, "play": 16, "next": 17, "previous": 18}[what]
        for state in (0xA, 0xB):  # down, up
            ev = self.AppKit.NSEvent.otherEventWithType_location_modifierFlags_timestamp_windowNumber_context_subtype_data1_data2_(
                14, (0, 0), state << 8, 0, 0, None, 8, key << 16 | state << 8, -1
            )
            self.Q.CGEventPost(self.Q.kCGHIDEventTap, ev.CGEvent())
        return {"pause": "Paused", "play": "Playing", "next": "Skipped to the next one", "previous": "Went back one"}[
            what
        ]

    def _manage(self, verb: str, name: str) -> str:
        """Close, minimize, hide or quit, and check that it happened. The app doesn't have to be in front."""
        app = self._running(name) if name else self._front_app()
        if app is None:
            raise AccessibilityError(f"{name or 'No app'} isn't open.")
        name = app.localizedName() or "the app"
        if verb == "hide":
            app.hide()
            return f"Hid {name}"
        if verb == "quit":
            app.terminate()  # like choosing Quit: it can still ask about unsaved work
            if not self._until(lambda: app.isTerminated(), 3.0):
                raise AccessibilityError(f"{name} hasn't quit. It may be asking you something first.")
            return f"Closed {name}"
        root = self.AS.AXUIElementCreateApplication(app.processIdentifier())
        window = self._attrs(root, ["AXFocusedWindow"]).get("AXFocusedWindow") or next(iter(self._windows(app)), None)
        if window is None:
            raise AccessibilityError(f"{name} has no window open.")
        if verb == "minimize":
            self.AS.AXUIElementSetAttributeValue(window, "AXMinimized", True)
            if not self._until(lambda: bool(self._attrs(window, ["AXMinimized"]).get("AXMinimized")), 1.0):
                raise AccessibilityError(f"{name}'s window can't be minimized.")
            return f"Minimized {name}"
        before = len(self._windows(app))
        button = self._attrs(window, ["AXCloseButton"]).get("AXCloseButton")
        if button is None or self.AS.AXUIElementPerformAction(button, "AXPress") != 0:
            raise AccessibilityError(f"{name}'s window has no close button.")
        if not self._until(lambda: len(self._windows(app)) < before, 1.5):
            raise AccessibilityError(f"{name}'s window is still open. It may be asking you something first.")
        return f"Closed the {name} window"

    def _until(self, true, seconds: float) -> bool:
        deadline = time.monotonic() + seconds
        while not true():
            if time.monotonic() > deadline:
                return False
            self._pump(0.02)
        return True

    def open(self, target: str) -> None:
        t = target.strip()
        if ":" not in t:
            from .. import system

            link = system.page(t, self.pages)
            if link:
                subprocess.run(["open", link], check=False)
                self.app_name = "System Settings"
                self._just_launched = True
                return
        # App links like spotify:search:drake or slack://open go straight to that app.
        scheme = t.split(":", 1)[0].lower() if ":" in t else ""
        if (
            scheme in self.schemes
            or re.match(
                r"^(spotify|music|slack|zoommtg|discord|notion|obsidian|vscode|tel|mailto|sms|facetime"
                r"|maps|x-apple[\w.-]*):",
                t,
                re.I,
            )
            and "://" not in t[:12].replace(":", "", 1)
            or re.match(r"^[a-z][\w+.-]*://", t, re.I)
            and not t.lower().startswith(("http://", "https://"))
        ):
            subprocess.run(["open", t.replace(" ", "%20")], check=False)
            self.app_name = self.schemes.get(scheme) or LINK_APPS.get(scheme)  # lock onto Spotify for spotify:..., etc.
            self._just_launched = True  # the next read waits for its window to exist
            return
        looks_like_url = "://" in t or ("." in t and " " not in t and not t.lower().endswith(".app"))
        if looks_like_url:
            url = t if "://" in t else "https://" + t
            if self.app_name:  # the app you named wins, launching it if needed
                front = self._target()
            else:
                front = self._app if self._app is not None else self._front_app()
            if self.is_browser(front):  # keep it in the browser you're using
                self._open_in_browser(front, url)
                self.app_name = front.localizedName()
            else:
                subprocess.run(["open", url], check=False)
                self.app_name = None  # follow whatever came to the front
        else:
            t = self.find_app(t) or t
            ran = subprocess.run(["open", "-a", t.removesuffix(".app")], check=False)
            if getattr(ran, "returncode", 0):
                raise RuntimeError(f'There\'s no app called "{t}" on this Mac.')
            self.app_name = t.removesuffix(".app")
            running = self._running(self.app_name)
            if running is not None and self.is_browser(running):
                self._open_in_browser(running)
            self._wait_for_window(self.app_name)
            self._just_launched = True  # the next read waits for its window to exist
