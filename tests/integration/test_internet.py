"""Reading from the internet, against a server on this machine."""

import json
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path

import pytest
from fake_site import Page, Site, running_site

from page.adapters.internet.fetch import LARGEST_ANSWER, Fetcher
from page.adapters.internet.web import MOST_SEARCHES_A_DAY, OnlineWeb, page_text, save_search_key
from page.adapters.internet.world import OnlineWorld
from page.core.errors import PageError
from page.core.ports import FoundPlace, SearchResult, WeatherHour


@pytest.fixture
def site() -> Iterator[Site]:
    with running_site() as running:
        yield running


@pytest.fixture
def local() -> Fetcher:
    """May talk to this machine, unlike the real one."""
    return Fetcher(only_public=False)


@pytest.mark.parametrize(
    "address",
    ["127.0.0.1", "10.0.0.8", "192.168.1.1", "169.254.169.254", "0.0.0.1", "::1", "fd00::1",
     "::ffff:127.0.0.1", "::ffff:192.168.1.1", "2002:7f00:1::", "100.64.0.1", "224.0.0.1"],
)  # fmt: skip
def test_it_never_reaches_into_the_owners_network(address: str) -> None:
    def find(host: str, port: int) -> list[str]:
        assert (host, port) == ("innocent.example", 443)
        return ["93.184.215.14", address]

    fetcher = Fetcher(find)
    with pytest.raises(PageError, match="only public"):
        fetcher.get("https://innocent.example/")


@pytest.mark.parametrize(
    "url",
    ["file:///etc/passwd", "ftp://a.example/", "http://a.example:8080/", "https://me:pw@a.example/",
     "http://", "javascript:alert(1)", "http://a.example:port/", "/etc/passwd"],
)  # fmt: skip
def test_it_opens_only_web_addresses(url: str) -> None:
    with pytest.raises(PageError, match="only public"):
        Fetcher().get(url)


def test_redirects(site: Site, local: Fetcher) -> None:
    site.pages |= {
        "/old": Page(status=301, location="/new"),
        "/new": Page("hello"),
        "/loop": Page(status=302, location="/loop"),
        "/out": Page(status=302, location="file:///etc/passwd"),
    }
    answer = local.get(f"{site.url}/old")
    assert (answer.url, answer.body) == (f"{site.url}/new", b"hello")
    with pytest.raises(PageError, match="somewhere else"):
        local.get(f"{site.url}/loop")
    with pytest.raises(PageError, match="only public"):
        local.get(f"{site.url}/out")


def test_what_can_go_wrong(site: Site, local: Fetcher) -> None:
    site.pages["/big"] = Page("x" * (LARGEST_ANSWER + 1))
    with pytest.raises(PageError, match="too large"):
        local.get(f"{site.url}/big")
    with pytest.raises(PageError, match="404"):
        local.get(f"{site.url}/missing")
    with pytest.raises(PageError, match="cannot be reached"):
        local.get("http://127.0.0.1:9/")


def test_odd_characters_in_an_address(site: Site, local: Fetcher) -> None:
    site.pages["/caf%C3%A9%20au%20lait"] = Page("yes")
    assert local.get(f"{site.url}/café au lait?q=é b").body == b"yes"


RSS = """<?xml version="1.0"?><rss version="2.0"><channel><title>Invented</title>
<item><title>Rover &amp;amp; friends <![CDATA[<b>land</b>]]></title><link>https://a.example/1</link>
<pubDate>Tue, 01 Jan 2030 10:00:00 GMT</pubDate></item>
<item><title>Second</title><link>javascript:alert(1)</link></item>
<item><title> </title></item></channel></rss>"""
ATOM = """<feed xmlns="http://www.w3.org/2005/Atom"><entry><title>Third</title>
<link rel="self" href="https://a.example/self"/><link href="/3"/>
<updated>2030-01-01T09:00:00+01:00</updated></entry></feed>"""


def test_feeds(site: Site, local: Fetcher) -> None:
    site.pages |= {"/rss": Page(RSS), "/atom": Page(ATOM)}
    world = OnlineWorld(local)
    first, second = world.headlines(f"{site.url}/rss")
    assert (first.title, first.link) == ("Rover & friends land", "https://a.example/1")
    assert first.published_at == datetime(2030, 1, 1, 10, tzinfo=UTC)
    assert (second.link, second.published_at) == ("", None)
    [third] = world.headlines(f"{site.url}/atom")
    assert third.link == f"{site.url}/3"
    assert third.published_at == datetime(2030, 1, 1, 8, tzinfo=UTC)


BOMB = '<!DOCTYPE x [<!ENTITY a "aa">]><rss><item><title>&a;</title></item></rss>'


@pytest.mark.parametrize(
    "body", ["not xml", "<html><p></html>", BOMB, BOMB.encode("utf-16"), "", "<rss></rss>"]
)
def test_what_is_not_a_feed(site: Site, local: Fetcher, body: str | bytes) -> None:
    site.pages["/feed"] = Page(body)
    with pytest.raises(PageError, match=r"not a news feed|no headlines"):
        OnlineWorld(local).headlines(f"{site.url}/feed")


