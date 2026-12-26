"""What P.A.G.E's answers leave out: closing notes, offers, and asking twice.

The instructions already tell a model so. A small one still does it, so this is the net below them.
It looks only at the end of an answer, and never leaves an answer empty.
"""

import re

_YOU_WOULD = r"if you(?:'d| would)? (?:like|want|wish|prefer|need)\b"
_CLOSING = re.compile(
    r"(?:please |just |and )*(?:let me know\b|feel free to\b)|"
    r"(?:should|if) you (?:need|have|want|require|wish)\b.*\b(?:anything|else|more|further|other|"
    r"assistance|help|questions?)\b.*\b(?:I|me|ask|here)\b|"
    r"is there (?:anything|something)\b|"
    r"(?:what|how|which)\b.*\b(?:do next|help|assist|else)\b.*\?|"
    r"(?:would you like|do you want)\b.*\b(?:anything|something|more details?|further|"
    r"another|different)\b.*\?|"
    r"I(?:'m| am|'ll be| will be| remain) (?:always )?(?:here|ready|available|"
    r"at your (?:service|disposal))\b",
    re.IGNORECASE,
)
"""Sentences that say nothing about the matter itself."""
_ASKS = re.compile(
    rf"(?:would you like|do you want|want) me to\b|(?:shall|should|may) I\b.*\?|"
    rf"{_YOU_WOULD}.*\bI (?:can|could|will|may)\b|{_YOU_WOULD}.*\bI'll\b|"
    rf"I (?:can|could|will)\b.*\b{_YOU_WOULD}[^,]*$|"
    rf"(?:please|kindly) confirm\b|(?:do|can|could) you (?:please )?confirm\b|"
    rf"are you sure\b|is (?:that|this) (?:correct|right|what you)\b|"
    rf"would you like to (?:proceed|continue|go ahead)\b|do you want to (?:proceed|continue)\b",
    re.IGNORECASE,
)
"""Offers to do something, or asks whether it really should."""
_NOTE = re.compile(
    r"[\s*_(\[>]*(?:(?:please )?note|n\.?b\.?|p\.?s\.?|tip|reminder|(?:local|current) time)"
    r"[*_]*(?::| that\b)",
    re.IGNORECASE,
)
_MATTERS = re.compile(
    r"\bnot\b|n't\b|\bcannot\b|\b(?:fail|unable|problem|warn|danger|careful|conflict|overlap)",
    re.IGNORECASE,
)
"""A note with one of these may be the most important part of the answer."""
_RULE = re.compile(r"[-*_\s]*")
_SENTENCE = re.compile(r"(?<=[.!?])[\"')*_]*\s+(?=[\"'(*_]*[A-Z])")
_LIST_ITEM = re.compile(r"\s*(?:[-*+]|\d+[.)])\s")
_REQUEST = re.compile(r"(?:hey |please |page,? )*(?:can|could|would|will) you\b", re.IGNORECASE)
_QUESTION = re.compile(
    r"(?:who|what|when|where|why|which|how|is|are|am|was|were|do|does|did|will|has|have|thanks?|"
    r"thank you|hello|hi|good (?:morning|afternoon|evening|night))\b",
    re.IGNORECASE,
)


def wants_action(message: str) -> bool:
    """Whether the owner may have asked P.A.G.E to do something, and not only to tell something."""
    message = message.strip()
    if _REQUEST.match(message):
        return True
    return not message.endswith("?") and _QUESTION.match(message) is None


def asks_permission(answer: str) -> bool:
    """Whether an answer ends by asking if P.A.G.E should do something."""
    return _is_offer(_plain(_SENTENCE.split(answer.strip())[-1]))


def without_extras(answer: str, *, keep_offers: bool = False) -> str:
    """Take notes, offers and pleasantries off the end of an answer.

    With `keep_offers`, a sentence such as "Shall I move it?" stays, because it may be the point.
    """
    lines = answer.strip().splitlines()
    while lines:
        line = lines[-1]
        if _RULE.fullmatch(line) or _is_idle_note(line):
            lines.pop()
            continue
        if _LIST_ITEM.match(line):
            break
        *before, last = _SENTENCE.split(line.strip())
        if not (_is_idle_note(last) or _is_idle(last, keep_offers=keep_offers)):
            break
        lines[-1:] = [line[: line.rindex(last)].rstrip()] if before else []
    return "\n".join(lines).strip() or answer.strip()


def _is_idle_note(text: str) -> bool:
    return _NOTE.match(text) is not None and _MATTERS.search(text) is None


def _is_idle(sentence: str, *, keep_offers: bool) -> bool:
    plain = _plain(sentence)
    return _CLOSING.match(plain) is not None or (not keep_offers and _is_offer(plain))


def _is_offer(plain: str) -> bool:
    # "Shall I move the first or the second?" is a real question.
    is_choice = plain.endswith("?") and " or " in plain
    return _ASKS.match(plain) is not None and not is_choice


def _plain(sentence: str) -> str:
    return sentence.replace("\u2019", "'").strip(" *_()\"'")
