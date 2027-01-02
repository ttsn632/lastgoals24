"""Mock provider: simulates realistic matchdays without any API key.

How it works:

* For every top league, and a few simulated other leagues (Iran, Egypt,
  Algeria, Saudi Arabia, created as dynamic leagues like real ones), a *round*
  of four fixtures is created. The first round
  straddles the server start (some matches already finished, some live, some
  upcoming); later rounds start a few minutes after the previous one ended.
* When a fixture is created, its whole story is planned up front: stoppage
  time for both halves, goals (Poisson distributed, with invented scorers,
  penalties and own goals), a few goals that VAR takes back shortly after, rare
  red cards, and the events only the timeline shows (yellow cards,
  substitutions, missed penalties).
* On every `fetch_matches` call the provider only *reads* that plan at the
  current simulated time. That keeps the simulation deterministic for a given
  seed and clock, which the tests rely on.

Other days than today (`fetch_day`) are played out completely or still to come.

The simulated clock runs `speed` times faster than real time (default 4x), so
you see plenty of goals while developing. `force_goal` adds a goal right now,
see the `POST /api/dev/goal` endpoint.
"""

from __future__ import annotations

import math
import random
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta
from typing import Any

from backend.leagues import TOP_LEAGUES, League, LeagueRegistry
from backend.match_facts import CardFact, GoalFact, MatchFacts, PlayerFacts
from backend.models import (
    Goal,
    GoalKind,
    Match,
    MatchStatus,
    Score,
    Side,
    Team,
    TimelineEvent,
    TimelineKind,
)
from backend.providers.base import MatchProvider
from backend.providers.mock_data import (
    OTHER_LEAGUES,
    SCORER_INITIALS,
    SCORER_SURNAMES,
    TEAM_COLORS,
    TEAMS,
)

FIXTURES_PER_ROUND = 4
HALF_LENGTH = 45
HALF_TIME_BREAK = 15
ROUND_LINGER_REAL_MINUTES = 20
"""Wall-clock minutes a finished round stays before the next one replaces it.

Longer than the 15 minutes a finished match is shown in the "Beendet" section,
so that rule is visible in mock mode too."""

HOME_GOALS_EXPECTED = 1.55
AWAY_GOALS_EXPECTED = 1.25
VAR_CANCEL_PROBABILITY = 0.07
RED_CARDS_EXPECTED = 0.2
PENALTY_PROBABILITY = 0.1
OWN_GOAL_PROBABILITY = 0.04
YELLOW_CARDS_EXPECTED = 3.6
SUBSTITUTIONS_PER_TEAM = 5
ASSIST_PROBABILITY = 0.7
MISSED_PENALTIES_EXPECTED = 0.08

OTHER_DAY_START = time(17, 0, tzinfo=UTC)
"""The matches of another day kick off within two hours before and one hour after this."""

Clock = Callable[[], datetime]


def utc_now() -> datetime:
    """Default clock."""
    return datetime.now(UTC)


@dataclass
class PlannedGoal:
    """A goal in a fixture's plan. `clock` = minutes since kickoff incl. the break."""

    side: Side
    clock: float
    scorer: str
    kind: GoalKind
    cancelled_at: float | None = None
    assist: str | None = None


@dataclass
class PlannedRed:
    """A red card in a fixture's plan."""

    side: Side
    clock: float
    player: str | None = None


@dataclass
class PlannedEntry:
    """A timeline-only event in a fixture's plan (yellow card, substitution,
    missed penalty): it changes nothing but the "Spielstatistik" view."""

    kind: TimelineKind
    side: Side
    clock: float
    player: str | None = None
    player_off: str | None = None


