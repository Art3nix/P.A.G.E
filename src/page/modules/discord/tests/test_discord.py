"""The call tools with a stand-in for the bot."""

from pathlib import Path

import pytest
from fakes import FakeClock, source

from page.core.config import Settings
from page.core.errors import PageError
from page.core.instant import InstantRoute
from page.core.modules import Modules, installed
from page.core.runner import ToolRunner
from page.modules.discord import register


class FakeCall:
    def __init__(self) -> None:
        self.current: str | None = None

    def join(self) -> str:
        self.current = "Lounge"
        return self.current

    def leave(self) -> None:
        self.current = None

    def channel(self) -> str | None:
        return self.current


def load(folder: Path, clock: FakeClock, call: FakeCall | None, room: int = 0) -> Modules:
    with_call = source("discord", lambda registry: register(registry, call))
    sources = [with_call if call else installed("discord")]
    modules = Modules(Settings(data_dir=folder, discord_call_room_id=room), clock, sources)
    modules.migrate()
    return modules


def route(folder: Path, clock: FakeClock, call: FakeCall | None) -> InstantRoute:
    modules = load(folder, clock, call)
    return InstantRoute(modules, ToolRunner(modules))


def test_joining_and_leaving(tmp_path: Path, clock: FakeClock) -> None:
    call = FakeCall()
    instant = route(tmp_path, clock, call)
    for sentence in ("join me", "Come and join us!", "come to voice", "join the voice channel"):
        assert instant.answer(sentence).text == "I'm in Lounge. Go ahead, I'm listening."
        assert call.current == "Lounge"
        assert instant.answer("leave").text == "I left the call."
        assert call.current is None
    with pytest.raises(PageError, match="not in a call"):
        instant.answer("hang up")


def test_other_sentences_are_left_alone(tmp_path: Path, clock: FakeClock) -> None:
    instant = route(tmp_path, clock, FakeCall())
    for sentence in ("should I leave my job", "join the army", "leave a note"):
        assert instant.answer(sentence).tool is None


def test_the_web_page_cannot_join(tmp_path: Path, clock: FakeClock) -> None:
    with pytest.raises(PageError, match="on Discord"):
        route(tmp_path, clock, None).answer("join me")


def test_call_me_works_from_anywhere(tmp_path: Path, clock: FakeClock) -> None:
    modules = load(tmp_path, clock, None, room=1)
    instant = InstantRoute(modules, ToolRunner(modules))
    for sentence in ("call me", "Ring me now!", "give me a call on discord"):
        assert instant.answer(sentence).text == "I'm calling you on Discord."
    # Asked several times within a minute, it is one call.
    [notice] = modules.outbox.undelivered("discord")
    assert notice.urgent
    assert instant.answer("call me a taxi").tool is None


def test_call_me_needs_a_room(tmp_path: Path, clock: FakeClock) -> None:
    with pytest.raises(PageError, match="no call room"):
        route(tmp_path, clock, None).answer("call me")
