"""The logic of the reminders module.

A reminder stores when it is due. A job looks every few seconds for those that are, sends a message
and, if it repeats, works out the next time. If P.A.G.E was off at that moment, the message is sent
once when it is back.
"""

import re
from datetime import date, datetime, time, timedelta
from typing import Protocol
from zoneinfo import ZoneInfo

from page.core.clock import from_local, to_local
from page.core.errors import PageError
from page.core.ports import Clock, Notifier
from page.core.registry import Button, Place, Row, Tile
from page.modules.reminders.models import (
    HIDDEN,
    MOST_LISTED,
    AddReminder,
    ChosenReminder,
    Deleted,
    FinishReminder,
    ListReminders,
    MoveReminder,
    Reminder,
    ReminderList,
    ReminderView,
    Repeat,
)

LATE = timedelta(minutes=5)
"""From here on, a message says that it is late."""
MOST_WITHOUT_DATE = 5
_CLOCK_TIME = re.compile(r"(\d{1,2})(?::(\d{2}))? ?(am|pm)?")


class Reminders(Protocol):
    """Where reminders are kept."""

    def add(
        self, request: AddReminder, due: datetime | None, local: datetime | None, now: datetime
    ) -> Reminder: ...

    def get(self, reminder_id: int) -> Reminder | None: ...

    def open(self) -> list[Reminder]:
        """Everything that is not done: by time, then those without one, oldest first."""
        ...

    def replace(self, old: Reminder, new: Reminder) -> bool:
        """Save a change. False if the reminder is no longer as it was in `old`."""
        ...

    def delete(self, reminder_id: int) -> None: ...


