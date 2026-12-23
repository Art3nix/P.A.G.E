"""What P.A.G.E needs from a language model, whichever model it is.

A provider is an adapter that speaks to one model service. The chat knows only this interface, so
another model means one new file in `adapters/models/` and a change in `app.py`.
"""

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import timedelta
from enum import StrEnum
from threading import Lock
from typing import Protocol

from page.core.errors import PageError


class Role(StrEnum):
    SYSTEM = "system"
    OWNER = "user"
    MODEL = "assistant"
    TOOL = "tool"


@dataclass(frozen=True)
class ToolCall:
    """A model's wish to run a tool. Nothing in it can be trusted yet."""

    name: str
    arguments: Mapping[str, object]
    id: str = ""
    receipt: str = ""
    """Data that the model wants back with this call. Only the model that made it can read it."""


@dataclass(frozen=True)
class Message:
    role: Role
    text: str
    calls: tuple[ToolCall, ...] = ()
    """The tools that the model asked for, if it wrote this message."""
    tool: str | None = None
    """The tool that this is the result of, if the role is `TOOL`."""
    origin: str = ""
    """The label of the model that wrote this message."""
    private: bool = False
    """Whether this must never go to a cloud model."""


@dataclass(frozen=True)
class ToolSpec:
    """A tool as it is described to a model. `parameters` is a JSON schema."""

    name: str
    description: str
    parameters: Mapping[str, object]


class Stop:
    """Lets the owner end an answer early, even while the model is still silent."""

    def __init__(self) -> None:
        self._lock = Lock()
        self._requested = False
        self._interrupt: Callable[[], None] | None = None

    @property
    def requested(self) -> bool:
        return self._requested

    def request(self) -> None:
        with self._lock:
            self._requested = True
            interrupt = self._interrupt
        if interrupt is not None:
            interrupt()

    def on_request(self, interrupt: Callable[[], None]) -> None:
        """Set what ends the current wait. It runs at once if a stop was already requested."""
        with self._lock:
            self._interrupt = interrupt
            requested = self._requested
        if requested:
            interrupt()


class QuotaError(PageError):
    """A service takes no more requests for now."""

    def __init__(self, wait: timedelta | None = None, daily_limit: int | None = None) -> None:
        """`wait` says how long, or is None if the quota of the whole day is used up."""
        super().__init__("model_quota", "The free cloud quota is used up for now.")
        self.wait = wait
        self.daily_limit = daily_limit


class ModelProvider(Protocol):
    @property
    def label(self) -> str:
        """How the page names this model, such as "local, some-model"."""
        ...

    def ask(
        self,
        messages: Sequence[Message],
        tools: Sequence[ToolSpec],
        stop: Stop,
        on_text: Callable[[str], None],
    ) -> Message:
        """Return the model's next message, or raise PageError.

        `on_text` gets each piece of the text as it arrives. After a stop the result is ignored, so
        it may be incomplete.
        """
        ...
