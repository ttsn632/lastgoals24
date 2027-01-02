"""Bets beyond the simple markets, as rules a program can settle. Pure, no AI in here.

Claude reads the printed text once (`ai.py`) and fills in a `BetReading`. `checked_rule`
turns it into a `BetRule` only if it is complete, makes sense and uses nothing that the
text does not say. Everything else stays a bet the user settles by hand.
"""

from __future__ import annotations

import re
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, ConfigDict, ValidationError, model_validator

from backend.accounts.matching import name_words

MAX_GOALS = 15
MAX_COUNT = 60
MAX_HANDICAP = 9


class RuleMarket(StrEnum):
    """Kinds of bets a rule can describe."""

    RESULT = "result"
    DOUBLE_CHANCE = "double_chance"
    DRAW_NO_BET = "draw_no_bet"
    HALF_TIME_FULL_TIME = "half_time_full_time"
    CORRECT_SCORE = "correct_score"
    HANDICAP = "handicap"
    """Three-way, with a score to start from such as 0:1."""
    ASIAN_HANDICAP = "asian_handicap"
    """Two-way, `threshold` goals are added to `team`."""
    BOTH_SCORE = "both_score"
    GOALS = "goals"
    """Of the match, or of `team`."""
    SCORER = "scorer"
    FIRST_SCORER = "first_scorer"
    LAST_SCORER = "last_scorer"
    CARDS = "cards"
    PLAYER_CARDS = "player_cards"
    CORNERS = "corners"
    SHOTS = "shots"
    SHOTS_ON_TARGET = "shots_on_target"
    PLAYER_SHOTS = "player_shots"
    PLAYER_SHOTS_ON_TARGET = "player_shots_on_target"


class Period(StrEnum):
    """The part of the match that counts."""

    REGULAR = "regular"
    """90 minutes with stoppage time."""
    FIRST_HALF = "first_half"
    SECOND_HALF = "second_half"
    WITH_EXTRA_TIME = "with_extra_time"


Outcome = Literal["1", "X", "2"]


class BetReading(BaseModel):
    """What Claude read from a bet's text. Not checked yet."""

    market: Literal[
        "result",
        "double_chance",
        "draw_no_bet",
        "half_time_full_time",
        "correct_score",
        "handicap",
        "asian_handicap",
        "both_score",
        "goals",
        "scorer",
        "first_scorer",
        "last_scorer",
        "cards",
        "player_cards",
        "corners",
        "shots",
        "shots_on_target",
        "player_shots",
        "player_shots_on_target",
        "unclear",
    ]
    period: Literal["regular", "first_half", "second_half", "with_extra_time"]
    team: Literal["home", "away"] | None
    player: str | None
    selection: Literal["1", "X", "2", "1X", "X2", "12", "yes", "no"] | None
    half_time_selection: Outcome | None
    operator: Literal["over", "under", "at_least", "at_most", "exactly"] | None
    threshold: float | None
    home_goals: int | None
    away_goals: int | None
    card: Literal["any", "yellow", "red"] | None


