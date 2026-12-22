"""The shapes of the focus module: what goes in and what comes out."""

from datetime import datetime
from enum import StrEnum
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

DEFAULT_MINUTES = 50
LONGEST_MINUTES = 180


class Status(StrEnum):
    RUNNING = "running"
    PAUSED = "paused"
    FINISHED = "finished"


class _Request(BaseModel):
    model_config = ConfigDict(extra="forbid")


class NoInput(_Request):
    pass


class StartFocus(_Request):
    task: Annotated[str, StringConstraints(strip_whitespace=True, max_length=200)] = Field(
        default="", description="What to work on. May be empty."
    )
    minutes: int = Field(default=DEFAULT_MINUTES, ge=1, le=LONGEST_MINUTES)
    request_key: str | None = Field(
        default=None, max_length=100, description="Repeat it when retrying, to start only once."
    )


class ChosenSession(_Request):
    session_id: int | None = Field(
        default=None, description="Leave out to use the session that is open now."
    )


class DeleteFocus(_Request):
    session_id: int


class Session(BaseModel):
    """One session, as stored."""

    id: int
    task: str
    planned_seconds: int
    status: Status
    started_at: datetime
    worked_seconds: int = 0
    resumed_at: datetime | None = None
    finished_at: datetime | None = None


class SessionView(BaseModel):
    """One session, as it stands at this moment."""

    id: int
    task: str
    status: Status
    planned_seconds: int
    worked_seconds: int
    remaining_seconds: int
    started_at: datetime
    finished_at: datetime | None


class FocusStatus(BaseModel):
    session: SessionView | None
    """The session that is running or paused, if any."""


class FocusToday(BaseModel):
    sessions: list[SessionView]
    worked_seconds: int


class Deleted(BaseModel):
    session_id: int
