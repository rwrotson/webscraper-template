"""Turn pages saved from a browser into test fixtures.

Save a page from Chrome's or Firefox's view-source tab (the parsers see the page as the
browser received it, not as its scripts rewrote it), then run this script on the saved
file. The fixture keeps the page's canonical link, its Open Graph tags, and the parts
the source's parser reads; every other element is dropped.
"""

import argparse
import re
import sys
from pathlib import Path

from selectolax.lexbor import LexborHTMLParser

FIXTURES = Path(__file__).resolve().parent.parent / "tests" / "fixtures"

# Page parts each source's parser reads; everything else is dropped. The quotes parser
# reads the quote blocks of a listing and the author details of an author's page; the
# books parser reads the product pods of a catalogue page and, on a detail page, the main
# section, the data table, and the description under its header.
KEPT_BLOCKS = {
    "books": (
        "article.product_pod",
        "div.product_main",
        "table.table-striped",
        "#product_description",
        "#product_description ~ p",
    ),
    "quotes": ("div.quote", "div.author-details"),
}

# Markup that parsers never read and that may carry session data.
REMOVED = "script, style, svg, form, iframe, noscript, template"

SECRETS = re.compile(r"access_token|Bearer |sessionid|csrf", re.IGNORECASE)


def page_source(text: str) -> str:
    """The page's HTML, also from a page saved from Chrome's or Firefox's view-source tab."""
    document = LexborHTMLParser(text)
    chrome = document.css("td.line-content")
    if chrome:
        return "\n".join(line.text(deep=True) for line in chrome)
    firefox = document.css('body#viewsource > span[id^="line"]')
    if firefox:
        return "".join(line.text(deep=True) for line in firefox)
    return text


def source_fixture(source: str, page: str) -> str:
    """A page holding the canonical link, Open Graph tags, and the blocks the parser reads."""
    document = LexborHTMLParser(page)
    head = [
        node.html or "" for node in document.css('link[rel="canonical"], meta[property^="og:"]')
    ]
    blocks = [node for selector in KEPT_BLOCKS[source] for node in document.css(selector)]
    if not blocks:
        raise ValueError(f"no {', '.join(KEPT_BLOCKS[source])} on the page")
    for block in blocks:
        for node in block.css(REMOVED):
            node.decompose()
    body = "\n".join(re.sub(r"\s*\n\s*", "\n", block.html or "") for block in blocks)
    return "<html><head>\n" + "\n".join(head) + f"\n</head><body>\n{body}\n</body></html>\n"


def fixture(text: str, source: str) -> str:
    """Turn a saved page into a fixture, refusing one that still holds session data."""
    result = source_fixture(source, page_source(text))
    if SECRETS.search(result):
        raise ValueError("session data is left in the page")
    return result


def main() -> None:
    """Turn pages saved from a browser into test fixtures."""
    parser = argparse.ArgumentParser(description=main.__doc__)
    parser.add_argument("pages", nargs="+", type=Path, help="saved .html pages")
    parser.add_argument("--source", required=True, choices=sorted(KEPT_BLOCKS))
    parser.add_argument("--name", action="append", default=[], help="fixture name per page")
    args = parser.parse_args()
    if args.name and len(args.name) != len(args.pages):
        parser.error("give one --name per page, or none")

    target_dir = FIXTURES / args.source / "pages"
    target_dir.mkdir(parents=True, exist_ok=True)
    names = args.name or [page.stem for page in args.pages]
    for page, name in zip(args.pages, names, strict=True):
        target = target_dir / f"{name}.html"
        target.write_text(fixture(page.read_text("utf-8"), args.source))
        sys.stdout.write(f"{page.name} -> {target.relative_to(FIXTURES.parent.parent)}\n")


if __name__ == "__main__":
    main()
