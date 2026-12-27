"""In-memory state: the current snapshot, a version counter, the last goals and red cards.

The live list shows a new goal a few seconds late, after a teaser (`backend.teaser`).
So there are two snapshots: `actual` as the provider reported it, and `matches` as
visitors see it. Everything that goes to the live list derives from `matches`.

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
from backend.models import Chance, ChangeBatch, EventType, Layout, Match, MatchEvent, Phase
from backend.ordering import FINISHED_VISIBLE_FOR, build_layout
from backend.teaser import tease_goals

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
        goal_teaser: timedelta = timedelta(0),
    ) -> None:
        self.stream_id: str = secrets.token_hex(6)
        """Random per process, lets clients notice a server restart."""
        self.version: int = 0
        """Increases by one for every `apply` that changed anything."""
        self.matches: dict[str, Match] = {}
        """What the live list shows: without the goals that are still being teased."""
        self.actual: dict[str, Match] = {}
        """The latest snapshot of the provider, for everything that must not wait (bet slips)."""
        self.chances: dict[str, Chance] = {}
        """Match id -> running goal teaser."""
        self.goal_teaser = goal_teaser
        """How long a new goal is held back from `matches`; zero = not at all."""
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

        A new goal first starts a teaser; the change that brings it comes from the
        first call after the teaser's end (see `next_goal_at`). Several new goals of
        a match come one by one, each after its own teaser.

        Args:
            leagues: The provider's leagues by key (see `MatchProvider.leagues`).
                Leagues given once are remembered.
        """
        reported = self.actual
        self.actual = {match.id: match for match in snapshot}
        previous = self.matches
        current, chances = tease_goals(
            previous, reported, self.actual, self.chances, detected_at, self.goal_teaser
        )
        chances_changed = chances != self.chances
        self.chances = chances
        diff = diff_snapshots(previous, current, detected_at)
        self.matches = current
        self.updated_at = detected_at
        changed_leagues = self._update_leagues(leagues or {})

        events = [self._track_red_card(self._track_goal(event)) for event in diff.events]
        self._track_final_whistles(events)
        layout = self.current_layout(detected_at)
        layout_changed = layout != self.layout
        self.layout = layout
        if diff.is_empty and not (layout_changed or chances_changed or changed_leagues):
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
            chances=tuple(chances.values()) if chances_changed else None,
            leagues=tuple(changed_leagues),
        )

    @property
    def next_goal_at(self) -> datetime | None:
        """When the next teaser ends, or None if none is running."""
        return min((chance.ends_at for chance in self.chances.values()), default=None)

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
        """Keep `recent_goals` up to date and link cancellations to their goal."""
        if event.type is EventType.GOAL:
            self.recent_goals.append(event)
        if event.type is EventType.GOAL_CANCELLED:
            return _take_back(self.recent_goals, event)
        return event

    def _track_red_card(self, event: MatchEvent) -> MatchEvent:
        """Keep `recent_red_cards` up to date and link cancellations to their card."""
        if event.type is EventType.RED_CARD:
            self.recent_red_cards.append(event)
        if event.type is EventType.RED_CARD_CANCELLED:
            return _take_back(self.recent_red_cards, event)
        return event


def _take_back(feed: deque[MatchEvent], event: MatchEvent) -> MatchEvent:
    """Flag the goal or red card in `feed` that `event` cancels and link `event` to it.

    Among the open entries of that match and team, newest first, a cancellation
    marks: 1) the entry with the same minute and player, 2) else the entry with
    the same player, 3) else the newest entry without a player, 4) else, only
    if the cancellation has no player itself, the newest open entry. If every
    open entry is of a different named player, the feed is left alone.
    """
    open_entries = [
        index
        for index in range(len(feed) - 1, -1, -1)
        if feed[index].match_id == event.match_id
        and feed[index].side is event.side
        and not feed[index].cancelled
    ]
    index = _cancelled_index(feed, open_entries, event)
    if index is None:
        return event
    entry = feed[index]
    feed[index] = entry.model_copy(update={"cancelled": True})
    return event.model_copy(update={"cancels": entry.id})


def _cancelled_index(
    feed: Sequence[MatchEvent], open_entries: list[int], cancellation: MatchEvent
) -> int | None:
    """Index in `feed` of the entry `cancellation` takes back, tried in `open_entries` order."""
    player = cancellation.player
    rules: list[Callable[[MatchEvent], bool]] = [
        lambda entry: (
            (entry.minute, entry.added_time, entry.player)
            == (cancellation.minute, cancellation.added_time, player)
        ),
        lambda entry: player is not None and entry.player == player,
        lambda entry: entry.player is None,
        lambda entry: player is None,
    ]
    for rule in rules:
        for index in open_entries:
            if rule(feed[index]):
                return index
    return None
