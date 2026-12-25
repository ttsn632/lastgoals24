"""Display order of the match list: sections, sorting and league blocks.

Rules:

1. Running and upcoming matches come first ("active" section), sorted by
   kickoff time, then by the fixed league priority (Bundesliga, 2. Bundesliga,
   Premier League, La Liga, Serie A, Ligue 1, Champions League, Europa League),
   then by id so the order is stable.
2. Finished matches move to their own section at the very bottom ("finished")
   and stay there for `visible_for` (default 15 minutes) after the final whistle.
3. After that they leave the main list ("archived"); only the "Beendet" tab
   still shows them. A match that was already finished when we first saw it
   has no known final-whistle time and counts as archived right away.
4. Within each section, consecutive matches of the same league share one league
   header (a "block"). The same league can appear again later as a new block,
   e.g. Bundesliga 15:30, Premier League 16:00, Bundesliga 18:30.

Everything here is pure (the current time is a parameter), see
`tests/test_ordering.py`.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from datetime import datetime, timedelta

from backend.leagues import LEAGUES
from backend.models import Layout, LeagueBlock, Match, Phase

LEAGUE_PRIORITY: dict[str, int] = {league.key: league.sort_order for league in LEAGUES}
"""League key -> rank used when kickoff times are equal (lower comes first)."""

FINISHED_VISIBLE_FOR = timedelta(minutes=15)
"""Default time a finished match stays in the main list (see `FINISHED_VISIBLE_MINUTES`)."""


def sort_key(
    match: Match, priority: Mapping[str, int] = LEAGUE_PRIORITY
) -> tuple[datetime, int, str]:
    """Kickoff first, then league priority, then id."""
    return (match.kickoff, priority.get(match.league, len(priority) + 1), match.id)


def sort_matches(
    matches: Iterable[Match], priority: Mapping[str, int] = LEAGUE_PRIORITY
) -> list[Match]:
    """Return the matches sorted by `sort_key`."""
    return sorted(matches, key=lambda match: sort_key(match, priority))


def group_into_blocks(matches: Iterable[Match]) -> tuple[LeagueBlock, ...]:
    """Group *already sorted* matches into runs of the same league."""
    blocks: list[LeagueBlock] = []
    for match in matches:
        if blocks and blocks[-1].league == match.league:
            last = blocks[-1]
            blocks[-1] = LeagueBlock(league=last.league, matches=(*last.matches, match.id))
        else:
            blocks.append(LeagueBlock(league=match.league, matches=(match.id,)))
    return tuple(blocks)


def build_layout(
    matches: Iterable[Match],
    finished_at: Mapping[str, datetime],
    now: datetime,
    visible_for: timedelta = FINISHED_VISIBLE_FOR,
    priority: Mapping[str, int] = LEAGUE_PRIORITY,
) -> Layout:
    """Split matches into the three sections and group each into league blocks.

    Args:
        matches: Current snapshot (any order).
        finished_at: Match id -> time the final whistle was detected.
        now: Current time, decides whether a finished match is still shown.
        visible_for: How long a finished match stays in the main list.
        priority: League ranking for equal kickoff times.
    """
    active: list[Match] = []
    finished: list[Match] = []
    archived: list[Match] = []
    for match in sort_matches(matches, priority):
        if match.phase is not Phase.FINISHED:
            active.append(match)
            continue
        whistle = finished_at.get(match.id)
        if whistle is not None and now - whistle < visible_for:
            finished.append(match)
        else:
            archived.append(match)
    return Layout(
        active=group_into_blocks(active),
        finished=group_into_blocks(finished),
        archived=group_into_blocks(archived),
    )
