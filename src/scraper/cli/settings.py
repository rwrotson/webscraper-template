import os
from collections.abc import Iterator
from contextvars import ContextVar
from pathlib import Path
from typing import Annotated

from platformdirs import user_cache_path, user_config_path, user_data_path, user_log_path
from pydantic import BaseModel, Field
from pydantic.fields import FieldInfo
from pydantic_settings import (
    BaseSettings,
    NoDecode,
    PydanticBaseSettingsSource,
    SettingsConfigDict,
    TomlConfigSettingsSource,
)

from scraper import (
    CacheSettings,
    ConfigurationError,
    HttpSettings,
    PerSourceSettings,
    ScrapeConfig,
)
from scraper.config import SourceNames
from scraper.logs import LogSettings, RunLogSettings

APP_NAME = "scraper"
CONFIG_FILE_VARIABLE = "SCRAPER_CONFIG_FILE"

# The engine's default source set, used when SCRAPER_DEFAULT_SOURCES is unset.
_DEFAULT_SOURCES: tuple[str, ...] = ScrapeConfig.model_fields["default_sources"].default

# Profile directory settings and the transport directory each defaults to.
_PROFILE_FIELDS = {"patchright_profile_dir": "patchright", "nodriver_profile_dir": "nodriver"}

# TOML file that load_settings() adds below the environment and .env for one load.
_toml_file: ContextVar[Path | None] = ContextVar("scraper_toml_file", default=None)


# Source names from the environment: a comma-separated string, not JSON.
type EnvSourceNames = Annotated[SourceNames, NoDecode]


class Settings(BaseSettings):
    """Load command settings from flags, SCRAPER_* variables, .env, and a TOML file."""

    model_config = SettingsConfigDict(
        env_prefix="SCRAPER_",
        env_file=".env",
        env_nested_delimiter="__",
        env_ignore_empty=True,
        extra="ignore",
    )

    config_file: Path | None = Field(
        default=None,
        description="TOML file with settings; read from the process environment or --config "
        "only. Default: config.toml in the user configuration directory",
    )
    adapter_timeout: float = Field(default=30.0, gt=0, description="Seconds per adapter call")

    default_sources: EnvSourceNames = Field(
        default=_DEFAULT_SOURCES,
        description="Source names a scrape runs when no source list is given",
    )

    concurrency: int = Field(default=8, ge=1, description="Sources queried at once in a scrape")
    log: LogSettings = Field(default_factory=LogSettings)
    runs: RunLogSettings = Field(default_factory=RunLogSettings)
    http: HttpSettings = Field(default_factory=HttpSettings)
    cache: CacheSettings = Field(default_factory=CacheSettings)
    sources: PerSourceSettings = Field(default_factory=PerSourceSettings)

    @classmethod
    def settings_customise_sources(
        cls,
        settings_cls: type[BaseSettings],
        init_settings: PydanticBaseSettingsSource,
        env_settings: PydanticBaseSettingsSource,
        dotenv_settings: PydanticBaseSettingsSource,
        file_secret_settings: PydanticBaseSettingsSource,  # noqa: ARG003 -- base signature
    ) -> tuple[PydanticBaseSettingsSource, ...]:
        """Read flags, then the environment, then .env, then the TOML file if one is set."""
        toml_file = _toml_file.get()
        if toml_file is None:
            return init_settings, env_settings, dotenv_settings
        toml = TomlConfigSettingsSource(settings_cls, toml_file=toml_file)
        return init_settings, env_settings, dotenv_settings, toml

    def scrape_config(self) -> ScrapeConfig:
        """Build the engine configuration; cache and browser profiles live in user directories."""
        cache = self.cache
        if cache.path is None:
            cache = cache.model_copy(update={"path": default_cache_file()})
        profiles = {
            field: default_profile_dir(transport)
            for field, transport in _PROFILE_FIELDS.items()
            if getattr(self.http, field) is None
        }
        http = self.http.model_copy(update=profiles)
        fields = {name: getattr(self, name) for name in ScrapeConfig.model_fields}
        return ScrapeConfig.model_validate(fields | {"cache": cache, "http": http})

    def run_log(self) -> RunLogSettings:
        """Build the run journal settings; the journal lives in the user log directory."""
        if self.runs.dir is not None:
            return self.runs
        return self.runs.model_copy(update={"dir": default_log_dir()})


def default_config_file() -> Path:
    """Return config.toml in the user configuration directory."""
    return user_config_path(APP_NAME) / "config.toml"


def default_cache_file() -> Path:
    """Return the response cache in the user cache directory."""
    return user_cache_path(APP_NAME) / "responses.sqlite"


def default_profile_dir(transport: str) -> Path:
    """Return the browser profile of a transport in the user data directory."""
    return user_data_path(APP_NAME) / "profiles" / transport


def default_log_dir() -> Path:
    """Return the user log directory, which holds the run journal."""
    return user_log_path(APP_NAME)


def nested_model(field: FieldInfo) -> type[BaseModel] | None:
    """Return the settings model of a nested section, if the field is one."""
    for candidate in getattr(field.annotation, "__args__", (field.annotation,)):
        if isinstance(candidate, type) and issubclass(candidate, BaseModel):
            return candidate
    return None


def env_fields(
    model: type[BaseModel] = Settings,
    prefix: str = "SCRAPER_",
) -> Iterator[tuple[str, FieldInfo]]:
    """Yield every leaf setting with its environment variable name."""
    for name, field in model.model_fields.items():
        variable = f"{prefix}{name.upper()}"
        section = nested_model(field)
        if section is None:
            yield variable, field
        else:
            yield from env_fields(section, f"{variable}__")


def load_settings[S: Settings = Settings](
    config_file: Path | None = None,
    *,
    settings_class: type[S] = Settings,  # type: ignore[assignment]  # the default is S's default
    **overrides: object,
) -> S:
    """Load settings; `overrides` come from command-line flags and win over every file.

    `settings_class` is the `Settings` subclass to build. An explicitly named TOML file
    must exist; the default one is optional.
    """
    explicit = config_file or os.environ.get(CONFIG_FILE_VARIABLE) or None
    path = Path(explicit) if explicit else default_config_file()
    if explicit and not path.is_file():
        raise ConfigurationError(f"configuration file not found: {path}")
    token = _toml_file.set(path)
    try:
        return settings_class(**overrides)  # type: ignore[arg-type]  # overrides are field values
    finally:
        _toml_file.reset(token)
