"""API-Football (api-sports.io, v3) provider, a starting point for real data.

Only used when `API_FOOTBALL_KEY` is set. The key stays on the server: the
browser only ever talks to our own backend.

All competitions the API reports are shown, worldwide, without a league
filter. Leagues outside the fixed top leagues are created from the response by
a `LeagueRegistry` (name, country, id and logo of `response[].league`).

Requests per poll:

* `GET /fixtures?live=all`: every poll (15 s by day, 60 s at night), one
  request for all running matches worldwide.
* `GET /fixtures?date=<today>&timezone=<tz>`: every
  `API_FOOTBALL_FIXTURES_REFRESH_SECONDS` (default 10 min), for upcoming and
  finished matches of the day. This query carries no events, so goals and red
  cards of already known matches are kept.
* `GET /fixtures?ids=...` (up to 20 ids each): only when matches drop out of
  the live list, to pick up their final whistle immediately, and when a visitor
  opens a match without events (`load_events`, at most once per match and day).

The response mapping (`map_fixture`) is a pure function with tests against a
sample payload in `tests/fixtures/`. Before going live, verify it against real
responses of your plan, in particular how own goals and VAR events are reported.
"""

from __future__ import annotations

import logging
import time as time_module
from collections.abc import Callable, Mapping
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

import httpx

