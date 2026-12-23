"""The shapes of the advisor module: what goes in and what comes out."""

from datetime import datetime
from enum import StrEnum
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints


class Kind(StrEnum):
    GOAL = "goal"
    VALUE = "value"
    FACT = "fact"


class _Request(BaseModel):
    model_config = ConfigDict(extra="forbid")


class NoInput(_Request):
    pass


class Remember(_Request):
    kind: Kind = Field(
        description="goal: what the owner wants. value: what matters to them. fact: anything else."
    )
    text: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)] = (
        Field(description="One thing, in one sentence.")
    )
    request_key: str | None = Field(default=None, max_length=100)


class Forget(_Request):
    memory_id: int


class Memory(BaseModel):
    id: int
    kind: Kind
    text: str
    created_at: datetime


class MemoryList(BaseModel):
    memories: list[Memory]


class Talk(BaseModel):
    open: bool


class Forgotten(BaseModel):
    memory_id: int
