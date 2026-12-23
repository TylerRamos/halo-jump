"""Runs MacBackend against a fake Accessibility API, so its tree walking and
action fallbacks are checked on any OS. The real API is only on macOS."""

import sys
import types
from types import SimpleNamespace as NS

import pytest


class AXEl:
    def __init__(self, role, children=(), x=0, y=0, w=100, h=30, **attrs):
        self.attrs = {
            "AXRole": role,
            "AXChildren": list(children),
            "AXPosition": ("pt", x, y),
            "AXSize": ("sz", w, h),
            **attrs,
        }
        self.performed = []


def make_fake(window, press_ok=True, bundle="com.apple.mail", menubar=None):  # Apple app: no slow-tree retry
    AS = types.ModuleType("ApplicationServices")
    AS.kAXValueCGPointType, AS.kAXValueCGSizeType = "pt", "sz"
    AS.AXIsProcessTrusted = lambda: True
    app_el = AXEl("AXApplication", AXFocusedWindow=window)
    if menubar is not None:
        app_el.attrs["AXMenuBar"] = menubar
    AS.app_el = app_el

    def copy(el, name, _):
        return (0, el.attrs[name]) if name in el.attrs else (-25205, None)

    AS.AXUIElementCreateApplication = lambda pid: app_el
    AS.AXUIElementCopyAttributeValue = copy
    AS.AXUIElementCopyMultipleAttributeValues = lambda el, names, opts, _: (-1, None)  # force slow path
    AS.AXValueGetValue = lambda v, kind, _: (True, NS(x=v[1], y=v[2]) if kind == "pt" else NS(width=v[1], height=v[2]))

    def perform(el, action):
        el.performed.append(action)
        return 0 if press_ok else -25200

    AS.AXUIElementPerformAction = perform

    def setv(el, name, value):
        el.attrs[name] = value
        return 0

    AS.AXUIElementSetAttributeValue = setv
    AppKit = types.ModuleType("AppKit")
    app = NS(
        processIdentifier=lambda: 1,
        localizedName=lambda: "Mail",
        isActive=lambda: True,
        activateWithOptions_=lambda o: None,
        bundleIdentifier=lambda: bundle,
        activationPolicy=lambda: 0,
    )
    AppKit.NSWorkspace = NS(
        sharedWorkspace=lambda: NS(runningApplications=lambda: [app], frontmostApplication=lambda: app)
    )
    AppKit.NSRunningApplication = NS(runningApplicationWithProcessIdentifier_=lambda pid: app)
    AppKit.NSApplicationActivateIgnoringOtherApps = 1
    Q = types.ModuleType("Quartz")
    Q.posted = []
    for n in (
        "kCGWindowListOptionOnScreenOnly",
        "kCGWindowListExcludeDesktopElements",
        "kCGNullWindowID",
        "kCGEventMouseMoved",
        "kCGEventLeftMouseDown",
        "kCGEventLeftMouseUp",
        "kCGMouseButtonLeft",
        "kCGHIDEventTap",
        "kCGEventFlagMaskCommand",
        "kCGEventFlagMaskShift",
        "kCGEventFlagMaskAlternate",
        "kCGEventFlagMaskControl",
        "kCGScrollEventUnitLine",
    ):
        setattr(Q, n, 1)
    Q.CGWindowListCopyWindowInfo = lambda o, w: [
        {"kCGWindowLayer": 0, "kCGWindowOwnerName": "Terminal", "kCGWindowOwnerPID": 9},
        {"kCGWindowLayer": 0, "kCGWindowOwnerName": "Mail", "kCGWindowOwnerPID": 1},
    ]
    Q.CGEventCreateMouseEvent = lambda s, kind, pos, b: ("mouse", kind, pos)
    Q.CGEventCreateKeyboardEvent = lambda s, code, down: {"key": code, "down": down}
    Q.CGEventKeyboardSetUnicodeString = lambda ev, n, text: ev.update(text=text)
    Q.CGEventSetFlags = lambda ev, f: ev.update(flags=f)
    Q.CGEventCreateScrollWheelEvent = lambda *a: ("scroll",)
    Q.CGEventPost = lambda tap, ev: Q.posted.append(ev)
    Q.CGEventPostToPid = lambda pid, ev: Q.posted.append(ev) or Q.to_pid.append(pid)
    Q.to_pid = []
    return AS, AppKit, Q


