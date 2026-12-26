"""Fitting text to a listener: what was said to P.A.G.E, and what it says aloud."""

import re

LONGEST_SPOKEN = 600
WORTH_ASKING_SECONDS = 2.0
"""A recording without words but this long was probably speech, not a cough or a door."""
# Speech recognition also hears "Paige", "hay page" and "pay page".
_GREETING = re.compile(
    r"^(?P<hey>(?:hey|hay|pay|hi|hello|ok|okay)[\s,]*)?(?:page|paige)\b(?P<pause>\s*[,.:!?]+)?\s*",
    re.IGNORECASE,
)
_CODE = re.compile(r"```.*?```", re.DOTALL)
_LINK = re.compile(r"\[([^\]]+)\]\([^)]*\)")
_ADDRESS = re.compile(r"https?://\S+")
_MARKS = re.compile(r"[*_`#>|~]+|^\s*-\s")
# Not after a title or a single letter: "Dr. Novak" and "2 p.m. on Monday" go on.
_SENTENCE_END = re.compile(
    r"(?<!\bDr)(?<!\bMr)(?<!\bMs)(?<!\bMrs)(?<!\bSt)(?<!\bNo)(?<!\bProf)(?<!\b[A-Za-z])"
    r"[.!?]+[\"'\u201d\u2019)]*\s+(?=[^\sa-z])"
)
_BREATH = re.compile(r"[,;:]\s+")
_SHORTEST_PIECE = 20
"""Characters. Many tiny pieces would sound chopped, and some are only a number in a list."""
_LONGEST_FIRST_PIECE = 120


def split_message(text: str, longest: int) -> list[str]:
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


def for_speech(text: str, elsewhere: str) -> str:
    """Leave out what sounds bad, and keep it short. `elsewhere` is where the whole text is."""
    text = _CODE.sub(" ", text)
    text = _LINK.sub(r"\1", text)
    text = _ADDRESS.sub("a link", text)
    # A line without a full stop, as in a list, still ends with a pause.
    lines = (" ".join(_MARKS.sub(" ", line).split()) for line in text.splitlines())
    text = " ".join(line if line[-1] in ".,:;!?" else f"{line}." for line in lines if line)
    if len(text) <= LONGEST_SPOKEN:
        return text
    return f"{split_message(text, LONGEST_SPOKEN)[0]} ... The rest is {elsewhere}."


def spoken_pieces(text: str) -> list[str]:
    """Cut what `for_speech` returned into sentences, so that the first can be heard at once.

    Making speech takes less than a tenth of the time that it lasts, so each piece is ready before
    the one in front of it ends. A long first sentence is cut at a comma too, because nothing plays
    yet.
    """
    pieces: list[str] = []
    start = 0
    for end in _SENTENCE_END.finditer(text):
        if end.end() - start >= _SHORTEST_PIECE:
            pieces.append(text[start : end.end()].strip())
            start = end.end()
    if rest := text[start:].strip():
        pieces.append(rest)
    if pieces and len(pieces[0]) > _LONGEST_FIRST_PIECE:
        breaths = _BREATH.finditer(pieces[0], _SHORTEST_PIECE, _LONGEST_FIRST_PIECE)
        cut = max((breath.end() for breath in breaths), default=0)
        if cut:
            pieces[:1] = [pieces[0][:cut].strip(), pieces[0][cut:]]
    return pieces
