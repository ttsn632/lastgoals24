"""Pages for search engines: one lasting, server-rendered page per match, in every language,
and the start pages.

* `slugs.py`, `lifecycle.py`, `texts.py`, `links.py`: pure functions. Address of a page, which
  pages search engines may list and when a match is looked at again, wording, links to the
  other languages.
* `start.py`: the start page, made from `frontend/index.html`.
* `archive.py`: SQLite, the only place with SQL. Keeps every match for good.
* `render.py`, `templates/`: the HTML pages.
* `sitemap.py`: robots.txt and the sitemaps.
* `report.py`: short match reports by Claude in every language; only imported with an
  `ANTHROPIC_API_KEY` and real match data.
  `report_facts.py`: what it is told, and the check of what it wrote.
* `service.py`: feeds the archive (live data, previews, rechecks, reports).
* `routes.py`: the HTTP endpoints.
"""
