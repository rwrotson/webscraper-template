import json
from pathlib import Path

import pytest
from rich.console import Console

from scraper import (
    Requirement,
    SourceAccess,
    SourceInfo,
    SourceState,
    SourceStatus,
    extra_requirement,
)
from scraper.cli.render import (
    OutputFormat,
    env_variable,
    print_run,
    print_runs,
    print_sources,
)
from scraper.logs import RunRecord

INFOS = [
    SourceInfo(
        source="books",
        group="sandbox",
        requires=[],
        status=SourceStatus(source="books", state=SourceState.READY),
        access=SourceAccess(api=True),
        default=True,
    ),
    SourceInfo(
        source="quotes",
        group="sandbox",
        requires=[Requirement(setting="sources.quotes.token", purpose="the Quotes API")],
        status=SourceStatus(source="quotes", state=SourceState.MISSING_CREDENTIAL),
        access=SourceAccess(
            html_transports=["httpx", "patchright", "nodriver"],
            browser_headless=False,
        ),
        default=True,
    ),
    SourceInfo(
        source="optional",
        group="extra",
        requires=[Requirement(setting="sources.optional.key", purpose="extra facts")],
        status=SourceStatus(
            source="optional",
            state=SourceState.READY,
            detail="the key only adds facts",
        ),
        access=SourceAccess(api=True),
        default=False,
    ),
    SourceInfo(
        source="sandbox",
        group="extra",
        requires=[],
        status=SourceStatus(
            source="sandbox",
            state=SourceState.DISABLED,
            detail="no permitted HTML transports",
        ),
        access=SourceAccess(),
        default=False,
    ),
    SourceInfo(
        source="paid",
        group="extra",
        requires=[],
        status=SourceStatus(
            source="paid", state=SourceState.MISSING_EXTRA, detail=extra_requirement("browser")
        ),
        access=SourceAccess(),
        default=False,
    ),
]


@pytest.mark.parametrize("output", list(OutputFormat))
def test_sources(output: OutputFormat) -> None:
    console = Console(record=True, width=200)

    print_sources(INFOS, output, console)
    text = console.export_text()

    if output is OutputFormat.JSON:
        assert [row["source"] for row in json.loads(text)] == [
            "books",
            "quotes",
            "optional",
            "sandbox",
            "paid",
        ]
        assert {(row["group"], row["default"]) for row in json.loads(text)} == {
            ("sandbox", True),
            ("extra", False),
        }
        access = json.loads(text)[1]["access"]
        assert access["html_transports"] == ["httpx", "patchright", "nodriver"]
        assert access["browser_headless"] is False
    else:
        assert "missing SCRAPER_SOURCES__QUOTES__TOKEN" in text
        assert "ready; set SCRAPER_SOURCES__OPTIONAL__KEY for extra facts" in text
        assert "disabled: no permitted HTML transports" in text
        assert f"missing extra: {extra_requirement('browser')}" in text
        assert "API" in text
        assert "HTML (httpx → patchright → nodriver)" in text
        assert "yes" in text


def test_env_variable() -> None:
    assert env_variable("http.timeout") == "SCRAPER_HTTP__TIMEOUT"


