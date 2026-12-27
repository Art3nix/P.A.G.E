"""The memory tools, and the sentences that run them without a model."""

from datetime import datetime
from zoneinfo import ZoneInfo

from page.core.clock import to_local
from page.core.phrases import Phrase, Text
from page.core.registry import Access, Registry, Tool
from page.modules.memory.models import (
    ChosenFact,
    FindFacts,
    NoInput,
    Origin,
    OriginList,
    ReadTopic,
    SaveFact,
    TopicList,
    Undone,
)
from page.modules.memory.service import MemoryService


def add_tools(registry: Registry, service: MemoryService) -> None:
    zone = registry.context.settings.zone

    def explained(found: OriginList) -> str:
        return _origins(found, zone)

    add, read, approve = Access.ADD, Access.READ, Access.NEEDS_APPROVAL
    registry.add_tool(
        Tool(
            "memory_save",
            "Remember an everyday fact about the owner for later, such as a preference or how they"
            " like something done. Use it when they say something worth knowing next month. Not for"
            " health, money, other people or anything else personal: that is"
            " memory_save_personal.",
            add,
            SaveFact,
            service.save,
            always=True,
        )
    )
    registry.add_tool(
        Tool(
            "memory_save_personal",
            "Remember something personal. Only for health, money, other people and feelings.",
            approve,
            SaveFact,
            service.save_personal,
            service.describe_personal,
        )
    )
    registry.add_tool(
        Tool("memory_index", "List the topics of the memory.", read, NoInput, service.index)
    )
    registry.add_tool(
        Tool("memory_read", "Read one topic of the memory.", read, ReadTopic, service.read)
    )
    registry.add_tool(
        Tool(
            "memory_private",
            "Read one topic of the memory with its private facts.",
            read,
            ReadTopic,
            service.read_private,
            private=True,
        )
    )
    registry.add_tool(
        Tool("memory_find", "Search the memory by words.", read, FindFacts, service.find)
    )
    registry.add_tool(
        Tool(
            "memory_origin",
            "Say how P.A.G.E knows a fact about the owner: when they said it, in which words, and"
            " what was true before.",
            read,
            FindFacts,
            service.origins,
            private=True,
        )
    )
    registry.add_tool(
        Tool("memory_undo", "Take back what was remembered last.", add, NoInput, service.undo)
    )
    registry.add_tool(
        Tool(
            "memory_undo_one",
            "Take back one fact that was remembered within the last day.",
            add,
            ChosenFact,
            service.undo_one,
        )
    )
    registry.add_tool(
        Tool(
            "memory_forget",
            "Forget one fact for good.",
            approve,
            ChosenFact,
            service.forget,
            service.describe_forget,
        )
    )
    registry.add_phrase(
        Phrase(
            "memory_index",
            ("what do you (know|remember) about me", "(show|open) (your|the) memory [index]"),
            _index,
            "what do you remember about me",
        )
    )
    registry.add_phrase(
        Phrase(
            "memory_origin",
            (
                "how do you know [that] I {words}",
                "when did I tell you [that] I {words}",
                "when did I tell you about {words}",
            ),
            explained,
            "how do you know that I like tea",
            {"words": Text()},
        )
    )
    registry.add_phrase(
        Phrase(
            "memory_undo",
            ("(forget|undo) (that|the last (memory|fact))", "don't remember that"),
            _undone,
            "forget that",
        )
    )


def _index(found: TopicList) -> str:
    lines = [
        f"- {topic.name} ({topic.facts}): {topic.description or 'no description'}"
        for topic in found.topics
    ]
    if found.private_topics:
        lines.append(f"- {found.private_topics} more, only for private conversations")
    return "\n".join(["I keep notes on:", *lines]) if lines else "Nothing yet."


def _origins(found: OriginList, zone: ZoneInfo) -> str:
    if not found.origins:
        return "I remember nothing about that."
    return "\n".join(_origin(item, zone) for item in found.origins)


def _origin(item: Origin, zone: ZoneInfo) -> str:
    def day(moment: datetime) -> str:
        return f"{to_local(moment, zone):%-d %B %Y}"

    text = f"{item.fact.text} I noted that on {day(item.fact.created_at)}"
    text += f", when you said: “{item.said}”" if item.said else "."
    for old in item.earlier:
        text += f" Before, from {day(old.created_at)}: {old.text}"
    return text


def _undone(result: Undone) -> str:
    if result.text is None:
        return "I remembered nothing new in the last day."
    return f"Forgotten: {result.text}"
