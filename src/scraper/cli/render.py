import json
from collections.abc import Callable, Mapping, Sequence
from enum import StrEnum
from pathlib import Path

from rich.console import Console, Group
from rich.table import Table
from rich.text import Text

from scraper import SourceAccess, SourceInfo, SourceState, TraceEvent
from scraper.logs import RunRecord


class OutputFormat(StrEnum):
    """How the command prints its result."""

    PRETTY = "pretty"
    JSON = "json"
    MARKDOWN = "markdown"


def env_variable(setting: str) -> str:
    """Name the environment variable of a setting path such as 'http.timeout'."""
    return "SCRAPER_" + setting.upper().replace(".", "__")


def _table(*columns: str) -> Table:
    table = Table(show_edge=False, box=None, pad_edge=False, expand=False)
    for column in columns:
        table.add_column(column, overflow="fold")
    return table


def _status(info: SourceInfo) -> Text:
    status = info.status
    if status.state is SourceState.READY:
        if status.detail and info.requires:
            wanted = ", ".join(f"{env_variable(r.setting)} for {r.purpose}" for r in info.requires)
            return Text(f"ready; set {wanted}", style="green")
        return Text("ready", style="green")
    if status.state is SourceState.MISSING_CREDENTIAL and info.requires:
        names = ", ".join(env_variable(r.setting) for r in info.requires)
        return Text(f"missing {names}", style="yellow")
    detail = f": {status.detail}" if status.detail else ""
    return Text(f"{status.state.value.replace('_', ' ')}{detail}", style="yellow")


def _default(info: SourceInfo) -> str:
    return "yes" if info.default else ""


def _access(access: SourceAccess) -> str:
    """Describe the configured routes to a source's pages."""
    routes = ["API"] if access.api else []
    if access.html_transports:
        routes.append(f"HTML ({' → '.join(access.html_transports)})")
    return "; ".join(routes)


def print_sources(
    infos: Sequence[SourceInfo],
    output: OutputFormat,
    console: Console | None = None,
) -> None:
    """Print sources with their access methods, defaults, and status."""
    console = console or Console()
    if output is OutputFormat.JSON:
        payload = [info.model_dump(mode="json") for info in infos]
        console.out(json.dumps(payload, indent=2), highlight=False)
        return

    if output is OutputFormat.MARKDOWN:
        lines = [
            "| Source | Group | Default | Access | Status |",
            "| --- | --- | --- | --- | --- |",
        ]
        for info in infos:
            cells = (
                info.source,
                info.group,
                _default(info),
                _access(info.access),
                _status(info).plain,
            )
            lines.append(f"| {' | '.join(cells)} |")
        console.out("\n".join(lines), highlight=False)
        return

    table = _table("source", "group", "default", "access", "status")
    for info in infos:
        table.add_row(
            info.source,
            info.group,
            _default(info),
            _access(info.access),
            _status(info),
        )
    console.print(table)


def _outcome_style(outcome: str) -> str:
    return {"ok": "green", "nothing_matched": "yellow"}.get(outcome, "red")


def _problems(record: RunRecord) -> str:
    return ", ".join(f"{s}:{status}" for s, status in record.sources.items() if status != "ok")


def _run_row(record: RunRecord) -> tuple[str, str, str, str, str, str, str]:
    return (
        record.run_id,
        f"{record.started_at:%Y-%m-%d %H:%M}",
        record.command,
        " ".join(record.argv),
        record.outcome.value,
        _problems(record),
        f"{record.duration_ms / 1000:.1f}",
    )


def print_runs(
    records: Sequence[RunRecord],
    output: OutputFormat,
    root: Path,
    console: Console | None = None,
) -> None:
    """Print journaled runs with their outcome and the sources that did not answer 'ok'."""
    console = console or Console()
    if output is OutputFormat.JSON:
        payload = [record.model_dump(mode="json") for record in records]
        console.out(json.dumps(payload, indent=2, ensure_ascii=False), highlight=False)
        return
    if not records:
        console.print(f"No runs journaled in {root}.")
        return

    columns = ("run", "started (UTC)", "command", "arguments", "outcome", "problems", "seconds")
    if output is OutputFormat.MARKDOWN:
        lines = [f"| {' | '.join(columns)} |", f"|{' --- |' * len(columns)}"]
        lines += [f"| {' | '.join(_run_row(record))} |" for record in records]
        console.out("\n".join(lines), highlight=False)
        return

    table = _table(*columns)
    for index in (0, 1, 4, 6):
        table.columns[index].no_wrap = True
    for record in records:
        *cells, outcome, problems, seconds = _run_row(record)
        table.add_row(
            *cells,
            Text(outcome, style=_outcome_style(outcome)),
            Text(problems, style="yellow"),
            seconds,
        )
    console.print(table)


def _field(event: object, *path: str) -> object:
    value: object = event
    for key in path:
        value = value.get(key) if isinstance(value, Mapping) else None
    return value


def _items(value: object) -> list[object]:
    return value if isinstance(value, list) else []


def _seconds(milliseconds: object) -> str:
    return f"{milliseconds / 1000:.2f} s" if isinstance(milliseconds, int | float) else "? s"


