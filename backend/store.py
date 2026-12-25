"""In-memory state: the current snapshot, a version counter and the last goals.

Only one poller writes to the store, and everything runs on one asyncio event
loop, so no locking is needed. To scale to several server processes, this is
the class to replace with a Redis-backed variant.
"""

from __future__ import annotations

import secrets
from collections import deque
from collections.abc import Iterable
from datetime import datetime, timedelta

from backend.diff_engine import diff_snapshots
from backend.models import ChangeBatch, EventType, Layout, Match, MatchEvent, Phase
from backend.ordering import FINISHED_VISIBLE_FOR, build_layout


class MatchStore:
    """Holds the latest snapshot and turns new snapshots into change batches."""

    def __init__(
        self,
        recent_goals_limit: int = 10,
        finished_visible_for: timedelta = FINISHED_VISIBLE_FOR,
    ) -> None:
        self.stream_id: str = secrets.token_hex(6)
        """Random per process, lets clients notice a server restart."""
        self.version: int = 0
        """Increases by one for every poll that changed anything."""
        self.matches: dict[str, Match] = {}
        self.recent_goals: deque[MatchEvent] = deque(maxlen=recent_goals_limit)
        """Newest goal last. Goals taken back stay in, flagged `cancelled`."""
        self.finished_at: dict[str, datetime] = {}
        """Match id -> when the diff engine saw the final whistle."""
        self.finished_visible_for = finished_visible_for
        self.layout: Layout = Layout()
        self.updated_at: datetime | None = None

    def apply(self, snapshot: Iterable[Match], detected_at: datetime) -> ChangeBatch | None:
        """Replace the current snapshot and return what changed.

        Also re-evaluates the display order, so a finished match leaves the
        main list 15 minutes after the final whistle even if nothing else
        changed. Returns `None` when nothing changed at all.
        """
        current = {match.id: match for match in snapshot}
        diff = diff_snapshots(self.matches, current, detected_at)
        self.matches = current
        self.updated_at = detected_at

        events = [self._track_goal(event) for event in diff.events]
        self._track_final_whistles(events)
        layout = self.current_layout(detected_at)
        layout_changed = layout != self.layout
        self.layout = layout
        if diff.is_empty and not layout_changed:
            return None

        self.version += 1
        return ChangeBatch(
            stream=self.stream_id,
            version=self.version,
            matches=tuple(diff.changed),
            removed=tuple(diff.removed),
            events=tuple(events),
            layout=layout if layout_changed else None,
        )

    def current_layout(self, now: datetime) -> Layout:
        """Display order of the current snapshot at time `now`."""
        return build_layout(self.matches.values(), self.finished_at, now, self.finished_visible_for)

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

        A cancellation marks the newest open goal of that team with the same
        minute and scorer. Only a cancellation without a scorer (the diff engine
        could not tell which goal it was) falls back to the newest open goal of
        that team; a named goal that is not in the feed leaves the feed alone.
        """
        if event.type is EventType.GOAL:
            self.recent_goals.append(event)
            return event
        if event.type is not EventType.GOAL_CANCELLED:
            return event
        candidates = [
            index
            for index in range(len(self.recent_goals) - 1, -1, -1)
            if self.recent_goals[index].match_id == event.match_id
            and self.recent_goals[index].side is event.side
            and not self.recent_goals[index].cancelled
        ]
        if not candidates:
            return event
        fallback = candidates[0] if event.player is None else None
        index = next(
            (i for i in candidates if _same_goal(self.recent_goals[i], event)), fallback
        )
        if index is None:
            return event
        goal = self.recent_goals[index]
        self.recent_goals[index] = goal.model_copy(update={"cancelled": True})
        return event.model_copy(update={"cancels": goal.id})


def _same_goal(goal: MatchEvent, cancellation: MatchEvent) -> bool:
    """True if `cancellation` describes `goal` (same minute and scorer)."""
    return (goal.minute, goal.added_time, goal.player) == (
        cancellation.minute,
        cancellation.added_time,
        cancellation.player,
    )
