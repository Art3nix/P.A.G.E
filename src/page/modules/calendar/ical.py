"""Turns iCalendar text into plain events, one for every time that an event takes place.

The text comes from other people too, because anyone can send an invitation. So nothing in it is
trusted, and one bad event never hides the others.
"""

import unicodedata
from collections.abc import Iterable
from datetime import UTC, date, datetime, timedelta
from typing import Any, cast
from zoneinfo import ZoneInfo

import recurring_ical_events
from icalendar import Calendar

from page.core.clock import to_storage
from page.core.logging import log_failure
from page.core.ports import RemoteObject
from page.modules.calendar.models import LONGEST_TEXT, Event

RECURRENCE = "RECURRENCE-ID"
MOST_REPETITIONS = 1000
"""How often one event may take place in the period. More is a mistake or an attack."""
_TOO_OFTEN = {"SECONDLY", "MINUTELY"}
_MOST_STEPS = 200_000


def read_events(
    calendar: str, objects: Iterable[RemoteObject], start: datetime, end: datetime, zone: ZoneInfo
) -> tuple[list[Event], int]:
    """Return the events around the period, and how many could not be read."""
    events: list[Event] = []
    unreadable = 0
    for item in objects:
        try:
            events += read_event(calendar, item, start, end, zone)
        except Exception as error:
            # The libraries raise many kinds of errors. The type only: the text is private.
            log_failure("calendar.read_event", type(error).__name__)
            unreadable += 1
    return events, unreadable


def read_event(
    calendar: str, source: RemoteObject, start: datetime, end: datetime, zone: ZoneInfo
) -> list[Event]:
    """Return every time that one event takes place. Raises any error if the text is damaged."""
    parsed: Any = Calendar.from_ical(source.text)
    components: list[Any] = parsed.walk("VEVENT")
    for component in components:
        _refuse_endless_rules(component, end)
    repeats = any(name in item for item in components for name in ("RRULE", "RDATE", RECURRENCE))
    guests = any("ATTENDEE" in item for item in components)
    found: list[Event] = []
    # A day more on both sides, because an event without a time zone could belong to either.
    margin = timedelta(days=1)
    items: list[Any] = recurring_ical_events.of(parsed).between(start - margin, end + margin)
    if len(items) > MOST_REPETITIONS:
        raise ValueError("repeats too often")
    for item in items:
        if str(item.get("STATUS", "")).upper() == "CANCELLED":
            continue
        event = Event(
            calendar=clean(calendar),
            title=clean(str(item.get("SUMMARY", ""))) or "Untitled",
            place=clean(str(item.get("LOCATION", ""))),
            busy=str(item.get("TRANSP", "")).upper() != "TRANSPARENT",
            address=source.address,
            occurrence=occurrence_of(item[RECURRENCE].dt, zone) if repeats else "",
            guests=guests,
        )
        found.append(event.model_copy(update=_times(item.start, item.end, zone)))
    return found


def occurrence_of(start: date, zone: ZoneInfo) -> str:
    """Name a repetition by its original start, the same however its time zone is written."""
    return to_storage(_utc(start, zone)) if isinstance(start, datetime) else start.isoformat()


def _refuse_endless_rules(component: Any, end: datetime) -> None:
    """Refuse a rule that repeats so often that merely listing it would take forever."""
    for rule in _rules(component):
        frequency = {str(value).upper() for value in rule.get("FREQ", [])}
        times_a_day = 24 if "HOURLY" in frequency else 1
        for part in ("BYHOUR", "BYMINUTE", "BYSECOND"):
            times_a_day *= max(1, len(rule.get(part, [])))
        # Rules are followed from the first time on, even if that was long ago.
        years = max(1, end.year - component.start.year + 1)
        if frequency & _TOO_OFTEN or (times_a_day > 1 and times_a_day * years * 366 > _MOST_STEPS):
            raise ValueError("repeats too often")


def _rules(component: Any) -> list[Any]:
    rules = component.get("RRULE")
    if rules is None:
        return []
    return cast("list[Any]", rules) if isinstance(rules, list) else [rules]


def _times(start: date, end: date, zone: ZoneInfo) -> dict[str, date]:
    if isinstance(start, datetime) and isinstance(end, datetime):
        starts_at = _utc(start, zone)
        return {"starts_at": starts_at, "ends_at": max(starts_at, _utc(end, zone))}
    if isinstance(start, datetime) or isinstance(end, datetime):
        raise ValueError("mixes a day and a time")  # noqa: TRY004 - bad data, not a bad type
    # The end of an all-day event is the day after it.
    return {"first_day": start, "last_day": max(start, end - timedelta(days=1))}


def _utc(moment: datetime, zone: ZoneInfo) -> datetime:
    """A time without a zone means the owner's own clock, wherever that is."""
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=zone)
    return moment.astimezone(UTC)


def clean(text: str) -> str:
    """One line without control characters, and not too long."""
    plain = "".join(" " if unicodedata.category(char) == "Cc" else char for char in text)
    plain = " ".join(plain.split())
    return plain if len(plain) <= LONGEST_TEXT else f"{plain[: LONGEST_TEXT - 3]}..."
