"""Settling bets with a rule: pure functions."""

from __future__ import annotations

from typing import Any

import pytest

from backend.accounts.evaluate import TipStatus
from backend.accounts.rules import BetRule
from backend.accounts.settle import evaluate_rule, lacks_facts, rule_for_match
from backend.match_facts import (
    CardFact,
    GoalFact,
    MatchFacts,
    PlayerFacts,
    checked_cards,
    checked_goals,
)
from backend.models import Match, MatchStatus, Score, Side, Team
from tests.conftest import make_match

LIVE, DONE = MatchStatus.SECOND_HALF, MatchStatus.FINISHED
HOME, AWAY = Side.HOME, Side.AWAY


def rule(market: str, **fields: Any) -> BetRule:
    return BetRule.model_validate({"market": market} | fields)


def goals(operator: str, threshold: float, **fields: Any) -> BetRule:
    return rule("goals", operator=operator, threshold=threshold, **fields)


def match(score: str, half: str | None = None, status: MatchStatus = LIVE, **extra: Any) -> Match:
    def parse(text: str) -> Score:
        home, away = text.split(":")
        return Score(home=int(home), away=int(away))

    halftime = parse(half) if half else None
    return make_match(score=parse(score), halftime_score=halftime, status=status, **extra)


def asian(team: str, threshold: float) -> BetRule:
    return rule("asian_handicap", team=team, threshold=threshold)


def handicap(home: int, away: int, selection: str) -> BetRule:
    return rule("handicap", home_goals=home, away_goals=away, selection=selection)


FIRST, SECOND = {"period": "first_half"}, {"period": "second_half"}
SCORE_21 = rule("correct_score", home_goals=2, away_goals=1)


@pytest.mark.parametrize(
    ("bet", "score", "half", "live", "final"),
    [
        (SCORE_21, "2:1", None, "good", "won"),
        (SCORE_21, "1:1", None, "shaky", "lost"),
        (SCORE_21, "3:0", None, "lost", "lost"),  # can never become 2:1
        (rule("result", selection="1"), "1:0", None, "good", "won"),
        (rule("result", selection="1", **FIRST), "1:2", "1:0", "won", "won"),
        (rule("result", selection="2", **SECOND), "1:1", "1:0", "good", "won"),
        (rule("double_chance", selection="1X", **FIRST), "1:1", "0:1", "lost", "lost"),
        (rule("draw_no_bet", selection="1"), "1:1", None, "shaky", "void"),
        (rule("draw_no_bet", selection="1"), "2:1", None, "good", "won"),
        (rule("draw_no_bet", selection="1"), "0:1", None, "shaky", "lost"),
        (handicap(0, 1, "1"), "2:0", None, "good", "won"),
        (handicap(0, 1, "1"), "1:0", None, "shaky", "lost"),
        (handicap(0, 1, "X"), "1:0", None, "good", "won"),
        (handicap(2, 0, "2"), "0:3", None, "good", "won"),
        (asian("home", -1.5), "2:0", None, "good", "won"),
        (asian("home", -1.5), "1:0", None, "shaky", "lost"),
        (asian("home", -1), "1:0", None, "shaky", "void"),
        (asian("away", 0.5), "1:1", None, "good", "won"),
        (asian("away", 0), "1:1", None, "shaky", "void"),
        (asian("home", -0.75), "2:0", None, "good", "won"),
        (asian("home", -0.75), "1:0", None, "shaky", "open"),  # half won
        (asian("home", -0.75), "0:0", None, "shaky", "lost"),
        (goals("over", 1.5, team="away"), "3:1", None, "shaky", "lost"),
        (goals("over", 1.5, team="away"), "0:2", None, "won", "won"),
        (goals("under", 1.5, team="home"), "1:4", None, "good", "won"),
        (goals("at_most", 0, team="away"), "1:1", None, "lost", "lost"),
        (goals("exactly", 2), "1:1", None, "good", "won"),
        (goals("over", 2), "1:1", None, "shaky", "open"),  # exactly on the line
        (goals("over", 2.25), "1:1", None, "shaky", "open"),  # half lost
        (goals("over", 2.25), "2:1", None, "won", "won"),
        (goals("over", 0.5, **FIRST), "3:0", "0:0", "lost", "lost"),
        (goals("over", 1.5, **SECOND), "3:0", "1:0", "won", "won"),
        (rule("both_score", selection="yes", **SECOND), "2:1", "1:0", "won", "won"),
        (rule("both_score", selection="no"), "1:1", None, "lost", "lost"),
    ],
)
def test_bets_on_the_score(
    bet: BetRule, score: str, half: str | None, live: str, final: str
) -> None:
    assert evaluate_rule(bet, match(score, half), None).status == live
    assert evaluate_rule(bet, match(score, half, DONE), None).status == final


