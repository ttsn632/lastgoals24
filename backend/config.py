"""Application settings, read from environment variables (or a local `.env` file).

All settings have safe defaults, so the app starts without any configuration in
mock mode. See `.env.example` for the full list.
"""

from __future__ import annotations

from datetime import time
from enum import StrEnum
from functools import lru_cache
from pathlib import Path

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from backend.stats import IpNetwork, parse_networks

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
    goal_teaser_seconds: float = Field(default=6, ge=0, le=12)
    """How long the live list shows "Großchance" before a new goal appears. 0 = off.
    At most 12, so that a teaser is over before the next poll after 15 s.
    Bet slips do not wait for it."""
    recent_goals_limit: int = Field(default=10, ge=1, le=50)
    """How many entries (goals and red cards) the "Letzte Tore" box shows, after the
    league filter."""
    sse_replay_buffer: int = Field(default=200, ge=0)
    sse_ping_seconds: float = Field(default=20, gt=0)
    """Idle time after which the stream sends a `ping`. The browser reconnects after
    45 s without any message (`WATCHDOG_MS` in `frontend/js/sync.js`)."""
    frontend_dir: Path = PROJECT_ROOT / "frontend"

    stats_db_path: Path = PROJECT_ROOT / "data" / "stats.sqlite"
    """SQLite file with the daily visitor totals and the visitor hashes of the last 7 days."""
    stats_secret: SecretStr | None = None
    """Secret the daily keys of the visitor hashes are derived from. Without one a random
    secret is used until the server stops, so visitors count again as new after a restart."""
    stats_exclude_ips: str = ""
    """Comma-separated IP addresses and networks (CIDR) whose visits are not counted,
    e.g. "203.0.113.7,2001:db8:1:2::/64"."""
    stats_token: SecretStr | None = None
    """Secret for `GET /api/stats`. Without one the endpoint does not exist (404)."""

    site_url: str = "https://lastgoals24.com"
    """Public address of the site, in the canonical links and sitemaps of the match pages."""
    seo_db_path: Path = PROJECT_ROOT / "data" / "pages.sqlite"
    """SQLite file with every match that has a page. Not used in mock mode."""
    anthropic_model_report: str = "claude-haiku-5-5"
    """Writes the match reports in every language. Without `anthropic_api_key` there are none."""
    report_daily_limit: int = Field(default=2000, ge=0)
    """German match reports per day; the rest follows on the next days, top leagues first."""
    report_daily_limit_other_languages: int = Field(default=300, ge=0)
    """Likewise for every other language, for each of them on its own."""

    enable_accounts: bool = False
    """API for the Lastgoals24 app: accounts, own bet slips and the assistant
    (`backend/accounts`, below `/api/app`). The website stays the same either way.
    While off, none of that code is loaded and its endpoints do not exist."""
    database_path: Path = PROJECT_ROOT / "data" / "app.sqlite"
    public_base_url: str = "http://localhost:8000"
    """Address of the site, for the links in login mails."""
    app_apple_team_id: str = ""
    """Apple team id, so that login links open the iOS app. Empty = they open the browser."""
    app_android_cert_sha256: str = ""
    """SHA-256 fingerprints of the Android signing certificates, comma-separated, likewise."""
    session_days: int = Field(default=60, ge=1)
    client_ip_header: str = ""
    """Header a trusted proxy sets to the visitor's address, e.g. "CF-Connecting-IP".
    Empty = address of the connection. Only used to rate-limit login mails."""
    smtp_host: str = ""
    """Mail server for login links. Empty = links are only written to the server log."""
    smtp_port: int = 587
    """465 = TLS from the start, any other port = STARTTLS."""
    smtp_user: str = ""
    smtp_pass: SecretStr = SecretStr("")
    smtp_from: str = ""
    anthropic_api_key: SecretStr = SecretStr("")
    """Writes match reports and, with `enable_accounts`, reads slips and answers the chat.
    Empty = all of them are switched off."""
    anthropic_model_vision: str = "claude-sonnet-5-5"
    anthropic_model_chat: str = "claude-haiku-5-5"
    anthropic_model_bets: str = "claude-haiku-5-5"
    """Turns the text of a bet into a rule, once per bet, so that it is settled by itself."""
    bet_daily_limit: int = Field(default=100, ge=0)
    """Bet texts read per user and day, the rest follows on the next days. 0 = none."""
    chat_daily_limit: int = Field(default=30, ge=0)
    """Chat messages per user and day."""
    scan_daily_limit: int = Field(default=15, ge=0)
    """Slips read per user and day, from photos and betting accounts together."""

    @field_validator("stats_exclude_ips")
    @classmethod
    def _check_networks(cls, value: str) -> str:
        parse_networks(value)
        return value

    def stats_excluded_networks(self) -> tuple[IpNetwork, ...]:
        """`stats_exclude_ips` as networks."""
        return parse_networks(self.stats_exclude_ips)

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

    def site_url_base(self) -> str:
        """`site_url` without a trailing slash."""
        return self.site_url.strip().rstrip("/")

    def cors_origin_list(self) -> list[str]:
        """`cors_origins` split into a list, without blanks and trailing slashes."""
        return [o.strip().rstrip("/") for o in self.cors_origins.split(",") if o.strip()]


@lru_cache
def get_settings() -> Settings:
    """Return the process-wide settings instance (cached)."""
    return Settings()
