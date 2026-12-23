"""The files module: answers from the owner's own notes, documents and project folders."""

from datetime import timedelta
from importlib.resources import files

from page.core.ports import FolderReader
from page.core.registry import Job, Registry
from page.modules.files.cli import add_command
from page.modules.files.repository import SqliteFiles
from page.modules.files.service import FileService
from page.modules.files.tools import add_tools


def register(registry: Registry, reader: FolderReader) -> None:
    registry.set_topic(
        "the owner's notes, documents, PDFs and project folders",
        "file files folder note notes document pdf page wrote written write decide decided decision"
        " plan planned contract code read search source",
    )
    service = FileService(reader, SqliteFiles(registry.context.database), registry.context.clock)
    registry.add_migrations(files("page.modules.files") / "migrations")
    add_tools(registry, service)
    add_command(registry, service)
    registry.add_job(Job("files_look", service.look, every=timedelta(minutes=5)))
    registry.add_guidance(service.guidance)
