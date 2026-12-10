"""Read pages of quotes.toscrape.com into facts: the authors a listing names.

The site has no search of its own, so its quote listing doubles as the search results
page of the source: every quote it shows names an author, and an author's page is the
context of the quotes it holds. The functions take the response body and the page URL,
so tests can feed them recorded bodies.
"""

import logging
from urllib.parse import urljoin

from app.sources.quotes.models import Author
from scraper import SearchHit, TraceEvent, trace
from scraper.html import attribute, parse_html, text_of

logger = logging.getLogger(__name__)


def author_hits(content: bytes | str, url: str) -> list[SearchHit]:
    """Read the authors a quote listing names: one hit per author, in listing order.

    The hit's text is the author's name alone, so a searched name can reach the search
    flow's similarity threshold against it; the quote text beside it never would.
    """
    document = parse_html(content)
    hits: list[SearchHit] = []
    seen: set[str] = set()
    for quote in document.css("div.quote"):
        name = text_of(quote.css_first("small.author"))
        about = quote.css_first("a[href^='/author/']")
        page = attribute(about, "href") if about is not None else None
        if name is None or page is None or page in seen:
            continue
        seen.add(page)
        hits.append(SearchHit(url=urljoin(url, page), text=name))
    return hits


def parse_author(content: bytes | str, url: str) -> Author | None:
    """Read one author's page; None when the page shows no author."""
    document = parse_html(content)
    details = document.css_first("div.author-details")
    name = text_of(details.css_first("h3.author-title")) if details is not None else None
    if details is None or name is None:
        trace(logger, TraceEvent.PARSE_UNRECOGNIZED, url=url)
        return None
    return Author(
        name=name,
        born=text_of(details.css_first(".author-born-date")),
        location=text_of(details.css_first(".author-born-location")),
        description=text_of(details.css_first(".author-description")),
    )
