"""Command-line entry point of the application: run the demo scrape, list its sources."""

import asyncio
import json
import logging
import sys
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from importlib.metadata import version
from pathlib import Path
from typing import Annotated

try:
    import typer
    from pydantic import ValidationError
    from rich.console import Console
    from rich.table import Table
    from rich.text import Text

    from app.client import DEMO_DETAILS, DEMO_TERM, ScrapeClient
    from app.registry import describe_sources
    from app.settings import AppSettings, load_settings
    from scraper import ConfigurationError, TraceEvent
    from scraper.cli.app import EXIT_NOTHING_MATCHED, EXIT_USAGE
    from scraper.cli.render import OutputFormat, print_sources
    from scraper.logs import RunJournal, RunOutcome, run_journal, setup_logging
except ModuleNotFoundError as error:
    if error.name not in {"typer", "pydantic_settings", "structlog", "rich", "platformdirs"}:
        raise
    sys.stderr.write("CLI dependencies are missing. Install 'scraper[cli]'.\n")
    raise SystemExit(1) from error

_OUTCOMES = {
    0: RunOutcome.OK,
    EXIT_USAGE: RunOutcome.USAGE_ERROR,
    EXIT_NOTHING_MATCHED: RunOutcome.NOTHING_MATCHED,
}

_ROOT_OPTIONS = frozenset({"--help", "-h", "--version"})

# Key of the command-line arguments, as typed, in the shared click context metadata.
_ARGV_KEY = "app.argv"


class _ScrapeByDefault(typer.core.TyperGroup):
    """Run `run` when the first argument is not a subcommand, so a bare `scrape` runs it."""

    # typer.Context subclasses the click Context Typer vendors in a private module.
    def parse_args(self, ctx: typer.Context, args: list[str]) -> list[str]:  # type: ignore[override]
        ctx.meta[_ARGV_KEY] = list(args)
        # Only a bare call or root options route to `run`; an unknown word stays a
        # command, so click answers "No such command" instead of an argument error.
        if not args or (args[0].startswith("-") and args[0] not in _ROOT_OPTIONS):
            args = ["run", *args]
        return super().parse_args(ctx, args)


app = typer.Typer(
    cls=_ScrapeByDefault,
    help="Run the demo scrape of the template, or list its sources.\n\n"
    'Usage: scrape --term "Albert Einstein", scrape --sources, or scrape.',
    add_completion=False,
)


def _show_version(value: bool) -> None:
    if value:
        typer.echo(f"scrape {version('webscraper-template')}")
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
    """Run the demo scrape of the template, or list its sources."""


def _usage_error(message: str) -> typer.Exit:
    typer.echo(f"Error: {message}", err=True)
    return typer.Exit(EXIT_USAGE)


def _settings(config: Path | None, verbose: bool, **overrides: object) -> AppSettings:
    """Load the application settings and configure logging; problems are usage errors."""
    try:
        settings = load_settings(config, **overrides)
    except ValidationError as error:
        typer.echo(f"Invalid configuration: {error}", err=True)
        raise typer.Exit(EXIT_USAGE) from error
    except ConfigurationError as error:
        raise _usage_error(str(error)) from error

    log = settings.log.model_copy(update={"level": "DEBUG"}) if verbose else settings.log
    setup_logging(log, console=verbose)
    if not verbose:
        # httpx logs every request at INFO; the run journal reports failures per source instead.
        for name in ("httpx", "httpcore"):
            logging.getLogger(name).setLevel(logging.WARNING)
    return settings


