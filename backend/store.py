"""In-memory state: the current snapshot, a version counter, the last goals and red cards.

Only one poller writes to the store, and everything runs on one asyncio event
loop, so no locking is needed. To scale to several server processes, this is
the class to replace with a Redis-backed variant.
"""

from __future__ import annotations

import secrets
from collections import deque
from collections.abc import Callable, Iterable, Mapping, Sequence
from datetime import datetime, timedelta

from backend.diff_engine import diff_snapshots
from backend.leagues import TOP_LEAGUES_BY_KEY, League, sorted_leagues
from backend.models import ChangeBatch, EventType, Layout, Match, MatchEvent, Phase
from backend.ordering import FINISHED_VISIBLE_FOR, build_layout

GOAL_BUFFER_SIZE = 200
"""Goals kept across all leagues. Much larger than what the "Letzte Tore" box shows,
because browsers filter by league before they cut the list to `RECENT_GOALS_LIMIT`.
As many red cards are kept next to them."""


class MatchStore:
    """Holds the latest snapshot and turns new snapshots into change batches."""

    def __init__(
        self,
        goal_buffer_size: int = GOAL_BUFFER_SIZE,
        finished_visible_for: timedelta = FINISHED_VISIBLE_FOR,
    ) -> None:
        self.stream_id: str = secrets.token_hex(6)
        """Random per process, lets clients notice a server restart."""
        self.version: int = 0
        """Increases by one for every poll that changed anything."""
        self.matches: dict[str, Match] = {}
        self.recent_goals: deque[MatchEvent] = deque(maxlen=goal_buffer_size)
        """Newest goal last. Goals taken back stay in, flagged `cancelled`."""
        self.recent_red_cards: deque[MatchEvent] = deque(maxlen=goal_buffer_size)
        """Newest red card last. Cards taken back stay in, flagged `cancelled`."""
        self.finished_at: dict[str, datetime] = {}
        """Match id -> when the diff engine saw the final whistle."""
        self.finished_visible_for = finished_visible_for
        self.layout: Layout = Layout()
        self.updated_at: datetime | None = None
        self._known_leagues: dict[str, League] = dict(TOP_LEAGUES_BY_KEY)
        self.leagues: dict[str, League] = dict(TOP_LEAGUES_BY_KEY)
        """The top leagues plus every league a current match refers to, in display order."""

    def apply(
        self,
        snapshot: Iterable[Match],
        detected_at: datetime,
        leagues: Mapping[str, League] | None = None,
    ) -> ChangeBatch | None:
        """Replace the current snapshot and return what changed.

        Also re-evaluates the display order, so a finished match leaves the
        main list 15 minutes after the final whistle even if nothing else
        changed. Returns `None` when nothing changed at all.

        Args:
            leagues: The provider's leagues by key (see `MatchProvider.leagues`).
                Leagues given once are remembered.
        """
        current = {match.id: match for match in snapshot}
        previous = self.matches
        diff = diff_snapshots(previous, current, detected_at)
        self.matches = current
        self.updated_at = detected_at
        changed_leagues = self._update_leagues(leagues or {})

        events = [self._track_red_card(self._track_goal(event)) for event in diff.events]
        self._track_final_whistles(events)
        layout = self.current_layout(detected_at)
        layout_changed = layout != self.layout
        self.layout = layout
        if diff.is_empty and not layout_changed and not changed_leagues:
            return None

        self.version += 1
        return ChangeBatch(
            stream=self.stream_id,
            version=self.version,
            matches=tuple(diff.changed),
            unchanged_timelines=frozenset(
                match.id
                for match in diff.changed
                if match.id in previous and previous[match.id].timeline == match.timeline
            ),
            removed=tuple(diff.removed),
            events=tuple(events),
            layout=layout if layout_changed else None,
            leagues=tuple(changed_leagues),
        )

    def current_layout(self, now: datetime) -> Layout:
        """Display order of the current snapshot at time `now`."""
        return build_layout(
            self.matches.values(),
            self.finished_at,
            now,
            self.finished_visible_for,
            self.leagues,
        )

    def _update_leagues(self, leagues: Mapping[str, League]) -> list[League]:
        """Recompute `self.leagues`; return the leagues that are new or changed."""
        self._known_leagues.update(leagues)
        used = {match.league for match in self.matches.values()}
        current = sorted_leagues(
            league for key, league in self._known_leagues.items() if league.top or key in used
        )
        previous = self.leagues
        self.leagues = {league.key: league for league in current}
        return [league for league in current if previous.get(league.key) != league]

    def _track_final_whistles(self, events: list[MatchEvent]) -> None:
        for event in events:
            if event.type is EventType.FULL_TIME:
                self.finished_at[event.match_id] = event.detected_at
        # Forget matches that are gone or are (again) not finished.
        for match_id in list(self.finished_at):
            match = self.matches.get(match_id)
            if match is None or match.phase is not Phase.FINISHED:
                del self.finished_at[match_id]

    def _track_goal(self, event: MatchEvent) -> MatchEvent:
        """Keep `recent_goals` up to date and link cancellations to their goal.

        Among the open goals of that match and team, newest first, a cancellation
        marks: 1) the goal with the same minute and scorer, 2) else the goal with
        the same scorer, 3) else the newest goal without a scorer, 4) else, only
        if the cancellation has no scorer itself, the newest open goal. If every
        open goal is a different named goal, the feed is left alone.
        """
        if event.type is EventType.GOAL:
            self.recent_goals.append(event)
            return event
        if event.type is not EventType.GOAL_CANCELLED:
            return event
        open_goals = [
            index
            for index in range(len(self.recent_goals) - 1, -1, -1)
            if self.recent_goals[index].match_id == event.match_id
            and self.recent_goals[index].side is event.side
            and not self.recent_goals[index].cancelled
        ]
        index = _cancelled_index(self.recent_goals, open_goals, event)
        if index is None:
            return event
        goal = self.recent_goals[index]
        self.recent_goals[index] = goal.model_copy(update={"cancelled": True})
        return event.model_copy(update={"cancels": goal.id})

    def _track_red_card(self, event: MatchEvent) -> MatchEvent:
        """Keep `recent_red_cards` up to date; a card taken back marks that team's newest one."""
        cards = self.recent_red_cards
        if event.type is EventType.RED_CARD:
            cards.append(event)
        if event.type is not EventType.RED_CARD_CANCELLED:
            return event
        for index in range(len(cards) - 1, -1, -1):
            card = cards[index]
            if (card.match_id, card.side, card.cancelled) == (event.match_id, event.side, False):
                cards[index] = card.model_copy(update={"cancelled": True})
                return event.model_copy(update={"cancels": card.id})
        return event


def _cancelled_index(
    goals: Sequence[MatchEvent], open_goals: list[int], cancellation: MatchEvent
) -> int | None:
    """Index in `goals` of the goal `cancellation` takes back, tried in `open_goals` order."""
    player = cancellation.player
    rules: list[Callable[[MatchEvent], bool]] = [
        lambda goal: (
            (goal.minute, goal.added_time, goal.player)
            == (cancellation.minute, cancellation.added_time, player)
        ),
        lambda goal: player is not None and goal.player == player,
        lambda goal: goal.player is None,
        lambda goal: player is None,
    ]
    for rule in rules:
        for index in open_goals:
            if rule(goals[index]):
                return index
    return None
