import pytest

from scraper import DISTRIBUTION, package_version
from scraper.http import BROWSERS, CHROME, api_headers, browser_headers, profiles


def test_api_headers_identify_webscraper_template_honestly() -> None:
    headers = api_headers("https://example.org/contact")

    assert headers["user-agent"] == (
        f"{DISTRIBUTION}/{package_version()} (+https://example.org/contact)"
    )
    assert headers["accept"] == "application/json"


@pytest.mark.parametrize("identity", BROWSERS)
def test_browser_headers_match_their_browser(identity: profiles.BrowserIdentity) -> None:
    headers = browser_headers(identity)

    assert headers["user-agent"] == identity.user_agent
    assert identity.name.capitalize() in identity.user_agent
    assert "scraper" not in identity.user_agent
    assert ("sec-ch-ua" in headers) is (identity is CHROME)
    assert all(name == name.lower() for name in headers)
