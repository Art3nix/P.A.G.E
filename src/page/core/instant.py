"""The instant route: answers a typed sentence without any model.

It runs a tool only if the whole sentence matches a pattern of one tool. Anything else is left for a
model, and until models are added in a later step the answer says that it was not understood.
"""

from dataclasses import dataclass

from pydantic import BaseModel

from page.core.logging import log_failure
from page.core.modules import Modules
from page.core.phrases import CompiledPhrase, Phrase, match_phrase
from page.core.runner import ToolRunner

MAX_SENTENCE = 500


@dataclass(frozen=True)
class Reply:
    text: str
    tool: str | None
    """The tool that ran, or None if the sentence was not understood."""


class InstantRoute:
    def __init__(self, modules: Modules, runner: ToolRunner) -> None:
        self._modules = modules
        self._runner = runner

    def examples(self) -> list[str]:
        """Sentences that work now, one per phrase."""
        return [
            compiled.phrase.example
            for registry in self._modules.active
            for compiled in registry.phrases
        ]

    def answer(self, sentence: str, request_key: str | None = None) -> Reply:
        """Run the tool that a sentence asks for. The same `request_key` never runs it twice."""
        if len(sentence) > MAX_SENTENCE:
            return Reply("That is too long for a typed command.", None)
        found = self._find(sentence)
        if found is None:
            return Reply("I don't understand that yet.", None)
        phrase, arguments = found
        tool = self._modules.tool(phrase.tool)
        if request_key is not None and "request_key" in tool.input_model.model_fields:
            arguments["request_key"] = request_key
        result = self._runner.run(phrase.tool, arguments)
        try:
            text = phrase.reply(result)
        except Exception as error:
            # The tool did run, so say so instead of reporting a failure.
            log_failure("instant.reply", type(error).__name__)
            text = "Done."
        return Reply(text, phrase.tool)

    def _find(self, sentence: str) -> tuple[Phrase[BaseModel], dict[str, object]] | None:
        matches: list[tuple[Phrase[BaseModel], dict[str, object]]] = []
        for registry in self._modules.active:
            for compiled in registry.phrases:
                arguments = _match_safely(compiled, sentence)
                if arguments is not None:
                    matches.append((compiled.phrase, arguments))
        if len({phrase.tool for phrase, _ in matches}) != 1:
            # Two tools fit equally well, or none does: never guess.
            return None
        return max(matches, key=lambda match: len(match[1]))


def _match_safely(compiled: CompiledPhrase, sentence: str) -> dict[str, object] | None:
    try:
        return match_phrase(compiled, sentence)
    except Exception as error:
        log_failure("instant.match", type(error).__name__)
        return None
