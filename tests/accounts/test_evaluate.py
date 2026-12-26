"""Tip and slip status: pure functions."""

from __future__ import annotations

import pytest

from backend.accounts.evaluate import (
    Bet,
    Market,
    TipStatus,
    evaluate_slip,
    evaluate_tip,
    is_valid_bet,
    possible_payout,
)
from backend.models import Match, MatchStatus, Score
from tests.conftest import make_match

HOME_WIN = Bet(Market.RESULT, "1")
OVER = Bet(Market.OVER_UNDER, "over", 2.5)
UNDER = Bet(Market.OVER_UNDER, "under", 2.5)
BOTH = Bet(Market.BOTH_SCORE, "yes")
NOT_BOTH = Bet(Market.BOTH_SCORE, "no")
LIVE, DONE = MatchStatus.SECOND_HALF, MatchStatus.FINISHED


def match(home: int, away: int, status: MatchStatus = LIVE, **extra: object) -> Match:
    return make_match(score=Score(home=home, away=away), status=status, **extra)


@pytest.mark.parametrize(
    ("bet", "home", "away", "live", "final"),
    [
        (HOME_WIN, 1, 0, "good", "won"),
        (HOME_WIN, 0, 0, "shaky", "lost"),
        (HOME_WIN, 0, 2, "shaky", "lost"),
        (Bet(Market.RESULT, "X"), 1, 1, "good", "won"),
        (Bet(Market.RESULT, "X"), 1, 0, "shaky", "lost"),
        (Bet(Market.RESULT, "2"), 0, 1, "good", "won"),
        (Bet(Market.DOUBLE_CHANCE, "1X"), 0, 0, "good", "won"),
        (Bet(Market.DOUBLE_CHANCE, "1X"), 0, 1, "shaky", "lost"),
        (Bet(Market.DOUBLE_CHANCE, "X2"), 0, 1, "good", "won"),
        (Bet(Market.DOUBLE_CHANCE, "12"), 1, 1, "shaky", "lost"),
        (Bet(Market.DOUBLE_CHANCE, "12"), 1, 2, "good", "won"),
        (OVER, 1, 1, "shaky", "lost"),
        (OVER, 2, 1, "won", "won"),  # no goal can change it any more
        (UNDER, 1, 1, "good", "won"),
        (UNDER, 2, 1, "lost", "lost"),
        (BOTH, 1, 0, "shaky", "lost"),
        (BOTH, 1, 1, "won", "won"),
        (NOT_BOTH, 3, 0, "good", "won"),
        (NOT_BOTH, 1, 1, "lost", "lost"),
    ],
)
def test_every_market_live_and_after_the_final_whistle(
    bet: Bet, home: int, away: int, live: str, final: str
) -> None:
    assert evaluate_tip(bet, match(home, away)).status == live
    assert evaluate_tip(bet, match(home, away, DONE)).status == final


@pytest.mark.parametrize(
    ("bet", "home", "away", "note"),
    [
        (OVER, 1, 1, "noch 1 Tor nötig"),
        (OVER, 0, 0, "noch 3 Tore nötig"),
        (UNDER, 1, 0, "höchstens noch 1 Tor"),
        (UNDER, 1, 1, "kein Tor mehr erlaubt"),
        (HOME_WIN, 0, 0, "noch 1 Tor nötig"),
        (HOME_WIN, 0, 1, "noch 2 Tore nötig"),
        (Bet(Market.DOUBLE_CHANCE, "1X"), 0, 2, "noch 2 Tore nötig"),
        (Bet(Market.DOUBLE_CHANCE, "12"), 0, 0, "noch 1 Tor nötig"),
        (Bet(Market.RESULT, "X"), 1, 0, "Ausgleich fehlt, noch 1 Tor"),
        (BOTH, 1, 0, "es fehlt noch ein Tor von Borussia Dortmund"),
    ],
)
def test_note_says_what_is_missing(bet: Bet, home: int, away: int, note: str) -> None:
    assert evaluate_tip(bet, match(home, away)).note == note


