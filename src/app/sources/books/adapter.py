"""The books.toscrape.com source: catalogue listings and the details behind them."""

from collections.abc import Mapping

from app.sources.base import SectionRequest, SourceAdapter, as_list, as_mapping
from app.sources.books import parse as p
from app.sources.books.models import Book, BookDetail
from scraper import NotFoundError

# Pages of the catalogue: page-1.html, page-2.html, ..., page-50.html.
CATALOGUE = "https://books.toscrape.com/catalogue/page-{page}.html"


def catalogue_url(page: int = 1) -> str:
    """Return the URL of one page of the catalogue, numbered from 1."""
    return CATALOGUE.format(page=page)


def _book_line(book: Mapping[str, object]) -> str:
    """One book of a section, with its price and rating."""
    price = as_mapping(book.get("price"))
    amount = price.get("amount") if price is not None else None
    currency = price.get("currency") if price is not None else None
    cost = f"{currency}{amount}" if amount is not None and currency is not None else "?"
    return f"{book.get('title')} ({cost}, {book.get('rating')}/5)"


class BooksAdapter(SourceAdapter):
    """The book catalogue of the books.toscrape.com scraping sandbox.

    An honest API-profile client reads both the listing and the detail pages; the site
    publishes no API of its own, but it is built to be scraped and answers plain httpx.
    """

    name = "books"
    group = "catalog"
    hosts = ("books.toscrape.com",)

    # Every page of the site names it in its title, so a challenge page never passes.
    required_marker = b"Books to Scrape"

    async def listing(self, page: int = 1) -> list[Book]:
        """Read one page of the catalogue listing: the books it shows, in page order."""
        response = await self.client.get(catalogue_url(page))
        return p.parse_catalogue(response.text, response.url)

    async def book(self, url: str) -> BookDetail:
        """Read one book's detail page, from the URL a listing entry names."""
        response = await self.client.get(url)
        detail = p.parse_book(response.text, response.url)
        if detail is None:
            raise NotFoundError(f"no book at {url}", url=url)
        return detail

    async def section(self, request: SectionRequest) -> dict[str, object]:
        """Read a catalogue page and the detail pages behind its first books."""
        listings = await self.listing()
        books = [await self.book(book.url) for book in listings[: request.details]]
        return {
            "listings": len(listings),
            "read": len(books),
            "books": [book.model_dump(mode="json") for book in books],
        }

    @staticmethod
    def describe(section: Mapping[str, object]) -> str:
        """Summarize the listing count and the books read."""
        books = [book for item in as_list(section.get("books")) if (book := as_mapping(item))]
        line = f"{section.get('listings')} listings, {len(books)} read"
        return f"{line}: " + "; ".join(_book_line(book) for book in books) if books else line