@pytest.fixture()
def mac(monkeypatch):
    send = AXEl("AXButton", x=500, y=40, AXTitle="Send", AXEnabled=True)
    to = AXEl("AXTextField", x=100, y=80, w=300, AXDescription="To", AXValue="", AXEnabled=True)
    body = AXEl("AXTextArea", x=100, y=120, w=300, h=200, AXDescription="Message body", AXValue="")
    hidden = AXEl("AXButton", x=5000, y=5000, AXTitle="Offscreen")
    text = AXEl("AXStaticText", x=100, y=10, AXValue="New Message")
    sheet = AXEl("AXSheet", [AXEl("AXButton", x=200, y=200, AXTitle="Discard")], x=0, y=0, w=800, h=600)
    window = AXEl("AXWindow", [text, to, body, send, hidden, sheet], x=0, y=0, w=800, h=600, AXTitle="New Message")
    AS, AppKit, Q = make_fake(window)
    monkeypatch.setitem(sys.modules, "ApplicationServices", AS)
    monkeypatch.setitem(sys.modules, "AppKit", AppKit)
    monkeypatch.setitem(sys.modules, "Quartz", Q)
    from halojump.backends.macos import MacBackend

    return MacBackend(), dict(send=send, to=to, body=body), Q


def test_snapshot_reads_tree(mac):
    backend, els, _ = mac
    m = backend.snapshot()
    labels = {(e.role, e.label) for e in m.elements}
    assert ("btn", "Send") in labels and ("field", "To") in labels and ("area", "Message body") in labels
    assert ("text", "New Message") in labels
    assert not any(e.label == "Offscreen" for e in m.elements)
    discard = next(e for e in m.elements if e.label == "Discard")
    assert discard.region == "dialog"
    assert m.app == "Mail" and m.window == "New Message"  # skipped the Terminal window


def test_click_uses_ax_press(mac):
    backend, els, Q = mac
    m = backend.snapshot()
    backend.click(next(e for e in m.elements if e.label == "Send"))
    assert els["send"].performed == ["AXPress"] and not Q.posted


def test_short_text_is_typed_as_keystrokes(mac):
    backend, els, Q = mac
    m = backend.snapshot()
    backend.type_text(next(e for e in m.elements if e.label == "To"), "amy@example.com")
    typed = "".join(ev.get("text", "") for ev in Q.posted if isinstance(ev, dict) and ev.get("down"))
    assert typed == "amy@example.com"


def test_long_text_is_set_directly(mac):
    backend, els, Q = mac
    m = backend.snapshot()
    long = "x" * 500
    backend.type_text(next(e for e in m.elements if e.label == "Message body"), long)
    assert els["body"].attrs["AXValue"] == long and not Q.posted


def test_press_chord(mac):
    backend, _, Q = mac
    backend.press("cmd+enter")
    assert Q.posted[0]["key"] == 36 and Q.posted[0]["flags"] == 1


def test_agent_on_mac_backend(mac):
    from halojump.agent import Agent

    backend, els, _ = mac
    agent = Agent(backend, log=False, out=lambda s: None, confirm=lambda q: True)
    assert agent.run('type "hi" into Message body').ok


@pytest.fixture()
def chrome(monkeypatch):
    icon_link = AXEl(
        "AXLink",
        [AXEl("AXGroup", [AXEl("AXStaticText", x=60, y=110, AXValue="Pricing")], x=60, y=110)],
        x=60,
        y=110,
        w=80,
        h=20,
    )
    search = AXEl("AXTextField", x=200, y=110, w=300, AXPlaceholderValue="Search docs", AXValue="")
    para = AXEl("AXStaticText", x=60, y=160, w=500, AXValue="Welcome to the docs.")
    web = AXEl("AXWebArea", [icon_link, search, para], x=0, y=90, w=1200, h=700, AXTitle="Docs")
    address = AXEl("AXTextField", x=200, y=50, w=600, AXDescription="Address and search bar", AXValue="docs.example")
    window = AXEl("AXWindow", [address, web], x=0, y=0, w=1200, h=800, AXTitle="Docs - Google Chrome")
    file_menu = AXEl("AXMenuBarItem", x=50, y=0, w=40, h=22, AXTitle="File")
    menubar = AXEl("AXMenuBar", [AXEl("AXMenuBarItem", AXTitle="Apple"), file_menu])
    AS, AppKit, Q = make_fake(window, bundle="com.google.Chrome", menubar=menubar)
    monkeypatch.setitem(sys.modules, "ApplicationServices", AS)
    monkeypatch.setitem(sys.modules, "AppKit", AppKit)
    monkeypatch.setitem(sys.modules, "Quartz", Q)
    from halojump.backends.macos import MacBackend

    return MacBackend(), AS, Q, search


