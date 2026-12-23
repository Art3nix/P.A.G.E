"""Does the waiting tasks, one at a time.

The database says who works on what, not this process. The worker keeps signing in while it works,
and stops as soon as the task is no longer its own: because the owner cancelled it, deleted the
project, or the time is up. If P.A.G.E itself dies, the sign-ins end and the task is tried again.
"""

import re
import time
import uuid
from datetime import datetime, timedelta
from threading import Event, Thread
from typing import Protocol
from zoneinfo import ZoneInfo

from page.core.clock import to_local
from page.core.errors import PageError
from page.core.logging import log_failure, logged_action
from page.core.ports import Clock, Notifier, WebReader
from page.core.provider import ModelProvider, Stop
from page.modules.projects.agents import BUILT_IN_ROLES, run_agent
from page.modules.projects.models import Project, ProjectFile, Role, Task

TIME_LIMIT_SECONDS = 30 * 60
"""How long one task may take. A small model on an ordinary processor is slow."""
MAX_ATTEMPTS = 2
"""How often a task is started, if P.A.G.E is stopped in the middle of it."""
_QUOTA_PAUSE = timedelta(minutes=15)
_SILENT_AFTER = timedelta(seconds=60)
_CHECK_SECONDS = 2.0
_NOT_IN_NAMES = re.compile(r"[^\w .,()&+'-]+")


class Tasks(Protocol):
    """What the worker needs from the database."""

    def claim(
        self, worker: str, now: datetime, silent_since: datetime, max_attempts: int
    ) -> Task | None:
        """Take the oldest waiting task, or None if there is none or one is being worked on."""
        ...

    def sign_in(self, task_id: int, worker: str, step: str, now: datetime) -> bool:
        """Say that the work goes on. False if the task is no longer this worker's."""
        ...

    def finish(self, task_id: int, worker: str, title: str, text: str, now: datetime) -> str | None:
        """Save the document as a new draft and close the task. Returns the file's name, or None
        if the task was taken away."""
        ...

    def fail(self, task_id: int, worker: str, problem: str, now: datetime) -> bool:
        """Close the task. False if it was taken away."""
        ...

    def put_back(self, task_id: int, worker: str, reason: str, until: datetime) -> None:
        """Let the task wait until a later moment."""
        ...

    def project(self, project_id: int) -> Project | None: ...

    def files(self, project_id: int) -> list[ProjectFile]: ...

    def roles(self) -> list[Role]: ...


class AgentWorker:
    def __init__(
        self,
        tasks: Tasks,
        model: ModelProvider | None,
        clock: Clock,
        zone: ZoneInfo,
        notifier: Notifier,
        web: WebReader | None = None,
        *,
        time_limit: float = TIME_LIMIT_SECONDS,
        check_every: float = _CHECK_SECONDS,
    ) -> None:
        self._tasks = tasks
        self._model = model
        self._clock = clock
        self._zone = zone
        self._notifier = notifier
        self._web = web
        self._time_limit = time_limit
        self._check_every = check_every

    def work(self) -> None:
        """Do one waiting task from start to end, or return at once if there is none."""
        if self._model is None:
            return
        worker = uuid.uuid4().hex
        now = self._clock.now()
        task = self._tasks.claim(worker, now, now - _SILENT_AFTER, MAX_ATTEMPTS)
        if task is None:
            return
        try:
            with logged_action("projects.agent"):
                self._do(task, worker, self._model)
        except PageError as error:
            if error.code == "model_quota":
                until = self._clock.now() + _QUOTA_PAUSE
                self._tasks.put_back(task.id, worker, error.message, until)
            else:
                self._fail(task, worker, error.message)
        except Exception as error:
            # The type only: exception text can contain private data.
            self._fail(task, worker, f"The agent failed ({type(error).__name__}). See the log.")

    def _fail(self, task: Task, worker: str, problem: str) -> None:
        if self._tasks.fail(task.id, worker, problem, self._clock.now()):
            self._tell(task, f"The {task.agent} could not finish task {task.id}: {problem}")

    def _tell(self, task: Task, text: str) -> None:
        self._notifier.send(text, f"projects.task.{task.id}")

    def _do(self, task: Task, worker: str, model: ModelProvider) -> None:
        project = self._tasks.project(task.project_id)
        if project is None:
            return  # Deleted a moment ago, and the task with it.
        files = self._tasks.files(project.id)
        with _Watch(self._tasks, self._clock, task.id, worker, self._check_every) as watch:
            watch.end_after(self._time_limit)
            text = run_agent(
                self._role(task.agent),
                task.instructions,
                project,
                files,
                to_local(self._clock.now(), self._zone).date(),
                model,
                watch.stop,
                watch.note,
                self._web,
            )
        if watch.timed_out:
            raise PageError("agent_slow", "The agent took too long and was stopped.")
        if watch.stop.requested:
            return
        name = self._tasks.finish(task.id, worker, _title(text, task), text, self._clock.now())
        if name is not None:
            self._tell(task, f"The {task.agent} finished a draft in {project.name}: {name}")

    def _role(self, name: str) -> Role:
        for role in (*BUILT_IN_ROLES, *self._tasks.roles()):
            if role.name == name:
                return role
        return Role(name=name, description=f"You are a {name}.")  # Deleted in the meantime.


class _Watch:
    """Keeps an eye on one running task from a second thread, since a model can be silent long."""

    def __init__(
        self, tasks: Tasks, clock: Clock, task_id: int, worker: str, check_every: float
    ) -> None:
        self.stop = Stop()
        self.timed_out = False
        self._tasks = tasks
        self._clock = clock
        self._task_id = task_id
        self._worker = worker
        self._check_every = check_every
        self._step = "Starting"
        self._deadline = float("inf")
        self._over = Event()
        self._thread = Thread(target=self._look, name="projects-watch", daemon=True)

    def __enter__(self) -> "_Watch":
        self._thread.start()
        return self

    def __exit__(self, *_: object) -> None:
        self._over.set()
        self._thread.join()

    def end_after(self, seconds: float) -> None:
        self._deadline = time.monotonic() + seconds

    def note(self, step: str) -> None:
        self._step = step

    def _look(self) -> None:
        while not self._over.wait(self._check_every):
            if time.monotonic() > self._deadline:
                self.timed_out = True
                self.stop.request()
                return
            try:
                ours = self._tasks.sign_in(
                    self._task_id, self._worker, self._step, self._clock.now()
                )
            except Exception as error:
                # The database may be busy for a moment. Finishing checks again whose task it is.
                log_failure("projects.watch", type(error).__name__)
                continue
            if not ours:
                self.stop.request()
                return


def _title(text: str, task: Task) -> str:
    """A file name without its ending: the document's first heading, or the start of the task."""
    heading = next((line for line in text.splitlines() if line.startswith("#")), "")
    for candidate in (heading, task.instructions):
        name = " ".join(_NOT_IN_NAMES.sub(" ", candidate).split())[:80].strip(" .,()&+'-")
        if name:
            return name
    return "Draft"
