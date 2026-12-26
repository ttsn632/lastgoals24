"""The login link of the mails and what makes it open the app.

`https://<site>/app/login?token=<token>` is a Universal Link (iOS) and App Link (Android):
with the app installed, the phone hands it to the app and nothing is requested here. Both
systems check on their own that site and app belong together, with the two files below
`/.well-known/`. Without the app the browser gets a short page instead.
"""

from __future__ import annotations

import logging
import re
from typing import Annotated, Any

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import HTMLResponse, JSONResponse

from backend.config import Settings

APP_ID = "com.lastgoals24.app"
"""Bundle id on iOS and package name on Android."""
LOGIN_PATH = "/app/login"

_TOKEN = re.compile(r"[A-Za-z0-9_-]{20,100}")
_PAGE_HEADERS = {
    # The page is complete in itself: no scripts, nothing is loaded.
    "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; "
    "base-uri 'none'; form-action 'none'; frame-ancestors 'none'",
    "Cache-Control": "no-store",
    "X-Robots-Tag": "noindex",
}
_PAGE = """<!DOCTYPE html>
<html lang="de">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="color-scheme" content="light dark">
<title>Anmelden – Lastgoals24</title>
<style>
body { margin: 0; padding: 48px 20px; font: 16px/1.5 system-ui, sans-serif; }
main { max-width: 420px; margin: 0 auto; }
h1 { font-size: 22px; }
code { display: block; padding: 12px; border: 1px solid #8888; border-radius: 10px;
  overflow-wrap: anywhere; user-select: all; -webkit-user-select: all; }
</style>
</head>
<body>
<main>
<h1>Bitte in der App öffnen</h1>
<p>Öffne die E-Mail auf dem Handy, auf dem die Lastgoals24-App installiert ist, und tippe dort
auf den Link.</p>
%s</main>
</body>
</html>
"""
_CODE = """<p>Klappt das nicht? Dann kopiere diesen Code und füge ihn in der App ein. Er gilt nur
kurz und nur einmal. Gib ihn niemandem weiter.</p>
<code>%s</code>
"""


def login_link(settings: Settings, token: str) -> str:
    return f"{settings.public_base_url.rstrip('/')}{LOGIN_PATH}?token={token}"


def link_router(settings: Settings) -> APIRouter:
    """The page behind the link and the files that tie the site to the app."""
    router = APIRouter(include_in_schema=False)

    @router.get(LOGIN_PATH)
    async def login_page(token: Annotated[str, Query()] = "") -> HTMLResponse:
        """Shown without the app. Does not use up the token, so mail scanners do no harm."""
        code = _CODE % token if _TOKEN.fullmatch(token) else ""
        return HTMLResponse(_PAGE % code, headers=_PAGE_HEADERS)

    @router.get("/.well-known/apple-app-site-association")
    async def apple() -> JSONResponse:
        if not settings.app_apple_team_id:
            raise HTTPException(404, "Not found")
        app = f"{settings.app_apple_team_id}.{APP_ID}"
        details = [{"appIDs": [app], "components": [{"/": LOGIN_PATH}]}]
        return JSONResponse({"applinks": {"details": details}})

    @router.get("/.well-known/assetlinks.json")
    async def android() -> JSONResponse:
        prints = [p.strip() for p in settings.app_android_cert_sha256.split(",") if p.strip()]
        if not prints:
            raise HTTPException(404, "Not found")
        target = {"namespace": "android_app", "package_name": APP_ID}
        return JSONResponse(
            [
                {
                    "relation": ["delegate_permission/common.handle_all_urls"],
                    "target": target | {"sha256_cert_fingerprints": prints},
                }
            ]
        )

    return router


class HideLoginTokens(logging.Filter):
    """Keeps login tokens out of uvicorn's access log, which prints whole URLs."""

    def filter(self, record: logging.LogRecord) -> bool:
        args: Any = record.args
        if isinstance(args, tuple):
            record.args = tuple(
                f"{LOGIN_PATH}?…" if isinstance(a, str) and a.startswith(f"{LOGIN_PATH}?") else a
                for a in args
            )
        return True
