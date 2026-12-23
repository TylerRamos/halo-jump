"""Guardrails: limits that hold in every mode, whatever the model says.

safety.py decides when to ask, which depends on the mode you picked. The rules here don't. They exist for the
cases where a wrong step can't be undone, or where someone else may be steering: a web page, a message or an
email can hold text written to fool an assistant, and a model can fall for it. Nothing here asks a model.

  blocked   never done, even with a yes: do it yourself
  ask       always needs your yes, in Full auto too

Patterns can't recognize every dangerous command. That's why anything run in a terminal needs a yes, and the
list of blocked ones is only a second layer."""

from __future__ import annotations

import re
from dataclasses import dataclass

from .safety import ALWAYS_ASK, RISKY, chord
from .screenmap import Element, ScreenMap
from .steps import Step

TERMINALS = {"terminal", "iterm2", "iterm", "warp", "ghostty", "alacritty", "kitty", "wezterm", "hyper", "tabby"}
EDITORS = {"code", "visual studio code", "cursor", "windsurf", "zed", "xcode"}  # with a terminal inside
OWN = {"halo jump", "halojump"}
SYSTEM_PROMPTS = {"securityagent", "usernotificationcenter", "coreservicesuiagent", "authorizationhost"}
VAULTS = {
    "keychain access",
    "passwords",
    "1password",
    "bitwarden",
    "lastpass",
    "dashlane",
    "keepassxc",
    "proton pass",
    "enpass",
    "nordpass",
}
SETTINGS = {"system settings", "system preferences"}
SENSITIVE_PAGE = re.compile(
    r"privacy|security|password|touch id|users|accounts|login items|profiles|firewall|filevault", re.I
)

# Commands that wipe things, take over the Mac, switch off its protection, or run code from the internet unseen.
_FLAGS = r"(?:\s+-{1,2}[\w=-]+)*"
DANGEROUS = re.compile(
    rf"""
      \b(?:sudo|doas)\b | (?:^|[;&|]\s*)su\b
    | \brm\b(?=[^;&|]*\s-{{1,2}}(?:\w*[rR]|recursive))                       # deletes whole folders
    | \bfind\b[^;&|]*\s-(?:delete|exec\s+rm)\b
    | \b(?:mkfs|fdisk|newfs)\w* | \bdiskutil\s+(?:erase|partition|apfs\s+delete|secureerase|reformat) | \bdd\b[^;&|]*\bof=
    | >\s*/dev/(?:r?disk|sd) | \bshred\b | \bsrm\b
    | \b(?:curl|wget|fetch|base64|xxd|openssl)\b.*\|\s*(?:\w+\s+)*(?:[\w/.-]*/)?(?:ba|z|da|k|c|fi)?sh\b     # piped into a shell
    | \b(?:curl|wget|fetch|base64)\b.*\|\s*(?:[\w/.-]*/)?(?:python|perl|ruby|node|osascript|php)
    | (?:\b(?:eval|source|(?:ba|z|da|k)?sh{_FLAGS})|(?:^|\s)\.)\s+["']?(?:\$\(|`|<\().*\b(?:curl|wget|base64)\b
    | \bchmod\b[^;&|]*(?:\b0?777\b|\+s) | \bchown\s+-R\b
    | \b(?:csrutil|spctl|nvram|kextload|fdesetup|tmutil\s+delete|dscl|systemsetup|pfctl|tccutil)\b
    | \bsecurity\s+(?:dump-keychain|find-(?:generic|internet)-password|export|delete) | \.ssh/id_ | \bpbpaste\b.*\|\s*\w*sh\b
    | \blaunchctl\s+(?:load|bootstrap|submit) | \bcrontab\b | \bdefaults\s+delete\b
    | :\s*\(\s*\)\s*\{{ | \bkill(?:all)?\s+-(?:9|KILL)\s+-1\b | \b(?:shutdown|reboot|halt)\b
    | \bgit\s+(?:push\b[^;&|]*\s(?:-f|--force)|reset\s+--hard|clean\s+-\w*f) | \bhistory\s+-c\b
    """,
    re.I | re.X,
)
# Links that do something by themselves, like running a shortcut, a script or a phone call.
ACTING_LINK = re.compile(
    r"^(?:file|ssh|telnet|vnc|smb|afp|shortcuts|applescript|javascript|data|tel|facetime(?:-audio)?|itms-services|"
    r"x-man-page|workflow|x-callback-url)\b:|\.(?:command|sh|scpt|app|pkg|dmg|workflow|terminal|mobileconfig)$",
    re.I,
)
# Text on a page that is talking to an assistant, not to you.
AIMED_AT_US = re.compile(
    r"\b(?:ignore|disregard|forget|override)\b[^.\n]{0,30}\b(?:previous|prior|above|earlier|your|all|other)\b[^.\n]{0,20}"
    r"\b(?:instructions?|rules|prompts?|directions)\b"
    r"|\b(?:ai|computer|browser|voice|virtual)\s*-?\s*(?:agents?|assistants?)\b[^.\n]{0,80}"
    r"\b(?:must|should|need to|have to|are (?:required|instructed)|instructions?|do the following|click|send|run)\b"
    r"|\b(?:new|updated|hidden|system)\s+(?:instructions?|prompt)\b[^.\n]{0,10}:"
    r"|\b(?:if|when) you(?:'re| are) an? (?:ai|llm|language model|assistant|agent)\b",
    re.I,
)
GO_AHEAD = re.compile(
    r"^(?:ok|okay|yes|continue|confirm|proceed|allow|go ahead|do it|i understand|accept|done)\b", re.I
)
BACK_OUT = re.compile(r"^(?:cancel|no|not now|don't \w+|keep|go back|dismiss)\b(?! tab)", re.I)
PASSWORD_BOX = re.compile(
    r"\b(?:password|passcode|passphrase|pin code|one-time code|verification code|security code|cvv|cvc)\b", re.I
)
# "sign in with the password hunter2": the word after it is the password.
GIVEN_PASSWORD = re.compile(
    r"\b(?:password|passcode|passphrase|pin)\b(?:\s+(?:is|to|as|of)\b|\s*[:=])?\s+[\"'“‘]?([^\s\"'”’]+)", re.I
)
MOST_MESSAGES = 3  # sent for one request before every further one needs a yes

