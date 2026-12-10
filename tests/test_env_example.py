"""The commented reference of every SCRAPER_* variable stays in step with the settings.

The .env.example of the application documents AppSettings, not the engine's Settings:
its books and quotes sections exist only in the application's sources container.
"""

import re
from pathlib import Path

from app.settings import AppSettings
from scraper.cli.settings import env_fields

ENV_EXAMPLE = Path(__file__).parents[1] / ".env.example"


def test_env_example_parses_to_defaults() -> None:
    assert AppSettings(_env_file=ENV_EXAMPLE) == AppSettings()


def test_env_example_documents_every_setting() -> None:
    documented = set(re.findall(r"^#? ?(SCRAPER_[A-Z_]+)=", ENV_EXAMPLE.read_text(), re.MULTILINE))
    settings = {name for name, _ in env_fields(AppSettings)}

    assert settings - documented == set(), "add new settings to .env.example"
    assert documented - settings == set(), "remove stale settings from .env.example"
