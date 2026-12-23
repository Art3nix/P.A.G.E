"""The `page projects` command: copies a project's files out of the database."""

from argparse import ArgumentParser, Namespace
from pathlib import Path

from page.core.errors import PageError
from page.core.registry import Command, Registry
from page.modules.projects.service import ProjectService


def add_command(registry: Registry, service: ProjectService) -> None:
    def run(options: Namespace) -> str:
        return export(service, options.project, options.folder)

    registry.add_command(
        Command("projects", "write a project's files into a folder", _configure, run)
    )


def _configure(parser: ArgumentParser) -> None:
    actions = parser.add_subparsers(dest="action", required=True, metavar="action")
    exporting = actions.add_parser("export", help="write all files into a folder")
    exporting.add_argument("project")
    exporting.add_argument("folder", type=Path, help="a new or empty folder")


def export(service: ProjectService, project: str, folder: Path) -> str:
    """Write every file, but never over an existing one. Returns what to tell the owner."""
    files = service.all_files(project)
    try:
        if folder.exists() and any(folder.iterdir()):
            raise PageError("projects_folder_used", f"{folder} is not empty. Choose another.")
        for file in files:
            # The names were checked when the files were saved, so none can leave the folder.
            target = folder / file.name
            target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            with target.open("x", encoding="utf-8") as out:
                out.write(file.text)
    except OSError:
        raise PageError("projects_export_failed", f"Could not write to {folder}.") from None
    return f"Wrote {len(files)} files to {folder}."
