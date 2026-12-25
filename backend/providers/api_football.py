"""API-Football (api-sports.io, v3) provider, a starting point for real data.

Only used when `API_FOOTBALL_KEY` is set. The key stays on the server: the
browser only ever talks to our own backend.

Requests per poll:

* `GET /fixtures?live=<league ids>`: every poll (15 s by day, 60 s at night).
* `GET /fixtures?date=<today>`: every `API_FOOTBALL_FIXTURES_REFRESH_SECONDS`
  (default 10 min), for upcoming and finished matches of the day. This query
  carries no events, so goals and red cards of already known matches are kept.
* `GET /fixtures?ids=...`: only when a match drops out of the live list, to
  pick up its final whistle immediately.

The response mapping (`map_fixture`) is a pure function with tests against a
sample payload in `tests/fixtures/`. Before going live, verify it against real
responses of your plan, in particular how own goals and VAR events are reported.
"""

from __future__ import annotations

import logging
import time as time_module
from datetime import datetime
from typing import Any
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

import httpx

from backend.leagues import LEAGUES, LEAGUES_BY_API_FOOTBALL_ID
from backend.models import Goal, GoalKind, Match, MatchStatus, Phase, Score, Side, Team
from backend.providers.base import MatchProvider, ProviderError

logger = logging.getLogger(__name__)

STATUS_MAP: dict[str, MatchStatus] = {
    "TBD": MatchStatus.SCHEDULED,
    "NS": MatchStatus.SCHEDULED,
    "1H": MatchStatus.FIRST_HALF,
    "HT": MatchStatus.HALF_TIME,
    "2H": MatchStatus.SECOND_HALF,
    "ET": MatchStatus.EXTRA_TIME,
    "BT": MatchStatus.EXTRA_TIME_BREAK,
    "P": MatchStatus.PENALTIES,
    "SUSP": MatchStatus.INTERRUPTED,
    "INT": MatchStatus.INTERRUPTED,
    "LIVE": MatchStatus.LIVE,
    "FT": MatchStatus.FINISHED,
    "AET": MatchStatus.FINISHED,
    "PEN": MatchStatus.FINISHED,
    "PST": MatchStatus.POSTPONED,
    "CANC": MatchStatus.CANCELLED,
    "ABD": MatchStatus.CANCELLED,
    "AWD": MatchStatus.FINISHED,
    "WO": MatchStatus.FINISHED,
}

MAX_IDS_PER_REQUEST = 20

LOGO_HOSTS = frozenset({"media.api-sports.io"})
"""Image hosts the crest URLs may point to (also allowed in the page's CSP)."""