class ReminderService:
    def __init__(
        self, reminders: Reminders, notifier: Notifier, clock: Clock, zone: ZoneInfo
    ) -> None:
        self._reminders = reminders
        self._notifier = notifier
        self._clock = clock
        self._zone = zone

    def add(self, request: AddReminder) -> ReminderView:
        now = self._clock.now()
        due = self._when(request, now) if request.has_time else None
        local = None if due is None else self._local(due)
        if due is not None and local is not None and request.repeat is Repeat.WEEKDAYS:
            due = self._first_weekday(due, local)
        return self._view(self._reminders.add(request, due, local, now), private=request.private)

    def show(self, request: ListReminders) -> ReminderList:
        found = self._reminders.open()
        return ReminderList(
            reminders=[self._view(item, private=request.private) for item in found[:MOST_LISTED]],
            more=max(0, len(found) - MOST_LISTED),
        )

    def finish(self, request: FinishReminder) -> ReminderView:
        """Mark it as done. A repeating one that is still due today moves on to its next time."""
        now = self._clock.now()
        item = self._get(request.reminder_id)
        if item.done_at is None:
            if item.repeat is Repeat.NEVER or request.for_good:
                item = self._save(item, done_at=now)
            elif item.due_at is not None and self._day(item.due_at) <= self._day(now):
                item = self._save(item, due_at=self._next(item, max(now, item.due_at)))
        return self._view(item, private=request.private)

    def move(self, request: MoveReminder) -> ReminderView:
        """Remind at another time. A repeating one goes on as before after that."""
        item = self._get(request.reminder_id)
        due = self._when(request, self._clock.now())
        changes: dict[str, object] = {"due_at": due, "done_at": None}
        if item.repeat is Repeat.NEVER:
            changes["starts_local"] = self._local(due)
        return self._view(self._save(item, **changes), private=request.private)

    def delete(self, request: ChosenReminder) -> Deleted:
        """Delete a reminder. Deleting it again is fine."""
        self._reminders.delete(request.reminder_id)
        return Deleted(reminder_id=request.reminder_id)

    def describe_delete(self, request: ChosenReminder) -> str:
        view = self._view(self._get(request.reminder_id), private=request.private)
        when = f" ({view.due_local_time})" if view.due_local_time else ""
        return f"Delete the reminder “{view.text}”{when}. This cannot be undone."

    def send_due(self) -> None:
        """Send a message for everything that is due and was not sent yet."""
        now = self._clock.now()
        for item in self._reminders.open():
            if item.due_at is None or item.due_at > now or item.sent_for == item.due_at:
                continue
            late = f" (due {self._shown(item.due_at)})" if now - item.due_at > LATE else ""
            # The key makes sure that it is sent once, even if saving fails right after this.
            self._notifier.send(f"Reminder: {item.text}{late}", f"{item.id} {item.due_at}")
            changes: dict[str, object] = {"sent_for": item.due_at}
            if item.repeat is not Repeat.NEVER:
                changes["due_at"] = self._next(item, now)
            # If this fails, the owner has just changed it, and that change counts.
            self._reminders.replace(item, item.model_copy(update=changes))

    def for_today(self) -> list[str]:
        now = self._clock.now()
        return [
            self._line(item)
            for item in self._reminders.open()
            if item.due_at is not None and self._day(item.due_at) <= self._day(now)
        ]

    def without_date(self) -> list[str]:
        return [self._line(item) for item in self._reminders.open() if item.due_at is None][
            :MOST_WITHOUT_DATE
        ]

    def tile(self) -> Tile:
        """What is due today or has no date, with a button to finish it."""
        now = self._clock.now()
        rows: list[Row] = []
        for item in self._reminders.open():
            if item.due_at is not None and self._day(item.due_at) > self._day(now):
                continue
            view = self._view(item, private=False)
            when = "" if item.due_at is None else f"{self._local(item.due_at):%H:%M}"
            done = Button("Done", "reminders_done", {"reminder_id": item.id})
            rows.append(Row(view.text, value=when, urgent=view.overdue, button=done))
        return Tile("To do", rows[:MOST_WITHOUT_DATE], Place.YOU)

    def _line(self, item: Reminder) -> str:
        view = self._view(item, private=False)
        if item.due_at is None:
            return view.text
        overdue = "overdue since " if view.overdue else ""
        moment = self._shown(item.due_at) if view.overdue else f"{self._local(item.due_at):%H:%M}"
        return f"{view.text} ({overdue}{moment})"

    def _when(self, request: AddReminder | MoveReminder, now: datetime) -> datetime:
        if request.in_minutes is not None:
            return now + timedelta(minutes=request.in_minutes)
        if request.in_hours is not None:
            return now + timedelta(hours=request.in_hours)
        text = (request.at or "").lower()
        try:
            due = self._dated(text) if text[:4].isdigit() else self._next_clock_time(text, now)
        except ValueError:
            raise PageError(
                "time_invalid", "That time does not exist. Use the form 2030-01-31T17:30."
            ) from None
        if due <= now:
            raise PageError("time_passed", f"{self._shown(due)} has already passed.")
        return due

    def _dated(self, text: str) -> datetime:
        return from_local(datetime.fromisoformat(text), self._zone)

    def _next_clock_time(self, text: str, now: datetime) -> datetime:
        """Turn "17:30" into the next time it is that late."""
        found = _CLOCK_TIME.search(text)
        if found is None:
            raise ValueError("no time")
        hour, minute, half = int(found[1]), int(found[2] or 0), found[3]
        if half is not None:
            if not 1 <= hour <= 12:
                raise ValueError("no such hour")
            hour = hour % 12 + (12 if half == "pm" else 0)
        clock_time = time(hour, minute)
        today = self._day(now)
        if text.startswith("tomorrow"):
            return from_local(datetime.combine(today + timedelta(days=1), clock_time), self._zone)
        due = from_local(datetime.combine(today, clock_time), self._zone)
        if due <= now and not text.startswith("today"):
            due = from_local(datetime.combine(today + timedelta(days=1), clock_time), self._zone)
        return due

    def _next(self, item: Reminder, after: datetime) -> datetime:
        """The next time of a repeating reminder, at the same local time of day."""
        start = item.starts_local
        if start is None:
            raise ValueError("a repeating reminder has a start")
        day = max(self._day(after), start.date())
        while True:
            if _falls_on(item.repeat, start.date(), day):
                due = self._existing(datetime.combine(day, start.time()))
                if due > after:
                    return due
            day += timedelta(days=1)

    def _first_weekday(self, due: datetime, local: datetime) -> datetime:
        day = local.date()
        while not _falls_on(Repeat.WEEKDAYS, day, day):
            day += timedelta(days=1)
        return due if day == local.date() else self._existing(datetime.combine(day, local.time()))

    def _existing(self, local: datetime) -> datetime:
        """The moment of a local time, or an hour later on the day when the clocks skip it."""
        try:
            return from_local(local, self._zone)
        except ValueError:
            return from_local(local + timedelta(hours=1), self._zone)

    def _get(self, reminder_id: int) -> Reminder:
        item = self._reminders.get(reminder_id)
        if item is None:
            raise PageError("reminder_unknown", f"There is no reminder {reminder_id}.")
        return item

    def _save(self, item: Reminder, **changes: object) -> Reminder:
        changed = item.model_copy(update=changes)
        if not self._reminders.replace(item, changed):
            raise PageError("reminder_changed", "The reminder has just changed. Try again.")
        return changed

    def _view(self, item: Reminder, *, private: bool) -> ReminderView:
        done = item.done_at is not None
        return ReminderView(
            id=item.id,
            text=HIDDEN if item.private and not private else item.text,
            due_local_time=None if item.due_at is None else self._shown(item.due_at),
            overdue=not done and item.due_at is not None and item.due_at < self._clock.now(),
            repeat=item.repeat,
            done=done,
        )

    def _shown(self, moment: datetime) -> str:
        return f"{to_local(moment, self._zone):%a %Y-%m-%d %H:%M}"

    def _local(self, moment: datetime) -> datetime:
        return to_local(moment, self._zone).replace(tzinfo=None, fold=0)

    def _day(self, moment: datetime) -> date:
        return to_local(moment, self._zone).date()


def _falls_on(repeat: Repeat, start: date, day: date) -> bool:
    match repeat:
        case Repeat.WEEKDAYS:
            return day.weekday() < 5
        case Repeat.WEEKLY:
            return day.weekday() == start.weekday()
        case _:
            return True
