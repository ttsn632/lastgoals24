"""Which TV channels and streaming services carry a match, by league and country.

The source is a researched table of broadcast rights for one season
(`backend/data/tv_rights_<season>.json`), not data per match. Where the rights are split by
kickoff slot (Bundesliga: Sunday on DAZN), the slot decides. Otherwise a line names everyone
with rights to the league in that country, and not every channel shows every match.
Entries with low confidence ("niedrig") are never shown.

All lines are made once at the start, so a request only looks them up and needs no call
to the data provider.
"""

from __future__ import annotations

import unicodedata
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from functools import lru_cache
from pathlib import Path
from typing import Literal, Self
from zoneinfo import ZoneInfo

from pydantic import BaseModel, ConfigDict, Field, model_validator

from backend.languages import Language, site_languages
from backend.models import Match, MatchStatus

CURRENT_TABLE = Path(__file__).parent / "data" / "tv_rights_2026_27.json"

DEFAULT_COUNTRY = "DE"
COUNTRIES = (
    *("DE", "AT", "CH", "TR"),  # where most visitors are
    *("AL", "AR", "AU", "BE", "BA", "BR", "DK", "FR", "GR", "GB", "IN", "IE", "IT", "JP"),
    *("CA", "XK", "HR", "MX", "NL", "NO", "PL", "PT", "SA", "SE", "RS", "ES", "CZ", "US"),
)
"""The countries of the table (ISO codes) in the order of the German box, for other languages see
`_in_order`. "SA" stands for the whole MENA region, where the rights are sold together; "XK" is
Kosovo."""
_FIRST = COUNTRIES[:4]
_MENA = frozenset(
    ("AE", "BH", "DZ", "EG", "IQ", "JO", "KW", "LB", "LY", "MA", "OM", "PS", "QA", "SD", "SY")
) | {"TN", "YE"}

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
    "Ziraat Türkiye Kupası (Türkischer Pokal)": (206,),
}
"""League name in the table -> league ids of API-Football."""

_GERMAN_WORDS = {
    "Konferenz": "conference",  # shows all matches of the slot at once
    "frz.": "french",
    "ital.": "italian",
    "Dritte Programme": "regional",
}
"""German words in the channels of the table -> their texts in the section `tv`."""
_UNKNOWN_COUNTRIES = ("", "XX", "T1")
"""`CF-IPCountry` without a country: header missing, location unknown, Tor."""
_NOT_PLAYED = (MatchStatus.POSTPONED, MatchStatus.CANCELLED)


