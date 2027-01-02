"""How a tip and a slip stand. Pure functions, no clock, no database.

Every result is computed from the current match state, never stored. A goal that VAR
takes back therefore corrects a tip by itself.

Bets are settled on the score after 90 minutes. Extra time and shootouts do not count.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from enum import StrEnum

from backend.models import Match, MatchStatus, Phase, Score


class Market(StrEnum):
    """Kinds of bets. `OTHER` is kept as text. It is settled by its rule (`rules.py`,
    `settle.py`) if the text could be read as one, else by the user."""

    RESULT = "1x2"
    DOUBLE_CHANCE = "double_chance"
    OVER_UNDER = "over_under"
    BOTH_SCORE = "btts"
    OTHER = "other"


SELECTIONS: dict[Market, tuple[str, ...]] = {
    Market.RESULT: ("1", "X", "2"),
    Market.DOUBLE_CHANCE: ("1X", "X2", "12"),
    Market.OVER_UNDER: ("over", "under"),
    Market.BOTH_SCORE: ("yes", "no"),
    Market.OTHER: (),
}


class TipStatus(StrEnum):
    """Status of a tip, and of a whole slip."""

    OPEN = "open"
    GOOD = "good"
    """Running, and won if it ended like this."""
    SHAKY = "shaky"
    """Running, and lost if it ended like this."""
    WON = "won"
    LOST = "lost"
    VOID = "void"

    @property
    def settled(self) -> bool:
        return self in (TipStatus.WON, TipStatus.LOST, TipStatus.VOID)


@dataclass(frozen=True)
class Bet:
    """What was bet on in one match."""

    market: Market
    selection: str | None = None
    line: float | None = None
    """Over/under only: 0.5, 1.5, 2.5, ..."""


@dataclass(frozen=True)
class TipResult:
    """Status plus a short German note such as "noch 1 Tor nötig"."""

    status: TipStatus
    note: str = ""


def is_valid_bet(bet: Bet) -> bool:
    """True if market, selection and line fit together and can be evaluated."""
    if bet.selection not in SELECTIONS[bet.market]:
        return False
    if bet.market is Market.OVER_UNDER:
        return bet.line is not None and 0 < bet.line < 20 and bet.line % 1 == 0.5
    return bet.line is None


def evaluate_tip(bet: Bet, match: Match | None, manual: TipStatus | None = None) -> TipResult:
    """Status of one tip.

    Args:
        match: Current state of the assigned match, None if there is none.
        manual: Result the user set; it always wins.
    """
    early = result_without_score(match, manual)
    if early is not None and (early.status.settled or match is None or is_valid_bet(bet)):
        return early
    if not is_valid_bet(bet):
        return TipResult(TipStatus.OPEN, "wird nicht automatisch ausgewertet")
    assert match is not None  # guaranteed by result_without_score

    score = match.fulltime_score or match.score
    holds, note = _check(bet, score, match)
    if is_regular_time_over(match) or _is_decided(bet, score):
        return TipResult(TipStatus.WON if holds else TipStatus.LOST)
    return TipResult(TipStatus.GOOD if holds else TipStatus.SHAKY, note)


def result_without_score(match: Match | None, manual: TipStatus | None) -> TipResult | None:
    """The status if it does not depend on how the match stands, None if it does."""
    if manual is not None:
        return TipResult(manual, "von dir eingetragen")
    if match is None:
        return TipResult(TipStatus.OPEN, "kein Spiel zugeordnet")
    if match.status is MatchStatus.CANCELLED:
        return TipResult(TipStatus.VOID, "Spiel abgesagt")
    if match.status is MatchStatus.POSTPONED:
        return TipResult(TipStatus.OPEN, "Spiel verlegt")
    if match.phase is Phase.UPCOMING:
        return TipResult(TipStatus.OPEN, "noch nicht angefangen")
    if not match.score_counts:
        return TipResult(TipStatus.OPEN, "kein Ergebnis nach 90 Minuten, trag es selbst ein")
    return None


def is_regular_time_over(match: Match) -> bool:
    """True if the score after 90 minutes is final."""
    return match.phase is Phase.FINISHED or (
        match.fulltime_score is not None
        and match.status
        in (MatchStatus.EXTRA_TIME, MatchStatus.EXTRA_TIME_BREAK, MatchStatus.PENALTIES)
    )


def _check(bet: Bet, score: Score, match: Match) -> tuple[bool, str]:
    """(would the tip win at this score, what is missing or allowed)."""
    lead = score.home - score.away
    if bet.market is Market.OVER_UNDER:
        assert bet.line is not None  # guaranteed by is_valid_bet
        missing = int(bet.line + 0.5) - (score.home + score.away)
        if bet.selection == "over":
            return missing <= 0, f"noch {goals_text(missing)} nötig"
        allowed = missing - 1
        note = f"höchstens noch {goals_text(allowed)}" if allowed else "kein Tor mehr erlaubt"
        return missing > 0, note
    if bet.market is Market.BOTH_SCORE:
        both = score.home > 0 and score.away > 0
        if bet.selection == "no":
            return not both, "bleibt so, solange ein Team ohne Tor ist"
        blank = [
            team.name for team, n in ((match.home, score.home), (match.away, score.away)) if not n
        ]
        return both, f"es fehlt noch ein Tor von {' und '.join(blank)}"
    outcome = "1" if lead > 0 else "2" if lead < 0 else "X"
    assert bet.selection is not None  # guaranteed by is_valid_bet
    if outcome in bet.selection:
        return True, "passt beim aktuellen Stand"
    if bet.selection == "X":
        return False, f"Ausgleich fehlt, noch {goals_text(abs(lead))}"
    # A single winner needs a lead, "1X"/"X2" only a draw, "12" any goal.
    return False, f"noch {goals_text(abs(lead) + (0 if 'X' in bet.selection else 1))} nötig"


def goals_text(count: int) -> str:
    return "1 Tor" if count == 1 else f"{count} Tore"


def _is_decided(bet: Bet, score: Score) -> bool:
    """True if no further goal can change the tip."""
    if bet.market is Market.OVER_UNDER:
        assert bet.line is not None
        return score.home + score.away > bet.line
    return bet.market is Market.BOTH_SCORE and score.home > 0 and score.away > 0


def evaluate_slip(tips: Sequence[TipStatus]) -> TipStatus:
    """Status of a single or accumulator bet: one lost tip loses it."""
    if TipStatus.LOST in tips:
        return TipStatus.LOST
    if tips and all(tip.settled for tip in tips):
        return TipStatus.VOID if set(tips) == {TipStatus.VOID} else TipStatus.WON
    if TipStatus.SHAKY in tips:
        return TipStatus.SHAKY
    if TipStatus.GOOD in tips or TipStatus.WON in tips:
        return TipStatus.GOOD
    return TipStatus.OPEN


def possible_payout(
    stake_cents: int, payout_cents: int, tips: Sequence[tuple[TipStatus, float | None]]
) -> int:
    """Payout in cents as the slip stands: void tips count with odds of 1.

    A void tip without readable odds leaves the payout unchanged. The result never
    falls below the stake; if every tip is void it is the stake.
    """
    void = [odds for status, odds in tips if status is TipStatus.VOID]
    if tips and len(void) == len(tips):
        return stake_cents
    if not void:
        return payout_cents
    value = Decimal(payout_cents)
    for odds in void:
        if odds:
            value /= Decimal(str(odds))
    return max(stake_cents, int(value.to_integral_value(rounding=ROUND_HALF_UP)))