from backend.leagues import League, LeagueRegistry
from backend.models import (
    Goal,
    GoalKind,
    Match,
    MatchStatus,
    Phase,
    Score,
    Side,
    Team,
    TimelineEvent,
    TimelineKind,
)
from backend.ordering import FINISHED_VISIBLE_FOR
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
    """Fetches all matches of the day, worldwide, from API-Football. See module docstring."""

    name = "api_football"

    def __init__(
        self,
        *,
        api_key: str,
        base_url: str,
        timezone: str,
        fixtures_refresh_seconds: float = 600,
        include_logos: bool = True,
        include_league_logos: bool = True,
        finished_visible_for: timedelta = FINISHED_VISIBLE_FOR,
        client: httpx.AsyncClient | None = None,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._client = client or httpx.AsyncClient(
            base_url=base_url,
            headers={"x-apisports-key": api_key},
            timeout=httpx.Timeout(10.0),
        )
        self._timezone = timezone
        self._include_logos = include_logos
        self._include_league_logos = include_league_logos
        self._registry = LeagueRegistry()
        self._refresh_seconds = fixtures_refresh_seconds
        self._day_fixtures: dict[str, Match] = {}
        self._day_loaded_at: float | None = None
        self._day_date: str | None = None
        self._live_ids: set[str] = set()
        self._finished_visible_for = finished_visible_for
        self._clock = clock
        self._finished_at: dict[str, datetime] = {}
        self._events_requested: set[str] = set()

    async def fetch_matches(self) -> list[Match]:
        """Merge today's fixtures with the live list (live data wins)."""
        await self._refresh_day_if_due()
        live = {match.id: match for match in await self._get_fixtures({"live": "all"})}
        dropped = [match_id for match_id in self._live_ids if match_id not in live]
        if dropped:
            for match in await self._get_by_ids(dropped):
                self._day_fixtures[match.id] = match
                if match.status is MatchStatus.FINISHED:
                    self._finished_at[match.id] = self._clock()
        self._live_ids = set(live)
        self._day_fixtures.update(live)
        return list(self._day_fixtures.values())

    async def load_events(self, match_id: str) -> Match | None:
        """Load the events of a match once per day via `ids=` and keep them."""
        known = self._day_fixtures.get(match_id)
        if known is None or match_id in self._events_requested:
            return None
        self._events_requested.add(match_id)
        for loaded in await self._get_by_ids([match_id]):
            if loaded.id == match_id:
                self._day_fixtures[match_id] = _with_events_of(known, loaded)
                return self._day_fixtures[match_id]
        return None

    def leagues(self) -> Mapping[str, League]:
        return self._registry.all()

    async def aclose(self) -> None:
        await self._client.aclose()

    async def _refresh_day_if_due(self) -> None:
        now = self._clock()
        today = now.astimezone(ZoneInfo(self._timezone)).date().isoformat()
        due = (
            self._day_loaded_at is None
            or self._day_date != today
            or time_module.monotonic() - self._day_loaded_at >= self._refresh_seconds
        )
        if not due:
            return
        matches = await self._get_fixtures({"date": today, "timezone": self._timezone})
        known = self._day_fixtures
        # Matches of the day before leave the list, but not right after their final whistle.
        self._finished_at = {
            match_id: whistle
            for match_id, whistle in self._finished_at.items()
            if now - whistle < self._finished_visible_for
        }
        self._day_fixtures = {
            match_id: known[match_id] for match_id in self._finished_at if match_id in known
        } | {
            match.id: _with_events_of(match, known[match.id]) if match.id in known else match
            for match in matches
        }
        if self._day_date != today:
            self._events_requested.clear()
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
        return parse_fixtures_response(
            payload,
            registry=self._registry,
            include_logos=self._include_logos,
            include_league_logos=self._include_league_logos,
        )


def _with_events_of(match: Match, source: Match) -> Match:
    """`match` with everything that `source` derived from its event list."""
    return match.model_copy(
        update={
            "red_cards": source.red_cards,
            "goals": source.goals,
            "timeline": source.timeline,
        }
    )


def parse_fixtures_response(
    payload: dict[str, Any],
    *,
    registry: LeagueRegistry | None = None,
    include_logos: bool = True,
    include_league_logos: bool = True,
) -> list[Match]:
    """Turn a `/fixtures` response into matches, of every competition in it.

    Args:
        registry: Where leagues outside the top leagues are created; a fresh
            one when omitted.
        include_logos: Keep the crest URLs (see `SHOW_TEAM_LOGOS`).
        include_league_logos: Keep the league logo URLs (see `SHOW_LEAGUE_LOGOS`).

    Raises:
        ProviderError: if the API reports errors (e.g. rate limit, bad key).
    """
    errors = payload.get("errors")
    if errors:
        raise ProviderError(f"API-Football returned errors: {errors}")
    registry = registry if registry is not None else LeagueRegistry()
    matches: list[Match] = []
    for item in payload.get("response") or []:
        try:
            league = league_of(item, registry, include_logo=include_league_logos)
            matches.append(map_fixture(item, league=league, include_logos=include_logos))
        except (KeyError, TypeError, ValueError) as error:
            logger.warning(
                "Skipping malformed fixture %s: %s", (item.get("fixture") or {}).get("id"), error
            )
    return matches


def league_of(item: dict[str, Any], registry: LeagueRegistry, *, include_logo: bool) -> League:
    """The league of one `response` entry, created in `registry` if new.

    Raises:
        KeyError, TypeError, ValueError: if the entry has no usable league id.
    """
    raw = item["league"]
    league_id = raw["id"]
    if not isinstance(league_id, int) or isinstance(league_id, bool):
        raise ValueError(f"league id {league_id!r} is not an integer")
    logo = raw.get("logo") if include_logo else None
    return registry.from_api_football(
        league_id,
        name=raw.get("name"),
        country=raw.get("country"),
        flag=raw.get("flag"),
        logo=logo if is_allowed_logo_url(logo) else None,
    )


def map_fixture(item: dict[str, Any], *, league: League, include_logos: bool = True) -> Match:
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
        league=league.key,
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
        timeline=map_timeline(events, home_id),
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
    """Goals from the event list; a VAR event that takes a goal back removes that goal."""
    goals: list[Goal] = []
    for event in events:
        event_type = (event.get("type") or "").lower()
        detail = (event.get("detail") or "").lower()
        side = _side(event, home_id)
        if event_type == "var" and _takes_goal_back(detail):
            index = _cancelled_goal_index(
                [(g.side, g.minute, g.added_time, g.scorer) for g in goals], side, event
            )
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
                scorer=_name(event.get("player")),
                kind=kind,
            )
        )
    return tuple(goals)


def _takes_goal_back(detail: str) -> bool:
    """True for the (lower-case) VAR details "goal cancelled" and "goal disallowed - ..."."""
    return "goal cancelled" in detail or "goal disallowed" in detail


GoalRef = tuple[Side, int, int | None, str | None]
"""(side, minute, added time, scorer) of a goal that VAR may take back."""


def _cancelled_goal_index(
    goals: list[GoalRef], side: Side, var_event: dict[str, Any]
) -> int | None:
    """Index of the goal a VAR event takes back (see `_takes_goal_back`).

    If the event names a player, only goals of `side` by that player qualify, else
    those without a scorer. If it names nobody, every goal of `side` qualifies.
    Among them, the latest goal not after the event wins, then the latest one.
    """
    time_info = var_event.get("time") or {}
    var_time = (time_info.get("elapsed") or 0, time_info.get("extra") or 0)
    player = _var_player(var_event)
    of_side = [i for i in range(len(goals) - 1, -1, -1) if goals[i][0] is side]
    if player is None:
        candidates = of_side
    else:
        candidates = [i for i in of_side if goals[i][3] == player] or [
            i for i in of_side if goals[i][3] is None
        ]
    earlier = [i for i in candidates if (goals[i][1], goals[i][2] or 0) <= var_time]
    return next(iter(earlier or candidates), None)


