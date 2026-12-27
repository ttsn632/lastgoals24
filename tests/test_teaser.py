"""The goal teaser: "Großchance" first, the goal a few seconds later."""

from __future__ import annotations

import asyncio
from datetime import timedelta
from typing import Any

import httpx
import pytest
from pydantic import ValidationError

from backend.config import Settings
from backend.main import AppState, create_app
from backend.models import (
    ChangeBatch,
    EventType,
    Goal,
    Match,
    MatchStatus,
    Phase,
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


def goals_of(*goals: tuple[Side, int], **extra: Any) -> Match:
    """A match with these goals (side, minute), listed as goals and in the timeline."""
    return scored(
        sum(side is HOME for side, _ in goals),
        sum(side is AWAY for side, _ in goals),
        goals=tuple(Goal(side=side, minute=minute, scorer=f"P{minute}") for side, minute in goals),
        timeline=tuple(
            TimelineEvent(kind=TimelineKind.GOAL, side=side, minute=minute, player=f"P{minute}")
            for side, minute in goals
        ),
        **extra,
    )


def told(batch: ChangeBatch | None) -> list[tuple[EventType, str | None, int, int]]:
    """Type, player and running score of the events."""
    assert batch is not None
    return [(e.type, e.player, e.score.home, e.score.away) for e in batch.events]


def assert_shows(store: MatchStore, *minutes: int) -> None:
    """The live list knows the goals of these minutes and no others."""
    match = store.matches["m1"]
    assert match.score.home + match.score.away == len(minutes)
    assert [goal.minute for goal in match.goals] == list(minutes)
    assert [entry.minute for entry in match.timeline] == list(minutes)


def test_goals_of_both_teams_in_one_poll_follow_one_after_the_other() -> None:
    both = goals_of((AWAY, 30), (HOME, 31))
    store = make_store()
    first = store.apply([both], NOW)
    assert first is not None
    assert (first.matches, first.events) == ((), ())
    assert teasers(store) == {"m1": AWAY}

    second = store.apply([both], at(6))
    assert told(second) == [(EventType.GOAL, "P30", 0, 1)]
    assert_shows(store, 30)
    assert teasers(store) == {"m1": HOME}
    assert store.next_goal_at == at(12)
    assert second is not None
    assert "P31" not in second.model_dump_json()

    third = store.apply([both], at(12))
    assert told(third) == [(EventType.GOAL, "P31", 1, 1)]
    assert store.matches["m1"] == both
    assert not store.chances
    assert len(store.recent_goals) == 2


@pytest.mark.parametrize(("side", "score"), [(HOME, (2, 0)), (AWAY, (1, 1))])
def test_a_second_goal_during_the_teaser_gets_the_next_one(
    side: Side, score: tuple[int, int]
) -> None:
    both = goals_of((HOME, 30), (side, 31))
    store = make_store()
    store.apply([goals_of((HOME, 30))], NOW)
    assert store.apply([both], at(3)) is None
    assert told(store.apply([both], at(6))) == [(EventType.GOAL, "P30", 1, 0)]
    assert_shows(store, 30)
    assert teasers(store) == {"m1": side}
    assert told(store.apply([both], at(12))) == [(EventType.GOAL, "P31", *score)]
    assert store.matches["m1"] == both


def test_the_teased_goal_comes_first_even_if_an_earlier_one_is_reported_later() -> None:
    both = goals_of((HOME, 29), (AWAY, 31))
    store = make_store()
    store.apply([goals_of((AWAY, 31))], NOW)
    store.apply([both], at(3))
    assert told(store.apply([both], at(6))) == [(EventType.GOAL, "P31", 0, 1)]
    assert told(store.apply([both], at(12))) == [(EventType.GOAL, "P29", 1, 1)]


def test_goals_without_details_follow_one_by_one_too() -> None:
    store = make_store()
    store.apply([scored(2, 0)], NOW)
    assert told(store.apply([scored(2, 0)], at(6))) == [(EventType.GOAL, None, 1, 0)]
    assert told(store.apply([scored(2, 0)], at(12))) == [(EventType.GOAL, None, 2, 0)]


@pytest.mark.parametrize("before", [make_match(), make_match(status="scheduled", minute=None)])
def test_period_and_final_score_wait_for_the_last_goal(before: Match) -> None:
    both = goals_of((HOME, 30), (AWAY, 31))
    over = both.model_copy(
        update={
            "status": MatchStatus.FINISHED,
            "minute": None,
            "halftime_score": both.score,
            "red_cards": Score(home=1),
        }
    )
    store = make_store(before)
    store.apply([both], NOW)
    step = store.apply([over], at(6))
    assert EventType.GOAL in kinds(step)
    assert EventType.FULL_TIME not in kinds(step)
    assert store.matches["m1"].phase is Phase.LIVE
    assert store.matches["m1"].halftime_score is None
    last = store.apply([over], at(12))
    assert kinds(last) == [EventType.GOAL, EventType.FULL_TIME]
    assert store.matches["m1"] == over


def test_var_takes_back_the_teased_goal_and_the_waiting_one_gets_its_teaser() -> None:
    store = make_store()
    store.apply([goals_of((HOME, 30), (AWAY, 31))], NOW)
    batch = store.apply([goals_of((AWAY, 31))], at(3))
    assert batch is not None
    assert batch.events == ()
    assert teasers(store) == {"m1": AWAY}
    assert told(store.apply(store.actual.values(), at(9))) == [(EventType.GOAL, "P31", 0, 1)]


def test_var_takes_back_a_waiting_goal() -> None:
    store = make_store()
    store.apply([goals_of((HOME, 30), (AWAY, 31), (HOME, 32))], NOW)
    left = goals_of((HOME, 30), (HOME, 32))
    assert store.apply([left], at(3)) is None
    assert told(store.apply([left], at(6))) == [(EventType.GOAL, "P30", 1, 0)]
    assert told(store.apply([left], at(12))) == [(EventType.GOAL, "P32", 2, 0)]
    assert store.matches["m1"] == left


@pytest.mark.parametrize("seconds", [8, 12])
@pytest.mark.parametrize(("side", "score"), [(HOME, (1, 0)), (AWAY, (0, 1))])
def test_var_takes_back_a_shown_goal_while_the_next_is_teased(
    side: Side, score: tuple[int, int], seconds: float
) -> None:
    store = make_store()
    store.apply([goals_of((HOME, 30), (side, 31))], NOW)
    store.apply(store.actual.values(), at(6))
    left = goals_of((side, 31))
    batch = store.apply([left], at(seconds))
    assert told(batch) == [(EventType.GOAL_CANCELLED, "P30", 0, 0)]
    assert_shows(store)
    assert teasers(store) == {"m1": side}
    assert told(store.apply([left], at(12))) == [(EventType.GOAL, "P31", *score)]
    assert [goal.cancelled for goal in store.recent_goals] == [True, False]
    assert store.matches["m1"] == left


@pytest.mark.parametrize(("side", "score"), [(HOME, (1, 0)), (AWAY, (0, 1))])
@pytest.mark.parametrize("waiting", [(), (32,)])
def test_a_goal_in_the_same_poll_as_a_goal_taken_back_is_teased(
    side: Side, score: tuple[int, int], waiting: tuple[int, ...]
) -> None:
    store = make_store(goals_of((HOME, 30)))
    after = goals_of((side, 31), *((side, minute) for minute in waiting))
    batch = store.apply([after], NOW)
    assert told(batch) == [(EventType.GOAL_CANCELLED, "P30", 0, 0)]
    assert_shows(store)
    assert teasers(store) == {"m1": side}
    assert batch is not None
    assert "P31" not in batch.model_dump_json()
    assert told(store.apply([after], at(6))) == [(EventType.GOAL, "P31", *score)]
    for minute in waiting:
        assert teasers(store) == {"m1": side}
        [(kind, player, *_)] = told(store.apply([after], at(12)))
        assert (kind, player) == (EventType.GOAL, f"P{minute}")
    assert store.matches["m1"] == after
    assert not store.chances


def test_a_new_goal_is_teased_next_to_one_credited_to_the_other_team() -> None:
    store = make_store(goals_of((HOME, 30)))
    after = goals_of((AWAY, 30), (AWAY, 31))
    assert told(store.apply([after], NOW)) == [
        (EventType.GOAL_CANCELLED, "P30", 0, 0),
        (EventType.GOAL, "P30", 0, 1),
    ]
    assert_shows(store, 30)
    assert teasers(store) == {"m1": AWAY}
    assert told(store.apply([after], at(6))) == [(EventType.GOAL, "P31", 0, 2)]


@pytest.mark.parametrize("teased_before", [False, True])
def test_a_goal_after_90_minutes_is_teased_without_a_score_after_90_minutes(
    teased_before: bool,
) -> None:
    clock = {"minute": 119, "status": MatchStatus.EXTRA_TIME, "score_counts": False}
    over = goals_of((HOME, 119), minute=None, status=MatchStatus.FINISHED, score_counts=False)
    store = make_store(make_match(**clock))
    if teased_before:
        store.apply([goals_of((HOME, 119), **clock)], at(-2))
    store.apply([over], NOW)
    assert teasers(store) == {"m1": HOME}
    assert store.matches["m1"].score == Score()
    assert kinds(store.apply([over], at(6))) == [EventType.GOAL, EventType.FULL_TIME]


KANE = Goal(side=HOME, minute=12, scorer="Kane")
OLISE = Goal(side=HOME, minute=13, scorer="Olise")


def listed(minute: int, *goals: Goal) -> Match:
    return scored(
        sum(goal.side is HOME for goal in goals),
        sum(goal.side is AWAY for goal in goals),
        minute=minute,
        goals=goals,
    )


def test_a_shown_goal_with_other_minute_and_scorer_is_no_new_goal() -> None:
    store = make_store(listed(60, KANE))
    assert told(store.apply([listed(60, OLISE)], NOW)) == []
    assert not store.chances
    assert store.matches["m1"].goals == (OLISE,)


@pytest.mark.parametrize("minute", [13, 57, 59, 60, 61])
def test_a_goal_of_the_other_team_is_teased_when_a_shown_one_is_taken_back(minute: int) -> None:
    kane = Goal(side=HOME, minute=57, scorer="Kane")
    after = listed(61, Goal(side=AWAY, minute=minute, scorer="Neu"))
    store = make_store(listed(60, kane))
    assert told(store.apply([after], NOW)) == [(EventType.GOAL_CANCELLED, "Kane", 0, 0)]
    assert teasers(store) == {"m1": AWAY}
    assert told(store.apply([after], at(6))) == [(EventType.GOAL, "Neu", 0, 1)]
    assert store.matches["m1"] == after


BREAKS = [
    (MatchStatus.HALF_TIME, 45, MatchStatus.SECOND_HALF),
    (MatchStatus.EXTRA_TIME_BREAK, 90, MatchStatus.EXTRA_TIME),
    (MatchStatus.EXTRA_TIME_BREAK, 105, MatchStatus.EXTRA_TIME),
    (MatchStatus.PENALTIES, 120, MatchStatus.PENALTIES),
]


def in_stoppage_time(minute: int) -> tuple[Goal, Goal]:
    """A goal in stoppage time, and the same one with other minute and scorer."""
    return (
        Goal(side=HOME, minute=minute, added_time=2, scorer="Kane"),
        Goal(side=HOME, minute=minute, added_time=3, scorer="Olise"),
    )


@pytest.mark.parametrize(("status", "minute", "_after"), BREAKS)
def test_a_goal_in_stoppage_time_corrected_in_the_break_is_no_new_goal(
    status: MatchStatus, minute: int, _after: MatchStatus
) -> None:
    kane, olise = in_stoppage_time(minute)
    store = make_store(listed(minute, kane).model_copy(update={"status": status}))
    corrected = listed(minute, olise).model_copy(update={"status": status})
    assert told(store.apply([corrected], NOW)) == []
    assert not store.chances
    assert store.matches["m1"] == corrected


@pytest.mark.parametrize("teased_before", [False, True])
@pytest.mark.parametrize(("status", "minute", "after"), BREAKS[:3])
def test_only_the_goal_after_the_break_is_teased_next_to_a_corrected_one(
    status: MatchStatus, minute: int, after: MatchStatus, teased_before: bool
) -> None:
    kane, olise = in_stoppage_time(minute)
    new = Goal(side=HOME, minute=minute + 1, scorer="Neu")
    store = make_store(listed(minute, kane).model_copy(update={"status": status}))
    if teased_before:
        store.apply([listed(minute, kane, new).model_copy(update={"status": status})], at(-3))
    match = listed(minute + 1, olise, new).model_copy(update={"status": after})
    store.apply([match], NOW)
    assert teasers(store) == {"m1": HOME}
    assert store.matches["m1"].score == Score(home=1)
    assert not store.recent_goals
    batch = store.apply([match], at(6))
    assert (EventType.GOAL, "Neu", 2, 0) in told(batch)
    assert EventType.GOAL_CANCELLED not in kinds(batch)
    assert len(store.recent_goals) == 1
    assert store.matches["m1"] == match


@pytest.mark.parametrize(("side", "score"), [(HOME, (2, 0)), (AWAY, (1, 1))])
def test_only_the_new_goal_is_teased_when_a_shown_one_is_corrected(
    side: Side, score: tuple[int, int]
) -> None:
    after = listed(60, OLISE, Goal(side=side, minute=60, scorer="Neu"))
    store = make_store(listed(60, KANE))
    assert told(store.apply([after], NOW)) == []
    assert teasers(store) == {"m1": side}
    assert store.matches["m1"].score == Score(home=1)
    assert told(store.apply([after], at(6))) == [(EventType.GOAL, "Neu", *score)]
    assert store.matches["m1"] == after


@pytest.mark.parametrize(("side", "score"), [(HOME, (2, 0)), (AWAY, (1, 1))])
def test_a_correction_of_a_shown_goal_leaves_a_running_teaser_alone(
    side: Side, score: tuple[int, int]
) -> None:
    new = Goal(side=side, minute=60, scorer="Neu")
    store = make_store(listed(60, KANE))
    store.apply([listed(60, KANE, new)], NOW)
    after = listed(60, OLISE, new)
    assert store.apply([after], at(3)) is None
    assert teasers(store) == {"m1": side}
    assert told(store.apply([after], at(6))) == [(EventType.GOAL, "Neu", *score)]
    assert store.matches["m1"] == after


def test_an_award_ends_a_running_teaser() -> None:
    store = make_store()
    store.apply([scored()], NOW)
    awarded = scored(3, 0, status=MatchStatus.FINISHED, minute=None, awarded=True)
    store.apply([awarded], at(3))
    assert not store.chances
    assert store.matches["m1"] == awarded


@pytest.mark.parametrize(
    "clock",
    [
        {"minute": 44},
        {"minute": 45, "status": MatchStatus.HALF_TIME},
        {"minute": None, "status": MatchStatus.FINISHED},
    ],
    ids=["minutes later", "half time", "final whistle"],
)
def test_a_goal_reported_late_is_teased_too(clock: dict[str, Any]) -> None:
    late = goals_of((HOME, 31), **clock)
    store = make_store()
    store.apply([late], NOW)
    assert teasers(store) == {"m1": HOME}
    assert store.matches["m1"] == make_match()
    assert (EventType.GOAL, "P31", 1, 0) in told(store.apply([late], at(6)))
    assert store.matches["m1"] == late


@pytest.mark.parametrize(
    ("before", "after"),
    [
        (make_match(status=MatchStatus.FINISHED), scored(status=MatchStatus.FINISHED)),
        (
            make_match(status=MatchStatus.SCHEDULED, minute=None),
            scored(3, 0, status=MatchStatus.FINISHED, minute=None),
        ),
        (make_match(), scored(3, 0, status=MatchStatus.FINISHED, minute=None, awarded=True)),
        (scored(1, 0), scored(0, 1)),
        (goals_of((HOME, 30)), goals_of((AWAY, 30))),
        (goals_of((HOME, 30)), scored(0, 1)),
        (scored(1, 0), goals_of((AWAY, 30))),
        (goals_of((HOME, 30)), scored(goals=(Goal(side=HOME, minute=30, scorer="Neu"),))),
        (goals_of((HOME, 30)), scored(goals=(Goal(side=HOME, minute=32, scorer="P30"),))),
        (goals_of((HOME, 30)), scored()),
    ],
    ids=[
        "after the match",
        "walkover",
        "awarded after kickoff",
        "goal moved to the other team",
        "goal with details moved to the other team",
        "goal moved, details gone",
        "goal moved, details new",
        "other scorer",
        "other minute",
        "details gone",
    ],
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


@pytest.mark.parametrize("seconds", [-1, 12.5, 60])
def test_a_teaser_ends_before_the_next_poll(seconds: float) -> None:
    with pytest.raises(ValidationError):
        Settings(_env_file=None, goal_teaser_seconds=seconds)  # type: ignore[call-arg]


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
    state, http = await make_app(provider, 12)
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
