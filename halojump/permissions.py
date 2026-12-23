"""macOS permissions the engine needs. They belong to the app that started the engine (your terminal
or editor), so that app's name is reported too: it's the one to turn on in System Settings."""

from __future__ import annotations

import functools
import os
import platform
import re
import subprocess


@functools.lru_cache(maxsize=1)
def host_app() -> str:
    """Name of the app this process runs inside, found by walking up its parents."""
    pid = os.getpid()
    name = ""
    for _ in range(12):
        try:
            out = subprocess.run(
                ["ps", "-o", "ppid=,comm=", "-p", str(pid)], capture_output=True, text=True, timeout=2
            ).stdout.strip()
        except Exception:
            break
        m = re.match(r"(\d+)\s+(.*)", out)
        if not m:
            break
        app = re.match(r".*?/([^/]+)\.app/", m.group(2))  # outermost .app
        if app and app.group(1) != "Python":
            name = app.group(1)
        pid = int(m.group(1))
        if pid <= 1:
            break
    return name or "your terminal app"


def status() -> dict:
    if platform.system() != "Darwin":
        return {"accessibility": True, "screen": True, "app": ""}
    out = {"accessibility": False, "screen": False, "app": host_app()}
    try:
        import ApplicationServices as AS

        out["accessibility"] = bool(AS.AXIsProcessTrusted())
    except Exception:
        pass
    try:
        import Quartz

        out["screen"] = bool(Quartz.CGPreflightScreenCaptureAccess())
    except Exception:
        pass
    return out


def request(which: str) -> None:
    """Show macOS's own prompt. Only you can say yes to it."""
    if platform.system() != "Darwin":
        return
    if which == "accessibility":
        import ApplicationServices as AS

        AS.AXIsProcessTrustedWithOptions({"AXTrustedCheckOptionPrompt": True})
    elif which == "screen":
        import Quartz

        Quartz.CGRequestScreenCaptureAccess()
