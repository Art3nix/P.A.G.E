"""Sentences that run a tool without any model.

A module writes a few sentence patterns per tool, and `hassil` turns them into a matcher. Nothing is
trained and there is no data set: a sentence matches a pattern completely, or it does not match.

In a pattern, `[a]` is optional, `(a|b)` is a choice and `{name}` is a slot that fills the tool
argument of that name.
"""

import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field

from hassil import Intents, recognize_all
from pydantic import BaseModel

from page.core.errors import PageError

_SKIP_WORDS = ["please"]


@dataclass(frozen=True)
class Number:
    """A slot for a whole number, written in digits or words."""

    smallest: int
    largest: int


@dataclass(frozen=True)
class Text:
    """A slot for any words, or only for words of a certain form."""

    form: str = ""
    """A regular expression. The sentence matches only if the words have exactly this form."""


@dataclass(frozen=True)
class Phrase[Output: BaseModel]:
    tool: str
    sentences: tuple[str, ...]
    reply: Callable[[Output], str]
    """Turns the tool's result into the answer that the owner reads."""
    example: str
    """One sentence to show as a hint. It must match."""
    slots: Mapping[str, Number | Text] = field(default_factory=dict[str, Number | Text])
    opening: str = ""
    """What the sentence must start with, letter for letter, such as "idea:"."""


@dataclass(frozen=True)
class CompiledPhrase:
    phrase: Phrase[BaseModel]
    intents: Intents


def compile_phrase(phrase: Phrase[BaseModel]) -> CompiledPhrase:
    """Check a phrase and prepare it, so that a bad pattern is found at startup."""
    lists: dict[str, object] = {
        name: {"wildcard": True}
        if isinstance(slot, Text)
        else {"range": {"from": slot.smallest, "to": slot.largest}}
        for name, slot in phrase.slots.items()
    }
    description = {
        "language": "en",
        "intents": {phrase.tool: {"data": [{"sentences": list(phrase.sentences)}]}},
        "lists": lists,
    }
    try:
        compiled = CompiledPhrase(phrase, Intents.from_dict(description))
        understood = match_phrase(compiled, phrase.example) is not None
    except Exception as error:
        raise PageError(
            "phrase_invalid", f"A sentence pattern of {phrase.tool} is invalid."
        ) from error
    if not understood:
        raise PageError("phrase_invalid", f"The example of {phrase.tool} does not match.")
    return compiled


def match_phrase(compiled: CompiledPhrase, text: str) -> dict[str, object] | None:
    """Return the tool arguments in a sentence, or None if it does not match completely.

    "focus on tea for 5 minutes" also matches with the task "tea for 5 minutes". The reading that
    fills the most slots is the most specific one, so it wins. Between equals, the one with more
    words in slots of a certain form wins.
    """
    best: dict[str, object] | None = None
    best_score = (-1, 0)
    if not text.strip().casefold().startswith(compiled.phrase.opening):
        return None
    sentence = text.strip().rstrip(".!?").rstrip()
    for result in recognize_all(sentence, compiled.intents, skip_words=_SKIP_WORDS):
        found = {
            name: _value(compiled.phrase.slots[name], entity.value, sentence)
            for name, entity in result.entities.items()
        }
        formed = _formed(compiled.phrase, found)
        if formed is not None and (len(found), formed) > best_score:
            best, best_score = found, (len(found), formed)
    return best


def _formed(phrase: Phrase[BaseModel], found: Mapping[str, object]) -> int | None:
    """How much text is in slots of a certain form. None if some of it does not have that form."""
    length = 0
    for name, value in found.items():
        slot = phrase.slots[name]
        if isinstance(slot, Text) and slot.form:
            if not re.fullmatch(slot.form, str(value), re.IGNORECASE):
                return None
            length += len(str(value))
    return length


def _value(slot: Number | Text, value: object, sentence: str) -> object:
    if isinstance(slot, Number) and isinstance(value, float) and value.is_integer():
        return int(value)
    return _as_typed(value, sentence) if isinstance(value, str) else value


def _as_typed(words: str, sentence: str) -> str:
    """Give words back their commas and line breaks, which the matcher drops."""
    pattern = r"[^\w]+".join(re.escape(word) for word in words.split())
    found = re.search(pattern, sentence)
    return found[0] if found else words.strip()
