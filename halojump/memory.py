"""Plans that worked, kept so the same request next time runs with no model call.

Only runs that ended with verified on-screen proof are saved. A replay targets elements by their
label (not by id or position), checks the same proof at the end, and hands over to the planner the
moment anything doesn't match, so a stale memory costs one planner call, never a wrong "done".
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path

from . import shapes
from .steps import Step

PATH = Path.home() / ".halojump" / "memory.json"
VERSION = 5
LIMIT = 500  # newest plans kept


def key(task: str) -> str:
    return re.sub(r"\s+", " ", task.strip().lower())


class Memory:
    def __init__(self, path: Path = PATH):
        self.path = path
        try:
            saved = json.loads(path.read_text())
            # Older versions accepted weaker proof, and learned detours along with the steps that worked: start over.
            self.data: dict = saved["plans"] if saved.get("version") == VERSION else {}
            self.shapes: dict = saved.get("shapes", {}) if saved.get("version") == VERSION else {}
        except Exception:
            self.data, self.shapes = {}, {}

    def get(self, task: str) -> tuple[list[Step], str] | None:
        rec = self.data.get(key(task))
        if not rec or not rec.get("proof"):
            try:
                return shapes.fill(task, self.shapes)
            except (KeyError, ValueError, TypeError):
                return None
        try:
            return [Step.from_dict(d) for d in rec["steps"]], rec["proof"]
        except (KeyError, ValueError):
            return None

    def put(self, task: str, steps: list[Step], proof: str) -> None:
        if not steps or not proof or any(s.x is not None for s in steps):
            return  # position clicks don't replay safely
        steps = [s for s in steps if s.op not in ("look", "wait")]
        if any(s.op == "note" for s in steps):
            return  # what was read off the screen will be different next time
        # Only plans that mean the same thing wherever you start: they open their own app first, and
        # don't press bare keys like space or k, which toggle whatever is happening at the time.
        if not steps or steps[0].op != "open":
            return
        if any(s.op == "press" and (len(s.key) == 1 or s.key.lower() == "space") for s in steps):
            return
        out = []
        for s in steps:
            d = {"op": s.op}
            for f in ("target", "text", "key"):
                if getattr(s, f):
                    d[f] = getattr(s, f)
            if s.op == "scroll":
                d["direction"] = s.direction
            if s.op in ("click", "type") and not s.target and s.element_id:
                d["id"] = s.element_id
            out.append(d)
        learned = shapes.learn(task, steps, proof)
        if learned:
            self.shapes.pop(learned[0], None)
            self.shapes[learned[0]] = learned[1]
        self.data.pop(key(task), None)
        self.data[key(task)] = {"steps": out, "proof": proof}
        while len(self.data) > LIMIT:
            self.data.pop(next(iter(self.data)))
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps({"version": VERSION, "plans": self.data, "shapes": self.shapes}, indent=1))
            os.replace(tmp, self.path)
        except OSError:
            pass

    def forget(self, task: str, shortcuts: bool = True) -> None:
        """This was done wrong: drop the plan, and any shortcut that covers the request."""
        found = self.data.pop(key(task), None) is not None
        for shape in [s for s, rec in self.shapes.items() if shortcuts and shapes.fill(task, {s: rec})]:
            del self.shapes[shape]
            found = True
        if found:
            try:
                self.path.write_text(
                    json.dumps({"version": VERSION, "plans": self.data, "shapes": self.shapes}, indent=1)
                )
            except OSError:
                pass
