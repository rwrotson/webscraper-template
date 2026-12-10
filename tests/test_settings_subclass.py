"""Settings subclasses keep their type and load nested overrides from the environment.

The application settings will carry an AppSources value that extends the engine's
PerSourceSettings with named source fields (the plan's AppSources(PerSourceSettings)
design). These tests pin down the pydantic-settings behavior that design relies on:
nested environment overrides of the added fields, and preservation of the subclass
instance through validation instead of coercion to the base class.
"""

import pytest
from pydantic import BaseModel, ConfigDict
from pydantic_settings import BaseSettings, SettingsConfigDict


class SourceSettings(BaseModel):
    """Base per-source settings, as the engine defines them."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    rate: float = 1.0


class PerSourceSettings(BaseModel):
    """The engine's container of per-source settings."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    generic: SourceSettings = SourceSettings()


class AppSources(PerSourceSettings):
    """The application container, adding a named source field."""

    books: SourceSettings = SourceSettings()


class ScrapeConfig(BaseModel):
    """A plain-model consumer of the sources container, like the engine's config."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    sources: PerSourceSettings = PerSourceSettings()


class Settings(BaseSettings):
    """Engine-level settings loading a nested sources field from SCRAPER_* variables."""

    model_config = SettingsConfigDict(
        env_prefix="SCRAPER_",
        env_nested_delimiter="__",
        env_ignore_empty=True,
        extra="ignore",
    )

    sources: PerSourceSettings = PerSourceSettings()


class AppSettings(Settings):
    """Application settings that swap in the extended sources container."""

    sources: AppSources = AppSources()


def test_named_source_field_survives_the_settings_defaults() -> None:
    settings = AppSettings()

    assert isinstance(settings.sources, AppSources)
    assert settings.sources.books.rate == 1.0


def test_environment_overrides_the_nested_named_field(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("SCRAPER_SOURCES__BOOKS__RATE", "0.25")

    settings = AppSettings()

    assert settings.sources.books.rate == 0.25
    assert settings.sources.generic.rate == 1.0


def test_subclass_instance_passes_through_validation() -> None:
    """revalidate_instances='never' (the default) keeps the subclass instead of coercing."""
    sources = AppSources()

    assert AppSettings(sources=sources).sources is sources
    assert Settings(sources=sources).sources is sources
    assert ScrapeConfig(sources=sources).sources is sources
