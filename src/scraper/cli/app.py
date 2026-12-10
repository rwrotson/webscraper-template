import json
from typing import Annotated

import typer

from scraper.cli.common import (
    ConfigOption,
    FormatOption,
    VerboseOption,
    command_settings,
    usage_error,
    version_option,
)
from scraper.cli.render import OutputFormat, print_run, print_runs
from scraper.cli.settings import load_settings
from scraper.logs import (
    RunNotFoundError,
    RunOutcome,
    RunRecord,
    find_run,
    read_events,
    read_runs,
)

# Outcomes that `runs --failed` lists.
_FAILED = frozenset(RunOutcome) - {RunOutcome.OK}

app = typer.Typer(
    help="Inspect the runs journaled by the scraping engine.\n\n"
    "Usage: scraper runs [OPTIONS] [RUN_ID].",
    add_completion=False,
    no_args_is_help=True,
)

# No `sources` command lives here: listing the sources needs the application's registry
# of adapters, which the engine does not know; the application layer adds its own.


@app.callback()
def root(_version: Annotated[bool, version_option("scraper")] = False) -> None:
    """Inspect the runs journaled by the scraping engine."""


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
    root = command_settings(load_settings, config, verbose).run_log().dir
    assert root is not None  # noqa: S101 -- run_log() always sets the directory

    if run_id is not None:
        try:
            path = find_run(root, run_id)
        except RunNotFoundError as error:
            raise usage_error(str(error)) from error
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
