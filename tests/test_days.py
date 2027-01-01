"""The matches of other days: range, cache lifetimes, failures, pages and events."""

from __future__ import annotations

import asyncio
import json
from datetime import UTC, date, datetime, timedelta
from typing import Any

import httpx
import pytest

from backend.config import Settings
from backend.days import DayOutOfRange, Days, DayUnavailable
from backend.main import create_app
from backend.models import Match, MatchStatus, Phase, Score, Side, TimelineEvent, TimelineKind
from backend.providers import MockProvider
from backend.providers.base import MatchProvider, ProviderError
from backend.store import MatchStore
from tests.conftest import NOW, make_match

TODAY = date(2026, 12, 25)
YESTERDAY = TODAY - timedelta(days=1)
TOMORROW = TODAY + timedelta(days=1)
CARD = TimelineEvent(kind=TimelineKind.RED_CARD, side=Side.AWAY, minute=20, player="Rot")


class DayProvider(MatchProvider):
    """Answers with one match per day and counts the requests."""

    def __init__(self) -> None:
        self.requested: list[date] = []
        self.failing = False

    async def fetch_matches(self) -> list[Match]:
        return [make_match(id="today", timeline=(CARD,))]

    async def fetch_day(self, day: date) -> list[Match]:
        self.requested.append(day)
        await asyncio.sleep(0)
        if self.failing:
            raise ProviderError("down")
        kickoff = datetime(day.year, day.month, day.day, 18, tzinfo=UTC)
        later = make_match(id=f"late-{day}", kickoff=kickoff, timeline=(CARD,))
        return [later, make_match(id=f"early-{day}", kickoff=kickoff - timedelta(hours=3))]


class Site:
    """`Days` with a clock that the test sets."""

    def __init__(self, now: datetime = NOW) -> None:
        self.now = now
        self.provider = DayProvider()
        self.store = MatchStore()
        self.days = Days(
            self.provider, self.store, "Europe/Berlin", lambda ids: set(), lambda: self.now
        )

    async def get(self, day: date) -> dict[str, Any]:
        data: dict[str, Any] = json.loads(await self.days.get(day))
        return data

    async def requests_after(self, day: date, wait: timedelta) -> int:
        """How many requests a visit costs `wait` after the last one."""
        before = len(self.provider.requested)
        self.now += wait
        await self.days.get(day)
        return len(self.provider.requested) - before


async def test_a_day_is_sorted_and_comes_without_events() -> None:
    data = await Site().get(TOMORROW)
    assert data["day"] == "2026-12-26"
    assert [m["id"] for m in data["matches"]] == ["early-2026-12-26", "late-2026-12-26"]
    assert all(m["timeline"] == [] for m in data["matches"])
    assert [league["key"] for league in data["leagues"]] == ["bl1"]


async def test_many_visitors_cost_one_request_per_day() -> None:
    site = Site()
    await asyncio.gather(*(site.days.get(day) for day in [TOMORROW, YESTERDAY] * 20))
    assert sorted(site.provider.requested) == [YESTERDAY, TOMORROW]


async def test_future_days_are_kept_for_hours_past_days_longer() -> None:
    site = Site()
    await site.days.get(TOMORROW)
    assert await site.requests_after(TOMORROW, timedelta(hours=2, minutes=59)) == 0
    assert await site.requests_after(TOMORROW, timedelta(minutes=2)) == 1

    site = Site()
    await site.days.get(YESTERDAY)
    assert await site.requests_after(YESTERDAY, timedelta(hours=11, minutes=59)) == 0
    assert await site.requests_after(YESTERDAY, timedelta(minutes=2)) == 1


async def test_yesterday_is_refreshed_often_while_its_last_matches_may_run() -> None:
    site = Site(datetime(2026, 12, 24, 23, 5, tzinfo=UTC))  # 00:05 in Berlin
    await site.days.get(YESTERDAY)
    assert await site.requests_after(YESTERDAY, timedelta(minutes=9)) == 0
    assert await site.requests_after(YESTERDAY, timedelta(minutes=2)) == 1
    assert await site.requests_after(YESTERDAY, timedelta(hours=4)) == 1
    assert await site.requests_after(YESTERDAY, timedelta(hours=8)) == 0


