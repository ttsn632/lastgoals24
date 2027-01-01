"""Which TV channels and streaming services carry a match, by league and country.

The source is a researched table of broadcast rights for one season
(`backend/data/tv_rights_<season>.json`), not data per match: a line names who has rights
to the league in the visitor's country, and not every channel shows every match. Entries
with low confidence ("niedrig") stay in the file, but are never shown.

All lines are made once at the start, so a request only looks them up and needs no call
to the data provider.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict

from backend.models import Match, MatchStatus

CURRENT_TABLE = Path(__file__).parent / "data" / "tv_rights_2026_27.json"

DEFAULT_COUNTRY = "DE"
COUNTRIES: dict[str, str] = {
    "DE": "in Deutschland",
    "AT": "in Österreich",
    "CH": "in der Schweiz",
    "TR": "in der Türkei",
    "GB": "im Vereinigten Königreich",
}
"""The countries the table covers, as they stand in a sentence."""

LEAGUE_IDS: dict[str, tuple[int, ...]] = {
    "Bundesliga": (78,),
    "2. Bundesliga": (79,),
    "3. Liga": (80,),
    "DFB-Pokal": (81,),
    "Champions League": (2,),
    "Europa League": (3,),
    "Conference League": (848,),
    "Premier League": (39,),
    "FA Cup": (45,),
    "La Liga": (140,),
    "Serie A": (135,),
    "Ligue 1": (61,),
    "Süper Lig (Türkei)": (203,),
    "Eredivisie": (88,),
    "Österreichische Bundesliga": (218,),
    "Schweizer Super League": (207,),
    "Primeira Liga": (94,),
    "Belgische Pro League": (144,),
    "Scottish Premiership": (179,),
    "MLS": (253,),
    "Saudi Pro League": (307,),
    # Nations League and World Cup qualifiers in Europe.
    "Nations League / WM-Qualifikation": (5, 32),
}
"""League name in the table -> league ids of API-Football."""

_FREE_TV_LABELS = {
    "all": "Free-TV",
    "some": "teils Free-TV",
    "final": "Finale im Free-TV",
}
_UNKNOWN_COUNTRIES = ("", "XX", "T1")
"""`CF-IPCountry` without a country: header missing, location unknown, Tor."""
_NOT_PLAYED = (MatchStatus.POSTPONED, MatchStatus.CANCELLED)


class TvEntry(BaseModel):
    """The rights to one league in one country."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    league: str
    country: Literal["DE", "AT", "CH", "TR", "GB"]
    confidence: Literal["hoch", "mittel", "niedrig"]
    subscription: tuple[str, ...]
    """Channels and streaming services that cost money."""
    free_tv: tuple[str, ...]
    free_tv_scope: Literal["all", "some", "final"] = "all"
    """How much of the league the free channels show."""
    only_team: str | None = None
    """The rights only cover matches of this team (its name at API-Football)."""
    note: str
    sources: tuple[str, ...]


class TvTable(BaseModel):
    """The file with the rights of one season."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    season: str
    valid_from: date
    valid_until: date
    """Last day of the season. Later matches show no channels until there is a new table."""
    entries: tuple[TvEntry, ...]


class TvLine(BaseModel):
    """The channels of a league, ready to show."""

    model_config = ConfigDict(frozen=True)

    text: str
    only_team: str | None = None
    """Show the line only for matches of this team."""


class TvGuide(BaseModel):
    """The channels in one country."""

    model_config = ConfigDict(frozen=True)

    country: str
    note: str
    """What the lines mean, for the places with room for a sentence."""
    leagues: dict[int, TvLine]
    """League id of API-Football -> channels. Leagues without reliable data are missing."""


@dataclass(frozen=True)
class TvRights:
    """The table of a season, prepared per country."""

    season: str
    valid_from: date
    valid_until: date
    guides: Mapping[str, TvGuide]

    def guide(self, country: str, day: date) -> TvGuide:
        """The channels in `country`; without any league outside of the season."""
        guide = self.guides[country]
        if self.valid_from <= day <= self.valid_until:
            return guide
        return guide.model_copy(update={"leagues": {}})

    def line(self, country: str, day: date, league_id: int | None, match: Match) -> str:
        """The channels of one match ("" when unknown); like `tvLine` in frontend/js/tv.js."""
        line = self.guide(country, day).leagues.get(league_id) if league_id is not None else None
        if line is None or match.status in _NOT_PLAYED:
            return ""
        if line.only_team and line.only_team not in (match.home.name, match.away.name):
            return ""
        return line.text


def prepare(table: TvTable) -> TvRights:
    """Make the lines of every country.

    Raises:
        KeyError: if the table has a league without an id in `LEAGUE_IDS`.
    """
    leagues: dict[str, dict[int, TvLine]] = {country: {} for country in COUNTRIES}
    for entry in table.entries:
        ids = LEAGUE_IDS[entry.league]
        text = _text(entry)
        if entry.confidence == "niedrig" or not text:
            continue
        for league_id in ids:
            leagues[entry.country][league_id] = TvLine(text=text, only_team=entry.only_team)
    return TvRights(
        season=table.season,
        valid_from=table.valid_from,
        valid_until=table.valid_until,
        guides={
            country: TvGuide(
                country=country,
                note=f"TV-Rechte der Liga {where}. Nicht jeder Sender zeigt jedes Spiel.",
                leagues=leagues[country],
            )
            for country, where in COUNTRIES.items()
        },
    )


@lru_cache(maxsize=1)
def current_tv_rights() -> TvRights:
    """The rights of the current season from the file in the repository."""
    return prepare(TvTable.model_validate_json(CURRENT_TABLE.read_text(encoding="utf-8")))


def _text(entry: TvEntry) -> str:
    """E.g. "Sky · DAZN · teils Free-TV: SAT.1, RTL"."""
    parts = list(entry.subscription)
    if entry.free_tv:
        parts.append(f"{_FREE_TV_LABELS[entry.free_tv_scope]}: {', '.join(entry.free_tv)}")
    return " · ".join(parts)


def visitor_country(headers: Mapping[str, str]) -> str:
    """The country whose channels a visitor sees.

    Cloudflare's `CF-IPCountry` decides; a country outside the table gets the channels of
    Germany. Only when the country is missing or unknown, the region of the preferred browser
    language ("de-AT") counts, else Germany. Used for this request only.
    """
    country = headers.get("cf-ipcountry", "").strip().upper()
    if country in COUNTRIES:
        return country
    if country in _UNKNOWN_COUNTRIES:
        for region in _language_regions(headers.get("accept-language", "")):
            if region in COUNTRIES:
                return region
    return DEFAULT_COUNTRY


def _language_regions(accept_language: str) -> list[str]:
    """Regions of an `Accept-Language` header, the most preferred first."""
    regions: list[tuple[float, str]] = []
    for item in accept_language.split(","):
        tag, _, parameter = item.partition(";")
        quality = 1.0
        if parameter.strip().startswith("q="):
            try:
                quality = float(parameter.strip()[2:])
            except ValueError:
                continue
        region = tag.strip().rpartition("-")[2].upper() if "-" in tag else ""
        if region and quality > 0:
            regions.append((quality, region))
    return [region for _, region in sorted(regions, key=lambda entry: -entry[0])]
