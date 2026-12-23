"""The shapes of the briefing module: what goes in and what comes out."""

from datetime import date, time

from pydantic import BaseModel, ConfigDict, Field


class _Request(BaseModel):
    model_config = ConfigDict(extra="forbid")


class NoInput(_Request):
    pass


class PlanBriefing(_Request):
    at: str = Field(
        pattern=r"^([01]?\d|2[0-3]):[0-5]\d$", description="Local time of day, such as 07:30."
    )


class Part(BaseModel):
    title: str
    lines: list[str]


class Briefing(BaseModel):
    day: str
    """Such as "Tuesday 2030-01-01", in the owner's time zone."""
    parts: list[Part]


class Schedule(BaseModel):
    """When the daily briefing is sent, as stored."""

    at: time
    last_day: date


class Plan(BaseModel):
    daily_at_local_time: str | None
