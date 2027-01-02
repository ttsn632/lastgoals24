"""How a bet with a rule stands. Pure functions, no clock, no database, no AI.

Bets on the score also say how they stand during the match. Goalscorers, cards and
statistics are settled after the final whistle, from `MatchFacts`. Whatever the data does
not clearly decide stays open, with a note that the user has to settle it.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from itertools import product

from backend.accounts.evaluate import (
    TipResult,
    TipStatus,
    goals_text,
    is_regular_time_over,
    result_without_score,
)
from backend.accounts.matching import find_player, same_sides
from backend.accounts.rules import MAX_GOALS, SCORE_MARKETS, BetRule, Period, RuleMarket
from backend.match_facts import CardFact, GoalFact, MatchFacts, PlayerFacts, card_range
from backend.models import Match, MatchStatus, Phase, Score, Side

WON, LOST, VOID = TipStatus.WON, TipStatus.LOST, TipStatus.VOID
BY_HAND = "trag das Ergebnis selbst ein"
AFTER_THE_MATCH = "wird nach dem Abpfiff ausgewertet"
WAITING = "wartet auf die Spieldaten"
SECOND_HALF_ONLY = "zählt erst ab der 2. Halbzeit"

_AFTER_FIRST_HALF = frozenset(
    {
        MatchStatus.HALF_TIME,
        MatchStatus.SECOND_HALF,
        MatchStatus.EXTRA_TIME_BREAK,
        MatchStatus.EXTRA_TIME,
        MatchStatus.PENALTIES,
        MatchStatus.FINISHED,
    }
)


class _Undecided(Exception):
    """The data does not settle the bet. The message says why, for the user."""


class _Missing(_Undecided):
    """Data the bet needs is not there. The provider may still deliver it."""


def rule_for_match(rule: BetRule, home: str, away: str, match: Match) -> BetRule | None:
    """The rule as seen from the home and away team of the assigned match.

    A slip may print the teams the other way round. None if the bet depends on the side and
    it is unclear which printed team is which.

    Args:
        home, away: The teams as printed, which is the order the rule was read in.
    """
    mirrored = rule.mirrored()
    if mirrored == rule:
        return rule
    same = same_sides(home, away, match.home.name, match.away.name)
    if same is None:
        return None
    return rule if same else mirrored


def lacks_facts(rule: BetRule, match: Match, facts: MatchFacts | None) -> bool:
    """True if settling the rule on a finished match needs data that is not known yet."""
    if rule.market in SCORE_MARKETS:
        return rule.needs_halves and match.halftime_score is None
    if facts is None:
        return True
    try:
        _settle(rule, match, facts)
    except _Undecided as undecided:
        return isinstance(undecided, _Missing)
    return False


def evaluate_rule(
    rule: BetRule,
    match: Match | None,
    facts: MatchFacts | None,
    manual: TipStatus | None = None,
    *,
    facts_expected: bool = False,
    sides_clear: bool = True,
) -> TipResult:
    """Status of a tip with a rule.

    Args:
        match: Current state of the assigned match, None if there is none.
        facts: What is known about it after the final whistle.
        manual: Result the user set; it always wins.
        facts_expected: True while facts, or better ones, may still be loaded.
        sides_clear: False if `rule_for_match` found no answer.
    """
    if (
        manual is None
        and match is not None
        and match.status is MatchStatus.CANCELLED
        and rule.period is Period.FIRST_HALF
        and match.halftime_score is not None
    ):
        return _by_hand("Spiel abgebrochen")
    early = result_without_score(match, manual)
    if early is not None:
        return early
    assert match is not None  # guaranteed by result_without_score
    if not sides_clear:
        return _by_hand("Heim- und Auswärtsteam nicht eindeutig")
    if rule.market in SCORE_MARKETS:
        return _evaluate_score(rule, match, facts_expected)
    if match.phase is not Phase.FINISHED:
        return TipResult(TipStatus.OPEN, AFTER_THE_MATCH)
    if facts_expected and lacks_facts(rule, match, facts):
        return TipResult(TipStatus.OPEN, WAITING)
    if facts is None:
        return _by_hand("keine Spieldaten")
    try:
        return TipResult(*_settle(rule, match, facts))
    except _Undecided as undecided:
        return _by_hand(str(undecided))


def _by_hand(reason: str) -> TipResult:
    return TipResult(TipStatus.OPEN, f"{reason}, {BY_HAND}")


# --- Numbers ------------------------------------------------------------------------


def _number_outcome(rule: BetRule, value: int) -> TipStatus | None:
    """WON or LOST for a count, None if it lies exactly on the line or wins half."""
    line = rule.threshold
    assert line is not None  # guaranteed by BetRule
    if rule.operator == "at_least":
        return WON if value >= line else LOST
    if rule.operator == "at_most":
        return WON if value <= line else LOST
    if rule.operator == "exactly":
        return WON if value == line else LOST
    sign = 1 if rule.operator == "over" else -1
    outcomes = {_line_outcome(sign * (value - part)) for part in _lines(line)}
    # Some companies give the stake back on a whole line, others count it as lost.
    return outcomes.pop() if len(outcomes) == 1 and VOID not in outcomes else None


def _lines(line: float) -> tuple[float, ...]:
    """A quarter line is two bets on the lines next to it."""
    return (line - 0.25, line + 0.25) if line % 0.5 else (line,)


def _line_outcome(lead: float) -> TipStatus:
    return WON if lead > 0 else LOST if lead < 0 else VOID


def _range_outcome(rule: BetRule, low: int, high: int) -> TipStatus:
    """The outcome if it is the same for every count that is possible."""
    outcomes = {_number_outcome(rule, value) for value in range(low, high + 1)}
    outcome = outcomes.pop()
    if outcomes:
        raise _Undecided("Karten zählen je nach Anbieter anders")
    if outcome is None:
        raise _Undecided("genau auf der Linie")
    return outcome


def _most_outcome(rule: BetRule, count: Score) -> TipStatus:
    """Which team has more. A tie is lost or void, depending on whether X was offered."""
    if count.home == count.away and rule.selection != "X":
        raise _Undecided("Gleichstand")
    return WON if _winner(count) == rule.selection else LOST


def _winner(score: Score) -> str:
    return "1" if score.home > score.away else "2" if score.home < score.away else "X"


# --- Score --------------------------------------------------------------------------


def _score_outcome(rule: BetRule, halftime: Score, final: Score) -> TipStatus | None:
    """The outcome for these scores, None if they do not decide the bet.

    Args:
        halftime: Only used if the rule needs it.
        final: After 90 minutes, or after extra time if that counts.
    """
    score = final
    if rule.period is Period.FIRST_HALF:
        score = halftime
    elif rule.period is Period.SECOND_HALF:
        score = Score(home=final.home - halftime.home, away=final.away - halftime.away)
    market, selection = rule.market, rule.selection
    if market is RuleMarket.RESULT:
        return WON if _winner(score) == selection else LOST
    if market is RuleMarket.DOUBLE_CHANCE:
        return WON if _winner(score) in (selection or "") else LOST
    if market is RuleMarket.DRAW_NO_BET:
        winner = _winner(score)
        return VOID if winner == "X" else WON if winner == selection else LOST
    if market is RuleMarket.HALF_TIME_FULL_TIME:
        both = (_winner(halftime), _winner(final))
        return WON if both == (rule.half_time_selection, selection) else LOST
    if market is RuleMarket.CORRECT_SCORE:
        return WON if (score.home, score.away) == (rule.home_goals, rule.away_goals) else LOST
    if market is RuleMarket.HANDICAP:
        home, away = rule.home_goals or 0, rule.away_goals or 0
        return (
            WON
            if _winner(Score(home=score.home + home, away=score.away + away)) == (selection)
            else LOST
        )
    if market is RuleMarket.BOTH_SCORE:
        return WON if (score.home > 0 and score.away > 0) == (selection == "yes") else LOST
    if market is RuleMarket.ASIAN_HANDICAP:
        assert rule.team is not None and rule.threshold is not None  # guaranteed by BetRule
        side = Side(rule.team)
        lead = score.get(side) - score.get(_other(side))
        outcomes = {_line_outcome(lead + part) for part in _lines(rule.threshold)}
        return outcomes.pop() if len(outcomes) == 1 else None
    assert market is RuleMarket.GOALS
    return _number_outcome(rule, _of_team(rule, score))


def _evaluate_score(rule: BetRule, match: Match, facts_expected: bool) -> TipResult:
    final = match.score
    over = match.phase is Phase.FINISHED
    if rule.period is not Period.WITH_EXTRA_TIME:
        final = match.fulltime_score or match.score
        over = is_regular_time_over(match)
    halftime = final
    half_over = True
    if rule.needs_halves:
        known = match.halftime_score
        if match.status is MatchStatus.FIRST_HALF:
            half_over = False
            if rule.period is Period.SECOND_HALF:
                return TipResult(TipStatus.OPEN, SECOND_HALF_ONLY)
        elif match.status not in _AFTER_FIRST_HALF or known is None:
            if over and facts_expected:
                return TipResult(TipStatus.OPEN, WAITING)
            if over:
                return _by_hand("kein Halbzeitstand")
            return TipResult(TipStatus.OPEN, AFTER_THE_MATCH)
        elif known.home > final.home or known.away > final.away:
            if over:
                return _by_hand("Halbzeitstand passt nicht zum Ergebnis")
            return TipResult(TipStatus.OPEN, AFTER_THE_MATCH)
        else:
            halftime = known
    over = over or (half_over and rule.period is Period.FIRST_HALF)
    outcome = _score_outcome(rule, halftime, final)
    if over:
        if outcome is None:
            return _by_hand("genau auf der Linie")
        return TipResult(outcome, _score_note(rule, halftime))
    if outcome in (WON, LOST) and _is_certain(rule, halftime, final, half_over, outcome):
        return TipResult(outcome, _score_note(rule, halftime) if half_over else "")
    if outcome is WON:
        return TipResult(TipStatus.GOOD, "passt beim aktuellen Stand")
    return TipResult(TipStatus.SHAKY, _missing(rule, halftime, final, outcome))


def _is_certain(
    rule: BetRule, halftime: Score, final: Score, half_over: bool, outcome: TipStatus
) -> bool:
    """True if no number of further goals changes the outcome."""
    if rule.market is RuleMarket.HALF_TIME_FULL_TIME and not half_over:
        return False  # either team can still lead, or nobody, at the break and at the end
    for home, away in product(range(MAX_GOALS + 2), repeat=2):
        later = Score(home=final.home + home, away=final.away + away)
        if _score_outcome(rule, halftime if half_over else later, later) is not outcome:
            return False
    return True


def _missing(rule: BetRule, halftime: Score, final: Score, outcome: TipStatus | None) -> str:
    """What a running bet still needs."""
    if outcome is VOID:
        return "Einsatz zurück beim aktuellen Stand"
    if rule.market is RuleMarket.GOALS and rule.operator in ("over", "at_least"):
        later = rule.period is Period.SECOND_HALF
        so_far = _of_team(rule, final) - (_of_team(rule, halftime) if later else 0)
        for more in range(1, MAX_GOALS + 2):
            if _number_outcome(rule, so_far + more) is WON:
                return f"noch {goals_text(more)} nötig"
    return "passt beim aktuellen Stand nicht"


def _score_note(rule: BetRule, halftime: Score) -> str:
    """The half-time score, which the app does not show otherwise."""
    return f"Halbzeit {halftime.home}:{halftime.away}" if rule.needs_halves else ""


# --- Scorers, cards and statistics ----------------------------------------------------


def _settle(rule: BetRule, match: Match, facts: MatchFacts) -> tuple[TipStatus, str]:
    """Outcome after the final whistle, with what it is based on.

    Raises:
        _Undecided: if the facts do not clearly decide it.
    """
    if facts.score != match.score:  # corrected after the facts were loaded
        raise _Missing("Ergebnis wurde geändert")
    return _SETTLERS[rule.market](rule, facts)


def _player(rule: BetRule, facts: MatchFacts) -> PlayerFacts:
    """The player of the bet, if it is certain who that is and that he played."""
    assert rule.player is not None  # guaranteed by BetRule
    if not facts.players:
        raise _Missing("keine Spielerdaten")
    side = Side(rule.team) if rule.team else None
    player = find_player(rule.player, facts.players, side)
    if player is None:
        raise _Undecided("Spieler nicht eindeutig gefunden")
    if player.minutes <= 0:
        # Most companies give the stake back then, but not all and not on every bet.
        raise _Undecided("Spieler kam nicht zum Einsatz")
    return player


def _check_took_part(rule: BetRule, facts: MatchFacts, player: PlayerFacts) -> None:
    """The player may have been on the pitch only outside the period of the bet. Then it
    is void with some companies and lost with others."""
    only_extra_time = facts.extra_time and not player.started and player.minutes <= 35
    only_first_half = player.started and player.minutes <= 50  # with stoppage time at half-time
    missed = {
        Period.REGULAR: only_extra_time,
        Period.FIRST_HALF: not player.started,
        Period.SECOND_HALF: only_first_half or only_extra_time,
        Period.WITH_EXTRA_TIME: False,
    }[rule.period]
    if missed:
        raise _Undecided("Spieler war vielleicht nicht im Einsatz, als es zählte")


def _goals(rule: BetRule, facts: MatchFacts) -> list[GoalFact]:
    """Goals of the period, without own goals: those count for no scorer."""
    if facts.goals is None:
        raise _Missing("Torschützen nicht vollständig")
    first, last = {
        Period.REGULAR: (0, 90),
        Period.FIRST_HALF: (0, 45),
        Period.SECOND_HALF: (46, 90),
        Period.WITH_EXTRA_TIME: (0, 200),
    }[rule.period]
    return [goal for goal in facts.goals if first <= goal.minute <= last and not goal.own_goal]


def _settle_scorer(rule: BetRule, facts: MatchFacts) -> tuple[TipStatus, str]:
    player, goals = _player(rule, facts), _goals(rule, facts)
    scored = sum(goal.player == player.key for goal in goals)
    unknown = sum(goal.player is None for goal in goals)
    if not scored:
        _check_took_part(rule, facts, player)
    outcomes = {_number_outcome(rule, n) for n in range(scored, scored + unknown + 1)}
    outcome = outcomes.pop()
    if outcomes:
        raise _Missing("Torschützen nicht vollständig")
    if outcome is None:
        raise _Undecided("genau auf der Linie")
    return outcome, f"{player.names[0]}: {goals_text(scored)}"


def _settle_first_or_last(rule: BetRule, facts: MatchFacts) -> tuple[TipStatus, str]:
    player, goals = _player(rule, facts), _goals(rule, facts)
    first = rule.market is RuleMarket.FIRST_SCORER
    if goals:
        goal = goals[0 if first else -1]
        if goal.player is None:
            raise _Missing("Torschützen nicht vollständig")
        if goal.player == player.key:
            return WON, ""
    if first and not player.started:
        # Void if he came on after the first goal, and nobody tells when that was.
        raise _Undecided("Spieler wurde eingewechselt")
    _check_took_part(rule, facts, player)
    return LOST, ""


def _card_total(cards: Iterable[CardFact], kind: str, played: set[str]) -> tuple[int, int]:
    """Least and most cards that a betting company may count."""
    by_player: dict[str, list[CardFact]] = {}
    for card in cards:
        by_player.setdefault(card.player or "", []).append(card)
    low = high = 0
    for key, own in by_player.items():
        least, most = card_range(own, kind)
        low += least if key in played else 0  # coaches and the bench often do not count
        high += most
    return low, high


def _cards(rule: BetRule, facts: MatchFacts) -> list[CardFact]:
    if facts.cards is None:
        raise _Missing("Karten nicht vollständig")
    if rule.period is Period.WITH_EXTRA_TIME:
        return list(facts.cards)
    return [card for card in facts.cards if card.minute <= 90]


def _settle_cards(rule: BetRule, facts: MatchFacts) -> tuple[TipStatus, str]:
    cards = [card for card in _cards(rule, facts) if rule.team in (None, card.side)]
    played = {player.key for player in facts.players if player.minutes > 0}
    low, high = _card_total(cards, rule.card or "any", played)
    try:
        outcome = _range_outcome(rule, low, high)
    except _Undecided:
        if low < high and not facts.players:
            raise _Missing("keine Spielerdaten") from None
        raise
    return outcome, _count_text(low, "Karte", "Karten") if low == high else ""


def _settle_player_cards(rule: BetRule, facts: MatchFacts) -> tuple[TipStatus, str]:
    player, cards = _player(rule, facts), _cards(rule, facts)
    own = [card for card in cards if card.player == player.key]
    if not own:
        _check_took_part(rule, facts, player)
    low, high = card_range(own, rule.card or "any")
    return _range_outcome(rule, low, high), ""


def _statistic(
    count_of: Callable[[MatchFacts], Score | None], one: str, many: str
) -> Callable[[BetRule, MatchFacts], tuple[TipStatus, str]]:
    def settle(rule: BetRule, facts: MatchFacts) -> tuple[TipStatus, str]:
        _check_extra_time(rule, facts)
        count = count_of(facts)
        if count is None:
            raise _Missing("keine Statistik")
        if rule.selection is not None:
            return _most_outcome(rule, count), f"{many} {count.home}:{count.away}"
        value = _of_team(rule, count)
        return _range_outcome(rule, value, value), _count_text(value, one, many)

    return settle


def _player_statistic(
    count_of: Callable[[PlayerFacts], int | None], one: str, many: str
) -> Callable[[BetRule, MatchFacts], tuple[TipStatus, str]]:
    def settle(rule: BetRule, facts: MatchFacts) -> tuple[TipStatus, str]:
        _check_extra_time(rule, facts)
        player = _player(rule, facts)
        count = count_of(player)
        if count is None:
            raise _Missing("keine Statistik zum Spieler")
        text = f"{player.names[0]}: {_count_text(count, one, many)}"
        return _range_outcome(rule, count, count), text

    return settle


def _check_extra_time(rule: BetRule, facts: MatchFacts) -> None:
    if facts.extra_time and rule.period is not Period.WITH_EXTRA_TIME:
        raise _Undecided("Statistik enthält die Verlängerung")


_SETTLERS: dict[RuleMarket, Callable[[BetRule, MatchFacts], tuple[TipStatus, str]]] = {
    RuleMarket.SCORER: _settle_scorer,
    RuleMarket.FIRST_SCORER: _settle_first_or_last,
    RuleMarket.LAST_SCORER: _settle_first_or_last,
    RuleMarket.CARDS: _settle_cards,
    RuleMarket.PLAYER_CARDS: _settle_player_cards,
    RuleMarket.CORNERS: _statistic(lambda facts: facts.corners, "Ecke", "Ecken"),
    RuleMarket.SHOTS: _statistic(lambda facts: facts.shots, "Schuss", "Schüsse"),
    RuleMarket.SHOTS_ON_TARGET: _statistic(
        lambda facts: facts.shots_on_target, "Schuss aufs Tor", "Schüsse aufs Tor"
    ),
    RuleMarket.PLAYER_SHOTS: _player_statistic(lambda player: player.shots, "Schuss", "Schüsse"),
    RuleMarket.PLAYER_SHOTS_ON_TARGET: _player_statistic(
        lambda player: player.shots_on_target, "Schuss aufs Tor", "Schüsse aufs Tor"
    ),
}


def _of_team(rule: BetRule, count: Score) -> int:
    """The count of the rule's team, or of both."""
    return count.get(Side(rule.team)) if rule.team else count.home + count.away


def _other(side: Side) -> Side:
    return Side.AWAY if side is Side.HOME else Side.HOME


def _count_text(count: int, one: str, many: str) -> str:
    return f"{count} {one if count == 1 else many}"
