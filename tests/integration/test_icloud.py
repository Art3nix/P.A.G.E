"""Reading iCloud, against a stand-in server with invented events."""

import argparse
import stat
from collections.abc import Callable, Generator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from urllib.parse import urlsplit

import pytest
from fake_icloud import ACCOUNT, PASSWORD, FakeICloud, event, running
from fakes import FakeClock, source

from page.adapters.calendars import icloud
from page.adapters.calendars.icloud import LOGIN_NAME, ICloudCalendar
from page.app import MODULES
from page.core.config import Settings
from page.core.errors import PageError
from page.core.instant import InstantRoute
from page.core.modules import Modules, State
from page.core.ports import RemoteCalendar
from page.core.runner import ToolRunner
from page.modules.calendar import register

START = datetime(2030, 1, 1, tzinfo=UTC)
END = datetime(2030, 2, 1, tzinfo=UTC)
DENTIST = event("Dentist & more", datetime(2030, 1, 9, 15, tzinfo=UTC), timedelta(hours=1))


@pytest.fixture
def server() -> Generator[FakeICloud]:
    with running(FakeICloud()) as fake:
        yield fake


@pytest.fixture
def calendar(server: FakeICloud, tmp_path: Path) -> ICloudCalendar:
    calendar = ICloudCalendar(tmp_path / "data", server.url)
    calendar.connect(ACCOUNT, PASSWORD)
    server.requests.clear()
    return calendar


def fails(calendar: ICloudCalendar) -> str:
    with pytest.raises(PageError) as caught:
        calendar.fetch(START, END)
    assert PASSWORD not in caught.value.message
    return caught.value.code


def test_it_finds_every_calendar_and_its_events(
    server: FakeICloud, calendar: ICloudCalendar
) -> None:
    server.calendars["Work"] = [DENTIST]
    found = calendar.fetch(START, END)
    assert [item.name for item in found] == ["Home & family", "Work"]
    assert found[0].objects == ()
    assert "SUMMARY:Dentist & more" in found[1].objects[0].text


def test_reading_changes_nothing(server: FakeICloud, calendar: ICloudCalendar) -> None:
    calendar.fetch(START, END)
    assert {method for method, _, _ in server.requests} == {"PROPFIND", "REPORT"}


def test_it_asks_again_for_events_that_come_without_text(
    server: FakeICloud, calendar: ICloudCalendar
) -> None:
    server.calendars["Work"] = [DENTIST] * 60
    server.leaves_out_text = True
    assert len(calendar.fetch(START, END)[1].objects) == 60


def test_it_follows_a_redirect_but_not_forever(
    server: FakeICloud, calendar: ICloudCalendar
) -> None:
    server.redirect["/"] = "/moved/"
    assert len(calendar.fetch(START, END)) == 2
    server.redirect["/moved/"] = "/moved/"
    assert fails(calendar) == "calendar_unexpected"


def code_of(change: Callable[[], bool]) -> str:
    with pytest.raises(PageError) as caught:
        change()
    return caught.value.code


def test_it_adds_changes_and_deletes_one_event(calendar: ICloudCalendar) -> None:
    address = f"{calendar.fetch(START, END)[1].address}new.ics"
    assert calendar.read(address) is None
    assert calendar.write(address, DENTIST, None)
    assert not calendar.write(address, DENTIST, None)
    first = calendar.read(address)
    assert first is not None
    assert first.text.splitlines() == DENTIST.splitlines()
    assert [item.address for item in calendar.fetch(START, END)[1].objects] == [address]

    moved = DENTIST.replace("20300109", "20300110")
    assert calendar.write(address, moved, first.version)
    assert not calendar.write(address, DENTIST, first.version)
    assert not calendar.delete(address, first.version)
    second = calendar.read(address)
    assert second is not None
    assert "20300110" in second.text
    assert calendar.delete(address, second.version)
    assert not calendar.delete(address, second.version)
    assert calendar.read(address) is None


def test_it_knows_which_calendars_it_may_change(
    server: FakeICloud, calendar: ICloudCalendar
) -> None:
    server.read_only.add("Work")
    home, work = calendar.fetch(START, END)
    assert (home.writable, work.writable) == (True, False)
    assert code_of(lambda: calendar.write(f"{work.address}a.ics", DENTIST, None)) == (
        "calendar_refused"
    )


def test_a_change_without_a_clear_answer_says_so(
    server: FakeICloud, calendar: ICloudCalendar
) -> None:
    address = f"{calendar.fetch(START, END)[0].address}a.ics"
    server.status[urlsplit(address).path] = 503
    assert code_of(lambda: calendar.write(address, DENTIST, None)) == "calendar_unsure"
    server.status[urlsplit(address).path] = 401
    assert code_of(lambda: calendar.write(address, DENTIST, None)) == "calendar_login_refused"
    assert code_of(lambda: calendar.write(address, DENTIST, "")) == "calendar_unexpected"
    elsewhere = "https://icloud.com.example/a.ics"
    assert code_of(lambda: calendar.write(elsewhere, DENTIST, None)) == "calendar_unexpected"


@pytest.mark.parametrize(
    "elsewhere", ["https://icloud.com.example/x/", "http://p01-caldav.icloud.com/x/", "file:///x"]
)
def test_the_password_goes_only_to_icloud(
    server: FakeICloud, calendar: ICloudCalendar, elsewhere: str
) -> None:
    server.home = elsewhere
    assert fails(calendar) == "calendar_unexpected"
    server.home = None
    server.redirect["/"] = elsewhere
    assert fails(calendar) == "calendar_unexpected"


