import plistlib

import pytest
from test_core import FakeBackend, els

from halojump import system
from halojump.agent import Agent
from halojump.attempt import LOOKS
from halojump.steps import Step


@pytest.mark.parametrize(
    "said, want",
    [
        ("turn on dark mode", ("dark mode", "on")),
        ("Can you turn dark mode on please?", ("dark mode", "on")),
        ("Hey Halo, dark mode", ("dark mode", "on")),
        ("Halo Jump turn off wifi", ("wi-fi", "off")),
        ("switch to light mode", ("dark mode", "off")),
        ("turn off dark mode", ("dark mode", "off")),
        ("put my mac in dark mode", ("dark mode", "on")),
        ("dark mode", ("dark mode", "on")),
        ("go to dark mode", ("dark mode", "on")),
        ("turn on light mode", ("dark mode", "off")),
        ("turning on dark mode", None),
        ("set the volume to 40 percent", ("volume", "40")),
        ("turn the volume up", ("volume", "up")),
        ("volume down", ("volume", "down")),
        ("mute my computer", ("mute", "on")),
        ("unmute the sound", ("mute", "off")),
        ("turn off wifi", ("wi-fi", "off")),
        ("turn wi-fi back on", ("wi-fi", "on")),
        # Not that simple, or about something else: the planner decides.
        ("mute", None),
        ("turn on dark mode in Discord", None),
        ("message Riley turn on dark mode", None),
        ("turn on dark mode and play Drake", None),
        ("turn it up", None),
        ("play dark mode by Drake", None),
    ],
)
def test_plain_requests(said, want):
    assert system.instant(said) == want


class Mac:
    """Answers like osascript and networksetup do."""

    def __init__(self, stuck=False):
        self.ran, self.dark, self.volume, self.wifi, self.stuck = [], False, 50, True, stuck

    def __call__(self, args):
        text = " ".join(args)
        self.ran.append(text)
        if "listallhardwareports" in text:
            return "Hardware Port: Thunderbolt Bridge\nDevice: bridge0\n\nHardware Port: Wi-Fi\nDevice: en0\nEthernet Address: x"
        if "-setairportpower" in text:
            self.wifi = args[-1] == "on"
            return ""
        if "-getairportpower" in text:
            return f"Wi-Fi Power (en0): {'On' if self.wifi else 'Off'}"
        if "dark mode" in text:
            if not self.stuck:
                self.dark = "to true" in text
            return str(self.dark).lower()
        if "output volume (" in text:
            return "40" if "(40)" in text else "62"
        return "true"


def test_changes_are_read_back():
    mac = Mac()
    assert system.change("Dark Mode", "on", mac) == "Dark mode is on"
    assert system.change("light mode", "on", mac) == "Dark mode is off"
    assert system.change("volume", "40%", mac) == "Volume is 40"
    assert system.change("volume", "up", mac) == "Volume is 62"
    assert system.change("wifi", "off", mac) == "Wi-Fi is off" and "en0" in mac.ran[-1]
    with pytest.raises(system.ControlError, match="didn't change"):
        system.change("dark mode", "on", Mac(stuck=True))
    with pytest.raises(system.ControlError, match="settings page"):
        system.change("bluetooth", "on", mac)


