"""Tests for the pure diff engine."""

from __future__ import annotations

from datetime import timedelta

from backend.diff_engine import diff_match, diff_snapshots
from backend.models import (
    EventType,
    Goal,
    GoalKind,
    MatchStatus,
    Score,
    Side,
    TimelineEvent,
    TimelineKind,
)
from tests.conftest import NOW, make_match


def types(events: list) -> list[EventType]:  # type: ignore[type-arg]
    return [event.type for event in events]


def test_unchanged_match_produces_nothing() -> None:
    match = make_match()
    result = diff_snapshots({"m1": match}, {"m1": match}, NOW)
    assert result.is_empty


def test_first_snapshot_reports_matches_but_no_events() -> None:
    """On server start we must not announce goals that happened before."""
    match = make_match(score=Score(home=2, away=1))
    result = diff_snapshots({}, {"m1": match}, NOW)
    assert result.changed == [match]
    assert result.events == []


def test_minute_tick_is_a_change_without_events() -> None:
    old, new = make_match(minute=30), make_match(minute=31)
    result = diff_snapshots({"m1": old}, {"m1": new}, NOW)
    assert result.changed == [new]
    assert result.events == []


def test_removed_match() -> None:
    result = diff_snapshots({"m1": make_match()}, {}, NOW)
    assert result.removed == ["m1"]


def test_new_goal_with_scorer_details() -> None:
    old = make_match(minute=33)
    new = make_match(
        minute=34,
        score=Score(home=1, away=0),
        goals=(Goal(side=Side.HOME, minute=34, scorer="A. Novak", kind=GoalKind.PENALTY),),
    )
    [event] = diff_match(old, new, NOW)
    assert event.type is EventType.GOAL
    assert event.side is Side.HOME
    assert event.score == Score(home=1, away=0)
    assert event.minute == 34
    assert event.player == "A. Novak"
    assert event.goal_kind is GoalKind.PENALTY
    assert event.home == "FC Bayern München"
    assert event.detected_at == NOW


def test_new_goal_without_details_uses_current_minute() -> None:
    old = make_match(minute=44)
    new = make_match(minute=45, added_time=2, score=Score(home=0, away=1))
    [event] = diff_match(old, new, NOW)
    assert event.side is Side.AWAY
    assert (event.minute, event.added_time) == (45, 2)
    assert event.player is None


def test_score_rising_before_goal_details_does_not_reuse_an_old_goal() -> None:
    goal_a = Goal(side=Side.HOME, minute=20, scorer="A")
    old = make_match(minute=34, score=Score(home=1), goals=(goal_a,))
    new = make_match(minute=35, score=Score(home=2), goals=(goal_a,))
    [event] = diff_match(old, new, NOW)
    assert event.type is EventType.GOAL
    assert (event.minute, event.player) == (35, None)
    assert event.score == Score(home=2)


def test_goal_details_ahead_of_the_score_are_used_by_position() -> None:
    goal_a = Goal(side=Side.HOME, minute=20, scorer="A")
    goal_c = Goal(side=Side.HOME, minute=33, scorer="C")
    old = make_match(minute=33, score=Score(home=1), goals=(goal_a, goal_c))
    new = make_match(minute=34, score=Score(home=2), goals=(goal_a, goal_c))
    [event] = diff_match(old, new, NOW)
    assert (event.minute, event.player) == (33, "C")
    assert event.score == Score(home=2)


def test_revised_earlier_goal_is_not_taken_as_the_new_goal() -> None:
    old = make_match(minute=34, score=Score(home=1), goals=(Goal(side=Side.HOME, minute=20),))
    new = make_match(
        minute=35,
        score=Score(home=2),
        goals=(Goal(side=Side.HOME, minute=20, scorer="Mueller"),),
    )
    [event] = diff_match(old, new, NOW)
    assert (event.minute, event.player) == (35, None)


