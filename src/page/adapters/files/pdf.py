"""Turns a PDF into text: `python -m page.adapters.files.pdf < file.pdf`.

It runs as a separate program that `local.py` can stop, because a damaged PDF can keep a reader busy
forever or use up its memory. It prints a list of page numbers with their text, as JSON.
"""

import io
import json
import sys

from pypdf import PdfReader

MOST_PAGES = 2000


def read_pages(data: bytes) -> list[tuple[int, str]]:
    """Return the pages that hold text, counted from 1."""
    reader = PdfReader(io.BytesIO(data))
    pages: list[tuple[int, str]] = []
    for number, page in enumerate(reader.pages[:MOST_PAGES], 1):
        # Some PDFs hold half characters, which cannot be stored.
        text = page.extract_text().encode(errors="replace").decode()
        if text.strip():
            pages.append((number, text))
    return pages


if __name__ == "__main__":
    json.dump(read_pages(sys.stdin.buffer.read()), sys.stdout)
