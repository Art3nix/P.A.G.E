"""Runs the regular work of modules, such as looking for reminders that are due.

Every job has its own thread, so a slow one delays nothing else, and a job never overlaps itself.
All of them run once at the start. When a job last ran is not stored: it must itself know what is
left to do, and running it once too often must be harmless. Only failures are logged, because most runs find nothing to do.
"""

import time
from collections.abc import Callable
from threading import Event, Lock, Thread

from page.core.errors import PageError
from page.core.logging import log_failure
from page.core.modules import Modules
from page.core.registry import Job

TICK_SECONDS = 2.0

type Launch = Callable[[Callable[[], None]], None]


def in_thread(work: Callable[[], None]) -> None:
    Thread(target=work, name="job", daemon=True).start()


class JobRunner:
    def __init__(
        self,
        modules: Modules,
        launch: Launch = in_thread,
        now: Callable[[], float] = time.monotonic,
    ) -> None:
        self._modules = modules
        self._launch = launch
        self._now = now
        self._lock = Lock()
        self._last: dict[str, float] = {}
        self._running: set[str] = set()
        self._stopped = Event()

    def start(self) -> None:
        """Keep running jobs until `stop`."""
        Thread(target=self._loop, name="jobs", daemon=True).start()

    def stop(self) -> None:
        self._stopped.set()

    def tick(self) -> None:
        """Start every job that is due and not still running."""
        self._modules.refresh()
        for registry in self._modules.active:
            for job in registry.jobs.values():
                if self._claim(job):
                    self._launch(lambda job=job: self._run(job))

    def _loop(self) -> None:
        while not self._stopped.wait(TICK_SECONDS):
            try:
                self.tick()
            except Exception as error:
                # Whatever it was, the next round may work.
                log_failure("jobs.tick", type(error).__name__)

    def _claim(self, job: Job) -> bool:
        now = self._now()
        with self._lock:
            last = self._last.get(job.name)
            due = last is None or now - last >= job.every.total_seconds()
            if not due or job.name in self._running:
                return False
            self._last[job.name] = now
            self._running.add(job.name)
            return True

    def _run(self, job: Job) -> None:
        try:
            job.run()
        except PageError as error:
            log_failure(f"job.{job.name}", error.code)
        except Exception as error:
            log_failure(f"job.{job.name}", type(error).__name__)
        finally:
            with self._lock:
                self._running.discard(job.name)
