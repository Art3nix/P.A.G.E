"""Inputs and results of the call tools."""

from pydantic import BaseModel, ConfigDict


class NoInput(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Calling(BaseModel):
    """P.A.G.E will call in a moment."""


class CallView(BaseModel):
    """The voice call as it is now."""

    channel: str | None
    """The channel that P.A.G.E is in, or None if it is not in a call."""
