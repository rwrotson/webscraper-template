"""One scrape run of the application: its adapters over the engine's HTTP stack."""

import logging
import time
from collections.abc import Awaitable, Callable
from types import TracebackType
from typing import Self

from app.registry import build_adapters
from app.sources.books import BooksAdapter
from app.sources.quotes import QuotesAdapter
from scraper import (
    BlockedError,
    ConfigurationError,
    HttpAdapter,
    NotFoundError,
    RateLimitedError,
    ScrapeConfig,
    SourceError,
    TraceEvent,
    adapter_deadline,
    trace,
    trace_scope,
)
from scraper.http import HttpResources, open_cache

# The run journal routes the records of the scraper logger tree into the run's file, so
# the application rides the same logger prefix as the engine it runs on.
logger = logging.getLogger("scraper.app")

# Author the run looks up on the quotes source, and how many detail pages the books
# source reads behind its catalogue page.
DEMO_TERM = "Albert Einstein"
DEMO_DETAILS = 3

# Source errors and their kinds, as the `sources` map of a result and its journal show them.
_SOURCE_KINDS = (
    (NotFoundError, "not_found"),
    (BlockedError, "blocked"),
    (RateLimitedError, "rate_limited"),
)


def _source_kind(error: SourceError) -> str:
    """Map a source error to its kind, as the run journal's source column shows it."""
    return next((kind for cls, kind in _SOURCE_KINDS if isinstance(error, cls)), "failed")


async def _run_source[T](
    source: str,
    call: Callable[[], Awaitable[T]],
    seconds: float,
) -> tuple[str, str | None, T | None]:
    """Run one source operation within its deadline and capture its diagnostics.

    Every failure except cancellation becomes the kind and reason of its end, so the
    failure of one source never ends the run.
    """
    try:
        async with adapter_deadline(seconds):
            return "ok", None, await call()
    except TimeoutError:
        return "timeout", f"no answer within {seconds:g} s", None
    except SourceError as error:
        return _source_kind(error), str(error), None
    except Exception as error:
        logger.warning("%s failed", source, exc_info=True)
        return "failed", f"{type(error).__name__}: {error}", None


def _adapter_end(
    kind: str,
    reason: str | None,
    found: dict[str, object] | None,
    started: float,
) -> None:
    """Trace one adapter's end: the reason of its failure and the counts of its facts."""
    errors = [] if kind == "ok" else [{"kind": kind, "reason": reason}]
    facts = {key: value for key, value in (found or {}).items() if type(value) is int}
    trace(
        logger,
        TraceEvent.ADAPTER_END,
        duration_ms=round((time.monotonic() - started) * 1000),
        outcome="error" if errors else "ok",
        errors=errors,
        facts=facts,
    )


def _section_of(
    adapter: HttpAdapter,
    term: str,
    details: int,
) -> Callable[[], Awaitable[dict[str, object]]] | None:
    """The run's call into one adapter, which builds its section of the result; or None."""
    if isinstance(adapter, BooksAdapter):
        return lambda: _read_books(adapter, details)
    if isinstance(adapter, QuotesAdapter):
        return lambda: _read_quotes(adapter, term)
    return None


async def _read_books(adapter: BooksAdapter, details: int) -> dict[str, object]:
    """Read a catalogue page of the book source and the detail pages behind its first books."""
    listings = await adapter.listing()
    books = [await adapter.book(book.url) for book in listings[:details]]
    return {
        "listings": len(listings),
        "read": len(books),
        "books": [book.model_dump(mode="json") for book in books],
    }


async def _read_quotes(adapter: QuotesAdapter, term: str) -> dict[str, object]:
    """Find and read the author page a term names on the quotes source."""
    author = await adapter.author(term)
    return {"authors": 1, "author": author.model_dump(mode="json")}


class ScrapeClient:
    """One scrape run over the engine's HTTP stack; its adapters share the run's resources.

    Use it as an async context manager. `run` builds the adapters for the run and closes
    them in its `finally`, so per-run state does not carry over. The resources passed in
    are closed with the client: share none between runs.
    """

    def __init__(
        self,
        config: ScrapeConfig | None = None,
        *,
        resources: HttpResources | None = None,
    ) -> None:
        self._config = config or ScrapeConfig()
        self._resources = resources

    async def __aenter__(self) -> Self:
        if self._resources is None:
            self._resources = HttpResources(cache=open_cache(self._config.cache))
        elif self._resources.cache is None:
            # Resources handed in for their transport or limiters still take the cache
            # the settings describe, so a run with injected transports caches its pages.
            self._resources.cache = open_cache(self._config.cache)
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        await self.aclose()

    async def aclose(self) -> None:
        """Close the shared HTTP resources: their browsers, their connections and the cache."""
        resources, self._resources = self._resources, None
        if resources is not None:
            await resources.sessions.aclose()
            if resources.cache is not None:
                resources.cache.close()

    async def run(self, *, term: str = DEMO_TERM, details: int = DEMO_DETAILS) -> dict[str, object]:
        """Run the sources of the default source set and summarize what each found.

        The result maps every source to its end, and every source that ended well to its
        section: its fact counts and a few sample items.
        """
        if self._resources is None:
            raise RuntimeError("the client is not open; use 'async with ScrapeClient(...)'")
        config = self._config
        adapters = {adapter.name: adapter for adapter in build_adapters(config, self._resources)}
        unknown = [name for name in config.default_sources if name not in adapters]
        if unknown:
            raise ConfigurationError(f"unknown sources: {', '.join(unknown)}")

        sources: dict[str, str] = {}
        result: dict[str, object] = {"sources": sources}
        try:
            for name in config.default_sources:
                kind, section = await self._source(adapters[name], term, details)
                sources[name] = kind
                if section is not None:
                    result[name] = section
        finally:
            for adapter in adapters.values():
                await adapter.aclose()
        return result

    async def _source(
        self,
        adapter: HttpAdapter,
        term: str,
        details: int,
    ) -> tuple[str, dict[str, object] | None]:
        """Run one adapter within the run's deadline; return its end kind and its section."""
        status = adapter.status()
        kind: str
        reason: str | None
        found: dict[str, object] | None
        with trace_scope(source=adapter.name):
            started = time.monotonic()
            if not status.ready:
                kind, reason, found = "skipped", status.detail or status.state.value, None
            else:
                section = _section_of(adapter, term, details)
                if section is None:
                    raise ConfigurationError(f"the run reads no {adapter.name} pages")
                kind, reason, found = await _run_source(
                    adapter.name,
                    section,
                    self._config.adapter_timeout,
                )
            _adapter_end(kind, reason, found, started)
            return kind, None if found is None else found
