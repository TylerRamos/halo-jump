"""Hard requests get a plan first. A stronger model splits the request into goals; the quick model then does
them one at a time, each checked on screen. If a goal fails, the stronger model looks at what happened and
plans the rest again. Simple requests never come here, so they stay fast."""

from __future__ import annotations

import json
import re

import httpx

THINKER = "openai/gpt-oss-120b"  # on OpenRouter, unless HALO_THINKER says otherwise
WORK = re.compile(
    r"\b(compare|cheapest|best|summari[sz]e|research|organi[sz]e|sort|rename|every|each|all (?:of )?(?:my|the)|"
    r"figure out|find out|fill (?:in|out)|plan|book|schedule|collect|list of|top \d+|between|spreadsheet|report)\b",
    re.I,
)
PART = re.compile(
    r"(?:,|\band\b|\bthen\b|\bafter that\b|\bbefore\b)\s+(?:then\s+)?(?:open|play|find|search|look|copy|paste|write|send|"
    r"message|email|save|create|make|add|put|go|click|check|download|close|move|tell|post|turn|set)\b",
    re.I,
)
URL = re.compile(r"https?://|\b[\w-]+\.(?:com|org|net|io|dev|app|co)\b", re.I)
SENDS = re.compile(
    r"^\W*(?:(?:can|could|would) you |please |hey )*(?:message|text|dm|tell|email|reply|send|write|say)\b", re.I
)

PROMPT = """You plan work on the user's Mac for a quick assistant that can open apps and websites, click, type, press keys
and read the screen. Split the request into the fewest goals that get it done.
Answer with one JSON object: {"goals": ["...", "..."]}
- Each goal is one plain sentence the assistant can finish and check on screen by itself, and names the app or site.
- When a later goal needs something found earlier, say so: "Find the cheapest ... and note its name and price", then
  "Using the notes, write ...". The assistant keeps notes between goals.
- Keep to what was asked. Never add sending, buying, deleting or signing in that the user didn't ask for.
- At most 8 goals. One goal is fine if that's all it needs."""


def is_hard(task: str, apps: int = 0) -> bool:
    """Worth a plan? Judged from the words alone, so easy requests lose no time."""
    if SENDS.search(task):
        return apps >= 2 and bool(WORK.search(task))  # a message may say anything; its words aren't work
    parts = 1 + len(PART.findall(task))
    return (
        parts >= 5
        or (parts >= 3 and apps >= 1 and not URL.search(task))
        or (apps >= 2 and parts >= 2)
        or (len(WORK.findall(task)) >= 1 and len(task.split()) >= 6)
    )


def goals(
    task: str,
    planner,
    model: str,
    context: str = "",
    done: list[str] | None = None,
    failed: str = "",
    notes: list[str] | None = None,
    timeout: float = 15.0,
) -> list[str]:
    """The goals still to do, or [] if there's no usable answer (then the request is done the usual way)."""
    said = [f"Request: {task}"]
    if context:
        said.append(context)
    if done:
        said.append("Already done:\n" + "\n".join(f"- {d}" for d in done))
    if notes:
        said.append("Notes so far:\n" + "\n".join(f"- {n}" for n in notes))
    if failed:
        said.append(
            f"This went wrong: {failed}\nPlan what's left again, another way. If it can't be done, answer {{\"goals\": []}}."
        )
    body = {
        "model": model,
        "temperature": 0,
        "max_tokens": 3000,
        "messages": [{"role": "system", "content": PROMPT}, {"role": "user", "content": "\n\n".join(said)}],
    }
    if "openrouter.ai" in planner.url:
        body["reasoning"] = {"effort": "medium", "exclude": True}
        body["provider"] = {"sort": "throughput"}
    try:
        r = httpx.post(planner.url, json=body, headers=planner.headers, timeout=timeout)
        text = r.json()["choices"][0]["message"]["content"] or ""
        found = json.loads(text[text.index("{") : text.rindex("}") + 1]).get("goals") or []
        return [str(g).strip() for g in found if str(g).strip()][:8]
    except Exception:
        return []


WRITER = """You write exactly what the user asked for, ready to paste. Output only the text itself: no introduction, no notes, no
quotation marks around it, no markdown unless asked. If they ask for the full text of a well-known document that is in the
public domain, give all of it, accurately. Never shorten it or put "..." in place of a part. If it's a work still under
copyright, such as recent song lyrics or a book, write a short original description of it instead."""


def compose(what: str, task: str, planner, model: str, notes: list[str] | None = None, timeout: float = 60.0) -> str:
    """Long text, written in full by the stronger model. "" if that didn't work."""
    said = f"Write: {what}\nThis is for the request: {task}" + ("\nFacts to use: " + "; ".join(notes) if notes else "")
    body = {
        "model": model or planner.model,
        "temperature": 0.3,
        "max_tokens": 12000,
        "messages": [{"role": "system", "content": WRITER}, {"role": "user", "content": said}],
    }
    if "openrouter.ai" in planner.url:
        body["reasoning"] = {"effort": "low", "exclude": True}
        body["provider"] = {"sort": "throughput"}
    try:
        r = httpx.post(planner.url, json=body, headers=planner.headers, timeout=timeout)
        choice = r.json()["choices"][0]
        text = (choice["message"]["content"] or "").strip()
        return "" if choice.get("finish_reason") == "length" else text  # half a document is worse than none
    except Exception:
        return ""


def pieces(text: str, most: int = 1900) -> list[str]:
    """Split a long message where a person would: between paragraphs, then sentences, then words."""
    out: list[str] = []
    rest = text.strip()
    while len(rest) > most:
        part = rest[:most]
        cut = next(
            (c for c in (part.rfind("\n\n"), part.rfind("\n"), part.rfind(". ") + 1, part.rfind(" ")) if c > most // 3),
            most,
        )
        out.append(rest[:cut].strip())
        rest = rest[cut:].strip()
    return [p for p in [*out, rest] if p]
