"""Engine internals shared by scraper layers; the supported public API is `scraper`."""

from .deadline import adapter_deadline, adapter_time_left, pause_adapter_timeout
from .errors import (
    BlockedError,
    ConfigurationError,
    InvalidQueryError,
    NotFoundError,
    RateLimitedError,
    ScraperError,
    SourceError,
)
from .events import TRACE_ATTRIBUTE, TraceEvent, TraceFilter, trace, trace_fields, trace_scope
from .package import DISTRIBUTION, extra_requirement, package_version

__all__ = [
    "DISTRIBUTION",
    "TRACE_ATTRIBUTE",
    "BlockedError",
    "ConfigurationError",
    "InvalidQueryError",
    "NotFoundError",
    "RateLimitedError",
    "ScraperError",
    "SourceError",
    "TraceEvent",
    "TraceFilter",
    "adapter_deadline",
    "adapter_time_left",
    "extra_requirement",
    "package_version",
    "pause_adapter_timeout",
    "trace",
    "trace_fields",
    "trace_scope",
]
