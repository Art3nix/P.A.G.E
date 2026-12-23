"""The logic of the machine module: how this computer is doing, and how far its long jobs are.

A long job, such as a calculation, usually writes a log. The owner says which number in it is the
progress. P.A.G.E reads the end of the log once a minute, works out how long the rest will take, and
notices when the job is finished or has gone quiet. It cannot start or stop such a job.
"""

import re
from collections.abc import Callable
from datetime import datetime, timedelta
from typing import Protocol
from zoneinfo import ZoneInfo

from page.core.clock import to_local
from page.core.errors import PageError
from page.core.ports import Clock, Machine, Vitals
from page.core.registry import Row, Signal, Tile
from page.modules.machine.models import (
    BackupMade,
    ChosenJob,
    JobList,
    JobStatus,
    MachineStatus,
    NoInput,
    Watch,
    WatchJob,
)

QUIET_AFTER = timedelta(minutes=30)
"""A job whose log has not changed for this long is probably stuck."""
FULL_DISK = 0.92
HOT_CARD = 87
LOW_BATTERY = 0.15
MOST_JOBS = 20
_SHOW_FINISHED = timedelta(days=1)
_ENOUGH_TIME = timedelta(minutes=2)
"""Below this, the speed is a guess, and no remaining time is given."""


class Watches(Protocol):
    """Where the followed jobs are kept."""

    def all(self) -> list[Watch]: ...

    def add(self, request: WatchJob) -> bool:
        """False if the name is taken."""
        ...

    def save(self, watch: Watch) -> None: ...

    def remove(self, name: str) -> bool:
        """False if there is no such job."""
        ...


class MachineService:
    def __init__(
        self,
        machine: Machine,
        watches: Watches,
        clock: Clock,
        zone: ZoneInfo,
        back_up: Callable[[], str],
    ) -> None:
        self._machine = machine
        self._watches = watches
        self._clock = clock
        self._zone = zone
        self._back_up = back_up

    def status(self, request: NoInput) -> MachineStatus:
        del request
        vitals = self._machine.vitals()
        return MachineStatus(
            lines=[f"{name}: {value}" for name, value, _, _ in _facts(vitals)],
            warnings=[text for _, text in _problems(vitals)],
            jobs=self.jobs(NoInput()).jobs,
        )

    def jobs(self, request: NoInput) -> JobList:
        del request
        now = self._clock.now()
        return JobList(
            jobs=[
                self._describe(watch, now)
                for watch in self._watches.all()
                if watch.finished_at is None or now - watch.finished_at < _SHOW_FINISHED
            ]
        )

    def back_up(self, request: NoInput) -> BackupMade:
        del request
        return BackupMade(file=self._back_up())

    def watch(self, request: WatchJob) -> JobStatus:
        """Follow a job from now on."""
        if len(self._watches.all()) >= MOST_JOBS:
            raise PageError("machine_jobs_full", f"There are {MOST_JOBS} jobs. Remove one first.")
        if self._machine.file_end(request.file) is None:
            raise PageError("machine_no_file", f"{request.file} cannot be read.")
        if not self._watches.add(request):
            raise PageError("machine_job_exists", f"There is already a job called {request.name}.")
        self.look()
        watch = next(item for item in self._watches.all() if item.name == request.name)
        return self._describe(watch, self._clock.now())

    def unwatch(self, request: ChosenJob) -> None:
        if not self._watches.remove(request.name):
            raise PageError("machine_job_unknown", f"There is no job called {request.name}.")

    def look(self) -> None:
        """The job of this module: read how far every followed job is."""
        for watch in self._watches.all():
            changed = self._read(watch)
            if changed != watch:
                self._watches.save(changed)

    def signals(self) -> list[Signal]:
        now = self._clock.now()
        today = to_local(now, self._zone).date().isoformat()
        found = [
            Signal(f"{kind}-{today}", text) for kind, text in _problems(self._machine.vitals())
        ]
        for watch in self._watches.all():
            if watch.changed_at is None:
                continue
            if watch.finished_at is not None:
                if now - watch.finished_at < _SHOW_FINISHED:
                    key = f"done-{watch.id}-{watch.finished_at.isoformat()}"
                    found.append(Signal(key, f"{watch.name} has finished.", event="done"))
            elif now - watch.changed_at > QUIET_AFTER:
                key = f"quiet-{watch.id}-{watch.changed_at.isoformat()}"
                text = f"{watch.name} may be stuck: {self._describe(watch, now).text}"
                found.append(Signal(key, text, event="stuck"))
        return found

    def tile(self) -> Tile:
        rows = [
            Row(name, value=value, progress=share, urgent=bad)
            for name, value, share, bad in _facts(self._machine.vitals())
        ]
        rows += [
            Row(job.name, job.text, f"{job.share:.0%}", job.share, urgent=job.stuck)
            for job in self.jobs(NoInput()).jobs
        ]
        return Tile("Machine", rows)

    def _read(self, watch: Watch) -> Watch:
        end = self._machine.file_end(watch.file)
        if end is None or end.changed_at == watch.changed_at:
            return watch
        numbers = re.findall(watch.pattern, end.text, re.MULTILINE)
        try:
            value = float(numbers[-1]) if numbers else watch.value
        except ValueError:
            value = watch.value
        now = self._clock.now()
        changes: dict[str, object] = {"value": value, "changed_at": end.changed_at}
        restarted = watch.value is not None and value is not None and value < watch.value
        if value is not None and (watch.first_value is None or restarted):
            changes |= {"first_value": value, "first_at": now, "finished_at": None}
        # A log that starts anew may still show the old end further up, so only the newest counts.
        tail = end.text[-2000:]
        done = watch.done in tail if watch.done else value is not None and value >= watch.total
        if not done:
            changes["finished_at"] = None
        elif watch.finished_at is None or restarted:
            changes["finished_at"] = end.changed_at
        return watch.model_copy(update=changes)

    def _describe(self, watch: Watch, now: datetime) -> JobStatus:
        share = min(1.0, max(0.0, (watch.value or 0) / watch.total))
        if watch.finished_at is not None:
            when = to_local(watch.finished_at, self._zone)
            return JobStatus(
                name=watch.name, share=share, text=f"finished at {when:%H:%M}", finished=True
            )
        if watch.value is None or watch.changed_at is None:
            return JobStatus(name=watch.name, share=0, text="no progress in the log yet")
        if now - watch.changed_at > QUIET_AFTER:
            text = f"at {share:.0%}, nothing new for {_length(now - watch.changed_at)}"
            return JobStatus(name=watch.name, share=share, text=text, stuck=True)
        rest = _rest(watch, now)
        text = f"at {share:.0%}" if rest is None else f"at {share:.0%}, about {_length(rest)} left"
        return JobStatus(name=watch.name, share=share, text=text)