EVENTS: list[dict[str, object]] = [
    {"event": "run.start", "argv": ["-m", "app"], "version": "1", "python": "3.14"},
    {"event": "run.settings", "settings": {}},
    {
        "event": "http.request",
        "source": "books",
        "method": "GET",
        "url": "https://books.toscrape.com/x",
        "status": 200,
        "cache": "miss",
        "attempts": 1,
        "duration_ms": 120,
        "bytes": 512,
    },
    {
        "event": "http.request",
        "source": "quotes",
        "method": "GET",
        "url": "https://quotes.toscrape.com/x",
        "error": {"type": "TransportError", "message": "refused"},
        "cache": "off",
        "attempts": 3,
        "duration_ms": 900,
    },
    {
        "event": "http.retry",
        "source": "books",
        "url": "https://books.toscrape.com/x",
        "status": 503,
        "delay_s": 1.0,
    },
    {
        "event": "http.challenge",
        "source": "quotes",
        "url": "https://quotes.toscrape.com/x",
        "challenge": "Cloudflare",
        "fetcher": "httpx",
    },
    {"event": "search.ranked", "source": "quotes", "reference": "Milk and Honey", "compared": 4},
    {"event": "search.pick", "source": "quotes", "hits": [{"url": "/a"}], "picked": "/a"},
    {
        "event": "adapter.end",
        "source": "books",
        "duration_ms": 1500,
        "errors": [],
        "facts": {"books": 3, "pages": 0},
    },
    {"event": "adapter.end", "source": "quotes", "errors": [], "facts": {}},
    {
        "event": "adapter.end",
        "source": "paid",
        "errors": [{"kind": "blocked", "reason": "Cloudflare", "url": "https://paid/x"}],
    },
    {"event": "slow answer", "level": "warning", "logger": "httpx", "source": "quotes"},
    {"event": "unexpected field", "level": "debug", "value": "x"},
    {"event": "bare event"},
    {"event": "run.crash", "level": "debug", "exception": "Traceback\nRuntimeError: boom"},
    {"event": "run.end", "summary": {"outcome": "ok", "duration_ms": 2000}},
]


def rendered_run(output: OutputFormat = OutputFormat.PRETTY) -> str:
    console = Console(record=True, width=300)
    print_run(EVENTS, output, console)
    return console.export_text()


def test_run_timeline_explains_each_step() -> None:
    text = rendered_run()

    for line in (
        "scraper -m app  scraper 1, Python 3.14",
        "[books] GET https://books.toscrape.com/x → 200 (cache miss, 1 attempts, 0.12 s, 512 B)",
        "[quotes] GET https://quotes.toscrape.com/x → TransportError "
        "(cache off, 3 attempts, 0.90 s, refused)",
        "[books] retry https://books.toscrape.com/x after HTTP 503, waiting 1.0 s",
        "[quotes] Cloudflare via httpx: https://quotes.toscrape.com/x",
        "[quotes] search for Milk and Honey: 4 kept, picked nothing",
        "[quotes] search: ? kept, picked /a",
        "[books] ok (1.50 s; 3 books)",
        "[quotes] ok (? s; no facts)",
        "[paid] blocked: Cloudflare (? s, https://paid/x)",
        '[quotes] slow answer {"logger": "httpx"}',
        'unexpected field {"value": "x"}',
        "bare event",
        "RuntimeError: boom",
        "ok in 2.00 s",
    ):
        assert line in text
    assert "run.settings" not in text


def test_run_timeline_formats() -> None:
    assert rendered_run(OutputFormat.MARKDOWN).startswith("```\nscraper -m app")
    assert json.loads(rendered_run(OutputFormat.JSON)) == EVENTS


def run_record(**fields: object) -> RunRecord:
    values: dict[str, object] = {
        "run_id": "20261113T100000Z-aaa111",
        "started_at": "2026-11-13T10:00:00Z",
        "duration_ms": 1500,
        "command": "scrape",
        "argv": ["python", "-m", "app"],
        "version": "1",
        "outcome": "crash",
        "sources": {"books": "ok", "quotes": "blocked"},
        "file": "runs/x.jsonl",
    }
    return RunRecord.model_validate(values | fields)


@pytest.mark.parametrize("output", list(OutputFormat))
def test_runs(output: OutputFormat) -> None:
    console = Console(record=True, width=300)

    print_runs([run_record(), run_record(outcome="ok")], output, Path("j"), console)

    text = console.export_text()
    if output is OutputFormat.JSON:
        assert [run["outcome"] for run in json.loads(text)] == ["crash", "ok"]
    else:
        assert "20261113T100000Z-aaa111" in text
        assert "2026-11-13 10:00" in text
        assert "quotes:blocked" in text
        assert "python -m app" in text
        assert "scrape" in text


def test_no_runs() -> None:
    console = Console(record=True)

    print_runs([], OutputFormat.PRETTY, Path("journal"), console)

    assert console.export_text() == "No runs journaled in journal.\n"
