"""A site whose data source is a list of matches the test controls."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx
import pytest
from fastapi import FastAPI

from backend.config import Settings
from backend.leagues import TOP_LEAGUES_BY_KEY, League
from backend.main import AppState, create_app
from backend.models import Match, MatchStatus, Score, Side, TimelineEvent, TimelineKind
from backend.pages.service import MatchPages
from backend.providers.base import MatchProvider, ProviderError
from tests.conftest import make_match

START = datetime(2026, 12, 26, 14, 0, tzinfo=UTC)
LOWER = League(
    key="af290",
    name="Persian Gulf Pro League",
    short="PER",
    country="Iran",
    flag="ir",
    color="#123456",
)

TURKISH_CUP = League(
    key="af206",
    name="Cup",
    short="CUP",
    country="Turkey",
    flag="tr",
    color="#123456",
    api_football_id=206,
)


@dataclass
class FakeProvider(MatchProvider):
    """Live data in `live`; what the provider knows about any match in `known`."""

    name = "fake"
    live: list[Match] = field(default_factory=list)
    known: dict[str, Match] = field(default_factory=dict)
    asked_days: list[date] = field(default_factory=list)
    asked_ids: list[list[str]] = field(default_factory=list)
    down: bool = False

    async def fetch_matches(self) -> list[Match]:
        return self.live

    async def fetch_day(self, day: date) -> list[Match]:
        self.asked_days.append(day)
        if self.down:
            raise ProviderError("down")
        zone = ZoneInfo("Europe/Berlin")
        return [m for m in self.known.values() if m.kickoff.astimezone(zone).date() == day]

    async def fetch_by_ids(self, match_ids: list[str]) -> list[Match]:
        self.asked_ids.append(match_ids)
        if self.down:
            raise ProviderError("down")
        return [self.known[match_id] for match_id in match_ids if match_id in self.known]

    def leagues(self) -> Mapping[str, League]:
        return {**TOP_LEAGUES_BY_KEY, LOWER.key: LOWER, TURKISH_CUP.key: TURKISH_CUP}


@dataclass
class Clock:
    now: datetime = START

    def __call__(self) -> datetime:
        return self.now


class Site:
    """The app, its data source and its clock."""

    def __init__(self, **settings: object) -> None:
        self.clock = Clock()
        self.provider = FakeProvider()
        values = {"goal_teaser_seconds": 0} | settings
        self.settings = Settings(_env_file=None, **values)  # type: ignore[call-arg, arg-type]
        self.open()

    def open(self) -> None:
        """Start (again), like after a restart of the server."""
        self.app: FastAPI = create_app(self.settings, self.provider, start_poller=False)
        self.state: AppState = self.app.state.lastgoals
        self.pages: MatchPages = self.state.pages
        self.pages._clock = self.clock
        self.state.poller._clock = self.clock

    def close(self) -> None:
        self.pages.archive.close()
        self.state.stats.close()

    def restart(self) -> None:
        self.close()
        self.open()

    async def show(self, *matches: Match) -> None:
        """One poll that returns exactly these matches."""
        self.provider.live = list(matches)
        self.provider.known.update({match.id: match for match in matches})
        await self.state.poller.poll_once()

    async def get(self, path: str, **headers: str) -> httpx.Response:
        transport = httpx.ASGITransport(app=self.app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as http:
            return await http.get(
                path, headers={k.replace("_", "-"): v for k, v in headers.items()}
            )

    async def html(self, path: str) -> str:
        response = await self.get(path)
        assert response.status_code == 200, (path, response.status_code)
        return response.text


@pytest.fixture
def site(pages_db: Path) -> Site:
    return Site()


def goal(minute: int, side: Side = Side.HOME, player: str | None = "A. Muster") -> TimelineEvent:
    return TimelineEvent(kind=TimelineKind.GOAL, side=side, minute=minute, player=player)


def fixture(**overrides: object) -> Match:
    """Dortmund - Leipzig, 26.12.2026 15:30 in Berlin, not started."""
    from backend.models import Team

    values: dict[str, object] = {
        "id": "af-1",
        "kickoff": START + timedelta(minutes=30),
        "status": MatchStatus.SCHEDULED,
        "minute": None,
        "home": Team(name="Borussia Dortmund"),
        "away": Team(name="RB Leipzig"),
    }
    return make_match(**(values | overrides))


def finished(**overrides: object) -> Match:
    """The same match after a 2:1."""
    values: dict[str, object] = {
        "status": MatchStatus.FINISHED,
        "score": Score(home=2, away=1),
        "halftime_score": Score(home=1, away=0),
        "timeline": (goal(12), goal(50, Side.AWAY, "B. Beispiel"), goal(88)),
    }
    return fixture(**(values | overrides))


PATH = "/spiel/dortmund-leipzig-2026-12-26"
