from pathlib import Path

import pytest

from app.settings import AppSettings, AppSources, load_settings
from scraper import ConfigurationError, ScrapeConfig


def test_sources_default_to_the_two_template_sources() -> None:
    sources = AppSources()

    assert tuple(AppSources.model_fields) == ("books", "quotes")
    assert sources.books.rate == 0.5
    assert sources.quotes.ttl == 86400.0


def test_settings_default_to_every_source() -> None:
    settings = AppSettings()

    assert isinstance(settings.sources, AppSources)
    assert settings.default_sources == ("books", "quotes")
    assert settings.adapter_timeout == 30.0


def test_environment_overrides_one_named_source(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SCRAPER_SOURCES__BOOKS__RATE", "0.25")
    monkeypatch.setenv("SCRAPER_SOURCES__QUOTES__ENABLED", "false")
    monkeypatch.setenv("SCRAPER_DEFAULT_SOURCES", "books")

    settings = AppSettings()

    assert settings.sources.books.rate == 0.25
    assert not settings.sources.quotes.enabled
    assert settings.sources.quotes.rate == 0.5
    assert settings.default_sources == ("books",)


def test_scrape_config_keeps_the_named_sources() -> None:
    config = AppSettings().scrape_config()

    assert isinstance(config, ScrapeConfig)
    assert isinstance(config.sources, AppSources)
    assert config.default_sources == ("books", "quotes")
    assert config.client_settings("books").rate == 0.5
    assert config.cache.path is not None


def test_scrape_config_reads_the_environment(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setattr("scraper.cli.settings.default_cache_file", lambda: tmp_path / "c.sqlite")
    monkeypatch.setattr(
        "scraper.cli.settings.default_profile_dir",
        lambda transport: tmp_path / "profiles" / transport,
    )
    monkeypatch.setenv("SCRAPER_ADAPTER_TIMEOUT", "12")
    monkeypatch.setenv("SCRAPER_SOURCES__QUOTES__RATE", "1")

    config = AppSettings().scrape_config()

    assert config.adapter_timeout == 12
    assert config.client_settings("quotes").rate == 1
    assert config.client_settings("books").rate == 0.5


def test_load_settings_reads_a_toml_file(tmp_path: Path) -> None:
    file = tmp_path / "app.toml"
    file.write_text(
        '[http]\nretries = 0\n\n[sources.quotes]\nrate = "2"\n',
        encoding="utf-8",
    )

    settings = load_settings(file)

    assert settings.http.retries == 0
    assert settings.sources.quotes.rate == 2
    assert settings.sources.books.rate == 0.5


def test_load_settings_overrides_win_over_the_toml_file(tmp_path: Path) -> None:
    file = tmp_path / "app.toml"
    file.write_text("adapter_timeout = 5\n", encoding="utf-8")

    settings = load_settings(file, adapter_timeout=7)

    assert settings.adapter_timeout == 7


def test_load_settings_rejects_a_missing_explicit_file() -> None:

    with pytest.raises(ConfigurationError, match="not found"):
        load_settings(Path("no-such-file.toml"))


def test_load_settings_reads_the_file_of_the_environment(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    file = tmp_path / "app.toml"
    file.write_text("[cache]\nenabled = false\n", encoding="utf-8")
    monkeypatch.setenv("SCRAPER_CONFIG_FILE", str(file))

    settings = load_settings()

    assert not settings.cache.enabled


def test_load_settings_skips_a_missing_default_file(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setattr("scraper.cli.settings.default_config_file", lambda: tmp_path / "none.toml")

    settings = load_settings()

    assert settings.default_sources == ("books", "quotes")
