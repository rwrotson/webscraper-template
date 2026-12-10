# Logging

- Keep logging opt-in through `setup_logging()` and use `LogSettings` for configuration. Prepare replacement handlers before changing the active configuration and preserve handlers owned by the application. See [logging setup](../architecture.md#logging).
- Use `run_journal()` with explicit `RunLogSettings` to record runs. Preserve event isolation between concurrent runs and restore the application's logging configuration when journaling ends.
- The journal stores the run's result summary (`RunRecord.result`, a plain JSON-compatible dict) in the index and the run's last event; keep it small — fact counts and a few sample items, never whole responses.
- Mask credentials in recorded settings and strip secrets from recorded URLs. Record response sizes and hashes in place of response bodies.
