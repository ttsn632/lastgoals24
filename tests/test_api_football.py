"""Tests for the API-Football response mapping and provider (no network)."""

from __future__ import annotations

import json
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest

from backend.config import ProviderName, Settings
from backend.diff_engine import diff_match
from backend.leagues import DYNAMIC_PALETTE, TOP_LEAGUES_BY_KEY, LeagueRegistry
from backend.models import EventType, GoalKind, Match, MatchStatus, Score, Side, TimelineKind
from backend.providers import ApiFootballProvider, MockProvider, ProviderError, create_provider
from backend.providers.api_football import (
    is_allowed_logo_url,
    map_timeline,
    parse_fixtures_response,
)
from backend.store import MatchStore
from tests.conftest import NOW

FIXTURE = Path(__file__).parent / "fixtures" / "api_football_live.json"


def payload() -> dict[str, Any]:
    return json.loads(FIXTURE.read_text(encoding="utf-8"))  # type: ignore[no-any-return]


def bundesliga_only() -> dict[str, Any]:
    """The sample payload with only its Bundesliga fixture (id 1001)."""
    data = payload()
    data["response"] = data["response"][:1]
    return data


def first(matches: list[Match]) -> Match:
    """The Bundesliga match af-1001 from a parsed sample payload."""
    return next(match for match in matches if match.id == "af-1001")


def test_maps_every_competition_not_only_top_leagues() -> None:
    matches = parse_fixtures_response(payload())
    assert [(m.id, m.league) for m in matches] == [("af-1001", "bl1"), ("af-2002", "af290")]


def test_unknown_league_is_created_from_the_response() -> None:
    registry = LeagueRegistry()
    parse_fixtures_response(payload(), registry=registry)
    league = registry.get("af290")
    assert league is not None
    assert (league.name, league.country, league.flag, league.api_football_id) == (
        "Persian Gulf Pro League",
        "Iran",
        "ir",
        290,
    )
    assert not league.top and league.sort_order == 0
    assert league.color in DYNAMIC_PALETTE
    assert league.logo == "https://media.api-sports.io/football/leagues/290.png"
    # Seen again: same league object, same key and colour.
    parse_fixtures_response(payload(), registry=registry)
    assert registry.get("af290") == league


def test_top_league_keeps_its_fixed_definition_and_gets_the_logo() -> None:
    registry = LeagueRegistry()
    data = payload()
    data["response"][0]["league"]["name"] = "1. Bundesliga (renamed)"
    parse_fixtures_response(data, registry=registry)
    bundesliga = registry.get("bl1")
    assert bundesliga is not None
    assert bundesliga.model_copy(update={"logo": None}) == TOP_LEAGUES_BY_KEY["bl1"]
    assert bundesliga.logo == "https://media.api-sports.io/football/leagues/78.png"


def test_league_logos_only_from_the_image_host_and_can_be_switched_off() -> None:
    data = payload()
    data["response"][1]["league"]["logo"] = "https://evil.example/290.png"
    registry = LeagueRegistry()
    parse_fixtures_response(data, registry=registry)
    league = registry.get("af290")
    assert league is not None and league.logo is None
    off = LeagueRegistry()
    parse_fixtures_response(payload(), registry=off, include_league_logos=False)
    assert all(league.logo is None for league in off.all().values())


def test_fixture_without_league_id_is_skipped() -> None:
    data = payload()
    data["response"][1]["league"] = {"name": "kaputt"}
    assert [m.id for m in parse_fixtures_response(data)] == ["af-1001"]


def test_maps_a_live_match() -> None:
    match = first(parse_fixtures_response(payload()))
    assert match.id == "af-1001"
    assert match.league == "bl1"
    assert match.status is MatchStatus.SECOND_HALF
    assert (match.minute, match.added_time) == (90, 3)
    assert match.score == Score(home=2, away=1)
    assert match.halftime_score == Score(home=1, away=0)
    assert match.red_cards == Score(home=0, away=1)


