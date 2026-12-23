"""Compare planner models on the same realistic screens: speed and whether they pick the right element.

halojump models                      # default list of fast OpenRouter models
halojump models --runs 5 --models openai/gpt-oss-20b:nitro,anthropic/claude-haiku-5.5
"""

from __future__ import annotations

import statistics
import time

from .planner import Planner, PlannerError
from .screenmap import Element, ScreenMap

DEFAULT_MODELS = [
    "openai/gpt-oss-20b:nitro",
    "liquid/lfm-3-1.7b",
    "openai/gpt-oss-120b:nitro",
    "thinkingmachines/inkling-2-small-20261107:nitro",
    "mistralai/mistral-5-nano",
    "google/gemini-3.5-flash",
    "anthropic/claude-haiku-5.5",
]


def _el(role, label, y, value="", region="", focused=False):
    return Element(role, label, value, (100, y, 300, 30), region, focused)


def cases() -> list[tuple[str, str, ScreenMap, str, str]]:
    """(name, task, screen, expected op, expected element label)."""
    ddg = ScreenMap(
        "Safari",
        "DuckDuckGo",
        [
            _el("btn", "Go back", 10),
            _el("field", "smart search field showing a secure address", 10, "https://duckduckgo.com"),
            _el("btn", "Reload this page", 10),
            _el("link", "Learn about DuckDuckGo", 80, region="page: DuckDuckGo"),
            _el("link", "Duck.ai", 80, region="page: DuckDuckGo"),
            _el("combo", "Search with DuckDuckGo", 300, region="page: DuckDuckGo", focused=True),
            _el("radio", "Search", 360, "checked", region="page: DuckDuckGo"),
            _el("radio", "Ask AI", 360),
            _el("btn", "Set As Default Search", 500),
            _el("link", "Download Browser", 540),
        ],
    )
    spotify = ScreenMap(
        "Spotify",
        "Spotify – Search",
        [
            _el("btn", "Home", 20),
            _el("field", "What do you want to play?", 20, "drake marvins room"),
            _el("head", "Top result", 120),
            _el("link", "Marvins Room", 160, region="Top result"),
            _el("btn", "Play Marvins Room by Drake", 200, region="Top result"),
            _el("head", "Songs", 260),
            _el("row", "Marvins Room · Drake · 5:47", 300, region="Songs"),
            _el("btn", "Play Marvins Room", 300, region="Songs"),
            _el("row", "Hotline Bling · Drake · 4:27", 340, region="Songs"),
            _el("btn", "Play Hotline Bling", 340, region="Songs"),
            _el("row", "Marvin's Room (Cover) · Various · 4:01", 380, region="Songs"),
            _el("btn", "Play Marvin's Room (Cover)", 380, region="Songs"),
            _el("btn", "Shuffle", 700),
            _el("btn", "Next", 700),
            _el("slider", "Volume", 700),
        ],
    )
    mail = ScreenMap(
        "Mail",
        "New Message",
        [
            _el("btn", "Send", 10),
            _el("btn", "Attach", 10),
            _el("field", "To", 60, focused=True),
            _el("field", "Cc", 100),
            _el("field", "Subject", 140),
            _el("area", "Message body", 200),
            _el("btn", "Format", 10),
            _el("btn", "Discard", 10),
        ],
    )
    return [
        ("search", "search the web for weather today", ddg, "type", "Search with DuckDuckGo"),
        ("spotify", "play Marvins Room by Drake", spotify, "click", "Play Marvins Room by Drake|Play Marvins Room"),
        ("email", "email john@acme.com that I'm running 10 minutes late", mail, "type", "To"),
    ]


def run(
    base: str, key: str, models: list[str], runs: int = 3, reasoning: str = "low", out=print, timeout: float = 10.0
) -> list[dict]:
    rows = []
    out(f"{len(models)} models × {len(cases())} tasks × {runs} runs · reasoning={reasoning or 'default'}")
    out("times = until the first step arrives (Halo Jump starts acting then)\n")
    import sys

    for model in models:
        times, correct, valid, errors = [], 0, 0, []
        fails_in_row = 0
        print(f"  {model:52} ", end="", flush=True)
        for _ in range(runs):
            if fails_in_row >= 2:
                break
            for _, task, screen, op, want in cases():
                if fails_in_row >= 2:
                    break  # this model isn't working right now: move on
                p = Planner(base, model, api_key=key, timeout=timeout, reasoning=reasoning, warm=False)
                p.start(task)
                t = time.perf_counter()
                try:
                    steps, done, _ = p.next(screen.text())
                except PlannerError as exc:
                    errors.append(str(exc)[:120])
                    fails_in_row += 1
                    sys.stdout.write("x")
                    sys.stdout.flush()
                    continue
                except Exception as exc:  # network hiccup, bad reply
                    errors.append(f"{type(exc).__name__}: {exc}"[:120])
                    fails_in_row += 1
                    sys.stdout.write("x")
                    sys.stdout.flush()
                    continue
                fails_in_row = 0
                sys.stdout.write(".")
                sys.stdout.flush()
                times.append((time.perf_counter() - t) * 1000)
                valid += 1
                wanted = set(want.split("|"))
                hit = next((s for s in steps if s.op == op), None)
                el = screen.by_id.get(hit.element_id) if hit else None
                if el is not None and el.label in wanted:
                    correct += 1
        total = runs * len(cases())
        row = {
            "model": model,
            "median_ms": statistics.median(times) if times else None,
            "best_ms": min(times) if times else None,
            "correct": correct,
            "valid": valid,
            "total": total,
            "error": errors[0] if errors else "",
        }
        rows.append(row)
        med = f"{row['median_ms']:6.0f}ms" if times else "   fail "
        best = f"{row['best_ms']:6.0f}ms" if times else ""
        out(f"  median {med}  best {best}  right {correct}/{total}" + (f"  ⚠ {row['error']}" if row["error"] else ""))
    ok = [r for r in rows if r["median_ms"] is not None and r["correct"] >= 0.8 * r["total"]]
    if ok:
        best = min(ok, key=lambda r: r["median_ms"])
        out(f"\nFastest model that got ≥80% right: {best['model']}  ({best['median_ms']:.0f}ms median)")
        out(f"Put it in .env:  HALO_MODEL={best['model']}")
    return rows