def test_half_time_full_time() -> None:
    bet = rule("half_time_full_time", half_time_selection="X", selection="1")
    first = MatchStatus.FIRST_HALF
    assert evaluate_rule(bet, match("0:0", "0:0", first), None).status == "shaky"
    # 1:1 at the break and 2:1 at the end would still win it.
    assert evaluate_rule(bet, match("1:0", "1:0", first), None).status == "shaky"
    turned = rule("half_time_full_time", half_time_selection="2", selection="1")
    assert evaluate_rule(turned, match("3:0", "3:0", first), None).status == "shaky"
    assert evaluate_rule(bet, match("0:0", "0:0"), None).status == "shaky"
    assert evaluate_rule(bet, match("1:0", "0:0"), None).status == "good"
    assert evaluate_rule(bet, match("1:0", "1:0"), None).status == "lost"  # the half is over
    won = evaluate_rule(bet, match("1:0", "0:0", DONE), None)
    assert (won.status, won.note) == ("won", "Halbzeit 0:0")


def test_a_running_first_half_settles_nothing_but_certain_bets() -> None:
    """The provider fills in the half-time score while the first half runs."""
    running = match("1:0", "1:0", MatchStatus.FIRST_HALF)
    assert evaluate_rule(rule("result", selection="1", **FIRST), running, None).status == "good"
    assert evaluate_rule(goals("over", 0.5, **FIRST), running, None).status == "won"
    later = evaluate_rule(goals("over", 0.5, **SECOND), running, None)
    assert (later.status, later.note) == ("open", "zählt erst ab der 2. Halbzeit")


def test_notes_during_the_match() -> None:
    over = goals("over", 2.5, team="home")
    assert evaluate_rule(over, match("1:3"), None).note == "noch 2 Tore nötig"
    at_least = goals("at_least", 2, **SECOND)
    assert evaluate_rule(at_least, match("3:1", "2:1"), None).note == "noch 1 Tor nötig"
    draw = evaluate_rule(rule("draw_no_bet", selection="1"), match("0:0"), None)
    assert draw.note == "Einsatz zurück beim aktuellen Stand"


def test_extra_time_counts_only_if_the_bet_says_so() -> None:
    cup = match("2:1", "0:0", DONE, fulltime_score=Score(home=1, away=1))
    assert evaluate_rule(goals("over", 2.5), cup, None).status == "lost"
    assert evaluate_rule(goals("over", 2.5, period="with_extra_time"), cup, None).status == "won"
    running = match("1:1", "0:0", MatchStatus.EXTRA_TIME, fulltime_score=Score(home=1, away=1))
    assert evaluate_rule(SCORE_21, running, None).status == "lost"
    with_extra = rule("result", selection="X", period="with_extra_time")
    assert evaluate_rule(with_extra, running, None).status == "good"


@pytest.mark.parametrize("half", [None, "2:0"])
def test_a_missing_or_wrong_half_time_score_is_left_to_the_user(half: str | None) -> None:
    bet = rule("result", selection="1", **FIRST)
    finished = match("1:0", half, DONE)
    result = evaluate_rule(bet, finished, None)
    assert result.status == "open" and "selbst ein" in result.note
    assert lacks_facts(bet, finished, None) is (half is None)


def test_what_does_not_depend_on_the_rule() -> None:
    bet = rule("result", selection="1", **FIRST)
    cancelled = MatchStatus.CANCELLED
    assert evaluate_rule(bet, match("0:0", None, cancelled), None).status == "void"
    # Abandoned after the half the bet is on: companies differ.
    assert evaluate_rule(bet, match("1:0", "1:0", cancelled), None).status == "open"
    assert evaluate_rule(bet, match("0:0", None, DONE, score_counts=False), None).status == "open"
    assert evaluate_rule(bet, None, None).status == "open"
    assert evaluate_rule(bet, match("0:1", "0:1", DONE), None, TipStatus.WON).status == "won"


