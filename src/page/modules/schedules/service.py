"""The logic of schedules: a sentence that runs by itself, at a time or when something happens.

The sentence is one that the owner could also type, and that P.A.G.E understands without a model. So
a schedule costs no quota, does the same every time, and can never do what needs approval, because
no such sentence exists. The answer is sent as a message.
"""

import hashlib
from collections.abc import Callable, Iterable, Mapping
from datetime import datetime, timedelta
from typing import Protocol
from zoneinfo import ZoneInfo

from page.core.clock import from_local, to_local
from page.core.errors import PageError
from page.core.ports import Clock, Notifier
from page.core.registry import Place, Row, Sentences, Signal, Tile
from page.modules.schedules.models import (
    HIDDEN,
    AddSchedule,
    AddTrigger,
    ChosenSchedule,
    Deleted,
    EventList,
    EventView,
    Every,
    ListSchedules,
    NoInput,
    Schedule,
    ScheduleList,
    ScheduleView,
    Switch,
    SwitchSchedule,
)

ADDING = frozenset({"schedules_add", "schedules_add_trigger"})
MOST_SCHEDULES = 40
STILL_USEFUL = timedelta(hours=4)
"""If P.A.G.E was off at the planned time, it still runs until this much later."""
REMEMBER = timedelta(days=60)
_SHOWN_ROWS = 4
_SHOWN_WITHIN = timedelta(days=1)
_WEEK = (
    Every.MONDAY,
    Every.TUESDAY,
    Every.WEDNESDAY,
    Every.THURSDAY,
    Every.FRIDAY,
    Every.SATURDAY,
    Every.SUNDAY,
)


class Schedules(Protocol):
    """Where schedules are kept."""

    def all(self) -> list[Schedule]: ...

    def add(self, schedule: Schedule, seen: Iterable[str], now: datetime) -> Schedule:
        """`seen` are the events that are there already, so they do not count as new."""
        ...

    def change(self, old: Schedule, new: Schedule) -> bool:
        """Save the next time and the pause. False if somebody else changed them meanwhile."""
        ...

    def unseen(self, schedule_id: int, keys: Iterable[str]) -> set[str]: ...

    def see(
        self, schedule_id: int, keys: Iterable[str], now: datetime, forget_before: datetime
    ) -> None: ...

    def delete(self, schedule_id: int) -> None: ...


