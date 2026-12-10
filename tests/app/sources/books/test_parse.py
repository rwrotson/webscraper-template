from decimal import Decimal

from app.sources.books import parse as p
from app.sources.books.models import Book, BookDetail, Price
from tests.conftest import load

LISTING = "GET https://books.toscrape.com/catalogue/page-1.html"
FIRST_DETAIL = "GET https://books.toscrape.com/catalogue/a-light-in-the-attic_1000/index.html"
PAGE = "https://books.toscrape.com/catalogue/page-1.html"

ARTICLE = """
<article class="product_pod">
    <p class="star-rating Three"><i class="icon-star"></i></p>
    <h3><a href="{href}" title="{title}">{title}</a></h3>
    <p class="price_color">{price}</p>
    <p class="instock availability">In stock</p>
</article>
"""


def page(body: str = "") -> bytes:
    return f"<html><body>{body}</body></html>".encode()


def body(scenario: str, key: str) -> bytes:
    return str(load(scenario)[key]["body"]).encode()


def test_catalogue_of_the_recorded_page() -> None:
    books = p.parse_catalogue(body("demo", LISTING), PAGE)

    assert len(books) == 20
    assert all(isinstance(book, Book) for book in books)
    first = books[0]
    assert first.title == "A Light in the Attic"
    assert first.price == Price(amount=Decimal("51.77"), currency="£")
    assert first.rating == 3
    assert first.url == "https://books.toscrape.com/catalogue/a-light-in-the-attic_1000/index.html"
    assert books[1].rating == 1


def test_catalogue_joins_the_detail_links_against_the_page() -> None:
    books = p.parse_catalogue(
        page(ARTICLE.format(href="x_1/index.html", title="X", price="£1.00")), PAGE
    )

    assert books[0].url == "https://books.toscrape.com/catalogue/x_1/index.html"


def test_catalogue_without_articles_is_empty() -> None:
    assert p.parse_catalogue(page(), PAGE) == []


def test_catalogue_skips_incomplete_articles() -> None:
    good = ARTICLE.format(href="x_1/index.html", title="X", price="£1.00")
    no_price = ARTICLE.format(href="x_2/index.html", title="Y", price="free")
    no_link = '<article class="product_pod"><p class="price_color">£2.00</p></article>'

    books = p.parse_catalogue(page(good + no_price + no_link), PAGE)

    assert [book.title for book in books] == ["X"]


def test_catalogue_reads_unknown_ratings_as_zero() -> None:
    unrated = ARTICLE.format(href="x_1/index.html", title="X", price="£1.00").replace(
        "star-rating Three",
        "star-rating Many",
    )

    [book] = p.parse_catalogue(page(unrated), PAGE)

    assert book.rating == 0


def test_catalogue_reads_the_link_title_attribute() -> None:
    cut = ARTICLE.format(href="x_1/index.html", title="The Whole Title", price="£1.00").replace(
        ">The Whole Title</a>",
        ">The Whole…</a>",
    )

    [book] = p.parse_catalogue(page(cut), PAGE)

    assert book.title == "The Whole Title"


def test_book_of_the_recorded_page() -> None:
    detail = p.parse_book(
        body("demo", FIRST_DETAIL),
        "https://books.toscrape.com/catalogue/a-light-in-the-attic_1000/index.html",
    )

    assert isinstance(detail, BookDetail)
    assert detail.title == "A Light in the Attic"
    assert detail.price == Price(amount=Decimal("51.77"), currency="£")
    assert detail.rating == 3
    assert detail.availability == "In stock (22 available)"
    assert detail.upc == "a897fe39b1053632"
    assert detail.description is not None
    assert detail.description.startswith("It's hard to imagine a world")
    assert detail.description.endswith("you never sounded so good.")


def test_book_without_the_main_block_is_none() -> None:
    assert p.parse_book(page("<table class='table-striped'></table>"), "u") is None


def test_book_without_a_price_is_none() -> None:
    content = page(
        "<div class='product_main'><h1>Book</h1><p class='price_color'>free</p></div>",
    )

    assert p.parse_book(content, "u") is None


def test_book_without_a_description_or_table_rows() -> None:
    content = page(
        "<div class='product_main'><h1>Book</h1>"
        "<p class='price_color'>£1.00</p>"
        "<p class='star-rating One'></p>"
        "<p class='instock availability'>In stock</p></div>",
    )

    detail = p.parse_book(content, "u")

    assert detail is not None
    assert detail.description is None
    assert detail.upc == ""
    assert detail.availability == "In stock"
    assert detail.rating == 1


def test_book_strips_the_more_suffix_of_the_description() -> None:
    content = page(
        "<div class='product_main'><h1>Book</h1>"
        "<p class='price_color'>£1.00</p></div>"
        "<div id='product_description'><h2>Product Description</h2></div>"
        "<p>Good book. ...more</p>",
    )

    detail = p.parse_book(content, "u")

    assert detail is not None
    assert detail.description == "Good book."
