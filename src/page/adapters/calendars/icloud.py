"""Reads the calendars of an Apple Account from iCloud, over CalDAV.

It sends only two kinds of request, PROPFIND and REPORT, and both only read. Apple's app-specific
passwords cannot be limited to reading or to calendars, so the limit is here, in the code.
"""

import json
import os
import re
import time
from base64 import b64encode
from collections.abc import Sequence
from contextlib import closing
from datetime import UTC, datetime
from http.client import HTTPConnection, HTTPException, HTTPResponse, HTTPSConnection
from pathlib import Path
from urllib.parse import SplitResult, urljoin, urlsplit
from xml.etree.ElementTree import Element, ParseError, fromstring

from pydantic import BaseModel, ValidationError

from page.core.errors import PageError
from page.core.ports import RemoteCalendar

ICLOUD_URL = "https://caldav.icloud.com/"
LOGIN_NAME = "icloud-login.json"
TIME_LIMIT_SECONDS = 60
"""How long reading everything may take."""
_SILENCE_SECONDS = 15
_LARGEST_ANSWER = 32 * 1024 * 1024
_MOST_REDIRECTS = 3
_BATCH = 50
_PASSWORD = re.compile(r"[a-z]{4}(-?[a-z]{4}){3}")

_DAV = "{DAV:}"
_CALDAV = "{urn:ietf:params:xml:ns:caldav}"
_NAMESPACES = 'xmlns:d="DAV:" xmlns:c="urn:ietf:params:xml:ns:caldav"'


class _Login(BaseModel):
    account: str
    password: str


