from typing import Protocol

from page.core.ports import Clock, Notifier
from sample.models import AddGreeting, Greeting


class Greetings(Protocol):
    def save(self, greeting: Greeting) -> None: ...

    def all(self) -> list[Greeting]: ...


class GreetingService:
    def __init__(self, greetings: Greetings, clock: Clock, notifier: Notifier) -> None:
        self._greetings = greetings
        self._clock = clock
        self._notifier = notifier

    def add(self, request: AddGreeting) -> Greeting:
        greeting = Greeting(text=f"Hello, {request.name}", created_at=self._clock.now())
        self._greetings.save(greeting)
        return greeting

    def announce(self) -> None:
        for greeting in self._greetings.all():
            self._notifier.send(greeting.text, greeting.created_at.isoformat())
