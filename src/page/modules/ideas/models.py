"""The shapes of the ideas module: what goes in and what comes out."""

from datetime import datetime
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

LONGEST_IDEA = 4000
MOST_IDEAS = 20
"""How many ideas one list shows. A model cannot take in more, and neither can a person."""

type IdeaText = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=LONGEST_IDEA)
]
type ShortText = Annotated[str, StringConstraints(strip_whitespace=True, max_length=200)]

_PRIVATE = "True if this idea is private, or if the owner wants it kept private."


class _Request(BaseModel):
    model_config = ConfigDict(extra="forbid")


class AddIdea(_Request):
    text: IdeaText = Field(description="The idea in the owner's own words, with all details.")
    topic: ShortText = Field(default="", description="One or two words, such as work or home.")
    private: bool = Field(default=False, description=_PRIVATE)
    request_key: str | None = Field(default=None, max_length=100)


class FindIdeas(_Request):
    search: ShortText = Field(
        default="", description="Words that must all appear. Leave empty for the newest ideas."
    )
    set_aside: bool = Field(default=False, description="Show ideas that were set aside instead.")


class ChosenIdea(_Request):
    idea_id: int
    private: bool = Field(default=False, description=_PRIVATE)


class AddNote(ChosenIdea):
    note: IdeaText
    request_key: str | None = Field(default=None, max_length=100)


class SetAside(ChosenIdea):
    aside: bool = Field(default=True, description="False brings the idea back.")


class RewriteIdea(ChosenIdea):
    text: IdeaText = Field(description="The new text. The old one is lost.")


class Idea(BaseModel):
    id: int
    text: str
    topic: str
    private: bool
    created_at: datetime
    touched_at: datetime
    set_aside_at: datetime | None
    notes: list[str] = Field(default_factory=list[str])
    """Oldest first."""


class IdeaList(BaseModel):
    ideas: list[Idea]
    more: int = 0
    """How many further ideas fit but are not listed."""
    private_ideas_not_shown: int = 0


class Deleted(BaseModel):
    idea_id: int
