"""Rules over the life of a match page. Pure functions, the time is a parameter.

Search engines may list a page from kickoff on, whatever the league. Before kickoff only
the top leagues are listed. Abandoned matches stay listed. Matches called off before kickoff
and matches without any data never are; their pages exist, but say `noindex`.
"""

from __future__ import annotations

from datetime import datetime, timedelta

from backend.leagues import League
from backend.models import Match, MatchStatus, Phase, Score, Side, TimelineKind

STALE_AFTER = timedelta(days=1)
"""A match that should be over for this long, but has no result, counts as without data."""

RECHECK_SOON = timedelta(minutes=10)
MATCH_LASTS = timedelta(hours=3)
"""After this time a match should be over, even with extra time."""
RESULT_SETTLED = timedelta(hours=5)
"""This long after kickoff the provider has corrected scorers and minutes."""
GIVE_UP = timedelta(days=3)
POSTPONED_GIVE_UP = timedelta(days=300)

GOAL_KINDS = frozenset({TimelineKind.GOAL, TimelineKind.PENALTY_GOAL, TimelineKind.OWN_GOAL})


def was_abandoned(match: Match) -> bool:
    """The provider reports abandoned matches as cancelled; these have been running."""
    return match.status is MatchStatus.CANCELLED and (
        bool(match.timeline) or match.score != Score() or match.halftime_score is not None
    )


def is_indexable(match: Match, league: League, now: datetime) -> bool:
    """May search engines list the page?"""
    if match.status is MatchStatus.CANCELLED:
        return was_abandoned(match)
    if match.phase is Phase.FINISHED:
        return match.score_known or bool(match.timeline)
    if match.status is MatchStatus.POSTPONED or not match.kickoff_known:
        return league.top
    if now - match.kickoff > STALE_AFTER:
        return False
    return league.top or match.phase is Phase.LIVE


def next_check(match: Match, now: datetime, *, checked: bool) -> datetime | None:
    """When to ask the provider for this one match again, None for never.

    The live data brings most changes by itself. This catches the rest: matches that ended
    while the server was down, events of matches without live coverage, late corrections
    and new dates of postponed matches.

    Args:
        checked: `match` is the answer to such a question, not from the live data.
    """
    if match.status is MatchStatus.CANCELLED:
        return None
    if match.status is MatchStatus.POSTPONED or not match.kickoff_known:
        return now + timedelta(days=1) if now - match.kickoff < POSTPONED_GIVE_UP else None
    if match.phase is Phase.FINISHED:
        settled = match.kickoff + RESULT_SETTLED
        if not checked and not match.timeline:
            return now + RECHECK_SOON
        if checked and now >= settled:
            return None
        return max(settled, now)
    if now - match.kickoff > GIVE_UP:
        return None
    return max(match.kickoff + MATCH_LASTS, now + RECHECK_SOON)


def goals_match_score(match: Match) -> bool:
    """Do the goals in the event list add up to the score, for each team?"""
    sides = [e.side for e in match.timeline if e.kind in GOAL_KINDS and not e.cancelled]
    return Score(home=sides.count(Side.HOME), away=sides.count(Side.AWAY)) == match.score


def wants_report(match: Match) -> bool:
    """Is there enough to write about? Without the events of the goals there is not."""
    return (
        match.status is MatchStatus.FINISHED and match.score != Score() and goals_match_score(match)
    )
