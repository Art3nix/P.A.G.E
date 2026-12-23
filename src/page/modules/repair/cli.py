"""The `page repair` command: writes a drafted fix into a file, for review with Git."""

from argparse import ArgumentParser, Namespace
from pathlib import Path

from page.core.errors import PageError
from page.core.registry import Command, Registry
from page.modules.repair.models import ChosenIssue
from page.modules.repair.service import RepairService


def add_command(registry: Registry, service: RepairService) -> None:
    def run(options: Namespace) -> str:
        return export(service, options.issue, options.file)

    registry.add_command(Command("repair", "write a drafted fix into a file", _configure, run))


def _configure(parser: ArgumentParser) -> None:
    actions = parser.add_subparsers(dest="action", required=True, metavar="action")
    exporting = actions.add_parser("export", help="write the newest draft of an issue as a patch")
    exporting.add_argument("issue", type=int, help="the number of the issue")
    exporting.add_argument("file", type=Path, help="a new file, such as fix.patch")


def export(service: RepairService, issue_id: int, file: Path) -> str:
    """Write the patch, but never over an existing file. Returns what to tell the owner."""
    details = service.show(ChosenIssue(issue_id=issue_id))
    if details.draft is None:
        raise PageError("repair_no_draft", f"There is no draft for issue {issue_id} yet.")
    try:
        # Keep the line ends as they are, or Git cannot apply it on Windows.
        with file.open("x", encoding="utf-8", newline="") as out:
            out.write(details.draft.patch)
    except FileExistsError:
        raise PageError("repair_file_exists", f"{file} exists already. Choose another.") from None
    except OSError:
        raise PageError("repair_export_failed", f"Could not write {file}.") from None
    warning = (
        [f"Look closely at these, they keep P.A.G.E safe: {', '.join(details.sensitive)}"]
        if details.sensitive
        else []
    )
    return "\n".join(
        (
            details.draft.summary,
            "",
            f"Changes {', '.join(details.files)}. Nobody has run it yet.",
            *warning,
            f"Written to {file}. In a copy of the repository, on a new branch:",
            f"  git apply --3way {file}",
            "  uv run ruff check && uv run pyright && uv run pytest",
            "Read it for anything personal before you push it.",
        )
    )
