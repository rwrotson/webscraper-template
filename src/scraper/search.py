"""Search flow of an HTML source: search, pick the hit that matches, read its page."""

import logging
from abc import abstractmethod
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from difflib import SequenceMatcher
from urllib.parse import urljoin

from scraper.adapter import HttpAdapter
from scraper.core import NotFoundError, TraceEvent, trace
from scraper.http import HttpClient, Profile, Response

# Search results listed in a `search.pick` or `search.ranked` event.
TRACED_HITS = 25

# Text similarity at which a search result counts as a match.
MATCH_THRESHOLD = 0.85

logger = logging.getLogger(__name__)


def _comparison_key(text: str) -> str:
    """Build a comparison key: casefolded words separated by single spaces."""
    folded = "".join(char if char.isalnum() else " " for char in text.casefold())
    return " ".join(folded.split())


def text_similarity(left: str, right: str) -> float:
    """Compare two texts as casefolded word sequences, from 0 to 1."""
    if not left or not right:
        return 0.0
    return SequenceMatcher(None, _comparison_key(left), _comparison_key(right)).ratio()


@dataclass(frozen=True, slots=True)
class SearchHit:
    """One search result: its page and the text it lists."""

    url: str
    text: str


def pick_hit(reference: str, hits: Sequence[SearchHit]) -> SearchHit | None:
    """Return the first hit whose text is similar enough to the reference, if any."""
    seen: list[dict[str, object]] = []
    picked: SearchHit | None = None
    for hit in hits:
        score = text_similarity(reference, hit.text)
        seen.append({"url": hit.url, "text": hit.text, "score": score})
        if score >= MATCH_THRESHOLD:
            picked = hit
            break
    trace(
        logger,
        TraceEvent.SEARCH_RANKED,
        reference=reference,
        hits=seen[:TRACED_HITS],
        compared=len(seen),
    )
    trace(
        logger,
        TraceEvent.SEARCH_PICK,
        reference=reference,
        hits=seen[:TRACED_HITS],
        compared=len(seen),
        picked=None if picked is None else picked.url,
    )
    return picked


class SearchPageAdapter(HttpAdapter):
    """Base for HTML sources that search, pick a matching result, then read its page.

    The page comes from the URL the term names, or from a search, in that order.
    """

    profile = Profile.BROWSER

    @property
    def search_client(self) -> HttpClient:
        """Client used for search; sources with JSON feeds may override it."""
        return self.client

    async def fetch(self, url: str) -> Response:
        """Fetch one page of this source and return its response."""
        return await self.read_page(url)

    async def find(self, term: str) -> Response:
        """Find the page the term names or describes, and read it."""
        return await self.read_page(await self._page_url(term))

    async def _page_url(self, term: str) -> str:
        if self.resolves(term):
            return term
        url = await self.search(term)
        if url is None:
            raise NotFoundError(f"no matching {self.name} page")
        return url

    async def search(self, term: str) -> str | None:
        """Search the source and return the page of the best hit, if one matches."""
        url, params = self.search_request(term)
        response = await self.search_client.get(url, params=params)
        hit = pick_hit(term, self.search_hits(response.content, response.url))
        return None if hit is None else urljoin(response.url, hit.url)

    @abstractmethod
    def search_request(self, term: str) -> tuple[str, Mapping[str, str]]:
        """URL and query parameters of the search for a term."""

    @abstractmethod
    def search_hits(self, content: bytes, url: str) -> list[SearchHit]:
        """Read the results of a search page; their URLs may be relative to it."""

    @abstractmethod
    async def read_page(self, url: str) -> Response:
        """Read the page behind a URL; subclasses may reject a page that is not the one asked."""
