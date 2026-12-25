"""Tests for the mock data generator."""

from __future__ import annotations

from collections import Counter
from datetime import timedelta

from backend.leagues import DYNAMIC_PALETTE
from backend.models import EventType, MatchStatus, Phase, Team, TimelineKind
from backend.providers.mock import MockFixture, MockProvider
from backend.store import MatchStore
from tests.conftest import NOW


class FakeClock:
    """A clock the test moves forward by hand."""

    def __init__(self) -> None:
        self.now = NOW

    def __call__(self):  # type: ignore[no-untyped-def]
        return self.now

    def advance(self, **kwargs: float) -> None:
        self.now += timedelta(**kwargs)


def test_same_seed_same_matches() -> None:
    first = MockProvider(seed=42, clock=lambda: NOW).snapshot()
    second = MockProvider(seed=42, clock=lambda: NOW).snapshot()
    assert first == second


def test_every_league_has_a_round_with_a_mix_of_phases() -> None:
    matches = MockProvider(seed=1, clock=lambda: NOW).snapshot()
    assert {match.league for match in matches} == {
        "bl1",
        "bl2",
        "pl",
        "laliga",
        "seriea",
        "ligue1",
        "ucl",
        "uel",
        "uecl",
        "mock-ir",
        "mock-eg",
        "mock-dz",
        "mock-sa",
    }
    assert Phase.LIVE in {match.phase for match in matches}


def test_simulated_other_leagues_are_dynamic_leagues() -> None:
    provider = MockProvider(seed=1, clock=lambda: NOW)
    leagues = provider.leagues()
    others = [league for league in leagues.values() if not league.top]
    assert {(league.key, league.country, league.flag) for league in others} == {
        ("mock-ir", "Iran", "ir"),
        ("mock-eg", "Egypt", "eg"),
        ("mock-dz", "Algeria", "dz"),
        ("mock-sa", "Saudi-Arabia", "sa"),
    }
    assert all(league.color in DYNAMIC_PALETTE for league in others)
    assert {m.league for m in provider.snapshot()} <= set(leagues)


def test_no_club_plays_twice_at_the_same_time() -> None:
    matches = MockProvider(seed=3, clock=lambda: NOW).snapshot()
    names = Counter(name for m in matches for name in (m.home.name, m.away.name))
    assert max(names.values()) == 1


def test_minute_and_stoppage_time() -> None:
    fixture = MockFixture(
        id="x",
        league="bl1",
        home=Team(name="Heim"),
        away=Team(name="Gast"),
        kickoff=NOW,
        first_half_added=3,
        second_half_added=5,
    )
    assert fixture.minute_at(0.5) == (1, None)
    assert fixture.minute_at(44.9) == (45, None)
    assert fixture.minute_at(46.2) == (45, 2)
    assert fixture.status_at(48.5) is MatchStatus.HALF_TIME
    assert fixture.minute_at(63.1) == (46, None)  # second half starts at 48 + 15
    assert fixture.minute_at(63 + 45 + 4.5) == (90, 5)
    assert fixture.status_at(63 + 50) is MatchStatus.FINISHED


def test_simulated_hour_produces_all_event_types() -> None:
    clock = FakeClock()
    provider = MockProvider(seed=5, speed=4, clock=clock)
    store = MatchStore()
    store.apply(provider.snapshot(), clock.now)
    seen: Counter[EventType] = Counter()
    for _ in range(4 * 60 * 3):  # three real hours at 15 s polls
        clock.advance(seconds=15)
        batch = store.apply(provider.snapshot(), clock.now)
        if batch:
            seen.update(event.type for event in batch.events)
    for event_type in (
        EventType.GOAL,
        EventType.KICKOFF,
        EventType.HALF_TIME,
        EventType.SECOND_HALF,
        EventType.FULL_TIME,
        EventType.RED_CARD,
        EventType.GOAL_CANCELLED,
    ):
        assert seen[event_type] > 0, event_type
    # Rounds roll over, so the board never runs empty.
    assert any(m.phase is not Phase.FINISHED for m in store.matches.values())


def test_scores_never_go_negative_and_halftime_score_fits() -> None:
    clock = FakeClock()
    provider = MockProvider(seed=9, clock=clock)
    for _ in range(200):
        clock.advance(seconds=30)
        for match in provider.snapshot():
            assert match.score.home >= 0 and match.score.away >= 0
            assert len(match.goals) == match.score.home + match.score.away
            if match.halftime_score is not None:
                assert match.halftime_score.home <= match.score.home
                assert match.halftime_score.away <= match.score.away


def test_force_goal_scores_in_a_running_match() -> None:
    provider = MockProvider(seed=2, clock=lambda: NOW)
    before = {m.id: m for m in provider.snapshot()}
    match = provider.force_goal()
    assert match is not None
    old = before[match.id]
    assert match.score.home + match.score.away == old.score.home + old.score.away + 1


def test_force_goal_without_running_match_returns_none() -> None:
    provider = MockProvider(seed=2, clock=lambda: NOW)
    assert provider.force_goal("does-not-exist") is None


def test_mock_teams_have_club_colours_for_the_crest_badge() -> None:
    for match in MockProvider(seed=8, clock=lambda: NOW).snapshot():
        for team in (match.home, match.away):
            assert team.color is not None and team.color.startswith("#")
            assert team.logo is None  # mock mode never hotlinks crests


GOAL_KINDS = {TimelineKind.GOAL, TimelineKind.PENALTY_GOAL, TimelineKind.OWN_GOAL}


def test_mock_timeline_matches_the_score_and_has_yellow_cards_and_substitutions() -> None:
    clock = FakeClock()
    provider = MockProvider(seed=11, clock=clock)
    kinds: set[TimelineKind] = set()
    for _ in range(120):
        clock.advance(minutes=1)
        for match in provider.snapshot():
            goals = [e for e in match.timeline if e.kind in GOAL_KINDS and not e.cancelled]
            assert len(goals) == match.score.home + match.score.away
            reds = [e for e in match.timeline if e.kind is TimelineKind.RED_CARD]
            assert len(reds) == match.red_cards.home + match.red_cards.away
            minutes = [(e.minute, e.added_time or 0) for e in match.timeline]
            assert all(minute >= 1 for minute, _ in minutes)
            if match.status is MatchStatus.SCHEDULED:
                assert match.timeline == ()
            kinds.update(e.kind for e in match.timeline)
    assert {
        TimelineKind.GOAL,
        TimelineKind.YELLOW_CARD,
        TimelineKind.SUBSTITUTION,
        TimelineKind.RED_CARD,
    } <= kinds


def test_mock_timeline_extras_do_not_change_the_seeded_plan() -> None:
    """Yellow cards etc. use their own generator: the plan is the same without them."""

    class WithoutExtras(MockProvider):
        def _plan_timeline_extras(self, fixture: MockFixture) -> None:
            pass

    clock = FakeClock()
    full = MockProvider(seed=42, clock=clock)
    plain = WithoutExtras(seed=42, clock=clock)
    timelines_differ = False
    for _ in range(24):
        with_extras, without = full.snapshot(), plain.snapshot()
        timelines_differ |= with_extras != without
        assert [m.model_copy(update={"timeline": ()}) for m in with_extras] == [
            m.model_copy(update={"timeline": ()}) for m in without
        ]
        clock.advance(minutes=10)
    assert timelines_differ
