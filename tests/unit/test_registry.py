from pathlib import Path

import pytest
import sample
from fakes import FakeClock, FakeNotifier
from pydantic import BaseModel

from page.core.config import Settings
from page.core.db import Database
from page.core.errors import PageError
from page.core.phrases import Phrase
from page.core.registry import Access, Context, Registry, Tool


class Nothing(BaseModel):
    pass


@pytest.fixture
def registry(tmp_path: Path, clock: FakeClock, database: Database) -> Registry:
    return Registry(
        "sample", Context(Settings(data_dir=tmp_path), clock, database, FakeNotifier(), list)
    )


def test_one_register_call_adds_everything(registry: Registry) -> None:
    sample.register(registry)
    assert registry.tools["greeting_add"].access is Access.ADD
    assert list(registry.commands) == ["greet"]
    assert list(registry.jobs) == ["greeting_announce"]
    assert [migration.label for migration in registry.migrations] == ["sample 0001_create"]


def test_registering_twice_is_refused(registry: Registry) -> None:
    sample.register(registry)
    with pytest.raises(PageError) as caught:
        sample.register(registry)
    assert caught.value.code == "registry_conflict"


def test_a_tool_that_needs_approval_must_say_what_it_does(registry: Registry) -> None:
    with pytest.raises(PageError):
        registry.add_tool(Tool("wipe", "Wipe.", Access.NEEDS_APPROVAL, Nothing, lambda x: x))


def test_a_sentence_cannot_run_a_tool_that_needs_approval(registry: Registry) -> None:
    registry.add_tool(
        Tool("wipe", "Wipe.", Access.NEEDS_APPROVAL, Nothing, lambda x: x, lambda _: "Wipe all")
    )
    with pytest.raises(PageError) as caught:
        registry.add_phrase(Phrase("wipe", ("wipe it",), str, "wipe it"))
    assert caught.value.code == "registry_invalid"


@pytest.mark.parametrize(
    ("sentence", "example"), [("say (hello", "say hello"), ("say hello", "goodbye"), ("{x}", "x")]
)
def test_a_bad_phrase_is_found_at_startup(registry: Registry, sentence: str, example: str) -> None:
    registry.add_tool(Tool("hello", "Hello.", Access.READ, Nothing, lambda x: x))
    with pytest.raises(PageError) as caught:
        registry.add_phrase(Phrase("hello", (sentence,), str, example))
    assert caught.value.code == "phrase_invalid"