@pytest.mark.parametrize(
    ("status", "expected"),
    [
        (MatchStatus.SCHEDULED, "open"),
        (MatchStatus.POSTPONED, "open"),
        (MatchStatus.CANCELLED, "void"),
        (MatchStatus.HALF_TIME, "shaky"),
        (MatchStatus.INTERRUPTED, "shaky"),
    ],
)
def test_match_status(status: MatchStatus, expected: str) -> None:
    assert evaluate_tip(HOME_WIN, match(0, 0, status)).status == expected


def test_extra_time_does_not_count() -> None:
    """1:1 after 90 minutes, 2:1 after extra time: "1" and "over 2.5" are lost."""
    for status in (MatchStatus.EXTRA_TIME, MatchStatus.PENALTIES, DONE):
        cup = match(2, 1, status, fulltime_score=Score(home=1, away=1))
        assert evaluate_tip(HOME_WIN, cup).status == "lost"
        assert evaluate_tip(OVER, cup).status == "lost"
        assert evaluate_tip(Bet(Market.RESULT, "X"), cup).status == "won"


@pytest.mark.parametrize("bet", [HOME_WIN, OVER, UNDER, BOTH, NOT_BOTH])
def test_a_match_without_a_valid_score_settles_nothing(bet: Bet) -> None:
    for home, away in ((0, 0), (3, 0)):
        awarded = match(home, away, DONE, score_counts=False)
        assert evaluate_tip(bet, awarded).status == "open"
        assert evaluate_tip(bet, awarded, TipStatus.WON).status == "won"


def test_a_goal_taken_back_reopens_the_tip() -> None:
    assert evaluate_tip(OVER, match(2, 1)).status == "won"
    assert evaluate_tip(OVER, match(1, 1)).status == "shaky"


def test_unassigned_and_other_bets_stay_open_until_set_by_hand() -> None:
    other = Bet(Market.OTHER)
    assert evaluate_tip(HOME_WIN, None).status == "open"
    assert evaluate_tip(other, match(3, 0, DONE)).status == "open"
    assert evaluate_tip(other, match(3, 0, DONE), TipStatus.WON).status == "won"
    assert evaluate_tip(HOME_WIN, match(0, 1, DONE), TipStatus.VOID).status == "void"


@pytest.mark.parametrize(
    ("bet", "valid"),
    [
        (OVER, True),
        (Bet(Market.OVER_UNDER, "over", 2.0), False),
        (Bet(Market.OVER_UNDER, "over", 2.25), False),
        (Bet(Market.OVER_UNDER, "over", None), False),
        (Bet(Market.RESULT, "1X"), False),
        (Bet(Market.RESULT, "1", 2.5), False),
        (Bet(Market.RESULT, None), False),
        (Bet(Market.OTHER), False),
    ],
)
def test_valid_bets(bet: Bet, valid: bool) -> None:
    assert is_valid_bet(bet) is valid


@pytest.mark.parametrize(
    ("tips", "expected"),
    [
        ("won won", "won"),
        ("won void", "won"),
        ("void void", "void"),
        ("won lost open", "lost"),
        ("won shaky open", "shaky"),
        ("won open", "good"),
        ("good open", "good"),
        ("open open", "open"),
        ("void open", "open"),
    ],
)
def test_slip_status(tips: str, expected: str) -> None:
    assert evaluate_slip([TipStatus(tip) for tip in tips.split()]) == expected


def test_void_tips_lower_the_payout() -> None:
    won, void = TipStatus.WON, TipStatus.VOID
    assert possible_payout(1000, 5090, [(won, 1.85), (won, 1.6), (won, 1.72)]) == 5090
    assert possible_payout(1000, 5090, [(won, 1.85), (void, 1.6), (won, 1.72)]) == 3181
    assert possible_payout(1000, 5090, [(void, 1.85), (void, 1.6)]) == 1000
    assert possible_payout(1000, 5090, [(won, 1.85), (void, None)]) == 5090
