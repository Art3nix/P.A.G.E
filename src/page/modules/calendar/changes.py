"""Changes to the owner's calendar: plans one, shows it, and carries out what was shown.

Every change goes the same way. The owner first sees a preview. After the approval, exactly that
is carried out, unless the event or the time around it has changed since.
"""

from collections import OrderedDict
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import Any
from uuid import uuid4
from zoneinfo import ZoneInfo

from pydantic import BaseModel

from page.core.clock import from_local, to_local
from page.core.errors import PageError
from page.core.logging import log_failure
from page.core.ports import CalendarProvider, Clock, RemoteObject
from page.modules.calendar.edits import changed_text, new_text, text_without
from page.modules.calendar.ical import clean, read_event
from page.modules.calendar.models import (
    AddEvent,
    Changed,
    ChangeEvent,
    ChosenEvent,
    DeleteEvent,
    Event,
    FitEvent,
    Source,
)
from page.modules.calendar.service import CalendarService, Events, describe, next_five_minutes

DEFAULT_LENGTH = timedelta(hours=1)
MOST_DAYS = 31
"""How many days one search for free time may cover."""
_MOST_PLANS = 20
_MOST_NAMED = 5
_OTHER_TIMES = 3
_DAY = timedelta(days=1)
_SMALL_WORDS = {"a", "an", "my", "the"}


@dataclass(frozen=True)
class _Plan:
    """One change, down to the minute."""

    preview: str
    done: str
    before: Event | None
    """None for a new event."""
    after: Event | None
    """None for a deletion."""
    everything: bool = False
    """Whether a deletion takes the event away with all its repetitions."""
    overlaps: tuple[Event, ...] = ()


