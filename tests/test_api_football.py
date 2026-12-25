"""Tests for the API-Football response mapping and provider (no network)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import httpx
import pytest

from backend.config import ProviderName, Settings
from backend.models import GoalKind, MatchStatus, Score, Side
from backend.providers import ApiFootballProvider, MockProvider, ProviderError, create_provider
from backend.providers.api_football import is_allowed_logo_url, parse_fixtures_response

FIXTURE = Path(__file__).parent / "fixtures" / "api_football_live.json"


def payload() -> dict[str, Any]:
    return json.loads(FIXTURE.read_text(encoding="utf-8"))  # type: ignore[no-any-return]


def test_maps_followed_leagues_only() -> None:
    [match] = parse_fixtures_response(payload())
    assert match.id == "af-1001"
    assert match.league == "bl1"
    assert match.status is MatchStatus.SECOND_HALF
    assert (match.minute, match.added_time) == (90, 3)
    assert match.score == Score(home=2, away=1)
    assert match.halftime_score == Score(home=1, away=0)
    assert match.red_cards == Score(home=0, away=1)


def test_goal_list_skips_missed_penalties_and_var_cancellations() -> None:
    [match] = parse_fixtures_response(payload())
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
    [match] = parse_fixtures_response(data)
    assert [(g.minute, g.scorer) for g in match.goals] == [(21, "B")]


def test_var_cancellation_without_player_takes_the_latest_earlier_goal() -> None:
    data = payload()
    fixture = data["response"][0]
    home = fixture["teams"]["home"]["id"]
    fixture["events"] = [
        _event(20, home, "A", "Goal", "Normal Goal"),
        _event(22, home, "Var", "Var", "Goal cancelled"),
        _event(25, home, "B", "Goal", "Normal Goal"),
    ]
    [match] = parse_fixtures_response(data)
    assert [(g.minute, g.scorer) for g in match.goals] == [(25, "B")]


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
    assert [m.id for m in matches] == ["af-1001"]
    assert "date" in requests[0] and "live" in requests[1]
    # Second poll: day fixtures are cached, only the live endpoint is called.
    await provider.fetch_matches()
    assert len(requests) == 3 and "live" in requests[2]
    await provider.aclose()


async def test_day_refresh_keeps_event_data_of_matches_finished_via_ids() -> None:
    def with_status(short: str, *, events: bool) -> dict[str, Any]:
        data = payload()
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
            return httpx.Response(200, json=payload() if live_running else {"response": []})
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
    await provider.aclose()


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
    [match] = parse_fixtures_response(payload())
    assert match.home.logo == "https://media.api-sports.io/football/teams/157.png"
    assert match.away.logo is None  # plain http is rejected


def test_crests_can_be_switched_off() -> None:
    [match] = parse_fixtures_response(payload(), include_logos=False)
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
