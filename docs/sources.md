# Sources

`scrape sources` lists every source of the template with its group, whether it is in the default set, the settings it requires, its status (ready, disabled, missing a credential, or missing an optional extra), and its access: the profile its requests use and the HTML transports its pages allow. Each source has the settings `enabled`, `rate` (requests per second), `ttl` (cache lifetime), `user_agent`, `proxy`, `html_transports`, and the per-source browser mode, set as `SCRAPER_SOURCES__<SOURCE>__<SETTING>` or in a `[sources.<name>]` TOML table; see [.env.example](../.env.example).

Both demo sources run plain httpx: the globally allowed escalation (impersonate, browser, nodriver) exists for real sources; a sandbox needs none of it, so the ladder is exercised by the offline tests of the HTTP stack instead.

## Books (books.toscrape.com)

- **Access:** public HTML, keyless, no challenge: the site is a sandbox built to be scraped and answers plain httpx. Requests use the API profile, so the honest User-Agent `webscraper-template/<version> (+contact)` names the project and its contact address — replace `http.contact` with the real one before pointing the template at anything that is not a sandbox.
- **Pages:** the catalogue lists twenty books per page (`/catalogue/page-1.html` … `page-50.html`); each listing entry links to a detail page with the title, price, star rating, availability, description, and the UPC of the data table.
- **Politeness:** one request every two seconds (`rate = 0.5`), a day of cache. Every page names "Books to Scrape" in its title, which is the adapter's required marker: a challenge shell or a wrong page never reaches the parser.

## Quotes (quotes.toscrape.com)

- **Access:** public HTML, keyless, no challenge: another sandbox built to be scraped. Requests use the browser profile, so a desktop Chrome User-Agent carries them.
- **Search:** the site has no server-side search, so the adapter turns its quote listing into the search results: every quote names an author, and each distinct author becomes a search hit whose text is the name alone. The search flow picks the first hit similar enough to the searched name (0.85), then reads the author's page, which carries the author's dates, birthplace, and description.
- **Politeness:** one request every two seconds (`rate = 0.5`), a day of cache. Every page names "Quotes to Scrape" in its title, which is the adapter's required marker.

## The default set

`SCRAPER_DEFAULT_SOURCES` names the sources a bare `scrape` runs. The template runs both of its sources:

```text
books,quotes
```

`ADAPTERS` in `app/registry.py` is the place a project adds its real sources; follow [Adding a source](architecture.md#adding-a-source) and keep the demo sources around as the reference until the real ones stand on their own.