def player(key: str, side: Side, minutes: int = 90, **extra: Any) -> PlayerFacts:
    names = {"guler": "Arda Güler", "kane": "Harry Kane", "sub": "Joe Sub", "bench": "Ben Bench"}
    values = {"started": minutes > 0, "shots": 3, "shots_on_target": 1} | extra
    return PlayerFacts(key=key, side=side, names=(names[key],), minutes=minutes, **values)


PLAYERS = (
    player("guler", HOME),
    player("kane", AWAY, shots=None, shots_on_target=None),
    player("sub", AWAY, 20, started=False),
    player("bench", HOME, 0),
)
FACTS = MatchFacts(
    score=Score(home=3, away=1),
    goals=(
        GoalFact(minute=5, player="kane", own_goal=True),
        GoalFact(minute=12, player="guler"),
        GoalFact(minute=60, player="guler"),
        GoalFact(minute=80, player="kane"),
    ),
    cards=(
        CardFact(side=HOME, minute=30, player="guler", kind="yellow"),
        CardFact(side=AWAY, minute=70, player="sub", kind="yellow"),
    ),
    corners=Score(home=7, away=3),
    shots=Score(home=14, away=9),
    shots_on_target=Score(home=6, away=6),
    players=PLAYERS,
)
OVER_9 = {"operator": "over", "threshold": 9.5}


def scorer(name: str, number: int = 1, **fields: Any) -> BetRule:
    return rule("scorer", player=name, operator="at_least", threshold=number, **fields)


def settled(bet: BetRule, facts: MatchFacts = FACTS) -> str:
    finished = match("3:1", "2:0", DONE)
    return evaluate_rule(bet, finished, facts).status


@pytest.mark.parametrize(
    ("bet", "expected"),
    [
        (scorer("Arda Guler", 2), "won"),
        (scorer("Arda Guler", 3), "lost"),
        (scorer("Harry Kane"), "won"),
        (scorer("Harry Kane", 2), "lost"),  # the own goal does not count
        (scorer("Harry Kane", **FIRST), "lost"),
        (scorer("Arda Guler", **SECOND), "won"),
        (scorer("Joe Sub"), "lost"),
        (scorer("Joe Sub", **FIRST), "open"),  # not on the pitch then
        (scorer("Ben Bench"), "open"),  # did not play: void with most companies
        (scorer("Ronaldo"), "open"),
        (scorer("Arda Guler", team="away"), "open"),
        (rule("first_scorer", player="Güler"), "won"),
        (rule("first_scorer", player="Kane"), "lost"),
        (rule("first_scorer", player="Joe Sub"), "open"),  # came on later
        (rule("last_scorer", player="Kane"), "won"),
        (rule("last_scorer", player="Güler"), "lost"),
        (rule("last_scorer", player="Joe Sub"), "lost"),
        (rule("corners", **OVER_9), "won"),
        (rule("corners", team="away", operator="at_least", threshold=4), "lost"),
        (rule("corners", selection="1"), "won"),
        (rule("corners", selection="X"), "lost"),
        (rule("corners", operator="under", threshold=10), "open"),  # exactly on the line
        (rule("shots", operator="under", threshold=22.5), "lost"),
        (rule("shots_on_target", selection="1"), "open"),  # equal: void or lost
        (rule("shots_on_target", selection="X"), "won"),
        (rule("player_shots", player="Güler", operator="over", threshold=2.5), "won"),
        (rule("player_shots_on_target", player="Güler", operator="over", threshold=1.5), "lost"),
        (rule("player_shots", player="Kane", operator="over", threshold=0.5), "open"),
        (rule("cards", card="any", operator="over", threshold=1.5), "won"),
        (rule("cards", card="red", operator="at_least", threshold=1), "lost"),
        (rule("cards", card="yellow", team="home", operator="exactly", threshold=1), "won"),
        (rule("player_cards", player="Güler", card="any", operator="at_least", threshold=1), "won"),
        (rule("player_cards", player="Kane", card="any", operator="at_least", threshold=1), "lost"),
    ],
)
def test_scorers_cards_and_statistics(bet: BetRule, expected: str) -> None:
    assert settled(bet) == expected
    assert evaluate_rule(bet, match("3:1", "2:0"), None).status == "open"  # still running


