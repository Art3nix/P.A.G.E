"""Stand-ins for the real ports. No network, no real time."""

from collections.abc import Callable
from datetime import UTC, datetime, timedelta

import sample

from page.core.modules import ModuleSource
from page.core.registry import Register, Registry


class FakeClock:
    def __init__(self, start: datetime = datetime(2030, 1, 1, 12, tzinfo=UTC)) -> None:
        self.current = start

    def now(self) -> datetime:
        return self.current

    def advance(self, amount: timedelta) -> None:
        self.current += amount


class FakeNotifier:
    def __init__(self) -> None:
        self.sent: list[str] = []
        self.keys: set[str] = set()

    def send(self, text: str, key: str) -> None:
        if key not in self.keys:
            self.keys.add(key)
            self.sent.append(text)


def sample_source() -> ModuleSource:
    return ModuleSource("sample", lambda: sample.register)


def source(name: str, register: Callable[[Registry], None]) -> ModuleSource:
    """A module made of one function."""

    def load() -> Register:
        return register

    return ModuleSource(name, load)