class CalendarEditor:
    """One method per tool that plans and describes a change, and `carry_out` for all of them."""

    def __init__(
        self,
        calendar: CalendarService,
        provider: CalendarProvider,
        events: Events,
        clock: Clock,
        zone: ZoneInfo,
    ) -> None:
        self._calendar = calendar
        self._provider = provider
        self._events = events
        self._clock = clock
        self._zone = zone
        self._plans: OrderedDict[str, _Plan] = OrderedDict()

    def plan_add(self, request: AddEvent) -> str:
        """Describe a new event on a given day."""
        self._calendar.require_copy()
        length = request.length or DEFAULT_LENGTH
        event = self._new_event(request)
        day = self._calendar.date_of(request.day)
        if request.time is None:
            last = request.last_day or day
            if last < day:
                raise PageError("input_invalid", "last_day must not be before day.")
            days = {"first_day": day, "last_day": last, "busy": False}
            event = event.model_copy(update=days)
        else:
            starts = self._moment(day, request.time)
            event = _at(event, starts, length)
        return self._keep(request, self._plan_new(event))

    def plan_fit(self, request: FitEvent) -> str:
        """Describe a new event in the first free time that is long enough."""
        length = request.length or DEFAULT_LENGTH
        starts = self._free_starts(request, length)
        if not starts:
            raise PageError(
                "calendar_no_time",
                f"There is no free time of {_length(length)} then. Try other days, other hours or a"
                " shorter time.",
            )
        event = self._new_event(request)
        first, *others = [_at(event, start, length) for start in starts[: _OTHER_TIMES + 1]]
        more = "; ".join(self._calendar.when(other) for other in others)
        return self._keep(request, self._plan_new(first, f"Also free: {more}." if more else ""))

    def plan_change(self, request: ChangeEvent) -> str:
        """Describe other times, another title or another place for one event."""
        before = self._find(request)
        changes: dict[str, Any] = self._new_times(before, request)
        if request.new_title is not None:
            changes["title"] = clean(request.new_title)
        if request.new_place is not None:
            changes["place"] = clean(request.new_place)
        after = before.model_copy(update=changes)
        if after == before:
            raise PageError(
                "calendar_no_change",
                f"The event is like that already: {describe(self._calendar.view(before))}",
            )
        old, new = self._calendar.when(before), self._calendar.when(after)
        parts = [f"Change “{before.title}” in the calendar {before.calendar}."]
        moves = _times(after) != _times(before)
        parts.append(f"From: {old}. To: {new}{_lasting(after)}." if moves else f"When: {old}.")
        if after.title != before.title:
            parts.append(f"New title: “{after.title}”.")
        if after.place != before.place:
            parts.append(f"New place: {after.place}." if after.place else "It loses its place.")
        if before.occurrence:
            parts.append("It repeats, and only this one time changes.")
        overlaps: tuple[Event, ...] = ()
        if moves:
            self._require_possible(after, starts_anew=_begins(after) != _begins(before))
            overlaps = self._overlaps(after)
            parts.append(self._surroundings(after, overlaps))
        done = f"Changed. It is now {describe(self._calendar.view(after))}"
        plan = _Plan(self._text(parts), done, before, after, overlaps=overlaps)
        return self._keep(request, plan)

    def plan_delete(self, request: DeleteEvent) -> str:
        """Describe the deletion of one event, or of all its repetitions."""
        before = self._find(request)
        when = self._calendar.when(before)
        everything = request.every_repetition and bool(before.occurrence)
        if everything:
            parts = [
                f"Delete “{before.title}” from the calendar {before.calendar}, with all its"
                " repetitions, past ones too.",
                f"One of them: {when}.",
            ]
        else:
            parts = [f"Delete “{before.title}” from the calendar {before.calendar}: {when}."]
            if before.occurrence:
                parts.append("It repeats, and only this one time is deleted.")
        parts.append("P.A.G.E cannot bring it back.")
        plan = _Plan(
            self._text(parts),
            f"Deleted “{before.title}”: {'all repetitions' if everything else when}.",
            before,
            after=None,
            everything=everything or not before.occurrence,
        )
        return self._keep(request, plan)

    def carry_out(self, request: BaseModel) -> Changed:
        """Do what was shown for this request. Doing it twice changes nothing more."""
        with self._calendar.changing:
            plan = self._plans.get(_key(request))
            if plan is None:
                # After a restart, for example. Without the plan, it could do something else.
                raise PageError("calendar_not_shown", "That preview is gone. Ask for it again.")
            if plan.after is not None and self._overlaps(plan.after) != plan.overlaps:
                raise _changed_meanwhile()
            if plan.before is not None:
                self._change(plan, plan.before)
            elif plan.after is not None:
                self._add(plan.after)
        return Changed(done=plan.done)

    def _add(self, event: Event) -> None:
        uid = event.address.rpartition("/")[2].removesuffix(".ics")
        text = new_text(uid, event, self._clock.now(), self._zone)
        self._require_result(event, text, [event])
        # If it is there already, an earlier try worked after all.
        self._provider.write(event.address, text, None)
        self._events.replace_one(event.address, [event])

    def _change(self, plan: _Plan, before: Event) -> None:
        address, after = before.address, plan.after
        remote = self._provider.read(address)
        all_times = [] if remote is None else self._read(before, remote)
        current = next((item for item in all_times if item.occurrence == before.occurrence), None)
        if remote is None or current == after:
            # The copy was old, or an earlier try worked after all.
            self._events.replace_one(address, all_times)
            if current != after:
                raise _changed_meanwhile()
            return
        if current != before:
            self._events.replace_one(address, all_times)
            raise _changed_meanwhile()
        if plan.everything:
            left: list[Event] = []
            worked = self._provider.delete(address, remote.version)
        else:
            left = [item for item in all_times if item != before] + ([after] if after else [])
            text = self._edited(remote.text, before, after)
            self._require_result(before, text, left)
            worked = self._provider.write(address, text, remote.version)
        if not worked:
            raise _changed_meanwhile()
        self._events.replace_one(address, left)

    def _edited(self, text: str, before: Event, after: Event | None) -> str:
        now = self._clock.now()
        try:
            if after is None:
                return text_without(text, before.occurrence, now, self._zone)
            return changed_text(text, before, after, now, self._zone)
        except Exception as error:
            raise _too_unusual(error) from None

    def _read(self, event: Event, remote: RemoteObject) -> list[Event]:
        status = self._calendar.require_copy()
        first, last = status.first_day or date.min, status.last_day or date.max
        start, end = self._calendar.at(first, 0), self._calendar.at(last, 24)
        try:
            return read_event(event.calendar, remote, start, end, self._zone)
        except Exception as error:
            raise _too_unusual(error) from None

    def _require_result(self, event: Event, text: str, wanted: list[Event]) -> None:
        """Read the new text before it is sent. It must say what was planned and nothing else."""
        found = self._read(event, RemoteObject(event.address, "", text))
        if sorted(found, key=_name) != sorted(wanted, key=_name):
            raise _too_unusual(ValueError())

    def _keep(self, request: BaseModel, plan: _Plan) -> str:
        """Remember what the owner sees now, for when it is approved."""
        key = _key(request)
        self._plans.pop(key, None)
        self._plans[key] = plan
        while len(self._plans) > _MOST_PLANS:
            self._plans.popitem(last=False)
        return plan.preview

    def _plan_new(self, event: Event, more: str = "") -> _Plan:
        self._require_possible(event)
        overlaps = self._overlaps(event)
        place = f", at {event.place}" if event.place else ""
        when = f"{self._calendar.when(event)}{_lasting(event)}"
        parts = [
            f"Add “{event.title}” to the calendar {event.calendar}: {when}{place}.",
            self._surroundings(event, overlaps),
            more,
        ]
        done = f"Added to the calendar {event.calendar}: {describe(self._calendar.view(event))}"
        return _Plan(self._text(parts), done, None, event, overlaps=overlaps)

    def _new_event(self, request: AddEvent | FitEvent) -> Event:
        """The event without its time."""
        source = self._source(request.calendar)
        return Event(
            calendar=source.name,
            title=clean(request.title),
            place=clean(request.place),
            address=f"{source.address}{uuid4()}.ics",
        )

    def _source(self, name: str) -> Source:
        """The calendar of that name, or the one with the most events."""
        writable = [source for source in self._sources() if source.writable]
        wanted = name.casefold()
        for source in writable:
            if not wanted or source.name.casefold() == wanted:
                return source
        names = ", ".join(source.name for source in writable) or "none"
        raise PageError(
            "calendar_unknown", f"There is no such calendar to add to. There are: {names}."
        )

    def _sources(self) -> list[Source]:
        self._calendar.require_copy()
        sources = self._events.sources()
        if not sources:
            # The copy is from before P.A.G.E could change calendars.
            raise PageError("calendar_not_read", "Refresh the calendar first.")
        return sources

    def _find(self, request: ChosenEvent) -> Event:
        """The one event that the request means, or the next time of it if it repeats."""
        writable = {source.address: source.writable for source in self._sources()}
        found = _matching(request.event, self._candidates(request))
        if not found:
            raise PageError("calendar_event_unknown", "There is no such event in that time.")
        if len({event.address for event in found}) > 1:
            named = "; ".join(describe(self._calendar.view(item)) for item in found[:_MOST_NAMED])
            raise PageError(
                "calendar_event_unclear",
                f"Several events match. Say which one, with its day and time: {named}",
            )
        event = found[0]
        if not writable.get(f"{event.address.rpartition('/')[0]}/", False):
            raise PageError(
                "calendar_read_only", f"The calendar {event.calendar} cannot be changed."
            )
        if event.guests:
            raise PageError(
                "calendar_has_guests",
                f"Other people are invited to “{event.title}”, and iCloud would write to them."
                " Change it in the Calendar app.",
            )
        return event

    def _candidates(self, request: ChosenEvent) -> list[Event]:
        """The events on the given day, or all that are not over yet, in order."""
        status = self._calendar.require_copy()
        today = self._calendar.this_day()
        chosen = None if request.event_day is None else self._calendar.date_of(request.event_day)
        first = chosen or today
        last = chosen or status.last_day or today
        start = self._calendar.at(first, 0) if chosen else self._clock.now()
        events = [
            *self._events.timed_between(start, self._calendar.at(last, 24)),
            *self._events.all_day_between(first, last),
        ]
        if request.event_time is not None:
            events = [item for item in events if self._local_time(item) == request.event_time]
        return sorted(events, key=self._order)

    def _order(self, event: Event) -> tuple[date, bool, datetime | None]:
        if event.starts_at is None:
            return event.first_day or date.min, False, None
        return to_local(event.starts_at, self._zone).date(), True, event.starts_at

    def _local_time(self, event: Event) -> time | None:
        return event.starts_at and to_local(event.starts_at, self._zone).time()

    def _new_times(self, event: Event, request: ChangeEvent) -> dict[str, Any]:
        new_day = None if request.new_day is None else self._calendar.date_of(request.new_day)
        if event.starts_at is None or event.ends_at is None:
            if request.new_time is not None or request.length:
                raise PageError(
                    "calendar_all_day",
                    "That event lasts all day. Delete it and add one with a time instead.",
                )
            if new_day is None or event.first_day is None or event.last_day is None:
                return {}
            later = new_day - event.first_day
            return {"first_day": new_day, "last_day": event.last_day + later}
        starts = event.starts_at
        if new_day is not None or request.new_time is not None:
            old = to_local(starts, self._zone)
            starts = self._moment(new_day or old.date(), request.new_time or old.time())
        length = request.length or event.ends_at - event.starts_at
        return {"starts_at": starts, "ends_at": starts + length}

    def _moment(self, day: date, local: time) -> datetime:
        try:
            return from_local(datetime.combine(day, local), self._zone)
        except ValueError:
            raise PageError(
                "calendar_time_invalid",
                "That time does not exist, because the clocks go forward that night.",
            ) from None

    def _free_starts(self, request: FitEvent, length: timedelta) -> list[datetime]:
        """The start of every free time that is long enough, in order."""
        self._calendar.require_copy()
        first = max(request.first_day or date.min, self._calendar.this_day())
        last = request.last_day or first + 6 * _DAY
        days = (last - first).days + 1
        if not 1 <= days <= MOST_DAYS:
            raise PageError(
                "calendar_out_of_range",
                f"Look at 1 to {MOST_DAYS} days, and not at days that are over.",
            )
        now = next_five_minutes(self._clock.now())
        starts: list[datetime] = []
        for day in (first + offset * _DAY for offset in range(days)):
            opens = max(self._calendar.at(day, request.from_hour), now)
            closes = self._calendar.at(day, request.to_hour)
            gaps = self._calendar.free_between(opens, closes)
            starts += [start for start, end in gaps if end - start >= length]
        return starts

    def _require_possible(self, event: Event, *, starts_anew: bool = True) -> None:
        """Refuse a start in the past, and days that the copy does not cover."""
        status = self._calendar.require_copy()
        day, _, starts_at = self._order(event)
        over = day < self._calendar.this_day() or (
            starts_at is not None and starts_at < self._clock.now()
        )
        if starts_anew and over:
            raise PageError("calendar_in_the_past", "That time is already over.")
        if status.last_day is not None and (event.last_day or day) > status.last_day:
            raise PageError(
                "calendar_out_of_range", f"P.A.G.E can plan until {status.last_day}, not later."
            )

    def _overlaps(self, event: Event) -> tuple[Event, ...]:
        """Busy events at the same time, other than this one itself."""
        if event.starts_at is None or event.ends_at is None:
            return ()
        others = self._events.timed_between(event.starts_at, event.ends_at)
        return tuple(item for item in others if item.busy and _name(item) != _name(event))

    def _surroundings(self, event: Event, overlaps: Sequence[Event]) -> str:
        """What else is on at that time."""
        parts: list[str] = []
        if overlaps:
            parts.append(f"It overlaps with: {self._named(overlaps)}.")
        if event.starts_at is not None:
            day = to_local(event.starts_at, self._zone).date()
            if all_day := self._events.all_day_between(day, day):
                parts.append(f"All day then: {self._named(all_day)}.")
        return " ".join(parts)

    def _named(self, events: Sequence[Event]) -> str:
        names = [
            f"“{item.title}”" if item.starts_at is None else describe(self._calendar.view(item))
            for item in events[:_MOST_NAMED]
        ]
        more = len(events) - _MOST_NAMED
        return "; ".join([*names, *([f"and {more} more"] if more > 0 else [])])

    def _text(self, parts: Sequence[str]) -> str:
        """The preview, with a warning if the copy behind it may be out of date."""
        status = self._calendar.require_copy()
        warning = self._calendar.note(status) if self._calendar.is_doubtful(status) else ""
        return " ".join(part for part in [*parts, warning] if part)


