"""Contract of one source behind the HTTP stack: its settings, status, and HTTP client."""

from abc import ABC
from collections.abc import Mapping
from enum import StrEnum
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field

from scraper.config import ClientSettings, Escalation, ScrapeConfig, SourceSettings
from scraper.core import extra_requirement
from scraper.http import ClientSpec, HttpClient, HttpResources, Profile, escalation_steps

# Extra that provides each optional transport.
_TRANSPORT_EXTRAS = {
    Escalation.IMPERSONATE: "stealth",
    Escalation.BROWSER: "browser",
    Escalation.NODRIVER: "nodriver",
}


class _Model(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class Requirement(_Model):
    """Setting an adapter needs, such as an API key."""

    setting: str
    purpose: str


class SourceState(StrEnum):
    """Whether an adapter can run."""

    READY = "ready"
    DISABLED = "disabled"
    MISSING_CREDENTIAL = "missing_credential"
    MISSING_EXTRA = "missing_extra"


class SourceStatus(_Model):
    """State of one adapter with the reason it cannot run."""

    source: str
    state: SourceState
    detail: str | None = None

    @property
    def ready(self) -> bool:
        """Whether the adapter can run."""
        return self.state is SourceState.READY


class SourceAccess(_Model):
    """Configured routes used to obtain a source's pages."""

    api: bool = False
    html_transports: list[str] = Field(default_factory=list)
    browser_headless: bool | None = None

    # Whether a browser that is not headless keeps its pages out of sight.
    browser_hidden: bool = False

    # Whether a challenged headless browser retries with a window.
    headed_fallback: bool = False


class SourceInfo(_Model):
    """What an adapter does and whether it can run."""

    source: str
    group: str
    requires: list[Requirement]
    status: SourceStatus
    access: SourceAccess

    # Whether a scrape without an explicit source list runs the adapter.
    default: bool


class HttpAdapter(ABC):
    """Base for adapters that fetch pages of one source through an `HttpClient`."""

    name: str

    # Label of the adapter's group; a plain string, so an application may pass its own StrEnum.
    group: str = ""

    # Hosts of the source's pages; a URL host equal to one of them, or a subdomain of one,
    # belongs to the source.
    hosts: tuple[str, ...] = ()

    requires: tuple[Requirement, ...] = ()
    profile: Profile = Profile.API

    # User-Agent replacing the profile's one unless the source's settings name another.
    default_user_agent: str | None = None
    secret_params: frozenset[str] = frozenset()
    required_marker: bytes | None = None

    # Body texts of this source's flat refusal pages with the challenge names they report;
    # matched against the lowercased body, and only on a refusal status (403, 429, 503).
    refusal_markers: tuple[tuple[str, str], ...] = ()

    def __init__(self, config: ScrapeConfig, resources: HttpResources) -> None:
        self.config = config
        self.resources = resources
        self._client: HttpClient | None = None

    @property
    def settings(self) -> SourceSettings:
        """Settings of this source."""
        return self.config.sources.of(self.name)

    @property
    def client_settings(self) -> ClientSettings:
        """HTTP settings of this source's clients."""
        return self.config.client_settings(self.name)

    @property
    def _reads_html(self) -> bool:
        return self.profile is Profile.BROWSER

    def access(self) -> SourceAccess:
        """Describe the configured routes to this source's pages in their attempt order."""
        html = self._reads_html
        settings = self.client_settings
        return SourceAccess(
            api=self.profile is Profile.API,
            html_transports=(
                [
                    "patchright" if step.value == "browser" else step.value
                    for step in settings.html_transports
                ]
                if html
                else []
            ),
            browser_headless=settings.http.browser_headless if html else None,
            browser_hidden=html and settings.http.browser_hidden,
            headed_fallback=html and settings.http.headed_fallback,
        )

    def missing_credential(self) -> str | None:
        """Describe a missing credential the adapter cannot run without, if any."""
        return None

    def status(self) -> SourceStatus:
        """Report whether the adapter is enabled and has what it needs."""
        if not self.settings.enabled:
            return SourceStatus(source=self.name, state=SourceState.DISABLED)
        if self._reads_html and not self.client_settings.html_transports:
            return SourceStatus(
                source=self.name,
                state=SourceState.DISABLED,
                detail="no permitted HTML transports",
            )
        if self._reads_html and not escalation_steps(
            self.client_settings.html_transports,
            self.resources.installed,
        ):
            extras = (_TRANSPORT_EXTRAS[step] for step in self.client_settings.html_transports)
            return SourceStatus(
                source=self.name,
                state=SourceState.MISSING_EXTRA,
                detail=" or ".join(extra_requirement(extra) for extra in extras),
            )
        missing = self.missing_credential()
        if missing is not None:
            return SourceStatus(
                source=self.name,
                state=SourceState.MISSING_CREDENTIAL,
                detail=missing,
            )
        return SourceStatus(source=self.name, state=SourceState.READY)

    def resolves(self, url: str) -> bool:
        """Whether the URL's host belongs to the adapter's source."""
        host = (urlsplit(url).hostname or "").lower()
        return any(host == suffix or host.endswith(f".{suffix}") for suffix in self.hosts)

    def headers(self) -> Mapping[str, str]:
        """Extra headers for every request, such as authorization."""
        return {}

    def user_agent(self) -> str | None:
        """User-Agent replacing the profile's one, if any."""
        return self.settings.user_agent or self.default_user_agent

    def client_spec(self, profile: Profile) -> ClientSpec:
        """Describe a client of this adapter with the given profile."""
        headers = dict(self.headers())
        if (user_agent := self.user_agent()) is not None:
            headers["user-agent"] = user_agent
        return ClientSpec(
            self.name,
            profile,
            headers,
            self.secret_params,
            self.required_marker,
            self.refusal_markers,
        )

    @property
    def client(self) -> HttpClient:
        """HTTP client of this adapter, created on first use."""
        if self._client is None:
            self._client = HttpClient(
                self.client_spec(self.profile),
                self.client_settings,
                self.resources,
            )
        return self._client

    async def aclose(self) -> None:
        """Close the HTTP client if it was opened."""
        if self._client is not None:
            await self._client.aclose()
            self._client = None
