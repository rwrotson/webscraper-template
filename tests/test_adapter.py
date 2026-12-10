import httpx
import pytest

from scraper import (
    Escalation,
    HttpAdapter,
    HttpResources,
    PerSourceSettings,
    Profile,
    Requirement,
    Response,
    ScrapeConfig,
    SourceInfo,
    SourceSettings,
    SourceState,
    SourceStatus,
    extra_requirement,
)


class _KeyedSettings(SourceSettings):
    """Settings of the keyed source: a smart default survives field overrides."""

    user_agent: str | None = "keyed/2.0"


class _Sources(PerSourceSettings):
    """Named sources, standing in for an application's settings container."""

    fake: SourceSettings = SourceSettings()
    keyed: SourceSettings = _KeyedSettings()
    windowed: SourceSettings = SourceSettings(browser_headless=False, browser_hidden=True)


class _ApiAdapter(HttpAdapter):
    """API-profile fake: a page holds its text."""

    name = "fake"
    hosts = ("example.org",)
    default_user_agent = "fake/1.0"
    secret_params = frozenset({"key"})
    required_marker = b"<html>"
    refusal_markers = (("access denied", "example-shield"),)

    def headers(self) -> dict[str, str]:
        return {"x-token": "secret"}

    async def fetch(self, url: str) -> Response:
        return await self.client.get(url)


class _BrowserAdapter(_ApiAdapter):
    """Browser-profile fake."""

    name = "windowed"
    profile = Profile.BROWSER


class _KeyedAdapter(_ApiAdapter):
    """Fake that needs a credential."""

    name = "keyed"
    requires = (Requirement(setting="FAKE_KEY", purpose="read the source's API"),)

    def missing_credential(self) -> str | None:
        return "an API key"


class _PlainAdapter(HttpAdapter):
    """Fake with nothing configured."""

    name = "plain"

    async def fetch(self, url: str) -> Response:
        return await self.client.get(url)


def serve(pages: dict[str, str], requested: list[str]) -> HttpResources:
    """Serve canned pages by URL; requests are recorded."""

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        requested.append(url)
        page = pages.get(url.split("?", maxsplit=1)[0])
        return httpx.Response(200, text=page) if page is not None else httpx.Response(404)

    return HttpResources(transport=httpx.MockTransport(handler))


def test_status_is_ready_only_in_the_ready_state() -> None:
    assert SourceStatus(source="a", state=SourceState.READY).ready
    assert not SourceStatus(source="a", state=SourceState.MISSING_CREDENTIAL).ready


def test_settings_and_client_settings_come_from_the_config() -> None:
    adapter = _KeyedAdapter(
        ScrapeConfig(sources=_Sources(keyed=_KeyedSettings(rate=4.0))), HttpResources()
    )

    assert adapter.settings.rate == 4.0
    assert adapter.settings.user_agent == "keyed/2.0"
    assert adapter.client_settings.rate == 4.0
    assert adapter.requires[0].setting == "FAKE_KEY"


def test_an_unknown_source_gets_the_default_settings() -> None:
    adapter = _PlainAdapter(ScrapeConfig(), HttpResources())

    assert adapter.settings == SourceSettings()
    assert adapter.client_settings.rate == 1.0


def test_client_spec_describes_the_adapter() -> None:
    adapter = _ApiAdapter(ScrapeConfig(), HttpResources())

    spec = adapter.client_spec(Profile.BROWSER)

    assert spec.source == "fake"
    assert spec.profile is Profile.BROWSER
    assert spec.headers == {"x-token": "secret", "user-agent": "fake/1.0"}
    assert spec.secret_params == frozenset({"key"})
    assert spec.required_marker == b"<html>"
    assert spec.refusal_markers == (("access denied", "example-shield"),)


def test_client_spec_of_an_undescribed_adapter_has_no_headers() -> None:
    adapter = _PlainAdapter(ScrapeConfig(), HttpResources())

    spec = adapter.client_spec(Profile.API)

    assert spec.headers == {}
    assert spec.secret_params == frozenset()
    assert spec.required_marker is None
    assert spec.refusal_markers == ()


def test_user_agent_prefers_the_source_setting_over_the_default() -> None:
    assert (
        _KeyedAdapter(ScrapeConfig(sources=_Sources()), HttpResources()).user_agent() == "keyed/2.0"
    )
    assert _ApiAdapter(ScrapeConfig(), HttpResources()).user_agent() == "fake/1.0"
    assert _PlainAdapter(ScrapeConfig(), HttpResources()).user_agent() is None


def test_status_is_ready_when_the_source_has_everything() -> None:
    for adapter in (
        _ApiAdapter(ScrapeConfig(), HttpResources()),
        _BrowserAdapter(ScrapeConfig(sources=_Sources()), HttpResources()),
    ):
        status = adapter.status()

        assert (status.state, status.detail) == (SourceState.READY, None)
        assert status.ready


