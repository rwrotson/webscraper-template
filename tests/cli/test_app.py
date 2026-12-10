import json
import logging
from pathlib import Path

import pytest
import typer
from typer.testing import CliRunner

from scraper import package_version
from scraper.cli.app import app, select_runs
from scraper.cli.common import EXIT_NOTHING_MATCHED, EXIT_USAGE, show_browser_notices
from scraper.cli.common import journal as command_journal
from scraper.cli.settings import load_settings
from scraper.logs import (
    RunLogSettings,
    RunOutcome,
    RunRecord,
    read_events,
    read_runs,
    run_journal,
)

runner = CliRunner()


def test_version() -> None:
    result = runner.invoke(app, ["--version"])

    assert result.exit_code == 0
    assert result.stdout.strip() == f"scraper {package_version()}"


def test_no_arguments_show_help() -> None:
    result = runner.invoke(app, [])

    assert "Usage" in result.output
    assert "runs" in result.output


def test_unknown_commands_are_rejected() -> None:
    result = runner.invoke(app, ["lookup", "a - b"])

    assert result.exit_code == EXIT_USAGE
    assert "No such command" in result.output


def journal(tmp_path: Path) -> Path:
    return tmp_path / "user-logs"


def record_run(
    tmp_path: Path,
    outcome: RunOutcome = RunOutcome.OK,
    *,
    command: str = "scrape",
    argv: list[str] | None = None,
) -> RunRecord:
    """Journal one run the way a command would, and return its index entry."""
    with run_journal(RunLogSettings(dir=journal(tmp_path)), command=command, argv=argv) as run:
        run.record({"term": "Milk and Honey"})
        run.set_outcome(outcome, EXIT_NOTHING_MATCHED if outcome is not RunOutcome.OK else 0)
    return next(record for record in read_runs(journal(tmp_path)) if record.run_id == run.run_id)


def test_runs_lists_and_shows_runs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("COLUMNS", "300")
    record_run(tmp_path, command="scrape", argv=["python", "-m", "app", "milk-and-honey"])
    failed = record_run(
        tmp_path,
        outcome=RunOutcome.NOTHING_MATCHED,
        command="scrape",
        argv=["python", "-m", "app", "nothing"],
    )

    listed = runner.invoke(app, ["runs"])
    as_json = runner.invoke(app, ["runs", "--format", "json"])
    shown = runner.invoke(app, ["runs", failed.run_id[-6:]])

    assert listed.exit_code == 0, listed.output
    assert "nothing_matched" in listed.output
    assert "milk-and-honey" in listed.output
    assert [run["outcome"] for run in json.loads(as_json.stdout)] == ["nothing_matched", "ok"]
    assert shown.exit_code == 0, shown.output
    assert "scraper python -m app nothing" in shown.output
    assert "nothing_matched" in shown.output


def test_runs_limit(tmp_path: Path) -> None:
    for _ in range(3):
        record_run(tmp_path)

    result = runner.invoke(app, ["runs", "--limit", "2", "--format", "json"])

    assert result.exit_code == 0
    assert len(json.loads(result.stdout)) == 2


def test_runs_does_not_journal_itself(tmp_path: Path) -> None:
    result = runner.invoke(app, ["runs"])

    assert result.exit_code == 0
    assert "No runs journaled" in result.stdout
    assert not journal(tmp_path).exists()


@pytest.mark.parametrize("run_id", ["missing", "2"])
def test_runs_rejects_unknown_or_ambiguous_ids(tmp_path: Path, run_id: str) -> None:
    record_run(tmp_path)
    record_run(tmp_path)

    result = runner.invoke(app, ["runs", run_id])

    assert result.exit_code == EXIT_USAGE
    assert "run" in result.stderr


