"""Reusable async scraping engine: transport escalation, challenge solving, caching, rate
limiting."""

import logging
from typing import TYPE_CHECKING

from .config import (
    DIRECT,
    CacheSettings,
    ClientSettings,
    Escalation,
    HttpSettings,
    PerSourceSettings,
    ScrapeConfig,
    SourceSettings,
)
from .core import (
    DISTRIBUTION,
    TRACE_ATTRIBUTE,
    BlockedError,
    ConfigurationError,
    InvalidQueryError,
    NotFoundError,
    RateLimitedError,
    ScraperError,
    SourceError,
    TraceEvent,
    TraceFilter,
    adapter_deadline,
    adapter_time_left,
    extra_requirement,
    package_version,
    pause_adapter_timeout,
    trace,
    trace_scope,
)

if TYPE_CHECKING:
    from .adapter import (
        HttpAdapter,
        Requirement,
        SourceAccess,
        SourceInfo,
        SourceState,
        SourceStatus,
    )
    from .html import attribute, attribute_json, json_ld, parse_html, prose, text_of
    from .http import (
        BROWSER_STEPS,
        BROWSERS,
        CHROME,
        FIREFOX,
        RETRY_STATUSES,
        BrowserFetcher,
        BrowserIdentity,
        BrowserLease,
        BrowserMode,
        BrowserSessions,
        ClientSpec,
        Fetcher,
        FetcherFactory,
        HostLimiters,
        HttpClient,
        HttpResources,
        HttpxFetcher,
        ImpersonateFetcher,
        NodriverFetcher,
        Profile,
        RateLimiter,
        Request,
        Response,
        ResponseCache,
        ResponseTooLargeError,
        RetryPolicy,
        TransportError,
        api_headers,
        browser_headers,
        cache_key,
        detect_challenge,
        escalation_steps,
        launch_proxy,
        open_cache,
        parse_retry_after,
        redact,
        route,
        route_profile,
    )
    from .search import SearchHit, SearchPageAdapter, pick_hit, text_similarity

# The http, adapter, search and html layers import httpx and selectolax, so they are
# imported on first use of one of their names; the app and logs layers can take the core
# and config names from scraper without loading the HTTP stack.
_HTTP_NAMES = frozenset(
    {
        "BROWSERS",
        "BROWSER_STEPS",
        "CHROME",
        "FIREFOX",
        "RETRY_STATUSES",
        "BrowserFetcher",
        "BrowserIdentity",
        "BrowserLease",
        "BrowserMode",
        "BrowserSessions",
        "ClientSpec",
        "Fetcher",
        "FetcherFactory",
        "HostLimiters",
        "HttpClient",
        "HttpResources",
        "HttpxFetcher",
        "ImpersonateFetcher",
        "NodriverFetcher",
        "Profile",
        "RateLimiter",
        "Request",
        "Response",
        "ResponseCache",
        "ResponseTooLargeError",
        "RetryPolicy",
        "TransportError",
        "api_headers",
        "browser_headers",
        "cache_key",
        "detect_challenge",
        "escalation_steps",
        "launch_proxy",
        "open_cache",
        "parse_retry_after",
        "redact",
        "route",
        "route_profile",
    },
)
_ADAPTER_NAMES = frozenset(
    {
        "HttpAdapter",
        "Requirement",
        "SourceAccess",
        "SourceInfo",
        "SourceState",
        "SourceStatus",
    },
)
_SEARCH_NAMES = frozenset({"SearchHit", "SearchPageAdapter", "pick_hit", "text_similarity"})
_HTML_NAMES = frozenset(
    {"attribute", "attribute_json", "json_ld", "parse_html", "prose", "text_of"},
)


def __getattr__(name: str) -> object:
    if name in _HTTP_NAMES:
        from . import http  # noqa: PLC0415 -- deferred, see _HTTP_NAMES

        return getattr(http, name)
    if name in _ADAPTER_NAMES:
        from . import adapter  # noqa: PLC0415 -- deferred, see _ADAPTER_NAMES

        return getattr(adapter, name)
    if name in _SEARCH_NAMES:
        from . import search  # noqa: PLC0415 -- deferred, see _SEARCH_NAMES

        return getattr(search, name)
    if name in _HTML_NAMES:
        from . import html  # noqa: PLC0415 -- deferred, see _HTML_NAMES

        return getattr(html, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


# Records stay silent unless the application configures logging.
logging.getLogger(__name__).addHandler(logging.NullHandler())

__all__: tuple[str, ...] = (
    "BROWSERS",
    "BROWSER_STEPS",
    "CHROME",
    "DIRECT",
    "DISTRIBUTION",
    "FIREFOX",
    "RETRY_STATUSES",
    "TRACE_ATTRIBUTE",
    "BlockedError",
    "BrowserFetcher",
    "BrowserIdentity",
    "BrowserLease",
    "BrowserMode",
    "BrowserSessions",
    "CacheSettings",
    "ClientSettings",
    "ClientSpec",
    "ConfigurationError",
    "Escalation",
    "Fetcher",
    "FetcherFactory",
    "HostLimiters",
    "HttpAdapter",
    "HttpClient",
    "HttpResources",
    "HttpSettings",
    "HttpxFetcher",
    "ImpersonateFetcher",
    "InvalidQueryError",
    "NodriverFetcher",
    "NotFoundError",
    "PerSourceSettings",
    "Profile",
    "RateLimitedError",
    "RateLimiter",
    "Request",
    "Requirement",
    "Response",
    "ResponseCache",
    "ResponseTooLargeError",
    "RetryPolicy",
    "ScrapeConfig",
    "ScraperError",
    "SearchHit",
    "SearchPageAdapter",
    "SourceAccess",
    "SourceError",
    "SourceInfo",
    "SourceSettings",
    "SourceState",
    "SourceStatus",
    "TraceEvent",
    "TraceFilter",
    "TransportError",
    "adapter_deadline",
    "adapter_time_left",
    "api_headers",
    "attribute",
    "attribute_json",
    "browser_headers",
    "cache_key",
    "detect_challenge",
    "escalation_steps",
    "extra_requirement",
    "json_ld",
    "launch_proxy",
    "open_cache",
    "package_version",
    "parse_html",
    "parse_retry_after",
    "pause_adapter_timeout",
    "pick_hit",
    "prose",
    "redact",
    "route",
    "route_profile",
    "text_of",
    "text_similarity",
    "trace",
    "trace_scope",
)
