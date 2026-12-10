"""Pieces shared by the engine's command and the application's command."""

import logging
import signal
import sys
import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Annotated

import typer
from pydantic import ValidationError
from typer.models import OptionInfo

from scraper import ConfigurationError, TraceEvent, package_version
from scraper.cli.render import OutputFormat
from scraper.cli.settings import Settings
from scraper.logs import RunJournal, RunOutcome, run_journal, setup_logging

EXIT_USAGE = 2
EXIT_NOTHING_MATCHED = 3
EXIT_TERMINATED = 143

OUTCOMES = {
    0: RunOutcome.OK,
    EXIT_USAGE: RunOutcome.USAGE_ERROR,
    EXIT_NOTHING_MATCHED: RunOutcome.NOTHING_MATCHED,
    EXIT_TERMINATED: RunOutcome.INTERRUPTED,
}

ConfigOption = Annotated[
    Path | None,
    typer.Option("--config", help="TOML settings file.", dir_okay=False, show_default=False),
]
VerboseOption = Annotated[
    bool,
    typer.Option("--verbose", "--debug", "-V", help="Log debug messages to stderr."),
]
FormatOption = Annotated[OutputFormat, typer.Option("--format", "-f", help="Output format.")]

# Logger of the browser transports, whose warnings ask for a challenge solved by hand.
_BROWSER_LOGGER = "scraper.http"


class Terminated(KeyboardInterrupt):
    """The process received SIGTERM."""


class _BrowserNotice(logging.Handler):
    """Print browser transport warnings to stderr when other logs are hidden."""

    def emit(self, record: logging.LogRecord) -> None:
        typer.echo(record.getMessage(), err=True)


def show_browser_notices(show: bool) -> None:
    """Print the browser transports' warnings to stderr, or stop doing so."""
    browser_logger = logging.getLogger(_BROWSER_LOGGER)
    for handler in [h for h in browser_logger.handlers if isinstance(h, _BrowserNotice)]:
        browser_logger.removeHandler(handler)
    if show:
        browser_logger.addHandler(_BrowserNotice(logging.WARNING))


def usage_error(message: str) -> typer.Exit:
    """Print the message to stderr and return the exit that ends the command as a usage error."""
    typer.echo(f"Error: {message}", err=True)
    return typer.Exit(EXIT_USAGE)


def version_option(program: str) -> OptionInfo:
    """Build the eager `--version` option of a command."""

    def show(value: bool) -> None:
        if value:
            typer.echo(f"{program} {package_version()}")
            raise typer.Exit

    option: OptionInfo = typer.Option(
        "--version",
        callback=show,
        is_eager=True,
        help="Show the version and exit.",
    )
    return option


def command_settings[S: Settings](
    loader: Callable[..., S],
    config: Path | None,
    verbose: bool,
) -> S:
    """Load settings and configure logging; problems with either are usage errors."""
    try:
        settings = loader(config)
    except ValidationError as error:
        typer.echo(f"Invalid configuration: {error}", err=True)
        raise typer.Exit(EXIT_USAGE) from error
    except ConfigurationError as error:
        raise usage_error(str(error)) from error

    log = settings.log.model_copy(update={"level": "DEBUG"}) if verbose else settings.log
    try:
        setup_logging(log, console=verbose)
    except OSError as error:
        raise usage_error(f"cannot set up logging: {error}") from error
    show_browser_notices(not verbose)
    if not verbose:
        # httpx logs every request at INFO; the run journal reports failures per source instead.
        for name in ("httpx", "httpcore"):
            logging.getLogger(name).setLevel(logging.WARNING)
    return settings


@contextmanager
def journal(
    settings: Settings,
    command: str,
    argv: list[str] | None = None,
) -> Iterator[RunJournal]:
    """Journal one command run; its exit code gives the outcome.

    A `ConfigurationError` raised inside ends the run as a usage error.
    """
    with run_journal(settings.run_log(), command=command, argv=argv) as run:
        run.event(TraceEvent.RUN_SETTINGS, settings=settings.model_dump(mode="json"))
        try:
            try:
                yield run
            except ConfigurationError as error:
                raise usage_error(str(error)) from error
            except Terminated as error:
                raise typer.Exit(EXIT_TERMINATED) from error
        except typer.Exit as exit_:
            run.set_outcome(OUTCOMES.get(exit_.exit_code, RunOutcome.CRASH), exit_.exit_code)
            raise
        run.set_outcome(RunOutcome.OK, 0)


@contextmanager
def sigterm_unwinds() -> Iterator[None]:
    """Turn SIGTERM into `Terminated` while the block runs, so context managers unwind.

    The command then exits 143. Only on POSIX and in the main thread; elsewhere the block
    runs unchanged.
    """
    if sys.platform == "win32" or threading.current_thread() is not threading.main_thread():
        yield
        return

    def terminate(_signum: int, _frame: object) -> None:
        raise Terminated

    previous = signal.signal(signal.SIGTERM, terminate)
    try:
        yield
    except Terminated as error:
        raise typer.Exit(EXIT_TERMINATED) from error
    finally:
        signal.signal(signal.SIGTERM, previous)
