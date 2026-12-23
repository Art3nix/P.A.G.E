"""The shapes of the schedules module: what goes in and what comes out."""

from datetime import datetime, time
from enum import StrEnum
from typing import Annotated, Self

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

HIDDEN = "(private)"
"""Shown instead of the sentence of a private schedule, unless the request is private too."""
A_CLOCK_TIME = r"([01]?\d|2[0-3]):[0-5]\d"


class Every(StrEnum):
    ONCE = "once"
    DAY = "day"
    WEEKDAY = "weekday"
    WEEKEND = "weekend"
    MONDAY = "monday"
    TUESDAY = "tuesday"
    WEDNESDAY = "wednesday"
    THURSDAY = "thursday"
    FRIDAY = "friday"
    SATURDAY = "saturday"
    SUNDAY = "sunday"


class _Request(BaseModel):
    model_config = ConfigDict(extra="forbid")


class NoInput(_Request):
    pass


class ListSchedules(_Request):
    private: bool = Field(default=False, description="Whether the conversation is private.")


class _NewSchedule(ListSchedules):
    do: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=300)] = (
        Field(
            description="The name of a protocol, or a sentence that protocols_sentences lists,"
            " with your own words in it. For an agent: “let the researcher work in PROJECT on"
            " TASK”."
        )
    )


class AddSchedule(_NewSchedule):
    at: Annotated[str, StringConstraints(pattern=rf"^{A_CLOCK_TIME}$")] = Field(
        description="The owner's local time, such as 07:30."
    )
    every: Every = Field(
        default=Every.DAY,
        description="On which days. “once” means the next time it is that late.",
    )

    @property
    def time(self) -> time:
        hour, minute = self.at.split(":")
        return time(int(hour), int(minute))


class AddTrigger(_NewSchedule):
    event: str = Field(max_length=80, description="One of those that schedules_events lists.")
    about: Annotated[str, StringConstraints(strip_whitespace=True, max_length=80)] = Field(
        default="",
        description="Only for events whose message contains these words, such as a name.",
    )


class ChosenSchedule(ListSchedules):
    schedule_id: int


class Switch(StrEnum):
    PAUSE = "pause"
    RESUME = "resume"


class SwitchSchedule(ChosenSchedule):
    change: Switch


class Schedule(BaseModel):
    """One schedule, as stored. It has either a time or an event."""

    id: int = 0
    sentence: str
    every: Every | None = None
    at: time | None = None
    event: str | None = None
    about: str = ""
    next_at: datetime | None = None
    paused: bool = False
    private: bool = False

    @model_validator(mode="after")
    def _time_or_event(self) -> Self:
        if (self.every is None) != (self.at is None) or (self.at is None) == (self.event is None):
            raise ValueError("a schedule has either a time or an event")
        return self


class ScheduleView(BaseModel):
    id: int
    does: str
    when: str
    """Such as "every weekday at 07:30"."""
    next_local_time: str | None
    paused: bool


class ScheduleList(BaseModel):
    schedules: list[ScheduleView]


class EventView(BaseModel):
    event: str
    happens: str


class EventList(BaseModel):
    events: list[EventView]


class Deleted(BaseModel):
    schedule_id: int
