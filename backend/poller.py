"""Background task: fetch from the provider, diff, store, broadcast, sleep, repeat."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable, Iterable
from datetime import UTC, datetime

from backend.broadcaster import Broadcaster
from backend.config import Settings
from backend.models import ChangeBatch, Match, TimelineEvent
from backend.providers.base import MatchProvider, ProviderError
from backend.schedule import poll_interval
from backend.store import MatchStore

logger = logging.getLogger(__name__)


class Poller:
    """Keeps the store in sync with the provider."""

    def __init__(
        self,
        provider: MatchProvider,
        store: MatchStore,
        broadcaster: Broadcaster,
        settings: Settings,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self.provider = provider
        self.store = store
        self.broadcaster = broadcaster
        self.settings = settings
        self._clock = clock
        self._lock = asyncio.Lock()
        self.last_error: str | None = None
        self.last_success: datetime | None = None

    async def poll_once(self) -> ChangeBatch | None:
        """Run one poll cycle. Returns the published batch, if anything changed.

        Raises:
            ProviderError: if the provider failed (the old state is kept).
        """
        async with self._lock:  # the dev endpoint may poll concurrently with the loop
            matches = await self.provider.fetch_matches()
            now = self._clock()
            self.last_success = now
            self.last_error = None
            return self._publish(matches, now)

    async def load_timeline(self, match_id: str) -> tuple[TimelineEvent, ...] | None:
        """The timeline of a match, loaded from the provider first if events are missing.

        Loaded events are stored and broadcast like any other change. Returns
        None for an unknown match.

        Raises:
            ProviderError: if the provider failed.
        """
        async with self._lock:
            match = self.store.matches.get(match_id)
            if match is None:
                return None
            if match.events_missing:
                loaded = await self.provider.load_events(match_id)
                if loaded is not None:
                    match = loaded
                    self._publish({**self.store.matches, match_id: loaded}.values(), self._clock())
            return match.timeline

    def _publish(self, matches: Iterable[Match], now: datetime) -> ChangeBatch | None:
        batch = self.store.apply(matches, now, self.provider.leagues())
        if batch is not None:
            self.broadcaster.publish(batch)
        return batch

    def next_interval(self) -> float:
        """Seconds until the next poll, depending on the time of day."""
        return poll_interval(
            self._clock(),
            day_seconds=self.settings.poll_interval_seconds,
            night_seconds=self.settings.night_poll_interval_seconds,
            night_start=self.settings.night_start,
            night_end=self.settings.night_end,
            timezone=self.settings.timezone,
        )

    async def run_forever(self) -> None:
        """Poll until cancelled. Errors are logged and never stop the loop."""
        while True:
            try:
                batch = await self.poll_once()
                if batch is not None and batch.events:
                    logger.info("v%s: %d events", batch.version, len(batch.events))
            except ProviderError as error:
                self.last_error = str(error)
                logger.warning("Provider error: %s", error)
            except Exception as error:
                self.last_error = repr(error)
                logger.exception("Unexpected error while polling")
            await asyncio.sleep(self.next_interval())
