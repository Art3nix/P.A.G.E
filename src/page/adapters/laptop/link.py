"""How the laptop talks to P.A.G.E: it always starts the conversation, and never listens."""

import json
from contextlib import closing
from http.client import HTTPConnection, HTTPException, HTTPSConnection
from urllib.parse import SplitResult, urlsplit

from pydantic import BaseModel, ValidationError

from page.core.errors import PageError
from page.core.ports import LaptopReport, Order, OrderResult

ANSWER_SECONDS = 40
"""Longer than P.A.G.E keeps a question open when there is nothing to do."""
_LONGEST_ANSWER = 64 * 1024
_THIS_COMPUTER = {"127.0.0.1", "localhost", "::1"}


class _Answer(BaseModel):
    order: Order | None


class _Refusal(BaseModel):
    message: str


def checked_address(server: str) -> SplitResult:
    """Take an address apart. Refuses one that would send the key and the screen unprotected."""
    try:
        address = urlsplit(server.strip().rstrip("/"))
        host, _ = address.hostname, address.port
    except ValueError:
        host, address = None, SplitResult("", "", "", "", "")
    if not host or address.scheme not in {"http", "https"} or address.path or address.query:
        raise PageError(
            "address_invalid", "Give the address of P.A.G.E, such as https://page.example"
        )
    if address.scheme == "http" and host not in _THIS_COMPUTER:
        raise PageError(
            "address_unsafe", "The address must start with https://, unless it is this computer."
        )
    return address


class PageLink:
    def __init__(self, server: str, key: str) -> None:
        self._address = checked_address(server)
        self._key = key

    def ask(self, report: LaptopReport) -> Order | None:
        """Say how the laptop is, and wait a while for something to do."""
        try:
            answer = self._post("/api/laptop/orders", report)
            return _Answer.model_validate_json(answer).order
        except ValidationError:
            raise PageError(
                "page_unexpected", "P.A.G.E sent something unexpected. Update both sides."
            ) from None

    def answer(self, result: OrderResult) -> None:
        self._post("/api/laptop/results", result)

    def _post(self, path: str, body: BaseModel) -> bytes:
        secure = self._address.scheme == "https"
        kind = HTTPSConnection if secure else HTTPConnection
        host = self._address.hostname or ""
        # A redirect is not followed, so the key goes nowhere else.
        with closing(kind(host, self._address.port, timeout=ANSWER_SECONDS)) as connection:
            try:
                connection.request(
                    "POST",
                    path,
                    json.dumps(body.model_dump(mode="json")).encode(),
                    {"Content-Type": "application/json", "Authorization": f"Bearer {self._key}"},
                )
                response = connection.getresponse()
                answer = response.read(_LONGEST_ANSWER)
            except (OSError, HTTPException):
                raise PageError("page_unreachable", "P.A.G.E cannot be reached.") from None
        if response.status != 200:
            raise PageError("page_refused", _reason(response.status, answer))
        return answer


def _reason(status: int, answer: bytes) -> str:
    try:
        return f"P.A.G.E says: {_Refusal.model_validate_json(answer).message}"
    except ValidationError:
        return f"Something at that address refused (status {status}). Is it P.A.G.E?"
