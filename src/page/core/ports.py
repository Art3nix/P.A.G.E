"""Interfaces that services depend on. Adapters and tests provide the implementations."""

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
