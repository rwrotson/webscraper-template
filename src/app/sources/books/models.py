"""Facts read from the pages of books.toscrape.com."""

from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field


class _Model(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class Price(_Model):
    """A price as the catalogue prints it, split into its currency symbol and amount."""

    amount: Decimal
    currency: str


class Book(_Model):
    """One book of a catalogue listing page."""

    title: str
    price: Price
    rating: int = Field(ge=0, le=5, description="Star rating, from 0 to 5")
    url: str = Field(description="URL of the book's detail page, absolute")


class BookDetail(_Model):
    """A book's own page: the listing's facts plus its stock, description and UPC."""

    title: str
    price: Price
    rating: int = Field(ge=0, le=5, description="Star rating, from 0 to 5")
    availability: str
    description: str | None
    upc: str
