import json
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Protocol
from urllib.parse import urlencode

from scraper.config import HttpSettings
from scraper.core import SourceError

# Headers of the transferred body, which a rendered page no longer is.
_BODY_HEADERS = frozenset({"content-encoding", "content-length"})
_CHARSET = re.compile(r"(;\s*charset\s*=\s*)(\"[^\"]*\"|[^;]*)", re.IGNORECASE)


class TransportError(SourceError):
    """The request failed before a response arrived."""


class ResponseTooLargeError(SourceError):
    """The response exceeded the configured size limit."""


class BrowserMode(StrEnum):
    """How a browser transport shows its pages, from the least to the most capable."""

    HEADLESS = "headless"
    HIDDEN = "hidden"
    HEADED = "headed"

    @property
    def rank(self) -> int:
        """Position in the order headless, hidden, headed."""
        return list(BrowserMode).index(self)

    @classmethod
    def of(cls, settings: HttpSettings) -> BrowserMode:
        """Resolve the mode from `browser_headless` and `browser_hidden`."""
        if settings.browser_headless:
            return cls.HEADLESS
        return cls.HIDDEN if settings.browser_hidden else cls.HEADED

    def settings(self) -> dict[str, bool]:
        """Return the `HttpSettings` fields that select this mode."""
        return {
            "browser_headless": self is BrowserMode.HEADLESS,
            "browser_hidden": self is BrowserMode.HIDDEN,
        }


@dataclass(frozen=True, slots=True)
class Request:
    """HTTP request as transports see it; headers are the caller's, not the profile's."""

    method: str
    url: str
    params: tuple[tuple[str, str], ...] = ()
    headers: tuple[tuple[str, str], ...] = ()
    body: bytes | None = None
    required_marker: bytes | None = None

    @property
    def full_url(self) -> str:
        """URL with the query string; `params` are added to the query the URL has."""
        if not self.params:
            return self.url
        base, hash_mark, fragment = self.url.partition("#")
        separator = "&" if "?" in base else "?"
        return f"{base}{separator}{urlencode(self.params)}{hash_mark}{fragment}"


@dataclass(frozen=True, slots=True)
class Response:
    """HTTP response with lowercase header names."""

    url: str
    status: int
    content: bytes
    headers: Mapping[str, str] = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        """Whether the status is 2xx."""
        return 200 <= self.status < 300  # noqa: PLR2004 -- the 2xx status range

    @property
    def text(self) -> str:
        """Body decoded with the charset of the Content-Type header, UTF-8 by default."""
        content_type = self.headers.get("content-type", "")
        charset = "utf-8"
        for part in content_type.split(";")[1:]:
            name, _, value = part.strip().partition("=")
            if name.lower() == "charset" and value:
                charset = value.strip("\"'")
        try:
            return self.content.decode(charset, "replace")
        except LookupError:
            return self.content.decode("utf-8", "replace")

    def json(self) -> object:
        """Body parsed as JSON."""
        return json.loads(self.content)


class Fetcher(Protocol):
    """Transport that performs one request without retries, caching, or rate limits."""

    @property
    def name(self) -> str:
        """Transport name used in logs and errors."""
        ...

    async def fetch(self, request: Request) -> Response:
        """Send the request; raise `TransportError` when no response arrives."""
        ...

    async def aclose(self) -> None:
        """Release connections, sessions, or browsers."""
        ...


def lower_headers(headers: Mapping[str, str]) -> dict[str, str]:
    """Return headers with lowercase names."""
    return {name.lower(): value for name, value in headers.items()}


def rendered_headers(headers: Mapping[str, str]) -> dict[str, str]:
    """Return lowercase headers that describe a browser's rendered UTF-8 content."""
    kept = {name: v for name, v in lower_headers(headers).items() if name not in _BODY_HEADERS}
    if "content-type" in kept:
        kept["content-type"] = _CHARSET.sub(r"\1utf-8", kept["content-type"])
    return kept