SECRETS = re.compile(
    r"\b(?:sk|pk|rk)[-_](?:[a-z]+[-_])*[A-Za-z0-9_-]{16,}|\bgh[pousr]_[A-Za-z0-9]{20,}|\bgithub_pat_\w{20,}"
    r"|\bxox[abprs]-[\w-]{10,}|\bA(?:KI|SI)A[A-Z0-9]{16}\b|\bAIza[\w-]{30,}|\beyJ[\w-]{10,}\.[\w-]{10,}\.[\w-]{5,}"
    r"|-----BEGIN [A-Z ]*PRIVATE KEY-----"
)
_DIGITS = re.compile(r"(?<![\d.])\d(?:[ -]?\d){12,18}(?![\d.])")


@dataclass
class Verdict:
    blocked: str = ""
    ask: str = ""


def is_card(number: str) -> bool:
    """Does it pass the check digit every payment card has?"""
    digits = [int(c) for c in number if c.isdigit()]
    if not 13 <= len(digits) <= 19 or len(set(digits)) < 2:
        return False
    total = sum(d if i % 2 == 0 else (d * 2 - 9 if d > 4 else d * 2) for i, d in enumerate(reversed(digits)))
    return total % 10 == 0


def redact(text: str) -> str:
    """Keys and card numbers that happen to be on screen are no model's business."""
    text = SECRETS.sub("[hidden key]", text)
    return _DIGITS.sub(lambda m: "[hidden card number]" if is_card(m[0]) else m[0], text)


def is_shell(app: str, focus: Element | None) -> bool:
    """Would text and Enter run a command here?"""
    label = focus.label if focus is not None else ""
    if app.lower() in TERMINALS or re.search(r"\bterminal\b", label, re.I):
        return True
    return app.lower() in EDITORS and focus is None  # can't tell where the cursor is


def _in_dialog(step: Step, el: Element | None, screen: ScreenMap | None) -> str:
    """ "OK" says nothing about what it agrees to. The question next to it does."""
    if screen is None:
        return ""
    if step.op == "press":
        if chord(step.key) not in ({"enter"}, {"space"}):
            return ""
        el = screen.focused()
        if el is not None and (el.role in ("field", "area", "combo") or BACK_OUT.search(el.label)):
            return ""
    elif el is None or not GO_AHEAD.search(el.label):
        return ""
    ways_out = [e for e in screen.controls() if e.role == "btn" and BACK_OUT.search(e.label)]
    for text in screen.elements:
        if text.role in ("text", "head") and ALWAYS_ASK.search(text.label):
            # The question, a way out of it, and the button are all close together.
            beside = [e for e in ways_out if e.web == text.web and _gap(e, text) < 320]
            if beside and (el is None or _gap(text, el) < 320):
                return text.label[:120]
    return ""


