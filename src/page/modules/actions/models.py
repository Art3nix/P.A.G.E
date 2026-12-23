"""The shapes of the actions module: what goes in and what comes out."""

from pydantic import BaseModel, ConfigDict, Field

from page.core.programs import ActionName


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class NoInput(_Strict):
    pass


class RunAction(_Strict):
    name: ActionName = Field(description="Exactly as in actions_list.")


class ActionInfo(BaseModel):
    name: str
    needs_approval: bool


class ActionList(BaseModel):
    actions: list[ActionInfo]


class ActionDone(BaseModel):
    name: str
    text: str
