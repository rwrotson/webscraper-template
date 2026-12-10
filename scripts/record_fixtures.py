"""Record live responses of the template's sources as test fixtures.

Each scenario is one run of the application client; every request the run sends is stored
under the key the test suite replays it by, in one file per source. Run it when a page of
a source changes: the offline tests then replay the new reality.

Usage: uv run python scripts/record_fixtures.py [SCENARIO ...]
"""

import argparse
import asyncio
import json
import sys
from dataclasses import dataclass
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import httpx

from app.client import DEMO_DETAILS, DEMO_TERM, ScrapeClient
from app.registry import ADAPTERS
from app.settings import DEMO_RATE, AppSources
from scraper import CacheSettings, HttpSettings, ScrapeConfig
from scraper.http import HttpResources

FIXTURES = Path(__file__).resolve().parent.parent / "tests" / "fixtures"

# Query parameters kept out of fixture keys and URLs, so recorded secrets stay secret.
SECRET_PARAMS = frozenset({"key", "api_key", "token", "client_id"})

# Hosts of every source, by source name; a request is filed under its source.
SOURCE_HOSTS = tuple((adapter.name, adapter.hosts) for adapter in ADAPTERS)


@dataclass(frozen=True, slots=True)
class Scenario:
    """One recorded run: which sources run, and what the run looks for."""

    term: str = DEMO_TERM
    details: int = DEMO_DETAILS
    sources: tuple[str, ...] = ("books", "quotes")


SCENARIOS: dict[str, Scenario] = {
    "demo": Scenario(),
}


def fixture_key(request: httpx.Request) -> str:
    """Fixture key: method, URL with sorted non-secret parameters, and a body hash."""
    parts = urlsplit(str(request.url))
    params = sorted((k, v) for k, v in parse_qsl(parts.query) if k not in SECRET_PARAMS)
    key = f"{request.method} {urlunsplit(parts._replace(query=urlencode(params)))}"
    if request.content:
        key += f" #{sha256(request.content).hexdigest()[:16]}"
    return key


def source_of(url: str) -> str:
    """Name the source a URL belongs to, by the hosts each adapter declares."""
    host = (urlsplit(url).hostname or "").lower()
    for name, hosts in SOURCE_HOSTS:
        if any(host == suffix or host.endswith(f".{suffix}") for suffix in hosts):
            return name
    return host


def config(scenario: Scenario) -> ScrapeConfig:
    """Recording configuration: polite, without a cache, and without escalation.

    Escalation stays off because only plain httpx responses pass through the recording
    transport, the cache stays off so the recorder sees every page the run asks for, and
    the sources keep their polite half request a second.
    """
    sources = AppSources.model_validate(
        {name: {"rate": DEMO_RATE} for name in AppSources.model_fields}
    )
    return ScrapeConfig(
        http=HttpSettings(escalation=()),
        cache=CacheSettings(enabled=False),
        default_sources=scenario.sources,
        sources=sources,
    )


class RecordingTransport(httpx.AsyncBaseTransport):
    """Send the run's requests to the network and keep every response as a fixture entry."""

    def __init__(self) -> None:
        self.inner = httpx.AsyncHTTPTransport(http2=True)
        self.recorded: dict[str, dict[str, dict[str, object]]] = {}

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        """Send one request uncompressed and store its response under its fixture key."""
        # Requests that follow a redirect arrive with an unread body stream.
        await request.aread()
        request.headers["accept-encoding"] = "identity"
        response = await self.inner.handle_async_request(request)
        body = await response.aread()
        entry: dict[str, object] = {
            "status": response.status_code,
            "content_type": response.headers.get("content-type", ""),
            "body": body.decode("utf-8", "replace"),
        }
        if "location" in response.headers:
            entry["location"] = response.headers["location"]
        self.recorded.setdefault(source_of(str(request.url)), {})[fixture_key(request)] = entry
        sys.stdout.write(f"  {response.status_code} {fixture_key(request)}\n")
        return httpx.Response(response.status_code, headers=response.headers, content=body)

    async def aclose(self) -> None:
        """Close the network transport."""
        await self.inner.aclose()


async def record(name: str, scenario: Scenario) -> dict[str, object]:
    """Run one scenario live and write the fixtures of every source the run read."""
    transport = RecordingTransport()
    try:
        async with ScrapeClient(
            config(scenario),
            resources=HttpResources(transport=transport),
        ) as client:
            result = await client.run(term=scenario.term, details=scenario.details)
    finally:
        await transport.aclose()

    recorded_at = datetime.now(UTC).isoformat(timespec="seconds")
    for source, interactions in transport.recorded.items():
        path = FIXTURES / source / f"{name}.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        document = {"recorded_at": recorded_at, "interactions": interactions}
        path.write_text(json.dumps(document, ensure_ascii=False, indent=1) + "\n")
    return result


async def main() -> None:
    """Record the named scenarios, or all of them, politely."""
    parser = argparse.ArgumentParser(description="Record live responses as test fixtures.")
    parser.add_argument("scenarios", nargs="*", help=f"any of: {', '.join(SCENARIOS)}")
    args = parser.parse_args()
    unknown = sorted(set(args.scenarios) - set(SCENARIOS))
    if unknown:
        parser.error(f"unknown scenarios: {', '.join(unknown)}")

    for name in args.scenarios or list(SCENARIOS):
        sys.stdout.write(f"{name}\n")
        result = await record(name, SCENARIOS[name])
        sys.stdout.write(f"  -> {json.dumps(result.get('sources'), ensure_ascii=False)}\n")


if __name__ == "__main__":
    asyncio.run(main())