_PLAYER_NUMBER = {"player", "operator", "threshold"}
_NUMBER = {"operator", "threshold"}
_FIELDS: dict[RuleMarket, tuple[set[str], set[str]]] = {
    RuleMarket.RESULT: ({"selection"}, set()),
    RuleMarket.DOUBLE_CHANCE: ({"selection"}, set()),
    RuleMarket.DRAW_NO_BET: ({"selection"}, set()),
    RuleMarket.HALF_TIME_FULL_TIME: ({"selection", "half_time_selection"}, set()),
    RuleMarket.CORRECT_SCORE: ({"home_goals", "away_goals"}, set()),
    RuleMarket.HANDICAP: ({"selection", "home_goals", "away_goals"}, set()),
    RuleMarket.ASIAN_HANDICAP: ({"team", "threshold"}, set()),
    RuleMarket.BOTH_SCORE: ({"selection"}, set()),
    RuleMarket.GOALS: (_NUMBER, {"team"}),
    RuleMarket.SCORER: (_PLAYER_NUMBER, {"team"}),
    RuleMarket.FIRST_SCORER: ({"player"}, {"team"}),
    RuleMarket.LAST_SCORER: ({"player"}, {"team"}),
    RuleMarket.CARDS: ({"card", *_NUMBER}, {"team"}),
    RuleMarket.PLAYER_CARDS: ({"card", *_PLAYER_NUMBER}, {"team"}),
    RuleMarket.CORNERS: (set(), {"team", "selection", *_NUMBER}),
    RuleMarket.SHOTS: (set(), {"team", "selection", *_NUMBER}),
    RuleMarket.SHOTS_ON_TARGET: (set(), {"team", "selection", *_NUMBER}),
    RuleMarket.PLAYER_SHOTS: (_PLAYER_NUMBER, {"team"}),
    RuleMarket.PLAYER_SHOTS_ON_TARGET: (_PLAYER_NUMBER, {"team"}),
}
"""Fields a market needs, and fields it may have."""

_SELECTIONS: dict[RuleMarket, tuple[str, ...]] = {
    RuleMarket.DOUBLE_CHANCE: ("1X", "X2", "12"),
    RuleMarket.DRAW_NO_BET: ("1", "2"),
    RuleMarket.BOTH_SCORE: ("yes", "no"),
}
_ANY_RESULT = ("1", "X", "2")

SCORE_MARKETS = frozenset(
    {
        RuleMarket.RESULT,
        RuleMarket.DOUBLE_CHANCE,
        RuleMarket.DRAW_NO_BET,
        RuleMarket.HALF_TIME_FULL_TIME,
        RuleMarket.CORRECT_SCORE,
        RuleMarket.HANDICAP,
        RuleMarket.ASIAN_HANDICAP,
        RuleMarket.BOTH_SCORE,
        RuleMarket.GOALS,
    }
)
"""Settled by the score alone, so they also say how they stand during the match."""
_SCORERS = frozenset({RuleMarket.SCORER, RuleMarket.FIRST_SCORER, RuleMarket.LAST_SCORER})


class BetRule(BaseModel):
    """A bet that can be settled. Only complete and sensible ones can be created."""

    model_config = ConfigDict(frozen=True, extra="ignore")

    market: RuleMarket
    period: Period = Period.REGULAR
    team: Literal["home", "away"] | None = None
    player: str | None = None
    selection: str | None = None
    half_time_selection: Outcome | None = None
    operator: Literal["over", "under", "at_least", "at_most", "exactly"] | None = None
    threshold: float | None = None
    home_goals: int | None = None
    away_goals: int | None = None
    card: Literal["any", "yellow", "red"] | None = None

    @property
    def needs_halves(self) -> bool:
        return self.market is RuleMarket.HALF_TIME_FULL_TIME or self.period in (
            Period.FIRST_HALF,
            Period.SECOND_HALF,
        )

    @model_validator(mode="after")
    def _fits(self) -> BetRule:
        needed, allowed = _FIELDS[self.market]
        given = {
            name
            for name in type(self).model_fields
            if name not in ("market", "period") and getattr(self, name) is not None
        }
        if not needed <= given or given - needed - allowed:
            raise ValueError("fields do not fit the market")
        if self.selection is not None and self.selection not in _SELECTIONS.get(
            self.market, _ANY_RESULT
        ):
            raise ValueError("selection does not fit the market")
        if self.player is not None and not name_words(self.player):
            raise ValueError("no name")
        self._check_period()
        self._check_numbers()
        return self

    def _check_period(self) -> None:
        if self.market is RuleMarket.HALF_TIME_FULL_TIME and self.period is not Period.REGULAR:
            raise ValueError("half-time/full-time is about 90 minutes")
        # Cards and statistics are not known by half, a card in the break would be a guess.
        if self.needs_halves and self.market not in SCORE_MARKETS | _SCORERS:
            raise ValueError("not known for one half")

    def _check_numbers(self) -> None:
        if (self.operator is None) != (self.threshold is None) and (
            self.market is not RuleMarket.ASIAN_HANDICAP
        ):
            raise ValueError("operator and threshold belong together")
        if self.market in (RuleMarket.CORNERS, RuleMarket.SHOTS, RuleMarket.SHOTS_ON_TARGET) and (
            (self.selection is None) == (self.threshold is None)
            or (self.selection is not None and self.team is not None)
        ):
            raise ValueError("either a number or which team has more")
        goals = (self.home_goals, self.away_goals)
        if any(number is not None and not 0 <= number <= MAX_GOALS for number in goals):
            raise ValueError("no such score")
        if self.market is RuleMarket.HANDICAP and (
            min(self.home_goals or 0, self.away_goals or 0) != 0 or goals == (0, 0)
        ):
            raise ValueError("a handicap gives one team a lead")
        if self.threshold is None:
            return
        if self.threshold * 4 != int(self.threshold * 4):
            raise ValueError("no betting line")
        if self.market is RuleMarket.ASIAN_HANDICAP:
            if abs(self.threshold) > MAX_HANDICAP:
                raise ValueError("no such handicap")
            return
        most = MAX_GOALS if self.market in (RuleMarket.GOALS, RuleMarket.SCORER) else MAX_COUNT
        if not 0 <= self.threshold <= most:
            raise ValueError("no such number")
        if self.operator in ("at_least", "at_most", "exactly") and self.threshold % 1:
            raise ValueError("not a whole number")
        if self.operator == "at_least" and self.threshold < 1:
            raise ValueError("always true")