@pytest.mark.parametrize(
    "bet",
    [
        scorer("Arda Guler"),
        rule("corners", **OVER_9),
        rule("cards", card="any", **OVER_9),
        rule("player_shots", player="Güler", operator="over", threshold=0.5),
    ],
)
def test_missing_facts_are_never_guessed(bet: BetRule) -> None:
    finished = match("3:1", "2:0", DONE)
    empty = MatchFacts(score=Score(home=3, away=1))
    corrected = FACTS.model_copy(update={"score": Score(home=2, away=1)})
    for facts in (None, empty, corrected):
        by_hand = evaluate_rule(bet, finished, facts)
        assert by_hand.status == "open" and "selbst ein" in by_hand.note
        waiting = evaluate_rule(bet, finished, facts, facts_expected=True)
        assert (waiting.status, waiting.note) == ("open", "wartet auf die Spieldaten")


def test_an_unknown_scorer_only_matters_if_it_could_be_the_player() -> None:
    assert FACTS.goals is not None
    nameless = (*FACTS.goals[:3], GoalFact(minute=80, player=None))
    facts = FACTS.model_copy(update={"goals": nameless})
    assert settled(scorer("Arda Guler", 2), facts) == "won"
    assert settled(scorer("Arda Guler", 3), facts) == "open"
    assert settled(rule("last_scorer", player="Güler"), facts) == "open"


def test_statistics_with_extra_time_do_not_settle_90_minutes() -> None:
    facts = FACTS.model_copy(update={"extra_time": True})
    assert settled(rule("corners", **OVER_9), facts) == "open"
    assert settled(rule("corners", period="with_extra_time", **OVER_9), facts) == "won"
    assert settled(scorer("Arda Guler", 2), facts) == "won"  # goals have minutes
    assert settled(scorer("Joe Sub"), facts) == "open"  # maybe only came on in extra time


@pytest.mark.parametrize(
    ("minutes", "extra_time", "expected"),
    [
        (25, True, "open"),  # maybe only came on in extra time
        (60, True, "lost"),  # came on in the second half
        (25, False, "lost"),
    ],
)
def test_second_half_bets_on_a_substitute(minutes: int, extra_time: bool, expected: str) -> None:
    substitute = player("sub", AWAY, minutes, started=False)
    players = (*PLAYERS[:2], substitute)
    facts = FACTS.model_copy(update={"extra_time": extra_time, "players": players})
    assert settled(scorer("Joe Sub", **SECOND), facts) == expected
    assert settled(rule("last_scorer", player="Joe Sub", **SECOND), facts) == expected


@pytest.mark.parametrize(
    ("kinds", "number", "expected"),
    [
        # A sending-off is one or two cards, depending on the company.
        (["red"], 0.5, "won"),
        (["red"], 1.5, "open"),
        (["red"], 2.5, "lost"),
        (["yellow", "yellow", "red"], 1.5, "won"),
        (["yellow", "second_yellow"], 2.5, "open"),
        (["yellow", "second_yellow"], 3.5, "lost"),
    ],
)
def test_cards_companies_count_differently(kinds: list[str], number: float, expected: str) -> None:
    cards = tuple(CardFact(side=HOME, minute=50, player="guler", kind=kind) for kind in kinds)
    facts = FACTS.model_copy(update={"cards": cards})
    assert settled(rule("cards", card="any", operator="over", threshold=number), facts) == expected


def test_a_card_for_somebody_who_did_not_play_may_not_count() -> None:
    cards = (CardFact(side=HOME, minute=50, player="coach", kind="yellow"),)
    facts = FACTS.model_copy(update={"cards": cards})
    over = {"card": "any", "operator": "over"}
    assert settled(rule("cards", threshold=0.5, **over), facts) == "open"
    assert settled(rule("cards", threshold=1.5, **over), facts) == "lost"


def test_cards_have_to_fit_the_statistics() -> None:
    yellow = CardFact(side=HOME, minute=50, player="a", kind="yellow")
    none: dict[Side, int | None] = {HOME: None, AWAY: None}
    assert checked_cards([], none, none) == ()
    assert checked_cards([yellow], {HOME: 1, AWAY: 0}, none) == (yellow,)
    assert checked_cards([yellow], none, none) is None
    assert checked_cards([yellow], {HOME: 2, AWAY: 0}, none) is None
    nameless = yellow.model_copy(update={"player": None})
    assert checked_cards([nameless], {HOME: 1, AWAY: 0}, none) is None


