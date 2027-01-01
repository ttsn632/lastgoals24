"""HTTP endpoints of the match pages, robots.txt and the sitemaps."""

from __future__ import annotations

import hashlib

from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.responses import HTMLResponse, PlainTextResponse, RedirectResponse

from backend.pages.render import Page
from backend.pages.service import MatchPages, Moved
from backend.tv_rights import visitor_country

READ = ["GET", "HEAD"]


def create_router(pages: MatchPages) -> APIRouter:
    """The endpoints; they must be registered before the static files."""
    router = APIRouter(include_in_schema=False)

    @router.api_route("/spiel/{address}", methods=READ)
    async def match_page(address: str, request: Request) -> Response:
        found = pages.page(address, visitor_country(request.headers))
        if isinstance(found, Moved):
            return RedirectResponse(f"/spiel/{found.slug}", status_code=301)
        if found is None:
            return _html(pages.not_found(), request, status_code=404)
        return _html(found, request)

    @router.api_route("/robots.txt", methods=READ)
    async def robots() -> Response:
        return PlainTextResponse(pages.robots_txt())

    @router.api_route("/sitemap.xml", methods=READ)
    async def sitemap_index() -> Response:
        return _xml(pages.sitemap_index())

    @router.api_route("/sitemap-start.xml", methods=READ)
    async def start_sitemap() -> Response:
        return _xml(pages.start_sitemap())

    @router.api_route("/sitemap-spiele-{day}.xml", methods=READ)
    async def day_sitemap(day: str) -> Response:
        text = pages.day_sitemap(day)
        if text is None:
            raise HTTPException(status_code=404, detail="Not found")
        return _xml(text)

    return router


def _html(page: Page, request: Request, status_code: int = 200) -> Response:
    etag = f'"{hashlib.sha256(page.html.encode()).hexdigest()[:32]}"'
    headers = {"ETag": etag, "Content-Security-Policy": page.csp}
    known = request.headers.get("if-none-match", "")
    if status_code == 200 and etag in (tag.strip().removeprefix("W/") for tag in known.split(",")):
        return Response(status_code=304, headers=headers)
    return HTMLResponse(page.html, status_code, headers)


def _xml(text: str) -> Response:
    return Response(text, media_type="application/xml")
