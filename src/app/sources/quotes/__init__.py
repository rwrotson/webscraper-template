"""The quotes.toscrape.com source of the template."""

from app.sources.quotes.adapter import QuotesAdapter
from app.sources.quotes.models import Author

__all__ = [
    "Author",
    "QuotesAdapter",
]
