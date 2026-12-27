"""One module may break in any way without harming the others, or the owner's data."""

import sqlite3
from collections.abc import Callable
from contextlib import closing
from pathlib import Path

import pytest
from fakes import FakeClock, sample_source, source
from pydantic import BaseModel

from page.core.config import Settings
from page.core.doctor import examine
from page.core.errors import PageError
from page.core.instant import InstantRoute
from page.core.modules import Modules, ModuleSource, State
from page.core.registry import (
    Access,
    Command,
    Register,
    Registry,
    Row,
    Shortcut,
    Signal,
    Tile,
    Tool,
)
from page.core.runner import ApprovalRequiredError, ToolRunner

type Load = Callable[..., Modules]


class Nothing(BaseModel):
    pass


@pytest.fixture
def load(tmp_path: Path, clock: FakeClock) -> Load:
    def build(*sources: ModuleSource) -> Modules:
        return Modules(Settings(data_dir=tmp_path / "data"), clock, sources)

    return build


def states(modules: Modules) -> dict[str, State]:
    return {module.name: module.state for module in modules.all}


def tables(modules: Modules) -> set[str]:
    with closing(sqlite3.connect(modules.database.path)) as connection:
        return {row[0] for row in connection.execute("SELECT name FROM sqlite_master")}


def with_sql(folder: Path, *files: str) -> Callable[[Registry], None]:
    """A module that has only migrations."""
    folder.mkdir(exist_ok=True)
    for number, sql in enumerate(files, 1):
        (folder / f"{number:04d}_step.sql").write_text(sql)
    return lambda registry: registry.add_migrations(folder)


def _missing_import() -> Register:
    raise ModuleNotFoundError("private text")


def _crash(_: Registry) -> None:
    raise RuntimeError("private text")


def _exit(_: Registry) -> None:
    raise SystemExit(3)


def _clash(registry: Registry) -> None:
    registry.add_tool(Tool("greeting_add", "Clash.", Access.READ, Nothing, lambda x: x))


def _built_in(registry: Registry) -> None:
    registry.add_command(Command("doctor", "Clash.", lambda _: None, lambda _: ""))


@pytest.mark.parametrize(
    "broken",
    [
        ModuleSource("broken", _missing_import),
        source("broken", _crash),
        source("broken", _exit),
        source("broken", _clash),
        source("broken", _built_in),
        source("bad_name", lambda _: None),
        source("core", lambda _: None),
    ],
)
def test_a_module_that_cannot_start_fails_alone(load: Load, broken: ModuleSource) -> None:
    modules = load(sample_source(), broken)
    results = modules.migrate()
    assert [result.module for result in results if result.error] == [broken.name]
    assert states(modules) == {"sample": State.ON, broken.name: State.FAILED}
    assert ToolRunner(modules).run("greeting_add", {"name": "Ada"})
    failed = [check for check in examine(modules) if not check.ok]
    assert [check.name for check in failed] == [f"module {broken.name}"]
    assert "private text" not in failed[0].detail


def test_a_bad_migration_stops_only_its_own_module(load: Load, tmp_path: Path) -> None:
    broken = with_sql(tmp_path / "sql", "CREATE TABLE broken_a (x TEXT); SELECT nonsense;")
    modules = load(source("broken", broken), sample_source())
    modules.migrate()
    assert states(modules) == {"broken": State.FAILED, "sample": State.ON}
    assert "broken_a" not in tables(modules)


def test_a_module_waits_for_its_own_migration_only(load: Load, tmp_path: Path) -> None:
    load(sample_source()).migrate()
    added = load(sample_source(), source("notes", with_sql(tmp_path / "sql", "SELECT 1;")))
    assert states(added) == {"sample": State.ON, "notes": State.FAILED}
    added.migrate()
    assert states(added) == {"sample": State.ON, "notes": State.ON}


def test_a_crash_in_a_tool_becomes_a_short_error(load: Load) -> None:
    def fail(_: Nothing) -> BaseModel:
        raise RuntimeError("private text")

    def register(registry: Registry) -> None:
        registry.add_tool(Tool("explode", "Fail.", Access.READ, Nothing, fail))

    modules = load(source("bomb", register))
    modules.migrate()
    with pytest.raises(PageError) as caught:
        ToolRunner(modules).run("explode", {})
    assert caught.value.code == "tool_crashed"
    assert "private text" not in caught.value.message


def test_a_risky_tool_runs_only_after_approval(load: Load) -> None:
    wiped: list[str] = []

    def wipe(request: Nothing) -> BaseModel:
        wiped.append("all")
        return request

    def register(registry: Registry) -> None:
        registry.add_tool(
            Tool("wipe", "Wipe.", Access.NEEDS_APPROVAL, Nothing, wipe, lambda _: "Wipes it all")
        )

    modules = load(source("wiper", register))
    modules.migrate()
    runner = ToolRunner(modules)
    with pytest.raises(ApprovalRequiredError) as caught:
        runner.run("wipe", {})
    assert caught.value.message == "Wipes it all"
    assert wiped == []
    runner.run("wipe", {}, approved=True)
    assert wiped == ["all"]


