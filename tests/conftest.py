"""Shared test helpers."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from backend.models import Match, MatchStatus, Team

KICKOFF = datetime(2026, 12, 25, 14, 30, tzinfo=UTC)
NOW = datetime(2026, 12, 25, 15, 0, tzinfo=UTC)


@pytest.fixture(autouse=True)
def stats_db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Keep visitor statistics of every test app out of the real `data/` folder."""
    path = tmp_path / "stats" / "stats.sqlite"
    monkeypatch.setenv("STATS_DB_PATH", str(path))
    return path


@pytest.fixture(autouse=True)
def pages_db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Likewise for the match pages."""
    path = tmp_path / "pages" / "pages.sqlite"
    monkeypatch.setenv("SEO_DB_PATH", str(path))
    return path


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
