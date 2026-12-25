"""Tests for SSE fan-out and replay."""

from __future__ import annotations

from backend.broadcaster import RESYNC, Broadcaster
from backend.models import ChangeBatch


def batch(version: int, stream: str = "s") -> ChangeBatch:
    return ChangeBatch(stream=stream, version=version)


async def test_subscribers_receive_published_batches() -> None:
    broadcaster = Broadcaster()
    sub = broadcaster.subscribe()
    broadcaster.publish(batch(1))
    assert await sub.next() == batch(1)


async def test_slow_subscriber_gets_resync_instead_of_growing_queue() -> None:
    broadcaster = Broadcaster(max_queue=2)
    sub = broadcaster.subscribe()
    for version in range(1, 6):
        broadcaster.publish(batch(version))
    assert await sub.next() == RESYNC
    broadcaster.publish(batch(6))
    assert await sub.next() == batch(6)


def test_unsubscribe() -> None:
    broadcaster = Broadcaster()
    sub = broadcaster.subscribe()
    broadcaster.unsubscribe(sub)
    broadcaster.unsubscribe(sub)
    assert broadcaster.subscriber_count == 0


def test_replay_since() -> None:
    broadcaster = Broadcaster(replay_size=3)
    for version in range(1, 6):
        broadcaster.publish(batch(version))
    assert [b.version for b in broadcaster.replay_since("s", 3) or []] == [4, 5]
    assert broadcaster.replay_since("s", 5) == []
    assert broadcaster.replay_since("s", 1) is None  # version 2 is no longer kept
    assert broadcaster.replay_since("other", 4) is None  # server restarted
    assert broadcaster.replay_since("s", 9) is None
