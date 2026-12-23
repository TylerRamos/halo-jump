"""Windows, playback, names heard wrong, and apps whose contents go missing. All from real requests."""

import types

import pytest
from test_macos_logic import AXEl, make_fake
from test_real_runs import Screen, Script, run

from halojump import manage
from halojump.steps import Step

RUNNING = ["Discord", "GitHub Desktop", "Google Chrome", "Mail", "Music", "Spotify", "TextEdit"]


@pytest.mark.parametrize(
    "said, means",
    [
        ("Can you pause the jazz music please please", ("media", "pause")),
        ("Pause it", ("media", "pause")),
        ("stop the music", ("media", "pause")),
        ("next song", ("media", "next")),
        ("skip this song please", ("media", "next")),
        ("resume", ("media", "play")),
        ("Can you go ahead and minimize", ("window", "minimize")),
        ("Minimize", ("window", "minimize")),
        ("minimize spotify", ("window", "minimize Spotify")),
        ("OK can you close get up please", ("window", "quit GitHub Desktop")),
        ("Can you close discord please", ("window", "quit Discord")),
        ("Can you close out of the get up app for me", ("window", "quit GitHub Desktop")),
        ("Can you close Apple Music", ("window", "quit Music")),
        ("close chrome", ("window", "quit Google Chrome")),
        ("close the spotify window", ("window", "close Spotify")),
        ("close this window", ("window", "close")),
        ("quit this app", ("window", "quit")),
        ("hide mail", ("window", "hide Mail")),
        # anything less plain is for the model
        ("close", None),
        ("close the tab", None),
        ("Can you close the Google search page", None),
        ("close all windows", None),
        ("No minimize Spotify close the window without closing it", None),
        ("Can you close discord please or just minimize it", None),
        ("close my email please", None),
        ("close youtube", None),
        ("pause the download", None),
        ("stop", None),
        ("play jazz", None),
        ("next", ("media", "next")),
        ("skip the intro", None),
    ],
)
def test_what_was_meant(said, means):
    assert manage.parse(said, RUNNING) == means


def test_names_heard_wrong():
    assert manage.misheard("close get up please", RUNNING) == [("get up", "GitHub Desktop")]
    assert manage.misheard("message Sam on this cord", RUNNING) == [("this cord", "Discord")]
    for fine in (
        "play some jazz music",
        "open up GitHub",
        "can you turn it up a bit",
        "what is the weather",
        "go to the next page",
    ):
        assert manage.misheard(fine, RUNNING) == [], fine


class Desk(Screen):
    manages_windows = True

    def running_apps(self):
        return RUNNING

    def set_control(self, name, value):
        self.actions.append((name, value))
        return "Paused"


def test_these_need_no_model():
    be, planner = Desk("TextEdit"), Script()
    res, _ = run(be, planner, "Can you pause the jazz music please")
    assert res.ok and res.message == "Paused." and be.actions == [("media", "pause")] and planner.notes == []


def test_an_unknown_app_is_thought_about():
    """ "Can you open Signing" ended right there. It may be a site, or a word heard wrong."""

    class NoSuchApp(Desk):
        def open(self, target):
            raise RuntimeError(f'There\'s no app called "{target}" on this Mac.')

    be, planner = NoSuchApp("TextEdit"), Script([Step("click", target="Thing 3")])
    run(be, planner, "Can you open Signing")
    assert 'No app is called "Signing"' in planner.notes[0] and ("click", "TextEdit", "Thing 3") in be.actions


def mac(monkeypatch, window, bundle="com.apple.mail"):
    from halojump.backends import macos

    AS, AppKit, Q = make_fake(window, bundle=bundle)
    for name, module in (("ApplicationServices", AS), ("AppKit", AppKit), ("Quartz", Q)):
        monkeypatch.setitem(__import__("sys").modules, name, module)
    return macos.MacBackend(app="Mail"), AS, AppKit, Q


def test_an_app_that_went_blind_is_woken_up(monkeypatch):
    """Spotify gave 271 elements at 8:41 and 8 at 8:45: it had switched its own description off again."""
    page = AXEl("AXWebArea", [AXEl("AXButton", AXTitle="Pause", y=80)], y=60)
    window = AXEl("AXWindow", [page], w=800, h=600)
    be, AS, _, _ = mac(monkeypatch, window, bundle="com.spotify.client")
    monkeypatch.setattr(be, "_draws_web", lambda app: True)
    assert any(e.label == "Pause" for e in be.snapshot().elements)
    window.attrs["AXChildren"], asked = [], []
    be._last_full[1] -= 100  # some minutes later
    plain = AS.AXUIElementSetAttributeValue

    def switch(el, name, value):
        if name == "AXManualAccessibility":
            asked.append(value)
            window.attrs["AXChildren"] = [page] if asked[-2:] == [False, True] else []
        return plain(el, name, value)

    AS.AXUIElementSetAttributeValue = switch
    assert any(e.label == "Pause" for e in be.snapshot().elements) and asked == [False, True]


def test_a_window_with_nothing_in_it_is_not_waited_for_every_time(monkeypatch):
    import time

    window = AXEl("AXWindow", [AXEl("AXButton", AXTitle="Close", y=5)], w=800, h=600)
    be, *_ = mac(monkeypatch, window, bundle="com.spotify.client")
    monkeypatch.setattr(be, "_draws_web", lambda app: True)
    be._web_ready.add(1)
    be.snapshot()
    start = time.perf_counter()
    for _ in range(5):
        be.snapshot()
    assert time.perf_counter() - start < 0.5


def test_managing_windows_on_a_mac(monkeypatch):
    button = AXEl("AXButton")
    window = AXEl("AXWindow", [], w=800, h=600, AXCloseButton=button)
    be, AS, AppKit, Q = mac(monkeypatch, window)
    AS.app_el.attrs["AXWindows"] = [window]
    assert be.set_control("window", "minimize Mail") == "Minimized Mail" and window.attrs["AXMinimized"] is True
    press = AS.AXUIElementPerformAction
    AS.AXUIElementPerformAction = lambda el, action: AS.app_el.attrs.update(AXWindows=[]) or press(el, action)
    assert be.set_control("window", "close") == "Closed the Mail window" and button.performed == ["AXPress"]
    with pytest.raises(RuntimeError, match="isn't open"):
        monkeypatch.setattr(be, "_running", lambda name: None)
        be.set_control("window", "quit Nothing")
    sent = []
    AppKit.NSEvent = types.SimpleNamespace(
        otherEventWithType_location_modifierFlags_timestamp_windowNumber_context_subtype_data1_data2_=lambda *a: (
            sent.append(a[-2]) or types.SimpleNamespace(CGEvent=lambda: "media")
        )
    )
    assert be.set_control("media", "pause") == "Paused" and Q.posted[-2:] == ["media", "media"]
    assert sent == [16 << 16 | 0xA00, 16 << 16 | 0xB00]


def test_a_page_that_is_still_loading_is_left_alone(monkeypatch):
    """Switching its description off and on again made every page take a second longer to open."""
    page = AXEl("AXWebArea", [AXEl("AXButton", AXTitle="Save", y=80)], y=60)
    window = AXEl("AXWindow", [page], w=800, h=600)
    be, AS, _, _ = mac(monkeypatch, window, bundle="com.google.Chrome")
    monkeypatch.setattr(be, "_draws_web", lambda app: True)
    be.snapshot()
    window.attrs["AXChildren"], switched = [], []
    AS.AXUIElementSetAttributeValue = lambda el, name, value: switched.append(name) or 0
    for _ in range(3):
        be.snapshot()
    assert switched == []
