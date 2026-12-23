"""What's installed: every app's name, bundle id and the link schemes it handles, read from each
app's Info.plist (no app is opened). Cached in ~/.halojump/apps.json and refreshed when an
Applications folder changes. The planner gets this as context, so "Spotify" means your Spotify
app (and its spotify: links), not a website."""

from __future__ import annotations

import json
import os
import plistlib
import re
from pathlib import Path

ROOTS = [
    Path("/Applications"),
    Path("/Applications/Utilities"),
    Path("/System/Applications"),
    Path("/System/Applications/Utilities"),
    Path.home() / "Applications",
]
CACHE = Path.home() / ".halojump" / "apps.json"
SKIP_SCHEMES = {"http", "https", "file", "mailto", "ftp", "tel", "sms"}  # shared by many apps; not useful hints


def _stamp(roots) -> str:
    parts = []
    for r in roots:
        try:
            parts.append(f"{r}:{r.stat().st_mtime_ns}")
        except OSError:
            pass
    return "|".join(parts)


def _read(app: Path) -> dict | None:
    try:
        with open(app / "Contents" / "Info.plist", "rb") as f:
            info = plistlib.load(f)
    except Exception:
        return None
    if info.get("LSUIElement") in (True, "1", 1) or info.get("LSBackgroundOnly") in (True, "1", 1):
        return None  # helpers and agents, not apps people ask for
    name = info.get("CFBundleDisplayName") or info.get("CFBundleName") or app.stem
    schemes = []
    for t in info.get("CFBundleURLTypes") or []:
        for sch in t.get("CFBundleURLSchemes") or []:
            sch = str(sch).lower()
            if sch not in SKIP_SCHEMES and re.fullmatch(r"[a-z][a-z0-9+.\-]{1,30}", sch) and sch not in schemes:
                schemes.append(sch)
    return {
        "name": str(name),
        "file": app.stem,
        "id": str(info.get("CFBundleIdentifier", "")),
        "schemes": schemes[:4],
        "script": bool(info.get("NSAppleScriptEnabled")),
    }


def scan(roots=ROOTS, cache: Path = CACHE) -> list[dict]:
    stamp = _stamp(roots)
    try:
        data = json.loads(cache.read_text())
        if data.get("stamp") == stamp:
            return data["apps"]
    except Exception:
        pass
    apps, seen = [], set()
    for root in roots:
        try:
            entries = sorted(os.scandir(root), key=lambda e: e.name.lower())
        except OSError:
            continue
        for e in entries:
            if not e.name.endswith(".app"):
                continue
            rec = _read(Path(e.path))
            if rec and rec["id"] not in seen:
                seen.add(rec["id"])
                apps.append(rec)
    try:
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_text(json.dumps({"stamp": stamp, "apps": apps}))
    except OSError:
        pass
    return apps


def _words(text: str) -> set[str]:
    return set(re.findall(r"[a-z0-9]+", text.lower()))


def overview(apps: list[dict]) -> str:
    """What's installed. The same for every task, so it goes in the part of the prompt that is cached."""
    if not apps:
        return ""
    return (
        "This is a Mac: shortcuts use cmd where other systems use ctrl.\nInstalled apps on this Mac: "
        + ", ".join(a["name"] for a in apps)[:3000]
        + "\nUse the installed app for a service the user names (the Spotify app, not open.spotify.com), "
        "unless they ask for the website or it isn't installed."
    )


def short(name: str) -> str:
    """What people call it: "Chrome" for "Google Chrome". Only names that aren't everyday words."""
    cut = re.sub(r"^(?:Google|Microsoft|Adobe|Apple|Mozilla)\s+", "", name)
    return cut if cut != name and len(cut) >= 5 else ""


def find(said: str, apps: list[dict]) -> str:
    """The installed app meant by "chrome", "zoom" or "the vs code app". "" if none, or if several fit."""
    want = re.sub(r"^(?:up\s+)?(?:(?:the|my)\s+)?|\s+app(?:lication)?$|\.app$", "", said.strip(), flags=re.I).lower()
    if not want:
        return ""
    for a in apps:
        if want in (a["name"].lower(), a["file"].lower(), short(a["name"]).lower()):
            return a["name"]
    fits = {
        a["name"]
        for a in apps
        if _words(want) and (_words(want) <= _words(a["name"]) or _words(want) <= _words(a["file"]))
    }
    return fits.pop() if len(fits) == 1 else ""


def named(task: str, apps: list[dict]) -> list[dict]:
    words = _words(task)
    return [
        a
        for a in apps
        if (_words(a["name"]) | _words(a["file"]))
        and (
            (_words(a["name"]) | _words(a["file"])) <= words
            or a["name"].lower() in task.lower()
            or _words(short(a["name"]))
            and _words(short(a["name"])) <= words
        )
    ]


def destination(task: str, apps: list[dict]) -> str:
    """The one app a request plainly says to work in: "on Discord", "in Notes", "open Spotify and ...".
    "Put on music" is not about the Music app, and naming two apps settles nothing."""
    found = set()
    for a in apps:
        name = "(?:" + "|".join(re.escape(n.lower()) for n in (a["name"], short(a["name"])) if n) + ")"
        if re.search(
            rf"\b(?:(?<!put )(?<!turn )on|in|using|via|open|open up|from)\s+(?:the\s+|my\s+)?{name}\b", task.lower()
        ):
            found.add(a["name"])
    return found.pop() if len(found) == 1 else ""


def hint(task: str, apps: list[dict]) -> str:
    """The apps this task names, with their link schemes."""
    lines = []
    for a in named(task, apps):
        bits = [f'open with {{"op":"open","text":"{a["name"]}"}}']
        if a["schemes"]:
            bits.append(
                "its links: " + ", ".join(s + ":" for s in a["schemes"]) + ". If you know this app's search "
                "link, like spotify:search:<words>, opening that replaces opening, clicking, typing and Enter"
            )
        lines.append(f"- {a['name']} is installed ({'; '.join(bits)})")
    return "Named in the task:\n" + "\n".join(lines) if lines else ""
