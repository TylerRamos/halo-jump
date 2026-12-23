"""Comparing what people say with what is written on a screen."""

from __future__ import annotations

import re

# Words that say what to do rather than what to do it with.
COMMAND = set(
    "can you could would please hi hey ok play put on up some by a an the me my for song songs music track "
    "video videos playlist album open and of from to i want listen watch now in with something start turn".split()
)
MEDIA = {"play", "listen", "watch"}


LOOSE = str.maketrans(dict.fromkeys("\"“”'’‘·•|–—-", " "))


def words(text: str) -> set[str]:
    return set(re.findall(r"\w+", text.lower()))


def norm(text: str) -> str:
    """For loose comparison: case, quotes, dashes and spacing don't matter."""
    return " ".join(text.lower().translate(LOOSE).split())


def bare(label: str) -> str:
    """ "Play (k)" -> "play": a control's name without its shortcut."""
    return re.sub(r"\s*\(.*?\)|keyboard shortcut.*", "", label.lower()).strip()


def covers(text: str, subject: set[str]) -> float:
    """How much of the subject does this text mention, from 0 to 1?"""
    return len(subject & words(text)) / len(subject) if subject else 0.0


SPELLED = re.compile(r"\b(\w{2,}),?\s+((?:[A-Za-z][\s.-]+){2,}[A-Za-z])\b(?=[\s.,!?]|$)")


def unspell(task: str) -> str:
    """ "search for Jev, J E V" is the word Jev, spelled out so it's heard right. Spelling wins: "Geoff, J E F F" is Jeff."""

    def word(m: re.Match) -> str:
        said, letters = m[1], re.sub(r"[^A-Za-z]", "", m[2])
        if said[0].lower() != letters[0].lower() and set(said.lower()).isdisjoint(letters.lower()):
            return m[0]  # "press A B C": letters of their own
        if (
            len(set(said.lower()) & set(letters.lower())) < len(set(letters.lower())) / 2
            or abs(len(said) - len(letters)) > 3
        ):
            return m[0]
        return (
            letters
            if letters.isupper() and said.isupper()
            else letters.capitalize()
            if said[0].isupper()
            else letters.lower()
        )

    return SPELLED.sub(word, task)


# "open example.com/a", "the price on https://shop.example/lamps", but not "email sam@example.com"
NAMED_LINK = re.compile(
    r"(?:https?://[^\s,;\"'<>]+"
    r"|(?<=\bopen )(?:[\w-]+\.)+(?:com|org|net|io|dev|ai|gov|edu|co|tv|me|uk|ca)\b(?:/[^\s,;\"'<>]*)?"
    r"|(?<=\bto )(?:[\w-]+\.)+(?:com|org|net|io|dev|ai|gov|edu|co|tv|me|uk|ca)\b(?:/[^\s,;\"'<>]*)?"
    r"|(?<=\bon )(?:[\w-]+\.)+(?:com|org|net|io|dev|ai|gov|edu|co|tv|me|uk|ca)\b(?:/[^\s,;\"'<>]*)?)",
    re.I,
)


def first_link(task: str) -> str:
    """The first web address a request names, ready to open. "" if it names none."""
    m = NAMED_LINK.search(task)
    link = m[0].rstrip(".)?!") if m else ""
    return link if not link or "://" in link else f"https://{link}"


def is_search_link(text: str) -> bool:
    """A link that only shows search results: spotify:search:..., https://site/results?q=..."""
    return ":" in text and ("search" in text.lower() or "?" in text)


def clean_proof(text: str) -> str:
    """Models sometimes quote a whole screen line (#id role "label"); keep just the label."""
    m = re.match(r'^\s*#?\w+\s+\w+\s+"(.+?)"', text or "")
    return (m.group(1) if m else text or "").strip()
