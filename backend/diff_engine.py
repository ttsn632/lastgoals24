"""Diff engine: compares two snapshots and reports what happened in between.

This module is deliberately *pure*: no I/O, no clock, no global state. Given
the previous and the current snapshot (and the detection time), it always
returns the same result. That makes it easy to unit test, see
`tests/test_diff_engine.py`.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime

from backend.models import (
    EventType,
    Goal,
    GoalKind,
    Match,
    MatchEvent,
    MatchStatus,
    Phase,
    Score,
    Side,
    TimelineKind,
)

# Sort keys that place status events between goals on the match clock.
# Goals sort by (minute, added_time); 45+x goals come before half time.
_KICKOFF_KEY = (-1, 0)
_HALF_TIME_KEY = (45, 1000)
_SECOND_HALF_KEY = (45, 1001)
_FULL_TIME_KEY = (10_000, 0)

_SENDING_OFF = (TimelineKind.RED_CARD, TimelineKind.SECOND_YELLOW)

type _Card = tuple[int | None, int | None, str | None]
"""Minute, stoppage time and player of a red card."""


@dataclass(frozen=True)
class DiffResult:
    """Output of `diff_snapshots`."""

    events: list[MatchEvent] = field(default_factory=list)
    """Detected events, ordered per match along the match clock."""
    changed: list[Match] = field(default_factory=list)
    """Matches that are new or differ in any field from the previous snapshot."""
    removed: list[str] = field(default_factory=list)
    """Ids of matches that are no longer in the current snapshot."""

    @property
    def is_empty(self) -> bool:
        """True if nothing at all changed."""
        return not (self.events or self.changed or self.removed)


def diff_snapshots(
    previous: Mapping[str, Match],
    current: Mapping[str, Match],
    detected_at: datetime,
) -> DiffResult:
    """Compare two snapshots (match id -> match) and return all changes.

    Matches that appear for the first time produce no events: on server start
    (empty previous snapshot) we must not announce every goal of the day again.

    Args:
        previous: The snapshot from the last poll.
        current: The snapshot just fetched.
        detected_at: Timestamp put on every event.
    """
    result = DiffResult()
    for match_id, match in current.items():
        old = previous.get(match_id)
        if old == match:
            continue
        result.changed.append(match)
        if old is not None:
            result.events.extend(diff_match(old, match, detected_at))
    result.removed.extend(match_id for match_id in previous if match_id not in current)
    return result


def diff_match(old: Match, new: Match, detected_at: datetime) -> list[MatchEvent]:
    """Return the events that happened in one match between two snapshots."""
    timeline: list[tuple[tuple[int, int], int, MatchEvent]] = []
    running = old.score

    def add(sort_key: tuple[int, int], event: MatchEvent) -> None:
        # The insertion counter keeps the order stable for equal sort keys.
        timeline.append((sort_key, len(timeline), event))

    # 1. Goals taken back (e.g. by VAR) refer to earlier goals, handle them first.
    for side in Side:
        for goal in _removed_goals(old, new, side):
            running = running.with_side(side, running.get(side) - 1)
            add(
                _KICKOFF_KEY,
                _event(
                    EventType.GOAL_CANCELLED,
                    new,
                    detected_at,
                    side=side,
                    score=running,
                    minute=goal.minute,
                    added_time=goal.added_time,
                    player=goal.scorer,
                    goal_kind=goal.kind,
                ),
            )

    # 2. New goals, merged from both teams in match-clock order.
    for goal in new_goals(old, new):
        running = running.with_side(goal.side, running.get(goal.side) + 1)
        add(
            (goal.minute, goal.added_time or 0),
            _event(
                EventType.GOAL,
                new,
                detected_at,
                side=goal.side,
                score=running,
                minute=goal.minute,
                added_time=goal.added_time,
                player=goal.scorer,
                goal_kind=goal.kind,
            ),
        )

    # 3. Red cards, given or taken back. Cards that come with events loaded late
    #    are old news and not reported.
    detected = _milliseconds(detected_at)
    for side in Side:
        removed = _red_cards_missing_from(old, new, side, clock=new)
        for number, (minute, added_time, player) in enumerate(
            removed, start=new.red_cards.get(side) + 1
        ):
            add(
                _KICKOFF_KEY,
                _event(
                    EventType.RED_CARD_CANCELLED,
                    new,
                    detected_at,
                    side=side,
                    score=new.score,
                    minute=minute,
                    added_time=added_time,
                    player=player,
                    id_suffix=f"{side.value}:{number}@{detected}",
                ),
            )
        if old.events_missing:
            continue
        added = _red_cards_missing_from(new, old, side, clock=new)
        for number, (minute, added_time, player) in enumerate(
            added, start=old.red_cards.get(side) + 1
        ):
            add(
                (minute or 0, added_time or 0),
                _event(
                    EventType.RED_CARD,
                    new,
                    detected_at,
                    side=side,
                    score=new.score,
                    minute=minute,
                    added_time=added_time,
                    player=player,
                    id_suffix=f"{side.value}:{number}@{detected}",
                ),
            )

    # 4. Status changes.
    for event_type, sort_key in _status_events(old, new):
        add(
            sort_key,
            _event(
                event_type,
                new,
                detected_at,
                score=_score_at(new, event_type),
                minute=new.minute,
                added_time=new.added_time,
            ),
        )

    timeline.sort(key=lambda item: (item[0], item[1]))
    return [event for _, _, event in timeline]


def new_goals(old: Match, new: Match) -> list[Goal]:
    """The goals both teams scored between `old` and `new`, in match-clock order."""
    return sorted(
        (goal for side in Side for goal in _new_goals(old, new, side)),
        key=lambda goal: (goal.minute, goal.added_time or 0),
    )


def _new_goals(old: Match, new: Match, side: Side) -> list[Goal]:
    """Return the goals `side` scored between `old` and `new`.

    The provider's goal list of a side is chronological, so its i-th entry is the
    side's i-th counted goal. Goals the list does not cover yet become anonymous
    goals at the current match minute.
    """
    before, after = old.score.get(side), new.score.get(side)
    if after <= before:
        return []
    detailed = [goal for goal in new.goals if goal.side is side][before:after]
    return detailed + _anonymous_goals(new, side, after - before - len(detailed))


def _removed_goals(old: Match, new: Match, side: Side) -> list[Goal]:
    """Return the goals of `side` that were taken back between `old` and `new`.

    Compares the provider's goal details; when they do not explain the lower
    score, falls back to anonymous goals at the current match minute.
    """
    count = old.score.get(side) - new.score.get(side)
    if count <= 0:
        return []
    removed = _goals_missing_from(old.goals, new.goals, side)
    if len(removed) == count:
        return removed
    return _anonymous_goals(new, side, count)


def _goals_missing_from(goals: tuple[Goal, ...], other: tuple[Goal, ...], side: Side) -> list[Goal]:
    """Goals of `side` in `goals` that `other` does not have (multiset difference, in order)."""
    remaining = [goal for goal in other if goal.side is side]
    missing: list[Goal] = []
    for goal in (goal for goal in goals if goal.side is side):
        if goal in remaining:
            remaining.remove(goal)
        else:
            missing.append(goal)
    return missing


def _anonymous_goals(match: Match, side: Side, count: int) -> list[Goal]:
    return [
        Goal(side=side, minute=match.minute or 0, added_time=match.added_time) for _ in range(count)
    ]


def _red_cards_missing_from(match: Match, other: Match, side: Side, *, clock: Match) -> list[_Card]:
    """The red cards by which `side` has more in `match` than in `other`.

    Cards are told apart by time and player, not by their place in the timeline.
    One that only had its time or its player corrected counts as the same card.
    Cards the timeline does not list have no player and get the current match
    minute of `clock`, which is None when that is not running.
    """
    count = match.red_cards.get(side) - other.red_cards.get(side)
    if count <= 0:
        return []
    missing, unmatched = _red_cards(match, side), []
    for card in _red_cards(other, side):
        if card in missing:
            missing.remove(card)
        else:
            unmatched.append(card)
    missing.sort(key=lambda card: any(_is_corrected(card, before) for before in unmatched))
    anonymous: _Card = (clock.minute, clock.added_time, None)
    return missing[:count] + [anonymous] * (count - len(missing))


def _red_cards(match: Match, side: Side) -> list[_Card]:
    return [
        (entry.minute, entry.added_time, entry.player)
        for entry in match.timeline
        if entry.side is side and entry.kind in _SENDING_OFF
    ]


def _is_corrected(card: _Card, before: _Card) -> bool:
    """True if two different cards share the time or the player."""
    return card[:2] == before[:2] or (card[2] is not None and card[2] == before[2])


def _status_events(old: Match, new: Match) -> list[tuple[EventType, tuple[int, int]]]:
    """Map a status transition to kickoff / half time / second half / full time."""
    events: list[tuple[EventType, tuple[int, int]]] = []
    if old.status is new.status:
        return events
    if old.phase is Phase.UPCOMING and new.phase is Phase.LIVE:
        events.append((EventType.KICKOFF, _KICKOFF_KEY))
    if new.status is MatchStatus.HALF_TIME and old.phase is Phase.LIVE:
        events.append((EventType.HALF_TIME, _HALF_TIME_KEY))
    if new.status is MatchStatus.SECOND_HALF and old.status in (
        MatchStatus.FIRST_HALF,
        MatchStatus.HALF_TIME,
    ):
        events.append((EventType.SECOND_HALF, _SECOND_HALF_KEY))
    if new.status is MatchStatus.FINISHED and old.phase is not Phase.FINISHED:
        events.append((EventType.FULL_TIME, _FULL_TIME_KEY))
    return events


def _score_at(match: Match, event_type: EventType) -> Score:
    """Score to attach to a status event."""
    if event_type is EventType.KICKOFF:
        return Score()
    if event_type is EventType.HALF_TIME and match.halftime_score is not None:
        return match.halftime_score
    return match.score


def _event(
    event_type: EventType,
    match: Match,
    detected_at: datetime,
    *,
    score: Score,
    side: Side | None = None,
    minute: int | None = None,
    added_time: int | None = None,
    player: str | None = None,
    goal_kind: GoalKind | None = None,
    id_suffix: str | None = None,
) -> MatchEvent:
    """Build a `MatchEvent` with a deterministic id."""
    if id_suffix is None:
        id_suffix = _default_id_suffix(event_type, side, score, minute, added_time, detected_at)
    return MatchEvent(
        id=f"{match.id}:{event_type.value}:{id_suffix}",
        type=event_type,
        match_id=match.id,
        league=match.league,
        home=match.home.name,
        away=match.away.name,
        side=side,
        minute=minute,
        added_time=added_time,
        score=score,
        player=player,
        goal_kind=goal_kind,
        detected_at=detected_at,
    )


def _default_id_suffix(
    event_type: EventType,
    side: Side | None,
    score: Score,
    minute: int | None,
    added_time: int | None,
    detected_at: datetime,
) -> str:
    if event_type in (EventType.GOAL, EventType.GOAL_CANCELLED):
        side_part = side.value if side else "-"
        detected = _milliseconds(detected_at)
        return f"{side_part}:{score.home}-{score.away}:{minute or 0}+{added_time or 0}@{detected}"
    return "status"


def _milliseconds(moment: datetime) -> int:
    """Part of an id, so the same goal or card given again gets a new one."""
    return int(moment.timestamp() * 1000)
