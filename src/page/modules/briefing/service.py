"""The logic of the briefing.

It knows no other module. Each one adds its own part to the registry, and this module only puts them
together. No model is needed, so a briefing always works and invents nothing.
"""

from collections.abc import Callable
from datetime import date, datetime, time, timedelta
from typing import Protocol
from zoneinfo import ZoneInfo

from page.core.clock import to_local
from page.core.ports import Clock, Notifier
from page.core.registry import Section
from page.modules.briefing.models import Briefing, NoInput, Part, Plan, PlanBriefing, Schedule

STILL_USEFUL = timedelta(hours=4)
"""If P.A.G.E was off at the planned time, the briefing is still sent until this much later."""


class Schedules(Protocol):
    """Where the time of the daily briefing is kept."""

    def get(self) -> Schedule | None: ...

    def save(self, schedule: Schedule | None) -> None: ...


class BriefingService:
    def __init__(
        self,
        schedules: Schedules,
        sections: Callable[[], list[Section]],
        notifier: Notifier,
        clock: Clock,
        zone: ZoneInfo,
    ) -> None:
        self._schedules = schedules
        self._sections = sections
        self._notifier = notifier
        self._clock = clock
        self._zone = zone

    def now(self, request: NoInput) -> Briefing:
        del request
        return Briefing(
            day=f"{self._local():%A %Y-%m-%d}",
            parts=[Part(title=item.title, lines=item.lines) for item in self._sections()],
        )

    def plan(self, request: PlanBriefing) -> Plan:
        """Send it every day at this time, starting with the next time it is that late."""
        hour, minute = request.at.split(":")
        at = time(int(hour), int(minute))
        local = self._local()
        passed = local.time() >= at
        last_day = local.date() if passed else local.date() - timedelta(days=1)
        self._schedules.save(Schedule(at=at, last_day=last_day))
        return Plan(daily_at_local_time=f"{at:%H:%M}")

    def stop(self, request: NoInput) -> Plan:
        del request
        self._schedules.save(None)
        return Plan(daily_at_local_time=None)

    def send_daily(self) -> None:
        """Send today's briefing if its time has come."""
        schedule = self._schedules.get()
        local = self._local()
        if schedule is None or schedule.last_day >= local.date() or local.time() < schedule.at:
            return
        if _since(schedule.at, local) <= STILL_USEFUL:
            self._notifier.send(as_text(self.now(NoInput())), f"daily {local.date()}")
        self._schedules.save(schedule.model_copy(update={"last_day": local.date()}))

    def _local(self) -> datetime:
        return to_local(self._clock.now(), self._zone).replace(tzinfo=None)


def as_text(briefing: Briefing) -> str:
    """The briefing as the owner reads it."""
    if not briefing.parts:
        return f"{briefing.day}\nNothing is planned, and nothing is waiting."
    parts = [
        "\n".join([part.title, *(f"- {line}" for line in part.lines)]) for part in briefing.parts
    ]
    return "\n\n".join([briefing.day, *parts])


def _since(at: time, local: datetime) -> timedelta:
    day: date = local.date()
    return local - datetime.combine(day, at)
