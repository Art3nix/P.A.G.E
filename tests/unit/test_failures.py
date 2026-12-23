import logging

import pytest

from page.core.clock import from_storage
from page.core.errors import PageError
from page.core.failures import MOST_KEPT, Failure, FailureWatch
from page.core.logging import LOGGER_NAME, log_failure, logged_action

PRIVATE = "a private note"


@pytest.fixture
def watch() -> FailureWatch:
    watch = FailureWatch()
    watch.attach()
    return watch


def test_a_crash_is_kept_with_its_place_in_the_code(watch: FailureWatch) -> None:
    with pytest.raises(ValueError), logged_action("sample.read"):
        from_storage(PRIVATE)
    [failure] = watch.take()
    assert (failure.action, failure.code) == ("sample.read", "ValueError")
    assert (failure.file, failure.function) == ("core/clock.py", "from_storage")
    assert failure.line > 0
    assert failure.crashed
    assert PRIVATE not in repr(failure)
    assert watch.take() == []


def test_expected_errors_are_kept_apart(watch: FailureWatch) -> None:
    with pytest.raises(PageError), logged_action("sample.read"):
        raise PageError("too_long", PRIVATE)
    log_failure("sample.look", "gone")
    assert [(item.code, item.crashed) for item in watch.take()] == [
        ("too_long", False),
        ("gone", False),
    ]


def test_success_and_free_text_are_ignored(watch: FailureWatch) -> None:
    with logged_action("sample.read"):
        pass
    logging.getLogger(LOGGER_NAME).warning(PRIVATE)
    log_failure(PRIVATE, "gone")
    log_failure("sample.read", PRIVATE)
    assert watch.take() == []


def test_the_list_has_an_end(watch: FailureWatch) -> None:
    for number in range(MOST_KEPT + 5):
        log_failure(f"sample.n{number}", "gone")
    found = watch.take()
    assert len(found) == MOST_KEPT
    assert found[-1] == Failure(f"sample.n{MOST_KEPT + 4}", "gone")
