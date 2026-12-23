"""The focus module through its tools, on a real database and a clock that the tests move."""

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fakes import FakeClock

from page.core.config import Settings
from page.core.errors import PageError
from page.core.instant import InstantRoute
from page.core.modules import Modules, installed
from page.core.runner import ApprovalRequiredError, ToolRunner
from page.modules.focus.models import FocusStatus, FocusToday, SessionView, Status


class Focus:
    def __init__(self, folder: Path, clock: FakeClock, timezone: str = "UTC") -> None:
        self.clock = clock
        self.modules = Modules(
            Settings(data_dir=folder, timezone=timezone), clock, [installed("focus")]
        )
        self.modules.migrate()
        self.runner = ToolRunner(self.modules)
        self.instant = InstantRoute(self.modules, self.runner)

    def do(self, action: str, **arguments: object) -> SessionView:
        result = self.runner.run(f"focus_{action}", arguments)
        assert isinstance(result, SessionView)
        return result

    def open(self) -> SessionView | None:
        result = self.runner.run("focus_status", {})
        assert isinstance(result, FocusStatus)
        return result.session

    def today(self) -> FocusToday:
        result = self.runner.run("focus_today", {})
        assert isinstance(result, FocusToday)
        return result

    def wait(self, minutes: float) -> None:
        self.clock.advance(timedelta(minutes=minutes))


@pytest.fixture
def focus(tmp_path: Path, clock: FakeClock) -> Focus:
    return Focus(tmp_path, clock)


def test_pauses_do_not_count_as_work(focus: Focus) -> None:
    focus.do("start", task=" report ", minutes=25)
    focus.wait(10)
    assert focus.do("pause").remaining_seconds == 15 * 60
    focus.wait(60)
    focus.do("resume")
    focus.wait(5)
    session = focus.do("finish")
    assert (session.task, session.status) == ("report", Status.FINISHED)
    assert session.worked_seconds == 15 * 60
    assert focus.open() is None


def test_a_session_ends_on_time_even_if_nobody_looks(focus: Focus) -> None:
    started = focus.do("start", minutes=25)
    focus.wait(300)
    assert focus.open() is None
    [session] = focus.today().sessions
    assert session.status is Status.FINISHED
    assert session.finished_at == started.started_at + timedelta(minutes=25)
    assert focus.do("start", minutes=5).status is Status.RUNNING
    assert focus.today().worked_seconds == 25 * 60


def test_only_one_session_can_be_open(focus: Focus) -> None:
    focus.do("start")
    with pytest.raises(PageError) as caught:
        focus.do("start")
    assert caught.value.code == "focus_already_running"


def test_every_change_is_safe_to_repeat(focus: Focus) -> None:
    first = focus.do("start", request_key="a")
    assert focus.do("start", request_key="a").id == first.id
    focus.wait(1)
    for action in ("pause", "resume", "finish"):
        once = focus.do(action, session_id=first.id)
        assert focus.do(action, session_id=first.id) == once
    assert focus.do("start", request_key="a").status is Status.FINISHED
    assert len(focus.today().sessions) == 1


@pytest.mark.parametrize("action", ["pause", "resume", "finish"])
def test_nothing_to_change_gives_a_clear_error(focus: Focus, action: str) -> None:
    with pytest.raises(PageError) as caught:
        focus.do(action)
    assert caught.value.code == "focus_none"


@pytest.mark.parametrize("arguments", [{"minutes": 0}, {"minutes": 181}, {"task": "x" * 201}])
def test_limits_are_checked(focus: Focus, arguments: dict[str, object]) -> None:
    with pytest.raises(PageError) as caught:
        focus.do("start", **arguments)
    assert caught.value.code == "input_invalid"


def test_a_clock_set_back_takes_no_time_away(focus: Focus) -> None:
    focus.do("start", minutes=25)
    focus.wait(-120)
    session = focus.open()
    assert session is not None
    assert session.worked_seconds == 0


