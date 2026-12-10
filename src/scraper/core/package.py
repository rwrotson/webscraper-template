"""Name and version of the installed distribution."""

from importlib.metadata import PackageNotFoundError, version

# Distribution name of this project; change it with `[project] name` in pyproject.toml.
DISTRIBUTION = "webscraper-template"


def package_version() -> str:
    """Return the installed distribution's version, or '0' when run from an unbuilt tree."""
    try:
        return version(DISTRIBUTION)
    except PackageNotFoundError:
        return "0"


def extra_requirement(extra: str) -> str:
    """Return the requirement that installs one of the distribution's extras."""
    return f"{DISTRIBUTION}[{extra}]"
