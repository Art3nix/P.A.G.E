"""The logic of the laptop module: hands orders to the owner's laptop and waits for the result.

The laptop may be another computer than the one P.A.G.E runs on. P.A.G.E never connects to it: a
program there, `page-laptop`, asks for orders again and again, does them and sends the result back.
Orders wait in the database, because the web server that talks to the laptop and the Discord bot are
separate programs.

An order is short-lived. If the laptop does not take it within seconds, it is withdrawn, so that a
laptop that wakes up hours later does nothing surprising.
"""

import time
from collections.abc import Callable
from datetime import datetime, timedelta
from typing import Protocol

from page.core.errors import PageError
from page.core.ports import Clock, LaptopAction, LaptopReport, Order, OrderKind, OrderResult
from page.core.registry import Place, Row, Shortcut, Tile
from page.modules.laptop.models import (
    LaptopActionInfo,
    LaptopDone,
    LaptopStatus,
    LastReport,
    LookAtScreen,
    NoInput,
    OrderState,
    RunOnLaptop,
    ScreenSeen,
)

AWAY_AFTER = timedelta(seconds=60)
"""The laptop asks for orders about twice a minute."""
TAKEN_WITHIN = timedelta(seconds=10)
RUN_SECONDS = 30
LOOK_SECONDS = 240
"""A picture takes a small model a while, above all the first time, when it still has to load."""
_LOOK_EVERY = 0.2
_FORGOTTEN_AFTER = timedelta(hours=1)
"""Orders are deleted when they end. One can only be older if P.A.G.E was stopped in between."""


class Orders(Protocol):
    """Where the orders and the laptop's last report are kept."""

    def save_report(self, report: LaptopReport, now: datetime) -> None: ...

    def last_report(self) -> LastReport | None: ...

    def add(self, kind: OrderKind, text: str, now: datetime) -> int: ...

    def take(self, now: datetime, not_before: datetime, forgotten: datetime) -> Order | None: ...

    def finish(self, result: OrderResult) -> None: ...

    def state(self, number: int) -> OrderState | None: ...

    def withdraw(self, number: int) -> bool: ...


class LaptopService:
    """`report`, `take` and `finish` are the laptop's side, and the rest is for the tools."""

    def __init__(
        self, orders: Orders, clock: Clock, pause: Callable[[float], None] = time.sleep
    ) -> None:
        self._orders = orders
        self._clock = clock
        self._pause = pause

    def report(self, report: LaptopReport) -> None:
        self._orders.save_report(report, self._clock.now())

    def take(self) -> Order | None:
        now = self._clock.now()
        return self._orders.take(now, now - TAKEN_WITHIN, now - _FORGOTTEN_AFTER)

    def finish(self, result: OrderResult) -> None:
        """Keep the result until it is picked up. One that nobody waits for any more is dropped."""
        self._orders.finish(result)

    def status(self, request: NoInput) -> LaptopStatus:
        del request
        last = self._orders.last_report()
        if last is None:
            return LaptopStatus(
                connected=False,
                can_look=False,
                status=[],
                actions=[],
                problem="No laptop was ever connected. The runbook says how, under “Laptop”.",
            )
        report = last.report
        return LaptopStatus(
            connected=self._is_recent(last),
            can_look=report.can_look,
            status=report.status,
            actions=[
                LaptopActionInfo(name=action.name, needs_approval=action.asks)
                for action in report.actions
            ],
            problem=report.problem,
        )

    def run(self, request: RunOnLaptop) -> LaptopDone:
        action = self._action(request.name)
        if action.asks:
            raise PageError(
                "laptop_needs_approval",
                f"“{action.name}” needs the owner's approval. Use laptop_run_with_approval.",
            )
        return LaptopDone(text=self._order(OrderKind.RUN, action.name, RUN_SECONDS))

    def run_approved(self, request: RunOnLaptop) -> LaptopDone:
        name = self._action(request.name).name
        return LaptopDone(text=self._order(OrderKind.RUN_APPROVED, name, RUN_SECONDS))

    def describe(self, request: RunOnLaptop) -> str:
        action = self._action(request.name)
        return f"Run “{action.name}” on your laptop: {action.does}"

    def look(self, request: LookAtScreen) -> ScreenSeen:
        if not self._connected().can_look:
            raise PageError(
                "laptop_cannot_look",
                "Your laptop cannot look at its screen yet. The runbook says how, under “Laptop”.",
            )
        return ScreenSeen(text=self._order(OrderKind.LOOK, request.question, LOOK_SECONDS))

    def shortcuts(self) -> list[Shortcut]:
        """The names on the laptop's list, as long as it is connected."""
        last = self._orders.last_report()
        if last is None or not self._is_recent(last):
            return []
        return [
            Shortcut(action.name, "laptop_run", {"name": action.name})
            for action in last.report.actions
            if not action.asks
        ]

    def tile(self) -> Tile:
        last = self._orders.last_report()
        if last is None:
            return Tile("Laptop", [])
        if not self._is_recent(last):
            return Tile("Laptop", [Row("Not connected")], Place.YOU)
        rows = [Row(line) for line in last.report.status]
        if last.report.problem:
            rows.insert(0, Row(last.report.problem, urgent=True))
        return Tile("Laptop", rows or [Row("Connected")], Place.YOU)

    def _is_recent(self, last: LastReport) -> bool:
        return self._clock.now() - last.seen_at <= AWAY_AFTER

    def _connected(self) -> LaptopReport:
        last = self._orders.last_report()
        if last is None or not self._is_recent(last):
            raise PageError("laptop_away", "Your laptop is not connected right now.")
        return last.report

    def _action(self, name: str) -> LaptopAction:
        wanted = name.strip().casefold()
        for action in self._connected().actions:
            if action.name.casefold() == wanted:
                return action
        raise PageError("laptop_action_unknown", f"Your laptop has no action called {name}.")

    def _order(self, kind: OrderKind, text: str, patience: float) -> str:
        """Let the laptop do something and return what it says, or raise PageError.

        `patience` is how many seconds it may take once the laptop has started.
        """
        number = self._orders.add(kind, text, self._clock.now())
        waited = 0.0
        taken = False
        try:
            while waited <= (patience if taken else TAKEN_WITHIN.total_seconds()):
                state = self._orders.state(number)
                if state is None:
                    break
                if state.worked is not None:
                    if state.worked:
                        return state.result
                    raise PageError("laptop_failed", f"Your laptop says: {state.result}")
                if state.taken and not taken:
                    taken, waited = True, 0.0
                self._pause(_LOOK_EVERY)
                waited += _LOOK_EVERY
        finally:
            withdrawn = self._orders.withdraw(number)
        if withdrawn or not taken:
            raise PageError("laptop_away", "Your laptop did not answer. Nothing was done.")
        raise PageError(
            "laptop_slow", "Your laptop took too long. It may still finish, so check first."
        )
