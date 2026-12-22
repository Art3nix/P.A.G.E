"""Time handling: store UTC, show the owner's time zone."""

from datetime import UTC, datetime
from zoneinfo import ZoneInfo


class SystemClock:
    def now(self) -> datetime:
        return datetime.now(UTC)


def _require_aware(moment: datetime) -> None:
    if moment.utcoffset() is None:
        raise ValueError("datetime must have a time zone")


def to_storage(moment: datetime) -> str:
    """Format as fixed-width UTC text, so that text order in SQLite is time order."""
    _require_aware(moment)
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def from_storage(text: str) -> datetime:
    return datetime.strptime(text, "%Y-%m-%dT%H:%M:%S.%fZ").replace(tzinfo=UTC)


def to_local(moment: datetime, zone: ZoneInfo) -> datetime:
    _require_aware(moment)
    return moment.astimezone(zone)


def from_local(wall_time: datetime, zone: ZoneInfo) -> datetime:
    """Turn a wall-clock time without a zone into UTC.

    When clocks go back, a time happens twice: `fold` picks one, and the default is the first.
    When clocks go forward, a time is skipped: that raises ValueError instead of guessing.
    """
    if wall_time.tzinfo is not None:
        raise ValueError("wall time must not have a time zone")
    moment = wall_time.replace(tzinfo=zone).astimezone(UTC)
    if moment.astimezone(zone).replace(tzinfo=None, fold=0) != wall_time.replace(fold=0):
        raise ValueError("this local time does not exist because the clocks go forward")
    return moment
