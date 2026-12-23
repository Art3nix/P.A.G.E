"""The shapes of the brainstorm module: what goes in and what comes out."""

from datetime import datetime
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

HIDDEN = "(private)"
"""Shown instead of the topic of a private session, unless the request is private too."""

type _Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4000)]


class _Request(BaseModel):
    model_config = ConfigDict(extra="forbid")

    private: bool = Field(
        default=False, description="True if this is private, or if the owner wants that."
    )


class StartSession(_Request):
    topic: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]
    request_key: str | None = Field(default=None, max_length=100)


class ListSessions(_Request):
    pass


class ChosenSession(_Request):
    session_id: int


class AddNote(_Request):
    text: _Text = Field(description="One insight, decision or open question.")
    request_key: str | None = Field(default=None, max_length=100)


class FinishSession(_Request):
    summary: _Text = Field(
        description="What was found, what was dropped and why, and what is still open."
    )
    request_key: str | None = Field(default=None, max_length=100)


class Session(BaseModel):
    """One session, as stored."""

    id: int
    topic: str
    private: bool
    active: bool
    started_at: datetime
    touched_at: datetime
    notes: list[str]
    """Notes and summaries, oldest first."""


class SessionView(BaseModel):
    id: int
    topic: str
    last_used_local_day: str
    active: bool
    notes: int


class SessionList(BaseModel):
    sessions: list[SessionView]


class Deleted(BaseModel):
    session_id: int
