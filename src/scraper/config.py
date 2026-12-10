import re
from enum import StrEnum
from pathlib import Path
from typing import Annotated, Any, Self
from urllib.parse import urlsplit

from pydantic import (
    AfterValidator,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    SecretStr,
    model_validator,
)

# Contact address sent in the User-Agent of API requests, so a site can reach the operator.
# Replace it with the real URL or e-mail address of the project built on this template.
DEFAULT_CONTACT = "https://example.com/contact"

# Proxy setting that connects without a proxy, ignoring the environment.
DIRECT = "direct"

_PROXY_SCHEMES = frozenset({"http", "https"})


class _Model(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


def _check_proxy(value: SecretStr) -> SecretStr:
    proxy = value.get_secret_value()
    if proxy == DIRECT:
        return value
    try:
        parts = urlsplit(proxy)
        valid = parts.scheme in _PROXY_SCHEMES and bool(parts.hostname) and parts.port is not None
    except ValueError:
        valid = False
    if not valid:
        raise ValueError("expected 'direct' or an http:// or https:// proxy URL with a port")
    return value


# Secret because a proxy URL may carry a user name and password.
type Proxy = Annotated[SecretStr, AfterValidator(_check_proxy)]


def _split_names(value: object) -> object:
    """Read a comma-separated string of names as a tuple; other values pass unchanged."""
    if isinstance(value, str):
        return tuple(name.strip() for name in value.split(",") if name.strip())
    return value


# Source names, given as a sequence or as one comma-separated string.
type SourceNames = Annotated[tuple[str, ...], BeforeValidator(_split_names)]

# Host of a proxy bypass list: a name or address, with an optional '*.' or '.', or '<local>'.
_BYPASS_HOST = re.compile(r"^(\*\.)?\.?[a-z0-9.\-:\[\]]+$|^<local>$")


def _check_hosts(value: tuple[str, ...]) -> tuple[str, ...]:
    """Keep the separators that split a bypass list out of the host names."""
    hosts = tuple(host.strip().lower() for host in value)
    if any(not _BYPASS_HOST.match(host) for host in hosts):
        raise ValueError("expected host names such as 'example.org' or '.example.org'")
    return hosts


# Hosts of a bypass list, given as a sequence or as a JSON array in the environment.
type Hosts = Annotated[tuple[str, ...], AfterValidator(_check_hosts)]


def _check_switches(value: tuple[str, ...]) -> tuple[str, ...]:
    """Reject arguments that Chromium would read as a page to open."""
    if any(not switch.startswith("--") for switch in value):
        raise ValueError("extra Chromium switches start with '--'")
    return value


# Extra Chromium switches, given as a sequence or as a JSON array in the environment.
type Switches = Annotated[tuple[str, ...], AfterValidator(_check_switches)]


class Escalation(StrEnum):
    """Transport available to an HTML adapter."""

    HTTPX = "httpx"
    IMPERSONATE = "impersonate"
    BROWSER = "browser"
    PATCHRIGHT = "patchright"
    NODRIVER = "nodriver"


def _normalize_transports(value: tuple[Escalation, ...]) -> tuple[Escalation, ...]:
    """Read 'patchright' as 'browser' and reject repeated transports."""
    steps = tuple(Escalation.BROWSER if step is Escalation.PATCHRIGHT else step for step in value)
    if len(steps) != len(set(steps)):
        raise ValueError("HTML transports must be distinct ('patchright' is 'browser')")
    return steps


# Ordered HTML transports; 'patchright' is another name of 'browser'.
type Transports = Annotated[tuple[Escalation, ...], AfterValidator(_normalize_transports)]

DEFAULT_HTML_TRANSPORTS: tuple[Escalation, ...] = (
    Escalation.HTTPX,
    Escalation.IMPERSONATE,
    Escalation.BROWSER,
    Escalation.NODRIVER,
)


class HttpSettings(_Model):
    """HTTP behaviour shared by all adapters."""

    timeout: float = Field(default=15.0, gt=0, description="Seconds per HTTP request")
    contact: str = Field(
        default=DEFAULT_CONTACT,
        description="URL or e-mail address sent in the User-Agent of API requests",
    )
    retries: int = Field(default=3, ge=0, description="Retries after 429, 5xx, or network errors")
    retry_base: float = Field(
        default=1.0,
        gt=0,
        description="Seconds of the first backoff; it doubles on each retry",
    )
    max_retry_wait: float = Field(
        default=60.0,
        ge=0,
        description="Longest Retry-After wait, in seconds, before giving up",
    )
    escalation: Transports = Field(
        default=(Escalation.IMPERSONATE, Escalation.BROWSER, Escalation.NODRIVER),
        description="Additional HTML transports allowed globally; source order is preserved",
    )
    browser_headless: bool = Field(
        default=True,
        description="Run Patchright and Nodriver without a visible browser window",
    )
    browser_hidden: bool = Field(
        default=False,
        description=(
            "Run Patchright and Nodriver as ordinary browsers out of sight: Nodriver without a "
            "window, Patchright in one minimized window; used when browser_headless is false"
        ),
    )
    browser_window_size: str = Field(
        default="1440x900",
        pattern=r"^[1-9]\d*x[1-9]\d*$",
        description="Window size of Patchright and Nodriver, as WIDTHxHEIGHT",
    )
    browser_mask_headless: bool = Field(
        default=True,
        description=(
            "Give headless Patchright and Nodriver pages the User-Agent and Client Hints of a "
            "windowed browser instead of HeadlessChrome: those a headed or hidden session kept "
            "in the profile, otherwise the browser's own without the headless tokens"
        ),
    )
    browser_args: Switches = Field(
        default=(),
        description="Extra Chromium switches appended by Patchright and Nodriver; a JSON array",
    )
    patchright_channel: str = Field(
        default="chromium",
        pattern="^(chromium|chrome)$",
        description="Patchright browser: bundled Chromium (the tested channel) or installed Chrome",
    )
    patchright_sandbox: bool = Field(
        default=True,
        description="Enable Chrome's sandbox for Patchright; disable only for a trusted browser",
    )
    patchright_profile_dir: Path | None = Field(
        default=None,
        description="Optional dedicated Chrome profile for Patchright, retained between runs",
    )
    browser_challenge_wait: float = Field(
        default=10.0,
        ge=0,
        description=(
            "Seconds the browser transports of one request wait together for a challenge or "
            "required page state; a Cloudflare challenge that stops changing ends the wait early"
        ),
    )
    browser_auto_solve: bool = Field(
        default=False,
        description=(
            "Click the checkbox of a Cloudflare challenge in a hidden or visible Patchright or "
            "Nodriver page, at most twice per page"
        ),
    )
    browser_solve_wait: float = Field(
        default=20.0,
        ge=0,
        description=(
            "Seconds that replace browser_challenge_wait while browser_auto_solve is on; a click "
            "needs about 18 s from the page's load to its result"
        ),
    )
    headed_fallback: bool = Field(
        default=True,
        description=(
            "Retry a challenged headless Patchright or Nodriver page in a visible browser "
            "and keep the source headed for the rest of the run"
        ),
    )
    headed_challenge_wait: float = Field(
        default=60.0,
        ge=0,
        description=(
            "Seconds a visible browser waits, after the automatic wait, for a challenge "
            "completed by hand; not counted in the adapter timeout"
        ),
    )
    nodriver_browser_path: Path | None = Field(
        default=None,
        description="Chrome executable for Nodriver; unset uses its system discovery",
    )
    nodriver_profile_dir: Path | None = Field(
        default=None,
        description=(
            "Optional dedicated Chrome profile for Nodriver, retained between runs; "
            "hidden mode always uses a temporary profile"
        ),
    )
    nodriver_sandbox: bool = Field(
        default=True,
        description="Enable Chrome's sandbox for Nodriver; disable only for a trusted browser",
    )
    max_response_bytes: int = Field(
        default=10_000_000,
        gt=0,
        description="Responses larger than this are rejected",
    )
    proxy: Proxy | None = Field(
        default=None,
        description=(
            "Proxy of every source: 'direct' for none, or an http(s):// URL; "
            "unset: HTTP(S)_PROXY, ALL_PROXY and NO_PROXY from the environment"
        ),
    )
    proxy_bypass: Hosts = Field(
        default=(),
        description=(
            "Hosts that every transport connects to without an explicit proxy, given as a "
            "JSON array; a leading '.' adds the subdomains"
        ),
    )

    @model_validator(mode="after")
    def distinct_browser_profiles(self) -> Self:
        """Keep the two browser transports from sharing one writable profile."""
        if (
            self.patchright_profile_dir is not None
            and self.nodriver_profile_dir is not None
            and self.patchright_profile_dir.expanduser().resolve()
            == self.nodriver_profile_dir.expanduser().resolve()
        ):
            raise ValueError("Patchright and Nodriver must use separate profile directories")
        return self


class CacheSettings(_Model):
    """On-disk cache of HTTP responses."""

    enabled: bool = Field(default=True, description="Read and write the response cache")
    path: Path | None = Field(
        default=None,
        description="SQLite file of the cache; no cache when unset",
    )
    ttl: float = Field(default=7 * 86400, ge=0, description="Seconds a response stays fresh")
    not_found_ttl: float = Field(
        default=86400,
        ge=0,
        description="Seconds a 'not found' response stays fresh",
    )
    blocked_ttl: float = Field(
        default=86400,
        ge=0,
        description="Seconds a page refused by bot protection is not requested again",
    )


def _rate(default: float, note: str = "") -> Any:  # noqa: ANN401 -- a Pydantic field
    return Field(default=default, gt=0, description=f"Requests per second{note}")


def _transports(*default: Escalation) -> Any:  # noqa: ANN401 -- a Pydantic field
    return Field(
        default=default,
        description="Ordered HTML transports, filtered by http.escalation",
    )


def _headless(default: bool | None = None) -> Any:  # noqa: ANN401 -- a Pydantic field
    return Field(
        default=default,
        description="Browser mode of this source; unset uses http.browser_headless",
    )


def _hidden(default: bool | None = None) -> Any:  # noqa: ANN401 -- a Pydantic field
    return Field(
        default=default,
        description="Hidden windowed browser for this source; unset uses http.browser_hidden",
    )


class SourceSettings(_Model):
    """Settings of one source; each source's subclass holds its defaults."""

    enabled: bool = Field(default=True, description="Use this source")
    rate: float = _rate(1.0)
    ttl: float | None = Field(
        default=None,
        ge=0,
        description="Cache lifetime in seconds; cache.ttl when unset",
    )
    user_agent: str | None = Field(
        default=None,
        description="User-Agent of this source's requests; the source default when unset",
    )
    proxy: Proxy | None = Field(
        default=None,
        description="Proxy of this source: 'direct' or an http(s):// URL; http.proxy when unset",
    )
    html_transports: Transports = _transports(*DEFAULT_HTML_TRANSPORTS)
    browser_headless: bool | None = _headless()
    browser_hidden: bool | None = _hidden()


class PerSourceSettings(_Model):
    """Settings of each source, by source name; applications subclass it with named fields."""

    def of(self, source: str) -> SourceSettings:
        """Return a source's settings; an unknown name gets the base defaults."""
        settings = getattr(self, source, None)
        return settings if isinstance(settings, SourceSettings) else SourceSettings()


class ClientSettings(_Model):
    """HTTP settings of one source after its own settings override the shared ones."""

    http: HttpSettings
    rate: float = Field(gt=0)
    ttl: float = Field(ge=0)
    not_found_ttl: float = Field(ge=0)
    blocked_ttl: float = Field(ge=0)
    proxy: Proxy | None = None
    html_transports: tuple[Escalation, ...]

    @property
    def proxy_url(self) -> str | None:
        """Return the proxy setting: 'direct', a URL, or None for the environment."""
        return self.proxy.get_secret_value() if self.proxy is not None else None


class ScrapeConfig(_Model):
    """Configuration of a scrape run: sources, the HTTP stack, and the cache."""

    http: HttpSettings = HttpSettings()
    cache: CacheSettings = CacheSettings()
    adapter_timeout: float = Field(default=30.0, gt=0, description="Seconds per adapter call")
    default_sources: SourceNames = Field(
        default=(),
        description="Source names a scrape runs when no source list is given",
    )
    concurrency: int = Field(default=8, ge=1, description="Sources queried at once in a scrape")
    sources: PerSourceSettings = PerSourceSettings()

    def client_settings(self, source: str) -> ClientSettings:
        """Resolve the HTTP settings of a source's clients."""
        settings = self.sources.of(source)
        allowed = {Escalation.HTTPX, *self.http.escalation}
        headless = settings.browser_headless
        if headless is None:
            headless = self.http.browser_headless
        hidden = settings.browser_hidden
        if hidden is None:
            hidden = self.http.browser_hidden
        return ClientSettings(
            http=self.http.model_copy(
                update={"browser_headless": headless, "browser_hidden": hidden}
            ),
            rate=settings.rate,
            ttl=self.cache.ttl if settings.ttl is None else settings.ttl,
            not_found_ttl=self.cache.not_found_ttl,
            blocked_ttl=self.cache.blocked_ttl,
            proxy=self.http.proxy if settings.proxy is None else settings.proxy,
            html_transports=tuple(step for step in settings.html_transports if step in allowed),
        )