def _name(raw: object) -> str | None:
    """A player name from `{"name": ...}`, or None when missing or blank."""
    if not isinstance(raw, dict):
        return None
    name = raw.get("name")
    return name.strip() if isinstance(name, str) and name.strip() else None


def _var_player(var_event: dict[str, Any]) -> str | None:
    """The player a VAR event names; the placeholder "Var" is no name."""
    player = _name(var_event.get("player"))
    return player if player and player.lower() != "var" else None


def map_timeline(events: list[dict[str, Any]], home_id: int) -> tuple[TimelineEvent, ...]:
    """All events of a fixture as a chronological timeline.

    Mapping of API-Football `type` / `detail`:

    * Goal / Normal Goal, Penalty, Own Goal, Missed Penalty. Own goals are
      credited to the other team, like the score (see `_goals`).
    * Card / Yellow Card, Second Yellow card, Red Card.
    * subst: `player` is the player coming off, `assist` the one coming on
      (API-Football's convention; verify with real responses).
    * Var: kept with its detail; "Goal cancelled" and "Goal Disallowed" also mark
      the goal they take back as cancelled.

    Unknown types are skipped. Missing names stay None.
    """
    timeline: list[TimelineEvent] = []
    for event in events:
        event_type = (event.get("type") or "").strip().lower()
        detail_raw = (event.get("detail") or "").strip()
        detail = detail_raw.lower()
        side = _side(event, home_id)
        time_info = event.get("time") or {}
        minute = time_info.get("elapsed")
        minute = minute if isinstance(minute, int) else 0
        added = time_info.get("extra")
        added = added if isinstance(added, int) and added > 0 else None
        player = _name(event.get("player"))
        assist = _name(event.get("assist"))
        entry: TimelineEvent | None = None
        if event_type == "goal":
            if "missed" in detail:
                entry = TimelineEvent(
                    kind=TimelineKind.MISSED_PENALTY,
                    side=side,
                    minute=minute,
                    added_time=added,
                    player=player,
                )
            else:
                kind = TimelineKind.GOAL
                if "own goal" in detail:
                    kind = TimelineKind.OWN_GOAL
                    side = Side.AWAY if side is Side.HOME else Side.HOME
                elif "penalty" in detail:
                    kind = TimelineKind.PENALTY_GOAL
                entry = TimelineEvent(
                    kind=kind,
                    side=side,
                    minute=minute,
                    added_time=added,
                    player=player,
                    assist=assist if kind is TimelineKind.GOAL else None,
                )
        elif event_type == "card":
            if "second yellow" in detail:
                kind = TimelineKind.SECOND_YELLOW
            elif "red" in detail:
                kind = TimelineKind.RED_CARD
            elif "yellow" in detail:
                kind = TimelineKind.YELLOW_CARD
            else:
                continue
            entry = TimelineEvent(
                kind=kind, side=side, minute=minute, added_time=added, player=player
            )
        elif event_type == "subst":
            entry = TimelineEvent(
                kind=TimelineKind.SUBSTITUTION,
                side=side,
                minute=minute,
                added_time=added,
                player=assist,
                player_off=player,
            )
        elif event_type == "var":
            if _takes_goal_back(detail):
                _cancel_goal(timeline, side, event)
            entry = TimelineEvent(
                kind=TimelineKind.VAR,
                side=side,
                minute=minute,
                added_time=added,
                player=_var_player(event),
                detail=detail_raw or None,
            )
        if entry is not None:
            timeline.append(entry)
    # Chronological; the provider's order breaks ties (stable sort).
    timeline.sort(key=lambda e: (e.minute, e.added_time or 0))
    return tuple(timeline)


_GOAL_KINDS = frozenset({TimelineKind.GOAL, TimelineKind.PENALTY_GOAL, TimelineKind.OWN_GOAL})


def _cancel_goal(timeline: list[TimelineEvent], side: Side, var_event: dict[str, Any]) -> None:
    """Mark the goal a VAR event takes back (same rules as `_goals`)."""
    open_goals = [i for i, e in enumerate(timeline) if e.kind in _GOAL_KINDS and not e.cancelled]
    refs: list[GoalRef] = [
        (timeline[i].side, timeline[i].minute, timeline[i].added_time, timeline[i].player)
        for i in open_goals
    ]
    index = _cancelled_goal_index(refs, side, var_event)
    if index is not None:
        target = open_goals[index]
        timeline[target] = timeline[target].model_copy(update={"cancelled": True})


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
