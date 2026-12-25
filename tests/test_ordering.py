"""Tests for sorting, sections and league blocks of the match list."""

from __future__ import annotations

from datetime import timedelta

from backend.leagues import TOP_LEAGUES_BY_KEY, LeagueRegistry
from backend.models import LeagueBlock, MatchStatus
from backend.ordering import build_layout, group_into_blocks, sort_matches
from tests.conftest import KICKOFF, NOW, make_match

T1530 = KICKOFF
T1600 = KICKOFF + timedelta(minutes=30)
T1830 = KICKOFF + timedelta(hours=3)


def ids(matches: list) -> list[str]:  # type: ignore[type-arg]
    return [match.id for match in matches]


def blocks(*pairs: tuple[str, tuple[str, ...]]) -> tuple[LeagueBlock, ...]:
    return tuple(LeagueBlock(league=league, matches=match_ids) for league, match_ids in pairs)


def test_sorted_by_kickoff_before_league() -> None:
    matches = [
        make_match(id="pl-early", league="pl", kickoff=T1530),
        make_match(id="bl1-late", league="bl1", kickoff=T1830),
    ]
    assert ids(sort_matches(matches)) == ["pl-early", "bl1-late"]


def test_same_kickoff_uses_league_priority() -> None:
    order = ["uecl", "uel", "ucl", "ligue1", "seriea", "laliga", "pl", "bl2", "bl1"]
    matches = [make_match(id=key, league=key, kickoff=T1530) for key in order]
    assert ids(sort_matches(matches)) == [
        "bl1",
        "bl2",
        "pl",
        "laliga",
        "seriea",
        "ligue1",
        "ucl",
        "uel",
        "uecl",
    ]


def other_leagues() -> dict:  # type: ignore[type-arg]
    """Top leagues plus three dynamic ones, as a provider would report them."""
    registry = LeagueRegistry()
    registry.from_api_football(233, name="Premier League", country="Egypt", flag="eg")
    registry.from_api_football(186, name="Ligue 1", country="Algeria", flag="dz")
    registry.from_api_football(290, name="Persian Gulf Pro League", country="Iran", flag="ir")
    return registry.all()


def test_same_kickoff_top_leagues_before_other_leagues() -> None:
    leagues = other_leagues()
    matches = [
        make_match(id="iran", league="af290", kickoff=T1530),
        make_match(id="cl", league="ucl", kickoff=T1530),
        make_match(id="egypt", league="af233", kickoff=T1530),
        make_match(id="algeria", league="af186", kickoff=T1530),
        make_match(id="bl2", league="bl2", kickoff=T1530),
    ]
    # Top leagues in their fixed order, then the others by country (Algeria, Egypt, Iran).
    assert ids(sort_matches(matches, leagues)) == ["bl2", "cl", "algeria", "egypt", "iran"]


def test_kickoff_still_beats_league_priority_for_other_leagues() -> None:
    leagues = other_leagues()
    matches = [
        make_match(id="bl1-late", league="bl1", kickoff=T1600),
        make_match(id="iran-early", league="af290", kickoff=T1530),
    ]
    assert ids(sort_matches(matches, leagues)) == ["iran-early", "bl1-late"]


def test_unknown_league_comes_last_at_equal_kickoff() -> None:
    matches = [
        make_match(id="unknown", league="zz", kickoff=T1530),
        make_match(id="iran", league="af290", kickoff=T1530),
        make_match(id="bl1", league="bl1", kickoff=T1530),
    ]
    assert ids(sort_matches(matches, other_leagues())) == ["bl1", "iran", "unknown"]
    assert ids(sort_matches(matches, TOP_LEAGUES_BY_KEY)) == ["bl1", "iran", "unknown"]


def test_layout_blocks_mix_top_and_other_leagues() -> None:
    leagues = other_leagues()
    matches = [
        make_match(id="iran", league="af290", kickoff=T1530),
        make_match(id="bl1", league="bl1", kickoff=T1530),
        make_match(id="done", league="af233", kickoff=T1530, status=MatchStatus.FINISHED),
    ]
    layout = build_layout(matches, {"done": NOW}, NOW, leagues=leagues)
    assert layout.active == blocks(("bl1", ("bl1",)), ("af290", ("iran",)))
    assert layout.finished == blocks(("af233", ("done",)))


def test_same_kickoff_same_league_is_stable_by_id() -> None:
    matches = [make_match(id="b"), make_match(id="a")]
    assert ids(sort_matches(matches)) == ["a", "b"]


def test_consecutive_matches_of_a_league_share_a_block() -> None:
    matches = sort_matches(
        [
            make_match(id="bl1-a", league="bl1", kickoff=T1530),
            make_match(id="bl1-b", league="bl1", kickoff=T1530),
            make_match(id="pl-a", league="pl", kickoff=T1600),
            make_match(id="bl1-c", league="bl1", kickoff=T1830),
        ]
    )
    assert group_into_blocks(matches) == blocks(
        ("bl1", ("bl1-a", "bl1-b")),
        ("pl", ("pl-a",)),
        ("bl1", ("bl1-c",)),  # Bundesliga again later: a new block
    )


def test_live_and_upcoming_on_top_finished_at_the_bottom() -> None:
    finished = make_match(id="done", kickoff=T1530, status=MatchStatus.FINISHED, minute=90)
    live = make_match(id="live", league="pl", kickoff=T1600, status=MatchStatus.SECOND_HALF)
    upcoming = make_match(id="next", kickoff=T1830, status=MatchStatus.SCHEDULED, minute=None)
    layout = build_layout([upcoming, finished, live], {"done": NOW}, NOW)
    assert layout.active == blocks(("pl", ("live",)), ("bl1", ("next",)))
    assert layout.finished == blocks(("bl1", ("done",)))
    assert layout.archived == ()


def test_finished_match_leaves_the_list_after_15_minutes() -> None:
    match = make_match(id="done", status=MatchStatus.FINISHED, minute=90)
    whistle = {"done": NOW}
    just_before = build_layout([match], whistle, NOW + timedelta(minutes=14, seconds=59))
    at_15 = build_layout([match], whistle, NOW + timedelta(minutes=15))
    assert just_before.finished == blocks(("bl1", ("done",)))
    assert at_15.finished == ()
    assert at_15.archived == blocks(("bl1", ("done",)))


def test_visible_time_is_configurable() -> None:
    match = make_match(id="done", status=MatchStatus.FINISHED, minute=90)
    layout = build_layout(
        [match], {"done": NOW}, NOW + timedelta(minutes=3), visible_for=timedelta(minutes=2)
    )
    assert layout.finished == ()


def test_unknown_final_whistle_counts_as_archived() -> None:
    match = make_match(id="done", status=MatchStatus.FINISHED, minute=90)
    assert build_layout([match], {}, NOW).archived == blocks(("bl1", ("done",)))


def test_finished_section_is_sorted_by_kickoff_and_grouped() -> None:
    late = make_match(id="late", status=MatchStatus.FINISHED, kickoff=T1600)
    early = make_match(id="early", status=MatchStatus.FINISHED, kickoff=T1530)
    layout = build_layout([late, early], {"late": NOW, "early": NOW}, NOW)
    assert layout.finished == blocks(("bl1", ("early", "late")))
