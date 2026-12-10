# Engine

The engine (`src/scraper/`) models the machinery of scraping, never a site: adapters of real sources live in the application layer.

- `scraper.adapter` defines the adapter contract (`HttpAdapter`): `name`, `group`, `hosts`, `profile`, `required_marker`, and `status()`/`access()` (`status()` reports `MISSING_EXTRA` for a browser-profile source none of whose transports is installed); an adapter reaches its pages through `self.client`, plus the `SourceAccess`/`SourceStatus`/`SourceInfo` descriptions the `sources` command shows. `scraper.search` defines the search flow (`SearchPageAdapter`, `SearchHit`, `pick_hit` at a 0.85 text-similarity threshold), and `scraper.html` the HTML and JSON-LD helpers parsers use.
- Import the core only from the `scraper.core` package, never its submodules. httpx and selectolax stay in the engine's data layers; curl_cffi, Patchright, and Nodriver only in their `scraper.http` modules, imported lazily (R6, R7 in [the architecture](../architecture.md)).
- Inside `scraper.http` follow [the stack order](../architecture.md#r4-http-stack-modules-contract) (R4): `client` composes, `sessions` share browsers, the fetchers drive one transport each, and the modules below them serve the fetchers.
- A failing adapter never raises out of a run; the run records its failure as the source's end kind.
- The engine never reads the environment or `.env`, and `import scraper` loads no optional dependency and performs no I/O ([import-time behaviour](../architecture.md#import-time-behaviour)).
- Adding a source to an application: follow [the checklist](../architecture.md#adding-a-source); the engine stays untouched.
