"""The competitions Lastgoals24 follows.

`key` is our own stable short id used in the API and the frontend. The
`api_football_id` values are the league ids of API-Football (api-sports.io).
"""

from __future__ import annotations

from pydantic import BaseModel


class League(BaseModel):
    """One followed competition."""

    key: str
    name: str
    short: str
    country: str
    """Country name shown next to the league; "Europa" for UEFA competitions."""
    flag: str
    """Flag id the frontend draws as a small self-made SVG (no external assets)."""
    color: str
    """Header bar colour (hex) in the ticker and accent in the Last Goals box."""
    api_football_id: int
    sort_order: int


LEAGUES: tuple[League, ...] = (
    League(
        key="bl1",
        color="#c8102e",
        name="Bundesliga",
        short="BL",
        country="Deutschland",
        flag="de",
        api_football_id=78,
        sort_order=1,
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
    ),
)

LEAGUES_BY_KEY: dict[str, League] = {league.key: league for league in LEAGUES}
LEAGUES_BY_API_FOOTBALL_ID: dict[int, League] = {
    league.api_football_id: league for league in LEAGUES
}