def test_browser_tree_switched_on_and_read(chrome):
    backend, AS, _, _ = chrome
    m = backend.snapshot()
    assert AS.app_el.attrs.get("AXManualAccessibility") is True
    labels = {(e.role, e.label) for e in m.elements}
    assert ("link", "Pricing") in labels  # icon-only link labelled from its text
    assert ("text", "Pricing") not in labels  # not duplicated as loose text
    assert ("field", "Search docs") in labels and ("text", "Welcome to the docs.") in labels
    assert ("field", "Address and search bar") in labels
    assert ("menu", "File") in labels and ("menu", "Apple") not in labels
    pricing = next(e for e in m.elements if e.label == "Pricing")
    assert pricing.web and pricing.region == "page: Docs"


def test_web_fields_get_real_keystrokes(chrome):
    backend, _, Q, search = chrome
    m = backend.snapshot()
    field = next(e for e in m.elements if e.label == "Search docs")
    backend.type_text(field, "install")
    typed = "".join(ev.get("text", "") for ev in Q.posted if isinstance(ev, dict) and ev.get("down"))
    assert typed == "install" and search.attrs["AXValue"] == ""  # keystrokes, not a silent value set


def test_app_names_are_forgiving(mac):
    backend, _, _ = mac
    assert backend._running("mail") is not None
    assert backend._running("Mail.app") is not None
    assert backend._running("Mai") is not None  # partial match on a regular app


def test_focused_element_fast_path(mac):
    backend, els, _ = mac
    import sys as _s

    _s.modules["ApplicationServices"].app_el.attrs["AXFocusedUIElement"] = els["to"]
    e = backend.focused_element()
    assert e.role == "field" and e.label == "To" and e.handle is els["to"]


def test_two_pass_reading_skips_plain_boxes(mac):
    backend, _, _ = mac
    backend.snapshot()
    st = backend.stats
    assert st["nodes_read"] > 0


def test_no_window_reports_reason(monkeypatch):
    AS, AppKit, Q = make_fake(None)
    AS.app_el.attrs.pop("AXFocusedWindow")
    monkeypatch.setitem(sys.modules, "ApplicationServices", AS)
    monkeypatch.setitem(sys.modules, "AppKit", AppKit)
    monkeypatch.setitem(sys.modules, "Quartz", Q)
    from halojump.backends.macos import MacBackend

    m = MacBackend().snapshot()
    assert "no window found" in m.window and m.elements == []


def test_first_read_of_small_window_is_retried(mac):
    backend, _, _ = mac
    m = backend.snapshot()  # first read with few elements takes the retry path; must not crash
    assert any(e.label == "Send" for e in m.elements)


def test_app_links_open_directly(mac, monkeypatch):
    backend, _, _ = mac
    calls = []
    import halojump.backends.macos as m

    monkeypatch.setattr(m.subprocess, "run", lambda args, **k: calls.append(args))
    backend.open("spotify:search:drake marvins room")
    assert calls[-1] == ["open", "spotify:search:drake%20marvins%20room"]
    monkeypatch.setattr(backend, "_wait_for_window", lambda name: None)  # this pretend Mac has no Spotify
    backend.open("Spotify")
    assert ["open", "-a", "Spotify"] in calls


def test_keys_go_straight_to_the_target_app(mac):
    backend, _, Q = mac
    backend.snapshot()
    backend.press("enter")
    assert Q.to_pid and all(pid == 1 for pid in Q.to_pid)  # Mail's pid, never the global event tap


def test_click_refuses_when_another_app_covers_the_spot(mac, monkeypatch):
    from halojump.backends.macos import AccessibilityError

    backend, _, Q = mac
    backend.snapshot()
    monkeypatch.setattr(backend, "_window_owner_at", lambda x, y: 9)  # the terminal is on top there
    with pytest.raises(AccessibilityError):
        backend._mouse_click(100, 100)


def _browser(monkeypatch, windows, focused):
    AS, AppKit, Q = make_fake(focused, bundle="com.google.Chrome")
    AS.app_el.attrs["AXWindows"] = windows

    def perform(el, action):
        if action == "AXRaise":
            AS.app_el.attrs["AXFocusedWindow"] = el
        return 0

    AS.AXUIElementPerformAction = perform
    for name, mod in (("ApplicationServices", AS), ("AppKit", AppKit), ("Quartz", Q)):
        monkeypatch.setitem(sys.modules, name, mod)
    import halojump.backends.macos as m

    calls = []
    monkeypatch.setattr(m.subprocess, "run", lambda args, **k: calls.append(args) or NS(stdout="", returncode=0))
    return m.MacBackend(), AS, calls


