"""Searches the web with Tavily, and turns web pages into plain text."""

import re
import time
from collections import deque
from collections.abc import Sequence
from html.parser import HTMLParser
from pathlib import Path

from pydantic import BaseModel, ValidationError

from page.adapters.internet.fetch import Answer, Fetcher
from page.adapters.keys import read_secret, save_secret
from page.core.errors import PageError
from page.core.ports import SearchResult

SEARCH_URL = "https://api.tavily.com/search"
KEY_NAME = "search-key"
MOST_RESULTS = 6
MOST_SEARCHES_A_DAY = 40
"""So that a task that starts over and over cannot use up a month of free searches."""
_LONGEST_RESULT = 600
_DAY = 24 * 60 * 60
_CHARSET = re.compile(r"charset=[\"']?([\w-]+)", re.IGNORECASE)
_UNSEEN = {"script", "style", "noscript", "template", "svg", "nav", "header", "footer", "form"}
_BLOCKS = {
    "p", "div", "br", "li", "tr", "h1", "h2", "h3", "h4", "h5", "h6", "section", "article",
    "blockquote", "pre", "table", "ul", "ol", "dt", "dd", "figcaption", "title",
}  # fmt: skip


class _Found(BaseModel):
    title: str = ""
    url: str
    content: str = ""


class _Results(BaseModel):
    results: list[_Found]


class OnlineWeb:
    def __init__(
        self, data_dir: Path, fetcher: Fetcher | None = None, search_url: str = SEARCH_URL
    ) -> None:
        self._data_dir = data_dir
        self._fetcher = fetcher or Fetcher()
        self._search_url = search_url
        self._searched_at: deque[float] = deque(maxlen=MOST_SEARCHES_A_DAY)

    @property
    def can_search(self) -> bool:
        """Whether a key is there. Pages can be opened without one."""
        try:
            return read_search_key(self._data_dir) is not None
        except PageError:
            return False

    def search(self, words: str) -> Sequence[SearchResult]:
        key = read_search_key(self._data_dir)
        if key is None:
            raise PageError("search_not_set_up", "No search key. Run `page search-key`.")
        now = time.monotonic()
        if len(self._searched_at) == MOST_SEARCHES_A_DAY and now - self._searched_at[0] < _DAY:
            raise PageError("search_quota", "That was enough searching for one day.")
        self._searched_at.append(now)
        answer = self._fetcher.post(
            self._search_url,
            {"query": words, "search_depth": "basic", "max_results": MOST_RESULTS},
            {"Authorization": f"Bearer {key}"},
        )
        if answer.status == 401:
            raise PageError("search_refused", "The search service refused the key.")
        if answer.status in {429, 432, 433}:
            raise PageError("search_quota", "The search service has no room left for now.")
        try:
            found = _Results.model_validate_json(answer.body).results
        except ValidationError:
            # Every other refusal looks different from results too.
            raise PageError("search_failed", "The search did not work.") from None
        return [
            SearchResult(item.title, item.url, item.content[:_LONGEST_RESULT]) for item in found
        ]

    def read(self, url: str) -> str:
        answer = self._fetcher.get(url)
        kind = answer.content_type.partition(";")[0].strip().lower()
        if kind in {"text/html", "application/xhtml+xml", ""}:
            text = page_text(_decoded(answer))
        elif kind.startswith("text/") or kind.endswith(("json", "xml")):
            text = _decoded(answer)
        else:
            raise PageError("web_not_text", "This address is not a page with text.")
        if not text.strip():
            raise PageError("web_no_text", "This page shows no text without running its scripts.")
        return text


def save_search_key(data_dir: Path, key: str) -> None:
    save_secret(data_dir, KEY_NAME, key, "Tavily")


def read_search_key(data_dir: Path) -> str | None:
    return read_secret(data_dir, KEY_NAME)


def page_text(html: str) -> str:
    """What a reader sees: no scripts, menus or forms, and a line for each block."""
    reader = _Reader()
    reader.feed(html)
    reader.close()
    lines = (" ".join(line.split()) for line in "".join(reader.parts).splitlines())
    return "\n".join(line for line in lines if line)


class _Reader(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self._unseen: list[str] = []
        """The open tags whose content nobody sees, outermost first."""

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        del attrs
        if tag in _UNSEEN:
            self._unseen.append(tag)
        elif tag in _BLOCKS:
            self.parts.append("\n")
        elif tag in {"td", "th"}:
            self.parts.append(" | ")

    def handle_endtag(self, tag: str) -> None:
        if tag in self._unseen:
            # Also ends whatever was left open inside it.
            del self._unseen[self._unseen.index(tag) :]
        elif tag in _BLOCKS:
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        if not self._unseen:
            self.parts.append(data)


def _decoded(answer: Answer) -> str:
    start = answer.body[:2048].decode("ascii", errors="ignore")
    named = _CHARSET.search(answer.content_type) or _CHARSET.search(start)
    try:
        return answer.body.decode(named[1] if named else "utf-8", errors="replace")
    except LookupError:
        return answer.body.decode(errors="replace")
