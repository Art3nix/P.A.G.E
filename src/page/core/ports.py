"""Interfaces that services depend on. Adapters and tests provide the implementations."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol


class Clock(Protocol):
    def now(self) -> datetime:
        """Return the current time as an aware UTC datetime."""
        ...


class Notifier(Protocol):
    def send(self, text: str, key: str) -> None:
        """Deliver a message to the owner. Sending the same key again does nothing."""
        ...


@dataclass(frozen=True)
class RemoteCalendar:
    """One calendar as a calendar service sent it."""

    name: str
    objects: tuple[str, ...]
    """iCalendar texts. Each holds one event, with its repetitions as rules."""
    readable: bool = True
    """False if the service lists this calendar but would not send its events."""


class CalendarProvider(Protocol):
    """A calendar service that P.A.G.E reads and never changes."""

    @property
    def connected(self) -> bool:
        """Whether a login is saved. It may still be refused."""
        ...

    def connect(self, account: str, password: str) -> None:
        """Try a login and save it only if it works, or raise PageError."""
        ...

    def disconnect(self) -> None:
        """Forget the login. Safe to repeat."""
        ...

    def fetch(self, start: datetime, end: datetime) -> Sequence[RemoteCalendar]:
        """Return every calendar with the events that touch this period, or raise PageError."""
        ...


@dataclass(frozen=True)
class Audio:
    """Sound as signed 16-bit samples, one channel."""

    samples: bytes
    rate: int


class Speech(Protocol):
    """Turns speech into text and back."""

    def transcribe(self, audio: Audio) -> str:
        """Return what was said, or an empty string."""
        ...

    def speak(self, text: str) -> Audio: ...


class VoiceCall(Protocol):
    """A voice call in which the owner can talk to P.A.G.E."""

    def join(self) -> str:
        """Join the owner and return the name of the channel, or raise PageError."""
        ...

    def leave(self) -> None: ...

    def channel(self) -> str | None:
        """The name of the channel that P.A.G.E is in."""
        ...
