"""Looking at the machine that runs the tests, and starting harmless programs on it."""

import sys
from pathlib import Path

import pytest

from page.adapters.machine.local import LONGEST_END, LocalMachine, LocalStarter
from page.core.errors import PageError
from page.core.ports import GraphicsCard


def test_vitals(tmp_path: Path) -> None:
    vitals = LocalMachine(tmp_path, card_programs=[]).vitals()
    assert 0 <= vitals.processor <= 1
    assert 0 < vitals.memory < 1
    assert vitals.disk_free >= 0
    assert vitals.running_for.total_seconds() >= 0
    assert vitals.cards == ()


def test_a_graphics_card(tmp_path: Path) -> None:
    program = tmp_path / "card"
    program.write_text("#!/bin/sh\necho 'Invented Card, 50, 1000, 4000, 61'\n")
    program.chmod(0o700)
    machine = LocalMachine(tmp_path, card_programs=[str(program)])
    assert machine.vitals().cards == (GraphicsCard("Invented Card", 0.5, 0.25, 61),)
    program.write_text("#!/bin/sh\necho nonsense\n")
    # The first answer is used for a while, and a card that talks nonsense counts as none.
    assert len(machine.vitals().cards) == 1
    assert LocalMachine(tmp_path, card_programs=[str(program)]).vitals().cards == ()


def test_the_end_of_a_file(tmp_path: Path) -> None:
    machine = LocalMachine(tmp_path, card_programs=[])
    log = tmp_path / "log"
    assert machine.file_end(str(log)) is None
    log.write_text("x" * LONGEST_END + "the end")
    end = machine.file_end(str(log))
    assert end is not None
    assert end.text.endswith("the end")
    assert len(end.text) == LONGEST_END


def test_starting_programs(tmp_path: Path) -> None:
    starter = LocalStarter()
    made = tmp_path / "made; touch other"
    code = "import sys, pathlib; pathlib.Path(sys.argv[1]).touch()"
    starter.start([sys.executable, "-c", code, str(made)])
    assert list(tmp_path.iterdir()) == [made]
    with pytest.raises(PageError, match="error 3"):
        starter.start([sys.executable, "-c", "raise SystemExit(3)"])
    with pytest.raises(PageError, match="cannot be started"):
        starter.start([str(tmp_path / "missing")])
