# CLI

- The engine's command (`scraper`) is an inspector of past runs: it lists and filters the run journal and reports its version. The `run` and `sources` commands belong to the application (`app.main`), which composes them over the engine's public API and `scraper.logs`. See [the import rules](../architecture.md#r3-who-imports-what).
- Keep environment and `.env` reads in `settings.load_settings()` — the engine's in `scraper.cli.settings`, the application's in `app.settings`. For new settings, add a field description and update `.env.example`; `env_fields()` is the source of truth for its names. See [configuration](../architecture.md#configuration).
- Exit codes: 0 ok, 3 nothing matched, 2 usage error. Configuration problems are usage errors; an invalid setting the user typed is reported through `ValidationError`.
- Use `scraper.cli.render` to print the runs and sources tables; the application's result table lives in `app.main.print_result`. Check the JSON and Markdown formats when changing output.
- `scraper.cli.settings.Settings` is the engine's settings model; the application subclasses it (`AppSettings`) to add its sources container, and only the application's loader builds `AppSettings`.
