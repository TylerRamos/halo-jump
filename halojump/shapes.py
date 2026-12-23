"""Learning from what worked. "play rain sounds on YouTube" succeeded, so "play jazz on YouTube" is the
same steps with other words: open that search, start the matching result. No model call needed.

A shape is a request with one gap ("play {} on youtube") and steps with the same gap. It's only learned
from a run that was verified, only when every step is accounted for, and it's checked the same way at the
end. If anything doesn't fit on the day, the planner takes over from there."""

from __future__ import annotations

import re
from urllib.parse import parse_qsl, quote, quote_plus, unquote, urlsplit

from .steps import Step

GAP = "{}"
LEAD = re.compile(
    r"^(?:(?:can|could|would|will) you|please|hey|ok|okay|halo(?: jump)?|now|go ahead and|i want you to|just)\b[\s,]*",
    re.I,
)
TAIL = re.compile(r"[\s,]*\b(?:please|for me|right now|thanks|thank you)[.!?]*$", re.I)
# Words that point at something else: "play it again on YouTube" is not a search for "it again".
POINTING = {
    "it",
    "that",
    "this",
    "again",
    "same",
    "next",
    "previous",
    "last",
    "one",
    "another",
    "something",
    "anything",
}


def tokens(task: str) -> list[str]:
    t = task.strip()
    while LEAD.search(t):
        t = LEAD.sub("", t, count=1)
    while TAIL.search(t):
        t = TAIL.sub("", t, count=1)
    out = t.split()
    return [w for i, w in enumerate(out) if not (i == 1 and w.lower() == "some")]


def plain(word: str) -> str:
    return re.sub(r"[^\w']", "", word.lower())


def _alike(a: str, b: str) -> bool:
    return a == b or (len(a) >= 4 and len(b) >= 4 and a[:4] == b[:4])  # noise / noises


def window(words: list[str], text: str) -> tuple[int, int] | None:
    """Where in the request does this text come from? (start, end), or None."""
    want = [plain(w) for w in re.findall(r"[\w']+", text)]
    if not want:
        return None
    for size in range(len(want), len(want) + 2):
        for i in range(0, len(words) - size + 1):
            part = [plain(w) for w in words[i : i + size]]
            if all(any(_alike(w, p) for p in part) for w in want) and (
                _alike(want[0], part[0]) and _alike(want[-1], part[-1])
            ):
                return i, i + size
    return None


def _query(link: str) -> str | None:
    """The searched words in a link, or None."""
    if re.match(r"https?://", link, re.I):
        pairs = parse_qsl(urlsplit(link).query)
        return pairs[0][1] if len(pairs) == 1 else None
    m = re.match(r"^[\w+.-]+:search:(.+)$", link)
    return unquote(m.group(1)) if m else None


def learn(task: str, steps: list[Step], proof: str) -> tuple[str, dict] | None:
    words = tokens(task)
    spans = [window(words, s.text) for s in steps if s.op == "type"]
    spans += [window(words, _query(s.text) or "") for s in steps if s.op == "open"]
    spans = [s for s in spans if s and s[0] >= 1]
    if not spans:
        return None
    start, end = max(spans, key=lambda s: s[1] - s[0])
    gap, fixed = words[start:end], [plain(w) for w in words[:start] + words[end:]]
    if len(fixed) < 2 or not gap:
        return None
    gap_words = {plain(w) for w in gap}

    def from_gap(text: str) -> float:
        have = {plain(w) for w in re.findall(r"[\w']+", text)}
        return sum(any(_alike(g, h) for h in have) for g in gap_words) / len(gap_words)

    out = []
    for s in steps:
        d = {"op": s.op, **{f: getattr(s, f) for f in ("target", "text", "key") if getattr(s, f)}}
        if s.op == "scroll":
            d["direction"] = s.direction
        if s.op == "type":
            if window(words, s.text) == (start, end):
                d["text"] = GAP
            elif from_gap(s.text) > 0 or not {plain(w) for w in s.text.split()} <= set(fixed):
                return None  # words from somewhere else: this one doesn't generalize
        elif s.op == "open" and (q := _query(s.text)) is not None:
            if window(words, q) != (start, end):
                return None
            web = s.text.lower().startswith("http")
            for enc in {quote_plus(q), quote(q), q, quote(q, safe="")}:
                if enc in s.text:
                    d["text"] = s.text.replace(enc, GAP)
                    d["fill"] = "plus" if web else "percent"
                    break
            else:
                return None
        elif s.op == "click":
            if not s.target:
                return None
            if from_gap(s.target) > 0:
                d["target"], d["about"] = GAP, True
                if out and out[-1].get("about"):
                    continue  # a suggestion, then the result: starting the result is what matters
            elif len(s.target.split()) >= 5:
                return None  # some item's own title: it belongs to that request only
        out.append(d)
    if from_gap(proof) >= 0.6:
        proof = GAP
    elif not re.match(r"pause\b", proof, re.I):
        return None
    shape = " ".join([plain(w) for w in words[:start]] + [GAP] + [plain(w) for w in words[end:]])
    return shape, {"steps": out, "proof": proof}


def _forms(shapes: dict):
    """Every learned shape, newest first; then the same ones without naming the app, so "message Riley
    hi" goes where "message Riley on Discord ..." went. Left out if two apps would fit."""
    parts = [(*(p.split() for p in shape.partition(GAP)), rec) for shape, rec in reversed(list(shapes.items()))]
    for before, _, after, rec in parts:
        yield before, after, rec
    short: dict[tuple, list] = {}
    for before, _, after, rec in parts:
        if (
            len(before) >= 4
            and before[-2] in ("on", "in", "over", "via")
            and any(d["op"] == "type" for d in rec["steps"])
        ):
            short.setdefault((tuple(before[:-2]), tuple(after)), []).append(rec)
    for (before, after), recs in short.items():
        if len(recs) == 1:
            yield list(before), list(after), recs[0]


def fill(task: str, shapes: dict) -> tuple[list[Step], str] | None:
    words = tokens(task)
    have = [plain(w) for w in words]
    for before, after, rec in _forms(shapes):
        if (
            len(have) <= len(before) + len(after)
            or have[: len(before)] != before
            or (after and have[-len(after) :] != after)
        ):
            continue
        gap = words[len(before) : len(words) - len(after)]
        if (
            len(gap) > 1
            and plain(gap[0]) in ("on", "in", "over", "via")
            and any(d["op"] == "type" for d in rec["steps"])
        ):
            continue  # "message Riley on Slack hi" names an app of its own
        said = " ".join(gap)
        writes = any(d["op"] == "type" for d in rec["steps"])
        if {plain(w) for w in gap} & POINTING and len(gap) < 4 and not writes:
            continue
        if (
            not writes
            and re.search(r"\b(and|then)\b", said, re.I)
            and re.search(
                r"\b(and|then)\s+(\w+\s+)?(play|open|send|message|turn|pause|skip|close|search|tell|make|set)\b",
                said,
                re.I,
            )
        ):
            continue  # two requests in one: let the planner sort it out
        said = said.strip(" ,")
        steps = []
        for d in rec["steps"]:
            s = Step.from_dict(d)
            coded = quote_plus(said) if d.get("fill") == "plus" else quote(said) if d.get("fill") else said
            s.text = s.text.replace(GAP, coded)
            s.target = s.target.replace(GAP, said)
            steps.append(s)
        return steps, rec["proof"].replace(GAP, said)
    return None
