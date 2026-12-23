"""The shapes of the calendar module: what goes in and what comes out.

Results describe times in words, in the owner's time zone. A small model would get a conversion from
UTC wrong, and short text leaves room for more events.
"""

from datetime import date, datetime
from typing import Annotated, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator


class _Request(BaseModel):
    model_config = ConfigDict(extra="forbid")


class NoInput(_Request):
    pass


class ChosenDay(_Request):
    day: date = Field(description="The date, as YYYY-MM-DD.")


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
    """How fresh this is, and what may be missing."""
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


class SyncResult(BaseModel):
    events: int
    calendars: list[str]
    gaps: str
