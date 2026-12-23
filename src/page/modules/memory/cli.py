"""The `page memory` command: copies the memory out as Markdown files."""

import argparse
import os
from pathlib import Path

from page.core.errors import PageError
from page.core.registry import Command, Registry
from page.modules.memory.service import MemoryService


def add_command(registry: Registry, service: MemoryService) -> None:
    def configure(parser: argparse.ArgumentParser) -> None:
        actions = parser.add_subparsers(dest="action", required=True, metavar="action")
        export = actions.add_parser("export", help="copy it into a new folder, as Markdown files")
        export.add_argument("folder", type=Path)

    def run(options: argparse.Namespace) -> str:
        folder: Path = options.folder
        files = service.export()
        try:
            folder.mkdir(mode=0o700, parents=True)
            for name, text in files.items():
                descriptor = os.open(folder / name, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
                with os.fdopen(descriptor, "w", encoding="utf-8") as file:
                    file.write(text)
        except FileExistsError:
            raise PageError("export_exists", f"{folder} exists already. Name a new one.") from None
        except OSError:
            raise PageError("export_failed", f"Could not write to {folder}.") from None
        return f"{len(files)} files are in {folder}. INDEX.md lists them."

    registry.add_command(Command("memory", "copy P.A.G.E's memory out", configure, run))
