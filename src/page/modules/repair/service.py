"""The logic of the repair module: what counts as a problem, and what the owner decides about it."""

from collections.abc import Callable, Sequence
from datetime import datetime, timedelta
from typing import Protocol

from page.core.errors import PageError
from page.core.failures import Failure
from page.core.ports import Clock
from page.core.registry import Button, Row, Tile
from page.modules.repair.models import (
    CLOSED,
    LONGEST_WISH,
    AddWish,
    ChosenIssue,
    CloseIssue,
    Draft,
    Issue,
    IssueDetails,
    IssueList,
    Kind,
    ListIssues,
    NoInput,
    Outcome,
    Reword,
    Status,
)
from page.modules.repair.patches import changed_files, sensitive_files

MOST_LISTED = 30
MODEL_TROUBLE = frozenset(
    {"empty_promise", "input_invalid", "model_confused", "model_lost", "model_silent"}
)
"""Expected errors that still point at a weakness, such as a tool that models use wrongly. All other
expected errors are fine: P.A.G.E told the owner what is wrong."""
OFTEN = 3
"""How often one of those must happen before it is worth a draft."""
UNASKED_EVERY = timedelta(days=1)
"""P.A.G.E starts at most one draft in this time by itself, so the chat keeps its cloud quota."""
_SHOWN = 4


class Issues(Protocol):
    """Where issues and drafts are kept."""

    def add_failures(self, failures: Sequence[Failure], now: datetime) -> None: ...

    def add_wish(
        self,
        wish: str,
        now: datetime,
        *,
        private: bool,
        request_key: str | None = None,
        own_words: bool = False,
    ) -> Issue: ...

    def reword(self, issue_id: int, wish: str) -> None: ...

    def get(self, issue_id: int) -> Issue | None: ...

    def all(self) -> list[Issue]:
        """The latest first."""
        ...

    def draft(self, issue_id: int) -> Draft | None:
        """The newest draft of an issue."""
        ...

    def set_status(self, issue_id: int, status: Status) -> None: ...

    def want_draft(self, issue_id: int, now: datetime, *, unasked: bool = False) -> None: ...

    def last_unasked(self) -> datetime | None: ...

    def never_tried(self) -> list[Issue]: ...