def test_runs_reads_the_journal_directory_from_the_environment(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    elsewhere = tmp_path / "elsewhere"
    monkeypatch.setenv("SCRAPER_RUNS__DIR", str(elsewhere))
    with run_journal(RunLogSettings(dir=elsewhere), command="scrape"):
        pass

    result = runner.invoke(app, ["runs", "--format", "json"])

    assert result.exit_code == 0
    assert [run["command"] for run in json.loads(result.stdout)] == ["scrape"]


def record(**fields: object) -> RunRecord:
    values: dict[str, object] = {
        "run_id": "20261113T100000Z-aaa111",
        "started_at": "2026-11-13T10:00:00Z",
        "duration_ms": 1000,
        "command": "scrape",
        "argv": ["python", "-m", "app"],
        "version": "1",
        "outcome": "ok",
        "file": "runs/x.jsonl",
    }
    return RunRecord.model_validate(values | fields)


def test_select_runs_applies_every_filter() -> None:
    ok = record(result={"term": "a - b"}, sources={"books": "ok"})
    blocked = record(result={"term": "c - d"}, sources={"quotes": "blocked"})
    rejected = record(result={"term": "e - f"}, sources={"books": "no_match"})
    unmatched = record(result={"term": "g - h"}, outcome="nothing_matched")
    records = [ok, blocked, rejected, unmatched]

    assert select_runs(records) == [unmatched, rejected, blocked, ok]
    assert select_runs(records, failed=True) == [unmatched]
    assert select_runs(records, no_match=True) == [unmatched, rejected]
    assert select_runs(records, source="quotes") == [blocked]
    assert select_runs(records, source="lastfm") == []
    assert select_runs(records, kind="blocked") == [blocked]
    assert select_runs(records, text="e - f") == [rejected]


@pytest.mark.parametrize(
    ("exit_code", "outcome"),
    [
        (0, RunOutcome.OK),
        (EXIT_USAGE, RunOutcome.USAGE_ERROR),
        (EXIT_NOTHING_MATCHED, RunOutcome.NOTHING_MATCHED),
        (7, RunOutcome.CRASH),
    ],
)
def test_journal_exit_codes_give_outcomes(
    tmp_path: Path,
    exit_code: int,
    outcome: RunOutcome,
) -> None:
    settings = load_settings()

    with pytest.raises(typer.Exit), command_journal(settings, "scrape", ["a"]):
        raise typer.Exit(exit_code)

    [run] = read_runs(journal(tmp_path))
    assert (run.command, run.argv, run.outcome, run.exit_code) == (
        "scrape",
        ["a"],
        outcome,
        exit_code,
    )


def test_a_command_that_finishes_normally_is_an_ok_run(tmp_path: Path) -> None:
    settings = load_settings()

    with command_journal(settings, "scrape"):
        pass

    [run] = read_runs(journal(tmp_path))
    assert (run.outcome, run.exit_code) == (RunOutcome.OK, 0)


def test_journal_records_a_crash(tmp_path: Path) -> None:
    settings = load_settings()

    with pytest.raises(RuntimeError), command_journal(settings, "scrape"):
        raise RuntimeError("boom")

    [run] = read_runs(journal(tmp_path))
    assert run.outcome is RunOutcome.CRASH
    events = read_events(journal(tmp_path) / run.file)
    assert "boom" in str(next(e for e in events if e["event"] == "run.crash")["exception"])


def test_journal_settings_event_hides_secrets(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("SCRAPER_HTTP__PROXY", "http://user:secret@example.com:8080")
    settings = load_settings()

    with pytest.raises(typer.Exit), command_journal(settings, "scrape"):
        raise typer.Exit(0)

    [run] = read_runs(journal(tmp_path))
    events = read_events(journal(tmp_path) / run.file)
    dumped = next(e for e in events if e["event"] == "run.settings")
    assert "secret" not in json.dumps(dumped)
    assert "**********" in json.dumps(dumped)


def test_settings_configure_logging(
    monkeypatch: pytest.MonkeyPatch,
    clean_root_logger: logging.Logger,
) -> None:
    monkeypatch.setenv("SCRAPER_LOG__LEVEL", "ERROR")

    runner.invoke(app, ["runs"])

    assert clean_root_logger.level == logging.ERROR
    assert logging.getLogger("httpx").level == logging.WARNING
    assert not any(
        isinstance(handler, logging.StreamHandler)
        and type(handler).__name__ == "_AppConsoleHandler"
        for handler in clean_root_logger.handlers
    )


def test_verbose_enables_debug_logging(
    monkeypatch: pytest.MonkeyPatch,
    clean_root_logger: logging.Logger,
) -> None:
    monkeypatch.setenv("SCRAPER_LOG__LEVEL", "ERROR")
    logging.getLogger("httpx").setLevel(logging.NOTSET)

    runner.invoke(app, ["runs", "--debug"])

    assert clean_root_logger.level == logging.DEBUG
    assert logging.getLogger("httpx").level == logging.NOTSET


def test_browser_prompts_reach_stderr_without_verbose(
    capsys: pytest.CaptureFixture[str],
) -> None:
    show_browser_notices(show=True)
    browser_logger = logging.getLogger("scraper.http.browser")
    try:
        browser_logger.warning("solve the challenge in the browser window: %s", "https://x")
        browser_logger.info("not shown")
    finally:
        show_browser_notices(show=False)

    err = capsys.readouterr().err
    assert "solve the challenge in the browser window: https://x\n" in err
    assert "not shown" not in err


def test_invalid_configuration_is_a_usage_error(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SCRAPER_LOG__LEVEL", "LOUD")

    result = runner.invoke(app, ["runs"])

    assert result.exit_code == EXIT_USAGE
    assert result.stderr.startswith("Invalid configuration:")


def test_missing_config_file_is_a_usage_error(tmp_path: Path) -> None:
    result = runner.invoke(app, ["runs", "--config", str(tmp_path / "missing.toml")])

    assert result.exit_code == EXIT_USAGE
    assert "configuration file not found" in result.stderr
