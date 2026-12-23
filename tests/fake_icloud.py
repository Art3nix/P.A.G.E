"""A stand-in for iCloud's calendar server that speaks CalDAV over real HTTP.

It holds invented events, so the tests need no Apple Account. Run `python tests/fake_icloud.py
<data folder>` to see the calendar on the web page without one.
"""

import sys
from base64 import b64encode
from collections.abc import Generator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from email.message import Message
from hashlib import sha256
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from xml.etree.ElementTree import fromstring
from xml.sax.saxutils import escape

ACCOUNT = "owner@example.com"
PASSWORD = "abcd-efgh-ijkl-mnop"  # noqa: S105 - invented

_CALENDAR = "<d:resourcetype><d:collection/><c:calendar/></d:resourcetype>"


def _holds(kind: str) -> str:
    name = "supported-calendar-component-set"
    return f'<c:{name}><c:comp name="{kind}"/></c:{name}>'


class FakeICloud:
    """What the server holds. Tests change it, and read `requests`."""

    def __init__(self) -> None:
        self.url = ""
        self.calendars: dict[str, list[str]] = {"Home & family": [], "Work": []}
        self.requests: list[tuple[str, str, str | None]] = []
        self.home: str | None = None
        """Set this to send clients to another address for the calendars."""
        self.status: dict[str, int] = {}
        """A failure for each path that should fail."""
        self.redirect: dict[str, str] = {}
        self.leaves_out_text = False
        self.read_only: set[str] = set()
        """Names of calendars that are shared with the owner only to look at."""
        self.changed: dict[str, str | None] = {}
        """What clients saved, by path. None if they deleted it."""
        self.answer: bytes | None = None

    def path(self, name: str) -> str:
        return f"/1234/calendars/{list(self.calendars).index(name)}/"

    def objects(self, name: str) -> dict[str, str]:
        """The path and text of each event in a calendar."""
        path = self.path(name)
        events: dict[str, str | None] = {
            f"{path}{index}.ics": text for index, text in enumerate(self.calendars[name])
        }
        events |= {item: text for item, text in self.changed.items() if item.startswith(path)}
        return {item: text for item, text in events.items() if text is not None}

    def change(self, path: str, text: str | None, headers: Message) -> int:
        """Save an event, or delete it without a text. Returns the HTTP status."""
        name = next(name for name in self.calendars if path.startswith(self.path(name)))
        if name in self.read_only:
            return 403
        old = self.objects(name).get(path)
        if headers["If-None-Match"] == "*" and old is not None:
            return 412
        if headers["If-Match"] and (old is None or headers["If-Match"] != version(old)):
            return 412
        self.changed[path] = text
        return 201 if old is None else 204

    def reply(self, method: str, path: str, body: bytes) -> str:
        wanted = fromstring(body)  # noqa: S314 - our own client sent it
        if method == "PROPFIND" and path in {"/", "/moved/"}:
            return _one(
                path,
                "<d:current-user-principal><d:href>/1234/principal/</d:href>"
                "</d:current-user-principal>",
            )
        if method == "PROPFIND" and path == "/1234/principal/":
            home = self.home or f"{self.url}1234/calendars/"
            return _one(path, f"<c:calendar-home-set><d:href>{home}</d:href></c:calendar-home-set>")
        if method == "PROPFIND" and path == "/1234/calendars/":
            return "".join(
                [
                    _one(path, "<d:resourcetype><d:collection/></d:resourcetype>"),
                    _one(
                        "/1234/calendars/inbox/",
                        "<d:resourcetype><c:schedule-inbox/></d:resourcetype>",
                    ),
                    _one(
                        "/1234/calendars/todo/",
                        f"<d:displayname>Reminders</d:displayname>{_CALENDAR}{_holds('VTODO')}",
                    ),
                    *(
                        _one(
                            self.path(name),
                            f"<d:displayname>{escape(name)}</d:displayname>{_CALENDAR}"
                            f"{_holds('VEVENT')}{_rights(name in self.read_only)}",
                        )
                        for name in self.calendars
                    ),
                ]
            )
        name = next(name for name in self.calendars if self.path(name) == path)
        events = self.objects(name)
        if wanted.tag.endswith("calendar-multiget"):
            asked = [item.text or "" for item in wanted.iter("{DAV:}href")]
            return "".join(
                _event(item, events[item]) if item in events else _missing(item) for item in asked
            )
        return "".join(
            _event(item, None if self.leaves_out_text else text) for item, text in events.items()
        )


def _one(path: str, properties: str) -> str:
    return (
        f"<d:response><d:href>{path}</d:href><d:propstat><d:prop>{properties}</d:prop>"
        "<d:status>HTTP/1.1 200 OK</d:status></d:propstat></d:response>"
    )


def _event(path: str, text: str | None) -> str:
    data = "" if text is None else f"<c:calendar-data>{escape(text)}</c:calendar-data>"
    return _one(path, f"<d:getetag>{escape(version(text or ''))}</d:getetag>{data}")


