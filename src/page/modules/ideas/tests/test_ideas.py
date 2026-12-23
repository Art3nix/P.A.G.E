"""The ideas module through its tools and sentences, on a real database."""

from datetime import timedelta
from pathlib import Path

import pytest
from fakes import FakeClock

from page.core.config import Settings
from page.core.errors import PageError
from page.core.instant import InstantRoute
from page.core.modules import Modules, installed
from page.core.runner import ApprovalRequiredError, ToolRunner
from page.modules.ideas.models import MOST_IDEAS, Idea, IdeaList


class Ideas:
    def __init__(self, folder: Path, clock: FakeClock) -> None:
        self.modules = Modules(Settings(data_dir=folder), clock, [installed("ideas")])
        self.modules.migrate()
        self.runner = ToolRunner(self.modules)
        self.instant = InstantRoute(self.modules, self.runner)

    def do(self, action: str, **arguments: object) -> Idea:
        result = self.runner.run(f"ideas_{action}", arguments, approved=True)
        assert isinstance(result, Idea)
        return result

    def find(self, action: str = "find", **arguments: object) -> IdeaList:
        result = self.runner.run(f"ideas_{action}", arguments)
        assert isinstance(result, IdeaList)
        return result

    def texts(self, search: str = "") -> list[str]:
        return [idea.text for idea in self.find(search=search).ideas]


@pytest.fixture
def ideas(tmp_path: Path, clock: FakeClock) -> Ideas:
    return Ideas(tmp_path, clock)


def test_an_idea_is_caught_word_for_word(ideas: Ideas) -> None:
    reply = ideas.instant.answer("idea: A tea club, twice a month!\nWith cake")
    assert reply.text == "Saved as idea 1."
    assert ideas.texts() == ["A tea club, twice a month!\nWith cake"]
    assert ideas.instant.answer("idea generation is hard").tool is None
    assert ideas.instant.answer("I just had an idea: tea by post").text == "Saved as idea 2."
    assert ideas.instant.answer("show my ideas about cake").text.startswith("1. A tea club")
    assert ideas.instant.answer("show my ideas about coffee").text == "No ideas found."


def test_saving_twice_with_the_same_key_saves_once(ideas: Ideas) -> None:
    for _ in range(2):
        assert ideas.do("add", text="tea", request_key="a").id == 1
        assert len(ideas.do("note", idea_id=1, note="green", request_key="b").notes) == 1
    assert ideas.do("add", text="tea").id == 2


def test_search_needs_every_word_and_reads_notes(ideas: Ideas) -> None:
    ideas.do("add", text="Tea club", topic="Fun")
    ideas.do("add", text="Coffee club")
    ideas.do("note", idea_id=2, note="Only in winter")
    assert ideas.texts("CLUB") == ["Coffee club", "Tea club"]
    assert ideas.texts("club winter") == ["Coffee club"]
    assert ideas.texts("fun") == ["Tea club"]


def test_a_long_list_says_that_it_is_cut(ideas: Ideas) -> None:
    for number in range(MOST_IDEAS + 3):
        ideas.do("add", text=str(number))
    found = ideas.find()
    assert (len(found.ideas), found.more) == (MOST_IDEAS, 3)
    assert "And 3 more" in ideas.instant.answer("show my ideas").text


def test_private_ideas_are_only_counted(ideas: Ideas) -> None:
    ideas.do("add", text="open")
    ideas.do("add", text="hush", private=True)
    found = ideas.find()
    assert "hush" not in found.model_dump_json()
    assert found.private_ideas_not_shown == 1
    assert [idea.text for idea in ideas.find("find_private").ideas] == ["hush"]
    assert "2. hush" in ideas.instant.answer("show my private ideas").text
    assert ideas.modules.tool("ideas_find_private").private
    for action in ("note", "set_aside", "rewrite"):
        extra = {"note": {"note": "x"}, "rewrite": {"text": "x"}}.get(action, {})
        with pytest.raises(PageError) as caught:
            ideas.do(action, idea_id=2, **extra)
        assert "hush" not in caught.value.message
    with pytest.raises(PageError):
        ideas.runner.run("ideas_delete", {"idea_id": 2}, approved=True)
    assert ideas.do("note", idea_id=2, note="quiet", private=True).notes == ["quiet"]


def test_an_idea_can_be_set_aside_and_brought_back(ideas: Ideas) -> None:
    ideas.do("add", text="tea")
    assert ideas.do("set_aside", idea_id=1).set_aside_at is not None
    assert ideas.texts() == []
    assert len(ideas.find(set_aside=True).ideas) == 1
    ideas.do("set_aside", idea_id=1, aside=False)
    assert ideas.texts() == ["tea"]


def test_losing_text_needs_approval(ideas: Ideas) -> None:
    ideas.do("add", text="tea")
    ideas.do("note", idea_id=1, note="green")
    with pytest.raises(ApprovalRequiredError) as caught:
        ideas.runner.run("ideas_rewrite", {"idea_id": 1, "text": "coffee"})
    assert "“tea” with “coffee”" in caught.value.message
    assert ideas.do("rewrite", idea_id=1, text="coffee").text == "coffee"
    with pytest.raises(ApprovalRequiredError) as caught:
        ideas.runner.run("ideas_delete", {"idea_id": 1})
    assert "“coffee” of 2030-01-01 and its 1 notes" in caught.value.message
    for _ in range(2):
        ideas.runner.run("ideas_delete", {"idea_id": 1}, approved=True)
    assert ideas.texts() == []


def test_the_briefing_brings_back_a_rested_idea(ideas: Ideas, clock: FakeClock) -> None:
    ideas.do("add", text="old")
    ideas.do("add", text="hush", private=True)
    assert ideas.modules.sections() == []
    clock.advance(timedelta(days=8))
    ideas.do("add", text="new")
    assert [section.lines for section in ideas.modules.sections()] == [["old"]]
    ideas.do("note", idea_id=1, note="still good")
    assert ideas.modules.sections() == []
