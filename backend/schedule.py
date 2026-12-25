"""When to poll next: every 15 s by day, every 60 s at night (02:00-08:00)."""

from __future__ import annotations

from datetime import datetime, time
from zoneinfo import ZoneInfo


def is_night(local_time: time, night_start: time, night_end: time) -> bool:
    """True if `local_time` lies in [night_start, night_end).

    Works for windows that cross midnight too (e.g. 23:00-06:00).
    """
    if night_start == night_end:
        return False
    if night_start < night_end:
        return night_start <= local_time < night_end
    return local_time >= night_start or local_time < night_end


def poll_interval(
    now: datetime,
    *,
    day_seconds: float,
    night_seconds: float,
    night_start: time,
    night_end: time,
    timezone: str,
) -> float:
    """Seconds to wait before the next poll.

    Args:
        now: Current time; must be timezone-aware.
        timezone: IANA zone the night window refers to, e.g. "Europe/Berlin".
    """
    if now.tzinfo is None:
        raise ValueError("now must be timezone-aware")
    local = now.astimezone(ZoneInfo(timezone)).time()
    return night_seconds if is_night(local, night_start, night_end) else day_seconds
