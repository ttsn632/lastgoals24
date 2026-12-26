"""Goal teaser: holds a new goal back for a few seconds and announces a big chance first.

The live list first shows "Großchance <team>" below the match and the goal follows
when `GOAL_TEASER_SECONDS` are over. Until then visitors see the match exactly as it
was before the goal, so neither the score nor the timeline gives it away.

Every goal gets its own teaser. If several are waiting in one match, they appear one
by one: the moment a goal is shown, the teaser of the next one starts.

Like the diff engine this module is *pure*: no I/O and no clock, see
`tests/test_teaser.py`. The store keeps the state, the poller ends a teaser on time.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from datetime import datetime, timedelta

from backend.diff_engine import goals_missing_from, new_goals
from backend.models import (
    Chance,
    Goal,
    Match,
    MatchStatus,
    Phase,
    Score,
    Side,
    TimelineEvent,
    TimelineKind,
)

_GOAL_KINDS = (TimelineKind.GOAL, TimelineKind.PENALTY_GOAL, TimelineKind.OWN_GOAL)


def tease_goals(
    shown: Mapping[str, Match],
    reported: Mapping[str, Match],
    actual: Mapping[str, Match],
    chances: Mapping[str, Chance],
    now: datetime,
    duration: timedelta,
) -> tuple[dict[str, Match], dict[str, Chance]]:
    """Decide what visitors see: the matches (by id) and the running teasers (by match id).

    Args:
        shown: The matches as visitors see them so far.
        reported: The matches as the provider reported them before `actual`.
        actual: The matches as the provider just reported them.
        chances: The teasers running so far.
        now: Current time, starts and ends teasers.
        duration: How long a new goal is held back; zero switches teasers off.
    """
    matches: dict[str, Match] = {}
    running: dict[str, Chance] = {}
    for match_id, match in actual.items():
        matches[match_id] = match
        before = shown.get(match_id)
        if before is None or not duration:
            continue
        chance = chances.get(match_id)
        if not _is_played_out(before, match, chance):
            continue
        score = before.score
        if chance is not None:
            score = _without_goals_taken_back(before, reported[match_id], match)
            is_ahead = match.score.get(chance.side) > score.get(chance.side)
            if is_ahead and now >= chance.ends_at and score == before.score:
                score = score.with_side(chance.side, score.get(chance.side) + 1)
                chance = None
            elif not is_ahead:
                chance = None
        if score == match.score:
            continue
        visible = before if score == before.score else _at_score(before, match, score)
        matches[match_id] = visible
        running[match_id] = chance or Chance(
            match_id=match_id, side=new_goals(visible, match)[0].side, ends_at=now + duration
        )
    return matches, running


def _is_played_out(shown: Match, actual: Match, running: Chance | None) -> bool:
    """False if a different score is a correction or a walkover instead of new goals."""
    if actual.phase is Phase.FINISHED and not actual.score_counts:
        return False
    if running is not None:
        return True
    if shown.phase is Phase.FINISHED or Phase.LIVE not in (shown.phase, actual.phase):
        return False
    return all(actual.score.get(side) >= shown.score.get(side) for side in Side)


def _without_goals_taken_back(shown: Match, reported: Match, actual: Match) -> Score:
    """The shown score without the shown goals that `actual` no longer has (VAR).

    The first goals of a side are the shown ones, the others are still waiting. If the
    goal details do not tell which goal is gone, it is a waiting one.
    """
    score = shown.score
    for side in Side:
        count = shown.score.get(side)
        dropped = reported.score.get(side) - actual.score.get(side)
        taken_back = 0
        if len(goals_missing_from(reported.goals, actual.goals, side)) == dropped:
            goals = tuple(goal for goal in reported.goals if goal.side is side)
            taken_back = len(goals_missing_from(goals[:count], actual.goals, side))
        score = score.with_side(side, min(count - taken_back, actual.score.get(side)))
    return score


def _at_score(shown: Match, actual: Match, score: Score) -> Match:
    """`actual` as it was at `score`, without anything that tells of the goals still waiting.

    A new period or the final whistle waits with them, as both come with a score.
    """
    if shown.phase is Phase.UPCOMING:
        clock = actual
        status = actual.status if actual.phase is Phase.LIVE else MatchStatus.LIVE
    else:
        clock = actual if actual.status is shown.status else shown
        status = shown.status
    timeline = [
        entry
        for entry in actual.timeline
        if entry.kind is not TimelineKind.VAR or entry in shown.timeline
    ]
    return actual.model_copy(
        update={
            "status": status,
            "minute": clock.minute,
            "added_time": clock.added_time,
            "score": score,
            "halftime_score": shown.halftime_score,
            "goals": _first_goals(actual.goals, score, lambda goal: True),
            "timeline": _first_goals(
                timeline, score, lambda entry: entry.kind in _GOAL_KINDS and not entry.cancelled
            ),
        }
    )


def _first_goals[Entry: (Goal, TimelineEvent)](
    entries: Iterable[Entry], score: Score, counts: Callable[[Entry], bool]
) -> tuple[Entry, ...]:
    """`entries` without the goals of each side beyond `score`; `counts` tells the goals."""
    seen = dict.fromkeys(Side, 0)
    kept: list[Entry] = []
    for entry in entries:
        if counts(entry):
            seen[entry.side] += 1
            if seen[entry.side] > score.get(entry.side):
                continue
        kept.append(entry)
    return tuple(kept)
