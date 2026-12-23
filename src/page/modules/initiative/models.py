"""The shapes of the initiative module: what goes in and what comes out."""

from datetime import datetime, time
from typing import Annotated, Self

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

type _ClockTime = Annotated[str, StringConstraints(pattern=r"^([01]?\d|2[0-3]):[0-5]\d$")]


class _Request(BaseModel):
    model_config = ConfigDict(extra="forbid")


class NoInput(_Request):
    pass


class BeQuiet(_Request):
    minutes: int | None = Field(default=None, ge=1, le=7 * 24 * 60)
    hours: int | None = Field(default=None, ge=1, le=7 * 24)

    @model_validator(mode="after")
    def _one_length(self) -> Self:
        if (self.minutes is None) == (self.hours is None):
            raise ValueError("give either minutes or hours")
        return self


class QuietHours(_Request):
    start: _ClockTime = Field(description="Local time, such as 22:00.")
    end: _ClockTime = Field(description="Local time. The same as start means never.")


class Quiet(BaseModel):
    """When not to speak, as stored."""

    from_time: time
    to_time: time
    until: datetime | None = None


class QuietView(BaseModel):
    quiet_now: bool
    quiet_until: str | None
    """Local time, if the owner asked for quiet."""
    every_night: str
