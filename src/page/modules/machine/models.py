"""The shapes of the machine module: what goes in and what comes out."""

import re
from datetime import datetime
from typing import Annotated

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, StringConstraints


def _with_group(value: str) -> str:
    try:
        groups = re.compile(value).groups
    except re.error:
        raise ValueError("this is not a regular expression") from None
    if groups != 1:
        raise ValueError("put one pair of brackets around the number, as in 'step (\\d+)'")
    return value


type _Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=60)]


class _Request(BaseModel):
    model_config = ConfigDict(extra="forbid")


class NoInput(_Request):
    pass


class WatchJob(_Request):
    name: _Name
    file: str = Field(min_length=1, max_length=500)
    pattern: Annotated[str, StringConstraints(max_length=200), AfterValidator(_with_group)]
    total: float = Field(gt=0)
    done: str = Field(default="", max_length=200)


class ChosenJob(_Request):
    name: _Name


class Watch(BaseModel):
    """One followed job, as stored."""

    id: int
    name: str
    file: str
    pattern: str
    total: float
    done: str
    first_value: float | None = None
    first_at: datetime | None = None
    value: float | None = None
    changed_at: datetime | None = None
    finished_at: datetime | None = None


class JobStatus(BaseModel):
    name: str
    share: float
    """Between 0 and 1."""
    text: str
    stuck: bool = False
    finished: bool = False


class JobList(BaseModel):
    jobs: list[JobStatus]


class MachineStatus(BaseModel):
    lines: list[str]
    warnings: list[str]
    jobs: list[JobStatus]


class BackupMade(BaseModel):
    file: str
