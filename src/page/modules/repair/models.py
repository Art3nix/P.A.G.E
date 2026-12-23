"""The shapes of the repair module: what goes in and what comes out."""

from datetime import datetime
from enum import StrEnum
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

LONGEST_WISH = 500

type WishText = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=3, max_length=LONGEST_WISH)
]


class Kind(StrEnum):
    FAILURE = "failure"
    WISH = "wish"
    """Something that the owner asked for and P.A.G.E could not do."""


class Status(StrEnum):
    OPEN = "open"
    WAITING = "waiting"
    WORKING = "working"
    DRAFTED = "drafted"
    FAILED = "failed"
    """No draft came out of it. The reason is in `problem`."""
    FIXED = "fixed"
    IGNORED = "ignored"


CLOSED = (Status.FIXED, Status.IGNORED)


class Outcome(StrEnum):
    """What the owner decided about an issue."""

    FIXED = "fixed"
    IGNORED = "ignored"
    REOPENED = "reopened"


class _Request(BaseModel):
    model_config = ConfigDict(extra="forbid")


class NoInput(_Request):
    pass


class AddWish(_Request):
    wish: WishText = Field(
        description="What P.A.G.E should be able to do, in one general sentence. Leave out names,"
        " places, dates and everything personal."
    )
    private: bool = Field(default=False, description="True if the conversation is private.")
    request_key: str | None = Field(default=None, max_length=100)


class ChosenIssue(_Request):
    issue_id: int


class CloseIssue(ChosenIssue):
    outcome: Outcome


class Reword(ChosenIssue):
    wish: WishText = Field(description="The same wish without anything personal.")


class ListIssues(_Request):
    closed: bool = Field(default=False, description="Show the ones that are fixed or ignored.")


class Issue(BaseModel):
    id: int
    kind: Kind
    title: str
    status: Status
    count: int
    first_at: datetime
    last_at: datetime
    private: bool = False
    own_words: bool = False
    """The owner's words as they were said. They wait for the owner before an agent gets them."""
    action: str = ""
    code: str = ""
    file: str = ""
    function: str = ""
    line: int = 0
    step: str = ""
    problem: str = ""


class IssueList(BaseModel):
    issues: list[Issue]
    more: int = 0
    private_wishes_not_shown: int = 0


class Draft(BaseModel):
    id: int
    issue_id: int
    summary: str
    patch: str
    """The changes, in the form that `git apply` reads."""
    created_at: datetime


class IssueDetails(BaseModel):
    issue: Issue
    draft: Draft | None = None
    """The newest one."""
    files: list[str] = Field(default_factory=list[str])
    """The files that the draft changes."""
    sensitive: list[str] = Field(default_factory=list[str])
    """Those of them that keep P.A.G.E safe or private, so they need a closer look."""
