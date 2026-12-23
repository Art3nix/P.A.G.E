"""Sends a question to a model service and reads the answer line by line, as it is written."""

import json
import time
from collections.abc import Callable, Generator, Mapping
from contextlib import closing
from dataclasses import dataclass, field
from http.client import HTTPConnection, HTTPException, HTTPResponse, HTTPSConnection
from socket import SHUT_RDWR, socket
from urllib.parse import urlsplit

from page.core.errors import PageError
from page.core.provider import Stop

CONNECT_SECONDS = 5
TIME_LIMIT_SECONDS = 600
LONGEST_LINE = 1024 * 1024


@dataclass(frozen=True)
class Service:
    """Where a model service is, and how to speak about it."""

    name: str
    url: str
    refusal: Callable[[int, bytes], PageError]
    """Turns the status and the body of a refused request into an error."""
    headers: Mapping[str, str] = field(default_factory=dict[str, str], repr=False)

    def get(self, path: str) -> bytes:
        """Fetch something small."""
        with closing(self._connection()) as connection:
            try:
                connection.request("GET", path, headers=dict(self.headers))
                with self._checked(connection.getresponse()) as response:
                    return response.read(LONGEST_LINE)
            except (OSError, HTTPException):
                raise self._unreachable() from None

    def lines(self, path: str, request: object, stop: Stop, silence: float) -> Generator[bytes]:
        """Send JSON and yield the lines of the answer. Ends early after a stop.

        `silence` is how many seconds the service may send nothing. Close the generator if you stop
        reading before the end.
        """
        deadline = time.monotonic() + TIME_LIMIT_SECONDS
        with closing(self._connection()) as connection:
            try:
                connection.connect()
                opened: socket = connection.sock
                opened.settimeout(silence)
                stop.on_request(lambda: _hang_up(opened))
                headers = {"Content-Type": "application/json", **self.headers}
                connection.request("POST", path, json.dumps(request).encode(), headers)
                with self._checked(connection.getresponse()) as response:
                    while (line := response.readline(LONGEST_LINE)) and not stop.requested:
                        if time.monotonic() > deadline:
                            raise _slow()
                        yield line
            except TimeoutError:
                raise _slow() from None
            except (OSError, HTTPException):
                if not stop.requested:
                    raise self._unreachable() from None

    def unexpected(self) -> PageError:
        return PageError("model_failed", f"{self.name} sent something unexpected.")

    def cut_off(self) -> PageError:
        return PageError("model_failed", f"{self.name} stopped in the middle of the answer.")

    def _connection(self) -> HTTPConnection:
        address = urlsplit(self.url)
        kind = HTTPSConnection if address.scheme == "https" else HTTPConnection
        return kind(address.hostname or "", address.port, timeout=CONNECT_SECONDS)

    def _checked(self, response: HTTPResponse) -> HTTPResponse:
        if response.status != 200:
            with response:
                raise self.refusal(response.status, response.read(LONGEST_LINE))
        return response

    def _unreachable(self) -> PageError:
        return PageError("model_unreachable", f"{self.name} cannot be reached.")


def _slow() -> PageError:
    return PageError("model_slow", "The model took too long.")


def _hang_up(opened: socket) -> None:
    """Wake a thread that waits for the model. The service then stops working on the answer too."""
    try:
        opened.shutdown(SHUT_RDWR)
    except OSError:
        return  # It was closed already.
