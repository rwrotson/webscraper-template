"""The books.toscrape.com source of the template."""

from app.sources.books.adapter import BooksAdapter, catalogue_url
from app.sources.books.models import Book, BookDetail, Price

__all__ = [
    "Book",
    "BookDetail",
    "BooksAdapter",
    "Price",
    "catalogue_url",
]
