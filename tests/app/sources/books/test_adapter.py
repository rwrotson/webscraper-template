from decimal import Decimal

import httpx
import pytest

from app.sources.books import BooksAdapter, catalogue_url
from app.sources.books.models import Book, BookDetail
from scraper import DISTRIBUTION, NotFoundError, Profile, SourceError, SourceState
from scraper.config import DEFAULT_CONTACT
from scraper.http import HttpResources, api_headers
from tests.conftest import fast_scrape_config, load
from tests.conftest import transport as replay

FIRST_DETAIL = "https://books.toscrape.com/catalogue/a-light-in-the-attic_1000/index.html"
# A page that passes the adapter's marker but shows no book.
NOT_A_BOOK = b"<html><title>Books to Scrape</title><body>closed</body></html>"


def make(
    handler: httpx.MockTransport | None = None,
    seen: list[str] | None = None,
) -> BooksAdapter:
    return BooksAdapter(
        fast_scrape_config(),
        HttpResources(transport=handler if handler is not None else replay("demo", seen)),
    )


@pytest.mark.asyncio
async def test_listing_reads_the_catalogue_page() -> None:
    seen: list[str] = []
    adapter = make(seen=seen)

    books = await adapter.listing()

    await adapter.aclose()
    assert len(seen) == 1
    assert seen[0] == "GET https://books.toscrape.com/catalogue/page-1.html"
    assert len(books) == 20
    assert all(isinstance(book, Book) for book in books)
    first = books[0]
    assert first.title == "A Light in the Attic"
    assert first.price.amount == Decimal("51.77")
    assert first.price.currency == "£"
    assert first.rating == 3
    assert first.url == FIRST_DETAIL


@pytest.mark.asyncio
async def test_book_reads_a_detail_page() -> None:
    seen: list[str] = []
    adapter = make(seen=seen)

    detail = await adapter.book(FIRST_DETAIL)

    await adapter.aclose()
    assert seen == [f"GET {FIRST_DETAIL}"]
    assert isinstance(detail, BookDetail)
    assert detail.title == "A Light in the Attic"
    assert detail.price.amount == Decimal("51.77")
    assert detail.rating == 3
    assert detail.availability == "In stock (22 available)"
    assert detail.upc == "a897fe39b1053632"
    assert detail.description is not None
    assert detail.description.startswith("It's hard to imagine a world")
    assert not detail.description.endswith("...more")


@pytest.mark.asyncio
async def test_a_page_without_a_book_is_not_found() -> None:
    adapter = make(httpx.MockTransport(lambda request: httpx.Response(200, content=NOT_A_BOOK)))

    with pytest.raises(NotFoundError, match="no book"):
        await adapter.book(FIRST_DETAIL)


@pytest.mark.asyncio
async def test_a_page_without_the_marker_is_refused() -> None:
    handler = httpx.MockTransport(
        lambda request: httpx.Response(200, content=b"<html>nothing here</html>"),
    )
    adapter = make(handler)

    with pytest.raises(SourceError, match="required page state missing"):
        await adapter.book(FIRST_DETAIL)


def test_status_and_access_of_the_api_profile() -> None:
    adapter = make()

    status = adapter.status()
    access = adapter.access()

    assert status.ready
    assert status.state is SourceState.READY
    assert access.api
    assert access.html_transports == []


def test_the_user_agent_is_the_honest_engine_one() -> None:
    adapter = make()

    spec = adapter.client_spec(Profile.API)

    # The adapter overrides no User-Agent of its own; the API profile's honest one,
    # <distribution>/<version> (+contact), rides every request of the source.
    assert "user-agent" not in spec.headers
    assert api_headers(DEFAULT_CONTACT)["user-agent"].startswith(f"{DISTRIBUTION}/")


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        ("https://books.toscrape.com/catalogue/page-1.html", True),
        ("https://www.books.toscrape.com/index.html", True),
        ("https://quotes.toscrape.com/", False),
        ("https://example.com/books", False),
        ("", False),
    ],
)
def test_resolves_the_hosts_of_the_source(url: str, expected: bool) -> None:
    assert make().resolves(url) is expected


@pytest.mark.parametrize("page", [1, 2, 50])
def test_catalogue_urls_are_numbered_from_one(page: int) -> None:
    assert catalogue_url(page) == (f"https://books.toscrape.com/catalogue/page-{page}.html")


def test_the_listing_fixture_is_recorded() -> None:
    body = str(load("demo")["GET https://books.toscrape.com/catalogue/page-1.html"]["body"])
    assert 'class="product_pod"' in body


@pytest.mark.asyncio
async def test_pages_are_decoded_with_their_declared_charset() -> None:
    page = (
        "<title>Books to Scrape</title><article class='product_pod'>"
        "<h3><a href='x' title='Кино'></a></h3><p class='price_color'>$1.00</p></article>"
        "<div class='product_main'><h1>Кино</h1><p class='price_color'>$1.00</p></div>"
    )
    adapter = make(
        httpx.MockTransport(
            lambda request: httpx.Response(
                200,
                content=page.encode("cp1251"),
                headers={"content-type": "text/html; charset=windows-1251"},
            ),
        ),
    )

    [book] = await adapter.listing()
    detail = await adapter.book(FIRST_DETAIL)

    await adapter.aclose()
    assert book.title == detail.title == "Кино"
    assert detail.price.currency == "$"
