"""Tests for the in-memory store (versions, recent goals, final-whistle tracking)."""

from __future__ import annotations

from datetime import timedelta

from backend.leagues import TOP_LEAGUES_BY_KEY, LeagueRegistry
from backend.models import (
    EventType,
    Goal,
    LeagueBlock,
    Match,
    MatchStatus,
    Score,
    Side,
    TimelineEvent,
    TimelineKind,
)
from backend.store import MatchStore
from tests.conftest import NOW, make_match


def test_first_apply_creates_version_one_without_events() -> None:
    store = MatchStore()
    batch = store.apply([make_match(score=Score(home=1))], NOW)
    assert batch is not None
    assert batch.version == 1
    assert batch.events == ()
    assert list(store.recent_goals) == []


def test_batch_json_has_a_timeline_only_when_the_events_changed() -> None:
    store = MatchStore()
    card = TimelineEvent(kind=TimelineKind.YELLOW_CARD, side=Side.HOME, minute=20)

    def sent(**changes: object) -> dict[str, object]:
        batch = store.apply([make_match(**changes)], NOW)
        assert batch is not None
        [match] = batch.model_dump(mode="json")["matches"]
        return match  # type: ignore[no-any-return]

    entry = {"kind": "yellow_card", "side": "home", "minute": 20}
    assert sent(minute=20, timeline=(card,))["timeline"] == [entry]  # new match
    unchanged = sent(minute=21, timeline=(card,))
    assert unchanged["minute"] == 21
    assert "timeline" not in unchanged
    assert store.matches["m1"].timeline == (card,)
    assert sent(minute=21, timeline=(card, card))["timeline"] == [entry, entry]
    assert sent(minute=21)["timeline"] == []  # events withdrawn


def test_unchanged_snapshot_returns_none() -> None:
    store = MatchStore()
    store.apply([make_match()], NOW)
    assert store.apply([make_match()], NOW + timedelta(seconds=15)) is None
    assert store.version == 1


def test_goals_are_kept_newest_last_and_limited() -> None:
    store = MatchStore(goal_buffer_size=2)
    store.apply([make_match()], NOW)
    for home in range(1, 4):
        store.apply([make_match(minute=30 + home, score=Score(home=home))], NOW)
    assert [goal.score.home for goal in store.recent_goals] == [2, 3]


def test_var_finds_a_goal_behind_many_goals_of_other_leagues() -> None:
    store = MatchStore()
    others = [make_match(id=f"o{i}", league="pl") for i in range(60)]
    store.apply([make_match(), *others], NOW)
    batch = store.apply([make_match(minute=31, score=Score(home=1)), *others], NOW)
    assert batch is not None
    goal_id = batch.events[0].id
    scored = [other.model_copy(update={"score": Score(home=1)}) for other in others]
    store.apply([make_match(minute=32, score=Score(home=1)), *scored], NOW)
    batch = store.apply([make_match(minute=33), *scored], NOW)
    assert batch is not None
    assert [event.cancels for event in batch.events] == [goal_id]
    assert [goal.id for goal in store.recent_goals if goal.cancelled] == [goal_id]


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


def test_var_cancels_the_goal_that_was_taken_back_not_the_newest() -> None:
    store = MatchStore()
    goal_a = Goal(side=Side.HOME, minute=20, scorer="A")
    goal_b = Goal(side=Side.HOME, minute=21, scorer="B")
    store.apply([make_match(minute=19)], NOW)
    store.apply([make_match(minute=20, score=Score(home=1), goals=(goal_a,))], NOW)
    store.apply([make_match(minute=21, score=Score(home=2), goals=(goal_a, goal_b))], NOW)
    id_a, id_b = (goal.id for goal in store.recent_goals)
    batch = store.apply([make_match(minute=22, score=Score(home=1), goals=(goal_b,))], NOW)
    assert batch is not None
    [cancel] = batch.events
    assert cancel.cancels == id_a
    assert {goal.id: goal.cancelled for goal in store.recent_goals} == {id_a: True, id_b: False}


