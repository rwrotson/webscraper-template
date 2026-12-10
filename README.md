# webscraper-template

A reusable web scraping template: an async engine — httpx, selectolax, Pydantic — with a full anti-bot HTTP stack, and a replaceable application layer with two demo sources that show how to use it. Copy the repository, keep the `scraper` engine as is, and replace the `app` layer with your own sources.

The engine is a library, not a script: it never reads the environment, performs no I/O at import, and imports its heavy optional dependencies (curl_cffi, Patchright, Nodriver) only when a transport needs them. The `app` layer is the project: its two demo sources — the books and quotes scraping sandboxes — are the reference for the adapter contract, the search flow, settings, fixtures, and tests. Every fact a run collects is journaled.

## Quickstart

```bash
uv sync --all-groups
uv run python -m app                       # run the demo scrape and print its table
uv run python -m app sources               # list the sources and how they are reached
uv run poe test-live                       # the few tests that touch the live sandboxes
```

`scrape` is the installed name of the same command (`scrape run`, `scrape sources`); `scraper` is the engine's inspector of past runs (`scraper runs`). Every setting comes from `SCRAPER_*` variables, `.env`, or a TOML file — see `.env.example`, a commented reference of every variable.

## What the engine does

| Capability | What happens |
| --- | --- |
| Transport escalation | Each HTML request climbs a ladder you allow: plain httpx, then curl_cffi browser impersonation, then Patchright, then Nodriver; a source picks its own order. |
| Challenge handling | Cloudflare, DataDome, Sucuri, Akamai, and Turnstile interstitials are detected, waited out, or solved — a Cloudflare checkbox can be clicked automatically, and a challenged headless page retries in a visible window. |
| Rate limiting | A token bucket per host, one polite rate per source; a source answering 429 or a long Retry-After ends as `rate_limited` instead of hammering. |
| Retries | 429, 5xx, and network errors retry with exponential backoff and full jitter, capped by the site's own Retry-After. |
| Caching | Responses live in an SQLite cache with per-kind TTLs — fresh, not found, and blocked — so a refused page is not requested again for a day. |
| Identity masking | Headless pages present the User-Agent and Client Hints of a windowed session kept in the profile, never HeadlessChrome. |

The [architecture](docs/architecture.md) describes the layers, the import contracts, and the scrape flow; [sources](docs/sources.md) covers the demo sources and their politeness.

## Using the template

The engine stays `scraper`, and the `SCRAPER_*` prefix stays. What changes is the project layer — and the name of the distribution:

1. Copy the repository, then set `[project] name` in `pyproject.toml` and the author, and change `DISTRIBUTION` in `src/scraper/core/package.py` to the same name (a test checks they match). The version, the User-Agent's `<name>/<version>` prefix, and the install hints come from the constant. Rename the `webscraper-template[logs]` self-reference in the `cli` extra and the name in `.github/workflows/ci.yml` too, then run `uv lock`.
2. Replace `http.contact` (`DEFAULT_CONTACT` in `src/scraper/config.py`) with the real contact URL or e-mail address of your project. The honest User-Agent of the API profile carries it; a placeholder address is not polite.
3. Replace the sources: delete `src/app/sources/{books,quotes}/`, add one package per real source, and update `AppSources`, `AppSettings.default_sources`, and `ADAPTERS` in the app layer — follow [Adding a source](docs/architecture.md#adding-a-source).
4. Re-record the fixtures for your sources (`scripts/record_fixtures.py`), drop the demo tests, and keep the test suite offline.
5. Update `.env.example`, `docs/sources.md`, and this README for your sources.

Politeness travels with the template: one source's default rate is a floor to keep, not a ceiling to remove, and the sandbox demo sources are treated like real ones.

## Project structure

```
src/scraper/        the engine: core/ (errors, events, deadline), config.py, adapter.py,
                    search.py, html.py, http/ (the 16-module anti-bot stack),
                    cli/ (SCRAPER_* settings, runs), logs/ (setup, run journal)
src/app/            the project layer: settings.py, registry.py, client.py,
                    sources/{books,quotes}/ (the demo sources), main.py (the scrape command)
scripts/            record_fixtures.py, saved_pages.py, probe_access.py, check_load_window.py
tests/              offline suite (fixtures replayed through a mock transport) + integration/
docs/               architecture.md, sources.md, agents/ (per-layer guides)
AGENTS.md           workflow, commands, layer contract, invariants
```

## Docker

The image ships the whole template with Chrome already installed, so a source that needs the browser transports runs headless inside the container. It is a one-off runner, not a server: no ports, no healthcheck.

```bash
docker compose build
docker compose run --rm webscraper            # the demo scrape: the same table and exit codes as on the host
docker compose run --rm webscraper sources    # any subcommand or flag of python -m app
docker compose run --rm --build webscraper    # the same after a change of the sources
```

The image is `linux/amd64` — Chrome for Linux ships as an amd64 package — so on Apple Silicon Docker Desktop runs it through Rosetta.

The container reads the `SCRAPER_*` settings of `.env`, except the few that `compose.yml` fixes. It runs as user 1000; on a Linux host with another user id, set `APP_UID` and `APP_GID` in `.env` so that the mounted directories stay writable.

Two directories are mounted from the repository root, so a removed container loses nothing the run collected:

| Volume | What it holds |
| --- | --- |
| `./logs` | The run journal (the `runs.jsonl` index, one JSON Lines file per run) and the rotating `scraper.log` |
| `./data` | The SQLite response cache (`responses.sqlite`); a second run reads its responses from it |

Chrome is ready for the escalation ladder: compose sets the engine's browser settings for the container (headless, sandbox off, no `/dev/shm` cap), and Patchright drives the installed Chrome through its `chrome` channel. To send a source straight through the browser tier:

```bash
docker compose run --rm -e SCRAPER_SOURCES__BOOKS__HTML_TRANSPORTS='["browser"]' webscraper
```

Headed mode is local-only. A visible browser window needs a desktop, so `SCRAPER_HTTP__BROWSER_HEADLESS=false` belongs on a machine with a display, never in the container — compose pins the headless mode and switches the headed fallback off.