@contextmanager
def _journal(
    settings: AppSettings,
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


def _mapping(value: object) -> Mapping[str, object] | None:
    return value if isinstance(value, Mapping) else None


def _items(value: object) -> list[object]:
    return value if isinstance(value, list) else []


def _book_line(book: Mapping[str, object]) -> str:
    """One book of a run's section, with its price and rating."""
    price = _mapping(book.get("price"))
    amount = price.get("amount") if price is not None else None
    currency = price.get("currency") if price is not None else None
    cost = f"{currency}{amount}" if amount is not None and currency is not None else "?"
    return f"{book.get('title')} ({cost}, {book.get('rating')}/5)"


def _describe(section: Mapping[str, object]) -> str:
    """One line of what a source's section of a run's result holds."""
    books = [book for book in _items(section.get("books")) if isinstance(book, Mapping)]
    if books:
        listed = section.get("listings")
        return f"{listed} listings, {len(books)} read: " + "; ".join(
            _book_line(book) for book in books
        )
    author = _mapping(section.get("author"))
    if author is not None:
        born, location = author.get("born"), author.get("location")
        origin = f", born {born} {location}" if born and location else ""
        return f"{author.get('name')}{origin}"
    counts = ", ".join(f"{value} {key}" for key, value in section.items() if type(value) is int)
    return counts or "no facts"


def _kind_style(kind: str) -> str:
    return {"ok": "green", "skipped": "yellow"}.get(kind, "red")


def print_result(
    result: Mapping[str, object],
    output: OutputFormat,
    console: Console | None = None,
) -> None:
    """Print the summary of one run: one row per source, and what its section holds."""
    console = console or Console()
    if output is OutputFormat.JSON:
        console.out(json.dumps(result, indent=2, ensure_ascii=False, default=str), highlight=False)
        return

    sources = _mapping(result.get("sources")) or {}
    rows: list[tuple[str, str, str]] = []
    for name, end in sources.items():
        kind = end if isinstance(end, str) else ""
        section = _mapping(result.get(name))
        line = _describe(section) if section is not None and kind == "ok" else ""
        rows.append((name, kind, line))
    if output is OutputFormat.MARKDOWN:
        lines = [
            "| Source | End | Result |",
            "| --- | --- | --- |",
            *(f"| {name} | {kind} | {line} |" for name, kind, line in rows),
        ]
        console.out("\n".join(lines), highlight=False)
        return

    table = Table(show_edge=False, box=None, pad_edge=False, expand=False)
    for column in ("source", "end", "result"):
        table.add_column(column, overflow="fold")
    for name, kind, line in rows:
        table.add_row(name, Text(kind, style=_kind_style(kind)), Text(line))
    console.print(table)


ConfigOption = Annotated[
    Path | None,
    typer.Option("--config", help="TOML settings file.", dir_okay=False, show_default=False),
]
VerboseOption = Annotated[
    bool,
    typer.Option("--verbose", "--debug", "-V", help="Log debug messages to stderr."),
]
FormatOption = Annotated[OutputFormat, typer.Option("--format", "-f", help="Output format.")]


@app.command("run")
def run_command(  # noqa: PLR0913 -- one parameter per command-line option
    ctx: typer.Context,
    *,
    term: Annotated[
        str,
        typer.Option("--term", help="Author whose page the quotes source looks up."),
    ] = DEMO_TERM,
    details: Annotated[
        int,
        typer.Option("--details", min=1, help="Detail pages the books source reads."),
    ] = DEMO_DETAILS,
    output: FormatOption = OutputFormat.PRETTY,
    config: ConfigOption = None,
    verbose: VerboseOption = False,
) -> None:
    """Run the demo scrape: a catalogue page of books, and an author's quotes page."""
    settings = _settings(config, verbose)
    with _journal(settings, "run", ctx.meta.get(_ARGV_KEY)) as journal:

        async def scrape() -> dict[str, object]:
            async with ScrapeClient(settings.scrape_config()) as client:
                return await client.run(term=term, details=details)

        result = asyncio.run(scrape())
        journal.record(result)
        print_result(result, output)
        ends = _mapping(result.get("sources")) or {}
        if not any(kind == "ok" for kind in ends.values()):
            raise typer.Exit(EXIT_NOTHING_MATCHED)


@app.command("sources")
def sources_command(
    *,
    output: FormatOption = OutputFormat.PRETTY,
    config: ConfigOption = None,
    verbose: VerboseOption = False,
) -> None:
    """List the sources of the template, their group, and whether they can run."""
    settings = _settings(config, verbose)
    with _journal(settings, "sources"):
        try:
            infos = describe_sources(settings.scrape_config())
        except ConfigurationError as error:
            raise _usage_error(str(error)) from error
        print_sources(infos, output)


def main() -> None:
    """Run the command-line interface."""
    app()
