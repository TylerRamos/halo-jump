"""The Mac itself: dark mode, volume, Wi-Fi, and every page of System Settings.

A few things macOS lets us switch directly, which takes a fraction of a second and can be read back to
make sure it worked. For everything else, the pages of System Settings found on this Mac open by name
("bluetooth settings"), and the usual clicking takes over from there."""

from __future__ import annotations

import plistlib
import re
import subprocess
from pathlib import Path

PAGES = Path("/System/Library/ExtensionKit/Extensions")
CONTROLS = ("dark mode", "volume", "mute", "wi-fi", "dock hiding")
ABOUT = re.compile(
    r"\b(settings?|preferences|(?:dark|light|low power) mode|appearance|volume|sound|mute|unmute|wi-?fi|bluetooth|"
    r"brightness|displays?|resolution|night shift|wallpaper|screen ?saver|dock|notifications?|do not disturb|focus|"
    r"battery|trackpad|mouse|keyboard|airdrop|vpn|network|login items|lock screen|time ?zone)\b",
    re.I,
)


# ---- System Settings pages
def _plain(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", text.lower())


def pages(root: Path = PAGES) -> dict[str, str]:
    """Every System Settings page on this Mac: {"Appearance": "com.apple.Appearance-Settings.extension"}."""
    found = {}
    try:
        entries = sorted(root.glob("*.appex"))
    except OSError:
        return found
    for e in entries:
        try:
            with open(e / "Contents" / "Info.plist", "rb") as f:
                info = plistlib.load(f)
        except Exception:
            continue
        kind = str((info.get("EXAppExtensionAttributes") or {}).get("EXExtensionPointIdentifier", "")).lower()
        bundle = str(info.get("CFBundleIdentifier", ""))
        if "settings.extension" not in kind or not bundle:
            continue
        name = str(info.get("CFBundleDisplayName") or info.get("CFBundleName") or e.stem)
        name = re.sub(
            r"\s*(?:Settings|Preferences)?\s*(?:Extension|Ext)?$",
            "",
            re.sub(r"(?<=[a-z])(?=[A-Z])", " ", name) if " " not in name and "-" not in name else name,
        ).strip()
        found[name or e.stem] = bundle
    return found


def page(text: str, known: dict[str, str]) -> str | None:
    """The link for "bluetooth settings", "Displays" or just "settings"; None if there's no such page."""
    want = re.sub(r"^(?:the|my)\s+", "", text.strip(), flags=re.I)
    base = re.sub(r"\s*\b(?:system\s+)?(?:settings?|preferences|page|pane)$", "", want, flags=re.I)
    if base == want:
        return None  # "Music" is the app; "music settings" could be a page
    key = _plain(base)
    if key in ("", "system"):
        return "x-apple.systempreferences:"
    names = {_plain(n): b for n, b in known.items()}
    hit = names.get(key) or next(
        (b for n, b in names.items() if len(key) >= 4 and (n.startswith(key) or key.startswith(n) and len(n) >= 4)),
        None,
    )
    return f"x-apple.systempreferences:{hit}" if hit else None


def hint(task: str, known: dict[str, str]) -> str:
    """What the planner should know when a request is about the Mac itself."""
    if not ABOUT.search(task):
        return ""
    text = (
        'Changing the Mac itself: {"op":"set","target":"<control>","text":"<value>"} does it at once, with nothing '
        "to open. Controls: dark mode (on/off), volume (0-100, up, down), mute (on/off), wi-fi (on/off), dock hiding (on/off)."
    )
    if known:
        text += (
            ' For anything else open its settings page by name, like {"op":"open","text":"Displays settings"}. '
            "Pages here: " + ", ".join(known) + "."
        )
    return text


# ---- plain requests that need no model
_ON, _OFF = r"(?:turn|switch|put) on|enable|activate|start|use|go", r"(?:turn|switch|shut) off|disable|deactivate|stop"
_NAMES = {
    "dark mode": "dark mode",
    "dark theme": "dark mode",
    "light mode": "light mode",
    "light theme": "light mode",
    "wifi": "wi-fi",
    "wi-fi": "wi-fi",
    "wi fi": "wi-fi",
    "dock hiding": "dock hiding",
}
_NAME = "|".join(sorted(map(re.escape, _NAMES), key=len, reverse=True))
_SOUND = r"(?:the |my )?(?:volume|sound|audio)"


def instant(task: str) -> tuple[str, str] | None:
    """("dark mode", "on") for "can you turn on dark mode", or None if it isn't that simple."""
    t = re.sub(r"[.!?,]+", " ", task.lower())
    t = re.sub(r"\s+", " ", t).strip()
    while (
        cut := re.sub(
            r"^(?:please|can you|could you|would you|hey|ok|okay|halo(?: jump)?|now|just|go ahead and|i want you to)\s+",
            "",
            t,
        )
    ) != t:
        t = cut
    while (
        cut := re.sub(
            r"\s+(?:please|for me|right now|now|thanks|thank you|on (?:my|this|the) (?:mac|computer|laptop))$", "", t
        )
    ) != t:
        t = cut
    if re.search(rf"\b{_SOUND}\b", t):
        t = re.sub(r"(?: just)? (?:a (?:little )?bit|a little|a lot|some|more|slightly)(?: more)?$", "", t)

    def switch(name: str, on: bool) -> tuple[str, str]:
        name = _NAMES[name]
        if name == "light mode":
            name, on = "dark mode", not on
        return name, "on" if on else "off"

    if m := re.fullmatch(rf"(?:{_ON}) (?:the |my )?({_NAME})", t):
        return switch(m[1], True)
    if m := re.fullmatch(rf"(?:{_OFF}) (?:the |my )?({_NAME})", t):
        return switch(m[1], False)
    if m := re.fullmatch(rf"(?:turn|switch|put) (?:the |my )?({_NAME}) (?:back )?(on|off)", t):
        return switch(m[1], m[2] == "on")
    if m := re.fullmatch(
        r"(?:switch|change|go|turn|put|set)(?: (?:it|this|my mac|my computer|my laptop|everything|the mac))?(?: back)? (?:to|in|into) "
        r"((?:dark|light) (?:mode|theme))",
        t,
    ):
        return switch(m[1], True)
    if m := re.fullmatch(r"(dark|light) mode", t):
        return "dark mode", "on" if m[1] == "dark" else "off"
    if m := re.fullmatch(rf"(?:set|turn|put|change) {_SOUND}(?: up| down)? to (\d{{1,3}})(?: ?%| percent)?", t):
        return "volume", str(min(100, int(m[1])))
    if m := re.fullmatch(
        rf"(?:(?:set|turn|put|change) )?{_SOUND}(?: up| down| all the way up)?(?: to)?(?: the)? "
        r"(max|maximum|full|half|minimum|min|zero)(?: volume)?",
        t,
    ):
        return "volume", {"half": "50", "minimum": "0", "min": "0", "zero": "0"}.get(m[1], "100")
    if m := re.fullmatch(rf"(?:turn )?{_SOUND} (up|down)|turn (up|down) {_SOUND}", t):
        return "volume", m[1] or m[2]
    if m := re.fullmatch(rf"(mute|unmute) (?:{_SOUND}|my mac|my computer|my laptop|everything)", t):
        return "mute", "on" if m[1] == "mute" else "off"
    return None


# ---- doing it
class ControlError(RuntimeError):
    pass


def _run(args: list[str]) -> str:
    # The first time, macOS asks whether this may control System Events, and waits for the answer.
    try:
        p = subprocess.run(args, capture_output=True, text=True, timeout=30)
    except subprocess.TimeoutExpired:
        raise ControlError("macOS is waiting for you to allow this. Answer its question, then ask again.") from None
    if p.returncode != 0:
        if "-1743" in p.stderr or "ot authori" in p.stderr:
            raise ControlError(
                "macOS blocked this. In System Settings > Privacy & Security > Automation, turn on System Events "
                "for your terminal app, then ask again."
            )
        raise ControlError(p.stderr.strip()[:160] or "macOS refused the change.")
    return p.stdout.strip()


def _script(*lines: str) -> list[str]:
    return ["osascript", *(x for line in lines for x in ("-e", line))]


def change(target: str, value: str, run=_run) -> str:
    """Make the change, read it back, and say how things are now ("Dark mode is on")."""
    name, value = target.strip().lower(), str(value).strip().lower().rstrip("%").strip()
    name = {"wifi": "wi-fi", "sound": "volume", "appearance": "dark mode"}.get(name, name)
    value = {"true": "on", "false": "off", "dark": "on", "light": "off", "yes": "on", "no": "off"}.get(value, value)
    if name == "light mode":
        name, value = "dark mode", {"on": "off", "off": "on"}.get(value, value)
    if name not in CONTROLS:
        raise ControlError(f'"{target}" can\'t be set directly. Open its settings page instead.')
    if name == "volume":
        if value in ("up", "down"):
            level = f"(output volume of (get volume settings)) {'+' if value == 'up' else '-'} 12"
        elif value.isdigit():
            level = str(min(100, int(value)))
        else:
            raise ControlError("volume takes a number from 0 to 100, up or down.")
        got = run(
            _script(
                *([] if value in ("0", "down") else ["set volume without output muted"]),
                f"set volume output volume ({level})",
                "return output volume of (get volume settings)",
            )
        )
        if not got.isdigit():
            raise ControlError("this sound output has its own volume control, so the Mac can't change it.")
        if value.isdigit() and abs(int(got) - int(level)) > 4:
            raise ControlError(f"the volume stayed at {got}.")
        return f"Volume is {got}"
    if value not in ("on", "off"):
        raise ControlError(f"{name} takes on or off.")
    on = value == "on"
    if name == "mute":
        got = run(
            _script(
                f"set volume {'with' if on else 'without'} output muted", "return output muted of (get volume settings)"
            )
        )
    elif name == "wi-fi":
        ports = run(["networksetup", "-listallhardwareports"])
        m = re.search(r"Hardware Port: (?:Wi-Fi|AirPort)\s+Device: (\w+)", ports)
        if not m:
            raise ControlError("this Mac has no Wi-Fi.")
        run(["networksetup", "-setairportpower", m[1], value])
        got = "true" if re.search(r"\bon\s*$", run(["networksetup", "-getairportpower", m[1]]), re.I) else "false"
    else:
        where, what = (
            ("appearance preferences", "dark mode") if name == "dark mode" else ("dock preferences", "autohide")
        )
        got = run(
            _script(
                'tell application "System Events"',
                f"tell {where}",
                f"set {what} to {str(on).lower()}",
                f"return {what}",
                "end tell",
                "end tell",
            )
        )
    if got.strip().lower() != str(on).lower():
        raise ControlError(f"{name} didn't change.")
    if name == "mute":
        return "Sound is muted" if on else "Sound is on"
    return f"{ {'dark mode': 'Dark mode', 'wi-fi': 'Wi-Fi', 'dock hiding': 'Dock hiding'}[name] } is {value}"
