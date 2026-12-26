"""What is on the calendar.

A sync copies the events around today from the calendar service into P.A.G.E's own table. Every
question is answered from that copy, so answers are quick and still work when the service is down.
Each answer says how old the copy is. `changes.py` changes the calendar.
"""

from collections.abc import Sequence
from datetime import UTC, date, datetime, time, timedelta
from itertools import pairwise
from threading import Lock
from typing import Protocol
from zoneinfo import ZoneInfo

from page.core.clock import to_local
from page.core.errors import PageError
from page.core.ports import CalendarProvider, Clock, Notifier
from page.core.registry import Place, Row, Signal, Tile
from page.modules.calendar.ical import clean, read_events
from page.modules.calendar.models import (
    ChosenDay,
    Day,
    DayName,
    Event,
    EventList,
    EventView,
    FindFree,
    FreeTime,
    NextEvent,
    NoInput,
    Source,
    SyncResult,
    SyncStatus,
)

SYNC_EVERY = timedelta(minutes=15)
DAYS_BACK = 31
DAYS_AHEAD = 366
MOST_EVENTS = 20
"""How many events one answer lists. A model sees only the first part of a longer answer."""
MOST_SLOTS = 10
DEFAULT_FREE_MINUTES = 30
REFUSED = "calendar_login_refused"
RETRY_REFUSED = timedelta(hours=6)
"""How long the regular sync waits after the login was refused, to not look like an attack."""
SOON = timedelta(minutes=15)
"""An event is announced this long before it starts."""
_DAY = timedelta(days=1)


class Events(Protocol):
    """Where the copy of the calendar is kept."""

    def replace_all(
        self, events: Sequence[Event], sources: Sequence[Source], status: SyncStatus
    ) -> None:
        """Replace the whole copy and its status in one step."""
        ...

    def replace_one(self, address: str, events: Sequence[Event]) -> None:
        """Replace every repetition of one event in the copy."""
        ...

    def sources(self) -> list[Source]:
        """The calendars that the last sync found, the one with the most events first."""
        ...

    def save_status(self, status: SyncStatus) -> None: ...

    def clear(self) -> None: ...

    def status(self) -> SyncStatus: ...

    def timed_between(self, start: datetime, end: datetime) -> list[Event]: ...

    def all_day_between(self, first: date, last: date) -> list[Event]:
        """Return the all-day events that touch these days, both included."""
        ...


