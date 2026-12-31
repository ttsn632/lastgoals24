"""Fan-out of change batches to all connected SSE clients.

Every browser connection gets its own bounded queue. A client that is too slow
to keep up is told to resync (reload the full state via REST) instead of
letting its queue grow without limit.

The broadcaster also keeps the last few batches, so a browser that reconnects
with a `Last-Event-ID` header gets exactly the batches it missed.
"""

from __future__ import annotations

import asyncio
from collections import deque

from backend.models import ChangeBatch

RESYNC = "resync"
"""Sentinel put into a subscriber queue when it overflowed."""

QueueItem = ChangeBatch | str


class Subscription:
    """One connected client."""

    def __init__(self, max_queue: int, *, internal: bool = False) -> None:
        self.internal = internal
        """One of our own devices, left out of the visitor statistics."""
        self.queue: asyncio.Queue[QueueItem] = asyncio.Queue(maxsize=max_queue)
        self.overflowed = False

    def offer(self, batch: ChangeBatch) -> None:
        """Queue a batch without ever blocking the poller."""
        if self.overflowed:
            return
        try:
            self.queue.put_nowait(batch)
        except asyncio.QueueFull:
            # Drop everything queued and ask the client to resync.
            self.overflowed = True
            while not self.queue.empty():
                self.queue.get_nowait()
            self.queue.put_nowait(RESYNC)

    async def next(self) -> QueueItem:
        """Wait for the next batch (or the resync sentinel)."""
        item = await self.queue.get()
        if item == RESYNC:
            self.overflowed = False
        return item


class Broadcaster:
    """Publishes `ChangeBatch` objects to every subscriber."""

    def __init__(self, replay_size: int = 200, max_queue: int = 100) -> None:
        self._subscribers: set[Subscription] = set()
        self._history: deque[ChangeBatch] = deque(maxlen=replay_size)
        self._max_queue = max_queue

    @property
    def subscriber_count(self) -> int:
        """Number of connected clients."""
        return len(self._subscribers)

    @property
    def viewer_count(self) -> int:
        """Number of connected clients without our own devices."""
        return sum(not subscription.internal for subscription in self._subscribers)

    def subscribe(self, *, internal: bool = False) -> Subscription:
        """Register a new client."""
        subscription = Subscription(self._max_queue, internal=internal)
        self._subscribers.add(subscription)
        return subscription

    def unsubscribe(self, subscription: Subscription) -> None:
        """Forget a client (safe to call twice)."""
        self._subscribers.discard(subscription)

    def publish(self, batch: ChangeBatch) -> None:
        """Remember the batch and hand it to every subscriber."""
        self._history.append(batch)
        for subscription in self._subscribers:
            subscription.offer(batch)

    def replay_since(self, stream: str, version: int) -> list[ChangeBatch] | None:
        """Batches newer than `version`, or `None` if the gap cannot be filled.

        `None` means the client must reload the full state: it comes from a
        different server process, or it missed more than the history holds.
        """
        if not self._history:
            return None if version != 0 else []
        latest = self._history[-1]
        if stream != latest.stream or version > latest.version:
            return None
        if version == latest.version:
            return []
        if self._history[0].version > version + 1:
            return None
        return [batch for batch in self._history if batch.version > version]
