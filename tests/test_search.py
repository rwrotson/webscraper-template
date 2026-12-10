from collections.abc import Callable, Mapping
from typing import cast

import httpx
import pytest

from scraper import (
    HttpResources,
    NotFoundError,
    Response,
    ScrapeConfig,
    SearchHit,
    SearchPageAdapter,
    TraceEvent,
    pick_hit,
    text_similarity,
)
from scraper.search import MATCH_THRESHOLD

type Traced = Callable[[str], list[dict[str, object]]]

SEARCH = "https://example.org/search"


class _Shop(SearchPageAdapter):
    """Search results are lines of 'text|url'; a page holds its text."""

    name = "shop"
    hosts = ("example.org",)

    def search_request(self, term: str) -> tuple[str, Mapping[str, str]]:
        return SEARCH, {"q": term}

    def search_hits(self, content: bytes, url: str) -> list[SearchHit]:
        hits: list[SearchHit] = []
        for line in content.decode().splitlines():
            text, page = line.split("|")
            hits.append(SearchHit(url=page, text=text))
        return hits

    async def read_page(self, url: str) -> Response:
        return await self.client.get(url)


def shop(pages: dict[str, str], requested: list[str]) -> _Shop:
    """Build the shop over canned pages; requests are recorded."""

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        requested.append(url)
        page = pages.get(url.split("?", maxsplit=1)[0])
        return httpx.Response(200, text=page) if page is not None else httpx.Response(404)

    return _Shop(ScrapeConfig(), HttpResources(transport=httpx.MockTransport(handler)))


async def found(adapter: _Shop, term: str) -> Response:
    try:
        return await adapter.find(term)
    finally:
        await adapter.aclose()


def hit(text: str, url: str) -> SearchHit:
    return SearchHit(url=url, text=text)


def test_text_similarity_normalizes_case_punctuation_and_spacing() -> None:
    assert text_similarity("Burial — Archangel!", "burial  archangel") == 1.0
    assert text_similarity("St. Anger", "st anger") == 1.0
    assert text_similarity("Missing", "Missing (Todd Terry remix)") < MATCH_THRESHOLD
    assert text_similarity("Missing", "Driving") < MATCH_THRESHOLD
    assert text_similarity("", "Missing") == 0.0
    assert text_similarity("Missing", "") == 0.0


def test_pick_hit_takes_the_first_hit_above_the_threshold() -> None:
    hits = [
        hit("Driving", "/driving"),
        hit("Missing (Todd Terry remix)", "/remix"),
        hit("Missing", "/missing"),
        hit("Missing", "/missing-again"),
    ]

    assert pick_hit("Missing", hits) == hit("Missing", "/missing")


def test_pick_hit_without_a_hit_above_the_threshold_returns_none() -> None:
    assert pick_hit("Missing", [hit("Driving", "/driving")]) is None
    assert pick_hit("Missing", []) is None


def test_pick_hit_traces_the_hits_it_compared(traced: Traced) -> None:
    pick_hit(
        "Missing",
        [hit("Driving", "/driving"), hit("Missing", "/missing"), hit("Untrue", "/untrue")],
    )

    [ranked] = traced(TraceEvent.SEARCH_RANKED)
    [picked] = traced(TraceEvent.SEARCH_PICK)
    assert ranked["reference"] == "Missing"
    assert ranked["compared"] == 2
    assert "picked" not in ranked
    assert picked["reference"] == "Missing"
    assert picked["compared"] == 2
    assert picked["picked"] == "/missing"
    hits = cast(list[dict[str, object]], picked["hits"])
    assert [(entry["url"], entry["text"]) for entry in hits] == [
        ("/driving", "Driving"),
        ("/missing", "Missing"),
    ]
    assert ranked["hits"] == picked["hits"]


@pytest.mark.asyncio
async def test_find_reads_a_resolved_url_without_searching() -> None:
    requested: list[str] = []
    url = "https://example.org/missing"

    response = await found(shop({url: "the page"}, requested), url)

    assert response.url == url
    assert response.content == b"the page"
    assert requested == [url]


@pytest.mark.asyncio
async def test_find_searches_picks_a_hit_and_reads_its_page(traced: Traced) -> None:
    requested: list[str] = []
    pages = {
        SEARCH: "Driving|/driving\nMissing|/missing",
        "https://example.org/missing": "the page",
    }

    response = await found(shop(pages, requested), "Missing")

    assert response.url == "https://example.org/missing"
    assert response.content == b"the page"
    assert requested == [f"{SEARCH}?q=Missing", "https://example.org/missing"]
    [picked] = traced(TraceEvent.SEARCH_PICK)
    assert picked["picked"] == "/missing"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("term", "results"),
    [
        ("Missing", "Untrue|/untrue"),
        ("Missing", ""),
        ("https://other.net/missing", "Untrue|/untrue"),
    ],
)
async def test_find_without_a_matching_hit_is_not_found(term: str, results: str) -> None:
    adapter = shop({SEARCH: results}, [])

    with pytest.raises(NotFoundError, match="no matching shop page"):
        await found(adapter, term)


@pytest.mark.asyncio
async def test_fetch_reads_one_page_through_the_read_hook() -> None:
    requested: list[str] = []
    adapter = shop({"https://example.org/missing": "the page"}, requested)

    try:
        response = await adapter.fetch("https://example.org/missing")
    finally:
        await adapter.aclose()

    assert response.content == b"the page"
    assert requested == ["https://example.org/missing"]


def test_the_search_client_is_the_page_client() -> None:
    adapter = shop({}, [])

    assert adapter.search_client is adapter.client