def _run_start(event: Mapping[str, object]) -> Text:
    argv = " ".join(str(arg) for arg in _items(event.get("argv")))
    return Text.assemble(
        ("scraper ", "bold"),
        (argv, "bold"),
        (f"  scraper {event.get('version')}, Python {event.get('python')}", "dim"),
    )


def _request(event: Mapping[str, object]) -> Text:
    status = event.get("status")
    error = event.get("error")
    result = f"→ {status}" if status is not None else f"→ {_field(error, 'type')}"
    details = [
        f"cache {event.get('cache')}",
        f"{event.get('attempts')} attempts",
        _seconds(event.get("duration_ms")),
    ]
    if isinstance(event.get("bytes"), int):
        details.append(f"{event.get('bytes')} B")
    if error is not None:
        details.append(str(_field(error, "message")))
    style = "" if isinstance(status, int) and status < 400 else "red"  # noqa: PLR2004 -- HTTP
    return Text.assemble(
        f"{event.get('method')} {event.get('url')} ",
        (result, style),
        (f" ({', '.join(details)})", "dim"),
    )


def _retry(event: Mapping[str, object]) -> Text:
    cause = f"HTTP {event['status']}" if "status" in event else str(event.get("error"))
    delay = event.get("delay_s")
    wait = f", waiting {delay:.1f} s" if isinstance(delay, float | int) else ""
    return Text(f"retry {event.get('url')} after {cause}{wait}", style="yellow")


def _challenge(event: Mapping[str, object]) -> Text:
    return Text(
        f"{event.get('challenge')} via {event.get('fetcher')}: {event.get('url')}",
        style="yellow",
    )


def _pick(event: Mapping[str, object]) -> Text:
    compared = event.get("compared")
    count = f"{compared} kept" if isinstance(compared, int) else "? kept"
    picked = event.get("picked")
    reference = f" for {event['reference']}" if "reference" in event else ""
    return Text(f"search{reference}: {count}, picked {picked or 'nothing'}")


def _adapter_end(event: Mapping[str, object]) -> Text:
    errors = _items(event.get("errors"))
    duration = _seconds(event.get("duration_ms"))
    if errors:
        first = errors[0]
        url = _field(first, "url")
        return Text.assemble(
            (f"{_field(first, 'kind')}: {_field(first, 'reason')}", "red"),
            (f" ({duration}{', ' + str(url) if url else ''})", "dim"),
        )
    facts = event.get("facts")
    counts = ", ".join(
        f"{count} {name}"
        for name, count in (facts.items() if isinstance(facts, Mapping) else ())
        if count
    )
    return Text.assemble(
        ("ok", "green"),
        (f" ({duration}; {counts or 'no facts'})", "dim"),
    )


def _run_end(event: Mapping[str, object]) -> Text:
    summary = event.get("summary")
    outcome = str(_field(summary, "outcome"))
    text = Text("\n")
    text.append(outcome, style=f"bold {_outcome_style(outcome)}")
    text.append(f" in {_seconds(_field(summary, 'duration_ms'))}")
    return text


_EVENT_RENDERERS: dict[str, Callable[[Mapping[str, object]], Text]] = {
    TraceEvent.RUN_START: _run_start,
    TraceEvent.HTTP_REQUEST: _request,
    TraceEvent.HTTP_RETRY: _retry,
    TraceEvent.HTTP_CHALLENGE: _challenge,
    TraceEvent.SEARCH_PICK: _pick,
    TraceEvent.SEARCH_RANKED: _pick,
    TraceEvent.ADAPTER_END: _adapter_end,
    TraceEvent.RUN_END: _run_end,
}

# Events that the timeline leaves to --format json.
_QUIET_EVENTS = frozenset({TraceEvent.RUN_SETTINGS})


def _event_line(event: Mapping[str, object]) -> Text:
    name = str(event.get("event"))
    renderer = _EVENT_RENDERERS.get(name)
    if renderer is not None:
        text = renderer(event)
    else:
        fields = {
            key: value
            for key, value in event.items()
            if key not in {"event", "level", "logger", "timestamp", "run_id", "source"}
        }
        logger = event.get("logger")
        if isinstance(logger, str) and not logger.startswith("scraper"):
            fields = {"logger": logger, **fields}
        text = Text(name, style="yellow" if event.get("level") in {"warning", "error"} else "")
        if fields:
            text.append(f" {json.dumps(fields, ensure_ascii=False, default=str)}", style="dim")
        if isinstance(exception := event.get("exception"), str):
            text = Text(f"{name}\n{exception}", style="red")
    source = event.get("source")
    if isinstance(source, str):
        return Text.assemble("  ", (f"[{source}] ", "cyan"), text)
    return text


def print_run(
    events: Sequence[Mapping[str, object]],
    output: OutputFormat,
    console: Console | None = None,
) -> None:
    """Print one run's events as a timeline; JSON prints them as recorded."""
    console = console or Console()
    if output is OutputFormat.JSON:
        console.out(json.dumps(list(events), indent=2, ensure_ascii=False), highlight=False)
        return

    shown = [event for event in events if event.get("event") not in _QUIET_EVENTS]
    lines = [_event_line(event) for event in shown]
    if output is OutputFormat.MARKDOWN:
        body = "\n".join(line.plain for line in lines)
        console.out(f"```\n{body}\n```", highlight=False)
        return
    console.print(Group(*lines))
