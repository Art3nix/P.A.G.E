"""Sentences that run a tool without any model.

A module writes a few sentence patterns per tool, and `hassil` turns them into a matcher. Nothing is
trained and there is no data set: a sentence matches a pattern completely, or it does not match.

In a pattern, `[a]` is optional, `(a|b)` is a choice and `{name}` is a slot that fills the tool
argument of that name.
"""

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
    """A slot for any words."""


@dataclass(frozen=True)
class Phrase[Output: BaseModel]:
    tool: str
    sentences: tuple[str, ...]
    reply: Callable[[Output], str]
    """Turns the tool's result into the answer that the owner reads."""
    example: str
    """One sentence to show as a hint. It must match."""
    slots: Mapping[str, Number | Text] = field(default_factory=dict[str, Number | Text])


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
    fills the most slots is the most specific one, so it wins.
    """
    best: dict[str, object] | None = None
    sentence = text.strip().rstrip(".!?").rstrip()
    for result in recognize_all(sentence, compiled.intents, skip_words=_SKIP_WORDS):
        found = {
            name: _value(compiled.phrase.slots[name], entity.value)
            for name, entity in result.entities.items()
        }
        if best is None or len(found) > len(best):
            best = found
    return best


def _value(slot: Number | Text, value: object) -> object:
    if isinstance(slot, Number) and isinstance(value, float) and value.is_integer():
        return int(value)
    return value.strip() if isinstance(value, str) else value
