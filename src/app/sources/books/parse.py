"""Read pages of books.toscrape.com into facts: catalogue listings and book details.

The functions take the response body and the page URL, so tests can feed them recorded
bodies; every URL they return is joined against the page's own URL.
"""

import logging
import re
from decimal import Decimal, InvalidOperation
from urllib.parse import urljoin

from app.sources.books.models import Book, BookDetail, Price
from scraper import TraceEvent, trace
from scraper.html import Document, Node, attribute, parse_html, text_of

logger = logging.getLogger(__name__)

# The word a rating node's class ends with, as 'p.star-rating Three'.
_RATINGS = {"zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5}

# A price as printed, such as '£51.77': a currency symbol, then the amount.
_PRICE = re.compile(r"^(?P<currency>[^\d.,]+)(?P<amount>\d[\d.,]*)$")


def _price(text: str | None) -> Price | None:
    """Read a price text such as '£51.77'; None when the text is no price."""
    if text is None:
        return None
    match = _PRICE.match(text)
    if match is None:
        logger.debug("unreadable price: %s", text)
        return None
    try:
        amount = Decimal(match["amount"].replace(",", ""))
    except InvalidOperation:
        logger.debug("unreadable price amount: %s", text)
        return None
    return Price(amount=amount, currency=match["currency"])


def _rating(node: Node | None) -> int:
    """Read the star rating from the classes of a rating node; unknown classes mean 0."""
    classes = (attribute(node, "class") or "").split()
    for name in classes:
        rating = _RATINGS.get(name.lower())
        if rating is not None:
            return rating
    return 0


def _rows(document: Document) -> dict[str, str]:
    """Read the label/value rows of the book's data table, by their label text."""
    return {
        label: value
        for row in document.css("table.table-striped tr")
        if (label := text_of(row.css_first("th"))) is not None
        and (value := text_of(row.css_first("td"))) is not None
    }


def _description(document: Document) -> str | None:
    """Read the description under its header; the page ends every one with ' ...more'."""
    text = text_of(document.css_first("#product_description + p"))
    return None if text is None else text.removesuffix("...more").strip() or None


def parse_catalogue(content: bytes | str, url: str) -> list[Book]:
    """Read one page of the catalogue listing: every complete book it shows."""
    document = parse_html(content)
    books = []
    for article in document.css("article.product_pod"):
        link = article.css_first("h3 a")
        # The link's text is cut short; its title attribute carries the whole title.
        title = attribute(link, "title") or text_of(link)
        price = _price(text_of(article.css_first("p.price_color")))
        if link is None or title is None or price is None:
            trace(logger, TraceEvent.PARSE_UNRECOGNIZED, url=url, part="catalogue book")
            continue
        books.append(
            Book(
                title=title,
                price=price,
                rating=_rating(article.css_first("p.star-rating")),
                url=urljoin(url, attribute(link, "href") or ""),
            ),
        )
    return books


def parse_book(content: bytes | str, url: str) -> BookDetail | None:
    """Read one book's detail page; None when the page shows no book."""
    document = parse_html(content)
    main = document.css_first("div.product_main")
    title = text_of(main.css_first("h1")) if main is not None else None
    price = _price(text_of(main.css_first("p.price_color"))) if main is not None else None
    if main is None or title is None or price is None:
        trace(logger, TraceEvent.PARSE_UNRECOGNIZED, url=url)
        return None
    return BookDetail(
        title=title,
        price=price,
        rating=_rating(main.css_first("p.star-rating")),
        availability=text_of(main.css_first("p.availability")) or "",
        description=_description(document),
        upc=_rows(document).get("UPC", ""),
    )
