# Architecture

The `scraper` package is the engine: transport escalation, challenge detection and solving, rate limiting, retrying, response caching, the adapter contract, the search flow, HTML and JSON-LD helpers, settings loading, logging setup, and the run journal. It is a library that knows nothing about any particular site and is copied into projects without edits. The `app` package is the project layer this template ships as a working example: two demo sources on scraping sandboxes, their registry, and the `scrape` command. Every project built on the template replaces `app` and keeps `scraper`.

Each layer adds one application concern, and its third-party packages come from an optional extra. The engine never reads the environment or `.env`; only the command layer, in `scraper.cli.settings`, does, and the application's settings subclass reuses that machinery.

## Layers

Layers are listed from top to bottom. A layer imports any layer below it and never one above it. `scraper.logs` and the engine's data layers are independent siblings, and `app` sits above the whole engine.

| Package | Location | Responsibility | Third-party packages | Install |
| --- | --- | --- | --- | --- |
| Application | `src/app/` | The `scrape` command: demo settings, the adapter registry, the run composition (`ScrapeClient`), one package per source, the result table, exit codes | typer, rich (through the engine's extras) | base |
| Entry point | `scraper/main.py` | `scraper` console script; reports a missing `cli` extra | — | base |
| CLI | `scraper/cli/` | Composition root: loads `SCRAPER_*` settings, `runs` journal inspection, rendering, exit codes | Pydantic Settings, Typer, rich, platformdirs | `webscraper-template[cli]` |
| Logging setup | `scraper/logs/` | `LogSettings`, the opt-in `setup_logging()`, and the run journal (`run_journal()`) for applications | structlog | `webscraper-template[logs]` |
| Engine data | `scraper/adapter.py`, `scraper/search.py`, `scraper/html.py`, `scraper/http/`, `scraper/config.py` | The `HttpAdapter` contract and source descriptions, the search flow, HTML helpers, the HTTP stack (rate limits, retries, cache, escalation), the settings models | httpx, selectolax; curl_cffi, Patchright, Nodriver | base; `webscraper-template[stealth]`, `webscraper-template[browser]`, `webscraper-template[nodriver]` |
| Core | `scraper/core/` | The `ScraperError` hierarchy, `TraceEvent` and `trace()`, the adapter deadline, the distribution name and version | — | base |

`scraper/__init__.py` re-exports the supported names with `__all__` and attaches a `NullHandler` to the `scraper` logger. `scraper.logs` raises a `ModuleNotFoundError` that names the `logs` extra when structlog is missing.

Inside `src/app/`:

```
app.main                     Typer app: run (the default command), sources; exit codes
app.client                   ScrapeClient: one run over shared HTTP resources; adapter ends and traces
app.registry                 ADAPTERS in run order and build_adapters
app.settings                 AppSettings/AppSources over the engine's Settings; load_settings
app.sources.base             SourceAdapter: the contract a source meets (section, describe)
app.sources.<name>           one package per source: adapter, parse, optionally models
```

## Import rules

import-linter enforces the rules marked *contract* with `uv run poe lint-imports`; the contracts are in `pyproject.toml` and named after the rule. Other rules are checked by Ruff or in review. The rule numbers come from the project the engine was ported from; where the two-package split changed a rule, the note under it says what merged.

### R1. Package layers (contract)

One contract for the engine's layer order, `main → cli → (logs | search) → (adapter | html) → http → (config | core)`, over the `scraper` container. A layer imports only layers below it; `logs` and the data layers never import each other. `scraper` imports the `http`, `adapter`, `search` and `html` layers only on first use of one of their names (R7), so `cli` and `logs` can take the core and config names from `scraper` without loading the HTTP stack.

The application layer is governed by R6's first contract instead: `app` imports only the engine's public surface and never the third-party packages of the engine's data layers directly. *Merge note:* R1 here merges the source project's R1 (layer order) with the upper half of its R4 (engine module layers); the lower half of its R4 survives as this template's R4.

### R2. API surfaces

- `scraper` (`scraper/__init__.py`, `__all__`) is the engine's public API covered by semantic versioning.
- `scraper.http`, `scraper.html`, `scraper.logs`, and `scraper.cli.settings.env_fields()` are the internal surfaces applications use; the app layer of this template is the reference consumer.
- All other modules are internal.

### R3. Who imports what

| Importer | May import | Must not import |
| --- | --- | --- |
| `app` | the `scraper` public names, `scraper.http`, `scraper.html`, `scraper.cli`, `scraper.logs`, `app.*` | `scraper.core.<module>`, `scraper.config.<module>` — the engine's re-exports carry their names |
| `scraper.main` | `scraper.cli.app`, lazily inside `main()`; `scraper.core`; stdlib | other `scraper` modules |
| `scraper.cli` | `scraper` public names, `scraper.config`, `scraper.logs`, `scraper.cli.*` | `scraper.core`, `scraper.http`, `scraper.adapter`, `scraper.search`, `scraper.html` |
| `scraper.logs` | `scraper` public names, `scraper.logs.*` | `scraper.core`, the engine's data layers |
| `scraper.adapter`, `scraper.search`, `scraper.html` | the `scraper.core` package, `scraper.config`, `scraper.http`, their own modules | `scraper.cli`, `scraper.logs` |
| `scraper.http` | `scraper.core` names, `scraper.config` | `scraper.cli`, `scraper.logs`, `scraper.adapter` |
| `scraper.config` | `scraper.core` errors | any other `scraper` layer |
| `scraper.core` | `scraper.core.*` within R5 | any other `scraper` layer |

Ruff and review enforce this table; import-linter enforces the parts marked *contract* through R1 and R6.

### R4. HTTP stack modules (contract)

Inside `scraper.http`, from top to bottom:

```
client
sessions
impersonate | browser | nodriver | plain | cache
challenge | launch | profiles | ratelimit | retry | messages | solve | identity
```

`client` builds one `HttpClient` from the resolved `ClientSettings` of its source: it sends the request through the ladder of HTML transports the settings allow, under the host's rate limiter, with retry, and answers from the response cache when it can. `sessions` shares one browser session per transport across the clients of one run. The fetcher modules each drive one transport; `impersonate` (curl_cffi), `browser` (Patchright) and `nodriver` import their optional package lazily (R7). `challenge` detects anti-bot interstitials, `solve` watches a page until a challenge clears or a required state arrives, `identity` stores and replays the Client Hints of a windowed session, and `profiles` builds the honest API headers and the browser header sets.

### R5. Inside `core` (contract, merged into R1)

`core` holds four sibling modules — `errors`, `events`, `deadline`, `package` — none of which imports another, so no layering contract of its own is needed; R1's bottom layer covers them. `events` holds `TraceEvent`, `trace()`, and `trace_scope()`; a new event name is added to the enum and used through `trace()`. `deadline` holds the adapter time budget that a run sets and adapters read or pause. `package` holds `DISTRIBUTION`, the distribution name (keep it equal to `[project] name` in `pyproject.toml`; a test checks), `package_version()`, and `extra_requirement(extra)`, which builds every install hint (`webscraper-template[cli]`).

### R6. Third-party packages (contracts)

Four contracts, one per boundary:

| Contract | Rule |
| --- | --- |
| `R6: HTTP and HTML packages are used only by the engine` | `app` never imports httpx, selectolax, curl_cffi, Patchright, or Nodriver; it reaches them through the engine's re-exports, so replacing the app layer never touches an HTTP detail |
| `R6: the core uses only Pydantic among third-party packages` | `scraper.core` stays dependency-free |
| `R6: the engine does not use logging setup or CLI packages` | `scraper.core`, `scraper.config`, `scraper.http`, `scraper.adapter`, `scraper.search`, `scraper.html` never import structlog, Pydantic Settings, platformdirs, typer, or rich |
| `R6: logging setup does not use HTTP, settings loading or CLI packages` | `scraper.logs` stays independent of the data layers and of the command line |

Transitive dependencies (anyio, h2, httpcore, click, and others) are never imported directly; add a package as a direct dependency before importing it.

### R7. Lazy optional imports

curl_cffi, Patchright, and Nodriver are imported inside the function that needs them; a missing package raises `ConfigurationError` naming the extra (`extra_requirement()`). Type-only references go under `if TYPE_CHECKING:`. `import scraper` does not load structlog, Pydantic Settings, Typer, rich, platformdirs, curl_cffi, Patchright, or Nodriver; `tests/test_package.py` checks this in a fresh interpreter. `scraper` imports `scraper.http`, `scraper.adapter`, `scraper.search`, and `scraper.html` on first use of one of their names, because httpx loads rich and click at import time whenever they are installed.

### R8. Style (Ruff and review)

- Absolute `scraper.` and `app.` imports; relative imports only in `__init__.py` re-exports of sibling modules (`from .module import Name`, never `..`).
- Every re-exporting `__init__.py` defines `__all__`; no `import *`.
- Import names (`from scraper.core import SourceError`), except stdlib and third-party packages conventionally used as namespaces (`import asyncio`, `import httpx`).
- Import order: stdlib, third-party, first-party.
- Every package with more than one module has a layers contract, so imports cannot form cycles.

### R9. Code outside the packages

Tests may import internal modules to test them; CLI tests go through `scraper.cli.app` and `app.main`. Development scripts in `scripts/` import only the `scraper` public API, `scraper.http`, `scraper.config`, `scraper.cli.settings`, and the application layer's own modules (`app.registry`, `app.settings`, `app.client`). Markdown in `docs/` carries no executable code that imports the packages.

## Adapter contract

One source is one `HttpAdapter` subclass. The class declares `name` (the settings section and result key), `group` (a label for selection), `hosts` (the hosts it reads, used by the default `resolves()`), `profile` (`Profile.API` for honest API requests, `Profile.BROWSER` for page requests sent with a browser's headers), and `required_marker` (bytes a fetched page must contain, so a challenge shell never reaches the parser). `HttpAdapter` has no abstract method: concrete adapters add the calls a source offers through `self.client`, each returning facts parsed by their `parse` module. An adapter's failure never raises out of a run: the run records it as its source's end (`ok`, `not_found`, `blocked`, `rate_limited`, `timeout`, `skipped`, or `failed`).

`status()` reports whether an adapter can run — disabled, missing a credential, or, for a browser-profile source none of whose permitted transports is installed, missing an optional extra — and `access()` describes the configured routes to its pages: the profile, the permitted HTML transports, the browser mode, and the headed fallback.

An HTML source that searches and reads one page builds on `SearchPageAdapter`: it implements `search_request(term)`, `search_hits(content, url)`, and `read_page(url)`; the base class runs the search, ranks the hits by text similarity, picks the first at or above 0.85, and reads its page. A site without a server-side search turns its listing into the search results, as the quotes demo source does.

## Scrape flow

1. `app.main.run` loads `AppSettings` (flags > environment > `.env` > TOML > defaults), sets up logging, and opens the run journal; the run's exit code decides the journal's outcome (0 ok, 3 nothing found, 2 usage error, 143 interrupted). A `ConfigurationError` raised during the run, such as an unknown source or an unopenable cache, ends it as a usage error; SIGTERM unwinds the run's context managers and ends it `interrupted` with exit code 143.
2. `ScrapeClient` opens the response cache and the shared HTTP resources — the per-host rate limiters and the browser sessions — for its whole life, and builds every adapter of `ADAPTERS` with its settings section.
3. Each source of `default_sources` runs in order under `adapter_deadline` (`core/deadline.py`), its time budget `adapter_timeout` seconds; the run calls the source's `section(request)`. A disabled or unready adapter ends `skipped`; a `SourceError` ends as its kind; anything else ends `failed`. Every adapter is closed in the run's `finally` (a failing close is logged, not raised), so one source's failure never ends the run.
4. Each request may climb the escalation ladder its settings allow — httpx, then curl_cffi impersonation, then Patchright, then Nodriver — under the host's token-bucket rate limiter, with retry on 429, 5xx, and network errors; a challenged browser page waits for the challenge to clear, can retry headed, and a refused page is cached under a short blocked TTL so it is not hammered.
5. The result maps every source to its end, and every source that ended well to its section: its fact counts and a few sample items. `print_result` renders the table, each source's `describe(section)` giving its line; the journal stores the result in its last event; `scraper runs` lists and filters past runs.

Each step emits `TraceEvent` events through `trace()`; the run journal records them.

## Adding a source

The application layer owns every step; the engine stays untouched.

1. A settings subclass of `SourceSettings` with the source's defaults (rate, cache TTL, credentials, its API or browser profile) in `app/settings.py`, and a field in `AppSources`.
2. A package `app/sources/<name>/` with `adapter` (the adapter class and its calls), `parse` (pure functions from response bodies to facts), and optionally `models` (Pydantic models of its facts), layered in that order; the adapter declares `name`, `group`, `hosts`, `profile`, and `required_marker`, and builds on `SearchPageAdapter` when it searches for one page. The adapter also subclasses `SourceAdapter` (`app/sources/base.py`) and implements `section(request)`, which makes the source's calls and returns its part of the result, and `describe(section)`, which summarizes that part on one line.
3. An entry in `ADAPTERS` (`app/registry.py`), in run order.
4. Recorded responses in `tests/fixtures/<name>/` (`scripts/record_fixtures.py`), tests in `tests/app/sources/<name>/`, a settings section in `.env.example`, an entry in `docs/sources.md`, and — when the source needs credentials — a `missing_credential()` override describing them.

## Public API

Everything listed in `scraper.__all__` is public and follows semantic versioning. Other modules can be imported but are not covered by compatibility guarantees, except the surfaces named in R2. The `scrape` and `scraper` commands and their `SCRAPER_*` variables are a separate interface for end users. A removal or incompatible change to the public API is a breaking change (`feat!:` or a `BREAKING CHANGE:` footer).

## Import-time behaviour

`import scraper` performs no I/O, reads no environment or `.env`, configures no logging, adds no handlers outside the `scraper` logger, imports no optional dependency, creates no HTTP client, and loads no module that needs one. `import app` is allowed to import typer and rich, because the application layer exists to be a command.

## Configuration

The engine never reads the environment or `.env`. Only the command layer does, in `scraper.cli.settings`; another application builds the engine's settings objects itself and passes them as arguments. `Settings` is a Pydantic `BaseSettings` with prefix `SCRAPER_` and nested delimiter `__`, built from the engine's models: `log` is `LogSettings` (`SCRAPER_LOG__*`), `runs` is `RunLogSettings`, `http` is `HttpSettings`, `cache` is `CacheSettings`, and `sources` is `PerSourceSettings`. Only `load_settings()` reads the environment and `.env`; empty values use defaults. It builds any `Settings` subclass (`settings_class=`), so the application's loader is a thin wrapper over it.

The application extends this in `app.settings`: `AppSources` subclasses the engine's `PerSourceSettings` with one field per source, and `AppSettings` swaps the `sources` container for it, so `SCRAPER_SOURCES__BOOKS__*` and `SCRAPER_SOURCES__QUOTES__*` load as the subclass and an override of one setting keeps the source's other defaults. `.env.example` documents every variable; `scraper.cli.settings.env_fields()` is its source of truth.

## Logging

Library modules log through `logging.getLogger(__name__)`. The `NullHandler` on `scraper` keeps records silent until the application configures logging, and records then follow the application's levels and handlers.

`scraper.logs.setup_logging()` is a helper for applications that do not have their own setup:

1. Without arguments it uses the `LogSettings` defaults; it never reads the environment.
2. It creates all handlers first; if one fails, the previous configuration stays in place.
3. It replaces the handlers it created before and keeps all others.
4. It adds a stderr handler (console or JSON) and, when a log directory is set, a rotating JSON file handler.
5. It configures structlog to render through the same stdlib handlers, so structlog and stdlib records share one format.

The commands call it with `LogSettings` loaded from `SCRAPER_LOG__*`. `run_journal()` (`scraper.logs.runs`) writes one JSON Lines file of events per run and an index `scraper runs` reads; credentials are masked in recorded settings and secrets stripped from recorded URLs.

## Errors

| Error | Base classes | Raised when |
| --- | --- | --- |
| `ScraperError` | `Exception` | Base for every expected engine failure |
| `InvalidQueryError` | `ScraperError`, `ValueError` | A caller's input cannot be used |
| `ConfigurationError` | `ScraperError` | A setting, credential, or optional dependency required for an operation is missing |
| `SourceError` | `ScraperError` | A source could not answer a request; carries the request URL without secrets |
| `BlockedError` | `SourceError` | Every allowed transport met an anti-bot challenge |
| `RateLimitedError` | `SourceError` | The source kept answering 429 or asked to wait too long |
| `NotFoundError` | `SourceError` | The source has no page for the request (HTTP 404) |

Callers can catch `ScraperError` for all engine failures or the built-in base for a specific one. Add a subclass for each new kind of expected failure, also subclassing a built-in exception when callers would reasonably catch it. Unexpected exceptions are not wrapped. A failing adapter does not raise out of a run; its failure ends as its source's kind.
