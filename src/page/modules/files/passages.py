"""Cuts the text of a file into passages that are short enough to quote."""

import re
from collections.abc import Iterator, Sequence

from page.core.ports import FilePage
from page.modules.files.models import Passage

LONGEST_PASSAGE = 600
MOST_PASSAGES = 20_000
"""Of one file. About ten million letters."""
_LONGEST_HEADING = 100
_HEADING = re.compile(r"#{1,6}\s+(.+?)[\s#]*")


def cut(name: str, pages: Sequence[FilePage]) -> list[Passage]:
    """Cut at headings and empty lines where possible. A passage never crosses a page."""
    markdown = name.lower().endswith((".md", ".markdown"))
    passages: list[Passage] = []
    for page in pages:
        for passage in _cut_page(page, markdown=markdown):
            if len(passages) == MOST_PASSAGES:
                return passages
            passages.append(passage)
    return passages


def _cut_page(page: FilePage, *, markdown: bool) -> Iterator[Passage]:
    heading = ""
    fenced = False
    kept: list[str] = []
    first = 1

    def passage() -> Iterator[Passage]:
        text = "\n".join(kept).strip("\n")
        if text.strip():
            yield Passage(heading=heading, text=text, page=page.number, line=first)
        kept.clear()

    for number, line in enumerate(page.text.splitlines(), 1):
        if markdown and line.lstrip().startswith(("```", "~~~")):
            fenced = not fenced
        # A comment in a code example also starts with "#".
        title = _HEADING.fullmatch(line) if markdown and not fenced else None
        size = sum(len(item) + 1 for item in kept)
        paragraph_ends = not line.strip() and size > LONGEST_PASSAGE // 2
        if title or paragraph_ends or size + len(line) > LONGEST_PASSAGE:
            yield from passage()
        if title:
            heading = title[1][:_LONGEST_HEADING]
        for piece in _pieces(line.rstrip()):
            if sum(len(item) + 1 for item in kept) + len(piece) > LONGEST_PASSAGE:
                yield from passage()
            if not kept:
                if not piece:
                    continue
                first = number
            kept.append(piece)
    yield from passage()


def _pieces(line: str) -> list[str]:
    """Cut a line that is longer than a passage, between words if there are any."""
    pieces: list[str] = []
    while len(line) > LONGEST_PASSAGE:
        end = line.rfind(" ", 1, LONGEST_PASSAGE)
        end = LONGEST_PASSAGE if end == -1 else end
        pieces.append(line[:end])
        line = line[end:].lstrip()
    return [*pieces, line]