def test_several_goals_in_one_poll_are_ordered_with_running_score() -> None:
    old = make_match(minute=10)
    new = make_match(
        minute=20,
        score=Score(home=2, away=1),
        goals=(
            Goal(side=Side.HOME, minute=12, scorer="H1"),
            Goal(side=Side.AWAY, minute=15, scorer="A1"),
            Goal(side=Side.HOME, minute=19, scorer="H2"),
        ),
    )
    events = diff_match(old, new, NOW)
    assert [e.player for e in events] == ["H1", "A1", "H2"]
    assert [e.score for e in events] == [
        Score(home=1, away=0),
        Score(home=1, away=1),
        Score(home=2, away=1),
    ]
    assert len({e.id for e in events}) == 3


def test_goal_cancelled_by_var() -> None:
    old = make_match(
        minute=60,
        score=Score(home=1, away=1),
        goals=(Goal(side=Side.HOME, minute=50), Goal(side=Side.AWAY, minute=58)),
    )
    new = make_match(
        minute=61, score=Score(home=1, away=0), goals=(Goal(side=Side.HOME, minute=50),)
    )
    [event] = diff_match(old, new, NOW)
    assert event.type is EventType.GOAL_CANCELLED
    assert event.side is Side.AWAY
    assert event.score == Score(home=1, away=0)


def test_var_cancel_names_the_removed_goal() -> None:
    goal_a = Goal(side=Side.HOME, minute=20, scorer="A")
    goal_b = Goal(side=Side.HOME, minute=21, scorer="B")
    old = make_match(minute=21, score=Score(home=2), goals=(goal_a, goal_b))
    new = make_match(minute=22, score=Score(home=1), goals=(goal_b,))
    [event] = diff_match(old, new, NOW)
    assert event.type is EventType.GOAL_CANCELLED
    assert (event.minute, event.player) == (20, "A")


def test_cancelled_goal_and_new_goal_in_same_poll() -> None:
    old = make_match(minute=60, score=Score(home=1, away=0))
    new = make_match(
        minute=62, score=Score(home=0, away=1), goals=(Goal(side=Side.AWAY, minute=62),)
    )
    events = diff_match(old, new, NOW)
    assert types(events) == [EventType.GOAL_CANCELLED, EventType.GOAL]
    assert events[0].score == Score(home=0, away=0)
    assert events[1].score == Score(home=0, away=1)


def test_red_card() -> None:
    old = make_match(minute=70)
    new = make_match(minute=71, red_cards=Score(home=0, away=1))
    [event] = diff_match(old, new, NOW)
    assert event.type is EventType.RED_CARD
    assert event.side is Side.AWAY
    assert event.minute == 71


def test_red_card_has_minute_and_player_of_its_timeline_entry() -> None:
    def card(kind: TimelineKind, side: Side, minute: int, player: str) -> TimelineEvent:
        return TimelineEvent(kind=kind, side=side, minute=minute, added_time=1, player=player)

    first = (
        card(TimelineKind.RED_CARD, Side.AWAY, 20, "Gast"),
        card(TimelineKind.RED_CARD, Side.HOME, 30, "Eins"),
    )
    both = (
        *first,
        card(TimelineKind.YELLOW_CARD, Side.HOME, 40, "Gelb"),
        card(TimelineKind.SECOND_YELLOW, Side.HOME, 67, "Zwei"),
    )
    old = make_match(minute=70, red_cards=Score(home=1, away=1), timeline=first)
    sent_off = {"red_cards": Score(home=2, away=1), "timeline": both}
    running = make_match(minute=71, **sent_off)
    finished = make_match(status=MatchStatus.FINISHED, minute=None, **sent_off)
    for new in (running, finished):
        event = diff_match(old, new, NOW)[0]
        assert event.type is EventType.RED_CARD
        assert (event.minute, event.added_time, event.player) == (67, 1, "Zwei")
    [taken_back] = diff_match(running, old, NOW)
    assert taken_back.type is EventType.RED_CARD_CANCELLED
    assert (taken_back.minute, taken_back.player) == (67, "Zwei")