Weekday = Literal["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
_WEEKDAYS: tuple[Weekday, ...] = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")


class TvChannels(BaseModel):
    """Who shows something, in a league or in one of its slots."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    subscription: tuple[str, ...]
    """Channels and streaming services that cost money."""
    free_tv: tuple[str, ...]
    free_tv_scope: Literal["all", "some", "final"] = "all"
    """How many of these matches the free channels show."""


class Slot(BaseModel):
    """A kickoff slot, in the local time of `timezone`."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    weekday: Weekday
    time: str | None = Field(default=None, pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    """Kickoff "HH:MM", None for the whole day."""
    timezone: Literal["Europe/Berlin", "Europe/London"] = "Europe/Berlin"


class TvSlot(Slot, TvChannels):
    """The channels of one slot."""


class TvEntry(TvChannels):
    """The rights to one league in one country."""

    league: str
    country: str
    """One of `COUNTRIES`."""
    confidence: Literal["hoch", "mittel", "niedrig"]
    slots: tuple[TvSlot, ...] = ()
    """Slots with fixed channels. Every other kickoff gets the channels of the league."""
    only_team: str | None = None
    """The rights only cover matches of this team (its name at API-Football)."""
    note: str
    sources: tuple[str, ...]

    @model_validator(mode="after")
    def _slots_do_not_overlap(self) -> Self:
        for index, slot in enumerate(self.slots):
            for other in self.slots[:index]:
                if slot.weekday == other.weekday and (
                    slot.time == other.time or slot.time is None or other.time is None
                ):
                    raise ValueError(f"{self.league}: two rules for {slot.weekday}")
        return self


class TvTable(BaseModel):
    """The file with the rights of one season."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    season: str
    valid_from: date
    valid_until: date
    """Last day of the season. Later matches show no channels until there is a new table."""
    entries: tuple[TvEntry, ...]


class TvSlotLine(Slot):
    """The channels of a slot, ready to show."""

    text: str


class TvLine(BaseModel):
    """The channels of a league, ready to show."""

    model_config = ConfigDict(frozen=True)

    text: str
    only_team: str | None = None
    """Show the line only for matches of this team."""
    slots: tuple[TvSlotLine, ...] = ()
    """A match in one of these slots shows the text of the slot instead."""


class TvCountry(BaseModel):
    """The channels in one country."""

    model_config = ConfigDict(frozen=True)

    code: str
    """One of `COUNTRIES`; in lower case the id of its flag in `frontend/flags.svg`."""
    name: str
    leagues: dict[int, TvLine]
    """League id of API-Football -> channels. Leagues without reliable data are missing."""


class TvTexts(BaseModel):
    """The wording of the box, so that the browser needs none of its own."""

    model_config = ConfigDict(frozen=True)

    title: str
    all_countries: str
    no_channel: str
    note: str


class TvGuide(BaseModel):
    """What the browser needs for the box "Wo läuft das Spiel?" of any match."""

    model_config = ConfigDict(frozen=True)

    texts: TvTexts
    countries: tuple[TvCountry, ...]
    """The country of the visitor first. Empty outside of the season."""


@dataclass(frozen=True)
class CountryChannels:
    """The channels of one match in one country."""

    code: str
    name: str
    text: str
    """"" if no channel is known."""


@dataclass(frozen=True)
class TvBox:
    """The box of one match, as the visitor sees it."""

    own: CountryChannels
    """The country of the visitor, even without a known channel."""
    others: tuple[CountryChannels, ...]
    """All other countries with a known channel."""


@dataclass(frozen=True)
class TvRights:
    """The table of a season, prepared per country, in one language."""

    season: str
    valid_from: date
    valid_until: date
    texts: TvTexts
    countries: Mapping[str, TvCountry]
    """All of `COUNTRIES`, in the order for the language."""

    def guide(self, country: str, day: date) -> TvGuide:
        """Everything for a visitor in `country`, for matches around `day`."""
        if not self._covers(day):
            return TvGuide(texts=self.texts, countries=())
        own = self.countries[country]
        others = (country for country in self.countries.values() if country is not own)
        return TvGuide(texts=self.texts, countries=(own, *others))

    def line(self, country: str, day: date, league_id: int | None, match: Match) -> str:
        """The channels of one match ("" when unknown); like `tvLine` in frontend/js/tv.js."""
        if league_id is None or not self._covers(day) or match.status in _NOT_PLAYED:
            return ""
        line = self.countries[country].leagues.get(league_id)
        if line is None:
            return ""
        if line.only_team and line.only_team not in (match.home.name, match.away.name):
            return ""
        slot = _slot(line, match) if match.kickoff_known else None
        return slot.text if slot else line.text

    def channels(
        self, day: date, league_id: int | None, match: Match
    ) -> tuple[CountryChannels, ...]:
        """Every country with a known channel for the match, the same for all visitors."""
        lines = (
            CountryChannels(c.code, c.name, self.line(c.code, day, league_id, match))
            for c in self.countries.values()
        )
        return tuple(line for line in lines if line.text)

    def box(self, country: str, channels: tuple[CountryChannels, ...]) -> TvBox | None:
        """The result of `channels` for a visitor in `country`, None if it is empty."""
        if not channels:
            return None
        nothing = CountryChannels(country, self.countries[country].name, "")
        return TvBox(
            own=next((c for c in channels if c.code == country), nothing),
            others=tuple(c for c in channels if c.code != country),
        )

    def has_league(self, league_id: int | None, day: date) -> bool:
        """Are channels known for the league on that day, in any country?"""
        return self._covers(day) and any(league_id in c.leagues for c in self.countries.values())

    def _covers(self, day: date) -> bool:
        return self.valid_from <= day <= self.valid_until


def prepare(table: TvTable, language: Language | None = None) -> TvRights:
    """Make the lines of every country, in German unless another language is given.

    Raises:
        KeyError: if the table has a league without an id in `LEAGUE_IDS` or a country that is
            not one of `COUNTRIES`.
    """
    language = language or site_languages().default
    leagues: dict[str, dict[int, TvLine]] = {country: {} for country in COUNTRIES}
    for entry in table.entries:
        ids, lines = LEAGUE_IDS[entry.league], leagues[entry.country]
        text = _text(entry, language)
        if entry.confidence == "niedrig" or not text:
            continue
        slots = tuple(
            TvSlotLine(
                weekday=slot.weekday,
                time=slot.time,
                timezone=slot.timezone,
                text=_text(slot, language),
            )
            for slot in entry.slots
        )
        for league_id in ids:
            lines[league_id] = TvLine(text=text, only_team=entry.only_team, slots=slots)
    return TvRights(
        season=table.season,
        valid_from=table.valid_from,
        valid_until=table.valid_until,
        texts=TvTexts(
            title=language.text("tv.box_title"),
            all_countries=language.text("tv.all_countries"),
            no_channel=language.text("tv.no_channel"),
            note=language.text("tv.note"),
        ),
        countries={
            code: TvCountry(code=code, name=name, leagues=leagues[code])
            for code, name in _in_order(language).items()
        },
    )


def _in_order(language: Language) -> dict[str, str]:
    """Code -> name of the countries: that of the language first ("pt-BR": Brazil), so that it
    also leads in search results, then those of most visitors, then the others by name."""
    names = {code: _country_name(language, code) for code in COUNTRIES}
    home = language.text("language.locale").partition("-")[2]
    first = [home, *_FIRST] if home in names else list(_FIRST)
    rest = sorted(names.keys() - set(first), key=lambda code: _sort_key(names[code]))
    return {code: names[code] for code in [*first, *rest]}


def _country_name(language: Language, code: str) -> str:
    """The box has names of its own for a few countries, e.g. for the whole MENA region."""
    key = "tv.countries" if code in language.texts["tv"]["countries"] else "countries"
    return language.text(f"{key}.{code if key == 'tv.countries' else code.lower()}")


def _sort_key(name: str) -> str:
    """Without accents, so that "Çekya" stands at C and "Hırvatistan" next to "Hindistan"."""
    letters = unicodedata.normalize("NFKD", name.casefold().replace("ı", "i"))
    return "".join(letter for letter in letters if not unicodedata.combining(letter))


@lru_cache(maxsize=32)
def current_tv_rights(language: Language | None = None) -> TvRights:
    """The rights of the current season from the file in the repository."""
    return prepare(_current_table(), language)


@lru_cache(maxsize=1)
def _current_table() -> TvTable:
    return TvTable.model_validate_json(CURRENT_TABLE.read_text(encoding="utf-8"))


def _slot(line: TvLine, match: Match) -> TvSlotLine | None:
    """The slot the match kicks off in, if its channels are fixed."""
    for slot in line.slots:
        kickoff = match.kickoff.astimezone(ZoneInfo(slot.timezone))
        if slot.weekday == _WEEKDAYS[kickoff.weekday()] and slot.time in (
            None,
            f"{kickoff:%H:%M}",
        ):
            return slot
    return None


def _text(entry: TvChannels, language: Language) -> str:
    """E.g. "Sky · DAZN · teils Free-TV: SAT.1, RTL"."""
    parts = [_translated(channel, language) for channel in entry.subscription]
    if entry.free_tv:
        label = language.text(f"tv.{entry.free_tv_scope}")
        channels = ", ".join(_translated(channel, language) for channel in entry.free_tv)
        parts.append(f"{label}: {channels}")
    return " · ".join(parts)


def _translated(channel: str, language: Language) -> str:
    for word, key in _GERMAN_WORDS.items():
        channel = channel.replace(word, language.text(f"tv.{key}"))
    return channel


def visitor_country(headers: Mapping[str, str]) -> str:
    """The country whose channels a visitor sees first.

    Cloudflare's `CF-IPCountry` decides; a country outside the table gets Germany. Only when
    the country is missing or unknown, the region of the preferred browser language ("de-AT")
    counts, else Germany. Used for this request only.
    """
    country = headers.get("cf-ipcountry", "").strip().upper()
    if known := _in_table(country):
        return known
    if country in _UNKNOWN_COUNTRIES:
        for region in _language_regions(headers.get("accept-language", "")):
            if known := _in_table(region):
                return known
    return DEFAULT_COUNTRY


def _in_table(country: str) -> str | None:
    """The code the table has for a country, None without one."""
    if country in _MENA:
        return "SA"
    return country if country in COUNTRIES else None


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