def test_settings_pages_are_found_and_opened_by_name(tmp_path):
    for file, name, bid, kind in (
        ("Appearance", "Appearance", "com.apple.Appearance-Settings.extension", "com.apple.Settings.extension.ui"),
        ("DisplaysExt", "DisplaysExt", "com.apple.Displays-Settings.extension", "com.apple.Settings.extension.ui"),
        ("Wi-Fi", "Wi-Fi", "com.apple.wifi-settings-extension", "com.apple.Settings.extension.ui"),
        ("Flurry", "Flurry", "com.apple.Flurry", "com.apple.screensaver"),
    ):
        d = tmp_path / f"{file}.appex" / "Contents"
        d.mkdir(parents=True)
        (d / "Info.plist").write_bytes(
            plistlib.dumps(
                {
                    "CFBundleName": name,
                    "CFBundleIdentifier": bid,
                    "EXAppExtensionAttributes": {"EXExtensionPointIdentifier": kind},
                }
            )
        )
    known = system.pages(tmp_path)
    assert set(known) == {"Appearance", "Displays", "Wi-Fi"}
    link = "x-apple.systempreferences:"
    assert system.page("display settings", known) == link + "com.apple.Displays-Settings.extension"
    assert system.page("the wifi settings", known) == link + "com.apple.wifi-settings-extension"
    assert system.page("settings", known) == system.page("System Settings", known) == link
    assert system.page("Spotify", known) is None and system.page("discord settings", known) is None
    assert "Displays" in system.hint("make my display brighter", known) and system.hint("play drake", known) == ""


class Computer(FakeBackend):
    """Finder is in front, as it was in the run that went wrong."""

    app = "Finder"

    def snapshot(self, previous=None):
        m = super().snapshot(previous)
        m.app = self.app
        return m

    def open(self, target):
        super().open(target)
        self.app = target

    def set_control(self, name, value):
        self.actions.append(("set", name, value))
        return "Dark mode is on"


class Planner:
    def __init__(self, *answers):
        self.answers, self.notes, self.last_ms, self.last_proof = list(answers), [], 1.0, ""

    def start(self, task):
        pass

    def next(self, screen, note="", **_):
        self.notes.append(note)
        steps, self.last_proof = self.answers.pop(0)
        return steps, not steps, "ok"


def agent(be, planner=None):
    a = Agent(be, planner=planner, log=False, out=lambda s: None, confirm=lambda q: True)
    a.named_apps = lambda text: [n for n in ("Spotify", "Discord") if n.lower() in text.lower()]
    return a


def test_dark_mode_needs_no_model():
    be = Computer(els(("btn", "Go")))
    res = agent(be).run("can you turn on dark mode")
    assert res.ok and res.message == "Dark mode is on." and be.actions == [("set", "dark mode", "on")]


def test_the_model_can_change_settings_and_prove_it():
    be = Computer(els(("btn", "Go")))
    p = Planner(([Step("set", target="dark mode", text="on")], ""))
    res = agent(be, p).run("my eyes hurt, make everything darker")
    assert res.ok and res.message == "Dark mode is on." and len(p.notes) == 1  # macOS confirmed it: no second question
    p = Planner(([Step("set", target="dark mode", text="on")], ""), ([], "Dark mode is on"))
    res = agent(Computer(els(("btn", "Go"))), p).run("make everything darker and tell me the time")
    assert res.ok and "macOS confirmed" in p.notes[1]  # but there was more to do


@pytest.mark.parametrize("in_list", [False, True])
def test_an_app_is_opened_not_hunted_for(in_list):
    """ "Play Lord Knows by Drake" with Finder in front: it clicked around Finder looking for Spotify."""
    be = Computer(els(("btn", "Go"), *([("row", "Spotify")] if in_list else [])))
    p = Planner(([Step("click", target="Spotify")], ""), ([], "Go"))
    agent(be, p).run("can you play Lord Knows by Drake")
    assert be.actions == [("open", "Spotify")]
    assert "Finder is in front only because" in p.notes[0]


def test_file_work_in_finder_still_clicks():
    be = Computer(els(("row", "Spotify"), ("btn", "Go")))
    agent(be, Planner(([Step("click", target="Spotify")], ""), ([], "Go"))).run("select Spotify in this folder")
    assert be.actions == [("click", "Spotify")]


def test_when_the_picture_matters():
    for s in (
        "what's this",
        "what's on my screen",
        "explain this chart",
        "what am I looking at",
        "summarize this page",
    ):
        assert LOOKS.search(s), s
    for s in ("message Riley this is a test", "play drake", "close this window", "turn on dark mode"):
        assert not LOOKS.search(s), s
