"""Fitting text to a listener: what was said to P.A.G.E, and what it says aloud."""

import re
from difflib import SequenceMatcher, get_close_matches

from page.adapters.speech.aloud import said_aloud

LONGEST_SPOKEN = 600
FEW_WORDS = 3
"""So many words over P.A.G.E's voice are an interruption. Fewer are a cough or a "yes, yes"."""
FEW_WORDS_SECONDS = 0.8
"""Nobody says that many words in less time, so there is no need to look for them earlier."""
LATEST_SECONDS = 4.0
"""How much of what was said last is searched for them. More would only take longer."""
WORTH_ASKING_SECONDS = 2.0
"""A recording without words but this long was probably speech, not a cough or a door."""
# Speech recognition also hears "Paige", "hay page" and "pay page".
_GREETING = re.compile(
    r"^(?P<hey>(?:hey|hay|pay|hi|hello|ok|okay)[\s,]*)?(?:page|paige)\b(?P<pause>\s*[,.:!?]+)?\s*",
    re.IGNORECASE,
)
_MISHEARD = 0.3
"""How large a part of P.A.G.E's own words may be misheard and still be taken for its own."""
_WORD = re.compile(r"[\w'\u2019]+")
# A lone "stop" is sometimes misheard as "top" or "stock".
_QUIET = re.compile(
    r"(?:(?:no|ok|okay|please|page)[\s,.!]+)?"
    r"(?:(?:s?top|stock|wait|enough|quiet|silence|shush)|hold on|be quiet|shut up|stop talking|"
    r"that's enough)"
    r"(?:[\s,.!]+(?:please|a (?:second|moment|minute)|it|now|stop|wait|page))*[\s.!]*",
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


def wants_quiet(text: str) -> bool:
    """Whether the owner only wants P.A.G.E to stop talking, such as "stop" or "wait a second"."""
    return _QUIET.fullmatch(text.strip()) is not None


def talks_over(heard: str, saying: str) -> bool:
    """Whether what was heard while P.A.G.E said `saying` is meant to interrupt it.

    That takes a few words, or its name, or a "stop". The microphone may also pick up P.A.G.E's own
    voice, which never counts.
    """
    said = addressed(heard, alone=True) or ""
    if wants_quiet(said):
        return True
    if said != heard:
        return _others(heard, saying) > 0
    return len(_WORD.findall(heard)) >= FEW_WORDS and not is_echo(heard, saying)


def is_echo(heard: str, saying: str) -> bool:
    """Whether this is P.A.G.E's own voice, which said `saying`, and not a person.

    One or two words can be the same by chance, so these are never taken for an echo.
    """
    count = len(_words(heard))
    return count >= FEW_WORDS and _others(heard, saying) <= max(1, _MISHEARD * count)


def _others(heard: str, saying: str) -> int:
    """How many words are not from `saying`, where some are nearly the same or misheard.

    Words that are the same count only next to each other: one alone can be there by chance.
    """
    own = _words(saying)
    words = [_like(word, own) for word in _words(heard)]
    same = SequenceMatcher(None, words, own, autojunk=False).get_matching_blocks()
    return len(words) - sum(block.size for block in same if block.size > 1)


def _words(text: str) -> list[str]:
    # Speech recognition writes "to-day", and "5:30" for what was said as "5 30".
    return _WORD.findall(said_aloud(text).lower().replace("-", ""))


def _like(word: str, own: list[str]) -> str:
    """The word of P.A.G.E that this one was misheard from ("cattle", "kettle"), or itself."""
    alike = get_close_matches(word, own, 1, 0.65) if len(word) > 3 else []
    return alike[0] if alike else word


def for_speech(text: str, elsewhere: str) -> str:
    """Leave out what sounds bad, say times and units as words, and keep it short.

    `elsewhere` is where the whole text is.
    """
    text = _CODE.sub(" ", text)
    text = _LINK.sub(r"\1", text)
    text = said_aloud(_ADDRESS.sub("a link", text))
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
