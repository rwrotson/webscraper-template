"""Command-line entry point of the application: run the demo scrape, list its sources."""

import asyncio
import json
import sys
from collections.abc import Mapping
from typing import Annotated

from scraper import extra_requirement

try:
    import typer
    from rich.console import Console
    from rich.table import Table
    from rich.text import Text

    from app.client import DEMO_DETAILS, DEMO_TERM, ScrapeClient
    from app.registry import describe_section, describe_sources
    from app.settings import load_settings
    from app.sources.base import as_mapping
    from scraper.cli.common import (
        EXIT_NOTHING_MATCHED,
        ConfigOption,
        FormatOption,
        VerboseOption,
        command_settings,
        journal,
        sigterm_unwinds,
        version_option,
    )
    from scraper.cli.render import OutputFormat, print_sources
except ModuleNotFoundError as error:
    if error.name not in {"typer", "pydantic_settings", "structlog", "rich", "platformdirs"}:
        raise
    sys.stderr.write(f"CLI dependencies are missing. Install '{extra_requirement('cli')}'.\n")
    raise SystemExit(1) from error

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


@app.callback()
def root(_version: Annotated[bool, version_option("scrape")] = False) -> None:
    """Run the demo scrape of the template, or list its sources."""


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

    sources = as_mapping(result.get("sources")) or {}
    rows: list[tuple[str, str, str]] = []
    for name, end in sources.items():
        kind = end if isinstance(end, str) else ""
        section = as_mapping(result.get(name))
        line = describe_section(name, section) if section is not None and kind == "ok" else ""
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
    settings = command_settings(load_settings, config, verbose)
    with sigterm_unwinds(), journal(settings, "run", ctx.meta.get(_ARGV_KEY)) as run:

        async def scrape() -> dict[str, object]:
            async with ScrapeClient(settings.scrape_config()) as client:
                return await client.run(term=term, details=details)

        result = asyncio.run(scrape())
        run.record(result)
        print_result(result, output)
        ends = as_mapping(result.get("sources")) or {}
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
    settings = command_settings(load_settings, config, verbose)
    with journal(settings, "sources"):
        print_sources(describe_sources(settings.scrape_config()), output)


def main() -> None:
    """Run the command-line interface."""
    app()
