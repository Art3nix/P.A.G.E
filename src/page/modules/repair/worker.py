"""Lets the agent work on the waiting issues, one at a time.

The database says who works on what, so two programs never draft the same fix. The worker signs in
at every step. If the owner closes the issue in the meantime, that fails and the work ends. If
P.A.G.E is stopped, the claim runs out and the issue is tried again.
"""

import uuid
from datetime import datetime, timedelta
from typing import Protocol

from page.core.errors import PageError
from page.core.logging import logged_action
from page.core.ports import Clock, Notifier, OwnCode
from page.core.provider import ModelProvider, Stop
from page.modules.repair.agent import draft_fix
from page.modules.repair.models import Issue

CLAIM_LASTS = timedelta(minutes=30)
"""How long one step may take before the issue is free again. Slow local models need minutes."""
MAX_ATTEMPTS = 2
PAUSE = timedelta(hours=1)
"""How long an issue waits when no model can take it now."""
_NEEDS_CLOUD = (
    "Needs the cloud model, which is not free now. The local one cannot read so much code"
)


class Queue(Protocol):
    """What the worker needs from the database."""

    def claim(self, worker: str, now: datetime, until: datetime, most: int) -> Issue | None:
        """Take the next waiting issue, or None if there is none or one is being worked on."""
        ...

    def sign_in(self, issue_id: int, worker: str, step: str, until: datetime) -> bool:
        """Say that the work goes on. False if the issue is no longer this worker's."""
        ...

    def finish(
        self, issue_id: int, worker: str, summary: str, patch: str, now: datetime
    ) -> int | None:
        """Save the draft and return its number, or None if the issue was taken away."""
        ...

    def fail(self, issue_id: int, worker: str, problem: str) -> bool: ...

    def put_back(self, issue_id: int, worker: str, reason: str, until: datetime) -> None: ...


class RepairWorker:
    def __init__(
        self,
        queue: Queue,
        code: OwnCode,
        model: ModelProvider | None,
        clock: Clock,
        notifier: Notifier,
    ) -> None:
        self._queue = queue
        self._code = code
        self._model = model
        self._clock = clock
        self._notifier = notifier

    def work(self) -> None:
        """Draft a fix for one waiting issue, or return at once if there is none."""
        if self._model is None:
            return
        worker = uuid.uuid4().hex
        now = self._clock.now()
        issue = self._queue.claim(worker, now, now + CLAIM_LASTS, MAX_ATTEMPTS)
        if issue is None:
            return
        try:
            with logged_action("repair.draft"):
                self._draft(issue, worker, self._model)
        except PageError as error:
            if error.code in {"model_quota", "model_full"}:
                until = self._clock.now() + PAUSE
                self._queue.put_back(issue.id, worker, _NEEDS_CLOUD, until)
            else:
                self._queue.fail(issue.id, worker, error.message)
        except Exception as error:
            # The type only: exception text can contain private data.
            self._queue.fail(issue.id, worker, f"The agent failed ({type(error).__name__}).")

    def _draft(self, issue: Issue, worker: str, model: ModelProvider) -> None:
        stop = Stop()

        def on_step(step: str) -> None:
            until = self._clock.now() + CLAIM_LASTS
            if not self._queue.sign_in(issue.id, worker, step, until):
                stop.request()

        fix = draft_fix(issue, self._code.files(), model, stop, on_step)
        if stop.requested:
            return
        draft = self._queue.finish(issue.id, worker, fix.summary, fix.patch, self._clock.now())
        if draft is not None:
            self._notifier.send(
                f"I drafted a fix for issue {issue.id}: {issue.title}. Nothing has changed yet;"
                " it waits for your review under Repair on the web page.",
                f"repair.draft.{draft}",
            )
