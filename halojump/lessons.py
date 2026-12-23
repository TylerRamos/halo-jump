"""What the user had to correct, so they only have to say it once.

"No, not in Incognito" after a request does two things: the way it was just done is forgotten, so it's never
replayed, and the correction is kept and shown to the model whenever a similar request comes up."""

from __future__ import annotations

import json
import os
import re
import time
from pathlib import Path

PATH = Path.home() / ".halojump" / "lessons.json"
KEEP = 60
SOON = 120.0  # seconds after a request in which "no, ..." is about that request
WRONG = re.compile(
    r"^\W*(?:no\b(?! problem| worries| thanks)|nope\b|wrong\b|not (?:that|this|the|in|on|there)\b|that's (?:not|wrong)\b|"
    r"thats (?:not|wrong)\b|i (?:meant|said)\b|you (?:did|sent|opened|played|clicked)\b.*\bwrong\b|don't (?:use|open|do)\b)",
    re.I,
)
SMALL = set("a an the to on in of for and it is my me you can could please some with that this i do no not".split())


def corrects(text: str) -> bool:
    return bool(WRONG.search(text.replace("’", "'")))


def _words(text: str) -> set[str]:
    return set(re.findall(r"\w+", text.lower())) - SMALL


class Lessons:
    def __init__(self, path: Path = PATH):
        self.path = path
        try:
            self.rows: list[dict] = json.loads(path.read_text())
        except Exception:
            self.rows = []

    def add(self, request: str, did: str, correction: str) -> None:
        self.rows = [r for r in self.rows if (r["request"], r["correction"]) != (request, correction)]
        self.rows.append({"request": request, "did": did[:200], "correction": correction, "t": round(time.time())})
        self.rows = self.rows[-KEEP:]
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(self.rows, indent=1))
            os.replace(tmp, self.path)
        except OSError:
            pass

    def about(self, task: str, most: int = 5) -> list[dict]:
        """The corrections that could matter for this request, closest first."""
        want = _words(task)
        scored = [
            (len(want & _words(r["request"] + " " + r["correction"])), r["t"], i) for i, r in enumerate(self.rows)
        ]
        return [self.rows[i] for n, _, i in sorted(scored, reverse=True) if n][:most]

    def note(self, task: str) -> str:
        rows = self.about(task)
        if not rows:
            return ""
        return "This user corrected you before. Don't repeat these mistakes:\n" + "\n".join(
            f'- Asked "{r["request"]}", you did: {r["did"] or "something else"}. They said: "{r["correction"]}"'
            for r in rows
        )
