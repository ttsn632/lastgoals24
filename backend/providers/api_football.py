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
  With `ids` the response also carries statistics and players, so `fetch_facts` needs no
  requests to `/fixtures/statistics` and `/fixtures/players`.

The response mapping (`map_fixture`) is a pure function with tests against a
sample payload in `tests/fixtures/`. Before going live, verify it against real
responses of your plan, in particular how own goals and VAR events are reported.
"""

from __future__ import annotations

import logging
import time as time_module
from collections.abc import Callable, Mapping
from datetime import UTC, date, datetime, timedelta
from typing import Any
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

import httpx

from backend.leagues import League, LeagueRegistry
from backend.match_facts import (
    CardFact,
    GoalFact,
    MatchFacts,
    PlayerFacts,
    checked_cards,
    checked_goals,
)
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
    Venue,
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

NOT_PLAYED_OUT = frozenset({"AWD", "WO"})
BEYOND_90_MINUTES = frozenset({"ET", "BT", "P", "AET", "PEN"})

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
                self._store(match)
                if match.status is MatchStatus.FINISHED:
                    self._finished_at[match.id] = self._clock()
        self._live_ids = set(live)
        for match in live.values():
            self._store(match)
        return list(self._day_fixtures.values())

    def _store(self, match: Match) -> None:
        """Replace a match; an empty event list is missing data and keeps the known events."""
        known = self._day_fixtures.get(match.id)
        if known is not None and known.timeline and not match.timeline:
            match = match.with_events_of(known)
        self._day_fixtures[match.id] = match

    async def load_events(self, match_id: str) -> Match | None:
        """Load the events of a match once per day via `ids=` and keep them."""
        known = self._day_fixtures.get(match_id)
        if known is None or match_id in self._events_requested:
            return None
        self._events_requested.add(match_id)
        for loaded in await self._get_by_ids([match_id]):
            if loaded.id == match_id:
                self._day_fixtures[match_id] = known.with_events_of(loaded)
                return self._day_fixtures[match_id]
        return None

    async def fetch_day(self, day: date) -> list[Match]:
        """One request; the callers cache (see `backend.days`, `backend.accounts.fixtures`)."""
        return await self._get_fixtures({"date": day.isoformat(), "timezone": self._timezone})

    async def fetch_by_ids(self, match_ids: list[str]) -> list[Match]:
        """One request per 20 matches."""
        return await self._get_by_ids(_own_ids(match_ids))

    async def fetch_facts(self, match_ids: list[str]) -> list[tuple[Match, MatchFacts]]:
        """One request per 20 matches."""
        found: list[tuple[Match, MatchFacts]] = []
        for params in _ids_params(_own_ids(match_ids)):
            payload = await self._get(params)
            items = {
                f"af-{(item.get('fixture') or {}).get('id')}": item
                for item in payload.get("response") or []
            }
            for match in self._parse(payload):
                if match.status is not MatchStatus.FINISHED:
                    continue
                try:
                    found.append((match, map_facts(items[match.id], match)))
                except (AttributeError, KeyError, TypeError, ValueError) as error:
                    logger.warning("Skipping malformed facts of %s: %s", match.id, error)
        return found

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
        # Matches of the day before leave the list, but not while they run or right after
        # their final whistle.
        self._finished_at = {
            match_id: whistle
            for match_id, whistle in self._finished_at.items()
            if now - whistle < self._finished_visible_for
        }
        self._day_fixtures = {
            match_id: match
            for match_id, match in known.items()
            if match_id in self._finished_at or match_id in self._live_ids
        } | {
            match.id: match.with_events_of(known[match.id]) if match.id in known else match
            for match in matches
        }
        if self._day_date != today:
            self._events_requested.clear()
        self._day_loaded_at = time_module.monotonic()
        self._day_date = today

    async def _get_by_ids(self, match_ids: list[str]) -> list[Match]:
        matches: list[Match] = []
        for params in _ids_params(match_ids):
            matches.extend(await self._get_fixtures(params))
        return matches

    async def _get_fixtures(self, params: dict[str, str]) -> list[Match]:
        return self._parse(await self._get(params))

    async def _get(self, params: dict[str, str]) -> dict[str, Any]:
        try:
            response = await self._client.get("/fixtures", params=params)
            response.raise_for_status()
            payload: dict[str, Any] = response.json()
        except (httpx.HTTPError, ValueError) as error:
            raise ProviderError(f"API-Football request failed: {error}") from error
        return payload

    def _parse(self, payload: dict[str, Any]) -> list[Match]:
        return parse_fixtures_response(
            payload,
            registry=self._registry,
            include_logos=self._include_logos,
            include_league_logos=self._include_league_logos,
        )


def _own_ids(match_ids: list[str]) -> list[str]:
    return [i for i in match_ids if i.startswith("af-") and i[3:].isdigit()]


def _ids_params(match_ids: list[str]) -> list[dict[str, str]]:
    """Parameters of the requests for these matches."""
    raw_ids = [match_id.removeprefix("af-") for match_id in match_ids]
    return [
        {"ids": "-".join(raw_ids[start : start + MAX_IDS_PER_REQUEST])}
        for start in range(0, len(raw_ids), MAX_IDS_PER_REQUEST)
    ]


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
    fulltime = (item.get("score") or {}).get("fulltime") or {}
    goals = item.get("goals") or {}
    score = Score(home=goals.get("home") or 0, away=goals.get("away") or 0)
    fulltime_score = (
        Score(home=fulltime["home"], away=fulltime["away"])
        if fulltime.get("home") is not None and fulltime.get("away") is not None
        else None
    )
    return Match(
        id=f"af-{fixture['id']}",
        league=league.key,
        kickoff=datetime.fromisoformat(fixture["date"]),
        status=status,
        minute=minute if status.phase is Phase.LIVE else None,
        added_time=added if status.phase is Phase.LIVE else None,
        home=_team(item["teams"]["home"], include_logos),
        away=_team(item["teams"]["away"], include_logos),
        score=score,
        halftime_score=(
            Score(home=halftime["home"], away=halftime["away"])
            if halftime.get("home") is not None
            else None
        ),
        fulltime_score=fulltime_score,
        score_counts=_score_counts(status_info.get("short"), status, goals, fulltime_score),
        awarded=status_info.get("short") in NOT_PLAYED_OUT,
        score_known=goals.get("home") is not None and goals.get("away") is not None,
        kickoff_known=status_info.get("short") != "TBD",
        kicked_off=bool(status_info.get("elapsed")) or status_info.get("short") == "ABD",
        venue=_venue(fixture.get("venue")),
        red_cards=_red_cards(events, home_id),
        goals=_goals(events, home_id, score),
        timeline=map_timeline(events, home_id, score),
    )


def _score_counts(
    short: str | None, status: MatchStatus, goals: dict[str, Any], fulltime_score: Score | None
) -> bool:
    """See `Match.score_counts`."""
    if short in NOT_PLAYED_OUT:
        return False
    if short in BEYOND_90_MINUTES:
        return fulltime_score is not None
    return status is not MatchStatus.FINISHED or (
        goals.get("home") is not None and goals.get("away") is not None
    )


def _venue(raw: object) -> Venue | None:
    """The stadium from `{"name": ..., "city": ...}`; None without a name."""
    name = _name(raw)
    if name is None or not isinstance(raw, dict):
        return None
    city = raw.get("city")
    return Venue(name=name, city=city.strip() or None if isinstance(city, str) else None)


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


def _event_type(event: dict[str, Any]) -> str:
    return (event.get("type") or "").strip().lower()


def _event_detail(event: dict[str, Any]) -> str:
    return (event.get("detail") or "").strip().lower()


def _event_time(event: dict[str, Any]) -> tuple[int, int | None]:
    """(minute, stoppage time) of an event; minute 0 when unknown."""
    time_info = event.get("time") or {}
    minute, added = time_info.get("elapsed"), time_info.get("extra")
    return (
        minute if isinstance(minute, int) else 0,
        added if isinstance(added, int) and added > 0 else None,
    )


def _is_shootout_kick(event: dict[str, Any]) -> bool:
    """True for a kick of a penalty shootout, scored or missed. It is never a match goal."""
    comments = (event.get("comments") or "").lower()
    return _event_type(event) == "goal" and "penalty shootout" in comments


def _is_goal(event: dict[str, Any]) -> bool:
    """True for a goal in play (penalties and own goals too), even if VAR takes it back later."""
    return (
        _event_type(event) == "goal"
        and "missed" not in _event_detail(event)
        and not _is_shootout_kick(event)
    )


def _goal_side(event: dict[str, Any], home_id: int) -> Side:
    """The team a goal counts for."""
    side = _side(event, home_id)
    if "own goal" in _event_detail(event):
        # TODO: confirm with real data whether API-Football reports the
        # own goal under the conceding team; we credit the other side.
        return Side.AWAY if side is Side.HOME else Side.HOME
    return side


def _goals(events: list[dict[str, Any]], home_id: int, score: Score) -> tuple[Goal, ...]:
    """Goals from the event list, without those taken back by VAR (see `_cancelled_goals`)."""
    cancelled = _cancelled_goals(events, home_id, score)
    goals: list[Goal] = []
    for index, event in enumerate(events):
        if not _is_goal(event) or index in cancelled:
            continue
        detail = _event_detail(event)
        kind = GoalKind.NORMAL
        if "own goal" in detail:
            kind = GoalKind.OWN_GOAL
        elif "penalty" in detail:
            kind = GoalKind.PENALTY
        minute, added = _event_time(event)
        goals.append(
            Goal(
                side=_goal_side(event, home_id),
                minute=minute,
                added_time=added,
                scorer=_name(event.get("player")),
                kind=kind,
            )
        )
    return tuple(goals)


def _takes_goal_back(event: dict[str, Any]) -> bool:
    """True for the VAR details "Goal cancelled" and "Goal Disallowed - ..."."""
    detail = _event_detail(event)
    return _event_type(event) == "var" and (
        "goal cancelled" in detail or "goal disallowed" in detail
    )


def _cancelled_goals(events: list[dict[str, Any]], home_id: int, score: Score) -> frozenset[int]:
    """Indices in `events` of the goals that VAR took back.

    A side only loses as many goals as it has listed beyond its score: the
    disallowed goal may be missing from the list, and then every listed goal
    counts. VAR events are matched to the goals they may mean (see
    `_goals_meant_by`), closest in time first, goals before the event preferred.
    """
    cancelled: set[int] = set()
    for side in Side:
        goals = [i for i, e in enumerate(events) if _is_goal(e) and _goal_side(e, home_id) is side]
        excess = len(goals) - score.get(side)
        pairs = sorted(
            (_time_distance(events[goal], var_event), goal, var)
            for var, var_event in enumerate(events)
            if _takes_goal_back(var_event) and _side(var_event, home_id) is side
            for goal in _goals_meant_by(var_event, goals, events)
        )
        matched: set[int] = set()
        for _, goal, var in pairs:
            if len(matched) >= excess:
                break
            if goal not in cancelled and var not in matched:
                cancelled.add(goal)
                matched.add(var)
    return frozenset(cancelled)


def _goals_meant_by(
    var_event: dict[str, Any], goals: list[int], events: list[dict[str, Any]]
) -> list[int]:
    """The goals a VAR event may take back.

    If it names a player: the goals by that player, else those without a scorer.
    If it names nobody: all.
    """
    player = _var_player(var_event)
    if player is None:
        return goals
    scorers = {goal: _name(events[goal].get("player")) for goal in goals}
    return [goal for goal in goals if scorers[goal] == player] or [
        goal for goal in goals if scorers[goal] is None
    ]


def _time_distance(goal: dict[str, Any], var_event: dict[str, Any]) -> tuple[bool, int]:
    """Sort key: (goal is later than the VAR event, minutes between them)."""
    goal_minute, goal_added = _event_time(goal)
    var_minute, var_added = _event_time(var_event)
    goal_time, var_time = (goal_minute, goal_added or 0), (var_minute, var_added or 0)
    return goal_time > var_time, abs(sum(var_time) - sum(goal_time))


def _name(raw: object) -> str | None:
    """A name from `{"name": ...}`, or None when missing or blank."""
    if not isinstance(raw, dict):
        return None
    name = raw.get("name")
    return name.strip() if isinstance(name, str) and name.strip() else None


def _var_player(var_event: dict[str, Any]) -> str | None:
    """The player a VAR event names; the placeholder "Var" is no name."""
    player = _name(var_event.get("player"))
    return player if player and player.lower() != "var" else None


def map_timeline(
    events: list[dict[str, Any]], home_id: int, score: Score
) -> tuple[TimelineEvent, ...]:
    """All events of a fixture as a chronological timeline.

    Mapping of API-Football `type` / `detail`:

    * Goal / Normal Goal, Penalty, Own Goal, Missed Penalty. Own goals are
      credited to the other team, like the score (see `_goals`).
    * Goal with the comment "Penalty Shootout": a scored or missed shootout kick.
    * Card / Yellow Card, Second Yellow card, Red Card.
    * subst: `player` is the player coming off, `assist` the one coming on
      (API-Football's convention; verify with real responses).
    * Var: kept with its detail; goals it takes back are marked as cancelled
      (see `_cancelled_goals`).

    Unknown types are skipped. Missing names stay None.
    """
    cancelled = _cancelled_goals(events, home_id, score)
    timeline: list[TimelineEvent] = []
    for index, event in enumerate(events):
        event_type = _event_type(event)
        detail = _event_detail(event)
        side = _side(event, home_id)
        minute, added = _event_time(event)
        player = _name(event.get("player"))
        assist = _name(event.get("assist"))
        entry: TimelineEvent | None = None
        if event_type == "goal":
            missed = "missed" in detail
            if _is_shootout_kick(event):
                kind = TimelineKind.SHOOTOUT_MISSED if missed else TimelineKind.SHOOTOUT_SCORED
            elif missed:
                kind = TimelineKind.MISSED_PENALTY
            elif "own goal" in detail:
                kind = TimelineKind.OWN_GOAL
                side = _goal_side(event, home_id)
            elif "penalty" in detail:
                kind = TimelineKind.PENALTY_GOAL
            else:
                kind = TimelineKind.GOAL
            entry = TimelineEvent(
                kind=kind,
                side=side,
                minute=minute,
                added_time=added,
                player=player,
                assist=assist if kind is TimelineKind.GOAL else None,
                cancelled=index in cancelled,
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
            entry = TimelineEvent(
                kind=TimelineKind.VAR,
                side=side,
                minute=minute,
                added_time=added,
                player=_var_player(event),
                detail=(event.get("detail") or "").strip() or None,
            )
        if entry is not None:
            timeline.append(entry)
    # Chronological; the provider's order breaks ties (stable sort).
    timeline.sort(key=lambda e: (e.minute, e.added_time or 0))
    return tuple(timeline)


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


def map_facts(item: dict[str, Any], match: Match) -> MatchFacts:
    """Facts of a finished match from its entry in a `/fixtures?ids=` response.

    `statistics` is a list per team of `{"type": ..., "value": ...}`, `players` a list per
    team of players with one `statistics` entry each. Both are empty for competitions
    without that coverage.
    """
    home_id = item["teams"]["home"]["id"]
    events = item.get("events") or []
    statistics = {
        _team_side(team, home_id): {
            str(entry.get("type")).strip().lower(): entry.get("value")
            for entry in team.get("statistics") or []
        }
        for team in item.get("statistics") or []
    }
    shots = _team_numbers(statistics, "total shots")
    on_target = _team_numbers(statistics, "shots on goal")
    cards = None
    if len(statistics) == 2:
        cards = checked_cards(
            _card_facts(events, home_id),
            {side: _number(statistics[side].get("yellow cards")) for side in Side},
            {side: _number(statistics[side].get("red cards")) for side in Side},
        )
    short = item["fixture"]["status"].get("short")
    return MatchFacts(
        score=match.score,
        extra_time=short in BEYOND_90_MINUTES,
        goals=_checked_goal_facts(events, home_id, item["teams"]["away"]["id"], match),
        cards=cards,
        corners=_team_numbers(statistics, "corner kicks"),
        shots=shots,
        shots_on_target=on_target,
        players=tuple(
            player
            for team in item.get("players") or []
            for player in _player_facts(team, home_id, events, shots, on_target)
        ),
    )


def _team_side(raw: dict[str, Any], home_id: int) -> Side:
    return Side.HOME if raw["team"]["id"] == home_id else Side.AWAY


def _number(raw: object) -> int | None:
    return raw if isinstance(raw, int) and not isinstance(raw, bool) else None


def _team_numbers(statistics: dict[Side, dict[str, object]], kind: str) -> Score | None:
    """A statistic of both teams. Null may mean zero or unknown, so it counts as unknown."""
    numbers = [_number(statistics.get(side, {}).get(kind)) for side in (Side.HOME, Side.AWAY)]
    home, away = numbers
    return Score(home=home, away=away) if home is not None and away is not None else None


def _player_key(raw: object) -> str | None:
    """The player's id; events and the squad spell names differently."""
    player_id = raw.get("id") if isinstance(raw, dict) else None
    return f"af-{player_id}" if _number(player_id) else None


def _checked_goal_facts(
    events: list[dict[str, Any]], home_id: int, away_id: int, match: Match
) -> tuple[GoalFact, ...] | None:
    """The goals, None if they do not fit the scores of the match.

    Own goals may be listed for the team that gets them or for the other one (see
    `_goal_side`), so both are tried.
    """
    swapped = [
        event | {"team": {"id": away_id if _side(event, home_id) is Side.HOME else home_id}}
        if _is_goal(event) and "own goal" in _event_detail(event)
        else event
        for event in events
    ]
    fitting = {
        goals
        for listed in (events, swapped)
        if (
            goals := checked_goals(
                _goal_facts(listed, home_id, match.score),
                match.score,
                match.fulltime_score or match.score,
                match.halftime_score,
            )
        )
        is not None
    }
    return fitting.pop() if len(fitting) == 1 else None


def _goal_facts(
    events: list[dict[str, Any]], home_id: int, score: Score
) -> list[tuple[Side, GoalFact]]:
    cancelled = _cancelled_goals(events, home_id, score)
    goals = [
        (index, event)
        for index, event in enumerate(events)
        if _is_goal(event) and index not in cancelled
    ]
    goals.sort(key=lambda goal: (_event_time(goal[1])[0], _event_time(goal[1])[1] or 0))
    return [
        (
            _goal_side(event, home_id),
            GoalFact(
                minute=_event_time(event)[0],
                player=_player_key(event.get("player")),
                own_goal="own goal" in _event_detail(event),
            ),
        )
        for _, event in goals
    ]


def _card_facts(events: list[dict[str, Any]], home_id: int) -> list[CardFact]:
    cards = []
    for event in events:
        detail = _event_detail(event)
        if _event_type(event) != "card":
            continue
        kind = "second_yellow" if "second yellow" in detail else "red" if "red" in detail else None
        if kind is None and "yellow" not in detail:
            continue
        cards.append(
            CardFact(
                side=_side(event, home_id),
                minute=_event_time(event)[0],
                player=_player_key(event.get("player")),
                kind=kind or "yellow",
            )
        )
    return cards


def _player_facts(
    team: dict[str, Any],
    home_id: int,
    events: list[dict[str, Any]],
    shots: Score | None,
    on_target: Score | None,
) -> list[PlayerFacts]:
    """The squad of one team.

    A player without shots often has null instead of 0. That counts as 0 only if the other
    players' shots add up to the team's.
    """
    side = _team_side(team, home_id)
    squad = []
    for raw in team.get("players") or []:
        key, name = _player_key(raw.get("player")), _name(raw.get("player"))
        if key is not None and name is not None:
            squad.append((key, name, (raw.get("statistics") or [{}])[0]))

    def numbers(kind: str, total: Score | None) -> list[int | None]:
        known = [_number((stats.get("shots") or {}).get(kind)) for _, _, stats in squad]
        complete = total is not None and sum(n or 0 for n in known) == total.get(side)
        return [0 if n is None and complete else n for n in known]

    players = []
    for (key, name, stats), taken, on in zip(
        squad, numbers("total", shots), numbers("on", on_target), strict=True
    ):
        in_events = {
            other
            for event in events
            for field in ("player", "assist")
            if _player_key(event.get(field)) == key and (other := _name(event.get(field)))
        }
        games = stats.get("games") or {}
        minutes = _number(games.get("minutes")) or 0
        players.append(
            PlayerFacts(
                key=key,
                side=side,
                names=(name, *sorted(in_events - {name})),
                minutes=minutes,
                started=minutes > 0 and games.get("substitute") is False,
                shots=taken,
                shots_on_target=on,
            )
        )
    return players
