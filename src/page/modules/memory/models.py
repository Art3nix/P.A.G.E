"""The shapes of the memory module: what goes in and what comes out."""

from datetime import datetime
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

LONGEST_FACT = 500

type TopicName = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        to_lower=True,
        min_length=1,
        max_length=40,
        pattern=r"^[^\W_][\w &'-]*$",
    ),
]
type _Private = Annotated[
    bool, Field(description="Whether this comes from a private conversation.")
]


class _Request(BaseModel):
    model_config = ConfigDict(extra="forbid")


class NoInput(_Request):
    pass


class SaveFact(_Request):
    topic: TopicName = Field(
        description="The subject, such as 'food' or 'study'. Use one from the index if it fits."
    )
    text: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=LONGEST_FACT)
    ] = Field(description="One fact in one sentence that makes sense on its own.")
    when_to_look: Annotated[str, StringConstraints(strip_whitespace=True, max_length=120)] = Field(
        default="",
        description="For a new topic: when it is worth reading.",
    )
    replaces: int | None = Field(
        default=None,
        description="The older fact that this makes untrue, or 0.",
    )
    said: str | None = Field(default=None, description="Filled in by P.A.G.E.")
    request_key: str | None = Field(default=None, max_length=100)
    private: _Private = False


class ReadTopic(_Request):
    topic: TopicName


class FindFacts(_Request):
    words: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]


class ChosenFact(_Request):
    fact_id: int


class Topic(BaseModel):
    """One line of the index."""

    name: str
    description: str
    facts: int
    private_facts: int


class Fact(BaseModel):
    id: int
    topic: str
    text: str
    private: bool
    created_at: datetime


class TopicList(BaseModel):
    topics: list[Topic]
    private_topics: int = 0
    """How many more there are that hold only private facts. Their names are private too."""


class EarlierFact(BaseModel):
    """What was true before."""

    text: str
    created_at: datetime


class Origin(BaseModel):
    """Where a fact comes from."""

    fact: Fact
    said: str | None
    """The owner's words, or None if they were not kept."""
    earlier: list[EarlierFact]
    """What it replaced, the latest first."""


class OriginList(BaseModel):
    origins: list[Origin]


class FactList(BaseModel):
    facts: list[Fact]
    private_facts: int = 0
    """How many more there are that only `memory_private` shows."""


class Undone(BaseModel):
    text: str | None
    """What was forgotten, or None if there was nothing recent."""


class Deleted(BaseModel):
    fact_id: int
