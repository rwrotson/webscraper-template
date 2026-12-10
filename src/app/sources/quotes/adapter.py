"""The quotes.toscrape.com source: author pages found through its quote listing."""

from collections.abc import Mapping

from app.sources.base import SectionRequest, SourceAdapter, as_mapping
from app.sources.quotes import parse as p
from app.sources.quotes.models import Author
from scraper import NotFoundError, Response, SearchHit, SearchPageAdapter

LISTING = "https://quotes.toscrape.com/"


class QuotesAdapter(SearchPageAdapter, SourceAdapter):
    """The author pages of the quotes.toscrape.com scraping sandbox.

    The site has no server-side search, so the search of this adapter reads the quote
    listing: the page that names the authors whose pages the run reads. A searched name
    is matched against the names the listing yields, and the matching author's page is
    read.
    """

    name = "quotes"
    group = "catalog"
    hosts = ("quotes.toscrape.com",)

    # Every page of the site names it in its title, so a challenge page never passes.
    required_marker = b"Quotes to Scrape"

    def search_request(self, term: str) -> tuple[str, Mapping[str, str]]:  # noqa: ARG002 -- fixed URL
        """The quote listing is the only page that names authors, so it is the search."""
        return LISTING, {}

    def search_hits(self, content: bytes, url: str) -> list[SearchHit]:
        """Return the authors the listing names, as the search results of a term."""
        return p.author_hits(content, url)

    async def read_page(self, url: str) -> Response:
        """Read one author's page behind its URL."""
        return await self.client.get(url)

    async def author(self, name: str) -> Author:
        """Find the author a name names and read the page the listing links to it."""
        response = await self.find(name)
        found = p.parse_author(response.text, response.url)
        if found is None:
            raise NotFoundError(f"no author at {response.url}", url=response.url)
        return found

    async def section(self, request: SectionRequest) -> dict[str, object]:
        """Find and read the author page the term names."""
        author = await self.author(request.term)
        return {"authors": 1, "author": author.model_dump(mode="json")}

    @staticmethod
    def describe(section: Mapping[str, object]) -> str:
        """Summarize the author with the birth place when the page names one."""
        author = as_mapping(section.get("author"))
        if author is None:
            return "no facts"
        born, location = author.get("born"), author.get("location")
        origin = f", born {born} {location}" if born and location else ""
        return f"{author.get('name')}{origin}"
