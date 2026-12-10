import hashlib
import json
import logging
import os
from collections.abc import Callable, Iterator
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import httpx
import pytest
import structlog

from app.settings import AppSources
from scraper import ScrapeConfig


@pytest.fixture(autouse=True)
def isolated_environment(
    request: pytest.FixtureRequest,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Keep the developer's SCRAPER_* variables and .env file out of every test.

    The live tests in tests/integration keep the variables: `poe test-live` loads .env.
    """
    if "integration" not in request.path.parts:
        for name in list(os.environ):
            if name.startswith("SCRAPER_"):
                monkeypatch.delenv(name)
    monkeypatch.chdir(tmp_path)


@pytest.fixture(autouse=True)
def restore_logging() -> Iterator[None]:
    """Undo global logging setup performed by a test."""
    root = logging.getLogger()
    handlers, level = root.handlers[:], root.level
    config = structlog.get_config()
    yield
    for handler in root.handlers:
        if handler not in handlers:
            handler.close()
    root.handlers = handlers
    root.setLevel(level)  # Unlike assigning .level, this clears cached isEnabledFor results.
    structlog.configure(**config)


@pytest.fixture
def clean_root_logger(restore_logging: None) -> logging.Logger:
    """Start with no root handlers; restore_logging puts them back."""
    root = logging.getLogger()
    root.handlers = []
    return root


@pytest.fixture
def traced(caplog: pytest.LogCaptureFixture) -> Callable[[str], list[dict[str, object]]]:
    """Capture scraper debug records; the returned function lists one event's fields."""
    caplog.set_level(logging.DEBUG, logger="scraper")

    def events(name: str) -> list[dict[str, object]]:
        return [
            dict(getattr(record, "scraper", {}))
            for record in caplog.records
            if record.getMessage() == name
        ]

    return events


FIXTURES = Path(__file__).resolve().parent / "fixtures"
SECRET_PARAMS = frozenset({"key", "api_key", "token", "client_id"})


def fixture_key(request: httpx.Request) -> str:
    """Fixture key: method, URL with sorted non-secret parameters, and a body hash."""
    parts = urlsplit(str(request.url))
    params = sorted((k, v) for k, v in parse_qsl(parts.query) if k not in SECRET_PARAMS)
    key = f"{request.method} {urlunsplit(parts._replace(query=urlencode(params)))}"
    if request.content:
        key += f" #{hashlib.sha256(request.content).hexdigest()[:16]}"
    return key


def load(scenario: str) -> dict[str, dict[str, object]]:
    """Load the recorded interactions of every source for a scenario."""
    interactions: dict[str, dict[str, object]] = {}
    for path in sorted(FIXTURES.glob(f"*/{scenario}.json")):
        interactions.update(json.loads(path.read_text())["interactions"])
    if not interactions:
        raise FileNotFoundError(f"no fixtures for {scenario}")
    return interactions


def transport(scenario: str, seen: list[str] | None = None) -> httpx.MockTransport:
    """Serve the recorded responses of a scenario; an unrecorded request fails the test."""
    interactions = load(scenario)

    def handler(request: httpx.Request) -> httpx.Response:
        key = fixture_key(request)
        if seen is not None:
            seen.append(key)
        recorded = interactions.get(key)
        if recorded is None:
            raise AssertionError(f"no recorded response for {key}")
        headers = {"content-type": str(recorded["content_type"])}
        if "location" in recorded:
            headers["location"] = str(recorded["location"])
        return httpx.Response(
            int(str(recorded["status"])),
            headers=headers,
            content=str(recorded["body"]).encode(),
        )

    return httpx.MockTransport(handler)


@pytest.fixture
def recorded() -> Callable[[str, str], bytes]:
    """Return the recorded body of one request of a scenario."""

    def body(scenario: str, key: str) -> bytes:
        return str(load(scenario)[key]["body"]).encode()

    return body


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption(
        "--live",
        action="store_true",
        help="also run tests/integration against live sources",
    )


def pytest_ignore_collect(collection_path: Path, config: pytest.Config) -> bool | None:
    """Collect the live integration tests only with --live, so normal runs stay offline.

    The check walks the path's parts, so naming tests/integration on the command
    line filters its files too, not only its parent directory.
    """
    if not config.getoption("--live") and "integration" in collection_path.parts:
        return True
    return None


def fast_scrape_config(**changes: object) -> ScrapeConfig:
    """Configuration without rate-limit waits, a cache, or escalation.

    Escalation stays off because curl_cffi opens its own sockets, which pytest-socket
    cannot block, and a browser transport would launch a browser.
    """
    sources = AppSources.model_validate({name: {"rate": 1000} for name in AppSources.model_fields})
    fields: dict[str, object] = {
        "sources": sources,
        "http": {"escalation": [], "retries": 0},
        "cache": {"enabled": False},
        "default_sources": tuple(AppSources.model_fields),
    }
    return ScrapeConfig.model_validate(fields | changes)
