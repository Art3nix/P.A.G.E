from pathlib import Path

import pytest
import sample
from fakes import FakeClock

from page.app import build_registry
from page.core.config import Settings
from page.core.errors import PageError
from page.core.registry import Access


def test_one_register_call_adds_everything(tmp_path: Path, clock: FakeClock) -> None:
    registry = build_registry(Settings(data_dir=tmp_path), clock, [sample.register])
    assert registry.tools["greeting_add"].access is Access.ADD
    assert list(registry.commands) == ["greet"]
    assert list(registry.jobs) == ["greeting_announce"]
    assert [migration.version for migration in registry.migrations] == [1]


def test_registering_twice_is_refused(tmp_path: Path, clock: FakeClock) -> None:
    with pytest.raises(PageError) as caught:
        build_registry(Settings(data_dir=tmp_path), clock, [sample.register, sample.register])
    assert caught.value.code == "registry_conflict"
