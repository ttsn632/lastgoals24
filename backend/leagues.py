"""The competitions Lastgoals24 shows.

Lastgoals24 shows every match the data provider reports, worldwide: leagues,
cups, international club and national-team competitions, friendlies, women's
and youth football. Nine competitions are *top leagues* (`TOP_LEAGUES`): they
have their own colour, a fixed priority and are always listed in the league
filter. Every other competition is created on the fly from the provider's data
by a `LeagueRegistry` (name, country and id from the response, a neutral but
stable colour from `DYNAMIC_PALETTE`).

`key` is our own stable short id used in the API and the frontend. The
`api_football_id` values are the league ids of API-Football (api-sports.io).
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Iterable

from pydantic import BaseModel, ConfigDict


class League(BaseModel):
    """One competition, either a fixed top league or one created from provider data."""

    model_config = ConfigDict(frozen=True)

    key: str
    name: str
    short: str
    country: str
    """Country name shown next to the league; "Europa" for UEFA competitions.
    For dynamic leagues this is the provider's (English) country name."""
    flag: str
    """Flag id: for top leagues one of the self-drawn SVG flags (de, en, es, it,
    fr, eu); for dynamic leagues the lower-case country code from the provider
    (e.g. "ir"), or "" when there is none (international competitions)."""
    color: str
    """Header bar colour (hex) in the ticker and accent in the Last Goals box."""
    api_football_id: int | None = None
    sort_order: int = 0
    """Priority among the top leagues (1 = first). 0 for dynamic leagues."""
    top: bool = False
    """One of the fixed top leagues."""
    logo: str | None = None
    """League logo URL from the data provider (hotlinked like the club crests,
    https on allowed hosts only, never stored or proxied). None in mock mode or
    when `SHOW_LEAGUE_LOGOS` is off; the frontend then shows the flag."""


TOP_LEAGUES: tuple[League, ...] = (
    League(
        key="bl1",
        color="#c8102e",
        name="Bundesliga",
        short="BL",
        country="Deutschland",
        flag="de",
        api_football_id=78,
        sort_order=1,
        top=True,
    ),
    League(
        key="bl2",
        color="#8a0b20",
        name="2. Bundesliga",
        short="BL2",
        country="Deutschland",
        flag="de",
        api_football_id=79,
        sort_order=2,
        top=True,
    ),
    League(
        key="pl",
        color="#4b1a6b",
        name="Premier League",
        short="PL",
        country="England",
        flag="en",
        api_football_id=39,
        sort_order=3,
        top=True,
    ),
    League(
        key="laliga",
        color="#b34700",
        name="La Liga",
        short="LL",
        country="Spanien",
        flag="es",
        api_football_id=140,
        sort_order=4,
        top=True,
    ),
    League(
        key="seriea",
        color="#0b6e4f",
        name="Serie A",
        short="SA",
        country="Italien",
        flag="it",
        api_football_id=135,
        sort_order=5,
        top=True,
    ),
    League(
        key="ligue1",
        color="#1f4e9c",
        name="Ligue 1",
        short="L1",
        country="Frankreich",
        flag="fr",
        api_football_id=61,
        sort_order=6,
        top=True,
    ),
    League(
        key="ucl",
        color="#0b2a5b",
        name="Champions League",
        short="CL",
        country="Europa",
        flag="eu",
        api_football_id=2,
        sort_order=7,
        top=True,
    ),
    League(
        key="uel",
        color="#c25e00",
        name="Europa League",
        short="EL",
        country="Europa",
        flag="eu",
        api_football_id=3,
        sort_order=8,
        top=True,
    ),
    League(
        key="uecl",
        color="#1e7b34",
        name="Conference League",
        short="ECL",
        country="Europa",
        flag="eu",
        api_football_id=848,
        sort_order=9,
        top=True,
    ),
)

LEAGUES = TOP_LEAGUES
"""Backwards-compatible name for the top leagues."""

TOP_LEAGUES_BY_KEY: dict[str, League] = {league.key: league for league in TOP_LEAGUES}
TOP_LEAGUES_BY_API_FOOTBALL_ID: dict[int, League] = {
    league.api_football_id: league for league in TOP_LEAGUES if league.api_football_id is not None
}
LEAGUES_BY_KEY = TOP_LEAGUES_BY_KEY
LEAGUES_BY_API_FOOTBALL_ID = TOP_LEAGUES_BY_API_FOOTBALL_ID

