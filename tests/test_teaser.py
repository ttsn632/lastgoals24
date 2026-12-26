"""The goal teaser: "Großchance" first, the goal a few seconds later."""

from __future__ import annotations

import asyncio
from datetime import timedelta
from typing import Any

import httpx
import pytest

from backend.config import Settings
from backend.main import AppState, create_app
from backend.models import (
    ChangeBatch,
    EventType,
    Goal,
    Match,
    MatchStatus,
    Score,
    Side,
    TimelineEvent,
    TimelineKind,
)
from backend.providers import MatchProvider, MockProvider
from backend.store import MatchStore
from tests.conftest import NOW, make_match

HOME, AWAY = Side.HOME, Side.AWAY
SECONDS = 6


def at(seconds: float) -> Any:
    return NOW + timedelta(seconds=seconds)


def make_store(*matches: Match, seconds: float = SECONDS) -> MatchStore:
    """A store that already shows `matches`."""
    store = MatchStore(goal_teaser=timedelta(seconds=seconds))
    store.apply(matches or [make_match()], at(-15))
    return store


def scored(home: int = 1, away: int = 0, **extra: Any) -> Match:
    return make_match(**({"minute": 31, "score": Score(home=home, away=away)} | extra))


def teasers(store: MatchStore) -> dict[str, Side]:
    return {match_id: chance.side for match_id, chance in store.chances.items()}


def kinds(batch: ChangeBatch | None) -> list[EventType]:
    assert batch is not None
    return [event.type for event in batch.events]


def test_a_goal_is_teased_first_and_follows_after_the_teaser() -> None:
    entry = TimelineEvent(kind=TimelineKind.GOAL, side=AWAY, minute=31, player="Nummer 9")
    goal = scored(0, 1, goals=(Goal(side=AWAY, minute=31, scorer="Nummer 9"),), timeline=(entry,))
    store = make_store()
    teaser = store.apply([goal], NOW)
    assert teaser is not None
    assert teaser.model_dump(mode="json")["chances"] == [{"match_id": "m1", "side": "away"}]
    assert (teaser.matches, teaser.events) == ((), ())  # nothing gives the goal away
    assert store.matches["m1"] == make_match()
    assert store.actual["m1"] == goal
    assert not store.recent_goals
    assert store.next_goal_at == at(SECONDS)

    assert store.apply([goal], at(SECONDS - 1)) is None

    batch = store.apply([goal], at(SECONDS))
    assert batch is not None
    assert kinds(batch) == [EventType.GOAL]
    assert batch.events[0].detected_at == at(SECONDS)  # highlight and sound count from here
    assert batch.matches == (goal,)
    assert batch.chances == ()
    assert [event.player for event in store.recent_goals] == ["Nummer 9"]
    assert store.next_goal_at is None


def test_a_goal_taken_back_during_the_teaser_never_shows() -> None:
    store = make_store()
    store.apply([scored()], NOW)
    batch = store.apply([make_match(minute=32)], at(3))
    assert batch is not None
    assert batch.chances == ()
    assert batch.events == ()
    assert store.apply([make_match(minute=32)], at(SECONDS + 1)) is None
    assert not store.recent_goals


def test_after_a_goal_taken_back_the_other_teams_goal_gets_its_own_teaser() -> None:
    store = make_store()
    store.apply([scored(1, 0)], NOW)
    store.apply([scored(0, 1)], at(3))
    assert teasers(store) == {"m1": AWAY}
    assert store.next_goal_at == at(3 + SECONDS)


def test_every_match_has_its_own_teaser() -> None:
    store = make_store(make_match(id="a"), make_match(id="b"), make_match(id="c"))
    store.apply([scored(id="a"), make_match(id="b"), make_match(id="c")], NOW)
    batch = store.apply([scored(id="a"), scored(0, 1, id="b"), make_match(id="c")], at(4))
    assert batch is not None
    assert batch.chances is not None
    assert len(batch.chances) == 2  # always all that are running
    assert teasers(store) == {"a": HOME, "b": AWAY}

    batch = store.apply(store.actual.values(), at(6))
    assert batch is not None
    assert [event.match_id for event in batch.events] == ["a"]
    assert teasers(store) == {"b": AWAY}
    batch = store.apply(store.actual.values(), at(10))
    assert batch is not None
    assert [event.match_id for event in batch.events] == ["b"]


def test_a_second_goal_during_the_teaser_shows_together_with_the_first() -> None:
    store = make_store()
    store.apply([scored(1, 0)], NOW)
    assert store.apply([scored(2, 0, minute=32)], at(3)) is None
    assert kinds(store.apply([scored(2, 0, minute=32)], at(6))) == [EventType.GOAL] * 2


@pytest.mark.parametrize(
    ("goal", "clock", "teased"),
    [
        ((28, None), {"minute": 31}, True),
        ((27, None), {"minute": 31}, False),
        ((41, None), {"minute": 45, "status": MatchStatus.HALF_TIME}, False),
        ((45, 2), {"minute": 45, "added_time": 4}, True),
        ((45, 2), {"minute": 45, "added_time": 6}, False),
        ((45, 3), {"minute": 46, "status": MatchStatus.SECOND_HALF}, True),
    ],
)
def test_a_goal_reported_late_shows_at_once(
    goal: tuple[int, int | None], clock: dict[str, Any], teased: bool
) -> None:
    store = make_store()
    entry = Goal(side=HOME, minute=goal[0], added_time=goal[1])
    batch = store.apply([scored(goals=(entry,), **clock)], NOW)
    assert teasers(store) == ({"m1": HOME} if teased else {})
    assert (EventType.GOAL in kinds(batch)) is not teased