class ScheduleService:
    def __init__(
        self,
        schedules: Schedules,
        sentences: Callable[[], Sentences | None],
        signals: Callable[[], list[Signal]],
        events: Callable[[], Mapping[str, str]],
        notifier: Notifier,
        clock: Clock,
        zone: ZoneInfo,
    ) -> None:
        self._schedules = schedules
        self._sentences = sentences
        self._signals = signals
        self._events = events
        self._notifier = notifier
        self._clock = clock
        self._zone = zone

    def overview(self, request: ListSchedules) -> ScheduleList:
        views = [self._view(item, private=request.private) for item in self._schedules.all()]
        return ScheduleList(schedules=views)

    def events(self, request: NoInput) -> EventList:
        """Everything that a schedule can wait for now."""
        del request
        return EventList(
            events=[EventView(event=name, happens=text) for name, text in self._events().items()]
        )

    def add(self, request: AddSchedule) -> ScheduleView:
        """Run a sentence at a time of day. Adding the same one again is fine."""
        wanted = Schedule(
            sentence=request.do,
            every=request.every,
            at=request.time,
            private=request.private,
        )
        return self._add(wanted.model_copy(update={"next_at": self._next(wanted)}), [])

    def add_trigger(self, request: AddTrigger) -> ScheduleView:
        """Run a sentence whenever something happens. Adding the same one again is fine."""
        names = self._events()
        if request.event not in names:
            raise PageError(
                "schedule_event_unknown",
                f"There is no event {request.event}. I know: {', '.join(names) or 'none'}.",
            )
        wanted = Schedule(
            sentence=request.do, event=request.event, about=request.about, private=request.private
        )
        return self._add(wanted, [signal.key for signal in self._signals()])

    def switch(self, request: SwitchSchedule) -> ScheduleView:
        """Pause a schedule, or let it go on from now."""
        item = self._get(request.schedule_id)
        pause = request.change is Switch.PAUSE
        if item.paused != pause:
            changes: dict[str, object] = {"paused": pause}
            if not pause and item.every is not None:
                changes["next_at"] = self._next(item)
            if not pause and item.event is not None:
                # What happened during the pause is over.
                self._see(item, [signal.key for signal in self._signals()])
            changed = item.model_copy(update=changes)
            if not self._schedules.change(item, changed):
                raise PageError("schedule_changed", "The schedule has just changed. Try again.")
            item = changed
        return self._view(item, private=request.private)

    def delete(self, request: ChosenSchedule) -> Deleted:
        """Delete a schedule. Deleting it again is fine."""
        self._schedules.delete(request.schedule_id)
        return Deleted(schedule_id=request.schedule_id)

    def describe_delete(self, request: ChosenSchedule) -> str:
        view = self._view(self._get(request.schedule_id), private=request.private)
        return f"Delete the schedule “{view.does}”, {view.when}. This cannot be undone."

    def run_due(self) -> None:
        """The job: run what is due, and what waited for something that has happened."""
        active = [item for item in self._schedules.all() if not item.paused]
        now = self._clock.now()
        for item in active:
            if item.next_at is not None and item.next_at <= now:
                self._run_timed(item, item.next_at, now)
        waiting = [item for item in active if item.event is not None]
        if waiting:
            signals = self._signals()
            for item in waiting:
                self._run_triggered(item, signals)

    def tile(self) -> Tile:
        """What will run within a day."""
        soon = self._clock.now() + _SHOWN_WITHIN
        coming = [
            item
            for item in self._schedules.all()
            if item.next_at is not None and not item.paused and item.next_at <= soon
        ]
        coming.sort(key=lambda item: (item.next_at or soon, item.id))
        rows = [
            Row(
                HIDDEN if item.private else item.sentence,
                value=f"{to_local(item.next_at, self._zone):%H:%M}" if item.next_at else "",
            )
            for item in coming[:_SHOWN_ROWS]
        ]
        return Tile("Scheduled", rows, Place.YOU)

    def _run_timed(self, item: Schedule, due: datetime, now: datetime) -> None:
        if now - due <= STILL_USEFUL:
            self._run(item, f"{item.id} {due.isoformat()}", "")
        # Afterwards, so that a crash in between repeats it. The keys keep that harmless.
        next_at = None if item.every is Every.ONCE else self._next(item)
        self._schedules.change(item, item.model_copy(update={"next_at": next_at}))

    def _run_triggered(self, item: Schedule, signals: Iterable[Signal]) -> None:
        about = item.about.casefold()
        fitting = {
            signal.key: signal
            for signal in signals
            if signal.event == item.event and about in signal.text.casefold()
        }
        new = self._schedules.unseen(item.id, fitting)
        if new:
            # Once, however many there are: "two jobs have finished" is one reason to run.
            reason = "\n".join(signal.text for key, signal in fitting.items() if key in new)
            self._run(item, f"{item.id} {' '.join(sorted(new))}", reason)
        if fitting:
            self._see(item, fitting)

    def _run(self, item: Schedule, key: str, reason: str) -> None:
        route = self._sentences()
        try:
            tool = route.tool_for(item.sentence) if route is not None else None
            if route is None or tool is None or tool in ADDING:
                text = (
                    f"“{item.sentence}” was due, but I don't understand it now. Is its module on?"
                )
            else:
                text = route.answer(item.sentence, _short(key), private=item.private).text
        except PageError as error:
            text = f"“{item.sentence}” was due, but it did not work: {error.message}"
        self._notifier.send("\n\n".join(part for part in (reason, text) if part), key)

    def _add(self, wanted: Schedule, seen: Iterable[str]) -> ScheduleView:
        self._require_understood(wanted.sentence)
        known = self._schedules.all()
        for item in known:
            if not item.paused and _what(item) == _what(wanted):
                return self._view(item, private=wanted.private)
        if len(known) >= MOST_SCHEDULES:
            raise PageError("schedules_full", f"There are {MOST_SCHEDULES} schedules already.")
        added = self._schedules.add(wanted, seen, self._clock.now())
        return self._view(added, private=wanted.private)

    def _require_understood(self, sentence: str) -> None:
        route = self._sentences()
        tool = route.tool_for(sentence) if route is not None else None
        if tool in ADDING:
            raise PageError("schedule_nested", "A schedule cannot add a schedule.")
        if tool is None:
            raise PageError(
                "schedule_sentence_unknown",
                f"I don't understand “{sentence}” without a model, so it cannot run by itself."
                " protocols_sentences lists what works. A protocol can hold several of them.",
            )

    def _next(self, item: Schedule) -> datetime:
        """The next time after now, at the same local time of day whatever the clocks do."""
        now = self._clock.now()
        if item.at is None or item.every is None:
            raise ValueError("only a schedule with a time has a next one")
        day = to_local(now, self._zone).date()
        while True:
            if _falls_on(item.every, day.weekday()):
                local = datetime.combine(day, item.at)
                try:
                    due = from_local(local, self._zone)
                except ValueError:  # The clocks skip this time today.
                    due = from_local(local + timedelta(hours=1), self._zone)
                if due > now:
                    return due
            day += timedelta(days=1)

    def _see(self, item: Schedule, keys: Iterable[str]) -> None:
        now = self._clock.now()
        self._schedules.see(item.id, keys, now, now - REMEMBER)

    def _get(self, schedule_id: int) -> Schedule:
        for item in self._schedules.all():
            if item.id == schedule_id:
                return item
        raise PageError("schedule_unknown", f"There is no schedule {schedule_id}.")

    def _view(self, item: Schedule, *, private: bool) -> ScheduleView:
        hidden = item.private and not private
        next_at = None if item.next_at is None or item.paused else item.next_at
        return ScheduleView(
            id=item.id,
            does=HIDDEN if hidden else item.sentence,
            when=self._when(item, hidden=hidden),
            next_local_time=None
            if next_at is None
            else f"{to_local(next_at, self._zone):%a %Y-%m-%d %H:%M}",
            paused=item.paused,
        )

    def _when(self, item: Schedule, *, hidden: bool) -> str:
        if item.event is not None:
            about = f" (only “{item.about}”)" if item.about and not hidden else ""
            return f"when this happens: {self._events().get(item.event, item.event)}{about}"
        days = "once" if item.every is Every.ONCE else f"every {item.every}"
        return f"{days} at {item.at:%H:%M}"


def _what(item: Schedule) -> tuple[object, ...]:
    """What makes two schedules the same."""
    sentence = item.sentence.casefold()
    return sentence, item.every, item.at, item.event, item.about.casefold(), item.private


def _falls_on(every: Every, weekday: int) -> bool:
    match every:
        case Every.ONCE | Every.DAY:
            return True
        case Every.WEEKDAY:
            return weekday < 5
        case Every.WEEKEND:
            return weekday >= 5
        case _:
            return _WEEK[weekday] is every


def _short(key: str) -> str:
    """Tools take keys of up to 100 characters."""
    short = key if len(key) <= 80 else hashlib.sha256(key.encode()).hexdigest()
    return f"schedule {short}"
