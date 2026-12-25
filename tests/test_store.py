"""Tests for the in-memory store (versions, recent goals, final-whistle tracking)."""

from __future__ import annotations

from datetime import timedelta

from backend.models import EventType, LeagueBlock, MatchStatus, Score, Side
from backend.store import MatchStore
from tests.conftest import NOW, make_match


def test_first_apply_creates_version_one_without_events() -> None:
    store = MatchStore()
    batch = store.apply([make_match(score=Score(home=1))], NOW)
    assert batch is not None
    assert batch.version == 1
    assert batch.events == ()
    assert list(store.recent_goals) == []


def test_unchanged_snapshot_returns_none() -> None:
    store = MatchStore()
    store.apply([make_match()], NOW)
    assert store.apply([make_match()], NOW + timedelta(seconds=15)) is None
    assert store.version == 1


def test_goals_are_kept_newest_last_and_limited() -> None:
    store = MatchStore(recent_goals_limit=2)
    store.apply([make_match()], NOW)
    for home in range(1, 4):
        store.apply([make_match(minute=30 + home, score=Score(home=home))], NOW)
    assert [goal.score.home for goal in store.recent_goals] == [2, 3]


def test_cancelled_goal_is_flagged_and_linked() -> None:
    store = MatchStore()
    store.apply([make_match()], NOW)
    goal_batch = store.apply([make_match(minute=31, score=Score(away=1))], NOW)
    assert goal_batch is not None
    goal_id = goal_batch.events[0].id
    cancel_batch = store.apply([make_match(minute=32)], NOW)
    assert cancel_batch is not None
    [cancel] = cancel_batch.events
    assert cancel.type is EventType.GOAL_CANCELLED
    assert cancel.side is Side.AWAY
    assert cancel.cancels == goal_id
    assert store.recent_goals[0].cancelled is True


def test_final_whistle_moves_match_to_bottom_then_out_after_15_minutes() -> None:
    store = MatchStore()
    other = make_match(id="other", league="pl", status=MatchStatus.SECOND_HALF, minute=60)
    running = make_match(status=MatchStatus.SECOND_HALF, minute=90)
    store.apply([running, other], NOW)
    assert store.layout.active == (
        LeagueBlock(league="bl1", matches=("m1",)),
        LeagueBlock(league="pl", matches=("other",)),
    )

    finished = make_match(status=MatchStatus.FINISHED, minute=90)
    batch = store.apply([finished, other], NOW + timedelta(minutes=2))
    assert batch is not None and batch.layout is not None
    assert batch.layout.active == (LeagueBlock(league="pl", matches=("other",)),)
    assert batch.layout.finished == (LeagueBlock(league="bl1", matches=("m1",)),)
    assert store.finished_at["m1"] == NOW + timedelta(minutes=2)

    # 14 minutes after the whistle nothing changes ...
    assert store.apply([finished, other], NOW + timedelta(minutes=16)) is None
    # ... at 15 minutes the match leaves the main list (layout-only batch).
    batch = store.apply([finished, other], NOW + timedelta(minutes=17))
    assert batch is not None and batch.layout is not None
    assert batch.matches == () and batch.events == ()
    assert batch.layout.finished == ()
    assert batch.layout.archived == (LeagueBlock(league="bl1", matches=("m1",)),)


def test_removed_match_forgets_final_whistle() -> None:
    store = MatchStore()
    store.apply([make_match(status=MatchStatus.SECOND_HALF)], NOW)
    store.apply([make_match(status=MatchStatus.FINISHED)], NOW)
    assert "m1" in store.finished_at
    store.apply([], NOW)
    assert store.finished_at == {}
