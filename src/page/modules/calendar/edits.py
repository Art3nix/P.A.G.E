"""Writes iCalendar text: a new event, or an existing one with a few things changed.

A change starts from the text that the calendar service has now and touches only what was asked, so
alarms, notes and everything that P.A.G.E does not know about stay as they are.
"""

from datetime import UTC, date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from icalendar import Calendar
from icalendar import Event as Component

from page.modules.calendar.ical import RECURRENCE, occurrence_of
from page.modules.calendar.models import Event

_PRODUCT = "-//P.A.G.E//Calendar//EN"
_APPLE_PLACE = "X-APPLE-STRUCTURED-LOCATION"
"""The place on Apple's map. It would keep pointing to the old place."""


def new_text(uid: str, event: Event, now: datetime, zone: ZoneInfo) -> str:
    """The text of a new event."""
    calendar: Any = Calendar()
    calendar.add("VERSION", "2.0")
    calendar.add("PRODID", _PRODUCT)
    component: Any = Component()
    component.add("UID", uid)
    component.add("SUMMARY", event.title)
    if event.place:
        component.add("LOCATION", event.place)
    _set_times(component, event, zone)
    if event.first_day is not None:
        # All-day events do not count as busy here, so say the same to other devices.
        component.add("TRANSP", "TRANSPARENT")
    component.add("CREATED", now)
    _touch(component, now)
    calendar.add_component(component)
    return _finished(calendar)


def changed_text(text: str, before: Event, after: Event, now: datetime, zone: ZoneInfo) -> str:
    """The text with one event, or one repetition of it, changed from `before` to `after`."""
    calendar = _parsed(text)
    component = _occurrence(calendar, before.occurrence, zone)
    if after.title != before.title:
        _set(component, "SUMMARY", after.title)
    if after.place != before.place:
        _set(component, "LOCATION", after.place)
        component.pop(_APPLE_PLACE, None)
    if _times(after) != _times(before):
        _set_times(component, after, zone)
    _touch(component, now)
    return _finished(calendar)


def text_without(text: str, occurrence: str, now: datetime, zone: ZoneInfo) -> str:
    """The text of a repeating event that skips one repetition."""
    calendar = _parsed(text)
    series = _series(calendar)
    calendar.subcomponents = [
        item for item in calendar.subcomponents if not _is_occurrence(item, occurrence, zone)
    ]
    series.add("EXDATE", _original_start(series, occurrence, zone))
    _touch(series, now)
    return _finished(calendar)


def _parsed(text: str) -> Any:
    calendar: Any = Calendar.from_ical(text)
    for component in calendar.walk():
        if component.errors:
            # What cannot be read would be lost when it is written again.
            raise ValueError("damaged")
        if RECURRENCE in component and "RANGE" in component[RECURRENCE].params:
            raise ValueError("changes several repetitions at once")
    return calendar


def _occurrence(calendar: Any, occurrence: str, zone: ZoneInfo) -> Any:
    """The part of the text about this repetition, made now if it was only a rule so far."""
    if not occurrence:
        return _series(calendar)
    for component in calendar.walk("VEVENT"):
        if _is_occurrence(component, occurrence, zone):
            return component
    series = _series(calendar)
    start = _original_start(series, occurrence, zone)
    component: Any = Component.from_ical(series.to_ical())
    for name in ("RRULE", "RDATE", "EXDATE", "EXRULE", "DTSTART", "DTEND", "DURATION"):
        component.pop(name, None)
    component.add("DTSTART", start)
    component.add("DTEND", start + (series.end - series.start))
    component.add(RECURRENCE, start)
    calendar.add_component(component)
    return component


def _series(calendar: Any) -> Any:
    """The part that holds the rule, or the only one if nothing repeats."""
    [component] = [item for item in calendar.walk("VEVENT") if RECURRENCE not in item]
    return component


def _is_occurrence(component: Any, occurrence: str, zone: ZoneInfo) -> bool:
    if component.name != "VEVENT" or RECURRENCE not in component:
        return False
    return occurrence_of(component[RECURRENCE].dt, zone) == occurrence


def _original_start(series: Any, occurrence: str, zone: ZoneInfo) -> date:
    """The start that the rule gives a repetition, written the way that the series writes it."""
    if not isinstance(series.start, datetime):
        return date.fromisoformat(occurrence)
    return _written_like(datetime.fromisoformat(occurrence), series.start, zone)


def _set_times(component: Any, event: Event, zone: ZoneInfo) -> None:
    old: Any = component["DTSTART"].dt if "DTSTART" in component else None
    for name in ("DTSTART", "DTEND", "DURATION"):
        component.pop(name, None)
    if event.first_day is not None and event.last_day is not None:
        component.add("DTSTART", event.first_day)
        component.add("DTEND", event.last_day + timedelta(days=1))
    elif event.starts_at is not None and event.ends_at is not None:
        component.add("DTSTART", _written_like(event.starts_at, old, zone))
        component.add("DTEND", _written_like(event.ends_at, old, zone))


def _written_like(moment: datetime, example: object, zone: ZoneInfo) -> datetime:
    """The same moment in the time zone of `example`, or the owner's if that has none."""
    if not isinstance(example, datetime):
        return moment.astimezone(zone)
    if example.tzinfo is None:
        return moment.astimezone(zone).replace(tzinfo=None)
    return moment.astimezone(example.tzinfo)


def _set(component: Any, name: str, value: str) -> None:
    component.pop(name, None)
    if value:
        component.add(name, value)


def _touch(component: Any, now: datetime) -> None:
    """Note that this is a newer version, which other devices look at."""
    sequence = int(component.pop("SEQUENCE", 0)) + 1
    component.add("SEQUENCE", sequence)
    for name in ("DTSTAMP", "LAST-MODIFIED"):
        component.pop(name, None)
        component.add(name, now.astimezone(UTC).replace(microsecond=0))


def _finished(calendar: Any) -> str:
    calendar.add_missing_timezones()
    return calendar.to_ical().decode()


def _times(event: Event) -> tuple[date | None, ...]:
    return event.starts_at, event.ends_at, event.first_day, event.last_day
