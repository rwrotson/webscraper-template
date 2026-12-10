from pathlib import Path

import pytest
from pydantic import ValidationError

from scraper import ConfigurationError, ScrapeConfig
from scraper.cli.settings import (
    Settings,
    default_cache_file,
    default_config_file,
    default_log_dir,
    default_profile_dir,
    env_fields,
    load_settings,
)


def test_settings_use_code_defaults() -> None:
    settings = load_settings()

    assert settings.log.level == "INFO"
    assert settings.log.format == "console"
    assert settings.log.dir is None


def test_direct_construction_reads_no_toml_file() -> None:
    assert Settings() == load_settings()


def test_nested_environment_variables(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("SCRAPER_LOG__LEVEL", "WARNING")
    monkeypatch.setenv("SCRAPER_LOG__DIR", str(tmp_path))

    settings = load_settings()

    assert settings.log.level == "WARNING"
    assert settings.log.dir == tmp_path


def test_process_environment_overrides_dotenv(monkeypatch: pytest.MonkeyPatch) -> None:
    Path(".env").write_text("SCRAPER_LOG__LEVEL=ERROR\nSCRAPER_LOG__FORMAT=json\n")
    monkeypatch.setenv("SCRAPER_LOG__LEVEL", "DEBUG")

    settings = load_settings()

    assert settings.log.level == "DEBUG"
    assert settings.log.format == "json"


def test_empty_values_fall_back_to_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SCRAPER_LOG__DIR", "")
    assert load_settings().log.dir is None


def test_invalid_level_is_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SCRAPER_LOG__LEVEL", "LOUD")
    with pytest.raises(ValidationError):
        load_settings()


def test_every_setting_has_a_description() -> None:
    assert [name for name, field in env_fields() if not field.description] == []


def test_toml_file_sits_below_environment_and_flags(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    config = tmp_path / "scraper.toml"
    config.write_text("adapter_timeout = 9\n[http]\nretries = 1\ntimeout = 5\n[cache]\nttl = 60\n")
    monkeypatch.setenv("SCRAPER_HTTP__RETRIES", "2")

    settings = load_settings(config, cache={"enabled": False})

    assert settings.adapter_timeout == 9
    assert (settings.http.retries, settings.http.timeout) == (2, 5)
    assert (settings.cache.ttl, settings.cache.enabled) == (60, False)


def test_config_file_from_the_environment_and_the_default(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    isolated_user_dirs: Path,
) -> None:
    named = tmp_path / "named.toml"
    named.write_text("adapter_timeout = 11\n[cache]\nttl = 60\n")
    isolated_user_dirs.parent.mkdir()
    isolated_user_dirs.write_text("adapter_timeout = 12\n[http]\nretries = 1\n")

    default = load_settings()
    monkeypatch.setenv("SCRAPER_CONFIG_FILE", str(named))
    from_environment = load_settings()

    assert default.adapter_timeout == 12
    assert default.http.retries == 1
    assert from_environment.adapter_timeout == 11
    assert from_environment.cache.ttl == 60


def test_named_config_file_must_exist(tmp_path: Path) -> None:
    with pytest.raises(ConfigurationError, match="configuration file not found"):
        load_settings(tmp_path / "missing.toml")


def test_settings_cover_the_engine_configuration(tmp_path: Path) -> None:
    settings = load_settings(cache={"path": str(tmp_path / "own.sqlite")})

    config = settings.scrape_config()

    assert set(ScrapeConfig.model_fields) <= set(Settings.model_fields)
    assert config.cache.path == tmp_path / "own.sqlite"
    assert load_settings().scrape_config().cache.path == tmp_path / "cache.sqlite"


def test_browser_profiles_default_to_the_user_data_directory(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setenv("SCRAPER_HTTP__NODRIVER_PROFILE_DIR", str(tmp_path / "own"))

    http = load_settings().scrape_config().http

    assert http.patchright_profile_dir == tmp_path / "user-data" / "profiles" / "patchright"
    assert http.nodriver_profile_dir == tmp_path / "own"


def test_default_profile_dir_names_the_transport() -> None:
    assert default_profile_dir("nodriver").parts[-3:] == ("scraper", "profiles", "nodriver")


def test_default_user_directories_name_the_app() -> None:
    """The real platformdirs defaults; the imported names bypass isolated_user_dirs."""
    assert default_config_file().parts[-2:] == ("scraper", "config.toml")
    assert default_cache_file().parts[-2:] == ("scraper", "responses.sqlite")
    assert "scraper" in default_log_dir().parts[-2:]  # Linux appends "log"


@pytest.mark.parametrize(
    ("value", "expected"),
    [("books, quotes,", ("books", "quotes")), ("books", ("books",))],
)
def test_default_sources_from_a_comma_separated_variable(
    monkeypatch: pytest.MonkeyPatch,
    value: str,
    expected: tuple[str, ...],
) -> None:
    monkeypatch.setenv("SCRAPER_DEFAULT_SOURCES", value)
    monkeypatch.setenv("SCRAPER_CONCURRENCY", "3")

    config = load_settings().scrape_config()

    assert (config.default_sources, config.concurrency) == (expected, 3)


def test_default_sources_from_a_toml_list(tmp_path: Path) -> None:
    config = tmp_path / "scraper.toml"
    config.write_text('default_sources = ["books", "quotes"]\n')

    assert load_settings(config).default_sources == ("books", "quotes")


def test_shared_settings_have_the_engine_defaults() -> None:
    settings = load_settings()

    for name in ("adapter_timeout", "default_sources", "concurrency", "http", "sources"):
        assert getattr(settings, name) == getattr(ScrapeConfig(), name)


@pytest.mark.parametrize(
    ("variable", "value", "name", "expected"),
    [
        ("PATCHRIGHT_SANDBOX", "false", "patchright_sandbox", False),
        ("BROWSER_AUTO_SOLVE", "true", "browser_auto_solve", True),
        ("BROWSER_MASK_HEADLESS", "true", "browser_mask_headless", True),
        ("BROWSER_MASK_HEADLESS", "false", "browser_mask_headless", False),
        ("BROWSER_SOLVE_WAIT", "25", "browser_solve_wait", 25.0),
        ("BROWSER_WINDOW_SIZE", "1280x720", "browser_window_size", "1280x720"),
        (
            "BROWSER_ARGS",
            '["--disable-features=Translate", "--lang=en-US"]',
            "browser_args",
            ("--disable-features=Translate", "--lang=en-US"),
        ),
        (
            "PROXY_BYPASS",
            '["books.toscrape.com", ".Example.ORG"]',
            "proxy_bypass",
            ("books.toscrape.com", ".example.org"),
        ),
    ],
)
def test_browser_launch_settings_from_the_environment(
    monkeypatch: pytest.MonkeyPatch,
    variable: str,
    value: str,
    name: str,
    expected: object,
) -> None:
    monkeypatch.setenv(f"SCRAPER_HTTP__{variable}", value)

    assert getattr(load_settings().http, name) == expected


@pytest.mark.parametrize(
    ("variable", "value"),
    [
        ("PATCHRIGHT_SANDBOX", "maybe"),
        ("BROWSER_AUTO_SOLVE", "maybe"),
        ("BROWSER_MASK_HEADLESS", "maybe"),
        ("BROWSER_SOLVE_WAIT", "-1"),
        ("BROWSER_WINDOW_SIZE", "1440"),
        ("BROWSER_ARGS", '["en-US"]'),
        ("PROXY_BYPASS", '["http://books.toscrape.com"]'),
    ],
)
def test_invalid_browser_launch_settings_are_rejected(
    monkeypatch: pytest.MonkeyPatch,
    variable: str,
    value: str,
) -> None:
    monkeypatch.setenv(f"SCRAPER_HTTP__{variable}", value)

    with pytest.raises(ValidationError):
        load_settings()


def test_default_source_set_matches_the_engine() -> None:
    assert load_settings().default_sources == ScrapeConfig().default_sources