def test_switching_off_keeps_the_data_and_does_not_load_the_code(load: Load) -> None:
    modules = load(sample_source())
    modules.migrate()
    runner = ToolRunner(modules)
    runner.run("greeting_add", {"name": "Ada"})
    assert modules.switch("sample", on=False).state is State.OFF
    with pytest.raises(PageError) as caught:
        runner.run("greeting_add", {"name": "Grace"})
    assert caught.value.code == "tool_unknown"
    assert states(load(ModuleSource("sample", _missing_import))) == {"sample": State.OFF}
    assert modules.switch("sample", on=True).state is State.ON
    runner.run("greeting_add", {"name": "Grace"})
    with modules.database.read() as connection:
        assert connection.execute("SELECT count(*) FROM sample_greetings").fetchone()[0] == 2


def test_a_running_process_notices_a_switch_made_elsewhere(load: Load) -> None:
    running = load(sample_source())
    running.migrate()
    load(sample_source()).switch("sample", on=False)
    running.refresh()
    assert states(running) == {"sample": State.OFF}


def test_a_removed_module_leaves_data_that_the_doctor_mentions(load: Load) -> None:
    load(sample_source()).migrate()
    without = load()
    assert without.leftovers() == ["sample"]
    checks = {check.name: check for check in examine(without)}
    assert checks["leftover data"].ok
    assert "sample" in checks["leftover data"].detail
    assert "sample_greetings" in tables(load(sample_source()))


def test_purge_deletes_one_module_completely(load: Load, tmp_path: Path) -> None:
    sql = (
        "CREATE TABLE notes_a (id INTEGER PRIMARY KEY);\n"
        "CREATE TABLE notes_b (a INTEGER NOT NULL REFERENCES notes_a (id));\n"
        "INSERT INTO notes_a VALUES (1);\nINSERT INTO notes_b VALUES (1);\n"
        "CREATE VIRTUAL TABLE notes_search USING fts5(text);\n"
        "CREATE VIEW notes_view AS SELECT * FROM notes_a;\n"
        "CREATE TRIGGER notes_guard BEFORE DELETE ON notes_a BEGIN DELETE FROM notes_b; END;"
    )
    notes = source("notes", with_sql(tmp_path / "sql", sql))
    modules = load(sample_source(), notes)
    modules.migrate()
    with pytest.raises(PageError) as caught:
        modules.purge("notes")
    assert caught.value.code == "module_in_use"

    modules.switch("notes", on=False)
    modules.purge("notes")
    assert not [name for name in tables(modules) if name.startswith("notes")]
    assert "sample_greetings" in tables(modules)

    assert modules.switch("notes", on=True).state is State.FAILED
    modules.migrate()
    assert states(modules) == {"sample": State.ON, "notes": State.ON}


@pytest.mark.parametrize("name", ["core", "schema", "sqlite", "notes_", "", "never"])
def test_purge_refuses_names_that_are_not_a_modules(load: Load, name: str) -> None:
    modules = load()
    modules.migrate()
    before = tables(modules)
    with pytest.raises(PageError):
        modules.purge(name)
    assert tables(modules) == before


def test_a_damaged_database_does_not_stop_the_doctor(load: Load) -> None:
    modules = load(sample_source())
    modules.migrate()
    modules.database.path.write_bytes(b"not a database" * 500)
    for suffix in ("-wal", "-shm"):
        modules.database.path.with_name(f"page.sqlite3{suffix}").unlink(missing_ok=True)
    damaged = load(sample_source())
    assert states(damaged) == {"sample": State.FAILED}
    assert any(not check.ok for check in examine(damaged))


def test_what_modules_offer_the_dashboard_and_the_chat_fails_alone(load: Load) -> None:
    def good(registry: Registry) -> None:
        registry.add_tool(Tool("good_run", "Run.", Access.READ, Nothing, lambda x: x))
        registry.add_tool(
            Tool(
                "good_burn", "Burn.", Access.NEEDS_APPROVAL, Nothing, lambda x: x, lambda _: "Burn."
            )
        )
        registry.add_tile(lambda: Tile("Good", [Row("Fine")]))
        registry.add_tile(lambda: Tile("Empty", []))
        registry.add_waiting(lambda: [Row("A draft")])
        registry.add_signals(lambda: [Signal("a", "Ice.")])
        registry.add_recall(lambda question, private: f"{question} {private}")
        registry.add_shortcuts(
            lambda: [
                Shortcut("Good Morning", "good_run"),
                Shortcut("burn it", "good_burn"),
                Shortcut("nothing", "good_missing"),
            ],
            lambda _: "Morning.",
        )

    def crash(*_: object) -> list[Signal]:
        raise RuntimeError("private text")

    def bad(registry: Registry) -> None:
        def tile() -> Tile:
            raise RuntimeError("private text")

        def recall(question: str, private: bool) -> str:
            raise RuntimeError(f"{question} {private}")

        def waiting() -> list[Row]:
            raise RuntimeError("private text")

        registry.add_tile(tile)
        registry.add_waiting(waiting)
        registry.add_signals(crash)
        registry.add_recall(recall)

    modules = load(source("bad", bad), source("good", good))
    modules.migrate()
    route = InstantRoute(modules, ToolRunner(modules))
    assert [(tile.title, tile.rows[0].text) for tile in modules.tiles()] == [
        ("Bad", "This could not be read."),
        ("Good", "Fine"),
    ]
    assert [row.text for row in modules.waiting()] == [
        "What bad has for you could not be read.",
        "A draft",
    ]
    assert [signal.key for signal in modules.signals()] == ["good.a"]
    assert modules.recall("tea", private=True) == ["tea True"]
    # A name can never stand for an approval, or for a tool that is not there.
    assert [shortcut.name for shortcut in route.shortcuts()] == ["Good Morning"]
    assert route.answer("good morning!").text == "Morning."
    assert route.answer("burn it").tool is None
