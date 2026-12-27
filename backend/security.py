"""The Content-Security-Policy of all pages."""

from __future__ import annotations

import base64
import hashlib

from backend.providers.api_football import LOGO_HOSTS


def content_security_policy(*, allow_team_logos: bool, inline_style: str = "") -> str:
    """The page's CSP. Crests and league logos may come from API-Football's image host only.

    Args:
        inline_style: Content of the one `<style>` element the page may have, allowed by hash.
    """
    img_src = "'self' data:"
    if allow_team_logos:
        img_src += "".join(f" https://{host}" for host in sorted(LOGO_HOSTS))
    style_src = "'self'"
    if inline_style:
        digest = base64.b64encode(hashlib.sha256(inline_style.encode()).digest()).decode()
        style_src += f" 'sha256-{digest}'"
    return (
        f"default-src 'self'; script-src 'self'; style-src {style_src}; img-src {img_src}; "
        "connect-src 'self'; font-src 'self'; base-uri 'none'; form-action 'none'; "
        "frame-ancestors 'none'; object-src 'none'"
    )
