"""The tools for ideas, and the sentences that run them without a model."""

from page.core.phrases import Phrase, Text
from page.core.registry import Access, Registry, Tool
from page.modules.ideas.models import (
    AddIdea,
    AddNote,
    ChosenIdea,
    FindIdeas,
    Idea,
    IdeaList,
    RewriteIdea,
    SetAside,
)
from page.modules.ideas.service import IdeaService


def add_tools(registry: Registry, service: IdeaService) -> None:
    add, read, approve = Access.ADD, Access.READ, Access.NEEDS_APPROVAL
    registry.add_tool(Tool("ideas_add", "Save an idea of the owner.", add, AddIdea, service.add))
    registry.add_tool(
        Tool("ideas_find", "List or search saved ideas.", read, FindIdeas, service.find)
    )
    registry.add_tool(
        Tool(
            "ideas_find_private",
            "List or search the ideas that the owner keeps private.",
            read,
            FindIdeas,
            service.find_private,
            private=True,
        )
    )
    registry.add_tool(
        Tool("ideas_note", "Add a thought to a saved idea.", add, AddNote, service.add_note)
    )
    registry.add_tool(
        Tool(
            "ideas_set_aside",
            "Set an idea aside that is done or no longer interesting, or bring it back.",
            add,
            SetAside,
            service.set_aside,
        )
    )
    registry.add_tool(
        Tool(
            "ideas_rewrite",
            "Replace the text of an idea. To add something, use ideas_note.",
            approve,
            RewriteIdea,
            service.rewrite,
            service.describe_rewrite,
        )
    )
    registry.add_tool(
        Tool(
            "ideas_delete",
            "Delete an idea and its notes for good.",
            approve,
            ChosenIdea,
            service.delete,
            service.describe_delete,
        )
    )
    _add_phrases(registry)


def _add_phrases(registry: Registry) -> None:
    text = {"text": Text()}
    registry.add_phrase(
        Phrase("ideas_add", ("idea {text}",), _saved, "idea: a tea club", text, opening="idea:")
    )
    registry.add_phrase(
        Phrase(
            "ideas_add",
            (
                "new idea {text}",
                "I [just] (have|had|got) an idea {text}",
                "(save|note|capture|write down) (the|this|an|my) idea [that] {text}",
            ),
            _saved,
            "new idea: a tea club",
            text,
        )
    )
    registry.add_phrase(
        Phrase(
            "ideas_find",
            (
                "(show|list) [me] [all] (my|the) [saved] ideas [(about|on) {search}]",
                "what ideas do I have [(about|on) {search}]",
            ),
            _listed,
            "show my ideas",
            {"search": Text()},
        )
    )
    registry.add_phrase(
        Phrase(
            "ideas_find_private",
            ("(show|list) [me] [all] my private ideas [(about|on) {search}]",),
            _listed,
            "show my private ideas",
            {"search": Text()},
        )
    )


def _saved(idea: Idea) -> str:
    return f"Saved as idea {idea.id}{', private' if idea.private else ''}."


def _listed(found: IdeaList) -> str:
    lines = [_line(idea) for idea in found.ideas]
    if found.more:
        lines.append(f"And {found.more} more. Search to see them.")
    if found.private_ideas_not_shown:
        lines.append(
            f"Private ideas not shown: {found.private_ideas_not_shown}. "
            "Say “show my private ideas”."
        )
    return "\n".join(lines) or "No ideas found."


def _line(idea: Idea) -> str:
    topic = f" ({idea.topic})" if idea.topic else ""
    notes = "".join(f"\n   + {note}" for note in idea.notes)
    return f"{idea.id}. {idea.text}{topic}{notes}"
