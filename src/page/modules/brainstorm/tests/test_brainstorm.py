"""Brainstorming through its tools and sentences, on a real database."""

from datetime import timedelta
from pathlib import Path

import pytest
from fakes import FakeClock

from page.core.config import Settings
from page.core.errors import PageError
from page.core.instant import InstantRoute
from page.core.modules import Modules, installed
from page.core.registry import Guidance
from page.core.runner import ApprovalRequiredError, ToolRunner
from page.modules.brainstorm.models import HIDDEN, SessionList, SessionView


class Brainstorms:
    def __init__(self, folder: Path, clock: FakeClock) -> None:
        self.modules = Modules(Settings(data_dir=folder), clock, [installed("brainstorm")])
        self.modules.migrate()
        self.runner = ToolRunner(self.modules)
        self.instant = InstantRoute(self.modules, self.runner)

    def do(self, action: str, **arguments: object) -> SessionView:
        result = self.runner.run(f"brainstorm_{action}", arguments)
        assert isinstance(result, SessionView)
        return result

    def all(self, **arguments: object) -> list[SessionView]:
        result = self.runner.run("brainstorm_list", arguments)
        assert isinstance(result, SessionList)
        return result.sessions

    def guidance(self) -> Guidance | None:
        return next(iter(self.modules.guidance()), None)


@pytest.fixture
def brainstorms(tmp_path: Path, clock: FakeClock) -> Brainstorms:
    return Brainstorms(tmp_path, clock)


def test_a_session_changes_how_the_model_behaves(brainstorms: Brainstorms) -> None:
    assert brainstorms.guidance() is None
    reply = brainstorms.instant.answer("let's brainstorm about a tea club")
    assert reply.text.startswith("Brainstorming session 1: a tea club. What do you have so far")
    guidance = brainstorms.guidance()
    assert guidance is not None
    assert (guidance.strong, guidance.private) == (True, False)
    assert "The topic is: a tea club" in guidance.text
    assert "Notes so far" not in guidance.text


def test_a_session_goes_on_days_later(brainstorms: Brainstorms, clock: FakeClock) -> None:
    brainstorms.do("start", topic="tea club")
    brainstorms.do("note", text="People want cake.", request_key="a")
    brainstorms.do("note", text="People want cake.", request_key="a")
    finished = brainstorms.do("finish", summary="Small and weekly.")
    assert (finished.active, finished.notes) == (False, 2)
    assert brainstorms.guidance() is None

    clock.advance(timedelta(days=4))
    assert "1. tea club (2030-01-01, 2 notes)" in (
        brainstorms.instant.answer("show my brainstorming sessions").text
    )
    brainstorms.instant.answer("continue session 1")
    guidance = brainstorms.guidance()
    assert guidance is not None
    assert "- People want cake.\n- Summary: Small and weekly." in guidance.text


def test_a_forgotten_session_ends_by_itself(brainstorms: Brainstorms, clock: FakeClock) -> None:
    brainstorms.do("start", topic="tea club")
    for _ in range(3):
        clock.advance(timedelta(hours=2))
        assert brainstorms.guidance() is not None
    clock.advance(timedelta(hours=4))
    assert brainstorms.guidance() is None
    assert not brainstorms.all()[0].active
    with pytest.raises(PageError):
        brainstorms.do("note", text="Too late.")


def test_only_one_session_is_active(brainstorms: Brainstorms) -> None:
    for _ in range(2):
        brainstorms.do("start", topic="tea", request_key="a")
    brainstorms.do("start", topic="coffee")
    assert [(item.topic, item.active) for item in brainstorms.all()] == [
        ("coffee", True),
        ("tea", False),
    ]
    brainstorms.instant.answer("pause the brainstorming")
    assert brainstorms.guidance() is None


def test_a_private_session_stays_private(brainstorms: Brainstorms) -> None:
    brainstorms.do("start", topic="hush", private=True)
    guidance = brainstorms.guidance()
    assert guidance is not None
    assert guidance.private
    assert brainstorms.all()[0].topic == HIDDEN
    assert brainstorms.all(private=True)[0].topic == "hush"
    assert brainstorms.do("continue", session_id=1).topic == HIDDEN

    # A note from a private chat makes the session private from then on.
    brainstorms.do("start", topic="tea")
    brainstorms.do("note", text="quiet", private=True)
    guidance = brainstorms.guidance()
    assert guidance is not None
    assert guidance.private


def test_deleting_needs_approval(brainstorms: Brainstorms) -> None:
    brainstorms.do("start", topic="tea")
    with pytest.raises(ApprovalRequiredError) as caught:
        brainstorms.runner.run("brainstorm_delete", {"session_id": 1})
    assert "“tea”" in caught.value.message
    for _ in range(2):
        brainstorms.runner.run("brainstorm_delete", {"session_id": 1}, approved=True)
    assert brainstorms.all() == []
    with pytest.raises(PageError):
        brainstorms.do("continue", session_id=1)