def test_status_is_disabled_when_the_source_is_off() -> None:
    adapter = _ApiAdapter(
        ScrapeConfig(sources=_Sources(fake=SourceSettings(enabled=False))),
        HttpResources(),
    )

    status = adapter.status()

    assert (status.state, status.detail) == (SourceState.DISABLED, None)
    assert not status.ready


def test_status_is_disabled_without_permitted_html_transports() -> None:
    adapter = _BrowserAdapter(
        ScrapeConfig(sources=_Sources(windowed=SourceSettings(html_transports=()))),
        HttpResources(),
    )

    status = adapter.status()

    assert (status.state, status.detail) == (SourceState.DISABLED, "no permitted HTML transports")


def test_status_reports_a_missing_extra_when_no_transport_is_installed() -> None:
    adapter = _BrowserAdapter(
        ScrapeConfig(
            sources=_Sources(
                windowed=SourceSettings(
                    html_transports=(Escalation.IMPERSONATE, Escalation.BROWSER)
                ),
            ),
        ),
        HttpResources(installed=lambda package: False),
    )

    status = adapter.status()

    assert status.state is SourceState.MISSING_EXTRA
    assert status.detail == f"{extra_requirement('stealth')} or {extra_requirement('browser')}"
    assert not status.ready


def test_status_is_ready_when_one_transport_is_installed() -> None:
    adapter = _BrowserAdapter(
        ScrapeConfig(
            sources=_Sources(
                windowed=SourceSettings(
                    html_transports=(Escalation.IMPERSONATE, Escalation.BROWSER)
                ),
            ),
        ),
        HttpResources(installed=lambda package: package == "patchright"),
    )

    assert adapter.status().ready


def test_status_reports_a_missing_credential() -> None:
    adapter = _KeyedAdapter(ScrapeConfig(sources=_Sources()), HttpResources())

    status = adapter.status()

    assert (status.state, status.detail) == (SourceState.MISSING_CREDENTIAL, "an API key")


def test_access_describes_the_routes_of_an_html_source() -> None:
    adapter = _BrowserAdapter(ScrapeConfig(sources=_Sources()), HttpResources())

    access = adapter.access()

    assert access.api is False
    assert access.html_transports == ["httpx", "impersonate", "patchright", "nodriver"]
    assert access.browser_headless is False
    assert access.browser_hidden is True
    assert access.headed_fallback is True


def test_access_of_an_api_source_lists_no_browser_routes() -> None:
    adapter = _ApiAdapter(ScrapeConfig(), HttpResources())

    access = adapter.access()

    assert access.api is True
    assert access.html_transports == []
    assert access.browser_headless is None
    assert access.browser_hidden is False
    assert access.headed_fallback is False


def test_resolves_matches_the_source_hosts_and_subdomains() -> None:
    adapter = _ApiAdapter(ScrapeConfig(), HttpResources())

    assert adapter.resolves("https://example.org/record")
    assert adapter.resolves("https://shop.example.org/record")
    assert not adapter.resolves("https://example.com/record")
    assert not adapter.resolves("https://notexample.org/record")
    assert not adapter.resolves("not a URL")


def test_an_adapter_without_hosts_resolves_nothing() -> None:
    adapter = _PlainAdapter(ScrapeConfig(), HttpResources())

    assert not adapter.resolves("https://example.org/record")


@pytest.mark.asyncio
async def test_fetch_reads_the_page_through_one_client() -> None:
    requested: list[str] = []
    adapter = _ApiAdapter(
        ScrapeConfig(),
        serve({"https://example.org/record": "<html>the page"}, requested),
    )

    response = await adapter.fetch("https://example.org/record")

    assert response.url == "https://example.org/record"
    assert response.content == b"<html>the page"
    assert adapter.client.spec.source == "fake"
    assert requested == ["https://example.org/record"]


@pytest.mark.asyncio
async def test_aclose_closes_the_client_and_the_next_fetch_opens_a_new_one() -> None:
    requested: list[str] = []
    adapter = _ApiAdapter(
        ScrapeConfig(),
        serve({"https://example.org/record": "<html>the page"}, requested),
    )

    await adapter.fetch("https://example.org/record")
    first = adapter.client
    await adapter.aclose()
    await adapter.aclose()  # Nothing is open between the two closes.

    assert adapter.client is not first

    await adapter.fetch("https://example.org/record")
    assert requested == ["https://example.org/record", "https://example.org/record"]


def test_source_info_describes_an_adapter() -> None:
    adapter = _ApiAdapter(ScrapeConfig(), HttpResources())

    info = SourceInfo(
        source=adapter.name,
        group=adapter.group,
        requires=list(adapter.requires),
        status=adapter.status(),
        access=adapter.access(),
        default=True,
    )

    assert (info.source, info.group, info.default) == ("fake", "", True)
    assert info.requires == []
    assert info.status.ready