@dataclass
class MockFixture:
    """One simulated match with its complete, pre-planned story."""

    id: str
    league: str
    home: Team
    away: Team
    kickoff: datetime
    """Kickoff in *simulated* time."""
    first_half_added: int
    second_half_added: int
    goals: list[PlannedGoal] = field(default_factory=list)
    reds: list[PlannedRed] = field(default_factory=list)
    entries: list[PlannedEntry] = field(default_factory=list)

    @property
    def first_half_end(self) -> float:
        return HALF_LENGTH + self.first_half_added

    @property
    def second_half_start(self) -> float:
        return self.first_half_end + HALF_TIME_BREAK

    @property
    def full_time(self) -> float:
        return self.second_half_start + HALF_LENGTH + self.second_half_added

    def clock_at(self, sim_now: datetime) -> float:
        """Minutes since kickoff (negative before kickoff)."""
        return (sim_now - self.kickoff).total_seconds() / 60

    def status_at(self, clock: float) -> MatchStatus:
        """Match status at a given clock value."""
        if clock < 0:
            return MatchStatus.SCHEDULED
        if clock < self.first_half_end:
            return MatchStatus.FIRST_HALF
        if clock < self.second_half_start:
            return MatchStatus.HALF_TIME
        if clock < self.full_time:
            return MatchStatus.SECOND_HALF
        return MatchStatus.FINISHED

    def minute_at(self, clock: float) -> tuple[int | None, int | None]:
        """Displayed (minute, stoppage time) at a clock value, e.g. (45, 2) = 45+2'."""
        status = self.status_at(clock)
        if status is MatchStatus.SCHEDULED:
            return None, None
        if status is MatchStatus.HALF_TIME:
            return HALF_LENGTH, None
        if status is MatchStatus.FINISHED:
            return 2 * HALF_LENGTH, None
        if status is MatchStatus.FIRST_HALF:
            offset, period_start = clock, 0
        else:
            offset, period_start = clock - self.second_half_start, HALF_LENGTH
        if offset < HALF_LENGTH:
            return period_start + math.floor(offset) + 1, None
        return period_start + HALF_LENGTH, math.floor(offset - HALF_LENGTH) + 1

    def to_match(self, sim_now: datetime, real_kickoff: datetime) -> Match:
        """Materialise the plan at `sim_now` into a `Match` snapshot."""
        clock = self.clock_at(sim_now)
        status = self.status_at(clock)
        minute, added = self.minute_at(clock)
        visible = [goal for goal in self.goals if _goal_counts(goal, clock)]
        score = _count(visible)
        halftime: Score | None = None
        if clock >= self.first_half_end:
            halftime = _count(goal for goal in visible if goal.clock < self.first_half_end)
        reds = _count(red for red in self.reds if red.clock <= clock)
        goals = tuple(self._public_goal(goal) for goal in visible)
        return Match(
            id=self.id,
            league=self.league,
            kickoff=real_kickoff,
            status=status,
            minute=minute,
            added_time=added,
            home=self.home,
            away=self.away,
            score=score,
            halftime_score=halftime,
            red_cards=reds,
            goals=goals,
            timeline=self._timeline(clock),
        )

    def _timeline(self, clock: float) -> tuple[TimelineEvent, ...]:
        """Everything that happened up to `clock`, in order."""
        items: list[tuple[float, int, TimelineEvent]] = []

        def add(at: float, kind: TimelineKind, side: Side, **fields: Any) -> None:
            minute, added = self.minute_at(at)
            event = TimelineEvent(
                kind=kind, side=side, minute=minute or 1, added_time=added, **fields
            )
            items.append((at, len(items), event))

        goal_kinds = {
            GoalKind.NORMAL: TimelineKind.GOAL,
            GoalKind.PENALTY: TimelineKind.PENALTY_GOAL,
            GoalKind.OWN_GOAL: TimelineKind.OWN_GOAL,
        }
        for goal in self.goals:
            if goal.clock > clock:
                continue
            cancelled_at = goal.cancelled_at
            cancelled = cancelled_at is not None and cancelled_at <= clock
            kind = goal_kinds[goal.kind]
            add(
                goal.clock,
                kind,
                goal.side,
                player=goal.scorer,
                assist=goal.assist if kind is TimelineKind.GOAL else None,
                cancelled=cancelled,
            )
            if cancelled and cancelled_at is not None:
                add(cancelled_at, TimelineKind.VAR, goal.side, detail="Goal cancelled")
        for red in self.reds:
            if red.clock <= clock:
                add(red.clock, TimelineKind.RED_CARD, red.side, player=red.player)
        for entry in self.entries:
            if entry.clock <= clock:
                add(
                    entry.clock,
                    entry.kind,
                    entry.side,
                    player=entry.player,
                    player_off=entry.player_off,
                )
        return tuple(event for _, _, event in sorted(items, key=lambda item: item[:2]))

    def _public_goal(self, goal: PlannedGoal) -> Goal:
        minute, added = self.minute_at(goal.clock)
        return Goal(
            side=goal.side, minute=minute or 1, added_time=added, scorer=goal.scorer, kind=goal.kind
        )


@dataclass
class _Round:
    fixtures: list[MockFixture]
    ends_at: datetime
    """Simulated time at which this round is replaced by the next one."""


