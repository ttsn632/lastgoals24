"""What happened in a finished match, as far as bets need it. Independent of the provider.

Everything here was checked when it was read: a list that does not fit the score, or card
events that do not fit the card statistics, are None ("not known") instead of wrong.
"""

from __future__ import annotations

from backend.models import Frozen, Score, Side


class GoalFact(Frozen):
    """A goal in play, without shootout kicks and goals taken back."""

    minute: int
    """90 for 90+3, so 91 and later is extra time."""
    player: str | None
    """`PlayerFacts.key` of the scorer, None if not known."""
    own_goal: bool = False


class CardFact(Frozen):
    """A card as reported. A second yellow card may come as `second_yellow`, as another
    yellow one, as a red one, or as both."""

    side: Side
    minute: int
    player: str | None
    kind: str
    """`yellow`, `second_yellow` or `red`."""


class PlayerFacts(Frozen):
    """A player of the squad. Numbers are None if the provider does not say."""

    key: str
    side: Side
    names: tuple[str, ...]
    """Spellings of the name, e.g. "Arda Güler" and "A. Güler"."""
    minutes: int = 0
    """0 if he did not play."""
    started: bool = False
    shots: int | None = None
    shots_on_target: int | None = None


class MatchFacts(Frozen):
    """Events and statistics of one finished match."""

    score: Score
    """The final score these facts belong to."""
    extra_time: bool = False
    """The statistics then include it; how much of them fell into 90 minutes is unknown."""
    goals: tuple[GoalFact, ...] | None = None
    """In order. None if they do not add up to the score."""
    cards: tuple[CardFact, ...] | None = None
    """None if they do not fit the statistics."""
    corners: Score | None = None
    shots: Score | None = None
    shots_on_target: Score | None = None
    players: tuple[PlayerFacts, ...] = ()

    @property
    def complete(self) -> bool:
        """False if asking the provider again later may bring more."""
        return bool(
            self.players
            and self.goals is not None
            and self.cards is not None
            and self.corners
            and self.shots
            and self.shots_on_target
        )


def card_range(cards: list[CardFact], kind: str) -> tuple[int, int]:
    """Least and most cards of a kind that one player's cards may count as.

    Betting companies count a sending-off differently: a red card as one or two cards, a
    second yellow card as yellow, as red or as both.

    Args:
        cards: All cards of one player.
        kind: `yellow`, `red` or `any`.
    """
    yellow = any(card.kind == "yellow" for card in cards)
    yellows = sum(card.kind == "yellow" for card in cards)
    sent_off = yellows > 1 or any(card.kind != "yellow" for card in cards)
    if not cards:
        return 0, 0
    if not sent_off:
        return {"yellow": (1, 1), "red": (0, 0), "any": (1, 1)}[kind]
    if not yellow and all(card.kind == "red" for card in cards):
        return {"yellow": (0, 0), "red": (1, 1), "any": (1, 2)}[kind]
    return {"yellow": (1, 2), "red": (0, 1), "any": (2, 3)}[kind]


def checked_cards(
    cards: list[CardFact], yellow: dict[Side, int | None], red: dict[Side, int | None]
) -> tuple[CardFact, ...] | None:
    """The cards, or None if they do not fit the numbers of the team statistics.

    Args:
        yellow, red: Cards per team. None means the provider has no number, which only
            fits a team without such cards.
    """
    for side in Side:
        by_player: dict[str, list[CardFact]] = {}
        for card in cards:
            if card.side is side:
                if card.player is None:  # a first or a second card: nobody knows
                    return None
                by_player.setdefault(card.player, []).append(card)
        for kind, numbers in (("yellow", yellow), ("red", red)):
            ranges = [card_range(own, kind) for own in by_player.values()]
            low, high = sum(r[0] for r in ranges), sum(r[1] for r in ranges)
            if not low <= (numbers[side] or 0) <= high:
                return None
    return tuple(cards)


def checked_goals(
    goals: list[tuple[Side, GoalFact]], score: Score, fulltime: Score, halftime: Score | None
) -> tuple[GoalFact, ...] | None:
    """The goals in order, or None if they do not add up to the scores.

    Args:
        goals: Each with the team it counts for.
    """
    if any(goal.minute < 1 for _, goal in goals):  # unknown
        return None
    limits = [(200, score), (90, fulltime)]
    if halftime is not None:
        limits.append((45, halftime))
    for last_minute, expected in limits:
        sides = [side for side, goal in goals if goal.minute <= last_minute]
        if Score(home=sides.count(Side.HOME), away=sides.count(Side.AWAY)) != expected:
            return None
    return tuple(goal for _, goal in goals)
