"""The shapes of the reminders module: what goes in and what comes out."""

import re
from datetime import datetime
from enum import StrEnum
from typing import Annotated, Self

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

HIDDEN = "(private)"
"""Shown instead of the text of a private reminder, unless the request is private too."""
MOST_LISTED = 40
A_TIME = r"(?:(?:today|tomorrow) )?(?:at )?\d{1,2}(?::\d{2} ?(?:am|pm)?| ?(?:am|pm))"
"""Times of day that are understood without a model, such as "tomorrow at 9:30"."""
_AT = re.compile(rf"{A_TIME}|\d{{4}}-\d\d-\d\d[T ]\d\d:\d\d(?::\d\d)?", re.IGNORECASE)
_YEAR_OF_MINUTES = 366 * 24 * 60
_PRIVATE = "True if this is private, or if the owner wants it kept private."


class Repeat(StrEnum):
    NEVER = "never"
    DAILY = "daily"
    WEEKDAYS = "weekdays"
    WEEKLY = "weekly"


class _Request(BaseModel):
    model_config = ConfigDict(extra="forbid")

    private: bool = Field(default=False, description=_PRIVATE)


class _When(_Request):
    in_minutes: int | None = Field(default=None, ge=1, le=_YEAR_OF_MINUTES)
    in_hours: int | None = Field(default=None, ge=1, le=_YEAR_OF_MINUTES // 60)
    at: Annotated[str, StringConstraints(strip_whitespace=True, max_length=40)] | None = Field(
        default=None,
        description="The owner's local time: 2030-01-31T17:30, or 17:30 for the next time it is"
        " that late, or tomorrow 17:30.",
    )

    @model_validator(mode="after")
    def _one_time(self) -> Self:
        given = [value for value in (self.in_minutes, self.in_hours, self.at) if value is not None]
        if len(given) > 1:
            raise ValueError("give only one of in_minutes, in_hours and at")
        if self.at is not None and not _AT.fullmatch(self.at):
            raise ValueError("at must look like 17:30, tomorrow 17:30 or 2030-01-31T17:30")
        return self

    @property
    def has_time(self) -> bool:
        return any(value is not None for value in (self.in_minutes, self.in_hours, self.at))


class AddReminder(_When):
    text: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000)
    ] = Field(description="What to do, such as: call the dentist.")
    repeat: Repeat = Repeat.NEVER
    request_key: str | None = Field(default=None, max_length=100)

    @model_validator(mode="after")
    def _repeats_need_a_time(self) -> Self:
        if self.repeat is not Repeat.NEVER and not self.has_time:
            raise ValueError("a repeating reminder needs a time")
        return self


class ListReminders(_Request):
    pass


class ChosenReminder(_Request):
    reminder_id: int


class FinishReminder(ChosenReminder):
    for_good: bool = Field(
        default=False, description="End a repeating reminder. Otherwise only this time is done."
    )


class MoveReminder(_When):
    reminder_id: int

    @model_validator(mode="after")
    def _needs_a_time(self) -> Self:
        if not self.has_time:
            raise ValueError("say when")
        return self


class Reminder(BaseModel):
    """One reminder, as stored."""

    id: int
    text: str
    due_at: datetime | None
    repeat: Repeat
    starts_local: datetime | None
    """The owner's local time, without a zone."""
    sent_for: datetime | None
    private: bool
    created_at: datetime
    done_at: datetime | None


class ReminderView(BaseModel):
    id: int
    text: str
    due_local_time: str | None
    """In the owner's time zone, such as "Tue 2030-01-01 17:30"."""
    overdue: bool
    repeat: Repeat
    done: bool


class ReminderList(BaseModel):
    reminders: list[ReminderView]
    """Those with a time come first, the next one on top."""
    more: int


class Deleted(BaseModel):
    reminder_id: int
