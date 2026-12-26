from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from page.core.clock import (
    SystemClock,
    from_local,
    from_storage,
    in_local_time,
    to_local,
    to_storage,
)

BERLIN = ZoneInfo("Europe/Berlin")  # clocks change on 31 March and 27 October 2030


def test_system_clock_is_utc() -> None:
    assert SystemClock().now().utcoffset() == timedelta(0)


def test_storage_round_trip_sorts_by_time() -> None:
    early = datetime(2030, 1, 1, 12, tzinfo=UTC)
    late = early + timedelta(microseconds=1)
    assert from_storage(to_storage(early)) == early
    assert to_storage(early) < to_storage(late)


def test_storage_converts_to_utc() -> None:
    assert to_storage(datetime(2030, 7, 1, 12, tzinfo=BERLIN)) == "2030-07-01T10:00:00.000000Z"


def test_naive_times_are_refused() -> None:
    naive = datetime(2030, 1, 1)  # noqa: DTZ001
    with pytest.raises(ValueError, match="time zone"):
        to_storage(naive)
    with pytest.raises(ValueError, match="time zone"):
        to_local(naive, BERLIN)


def test_display_across_both_clock_changes() -> None:
    assert to_local(datetime(2030, 3, 31, 0, 59, tzinfo=UTC), BERLIN).hour == 1
    assert to_local(datetime(2030, 3, 31, 1, 0, tzinfo=UTC), BERLIN).hour == 3
    assert to_local(datetime(2030, 10, 27, 0, 59, tzinfo=UTC), BERLIN).hour == 2
    assert to_local(datetime(2030, 10, 27, 1, 0, tzinfo=UTC), BERLIN).hour == 2


def test_same_wall_time_is_a_different_utc_hour_in_summer() -> None:
    winter = from_local(datetime(2030, 3, 30, 9), BERLIN)  # noqa: DTZ001
    summer = from_local(datetime(2030, 3, 31, 9), BERLIN)  # noqa: DTZ001
    assert (winter.hour, summer.hour) == (8, 7)


def test_skipped_wall_time_is_refused() -> None:
    with pytest.raises(ValueError, match="does not exist"):
        from_local(datetime(2030, 3, 31, 2, 30), BERLIN)  # noqa: DTZ001


def test_repeated_wall_time_uses_fold() -> None:
    first = from_local(datetime(2030, 10, 27, 2, 30), BERLIN)  # noqa: DTZ001
    second = from_local(datetime(2030, 10, 27, 2, 30, fold=1), BERLIN)  # noqa: DTZ001
    assert (first.hour, second.hour) == (0, 1)


def test_times_in_a_result_become_local() -> None:
    result = '{"at":"2030-07-01T10:00:00Z","seen":"2030-01-01T23:30:00.5Z","text":"at 10:00Z"}'
    assert in_local_time(result, BERLIN) == (
        '{"at":"Mon 2030-07-01 12:00","seen":"Wed 2030-01-02 00:30","text":"at 10:00Z"}'
    )
    assert in_local_time('"2030-99-01T10:00:00Z"', BERLIN) == '"2030-99-01T10:00:00Z"'
