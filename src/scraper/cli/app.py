import json
import logging
from collections.abc import Iterator
from contextlib import contextmanager
from importlib.metadata import version
from pathlib import Path
from typing import Annotated

import typer
from pydantic import ValidationError

from scraper import ConfigurationError, TraceEvent
from scraper.cli.render import OutputFormat, print_run, print_runs
from scraper.cli.settings import Settings, load_settings
from scraper.logs import (
    RunJournal,
    RunNotFoundError,
    RunOutcome,
    RunRecord,
    find_run,
    read_events,
    read_runs,
    run_journal,
    setup_logging,
)

EXIT_USAGE = 2
EXIT_NOTHING_MATCHED = 3

_OUTCOMES = {
    0: RunOutcome.OK,
    EXIT_USAGE: RunOutcome.USAGE_ERROR,
    EXIT_NOTHING_MATCHED: RunOutcome.NOTHING_MATCHED,
}

# Outcomes that `runs --failed` lists.
_FAILED = frozenset(RunOutcome) - {RunOutcome.OK}

# Logger of the browser transports, whose warnings ask for a challenge solved by hand.
_BROWSER_LOGGER = "scraper.http"


class _BrowserNotice(logging.Handler):
    """Print browser transport warnings to stderr when other logs are hidden."""

    def emit(self, record: logging.LogRecord) -> None:
        typer.echo(record.getMessage(), err=True)


def _show_browser_notices(show: bool) -> None:
    browser_logger = logging.getLogger(_BROWSER_LOGGER)
    for handler in [h for h in browser_logger.handlers if isinstance(h, _BrowserNotice)]:
        browser_logger.removeHandler(handler)
    if show:
        browser_logger.addHandler(_BrowserNotice(logging.WARNING))


app = typer.Typer(
    help="Inspect the runs journaled by the scraping engine.\n\n"
    "Usage: scraper runs [OPTIONS] [RUN_ID].",
    add_completion=False,
    no_args_is_help=True,
)

# No `sources` command lives here: listing the sources needs the application's registry
# of adapters, which the engine does not know; the application layer adds its own.


def _show_version(value: bool) -> None:
    if value:
        typer.echo(f"scraper {version('webscraper-template')}")
        raise typer.Exit


@app.callback()
def root(
    _version: Annotated[
        bool,
        typer.Option(
            "--version",
            callback=_show_version,
            is_eager=True,
            help="Show the version and exit.",
        ),
    ] = False,
) -> None:
    """Inspect the runs journaled by the scraping engine."""


def _usage_error(message: str) -> typer.Exit:
    typer.echo(f"Error: {message}", err=True)
    return typer.Exit(EXIT_USAGE)


def _settings(config: Path | None, verbose: bool, **overrides: object) -> Settings:
    """Load settings and configure logging; configuration problems are usage errors."""
    try:
        settings = load_settings(config, **overrides)
    except ValidationError as error:
        typer.echo(f"Invalid configuration: {error}", err=True)
        raise typer.Exit(EXIT_USAGE) from error
    except ConfigurationError as error:
        raise _usage_error(str(error)) from error

    log = settings.log.model_copy(update={"level": "DEBUG"}) if verbose else settings.log
    setup_logging(log, console=verbose)
    _show_browser_notices(not verbose)
    if not verbose:
        # httpx logs every request at INFO; the run journal reports failures per adapter instead.
        for name in ("httpx", "httpcore"):
            logging.getLogger(name).setLevel(logging.WARNING)
    return settings


@contextmanager
def _journal(
    settings: Settings,
    command: str,
    argv: list[str] | None = None,
) -> Iterator[RunJournal]:
    """Journal one command run; its exit code gives the outcome."""
    with run_journal(settings.run_log(), command=command, argv=argv) as journal:
        journal.event(TraceEvent.RUN_SETTINGS, settings=settings.model_dump(mode="json"))
        try:
            yield journal
        except typer.Exit as exit_:
            outcome = _OUTCOMES.get(exit_.exit_code, RunOutcome.CRASH)
            journal.set_outcome(outcome, exit_.exit_code)
            raise
        journal.set_outcome(RunOutcome.OK, 0)


def select_runs(  # noqa: PLR0913 -- one parameter per filter
    records: list[RunRecord],
    *,
    failed: bool = False,
    no_match: bool = False,
    source: str | None = None,
    kind: str | None = None,
    text: str | None = None,
) -> list[RunRecord]:
    """Return the runs that pass every given filter, newest first."""
    selected = []
    for record in reversed(records):
        statuses = record.sources
        if failed and record.outcome not in _FAILED:
            continue
        if (
            no_match
            and record.outcome is not RunOutcome.NOTHING_MATCHED
            and "no_match" not in statuses.values()
        ):
            continue
        if source is not None and statuses.get(source, "ok") == "ok":
            continue
        if kind is not None and kind not in statuses.values():
            continue
        searched = " ".join(record.argv)
        if record.result is not None:
            searched += " " + json.dumps(record.result, ensure_ascii=False, default=str)
        if text is not None and text.casefold() not in searched.casefold():
            continue
        selected.append(record)
    return selected


ConfigOption = Annotated[
    Path | None,
    typer.Option("--config", help="TOML settings file.", dir_okay=False, show_default=False),
]
VerboseOption = Annotated[
    bool,
    typer.Option("--verbose", "--debug", "-V", help="Log debug messages to stderr."),
]
FormatOption = Annotated[OutputFormat, typer.Option("--format", "-f", help="Output format.")]


@app.command("runs")
def runs_command(  # noqa: PLR0913 -- one parameter per command-line option
    run_id: Annotated[
        str | None,
        typer.Argument(help="Show one run: the start of its id or of its random suffix."),
    ] = None,
    *,
    limit: Annotated[int, typer.Option("--limit", "-n", min=1, help="Runs listed.")] = 20,
    failed: Annotated[
        bool,
        typer.Option("--failed", help="Only runs that did not end well."),
    ] = False,
    no_match: Annotated[
        bool,
        typer.Option("--no-match", help="Only runs that ended without a match."),
    ] = False,
    source: Annotated[
        str | None,
        typer.Option("--source", help="Only runs where this source did not answer 'ok'."),
    ] = None,
    kind: Annotated[
        str | None,
        typer.Option("--kind", help="Only runs with a source status such as blocked or timeout."),
    ] = None,
    query: Annotated[
        str | None,
        typer.Option("--query", "-q", help="Only runs whose arguments or result contain this."),
    ] = None,
    output: FormatOption = OutputFormat.PRETTY,
    config: ConfigOption = None,
    verbose: VerboseOption = False,
) -> None:
    """List journaled runs, or show the events of one run."""
    root = _settings(config, verbose).run_log().dir
    assert root is not None  # noqa: S101 -- run_log() always sets the directory

    if run_id is not None:
        try:
            path = find_run(root, run_id)
        except RunNotFoundError as error:
            raise _usage_error(str(error)) from error
        print_run(read_events(path), output)
        return

    records = select_runs(
        read_runs(root),
        failed=failed,
        no_match=no_match,
        source=source,
        kind=kind,
        text=query,
    )
    print_runs(records[:limit], output, root)
