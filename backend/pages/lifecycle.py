"""Rules over the life of a match page. Pure functions, the time is a parameter.

Search engines may list a page from kickoff on, whatever the league and whatever happens to
the match then, if there is a score or an event to show. Before kickoff only the top leagues and
those with known TV channels are listed. Matches called off or postponed before kickoff and
matches without any data are not; their pages exist, but say `noindex`.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta

from backend.leagues import League
from backend.models import Match, MatchStatus, Phase, Score, Side, TimelineKind
from backend.tv_rights import TvRights

STALE_AFTER = timedelta(days=1)
"""A match that should have started this long ago, but never did, counts as without data."""

RECHECK_SOON = timedelta(minutes=10)
MATCH_LASTS = timedelta(hours=3)
"""After this time a match should be over, even with extra time."""
RESULT_SETTLED = timedelta(hours=5)
"""This long after kickoff the provider has corrected scorers and minutes."""
GIVE_UP = timedelta(days=3)
POSTPONED_GIVE_UP = timedelta(days=300)

GOAL_KINDS = frozenset({TimelineKind.GOAL, TimelineKind.PENALTY_GOAL, TimelineKind.OWN_GOAL})


def has_kicked_off(match: Match) -> bool:
    """Has the match started, whatever became of it?"""
    return (
        match.kicked_off
        or match.phase is Phase.LIVE
        or bool(match.timeline)
        or match.score != Score()
        or match.halftime_score is not None
    )


def was_abandoned(match: Match) -> bool:
    """The provider reports abandoned matches as cancelled; these have been running."""
    return match.status is MatchStatus.CANCELLED and has_kicked_off(match)


def is_planned_again(match: Match) -> bool:
    """Was the match interrupted and is to be continued or replayed?"""
    return match.phase is Phase.UPCOMING and has_kicked_off(match)


def has_score(match: Match) -> bool:
    """Is there a score to show?"""
    return match.score_known and (match.status is MatchStatus.FINISHED or has_kicked_off(match))


def has_data(match: Match) -> bool:
    """Is there anything to show about the course of the match?"""
    return has_score(match) or bool(match.timeline)


def with_last_known(match: Match, known: Match) -> Match:
    """`match`, but what is missing in it does not replace what was known before."""
    replayed = (
        is_planned_again(known)
        and match.phase is not Phase.UPCOMING
        and match.score_known
        and (match.score.home < known.score.home or match.score.away < known.score.away)
    )
    if known.timeline and not match.timeline and not replayed:
        match = match.with_events_of(known)
    planned_without_goals = match.phase is Phase.UPCOMING and match.score == Score()
    if has_score(known) and (not match.score_known or planned_without_goals):
        still_final = known.status is match.status is MatchStatus.FINISHED
        match = match.model_copy(
            update={
                "score": known.score,
                "score_known": True,
                "score_outdated": known.score_outdated or not still_final,
                "halftime_score": match.halftime_score or known.halftime_score,
                "fulltime_score": match.fulltime_score or known.fulltime_score,
            }
        )
    return match.model_copy(update={"kicked_off": match.kicked_off or has_kicked_off(known)})


def has_preview(league: League, day: date, tv: TvRights) -> bool:
    """Do matches of a league on `day` get a page days before kickoff, for search engines too?"""
    return league.top or tv.has_league(league.api_football_id, day)


def is_indexable(
    match: Match, league: League, now: datetime, *, day: date, tv: TvRights, moved: bool
) -> bool:
    """May search engines list the page?

    Args:
        day: Day of the match in the time zone of the site.
        moved: The match lost the date it was planned for, or got a new one.
    """
    if has_data(match):
        return True
    if has_kicked_off(match) or match.phase is Phase.FINISHED:
        return False
    if match.status is MatchStatus.POSTPONED or (moved and not match.kickoff_known):
        return False
    return has_preview(league, day, tv) and now - match.kickoff <= STALE_AFTER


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
        match.status is MatchStatus.FINISHED
        and not match.score_outdated
        and match.score != Score()
        and goals_match_score(match)
    )