def test_links_open_in_a_normal_window_unless_private_was_asked_for(monkeypatch):
    url = "https://www.youtube.com/results?search_query=rain"
    normal = AXEl("AXWindow", AXTitle="Private Practice clips - YouTube - Google Chrome")
    secret = AXEl("AXWindow", [AXEl("AXButton", AXDescription="Incognito")], AXTitle="New Tab")
    be, AS, calls = _browser(monkeypatch, [secret, normal], secret)
    be.open(url)
    assert AS.app_el.attrs["AXFocusedWindow"] is normal and calls[-1] == ["open", "-b", "com.google.Chrome", url]

    be, AS, calls = _browser(monkeypatch, [secret], secret)  # no normal window: get one
    be.open(url)
    assert calls[-1] == ["open", "-n", "-b", "com.google.Chrome", "--args", "--new-window", url]

    be, AS, calls = _browser(monkeypatch, [secret, normal], secret)
    be.private_ok = True
    be.open(url)
    assert AS.app_el.attrs["AXFocusedWindow"] is secret


def test_a_page_that_cannot_be_read_is_reported(monkeypatch):
    bar = [AXEl("AXButton", AXTitle=f"Tool {i}") for i in range(12)]
    window = AXEl("AXWindow", bar, w=800, h=600, AXTitle="YouTube")
    be, AS, _ = _browser(monkeypatch, [window], window)
    be._web_ready.add(1)
    assert be.snapshot().page_missing
    window.attrs["AXChildren"].append(AXEl("AXWebArea", [AXEl("AXLink", AXTitle="A video")], w=800, h=500))
    assert not be.snapshot().page_missing


def test_long_text_is_pasted_and_the_clipboard_put_back(mac):
    be, els_, Q = mac
    board = {"text": "what I copied", "n": 1, "seen": []}

    def put(t, kind):
        board["text"], board["n"] = t, board["n"] + 1
        board["seen"].append(t)
        return True

    be.AppKit.NSPasteboardTypeString = "s"
    be.AppKit.NSPasteboard = NS(
        generalPasteboard=lambda: NS(
            stringForType_=lambda k: board["text"],
            clearContents=lambda: None,
            setString_forType_=put,
            changeCount=lambda: board["n"],
        )
    )
    be.type_text(None, "First line\nSecond line")
    assert board["seen"] == ["First line\nSecond line", "what I copied"]
    keys = [e["key"] for e in Q.posted if isinstance(e, dict)]
    assert 9 in keys and 36 not in keys  # cmd+v, and never Enter


def test_a_song_in_a_web_app_gets_a_real_click(monkeypatch):
    """Spotify's rows accept being "selected" and pressed without playing anything: two dead clicks and 7 seconds."""
    from halojump.backends.macos import MacBackend
    from halojump.screenmap import Element

    b = MacBackend.__new__(MacBackend)
    b._app, did = NS(processIdentifier=lambda: 1), []
    b._window_owner_at = lambda x, y: b.owner
    b._mouse_click = lambda x, y: did.append("mouse")
    b._set = lambda el, attr, v: did.append(attr) or True
    b._perform = lambda el, action: did.append(action) or True
    song = Element("cell", "Play Lord Knows", bbox=(10, 10, 40, 40), web=True)
    b.owner = 1
    b.click(song)
    b.owner = 9  # another app's window covers it
    b.click(song)
    b.click(Element("cell", "Report.pdf", bbox=(10, 10, 40, 40)))  # a native list still selects
    b.click(Element("btn", "Save", bbox=(10, 10, 40, 40), web=True))
    assert did == ["mouse", "AXPress", "AXSelected", "AXPress"]


def test_open_means_there_is_a_window(monkeypatch):
    """Chrome was running with no window, and its name in the menu bar was taken as proof that it opened."""
    from halojump.backends import macos

    b, ran = macos.MacBackend.__new__(macos.MacBackend), []
    clock = NS(t=0.0)
    monkeypatch.setattr(macos.time, "monotonic", lambda: clock.t)
    monkeypatch.setattr(macos.subprocess, "run", lambda args, **_: ran.append(args))
    b._pump = lambda s: setattr(clock, "t", clock.t + s)
    b._running = lambda name: NS(processIdentifier=lambda: 1)
    b.AS = NS(
        AXUIElementCreateApplication=lambda pid: 0, AXUIElementCopyAttributeValue=lambda *a: (0, ["w"] if ran else [])
    )
    b._wait_for_window("Google Chrome")  # none at first; asking again brings one
    assert len(ran) == 1 and clock.t < 2.2
    b.AS.AXUIElementCopyAttributeValue = lambda *a: (0, [])
    with pytest.raises(RuntimeError, match="hasn't opened a window"):
        b._wait_for_window("Google Chrome")
    b._running = lambda name: None
    with pytest.raises(RuntimeError, match="didn't start"):
        b._wait_for_window("Google Chrome")
