import asyncio
import logging
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass, field

from scraper.config import Escalation, HttpSettings
from scraper.core import ConfigurationError, pause_adapter_timeout
from scraper.http.messages import BrowserMode, Fetcher

logger = logging.getLogger(__name__)

type FetcherFactory = Callable[[HttpSettings, str | None], Fetcher]

# Transports that launch a browser shared by the adapters of a client's lookups.
BROWSER_STEPS = frozenset({Escalation.BROWSER, Escalation.NODRIVER})

# Settings that select the browser mode; a session of one key relaunches to change mode.
_MODE_FIELDS = frozenset(BrowserMode.HEADLESS.settings())


@dataclass(frozen=True, slots=True)
class BrowserLease:
    """A shared browser lent for one request, and the mode it runs in."""

    fetcher: Fetcher
    mode: BrowserMode


@dataclass(slots=True)
class _Session:
    """One browser and the requests currently using it."""

    condition: asyncio.Condition = field(default_factory=asyncio.Condition)
    fetcher: Fetcher | None = None
    mode: BrowserMode = BrowserMode.HEADLESS
    users: int = 0
    changing: bool = False
    broken: bool = False

    async def acquire(
        self,
        factory: FetcherFactory,
        settings: HttpSettings,
        proxy: str | None,
        mode: BrowserMode,
    ) -> Fetcher:
        async with self.condition:
            await self.condition.wait_for(lambda: not self.changing)
            if self.fetcher is not None and self.mode.rank >= mode.rank:
                self.users += 1
                return self.fetcher
            self.changing = True
        try:
            async with self.condition:
                await self.condition.wait_for(lambda: self.users == 0)
            await self.discard()
            fetcher = factory(settings.model_copy(update=mode.settings()), proxy)
            async with self.condition:
                self.fetcher, self.mode, self.users = fetcher, mode, 1
                self.changing = False
                self.condition.notify_all()
        except BaseException:
            self.changing = False
            async with self.condition:
                self.condition.notify_all()
            raise
        return fetcher

    async def release(self) -> None:
        async with self.condition:
            self.users -= 1
            try:
                if self.users == 0 and self.broken:
                    self.broken = False
                    await self.discard()
            finally:
                self.condition.notify_all()

    async def discard(self) -> None:
        """Close a browser being replaced; its failure must not fail the request."""
        try:
            await self.close()
        except Exception:
            logger.warning("a browser did not close cleanly", exc_info=True)

    async def close(self) -> None:
        fetcher, self.fetcher = self.fetcher, None
        if fetcher is not None:
            await fetcher.aclose()


class BrowserSessions:
    """Browsers shared by the HTTP clients of one scrape client, across its lookups.

    A session opens in the mode first requested: headless, hidden, or headed. A request for
    a later mode in that order relaunches the session once its pages finish; a session also
    serves requests for the earlier modes.
    """

    def __init__(self) -> None:
        self._sessions: dict[tuple[Escalation, str | None, str], _Session] = {}

    @asynccontextmanager
    async def use(
        self,
        step: Escalation,
        factory: FetcherFactory,
        settings: HttpSettings,
        proxy: str | None,
        mode: BrowserMode,
    ) -> AsyncIterator[BrowserLease]:
        """Lend the browser of a transport, launch options, and proxy for one request."""
        key = (step, proxy, settings.model_dump_json(exclude=set(_MODE_FIELDS)))
        session = self._sessions.setdefault(key, _Session())
        async with pause_adapter_timeout():
            fetcher = await session.acquire(factory, settings, proxy, mode)
        try:
            yield BrowserLease(fetcher, session.mode)
        except ConfigurationError:
            session.broken = True
            raise
        finally:
            await session.release()

    async def aclose(self) -> None:
        """Close every browser."""
        sessions, self._sessions = list(self._sessions.values()), {}
        failure: Exception | None = None
        for session in sessions:
            try:
                await session.close()
            except Exception as error:  # noqa: BLE001 -- close the rest first, then re-raise
                failure = failure or error
        if failure is not None:
            raise failure
