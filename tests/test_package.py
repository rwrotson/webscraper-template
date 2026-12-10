import logging
import subprocess
import sys

import pytest

import scraper

# One name of each lazily imported layer: http, adapter, search and html.
LAZY_NAMES = ("HttpClient", "HttpAdapter", "pick_hit", "parse_html")


def test_package_logger_has_null_handler() -> None:
    handlers = logging.getLogger("scraper").handlers
    assert any(isinstance(handler, logging.NullHandler) for handler in handlers)


def test_public_api_names_exist() -> None:
    assert isinstance(scraper.__all__, tuple)
    assert all(hasattr(scraper, name) for name in scraper.__all__)
    assert {
        "ScrapeConfig",
        "TraceEvent",
        "ScraperError",
        "DIRECT",
        "HttpAdapter",
        "SearchPageAdapter",
        "pick_hit",
        "HttpClient",
    } <= set(scraper.__all__)


def test_lazy_names_resolve() -> None:
    for name in LAZY_NAMES:
        assert getattr(scraper, name) is not None


def test_unknown_names_are_not_attributes() -> None:
    with pytest.raises(AttributeError, match="has no attribute 'nonesuch'"):
        _ = scraper.nonesuch


def test_import_leaves_global_logging_unconfigured() -> None:
    code = "import logging, scraper; print(len(logging.getLogger().handlers))"

    # Run in a fresh interpreter: this process already configured logging in other tests.
    result = subprocess.run(  # noqa: S603
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
        check=True,
    )

    assert result.stdout.split() == ["0"]


OPTIONAL_PACKAGES = (
    "structlog",
    "curl_cffi",
    "patchright",
    "nodriver",
    "typer",
    "rich",
    "platformdirs",
    "pydantic_settings",
)


def test_import_does_not_load_optional_dependencies() -> None:
    code = f"import sys, scraper; print(*(name in sys.modules for name in {OPTIONAL_PACKAGES!r}))"

    result = subprocess.run(  # noqa: S603
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
        check=True,
    )

    assert result.stdout.split() == ["False"] * len(OPTIONAL_PACKAGES)


def test_import_stays_off_the_http_stack_until_a_lazy_name_is_used() -> None:
    code = (
        "import sys, scraper; "
        "print(*('httpx' in sys.modules, 'selectolax' in sys.modules)); "
        "getattr(scraper, 'Response'); "
        "print('httpx' in sys.modules)"
    )

    # Run in a fresh interpreter so other tests cannot load the packages first.
    result = subprocess.run(  # noqa: S603
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
        check=True,
    )

    assert result.stdout.split() == ["False", "False", "True"]
