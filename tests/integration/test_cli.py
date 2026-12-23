"""The commands as the owner runs them, with the sample module installed."""

import io
import re
import sqlite3
import stat
from contextlib import closing
from pathlib import Path

import pytest
from fakes import FakeClock, sample_source, source

from page.adapters.cli import run
from page.adapters.internet.web import read_search_key
from page.app import MODULES
from page.core.modules import BUILT_IN_COMMANDS
from page.core.registry import Registry


class Page:
    def __init__(self, data_dir: Path, clock: FakeClock) -> None:
        self.data_dir = data_dir
        self.database = data_dir / "page.sqlite3"
        self._clock = clock
        self.sources = [sample_source()]

    def __call__(self, *arguments: str | Path) -> int:
        return run(
            [str(argument) for argument in arguments],
            {"PAGE_DATA_DIR": str(self.data_dir)},
            self._clock,
            self.sources,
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


def _broken(_: Registry) -> None:
    raise RuntimeError


def test_a_broken_module_does_not_stop_the_commands(
    page: Page, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    page.sources = [source("broken", _broken), sample_source()]
    assert page("migrate") == 1
    assert "broken: broken cannot start (RuntimeError)" in capsys.readouterr().err
    assert page("greet", "Ada") == 0
    assert page("backup", tmp_path / "backups") == 0
    assert page("doctor") == 1
    assert page("module", "off", "broken") == 0
    assert page("doctor") == 0
    assert page("migrate") == 0


def test_purge_makes_a_backup_and_asks_first(
    page: Page, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    page("migrate")
    page("greet", "Ada")
    purge = ("module", "purge", "sample", "--backup", tmp_path / "backups")
    monkeypatch.setattr("sys.stdin", io.StringIO("sample\n"))
    assert page(*purge) == 1  # Still switched on.
    page("module", "off", "sample")
    monkeypatch.setattr("sys.stdin", io.StringIO("yes\n"))
    assert page(*purge) == 1
    assert page.greetings() == ["Hello, Ada"]

    monkeypatch.setattr("sys.stdin", io.StringIO("sample\n"))
    assert page(*purge) == 0
    with pytest.raises(sqlite3.OperationalError):
        page.greetings()
    [backup] = (tmp_path / "backups").iterdir()
    restored = Page(tmp_path / "restored", FakeClock())
    restored("restore", backup)
    assert restored.greetings() == ["Hello, Ada"]


def test_every_built_in_command_is_reserved(page: Page, capsys: pytest.CaptureFixture[str]) -> None:
    page.sources = []
    with pytest.raises(SystemExit):
        page("--help")
    listed = re.findall(r"^    ([a-z-]+)[ \n]", capsys.readouterr().out, re.MULTILINE)
    assert set(listed) == BUILT_IN_COMMANDS


def test_the_sign_in_key_is_private_and_can_be_replaced(
    page: Page, capsys: pytest.CaptureFixture[str]
) -> None:
    page("key")
    first = capsys.readouterr()
    page("key")
    assert capsys.readouterr().out == first.out
    page("key", "--new")
    assert capsys.readouterr().out != first.out
    assert stat.S_IMODE((page.data_dir / "web-key").stat().st_mode) == 0o600
    assert first.out.strip() not in first.err


def test_a_sentence_from_the_terminal(page: Page, capsys: pytest.CaptureFixture[str]) -> None:
    page.sources = list(MODULES)
    page("migrate")
    assert page("say", "focus on tea", "for 5 minutes") == 0
    assert "Focusing on tea for 5 minutes." in capsys.readouterr().out
    assert page("say", "sing a song") == 1
    assert "no model is set up" in capsys.readouterr().out


def test_what_it_knows_of_the_owner_can_be_seen_and_deleted(
    page: Page, capsys: pytest.CaptureFixture[str]
) -> None:
    page("migrate")
    assert page("owner") == 0
    assert "every voice counts" in capsys.readouterr().out
    prints = page.data_dir / "owner-prints.json"
    prints.write_text('{"voice": [1.0], "faces": []}')
    prints.chmod(0o600)
    page("owner")
    assert "voice  known" in capsys.readouterr().out
    assert page("backup", page.data_dir.parent / "copies") == 0
    assert not list((page.data_dir.parent / "copies").rglob("*prints*"))
    assert page("owner", "--forget") == 0
    assert not prints.exists()


def test_the_search_key_is_stored_out_of_sight(
    page: Page, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    key = "-".join(["invented"] * 3)
    monkeypatch.setattr("sys.stdin", io.StringIO(f"{key}\n"))
    page("migrate")
    assert page("search-key") == 0
    file = page.data_dir / "search-key"
    assert stat.S_IMODE(file.stat().st_mode) == 0o600
    assert read_search_key(page.data_dir) == key
    assert key not in "".join(capsys.readouterr())
