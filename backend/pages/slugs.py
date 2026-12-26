"""Addresses of the match pages: `dortmund-leipzig-2026-12-26`. Pure functions.

The frontend shortens names too (`frontend/js/names.js`), but to fit a phone row
("Man Utd"). Here the short form is what people type into a search engine.
"""

from __future__ import annotations

import re
import unicodedata
from datetime import date

_LETTERS = str.maketrans(
    {
        "ä": "ae",
        "ö": "oe",
        "ü": "ue",
        "ß": "ss",
        "æ": "ae",
        "œ": "oe",
        "ø": "o",
        "å": "a",
        "ł": "l",
        "đ": "d",
        "ð": "d",
        "þ": "th",
        "ı": "i",
        "ə": "e",
    }
)
"""Letters that Unicode does not take apart, and the German spelling of umlauts."""

_AFFIXES = frozenset(
    (
        "FC",
        "SC",
        "SV",
        "AC",
        "AS",
        "CF",
        "SSC",
        "VfB",
        "VfL",
        "AFC",
        "FSV",
        "TSG",
        "TSV",
        "SpVgg",
        "RC",
        "RB",
        "OGC",
        "LOSC",
        "AJ",
        "FK",
        "BSC",
        "Calcio",
        "e.V.",
        "1.",
    )
)
_YEAR = re.compile(r"1[89]\d\d|20\d\d|\d\d")
_LINK_WORD = re.compile(r"(?:de|del|do|da|di)", re.IGNORECASE)
""" "12 de Octubre": the word before belongs to the name."""
_TOWN_ADJECTIVE = re.compile(r"[A-ZÄÖÜ][a-zäöüß]+er")
""" "Hamburger SV": "Hamburger" alone is no name."""
_SQUAD = re.compile(r"(?:\s+(?:II|III|B|W|U-?\d{2}))+$")
"""Another team of the same club; always stays."""

_KNOWN = {
    "bayern-muenchen": "Bayern",
    "bayern-munich": "Bayern",
    "borussia-dortmund": "Dortmund",
    "borussia-moenchengladbach": "Mönchengladbach",
    "bayer-leverkusen": "Leverkusen",
    "eintracht-frankfurt": "Frankfurt",
    "eintracht-braunschweig": "Braunschweig",
    "fortuna-duesseldorf": "Düsseldorf",
    "arminia-bielefeld": "Bielefeld",
    "greuther-fuerth": "Fürth",
    "dynamo-dresden": "Dresden",
    "preussen-muenster": "Münster",
    # Too little or the wrong club would be left of these.
    "tsv-1860-muenchen": "1860 München",
    "1860-muenchen": "1860 München",
    "fsv-frankfurt": "FSV Frankfurt",
}
"""Short names by slug, of the full name or of the name without affixes."""


def slugify(text: str) -> str:
    """Lower-case ASCII words joined by "-": "1. FC Köln" -> "1-fc-koeln"."""
    text = unicodedata.normalize("NFC", text).lower().translate(_LETTERS)
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return "-".join(re.findall(r"[a-z0-9]+", text.replace("'", "")))


def short_name(name: str) -> str:
    """A team name without club affixes and founding years: "RB Leipzig" -> "Leipzig"."""
    full = " ".join(name.split())
    squad = match.group() if (match := _SQUAD.search(full)) else ""
    base = full.removesuffix(squad)
    if known := _KNOWN.get(slugify(base)):
        return known + squad
    words = re.sub(r"^1\.(?=\S)", "1. ", base).split()
    kept = [
        word
        for word, following in zip(words, [*words[1:], ""], strict=True)
        if not (word in _AFFIXES or _YEAR.fullmatch(word)) or _LINK_WORD.fullmatch(following)
    ]
    rest = " ".join(kept)
    if not re.search(r"[^\W\d_]{3}", rest):
        return full  # "FC 08"
    if len(kept) == 1 and len(words) > 1 and words[0] == rest and _TOWN_ADJECTIVE.fullmatch(rest):
        return full
    return _KNOWN.get(slugify(rest), rest) + squad


def short_names(home: str, away: str) -> tuple[str, str]:
    """Short names of both teams; the full ones if the short ones would be the same."""
    short = short_name(home), short_name(away)
    return (home, away) if slugify(short[0]) == slugify(short[1]) else short


def match_slug(home: str, away: str, day: date) -> str:
    """The address of a match, from its teams and its local date."""
    first, second = short_names(home, away)
    return f"{slugify(first) or 'heim'}-{slugify(second) or 'gast'}-{day.isoformat()}"