def _facts(vitals: Vitals) -> list[tuple[str, str, float | None, bool]]:
    """Name, value, share, and whether it is a problem."""
    facts: list[tuple[str, str, float | None, bool]] = [
        ("Processor", f"{vitals.processor:.0%}", vitals.processor, False),
        ("Memory", f"{vitals.memory:.0%}", vitals.memory, False),
        (
            "Disk",
            f"{vitals.disk:.0%}, {vitals.disk_free / 1e9:.0f} GB free",
            vitals.disk,
            vitals.disk >= FULL_DISK,
        ),
    ]
    facts += [
        (
            card.name,
            f"{card.load:.0%}, {card.temperature:.0f} °C",
            card.load,
            card.temperature >= HOT_CARD,
        )
        for card in vitals.cards
    ]
    if vitals.battery is not None:
        plug = ", charging" if vitals.plugged_in else ""
        low = vitals.battery <= LOW_BATTERY and not vitals.plugged_in
        facts.append(("Battery", f"{vitals.battery:.0%}{plug}", vitals.battery, low))
    facts.append(("Running for", _length(vitals.running_for), None, False))
    return facts


def _problems(vitals: Vitals) -> list[tuple[str, str]]:
    texts = {
        "disk": f"The disk is nearly full: {vitals.disk_free / 1e9:.1f} GB are left.",
        "battery": f"The battery is at {vitals.battery or 0:.0%} and not charging.",
    }
    found = [("disk", texts["disk"])] if vitals.disk >= FULL_DISK else []
    if vitals.battery is not None and vitals.battery <= LOW_BATTERY and not vitals.plugged_in:
        found.append(("battery", texts["battery"]))
    found += [
        ("card", f"The graphics card is at {card.temperature:.0f} °C.")
        for card in vitals.cards
        if card.temperature >= HOT_CARD
    ]
    return found


def _rest(watch: Watch, now: datetime) -> timedelta | None:
    """How long the rest takes at the average speed since the job was first seen."""
    if watch.value is None or watch.first_value is None or watch.first_at is None:
        return None
    spent, progress = now - watch.first_at, watch.value - watch.first_value
    if spent < _ENOUGH_TIME or progress <= 0:
        return None
    seconds = spent.total_seconds() * max(0.0, watch.total - watch.value) / progress
    return timedelta(seconds=min(seconds, 1000 * 86400))


def _length(time: timedelta) -> str:
    minutes = int(time.total_seconds() // 60)
    if minutes < 60:
        return f"{max(1, minutes)} min"
    hours, minutes = divmod(minutes, 60)
    if hours < 24:
        return f"{hours} h {minutes} min" if minutes else f"{hours} h"
    days, hours = divmod(hours, 24)
    return f"{days} d {hours} h" if hours else f"{days} d"
