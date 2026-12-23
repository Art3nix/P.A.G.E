"""The laptop module with a pretended laptop that acts while P.A.G.E waits."""

from collections.abc import Callable
from datetime import timedelta
from pathlib import Path

import pytest
from fakes import FakeClock

from page.core.config import Settings
from page.core.errors import PageError
from page.core.instant import InstantRoute
from page.core.modules import Modules, installed
from page.core.ports import LaptopAction, LaptopReport, Order, OrderKind, OrderResult
from page.core.runner import ApprovalRequiredError, ToolRunner
from page.modules.laptop.repository import SqliteOrders
from page.modules.laptop.service import AWAY_AFTER, LaptopService

REPORT = LaptopReport(
    actions=[
        LaptopAction(name="open the browser", does="browser.exe"),
        LaptopAction(name="shut it down", asks=True, does="shutdown.exe /s"),
    ],
    can_look=True,
    status=["Battery 80%"],
)


class House:
    """P.A.G.E, and what happens on the laptop during each short pause of P.A.G.E's waiting."""

    def __init__(self, folder: Path, clock: FakeClock, monkeypatch: pytest.MonkeyPatch) -> None:
        self.clock = clock
        self.meanwhile: Callable[[], None] = lambda: None
        # The service waits with `time.sleep` unless it is told otherwise.
        monkeypatch.setattr(LaptopService.__init__, "__defaults__", (self._pause,))
        self.modules = Modules(Settings(data_dir=folder), clock, [installed("laptop")])
        self.modules.migrate()
        self.runner = ToolRunner(self.modules)
        self.instant = InstantRoute(self.modules, self.runner)
        assert self.modules.laptop is not None
        self.door = self.modules.laptop

    def _pause(self, seconds: float) -> None:
        self.clock.advance(timedelta(seconds=seconds))
        self.meanwhile()

    def answers(self, text: str, *, worked: bool = True) -> list[Order]:
        """Let the laptop do every order this way, and return the orders it gets."""
        got: list[Order] = []

        def act() -> None:
            order = self.door.take()
            if order is not None:
                got.append(order)
                self.door.finish(OrderResult(id=order.id, worked=worked, text=text))

        self.meanwhile = act
        return got


@pytest.fixture
def house(tmp_path: Path, clock: FakeClock, monkeypatch: pytest.MonkeyPatch) -> House:
    return House(tmp_path, clock, monkeypatch)


def test_nothing_is_there_at_first(house: House) -> None:
    assert "No laptop was ever connected" in house.instant.answer("laptop status").text
    assert house.modules.tiles() == []
    with pytest.raises(PageError, match="not connected"):
        house.runner.run("laptop_run", {"name": "open the browser"})


def test_a_name_runs_on_the_laptop(house: House) -> None:
    house.door.report(REPORT)
    got = house.answers("Here you go.")
    assert house.instant.answer("open the browser").text == "Here you go."
    assert [(order.kind, order.text) for order in got] == [(OrderKind.RUN, "open the browser")]
    assert "asks you first" in house.instant.answer("laptop status").text
    [tile] = house.modules.tiles()
    assert [row.text for row in tile.rows] == ["Battery 80%"]


def test_some_actions_need_approval(house: House) -> None:
    house.door.report(REPORT)
    got = house.answers("Good night.")
    with pytest.raises(PageError, match="approval"):
        house.runner.run("laptop_run", {"name": "shut it down"})
    assert house.instant.answer("shut it down").tool is None
    call = ("laptop_run_with_approval", {"name": "Shut it down"})
    with pytest.raises(ApprovalRequiredError, match=r"shutdown\.exe"):
        house.runner.run(*call)
    assert got == []
    house.runner.run(*call, approved=True)
    assert [order.kind for order in got] == [OrderKind.RUN_APPROVED]


def test_looking_at_the_screen(house: House) -> None:
    house.door.report(REPORT)
    got = house.answers("A recipe for scones.")
    assert house.instant.answer("what's on my screen?").text == "A recipe for scones."
    house.instant.answer("look at my screen and tell me what to bake")
    assert [order.text for order in got] == ["What is on the screen?", "tell me what to bake"]
    assert house.modules.tool("laptop_look").private
    house.door.report(REPORT.model_copy(update={"can_look": False}))
    with pytest.raises(PageError, match="cannot look"):
        house.runner.run("laptop_look", {})


def test_an_order_that_nobody_takes_is_withdrawn(house: House) -> None:
    house.door.report(REPORT)
    with pytest.raises(PageError, match="Nothing was done"):
        house.runner.run("laptop_run", {"name": "open the browser"})
    assert house.door.take() is None


def test_a_failure_and_a_slow_laptop(house: House) -> None:
    house.door.report(REPORT)
    house.answers("The program is missing.", worked=False)
    with pytest.raises(PageError, match=r"Your laptop says: The program is missing\."):
        house.runner.run("laptop_run", {"name": "open the browser"})
    taken: list[Order | None] = []
    house.door.report(REPORT)
    house.meanwhile = lambda: taken.append(house.door.take())
    with pytest.raises(PageError, match="may still finish"):
        house.runner.run("laptop_run", {"name": "open the browser"})
    [order] = [order for order in taken if order is not None]
    # A result that comes too late is dropped.
    house.door.finish(OrderResult(id=order.id, worked=True, text="Late."))
    with house.modules.database.read() as connection:
        assert connection.execute("SELECT count(*) FROM laptop_orders").fetchone()[0] == 0


def test_a_silent_laptop_counts_as_away(house: House) -> None:
    house.door.report(REPORT)
    assert len(house.instant.shortcuts()) == 1
    house.clock.advance(AWAY_AFTER + timedelta(seconds=1))
    assert house.instant.shortcuts() == []
    assert house.instant.answer("laptop status").text == "Your laptop is not connected."
    [tile] = house.modules.tiles()
    assert tile.rows[0].text == "Not connected"


def test_an_old_order_is_never_given_out(house: House) -> None:
    orders = SqliteOrders(house.modules.database.for_module("laptop"))
    orders.add(OrderKind.RUN, "open the browser", house.clock.now())
    house.clock.advance(timedelta(minutes=2))
    assert house.door.take() is None


def test_switched_off_there_is_no_door(house: House) -> None:
    house.modules.switch("laptop", on=False)
    assert house.modules.laptop is None
