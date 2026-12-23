"""The shapes of the laptop module: what goes in and what comes out."""

from dataclasses import dataclass
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from page.core.ports import LaptopReport


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class NoInput(_Strict):
    pass


class RunOnLaptop(_Strict):
    name: str = Field(min_length=2, max_length=60, description="Exactly as in laptop_status.")


class LookAtScreen(_Strict):
    question: str = Field(
        default="What is on the screen?",
        min_length=1,
        max_length=1000,
        description="What the owner wants to know about it.",
    )


@dataclass(frozen=True)
class LastReport:
    """What the laptop said last, as stored."""

    report: LaptopReport
    seen_at: datetime


@dataclass(frozen=True)
class OrderState:
    """How far an order is, as stored."""

    taken: bool
    worked: bool | None
    """None until there is a result."""
    result: str


class LaptopActionInfo(BaseModel):
    name: str
    needs_approval: bool


class LaptopStatus(BaseModel):
    connected: bool
    can_look: bool
    status: list[str]
    actions: list[LaptopActionInfo]
    problem: str


class LaptopDone(BaseModel):
    text: str


class ScreenSeen(BaseModel):
    text: str
