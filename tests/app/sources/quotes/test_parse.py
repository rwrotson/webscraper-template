from app.sources.quotes import parse as p
from app.sources.quotes.models import Author
from scraper import SearchHit
from tests.conftest import load

LISTING = "GET https://quotes.toscrape.com/"
AUTHOR = "GET http://quotes.toscrape.com/author/Albert-Einstein/"
LISTING_URL = "https://quotes.toscrape.com/"

QUOTE = """
<div class="quote">
    <span class="text">“{text}”</span>
    <span>by <small class="author">{author}</small>
    <a href="/author/{slug}">(about)</a></span>
    <div class="tags"></div>
</div>
"""


def page(body: str = "") -> bytes:
    return f"<html><body>{body}</body></html>".encode()


def body(scenario: str, key: str) -> bytes:
    return str(load(scenario)[key]["body"]).encode()


def test_author_hits_of_the_recorded_listing() -> None:
    hits = p.author_hits(body("demo", LISTING), LISTING_URL)

    assert hits[0] == SearchHit(
        url="https://quotes.toscrape.com/author/Albert-Einstein",
        text="Albert Einstein",
    )
    assert all(hit.url.startswith("https://quotes.toscrape.com/author/") for hit in hits)
    assert len(hits) == len({hit.url for hit in hits})
    assert len(hits) > 1


def test_author_hits_are_distinct_per_author() -> None:
    content = page(
        QUOTE.format(text="a", author="Albert Einstein", slug="Albert-Einstein")
        + QUOTE.format(text="b", author="Albert Einstein", slug="Albert-Einstein")
        + QUOTE.format(text="c", author="Jane Austen", slug="Jane-Austen"),
    )

    hits = p.author_hits(content, LISTING_URL)

    assert [(hit.text, hit.url) for hit in hits] == [
        ("Albert Einstein", "https://quotes.toscrape.com/author/Albert-Einstein"),
        ("Jane Austen", "https://quotes.toscrape.com/author/Jane-Austen"),
    ]


def test_author_hits_without_quotes_are_empty() -> None:
    assert p.author_hits(page(), LISTING_URL) == []


def test_author_hits_skip_quotes_without_an_author_page() -> None:
    content = page(
        QUOTE.format(text="a", author="Albert Einstein", slug="Albert-Einstein")
        + '<div class="quote"><span class="text">“b”</span>'
        + '<span>by <small class="author">Nobody</small></span></div>',
    )

    hits = p.author_hits(content, LISTING_URL)

    assert [hit.text for hit in hits] == ["Albert Einstein"]


def test_author_of_the_recorded_page() -> None:
    author = p.parse_author(body("demo", AUTHOR), AUTHOR.removeprefix("GET "))

    assert isinstance(author, Author)
    assert author.name == "Albert Einstein"
    assert author.born == "March 14, 1879"
    assert author.location == "in Ulm, Germany"
    assert author.description is not None
    assert author.description.startswith("In 1879, Albert Einstein was born in Ulm")


def test_author_page_without_details_is_none() -> None:
    assert p.parse_author(page(), "u") is None


def test_author_page_without_a_title_is_none() -> None:
    content = page("<div class='author-details'></div>")

    assert p.parse_author(content, "u") is None


def test_author_page_without_the_optional_facts() -> None:
    content = page("<div class='author-details'><h3 class='author-title'>A</h3></div>")

    author = p.parse_author(content, "u")

    assert author is not None
    assert author == Author(name="A", born=None, location=None, description=None)