class RepairService:
    def __init__(
        self,
        issues: Issues,
        clock: Clock,
        failures: Callable[[], list[Failure]],
        *,
        can_draft: bool,
    ) -> None:
        self._issues = issues
        self._clock = clock
        self._failures = failures
        self._can_draft = can_draft

    def collect(self) -> None:
        """Write down what failed in this process since the last time."""
        found = [item for item in self._failures() if item.crashed or item.code in MODEL_TROUBLE]
        if found:
            self._issues.add_failures(found, self._clock.now())

    def collect_quietly(self, _question: str, _private: bool) -> str:
        """Collect whenever a model is asked something. It has nothing to add to the question.

        Programs without regular jobs, such as the Discord bot, collect only here.
        """
        self.collect()
        return ""

    def choose(self) -> None:
        """Put the most pressing issue in the queue, if P.A.G.E may start one by itself now."""
        now = self._clock.now()
        last = self._issues.last_unasked()
        if not self._can_draft or (last is not None and now - last < UNASKED_EVERY):
            return
        issue = next((item for item in self._issues.never_tried() if _is_ripe(item)), None)
        if issue is not None:
            self._issues.want_draft(issue.id, now, unasked=True)

    def add_wish(self, request: AddWish) -> Issue:
        return self._issues.add_wish(
            request.wish,
            self._clock.now(),
            private=request.private,
            request_key=request.request_key,
        )

    def note_refusal(self, question: str, private: bool) -> None:
        """Keep what the owner asked when a model said that it cannot do that.

        These are the owner's own words, so no agent gets them before the owner has seen them.
        """
        words = " ".join(question.split())[:LONGEST_WISH].strip()
        if words:
            self._issues.add_wish(words, self._clock.now(), private=private, own_words=True)

    def issues(self, request: ListIssues) -> IssueList:
        found = [item for item in self._issues.all() if (item.status in CLOSED) == request.closed]
        shown = [item for item in found if not item.private]
        return IssueList(
            issues=shown[:MOST_LISTED],
            more=max(0, len(shown) - MOST_LISTED),
            private_wishes_not_shown=len(found) - len(shown),
        )

    def private_wishes(self, _: NoInput) -> IssueList:
        found = [item for item in self._issues.all() if item.private and item.status not in CLOSED]
        return IssueList(issues=found[:MOST_LISTED], more=max(0, len(found) - MOST_LISTED))

    def show(self, request: ChosenIssue) -> IssueDetails:
        issue = self._choose(request)
        draft = self._issues.draft(issue.id)
        if draft is None:
            return IssueDetails(issue=issue)
        return IssueDetails(
            issue=issue,
            draft=draft,
            files=changed_files(draft.patch),
            sensitive=sensitive_files(draft.patch),
        )

    def want_draft(self, request: ChosenIssue) -> Issue:
        """Let the agent work on an issue. Asking again while it waits or works changes nothing."""
        self._choose(request)
        if not self._can_draft:
            raise PageError("repair_no_model", "Drafting a fix needs a model, and none is set up.")
        self._issues.want_draft(request.issue_id, self._clock.now())
        return self._choose(request)

    def close(self, request: CloseIssue) -> Issue:
        """Mark an issue as fixed or ignored, which also stops the agent, or open it again."""
        issue = self._find(request)
        if request.outcome is not Outcome.REOPENED:
            self._issues.set_status(issue.id, Status(request.outcome.value))
        elif issue.status in CLOSED:
            drafted = self._issues.draft(issue.id) is not None
            self._issues.set_status(issue.id, Status.DRAFTED if drafted else Status.OPEN)
        closed = self._find(request)
        return closed.model_copy(update={"title": "(private)"}) if closed.private else closed

    def reword(self, request: Reword) -> Issue:
        self._rewordable(request)
        self._issues.reword(request.issue_id, request.wish)
        return self._choose(request)

    def describe_reword(self, request: Reword) -> str:
        self._rewordable(request)
        return (
            f"Replace wish {request.issue_id} with “{request.wish}”. This text is not"
            " private: a cloud model may get it, and it can end up in the code."
        )

    def briefing(self) -> list[str]:
        ready = [item for item in self._open() if item.status is Status.DRAFTED]
        return [f"A draft is ready for review: {item.id}. {item.title}" for item in ready[:_SHOWN]]

    def tile(self) -> Tile:
        rows = [
            Row(
                item.title,
                item.problem or item.step,
                _state(item),
                button=Button("Draft a fix", "repair_draft", {"issue_id": item.id})
                if self._can_draft and item.status in {Status.OPEN, Status.FAILED}
                else None,
            )
            for item in self._open()
            if item.status is not Status.DRAFTED
        ]
        return Tile("Repairs", rows[:_SHOWN])

    def waiting(self) -> list[Row]:
        """The drafted fixes that the owner has not reviewed yet."""
        return [
            Row(item.title, f"Issue {item.id}: a drafted fix to review")
            for item in self._open()
            if item.status is Status.DRAFTED
        ]

    def _open(self) -> Sequence[Issue]:
        found = [
            item for item in self._issues.all() if item.status not in CLOSED and not item.private
        ]
        return sorted(found, key=lambda item: item.status is not Status.DRAFTED)

    def _rewordable(self, request: ChosenIssue) -> None:
        if self._find(request).kind is not Kind.WISH:
            raise PageError("repair_not_a_wish", "Only a wish can be worded differently.")

    def _choose(self, request: ChosenIssue) -> Issue:
        issue = self._find(request)
        if issue.private:
            raise PageError(
                "repair_private",
                "That wish is private. Say it again without private details to have it drafted.",
            )
        return issue

    def _find(self, request: ChosenIssue) -> Issue:
        issue = self._issues.get(request.issue_id)
        if issue is None:
            raise PageError("repair_unknown", f"There is no issue {request.issue_id}.")
        return issue


def _is_ripe(issue: Issue) -> bool:
    return issue.kind is Kind.WISH or issue.code not in MODEL_TROUBLE or issue.count >= OFTEN


def _state(issue: Issue) -> str:
    if issue.status is Status.OPEN:
        return f"{issue.count}x" if issue.count > 1 else "new"
    return "no draft" if issue.status is Status.FAILED else issue.status.value
