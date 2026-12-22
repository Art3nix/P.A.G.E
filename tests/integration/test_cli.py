"""The commands as the owner runs them, with the sample module installed."""

import sqlite3
import stat
from contextlib import closing
from pathlib import Path

import pytest
import sample
from fakes import FakeClock

from page.adapters.cli import run


class Page:
    def __init__(self, data_dir: Path, clock: FakeClock) -> None:
        self.data_dir = data_dir
        self.database = data_dir / "page.sqlite3"
        self._clock = clock

    def __call__(self, *arguments: str | Path) -> int:
        return run(
            [str(argument) for argument in arguments],
            {"PAGE_DATA_DIR": str(self.data_dir)},
            self._clock,
            [sample.register],
        )

    def greetings(self) -> list[str]:
        with closing(sqlite3.connect(self.database)) as connection:
            return [row[0] for row in connection.execute("SELECT text FROM sample_greetings")]


@pytest.fixture
def page(tmp_path: Path, clock: FakeClock) -> Page:
    return Page(tmp_path / "live", clock)


def test_doctor_before_and_after_setup(page: Page, capsys: pytest.CaptureFixture[str]) -> None:
    assert page("doctor") == 1
    assert "page migrate" in capsys.readouterr().out
    assert not page.data_dir.exists()

    assert page("migrate") == 0
    assert page("doctor") == 0


def test_doctor_reports_exposed_and_damaged_files(
    page: Page, capsys: pytest.CaptureFixture[str]
) -> None:
    page("migrate")
    page.database.chmod(0o644)
    assert page("doctor") == 1
    assert "chmod 600" in capsys.readouterr().out

    page.database.write_bytes(b"not a database" * 500)
    page.database.chmod(0o600)
    assert page("doctor") == 1
    assert "FAIL  database content" in capsys.readouterr().out


def test_backup_restores_into_an_empty_folder(page: Page, tmp_path: Path, clock: FakeClock) -> None:
    page("migrate")
    page("greet", "Ada")
    # An open connection keeps the latest write in the WAL file, as in real use.
    with closing(sqlite3.connect(page.database)) as other:
        other.execute("SELECT * FROM sample_greetings").fetchall()
        page("greet", "Grace")
        assert page("backup", tmp_path / "backups") == 0
    page("greet", "after the backup")

    [backup] = (tmp_path / "backups").iterdir()
    assert stat.S_IMODE(backup.stat().st_mode) == 0o600

    restored = Page(tmp_path / "restored", clock)
    assert restored("restore", backup) == 0
    assert restored.greetings() == ["Hello, Ada", "Hello, Grace"]
    assert restored("migrate") == 0
    assert restored("doctor") == 0


def test_restore_never_overwrites(page: Page, tmp_path: Path) -> None:
    page("migrate")
    page("backup", tmp_path / "backups")
    page("greet", "Ada")
    [backup] = (tmp_path / "backups").iterdir()
    assert page("restore", backup) == 1
    assert page.greetings() == ["Hello, Ada"]


def test_restore_refuses_bad_files(page: Page, tmp_path: Path) -> None:
    damaged = tmp_path / "damaged"
    damaged.write_bytes(b"garbage" * 1000)
    foreign = tmp_path / "foreign"
    with closing(sqlite3.connect(foreign)) as connection:
        connection.execute("CREATE TABLE other (x)")
        connection.commit()
    for file in (damaged, foreign, tmp_path / "missing"):
        assert page("restore", file) == 1
    assert not page.data_dir.exists() or not list(page.data_dir.iterdir())


def test_two_backups_at_the_same_moment_do_not_overwrite(page: Page, tmp_path: Path) -> None:
    page("migrate")
    assert page("backup", tmp_path / "backups") == 0
    assert page("backup", tmp_path / "backups") == 1
    assert len(list((tmp_path / "backups").iterdir())) == 1


def test_errors_are_short_and_have_no_stack_trace(
    page: Page, capsys: pytest.CaptureFixture[str]
) -> None:
    assert page("greet", "a private name") == 1
    output = capsys.readouterr()
    assert "Error: There is no database yet" in output.err
    assert "Traceback" not in output.err
    assert "a private name" not in output.err


def test_bad_settings_are_reported(capsys: pytest.CaptureFixture[str]) -> None:
    assert run(["doctor"], {"PAGE_TIMEZONE": "nowhere"}) == 1
    assert "PAGE_TIMEZONE" in capsys.readouterr().err
