"""Facts of finished matches from API-Football and in mock mode."""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest

from backend.match_facts import MatchFacts
from backend.models import Match, MatchStatus, Score
from backend.providers import ApiFootballProvider, MockProvider, ProviderError
from tests.conftest import NOW

SAMPLE = Path(__file__).parent / "fixtures" / "api_football_facts.json"


async def load(
    change: Callable[[dict[str, Any]], None] = lambda _: None,
    requests: list[httpx.Request] | None = None,
) -> list[tuple[Match, MatchFacts]]:
    payload = json.loads(SAMPLE.read_text(encoding="utf-8"))
    change(payload["response"][0])

    def answer(request: httpx.Request) -> httpx.Response:
        if requests is not None:
            requests.append(request)
        return httpx.Response(200, json=payload)

    client = httpx.AsyncClient(transport=httpx.MockTransport(answer), base_url="https://api")
    provider = ApiFootballProvider(
        api_key="k", base_url="https://api", timezone="Europe/Berlin", client=client
    )
    return await provider.fetch_facts(["af-3003", "mock-1"])


async def test_one_request_brings_everything() -> None:
    requests: list[httpx.Request] = []
    [(match, facts)] = await load(requests=requests)
    assert [str(request.url) for request in requests] == ["https://api/fixtures?ids=3003"]
    assert (match.id, facts.score, facts.complete) == ("af-3003", Score(home=3, away=0), True)
    assert facts.goals is not None and facts.cards is not None
    # Without the goal VAR took back. The own goal is listed for the team that got it.
    assert [(g.minute, g.player, g.own_goal) for g in facts.goals] == [
        (45, "af-1", False),
        (70, "af-9", True),
        (88, "af-1", False),
    ]
    assert [(card.kind, card.player) for card in facts.cards] == [("yellow", "af-9")]
    assert (facts.corners, facts.shots) == (Score(home=8, away=2), Score(home=5, away=4))
    assert facts.shots_on_target == Score(home=3, away=1)
    squad = {player.key: player for player in facts.players}
    guler = squad["af-1"]
    assert guler.names == ("Arda Güler", "A. Güler")
    assert (guler.minutes, guler.started, guler.shots, guler.shots_on_target) == (90, True, 4, 3)
    # Null is 0 where the others add up to the team's number, and unknown elsewhere.
    assert squad["af-2"].shots_on_target == 0
    assert (squad["af-3"].shots, squad["af-3"].started, squad["af-3"].minutes) == (0, False, 15)
    assert squad["af-4"].minutes == 0
    assert squad["af-9"].shots is None


async def test_own_goals_may_be_listed_for_either_team() -> None:
    def change(item: dict[str, Any]) -> None:
        item["events"][4]["team"]["id"] = 536

    [(_, listed_for_other)] = await load(change)
    [(_, facts)] = await load()
    assert facts.goals is not None
    assert listed_for_other.goals == facts.goals


def _without(key: str) -> Callable[[dict[str, Any]], None]:
    return lambda item: item.update({key: []})


async def test_a_competition_without_coverage_has_no_statistics() -> None:
    [(_, facts)] = await load(_without("statistics"))
    assert (facts.corners, facts.shots, facts.cards) == (None, None, None)
    assert facts.goals is not None and not facts.complete
    [(_, facts)] = await load(_without("players"))
    assert facts.players == () and not facts.complete
    [(_, facts)] = await load(_without("events"))
    assert facts.goals is None
    assert facts.cards is None  # the statistics know of one


async def test_null_is_not_zero_for_team_statistics() -> None:
    def change(item: dict[str, Any]) -> None:
        item["statistics"][1]["statistics"][2]["value"] = None

    [(_, facts)] = await load(change)
    assert facts.corners is None and facts.shots is not None


@pytest.mark.parametrize("short", ["AET", "PEN"])
async def test_extra_time_is_marked(short: str) -> None:
    def change(item: dict[str, Any]) -> None:
        item["fixture"]["status"]["short"] = short

    [(_, facts)] = await load(change)
    assert facts.extra_time


async def test_running_and_malformed_matches_are_left_out() -> None:
    def running(item: dict[str, Any]) -> None:
        item["fixture"]["status"]["short"] = "2H"

    def malformed(item: dict[str, Any]) -> None:
        item["players"] = [{"players": []}]

    assert await load(running) == []
    assert await load(malformed) == []


async def test_errors_are_provider_errors() -> None:
    def refuse(_: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"errors": {"rateLimit": "Too many"}, "response": []})

    client = httpx.AsyncClient(transport=httpx.MockTransport(refuse), base_url="https://api")
    provider = ApiFootballProvider(
        api_key="k", base_url="https://api", timezone="Europe/Berlin", client=client
    )
    with pytest.raises(ProviderError):
        await provider.fetch_facts(["af-3003"])


async def test_mock_facts_fit_the_match() -> None:
    now = NOW
    provider = MockProvider(seed=7, clock=lambda: now)
    now += timedelta(minutes=20)
    finished = [m for m in provider.snapshot() if m.status is MatchStatus.FINISHED]
    assert finished
    loaded = await provider.fetch_facts([match.id for match in provider.snapshot()])
    assert [match.id for match, _ in loaded] == [match.id for match in finished]
    for match, facts in loaded:
        assert facts.score == match.score
        assert facts.goals is not None
        assert len(facts.goals) == match.score.home + match.score.away
    assert loaded == await provider.fetch_facts([match.id for match in finished])
