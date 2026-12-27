"""Data models shared by providers, the diff engine, the store and the API.

All models are immutable (`frozen=True`). A provider always returns a fresh
snapshot, and the diff engine compares two snapshots with plain `==`.
"""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Any

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    SerializerFunctionWrapHandler,
    field_serializer,
    model_serializer,
)

from backend.leagues import League


class Frozen(BaseModel):
    """Base class: immutable and hashable models."""

    model_config = ConfigDict(frozen=True)


class Side(StrEnum):
    """Which team of a match something belongs to."""

    HOME = "home"
    AWAY = "away"


class Phase(StrEnum):
    """Coarse match phase, used by the filter tabs in the frontend."""

    UPCOMING = "upcoming"
    LIVE = "live"
    FINISHED = "finished"


class MatchStatus(StrEnum):
    """Provider-independent match status."""

    SCHEDULED = "scheduled"
    FIRST_HALF = "first_half"
    HALF_TIME = "half_time"
    SECOND_HALF = "second_half"
    EXTRA_TIME_BREAK = "extra_time_break"
    EXTRA_TIME = "extra_time"
    PENALTIES = "penalties"
    LIVE = "live"
    """In play, but the provider does not say which period."""
    INTERRUPTED = "interrupted"
    FINISHED = "finished"
    POSTPONED = "postponed"
    CANCELLED = "cancelled"

    @property
    def phase(self) -> Phase:
        """Map the detailed status to upcoming / live / finished."""
        if self in (MatchStatus.SCHEDULED, MatchStatus.POSTPONED):
            return Phase.UPCOMING
        if self in (MatchStatus.FINISHED, MatchStatus.CANCELLED):
            return Phase.FINISHED
        return Phase.LIVE


class GoalKind(StrEnum):
    """How a goal was scored."""

    NORMAL = "normal"
    PENALTY = "penalty"
    OWN_GOAL = "own_goal"


class Score(Frozen):
    """A pair of numbers for home and away (goals or red cards)."""

    home: int = 0
    away: int = 0

    def get(self, side: Side) -> int:
        """Return the value for one side."""
        return self.home if side is Side.HOME else self.away

    def with_side(self, side: Side, value: int) -> Score:
        """Return a copy with one side replaced."""
        if side is Side.HOME:
            return Score(home=value, away=self.away)
        return Score(home=self.home, away=value)


class Team(Frozen):
    """A team: name plus optional crest URL and club colour.

    Crests are never stored or proxied by us: `logo` is the provider's own image
    URL, which the browser loads directly (hotlink), and only while
    `SHOW_TEAM_LOGOS` is on.
    """

    name: str
    code: str | None = None
    """Short code such as "FCB", if the provider has one."""
    logo: str | None = None
    """Crest image URL from the data provider (https, allowed hosts only)."""
    color: str | None = None
    """Club colour as hex (e.g. "#dc052d"), for the initials badge fallback."""


class Venue(Frozen):
    """Where a match is played."""

    name: str
    city: str | None = None


class Goal(Frozen):
    """One goal as reported by the provider, credited to the team that benefits."""

    side: Side
    minute: int
    added_time: int | None = None
    scorer: str | None = None
    kind: GoalKind = GoalKind.NORMAL


class TimelineKind(StrEnum):
    """Kinds of entries in a match's event timeline (the "Spielstatistik" view)."""

    GOAL = "goal"
    PENALTY_GOAL = "penalty_goal"
    OWN_GOAL = "own_goal"
    MISSED_PENALTY = "missed_penalty"
    SHOOTOUT_SCORED = "shootout_scored"
    """Penalty shootout kick; not a match goal, shown in its own section."""
    SHOOTOUT_MISSED = "shootout_missed"
    YELLOW_CARD = "yellow_card"
    SECOND_YELLOW = "second_yellow"
    """Second yellow card, i.e. yellow-red: the player is sent off."""
    RED_CARD = "red_card"
    SUBSTITUTION = "substitution"
    VAR = "var"


class TimelineEvent(Frozen):
    """One entry of a match's timeline, as reported by the provider.

    Names the provider does not have are None and simply left out by the frontend.
    Fields that are None or False are left out of the JSON.
    """

    kind: TimelineKind
    side: Side
    """The team the entry belongs to. Goals (own goals too) count for the team
    that benefits, like `Goal.side`."""
    minute: int
    added_time: int | None = None
    player: str | None = None
    """Scorer, booked player, penalty taker, or the player coming on."""
    assist: str | None = None
    """Goals only: who set it up."""
    player_off: str | None = None
    """Substitutions only: the player coming off."""
    detail: str | None = None
    """VAR only: the decision as the provider words it, e.g. "Goal cancelled"."""
    cancelled: bool = False
    """Goals only: later taken back by VAR (the VAR entry follows)."""

    @model_serializer(mode="wrap")
    def _omit_empty_fields(self, handler: SerializerFunctionWrapHandler) -> dict[str, Any]:
        return {
            key: value
            for key, value in handler(self).items()
            if value is not None and value is not False
        }


