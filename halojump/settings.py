"""Choices made in the app (model, API key), kept in ~/.halojump/settings.json, readable only by you.
They win over .env, so picking a model in the window always takes effect."""

from __future__ import annotations

import json
import os
from pathlib import Path

PATH = Path.home() / ".halojump" / "settings.json"
OPENROUTER = "https://openrouter.ai/api/v1"
ENV = {"model": "HALO_MODEL", "api_key": "HALO_API_KEY", "api_base": "HALO_API_BASE", "mode": "HALO_MODE"}


def api_base() -> str:
    """Where models are asked. OpenRouter, unless you named another server."""
    return os.environ.get("HALO_API_BASE", "").strip() or OPENROUTER


def masked(key: str) -> str:
    """Enough of a saved key to recognize it, never enough to use it."""
    if not key:
        return ""
    start = "sk-or-" if key.startswith("sk-or-") else ""
    return start + "•" * 12 + (key[-4:] if len(key) >= 20 else "")


def load(path: Path = PATH) -> dict:
    try:
        data = json.loads(path.read_text())
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save(changes: dict, path: Path = PATH) -> None:
    data = {**load(path), **changes}
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(data, f, indent=1)
    os.replace(tmp, path)


def apply(path: Path = PATH) -> None:
    from .catalog import NOT_PLANNERS

    for k, v in load(path).items():
        if k == "model" and NOT_PLANNERS.search(str(v)):
            continue  # picked before such models were left out of the list: use the one in .env
        if k in ENV and v:
            os.environ[ENV[k]] = str(v)
