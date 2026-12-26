"""The calendar tools, the sentences that run them, the regular sync and the briefing section.

All tools are private, so a cloud model never sees the owner's events. The four that change the
calendar wait for the owner's approval of the exact change.
"""

from collections.abc import Callable

from pydantic import BaseModel

from page.core.phrases import Number, Phrase
from page.core.registry import Access, Job, Registry, Tool
from page.modules.calendar.changes import CalendarEditor
from page.modules.calendar.models import (
    AddEvent,
    ChangeEvent,
    ChosenDay,
    DeleteEvent,
    EventList,
    FindFree,
    FitEvent,
    FreeTime,
    NextEvent,
    NoInput,
)
from page.modules.calendar.service import SYNC_EVERY, CalendarService, describe, describe_sync

_CALENDAR = "(my|the) (calendar|schedule|agenda)"
_WHAT_IS = "(what is|what's)"


def add_tools(registry: Registry, service: CalendarService, editor: CalendarEditor) -> None:
    def add[Input: BaseModel](
        name: str,
        description: str,
        input_model: type[Input],
        handler: Callable[[Input], BaseModel],
        access: Access = Access.READ,
    ) -> None:
        registry.add_tool(Tool(name, description, access, input_model, handler, private=True))

    add("calendar_today", "List today's calendar events.", NoInput, service.today)
    add("calendar_tomorrow", "List tomorrow's calendar events.", NoInput, service.tomorrow)
    add("calendar_day", "List the calendar events of any one date.", ChosenDay, service.day)
    add("calendar_week", "List the events of the next 7 days.", NoInput, service.week)
    add("calendar_next", "Show the current and the next event.", NoInput, service.next)
    add("calendar_free", "Find free time between calendar events.", FindFree, service.free)
    add(
        "calendar_sync",
        "Read the calendar again now. It is read every 15 minutes anyway.",
        NoInput,
        service.sync,
        Access.ADD,
    )

    def add_change[Input: BaseModel](
        name: str, description: str, input_model: type[Input], plan: Callable[[Input], str]
    ) -> None:
        access, do = Access.NEEDS_APPROVAL, editor.carry_out
        registry.add_tool(Tool(name, description, access, input_model, do, plan, private=True))

    add_change("calendar_add", "Add an event at a known day.", AddEvent, editor.plan_add)
    add_change(
        "calendar_fit",
        "Find free time for something and add it there, such as two hours for sport.",
        FitEvent,
        editor.plan_fit,
    )
    add_change(
        "calendar_change",
        "Move, push back or reschedule an event, rename it, or change its place or length. Works"
        " for any day: it looks the event up itself, by words from the title.",
        ChangeEvent,
        editor.plan_change,
    )
    add_change(
        "calendar_delete",
        "Delete or cancel an event. Works for any day: it looks the event up itself, by words from"
        " the title.",
        DeleteEvent,
        editor.plan_delete,
    )
    registry.add_job(Job("calendar_sync", service.sync_regularly, every=SYNC_EVERY))
    registry.add_section("Calendar", service.briefing)
    registry.add_signals(service.signals, {"soon": "a calendar event starts soon"})
    registry.add_tile(service.tile)
    _add_phrases(registry)


def _add_phrases(registry: Registry) -> None:
    for name, day in (
        ("calendar_today", "today"),
        ("calendar_tomorrow", "tomorrow"),
        ("calendar_week", "this week"),
    ):
        sentences = (
            f"{_WHAT_IS} on {_CALENDAR} [for] {day}",
            f"what do I have [on|planned] [for] {day}",
            f"show [me] {_CALENDAR} [for] {day}",
        )
        if day != "today":
            # For today, the briefing answers this. It has the events and more.
            sentences += (f"{_WHAT_IS} (on|happening|planned) [for] {day}",)
        example = f"what's on my calendar {day}"
        registry.add_phrase(Phrase(name, sentences, _events, example))
    registry.add_phrase(
        Phrase(
            "calendar_next",
            (
                "(what is|what's|when is|when's) (my|the) next (event|meeting|appointment)",
                f"{_WHAT_IS} next on {_CALENDAR}",
            ),
            _next,
            "what's my next event",
        )
    )
    registry.add_phrase(
        Phrase(
            "calendar_free",
            (
                "when am I free [this week]",
                "(when|where) do I have [{hours}] free (hour|hours|time) [this week]",
                "(when|where) do I have {minutes} free minutes [this week]",
            ),
            _free,
            "where do I have two free hours this week",
            {"hours": Number(1, 24), "minutes": Number(1, 1440)},
        )
    )
    registry.add_phrase(
        Phrase(
            "calendar_sync",
            (f"(refresh|sync|update) {_CALENDAR}",),
            describe_sync,
            "refresh my calendar",
        )
    )


def _events(result: EventList) -> str:
    lines = [describe(event) for event in result.events] or ["No events."]
    return _answer(result.period, lines, result.not_shown, result.note)


def _next(result: NextEvent) -> str:
    lines = [f"Now: {describe(event)}" for event in result.now]
    lines.append(f"Next: {describe(result.next)}" if result.next else "Nothing else is planned.")
    return "\n".join(filter(None, [*lines, result.note]))


def _free(result: FreeTime) -> str:
    text = _answer("Free time", result.free or ["None that long."], result.not_shown, result.note)
    if result.all_day:
        lines = [describe(event) for event in result.all_day]
        text = "\n".join([text, "All-day events, not counted as busy:", *lines])
    return text


def _answer(title: str, lines: list[str], not_shown: int, note: str) -> str:
    more = [f"And {not_shown} more."] if not_shown else []
    return "\n".join(filter(None, [f"{title}:", *lines, *more, note]))
