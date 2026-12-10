import asyncio
from dataclasses import dataclass, field

import pytest

from scraper import Escalation, HttpSettings
from scraper.core import ConfigurationError
from scraper.http import BrowserMode, BrowserSessions, Fetcher, Request, Response

URL = "https://example.org/"
SETTINGS = HttpSettings()


@dataclass
class Browser:
    mode: BrowserMode
    name: str = "browser"
    closed: bool = False

    async def fetch(self, request: Request) -> Response:
        return Response(url=request.url, status=200, content=b"ok")

    async def aclose(self) -> None:
        self.closed = True


@dataclass
class Factory:
    opened: list[Browser] = field(default_factory=list)
    proxies: list[str | None] = field(default_factory=list)
    error: ConfigurationError | None = None

    def __call__(self, settings: HttpSettings, proxy: str | None) -> Fetcher:
        if self.error is not None:
            raise self.error
        browser = Browser(mode=BrowserMode.of(settings))
        self.opened.append(browser)
        self.proxies.append(proxy)
        return browser


async def borrow(
    sessions: BrowserSessions,
    factory: Factory,
    *,
    mode: BrowserMode = BrowserMode.HEADLESS,
    proxy: str | None = None,
    hold: float = 0,
) -> Browser:
    async with sessions.use(
        Escalation.BROWSER,
        factory,
        SETTINGS,
        proxy,
        mode,
    ) as lease:
        await asyncio.sleep(hold)
        assert isinstance(lease.fetcher, Browser)
        assert lease.mode is lease.fetcher.mode
        return lease.fetcher


@pytest.mark.asyncio
async def test_concurrent_requests_share_one_browser() -> None:
    sessions = BrowserSessions()
    factory = Factory()

    lent = await asyncio.gather(*(borrow(sessions, factory, hold=0.01) for _ in range(5)))

    [browser] = factory.opened
    assert all(fetcher is browser for fetcher in lent)
    assert browser.mode is BrowserMode.HEADLESS
    assert not browser.closed


@pytest.mark.asyncio
async def test_a_headed_request_upgrades_after_open_pages_finish() -> None:
    sessions = BrowserSessions()
    factory = Factory()
    headless = asyncio.create_task(borrow(sessions, factory, hold=0.02))
    await asyncio.sleep(0)

    headed = await borrow(sessions, factory, mode=BrowserMode.HEADED)
    first = await headless

    assert first.mode is BrowserMode.HEADLESS
    assert first.closed
    assert headed.mode is BrowserMode.HEADED
    assert factory.opened == [first, headed]


@pytest.mark.asyncio
async def test_a_headed_browser_serves_headless_requests() -> None:
    sessions = BrowserSessions()
    factory = Factory()

    headed = await borrow(sessions, factory, mode=BrowserMode.HEADED)
    async with sessions.use(
        Escalation.BROWSER,
        factory,
        SETTINGS,
        None,
        BrowserMode.HEADLESS,
    ) as lease:
        later = lease.fetcher

    assert lease.mode is BrowserMode.HEADED
    assert later is headed
    assert len(factory.opened) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("first", "then", "launches"),
    [
        (BrowserMode.HEADLESS, BrowserMode.HIDDEN, [BrowserMode.HEADLESS, BrowserMode.HIDDEN]),
        (BrowserMode.HIDDEN, BrowserMode.HEADED, [BrowserMode.HIDDEN, BrowserMode.HEADED]),
        (BrowserMode.HIDDEN, BrowserMode.HEADLESS, [BrowserMode.HIDDEN]),
        (BrowserMode.HEADED, BrowserMode.HIDDEN, [BrowserMode.HEADED]),
    ],
)
async def test_a_session_relaunches_only_for_a_later_mode(
    first: BrowserMode,
    then: BrowserMode,
    launches: list[BrowserMode],
) -> None:
    sessions = BrowserSessions()
    factory = Factory()

    await borrow(sessions, factory, mode=first)
    await borrow(sessions, factory, mode=then)

    assert [browser.mode for browser in factory.opened] == launches


