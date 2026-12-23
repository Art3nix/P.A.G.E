"""The tools for reminders, and the sentences that run them without a model."""

from page.core.phrases import Number, Phrase, Text
from page.core.registry import Access, Registry, Tool
from page.modules.reminders.models import (
    A_TIME,
    AddReminder,
    ChosenReminder,
    FinishReminder,
    ListReminders,
    MoveReminder,
    ReminderList,
    ReminderView,
    Repeat,
)
from page.modules.reminders.service import ReminderService

# Wider than what is allowed, so that the tool itself explains what is wrong.
_NUMBER = Number(0, 10_000)
_SLOTS = {
    "text": Text(),
    "at": Text(form=A_TIME),
    "in_minutes": _NUMBER,
    "in_hours": Number(0, 1000),
    "reminder_id": _NUMBER,
}
_IN = "(in {in_minutes} (minute|minutes)|in {in_hours} (hour|hours))"


def add_tools(registry: Registry, service: ReminderService) -> None:
    add, read, approve = Access.ADD, Access.READ, Access.NEEDS_APPROVAL
    registry.add_tool(
        Tool(
            "reminders_add",
            "Remind the owner of something at a time, or note something to do without a time.",
            add,
            AddReminder,
            service.add,
        )
    )
    registry.add_tool(
        Tool(
            "reminders_list",
            "List open reminders and things to do.",
            read,
            ListReminders,
            service.show,
        )
    )
    registry.add_tool(
        Tool("reminders_done", "Mark a reminder as done.", add, FinishReminder, service.finish)
    )
    registry.add_tool(
        Tool(
            "reminders_move",
            "Remind of something at another time, or later.",
            add,
            MoveReminder,
            service.move,
        )
    )
    registry.add_tool(
        Tool(
            "reminders_delete",
            "Delete a reminder for good. For something that is done, use reminders_done.",
            approve,
            ChosenReminder,
            service.delete,
            service.describe_delete,
        )
    )
    _add_phrases(registry)


def _add_phrases(registry: Registry) -> None:
    # "Remind me to call Ada on Friday" is left to a model on purpose. A pattern would drop the day.
    registry.add_phrase(
        Phrase(
            "reminders_add",
            (
                f"remind me {_IN} to {{text}}",
                f"remind me to {{text}} {_IN}",
                "remind me {at} to {text}",
            ),
            _added,
            "remind me in 20 minutes to call Ada",
            {name: slot for name, slot in _SLOTS.items() if name != "reminder_id"},
        )
    )
    registry.add_phrase(
        Phrase(
            "reminders_add",
            ("(add|put) {text} (to|on) my (list|to do list|to-do list|todo list)",),
            _added,
            "add buy tea to my list",
            {"text": _SLOTS["text"]},
        )
    )
    registry.add_phrase(
        Phrase(
            "reminders_list",
            (
                "(show|list) [me] [all] my (reminders|to do list|to-do list|todo list|list)",
                "what (is|are) (on my list|my reminders)",
            ),
            _listed,
            "show my reminders",
        )
    )
    registry.add_phrase(
        Phrase(
            "reminders_done",
            ("[mark] reminder {reminder_id} [is|as] done", "done with reminder {reminder_id}"),
            _done,
            "reminder 3 is done",
            {"reminder_id": _NUMBER},
        )
    )
    registry.add_phrase(
        Phrase(
            "reminders_move",
            (
                "(snooze|move) reminder {reminder_id} (for|by) {in_minutes} (minute|minutes)",
                "(snooze|move) reminder {reminder_id} (for|by) {in_hours} (hour|hours)",
                "move reminder {reminder_id} to {at}",
            ),
            _added,
            "snooze reminder 3 for 10 minutes",
            {name: slot for name, slot in _SLOTS.items() if name != "text"},
        )
    )


def _added(item: ReminderView) -> str:
    if item.due_local_time is None:
        return f"On your list as number {item.id}: {item.text}."
    repeat = "" if item.repeat is Repeat.NEVER else f", {item.repeat.value}"
    return f"I will remind you on {item.due_local_time}{repeat}: {item.text}. (Number {item.id})"


def _done(item: ReminderView) -> str:
    return (
        f"Done: {item.text}."
        if item.done
        else f"Done for now. The next time is {item.due_local_time}: {item.text}."
    )


def _listed(found: ReminderList) -> str:
    lines = [_line(item) for item in found.reminders]
    if found.more:
        lines.append(f"And {found.more} more.")
    return "\n".join(lines) or "Nothing is open."


def _line(item: ReminderView) -> str:
    repeat = "" if item.repeat is Repeat.NEVER else f", {item.repeat.value}"
    overdue = "overdue, " if item.overdue else ""
    when = f" ({overdue}{item.due_local_time}{repeat})" if item.due_local_time else ""
    return f"{item.id}. {item.text}{when}"
