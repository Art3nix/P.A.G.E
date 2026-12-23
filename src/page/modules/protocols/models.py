"""The shapes of the protocols module: what goes in and what comes out."""

from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

MOST_STEPS = 15

type _Name = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True, min_length=2, max_length=60, pattern=r"^[^\W_][\w &'-]*$"
    ),
]
type _Step = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=300)]


class _Request(BaseModel):
    model_config = ConfigDict(extra="forbid")


class NoInput(_Request):
    pass


class ChosenProtocol(_Request):
    name: _Name


class RunProtocol(ChosenProtocol):
    request_key: str | None = Field(default=None, max_length=100)
    private: bool = Field(default=False, description="Whether the conversation is private.")


class SaveProtocol(ChosenProtocol):
    steps: list[_Step] = Field(
        min_length=1,
        max_length=MOST_STEPS,
        description="Typed sentences, in order. Only those that protocols_sentences lists work,"
        " with your own words and numbers in them. “say …” just says something.",
    )
    description: Annotated[str, StringConstraints(strip_whitespace=True, max_length=200)] = Field(
        default="", description="What it is for, in a few words."
    )


class DefineProtocol(_Request):
    definition: str = Field(
        max_length=2000, description="A name, a colon, and the steps with semicolons between them."
    )


class Say(_Request):
    text: _Step


class Protocol(BaseModel):
    name: str
    description: str
    steps: list[str]


class ProtocolList(BaseModel):
    protocols: list[Protocol]


class SentenceList(BaseModel):
    sentences: list[str]


class StepResult(BaseModel):
    sentence: str
    worked: bool
    text: str


class ProtocolRun(BaseModel):
    name: str
    steps: list[StepResult]


class Said(BaseModel):
    text: str


class Deleted(BaseModel):
    name: str
