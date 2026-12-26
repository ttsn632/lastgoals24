"""Goal teaser: holds a new goal back for a few seconds and announces a big chance first.

The live list first shows "Großchance <team>" below the match and the goal follows
when `GOAL_TEASER_SECONDS` are over. Until then visitors see the match exactly as it
was before the goal, so neither the score nor the timeline gives it away.

Like the diff engine this module is *pure*: no I/O and no clock, see
`tests/test_teaser.py`. The store keeps the state, the poller ends a teaser on time.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime, timedelta

from backend.diff_engine import new_goals
from backend.models import Chance, Goal, Match, Phase, Side

LATE_AFTER_MINUTES = 3
"""A goal reported more than this many match minutes late is shown without a teaser."""


def tease_goals(
    shown: Mapping[str, Match],
    actual: Mapping[str, Match],
    chances: Mapping[str, Chance],
    now: datetime,
    duration: timedelta,
) -> tuple[dict[str, Match], dict[str, Chance]]:
    """Decide what visitors see: the matches (by id) and the running teasers (by match id).

    Args:
        shown: The matches as visitors see them so far.
        actual: The matches as the provider just reported them.
        chances: The teasers running so far.
        now: Current time, starts and ends teasers.
        duration: How long a new goal is held back; zero switches teasers off.
    """
    matches: dict[str, Match] = {}
    running: dict[str, Chance] = {}
    for match_id, match in actual.items():
        before = shown.get(match_id)
        chance = before and _chance(before, match, chances.get(match_id), now, duration)
        if before and chance:
            matches[match_id] = before
            running[match_id] = chance
        else:
            matches[match_id] = match
    return matches, running


def _chance(
    shown: Match, actual: Match, running: Chance | None, now: datetime, duration: timedelta
) -> Chance | None:
    """The teaser to show for a match, or None to show its actual state."""
    if running is not None:
        if now >= running.ends_at:
            return None
        if actual.score.get(running.side) > shown.score.get(running.side):
            return running
        # Its goal was taken back (VAR). The other team may have scored meanwhile.
    if not duration or shown.phase is Phase.FINISHED:
        return None
    if Phase.LIVE not in (shown.phase, actual.phase):
        return None  # e.g. a walkover: the score was never played out
    if any(actual.score.get(side) < shown.score.get(side) for side in Side):
        return None  # a correction, not only a new goal
    goals = new_goals(shown, actual)
    if not goals or any(_is_late(goal, shown, actual) for goal in goals):
        return None
    return Chance(match_id=actual.id, side=goals[0].side, ends_at=now + duration)


def _is_late(goal: Goal, shown: Match, actual: Match) -> bool:
    """True if the goal fell long before the current match minute."""
    # After the final whistle there is no minute any more, the last shown one is close.
    clock = actual if actual.minute is not None else shown
    if clock.minute is None or goal.minute == 0:  # 0: the provider named no minute yet
        return False
    elapsed = clock.minute + (clock.added_time or 0)
    return elapsed - goal.minute - (goal.added_time or 0) > LATE_AFTER_MINUTES
