"""The shapes of the actions module: what goes in and what comes out."""

from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

type _Name = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True, min_length=2, max_length=60, pattern=r"^[^\W_][\w &'-]*$"
    ),
]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class NoInput(_Strict):
    pass


class RunAction(_Strict):
    name: _Name = Field(description="Exactly as in actions_list.")


class Action(_Strict):
    """One action, as the owner wrote it."""

    name: _Name
    run: list[str] = Field(min_length=1, max_length=50)
    """The program and its arguments. No shell reads them."""
    ask: bool = False
    """Whether the owner must approve it every time."""
    says: str = Field(default="Done.", max_length=200)


class ActionFile(_Strict):
    actions: list[Action] = Field(max_length=100)


class ActionInfo(BaseModel):
    name: str
    needs_approval: bool


class ActionList(BaseModel):
    actions: list[ActionInfo]


class ActionDone(BaseModel):
    name: str
    text: str
