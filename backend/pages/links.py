"""Links between the language versions of a page. Pure functions.

Every page names all its versions twice: for search engines in the head (`alternates`), for
visitors in the language menu (`language_menu`). `frontend/js/language.js` reads the menu too.
"""

from __future__ import annotations

from collections.abc import Callable

from markupsafe import Markup

from backend.languages import Language, Languages

PathOf = Callable[[Language], str]
"""The path of a page in a language."""


def start_path(language: Language) -> str:
    return language.home


def match_path(slug: str) -> PathOf:
    """The same address in every language, below the folder of the language."""
    return lambda language: f"{language.match_prefix}{slug}"


def alternates(languages: Languages, site_url: str, path_of: PathOf) -> Markup:
    """The hreflang links. German is for everyone whose language is missing."""
    link = Markup('<link rel="alternate" hreflang="{}" href="{}">')
    links = [link.format(code, site_url + path_of(lang)) for code, lang in languages.items()]
    links.append(link.format("x-default", site_url + path_of(languages.default)))
    return Markup("\n  ").join(links)


def language_menu(languages: Languages, current: Language, path_of: PathOf) -> Markup:
    """Plain links, so the menu works without scripts."""
    items = Markup("").join(
        Markup(
            '<li><a href="{path}" hreflang="{code}" lang="{code}"{here} data-text="{text}"'
            ' data-accept="{accept}" data-dismiss="{dismiss}">{name}</a></li>'
        ).format(
            path=path_of(language),
            code=language.code,
            here=Markup(' aria-current="true"') if language is current else "",
            text=language.text("suggestion.text"),
            accept=language.text("suggestion.accept"),
            dismiss=language.text("suggestion.dismiss"),
            name=language.name,
        )
        for language in languages.values()
    )
    label = current.text("index.language", name=current.name)
    return Markup(
        '<details class="lang-menu" id="lang-menu">'
        '<summary class="tool-btn" aria-label="{label}" title="{label}">{code}</summary>'
        "<ul>{items}</ul></details>"
    ).format(label=label, code=current.code.upper(), items=items)
