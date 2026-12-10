# Core

- Keep the core (`src/scraper/core/`) independent of every other layer; it imports nothing outside stdlib. The four modules are siblings that import none of each other (R5 in [the architecture](../architecture.md)).
- `errors` holds the `ScraperError` hierarchy; add a subclass for each new kind of expected failure, also subclassing a built-in exception when callers would reasonably catch it ([errors](../architecture.md#errors)).
- `events` holds `TraceEvent`, `trace()`, and `trace_scope()`; a new event is a new `TraceEvent` member, emitted through `trace()` with the `scraper` attribute (`TRACE_ATTRIBUTE`) the run journal reads.
- `package` holds `DISTRIBUTION` (equal to `[project] name`), `package_version()` and `extra_requirement()`; build every install hint from them, never write the distribution name in a message.
- `deadline` holds the adapter time budget (`adapter_deadline`, `adapter_time_left`, `pause_adapter_timeout`); a run sets it and adapters read or pause it — never reset it silently.
