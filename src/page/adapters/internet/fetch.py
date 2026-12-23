"""Fetches public web addresses.

An address can come from a web page or a model, so it is not trusted: only http and https, only the
usual ports, and never a machine in the owner's own network. The check is made on the numeric
address that is then really used, and again after every redirect.
"""

import json
import ssl
import time
from collections.abc import Callable, Mapping
from contextlib import closing
from dataclasses import dataclass
from http.client import HTTPConnection, HTTPException, HTTPResponse, HTTPSConnection
from ipaddress import IPv6Address, ip_address
from socket import IPPROTO_TCP, create_connection, getaddrinfo
from urllib.parse import SplitResult, quote, urljoin, urlsplit

from page.core.errors import PageError

TIME_LIMIT_SECONDS = 20
"""How long one address may take, with all redirects."""
LARGEST_ANSWER = 4 * 1024 * 1024
_SILENCE_SECONDS = 10
_MOST_REDIRECTS = 4
_PORTS = {"http": 80, "https": 443}
_REDIRECTS = {301, 302, 303, 307, 308}

type Finder = Callable[[str, int], list[str]]
"""Turns a host name and a port into numeric addresses."""


@dataclass(frozen=True)
class Answer:
    url: str
    """Where the answer came from in the end."""
    status: int
    content_type: str
    body: bytes


def find_addresses(host: str, port: int) -> list[str]:
    """Ask the system where a host is."""
    return [str(item[4][0]) for item in getaddrinfo(host, port, proto=IPPROTO_TCP)]


class Fetcher:
    def __init__(self, find: Finder = find_addresses, *, only_public: bool = True) -> None:
        """`only_public` is off only in tests, which use a server on this machine."""
        self._find = find
        self._only_public = only_public

    def get(self, url: str) -> Answer:
        """Fetch a page and follow its redirects. The answer has status 200."""
        deadline = time.monotonic() + TIME_LIMIT_SECONDS
        for _ in range(_MOST_REDIRECTS + 1):
            answer, target = self._send("GET", url, None, {}, deadline)
            if target is None:
                if answer.status != 200:
                    raise PageError(
                        "web_refused", f"The website refused the request (status {answer.status})."
                    )
                return answer
            url = urljoin(url, target)
        raise PageError("web_refused", "The website sends every request somewhere else.")

    def post(self, url: str, content: object, headers: Mapping[str, str]) -> Answer:
        """Send JSON to a service. Never follows a redirect, because a key may go along."""
        deadline = time.monotonic() + TIME_LIMIT_SECONDS
        return self._send("POST", url, json.dumps(content).encode(), headers, deadline)[0]

    def _send(
        self,
        method: str,
        url: str,
        content: bytes | None,
        headers: Mapping[str, str],
        deadline: float,
    ) -> tuple[Answer, str | None]:
        parts = self._checked(url)
        try:
            with closing(self._connect(parts, deadline)) as connection:
                target = quote(parts.path or "/", safe="/%:@!$&'()*+,;=~-._")
                if parts.query:
                    target += "?" + quote(parts.query, safe="/%:@!$&'()*+,;=~-._?")
                everything = {
                    "User-Agent": "Mozilla/5.0 (compatible; P.A.G.E)",
                    "Accept-Encoding": "identity",
                    **({"Content-Type": "application/json"} if content is not None else {}),
                    **headers,
                }
                connection.request(method, target, content, everything)
                with connection.getresponse() as response:
                    location = response.getheader("Location")
                    if response.status in _REDIRECTS and location:
                        return Answer(url, response.status, "", b""), location
                    kind = response.getheader("Content-Type", "")
                    body = _read(response, deadline)
                    return Answer(url, response.status, kind, body), None
        except TimeoutError:
            raise _too_slow() from None
        except (OSError, HTTPException, UnicodeError):
            raise PageError("web_unreachable", "The website cannot be reached.") from None

    def _checked(self, url: str) -> SplitResult:
        try:
            parts = urlsplit(url)
            port = parts.port
        except ValueError:
            raise _forbidden() from None
        usual = _PORTS.get(parts.scheme)
        if usual is None or not parts.hostname or parts.username or parts.password:
            raise _forbidden()
        if self._only_public and port not in {None, usual}:
            raise _forbidden()
        return parts

    def _connect(self, parts: SplitResult, deadline: float) -> HTTPConnection:
        """Connect to the very address that was checked, so that it cannot change in between."""
        host, port = parts.hostname or "", parts.port or _PORTS[parts.scheme]
        found = self._find(host, port)
        if self._only_public and not all(map(_is_public, found)):
            raise _forbidden()
        if not found:
            raise OSError
        timeout = _left(deadline)
        opened = create_connection((found[0], port), timeout)
        if parts.scheme == "https":
            connection: HTTPConnection = HTTPSConnection(host, port, timeout=timeout)
            try:
                opened = ssl.create_default_context().wrap_socket(opened, server_hostname=host)
            except BaseException:
                opened.close()
                raise
        else:
            connection = HTTPConnection(host, port, timeout=timeout)
        connection.sock = opened
        return connection


def _is_public(address: str) -> bool:
    found = ip_address(address)
    # An IPv4 address can be dressed up as an IPv6 one.
    inner = found.ipv4_mapped or found.sixtofour if isinstance(found, IPv6Address) else None
    return all(item.is_global and not item.is_multicast for item in (found, inner or found))


def _read(response: HTTPResponse, deadline: float) -> bytes:
    body = bytearray()
    while piece := response.read1(64 * 1024):
        body += piece
        if len(body) > LARGEST_ANSWER:
            raise PageError("web_too_large", "The page is too large to read.")
        _left(deadline)
    return bytes(body)


def _left(deadline: float) -> float:
    left = deadline - time.monotonic()
    if left <= 0:
        raise _too_slow()
    return min(left, _SILENCE_SECONDS)


def _too_slow() -> PageError:
    return PageError("web_slow", "The website took too long to answer.")


def _forbidden() -> PageError:
    return PageError("web_forbidden", "P.A.G.E opens only public web addresses.")
