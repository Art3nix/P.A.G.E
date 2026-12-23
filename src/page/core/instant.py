"""The instant route: answers a typed sentence without any model.

It runs a tool only if the whole sentence is a name that the owner chose, such as that of a
protocol, or matches a pattern of one tool. Anything else is left for a model by `core/chat.py`.
"""

import re
from collections.abc import Callable, Mapping

from pydantic import BaseModel

from page.core.errors import PageError
from page.core.logging import log_failure
from page.core.modules import Modules
from page.core.phrases import CompiledPhrase, Phrase, match_phrase
from page.core.registry import Access, Reply, Shortcut, ShortcutSource
from page.core.runner import ToolRunner

MAX_SENTENCE = 500


class InstantRoute:
    def __init__(self, modules: Modules, runner: ToolRunner) -> None:
        self._modules = modules
        self._runner = runner
        modules.sentences = self

    def examples(self) -> list[str]:
        """Sentences that work now, one per phrase."""
        return [
            compiled.phrase.example
            for registry in self._modules.active
            for compiled in registry.phrases
        ]

    def answer(
        self, sentence: str, request_key: str | None = None, *, private: bool = False
    ) -> Reply:
        """Run the tool that a sentence asks for. The same `request_key` never runs it twice.

        `private` is passed on to tools that keep private things apart.
        """
        if len(sentence) > MAX_SENTENCE:
            return Reply("That is too long for a typed command.", None)
        found = self._find(sentence)
        if found is None:
            return Reply("I don't understand that yet.", None)
        name, reply, arguments = found
        tool = self._modules.tool(name)
        if request_key is not None and "request_key" in tool.input_model.model_fields:
            arguments["request_key"] = request_key
        if private and "private" in tool.input_model.model_fields:
            arguments["private"] = True
        result = self._runner.run(name, arguments)
        try:
            text = reply(result)
        except Exception as error:
            # The tool did run, so say so instead of reporting a failure.
            log_failure("instant.reply", type(error).__name__)
            text = "Done."
        return Reply(text, name)

    def tool_for(self, sentence: str) -> str | None:
        """The tool that a sentence would run, or None. Runs nothing."""
        found = self._find(sentence) if len(sentence) <= MAX_SENTENCE else None
        return None if found is None else found[0]

    def shortcuts(self) -> list[Shortcut]:
        """The names that run something now, the first one wins if two are the same."""
        return [shortcut for shortcut, _ in self._usable().values()]

    def _usable(self) -> Mapping[str, tuple[Shortcut, ShortcutSource]]:
        found: dict[str, tuple[Shortcut, ShortcutSource]] = {}
        for shortcut, source in self._modules.shortcuts():
            try:
                access = self._modules.tool(shortcut.tool).access
            except PageError:
                continue
            # Like a pattern, a name never stands for an approval.
            if access is not Access.NEEDS_APPROVAL:
                found.setdefault(plain_name(shortcut.name), (shortcut, source))
        return found

    def _find(
        self, sentence: str
    ) -> tuple[str, Callable[[BaseModel], str], dict[str, object]] | None:
        # The owner's own names come first: "good morning" may be a protocol.
        usable, wanted = self._usable(), plain_name(sentence)
        ordered = _ORDER.fullmatch(wanted)
        named = usable.get(wanted) or (usable.get(ordered[1]) if ordered else None)
        if named is not None:
            shortcut, source = named
            return shortcut.tool, source.reply, dict(shortcut.input)
        matches: list[tuple[Phrase[BaseModel], dict[str, object]]] = []
        for registry in self._modules.active:
            for compiled in registry.phrases:
                arguments = _match_safely(compiled, sentence)
                if arguments is not None:
                    matches.append((compiled.phrase, arguments))
        if len({phrase.tool for phrase, _ in matches}) != 1:
            # Two tools fit equally well, or none does: never guess.
            return None
        phrase, arguments = max(matches, key=lambda match: len(match[1]))
        return phrase.tool, phrase.reply, arguments


# "Run house party", "initiate the house party protocol".
_ORDER = re.compile(
    r"(?:(?:run|start|initiate|activate|execute|engage|begin) )?(?:the )?(.+?)(?: protocol)?"
)


def plain_name(text: str) -> str:
    """How names are compared: "Good night!" is "good night"."""
    words = " ".join(text.casefold().split()).strip(" .!?,")
    return words.removeprefix("please ").removesuffix(" please").strip(" ,")


def _match_safely(compiled: CompiledPhrase, sentence: str) -> dict[str, object] | None:
    try:
        return match_phrase(compiled, sentence)
    except Exception as error:
        log_failure("instant.match", type(error).__name__)
        return None
