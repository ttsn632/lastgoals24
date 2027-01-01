"""The start page in every language, made from `frontend/index.html`. Pure functions.

The file is a complete German page, so that the folder also works on a plain web server.
Attributes in it name the texts to replace (paths in `frontend/i18n/<code>.json`):

* `data-i18n="index.leagues"`: the text right after the tag.
* `data-i18n-title="index.home"`: the attribute `title`; likewise for any other attribute.

Comments mark the rest: `lg24:head` and `lg24:languages` are replaced by links and data,
`lg24:german` ... `/lg24:german` is only for the German page, and what stands inside of a
comment `lg24:translated` is only for the others.
"""

from __future__ import annotations

import json
import re
from html import escape

from markupsafe import Markup

from backend.languages import DEFAULT_CODE, Language, Languages
from backend.pages.links import alternates, language_menu, start_path

_TRANSLATED_ONLY = re.compile(r"<!-- lg24:translated\n(.*?)-->", re.S)
_GERMAN_ONLY = re.compile(r"<!-- lg24:german -->(.*?)<!-- /lg24:german -->", re.S)
_MARKED_TAG = re.compile(r"(<[a-z][^<>]*? data-i18n[^<>]*>)([^<]*)")
_MARK = re.compile(r' data-i18n(?:-([a-z-]+))?="([^"]+)"')


def render_start_page(
    template: str, languages: Languages, language: Language, *, site_url: str, tv_season: str
) -> str:
    """The HTML of the start page, `template` being the content of `index.html`."""
    german = language.code == DEFAULT_CODE
    html = _TRANSLATED_ONLY.sub("" if german else r"\1", template)
    html = _GERMAN_ONLY.sub(r"\1" if german else "", html)

    def translated(match: re.Match[str]) -> str:
        return _translated(language, match[1], match[2], tv_season)

    html = _MARKED_TAG.sub(translated, html)
    html = html.replace('<html lang="de"', f'<html lang="{language.code}"', 1)
    html = html.replace('class="logo" href="/"', f'class="logo" href="{language.home}"', 1)
    html = html.replace("<!-- lg24:head -->", _head(languages, language, site_url), 1)
    menu = language_menu(languages, language, start_path)
    return html.replace("<!-- lg24:languages -->", menu, 1)


def _translated(language: Language, tag: str, text: str, tv_season: str) -> str:
    for attribute, key in _MARK.findall(tag):
        new = escape(language.text(key).replace("{season}", tv_season))
        if attribute:
            before, found, rest = tag.partition(f' {attribute}="')
            if not found:
                raise ValueError(f"index.html: no attribute {attribute} in {tag}")
            tag = f'{before}{found}{new}"{rest.partition(chr(34))[2]}'
        else:
            after = text[len(text.rstrip()) :]  # the space before a counter stays
            text = new + after
    return _MARK.sub("", tag) + text


def _head(languages: Languages, language: Language, site_url: str) -> str:
    # "<" would end the script element early.
    texts = json.dumps(language.browser_texts(), ensure_ascii=False, separators=(",", ":"))
    data = Markup(texts.replace("<", "\\u003c"))
    return (
        f'<link rel="canonical" href="{escape(site_url + language.home)}">\n'
        f"  {alternates(languages, site_url, start_path)}\n"
        f'  <script type="application/json" id="lg24-texts">{data}</script>'
    )
