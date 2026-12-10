# AGENTS.md

webscraper-template is a typed Python package and commands for scraping: an async engine (httpx, selectolax, Pydantic) with a ladder of transports (httpx → curl_cffi impersonation → Patchright → Nodriver), anti-bot challenge detection and solving, token-bucket rate limiting, retry with backoff, a response cache with blocked-TTLs, and headless-browser identity masking. The `scraper` package is the engine, copied into projects without edits; the `app` package is the replaceable project layer, shipped with two demo sources on scraping sandboxes as its reference. A project built on the template replaces `app`, points the sources at real sites, and keeps `scraper` as is.

The base install depends on Pydantic, httpx, and selectolax. Extras: `logs` (structlog), `cli` (Typer, Pydantic Settings, rich, platformdirs), `stealth` (curl_cffi), `browser`/`patchright` (Patchright), `nodriver` (Nodriver). Distribution `webscraper-template`; packages `scraper` and `app`; commands `scrape` (the application) and `scraper` (the engine's runs inspector); environment prefix `SCRAPER_`.

## Workflow

- When working from an active staged plan, read it before work, implement only the first incomplete stage, append dated evidence, and stop at the stage boundary.
- Inspect `git status` before editing. Preserve existing uncommitted changes and limit edits to the requested task.
- Run `uv run poe check` after code changes; it covers `scripts/` too (Ruff and mypy run over it). New settings need a line in `.env.example` the same change adds.
- Report which checks ran, which were skipped, and why. `poe test-fast` is not the full CI suite.

## Commit Handoff

- Do not create or amend commits on the user's behalf.
- After completing and verifying a meaningful, self-contained part of the work, pause before starting the next part.
- At each pause, send the user a one-line English Conventional Commit message for the completed work. Resume when the user asks you to continue.

## Python formatting

- In new or edited code, keep function signatures, calls, and collection literals on one line when they fit. When they need wrapping, put one parameter, argument, or item on each line. Add a trailing comma after the last entry when there are two or more entries so Ruff preserves the layout.
- Omit optional trailing commas in single-entry forms. Keep the required comma in a single-element tuple and any comma Ruff inserts in a wrapped signature with one parameter.

## Commands

```bash
uv sync --all-groups --locked
uv run poe check        # fmt-check, lint, lint-imports, typecheck, test (95% branch coverage)
uv run poe quick        # lint, lint-imports, typecheck (no tests)
uv run poe test-fast    # pytest without coverage
uv run poe test-live    # opt-in live runs in tests/integration (network)
uv run poe fmt          # ruff format (rewrites files)
```

## Layers

```
main     src/app/main.py, src/scraper/main.py   scrape and scraper entry points; the engine's reports a missing `cli` extra
app      src/app/                              the project layer: demo sources, registry, ScrapeClient, AppSettings, the scrape command
cli      src/scraper/cli/                      SCRAPER_* Settings, the runs command, rendering
logs     src/scraper/logs/                     LogSettings, setup_logging(), run journal
engine   src/scraper/                          adapter contract, search flow, HTML helpers, the HTTP stack, settings models
core     src/scraper/core/                     errors, trace events, adapter deadline (stdlib only)
```

`app` imports only the engine's public surface and its `cli`, `logs`, `http`, and `html` modules, never the engine's internals. Inside the engine, a layer imports only layers below it; `logs` and the engine's data layers are siblings. Import rules R1–R9 are in `docs/architecture.md`; `uv run poe lint-imports` enforces most of them.

## Invariants

- Do not lower coverage thresholds, disable checks, relax import-linter contracts, or add lint and type suppressions solely to pass CI. Explain necessary suppressions at the affected line.
- Tests never use the network, except `tests/integration/` under `--live`.
- Importing `scraper` performs no I/O, reads no environment, configures no logging, and imports no optional dependency.
- Engine code never reads the environment or `.env`; only `load_settings()` in the CLI does — and the application's loader above it.
- A failing source adapter never raises out of a run; its failure ends as its source's kind.
- Expected failures raise a `ScraperError` subclass.
- Everything in `scraper.__all__` is public API; mark removals and incompatible changes with `!` or a `BREAKING CHANGE:` footer.
- Keep the user's `.env` and secrets untracked.
- Code, docs, comments, and commit messages are in English.
- API-profile requests carry the honest User-Agent (`webscraper-template/<version> (+contact)`); replace `http.contact` with the project's real contact address. Keep sources at polite rates; a sandbox is treated like a real site.

## Read when

Before editing, read the guide for each affected layer and the test guide if the change touches tests.

| Task | Read |
| --- | --- |
| Any code change | `docs/architecture.md` (layers, R1–R9, scrape flow, errors) |
| Working in `src/app/` | [Application guide](docs/agents/app.md) |
| Working in `src/scraper/` engine modules | [Engine guide](docs/agents/engine.md) |
| Working in `src/scraper/core/` | [Core guide](docs/agents/core.md) |
| Working in `src/scraper/cli/` | [CLI guide](docs/agents/cli.md) |
| Working in `src/scraper/logs/` | [Logging guide](docs/agents/logs.md) |
| Adding or changing a source | [Adding a source](docs/architecture.md#adding-a-source), [Sources](docs/sources.md) |
| Working in `tests/` | [Test guide](docs/agents/tests.md) |
| Recording fixtures, probing a source | `scripts/record_fixtures.py`, `scripts/probe_access.py` |