def _matching(words: str, events: Sequence[Event]) -> list[Event]:
    """Events whose title has all the words. An equal title beats a longer one."""
    wanted = [word for word in words.casefold().split() if word not in _SMALL_WORDS]
    if not wanted:
        return []
    titles = [
        (event, [word for word in event.title.casefold().split() if word not in _SMALL_WORDS])
        for event in events
    ]
    return (
        [event for event, title in titles if title == wanted]
        or [event for event, title in titles if set(wanted) <= set(title)]
        or [event for event, title in titles if " ".join(wanted) in " ".join(title)]
        # "dentist appointment" for an event called Dentist.
        or [event for event, title in titles if title and set(title) <= set(wanted)]
    )


def _at(event: Event, starts: datetime, length: timedelta) -> Event:
    return event.model_copy(update={"starts_at": starts, "ends_at": starts + length})


def _key(request: BaseModel) -> str:
    return f"{type(request).__name__} {request.model_dump_json()}"


def _name(event: Event) -> tuple[str, str]:
    """What stays the same when an event moves."""
    return event.address, event.occurrence


def _times(event: Event) -> tuple[date | None, ...]:
    return event.starts_at, event.ends_at, event.first_day, event.last_day


def _begins(event: Event) -> date | None:
    return event.starts_at or event.first_day


def _lasting(event: Event) -> str:
    if event.starts_at is None or event.ends_at is None:
        return ""
    return f" ({_length(event.ends_at - event.starts_at)})"


def _length(length: timedelta) -> str:
    hours, minutes = divmod(int(length.total_seconds()) // 60, 60)
    parts = [f"{hours} h"] if hours else []
    return " ".join([*parts, f"{minutes} min"] if minutes or not hours else parts)


def _changed_meanwhile() -> PageError:
    return PageError(
        "calendar_changed",
        "The calendar has changed since you saw this. Nothing was done. Ask again.",
    )


def _too_unusual(error: Exception) -> PageError:
    # The type only: the text is private.
    log_failure("calendar.change_event", type(error).__name__)
    return PageError(
        "calendar_cannot_change",
        "P.A.G.E cannot change this event without a risk of damage. Use the Calendar app.",
    )
