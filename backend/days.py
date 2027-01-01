"""The matches of other days than today, for the date bar.

Today comes from the live data. Any other day costs one provider request, so its answer
is kept for all visitors: nobody causes a request of their own. With the lifetimes below
the whole range costs about 150 requests a day at most, however many people browse it.

The answers are kept as finished JSON, because a worldwide matchday as objects takes many
times the memory.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from pydantic import BaseModel

from backend.leagues import League, sorted_leagues
from backend.models import Match
from backend.ordering import sort_matches
from backend.providers.base import MatchProvider, ProviderError
from backend.store import MatchStore

logger = logging.getLogger(__name__)

DAYS_BACK = 7
DAYS_AHEAD = 14
"""Other days are never requested."""

PAST_LIFETIME = timedelta(hours=12)
"""Results hardly change any more, only late corrections arrive."""
FUTURE_LIFETIME = timedelta(hours=3)
"""Kickoff times still move."""
RUNNING_LIFETIME = timedelta(minutes=10)
"""For yesterday, while its last matches may still be running."""
RUNNING_AFTER_MIDNIGHT = timedelta(hours=4)
RETRY_AFTER = timedelta(minutes=5)
"""After a failed request a day is not asked for again for this long."""


class DayOutOfRange(ValueError):
    """The day is too far from today."""


class DayUnavailable(RuntimeError):
    """The matches of a day could not be loaded and none are known."""


class DayResponse(BaseModel):
    """All matches of one calendar day."""

    day: date
    leagues: list[League]
    """Every league the matches refer to."""
    matches: list[Match]
    """In display order, without events (see `GET /api/matches/{id}/timeline`)."""
    pages: list[str]
    """Ids of the matches that have a match page."""


@dataclass(frozen=True)
class _Entry:
    valid_until: datetime
    body: bytes | None
    """None if loading failed and nothing was known before."""


class Days:
    """Answers `GET /api/days/{day}`."""

    def __init__(
        self,
        provider: MatchProvider,
        store: MatchStore,
        timezone: str,
        with_page: Callable[[Iterable[str]], set[str]],
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        """
        Args:
            with_page: Tells which of these match ids have a match page.
        """
        self._provider = provider
        self._store = store
        self._zone = ZoneInfo(timezone)
        self._with_page = with_page
        self._clock = clock
        self._entries: dict[date, _Entry] = {}
        self._locks: dict[date, asyncio.Lock] = {}

    async def get(self, day: date) -> bytes:
        """The `DayResponse` of a day as JSON.

        Raises:
            DayOutOfRange: if the day is not offered.
            DayUnavailable: if the provider failed and nothing is known from before.
        """
        today = self._clock().astimezone(self._zone).date()
        if day == today:  # a browser whose clock is a little off around midnight
            return self._body(day, self._store.matches.values(), self._store.leagues)
        if not today - timedelta(days=DAYS_BACK) <= day <= today + timedelta(days=DAYS_AHEAD):
            raise DayOutOfRange(day.isoformat())
        self._forget_days_before(today - timedelta(days=DAYS_BACK))
        # Visitors asking for the same day at once cost one request.
        async with self._locks.setdefault(day, asyncio.Lock()):
            entry = self._entries.get(day)
            if entry is None or entry.valid_until <= self._clock():
                entry = self._entries[day] = await self._load(day, entry)
        if entry.body is None:
            raise DayUnavailable(day.isoformat())
        return entry.body

    async def _load(self, day: date, known: _Entry | None) -> _Entry:
        try:
            matches = await self._provider.fetch_day(day)
        except ProviderError as error:
            logger.warning("Loading the matches of %s failed: %s", day, error)
            return _Entry(self._clock() + RETRY_AFTER, known.body if known else None)
        slim = [match.model_copy(update={"timeline": (), "goals": ()}) for match in matches]
        now = self._clock()
        return _Entry(
            now + self._lifetime(day, now), self._body(day, slim, self._provider.leagues())
        )

    def _lifetime(self, day: date, now: datetime) -> timedelta:
        midnight = datetime.combine(day + timedelta(days=1), time(), self._zone)
        if now < midnight:
            return FUTURE_LIFETIME
        if now - midnight < RUNNING_AFTER_MIDNIGHT:
            return RUNNING_LIFETIME
        return PAST_LIFETIME

    def _body(self, day: date, matches: Iterable[Match], leagues: Mapping[str, League]) -> bytes:
        ordered = sort_matches(matches, leagues)
        used = {match.league for match in ordered}
        return (
            DayResponse(
                day=day,
                leagues=sorted_leagues(league for key, league in leagues.items() if key in used),
                matches=ordered,
                pages=sorted(self._with_page(match.id for match in ordered)),
            )
            .model_dump_json()
            .encode()
        )

    def _forget_days_before(self, first: date) -> None:
        for day in [day for day in self._entries if day < first]:
            del self._entries[day]
            self._locks.pop(day, None)
