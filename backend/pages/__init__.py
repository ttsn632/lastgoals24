"""Match pages for search engines: one lasting, server-rendered page per match.

* `slugs.py`, `lifecycle.py`, `texts.py`, `countries.py`: pure functions and data. Address of
  a page, which pages search engines may list and when a match is looked at again, German
  wording.
* `archive.py`: SQLite, the only place with SQL. Keeps every match for good.
* `render.py`, `templates/`: the HTML pages.
* `sitemap.py`: robots.txt and the sitemaps.
* `report.py`: short match reports by Claude; only imported with an `ANTHROPIC_API_KEY`
  and real match data.
  `report_facts.py`: what it is told, and the check of what it wrote.
* `service.py`: feeds the archive (live data, previews, rechecks, reports).
* `routes.py`: the HTTP endpoints.
"""
