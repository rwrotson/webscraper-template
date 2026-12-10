import tomllib
from importlib.metadata import PackageNotFoundError
from pathlib import Path

import pytest

from scraper.core import package
from scraper.core.package import DISTRIBUTION, extra_requirement, package_version


def test_distribution_is_the_project_name() -> None:
    pyproject = Path(__file__).parents[2] / "pyproject.toml"

    assert tomllib.loads(pyproject.read_text())["project"]["name"] == DISTRIBUTION


def test_an_unbuilt_tree_reports_version_zero(monkeypatch: pytest.MonkeyPatch) -> None:
    def missing(name: str) -> str:
        raise PackageNotFoundError(name)

    monkeypatch.setattr(package, "version", missing)

    assert package_version() == "0"


def test_extra_requirement_names_the_distribution() -> None:
    assert extra_requirement("cli") == f"{DISTRIBUTION}[cli]"