def test_goals_have_to_fit_the_scores() -> None:
    first, own = GoalFact(minute=45, player="a"), GoalFact(minute=50, player="b", own_goal=True)
    late = GoalFact(minute=100, player="a")
    one, two = Score(home=1, away=0), Score(home=2, away=0)
    assert checked_goals([(HOME, first)], one, one, one) == (first,)
    assert checked_goals([(HOME, first)], two, two, one) is None
    assert checked_goals([(HOME, first)], one, one, Score()) is None
    assert checked_goals([(HOME, first), (HOME, own)], two, two, one) == (first, own)
    assert checked_goals([(HOME, first), (AWAY, own)], two, two, one) is None
    assert checked_goals([(HOME, first), (HOME, late)], two, one, one) == (first, late)
    assert checked_goals([(HOME, first), (HOME, late)], two, two, one) is None
    unknown = GoalFact(minute=0, player="a")
    assert checked_goals([(HOME, unknown)], one, one, None) is None


NO_CORNERS = FACTS.model_copy(update={"corners": None})
NO_PLAYERS = FACTS.model_copy(update={"players": ()})


@pytest.mark.parametrize(
    ("bet", "facts", "lacking"),
    [
        (scorer("Arda Guler"), None, True),
        (scorer("Arda Guler"), NO_CORNERS, False),
        (rule("corners", **OVER_9), NO_CORNERS, True),
        (rule("cards", card="any", **OVER_9), NO_CORNERS, False),
        (rule("cards", card="any", **OVER_9), FACTS.model_copy(update={"cards": None}), True),
        (scorer("Arda Guler"), FACTS.model_copy(update={"goals": None}), True),
        (scorer("Arda Guler"), NO_PLAYERS, True),
        (rule("cards", card="any", operator="over", threshold=0.5), NO_PLAYERS, True),
        (rule("cards", card="any", **OVER_9), NO_PLAYERS, False),
        # Open, but no further data would change that:
        (rule("cards", card="red", operator="over", threshold=0), NO_PLAYERS, False),
        (scorer("Ronaldo"), NO_CORNERS, False),
        (scorer("Ben Bench"), NO_CORNERS, False),
        (rule("shots_on_target", selection="1"), NO_CORNERS, False),
        (goals("over", 2.5), None, False),
    ],
)
def test_only_a_tip_without_its_data_waits(
    bet: BetRule, facts: MatchFacts | None, lacking: bool
) -> None:
    finished = match("3:1", "2:0", DONE)
    assert lacks_facts(bet, finished, facts) is lacking
    note = evaluate_rule(bet, finished, facts, facts_expected=True).note
    assert (note == "wartet auf die Spieldaten") is lacking


@pytest.mark.parametrize(
    ("bet", "expected"),
    [
        (rule("corners", team="away", operator="over", threshold=4.5), "won"),
        (rule("corners", selection="1"), "lost"),
        (goals("over", 2.5, team="away"), "won"),
        (asian("away", -1.5), "won"),
        (handicap(0, 1, "2"), "won"),
        (handicap(1, 0, "2"), "won"),
        (handicap(2, 0, "2"), "lost"),
        (rule("correct_score", home_goals=1, away_goals=3), "won"),
        (rule("result", selection="1"), "lost"),
        (rule("double_chance", selection="X2"), "won"),
        (rule("half_time_full_time", half_time_selection="2", selection="2"), "won"),
        (scorer("Arda Guler", team="away"), "won"),
        (rule("cards", card="any", team="away", operator="under", threshold=0.5), "lost"),
        (goals("over", 3.5), "won"),
    ],
)
def test_a_slip_may_print_the_teams_the_other_way_round(bet: BetRule, expected: str) -> None:
    """The slip says Sevilla - Real Madrid, the match is Real Madrid - Sevilla."""
    teams = {"home": Team(name="Real Madrid"), "away": Team(name="Sevilla")}
    finished = match("3:1", "2:0", DONE, **teams)
    turned = rule_for_match(bet, "FC Sevilla", "Real Madrid", finished)
    assert turned is not None
    assert evaluate_rule(turned, finished, FACTS).status == expected
    assert rule_for_match(bet, "Real Madrid", "FC Sevilla", finished) == bet
