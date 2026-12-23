"""The actions module with a starter that only writes down what it would start."""

import json
from argparse import ArgumentParser
from collections.abc import Sequence
from pathlib import Path

import pytest
from fakes import FakeClock

from page.core.config import Settings
from page.core.errors import PageError
from page.core.instant import InstantRoute
from page.core.modules import Modules, ModuleSource
from page.core.registry import Register, Registry
from page.core.runner import ApprovalRequiredError, ToolRunner
from page.modules.actions import register
from page.modules.actions.repository import EXAMPLE


class Desk:
    def __init__(self, folder: Path, clock: FakeClock) -> None:
        self.file = folder / "actions.json"
        self.started: list[list[str]] = []

        def load() -> Register:
            def with_fake(registry: Registry) -> None:
                register(registry, self)

            return with_fake

        self.modules = Modules(Settings(data_dir=folder), clock, [ModuleSource("actions", load)])
        self.modules.migrate()
        self.runner = ToolRunner(self.modules)
        self.instant = InstantRoute(self.modules, self.runner)

    def start(self, command: Sequence[str]) -> None:
        self.started.append(list(command))

    def write(self, content: object) -> None:
        self.file.write_text(json.dumps(content), encoding="utf-8")
        self.file.chmod(0o600)


@pytest.fixture
def desk(tmp_path: Path, clock: FakeClock) -> Desk:
    desk = Desk(tmp_path, clock)
    desk.write(EXAMPLE)
    return desk


def test_a_name_starts_exactly_what_the_owner_wrote(desk: Desk) -> None:
    for sentence in ("lock the laptop", "Please lock the laptop.", "run lock the laptop"):
        assert desk.instant.answer(sentence).text == "Locked."
    assert desk.started == [EXAMPLE["actions"][0]["run"]] * 3
    assert [item.name for item in desk.instant.shortcuts()] == ["lock the laptop", "mute the sound"]


def test_some_need_approval(desk: Desk) -> None:
    assert desk.instant.answer("sleep the laptop").tool is None
    with pytest.raises(PageError, match="needs the owner's approval"):
        desk.runner.run("actions_run", {"name": "sleep the laptop"})
    call = ("actions_run_with_approval", {"name": "Sleep the laptop"})
    with pytest.raises(ApprovalRequiredError, match="SetSuspendState"):
        desk.runner.run(*call)
    assert desk.started == []
    desk.runner.run(*call, approved=True)
    assert len(desk.started) == 1


def test_nothing_outside_the_list_can_be_started(desk: Desk) -> None:
    with pytest.raises(PageError, match="no action"):
        desk.runner.run("actions_run", {"name": "format the disk"})
    with pytest.raises(PageError):
        desk.runner.run("actions_run", {"name": "lock the laptop", "arguments": ["x"]})


def test_a_file_that_is_wrong_starts_nothing(desk: Desk) -> None:
    desk.write({"actions": [{"name": "x y", "run": "rm"}]})
    with pytest.raises(PageError, match=r"actions\.0\.run"):
        desk.runner.run("actions_list", {})
    assert desk.instant.shortcuts() == []
    desk.write(EXAMPLE)
    desk.file.chmod(0o666)
    with pytest.raises(PageError, match="chmod"):
        desk.runner.run("actions_list", {})
    desk.file.unlink()
    assert "Nothing yet" in desk.instant.answer("show my actions").text


def test_the_command(desk: Desk) -> None:
    command = desk.modules.command("actions")
    parser = ArgumentParser()
    command.configure(parser)
    with pytest.raises(PageError, match="exists"):
        command.run(parser.parse_args(["example"]))
    desk.file.unlink()
    command.run(parser.parse_args(["example"]))
    assert desk.file.stat().st_mode & 0o777 == 0o600
    assert "sleep the laptop (asks first)" in command.run(parser.parse_args(["check"]))