class Match(Frozen):
    """Full state of one match at one point in time."""

    id: str
    league: str
    """League key, see `backend.leagues` (a top league or a dynamic one)."""
    kickoff: datetime
    status: MatchStatus
    minute: int | None = None
    added_time: int | None = None
    """Stoppage time, e.g. `2` for 45+2'."""
    home: Team
    away: Team
    score: Score = Score()
    halftime_score: Score | None = None
    fulltime_score: Score | None = Field(default=None, exclude=True)
    """Score after 90 minutes, if the provider has it. Differs from `score` after extra
    time. Bets are settled with it; not sent to browsers."""
    score_counts: bool = Field(default=True, exclude=True)
    """False if the score after 90 minutes is unknown or was not played out (walkover,
    awarded). Such a match settles no bets; not sent to browsers."""
    awarded: bool = Field(default=False, exclude=True)
    """True for a walkover or an awarded result: its score was decided, not played out.
    Not sent to browsers."""
    score_known: bool = Field(default=True, exclude=True)
    """False if the provider has no score; `score` is 0:0 then. Not sent to browsers."""
    score_outdated: bool = Field(default=False, exclude=True)
    """Set by the archive: `score` is the last one known, the provider has none any more.
    Not sent to browsers."""
    kickoff_known: bool = Field(default=True, exclude=True)
    """False while the date is open; `kickoff` is only a placeholder then. Not sent to
    browsers."""
    kicked_off: bool = Field(default=False, exclude=True)
    """True if the match is known to have started, even if nothing else here shows it.
    Ask `backend.pages.lifecycle.has_kicked_off`. Not sent to browsers."""
    venue: Venue | None = Field(default=None, exclude=True)
    """Stadium, if the provider has it. For the match page only, not sent to browsers."""
    red_cards: Score = Score()
    goals: tuple[Goal, ...] = ()
    """Goal details in chronological order, if the provider has them."""
    timeline: tuple[TimelineEvent, ...] = ()
    """Every event the provider reports (goals, cards incl. yellow, substitutions,
    VAR, missed penalties) in chronological order. Yellow cards appear only here,
    not in the match row."""

    @property
    def phase(self) -> Phase:
        """Coarse phase derived from `status`."""
        return self.status.phase

    @property
    def events_missing(self) -> bool:
        """True when the timeline is empty although the match must have, or may have had, events.

        Mirrored by `eventsMissing` in the frontend.
        """
        return not self.timeline and (
            self.phase is Phase.FINISHED or (self.phase is Phase.LIVE and self.score != Score())
        )

    def with_events_of(self, source: Match) -> Match:
        """This match with everything that `source` derived from its event list."""
        return self.model_copy(
            update={
                "red_cards": source.red_cards,
                "goals": source.goals,
                "timeline": source.timeline,
            }
        )


class EventType(StrEnum):
    """Kinds of changes the diff engine detects."""

    GOAL = "goal"
    GOAL_CANCELLED = "goal_cancelled"
    RED_CARD = "red_card"
    RED_CARD_CANCELLED = "red_card_cancelled"
    KICKOFF = "kickoff"
    HALF_TIME = "half_time"
    SECOND_HALF = "second_half"
    FULL_TIME = "full_time"


class MatchEvent(Frozen):
    """Something noteworthy that happened in a match between two snapshots."""

    id: str
    """Deterministic id, so clients can drop duplicates."""
    type: EventType
    match_id: str
    league: str
    home: str
    away: str
    side: Side | None = None
    minute: int | None = None
    added_time: int | None = None
    score: Score
    """Score right after this event."""
    player: str | None = None
    goal_kind: GoalKind | None = None
    detected_at: datetime
    cancels: str | None = None
    """For `goal_cancelled` and `red_card_cancelled`: id of the event taken back, if known."""
    cancelled: bool = False
    """For `goal` and `red_card`: set later by the store when it was taken back (VAR)."""


class Chance(Frozen):
    """A running goal teaser: "Großchance" for a team whose goal follows shortly.

    See `backend.teaser`. The match itself is still sent as it was before the goal.
    """

    match_id: str
    side: Side
    """The team the goal counts for."""
    ends_at: datetime = Field(exclude=True)
    """When the goal is shown; not sent to browsers."""


class LeagueBlock(Frozen):
    """A run of consecutive matches of one league."""

    league: str
    matches: tuple[str, ...]
    """Match ids in display order."""


class Layout(Frozen):
    """The three sections of the match list, each as league blocks."""

    active: tuple[LeagueBlock, ...] = ()
    """Live and upcoming matches (top of the list)."""
    finished: tuple[LeagueBlock, ...] = ()
    """Finished less than `visible_for` ago (bottom of the list)."""
    archived: tuple[LeagueBlock, ...] = ()
    """Finished longer ago or at an unknown time (only in the "Beendet" tab)."""


class ChangeBatch(Frozen):
    """Everything that changed in one poll or when a goal teaser ended. Sent to browsers
    as one SSE message."""

    stream: str
    """Random id of this server process; changes when the server restarts."""
    version: int
    matches: tuple[Match, ...] = ()
    """Matches that are new or changed. The JSON leaves out the `timeline` of those in
    `unchanged_timelines`; an empty list means that the timeline is now empty."""
    unchanged_timelines: frozenset[str] = Field(default=frozenset(), exclude=True)
    """Ids of matches in `matches` whose events are the same as before."""
    removed: tuple[str, ...] = ()
    events: tuple[MatchEvent, ...] = ()
    layout: Layout | None = None
    """New display order, only present when it changed."""
    chances: tuple[Chance, ...] | None = None
    """All running goal teasers, only present when they changed."""
    leagues: tuple[League, ...] = ()
    """Leagues that are new to this snapshot or changed (e.g. a logo arrived), so
    clients can draw the league block of a new match. Sent before it is needed:
    every league a match in `matches` refers to is either here or already known."""

    @field_serializer("matches", mode="wrap")
    def _omit_unchanged_timelines(
        self, matches: tuple[Match, ...], handler: SerializerFunctionWrapHandler
    ) -> list[dict[str, Any]]:
        return [
            {
                key: value
                for key, value in data.items()
                if key != "timeline" or data["id"] not in self.unchanged_timelines
            }
            for data in handler(matches)
        ]