def _missing(path: str) -> str:
    return (
        f"<d:response><d:href>{path}</d:href><d:status>HTTP/1.1 404 Not Found</d:status>"
        "</d:response>"
    )


def _rights(read_only: bool) -> str:
    rights = "<d:read/>" if read_only else "<d:read/><d:write/>"
    return (
        f"<d:current-user-privilege-set><d:privilege>{rights}</d:privilege>"
        "</d:current-user-privilege-set>"
    )


def version(text: str) -> str:
    """Another one for every text, as a server gives it."""
    return f'"{sha256(text.encode()).hexdigest()[:12]}"'


@contextmanager
def running(fake: FakeICloud, port: int = 0) -> Generator[FakeICloud]:
    expected = "Basic " + b64encode(f"{ACCOUNT}:{PASSWORD}".encode()).decode()

    class Handler(BaseHTTPRequestHandler):
        def do_PROPFIND(self) -> None:
            self._answer()

        def do_REPORT(self) -> None:
            self._answer()

        def do_PUT(self) -> None:
            self._answer()

        def do_DELETE(self) -> None:
            self._answer()

        def _answer(self) -> None:
            body = self.rfile.read(int(self.headers["Content-Length"] or 0))
            fake.requests.append((self.command, self.path, self.headers["Depth"]))
            if self.headers["Authorization"] != expected:
                self._send(401, b"")
            elif self.path in fake.redirect:
                self._send(301, b"", fake.redirect[self.path])
            elif self.path in fake.status:
                self._send(fake.status[self.path], b"")
            elif self.command in {"PUT", "DELETE"}:
                text = body.decode() if self.command == "PUT" else None
                self._send(fake.change(self.path, text, self.headers), b"")
            elif fake.answer is not None:
                self._send(207, fake.answer)
            else:
                text = (
                    '<?xml version="1.0" encoding="UTF-8"?><d:multistatus xmlns:d="DAV:"'
                    ' xmlns:c="urn:ietf:params:xml:ns:caldav">'
                    f"{fake.reply(self.command, self.path, body)}</d:multistatus>"
                )
                self._send(207, text.encode())

        def _send(self, status: int, body: bytes, location: str | None = None) -> None:
            self.send_response(status)
            if location is not None:
                self.send_header("Location", location)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format: str, *args: object) -> None:  # noqa: A002
            del format, args

    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    fake.url = f"http://127.0.0.1:{server.server_port}/"
    thread = Thread(target=server.serve_forever, args=(0.01,), daemon=True)
    thread.start()
    try:
        yield fake
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


def event(title: str, start: datetime, length: timedelta, *more: str) -> str:
    """An event as iCloud would send it."""
    begins, ends = (
        f"{moment.astimezone(UTC):%Y%m%dT%H%M%SZ}" for moment in (start, start + length)
    )
    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//Test//EN",
        "BEGIN:VEVENT",
        "UID:1",
        f"DTSTART:{begins}",
        f"DTEND:{ends}",
        f"SUMMARY:{title}",
        *more,
        "END:VEVENT",
        "END:VCALENDAR",
        "",
    ]
    return "\r\n".join(lines)


def demo() -> FakeICloud:
    """Invented events around now, enough to see the page at work."""
    fake = FakeICloud()
    hour = timedelta(hours=1)
    now = datetime.now(UTC).replace(minute=0, second=0, microsecond=0)
    fake.calendars["Home & family"] = [
        event("Dentist", now + 2 * hour, hour, "LOCATION:Main Street 1"),
        event("Running", now + 26 * hour, hour, "RRULE:FREQ=DAILY;INTERVAL=2"),
    ]
    fake.calendars["Work"] = [
        event("Team meeting", now + 4 * hour, hour, "RRULE:FREQ=WEEKLY"),
        event("Project review", now + 50 * hour, 2 * hour, "LOCATION:Room 4"),
    ]
    return fake


if __name__ == "__main__":
    from page.adapters.calendars.icloud import ICloudCalendar

    with running(demo()) as stand_in:
        # The page itself only ever talks to the real iCloud, so fill its database from here.
        from page.app import MODULES
        from page.core.clock import SystemClock
        from page.core.config import Settings
        from page.core.modules import Modules, ModuleSource
        from page.core.runner import ToolRunner
        from page.modules.calendar import register

        folder = Path(sys.argv[1]).absolute()
        provider = ICloudCalendar(folder / "stand-in", stand_in.url)
        provider.connect(ACCOUNT, PASSWORD)
        sources = [
            ModuleSource("calendar", lambda: lambda registry: register(registry, provider))
            if item.name == "calendar"
            else item
            for item in MODULES
        ]
        modules = Modules(Settings(data_dir=folder), SystemClock(), sources)
        modules.migrate()
        ToolRunner(modules).run("calendar_sync", {})
        sys.stdout.write(f"Now run: PAGE_DATA_DIR={folder} page web\n")
