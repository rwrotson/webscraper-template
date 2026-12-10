# Tests

- `tests/` mirrors the packages (`core/`, `http/`, `logs/`, `cli/`, `app/` with `app/sources/<name>/`, and the top-level `test_adapter.py`, `test_search.py`, `test_config.py`, `test_html.py`, `test_main.py`, `test_package.py`, `test_settings_subclass.py`, `test_env_example.py`, `test_scripts.py`). `test_package.py` covers the public API, import-time behaviour, and the missing-extra message. Engine CLI tests go through `scraper.cli.app`, application tests through `app.main` and `app.client`.
- Tests never use the network: pytest-socket disables sockets (Unix sockets stay allowed for xdist), and the shared `fast_scrape_config` turns escalation off because curl_cffi opens sockets pytest-socket cannot block.
- Adapters receive their HTTP client; tests serve recorded responses from `tests/fixtures/<source>/` through `httpx.MockTransport`, keyed by the `fixture_key`/`transport`/`recorded` helpers in `tests/conftest.py`. `scripts/record_fixtures.py` re-records them.
- `tests/test_scripts.py` asserts that definitions the standalone scripts duplicate (`fixture_key`, `SECRET_PARAMS`, `chrome_for_testing`) stay equal to the tests'.
- `tests/integration/` is collected only with `--live` (`poe test-live`) and checks invariants of real runs, not exact values; it keeps the `SCRAPER_*` variables (`poe test-live` loads `.env`) and builds its config from them.
- Async tests use pytest-asyncio in strict mode.
- Tests run in parallel (pytest-xdist) and in random order (pytest-randomly); warnings are errors and each test has a 30-second timeout. Reproduce an order-dependent failure with `uv run pytest -p randomly --randomly-seed=<seed>`.
- Autouse fixtures in `conftest.py` remove `SCRAPER_*` variables (except for `tests/integration`), run each test in a temporary working directory (so a local `.env` is not read), and restore logging and structlog configuration.
- pytest adds its own capture handlers to the root logger, so assert on the library's handlers only.
- Test functions and fixtures need type annotations (mypy strict covers `tests/`) but no docstrings.
