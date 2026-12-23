"""Something was said while a task is running. What does it mean for that task?

next     a further request: line it up and do it afterwards
replace  a correction or change of mind about what's running now
stop     stop everything
ignore   not meant for the computer

Clear cases are settled by their words, instantly. The rest take one short question to the model, while
the running task carries on. If the answer is slow or unclear it's "next", which loses nothing."""

from __future__ import annotations

import json
import re

import httpx

STOP = re.compile(r"^(stop|cancel|never ?mind|abort|stop (it|that|everything)|cancel (it|that)|forget it)$")
CHANGE = re.compile(r"^(no|nope|wait|actually|instead|i mean|i meant|not that|not this|scratch that|the other one)\b")
AFTER = re.compile(
    r"^(then|and then|after that|afterwards|next|also|and also|when (you're|that's|you are|it's) done|once)\b"
)
NOISE = re.compile(
    r"^(yeah|yes|yep|ok|okay|um+|uh+|hm+|right|thanks|thank you|cool|nice|good|great|oh|wow|hi|hello|hey)$"
)

PROMPT = """A voice assistant is doing a task on the user's computer. The user just said something else.
Answer with one JSON object: {"do": "next" | "replace" | "stop" | "ignore"}
next: another thing to do afterwards. replace: it corrects or changes the task being done now.
stop: they want it to stop. ignore: they aren't talking to the assistant (talking to someone else, a video, lyrics).
A new, separate request is "next", even if it's about the same app."""


def tidy(text: str) -> str:
    return re.sub(r"[^\w\s']", "", text.lower().replace("’", "'")).strip()


def by_words(text: str) -> str | None:
    t = tidy(text)
    for rule, answer in ((STOP, "stop"), (NOISE, "ignore"), (CHANGE, "replace"), (AFTER, "next")):
        if rule.search(t):
            return answer
    return None if t else "ignore"


def decide(text: str, running: str, queued: list[str], sure: bool, planner=None, timeout: float = 2.5) -> str:
    """`sure`: they said the assistant's name or held the key, so it was meant for it."""
    answer = by_words(text)
    if answer is None and planner is not None:
        answer = ask(text, running, queued, planner, timeout)
    if answer == "ignore" and sure and not NOISE.search(tidy(text)):
        answer = "next"
    return answer or "next"


def ask(text: str, running: str, queued: list[str], planner, timeout: float) -> str | None:
    said = json.dumps({"doing_now": running, "already_waiting": queued[:5], "just_said": text})
    body = {
        "model": planner.model,
        "temperature": 0,
        "messages": [{"role": "system", "content": PROMPT}, {"role": "user", "content": said}],
    }
    if planner.reasoning and "openrouter.ai" in planner.url:
        body["reasoning"] = {"effort": "low", "exclude": True}
    try:
        r = httpx.post(planner.url, json=body, headers=planner.headers, timeout=timeout)
        m = re.search(r'"do"\s*:\s*"(next|replace|stop|ignore)"', r.json()["choices"][0]["message"]["content"] or "")
        return m.group(1) if m else None
    except Exception:
        return None