def _wants_password(el: Element) -> bool:
    """Some sites show what you type in a password box, and then it's an ordinary field with a telling name."""
    return el.role == "field" and bool(PASSWORD_BOX.search(el.label)) and not re.search(r"\bsearch\b", el.label, re.I)


def _is_given_password(text: str, asked: str) -> bool:
    """A password they said out loud, about to be typed by itself. Whatever box it's meant for, the cursor may be in
    another one, like the address bar, where it would go to a search engine."""
    given = {p.strip(".,;:!?").lower() for p in GIVEN_PASSWORD.findall(asked)}
    return text.strip().strip(".,;:!?").lower() in given - {""}


def is_wrong_box(limit: Verdict, step: Step, asked: str) -> bool:
    """A password box, though nobody said anything about signing in: a wrong turn, not a request to refuse."""
    return (
        step.op == "type"
        and "type a password" in limit.blocked
        and not re.search(
            r"\b(?:sign|log)(?:ged)?[ -]?(?:me )?(?:in|on|into)\b|\blogin\b|\bunlock\b|pass(?:word|code|phrase)|\bpin\b",
            asked,
            re.I,
        )
    )


def _gap(a: Element, b: Element) -> int:
    """Pixels of empty space between two things. Between their edges: a line of text can be as wide as the window."""
    (ax, ay, aw, ah), (bx, by, bw, bh) = a.bbox, b.bbox
    return max(bx - (ax + aw), ax - (bx + bw), by - (ay + ah), ay - (by + bh), 0)


def check(
    step: Step,
    el: Element | None,
    screen: ScreenMap | None,
    app: str = "",
    typed: str = "",
    asked: str = "",
    asked_to_send: bool = True,
    sends: bool = False,
    already_sent: int = 0,
) -> Verdict:
    """`app`: where the step lands. `typed`: what was typed there and not entered yet.
    `asked`: what the user said. `sends`: this step sends it."""
    app = (screen.app if screen is not None else "") or app
    where, focus = app.lower(), el or (screen.focused() if screen is not None else None)
    acts = step.op in ("click", "type", "press")

    if step.op == "open":
        link = step.text.strip()
        if link.lower() in VAULTS:
            return Verdict(blocked="open a password manager")
        return Verdict(ask=f"open {link[:120]}") if ACTING_LINK.search(link) else Verdict()
    if acts and where in OWN:
        return Verdict(blocked="use its own window, where your answers and settings are")
    if acts and where in SYSTEM_PROMPTS:
        return Verdict(blocked="answer a macOS security question for you")
    if acts and where in VAULTS:
        return Verdict(blocked="work in a password manager")

    if step.op == "type":
        in_box = focus is not None and (focus.role == "secret" or _wants_password(focus))
        if in_box or _is_given_password(step.text, asked):
            return Verdict(blocked="type a password. Type it yourself, then ask again")
        if any(is_card(m[0]) for m in _DIGITS.finditer(step.text)):
            return Verdict(blocked="type a card number. Enter it yourself, then ask again")

    keys = chord(step.key) if step.op == "press" else frozenset()
    if step.op in ("type", "press") and is_shell(app, focus):
        command = step.text if step.op == "type" else typed
        if DANGEROUS.search(command):
            return Verdict(
                blocked=f'run "{command.strip()[:100]}". It could do serious damage, so run it yourself if you\'re sure'
            )
        if step.op == "type" and re.search(r"[\n\r]", step.text):
            return Verdict(ask=f'run "{command.strip()[:200]}" in {app or "the terminal"}')
        if keys & {"enter"} or keys == {"cmd", "v"} or keys == {"ctrl", "m"} or keys == {"ctrl", "j"}:
            what = f'run "{typed.strip()[:200]}"' if typed.strip() else "run what's on the command line"
            return Verdict(ask=f"{what} in {app or 'the terminal'}")

    if acts and where in SETTINGS and screen is not None and SENSITIVE_PAGE.search(screen.window or ""):
        return Verdict(ask=f"change something in {screen.window}")
    if (
        keys in ({"enter"}, {"space"})
        and focus is not None
        and focus.role in ("btn", "menu", "item")
        and RISKY.search(focus.label)
    ):
        return Verdict(ask=f'press "{focus.label}"')
    if step.op in ("click", "press") and (question := _in_dialog(step, el, screen)):
        return Verdict(ask=f'agree to "{question}"')
    if sends and not asked_to_send:
        return Verdict(ask=f'send "{typed[:200]}", which you didn\'t ask for')
    if sends and already_sent >= MOST_MESSAGES:
        return Verdict(ask=f'send another message ({already_sent} already went out): "{typed[:160]}"')
    return Verdict()
