"""The tools for repairs, and the sentences that run them without a model."""

from page.core.phrases import Number, Phrase, Text
from page.core.registry import Access, Registry, Tool
from page.modules.repair.models import (
    AddWish,
    ChosenIssue,
    CloseIssue,
    Issue,
    IssueDetails,
    IssueList,
    ListIssues,
    NoInput,
    Reword,
)
from page.modules.repair.service import RepairService


def add_tools(registry: Registry, service: RepairService) -> None:
    add, read = Access.ADD, Access.READ
    registry.add_tool(
        Tool(
            "repair_missing",
            "The owner wants something done that no part of P.A.G.E can do: note it, then say so.",
            add,
            AddWish,
            service.add_wish,
            always=True,
        )
    )
    registry.add_tool(
        Tool(
            "repair_list",
            "List P.A.G.E's own failures, missing abilities and drafted fixes.",
            read,
            ListIssues,
            service.issues,
        )
    )
    registry.add_tool(
        Tool(
            "repair_list_private",
            "List missing abilities that were noted in private conversations.",
            read,
            NoInput,
            service.private_wishes,
            private=True,
        )
    )
    registry.add_tool(
        Tool(
            "repair_show",
            "Show one issue and its drafted fix.",
            read,
            ChosenIssue,
            service.show,
        )
    )
    registry.add_tool(
        Tool(
            "repair_draft",
            "Let an agent draft a fix for an issue. It changes nothing in P.A.G.E.",
            add,
            ChosenIssue,
            service.want_draft,
        )
    )
    registry.add_tool(
        Tool(
            "repair_close",
            "Mark an issue as fixed or ignored, or open it again.",
            add,
            CloseIssue,
            service.close,
        )
    )
    registry.add_tool(
        Tool(
            "repair_reword",
            "Replace a private wish with a text that is not private, so that it can be drafted.",
            Access.NEEDS_APPROVAL,
            Reword,
            service.reword,
            service.describe_reword,
            private=True,
        )
    )
    _add_phrases(registry)


def _add_phrases(registry: Registry) -> None:
    number = {"issue_id": Number(1, 100_000)}
    registry.add_phrase(
        Phrase(
            "repair_list",
            (
                "what is (wrong|broken) [with you]",
                "(show|list) [me] [all|your|the|my] (issues|failures|repairs)",
                "what can't you do [yet]",
            ),
            _list,
            "show your issues",
        )
    )
    registry.add_phrase(
        Phrase("repair_show", ("show [me] issue {issue_id}",), _show, "show issue 3", number)
    )
    registry.add_phrase(
        Phrase(
            "repair_draft",
            ("(fix|repair) issue {issue_id}", "draft a fix for issue {issue_id}"),
            _queued,
            "fix issue 3",
            number,
        )
    )
    registry.add_phrase(
        Phrase(
            "repair_missing",
            ("wish {wish}",),
            _noted,
            "wish: read recipes aloud",
            {"wish": Text()},
            opening="wish:",
        )
    )


def _noted(issue: Issue) -> str:
    private = " It is private, so no agent gets it." if issue.private else ""
    return f"Noted as issue {issue.id}.{private}"


def _queued(issue: Issue) -> str:
    return f"An agent will draft a fix for issue {issue.id}. You review it before anything changes."


def _list(found: IssueList) -> str:
    lines = [
        f"{item.id}. {item.title} ({item.status.value}, {item.count}x)" for item in found.issues
    ]
    if found.more:
        lines.append(f"And {found.more} more.")
    if found.private_wishes_not_shown:
        lines.append(f"Private wishes not shown: {found.private_wishes_not_shown}.")
    return "\n".join(lines) or "I know of no problems."


def _show(details: IssueDetails) -> str:
    issue = details.issue
    lines = [f"{issue.id}. {issue.title} ({issue.status.value}, {issue.count}x)"]
    if issue.file:
        lines.append(f"In {issue.file}, function {issue.function}, line {issue.line}.")
    if issue.problem:
        lines.append(issue.problem)
    if details.draft is not None:
        lines += [details.draft.summary, f"Changes {', '.join(details.files)}."]
        if details.sensitive:
            lines.append(f"Look closely at {', '.join(details.sensitive)}.")
        lines.append("The whole draft is under Repair on the web page.")
    return "\n".join(lines)