class MockProvider(MatchProvider):
    """Simulated matchdays for the top leagues and a few others. See module docstring."""

    name = "mock"

    def __init__(
        self, *, seed: int | None = None, speed: float = 4.0, clock: Clock = utc_now
    ) -> None:
        if speed <= 0:
            raise ValueError("speed must be positive")
        self._rng = random.Random(seed)
        self._seed = seed
        self._speed = speed
        self._clock = clock
        self._started_real = clock()
        self._rounds: dict[str, _Round] = {}
        self._round_numbers: dict[str, int] = {}
        self._registry = LeagueRegistry()
        keys = [league.key for league in TOP_LEAGUES]
        for key, name, country, flag in OTHER_LEAGUES:
            keys.append(self._registry.ensure(key=key, name=name, country=country, flag=flag).key)
        for key in keys:
            self._rounds[key] = self._new_round(key, initial=True)

    async def fetch_matches(self) -> list[Match]:
        """Return all fixtures of the current rounds at the current simulated time."""
        return self.snapshot()

    async def fetch_by_ids(self, match_ids: list[str]) -> list[Match]:
        return [match for match in self.snapshot() if match.id in match_ids]

    async def fetch_facts(self, match_ids: list[str]) -> list[tuple[Match, MatchFacts]]:
        return [
            (match, _mock_facts(match))
            for match in self.snapshot()
            if match.id in match_ids and match.status is MatchStatus.FINISHED
        ]

    async def fetch_day(self, day: date) -> list[Match]:
        """One round per league, always the same for a seed and day. Today comes from
        `fetch_matches`; near midnight the day changes in UTC here."""
        today = self._clock().astimezone(UTC).date()
        if day == today:
            return []
        start = datetime.combine(day, OTHER_DAY_START)
        seed = (self._seed or 0) * 1_000_000 + day.toordinal()
        planner = MockProvider(seed=seed, clock=lambda: start)
        shown_at = start + timedelta(days=1 if day < today else -1)
        return [
            fixture.to_match(shown_at, fixture.kickoff).model_copy(
                update={"id": f"{fixture.id}-{day.isoformat()}"}
            )
            for planned in planner._rounds.values()
            for fixture in planned.fixtures
        ]

    def leagues(self) -> Mapping[str, League]:
        return self._registry.all()

    def snapshot(self) -> list[Match]:
        """Synchronous version of `fetch_matches` (handy in tests)."""
        sim_now = self.sim_now()
        matches: list[Match] = []
        for league_key, current_round in list(self._rounds.items()):
            if sim_now >= current_round.ends_at:
                current_round = self._new_round(league_key, initial=False)
                self._rounds[league_key] = current_round
            matches.extend(
                fixture.to_match(sim_now, self.real_time(fixture.kickoff))
                for fixture in current_round.fixtures
            )
        return matches

    def force_goal(self, match_id: str | None = None) -> Match | None:
        """Make a running match score right now. Returns the match, or None.

        Args:
            match_id: The match to score in. If omitted, a random match that is
                currently in play is chosen.
        """
        sim_now = self.sim_now()
        candidates = [
            fixture
            for current_round in self._rounds.values()
            for fixture in current_round.fixtures
            if fixture.status_at(fixture.clock_at(sim_now))
            in (MatchStatus.FIRST_HALF, MatchStatus.SECOND_HALF)
            and (match_id is None or fixture.id == match_id)
        ]
        if not candidates:
            return None
        fixture = self._rng.choice(candidates)
        side = self._rng.choice((Side.HOME, Side.AWAY))
        fixture.goals.append(
            PlannedGoal(
                side=side,
                clock=fixture.clock_at(sim_now),
                scorer=self._scorer(),
                kind=GoalKind.NORMAL,
            )
        )
        fixture.goals.sort(key=lambda goal: goal.clock)
        return fixture.to_match(sim_now, self.real_time(fixture.kickoff))

    def sim_now(self) -> datetime:
        """Current simulated time."""
        elapsed = self._clock() - self._started_real
        return self._started_real + elapsed * self._speed

    def real_time(self, sim_time: datetime) -> datetime:
        """Convert a simulated time back to wall-clock time (for kickoff display)."""
        return self._started_real + (sim_time - self._started_real) / self._speed

    # --- planning -------------------------------------------------------------

    def _new_round(self, league_key: str, *, initial: bool) -> _Round:
        number = self._round_numbers.get(league_key, 0) + 1
        self._round_numbers[league_key] = number
        # All initial rounds share the start time, so their kickoff slots line up.
        sim_now = self._started_real if initial else self.sim_now()
        teams = self._free_teams(league_key)
        # Like a real matchday, a round has two kickoff slots shared by several
        # matches (on a 15-minute grid, so leagues can kick off at the same time).
        # The first round straddles "now"; later ones start in the near future.
        offsets = range(-120, 46, 15) if initial else range(15, 61, 15)
        slots = sorted(self._rng.sample(list(offsets), 2))
        fixtures = [
            self._plan_fixture(
                fixture_id=f"mock-{league_key}-{number}-{index}",
                league_key=league_key,
                home=teams[2 * index],
                away=teams[2 * index + 1],
                kickoff=sim_now + timedelta(minutes=slots[0 if index < 2 else 1]),
            )
            for index in range(FIXTURES_PER_ROUND)
        ]
        last_whistle = max(f.kickoff + timedelta(minutes=f.full_time) for f in fixtures)
        return _Round(
            fixtures=fixtures,
            ends_at=last_whistle + timedelta(minutes=ROUND_LINGER_REAL_MINUTES * self._speed),
        )

    def _free_teams(self, league_key: str) -> list[str]:
        """Shuffled teams of a league, preferring clubs not playing elsewhere.

        Cup competitions share clubs with the domestic leagues; a club must not
        play two simulated matches at the same time.
        """
        busy = {
            name
            for key, current_round in self._rounds.items()
            if key != league_key
            for fixture in current_round.fixtures
            for name in (fixture.home.name, fixture.away.name)
        }
        free = [team for team in TEAMS[league_key] if team not in busy]
        if len(free) < 2 * FIXTURES_PER_ROUND:
            free = list(TEAMS[league_key])
        self._rng.shuffle(free)
        return free

    def _plan_fixture(
        self, *, fixture_id: str, league_key: str, home: str, away: str, kickoff: datetime
    ) -> MockFixture:
        fixture = MockFixture(
            id=fixture_id,
            league=league_key,
            home=Team(name=home, color=TEAM_COLORS.get(home)),
            away=Team(name=away, color=TEAM_COLORS.get(away)),
            kickoff=kickoff,
            first_half_added=self._rng.randint(1, 5),
            second_half_added=self._rng.randint(2, 8),
        )
        for side, expected in ((Side.HOME, HOME_GOALS_EXPECTED), (Side.AWAY, AWAY_GOALS_EXPECTED)):
            for _ in range(self._poisson(expected)):
                fixture.goals.append(self._plan_goal(fixture, side))
        for _ in range(self._poisson(RED_CARDS_EXPECTED)):
            side = self._rng.choice((Side.HOME, Side.AWAY))
            fixture.reds.append(PlannedRed(side=side, clock=self._random_clock(fixture)))
        fixture.goals.sort(key=lambda goal: goal.clock)
        self._plan_timeline_extras(fixture)
        return fixture

    def _plan_timeline_extras(self, fixture: MockFixture) -> None:
        """Assists, red-card names, yellow cards, substitutions and missed penalties.

        Drawn from a separate generator per fixture, so the main plan (scores,
        times, red cards) stays exactly as it was for a given seed.
        """
        rng = random.Random(f"{self._seed}-{fixture.id}-{fixture.kickoff.isoformat()}")

        def name() -> str:
            return f"{rng.choice(SCORER_INITIALS)}. {rng.choice(SCORER_SURNAMES)}"

        for goal in fixture.goals:
            if goal.kind is GoalKind.NORMAL and rng.random() < ASSIST_PROBABILITY:
                goal.assist = name()
        for red in fixture.reds:
            red.player = name()
        for _ in range(self._poisson_with(rng, YELLOW_CARDS_EXPECTED)):
            fixture.entries.append(
                PlannedEntry(
                    kind=TimelineKind.YELLOW_CARD,
                    side=rng.choice((Side.HOME, Side.AWAY)),
                    clock=self._random_clock_with(rng, fixture),
                    player=name(),
                )
            )
        for _ in range(self._poisson_with(rng, MISSED_PENALTIES_EXPECTED)):
            fixture.entries.append(
                PlannedEntry(
                    kind=TimelineKind.MISSED_PENALTY,
                    side=rng.choice((Side.HOME, Side.AWAY)),
                    clock=self._random_clock_with(rng, fixture),
                    player=name(),
                )
            )
        for side in (Side.HOME, Side.AWAY):
            for _ in range(rng.randint(2, SUBSTITUTIONS_PER_TEAM)):
                # Substitutions happen in the second half, plus the occasional one at the break.
                start = fixture.second_half_start + (0 if rng.random() < 0.2 else 10)
                end = fixture.full_time - 3
                fixture.entries.append(
                    PlannedEntry(
                        kind=TimelineKind.SUBSTITUTION,
                        side=side,
                        clock=rng.uniform(start, max(start, end)),
                        player=name(),
                        player_off=name(),
                    )
                )

    @staticmethod
    def _poisson_with(rng: random.Random, expected: float) -> int:
        limit, count, product = math.exp(-expected), 0, rng.random()
        while product > limit:
            count += 1
            product *= rng.random()
        return count

    @staticmethod
    def _random_clock_with(rng: random.Random, fixture: MockFixture) -> float:
        first = fixture.first_half_end
        playing = first + HALF_LENGTH + fixture.second_half_added
        value = rng.uniform(0.2, playing - 0.2)
        return value if value < first else value - first + fixture.second_half_start

    def _plan_goal(self, fixture: MockFixture, side: Side) -> PlannedGoal:
        clock = self._random_clock(fixture)
        roll = self._rng.random()
        kind = GoalKind.NORMAL
        if roll < PENALTY_PROBABILITY:
            kind = GoalKind.PENALTY
        elif roll < PENALTY_PROBABILITY + OWN_GOAL_PROBABILITY:
            kind = GoalKind.OWN_GOAL
        cancelled_at: float | None = None
        if self._rng.random() < VAR_CANCEL_PROBABILITY:
            candidate = clock + self._rng.uniform(1, 3)
            period_end = (
                fixture.first_half_end if clock < fixture.first_half_end else fixture.full_time
            )
            if candidate < period_end:
                cancelled_at = candidate
        return PlannedGoal(
            side=side, clock=clock, scorer=self._scorer(), kind=kind, cancelled_at=cancelled_at
        )

    def _random_clock(self, fixture: MockFixture) -> float:
        """A random clock value inside playing time (never during the break)."""
        first = fixture.first_half_end
        playing = first + HALF_LENGTH + fixture.second_half_added
        value = self._rng.uniform(0.2, playing - 0.2)
        return value if value < first else value - first + fixture.second_half_start

    def _poisson(self, expected: float) -> int:
        """Draw from a Poisson distribution (Knuth's algorithm)."""
        limit, count, product = math.exp(-expected), 0, self._rng.random()
        while product > limit:
            count += 1
            product *= self._rng.random()
        return count

    def _scorer(self) -> str:
        return f"{self._rng.choice(SCORER_INITIALS)}. {self._rng.choice(SCORER_SURNAMES)}"


