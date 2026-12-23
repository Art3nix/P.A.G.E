"""`page-laptop` and P.A.G.E's web server, talking to each other over a real connection."""

import socket
import sys
import threading
import time
from collections.abc import Generator, Sequence
from io import StringIO
from pathlib import Path

import pytest
import uvicorn
from fake_ollama import MODEL, FakeOllama, Reply, Request, running, text
from PIL import Image, ImageGrab

from page.adapters.laptop.companion import WINDOWS_EXAMPLE, Companion, run, serve
from page.adapters.laptop.link import PageLink, checked_address
from page.adapters.laptop.screen import Screen, take_picture
from page.adapters.machine.local import LocalMachine
from page.adapters.web import server
from page.adapters.web.access import laptop_key, replace_laptop_key, sign_in_key
from page.core.clock import SystemClock
from page.core.config import Settings
from page.core.errors import PageError
from page.core.instant import InstantRoute
from page.core.modules import Modules, installed
from page.core.ports import LaptopReport, Order, OrderKind
from page.core.programs import ActionFile, ActionsInFile
from page.core.router import Router
from page.core.runner import ToolRunner


class Recorder:
    """Starts nothing, and only sees what somebody drew for it."""

    def __init__(self) -> None:
        self.started: list[list[str]] = []

    def start(self, command: Sequence[str]) -> None:
        self.started.append(list(command))

    def look(self, question: str) -> str:
        return f"A teapot. You asked: {question}"


class Place:
    """The server on a free port, and the folder of the laptop."""

    def __init__(self, folder: Path) -> None:
        self.data = folder / "server"
        self.modules = Modules(Settings(data_dir=self.data), SystemClock(), [installed("laptop")])
        self.modules.migrate()
        self.instant = InstantRoute(self.modules, ToolRunner(self.modules))
        self.folder = folder / "laptop"
        self.recorder = Recorder()
        self.actions = ActionsInFile(self.folder, WINDOWS_EXAMPLE)
        self.actions.write_example()
        self.companion = Companion(
            self.actions, self.recorder, LocalMachine(folder, card_programs=[]), self.recorder
        )
        self.url = ""