def test_goal_list_skips_missed_penalties_and_var_cancellations() -> None:
    match = first(parse_fixtures_response(payload()))
    assert [(g.side, g.minute, g.scorer, g.kind) for g in match.goals] == [
        (Side.HOME, 12, "Spieler A", GoalKind.NORMAL),
        (Side.AWAY, 61, "Spieler D", GoalKind.PENALTY),
        (Side.HOME, 90, "Spieler F", GoalKind.NORMAL),
    ]
    assert match.goals[-1].added_time == 2


def _event(minute: int, team: int, player: str, type_: str, detail: str) -> dict[str, Any]:
    return {
        "time": {"elapsed": minute, "extra": None},
        "team": {"id": team},
        "player": {"name": player},
        "type": type_,
        "detail": detail,
    }


def test_var_cancellation_removes_the_named_goal_not_the_newest() -> None:
    data = payload()
    fixture = data["response"][0]
    home = fixture["teams"]["home"]["id"]
    fixture["goals"] = {"home": 1, "away": 0}
    fixture["events"] = [
        _event(20, home, "A", "Goal", "Normal Goal"),
        _event(21, home, "B", "Goal", "Normal Goal"),
        _event(22, home, "A", "Var", "Goal cancelled"),
    ]
    match = first(parse_fixtures_response(data))
    assert [(g.minute, g.scorer) for g in match.goals] == [(21, "B")]


@pytest.mark.parametrize("detail", ["Goal cancelled", "Goal Disallowed - offside"])
def test_goal_taken_back_by_var_is_gone_and_struck_through(detail: str) -> None:
    data = payload()
    fixture = data["response"][0]
    home = fixture["teams"]["home"]["id"]
    fixture["goals"] = {"home": 1, "away": 0}
    fixture["events"] = [
        _event(20, home, "A", "Goal", "Normal Goal"),
        _event(21, home, "A", "Var", detail),
        _event(50, home, "B", "Goal", "Normal Goal"),
    ]
    match = first(parse_fixtures_response(data))
    assert [goal.scorer for goal in match.goals] == ["B"]
    assert [(e.kind, e.cancelled) for e in match.timeline] == [
        (TimelineKind.GOAL, True),
        (TimelineKind.VAR, False),
        (TimelineKind.GOAL, False),
    ]


def test_var_cancellation_without_player_takes_the_latest_earlier_goal() -> None:
    data = payload()
    fixture = data["response"][0]
    home = fixture["teams"]["home"]["id"]
    fixture["goals"] = {"home": 1, "away": 0}
    fixture["events"] = [
        _event(20, home, "A", "Goal", "Normal Goal"),
        _event(22, home, "Var", "Var", "Goal cancelled"),
        _event(25, home, "B", "Goal", "Normal Goal"),
    ]
    match = first(parse_fixtures_response(data))
    assert [(g.minute, g.scorer) for g in match.goals] == [(25, "B")]


@pytest.mark.parametrize("detail", ["Goal cancelled", "Goal Disallowed - offside"])
@pytest.mark.parametrize(
    ("scorer", "var_player", "taken_back"),
    [
        ("A", "B", False),  # B's goal is not in the list: A's goal stays
        ("A", " A ", True),
        ("", "B", True),  # the goal has no scorer yet
        ("A", "Var", True),
        ("A", "", True),
    ],
)
def test_named_var_cancellation_never_takes_back_another_scorers_goal(
    detail: str, scorer: str, var_player: str, taken_back: bool
) -> None:
    data = payload()
    fixture = data["response"][0]
    home = fixture["teams"]["home"]["id"]
    fixture["goals"] = {"home": 0, "away": 0}
    fixture["events"] = [
        _event(10, home, scorer, "Goal", "Normal Goal"),
        _event(40, home, var_player, "Var", detail),
    ]
    match = first(parse_fixtures_response(data))
    assert len(match.goals) == (0 if taken_back else 1)
    assert [(e.kind, e.cancelled) for e in match.timeline] == [
        (TimelineKind.GOAL, taken_back),
        (TimelineKind.VAR, False),
    ]


