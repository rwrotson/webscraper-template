"""The books.toscrape.com source: catalogue listings and the details behind them."""

from app.sources.books import parse as p
from app.sources.books.models import Book, BookDetail
from scraper import HttpAdapter, NotFoundError, Response

# Pages of the catalogue: page-1.html, page-2.html, ..., page-50.html.
CATALOGUE = "https://books.toscrape.com/catalogue/page-{page}.html"


def catalogue_url(page: int = 1) -> str:
    """Return the URL of one page of the catalogue, numbered from 1."""
    return CATALOGUE.format(page=page)


class BooksAdapter(HttpAdapter):
    """The book catalogue of the books.toscrape.com scraping sandbox.

    An honest API-profile client reads both the listing and the detail pages; the site
    publishes no API of its own, but it is built to be scraped and answers plain httpx.
    """

    name = "books"
    group = "catalog"
    hosts = ("books.toscrape.com",)

    # Every page of the site names it in its title, so a challenge page never passes.
    required_marker = b"Books to Scrape"

    async def fetch(self, url: str) -> Response:
        """Fetch one page of this source and return its response."""
        return await self.client.get(url)

    async def listing(self, page: int = 1) -> list[Book]:
        """Read one page of the catalogue listing: the books it shows, in page order."""
        response = await self.client.get(catalogue_url(page))
        return p.parse_catalogue(response.content, response.url)

    async def book(self, url: str) -> BookDetail:
        """Read one book's detail page, from the URL a listing entry names."""
        response = await self.client.get(url)
        detail = p.parse_book(response.content, response.url)
        if detail is None:
            raise NotFoundError(f"no book at {url}", url=url)
        return detail
