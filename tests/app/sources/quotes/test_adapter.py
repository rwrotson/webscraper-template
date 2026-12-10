import httpx
import pytest

from app.sources.quotes import QuotesAdapter
from app.sources.quotes.models import Author
from scraper import NotFoundError, SearchHit, SourceError, SourceState
from scraper.http import HttpResources
from tests.conftest import fast_scrape_config, load
from tests.conftest import transport as replay

LISTING = "https://quotes.toscrape.com/"
AUTHOR_PAGE = "http://quotes.toscrape.com/author/Albert-Einstein/"
NOT_AN_AUTHOR = b"<html><title>Quotes to Scrape</title><body>gone</body></html>"


def make(
    handler: httpx.MockTransport | None = None,
    seen: list[str] | None = None,
) -> QuotesAdapter:
    return QuotesAdapter(
        fast_scrape_config(),
        HttpResources(transport=handler if handler is not None else replay("demo", seen)),
    )


@pytest.mark.asyncio
async def test_author_searches_picks_and_reads() -> None:
    seen: list[str] = []
    adapter = make(seen=seen)

    author = await adapter.author("Albert Einstein")

    await adapter.aclose()
    assert seen == [
        f"GET {LISTING}",
        "GET https://quotes.toscrape.com/author/Albert-Einstein",
        f"GET {AUTHOR_PAGE}",
    ]
    assert isinstance(author, Author)
    assert author.name == "Albert Einstein"
    assert author.born == "March 14, 1879"
    assert author.location == "in Ulm, Germany"
    assert author.description is not None
    assert author.description.startswith("In 1879, Albert Einstein was born")


@pytest.mark.asyncio
async def test_find_of_an_author_the_listing_does_not_name_finds_nothing() -> None:
    adapter = make()

    with pytest.raises(NotFoundError, match="no matching quotes page"):
        await adapter.author("Nobody McDermid")

    await adapter.aclose()


@pytest.mark.asyncio
async def test_find_reads_the_page_of_a_url_that_resolves() -> None:
    seen: list[str] = []
    adapter = make(seen=seen)

    response = await adapter.find(AUTHOR_PAGE)

    await adapter.aclose()
    assert seen == [f"GET {AUTHOR_PAGE}"]
    assert response.ok


@pytest.mark.asyncio
async def test_a_page_without_the_marker_is_refused() -> None:
    handler = httpx.MockTransport(
        lambda request: httpx.Response(200, content=b"<html>nothing here</html>"),
    )
    adapter = make(handler)

    with pytest.raises(SourceError, match="required page state missing"):
        await adapter.find(AUTHOR_PAGE)


@pytest.mark.asyncio
async def test_a_page_without_an_author_is_not_found() -> None:
    # The search must succeed, so the author page is what lacks the author: the
    # listing answers the search, every other page refuses to name one.
    listing = str(load("demo")[f"GET {LISTING}"]["body"]).encode()

    def handler(request: httpx.Request) -> httpx.Response:
        if str(request.url) == LISTING:
            return httpx.Response(200, content=listing)
        return httpx.Response(200, content=NOT_AN_AUTHOR)

    adapter = make(httpx.MockTransport(handler))

    with pytest.raises(NotFoundError, match="no author"):
        await adapter.author("Albert Einstein")


def test_the_search_reads_the_listing_and_returns_its_authors() -> None:
    adapter = make()
    url, params = adapter.search_request("Albert Einstein")

    assert (url, dict(params)) == (LISTING, {})
    hits = adapter.search_hits(
        str(load("demo")[f"GET {LISTING}"]["body"]).encode(),
        LISTING,
    )

    assert hits[0] == SearchHit(
        url="https://quotes.toscrape.com/author/Albert-Einstein",
        text="Albert Einstein",
    )
    assert len(hits) == len({hit.url for hit in hits})


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        ("https://quotes.toscrape.com/", True),
        ("https://quotes.toscrape.com/author/Albert-Einstein", True),
        ("https://books.toscrape.com/", False),
        ("", False),
    ],
)
def test_resolves_the_hosts_of_the_source(url: str, expected: bool) -> None:
    assert make().resolves(url) is expected


def test_status_is_ready() -> None:
    assert make().status().state is SourceState.READY


@pytest.mark.asyncio
async def test_an_author_is_decoded_with_the_declared_charset() -> None:
    listing = str(load("demo")[f"GET {LISTING}"]["body"]).encode()
    page = (
        "<title>Quotes to Scrape</title><div class='author-details'>"
        "<h3 class='author-title'>Эйнштейн</h3></div>"
    )

    def handler(request: httpx.Request) -> httpx.Response:
        if str(request.url) == LISTING:
            return httpx.Response(200, content=listing)
        return httpx.Response(
            200,
            content=page.encode("cp1251"),
            headers={"content-type": "text/html; charset=windows-1251"},
        )

    adapter = make(httpx.MockTransport(handler))

    author = await adapter.author("Albert Einstein")

    await adapter.aclose()
    assert author.name == "Эйнштейн"
