from pathlib import Path

import pytest
from pydantic import SecretStr, ValidationError

from scraper import (
    Escalation,
    HttpSettings,
    PerSourceSettings,
    ScrapeConfig,
    SourceSettings,
)


class _SlowSettings(SourceSettings):
    """A source with its own rate, standing in for an application's source subclass."""

    rate: float = 0.25


class _ShopSources(PerSourceSettings):
    """Named sources, standing in for the application's AppSources container."""

    slow: SourceSettings = _SlowSettings()
    hidden_shop: SourceSettings = SourceSettings(browser_headless=False, browser_hidden=True)
    ladder: SourceSettings = SourceSettings(
        html_transports=(Escalation.NODRIVER, Escalation.BROWSER)
    )
    expiring: SourceSettings = SourceSettings(ttl=60)


def test_html_transport_defaults_and_overrides() -> None:
    config = ScrapeConfig(sources=_ShopSources())

    assert config.client_settings("ladder").html_transports == (
        Escalation.NODRIVER,
        Escalation.BROWSER,
    )
    assert config.client_settings("slow").html_transports == (
        Escalation.HTTPX,
        Escalation.IMPERSONATE,
        Escalation.BROWSER,
        Escalation.NODRIVER,
    )

    custom = ScrapeConfig(
        http=HttpSettings(escalation=(Escalation.NODRIVER,)),
        sources=_ShopSources(
            ladder=SourceSettings(
                html_transports=(Escalation.BROWSER, Escalation.NODRIVER, Escalation.HTTPX),
            ),
        ),
    )
    assert custom.client_settings("ladder").html_transports == (
        Escalation.NODRIVER,
        Escalation.HTTPX,
    )

    restricted = ScrapeConfig(http=HttpSettings(escalation=()), sources=_ShopSources())
    assert restricted.client_settings("ladder").html_transports == ()


def test_patchright_is_read_as_browser() -> None:
    settings = SourceSettings.model_validate({"html_transports": ["patchright", "httpx"]})
    http = HttpSettings.model_validate({"escalation": ["patchright"]})

    assert settings.html_transports == (Escalation.BROWSER, Escalation.HTTPX)
    assert http.escalation == (Escalation.BROWSER,)


@pytest.mark.parametrize("steps", [["browser", "patchright"], ["httpx", "httpx"]])
def test_repeated_transports_are_rejected(steps: list[str]) -> None:
    with pytest.raises(ValidationError, match="must be distinct"):
        SourceSettings.model_validate({"html_transports": steps})
    with pytest.raises(ValidationError, match="must be distinct"):
        HttpSettings.model_validate({"escalation": steps})


def test_rates_use_source_defaults_and_the_of_fallback() -> None:
    defaults = ScrapeConfig(sources=_ShopSources())
    config = ScrapeConfig(sources=_ShopSources(slow=_SlowSettings(rate=0.5)))

    assert defaults.client_settings("slow").rate == 0.25
    assert config.client_settings("slow").rate == 0.5
    assert config.client_settings("hidden_shop").rate == 1.0
    assert config.client_settings("unknown").rate == 1.0


def test_browser_mode_of_a_source_overrides_the_shared_one() -> None:
    config = ScrapeConfig(http=HttpSettings(browser_headless=True), sources=_ShopSources())

    assert config.client_settings("slow").http.browser_headless
    assert not config.client_settings("hidden_shop").http.browser_headless


def test_hidden_mode_of_a_source_overrides_the_shared_one() -> None:
    config = ScrapeConfig(
        http=HttpSettings(browser_hidden=True),
        sources=_ShopSources(hidden_shop=SourceSettings(browser_hidden=False)),
    )

    assert config.client_settings("slow").http.browser_hidden
    assert not config.client_settings("hidden_shop").http.browser_hidden


