"""An invented calendar service that keeps everything in memory."""

from collections.abc import Sequence
from datetime import datetime

from page.core.errors import PageError
from page.core.ports import RemoteCalendar, RemoteObject

HOME = "https://calendar.example/home/"


class FakeProvider:
    def __init__(self) -> None:
        self.connected = True
        self.problem: PageError | None = None
        self.lost_answer = False
        """Set this to make a change that works but reports a problem."""
        self.calendars = [RemoteCalendar("Home", (), address=HOME, writable=True)]
        self.fetches = 0
        self.changes: list[str] = []
        self._versions = 0

    def load(self, *texts: str) -> None:
        """Replace what is in the calendar Home."""
        items = [RemoteObject(f"{HOME}{index}.ics", "1", text) for index, text in enumerate(texts)]
        self.calendars = [RemoteCalendar("Home", tuple(items), address=HOME, writable=True)]

    def connect(self, account: str, password: str) -> None:
        del account, password
        self.connected = True

    def disconnect(self) -> None:
        self.connected = False

    def fetch(self, start: datetime, end: datetime) -> Sequence[RemoteCalendar]:
        assert start < end
        self.fetches += 1
        if self.problem is not None:
            raise self.problem
        return self.calendars

    def read(self, address: str) -> RemoteObject | None:
        return next((item for item in self._all() if item.address == address), None)

    def write(self, address: str, text: str, version: str | None) -> bool:
        old = self.read(address)
        if (old.version if old else None) != version:
            return False
        self._versions += 1
        self._put(address, RemoteObject(address, f"new {self._versions}", text))
        return self._answer("write")

    def delete(self, address: str, version: str) -> bool:
        old = self.read(address)
        if old is None or old.version != version:
            return False
        self._put(address, None)
        return self._answer("delete")

    def text(self, address: str) -> str:
        found = self.read(address)
        assert found is not None
        # Long lines are folded in iCalendar text.
        return found.text.replace("\r\n ", "")

    def _answer(self, change: str) -> bool:
        self.changes.append(change)
        if self.lost_answer:
            raise PageError("calendar_unsure", "It may or may not have happened.")
        return True

    def _all(self) -> list[RemoteObject]:
        return [item for calendar in self.calendars for item in calendar.objects]

    def _put(self, address: str, new: RemoteObject | None) -> None:
        for index, calendar in enumerate(self.calendars):
            if calendar.address and address.startswith(calendar.address):
                kept = [item for item in calendar.objects if item.address != address]
                self.calendars[index] = RemoteCalendar(
                    calendar.name,
                    (*kept, *([new] if new else [])),
                    address=calendar.address,
                    writable=calendar.writable,
                )
