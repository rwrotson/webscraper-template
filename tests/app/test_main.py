import builtins
import importlib
import json
import logging
import os
import signal
import subprocess
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path
from types import ModuleType
from typing import Self

import pytest
from rich.table import Table
from typer.testing import CliRunner

import app.main as main_module
import scraper.cli.settings as engine_settings
from app.client import ScrapeClient
from app.main import app, print_result
from app.settings import AppSettings, AppSources, load_settings
from scraper import ScrapeConfig, extra_requirement
from scraper.cli.common import EXIT_NOTHING_MATCHED, EXIT_USAGE, show_browser_notices
from scraper.cli.render import OutputFormat
from scraper.http import HttpResources
from scraper.logs import RunOutcome, read_runs
from tests.conftest import transport as replay

runner = CliRunner()

OK_RESULT = {
    "sources": {"books": "ok", "quotes": "ok"},
    "books": {
        "listings": 20,
        "read": 1,
        "books": [
            {
                "title": "A Light in the Attic",
                "price": {"amount": "51.77", "currency": "£"},
                "rating": 3,
                "availability": "In stock",
                "description": None,
                "upc": "a897fe39b1053632",
            },
        ],
    },
    "quotes": {"authors": 1, "author": {"name": "Albert Einstein"}},
}


def replaying_client(config: ScrapeConfig) -> ScrapeClient:
    return ScrapeClient(config, resources=HttpResources(transport=replay("demo")))


