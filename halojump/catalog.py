"""The models you can pick from: everything your provider lists that writes text."""

from __future__ import annotations

import re

import httpx

# Quickest to a correct first step in Halo Jump's own race (`halojump models`).
GOOD = ("openai/gpt-oss-20b", "openai/gpt-oss-120b", "thinkingmachines/inkling-2-small", "anthropic/claude-haiku-5.5")


# These judge or index text instead of answering, so they can't run a computer.
NOT_PLANNERS = re.compile(r"guard|moderation|embed|rerank|reward|classifier", re.I)


def base_id(model: str) -> str:
    """openai/gpt-oss-20b:nitro -> openai/gpt-oss-20b (:free is a different offer, so it stays)."""
    head, _, tail = model.partition(":")
    return head if tail in ("nitro", "floor") else model


def _price(value) -> float | None:
    try:
        n = float(value) * 1_000_000  # listed per token; shown per million
    except (TypeError, ValueError):
        return None
    return round(n, 4) if n >= 0 else None  # -1 = varies (routers)


def parse(data: list) -> list[dict]:
    out = []
    for m in data:
        if not isinstance(m, dict) or not m.get("id"):
            continue
        arch = m.get("architecture") or {}
        if "text" not in (arch.get("output_modalities") or ["text"]):
            continue
        if NOT_PLANNERS.search(m["id"]):
            continue
        price = m.get("pricing") or {}
        out.append(
            {
                "id": m["id"],
                "name": m.get("name") or m["id"],
                "input": _price(price.get("prompt")),
                "output": _price(price.get("completion")),
                "context": m.get("context_length") or 0,
                "vision": "image" in (arch.get("input_modalities") or []),
                "good": m["id"].startswith(GOOD) and ":" not in m["id"],
                "supports": m.get("supported_parameters"),
            }
        )
    return out


def fetch(base: str, key: str = "", timeout: float = 15) -> list[dict]:
    """Fastest first when the provider can sort by speed (OpenRouter can)."""
    params = {"sort": "latency-low-to-high"} if "openrouter.ai" in base else None
    headers = {"Authorization": f"Bearer {key}"} if key else {}
    r = httpx.get(base.rstrip("/") + "/models", params=params, headers=headers, timeout=timeout)
    if r.status_code in (401, 403):
        raise RuntimeError("The API key wasn't accepted.")
    r.raise_for_status()
    return parse(r.json().get("data") or [])
