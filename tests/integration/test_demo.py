"""Live tests of the demo sources, collected only with --live.

Each test makes a few real requests. The sources are scraping sandboxes built for
this, but politeness still applies: the rates here stay at one request per second.
"""

from pathlib import Path

import pytest

from app.client import DEMO_TERM, ScrapeClient
from app.settings import AppSettings, AppSources
from app.sources.books import BooksAdapter
from app.sources.quotes import QuotesAdapter
from app.sources.quotes.models import Author
from scraper import ScrapeConfig
from scraper.http import HttpResources
from scraper.logs import RunLogSettings, RunOutcome, read_runs, run_journal

pytestmark = [pytest.mark.asyncio, pytest.mark.enable_socket]


def live_config() -> ScrapeConfig:
    """Configuration of a live run: the SCRAPER_* settings, no cache, no escalation, 1 req/s."""
    settings = AppSettings()
    sources = AppSources.model_validate(
        {
            name: getattr(settings.sources, name).model_copy(update={"rate": 1.0})
            for name in AppSources.model_fields
        },
    )
    return ScrapeConfig.model_validate(
        {
            "sources": sources,
            "http": settings.http.model_copy(update={"escalation": [], "retries": 0}),
            "cache": {"enabled": False},
            "default_sources": tuple(AppSources.model_fields),
        },
    )


async def test_books_catalogue_lists_its_books() -> None:
    adapter = BooksAdapter(live_config(), HttpResources())
    try:
        listings = await adapter.listing()
    finally:
        await adapter.aclose()

    assert len(listings) == 20
    assert listings[0].title == "A Light in the Attic"


async def test_quotes_finds_its_author() -> None:
    adapter = QuotesAdapter(live_config(), HttpResources())
    try:
        author = await adapter.author(DEMO_TERM)
    finally:
        await adapter.aclose()

    assert isinstance(author, Author)
    assert author.name == "Albert Einstein"
    assert author.born == "March 14, 1879"


async def test_a_run_journals_its_outcome(tmp_path: Path) -> None:
    config = live_config()
    journal_dir = tmp_path / "runs"

    with run_journal(
        RunLogSettings(dir=journal_dir),
        command="live-test",
        argv=["tests/integration"],
    ) as journal:
        journal.record({"demo": True})
        journal.set_outcome(RunOutcome.OK, 0)
        async with ScrapeClient(config) as client:
            result = await client.run()

    assert result["sources"] == {"books": "ok", "quotes": "ok"}

    [record] = read_runs(journal_dir)
    assert record.outcome is RunOutcome.OK
    assert record.exit_code == 0
    assert isinstance(record.result, dict)
    assert record.result["demo"] is True
