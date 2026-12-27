"""Chooses which tools a model gets to see with a question.

All tools together are longer than what a small local model can read at once. So it works like a
folder of notes with a table of contents: the model always gets one line per module, and the full
tools only of the modules that fit the question. If it needs another module, it opens that one with
`open_tools`. Choosing is a comparison of words, not a decision by a model.

This is about length, not about permission. `ToolRunner` still checks every call.
"""

import json
from collections.abc import Collection, Iterator, Mapping, Sequence
from dataclasses import dataclass
from typing import cast

from pydantic import BaseModel

from page.core.modules import Modules
from page.core.provider import ToolSpec
from page.core.registry import Access, Registry, Tool
from page.core.words import stems

OPEN_TOOLS = "open_tools"
"""The one tool that belongs to the core. It changes nothing, so it needs no permission."""
_EARLIER_COUNTS = 0.5
"""How much the words of the question before count, so that "and tomorrow?" finds its module."""
_MOST_LIKELY = 3
# The runner checks all of these. In a description they only cost room.
_LEFT_OUT = {
    "$defs",
    "additionalProperties",
    "maxLength",
    "minLength",
    "pattern",
}
_CLOCK_TIME = "^([01][0-9]|2[0-3]):[0-5][0-9]$"
"""How a model writes a time, such as 17:30. In a JSON schema, the format "time" means one with
seconds and a zone. Ollama enforces that, so a model could never write a time that P.A.G.E takes."""


@dataclass(frozen=True)
class Offer:
    """What a model gets with one question."""

    tools: list[ToolSpec]
    index: str = ""
    """One line per module, or "" if all tools are there anyway."""
    likely: tuple[str, ...] = ()
    """The tools that the question seems to order, best first. The owner has to approve all of
    them, so a wrong guess does no harm."""

    @property
    def size(self) -> int:
        return sum(_size(tool) for tool in self.tools) + len(self.index)


class Toolbox:
    def __init__(self, modules: Modules) -> None:
        self._modules = modules

    def everything(self, *, cloud: bool = False) -> Offer:
        """All tools. A cloud model never gets private ones."""
        return Offer([spec for _, tool, spec in self._specs() if not (cloud and tool.private)])

    def fitting(
        self,
        question: str,
        earlier: str,
        in_use: Collection[str],
        opened: Sequence[str],
        room: int,
    ) -> Offer:
        """The tools that fit a question, in at most `room` characters.

        `in_use` names the modules that the conversation is about, and `opened` those that the model
        asked for, the latest last.
        """
        complete = self.everything()
        if complete.size <= room:
            return complete
        index = self._index()
        opener = _opener([registry.module for registry in self._modules.active])
        left = room - len(index) - _size(opener)
        chosen: list[ToolSpec] = [opener]
        ordered: list[str] = []
        is_order = True
        for tool, spec, is_named in self._by_rank(question, earlier, in_use, opened):
            if _size(spec) > left:
                continue
            chosen.append(spec)
            left -= _size(spec)
            if not tool.always:
                # The best tool decides whether this is an order or a question.
                is_order = is_order and (is_named or bool(ordered))
                if is_order and is_named:
                    ordered.append(tool.name)
        return Offer(chosen, index, tuple(ordered[:_MOST_LIKELY]))

    def names(self, module: str) -> list[str] | None:
        """The tools of a working module, or None if there is no such module."""
        for registry in self._modules.active:
            if registry.module == module:
                return list(registry.tools)
        return None

    def _specs(self) -> Iterator[tuple[Registry, Tool[BaseModel], ToolSpec]]:
        for registry in self._modules.active:
            for tool in registry.tools.values():
                yield registry, tool, _described(tool)

    def _index(self) -> str:
        lines = "\n".join(
            f"- {registry.module}: {registry.topic.text if registry.topic else 'no description'}"
            for registry in self._modules.active
            if registry.tools
        )
        return (
            "You see only the tools that seem to fit. These are all parts of P.A.G.E. If you need"
            f" one whose tools you do not see, call {OPEN_TOOLS} with its name first. Never say"
            f" that something is impossible before you looked there.\n{lines}"
        )

    def _by_rank(
        self, question: str, earlier: str, in_use: Collection[str], opened: Sequence[str]
    ) -> list[tuple[Tool[BaseModel], ToolSpec, bool]]:
        """The tools worth showing, best first, and whether the question seems to order each."""
        now, before = stems(question), stems(earlier)
        found = list(self._specs())
        texts = {tool.name: _words_of(registry, tool) for registry, tool, _ in found}
        topics = {
            registry.module: stems(
                f"{registry.module} {registry.topic.text} {registry.topic.words}"
                if registry.topic
                else registry.module
            )
            for registry in self._modules.active
        }

        def fit(words: set[str], others: Collection[set[str]]) -> float:
            """Rare words count more: "remind" says more than "day"."""
            return sum(
                (1.0 if word in now else _EARLIER_COUNTS) / sum(word in other for other in others)
                for word in words & (now | before)
            )

        ranked: list[tuple[tuple[float, ...], Tool[BaseModel], ToolSpec]] = []
        for registry, tool, spec in found:
            module = registry.module
            topic_fit = fit(topics[module], topics.values())
            tool_fit = fit(texts[tool.name], texts.values())
            place = opened.index(module) + 1 if module in opened else 0
            if not (place or tool.always or module in in_use or topic_fit or tool_fit):
                continue
            rank = (place, tool.always, topic_fit + tool_fit + (module in in_use), tool_fit)
            ranked.append((rank, tool, spec))
        ranked.sort(key=lambda item: item[0], reverse=True)
        # An order starts with what to do: "move", "please cancel", "can you add".
        meanings = (stems(word) for word in question.split())
        verb = next((found for found in meanings if found), set[str]())
        return [
            (tool, spec, tool.access is Access.NEEDS_APPROVAL and bool(verb & texts[tool.name]))
            for _, tool, spec in ranked
        ]