class ICloudCalendar:
    def __init__(self, data_dir: Path, url: str = ICLOUD_URL) -> None:
        self._path = data_dir / LOGIN_NAME
        self._url = url

    @property
    def connected(self) -> bool:
        return self._path.is_file()

    def connect(self, account: str, password: str) -> None:
        account, password = account.strip(), password.strip()
        if "@" not in account or ":" in account:
            raise PageError("calendar_login_invalid", "Give the email of your Apple Account.")
        if not _PASSWORD.fullmatch(password):
            # Checked before anything is sent or saved, so the main password goes nowhere.
            raise PageError(
                "calendar_login_invalid",
                "That is not an app-specific password. It looks like abcd-efgh-ijkl-mnop, and you"
                " create it at account.apple.com.",
            )
        login = _Login(account=account, password=password)
        _Session(self._url, login).find_home()
        self._save(login)

    def disconnect(self) -> None:
        self._path.unlink(missing_ok=True)

    def fetch(self, start: datetime, end: datetime) -> Sequence[RemoteCalendar]:
        session = _Session(self._url, self._load())
        home = session.find_home()
        return [
            session.read_calendar(url, name, start, end)
            for url, name in session.list_calendars(home)
        ]

    def _load(self) -> _Login:
        try:
            return _Login.model_validate_json(self._path.read_bytes())
        except FileNotFoundError:
            raise PageError(
                "calendar_not_connected",
                "The calendar is not connected. Run `page calendar connect`.",
            ) from None
        except (OSError, ValidationError):
            raise PageError(
                "calendar_login_damaged",
                "The saved calendar login cannot be read. Run `page calendar connect` again.",
            ) from None

    def _save(self, login: _Login) -> None:
        """Write a file that only this user can read, and put it in place in one step."""
        fresh = self._path.with_suffix(".new")
        try:
            self._path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            fresh.unlink(missing_ok=True)
            descriptor = os.open(fresh, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            with os.fdopen(descriptor, "w", encoding="utf-8") as file:
                json.dump(login.model_dump(), file)
            fresh.replace(self._path)
        except OSError:
            raise PageError(
                "calendar_login_unsaved", f"Cannot save the login at {self._path}."
            ) from None


class _RefusedError(PageError):
    """iCloud answered, but would not give this one thing."""

    def __init__(self, status: int) -> None:
        super().__init__("calendar_refused", f"iCloud refused the request (status {status}).")


class _Session:
    """The requests of one visit, with one deadline for all of them."""

    def __init__(self, url: str, login: _Login) -> None:
        self._start = url
        self._deadline = time.monotonic() + TIME_LIMIT_SECONDS
        token = b64encode(f"{login.account}:{login.password}".encode()).decode()
        self._headers = {
            "Authorization": f"Basic {token}",
            "Content-Type": "application/xml; charset=utf-8",
            "User-Agent": "P.A.G.E",
        }

    def find_home(self) -> str:
        """Return the address below which the account's calendars are. It differs per account."""
        principal = self._property(self._start, "d:current-user-principal")
        return self._property(principal, "c:calendar-home-set")

    def list_calendars(self, home: str) -> list[tuple[str, str]]:
        """Return the address and name of each calendar that can hold events."""
        body = (
            f"<d:propfind {_NAMESPACES}><d:prop><d:displayname/><d:resourcetype/>"
            "<c:supported-calendar-component-set/></d:prop></d:propfind>"
        )
        address, answer = self._ask("PROPFIND", home, body, depth=1)
        found: list[tuple[str, str]] = []
        for response in answer.iter(f"{_DAV}response"):
            kinds = response.find(f".//{_DAV}resourcetype")
            if kinds is None or kinds.find(f"{_CALDAV}calendar") is None:
                continue  # The folder itself, an inbox, or a subscription that iCloud won't share.
            components = [item.get("name") for item in response.iter(f"{_CALDAV}comp")]
            if components and "VEVENT" not in components:
                continue  # A list of reminders.
            name = (response.findtext(f".//{_DAV}displayname") or "").strip()
            found.append((_href(response, address), name or "Unnamed"))
        return found

    def read_calendar(self, url: str, name: str, start: datetime, end: datetime) -> RemoteCalendar:
        body = (
            f"<c:calendar-query {_NAMESPACES}><d:prop><d:getetag/><c:calendar-data/></d:prop>"
            '<c:filter><c:comp-filter name="VCALENDAR"><c:comp-filter name="VEVENT">'
            f'<c:time-range start="{_basic(start)}" end="{_basic(end)}"/>'
            "</c:comp-filter></c:comp-filter></c:filter></c:calendar-query>"
        )
        try:
            objects, missing = self._objects(url, body)
            # Some servers list the events first and send their text only when asked for by address.
            for index in range(0, len(missing), _BATCH):
                links = "".join(
                    f"<d:href>{_escape(path)}</d:href>" for path in missing[index : index + _BATCH]
                )
                more, still_missing = self._objects(
                    url,
                    f"<c:calendar-multiget {_NAMESPACES}><d:prop><c:calendar-data/></d:prop>"
                    f"{links}</c:calendar-multiget>",
                )
                if still_missing:
                    raise _unexpected()
                objects += more
        except _RefusedError:
            return RemoteCalendar(name, (), readable=False)
        return RemoteCalendar(name, tuple(objects))

    def _objects(self, url: str, body: str) -> tuple[list[str], list[str]]:
        """Return the events as text, and the paths of those that came without text."""
        _, answer = self._ask("REPORT", url, body, depth=1)
        objects: list[str] = []
        missing: list[str] = []
        for response in answer.iter(f"{_DAV}response"):
            status = response.findtext(f"{_DAV}status") or ""
            if " 404" in status:
                continue  # Deleted since it was listed.
            text = response.findtext(f".//{_CALDAV}calendar-data")
            if text and text.strip():
                objects.append(text)
            else:
                missing.append(response.findtext(f"{_DAV}href") or "")
        return objects, missing

    def _property(self, url: str, name: str) -> str:
        """Return the address that a property of `url` points to."""
        body = f"<d:propfind {_NAMESPACES}><d:prop><{name}/></d:prop></d:propfind>"
        address, answer = self._ask("PROPFIND", url, body, depth=0)
        prefix, _, local = name.partition(":")
        tag = f"{_DAV if prefix == 'd' else _CALDAV}{local}"
        found = answer.find(f".//{tag}")
        if found is None:
            raise _unexpected()
        return _href(found, address)

    def _ask(self, method: str, url: str, body: str, *, depth: int) -> tuple[str, Element]:
        """Send one request. Returns the address that answered, and the answer."""
        content = f'<?xml version="1.0" encoding="utf-8"?>{body}'.encode()
        for _ in range(_MOST_REDIRECTS + 1):
            parts = self._trusted(url)
            left = self._deadline - time.monotonic()
            if left <= 0:
                raise _too_slow()
            kind = HTTPSConnection if parts.scheme == "https" else HTTPConnection
            timeout = min(left, _SILENCE_SECONDS)
            connection = kind(parts.hostname or "", parts.port, timeout=timeout)
            with closing(connection):
                try:
                    headers = {**self._headers, "Depth": str(depth)}
                    connection.request(method, parts.path or "/", content, headers)
                    with connection.getresponse() as response:
                        location = response.getheader("Location")
                        if response.status in {301, 302, 307, 308} and location:
                            url = urljoin(url, location)
                            continue
                        return url, _parsed(self._read(response))
                except TimeoutError:
                    raise _too_slow() from None
                except (OSError, HTTPException):
                    raise PageError(
                        "calendar_unreachable", "iCloud cannot be reached right now."
                    ) from None
        raise _unexpected()

    def _trusted(self, url: str) -> SplitResult:
        """Refuse any address that is not iCloud's, because the password goes along."""
        parts = urlsplit(url)
        start = urlsplit(self._start)
        same = (parts.scheme, parts.netloc) == (start.scheme, start.netloc)
        icloud = parts.scheme == "https" and (parts.hostname or "").endswith(".icloud.com")
        if not (same or icloud):
            raise _unexpected()
        return parts

    def _read(self, response: HTTPResponse) -> bytes:
        if response.status == 401:
            raise PageError(
                "calendar_login_refused",
                "Apple refused the calendar login. Create a new app-specific password and run"
                " `page calendar connect`.",
            )
        if response.status in {403, 404}:
            raise _RefusedError(response.status)
        if response.status != 207:
            raise PageError(
                "calendar_unreachable",
                f"iCloud has a problem right now (status {response.status}).",
            )
        body = bytearray()
        while piece := response.read(64 * 1024):
            body += piece
            if len(body) > _LARGEST_ANSWER:
                raise PageError("calendar_too_large", "The calendar is too large to read.")
            if time.monotonic() > self._deadline:
                raise _too_slow()
        return bytes(body)


def _parsed(body: bytes) -> Element:
    if b"<!DOCTYPE" in body or b"<!ENTITY" in body:
        # Never part of an honest answer, and the way to attack an XML reader.
        raise _unexpected()
    try:
        return fromstring(body)  # noqa: S314 - see above
    except ParseError:
        raise _unexpected() from None


def _href(element: Element, base: str) -> str:
    href = (element.findtext(f"{_DAV}href") or "").strip()
    if not href:
        raise _unexpected()
    return urljoin(base, href)


def _basic(moment: datetime) -> str:
    return moment.astimezone(UTC).strftime("%Y%m%dT%H%M%SZ")


def _escape(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _too_slow() -> PageError:
    return PageError("calendar_slow", "iCloud took too long to answer.")


def _unexpected() -> PageError:
    return PageError("calendar_unexpected", "iCloud sent something unexpected.")