def test_deleting_says_what_and_needs_approval(focus: Focus) -> None:
    session = focus.do("start", task="report")
    with pytest.raises(ApprovalRequiredError) as caught:
        focus.runner.run("focus_delete", {"session_id": session.id})
    assert "“report”" in caught.value.message
    assert len(focus.today().sessions) == 1
    for _ in range(2):
        focus.runner.run("focus_delete", {"session_id": session.id}, approved=True)
    assert focus.today().sessions == []


def test_today_follows_the_configured_time_zone(tmp_path: Path) -> None:
    # In New York, 10 March 2030 is 23 hours long: from 05:00 UTC until 04:00 UTC the next day.
    clock = FakeClock(datetime(2030, 3, 10, 4, 50, tzinfo=UTC))
    focus = Focus(tmp_path, clock, "America/New_York")
    for moment in ((10, 4, 50), (10, 5, 10), (11, 3, 50), (11, 4, 10)):
        clock.current = datetime(2030, 3, *moment, tzinfo=UTC)
        focus.do("start", minutes=1)
        focus.wait(1)
        if moment == (11, 3, 50):
            assert len(focus.today().sessions) == 2
    assert len(focus.today().sessions) == 1


@pytest.mark.parametrize(
    ("sentence", "task", "minutes"),
    [
        ("focus on the report for 25 minutes", "the report", 25),
        ("Focus on the report.", "the report", 50),
        ("please start a focus session", "", 50),
        ("start a 25 minute timer", "", 25),
        ("start a twenty five minute timer on tea", "tea", 25),
        ("start focus for 10 minutes on tea for two", "tea for two", 10),
        ("begin a new timer for 1 minute", "", 1),
    ],
)
def test_typed_sentences_start_a_session(
    focus: Focus, sentence: str, task: str, minutes: int
) -> None:
    assert focus.instant.answer(sentence).tool == "focus_start"
    session = focus.open()
    assert session is not None
    assert (session.task, session.planned_seconds) == (task, minutes * 60)


def test_a_whole_session_by_typing(focus: Focus) -> None:
    def say(sentence: str) -> str:
        return focus.instant.answer(sentence).text

    assert say("focus on tea for 25 minutes") == "Focusing on tea for 25 minutes."
    focus.wait(10)
    assert say("How much time is left?") == "15 minutes left on tea."
    assert say("pause") == "Paused with 15 minutes left."
    assert say("what's the timer status") == "15 minutes left on tea, paused."
    assert say("resume the timer") == "Going again, with 15 minutes left."
    assert say("stop the timer") == "Finished after 10 minutes."
    assert say("how much did I focus today?") == "10 minutes today, in 1 session."


@pytest.mark.parametrize(
    "sentence",
    [
        "don't start a focus session",
        "should I start a focus session",
        "I could not focus on the report for 25 minutes",
        "stop",
        "tell me about focus timers",
        "delete my focus sessions",
        "",
    ],
)
def test_anything_else_does_nothing(focus: Focus, sentence: str) -> None:
    assert focus.instant.answer(sentence).tool is None
    assert focus.today().sessions == []


def test_a_retried_sentence_runs_once(focus: Focus) -> None:
    for _ in range(2):
        assert focus.instant.answer("focus on tea", "key-1").tool == "focus_start"
    assert len(focus.today().sessions) == 1


def test_an_impossible_length_is_explained(focus: Focus) -> None:
    with pytest.raises(PageError) as caught:
        focus.instant.answer("focus on tea for 500 minutes")
    assert "180" in caught.value.message


def test_the_dashboard_shows_the_open_timer(focus: Focus) -> None:
    assert focus.modules.tiles() == []
    focus.do("start", task="report", minutes=20)
    focus.wait(5)
    [tile] = focus.modules.tiles()
    [row] = tile.rows
    assert (row.text, row.value, row.progress) == ("report", "15 min", 0.25)
    assert row.button is not None
    focus.runner.run(row.button.tool, row.button.input)
    assert focus.modules.tiles() == []