async def test_today_comes_from_the_live_list() -> None:
    site = Site()
    site.store.apply([make_match(id="live")], NOW)
    assert [m["id"] for m in (await site.get(TODAY))["matches"]] == ["live"]
    assert site.provider.requested == []


async def test_days_out_of_range_are_never_requested() -> None:
    site = Site()
    for offset in (-7, 14):
        await site.days.get(TODAY + timedelta(days=offset))
    for offset in (-8, 15, 4000):
        with pytest.raises(DayOutOfRange):
            await site.days.get(TODAY + timedelta(days=offset))
    assert len(site.provider.requested) == 2


async def test_after_a_failure_the_old_answer_stays_and_the_provider_gets_a_break() -> None:
    site = Site()
    site.provider.failing = True
    for _ in range(3):
        with pytest.raises(DayUnavailable):
            await site.days.get(TOMORROW)
    assert len(site.provider.requested) == 1

    site.provider.failing = False
    assert await site.requests_after(TOMORROW, timedelta(minutes=6)) == 1
    site.provider.failing = True
    assert await site.requests_after(TOMORROW, timedelta(hours=4)) == 1
    assert len((await site.get(TOMORROW))["matches"]) == 2
    assert await site.requests_after(TOMORROW, timedelta(minutes=4)) == 0


def app_client(provider: MatchProvider) -> tuple[httpx.AsyncClient, Any]:
    app = create_app(Settings(_env_file=None), provider, start_poller=False)  # type: ignore[call-arg]
    transport = httpx.ASGITransport(app=app)
    return httpx.AsyncClient(transport=transport, base_url="http://test"), app.state.lastgoals


async def test_the_endpoint_answers_bad_days_and_failures() -> None:
    provider = DayProvider()
    http, _ = app_client(provider)
    soon = datetime.now(UTC).date() + timedelta(days=2)
    async with http:
        assert (await http.get("/api/days/2001-01-01")).status_code == 404
        assert (await http.get("/api/days/heute")).status_code == 422
        provider.failing = True
        assert (await http.get(f"/api/days/{soon}")).status_code == 503
        snapshot = (await http.get("/api/matches")).json()
    assert (snapshot["timezone"], snapshot["days_back"], snapshot["days_ahead"]) == (
        "Europe/Berlin",
        7,
        14,
    )


async def test_matches_with_a_page_are_named_and_keep_their_events() -> None:
    """Yesterday's match was live here, so its events are known without a request."""
    http, state = app_client(DayProvider())
    day = datetime.now(UTC).date() - timedelta(days=2)
    known = make_match(
        id=f"late-{day}", status=MatchStatus.FINISHED, score=Score(home=1), timeline=(CARD,)
    )
    state.pages.record([known])
    async with http:
        data = (await http.get(f"/api/days/{day}")).json()
        timeline = (await http.get(f"/api/matches/{known.id}/timeline")).json()
        unknown = await http.get(f"/api/matches/early-{day}/timeline")
    assert data["pages"] == [known.id]
    assert [entry["player"] for entry in timeline] == ["Rot"]
    assert unknown.status_code == 404


async def test_simulated_days_are_stable_and_played_or_still_to_come() -> None:
    provider = MockProvider(seed=4, clock=lambda: NOW)
    past, future = await provider.fetch_day(YESTERDAY), await provider.fetch_day(TOMORROW)
    assert {m.phase for m in past} == {Phase.FINISHED}
    assert {m.phase for m in future} == {Phase.UPCOMING}
    assert {m.kickoff.date() for m in past} == {YESTERDAY}
    assert past == await provider.fetch_day(YESTERDAY)
    ids = [m.id for m in past + future + provider.snapshot()]
    assert len(ids) == len(set(ids))
    assert await provider.fetch_day(TODAY) == []
