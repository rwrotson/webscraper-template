"""Facts read from the pages of quotes.toscrape.com."""

from pydantic import BaseModel, ConfigDict


class Author(BaseModel):
    """An author's page: who they are and when and where they were born."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    name: str
    born: str | None
    location: str | None
    description: str | None
