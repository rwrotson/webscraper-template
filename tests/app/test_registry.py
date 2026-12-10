import pytest

from app.registry import ADAPTERS, build_adapters, describe_section, describe_sources
from app.settings import AppSources
from app.sources.base import SourceAdapter
from app.sources.books import BooksAdapter
from app.sources.quotes import QuotesAdapter
from scraper import ConfigurationError, Profile, ScrapeConfig, SourceSettings
from scraper.http import HttpResources
from tests.conftest import fast_scrape_config


def test_every_adapter_has_a_settings_section_and_no_section_is_stale() -> None:
    assert [adapter.name for adapter in ADAPTERS] == ["books", "quotes"]
    assert {adapter.name for adapter in ADAPTERS} == set(AppSources.model_fields)
    assert len({adapter.name for adapter in ADAPTERS}) == len(ADAPTERS)


def test_sections_are_source_settings() -> None:
    for field in AppSources.model_fields.values():
        annotation = field.annotation
        assert isinstance(annotation, type)
        assert issubclass(annotation, SourceSettings)


def test_adapters_read_their_own_section() -> None:
    config = fast_scrape_config()

    for adapter in build_adapters(config, HttpResources()):
        assert adapter.settings is getattr(config.sources, adapter.name)


def test_adapters_declare_their_profile_and_hosts() -> None:
    profiles = {adapter.name: adapter.profile for adapter in ADAPTERS}

    assert profiles == {"books": Profile.API, "quotes": Profile.BROWSER}
    assert BooksAdapter.hosts == ("books.toscrape.com",)
    assert QuotesAdapter.hosts == ("quotes.toscrape.com",)
    assert {adapter.group for adapter in ADAPTERS} == {"catalog"}


def test_describe_sources_lists_every_source_with_its_status() -> None:
    # The engine's bare config runs no default source; the template's set runs both.
    config = ScrapeConfig(sources=AppSources(), default_sources=("books", "quotes"))
    infos = {info.source: info for info in describe_sources(config)}

    assert set(infos) == {"books", "quotes"}
    assert all(info.status.ready for info in infos.values())
    assert all(info.default for info in infos.values())
    assert infos["books"].group == "catalog"
    assert infos["books"].access.api
    assert not infos["books"].access.html_transports
    assert infos["quotes"].access.html_transports == [
        "httpx",
        "impersonate",
        "patchright",
        "nodriver",
    ]


def test_describe_sources_marks_only_the_default_sources() -> None:
    config = ScrapeConfig(default_sources=("quotes",))

    infos = {info.source: info for info in describe_sources(config)}

    assert not infos["books"].default
    assert infos["quotes"].default


def test_describe_sources_reports_a_disabled_source() -> None:
    sources = AppSources.model_validate({"quotes": {"enabled": False}})
    config = ScrapeConfig(sources=sources)

    infos = {info.source: info for info in describe_sources(config)}

    assert not infos["quotes"].status.ready
    assert infos["quotes"].status.state.value == "disabled"


@pytest.mark.parametrize("default_sources", [("nope",), ("books", "nope")])
def test_describe_sources_rejects_unknown_default_sources(default_sources: tuple[str, ...]) -> None:
    with pytest.raises(ConfigurationError, match="unknown sources"):
        describe_sources(ScrapeConfig(default_sources=default_sources))


def test_every_source_summarizes_its_section() -> None:
    sections = {
        "books": {"listings": 20, "read": 0, "books": []},
        "quotes": {"authors": 1, "author": {"name": "Jane Austen"}},
    }

    assert {name: describe_section(name, section) for name, section in sections.items()} == {
        "books": "20 listings, 0 read",
        "quotes": "Jane Austen",
    }


def test_an_unknown_source_is_summarized_by_its_counts() -> None:
    assert describe_section("other", {"pages": 2, "items": ["x"]}) == "2 pages"
    assert describe_section("other", {}) == "no facts"


def test_every_adapter_is_a_source_adapter() -> None:
    assert all(issubclass(adapter, SourceAdapter) for adapter in ADAPTERS)