def test_a_goal_with_the_final_whistle_is_measured_against_the_last_minute() -> None:
    over = {"minute": None, "status": MatchStatus.FINISHED}
    for minute, teased in ((90, True), (80, False)):
        store = make_store(make_match(minute=90, status=MatchStatus.SECOND_HALF))
        store.apply([scored(goals=(Goal(side=HOME, minute=minute),), **over)], NOW)
        assert teasers(store) == ({"m1": HOME} if teased else {})
        assert (store.matches["m1"].status is MatchStatus.FINISHED) is not teased
    assert "m1" in store.finished_at


@pytest.mark.parametrize(
    ("before", "after"),
    [
        (make_match(status=MatchStatus.FINISHED), scored(status=MatchStatus.FINISHED)),
        (
            make_match(status=MatchStatus.SCHEDULED, minute=None),
            scored(3, 0, status=MatchStatus.FINISHED, minute=None),
        ),
        (scored(1, 0), scored(0, 1)),
    ],
    ids=["after the match", "walkover", "goal moved to the other team"],
)
def test_corrections_are_no_chances(before: Match, after: Match) -> None:
    store = make_store(before)
    store.apply([after], NOW)
    assert not store.chances
    assert store.matches["m1"] == after


def test_a_first_snapshot_or_a_vanished_match_has_no_teaser() -> None:
    store = MatchStore(goal_teaser=timedelta(seconds=SECONDS))
    store.apply([scored()], NOW)
    assert not store.chances
    store.apply([scored(2)], NOW)
    assert teasers(store) == {"m1": HOME}
    batch = store.apply([], at(1))
    assert batch is not None
    assert (batch.removed, batch.chances) == (("m1",), ())


def test_zero_seconds_switch_the_teaser_off() -> None:
    store = make_store(seconds=0)
    batch = store.apply([scored()], NOW)
    assert kinds(batch) == [EventType.GOAL]
    assert batch is not None
    assert batch.chances is None


# --- Server: stream, snapshot and the timer -----------------------------------------


class Provider(MatchProvider):
    def __init__(self) -> None:
        self.current = make_match()

    async def fetch_matches(self) -> list[Match]:
        return [self.current]

    async def load_events(self, match_id: str) -> Match | None:
        entry = TimelineEvent(kind=TimelineKind.GOAL, side=HOME, minute=31)
        self.current = self.current.model_copy(update={"timeline": (entry,)})
        return self.current


async def make_app(
    provider: MatchProvider, seconds: float, **settings: Any
) -> tuple[AppState, httpx.AsyncClient]:
    values = {"goal_teaser_seconds": seconds} | settings
    app = create_app(Settings(_env_file=None, **values), provider, start_poller=False)
    state: AppState = app.state.lastgoals
    await state.poller.poll_once()
    transport = httpx.ASGITransport(app=app)
    return state, httpx.AsyncClient(transport=transport, base_url="http://test")


async def next_batch(subscription: Any) -> ChangeBatch:
    async with asyncio.timeout(5):
        batch = await subscription.next()
    assert isinstance(batch, ChangeBatch)
    return batch


async def test_the_stream_brings_the_goal_without_another_poll() -> None:
    provider = Provider()
    state, http = await make_app(provider, 0.2)
    subscription = state.broadcaster.subscribe()
    async with http:
        provider.current = scored()
        started = asyncio.get_running_loop().time()
        await state.poller.poll_once()
        teased = (await http.get("/api/matches")).json()
        first = await next_batch(subscription)
        second = await next_batch(subscription)
        waited = asyncio.get_running_loop().time() - started
        shown = (await http.get("/api/matches")).json()
    assert teased["chances"] == [{"match_id": "m1", "side": "home"}]
    assert teased["matches"][0]["score"] == {"home": 0, "away": 0}
    assert teased["recent_goals"] == []
    assert teased["version"] == first.version
    assert first.events == ()
    assert kinds(second) == [EventType.GOAL]
    assert waited >= 0.19
    assert shown["chances"] == []
    assert shown["matches"][0]["score"] == {"home": 1, "away": 0}
    assert len(shown["recent_goals"]) == 1


async def test_the_timeline_does_not_give_the_goal_away() -> None:
    provider = Provider()
    state, http = await make_app(provider, 60)
    async with http:
        provider.current = scored()
        await state.poller.poll_once()
        assert (await http.get("/api/matches/m1/timeline")).json() == []
    assert len(state.store.actual["m1"].timeline) == 1
    state.poller.close()


async def test_mock_goals_are_teased_too() -> None:
    mock = MockProvider(seed=4, clock=lambda: NOW)
    state, http = await make_app(mock, 0.2, enable_dev_endpoints=True)
    subscription = state.broadcaster.subscribe()
    async with http:
        match = (await http.post("/api/dev/goal")).json()["match"]
    [chance] = state.store.chances.values()
    assert chance.match_id == match["id"]
    assert state.store.matches[match["id"]].score != state.store.actual[match["id"]].score
    assert (await next_batch(subscription)).chances == (chance,)
    assert kinds(await next_batch(subscription)) == [EventType.GOAL]