def test_reinstated_goal_gets_a_new_id() -> None:
    store = MatchStore()
    goal = Goal(side=Side.HOME, minute=20, scorer="A")
    store.apply([make_match(minute=20)], NOW)
    store.apply([make_match(minute=20, score=Score(home=1), goals=(goal,))], NOW)
    store.apply([make_match(minute=20)], NOW + timedelta(seconds=15))
    batch = store.apply(
        [make_match(minute=20, score=Score(home=1), goals=(goal,))], NOW + timedelta(seconds=30)
    )
    assert batch is not None
    [reinstated] = batch.events
    assert reinstated.type is EventType.GOAL
    first, second = store.recent_goals
    assert (first.cancelled, second.cancelled) == (True, False)
    assert second.id == reinstated.id != first.id


def test_var_cancel_of_goal_no_longer_in_feed_leaves_valid_goals_alone() -> None:
    store = MatchStore(goal_buffer_size=1)
    goal_a = Goal(side=Side.HOME, minute=20, scorer="A")
    goal_b = Goal(side=Side.HOME, minute=21, scorer="B")
    store.apply([make_match(minute=19)], NOW)
    store.apply([make_match(minute=20, score=Score(home=1), goals=(goal_a,))], NOW)
    store.apply([make_match(minute=21, score=Score(home=2), goals=(goal_a, goal_b))], NOW)
    [kept] = store.recent_goals
    assert kept.player == "B"
    batch = store.apply([make_match(minute=22, score=Score(home=1), goals=(goal_b,))], NOW)
    assert batch is not None
    [cancel] = batch.events
    assert cancel.type is EventType.GOAL_CANCELLED
    assert (cancel.minute, cancel.player) == (20, "A")
    assert cancel.cancels is None
    assert [goal.cancelled for goal in store.recent_goals] == [False]


def test_var_cancel_seen_before_its_goal_leaves_valid_goals_alone() -> None:
    store = MatchStore()
    goal_a = Goal(side=Side.HOME, minute=20, scorer="A")
    goal_b = Goal(side=Side.HOME, minute=21, scorer="B")
    store.apply([make_match(minute=20, score=Score(home=1), goals=(goal_a,))], NOW)
    store.apply([make_match(minute=21, score=Score(home=2), goals=(goal_a, goal_b))], NOW)
    batch = store.apply([make_match(minute=22, score=Score(home=1), goals=(goal_b,))], NOW)
    assert batch is not None
    [cancel] = batch.events
    assert cancel.cancels is None
    assert [goal.cancelled for goal in store.recent_goals] == [False]


def test_named_var_cancel_strikes_through_anonymous_feed_goal() -> None:
    store = MatchStore()
    store.apply([make_match(minute=34)], NOW)
    goal_batch = store.apply([make_match(minute=35, score=Score(home=1))], NOW)
    assert goal_batch is not None
    [goal] = goal_batch.events
    assert (goal.minute, goal.player) == (35, None)
    named = Goal(side=Side.HOME, minute=33, scorer="Mueller")
    no_goal = store.apply([make_match(minute=36, score=Score(home=1), goals=(named,))], NOW)
    assert no_goal is not None
    assert no_goal.events == ()
    batch = store.apply([make_match(minute=37)], NOW)
    assert batch is not None
    [cancel] = batch.events
    assert (cancel.type, cancel.minute, cancel.player) == (EventType.GOAL_CANCELLED, 33, "Mueller")
    assert cancel.cancels == goal.id
    assert [g.cancelled for g in store.recent_goals] == [True]


def test_batch_carries_new_leagues_before_their_matches_are_shown() -> None:
    registry = LeagueRegistry()
    iran = registry.from_api_football(
        290, name="Persian Gulf Pro League", country="Iran", flag="ir"
    )
    store = MatchStore()
    first = store.apply([make_match()], NOW, registry.all())
    assert first is not None
    assert "af290" not in store.leagues  # no match yet: not listed
    assert first.leagues == ()  # top leagues are known from the start (GET /api/matches)
    assert set(store.leagues) == set(TOP_LEAGUES_BY_KEY)

    batch = store.apply([make_match(), make_match(id="ir1", league="af290")], NOW, registry.all())
    assert batch is not None
    assert batch.leagues == (iran,)
    assert list(store.leagues)[-1] == "af290"  # after the top leagues
    # Nothing new: no leagues in the next batch, and an unchanged poll is still empty.
    assert store.apply([make_match(), make_match(id="ir1", league="af290")], NOW) is None