def _words_of(registry: Registry, tool: Tool[BaseModel]) -> set[str]:
    examples = [item.phrase.example for item in registry.phrases if item.phrase.tool == tool.name]
    return stems(" ".join([tool.name.replace("_", " "), tool.description, *examples]))


def _opener(modules: Sequence[str]) -> ToolSpec:
    return ToolSpec(
        OPEN_TOOLS,
        "Show the tools of one part of P.A.G.E, so that you can use them next.",
        {
            "type": "object",
            "properties": {"part": {"type": "string", "enum": list(modules)}},
            "required": ["part"],
        },
    )


def _described(tool: Tool[BaseModel]) -> ToolSpec:
    text = tool.description
    if tool.access is Access.NEEDS_APPROVAL:
        text = f"{text} Call it without asking: P.A.G.E asks the owner to approve."
    schema = shortened(tool.input_model.model_json_schema())
    properties = schema.get("properties")
    if isinstance(properties, dict):
        # Ours to fill in, not the model's.
        for name in ("request_key", "said"):
            properties.pop(name, None)  # pyright: ignore[reportUnknownMemberType]
    return ToolSpec(tool.name, text, schema)


def _size(tool: ToolSpec) -> int:
    return len(tool.name) + len(tool.description) + len(json.dumps(tool.parameters))


def shortened(
    schema: Mapping[str, object], shared: Mapping[str, object] | None = None
) -> dict[str, object]:
    """The same JSON schema without what a model has no use for, and without references."""
    shared = cast(Mapping[str, object], schema.get("$defs") or shared or {})
    rest = dict(schema)
    if reference := rest.pop("$ref", None):
        target = cast(Mapping[str, object], shared[str(reference).rpartition("/")[2]])
        return shortened({**target, **rest}, shared)
    choices = [item for item in _parts(rest.get("anyOf")) if item != {"type": "null"}]
    if len(choices) == 1:
        del rest["anyOf"]
        return shortened({**choices[0], **rest}, shared)
    result: dict[str, object] = {}
    for key, value in rest.items():
        if key in _LEFT_OUT or (key == "default" and value in (None, "", False)):
            continue
        if key == "title" and isinstance(value, str):
            continue
        if key == "format" and value == "time":
            result["pattern"] = _CLOCK_TIME
            continue
        if key == "properties":
            fields = cast(Mapping[str, Mapping[str, object]], value)
            result[key] = {name: shortened(field, shared) for name, field in fields.items()}
        elif key == "items":
            result[key] = shortened(cast(Mapping[str, object], value), shared)
        elif key == "anyOf":
            result[key] = [shortened(item, shared) for item in choices]
        else:
            result[key] = value
    return result


def _parts(value: object) -> list[Mapping[str, object]]:
    return cast(list[Mapping[str, object]], value) if isinstance(value, list) else []
