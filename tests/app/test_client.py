import asyncio
import sqlite3
from collections.abc import Callable
from pathlib import Path

import httpx
import pytest

from app.client import DEMO_TERM, ScrapeClient, _run_source
from app.settings import AppSources
from app.sources.base import SourceAdapter
from app.sources.books import BooksAdapter
from app.sources.quotes import QuotesAdapter
from scraper import BlockedError, ConfigurationError, NotFoundError, ScrapeConfig
from scraper.http import HttpResources
from tests.conftest import fast_scrape_config
from tests.conftest import transport as replay

type Traced = Callable[[str], list[dict[str, object]]]

pytestmark = pytest.mark.asyncio


async def run(
    config: ScrapeConfig | None = None,
    seen: list[str] | None = None,
    *,
    term: str = DEMO_TERM,
) -> dict[str, object]:
    config = config if config is not None else fast_scrape_config()
    async with ScrapeClient(
        config,
        resources=HttpResources(transport=replay("demo", seen)),
    ) as client:
        return await client.run(term=term)


async def test_run_replays_the_demo_scenario() -> None:
    seen: list[str] = []
    result = await run(seen=seen)

    assert result["sources"] == {"books": "ok", "quotes": "ok"}
    assert len(seen) == 7

    books = result["books"]
    assert isinstance(books, dict)
    assert books["listings"] == 20
    assert books["read"] == 3
    samples = books["books"]
    assert isinstance(samples, list)
    assert len(samples) == 3

    quotes = result["quotes"]
    assert isinstance(quotes, dict)
    author = quotes["author"]
    assert isinstance(author, dict)
    assert author["name"] == "Albert Einstein"


async def test_run_returns_no_section_for_a_source_that_found_nothing() -> None:
    config = fast_scrape_config(default_sources=("quotes",))

    result = await run(config, term="Nobody At All")

    assert result["sources"] == {"quotes": "not_found"}
    assert "quotes" not in result


async def test_run_reports_a_disabled_source_as_skipped() -> None:
    sources = AppSources.model_validate({"books": {"enabled": False}})
    config = fast_scrape_config(sources=sources)

    result = await run(config)

    assert result["sources"] == {"books": "skipped", "quotes": "ok"}
    assert "books" not in result


async def test_run_rejects_an_unknown_default_source() -> None:
    config = fast_scrape_config(default_sources=("nope",))

    with pytest.raises(ConfigurationError, match="unknown sources"):
        await run(config)


async def test_run_needs_an_open_client() -> None:
    with pytest.raises(RuntimeError, match="not open"):
        await ScrapeClient().run()


async def test_closing_twice_is_harmless() -> None:
    async with ScrapeClient(fast_scrape_config()) as client:
        pass

    await client.aclose()


async def test_the_client_opens_the_cache_of_its_config(tmp_path: Path) -> None:
    config = fast_scrape_config(cache={"enabled": True, "path": tmp_path / "cache.sqlite"})

    async with ScrapeClient(config) as client:
        resources = client._resources
        assert resources is not None
        assert resources.cache is not None

    assert (tmp_path / "cache.sqlite").exists()


async def test_the_cache_keeps_the_pages_of_later_runs(tmp_path: Path) -> None:
    config = fast_scrape_config(cache={"enabled": True, "path": tmp_path / "cache.sqlite"})
    first: list[str] = []
    second: list[str] = []
    seen = first
    recorded = replay("demo")

    async def handle(request: httpx.Request) -> httpx.Response:
        seen.append(f"GET {request.url}")
        return await recorded.handle_async_request(request)

    for _ in range(2):
        transport = httpx.MockTransport(handle)
        async with ScrapeClient(config, resources=HttpResources(transport=transport)) as client:
            await client.run()
        seen = second

    assert len(first) == 7
    assert second == []


@pytest.mark.parametrize(
    ("error", "kind"),
    [
        (NotFoundError("x"), "not_found"),
        (BlockedError("x"), "blocked"),
        (httpx.HTTPError("x"), "failed"),
    ],
)
async def test_run_source_maps_errors_to_their_kinds(error: BaseException, kind: str) -> None:
    async def raise_it() -> None:
        raise error

    ended, reason, found = await _run_source("books", raise_it, 1)

    assert ended == kind
    assert found is None
    assert reason is not None


async def test_run_source_times_out() -> None:
    async def slow() -> None:
        await asyncio.sleep(0.2)

    ended, reason, _ = await _run_source("books", slow, 0.001)

    assert ended == "timeout"
    assert reason is not None


async def test_run_source_captures_source_errors_with_their_url() -> None:
    async def refuse() -> None:
        raise NotFoundError("not found", url="https://example.com/")

    kind, reason, found = await _run_source("quotes", refuse, 1)

    assert (kind, reason, found) == ("not_found", "not found", None)


async def test_a_refused_source_ends_blocked_and_the_run_continues(traced: Traced) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"<html><title>Just a moment...</title></html>")

    config = fast_scrape_config(default_sources=("quotes",))
    async with ScrapeClient(
        config,
        resources=HttpResources(transport=httpx.MockTransport(handler)),
    ) as client:
        result = await client.run()

    assert result["sources"] == {"quotes": "blocked"}
    [end] = traced("adapter.end")
    assert (end.get("source"), end.get("outcome")) == ("quotes", "error")
    errors = end["errors"]
    assert isinstance(errors, list)
    [error] = errors
    assert isinstance(error, dict)
    assert error["kind"] == "blocked"


async def test_run_traces_the_adapter_ends(traced: Traced) -> None:
    result = await run()

    ends = traced("adapter.end")
    assert [(fields.get("source"), fields.get("outcome")) for fields in ends] == [
        ("books", "ok"),
        ("quotes", "ok"),
    ]
    assert ends[0]["facts"] == {"listings": 20, "read": 3}
    assert ends[0]["errors"] == []
    assert result["sources"] == {"books": "ok", "quotes": "ok"}


async def test_a_failing_adapter_close_neither_raises_nor_leaves_the_others_open(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    closed: list[str] = []

    async def failing(self: SourceAdapter) -> None:
        closed.append(self.name)
        raise OSError("boom")

    async def closing(self: SourceAdapter) -> None:
        closed.append(self.name)

    monkeypatch.setattr(BooksAdapter, "aclose", failing)
    monkeypatch.setattr(QuotesAdapter, "aclose", closing)

    result = await run()

    assert result["sources"] == {"books": "ok", "quotes": "ok"}
    assert closed == ["books", "quotes"]


async def test_a_failing_sessions_close_still_closes_the_cache(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    config = fast_scrape_config(cache={"enabled": True, "path": tmp_path / "cache.sqlite"})
    client = ScrapeClient(config)
    await client.__aenter__()
    resources = client._resources
    assert resources is not None
    assert resources.cache is not None

    async def boom() -> None:
        raise OSError("boom")

    monkeypatch.setattr(resources.sessions, "aclose", boom)

    await client.aclose()

    with pytest.raises(sqlite3.ProgrammingError):
        resources.cache._connection.execute("select 1")