def _goal_counts(goal: PlannedGoal, clock: float) -> bool:
    """A planned goal counts once scored and until VAR takes it back."""
    if goal.clock > clock:
        return False
    return goal.cancelled_at is None or goal.cancelled_at > clock


def _count(items: object) -> Score:
    """Count goals or red cards per side."""
    home = away = 0
    for item in items:  # type: ignore[attr-defined]
        if item.side is Side.HOME:
            home += 1
        else:
            away += 1
    return Score(home=home, away=away)


def _mock_facts(match: Match) -> MatchFacts:
    """Facts that fit the timeline, with invented statistics, always the same for a match."""
    rng = random.Random(f"facts-{match.id}")
    goal_kinds = (TimelineKind.GOAL, TimelineKind.PENALTY_GOAL, TimelineKind.OWN_GOAL)
    card_kinds = {TimelineKind.YELLOW_CARD: "yellow", TimelineKind.RED_CARD: "red"}
    goals, cards = [], []
    players: dict[str, PlayerFacts] = {}
    for event in match.timeline:
        key = f"{event.side}-{event.player}"
        if event.kind in goal_kinds and not event.cancelled:
            own_goal = event.kind is TimelineKind.OWN_GOAL
            goals.append(GoalFact(minute=event.minute, player=key, own_goal=own_goal))
        if event.kind in card_kinds:
            kind = card_kinds[event.kind]
            cards.append(CardFact(side=event.side, minute=event.minute, player=key, kind=kind))
        if event.player and event.kind is not TimelineKind.OWN_GOAL:
            scored = sum(goal.player == key for goal in goals)
            shots = scored + rng.randint(0, 2)
            players[key] = PlayerFacts(
                key=key,
                side=event.side,
                names=(event.player,),
                minutes=90,
                started=True,
                shots=shots,
                shots_on_target=rng.randint(scored, shots),
            )

    def total(field: str, low: int, high: int) -> Score:
        home, away = (
            sum(getattr(player, field) or 0 for player in players.values() if player.side is side)
            + rng.randint(low, high)
            for side in Side
        )
        return Score(home=home, away=away)

    on_target = total("shots_on_target", 0, 2)
    return MatchFacts(
        score=match.score,
        goals=tuple(goals),
        cards=tuple(cards),
        corners=Score(home=rng.randint(1, 9), away=rng.randint(1, 9)),
        shots=total("shots", 3, 8),
        shots_on_target=on_target,
        players=tuple(players.values()),
    )