def checked_rule(reading: BetReading, text: str) -> BetRule | None:
    """The rule Claude read, or None if it is unclear or says more than the text."""
    if reading.market == "unclear":
        return None
    try:
        rule = BetRule.model_validate(reading.model_dump())
    except ValidationError:
        return None
    return rule if _is_backed_by(rule, text) else None


_COUNTED = {
    "ein": 1, "eine": 1, "einen": 1, "one": 1,
    "zwei": 2, "two": 2, "doppelpack": 2, "zweimal": 2,
    "drei": 3, "three": 3, "hattrick": 3, "dreierpack": 3, "dreimal": 3,
}  # fmt: skip


def _is_backed_by(rule: BetRule, text: str) -> bool:
    """True if the player and every number of the rule are in the text."""
    words = name_words(text)
    if rule.player is not None and not set(name_words(rule.player)) <= set(words):
        return False
    numbers = {float(n.replace(",", ".")) for n in re.findall(r"\d+(?:[.,]\d+)?", text)}
    numbers |= {float(_COUNTED[word]) for word in words if word in _COUNTED}
    if rule.market is RuleMarket.CORRECT_SCORE:
        return {rule.home_goals, rule.away_goals} <= numbers
    if rule.market is RuleMarket.HANDICAP:
        return max(rule.home_goals or 0, rule.away_goals or 0) in numbers
    if rule.threshold is None:
        return True
    wanted = abs(rule.threshold)
    if wanted in numbers:
        return True
    if wanted % 0.5 == 0.25:  # "0.5/1.0" and "0,5-1" mean 0.75
        return {wanted - 0.25, wanted + 0.25} <= numbers
    # "Torschütze", "bekommt eine Karte", "trifft nicht", "beide über 0,5" name no number.
    implied = (rule.operator, rule.threshold) in {
        ("at_least", 1), ("over", 0.5), ("under", 0.5), ("at_most", 0), ("exactly", 0),
    }  # fmt: skip
    if implied:
        return True
    # "2 oder mehr" may have been read as over 1.5, "2+" likewise.
    return (rule.operator == "over" and wanted + 0.5 in numbers) or (
        rule.operator == "under" and wanted - 0.5 in numbers
    )
