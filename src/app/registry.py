"""The adapters of the application: one per source, built for one run over shared resources."""

from collections.abc import Mapping

from app.sources.base import SourceAdapter
from app.sources.books import BooksAdapter
from app.sources.quotes import QuotesAdapter
from scraper import ConfigurationError, ScrapeConfig, SourceInfo
from scraper.http import HttpResources

# Order matters: the sources of a run run in this order.
ADAPTERS: tuple[type[SourceAdapter], ...] = (
    BooksAdapter,
    QuotesAdapter,
)


def build_adapters(config: ScrapeConfig, resources: HttpResources) -> list[SourceAdapter]:
    """Create every adapter with its settings and the shared HTTP resources."""
    return [adapter(config, resources) for adapter in ADAPTERS]


def describe_section(source: str, section: Mapping[str, object]) -> str:
    """Summarize one source's section of a result on one line."""
    for adapter in ADAPTERS:
        if adapter.name == source:
            return adapter.describe(section)
    counts = ", ".join(f"{value} {key}" for key, value in section.items() if type(value) is int)
    return counts or "no facts"


def describe_sources(config: ScrapeConfig | None = None) -> list[SourceInfo]:
    """List the sources with their group, requirements, status, and configured access.

    Raises `ConfigurationError` when the default source set names an unknown source.
    """
    config = config or ScrapeConfig()
    adapters = {adapter.name for adapter in ADAPTERS}
    unknown = [name for name in config.default_sources if name not in adapters]
    if unknown:
        raise ConfigurationError(f"unknown sources: {', '.join(unknown)}")
    return [
        SourceInfo(
            source=adapter.name,
            group=adapter.group,
            default=adapter.name in config.default_sources,
            requires=list(adapter.requires),
            status=adapter.status(),
            access=adapter.access(),
        )
        for adapter in build_adapters(config, HttpResources())
    ]
