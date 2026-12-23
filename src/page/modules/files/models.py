"""The shapes of the files module: what goes in and what comes out."""

from datetime import datetime
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from page.core.registry import Sourced

type FolderName = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True, min_length=1, max_length=40, pattern=r"^[^\W_][\w &'-]*$"
    ),
]


class _Request(BaseModel):
    model_config = ConfigDict(extra="forbid")


class NoInput(_Request):
    pass


class AddFolder(_Request):
    name: FolderName
    path: str = Field(min_length=1, max_length=1000)
    shared: bool = False


class ChosenFolder(_Request):
    name: FolderName


class SearchFiles(_Request):
    words: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=300)
    ] = Field(
        description="The words that the answer probably contains, with other words for the same"
        " thing, such as 'pricing price cost decided'."
    )
    folder: str | None = Field(default=None, description="Only this folder, by its name.")


class ReadFile(_Request):
    file: str = Field(
        min_length=1, max_length=1000, description="The file exactly as a search named it."
    )
    part: int = Field(
        default=1, ge=1, description="Where to begin: the part that a search result named."
    )


class Folder(BaseModel):
    """One folder, as stored."""

    id: int
    name: str
    path: str
    shared: bool
    read_at: datetime | None = None
    problem: str | None = None
    files: int = 0
    unread: int = 0
    """How many of the files could not be read."""


class FolderList(BaseModel):
    folders: list[Folder]


class Document(BaseModel):
    """What is known about one file."""

    id: int
    name: str
    size: int
    changed_at: datetime
    problem: str | None = None


class Passage(BaseModel):
    """A piece of a file, short enough to quote."""

    heading: str
    text: str
    page: int | None
    line: int
    """Where it begins, counted from 1."""


class FoundPassage(BaseModel):
    source: str
    """The file and the place in it, ready to quote."""
    file: str
    part: int
    heading: str
    text: str


class SearchResult(Sourced):
    passages: list[FoundPassage]
    note: str = ""
    """What the reader has to know, such as a folder that could not be read."""

    def sources(self) -> list[str]:
        return [passage.source for passage in self.passages]


class FileText(Sourced):
    source: str
    text: str
    next_part: int | None
    """Where to go on, or None at the end."""

    def sources(self) -> list[str]:
        return [self.source]


class LookResult(BaseModel):
    """What one look at a folder found."""

    read: int = 0
    """New or changed files."""
    unread: int = 0
    gone: int = 0