class ApiFootballProvider(MatchProvider):
    """Fetches the followed leagues from API-Football. See module docstring."""

    name = "api_football"

    def __init__(
        self,
        *,
        api_key: str,
        base_url: str,
        timezone: str,
        fixtures_refresh_seconds: float = 600,
        include_logos: bool = True,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self._client = client or httpx.AsyncClient(
            base_url=base_url,
            headers={"x-apisports-key": api_key},
            timeout=httpx.Timeout(10.0),
        )
        self._timezone = timezone
        self._include_logos = include_logos
        self._refresh_seconds = fixtures_refresh_seconds
        self._day_fixtures: dict[str, Match] = {}
        self._day_loaded_at: float | None = None
        self._day_date: str | None = None
        self._live_ids: set[str] = set()

    async def fetch_matches(self) -> list[Match]:
        """Merge today's fixtures with the live list (live data wins)."""
        await self._refresh_day_if_due()
        live = {
            match.id: match
            for match in await self._get_fixtures(
                {"live": "-".join(str(league.api_football_id) for league in LEAGUES)}
            )
        }
        dropped = [match_id for match_id in self._live_ids if match_id not in live]
        if dropped:
            for match in await self._get_by_ids(dropped):
                self._day_fixtures[match.id] = match
        self._live_ids = set(live)
        self._day_fixtures.update(live)
        return list(self._day_fixtures.values())

    async def aclose(self) -> None:
        await self._client.aclose()

    async def _refresh_day_if_due(self) -> None:
        today = datetime.now(ZoneInfo(self._timezone)).date().isoformat()
        due = (
            self._day_loaded_at is None
            or self._day_date != today
            or time_module.monotonic() - self._day_loaded_at >= self._refresh_seconds
        )
        if not due:
            return
        matches = await self._get_fixtures({"date": today, "timezone": self._timezone})
        known = self._day_fixtures
        self._day_fixtures = {
            match.id: (
                match.model_copy(
                    update={"red_cards": known[match.id].red_cards, "goals": known[match.id].goals}
                )
                if match.id in known
                else match
            )
            for match in matches
        }
        self._day_loaded_at = time_module.monotonic()
        self._day_date = today

    async def _get_by_ids(self, match_ids: list[str]) -> list[Match]:
        raw_ids = [match_id.removeprefix("af-") for match_id in match_ids]
        matches: list[Match] = []
        for start in range(0, len(raw_ids), MAX_IDS_PER_REQUEST):
            chunk = raw_ids[start : start + MAX_IDS_PER_REQUEST]
            matches.extend(await self._get_fixtures({"ids": "-".join(chunk)}))
        return matches

    async def _get_fixtures(self, params: dict[str, str]) -> list[Match]:
        try:
            response = await self._client.get("/fixtures", params=params)
            response.raise_for_status()
            payload = response.json()
        except (httpx.HTTPError, ValueError) as error:
            raise ProviderError(f"API-Football request failed: {error}") from error
        return parse_fixtures_response(payload, include_logos=self._include_logos)


def parse_fixtures_response(payload: dict[str, Any], *, include_logos: bool = True) -> list[Match]:
    """Turn a `/fixtures` response into matches of the followed leagues.

    Args:
        include_logos: Keep the crest URLs (see `SHOW_TEAM_LOGOS`).

    Raises:
        ProviderError: if the API reports errors (e.g. rate limit, bad key).
    """
    errors = payload.get("errors")
    if errors:
        raise ProviderError(f"API-Football returned errors: {errors}")
    matches: list[Match] = []
    for item in payload.get("response") or []:
        league_id = (item.get("league") or {}).get("id")
        if league_id not in LEAGUES_BY_API_FOOTBALL_ID:
            continue
        try:
            matches.append(map_fixture(item, include_logos=include_logos))
        except (KeyError, TypeError, ValueError) as error:
            logger.warning(
                "Skipping malformed fixture %s: %s", (item.get("fixture") or {}).get("id"), error
            )
    return matches


def map_fixture(item: dict[str, Any], *, include_logos: bool = True) -> Match:
    """Map one entry of `response` to our `Match` model."""
    fixture = item["fixture"]
    status_info = fixture["status"]
    status = STATUS_MAP.get(status_info.get("short") or "", MatchStatus.SCHEDULED)
    minute, added = _minute(status, status_info.get("elapsed"), status_info.get("extra"))
    home_id = item["teams"]["home"]["id"]
    events = item.get("events") or []
    halftime = (item.get("score") or {}).get("halftime") or {}
    goals = item.get("goals") or {}
    return Match(
        id=f"af-{fixture['id']}",
        league=LEAGUES_BY_API_FOOTBALL_ID[item["league"]["id"]].key,
        kickoff=datetime.fromisoformat(fixture["date"]),
        status=status,
        minute=minute if status.phase is Phase.LIVE else None,
        added_time=added if status.phase is Phase.LIVE else None,
        home=_team(item["teams"]["home"], include_logos),
        away=_team(item["teams"]["away"], include_logos),
        score=Score(home=goals.get("home") or 0, away=goals.get("away") or 0),
        halftime_score=(
            Score(home=halftime["home"], away=halftime["away"])
            if halftime.get("home") is not None
            else None
        ),
        red_cards=_red_cards(events, home_id),
        goals=_goals(events, home_id),
    )


def _team(raw: dict[str, Any], include_logos: bool) -> Team:
    """Name plus crest URL. Only https URLs on API-Football's image host are kept,
    so the browser never loads images from anywhere else."""
    logo = raw.get("logo") if include_logos else None
    return Team(name=raw["name"], logo=logo if is_allowed_logo_url(logo) else None)


def is_allowed_logo_url(url: object) -> bool:
    """True for an https URL on one of `LOGO_HOSTS`."""
    if not isinstance(url, str):
        return False
    parsed = urlsplit(url)
    return parsed.scheme == "https" and parsed.hostname in LOGO_HOSTS and not parsed.username


def _minute(
    status: MatchStatus, elapsed: int | None, extra: int | None
) -> tuple[int | None, int | None]:
    """Split API minutes into (minute, stoppage time), e.g. 47 in 1H -> (45, 2)."""
    if elapsed is None:
        return None, None
    if extra:
        return elapsed, extra
    if status is MatchStatus.FIRST_HALF and elapsed > 45:
        return 45, elapsed - 45
    if status is MatchStatus.SECOND_HALF and elapsed > 90:
        return 90, elapsed - 90
    return elapsed, None


def _side(event: dict[str, Any], home_id: int) -> Side:
    return Side.HOME if (event.get("team") or {}).get("id") == home_id else Side.AWAY


def _goals(events: list[dict[str, Any]], home_id: int) -> tuple[Goal, ...]:
    """Goals from the event list; a "Goal cancelled" VAR event removes the goal it names."""
    goals: list[Goal] = []
    for event in events:
        event_type = (event.get("type") or "").lower()
        detail = (event.get("detail") or "").lower()
        side = _side(event, home_id)
        if event_type == "var" and "goal cancelled" in detail:
            index = _cancelled_goal_index(goals, side, event)
            if index is not None:
                del goals[index]
            continue
        if event_type != "goal" or "missed" in detail:
            continue
        kind = GoalKind.NORMAL
        if "own goal" in detail:
            kind = GoalKind.OWN_GOAL
            # TODO: confirm with real data whether API-Football reports the
            # own goal under the conceding team; we credit the other side.
            side = Side.AWAY if side is Side.HOME else Side.HOME
        elif "penalty" in detail:
            kind = GoalKind.PENALTY
        time_info = event.get("time") or {}
        goals.append(
            Goal(
                side=side,
                minute=time_info.get("elapsed") or 0,
                added_time=time_info.get("extra"),
                scorer=(event.get("player") or {}).get("name"),
                kind=kind,
            )
        )
    return tuple(goals)


def _cancelled_goal_index(goals: list[Goal], side: Side, var_event: dict[str, Any]) -> int | None:
    """Index of the goal a VAR "Goal cancelled" event takes back.

    Prefers the latest goal of `side` by the event's player that is not after the
    event, then the latest goal of `side` not after the event, then the latest
    goal of `side`.
    """
    time_info = var_event.get("time") or {}
    var_time = (time_info.get("elapsed") or 0, time_info.get("extra") or 0)
    player = (var_event.get("player") or {}).get("name")
    of_side = [i for i in range(len(goals) - 1, -1, -1) if goals[i].side is side]
    earlier = [i for i in of_side if (goals[i].minute, goals[i].added_time or 0) <= var_time]
    by_player = [i for i in earlier if player and goals[i].scorer == player]
    for candidates in (by_player, earlier, of_side):
        if candidates:
            return candidates[0]
    return None


def _red_cards(events: list[dict[str, Any]], home_id: int) -> Score:
    home = away = 0
    for event in events:
        if (event.get("type") or "").lower() != "card":
            continue
        detail = (event.get("detail") or "").lower()
        if "red" in detail or "second yellow" in detail:
            if _side(event, home_id) is Side.HOME:
                home += 1
            else:
                away += 1
    return Score(home=home, away=away)