def test_one_refused_calendar_does_not_hide_the_others(
    server: FakeICloud, calendar: ICloudCalendar
) -> None:
    server.calendars["Work"] = [DENTIST]
    server.status[server.path("Home & family")] = 403
    refused, work = calendar.fetch(START, END)
    path = server.path("Home & family").removeprefix("/")
    assert refused == RemoteCalendar(
        "Home & family", (), readable=False, address=f"{server.url}{path}", writable=True
    )
    assert len(work.objects) == 1


def test_problems_get_a_clear_code(server: FakeICloud, calendar: ICloudCalendar) -> None:
    server.status["/"] = 503
    assert fails(calendar) == "calendar_unreachable"
    server.status["/"] = 401
    assert fails(calendar) == "calendar_login_refused"
    server.status.clear()
    for answer in (b"<html>", b"<d/>", b'<!DOCTYPE x [<!ENTITY a "b">]><x>&a;</x>'):
        server.answer = answer
        assert fails(calendar) == "calendar_unexpected"


def test_a_server_that_is_gone_is_unreachable(tmp_path: Path) -> None:
    with running(FakeICloud()) as fake:
        calendar = ICloudCalendar(tmp_path / "data", fake.url)
        calendar.connect(ACCOUNT, PASSWORD)
    assert fails(calendar) == "calendar_unreachable"


def test_there_is_a_time_limit(calendar: ICloudCalendar, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(icloud, "TIME_LIMIT_SECONDS", 0)
    assert fails(calendar) == "calendar_slow"


def test_the_login_is_private_and_saved_only_if_it_works(
    server: FakeICloud, tmp_path: Path
) -> None:
    calendar = ICloudCalendar(tmp_path / "data", server.url)
    assert not calendar.connected
    assert fails(calendar) == "calendar_not_connected"
    with pytest.raises(PageError) as caught:
        calendar.connect(ACCOUNT, "abcd-efgh-ijkl-zzzz")
    assert caught.value.code == "calendar_login_refused"
    assert not calendar.connected
    calendar.connect(f" {ACCOUNT} ", PASSWORD)
    path = tmp_path / "data" / LOGIN_NAME
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert calendar.connected
    path.write_text("damaged", encoding="utf-8")
    assert fails(calendar) == "calendar_login_damaged"
    calendar.disconnect()
    calendar.disconnect()
    assert not calendar.connected


@pytest.mark.parametrize(
    ("account", "password"),
    [(ACCOUNT, "My-main-password-1"), ("owner", PASSWORD), ("a:b@c", PASSWORD)],
)
def test_a_main_password_is_never_sent(
    server: FakeICloud, tmp_path: Path, account: str, password: str
) -> None:
    with pytest.raises(PageError) as caught:
        ICloudCalendar(tmp_path / "data", server.url).connect(account, password)
    assert caught.value.code == "calendar_login_invalid"
    assert password not in caught.value.message
    assert server.requests == []


def test_connecting_from_the_terminal_reads_the_calendar(
    server: FakeICloud, tmp_path: Path, clock: FakeClock, monkeypatch: pytest.MonkeyPatch
) -> None:
    server.calendars["Work"] = [
        event("Dentist", clock.now() + timedelta(hours=1), timedelta(hours=1))
    ]

    def answer(prompt: str) -> str:
        return PASSWORD if "password" in prompt else ACCOUNT

    monkeypatch.setattr("builtins.input", answer)
    monkeypatch.setattr("page.modules.calendar.cli.getpass", answer)
    provider = ICloudCalendar(tmp_path / "data", server.url)
    modules = Modules(
        Settings(data_dir=tmp_path / "data"),
        clock,
        [source("calendar", lambda registry: register(registry, provider))],
    )
    modules.migrate()
    command = modules.command("calendar")
    text = command.run(argparse.Namespace(action="connect"))
    assert text == "Connected. Events: 1. Calendars: Home & family, Work."
    assert command.run(argparse.Namespace(action="sync")).startswith("Events: 1.")
    assert "revoke" in command.run(argparse.Namespace(action="disconnect"))
    assert not provider.connected


def test_its_sentences_do_not_clash_with_other_modules(tmp_path: Path, clock: FakeClock) -> None:
    modules = Modules(Settings(data_dir=tmp_path / "data"), clock, MODULES)
    modules.migrate()
    instant = InstantRoute(modules, ToolRunner(modules))
    assert instant.answer("what's on today").tool == "briefing_now"
    for sentence in instant.examples():
        if "calendar" in sentence and "refresh" not in sentence:
            with pytest.raises(PageError) as caught:
                instant.answer(sentence)
            assert caught.value.code == "calendar_not_connected"


def test_the_installed_calendar_starts_without_a_login(tmp_path: Path, clock: FakeClock) -> None:
    modules = Modules(Settings(data_dir=tmp_path / "data"), clock, MODULES)
    modules.migrate()
    assert next(item for item in modules.all if item.name == "calendar").state is State.ON
    with pytest.raises(PageError) as caught:
        modules.command("calendar").run(argparse.Namespace(action="sync"))
    assert caught.value.code == "calendar_not_connected"
