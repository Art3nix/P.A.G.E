"""The shapes of the calendar module: what goes in and what comes out.

Results describe times in words, in the owner's time zone. A small model would get a conversion from
UTC wrong, and short text leaves room for more events.
"""

from datetime import date, datetime, time, timedelta
from enum import StrEnum
from typing import Annotated, Self

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    model_validator,
)

LONGEST_TEXT = 200


def _local(moment: time) -> time:
    if moment.tzinfo is not None:
        raise ValueError("give the time on the owner's clock, such as 17:30")
    return moment.replace(second=0, microsecond=0)


def _one_line(text: str) -> str:
    if not text.isprintable():
        raise ValueError("write it on one line")
    return text


# Not `type` statements: those would become references in the schema, which small models misread.
LocalTime = Annotated[time, AfterValidator(_local)]
Text = Annotated[
    str,
    StringConstraints(strip_whitespace=True, max_length=LONGEST_TEXT),
    AfterValidator(_one_line),
]
Name = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=LONGEST_TEXT),
    AfterValidator(_one_line),
]


class DayName(StrEnum):
    """A day as people say it. Small models often count to the wrong date, so code does that."""

    TODAY = "today"
    TOMORROW = "tomorrow"
    MONDAY = "monday"
    TUESDAY = "tuesday"
    WEDNESDAY = "wednesday"
    THURSDAY = "thursday"
    FRIDAY = "friday"
    SATURDAY = "saturday"
    SUNDAY = "sunday"

    def after(self, today: date) -> date:
        """The date that this means. A weekday is always the next one after today."""
        if self is DayName.TODAY:
            return today
        if self is DayName.TOMORROW:
            return today + timedelta(days=1)
        weekday = list(DayName).index(self) - 2
        return today + timedelta(days=(weekday - today.weekday() - 1) % 7 + 1)


Day = DayName | date


class _Request(BaseModel):
    model_config = ConfigDict(extra="forbid")


class NoInput(_Request):
    pass


class ChosenDay(_Request):
    day: Day = Field(description="A day such as friday, or a date as YYYY-MM-DD.")


class FindFree(_Request):
    hours: Annotated[int, Field(ge=0, le=24)] = Field(
        default=0, description="The shortest free time that is useful. Added to `minutes`."
    )
    minutes: Annotated[int, Field(ge=0, le=1440)] = Field(
        default=0, description="30 minutes if neither this nor `hours` is given."
    )
    days: Annotated[int, Field(ge=1, le=14)] = Field(
        default=7, description="How many days to look at, starting today."
    )
    from_hour: Annotated[int, Field(ge=0, le=23)] = Field(
        default=8, description="Ignore everything earlier in the day."
    )
    to_hour: Annotated[int, Field(ge=1, le=24)] = Field(
        default=22, description="Ignore everything later in the day."
    )

    @model_validator(mode="after")
    def _possible(self) -> Self:
        if self.from_hour >= self.to_hour:
            raise ValueError("from_hour must be before to_hour")
        return self


class _Lasting(_Request):
    hours: Annotated[int, Field(ge=0, le=24)] = Field(
        default=0, description="How long it takes. Added to `minutes`."
    )
    minutes: Annotated[int, Field(ge=0, le=1440)] = 0

    @property
    def length(self) -> timedelta:
        """Zero if none was given."""
        return timedelta(hours=self.hours, minutes=self.minutes)


class _NewEvent(_Lasting):
    title: Name
    place: Text = ""
    calendar: Text = Field(default="", description="Leave empty for the usual calendar.")


class AddEvent(_NewEvent):
    day: Day = Field(description="A day such as friday, or a date as YYYY-MM-DD.")
    time: LocalTime | None = Field(
        default=None, description="The start, as 17:30. Leave out for an all-day event."
    )
    last_day: date | None = Field(
        default=None, description="Only for an all-day event of several days."
    )

    @model_validator(mode="after")
    def _possible(self) -> Self:
        if self.time is None and self.length:
            raise ValueError("give the time too, or leave out the length for an all-day event")
        if self.time is not None and self.last_day is not None:
            raise ValueError("last_day is only for all-day events")
        return self


class FitEvent(_NewEvent):
    first_day: date | None = Field(default=None, description="Look from this date on, or today.")
    last_day: date | None = Field(
        default=None, description="Look until this date. A week if left out."
    )
    from_hour: Annotated[int, Field(ge=0, le=23)] = Field(
        default=8, description="Not earlier in the day, such as 17 for the evening."
    )
    to_hour: Annotated[int, Field(ge=1, le=24)] = Field(
        default=22, description="Be over by then each day."
    )

    @model_validator(mode="after")
    def _possible(self) -> Self:
        if self.from_hour >= self.to_hour:
            raise ValueError("from_hour must be before to_hour")
        return self


class ChosenEvent(_Request):
    event: Name = Field(description="Words from the title of the event.")
    event_day: Day | None = Field(
        default=None, description="The day it is on now. Leave out for the next one."
    )
    event_time: LocalTime | None = Field(
        default=None, description="When it starts now, if that is needed to tell events apart."
    )


class ChangeEvent(ChosenEvent, _Lasting):
    new_day: Day | None = Field(
        default=None, description="Such as friday. Leave out if the day stays the same."
    )
    new_time: LocalTime | None = Field(default=None, description="The new start, as 17:30.")
    new_title: Name | None = Field(default=None, description="Only if the owner renames it.")
    new_place: Text | None = Field(default=None, description="Only if the owner names a new place.")

    @model_validator(mode="after")
    def _something(self) -> Self:
        new = (self.new_day, self.new_time, self.new_title, self.new_place)
        if not self.length and all(value is None for value in new):
            raise ValueError("say what to change")
        return self


class DeleteEvent(ChosenEvent):
    every_repetition: bool = Field(
        default=False, description="Delete a repeating event for good, not only one time of it."
    )


class Event(BaseModel):
    """One event, or one repetition of it, as stored. It has either times or days."""

    calendar: str
    title: str
    place: str = ""
    busy: bool = True
    starts_at: datetime | None = None
    ends_at: datetime | None = None
    first_day: date | None = None
    last_day: date | None = None
    address: str = ""
    """Where the calendar service keeps it. All repetitions share one address."""
    occurrence: str = ""
    """Which repetition this is, by its original start. Empty if the event does not repeat."""
    guests: bool = False
    """Whether other people are invited."""


class Source(BaseModel):
    """A calendar that the last sync found."""

    address: str
    name: str
    writable: bool


class SyncStatus(BaseModel):
    """How the last sync went, as stored."""

    synced_at: datetime | None = None
    first_day: date | None = None
    last_day: date | None = None
    gaps: str = ""
    tried_at: datetime | None = None
    problem_code: str = ""
    problem: str = ""


class EventView(BaseModel):
    when: str
    title: str
    place: str


class EventList(BaseModel):
    note: str
    """How old this is and what may be missing, or "" if it is up to date."""
    period: str
    events: list[EventView]
    not_shown: int
    """How many more events there are."""


class NextEvent(BaseModel):
    note: str
    now: list[EventView]
    next: EventView | None


class FreeTime(BaseModel):
    note: str
    free: list[str]
    not_shown: int
    all_day: list[EventView]
    """All-day events in this period. They do not count as busy, so the owner should see them."""


class Changed(BaseModel):
    done: str


class SyncResult(BaseModel):
    events: int
    calendars: list[str]
    gaps: str
