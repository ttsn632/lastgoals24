"""Tests for the day/night polling interval."""

from __future__ import annotations

from datetime import UTC, datetime, time

import pytest

from backend.schedule import is_night, poll_interval


def interval(now: datetime) -> float:
    return poll_interval(
        now,
        day_seconds=15,
        night_seconds=60,
        night_start=time(2, 0),
        night_end=time(8, 0),
        timezone="Europe/Berlin",
    )


@pytest.mark.parametrize(
    ("utc", "expected"),
    [
        (datetime(2026, 12, 25, 0, 59, tzinfo=UTC), 15),  # 01:59 Berlin (winter, UTC+1)
        (datetime(2026, 12, 25, 1, 0, tzinfo=UTC), 60),  # 02:00 Berlin
        (datetime(2026, 12, 25, 6, 59, tzinfo=UTC), 60),  # 07:59 Berlin
        (datetime(2026, 12, 25, 7, 0, tzinfo=UTC), 15),  # 08:00 Berlin
        (datetime(2026, 7, 1, 0, 30, tzinfo=UTC), 60),  # 02:30 Berlin (summer, UTC+2)
        (datetime(2026, 7, 1, 18, 0, tzinfo=UTC), 15),
    ],
)
def test_poll_interval_day_and_night(utc: datetime, expected: float) -> None:
    assert interval(utc) == expected


def test_night_window_across_midnight() -> None:
    assert is_night(time(23, 30), time(23, 0), time(6, 0))
    assert is_night(time(5, 59), time(23, 0), time(6, 0))
    assert not is_night(time(12, 0), time(23, 0), time(6, 0))


def test_naive_datetime_is_rejected() -> None:
    with pytest.raises(ValueError):
        interval(datetime(2026, 12, 25, 12, 0))