@pytest.fixture
def place(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Generator[Place]:
    monkeypatch.setattr(server, "LAPTOP_WAITS_SECONDS", 1)
    monkeypatch.setattr(server, "_LOOK_FOR_ORDERS_EVERY", 0.05)
    place = Place(tmp_path)
    router = Router(place.modules.database, place.modules.clock)
    app = server.create_app(place.modules, sign_in_key(place.data), router)
    listener = socket.create_server(("127.0.0.1", 0))
    place.url = f"http://127.0.0.1:{listener.getsockname()[1]}"
    web = uvicorn.Server(uvicorn.Config(app, log_config=None, timeout_graceful_shutdown=1))
    thread = threading.Thread(target=web.run, kwargs={"sockets": [listener]}, daemon=True)
    thread.start()
    yield place
    web.should_exit = True
    thread.join(timeout=10)
    listener.close()


def _wait_until_connected(place: Place) -> None:
    for _ in range(200):
        if place.instant.shortcuts():
            return
        time.sleep(0.05)
    raise AssertionError("the laptop never connected")


def test_orders_go_all_the_way(place: Place) -> None:
    link = PageLink(place.url, laptop_key(place.data))
    said: list[str] = []
    threading.Thread(target=serve, args=(link, place.companion, said.append), daemon=True).start()
    _wait_until_connected(place)
    assert place.instant.answer("open notepad").text == "Here you go."
    assert place.recorder.started == [["cmd.exe", "/c", "start", "", "notepad.exe"]]
    assert "A teapot" in place.instant.answer("what's on my screen").text
    assert said == ["Connected."]


def test_only_the_laptop_key_opens_the_door(place: Place) -> None:
    report = LaptopReport()
    stranger = PageLink(place.url, "an-invented-key-for-tests")
    with pytest.raises(PageError, match="not the key"):
        stranger.ask(report)  # There is no key at all yet.
    key = laptop_key(place.data)
    with pytest.raises(PageError, match="not the key"):
        stranger.ask(report)
    with pytest.raises(PageError, match="not the key"):
        PageLink(place.url, sign_in_key(place.data)).ask(report)
    link = PageLink(place.url, key)
    assert link.ask(report) is None
    replace_laptop_key(place.data)
    with pytest.raises(PageError, match="not the key"):
        link.ask(report)


def test_without_the_module_the_laptop_is_told(place: Place) -> None:
    link = PageLink(place.url, laptop_key(place.data))
    place.modules.switch("laptop", on=False)
    with pytest.raises(PageError, match="module is off"):
        link.ask(LaptopReport())


def test_the_laptop_decides_what_can_start(place: Place) -> None:
    def do(kind: OrderKind, text: str) -> str:
        result = place.companion.do(Order(id=1, kind=kind, text=text))
        return f"{result.worked}: {result.text}"

    assert do(OrderKind.RUN, "format the disk").startswith("False: There is no action")
    assert do(OrderKind.RUN, "shut the laptop down").startswith("False: “shut the laptop down”")
    assert place.recorder.started == []
    assert do(OrderKind.RUN_APPROVED, "Shut the laptop down").startswith("True")
    place.actions.path.write_text("{}", encoding="utf-8")
    assert do(OrderKind.RUN, "open notepad").startswith("False")
    report = place.companion.report()
    assert report.actions == []
    assert "mistake" in report.problem


def test_a_lost_connection_is_tried_again_ever_more_slowly(place: Place) -> None:
    pauses: list[float] = []

    class EnoughError(Exception):
        pass

    def pause(seconds: float) -> None:
        pauses.append(seconds)
        if len(pauses) == 8:
            raise EnoughError

    with socket.create_server(("127.0.0.1", 0)) as free:
        nobody = f"http://127.0.0.1:{free.getsockname()[1]}"
    said: list[str] = []
    with pytest.raises(EnoughError):
        serve(PageLink(nobody, "k"), place.companion, said.append, pause)
    assert pauses == [1, 2, 4, 8, 16, 32, 60, 60]
    assert said == ["P.A.G.E cannot be reached."]


@pytest.mark.parametrize(
    "address",
    ["http://page.example", "page.example", "https://page.example/path", "ftp://x", "http://[x"],
)
def test_unsafe_addresses_are_refused(address: str) -> None:
    with pytest.raises(PageError, match="address"):
        checked_address(address)


def test_setting_it_up(
    place: Place, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    folder = place.folder.parent / "fresh"
    assert run(["check"], folder) == 1
    assert "page-laptop connect" in capsys.readouterr().out
    monkeypatch.setattr(sys, "stdin", StringIO(laptop_key(place.data)))
    assert run(["connect", place.url], folder) == 0
    assert run(["example"], folder) == 0
    assert run(["example"], folder) == 1
    assert run(["check"], folder) == 0
    printed = capsys.readouterr().out
    assert "shut the laptop down (asks first)" in printed
    assert "P.A.G.E answers." in printed
    assert laptop_key(place.data) not in printed


def test_the_example_is_a_valid_list() -> None:
    assert len(ActionFile.model_validate(WINDOWS_EXAMPLE).actions) == 5


def test_no_window_means_no_output(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(sys, "stdout", None)
    assert run(["check"], tmp_path) == 1


def test_a_picture_goes_only_to_the_model_on_this_computer(monkeypatch: pytest.MonkeyPatch) -> None:
    def brain(request: Request) -> Reply:
        del request
        return text("A teapot.")

    with running(FakeOllama(brain)) as fake:
        monkeypatch.setattr("page.adapters.laptop.screen.OLLAMA_HERE", fake.url)
        assert Screen(MODEL, lambda: "cGljdHVyZQ==").look("What is this?") == "A teapot."
        [_, question] = fake.requests[-1]["messages"]
        assert question["images"] == ["cGljdHVyZQ=="]
        assert question["content"] == "What is this?"


def test_a_screen_that_cannot_be_seen(monkeypatch: pytest.MonkeyPatch) -> None:
    def locked() -> Image.Image:
        raise OSError

    monkeypatch.setattr(ImageGrab, "grab", locked)
    with pytest.raises(PageError, match="cannot be seen"):
        take_picture()
    monkeypatch.setattr(ImageGrab, "grab", lambda: Image.new("RGBA", (3200, 1800), "red"))
    assert take_picture().startswith("/9j/")  # How a JPEG file starts in Base64.
