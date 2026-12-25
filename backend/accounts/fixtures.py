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
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from backend.accounts.database import Database
from backend.accounts.matching import find_fixture, search_fixtures
from backend.models import Match, Phase
from backend.providers.base import MatchProvider, ProviderError
from backend.store import MatchStore

logger = logging.getLogger(__name__)

DAYS_BACK = 7
DAYS_AHEAD = 30
"""Tips may refer to matches this far from today; other days are never requested."""
DAY_CACHE_SECONDS = 6 * 3600
DAY_RETRY_SECONDS = 300
"""After a failed request a day counts as empty for this long."""
MAX_CACHED_DAYS = 5
UNDATED_DAYS = 3
"""A tip without a readable date is searched from today on over this many days."""

SYNC_SECONDS = 60
RECHECK_SOON = timedelta(minutes=10)
RECHECK_LATER = timedelta(hours=12)
RECENT = timedelta(hours=6)
"""Matches that kicked off within this time are rechecked soon, older ones later."""
GIVE_UP = timedelta(days=21)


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
        self._days: OrderedDict[date, tuple[float, list[Match]]] = OrderedDict()
        self._lock = asyncio.Lock()

    # --- Finding ------------------------------------------------------------------

    def day_of(self, moment: datetime) -> date:
        """Calendar day in the site's time zone."""
        return moment.astimezone(self._zone).date()

    async def on_day(self, day: date) -> list[Match]:
        """All known fixtures of a day; other days than today are requested and cached."""
        today = self.day_of(self._clock())
        live = [m for m in self._store.matches.values() if self.day_of(m.kickoff) == day]
        if day == today:
            return live
        if not today - timedelta(days=DAYS_BACK) <= day <= today + timedelta(days=DAYS_AHEAD):
            return []
        async with self._lock:  # two visitors asking for the same day cost one request
            cached = self._days.get(day)
            if cached is None or cached[0] < time.monotonic():
                try:
                    matches = [_slim(match) for match in await self._provider.fetch_day(day)]
                    lifetime = DAY_CACHE_SECONDS
                except ProviderError as error:
                    logger.warning("Loading fixtures of %s failed: %s", day, error)
                    matches, lifetime = (cached[1] if cached else []), DAY_RETRY_SECONDS
                cached = (time.monotonic() + lifetime, matches)
                self._days[day] = cached
                while len(self._days) > MAX_CACHED_DAYS:
                    self._days.popitem(last=False)
            self._days.move_to_end(day)
        known = {match.id for match in live}
        return live + [match for match in cached[1] if match.id not in known]

    async def assign(self, home: str, away: str, kickoff: datetime | None) -> Match | None:
        """The fixture a tip means, or None (see `matching.find_fixture`)."""
        if kickoff is not None:
            days = [self.day_of(kickoff)]
        else:
            today = self.day_of(self._clock())
            days = [today + timedelta(days=offset) for offset in range(UNDATED_DAYS)]
        candidates = {m.id: m for day in days for m in await self.on_day(day)}
        # Comparing names with a whole matchday takes a moment: keep the live stream going.
        return await asyncio.to_thread(find_fixture, home, away, kickoff, list(candidates.values()))

    async def search(self, day: date, query: str) -> list[Match]:
        """Fixtures of a day for the manual choice."""
        return search_fixtures(query, await self.on_day(day))

    async def by_id(self, fixture_id: str, kickoff: datetime | None) -> Match | None:
        """A fixture the user picked; `kickoff` tells the day if it is not known here."""
        known = self.states([fixture_id]).get(fixture_id)
        if known is None and kickoff is not None:
            day = await self.on_day(self.day_of(kickoff))
            known = next((match for match in day if match.id == fixture_id), None)
        return known

    # --- Following ------------------------------------------------------------------

    def states(self, fixture_ids: Iterable[str]) -> dict[str, Match]:
        """Current state by id: from the live list, else as stored."""
        ids = set(fixture_ids)
        live = {i: self._store.matches[i] for i in ids if i in self._store.matches}
        return self._database.fixtures(ids - live.keys()) | live

    async def follow(self, matches: Iterable[Match]) -> None:
        """Start keeping the state of matches that were just assigned to tips."""
        self._database.save_fixtures(matches)
        await self.sync()

    async def sync(self) -> None:
        """Store the state of all matches with tips; ask the provider only for those
        that should have started but are not in the live list."""
        now = self._clock()
        live, missing = [], []
        for match, checked_at in self._database.tracked_fixtures(now - timedelta(days=1)):
            current = self._store.matches.get(match.id)
            if current is not None:
                live.append(current)
            elif match.phase is not Phase.FINISHED and _is_due(match, checked_at, now):
                missing.append(match.id)
        self._database.save_fixtures(live)
        if not missing:
            return
        self._database.mark_checked(missing, now)  # first, so that errors do not repeat at once
        try:
            loaded = await self._provider.fetch_by_ids(missing)
        except ProviderError as error:
            logger.warning("Loading %d results for slips failed: %s", len(missing), error)
            return
        self._database.save_fixtures(loaded, now)

    async def run_forever(self) -> None:
        while True:
            try:
                await self.sync()
            except Exception:
                logger.exception("Updating match results for slips failed")
            await asyncio.sleep(SYNC_SECONDS)


def _is_due(match: Match, checked_at: datetime | None, now: datetime) -> bool:
    age = now - match.kickoff
    if age < timedelta(0) or age > GIVE_UP:
        return False
    pause = RECHECK_SOON if age < RECENT else RECHECK_LATER
    return checked_at is None or now - checked_at >= pause


def _slim(match: Match) -> Match:
    """Without events, which a cached day does not need."""
    return match.model_copy(update={"timeline": (), "goals": ()})