class CalendarService:
    def __init__(
        self,
        provider: CalendarProvider,
        events: Events,
        clock: Clock,
        zone: ZoneInfo,
        notifier: Notifier,
    ) -> None:
        self._provider = provider
        self._events = events
        self._clock = clock
        self._zone = zone
        self._notifier = notifier
        self.changing = Lock()
        """Held while the copy is replaced, so that a sync and a change never mix."""

    def connect(self, account: str, password: str) -> SyncResult:
        self._provider.connect(account, password)
        return self.sync(NoInput())

    def disconnect(self) -> None:
        """Forget the login and the copy. The calendar itself stays as it is."""
        with self.changing:
            self._provider.disconnect()
            self._events.clear()

    def sync(self, request: NoInput) -> SyncResult:
        """Copy the calendar now. If that fails, the old copy stays and the reason is kept."""
        del request
        with self.changing:
            today = self.this_day()
            first, last = today - timedelta(days=DAYS_BACK), today + timedelta(days=DAYS_AHEAD)
            start, end = self.at(first, 0), self.at(last, 24)
            try:
                calendars = self._provider.fetch(start, end)
            except PageError as error:
                self._keep_problem(error)
                raise
            events: list[Event] = []
            unreadable = 0
            for calendar in calendars:
                found, failed = read_events(calendar.name, calendar.objects, start, end, self._zone)
                events += found
                unreadable += failed
            gaps = _gaps([item.name for item in calendars if not item.readable], unreadable)
            now = self._clock.now()
            status = SyncStatus(
                synced_at=now, first_day=first, last_day=last, gaps=gaps, tried_at=now
            )
            sources = [
                Source(address=item.address, name=clean(item.name), writable=item.writable)
                for item in calendars
                if item.address and item.readable
            ]
            self._events.replace_all(events, sources, status)
            return SyncResult(
                events=len(events),
                calendars=[item.name for item in calendars if item.readable],
                gaps=gaps,
            )

    def sync_regularly(self) -> None:
        """The job. Does nothing until the owner has connected a calendar."""
        if not self._provider.connected:
            return
        status = self._events.status()
        if (
            status.problem_code == REFUSED
            and status.tried_at is not None
            and self._clock.now() - status.tried_at < RETRY_REFUSED
        ):
            return
        try:
            self.sync(NoInput())
        except PageError as error:
            if error.code == REFUSED:
                # The key changes only after a sync that worked, so this is said once.
                since = status.synced_at.isoformat() if status.synced_at else "never"
                self._notifier.send(error.message, f"refused-{since}")
            raise

    def today(self, request: NoInput) -> EventList:
        del request
        return self._list(self.this_day(), 1)

    def tomorrow(self, request: NoInput) -> EventList:
        del request
        return self._list(self.this_day() + _DAY, 1)

    def day(self, request: ChosenDay) -> EventList:
        return self._list(self.date_of(request.day), 1)

    def week(self, request: NoInput) -> EventList:
        """Today and the six days after it."""
        del request
        return self._list(self.this_day(), 7)

    def next(self, request: NoInput) -> NextEvent:
        """What is going on now, and the next event with a time."""
        del request
        note = self.note(self.require_copy())
        now = self._clock.now()
        events = self._events.timed_between(now, now + timedelta(days=DAYS_AHEAD))
        coming = next((event for event in events if _start(event) > now), None)
        return NextEvent(
            note=note,
            now=[self.view(event) for event in events if _start(event) <= now][:MOST_EVENTS],
            next=None if coming is None else self.view(coming),
        )

    def free(self, request: FindFree) -> FreeTime:
        """Gaps between busy events, within the given hours of each day."""
        note = self.note(self.require_copy())
        wanted = timedelta(minutes=request.hours * 60 + request.minutes or DEFAULT_FREE_MINUTES)
        now = next_five_minutes(self._clock.now())
        today = self.this_day()
        slots: list[str] = []
        for offset in range(request.days):
            day = today + timedelta(days=offset)
            opens = max(self.at(day, request.from_hour), now)
            closes = self.at(day, request.to_hour)
            slots += [
                self._slot(start, end)
                for start, end in self.free_between(opens, closes)
                if end - start >= wanted
            ]
        all_day = self._events.all_day_between(today, today + timedelta(days=request.days - 1))
        return FreeTime(
            note=note,
            free=slots[:MOST_SLOTS],
            not_shown=max(0, len(slots) - MOST_SLOTS),
            all_day=[self.view(event) for event in all_day[:MOST_SLOTS]],
        )

    def briefing(self) -> list[str]:
        """Today's events for the daily briefing. Empty until a calendar is connected."""
        status = self._events.status()
        if status.synced_at is None:
            return [status.problem] if status.problem else []
        today = self._list(self.this_day(), 1)
        lines = [describe(event) for event in today.events] or ["No events today."]
        if today.not_shown:
            lines.append(f"And {today.not_shown} more.")
        if today.note:
            lines.append(today.note)
        return lines

    def signals(self) -> list[Signal]:
        """An event that starts soon, and events of the next day that overlap."""
        if self._events.status().synced_at is None:
            return []
        now = self._clock.now()
        events = [
            event
            for event in self._events.timed_between(now, now + _DAY)
            if event.busy and _start(event) > now
        ]
        found: list[Signal] = []
        for event in events:
            if _start(event) - now <= SOON:
                view = self.view(event, self._local_day(event))
                key = f"soon-{_start(event).isoformat()}-{event.title}"
                found.append(Signal(key, f"Coming up: {describe(view)}", True, "soon"))
        for first, second in pairwise(events):
            if first.ends_at is not None and _start(second) < first.ends_at:
                times = f"{self.when(first, None)} and {self.when(second, None)}"
                found.append(
                    Signal(
                        f"overlap-{_start(first).isoformat()}-{_start(second).isoformat()}",
                        f"“{first.title}” and “{second.title}” overlap: {times}.",
                    )
                )
        return found

    def tile(self) -> Tile:
        """Today's events, or nothing until a calendar is connected."""
        if self._events.status().synced_at is None:
            return Tile("Today", [], Place.YOU)
        today = self._list(self.this_day(), 1)
        rows = [Row(event.title, event.place, event.when) for event in today.events]
        return Tile("Today", rows or [Row("No events today")], Place.YOU)

    def _list(self, first: date, days: int) -> EventList:
        status = self.require_copy()
        last = first + timedelta(days=days - 1)
        if (status.first_day and first < status.first_day) or (
            status.last_day and last > status.last_day
        ):
            raise PageError(
                "calendar_out_of_range",
                f"P.A.G.E knows only the events from {status.first_day} to {status.last_day}.",
            )
        events = [
            *self._events.all_day_between(first, last),
            *self._events.timed_between(self.at(first, 0), self.at(last, 24)),
        ]
        # In order of days, with all-day events at the top of theirs.
        events.sort(key=lambda event: max(first, event.first_day or self._local_day(event)))
        day = first if days == 1 else None
        return EventList(
            note=self.note(status),
            period=_name(first) if day else f"{_name(first)} to {_name(last)}",
            events=[self.view(event, day) for event in events[:MOST_EVENTS]],
            not_shown=max(0, len(events) - MOST_EVENTS),
        )

    def require_copy(self) -> SyncStatus:
        """How the last sync went, or a PageError if there has never been one."""
        status = self._events.status()
        if status.synced_at is not None:
            return status
        if status.problem:
            raise PageError(status.problem_code, status.problem)
        if self._provider.connected:
            raise PageError(
                "calendar_not_read", "The calendar has not been read yet. Run `page calendar sync`."
            )
        raise PageError(
            "calendar_not_connected", "The calendar is not connected. Run `page calendar connect`."
        )

    def _keep_problem(self, error: PageError) -> None:
        changes = {
            "tried_at": self._clock.now(),
            "problem_code": error.code,
            "problem": error.message,
        }
        self._events.save_status(self._events.status().model_copy(update=changes))

    def note(self, status: SyncStatus) -> str:
        """How old the copy is and what may be missing, or "" if there is nothing to worry about."""
        if status.synced_at is None or not self._is_doubtful(status):
            return ""
        parts = [f"As of {_moment(to_local(status.synced_at, self._zone))}."]
        if status.problem:
            parts.append(f"The last update failed: {status.problem}")
        elif self._is_old(status.synced_at):
            parts.append("That may be out of date.")
        if status.gaps:
            parts.append(status.gaps)
        return " ".join(parts)

    def _is_doubtful(self, status: SyncStatus) -> bool:
        """Whether the copy is old or has gaps, so that an answer should say so."""
        old = status.synced_at is None or self._is_old(status.synced_at)
        return bool(status.problem or status.gaps or old)

    def _is_old(self, synced_at: datetime) -> bool:
        return self._clock.now() - synced_at > 4 * SYNC_EVERY

    def free_between(self, opens: datetime, closes: datetime) -> list[tuple[datetime, datetime]]:
        """The gaps between busy events."""
        if opens >= closes:
            return []
        free: list[tuple[datetime, datetime]] = []
        for event in self._events.timed_between(opens, closes):
            if not event.busy or event.ends_at is None or event.ends_at <= opens:
                continue
            if _start(event) > opens:
                free.append((opens, _start(event)))
            opens = event.ends_at
        if opens < closes:
            free.append((opens, closes))
        return free

    def view(self, event: Event, day: date | None = None) -> EventView:
        return EventView(when=self.when(event, day), title=event.title, place=event.place)

    def when(self, event: Event, day: date | None = None) -> str:
        """The time in words. Leaves out the date if it is just `day`."""
        if event.first_day is not None and event.last_day is not None:
            if event.first_day == event.last_day:
                return "all day" if event.first_day == day else f"{_name(event.first_day)} all day"
            return f"{_name(event.first_day)} to {_name(event.last_day)}, all day"
        start = to_local(_start(event), self._zone)
        end = to_local(event.ends_at or _start(event), self._zone)
        text = f"{start:%H:%M}" if start.date() == day == end.date() else _moment(start)
        if start == end:
            return text
        return (
            f"{text} to {end:%H:%M}" if start.date() == end.date() else f"{text} to {_moment(end)}"
        )

    def _slot(self, start: datetime, end: datetime) -> str:
        hours, minutes = divmod(int((end - start).total_seconds()) // 60, 60)
        length = " ".join(
            [*([f"{hours} h"] if hours else []), *([f"{minutes} min"] if minutes else [])]
        )
        opens, closes = to_local(start, self._zone), to_local(end, self._zone)
        return f"{_moment(opens)} to {closes:%H:%M} ({length})"

    def this_day(self) -> date:
        return to_local(self._clock.now(), self._zone).date()

    def date_of(self, day: Day) -> date:
        """The date that a day such as "friday" means now."""
        return day.after(self.this_day()) if isinstance(day, DayName) else day

    def _local_day(self, event: Event) -> date:
        return to_local(_start(event), self._zone).date()

    def at(self, day: date, hour: int) -> datetime:
        """An hour of the owner's clock. Hour 24 is the next midnight."""
        if hour == 24:
            day, hour = day + _DAY, 0
        return datetime.combine(day, time(hour), self._zone).astimezone(UTC)


def describe(event: EventView) -> str:
    """An event as one line of text."""
    place = f" ({event.place})" if event.place else ""
    return f"{event.when}: {event.title}{place}"


def describe_sync(result: SyncResult) -> str:
    calendars = ", ".join(result.calendars) or "none"
    return f"Events: {result.events}. Calendars: {calendars}. {result.gaps}".rstrip()


def _start(event: Event) -> datetime:
    if event.starts_at is None:
        raise ValueError("an all-day event has no start time")
    return event.starts_at


def next_five_minutes(moment: datetime) -> datetime:
    """Round up, because nobody plans from 14:03:27."""
    over = timedelta(
        minutes=moment.minute % 5, seconds=moment.second, microseconds=moment.microsecond
    )
    return moment if not over else moment - over + timedelta(minutes=5)


def _name(day: date) -> str:
    return f"{day:%a} {day.day} {day:%b}"


def _moment(moment: datetime) -> str:
    return f"{_name(moment.date())} {moment:%H:%M}"


def _gaps(calendars: Sequence[str], unreadable: int) -> str:
    parts = [f"The calendar {name} could not be read." for name in calendars]
    if unreadable:
        parts.append(f"{unreadable} {'event' if unreadable == 1 else 'events'} could not be read.")
    return " ".join(parts)
