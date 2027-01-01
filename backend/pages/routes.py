"""HTTP endpoints of the start pages, the match pages, robots.txt and the sitemaps."""

from __future__ import annotations

import hashlib

from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.responses import HTMLResponse, PlainTextResponse, RedirectResponse

from backend.languages import Language
from backend.pages.render import Page
from backend.pages.service import MatchPages, Moved
from backend.pages.sitemap import day_sitemap_name
from backend.tv_rights import visitor_country

READ = ["GET", "HEAD"]


def create_router(pages: MatchPages) -> APIRouter:
    """The endpoints; they must be registered before the static files."""
    router = APIRouter(include_in_schema=False)

    for language in pages.languages.values():
        _add_language(router, pages, language)

    @router.api_route("/robots.txt", methods=READ)
    async def robots() -> Response:
        return PlainTextResponse(pages.robots_txt())

    @router.api_route("/sitemap.xml", methods=READ)
    async def sitemap_index() -> Response:
        return _xml(pages.sitemap_index())

    @router.api_route("/sitemap-start.xml", methods=READ)
    async def start_sitemap() -> Response:
        return _xml(pages.start_sitemap())

    return router


def _add_language(router: APIRouter, pages: MatchPages, language: Language) -> None:
    """The start page, the match pages and the sitemaps of one language."""

    @router.api_route(language.home, methods=READ)
    async def start_page(request: Request) -> Response:
        return _html(pages.start_page(language), request)

    if language.home != "/":

        @router.api_route(language.home.rstrip("/"), methods=READ)
        async def without_slash(request: Request) -> Response:
            query = f"?{request.url.query}" if request.url.query else ""
            return RedirectResponse(language.home + query, status_code=301)

    @router.api_route(f"{language.match_prefix}{{address}}", methods=READ)
    async def match_page(address: str, request: Request) -> Response:
        found = pages.page(language, address, visitor_country(request.headers))
        if isinstance(found, Moved):
            return RedirectResponse(language.match_prefix + found.slug, status_code=301)
        if found is None:
            return _html(pages.not_found(language), request, status_code=404)
        return _html(found, request)

    @router.api_route(f"/sitemap-{day_sitemap_name(language)}-{{day}}.xml", methods=READ)
    async def day_sitemap(day: str) -> Response:
        text = pages.day_sitemap(language, day)
        if text is None:
            raise HTTPException(status_code=404, detail="Not found")
        return _xml(text)


def _html(page: Page, request: Request, status_code: int = 200) -> Response:
    etag = f'"{hashlib.sha256(page.html.encode()).hexdigest()[:32]}"'
    headers = {"ETag": etag, "Content-Security-Policy": page.csp}
    known = request.headers.get("if-none-match", "")
    if status_code == 200 and etag in (tag.strip().removeprefix("W/") for tag in known.split(",")):
        return Response(status_code=304, headers=headers)
    return HTMLResponse(page.html, status_code, headers)


def _xml(text: str) -> Response:
    return Response(text, media_type="application/xml")
