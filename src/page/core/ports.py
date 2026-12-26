"""Interfaces that services depend on. Adapters and tests provide the implementations."""

from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum
from typing import Protocol

from pydantic import BaseModel, Field


class Clock(Protocol):
    def now(self) -> datetime:
        """Return the current time as an aware UTC datetime."""
        ...


class Notifier(Protocol):
    def send(self, text: str, key: str, *, urgent: bool = False) -> None:
        """Deliver a message to the owner. Sending the same key again does nothing.

        A channel that can call the owner does so for an urgent one.
        """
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

    @property
    def seconds(self) -> float:
        return len(self.samples) / 2 / self.rate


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


@dataclass(frozen=True)
class FoundFile:
    """One file in a folder that P.A.G.E may read."""

    name: str
    """Its path inside the folder, with "/" between the parts."""
    size: int
    changed_at: datetime


@dataclass(frozen=True)
class FilePage:
    """The text of a file, or of one page of it."""

    text: str
    number: int | None = None
    """The page, counted from 1. None if the file has no pages."""


class FolderReader(Protocol):
    """Reads the owner's folders, wherever they are. It cannot change anything in them."""

    def files(self, folder: str) -> Sequence[FoundFile]:
        """List the files that hold text, or raise PageError if the folder cannot be read."""
        ...

    def read(self, folder: str, name: str) -> Sequence[FilePage]:
        """Return the text of one file.

        PageError with the code `file_unavailable` means that it may work later. Any other code
        means that this file will not work until it changes.
        """
        ...


class OrderKind(StrEnum):
    """All that the owner's laptop can be asked to do."""

    RUN = "run"
    """Start an action from the list on the laptop. The text is its name."""
    RUN_APPROVED = "run_approved"
    """The same, and the owner approved it. The laptop insists on this if the action asks first."""
    LOOK = "look"
    """Answer a question about what is on the screen. The text is the question."""


class Order(BaseModel):
    """One thing that the laptop should do now."""

    id: int
    kind: OrderKind
    text: str


class OrderResult(BaseModel):
    """What came of an order."""

    id: int
    worked: bool
    text: str = Field(max_length=8000)


class LaptopAction(BaseModel):
    """An action that the owner wrote down on the laptop."""

    name: str = Field(min_length=2, max_length=60)
    asks: bool = False
    does: str = Field(default="", max_length=1000)
    """The program that would start, for the approval question."""


class LaptopReport(BaseModel):
    """What the laptop says about itself."""

    actions: list[LaptopAction] = Field(default_factory=list[LaptopAction], max_length=100)
    can_look: bool = False
    status: list[str] = Field(default_factory=list[str], max_length=20)
    """How it is doing, one fact per line."""
    problem: str = Field(default="", max_length=500)
    """What is wrong with the setup there, if anything."""


class LaptopDoor(Protocol):
    """Where the owner's laptop asks for orders. P.A.G.E itself never connects to the laptop."""

    def report(self, report: LaptopReport) -> None:
        """Note that the laptop is there, and what it can do."""
        ...

    def take(self) -> Order | None:
        """The next order, or None. The same order is given out only once."""
        ...

    def finish(self, result: OrderResult) -> None: ...


@dataclass(frozen=True)
class RemoteMail:
    """One mail as the mail service has it, with only the beginning of its text."""

    id: str
    sender: str
    address: str
    answer_to: str
    """The address that an answer goes to. Usually the sender's."""
    subject: str
    message_id: str
    received_at: datetime
    newsletter: bool
    """Whether it went to a mailing list, such as a newsletter."""
    beginning: str


@dataclass(frozen=True)
class MailInBox:
    id: str
    unread: bool
    mail: RemoteMail | None
    """None if the caller knows it already."""


@dataclass(frozen=True)
class MailDraft:
    to: str
    subject: str
    text: str
    answers: str = ""
    """The `message_id` of the mail that this answers."""


class MailProvider(Protocol):
    """A mailbox. P.A.G.E can read it and add drafts. Sending is missing here on purpose."""

    @property
    def connected(self) -> bool:
        """Whether there is a saved login."""
        ...

    def connect(self, address: str, password: str, server: str) -> None:
        """Try a login, and save it if it works. `server` may be "" for well-known services."""
        ...

    def disconnect(self) -> None:
        """Forget the login."""
        ...

    def recent(self, since: datetime, known: Collection[str]) -> list[MailInBox]:
        """What is in the inbox since then, or raise PageError. Marks nothing as read."""
        ...

    def read(self, mail_id: str) -> str:
        """The text of one mail, without older mails quoted in it. Does not mark it as read."""
        ...

    def save_draft(self, draft: MailDraft) -> None:
        """Put a draft into the mailbox. Saving the same one again is fine."""
        ...


class OwnCode(Protocol):
    """The source code of P.A.G.E itself. This only reads."""

    def files(self) -> Mapping[str, str]:
        """The text of every source file, by its path in the repository."""
        ...