@pytest.fixture(autouse=True)
def isolated_user_dirs(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    """Point the default config file, cache, run journal, and profiles into the test directory."""
    monkeypatch.setattr(engine_settings, "default_config_file", lambda: tmp_path / "config.toml")
    monkeypatch.setattr(engine_settings, "default_cache_file", lambda: tmp_path / "cache.sqlite")
    monkeypatch.setattr(engine_settings, "default_log_dir", lambda: tmp_path / "user-logs")
    monkeypatch.setattr(
        engine_settings,
        "default_profile_dir",
        lambda transport: tmp_path / "profiles" / transport,
    )
    return tmp_path


@pytest.fixture(autouse=True)
def fast_replay_rates(monkeypatch: pytest.MonkeyPatch) -> None:
    """Replay recorded pages without rate-limit waits."""
    monkeypatch.setenv("SCRAPER_SOURCES__BOOKS__RATE", "1000")
    monkeypatch.setenv("SCRAPER_SOURCES__QUOTES__RATE", "1000")


@pytest.fixture
def replay_run(monkeypatch: pytest.MonkeyPatch) -> None:
    """Answer the run command's requests from the recorded demo fixture."""
    # Capture the real client first: `main_module.ScrapeClient` is patched below, so
    # resolving it again inside the stub would recurse into the stub itself.
    real_client = ScrapeClient

    def replaying_client(config: ScrapeConfig, **kwargs: object) -> ScrapeClient:
        return real_client(config, resources=HttpResources(transport=replay("demo")))

    monkeypatch.setattr(main_module, "ScrapeClient", replaying_client)


class FakeClient:
    """Client of the run command that returns one fixed result, recording its arguments."""

    def __init__(self, config: ScrapeConfig | None = None, *, resources: object = None) -> None:
        self.config = config
        self.calls: list[dict[str, object]] = []

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(self, *args: object) -> None:
        pass

    async def run(self, *, term: str, details: int) -> dict[str, object]:
        self.calls.append({"term": term, "details": details})
        return OK_RESULT


@pytest.fixture
def fake_client(monkeypatch: pytest.MonkeyPatch) -> FakeClient:
    client = FakeClient()
    monkeypatch.setattr(main_module, "ScrapeClient", lambda config: client)
    return client


def test_version() -> None:
    result = runner.invoke(app, ["--version"])

    assert result.exit_code == 0
    assert result.stdout.strip().startswith("scrape ")


def test_run_command_replays_the_demo(replay_run: None, tmp_path: Path) -> None:
    result = runner.invoke(app, [])

    assert result.exit_code == 0
    assert "A Light in the Attic (£51.77, 3/5)" in result.output
    assert "Albert Einstein, born March 14, 1879 in Ulm, Germany" in result.output

    [record] = read_runs(tmp_path / "user-logs")
    assert record.command == "run"
    assert record.outcome is RunOutcome.OK
    assert record.sources == {"books": "ok", "quotes": "ok"}
    assert isinstance(record.result, dict)
    assert record.result["sources"] == {"books": "ok", "quotes": "ok"}


def test_run_command_journals_the_typed_arguments(
    fake_client: FakeClient,
    tmp_path: Path,
) -> None:
    result = runner.invoke(app, ["--term", "Jane Austen", "--details", "1"])

    assert result.exit_code == 0
    [record] = read_runs(tmp_path / "user-logs")
    assert record.argv == ["--term", "Jane Austen", "--details", "1"]


def test_run_command_passes_the_flags_to_the_client(fake_client: FakeClient) -> None:
    result = runner.invoke(app, ["--term", "Jane Austen", "--details", "1"])

    assert result.exit_code == 0
    assert fake_client.calls == [{"term": "Jane Austen", "details": 1}]


def test_run_command_exits_three_when_nothing_matched(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    async def run(self: FakeClient, *, term: str, details: int) -> dict[str, object]:
        return {"sources": {"books": "blocked", "quotes": "not_found"}}

    monkeypatch.setattr(FakeClient, "run", run)
    monkeypatch.setattr(main_module, "ScrapeClient", lambda config: FakeClient())

    result = runner.invoke(app, [])

    assert result.exit_code == EXIT_NOTHING_MATCHED
    [record] = read_runs(tmp_path / "user-logs")
    assert record.outcome is RunOutcome.NOTHING_MATCHED
    assert record.exit_code == EXIT_NOTHING_MATCHED


def test_sources_command_lists_the_two_sources() -> None:
    result = runner.invoke(app, ["sources"])

    assert result.exit_code == 0
    assert "books" in result.output
    assert "quotes" in result.output
    assert "ready" in result.output


def test_sources_command_prints_json() -> None:
    result = runner.invoke(app, ["sources", "--format", "json"])

    payload = json.loads(result.stdout)
    assert result.exit_code == 0
    assert {info["source"] for info in payload} == {"books", "quotes"}
    assert all(info["status"]["state"] == "ready" for info in payload)


def test_sources_command_rejects_an_unknown_default_source(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("SCRAPER_DEFAULT_SOURCES", "nope")

    result = runner.invoke(app, ["sources"])

    assert result.exit_code == EXIT_USAGE
    assert "unknown sources" in result.output


def _only_usage_error(tmp_path: Path) -> None:
    [record] = read_runs(tmp_path / "user-logs")
    assert (record.outcome, record.exit_code) == (RunOutcome.USAGE_ERROR, EXIT_USAGE)


def test_run_command_rejects_an_unknown_default_source(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setenv("SCRAPER_DEFAULT_SOURCES", "nope")

    result = runner.invoke(app, [])

    assert result.exit_code == EXIT_USAGE
    assert "Error: unknown sources: nope" in result.stderr
    assert "Traceback" not in result.stderr
    _only_usage_error(tmp_path)


def test_run_command_reports_an_unopenable_cache(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    blocker = tmp_path / "blocker"
    blocker.write_text("")
    monkeypatch.setenv("SCRAPER_CACHE__PATH", str(blocker / "cache.sqlite"))

    result = runner.invoke(app, [])

    assert result.exit_code == EXIT_USAGE
    assert "cannot open the response cache" in result.stderr
    _only_usage_error(tmp_path)


def test_an_unusable_log_directory_is_a_usage_error(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    blocker = tmp_path / "blocker"
    blocker.write_text("")
    monkeypatch.setenv("SCRAPER_LOG__DIR", str(blocker / "logs"))

    result = runner.invoke(app, [])

    assert result.exit_code == EXIT_USAGE
    assert "cannot set up logging" in result.stderr


def test_the_run_command_shows_browser_notices(
    fake_client: FakeClient,
    capsys: pytest.CaptureFixture[str],
) -> None:
    result = runner.invoke(app, [])
    try:
        logging.getLogger("scraper.http.browser").warning("solve the challenge: %s", "https://x")
    finally:
        show_browser_notices(show=False)

    assert result.exit_code == 0
    assert "solve the challenge: https://x" in capsys.readouterr().err


def test_unknown_commands_are_rejected() -> None:
    result = runner.invoke(app, ["bogus"])

    assert result.exit_code == EXIT_USAGE
    assert "No such command" in result.output


def test_a_missing_explicit_config_file_is_a_usage_error() -> None:
    result = runner.invoke(app, ["--config", "no-such-file.toml"])

    assert result.exit_code == EXIT_USAGE
    assert "not found" in result.output


def test_an_invalid_setting_is_reported_as_a_usage_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("SCRAPER_HTTP__RETRIES", "-1")

    result = runner.invoke(app, [])

    assert result.exit_code == EXIT_USAGE
    assert "Invalid configuration" in result.output


def test_print_result_renders_json_and_markdown() -> None:
    class Console:
        def out(self, text: str, **kwargs: object) -> None:
            self.text = text

        def print(self, table: object) -> None:
            self.table = table

    for output, expect in (
        (OutputFormat.JSON, '"listings": 20'),
        (OutputFormat.MARKDOWN, "| books | ok | 20 listings"),
    ):
        console = Console()
        print_result(OK_RESULT, output, console=console)  # type: ignore[arg-type]
        assert expect in console.text


def test_print_result_skips_the_section_of_a_failed_source() -> None:
    class Console:
        def print(self, table: Table) -> None:
            self.table = table

    console = Console()
    result = {"sources": {"books": "blocked"}}

    print_result(result, OutputFormat.PRETTY, console=console)  # type: ignore[arg-type]

    table = console.table
    assert table.row_count == 1
    # rich keeps the cells of each column, not of each row; a failed source shows no line.
    ends = [getattr(cell, "plain", "") for cell in table.columns[1]._cells]
    lines = [getattr(cell, "plain", "") for cell in table.columns[2]._cells]
    assert ends == ["blocked"]
    assert lines == [""]


def _fail_cli_import(monkeypatch: pytest.MonkeyPatch, missing: str) -> None:
    original_import = builtins.__import__

    def fake_import(
        name: str,
        globals: Mapping[str, object] | None = None,  # noqa: A002 - Match __import__.
        locals: Mapping[str, object] | None = None,  # noqa: A002 - Match __import__.
        fromlist: Sequence[str] = (),
        level: int = 0,
    ) -> ModuleType:
        if name == "typer":
            raise ModuleNotFoundError(f"No module named {missing!r}", name=missing)
        return original_import(name, globals, locals, fromlist, level)

    monkeypatch.setattr(builtins, "__import__", fake_import)


@pytest.mark.parametrize("missing", ["typer", "pydantic_settings", "structlog", "rich"])
def test_main_reports_missing_cli_extra(
    missing: str,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.delitem(sys.modules, "app.main", raising=False)
    _fail_cli_import(monkeypatch, missing)

    with pytest.raises(SystemExit) as error:
        importlib.import_module("app.main")

    assert error.value.code == 1
    expected = f"CLI dependencies are missing. Install '{extra_requirement('cli')}'"
    assert expected in capsys.readouterr().err


def test_main_reraises_unrelated_import_errors(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.delitem(sys.modules, "app.main", raising=False)
    _fail_cli_import(monkeypatch, "unrelated")

    with pytest.raises(ModuleNotFoundError, match="unrelated"):
        importlib.import_module("app.main")


def test_appsettings_are_the_applications(monkeypatch: pytest.MonkeyPatch) -> None:

    settings = load_settings()

    assert isinstance(settings, AppSettings)
    assert isinstance(settings.sources, AppSources)
    assert settings.default_sources == ("books", "quotes")


_SLOW_RUN = """
import asyncio

import app.main as main_module


class SlowClient:
    def __init__(self, config):
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        print("closed", flush=True)

    async def run(self, *, term, details):
        print("ready", flush=True)
        await asyncio.sleep(60)


main_module.ScrapeClient = SlowClient
main_module.main()
"""


@pytest.mark.skipif(sys.platform == "win32", reason="SIGTERM is POSIX only")
def test_sigterm_unwinds_the_run_and_journals_it_as_interrupted(tmp_path: Path) -> None:
    env = {**os.environ, "SCRAPER_RUNS__DIR": str(tmp_path / "journal")}
    process = subprocess.Popen(  # noqa: S603 -- fixed interpreter and script
        [sys.executable, "-c", _SLOW_RUN],
        cwd=tmp_path,
        env=env,
        stdout=subprocess.PIPE,
        text=True,
    )
    assert process.stdout is not None
    assert process.stdout.readline().strip() == "ready"

    process.send_signal(signal.SIGTERM)
    output, _ = process.communicate(timeout=20)

    assert process.returncode == 143
    assert "closed" in output
    [record] = read_runs(tmp_path / "journal")
    assert (record.outcome, record.exit_code) == (RunOutcome.INTERRUPTED, 143)
