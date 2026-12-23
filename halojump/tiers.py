"""Find the control a step means without asking a model: an exact label match first, then a close one, and
only when it's clear which one is meant. Takes about a millisecond."""

from __future__ import annotations

import re
import time
from dataclasses import dataclass
from functools import lru_cache

from rapidfuzz import fuzz, process

from .screenmap import Element

# Words in a step that say what kind of element is meant.
ROLE_HINTS = {
    "button": {"btn", "menu"},
    "btn": {"btn", "menu"},
    "link": {"link"},
    "tab": {"tab"},
    "field": {"field", "area", "combo", "secret"},
    "box": {"field", "area", "combo", "check"},
    "input": {"field", "area", "combo"},
    "checkbox": {"check"},
    "menu": {"menu", "item"},
    "item": {"item", "row", "cell"},
    "option": {"item", "radio"},
}
FILLER = re.compile(r"\b(the|a|an|on|in|into|at|to|called|named|labelled|labeled)\b", re.I)


@dataclass
class Resolution:
    element: Element | None
    tier: str  # "exact" | "fuzzy" | "none"
    ms: float
    candidates: list[Element]  # best few, for the log


@lru_cache(maxsize=8192)  # the same labels are looked at again on every read of a screen
def normalize(text: str) -> str:
    text = re.sub(r"[\"'“”‘’…:]", "", text.lower())
    return re.sub(r"\s+", " ", text).strip()


def parse_target(target: str) -> tuple[str, set[str] | None]:
    """'the Send button' -> ('send', {'btn','menu'})."""
    words = normalize(target).split()
    roles = None
    if len(words) > 1 and words[-1] in ROLE_HINTS:
        roles = ROLE_HINTS[words[-1]]
        words = words[:-1]
    # Drop leading filler ("the", "on the") but never the whole name: "To" is a real label.
    while len(words) > 1 and FILLER.fullmatch(words[0]):
        words = words[1:]
    return " ".join(words), roles


def _pool(elements: list[Element], roles: set[str] | None, want_text_input: bool) -> list[Element]:
    pool = [e for e in elements if e.actionable and e.enabled]
    if want_text_input:
        typed = [e for e in pool if e.role in {"field", "area", "combo", "secret"}]
        pool = typed or pool
    if roles:
        pool = [e for e in pool if e.role in roles] or pool
    return pool


def _names_it(name: str, label: str) -> bool:
    """ "Save" is not "Energy Saver is on", however alike the letters are: every word has to be there, or the whole
    label has to be a near miss, as with a typo."""
    there = set(re.findall(r"\w+", label))
    return set(re.findall(r"\w+", name)) <= there or fuzz.ratio(name, label) >= 75


def exact(name: str, pool: list[Element]) -> list[Element]:
    return [e for e in pool if normalize(e.label) == name]


def resolve(
    target: str,
    elements: list[Element],
    *,
    want_text_input: bool = False,
    fuzzy_min: float = 88.0,
    fuzzy_margin: float = 8.0,
) -> Resolution:
    start = time.perf_counter()
    name, roles = parse_target(target)
    pool = _pool(elements, roles, want_text_input)
    ms = lambda: (time.perf_counter() - start) * 1000  # noqa: E731

    if not name or not pool:
        return Resolution(None, "none", ms(), [])

    hits = exact(name, pool)
    if len(hits) == 1:
        return Resolution(hits[0], "exact", ms(), hits)

    labels = [normalize(e.label) for e in pool]
    scored = process.extract(name, labels, scorer=fuzz.WRatio, limit=min(12, len(pool)))
    candidates = [pool[i] for _, _, i in scored]
    if scored:
        best = scored[0][1]
        second = scored[1][1] if len(scored) > 1 else 0.0
        if best >= fuzzy_min and best - second >= fuzzy_margin and _names_it(name, labels[scored[0][2]]):
            return Resolution(pool[scored[0][2]], "fuzzy", ms(), candidates)
        # Near-tie: break it with cheap signals instead of a model.
        close = [pool[i] for _, score, i in scored if score >= max(60.0, best - fuzzy_margin)]
        if len(close) > 1 and best >= 60:
            if want_text_input:
                focused = [e for e in close if e.focused]
                if len(focused) == 1:  # you're already in that box
                    return Resolution(focused[0], "fuzzy", ms(), candidates)
            prefix = [e for e in close if normalize(e.label).startswith(name)]
            if len(prefix) == 1:  # "Search" -> "Search with DuckDuckGo", not "smart search field"
                return Resolution(prefix[0], "fuzzy", ms(), candidates)
            if want_text_input:
                web = [e for e in close if e.web]
                if len(web) == 1:  # a page's field over the browser's own address bar
                    return Resolution(web[0], "fuzzy", ms(), candidates)

    return Resolution(None, "none", ms(), candidates)