@pytest.mark.parametrize("detail", ["Goal cancelled", "Goal Disallowed - offside"])
@pytest.mark.parametrize(("scorer", "var_player"), [("A", "A"), ("A", "Var"), ("", "B")])
def test_var_never_takes_back_a_goal_the_score_still_counts(
    detail: str, scorer: str, var_player: str
) -> None:
    data = bundesliga_only()
    fixture = data["response"][0]
    fixture["goals"] = {"home": 1, "away": 0}
    fixture["events"] = [
        _event(10, HOME, scorer, "Goal", "Normal Goal"),
        _event(40, HOME, var_player, "Var", detail),
    ]
    before = first(parse_fixtures_response(data))
    assert [goal.minute for goal in before.goals] == [10]
    assert [e.cancelled for e in before.timeline] == [False, False]

    fixture["goals"] = {"home": 2, "away": 0}
    fixture["events"].append(_event(60, HOME, "C", "Goal", "Normal Goal"))
    after = first(parse_fixtures_response(data))
    [goal] = diff_match(before, after, NOW)
    assert (goal.type, goal.minute, goal.player) == (EventType.GOAL, 60, "C")


def test_var_events_take_back_the_closest_goals_first() -> None:
    data = bundesliga_only()
    fixture = data["response"][0]
    fixture["goals"] = {"home": 1, "away": 0}
    fixture["events"] = [
        _event(10, HOME, "A", "Goal", "Normal Goal"),
        _event(40, HOME, "A", "Var", "Goal Disallowed - offside"),  # that goal is not listed
        _event(50, HOME, "B", "Goal", "Normal Goal"),
        _event(51, HOME, "B", "Var", "Goal cancelled"),
    ]
    match = first(parse_fixtures_response(data))
    assert [goal.scorer for goal in match.goals] == ["A"]
    assert [e.player for e in match.timeline if e.cancelled] == ["B"]


def test_shootout_kicks_are_no_goals_and_have_their_own_kinds() -> None:
    def kick(number: int, team: int, detail: str) -> dict[str, Any]:
        event = raw_event(120, team, "Goal", detail, f"K{number}", extra=number)
        return event | {"comments": "Penalty Shootout"}

    data = bundesliga_only()
    fixture = data["response"][0]
    fixture["fixture"]["status"] = {"short": "P", "elapsed": 120, "extra": None}
    fixture["goals"] = {"home": 1, "away": 1}
    fixture["events"] = [
        raw_event(30, HOME, "Goal", "Penalty", "A"),
        raw_event(60, AWAY, "Goal", "Normal Goal", "B"),
        raw_event(110, AWAY, "Goal", "Missed Penalty", "C"),
        raw_event(115, HOME, "Var", "Goal Disallowed - offside", "A"),
    ]
    before = first(parse_fixtures_response(data))
    fixture["events"] += [
        kick(1, HOME, "Penalty"),
        kick(2, AWAY, "Missed Penalty"),
        kick(3, HOME, "Missed Penalty"),
        kick(4, AWAY, "Penalty"),
    ]
    match = first(parse_fixtures_response(data))
    assert [goal.scorer for goal in match.goals] == ["A", "B"]
    assert match.goals == before.goals
    assert diff_match(before, match, NOW) == []
    assert not any(e.cancelled for e in match.timeline)
    assert [(e.kind, e.side, e.player) for e in match.timeline] == [
        (TimelineKind.PENALTY_GOAL, Side.HOME, "A"),
        (TimelineKind.GOAL, Side.AWAY, "B"),
        (TimelineKind.MISSED_PENALTY, Side.AWAY, "C"),
        (TimelineKind.VAR, Side.HOME, "A"),
        (TimelineKind.SHOOTOUT_SCORED, Side.HOME, "K1"),
        (TimelineKind.SHOOTOUT_MISSED, Side.AWAY, "K2"),
        (TimelineKind.SHOOTOUT_MISSED, Side.HOME, "K3"),
        (TimelineKind.SHOOTOUT_SCORED, Side.AWAY, "K4"),
    ]


def test_api_errors_raise_provider_error() -> None:
    with pytest.raises(ProviderError):
        parse_fixtures_response({"errors": {"token": "Error/Missing application key"}})


