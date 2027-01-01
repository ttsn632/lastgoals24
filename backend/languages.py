"""The languages of the site, one file per language: `frontend/i18n/<code>.json`.

Server and browser share these files. A new language is one more file, nothing else: its
addresses, sitemaps, hreflang links, its entry in the language menu and its match reports
(section `report`) follow from it. What a file leaves out is shown in German.

Placeholders like `{team}` are filled in by `Language.text` here and by `t` in
`frontend/js/i18n.js`.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from datetime import datetime
from functools import lru_cache
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from backend.config import PROJECT_ROOT
from backend.leagues import League
from backend.models import Score

DEFAULT_CODE = "de"
"""Its pages have no language in the address, and it fills the gaps of the others."""

BROWSER_SECTIONS = ("language", "format", "regions", "leagues", "events", "var", "ui")
"""The parts of a file that the scripts need; the rest is only for the server."""

_CODE = re.compile(r"[a-z]{2}")
_TOP_LEAGUE_REGIONS = {"en": "England", "eu": "Europe"}
"""Flags of the top leagues that are no country codes, see `League.flag`."""

Texts = Mapping[str, Any]


@dataclass(frozen=True, eq=False)
class Language:
    """One language: its texts and the addresses of its pages."""

    code: str
    texts: Texts

    def text(self, key: str, /, **values: object) -> str:
        """A text by its path in the file ("page.status.live_minute"), with its values.

        Raises:
            KeyError: if not even the German file has it.
        """
        template = self._find(key)
        if not isinstance(template, str):
            raise KeyError(key)
        return template.format(**values) if values else template

    def _find(self, key: str) -> Any:
        found: Any = self.texts
        for part in key.split("."):
            found = found[part]
        return found

    # --- Addresses ------------------------------------------------------------------

    @property
    def name(self) -> str:
        """In the language itself: "Türkçe"."""
        return self.text("language.name")

    @property
    def home(self) -> str:
        """Path of the start page: "/" or "/en/"."""
        return "/" if self.code == DEFAULT_CODE else f"/{self.code}/"

    @property
    def match_prefix(self) -> str:
        """What the paths of all match pages begin with: "/spiel/" or "/en/match/"."""
        return f"{self.home}{self.text('language.match_path')}/"

    @property
    def og_locale(self) -> str:
        return self.text("language.locale").replace("-", "_")

    # --- Names and formats ------------------------------------------------------------

    def league_name(self, league: League) -> str:
        """The name of the data provider, unless the file has one for the league's id."""
        names: Mapping[str, str] = self.texts["leagues"]
        return names.get(str(league.api_football_id), league.name)

    def country_name(self, league: League) -> str:
        """The league's country; like `countryLabel` in `frontend/js/format.js`."""
        regions: Mapping[str, str] = self.texts["regions"]
        countries: Mapping[str, str] = self.texts["countries"]
        if league.top:  # its own country name is German
            region = _TOP_LEAGUE_REGIONS.get(league.flag, "")
            return regions.get(region) or countries.get(league.flag) or league.country
        return (
            regions.get(league.country)
            or countries.get(league.flag)
            or league.country.replace("-", " ")
            or regions["World"]
        )

    def score(self, score: Score) -> str:
        """E.g. "2:1" or "2-1"."""
        return self.text("format.score", home=score.home, away=score.away)

    def date(self, moment: datetime, site_zone: ZoneInfo) -> str:
        """E.g. "26.12.2026" or "26 December 2026"."""
        return self._moment("format.date", moment, site_zone)

    def date_time(self, moment: datetime, site_zone: ZoneInfo) -> str:
        """E.g. "Samstag, 26.12.2026, 18:30 Uhr"."""
        return self._moment("format.date_time", moment, site_zone)

    def zone(self, site_zone: ZoneInfo) -> ZoneInfo:
        """The time zone most readers of the language live in, else that of the site."""
        name = self.text("format.timezone")
        return ZoneInfo(name) if name else site_zone

    def _moment(self, key: str, moment: datetime, site_zone: ZoneInfo) -> str:
        local = moment.astimezone(self.zone(site_zone))
        return self.text(
            key,
            weekday=self.texts["format"]["weekdays"][local.weekday()],
            month=self.texts["format"]["months"][local.month - 1],
            day=local.day,
            dd=f"{local:%d}",
            mm=f"{local:%m}",
            year=local.year,
            hh=f"{local:%H}",
            min=f"{local:%M}",
            zone=local.tzname() or "",
        )

    def browser_texts(self) -> dict[str, Any]:
        """What `frontend/js/i18n.js` needs, with the structure of the file."""
        return {section: self.texts[section] for section in BROWSER_SECTIONS}


class Languages(Mapping[str, Language]):
    """All languages by code, German first, then by code."""

    def __init__(self, texts: Mapping[str, Texts]) -> None:
        german = texts[DEFAULT_CODE]
        codes = sorted(texts, key=lambda code: (code != DEFAULT_CODE, code))
        self._languages = {code: Language(code, _merged(german, texts[code])) for code in codes}

    def __getitem__(self, code: str) -> Language:
        return self._languages[code]

    def __iter__(self) -> Iterator[str]:
        return iter(self._languages)

    def __len__(self) -> int:
        return len(self._languages)

    @property
    def default(self) -> Language:
        return self._languages[DEFAULT_CODE]

    def is_page(self, path: str) -> bool:
        """Is this the path of a start page or a match page, in any language?"""
        return any(
            path == language.home or path.startswith(language.match_prefix)
            for language in self.values()
        )


def _merged(german: Texts, texts: Texts) -> dict[str, Any]:
    """`texts`, with the German ones where something is missing."""
    merged = dict(german)
    for key, value in texts.items():
        known = german.get(key)
        merged[key] = (
            _merged(known, value)
            if isinstance(known, Mapping) and isinstance(value, Mapping)
            else value
        )
    return merged


@lru_cache(maxsize=8)
def load_languages(directory: Path) -> Languages:
    """Read every `<code>.json` in a folder, once per process.

    Raises:
        ValueError: if a file is no JSON, or is not named after the code in it.
    """
    texts: dict[str, Texts] = {}
    for path in directory.glob("*.json"):
        content = json.loads(path.read_text(encoding="utf-8"))
        code = content.get("language", {}).get("code")
        if code != path.stem or not _CODE.fullmatch(code):
            raise ValueError(f"{path}: the code of the language must be the name of the file")
        texts[code] = content
    return Languages(texts)


def site_languages() -> Languages:
    """The languages in the repository."""
    return load_languages(PROJECT_ROOT / "frontend" / "i18n")
