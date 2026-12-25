"""Shared test helpers."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from backend.models import Match, MatchStatus, Team

KICKOFF = datetime(2026, 12, 25, 14, 30, tzinfo=UTC)
NOW = datetime(2026, 12, 25, 15, 0, tzinfo=UTC)


def make_match(**overrides: Any) -> Match:
    """A live Bundesliga match at 0:0 in the 30th minute, with overrides."""
    values: dict[str, Any] = {
        "id": "m1",
        "league": "bl1",
        "kickoff": KICKOFF,
        "status": MatchStatus.FIRST_HALF,
        "minute": 30,
        "home": Team(name="FC Bayern München"),
        "away": Team(name="Borussia Dortmund"),
    }
    values.update(overrides)
    return Match(**values)
