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

import math
import operator
from collections.abc import Callable, Iterable, Mapping
from datetime import datetime, timedelta
from functools import partial

from backend.diff_engine import new_goals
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
_NO_PLAY = (MatchStatus.HALF_TIME, MatchStatus.EXTRA_TIME_BREAK, MatchStatus.PENALTIES)
"""No goal can fall now, so all stoppage time of the current minute is over."""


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
        score = _without_teaser(before, reported[match_id], match)
        if chance is not None:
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
    """False if a different score is an award or a late correction instead of new goals."""
    if actual.awarded:
        return False
    return running is not None or (
        shown.phase is not Phase.FINISHED and Phase.LIVE in (shown.phase, actual.phase)
    )


def _without_teaser(shown: Match, reported: Match, actual: Match) -> Score:
    """The shown score with the changes that are not new goals and thus need no teaser.

    These are shown goals taken back (VAR) and shown goals credited to the other team.
    A credited goal keeps its moment. Without details of the lost goal or of the other
    team's new one, that one counts as credited.
    """
    kept: dict[Side, int] = {}
    credited: dict[Side, int] = {}
    for side, other in ((Side.HOME, Side.AWAY), (Side.AWAY, Side.HOME)):
        count = shown.score.get(side)
        gone = [goal for index, goal in _goals_taken_back(reported, actual, side) if index < count]
        kept[side] = min(count - len(gone), actual.score.get(side))
        lost = count - kept[side]

        _, new = _pair(_counted(reported, other), _counted(actual, other), *_same_goal(reported))
        unpaired, unexplained = _pair(gone, new, _is_same_moment)
        moved = len(gone) - len(unpaired) + min(lost - len(gone), len(unexplained))
        gained = max(0, actual.score.get(other) - reported.score.get(other))
        credited[other] = min(moved if new else lost, gained)
    return Score(
        home=min(kept[Side.HOME] + credited[Side.HOME], actual.score.home),
        away=min(kept[Side.AWAY] + credited[Side.AWAY], actual.score.away),
    )


def _goals_taken_back(reported: Match, actual: Match, side: Side) -> list[tuple[int, Goal]]:
    """The goals of `side` that `actual` no longer has, each with its place in `reported`.

    The first goals of a side are the shown ones, the others are still waiting. Empty if
    the goal details do not tell which goal is gone.
    """
    after = _counted(actual, side)
    gone, _ = _pair(_counted(reported, side), after, *_same_goal(reported))
    dropped = reported.score.get(side) - actual.score.get(side)
    is_complete = len(after) == actual.score.get(side)
    return gone if is_complete or len(gone) == dropped else []


def _counted(match: Match, side: Side) -> list[Goal]:
    """The listed goals of `side` that are in the score."""
    return [goal for goal in match.goals if goal.side is side][: match.score.get(side)]


def _is_same_time(goal: Goal, other: Goal) -> bool:
    return (goal.minute, goal.added_time) == (other.minute, other.added_time)


def _is_same_scorer(goal: Goal, other: Goal) -> bool:
    return goal.scorer is not None and goal.scorer == other.scorer


def _is_unnamed(goal: Goal, other: Goal) -> bool:
    return goal.scorer is None or other.scorer is None


def _is_same_moment(goal: Goal, other: Goal) -> bool:
    return _is_same_time(goal, other) and (_is_same_scorer(goal, other) or _is_unnamed(goal, other))


def _is_not_newer(reported: Match, goal: Goal, other: Goal) -> bool:
    """False if `other` fell after `goal` and not before the minute of `reported`."""
    if reported.minute is None:
        return True
    time = (other.minute, other.added_time or 0)
    added_time = math.inf if reported.status in _NO_PLAY else reported.added_time or 0
    clock = (reported.minute, added_time)
    return time <= (goal.minute, goal.added_time or 0) or time < clock


def _same_goal(reported: Match) -> tuple[Callable[[Goal, Goal], bool], ...]:
    """Rules that tell a goal of `reported` and a later listed one of that team are the
    same, maybe with corrected details; best rule first."""
    return (
        operator.eq,
        _is_same_time,
        _is_same_scorer,
        _is_unnamed,
        partial(_is_not_newer, reported),
    )


def _pair(
    goals: Iterable[Goal], others: Iterable[Goal], *rules: Callable[[Goal, Goal], bool]
) -> tuple[list[tuple[int, Goal]], list[Goal]]:
    """Pair up goals by `rules`, best rule first. Returns what is left of `goals` and `others`."""
    left, right = list(enumerate(goals)), list(others)
    for rule in rules:
        unpaired = []
        for index, goal in left:
            partner = next((other for other in right if rule(goal, other)), None)
            if partner is None:
                unpaired.append((index, goal))
            else:
                right.remove(partner)
        left = unpaired
    return left, right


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
