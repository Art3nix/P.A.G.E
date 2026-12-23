"""The tools for schedules, and the sentences that run them without a model."""

from page.core.phrases import Number, Phrase, Text
from page.core.registry import Access, Registry, Tool
from page.modules.schedules.models import (
    A_CLOCK_TIME,
    AddSchedule,
    AddTrigger,
    ChosenSchedule,
    Every,
    ListSchedules,
    NoInput,
    ScheduleList,
    ScheduleView,
    SwitchSchedule,
)
from page.modules.schedules.service import ScheduleService

_DAYS = Text(form="|".join(day.value for day in Every if day is not Every.ONCE))


def add_tools(registry: Registry, service: ScheduleService) -> None:
    add, read, approve = Access.ADD, Access.READ, Access.NEEDS_APPROVAL
    registry.add_tool(
        Tool(
            "schedules_add",
            "Let P.A.G.E do something by itself at a time, every day or on some days. To only"
            " remind the owner, use reminders_add.",
            add,
            AddSchedule,
            service.add,
        )
    )
    registry.add_tool(
        Tool(
            "schedules_add_trigger",
            "Let P.A.G.E do something by itself whenever an event happens, such as a finished job.",
            add,
            AddTrigger,
            service.add_trigger,
        )
    )
    registry.add_tool(
        Tool(
            "schedules_events",
            "List the events that schedules_add_trigger can wait for.",
            read,
            NoInput,
            service.events,
        )
    )
    registry.add_tool(
        Tool(
            "schedules_list",
            "List what P.A.G.E does by itself, and when.",
            read,
            ListSchedules,
            service.overview,
        )
    )
    registry.add_tool(
        Tool(
            "schedules_switch",
            "Pause a schedule, or let it go on.",
            add,
            SwitchSchedule,
            service.switch,
        )
    )
    registry.add_tool(
        Tool(
            "schedules_delete",
            "Delete a schedule. To stop it for a while, use schedules_switch.",
            approve,
            ChosenSchedule,
            service.delete,
            service.describe_delete,
        )
    )
    registry.add_phrase(
        Phrase(
            "schedules_add",
            ("every {every} at {at} (run|do) {do}", "(run|do) {do} every {every} at {at}"),
            _added,
            "run good morning every weekday at 7:30",
            {"every": _DAYS, "at": Text(form=A_CLOCK_TIME), "do": Text()},
        )
    )
    registry.add_phrase(
        Phrase(
            "schedules_list",
            ("(show|list) [me] [all] [my|the] schedules", "what do you do by yourself"),
            _listed,
            "show my schedules",
        )
    )
    registry.add_phrase(
        Phrase(
            "schedules_switch",
            ("{change} schedule {schedule_id}",),
            _added,
            "pause schedule 2",
            {"change": Text(form="pause|resume"), "schedule_id": Number(0, 100_000)},
        )
    )


def _added(item: ScheduleView) -> str:
    if item.paused:
        return f"Paused: “{item.does}”, {item.when}. (Number {item.id})"
    following = f" The next time is {item.next_local_time}." if item.next_local_time else ""
    return f"I will do “{item.does}” {item.when}.{following} (Number {item.id})"


def _listed(found: ScheduleList) -> str:
    lines = [
        f"{item.id}. {item.does}: {item.when}{' (paused)' if item.paused else ''}"
        for item in found.schedules
    ]
    return (
        "\n".join(lines)
        or "I do nothing by myself yet. Try: run good morning every weekday at 7:30"
    )
