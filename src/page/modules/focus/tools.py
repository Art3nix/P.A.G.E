"""The focus tools, and the sentences that run them without a model."""

from page.core.phrases import Number, Phrase, Text
from page.core.registry import Access, Registry, Tool
from page.modules.focus.models import (
    ChosenSession,
    DeleteFocus,
    FocusStatus,
    FocusToday,
    NoInput,
    SessionView,
    StartFocus,
    Status,
)
from page.modules.focus.service import FocusService

# Wider than what is allowed, so that "500 minutes" gets an explanation from the tool itself.
_MINUTES = Number(0, 1440)
_FOR_MINUTES = "for {minutes} (minute|minutes)"
_SESSION = "[the|my|this] (focus|timer|session|focus (session|timer))"


def add_tools(registry: Registry, service: FocusService) -> None:
    registry.add_tool(
        Tool("focus_start", "Start a focus timer.", Access.ADD, StartFocus, service.start)
    )
    registry.add_tool(
        Tool("focus_pause", "Pause the focus timer.", Access.ADD, ChosenSession, service.pause)
    )
    registry.add_tool(
        Tool("focus_resume", "Continue a paused timer.", Access.ADD, ChosenSession, service.resume)
    )
    registry.add_tool(
        Tool("focus_finish", "End the focus timer now.", Access.ADD, ChosenSession, service.finish)
    )
    registry.add_tool(
        Tool("focus_status", "Show the open focus timer.", Access.READ, NoInput, service.status)
    )
    registry.add_tool(
        Tool("focus_today", "List today's focus sessions.", Access.READ, NoInput, service.today)
    )
    registry.add_tool(
        Tool(
            "focus_delete",
            "Delete one focus session for good.",
            Access.NEEDS_APPROVAL,
            DeleteFocus,
            service.delete,
            service.describe_delete,
        )
    )
    _add_phrases(registry)


def _add_phrases(registry: Registry) -> None:
    new = "(start|begin) [a|an|the|my] [new] [{minutes} (minute|minutes)]"
    registry.add_phrase(
        Phrase(
            "focus_start",
            (
                f"{new} (focus|timer|session|focus (session|timer)) [on {{task}}] [{_FOR_MINUTES}]",
                f"{new} (focus|timer|session|focus (session|timer)) {_FOR_MINUTES} on {{task}}",
                f"focus on {{task}} [{_FOR_MINUTES}]",
                f"focus {_FOR_MINUTES} [on {{task}}]",
            ),
            _started,
            "focus on the report for 25 minutes",
            {"minutes": _MINUTES, "task": Text()},
        )
    )
    registry.add_phrase(Phrase("focus_pause", (f"pause [{_SESSION}]",), _paused, "pause the timer"))
    registry.add_phrase(
        Phrase(
            "focus_resume",
            (f"(resume|continue|unpause) [{_SESSION}]",),
            _resumed,
            "resume the timer",
        )
    )
    registry.add_phrase(
        Phrase("focus_finish", (f"(finish|stop|end) {_SESSION}",), _finished, "finish the timer")
    )
    registry.add_phrase(
        Phrase(
            "focus_status",
            (
                "how (much time|long) (is|do I have) left [on the timer|in this session]",
                "(what is|what's|show) [the|my] (timer|focus) status",
            ),
            _status,
            "how much time is left",
        )
    )
    registry.add_phrase(
        Phrase(
            "focus_today",
            (
                "how (much|long) (did I focus|have I focused) today",
                "show [me] (today's|my) focus sessions [today|for today]",
            ),
            _today,
            "how much did I focus today",
        )
    )


def _started(session: SessionView) -> str:
    task = f" on {session.task}" if session.task else ""
    return f"Focusing{task} for {_minutes(session.planned_seconds)}."


def _paused(session: SessionView) -> str:
    return f"Paused with {_minutes(session.remaining_seconds)} left."


def _resumed(session: SessionView) -> str:
    return f"Going again, with {_minutes(session.remaining_seconds)} left."


def _finished(session: SessionView) -> str:
    return f"Finished after {_minutes(session.worked_seconds)}."


def _status(status: FocusStatus) -> str:
    session = status.session
    if session is None:
        return "No focus session is open."
    task = f" on {session.task}" if session.task else ""
    paused = ", paused" if session.status is Status.PAUSED else ""
    return f"{_minutes(session.remaining_seconds)} left{task}{paused}."


def _today(today: FocusToday) -> str:
    count = len(today.sessions)
    if count == 0:
        return "No focus sessions today yet."
    sessions = "1 session" if count == 1 else f"{count} sessions"
    return f"{_minutes(today.worked_seconds)} today, in {sessions}."


def _minutes(seconds: int) -> str:
    if 0 < seconds < 60:
        return "less than a minute"
    minutes = round(seconds / 60)
    return "1 minute" if minutes == 1 else f"{minutes} minutes"