async def test_provider_merges_day_fixtures_with_live_data() -> None:
    requests: list[dict[str, str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        params = dict(request.url.params)
        requests.append(params)
        assert request.headers["x-apisports-key"] == "test-key"
        return httpx.Response(200, json=payload())

    client = httpx.AsyncClient(
        base_url="https://api.test",
        transport=httpx.MockTransport(handler),
        headers={"x-apisports-key": "test-key"},
    )
    provider = ApiFootballProvider(
        api_key="test-key", base_url="https://api.test", timezone="Europe/Berlin", client=client
    )
    matches = await provider.fetch_matches()
    assert sorted(m.id for m in matches) == ["af-1001", "af-2002"]
    # Day list and live list for all competitions: no league filter at all.
    assert requests[0] == {"date": requests[0]["date"], "timezone": "Europe/Berlin"}
    assert requests[1] == {"live": "all"}
    assert set(provider.leagues()) >= {"bl1", "af290"}
    # Second poll: day fixtures are cached, only the live endpoint is called.
    await provider.fetch_matches()
    assert len(requests) == 3 and requests[2] == {"live": "all"}
    await provider.aclose()


async def test_day_refresh_keeps_event_data_of_matches_finished_via_ids() -> None:
    def with_status(short: str, *, events: bool) -> dict[str, Any]:
        data = bundesliga_only()
        fixture = data["response"][0]
        fixture["fixture"]["status"] = {"long": short, "short": short, "elapsed": 90, "extra": None}
        if not events:
            fixture.pop("events")
        return data

    live_running = True

    def handler(request: httpx.Request) -> httpx.Response:
        params = dict(request.url.params)
        if "date" in params:
            return httpx.Response(
                200, json=with_status("FT" if not live_running else "2H", events=False)
            )
        if "live" in params:
            return httpx.Response(200, json=bundesliga_only() if live_running else {"response": []})
        assert params["ids"] == "1001"
        return httpx.Response(200, json=with_status("FT", events=True))

    client = httpx.AsyncClient(base_url="https://api.test", transport=httpx.MockTransport(handler))
    provider = ApiFootballProvider(
        api_key="k",
        base_url="https://api.test",
        timezone="Europe/Berlin",
        fixtures_refresh_seconds=0,
        client=client,
    )
    [live] = await provider.fetch_matches()
    assert live.red_cards == Score(home=0, away=1) and len(live.goals) == 3
    live_running = False
    [finished] = await provider.fetch_matches()
    assert finished.status is MatchStatus.FINISHED
    [refreshed] = await provider.fetch_matches()
    assert refreshed.status is MatchStatus.FINISHED
    assert refreshed.red_cards == Score(home=0, away=1)
    assert refreshed.goals == finished.goals and len(refreshed.goals) == 3
    assert refreshed.timeline == finished.timeline and len(refreshed.timeline) == 7
    await provider.aclose()


class FakeApi:
    """A provider on a fake API: a day list per date, a live list and `ids=` answers."""

    def __init__(self, now: datetime) -> None:
        self.now = now
        self.day: dict[str, list[dict[str, Any]]] = {}
        self.live: list[dict[str, Any]] = []
        self.by_id: list[dict[str, Any]] = []
        self.id_requests: list[str] = []
        self.provider = ApiFootballProvider(
            api_key="k",
            base_url="https://api.test",
            timezone="Europe/Berlin",
            fixtures_refresh_seconds=0,
            client=httpx.AsyncClient(
                base_url="https://api.test", transport=httpx.MockTransport(self._answer)
            ),
            clock=lambda: self.now,
        )

    def _answer(self, request: httpx.Request) -> httpx.Response:
        params = request.url.params
        if "ids" in params:
            self.id_requests.append(params["ids"])
            return httpx.Response(200, json={"response": self.by_id})
        items = self.live if "live" in params else self.day.get(params["date"], [])
        return httpx.Response(200, json={"response": items})


def _fixture(status: str, *, events: bool) -> dict[str, Any]:
    [item] = bundesliga_only()["response"]
    item["fixture"]["status"] = {"short": status, "elapsed": 90, "extra": None}
    if not events:
        del item["events"]
    return item  # type: ignore[no-any-return]


async def test_match_finished_around_midnight_stays_for_15_minutes() -> None:
    api = FakeApi(datetime(2026, 12, 25, 22, 50, tzinfo=UTC))  # 23:50 in Berlin
    api.day["2026-12-25"] = api.live = [_fixture("2H", events=True)]
    await api.provider.fetch_matches()
    api.now += timedelta(minutes=5)
    api.live, api.by_id = [], [_fixture("FT", events=True)]
    [finished] = await api.provider.fetch_matches()
    assert finished.status is MatchStatus.FINISHED
    api.now += timedelta(minutes=14)  # 00:09, today's list no longer has the match
    assert await api.provider.fetch_matches() == [finished]
    api.now += timedelta(minutes=1)
    assert await api.provider.fetch_matches() == []
    await api.provider.aclose()


@pytest.mark.parametrize("score", [(0, 0), (1, 0)])
@pytest.mark.parametrize("gap", ["live", "ids", "midnight"])
async def test_empty_event_list_does_not_take_red_cards_back(
    score: tuple[int, int], gap: str
) -> None:
    def fixture(*events: dict[str, Any], status: str = "2H") -> dict[str, Any]:
        item = _fixture(status, events=False)
        item["goals"] = {"home": score[0], "away": score[1]}
        return item | {"events": list(events)}

    yellow = raw_event(20, HOME, "Card", "Yellow Card", "Gelb")
    red = raw_event(55, AWAY, "Card", "Red Card", "Rot")
    second = raw_event(80, AWAY, "Card", "Second Yellow card", "Zwei")
    api = FakeApi(datetime(2026, 12, 25, 22, 50, tzinfo=UTC))  # 23:50 in Berlin
    api.day["2026-12-25"] = [fixture()]
    store = MatchStore()

    async def poll() -> list[EventType]:
        batch = store.apply(await api.provider.fetch_matches(), api.now)
        return [event.type for event in batch.events] if batch else []

    api.live = [fixture(yellow)]
    await poll()
    api.live = [fixture(yellow, red)]
    assert await poll() == [EventType.RED_CARD]
    known = store.matches["af-1001"]

    if gap == "midnight":
        api.now += timedelta(minutes=15)
    if gap == "ids":
        api.live, api.by_id = [], [fixture()]
    else:
        api.live = [fixture()]
    assert await poll() == []
    assert store.matches["af-1001"].red_cards == Score(away=1)
    assert store.matches["af-1001"].timeline == known.timeline

    api.live = [fixture(yellow, red)]
    assert await poll() == []
    assert [(card.player, card.cancelled) for card in store.recent_red_cards] == [("Rot", False)]

    api.live = [fixture(yellow, red, second)]
    assert await poll() == [EventType.RED_CARD]
    api.live = [fixture(yellow, red)]
    assert await poll() == [EventType.RED_CARD_CANCELLED]
    assert [(card.player, card.cancelled) for card in store.recent_red_cards] == [
        ("Rot", False),
        ("Zwei", True),
    ]
    await api.provider.aclose()


async def test_events_are_loaded_at_most_once_per_match_and_day() -> None:
    api = FakeApi(datetime(2026, 12, 25, 17, 0, tzinfo=UTC))
    day_item = _fixture("FT", events=False)
    api.day = {"2026-12-25": [day_item], "2026-12-26": [day_item]}
    [match] = await api.provider.fetch_matches()
    assert match.events_missing
    assert await api.provider.load_events(match.id) is None  # the API has no events yet
    api.by_id = [_fixture("FT", events=True)]
    assert await api.provider.load_events(match.id) is None
    assert api.id_requests == ["1001"]
    api.now += timedelta(days=1)
    await api.provider.fetch_matches()
    loaded = await api.provider.load_events(match.id)
    assert loaded is not None and len(loaded.timeline) == 7
    assert loaded.red_cards == Score(home=0, away=1)
    assert api.id_requests == ["1001", "1001"]
    assert await api.provider.fetch_matches() == [loaded]  # kept over a day refresh
    await api.provider.aclose()


def test_provider_selection() -> None:
    assert isinstance(create_provider(Settings(_env_file=None)), MockProvider)  # type: ignore[call-arg]
    with_key = Settings(_env_file=None, api_football_key="abc")  # type: ignore[call-arg]
    assert with_key.resolved_provider() is ProviderName.API_FOOTBALL
    forced_mock = Settings(_env_file=None, api_football_key="abc", data_provider="mock")  # type: ignore[call-arg]
    assert forced_mock.resolved_provider() is ProviderName.MOCK
    missing_key = Settings(_env_file=None, data_provider="api_football")  # type: ignore[call-arg]
    with pytest.raises(ValueError):
        missing_key.resolved_provider()


def test_crest_urls_only_from_api_football_image_host() -> None:
    match = first(parse_fixtures_response(payload()))
    assert match.home.logo == "https://media.api-sports.io/football/teams/157.png"
    assert match.away.logo is None  # plain http is rejected


def test_crests_can_be_switched_off() -> None:
    match = first(parse_fixtures_response(payload(), include_logos=False))
    assert match.home.logo is None and match.away.logo is None


@pytest.mark.parametrize(
    ("url", "allowed"),
    [
        ("https://media.api-sports.io/football/teams/1.png", True),
        ("http://media.api-sports.io/football/teams/1.png", False),
        ("https://media.api-sports.io.evil.example/1.png", False),
        ("https://user@media.api-sports.io/1.png", False),
        ("javascript:alert(1)", False),
        (None, False),
    ],
)
def test_is_allowed_logo_url(url: object, allowed: bool) -> None:
    assert is_allowed_logo_url(url) is allowed


# --- Timeline ("Spielstatistik") ---------------------------------------------------

HOME, AWAY = 157, 165


def raw_event(
    minute: int,
    team: int,
    type_: str,
    detail: str,
    player: str | None = None,
    assist: str | None = None,
    extra: int | None = None,
) -> dict[str, Any]:
    return {
        "time": {"elapsed": minute, "extra": extra},
        "team": {"id": team},
        "player": {"id": 1, "name": player},
        "assist": {"id": 2 if assist else None, "name": assist},
        "type": type_,
        "detail": detail,
    }


def test_timeline_of_the_sample_fixture_in_order() -> None:
    match = first(parse_fixtures_response(payload()))
    assert [(e.kind, e.side, e.minute, e.added_time, e.player) for e in match.timeline] == [
        (TimelineKind.GOAL, Side.HOME, 12, None, "Spieler A"),
        (TimelineKind.GOAL, Side.AWAY, 30, None, "Spieler B"),
        (TimelineKind.VAR, Side.AWAY, 33, None, None),  # player "Var" is no name
        (TimelineKind.RED_CARD, Side.AWAY, 55, None, "Spieler C"),
        (TimelineKind.PENALTY_GOAL, Side.AWAY, 61, None, "Spieler D"),
        (TimelineKind.MISSED_PENALTY, Side.HOME, 75, None, "Spieler E"),
        (TimelineKind.GOAL, Side.HOME, 90, 2, "Spieler F"),
    ]
    assert [e.cancelled for e in match.timeline] == [False, True, False, False, False, False, False]
    assert match.timeline[2].detail == "Goal cancelled"


def test_timeline_maps_cards_substitutions_assists_and_own_goals() -> None:
    timeline = map_timeline(
        [
            raw_event(9, HOME, "Goal", "Normal Goal", "Scorer", assist="Helper"),
            raw_event(20, AWAY, "Card", "Yellow Card", "Booked"),
            raw_event(31, AWAY, "Goal", "Own Goal", "Unlucky"),
            raw_event(45, HOME, "Card", "Yellow Card", "Late", extra=2),
            raw_event(46, HOME, "subst", "Substitution 1", "Tired", assist="Fresh"),
            raw_event(70, AWAY, "Card", "Second Yellow card", "Booked"),
            raw_event(80, HOME, "Card", "Red Card", "Rash"),
            raw_event(85, AWAY, "Var", "Penalty confirmed"),
        ],
        HOME,
        Score(home=9, away=9),
    )
    rows = [
        (e.kind, e.side, e.minute, e.added_time, e.player, e.assist, e.player_off, e.detail)
        for e in timeline
    ]
    assert rows == [
        (TimelineKind.GOAL, Side.HOME, 9, None, "Scorer", "Helper", None, None),
        (TimelineKind.YELLOW_CARD, Side.AWAY, 20, None, "Booked", None, None, None),
        # Own goal by an away player counts for the home team, like the score.
        (TimelineKind.OWN_GOAL, Side.HOME, 31, None, "Unlucky", None, None, None),
        (TimelineKind.YELLOW_CARD, Side.HOME, 45, 2, "Late", None, None, None),
        # API-Football: `player` comes off, `assist` comes on.
        (TimelineKind.SUBSTITUTION, Side.HOME, 46, None, "Fresh", None, "Tired", None),
        (TimelineKind.SECOND_YELLOW, Side.AWAY, 70, None, "Booked", None, None, None),
        (TimelineKind.RED_CARD, Side.HOME, 80, None, "Rash", None, None, None),
        (TimelineKind.VAR, Side.AWAY, 85, None, None, None, None, "Penalty confirmed"),
    ]


def test_timeline_leaves_missing_names_out_and_skips_unknown_types() -> None:
    timeline = map_timeline(
        [
            {"time": {"elapsed": 5}, "team": {"id": HOME}, "type": "Goal", "detail": "Normal Goal"},
            raw_event(10, AWAY, "Card", "Yellow Card", "  "),
            raw_event(11, AWAY, "Comment", "Something"),
            raw_event(12, AWAY, "Card", "Card upgrade"),
            {"team": {"id": AWAY}, "type": "subst", "detail": "Substitution 1"},
        ],
        HOME,
        Score(home=9, away=9),
    )
    assert [(e.kind, e.minute, e.player, e.assist, e.player_off) for e in timeline] == [
        (TimelineKind.SUBSTITUTION, 0, None, None, None),
        (TimelineKind.GOAL, 5, None, None, None),
        (TimelineKind.YELLOW_CARD, 10, None, None, None),
    ]


def test_timeline_is_sorted_by_minute_and_stoppage_time() -> None:
    timeline = map_timeline(
        [
            raw_event(46, HOME, "Card", "Yellow Card", "B"),
            raw_event(45, HOME, "Card", "Yellow Card", "A", extra=3),
            raw_event(10, AWAY, "Card", "Yellow Card", "C"),
        ],
        HOME,
        Score(home=9, away=9),
    )
    assert [e.player for e in timeline] == ["C", "A", "B"]


def test_yellow_cards_are_only_in_the_timeline_not_in_the_row() -> None:
    data = bundesliga_only()
    data["response"][0]["events"].append(raw_event(80, HOME, "Card", "Yellow Card", "Gelb"))
    match = first(parse_fixtures_response(data))
    assert match.red_cards == Score(home=0, away=1)
    assert any(e.kind is TimelineKind.YELLOW_CARD for e in match.timeline)


def test_score_after_90_minutes_is_kept_apart_from_extra_time() -> None:
    data = bundesliga_only()
    assert first(parse_fixtures_response(data)).fulltime_score is None  # still running
    fixture = data["response"][0]
    fixture["fixture"]["status"]["short"] = "AET"
    fixture["goals"] = {"home": 2, "away": 1}
    fixture["score"]["fulltime"] = {"home": 1, "away": 1}
    match = first(parse_fixtures_response(data))
    assert (match.score, match.fulltime_score) == (Score(home=2, away=1), Score(home=1, away=1))


@pytest.mark.parametrize(
    ("short", "goals", "fulltime", "counts"),
    [
        ("FT", (2, 1), (2, 1), True),
        ("FT", (2, 1), (None, None), True),
        ("FT", (None, None), (None, None), False),
        ("WO", (None, None), (None, None), False),
        ("AWD", (3, 0), (3, 0), False),
        ("AET", (2, 1), (1, 1), True),
        ("AET", (2, 1), (None, None), False),
        ("2H", (1, 0), (None, None), True),
        ("NS", (None, None), (None, None), True),
    ],
)
def test_only_a_played_out_score_counts_for_bets(
    short: str, goals: tuple[int, int], fulltime: tuple[int, int], counts: bool
) -> None:
    data = bundesliga_only()
    fixture = data["response"][0]
    fixture["fixture"]["status"]["short"] = short
    fixture["goals"] = {"home": goals[0], "away": goals[1]}
    fixture["score"]["fulltime"] = {"home": fulltime[0], "away": fulltime[1]}
    assert first(parse_fixtures_response(data)).score_counts is counts


@pytest.mark.parametrize(
    ("short", "awarded"), [("WO", True), ("AWD", True), ("AET", False), ("PEN", False)]
)
def test_only_walkovers_and_awards_are_awarded(short: str, awarded: bool) -> None:
    data = bundesliga_only()
    fixture = data["response"][0]
    fixture["fixture"]["status"]["short"] = short
    fixture["score"]["fulltime"] = {"home": None, "away": None}
    match = first(parse_fixtures_response(data))
    assert match.awarded is awarded
    assert "awarded" not in match.model_dump()


def test_stadium_and_missing_result_for_the_match_page() -> None:
    data = bundesliga_only()
    fixture = data["response"][0]
    assert first(parse_fixtures_response(data)).venue is None
    fixture["fixture"]["venue"] = {"id": 1, "name": "Allianz Arena", "city": "München"}
    match = first(parse_fixtures_response(data))
    assert match.venue is not None
    assert (match.venue.name, match.venue.city) == ("Allianz Arena", "München")
    assert match.score_known
    fixture["fixture"]["venue"] = {"id": None, "name": None, "city": None}
    fixture["fixture"]["status"]["short"] = "FT"
    fixture["goals"] = {"home": None, "away": None}
    match = first(parse_fixtures_response(data))
    assert match.venue is None
    assert not match.score_known
    assert not {"venue", "score_known"} & match.model_dump().keys()  # not for browsers


@pytest.mark.parametrize(
    ("short", "elapsed", "kicked_off"),
    [
        ("NS", None, False),
        ("PST", None, False),
        ("CANC", None, False),
        ("CANC", 30, True),
        ("ABD", None, True),
        ("SUSP", 30, True),
    ],
)
def test_kicked_off(short: str, elapsed: int | None, kicked_off: bool) -> None:
    data = bundesliga_only()
    item = data["response"][0]
    item["fixture"]["status"] = {"short": short, "elapsed": elapsed}
    item["goals"] = {"home": None, "away": None}
    match = first(parse_fixtures_response(data))
    assert match.kicked_off is kicked_off
    assert match.score_known is (short != "ABD")
    assert "kicked_off" not in match.model_dump()  # not for browsers


def test_open_date() -> None:
    data = bundesliga_only()
    status = data["response"][0]["fixture"]["status"]
    for short, known in (("NS", True), ("PST", True), ("TBD", False)):
        status["short"] = short
        match = first(parse_fixtures_response(data))
        assert match.kickoff_known is known
        assert "kickoff_known" not in match.model_dump()  # not for browsers


async def test_other_days_and_single_matches_for_bet_slips() -> None:
    asked: list[dict[str, str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        asked.append(dict(request.url.params))
        return httpx.Response(200, json=payload())

    client = httpx.AsyncClient(base_url="https://api.test", transport=httpx.MockTransport(handler))
    provider = ApiFootballProvider(
        api_key="test-key", base_url="https://api.test", timezone="Europe/Berlin", client=client
    )
    day = await provider.fetch_day(date(2026, 12, 27))
    single = await provider.fetch_by_ids(["af-1001", "mock-3", "af-x"])
    await provider.aclose()
    assert {match.id for match in day} == {"af-1001", "af-2002"}
    assert single
    assert asked == [{"date": "2026-12-27", "timezone": "Europe/Berlin"}, {"ids": "1001"}]
