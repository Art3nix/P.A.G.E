"""The file tools, and the sentences that run them without a model."""

from page.core.phrases import Phrase, Text
from page.core.registry import Access, Registry, Tool
from page.modules.files.models import FolderList, NoInput, ReadFile, SearchFiles, SearchResult
from page.modules.files.service import FileService


def add_tools(registry: Registry, service: FileService) -> None:
    read = Access.READ
    registry.add_tool(
        Tool(
            "files_search",
            "Search the owner's own files: notes, documents, PDFs and project folders. Use it for"
            " what the owner wrote, decided, planned or keeps. Returns passages with their source.",
            read,
            SearchFiles,
            service.search,
            private=True,
            always=True,
        )
    )
    registry.add_tool(
        Tool(
            "files_read",
            "Read more of a file that files_search found.",
            read,
            ReadFile,
            service.read,
            private=True,
        )
    )
    registry.add_tool(
        Tool(
            "files_search_shared",
            "Search only those of the owner's folders that cloud models may see. If you have"
            " files_search, use that instead.",
            read,
            SearchFiles,
            service.search_shared,
        )
    )
    registry.add_tool(
        Tool(
            "files_read_shared",
            "Read more of a file that files_search_shared found.",
            read,
            ReadFile,
            service.read_shared,
        )
    )
    registry.add_tool(
        Tool(
            "files_folders",
            "List the owner's folders that can be searched.",
            read,
            NoInput,
            service.folders,
            private=True,
        )
    )
    registry.add_phrase(
        Phrase(
            "files_search",
            (
                "search [in] my (files|notes|documents) for {words}",
                "(find|look for|look up) {words} in my (files|notes|documents)",
                "what do my (files|notes|documents) say about {words}",
            ),
            _found,
            "what do my notes say about pricing",
            {"words": Text()},
        )
    )
    registry.add_phrase(
        Phrase(
            "files_folders",
            (
                "(which|what) (folders|files) can you (read|see|search)",
                "(show|list) my folders",
            ),
            describe_folders,
            "which folders can you read",
        )
    )


def describe_folders(found: FolderList) -> str:
    """One line per folder, for the chat and the command line."""
    lines: list[str] = []
    for folder in found.folders:
        line = f"- {folder.name}: {folder.files} files"
        if folder.unread:
            line += f", {folder.unread} of them unreadable"
        if folder.shared:
            line += ", cloud models may see it"
        if folder.problem:
            line += f". Not reachable now: {folder.problem}"
        lines.append(line)
    return "\n".join(lines) or "None yet. Add one with `page files add <folder>`."


def _found(result: SearchResult) -> str:
    parts = [f"{item.source}:\n{item.text}" for item in result.passages]
    if not parts:
        parts.append("I found nothing about that in your files.")
    return "\n\n".join([*parts, *([result.note] if result.note else [])])