@pytest.mark.asyncio
async def test_each_proxy_gets_its_own_browser() -> None:
    sessions = BrowserSessions()
    factory = Factory()

    await borrow(sessions, factory)
    await borrow(sessions, factory, proxy="direct")
    await borrow(sessions, factory, proxy="direct")

    assert factory.proxies == [None, "direct"]


@pytest.mark.asyncio
async def test_launch_settings_get_their_own_browser() -> None:
    sessions = BrowserSessions()
    factory = Factory()
    other = HttpSettings(browser_window_size="1280x720")

    await borrow(sessions, factory)
    async with sessions.use(Escalation.BROWSER, factory, other, None, BrowserMode.HEADLESS):
        pass

    assert len(factory.opened) == 2


@pytest.mark.asyncio
async def test_a_failing_launch_does_not_hold_the_session() -> None:
    sessions = BrowserSessions()
    factory = Factory(error=ConfigurationError("missing"))

    with pytest.raises(ConfigurationError, match="missing"):
        await borrow(sessions, factory)
    factory.error = None
    browser = await borrow(sessions, factory)

    assert factory.opened == [browser]


@pytest.mark.asyncio
async def test_a_browser_that_cannot_run_is_closed_and_replaced() -> None:
    sessions = BrowserSessions()
    factory = Factory()

    with pytest.raises(ConfigurationError):
        async with sessions.use(Escalation.BROWSER, factory, SETTINGS, None, BrowserMode.HEADLESS):
            raise ConfigurationError("not installed")
    replacement = await borrow(sessions, factory)

    first, second = factory.opened
    assert first.closed
    assert second is replacement


@pytest.mark.asyncio
async def test_aclose_closes_every_browser() -> None:
    sessions = BrowserSessions()
    factory = Factory()
    await borrow(sessions, factory)
    await borrow(sessions, factory, proxy="direct")

    await sessions.aclose()

    assert all(browser.closed for browser in factory.opened)


@pytest.mark.asyncio
async def test_a_cancelled_upgrade_does_not_hold_the_session() -> None:
    sessions = BrowserSessions()
    factory = Factory()
    reader = asyncio.create_task(borrow(sessions, factory, hold=0.05))
    await asyncio.sleep(0)
    upgrade = asyncio.create_task(borrow(sessions, factory, mode=BrowserMode.HEADED))
    await asyncio.sleep(0.01)

    upgrade.cancel()
    with pytest.raises(asyncio.CancelledError):
        await upgrade
    later = await asyncio.wait_for(borrow(sessions, factory), timeout=1)

    assert later is await reader


@dataclass
class Stuck(Browser):
    async def aclose(self) -> None:
        await super().aclose()
        raise RuntimeError("stuck")


@dataclass
class StuckFactory(Factory):
    def __call__(self, settings: HttpSettings, proxy: str | None) -> Fetcher:
        browser = Stuck(mode=BrowserMode.of(settings))
        self.opened.append(browser)
        return browser


@pytest.mark.asyncio
async def test_a_broken_browser_that_does_not_close_keeps_its_error_and_wakes_waiters() -> None:
    sessions = BrowserSessions()
    factory = StuckFactory()

    async def fail() -> None:
        async with sessions.use(Escalation.BROWSER, factory, SETTINGS, None, BrowserMode.HEADLESS):
            await asyncio.sleep(0.02)
            raise ConfigurationError("not installed")

    failing = asyncio.create_task(fail())
    await asyncio.sleep(0)
    headed = asyncio.create_task(borrow(sessions, factory, mode=BrowserMode.HEADED))

    with pytest.raises(ConfigurationError, match="not installed"):
        await failing
    await asyncio.wait_for(headed, timeout=1)

    assert [browser.mode for browser in factory.opened] == [
        BrowserMode.HEADLESS,
        BrowserMode.HEADED,
    ]


@pytest.mark.asyncio
async def test_aclose_closes_the_rest_after_a_failure() -> None:
    sessions = BrowserSessions()
    factory = StuckFactory()
    await borrow(sessions, factory)
    await borrow(sessions, factory, proxy="direct")

    with pytest.raises(RuntimeError, match="stuck"):
        await sessions.aclose()

    assert [browser.closed for browser in factory.opened] == [True, True]
