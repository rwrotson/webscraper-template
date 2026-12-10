"""Settings of the application layer: the engine's settings plus this template's sources."""

import os
from pathlib import Path
from typing import Annotated

from pydantic import BeforeValidator
from pydantic_settings import NoDecode

from scraper import ConfigurationError, PerSourceSettings, SourceSettings
from scraper.cli import settings as engine
from scraper.cli.settings import Settings

# Politeness of the demo sources: one request every two seconds, cached for a day.
DEMO_RATE = 0.5
DEMO_TTL = 86400.0


class DemoSourceSettings(SourceSettings):
    """Settings of one demo source: a polite rate and a day of cache by default.

    The engine reads a section through the field's annotation, so an environment
    override of one setting must not drop the others: the defaults live on the
    subclass, not on each field's default value.
    """

    rate: float = DEMO_RATE
    ttl: float | None = DEMO_TTL


class AppSources(PerSourceSettings):
    """Settings of this template's two example sources, by source name."""

    books: DemoSourceSettings = DemoSourceSettings()
    quotes: DemoSourceSettings = DemoSourceSettings()


def _split_names(value: object) -> object:
    """Read a comma-separated string of names as a tuple; other values pass unchanged."""
    if isinstance(value, str):
        return tuple(name.strip() for name in value.split(",") if name.strip())
    return value


class AppSettings(Settings):
    """Command settings of the application: the engine's plus this template's sources.

    The sources container is swapped for the application's subclass of the engine's, so
    named source settings load from SCRAPER_SOURCES__BOOKS__* and SCRAPER_SOURCES__QUOTES__*
    variables and survive the engine's validation as the subclass.
    """

    sources: AppSources = AppSources()

    # The engine's default source set is empty; this template runs its two sources.
    default_sources: Annotated[tuple[str, ...], NoDecode, BeforeValidator(_split_names)] = (
        "books",
        "quotes",
    )


def load_settings(config_file: Path | None = None, **overrides: object) -> AppSettings:
    """Load application settings; `overrides` come from command-line flags and win.

    An explicitly named TOML file must exist; the default one is optional. The engine's
    own loader builds the engine's `Settings` class, so this thin loader repeats its few
    lines for `AppSettings` around the same TOML machinery: the engine's
    `settings_customise_sources` reads its module's toml-file variable, which is set here
    for one load.
    """
    explicit = config_file or os.environ.get(engine.CONFIG_FILE_VARIABLE) or None
    path = Path(explicit) if explicit else engine.default_config_file()
    if explicit and not path.is_file():
        raise ConfigurationError(f"configuration file not found: {path}")
    token = engine._toml_file.set(path)
    try:
        return AppSettings(**overrides)  # type: ignore[arg-type]  # overrides are field values
    finally:
        engine._toml_file.reset(token)