DYNAMIC_PALETTE: tuple[str, ...] = (
    "#2f5f8f",  # steel blue
    "#00695c",  # teal
    "#5b4a9e",  # violet
    "#2e6b30",  # forest green
    "#8e3b5a",  # berry
    "#7a5200",  # ochre
    "#455a64",  # blue grey
    "#6d4c41",  # brown
    "#1d5e78",  # petrol
    "#8a3f1d",  # rust
)
"""Neutral colours for dynamic leagues. Each has a contrast ratio of at least
4.5:1 against white text (WCAG AA), see `tests/test_leagues.py`."""

_COUNTRY_CODE = re.compile(r"^[a-z]{2}(-[a-z]{2,3})?$")


def dynamic_color(key: str) -> str:
    """A colour from `DYNAMIC_PALETTE`, stable per league key (same key, same colour)."""
    digest = hashlib.sha256(key.encode("utf-8")).digest()
    return DYNAMIC_PALETTE[int.from_bytes(digest[:4], "big") % len(DYNAMIC_PALETTE)]


def league_rank(league: League | None, key: str = "") -> tuple[int, int, str, str, str]:
    """Sort rank of a league for equal kickoff times (lower comes first).

    Top leagues first in their fixed order, then all other leagues by country
    and league name (case-insensitive), then leagues we know nothing about.
    """
    if league is None:
        return (2, 0, "", "", key)
    if league.top:
        return (0, league.sort_order, "", "", league.key)
    return (1, 0, league.country.casefold(), league.name.casefold(), league.key)


def sorted_leagues(leagues: Iterable[League]) -> list[League]:
    """Leagues in display order (see `league_rank`)."""
    return sorted(leagues, key=league_rank)


def country_code(flag: object) -> str:
    """Lower-case country code from a provider flag value ("ir", a flag URL, ...).

    Returns "" when the value is not a plain country code, e.g. for "World".
    """
    if not isinstance(flag, str) or not flag:
        return ""
    stem = flag.rsplit("/", 1)[-1].removesuffix(".svg").removesuffix(".png").lower()
    return stem if _COUNTRY_CODE.match(stem) else ""


class LeagueRegistry:
    """All leagues seen so far: the top leagues plus dynamic ones from provider data.

    Dynamic leagues are created on first sight and kept for the lifetime of the
    process, so a league keeps its key and colour.
    """

    def __init__(self) -> None:
        self._by_key: dict[str, League] = dict(TOP_LEAGUES_BY_KEY)
        self._by_api_football_id: dict[int, League] = dict(TOP_LEAGUES_BY_API_FOOTBALL_ID)

    def get(self, key: str) -> League | None:
        """The league with this key, if known."""
        return self._by_key.get(key)

    def all(self) -> dict[str, League]:
        """Key -> league for every known league (a copy)."""
        return dict(self._by_key)

    def from_api_football(
        self,
        league_id: int,
        *,
        name: str | None,
        country: str | None,
        flag: str | None,
        logo: str | None = None,
    ) -> League:
        """The league for an API-Football league id; created from the response if new.

        Top leagues keep their fixed name, country, colour and priority whatever
        the response says; only the logo URL is taken from the response.
        """
        known = self._by_api_football_id.get(league_id)
        if known is None:
            known = self._add(
                key=f"af{league_id}",
                name=(name or "").strip() or f"Liga {league_id}",
                country=(country or "").strip(),
                flag=country_code(flag),
                api_football_id=league_id,
            )
        if logo and known.logo != logo:
            known = known.model_copy(update={"logo": logo})
            self._by_key[known.key] = known
        self._by_api_football_id[league_id] = known
        return known

    def ensure(self, *, key: str, name: str, country: str, flag: str = "") -> League:
        """The league with `key`; created as a dynamic league if new (used by the mock)."""
        known = self._by_key.get(key)
        if known is not None:
            return known
        return self._add(key=key, name=name, country=country, flag=country_code(flag))

    def _add(
        self, *, key: str, name: str, country: str, flag: str, api_football_id: int | None = None
    ) -> League:
        league = League(
            key=key,
            name=name,
            short=name[:3].upper(),
            country=country,
            flag=flag,
            color=dynamic_color(key),
            api_football_id=api_football_id,
        )
        self._by_key[key] = league
        return league