def test_weather_and_places(site: Site, local: Fetcher) -> None:
    hourly = {
        "time": [1893499200, 1893502800],
        "temperature_2m": [-1.5, None],
        "precipitation": [None, 0],
        "wind_gusts_10m": [80, 1],
        "weather_code": [66, 1],
    }
    place = {"name": "Springfield", "latitude": 1.5, "longitude": 2, "country": "Nowhere"}
    site.pages |= {
        "/forecast": Page(json.dumps({"hourly": hourly})),
        "/search": Page(json.dumps({"results": [{**place, "admin1": "Springfield"}]})),
    }
    world = OnlineWorld(local, f"{site.url}/forecast", f"{site.url}/search")
    assert world.find_place("Spring field") == [FoundPlace("Springfield, Nowhere", 1.5, 2)]
    at = datetime(2030, 1, 1, 12, tzinfo=UTC)
    assert world.weather(1.5, 2) == [WeatherHour(at, -1.5, 0, 80, 66)]
    site.pages["/forecast"] = Page("{}")
    with pytest.raises(PageError, match="unexpected"):
        world.weather(1.5, 2)
    site.pages["/search"] = Page("{}")
    assert world.find_place("Nowhere") == []


HTML = """<!doctype html><html><head><title>Tea &amp; more</title><style>p {}</style>
<script>if (1 < 2) alert("<p>no</p>")</script></head><body><nav><a href="/">Home</a></nav>
<h1>Green   tea</h1><p>It is <b>nice</b>.<br>Always.</p><table><tr><td>Price</td><td>5</td></tr>
</table><form>Search <input></form><footer>Imprint</footer></body></html>"""


def test_a_page_as_a_reader_sees_it() -> None:
    assert page_text(HTML) == "Tea & more\nGreen tea\nIt is nice.\nAlways.\n| Price | 5"
    assert page_text("<p>open <nav>menu <p>menu") == "open"


def test_reading_pages(site: Site, local: Fetcher, tmp_path: Path) -> None:
    web = OnlineWeb(tmp_path, local)
    site.pages |= {
        "/old": Page("<p>Caf\xe9".encode("latin-1"), kind="text/html; charset=ISO-8859-1"),
        "/named": Page('<meta charset="iso-8859-1"><p>Caf\xe9'.encode("latin-1"), kind="text/html"),
        "/odd": Page("<p>x", kind="text/html; charset=invented"),
        "/plain": Page("a < b", kind="text/plain"),
        "/picture": Page("x", kind="image/png"),
        "/empty": Page("<script>x</script>"),
    }
    read = [web.read(f"{site.url}{path}") for path in ("/old", "/named", "/odd", "/plain")]
    assert read == ["Café", "Café", "x", "a < b"]
    with pytest.raises(PageError, match="not a page with text"):
        web.read(f"{site.url}/picture")
    with pytest.raises(PageError, match="shows no text"):
        web.read(f"{site.url}/empty")


def test_searching(site: Site, local: Fetcher, tmp_path: Path) -> None:
    web = OnlineWeb(tmp_path, local, f"{site.url}/search")
    assert not web.can_search
    with pytest.raises(PageError, match="search-key"):
        web.search("tea")
    with pytest.raises(PageError, match="Tavily"):
        save_search_key(tmp_path, "short")
    save_search_key(tmp_path, "invented-key-0123456789")
    assert web.can_search
    found = {"title": "Tea", "url": "https://a.example/", "content": "x" * 1000, "score": 0.5}
    site.pages["/search"] = Page(json.dumps({"query": "tea", "results": [found]}))
    assert web.search("tea") == [SearchResult("Tea", "https://a.example/", "x" * 600)]
    [(headers, content)] = site.sent
    assert headers["Authorization"] == "Bearer invented-key-0123456789"
    assert content == {"query": "tea", "search_depth": "basic", "max_results": 6}
    for status, reason in ((401, "refused the key"), (432, "no room"), (500, "did not work")):
        site.pages["/search"] = Page("{}", status)
        with pytest.raises(PageError, match=reason):
            web.search("tea")
    # The key goes nowhere else.
    site.pages["/search"] = Page(status=307, location="/elsewhere")
    with pytest.raises(PageError, match="did not work"):
        web.search("tea")
    assert len(site.sent) == 5


def test_a_day_has_only_so_many_searches(site: Site, local: Fetcher, tmp_path: Path) -> None:
    save_search_key(tmp_path, "invented-key-0123456789")
    web = OnlineWeb(tmp_path, local, f"{site.url}/search")
    site.pages["/search"] = Page('{"results": []}')
    for _ in range(MOST_SEARCHES_A_DAY):
        web.search("tea")
    with pytest.raises(PageError, match="one day"):
        web.search("tea")
