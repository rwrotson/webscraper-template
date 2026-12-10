from scraper import extra_requirement

try:
    from .runs import (
        RunJournal,
        RunNotFoundError,
        RunOutcome,
        RunRecord,
        find_run,
        prune_runs,
        read_events,
        read_runs,
        run_journal,
    )
    from .settings import LogSettings, RunLogSettings
    from .setup import add_trace_fields, setup_logging
except ModuleNotFoundError as error:
    if error.name != "structlog":
        raise
    raise ModuleNotFoundError(
        f"scraper.logs requires the 'logs' extra; install '{extra_requirement('logs')}'",
        name=error.name,
    ) from error

__all__ = [
    "LogSettings",
    "RunJournal",
    "RunLogSettings",
    "RunNotFoundError",
    "RunOutcome",
    "RunRecord",
    "add_trace_fields",
    "find_run",
    "prune_runs",
    "read_events",
    "read_runs",
    "run_journal",
    "setup_logging",
]
