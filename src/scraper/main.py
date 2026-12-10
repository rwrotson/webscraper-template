import sys

from scraper.core import extra_requirement


def main() -> None:
    """Run the command-line interface."""
    try:
        # The console script exists in base installs, so import the optional CLI here.
        from scraper.cli.app import app  # noqa: PLC0415
    except ModuleNotFoundError as error:
        if error.name not in {"typer", "pydantic_settings", "structlog", "rich", "platformdirs"}:
            raise
        sys.stderr.write(f"CLI dependencies are missing. Install '{extra_requirement('cli')}'.\n")
        raise SystemExit(1) from error
    app()
