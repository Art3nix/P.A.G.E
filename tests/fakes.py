"""Stand-ins for the real ports. No network, no real time."""

from collections.abc import Callable, Sequence
from datetime import UTC, datetime, timedelta

import sample

from page.core.errors import PageError
from page.core.modules import ModuleSource
from page.core.provider import Message, Role, Stop, ToolSpec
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
        self.urgent: list[str] = []
        self.keys: set[str] = set()

    def send(self, text: str, key: str, *, urgent: bool = False) -> None:
        if key not in self.keys:
            self.keys.add(key)
            self.sent.append(text)
            if urgent:
                self.urgent.append(text)


def sample_source() -> ModuleSource:
    return ModuleSource("sample", lambda: sample.register)


def source(name: str, register: Callable[[Registry], None]) -> ModuleSource:
    """A module made of one function."""

    def load() -> Register:
        return register

    return ModuleSource(name, load)


class FakeModel:
    """A model without any service behind it. Gives its replies in turn, then the last one again."""

    def __init__(self, label: str, *replies: Message) -> None:
        self.label = label
        self.replies = list(replies) or [Message(Role.MODEL, "I see.")]
        self.heard: list[Message] = []
        """Every message that ever reached it, with the instructions."""
        self.offered: set[str] = set()
        """The names of all tools that it was ever offered."""
        self.broken = False

    def ask(
        self,
        messages: Sequence[Message],
        tools: Sequence[ToolSpec],
        stop: Stop,
        on_text: Callable[[str], None],
    ) -> Message:
        del stop, on_text
        if self.broken:
            raise PageError("model_unreachable", "It cannot be reached.")
        self.heard.extend(messages)
        self.offered.update(tool.name for tool in tools)
        return self.replies.pop(0) if len(self.replies) > 1 else self.replies[0]