def test_league_logo_arriving_later_is_sent_again() -> None:
    registry = LeagueRegistry()
    store = MatchStore()
    store.apply([make_match()], NOW, registry.all())
    registry.from_api_football(
        78,
        name="Bundesliga",
        country="Germany",
        flag=None,
        logo="https://media.api-sports.io/football/leagues/78.png",
    )
    batch = store.apply([make_match()], NOW, registry.all())
    assert batch is not None
    assert [(league.key, league.logo) for league in batch.leagues] == [
        ("bl1", "https://media.api-sports.io/football/leagues/78.png")
    ]


def test_red_cards_are_kept_and_a_cancellation_marks_the_newest() -> None:
    store = MatchStore()
    store.apply([make_match()], NOW)
    store.apply([make_match(red_cards=Score(home=1))], NOW)
    store.apply([make_match(red_cards=Score(home=2, away=1))], NOW)
    assert not store.recent_goals
    batch = store.apply([make_match(red_cards=Score(home=1, away=1))], NOW)
    assert batch is not None
    assert [(c.side, c.cancelled) for c in store.recent_red_cards] == [
        (Side.HOME, False),
        (Side.HOME, True),
        (Side.AWAY, False),
    ]
    assert batch.events[0].cancels == store.recent_red_cards[1].id


def with_red_cards(*cards: tuple[int, str | None]) -> Match:
    """A running match whose away team got these red cards (minute, player)."""
    return make_match(
        minute=70,
        red_cards=Score(away=len(cards)),
        timeline=tuple(
            TimelineEvent(kind=TimelineKind.RED_CARD, side=Side.AWAY, minute=minute, player=player)
            for minute, player in cards
        ),
    )


def red_card_feed(*snapshots: Match) -> list[tuple[int | None, str | None, bool]]:
    """(minute, player, cancelled) of the red cards after these polls, oldest first."""
    store = MatchStore()
    for poll, snapshot in enumerate(snapshots):
        store.apply([snapshot], NOW + timedelta(seconds=15 * poll))
    ids = [card.id for card in store.recent_red_cards]
    assert len(set(ids)) == len(ids)
    return [(card.minute, card.player, card.cancelled) for card in store.recent_red_cards]


def test_earlier_red_card_listed_late_is_reported_itself() -> None:
    feed = red_card_feed(
        with_red_cards(), with_red_cards((60, "B")), with_red_cards((55, "A"), (60, "B"))
    )
    assert feed == [(60, "B", False), (55, "A", False)]


def test_the_red_card_taken_back_is_marked_not_the_newest() -> None:
    both = with_red_cards((55, "A"), (60, "B"))
    only_b = with_red_cards((60, "B"))
    seen_together = red_card_feed(with_red_cards(), both, only_b)
    assert seen_together == [(55, "A", True), (60, "B", False)]
    a_seen_last = red_card_feed(with_red_cards(), only_b, both, with_red_cards((55, "A")))
    assert a_seen_last == [(60, "B", True), (55, "A", False)]


def test_corrected_red_card_is_not_taken_for_the_new_one() -> None:
    for known, corrected in (((60, None), (60, "B")), ((60, "B"), (54, "B"))):
        feed = red_card_feed(
            with_red_cards(),
            with_red_cards(known),
            with_red_cards(*sorted([(55, "A"), corrected])),
        )
        assert feed == [(*known, False), (55, "A", False)]


def test_red_card_taken_back_that_was_never_reported_marks_no_other() -> None:
    feed = red_card_feed(
        with_red_cards((55, "A")),
        with_red_cards((55, "A"), (60, "B")),
        with_red_cards((60, "B")),
    )
    assert feed == [(60, "B", False)]
