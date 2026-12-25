"""Data providers and a factory that picks one from the settings."""

from __future__ import annotations

from datetime import timedelta

from backend.config import ProviderName, Settings
from backend.providers.api_football import ApiFootballProvider
from backend.providers.base import MatchProvider, ProviderError
from backend.providers.mock import MockProvider

__all__ = [
    "ApiFootballProvider",
    "MatchProvider",
    "MockProvider",
    "ProviderError",
    "create_provider",
]


def create_provider(settings: Settings) -> MatchProvider:
    """Build the provider selected by `DATA_PROVIDER` / `API_FOOTBALL_KEY`."""
    if settings.resolved_provider() is ProviderName.API_FOOTBALL:
        assert settings.api_football_key is not None  # guaranteed by resolved_provider
        return ApiFootballProvider(
            api_key=settings.api_football_key.get_secret_value().strip(),
            base_url=settings.api_football_base_url,
            timezone=settings.timezone,
            fixtures_refresh_seconds=settings.api_football_fixtures_refresh_seconds,
            include_logos=settings.show_team_logos,
            include_league_logos=settings.show_league_logos,
            finished_visible_for=timedelta(minutes=settings.finished_visible_minutes),
        )
    return MockProvider(seed=settings.mock_seed, speed=settings.mock_speed)