def test_ttl_uses_cache_default_unless_overridden() -> None:
    config = ScrapeConfig(sources=_ShopSources())

    assert config.client_settings("expiring").ttl == 60
    assert config.client_settings("slow").ttl == config.cache.ttl
    assert config.client_settings("unknown").ttl == config.cache.ttl
    assert config.client_settings("slow").not_found_ttl == config.cache.not_found_ttl
    assert config.client_settings("slow").blocked_ttl == config.cache.blocked_ttl


def test_proxy_of_a_source_overrides_the_shared_one() -> None:
    config = ScrapeConfig(
        http=HttpSettings(proxy=SecretStr("http://proxy.example:8080")),
        sources=_ShopSources(slow=SourceSettings(proxy=SecretStr("direct"))),
    )

    assert config.client_settings("slow").proxy_url == "direct"
    assert config.client_settings("ladder").proxy_url == "http://proxy.example:8080"
    assert ScrapeConfig().client_settings("slow").proxy_url is None
    assert "8080" not in repr(config.client_settings("ladder"))


def test_proxy_credentials_are_hidden() -> None:
    config = ScrapeConfig.model_validate({"http": {"proxy": "http://u:s3cret@proxy:8080"}})

    assert "s3cret" not in repr(config)
    assert "s3cret" not in config.model_dump_json()


@pytest.mark.parametrize(
    "proxy",
    ["none", "socks5://proxy:1080", "http://proxy", "http://:8080", "http://proxy:port"],
)
def test_invalid_proxies_are_rejected(proxy: str) -> None:
    with pytest.raises(ValidationError, match="'direct' or an http"):
        ScrapeConfig.model_validate({"http": {"proxy": proxy}})


@pytest.mark.parametrize(
    ("value", "expected"),
    [("core, shops,", ("core", "shops")), (["catalog"], ("catalog",)), ("", ())],
)
def test_default_sources_accept_a_comma_separated_string(
    value: object,
    expected: tuple[str, ...],
) -> None:
    config = ScrapeConfig.model_validate({"default_sources": value})

    assert config.default_sources == expected


def test_default_sources_start_empty_and_concurrency_is_bounded() -> None:
    assert (ScrapeConfig().default_sources, ScrapeConfig().concurrency) == ((), 8)
    with pytest.raises(ValidationError):
        ScrapeConfig(concurrency=0)


def test_browser_profiles_must_be_distinct(tmp_path: Path) -> None:
    with pytest.raises(ValidationError, match="separate profile directories"):
        HttpSettings(
            patchright_profile_dir=tmp_path / "profile",
            nodriver_profile_dir=tmp_path / "profile",
        )


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("browser_window_size", "1440x0"),
        ("browser_args", ["--lang=en-US", "en-US"]),
        ("proxy_bypass", ["example.org", "a.example,b.example"]),
        ("proxy_bypass", "example.org/"),
    ],
)
def test_launch_settings_reject_what_the_browsers_cannot_read(name: str, value: object) -> None:
    with pytest.raises(ValidationError):
        HttpSettings.model_validate({name: value})


def test_browser_switches_are_kept() -> None:
    http = HttpSettings.model_validate({"browser_args": ["--lang=en-US", "--incognito"]})

    assert http.browser_args == ("--lang=en-US", "--incognito")


def test_proxy_bypass_keeps_host_names_in_lower_case() -> None:
    hosts = ("example.org", "*.Example.ORG", "127.0.0.1", "::1", "<local>")

    assert HttpSettings(proxy_bypass=hosts).proxy_bypass == (
        "example.org",
        "*.example.org",
        "127.0.0.1",
        "::1",
        "<local>",
    )


def test_secret_fields_stay_secret() -> None:
    settings = SourceSettings(proxy=SecretStr("http://u:t0ken@proxy:8080"))

    assert "t0ken" not in repr(settings)
    assert "t0ken" not in settings.model_dump_json()
    assert settings.proxy is not None
    assert settings.proxy.get_secret_value() == "http://u:t0ken@proxy:8080"
