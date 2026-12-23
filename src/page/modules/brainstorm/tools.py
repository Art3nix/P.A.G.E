"""The brainstorm tools, and the sentences that run them without a model."""

from page.core.phrases import Number, Phrase, Text
from page.core.registry import Access, Registry, Tool
from page.modules.brainstorm.models import (
    AddNote,
    ChosenSession,
    FinishSession,
    ListSessions,
    SessionList,
    SessionView,
    StartSession,
)
from page.modules.brainstorm.service import BrainstormService


def add_tools(registry: Registry, service: BrainstormService) -> None:
    add, read, approve = Access.ADD, Access.READ, Access.NEEDS_APPROVAL
    registry.add_tool(
        Tool(
            "brainstorm_start",
            "Start a brainstorming session. Use it when the owner wants to think something through"
            " or find ideas.",
            add,
            StartSession,
            service.start,
        )
    )
    registry.add_tool(
        Tool(
            "brainstorm_continue",
            "Go on with an earlier brainstorming session.",
            add,
            ChosenSession,
            service.resume,
        )
    )
    registry.add_tool(
        Tool(
            "brainstorm_note",
            "Keep one insight of the brainstorming session that is active.",
            add,
            AddNote,
            service.add_note,
        )
    )
    registry.add_tool(
        Tool(
            "brainstorm_finish",
            "End the active brainstorming session with a summary.",
            add,
            FinishSession,
            service.finish,
        )
    )
    registry.add_tool(
        Tool(
            "brainstorm_pause",
            "Leave the active brainstorming session without a summary.",
            add,
            ListSessions,
            service.pause,
        )
    )
    registry.add_tool(
        Tool(
            "brainstorm_list",
            "List earlier brainstorming sessions, the last one first.",
            read,
            ListSessions,
            service.show,
        )
    )
    registry.add_tool(
        Tool(
            "brainstorm_delete",
            "Delete a brainstorming session and its notes for good.",
            approve,
            ChosenSession,
            service.delete,
            service.describe_delete,
        )
    )
    _add_phrases(registry)


def _add_phrases(registry: Registry) -> None:
    registry.add_phrase(
        Phrase(
            "brainstorm_start",
            ("[(let us|let's|I want to|help me)] brainstorm [(about|on)] {topic}",),
            _started,
            "brainstorm about a tea club",
            {"topic": Text()},
        )
    )
    registry.add_phrase(
        Phrase(
            "brainstorm_continue",
            ("(continue|resume) [brainstorming|brainstorm] session {session_id}",),
            _continued,
            "continue session 2",
            {"session_id": Number(0, 100_000)},
        )
    )
    registry.add_phrase(
        Phrase(
            "brainstorm_pause",
            ("(pause|leave|stop) [the|this] (brainstorming|brainstorm)",),
            _left,
            "pause the brainstorming",
        )
    )
    registry.add_phrase(
        Phrase(
            "brainstorm_list",
            ("(show|list) [me] [all] my (brainstorms|brainstorming sessions)",),
            _listed,
            "show my brainstorming sessions",
        )
    )


def _started(session: SessionView) -> str:
    return (
        f"Brainstorming session {session.id}: {session.topic}. "
        "What do you have so far, or what bothers you about it?\n"
        "A cloud model may answer. Make the chat private to keep this on your own hardware."
    )


def _continued(session: SessionView) -> str:
    return f"Back in session {session.id}: {session.topic}. Where do you want to go on?"


def _left(_: SessionList) -> str:
    return "Left the brainstorming. Say “show my brainstorming sessions” to find it again."


def _listed(found: SessionList) -> str:
    return (
        "\n".join(
            f"{item.id}. {item.topic} ({item.last_used_local_day}, {item.notes} notes"
            f"{', active' if item.active else ''})"
            for item in found.sessions
        )
        or "No brainstorming sessions yet."
    )
