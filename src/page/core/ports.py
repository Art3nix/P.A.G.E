"""Interfaces that services depend on. Adapters and tests provide the implementations."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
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
class RemoteObject:
    """One entry of a calendar: an event with all of its repetitions."""

    address: str
    version: str
    """Changes whenever the entry does, so that nobody overwrites what they have not seen."""
    text: str
    """iCalendar text, with the repetitions as rules."""


@dataclass(frozen=True)
class RemoteCalendar:
    """One calendar as a calendar service sent it."""

    name: str
    objects: tuple[RemoteObject, ...]
    readable: bool = True
    """False if the service lists this calendar but would not send its events."""
    address: str = ""
    """Ends with a slash. The addresses of its entries begin with it."""
    writable: bool = False


class CalendarProvider(Protocol):
    """A calendar service. It changes one entry at a time, and only if nobody else just did."""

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

    def read(self, address: str) -> RemoteObject | None:
        """Return one entry as it is now, or None if it is gone."""
        ...

    def write(self, address: str, text: str, version: str | None) -> bool:
        """Save an entry. Without a version, it must be new.

        Returns False, and changes nothing, if the entry is not at that version any more.
        """
        ...

    def delete(self, address: str, version: str) -> bool:
        """Delete an entry with all its repetitions. False if it is not at that version any more."""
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


@dataclass(frozen=True)
class FoundPlace:
    """A town or city that a weather service knows."""

    name: str
    """With region and country, so that two places of the same name can be told apart."""
    latitude: float
    longitude: float


@dataclass(frozen=True)
class WeatherHour:
    """The forecast for one hour, in metric units."""

    at: datetime
    temperature: float
    rain: float
    """Millimetres of rain or melted snow."""
    gusts: float
    """Kilometres per hour."""
    code: int
    """What the sky does, as a number of the World Meteorological Organization (table 4677)."""


@dataclass(frozen=True)
class Headline:
    title: str
    link: str
    published_at: datetime | None


class WorldSource(Protocol):
    """What P.A.G.E reads about the world outside. All of it is public."""

    def find_place(self, name: str) -> Sequence[FoundPlace]: ...

    def weather(self, latitude: float, longitude: float) -> Sequence[WeatherHour]:
        """Return the hours from this morning on, for about three days."""
        ...

    def headlines(self, url: str) -> Sequence[Headline]:
        """Read a news feed, or raise PageError."""
        ...


@dataclass(frozen=True)
class SearchResult:
    title: str
    url: str
    text: str


class WebReader(Protocol):
    """Finds and reads public web pages. It cannot sign in, send forms or change anything."""

    @property
    def can_search(self) -> bool: ...

    def search(self, words: str) -> Sequence[SearchResult]: ...

    def read(self, url: str) -> str:
        """Return the text of a page, or raise PageError."""
        ...


@dataclass(frozen=True)
class GraphicsCard:
    name: str
    load: float
    """Between 0 and 1, like every share below."""
    memory: float
    temperature: float
    """In degrees Celsius."""


@dataclass(frozen=True)
class Vitals:
    """How the machine that P.A.G.E runs on is doing."""

    processor: float
    memory: float
    disk: float
    disk_free: int
    """Bytes."""
    running_for: timedelta
    cards: tuple[GraphicsCard, ...] = ()
    battery: float | None = None
    """None if there is no battery."""
    plugged_in: bool = True


@dataclass(frozen=True)
class FileEnd:
    """The last part of a growing file, such as a log."""

    text: str
    changed_at: datetime


class Machine(Protocol):
    """The machine that P.A.G.E runs on. This only looks."""

    def vitals(self) -> Vitals: ...

    def file_end(self, path: str) -> FileEnd | None:
        """Read the last part of a file, or return None if it is not there."""
        ...


class Starter(Protocol):
    """Starts a program on this machine."""

    def start(self, command: Sequence[str]) -> None:
        """Run it without a shell and wait for its end, or raise PageError if it fails."""
        ...
