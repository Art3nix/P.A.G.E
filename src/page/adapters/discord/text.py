"""Fitting text to Discord and to speech."""

import re

LONGEST_MESSAGE = 1900
"""Discord allows 2000 characters. The rest is room for formatting."""
LONGEST_SPOKEN = 600
# Speech recognition also hears "Paige", "hay page" and "pay page".
_GREETING = re.compile(
    r"^(?P<hey>(?:hey|hay|pay|hi|hello|ok|okay)[\s,]*)?(?:page|paige)\b(?P<pause>\s*[,.:!?]+)?\s*",
    re.IGNORECASE,
)
_CODE = re.compile(r"```.*?```", re.DOTALL)
_LINK = re.compile(r"\[([^\]]+)\]\([^)]*\)")
_ADDRESS = re.compile(r"https?://\S+")
_FORMATTING = re.compile(r"([\\*_~`|>#\[\]()<:@-])")
_MARKS = re.compile(r"[*_`#>|~]+")


def split_message(text: str, longest: int = LONGEST_MESSAGE) -> list[str]:
    """Cut text into messages, at the end of a line or a word if possible."""
    parts: list[str] = []
    rest = text.strip()
    while len(rest) > longest:
        cut = max(rest.rfind("\n", 1, longest), 0) or max(rest.rfind(" ", 1, longest), 0) or longest
        parts.append(rest[:cut].rstrip())
        rest = rest[cut:].lstrip()
    if rest:
        parts.append(rest)
    return parts


def literally(text: str) -> str:
    """Switch off Discord's formatting, which could hide words or disguise a link."""
    return _FORMATTING.sub(r"\\\1", text)


def addressed(text: str, *, alone: bool) -> str | None:
    """What was said to P.A.G.E, without its name. None if it was meant for somebody else.

    Alone with the owner, everything counts. With others in the call, only sentences that start with
    the name do.
    """
    match = _GREETING.match(text)
    if match is None:
        return text if alone else None
    if alone and not (match["hey"] or match["pause"]):
        # "Page five is missing" is a sentence, not a greeting.
        return text
    return text[match.end() :].strip()


def for_speech(text: str) -> str:
    """Leave out what sounds bad, and keep it short."""
    text = _CODE.sub(" ", text)
    text = _LINK.sub(r"\1", text)
    text = _ADDRESS.sub("a link", text)
    text = " ".join(_MARKS.sub(" ", text).split())
    if len(text) <= LONGEST_SPOKEN:
        return text
    return f"{split_message(text, LONGEST_SPOKEN)[0]} ... The rest is in our messages."
