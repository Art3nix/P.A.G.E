import io
import json
import logging

import pytest

from page.core.errors import PageError
from page.core.logging import configure_logging, logged_action

PRIVATE = "a private note"


@pytest.fixture
def output() -> io.StringIO:
    stream = io.StringIO()
    configure_logging("INFO", stream)
    return stream


def test_success_records_only_the_allowed_fields(output: io.StringIO) -> None:
    with logged_action("sample.add"):
        pass
    line = json.loads(output.getvalue())
    assert set(line) == {"time", "level", "action", "status", "duration_ms"}
    assert (line["action"], line["status"]) == ("sample.add", "ok")


def test_expected_failure_records_the_code(output: io.StringIO) -> None:
    with pytest.raises(PageError), logged_action("sample.add"):
        raise PageError("too_long", PRIVATE)
    assert json.loads(output.getvalue())["error_code"] == "too_long"
    assert PRIVATE not in output.getvalue()


def test_crash_records_only_the_type(output: io.StringIO) -> None:
    with pytest.raises(RuntimeError), logged_action("sample.add"):
        raise RuntimeError(PRIVATE)
    assert json.loads(output.getvalue())["error_code"] == "RuntimeError"
    assert PRIVATE not in output.getvalue()


def test_careless_and_library_logging_leaks_nothing(output: io.StringIO) -> None:
    logging.getLogger("page").error(PRIVATE, extra={"action": PRIVATE, "status": PRIVATE})
    logging.getLogger("some.library").error("%s", PRIVATE, stack_info=True)
    assert PRIVATE not in output.getvalue()
    assert len(output.getvalue().splitlines()) == 2
