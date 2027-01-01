"""robots.txt and the sitemaps. Pure functions.

`/sitemap.xml` is an index of one sitemap per match day and language, so search engines only
load the days that changed. The pages themselves name their other languages (hreflang). All
are made from the archive on request; `service.py` keeps the index for a few minutes.
"""

from __future__ import annotations

from collections.abc import Iterable
from xml.sax.saxutils import escape

from backend.languages import DEFAULT_CODE, Language, Languages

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


def day_sitemap_name(language: Language) -> str:
    """What the sitemaps of a language are called: "spiele" for German, else its code."""
    return "spiele" if language.code == DEFAULT_CODE else language.code


def sitemap_index(site_url: str, languages: Languages, days: Iterable[tuple[str, str]]) -> str:
    """The index: the sitemap of the start pages and one per day (day, last change) and language."""
    entries = [_entry("sitemap", f"{site_url}/sitemap-start.xml")]
    entries += [
        _entry("sitemap", f"{site_url}/sitemap-{day_sitemap_name(language)}-{day}.xml", changed)
        for day, changed in days
        for language in languages.values()
    ]
    return f"{_XML}<sitemapindex {_NAMESPACE}>\n{''.join(entries)}</sitemapindex>\n"


def start_sitemap(site_url: str, languages: Languages) -> str:
    return _urlset([_entry("url", site_url + language.home) for language in languages.values()])


def day_sitemap(site_url: str, language: Language, pages: Iterable[tuple[str, str]]) -> str:
    """The match pages of one day (address, last change) in one language."""
    prefix = site_url + language.match_prefix
    return _urlset([_entry("url", prefix + slug, changed) for slug, changed in pages])


def _urlset(entries: list[str]) -> str:
    return f"{_XML}<urlset {_NAMESPACE}>\n{''.join(entries)}</urlset>\n"


def _entry(tag: str, location: str, changed: str | None = None) -> str:
    lastmod = f"<lastmod>{changed}</lastmod>" if changed else ""
    return f"<{tag}><loc>{escape(location)}</loc>{lastmod}</{tag}>\n"
