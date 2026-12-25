"""Application settings, read from environment variables (or a local `.env` file).

All settings have safe defaults, so the app starts without any configuration in
mock mode. See `.env.example` for the full list.
"""

from __future__ import annotations

from datetime import time
from enum import StrEnum
from functools import lru_cache
from pathlib import Path

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parent.parent


class ProviderName(StrEnum):
    """Which data source the poller uses."""

    AUTO = "auto"
    """API-Football when `API_FOOTBALL_KEY` is set, otherwise mock data."""
    MOCK = "mock"
    API_FOOTBALL = "api_football"


class Settings(BaseSettings):
    """Typed configuration. Field names map to upper-case environment variables."""

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    data_provider: ProviderName = ProviderName.AUTO
    api_football_key: SecretStr | None = None
    api_football_base_url: str = "https://v3.football.api-sports.io"
    api_football_fixtures_refresh_seconds: float = Field(default=600, gt=0)

    poll_interval_seconds: float = Field(default=15, gt=0)
    night_poll_interval_seconds: float = Field(default=60, gt=0)
    night_start: time = time(2, 0)
    night_end: time = time(8, 0)
    timezone: str = "Europe/Berlin"

    mock_seed: int | None = None
    mock_speed: float = Field(default=4.0, gt=0)
    """How much faster than real time mock matches run (1.0 = real time)."""
    enable_dev_endpoints: bool = False
    """Allow `POST /api/dev/goal` (mock mode only). Off unless set explicitly."""

    show_team_logos: bool = True
    """Show club crests (hotlinked from the data provider). Switch off, or license
    them, as soon as the site shows ads or earns money."""
    show_league_logos: bool = True
    """Show league logos (hotlinked from the data provider, like the crests).
    Without one the match detail shows the flag."""

    def hotlinks_provider_images(self) -> bool:
        """True when the browser may load crests or league logos from the provider."""
        return self.show_team_logos or self.show_league_logos

    finished_visible_minutes: float = Field(default=15, ge=0)
    """How long a finished match stays in the bottom "Beendet" section."""
    cors_origins: str = ""
    """Comma-separated origins allowed to call the API from another domain,
    e.g. "https://lastgoals24.com,https://www.lastgoals24.com". Empty = same origin only."""
    recent_goals_limit: int = Field(default=10, ge=1, le=50)
    """How many entries (goals and red cards) the "Letzte Tore" box shows, after the
    league filter."""
    sse_replay_buffer: int = Field(default=200, ge=0)
    sse_ping_seconds: float = Field(default=20, gt=0)
    """Idle time after which the stream sends a `ping`. The browser reconnects after
    45 s without any message (`WATCHDOG_MS` in `frontend/js/sync.js`)."""
    frontend_dir: Path = PROJECT_ROOT / "frontend"

    stats_db_path: Path = PROJECT_ROOT / "data" / "stats.sqlite"
    """SQLite file with the anonymous daily visitor totals."""
    stats_token: SecretStr | None = None
    """Secret for `GET /api/stats`. Without one the endpoint does not exist (404)."""

    def resolved_provider(self) -> ProviderName:
        """Return the concrete provider to use, resolving `auto`.

        Raises:
            ValueError: if API-Football is requested explicitly but no key is set.
        """
        has_key = self.api_football_key is not None and bool(
            self.api_football_key.get_secret_value().strip()
        )
        if self.data_provider is ProviderName.AUTO:
            return ProviderName.API_FOOTBALL if has_key else ProviderName.MOCK
        if self.data_provider is ProviderName.API_FOOTBALL and not has_key:
            raise ValueError("DATA_PROVIDER=api_football requires API_FOOTBALL_KEY to be set")
        return self.data_provider

    def cors_origin_list(self) -> list[str]:
        """`cors_origins` split into a list, without blanks and trailing slashes."""
        return [o.strip().rstrip("/") for o in self.cors_origins.split(",") if o.strip()]


@lru_cache
def get_settings() -> Settings:
    """Return the process-wide settings instance (cached)."""
    return Settings()
