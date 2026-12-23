"""Windows and playback: "minimize Spotify", "close this window", "pause the music".

macOS can do these directly, for any app, without looking for a button. So no model is asked, and it works on windows
that can't be read at all.
"""

from __future__ import annotations

import re

from rapidfuzz import fuzz

LEAD = re.compile(
    r"^(?:please|can you|could you|would you|hey|ok|okay|halo(?: jump)?|now|just|no|so|go ahead and|go and|i want you to)\s+"
)
TAIL = re.compile(
    r"\s+(?:please|for me|right now|now|real quick|thanks|thank you|on (?:my|this|the) (?:mac|computer|laptop))$"
)
MORE = re.compile(
    r"\b(?:and|or|then|but|all|every|everything|both|each|tabs?|pages?|windows|apps|others?|without|except|popup|dialog|chat|email)\b"
)
VERB = re.compile(r"(minimi[sz]e|hide|quit|exit|close|shut)(?: (?:down|out(?: of)?))?(?: (.+))?")
FILLER = {"the", "my", "this", "that", "it", "window", "app", "application", "one", "screen"}
THING = r"(?:it|this|that|(?:(?:the|this|that|my) )?(?:[\w']+ ){0,2}(?:music|song|track|video|playback|audio|sound|podcast|playlist)|spotify|youtube)"
MEDIA = (
    (re.compile(rf"pause(?: {THING})?|stop (?:playing(?: {THING})?|{THING})"), "pause"),
    (re.compile(rf"(?:resume|unpause|keep playing|continue playing)(?: {THING})?"), "play"),
    (re.compile(r"(?:next|skip)(?: (?:the |this |to the next )?(?:song|track|one|video|it|this))?|play the next (?:song|track|one)"), "next"),
    (re.compile(r"(?:previous|last) (?:song|track)|(?:go back|back) (?:a|one) (?:song|track)|play the (?:last|previous) (?:song|track)"), "previous"),
)  # fmt: skip


def tidy(task: str) -> str:
    t = re.sub(r"\s+", " ", re.sub(r"[.!?,]+", " ", task.lower())).strip()
    for rule in (LEAD, TAIL):
        while (cut := rule.sub("", t)) != t:
            t = cut
    return t


def sound(text: str) -> str:
    """Roughly how it sounds: "get up" and "GitHub" come out the same."""
    letters = re.sub(r"[^a-z]", "", text.lower())
    out = letters[:1] if letters[:1] in "aeiou" else ""
    for c in letters:
        for group, one in (
            ("pb", "b"),
            ("dt", "t"),
            ("ckqgx", "k"),
            ("szj", "s"),
            ("fv", "f"),
            ("mn", "n"),
            ("l", "l"),
            ("r", "r"),
        ):
            if c in group and not out.endswith(one):
                out += one
    return out


def alike(said: str, name: str) -> bool:
    a, b = sound(said), sound(name)
    return len(a) >= 3 and a == b and fuzz.ratio(re.sub(r"\W", "", said.lower()), re.sub(r"\W", "", name.lower())) >= 50


def match(said: str, running: list[str]) -> str:
    """The running app meant, also when speech recognition got its name slightly wrong. "" if none, or several."""
    want = re.sub(r"^(?:apple|google|microsoft|adobe) (?=\w)", "", said.lower().strip()) or said
    if any(n.lower() == said.lower().strip() for n in running):
        want = said.lower().strip()
    for test in (
        lambda n: n.lower() == want,
        lambda n: len(want) >= 3 and want in (n.lower().split(" ", 1)[0], n.lower().split(" ", 1)[-1]),
        lambda n: any(alike(want, part) for part in (n, *n.split())),
    ):
        fits = [n for n in running if test(n)]
        if fits:
            return fits[0] if len(fits) == 1 else ""
    return ""


def misheard(task: str, running: list[str]) -> list[tuple[str, str]]:
    """[("get up", "GitHub Desktop")]: words in the request that sound like an open app it doesn't name."""
    said = re.findall(r"[a-z']+", task.lower())
    found = []
    for name in running:
        parts = [p for p in name.split() if len(p) >= 5]
        if any(p.lower() in said for p in name.split()):
            continue
        for size in (1, 2):
            for i in range(len(said) - size + 1):
                words = " ".join(said[i : i + size])
                if any(alike(words, p) for p in parts) and (words, name) not in found:
                    found.append((words, name))
    return found[:2]


def parse(task: str, running: list[str]) -> tuple[str, str] | None:
    """("window", "minimize Spotify") or ("media", "pause"), or None if it's anything less plain."""
    t = tidy(task)
    for rule, what in MEDIA:
        if rule.fullmatch(t):
            return "media", what
    m = VERB.fullmatch(t)
    if m is None or MORE.search(t):
        return None
    verb = {"minimise": "minimize", "exit": "quit", "shut": "close"}.get(m[1], m[1])
    rest = (m[2] or "").split()
    name = " ".join(w for w in rest if w not in FILLER) or (" ".join(rest) if match(" ".join(rest), running) else "")
    if name:
        app = match(name, running) or match(" ".join(rest), running)
        if not app:
            return None
        if verb == "close" and "window" not in rest:
            verb = "quit"
        return "window", f"{verb} {app}"
    if verb in ("close", "quit") and not rest:
        return None  # close what?
    if verb == "close" and {"app", "application"} & set(rest):
        verb = "quit"
    return "window", verb
