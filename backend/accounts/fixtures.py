"""Match states for bet slips.

The live list only holds today's matches. Slips also need the coming days (to assign
tips) and matches that have left the list (to settle them). Both cost provider
requests, so days are cached and results are stored for good.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections import OrderedDict
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from backend.accounts.auth import RateLimiter
from backend.accounts.database import Database, Row
from backend.accounts.matching import find_fixture, search_fixtures
from backend.accounts.rules import BetRule
from backend.accounts.settle import lacks_facts, rule_for_match
from backend.match_facts import MatchFacts
from backend.models import Match, MatchStatus, Phase
from backend.providers.base import MatchProvider, ProviderError
from backend.store import MatchStore

logger = logging.getLogger(__name__)

DAYS_BACK = 7
DAYS_AHEAD = 30
"""Tips may refer to matches this far from today; other days are never requested."""
DAY_CACHE_SECONDS = 6 * 3600
DAY_RETRY_SECONDS = 300
"""After a failed request a day is not asked for again for this long."""
MAX_CACHED_DAYS = 5
REQUESTS_PER_HOUR = 30
"""For the whole site, once for days and once for results. The provider's daily quota is
shared with the live scores, which must always keep theirs."""
MAX_OFFERED = 1000
"""Matches shown to users that are remembered, so that saving one needs no request."""
UNDATED_DAYS = 3
"""A tip without a readable date is searched from today on over this many days."""

SYNC_SECONDS = 60
RESULTS_PER_SYNC = 20
"""As many as fit into one provider request; the next round takes the rest."""
RECHECK_SOON = timedelta(minutes=10)
RECHECK_LATER = timedelta(hours=12)
RECENT = timedelta(hours=6)
"""Matches that kicked off within this time are rechecked soon, older ones later."""
GIVE_UP = timedelta(days=21)

FACTS_DELAY = timedelta(minutes=10)
"""After the final whistle, because events and statistics are often corrected right then."""
FACTS_RETRIES = (timedelta(hours=1), timedelta(hours=12))
"""Facts are loaded once per match. They are asked for again after these pauses only while an
open tip needs data that is still missing, and never more often."""
FACTS_REQUESTS_PER_HOUR = 10
"""For the whole site, each for up to `RESULTS_PER_SYNC` matches. They count towards the
`REQUESTS_PER_HOUR` for results as well, so they do not raise the daily maximum."""


class FixturesUnavailable(RuntimeError):
    """The fixtures of a day are not known right now. The message is shown to the user."""

    def __init__(self) -> None:
        super().__init__(
            "Die Spiele dieses Tages lassen sich gerade nicht laden. Versuch es später noch mal."
        )


@dataclass(frozen=True)
class DayFixtures:
    """What is known of a day."""

    matches: list[Match]
    complete: bool
    """False if the day could not be loaded; then `matches` holds live ones at most."""


class Fixtures:
    """Finds fixtures and keeps the state of those that tips refer to."""

    def __init__(
        self,
        provider: MatchProvider,
        store: MatchStore,
        database: Database,
        timezone: str,
        clock: Callable[[], datetime],
    ) -> None:
        self._provider = provider
        self._store = store
        self._database = database
        self._zone = ZoneInfo(timezone)
        self._clock = clock
        self._days: OrderedDict[date, tuple[float, list[Match] | None]] = OrderedDict()
        """Day -> (valid until, its matches or None if loading them failed)."""
        self._offered: OrderedDict[str, Match] = OrderedDict()
        """Matches that `assign` and `search` returned, by id, the latest last."""
        self._requests = RateLimiter(REQUESTS_PER_HOUR, 3600)
        self._facts_requests = RateLimiter(FACTS_REQUESTS_PER_HOUR, 3600)
        self._lock = asyncio.Lock()

    # --- Finding ------------------------------------------------------------------

    def day_of(self, moment: datetime) -> date:
        """Calendar day in the site's time zone."""
        return moment.astimezone(self._zone).date()

    async def on_day(self, day: date) -> DayFixtures:
        """The fixtures of a day; other days than today are requested and cached."""
        today = self.day_of(self._clock())
        live = [m for m in self._store.actual.values() if self.day_of(m.kickoff) == day]
        if day == today:
            return DayFixtures(live, complete=True)
        if not today - timedelta(days=DAYS_BACK) <= day <= today + timedelta(days=DAYS_AHEAD):
            return DayFixtures([], complete=True)
        async with self._lock:  # two users asking for the same day cost one request
            cached = self._days.get(day)
            expired = cached is None or cached[0] < time.monotonic()
            if expired and self._requests.allow("days"):
                matches: list[Match] | None
                try:
                    matches = [_slim(match) for match in await self._provider.fetch_day(day)]
                    lifetime = DAY_CACHE_SECONDS
                except ProviderError as error:
                    logger.warning("Loading fixtures of %s failed: %s", day, error)
                    matches, lifetime = (cached[1] if cached else None), DAY_RETRY_SECONDS
                cached = (time.monotonic() + lifetime, matches)
                self._days[day] = cached
                while len(self._days) > MAX_CACHED_DAYS:
                    self._days.popitem(last=False)
            if cached is not None:
                self._days.move_to_end(day)
        loaded = cached[1] if cached else None
        known = {match.id for match in live}
        return DayFixtures(
            live + [match for match in loaded or [] if match.id not in known],
            complete=loaded is not None,
        )

    async def assign(
        self, home: str, away: str, kickoff: datetime | None, kickoff_date: date | None
    ) -> Match | None:
        """The fixture a tip means, or None (see `matching.find_fixture`).

        Args:
            kickoff_date: The day, if only that is known; counts only without `kickoff`.
        """
        today = self.day_of(self._clock())
        if kickoff is not None:
            return await self._find(home, away, kickoff, [self.day_of(kickoff)])
        if kickoff_date is None:
            days = [today + timedelta(days=offset) for offset in range(UNDATED_DAYS)]
            return await self._find(home, away, None, days)
        match = await self._find(home, away, None, [kickoff_date])
        if match is not None or not (await self.on_day(kickoff_date)).complete:
            return match
        window = [today + timedelta(days=n) for n in range(-DAYS_BACK, DAYS_AHEAD + 1)]
        nearby = [day for day in window if abs((day - kickoff_date).days) <= 1]
        return await self._find(home, away, None, nearby)

    async def _find(
        self, home: str, away: str, kickoff: datetime | None, days: Iterable[date]
    ) -> Match | None:
        candidates = {m.id: m for day in days for m in (await self.on_day(day)).matches}
        # Comparing names with a whole matchday takes a moment: keep the live stream going.
        match = await asyncio.to_thread(
            find_fixture, home, away, kickoff, list(candidates.values())
        )
        if match is not None:
            self._offer([match])
        return match

    def _offer(self, matches: Iterable[Match]) -> None:
        for match in matches:
            self._offered[match.id] = _slim(match)
            self._offered.move_to_end(match.id)
        while len(self._offered) > MAX_OFFERED:
            self._offered.popitem(last=False)

    async def search(self, day: date, query: str) -> list[Match]:
        """Fixtures of a day for the manual choice.

        Raises:
            FixturesUnavailable: if none is found and the day could not be loaded.
        """
        fixtures = await self.on_day(day)
        found = search_fixtures(query, fixtures.matches)
        if not found and not fixtures.complete:
            raise FixturesUnavailable
        self._offer(found)
        return found

    async def by_id(self, fixture_id: str, kickoff: datetime | None) -> Match | None:
        """A fixture the user picked; `kickoff` tells the day if it is not known here.

        Raises:
            FixturesUnavailable: if it is not found and the day could not be loaded.
        """
        known = self.states([fixture_id]).get(fixture_id) or self._offered.get(fixture_id)
        if known is None and kickoff is not None:
            day = await self.on_day(self.day_of(kickoff))
            known = next((match for match in day.matches if match.id == fixture_id), None)
            if known is None and not day.complete:
                raise FixturesUnavailable
        return known

    # --- Following ------------------------------------------------------------------

    def states(self, fixture_ids: Iterable[str]) -> dict[str, Match]:
        """Current state by id: from the live list, else as stored."""
        ids = set(fixture_ids)
        live = {i: self._store.actual[i] for i in ids if i in self._store.actual}
        return self._database.fixtures(ids - live.keys()) | live

    def facts(self, fixture_ids: Iterable[str]) -> dict[str, tuple[MatchFacts | None, bool]]:
        """What is stored about finished matches, by id: (facts or None, whether the provider
        may be asked again). Matches nobody asked about yet are left out."""
        return self._database.match_facts(fixture_ids)

    async def follow(self, matches: Iterable[Match]) -> None:
        """Start keeping the state of matches that were just assigned to tips.

        `matches` may come from a cached day, so a state that is already known wins.
        """
        found = {match.id: match for match in matches}
        self._database.save_fixtures((found | self.states(found)).values())
        await self.sync()

    async def sync(self) -> None:
        """Store the state of all matches with tips; ask the provider only for those
        that should have started but are not in the live list."""
        now = self._clock()
        live, missing = [], []
        for match, checked_at in self._database.tracked_fixtures(now - timedelta(days=1)):
            current = self._store.actual.get(match.id)
            if current is not None:
                live.append(current)
            elif match.phase is not Phase.FINISHED and _is_due(match, checked_at, now):
                missing.append(match.id)
        self._database.save_fixtures(live)
        missing = missing[:RESULTS_PER_SYNC]
        if not missing or not self._requests.allow("results"):
            return
        self._database.mark_checked(missing, now)  # first, so that errors do not repeat at once
        try:
            loaded = await self._provider.fetch_by_ids(missing)
        except ProviderError as error:
            logger.warning("Loading %d results for slips failed: %s", len(missing), error)
            return
        self._database.save_fixtures(loaded, now)

    async def load_facts(self) -> None:
        """Load events and statistics of finished matches that open tips with a rule need."""
        now = self._clock()
        due: list[tuple[str, int]] = []
        rows = self._database.fixtures_with_rules()
        stored = self.facts(row["match"].id for row in rows if row["tries"])
        for row in rows:
            match: Match = row["match"]
            if match.status is not MatchStatus.FINISHED or not match.score_counts:
                continue
            facts, _ = stored.get(match.id, (None, False))
            if not any(_tip_lacks_facts(tip, match, facts) for tip in row["tips"]):
                if row["tries"] and now - match.kickoff > timedelta(days=DAYS_BACK):
                    self._database.plan_facts(match.id, row["tries"], None)
                continue
            if row["tries"] is None:
                recent = now - match.kickoff < RECENT
                row["next_try"] = now + FACTS_DELAY if recent else now
                self._database.plan_facts(match.id, 0, row["next_try"])
            if row["next_try"] <= now:
                due.append((match.id, row["tries"] or 0))
        due = due[:RESULTS_PER_SYNC]
        if (
            not due
            or not self._facts_requests.allow("facts")
            or not self._requests.allow("results")
        ):
            return
        for match_id, tries in due:  # first, so that errors do not repeat at once
            pause = FACTS_RETRIES[tries] if tries < len(FACTS_RETRIES) else None
            self._database.plan_facts(match_id, tries + 1, now + pause if pause else None)
        try:
            loaded = await self._provider.fetch_facts([match_id for match_id, _ in due])
        except ProviderError as error:
            logger.warning("Loading facts of %d matches failed: %s", len(due), error)
            return
        self._database.save_fixtures([match for match, _ in loaded], now)
        for match, found in loaded:
            self._database.save_facts(match.id, found)

    async def run_forever(self) -> None:
        while True:
            for update in (self.sync, self.load_facts):
                try:
                    await update()
                except Exception:
                    logger.exception("Updating matches for slips failed")
            await asyncio.sleep(SYNC_SECONDS)


def _is_due(match: Match, checked_at: datetime | None, now: datetime) -> bool:
    age = now - match.kickoff
    if age < timedelta(0) or age > GIVE_UP:
        return False
    pause = RECHECK_SOON if age < RECENT else RECHECK_LATER
    return checked_at is None or now - checked_at >= pause


def _tip_lacks_facts(tip: Row, match: Match, facts: MatchFacts | None) -> bool:
    rule = BetRule.model_validate_json(tip["rule"])
    fitting = rule_for_match(rule, tip["home"], tip["away"], match)
    return fitting is not None and lacks_facts(fitting, match, facts)


def _slim(match: Match) -> Match:
    """Without events, which a cached day does not need."""
    return match.model_copy(update={"timeline": (), "goals": ()})
