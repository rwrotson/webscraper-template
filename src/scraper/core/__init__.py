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

__all__ = [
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
    "pause_adapter_timeout",
    "trace",
    "trace_fields",
    "trace_scope",
]
