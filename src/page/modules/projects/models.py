"""The shapes of the projects module: what goes in and what comes out."""

import re
from datetime import datetime
from enum import StrEnum
from typing import Annotated

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, StringConstraints

LONGEST_FILE = 40_000
LONGEST_INSTRUCTIONS = 4000
LONGEST_FILE_NAME = 120
_SEGMENT = re.compile(r"\w([\w .,()&+'-]*[\w)])?")


class AgentName(StrEnum):
    ANALYST = "analyst"
    PLANNER = "planner"
    WRITER = "writer"
    REVIEWER = "reviewer"


class TaskStatus(StrEnum):
    WAITING = "waiting"
    WORKING = "working"
    DONE = "done"
    FAILED = "failed"
    CANCELLED = "cancelled"


def _file_name(value: str) -> str:
    """Safe to use as a path below a folder, so that files can be exported as they are."""
    if not all(_SEGMENT.fullmatch(part) for part in value.split("/")):
        raise ValueError("use letters, digits, spaces and . , ( ) & + ' - _, and / for folders")
    return value


type _Name = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True, min_length=1, max_length=80, pattern=r"^[^\x00-\x1f\x7f]+$"
    ),
]
type _FileName = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=LONGEST_FILE_NAME),
    AfterValidator(_file_name),
]
type _Goal = Annotated[str, StringConstraints(strip_whitespace=True, max_length=1000)]
type _Text = Annotated[str, StringConstraints(max_length=LONGEST_FILE)]
type _Private = Annotated[
    bool, Field(description="Whether this comes from a private conversation.")
]
type _Key = Annotated[str | None, Field(max_length=100)]


class _Request(BaseModel):
    model_config = ConfigDict(extra="forbid")


class NoInput(_Request):
    pass


class CreateProject(_Request):
    name: _Name = Field(description="Short and unique, such as 'Tea shop'.")
    goal: _Goal = Field(default="", description="What it is about and what should come out of it.")
    request_key: _Key = None
    private: _Private = False


class ChosenProject(_Request):
    project: _Name = Field(description="The project's name.")


class EditProject(ChosenProject):
    new_name: _Name | None = None
    new_goal: _Goal | None = None
    private: _Private = False


class ArchiveProject(ChosenProject):
    archived: bool = Field(default=True, description="False brings it back.")


class SaveFile(ChosenProject):
    file: _FileName = Field(description="Such as 'notes.md' or 'research/prices.md'.")
    text: _Text
    request_key: _Key = None
    private: _Private = False


class ChosenFile(ChosenProject):
    file: _FileName


class ReplaceFile(ChosenFile):
    text: _Text = Field(description="The complete new text.")
    private: _Private = False


class ReadFile(ChosenFile):
    start: int = Field(default=0, ge=0, description="Skip this many characters of a long file.")


class RenameFile(ChosenFile):
    new_name: _FileName = Field(description="A / puts it in a folder: 'research/prices.md'.")
    private: _Private = False


class Delegate(ChosenProject):
    instructions: Annotated[
        str,
        StringConstraints(strip_whitespace=True, min_length=1, max_length=LONGEST_INSTRUCTIONS),
    ] = Field(
        description=(
            "What to produce, with every fact that matters. The agent sees only this and the"
            " project's goal and files, not this conversation."
        )
    )
    agent: AgentName = Field(
        default=AgentName.ANALYST,
        description=(
            "analyst: business plans, comparisons, feasibility. planner: steps and milestones."
            " writer: texts for readers. reviewer: criticism of what is in the project."
        ),
    )
    request_key: _Key = None
    private: _Private = False


class ChosenTask(_Request):
    task_id: int


class Project(BaseModel):
    """One project, as stored."""

    id: int
    name: str
    goal: str
    archived: bool


class ProjectFile(BaseModel):
    """One file, as stored."""

    id: int
    name: str
    draft: bool
    text: str
    updated_at: datetime


class Task(BaseModel):
    """One piece of work for an agent, as stored."""

    id: int
    project_id: int
    agent: AgentName
    instructions: str
    attempts: int


class ProjectSummary(BaseModel):
    name: str
    goal: str
    archived: bool
    files: int
    drafts: int
    open_tasks: int


class ProjectList(BaseModel):
    projects: list[ProjectSummary]


class FileInfo(BaseModel):
    name: str
    draft: bool
    characters: int
    updated_at: datetime


class TaskView(BaseModel):
    id: int
    project: str
    agent: AgentName
    instructions: str
    """Shortened."""
    status: TaskStatus
    step: str
    problem: str
    file: str | None
    """The draft that came out of it."""
    created_at: datetime
    finished_at: datetime | None


class TaskList(BaseModel):
    tasks: list[TaskView]


class ProjectDetails(BaseModel):
    name: str
    goal: str
    archived: bool
    files: list[FileInfo]
    tasks: list[TaskView]
    """The latest ones, newest first."""


class FileText(BaseModel):
    project: str
    name: str
    draft: bool
    characters: int
    start: int
    text: str


class Deleted(BaseModel):
    deleted: str