def test_red_card_as_first_event_of_a_match_is_reported() -> None:
    entry = TimelineEvent(kind=TimelineKind.RED_CARD, side=Side.HOME, minute=3, player="Rot")
    new = make_match(minute=5, red_cards=Score(home=1), timeline=(entry,))
    [event] = diff_match(make_match(minute=4), new, NOW)
    assert (event.type, event.minute, event.player) == (EventType.RED_CARD, 3, "Rot")


def test_red_card_taken_back_and_given_again() -> None:
    clear, sent_off = make_match(), make_match(red_cards=Score(home=1))
    first = diff_match(clear, sent_off, NOW)[0]
    [event] = diff_match(sent_off, clear, NOW)
    assert (event.type, event.side) == (EventType.RED_CARD_CANCELLED, Side.HOME)
    again = diff_match(clear, sent_off, NOW + timedelta(minutes=2))[0]
    assert again.type is EventType.RED_CARD
    assert again.id != first.id


def test_second_red_card_has_its_own_id() -> None:
    first = diff_match(make_match(), make_match(red_cards=Score(home=1)), NOW)[0]
    second = diff_match(
        make_match(red_cards=Score(home=1)), make_match(red_cards=Score(home=2)), NOW
    )[0]
    assert first.id != second.id


def test_kickoff() -> None:
    old = make_match(status=MatchStatus.SCHEDULED, minute=None)
    new = make_match(status=MatchStatus.FIRST_HALF, minute=1)
    assert types(diff_match(old, new, NOW)) == [EventType.KICKOFF]


def test_half_time_comes_after_a_stoppage_time_goal() -> None:
    old = make_match(minute=45, added_time=1)
    new = make_match(
        status=MatchStatus.HALF_TIME,
        minute=45,
        score=Score(home=1),
        halftime_score=Score(home=1),
        goals=(Goal(side=Side.HOME, minute=45, added_time=2),),
    )
    events = diff_match(old, new, NOW)
    assert types(events) == [EventType.GOAL, EventType.HALF_TIME]
    assert events[1].score == Score(home=1)


def test_second_half_start() -> None:
    old = make_match(status=MatchStatus.HALF_TIME, minute=45)
    new = make_match(status=MatchStatus.SECOND_HALF, minute=46)
    assert types(diff_match(old, new, NOW)) == [EventType.SECOND_HALF]


def test_second_half_goal_comes_after_second_half_event() -> None:
    old = make_match(status=MatchStatus.HALF_TIME, minute=45)
    new = make_match(
        status=MatchStatus.SECOND_HALF,
        minute=47,
        score=Score(away=1),
        goals=(Goal(side=Side.AWAY, minute=47),),
    )
    assert types(diff_match(old, new, NOW)) == [EventType.SECOND_HALF, EventType.GOAL]


def test_full_time() -> None:
    old = make_match(
        status=MatchStatus.SECOND_HALF, minute=90, added_time=4, score=Score(home=2, away=2)
    )
    new = make_match(status=MatchStatus.FINISHED, minute=90, score=Score(home=2, away=2))
    [event] = diff_match(old, new, NOW)
    assert event.type is EventType.FULL_TIME
    assert event.score == Score(home=2, away=2)


def test_missed_kickoff_and_goal_in_one_poll() -> None:
    old = make_match(status=MatchStatus.SCHEDULED, minute=None)
    new = make_match(
        status=MatchStatus.FIRST_HALF,
        minute=3,
        score=Score(home=1),
        goals=(Goal(side=Side.HOME, minute=2),),
    )
    assert types(diff_match(old, new, NOW)) == [EventType.KICKOFF, EventType.GOAL]


def test_postponed_match_has_no_kickoff_event() -> None:
    old = make_match(status=MatchStatus.SCHEDULED, minute=None)
    new = make_match(status=MatchStatus.POSTPONED, minute=None)
    assert diff_match(old, new, NOW) == []
