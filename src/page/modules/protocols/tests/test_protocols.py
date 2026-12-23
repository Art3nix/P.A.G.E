"""Protocols on top of two invented modules, and the ones that come with P.A.G.E."""

from pathlib import Path
from typing import Any

import pytest
from fakes import FakeClock, source
from pydantic import BaseModel, ConfigDict

from page.app import MODULES
from page.core.config import Settings
from page.core.errors import PageError
from page.core.instant import InstantRoute
from page.core.modules import Modules, installed
from page.core.phrases import Phrase, Text
from page.core.registry import Access, Registry, Tool
from page.core.runner import ApprovalRequiredError, ToolRunner
from page.modules.protocols.models import Protocol, SentenceList


class Lamp(BaseModel):
    model_config = ConfigDict(extra="forbid")

    room: str = ""
    request_key: str | None = None
    private: bool = False


class Desk:
    def __init__(self, folder: Path, clock: FakeClock) -> None:
        self.lamps: list[Lamp] = []

        def light(request: Lamp) -> Lamp:
            if request.room == "cellar":
                raise PageError("dark", "There is no lamp.")
            if request.room == "attic":
                raise RuntimeError("private text")
            self.lamps.append(request)
            return request

        def lamp(registry: Registry) -> None:
            registry.add_tool(Tool("lamp_on", "Light.", Access.ADD, Lamp, light))
            registry.add_phrase(
                Phrase[Lamp](
                    "lamp_on",
                    ("light [in] [the] {room}",),
                    lambda done: f"Light in the {done.room}.",
                    "light the kitchen",
                    {"room": Text()},
                )
            )

        sources = [source("lamp", lamp), installed("protocols")]
        self.modules = Modules(Settings(data_dir=folder), clock, sources)
        self.modules.migrate()
        self.runner = ToolRunner(self.modules)
        self.instant = InstantRoute(self.modules, self.runner)

    def say(self, sentence: str, key: str | None = None, *, private: bool = False) -> str:
        reply = self.instant.answer(sentence, key, private=private)
        assert reply.tool is not None, sentence
        return reply.text

    def run(self, action: str, *, approved: bool = False, **arguments: Any) -> object:
        return self.runner.run(f"protocols_{action}", arguments, approved=approved)


@pytest.fixture
def desk(tmp_path: Path, clock: FakeClock) -> Desk:
    return Desk(tmp_path, clock)


def test_a_protocol_is_made_and_run_by_typing(desk: Desk) -> None:
    text = desk.say("new protocol Movie night: light the hall; say Enjoy, and be quiet; light bed")
    assert text == "Saved the protocol “Movie night” with 3 steps. Say its name to run it."
    expected = "Light in the hall.\n\nEnjoy, and be quiet.\n\nLight in the bed."
    for order in (
        "movie night",
        "Movie night!",
        "run movie night",
        "initiate the movie night protocol",
        "please start movie night",
    ):
        assert desk.say(order) == expected
    assert "- Movie night: light the hall; say" in desk.say("show my protocols")


def test_what_one_message_starts_is_passed_on_to_each_step(desk: Desk) -> None:
    desk.run("save", name="evening", steps=["light hall", "light kitchen"])
    desk.say("evening", "abc", private=True)
    assert [(lamp.room, lamp.request_key, lamp.private) for lamp in desk.lamps] == [
        ("hall", "abc-1", True),
        ("kitchen", "abc-2", True),
    ]
    # Its answer can hold anything, so a cloud model never gets it.
    assert desk.modules.tool("protocols_run").private


def test_one_failing_step_does_not_stop_the_others(desk: Desk) -> None:
    desk.run("save", name="tour", steps=["light cellar", "light attic", "light hall"])
    assert desk.say("tour") == (
        "“light cellar” did not work: There is no lamp.\n\n"
        "“light attic” did not work: lamp_on did not work (RuntimeError). See the log.\n\n"
        "Light in the hall."
    )
    desk.modules.switch("lamp", on=False)
    assert "Is its module on?" in desk.say("tour")


def test_steps_are_checked_when_saving(desk: Desk) -> None:
    with pytest.raises(PageError, match="“dance” without a model"):
        desk.run("save", name="party", steps=["light hall", "dance"])
    desk.run("save", name="party", steps=["light hall"])
    for step in ("party", "run the party protocol"):
        with pytest.raises(PageError, match="cannot start each other"):
            desk.run("save", name="big party", steps=[step])
    with pytest.raises(PageError, match="cannot start each other"):
        desk.run("save", name="light hall", steps=["light hall"])
    for wrong in ("new protocol party", "new protocol party:", "new protocol x!: light hall"):
        with pytest.raises(PageError):
            desk.instant.answer(wrong)


def test_a_protocol_never_starts_another_even_if_that_came_later(desk: Desk) -> None:
    desk.run("save", name="first", steps=["light hall"])
    desk.run("save", name="light hall", steps=["light kitchen"])
    assert "cannot start a protocol" in desk.say("first")
    assert desk.lamps == []


def test_only_new_ones_need_no_approval(desk: Desk) -> None:
    for _ in range(2):
        desk.run("save", name="party", steps=["light hall"])
    with pytest.raises(PageError, match="already a protocol"):
        desk.run("save", name="Party", steps=["light kitchen"])
    change: dict[str, Any] = {"name": "party", "steps": ["light kitchen"]}
    with pytest.raises(ApprovalRequiredError, match=r"Before:\n1\. light hall\n\nAfter:"):
        desk.run("change", **change)
    assert isinstance(desk.run("change", approved=True, **change), Protocol)
    assert desk.say("party") == "Light in the kitchen."
    with pytest.raises(ApprovalRequiredError, match="light kitchen"):
        desk.run("delete", name="party")
    for _ in range(2):
        desk.run("delete", approved=True, name="party")
    assert desk.instant.answer("party").tool is None


def test_the_list_of_sentences(desk: Desk) -> None:
    found = desk.run("sentences")
    assert isinstance(found, SentenceList)
    assert "light the kitchen" in found.sentences


def test_every_step_of_the_first_protocols_is_understood(tmp_path: Path, clock: FakeClock) -> None:
    modules = Modules(Settings(data_dir=tmp_path), clock, MODULES)
    modules.migrate()
    runner = ToolRunner(modules)
    route = InstantRoute(modules, runner)
    found = runner.run("protocols_list", {})
    for protocol in found.model_dump()["protocols"]:
        assert route.tool_for(protocol["name"]) == "protocols_run"
        for step in protocol["steps"]:
            assert route.tool_for(step) not in {None, "protocols_run"}, step
