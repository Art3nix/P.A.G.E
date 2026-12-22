"""Proof that a service runs on fake ports alone: no database, network or real clock."""

from fakes import FakeClock, FakeNotifier
from sample.models import AddGreeting, Greeting
from sample.service import GreetingService


class FakeGreetings:
    def __init__(self) -> None:
        self.saved: list[Greeting] = []

    def save(self, greeting: Greeting) -> None:
        self.saved.append(greeting)

    def all(self) -> list[Greeting]:
        return self.saved


def test_service_runs_with_fake_ports(clock: FakeClock) -> None:
    notifier = FakeNotifier()
    service = GreetingService(FakeGreetings(), clock, notifier)

    greeting = service.add(AddGreeting(name="Ada"))
    service.announce()

    assert greeting.created_at == clock.now()
    assert notifier.sent == ["Hello, Ada"]
