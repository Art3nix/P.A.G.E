from pathlib import Path

import pytest
from fakes import FakeClock

from page.core.db import Database


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock()


@pytest.fixture
def database(tmp_path: Path) -> Database:
    return Database(tmp_path / "data" / "page.sqlite3")
