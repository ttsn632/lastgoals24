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
        on_change: Callable[[Iterable[Match]], None] | None = None,
    ) -> None:
        """
        Args:
            on_change: Called with the new and changed matches of every poll.
        """
        self.provider = provider
        self.store = store
        self.broadcaster = broadcaster
        self.settings = settings
        self._clock = clock
        self._on_change = on_change
        self._lock = asyncio.Lock()
        self._goal_timer: asyncio.TimerHandle | None = None
        """Runs while goals are being teased, see `_show_teased_goals`."""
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

        While a goal is being teased, the timeline is still the one without it.
        Loaded events are stored and broadcast like any other change. Returns
        None for an unknown match.

        Raises:
            ProviderError: if the provider failed.
        """
        async with self._lock:
            match = self.store.actual.get(match_id)
            if match is None:
                return None
            if match.events_missing:
                loaded = await self.provider.load_events(match_id)
                if loaded is not None:
                    self._publish({**self.store.actual, match_id: loaded}.values(), self._clock())
            return self.store.matches[match_id].timeline

    def _publish(self, matches: Iterable[Match], now: datetime) -> ChangeBatch | None:
        batch = self.store.apply(matches, now, self.provider.leagues())
        if batch is not None:
            if self._on_change is not None:
                self._on_change(batch.matches)
            self.broadcaster.publish(batch)
        self._schedule_teased_goals()
        return batch

    def _schedule_teased_goals(self) -> None:
        """Wake up when the next goal teaser ends; the next poll may be much later."""
        self.close()
        goal_at = self.store.next_goal_at
        if goal_at is not None:
            delay = max(0.0, (goal_at - self._clock()).total_seconds())
            self._goal_timer = asyncio.get_running_loop().call_later(delay, self._show_teased_goals)

    def _show_teased_goals(self) -> None:
        """Publish the goals whose teaser is over. Needs no lock, as it never awaits."""
        self._publish(self.store.actual.values(), self._clock())

    def close(self) -> None:
        """Stop the timer of the goal teasers."""
        if self._goal_timer is not None:
            self._goal_timer.cancel()
            self._goal_timer = None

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
