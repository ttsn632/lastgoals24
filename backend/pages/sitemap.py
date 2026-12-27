"""robots.txt and the sitemaps. Pure functions.

`/sitemap.xml` is an index of one sitemap per match day, so search engines only load the
days that changed. All are made from the archive on request; `service.py` keeps the index
for a few minutes.
"""

from __future__ import annotations

from collections.abc import Iterable
from xml.sax.saxutils import escape

_XML = '<?xml version="1.0" encoding="UTF-8"?>\n'
_NAMESPACE = 'xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"'


def robots_txt(site_url: str) -> str:
    """The match data stay allowed: Google needs them to render the live list."""
    return (
        "User-agent: *\n"
        "Disallow: /api/app/\n"
        "Disallow: /api/stream\n"
        "Disallow: /app/\n"
        "\n"
        f"Sitemap: {site_url}/sitemap.xml\n"
    )


def sitemap_index(site_url: str, days: Iterable[tuple[str, str]]) -> str:
    """The index: the start page's sitemap and one per day (day, last change)."""
    entries = [_entry("sitemap", f"{site_url}/sitemap-start.xml")]
    entries += [
        _entry("sitemap", f"{site_url}/sitemap-spiele-{day}.xml", changed) for day, changed in days
    ]
    return f"{_XML}<sitemapindex {_NAMESPACE}>\n{''.join(entries)}</sitemapindex>\n"


def start_sitemap(site_url: str) -> str:
    return _urlset([_entry("url", f"{site_url}/")])


def day_sitemap(site_url: str, pages: Iterable[tuple[str, str]]) -> str:
    """The match pages of one day (address, last change)."""
    return _urlset([_entry("url", f"{site_url}/spiel/{slug}", changed) for slug, changed in pages])


def _urlset(entries: list[str]) -> str:
    return f"{_XML}<urlset {_NAMESPACE}>\n{''.join(entries)}</urlset>\n"


def _entry(tag: str, location: str, changed: str | None = None) -> str:
    lastmod = f"<lastmod>{changed}</lastmod>" if changed else ""
    return f"<{tag}><loc>{escape(location)}</loc>{lastmod}</{tag}>\n"
