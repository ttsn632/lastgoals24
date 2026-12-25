"""Anonymous visitor counting: no cookies, no browser identifier, no third party.

A visitor is recognised within one day by a keyed hash of IP address and user
agent. The key (salt) is random, lives in memory only and is thrown away with all
hashes when the day changes, so nobody can be recognised across days. Only daily
totals reach the disk, never an IP address, a user agent or a hash.

A server restart also loses the salt. Somebody who visits before and after a
restart is therefore counted twice on that day.
"""

from __future__ import annotations

import hashlib
import logging
import re
import secrets
import sqlite3
from collections.abc import Callable, Mapping
from contextlib import closing
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

from pydantic import BaseModel

logger = logging.getLogger("lastgoals24.stats")

DIRECT = "direkt"
"""Referrer entry for visits without a (foreign, valid) referring website."""
OTHER = "andere"
"""Referrer entry for everything beyond `MAX_REFERRERS_PER_DAY`."""
MAX_REFERRERS_PER_DAY = 200
"""The Referer header is free text from outside, so its variety must be bounded."""
MAX_VISITORS_PER_DAY = 1_000_000
"""Upper bound for the hashes kept in memory; further visitors are not counted."""

_BOT = re.compile(r"bot|crawler|spider|preview|curl|python", re.IGNORECASE)
_MOBILE = re.compile(r"mobi|android|iphone|ipad", re.IGNORECASE)
_DOMAIN = re.compile(r"(?:[a-z0-9_-]{1,63}\.)+[a-z][a-z0-9-]{1,62}")

_SCHEMA = """
CREATE TABLE IF NOT EXISTS daily (
    day TEXT PRIMARY KEY,
    visitors INTEGER NOT NULL DEFAULT 0,
    page_views INTEGER NOT NULL DEFAULT 0,
    mobile INTEGER NOT NULL DEFAULT 0,
    desktop INTEGER NOT NULL DEFAULT 0,
    live_peak INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS referrers (
    day TEXT NOT NULL,
    domain TEXT NOT NULL,
    visitors INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (day, domain)
);
"""


class DayStats(BaseModel):
    """Totals of one day. Devices and referrers count visitors, not page views."""

    day: date
    visitors: int = 0
    page_views: int = 0
    mobile: int = 0
    desktop: int = 0
    live_peak: int = 0
    """Most SSE connections open at the same time."""
    referrers: dict[str, int] = {}
    """Visitors per referring domain, most frequent first."""


class StatsResponse(BaseModel):
    """Result of `GET /api/stats`."""

    live_viewers: int
    days: list[DayStats]
    """The last 30 days including today, newest first."""


def is_bot(user_agent: str) -> bool:
    """True for obvious bots and scripts, and for clients that send no user agent."""
    return not user_agent.strip() or _BOT.search(user_agent) is not None


def client_ip(headers: Mapping[str, str], peer: str) -> str:
    """The visitor's address behind Cloudflare and/or a reverse proxy.

    The headers can be forged. That is fine here (and only here): the address is
    used for nothing but telling visitors apart.
    """
    forwarded = headers.get("x-forwarded-for", "").partition(",")[0]
    return headers.get("cf-connecting-ip", "").strip() or forwarded.strip() or peer


def referrer_domain(referrer: str, own_host: str) -> str:
    """Reduce a Referer header to its domain, or `DIRECT` if there is no usable one."""
    try:
        url = urlsplit(referrer)
        host = (url.hostname or "").removeprefix("www.")
        own = (urlsplit(f"//{own_host}").hostname or "").removeprefix("www.")
    except ValueError:
        return DIRECT
    if url.scheme not in ("http", "https") or host == own or len(host) > 253:
        return DIRECT
    return host if _DOMAIN.fullmatch(host) else DIRECT


class VisitorStats:
    """Counts visits and keeps the daily totals in a small SQLite file.

    The file is opened on first use. A database problem is logged and never
    affects the request that is being counted.
    """

    def __init__(
        self,
        path: Path,
        timezone: str,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._path = path
        self._timezone = ZoneInfo(timezone)
        self._clock = clock
        self._connection: sqlite3.Connection | None = None
        self._day: date | None = None
        self._salt = b""
        self._seen: set[bytes] = set()
        self._live_peak = 0

    def record_visit(
        self,
        *,
        ip: str,
        user_agent: str,
        referrer: str = "",
        own_host: str = "",
        page_view: bool = True,
    ) -> None:
        """Count a page load.

        With `page_view=False` (a data request, not the page itself) only the first
        request of a visitor on this day counts. That covers a separately hosted
        frontend and tabs left open overnight without counting page loads twice.
        """
        if is_bot(user_agent):
            return
        day = self._today()
        visitor = self._visitor_hash(ip, user_agent)
        is_new = visitor not in self._seen and len(self._seen) < MAX_VISITORS_PER_DAY
        if not is_new and not page_view:
            return
        if is_new:
            self._seen.add(visitor)
        mobile = is_new and _MOBILE.search(user_agent) is not None
        try:
            with self._open() as db:
                db.execute(
                    "INSERT INTO daily (day, visitors, page_views, mobile, desktop)"
                    " VALUES (?, ?, 1, ?, ?) ON CONFLICT (day) DO UPDATE SET"
                    " visitors = visitors + excluded.visitors,"
                    " page_views = page_views + 1,"
                    " mobile = mobile + excluded.mobile,"
                    " desktop = desktop + excluded.desktop",
                    (day.isoformat(), is_new, mobile, is_new and not mobile),
                )
                if is_new:
                    _add_referrer(db, day, referrer_domain(referrer, own_host))
        except (sqlite3.Error, OSError) as error:
            logger.warning("Visit not counted: %s", error)

    def record_live(self, viewers: int) -> None:
        """Remember the day's highest number of simultaneous viewers."""
        day = self._today()
        if viewers <= self._live_peak:
            return
        self._live_peak = viewers
        try:
            with self._open() as db:
                db.execute(
                    "INSERT INTO daily (day, live_peak) VALUES (?, ?) ON CONFLICT (day)"
                    " DO UPDATE SET live_peak = max(live_peak, excluded.live_peak)",
                    (day.isoformat(), viewers),
                )
        except (sqlite3.Error, OSError) as error:
            logger.warning("Live peak not saved: %s", error)

    def last_days(self, count: int = 30) -> list[DayStats]:
        """Totals of the last `count` days, newest first; days without visits are zero."""
        today = self._today()
        days = {day: DayStats(day=day) for day in (today - timedelta(days=n) for n in range(count))}
        first = min(days).isoformat()
        db = self._open()
        with closing(
            db.execute(
                "SELECT day, visitors, page_views, mobile, desktop, live_peak"
                " FROM daily WHERE day >= ?",
                (first,),
            )
        ) as rows:
            for raw_day, visitors, page_views, mobile, desktop, live_peak in rows:
                if (day := date.fromisoformat(raw_day)) in days:
                    days[day] = DayStats(
                        day=day,
                        visitors=visitors,
                        page_views=page_views,
                        mobile=mobile,
                        desktop=desktop,
                        live_peak=live_peak,
                    )
        with closing(
            db.execute(
                "SELECT day, domain, visitors FROM referrers WHERE day >= ?"
                " ORDER BY visitors DESC, domain",
                (first,),
            )
        ) as rows:
            for raw_day, domain, visitors in rows:
                if (day := date.fromisoformat(raw_day)) in days:
                    days[day].referrers[domain] = visitors
        return list(days.values())

    def close(self) -> None:
        """Close the database file."""
        if self._connection is not None:
            self._connection.close()
            self._connection = None

    def _today(self) -> date:
        """The current local day. On a new day the old salt and all hashes are dropped."""
        day = self._clock().astimezone(self._timezone).date()
        if day != self._day:
            self._day = day
            self._salt = secrets.token_bytes(32)
            self._seen = set()
            self._live_peak = 0
        return day

    def _visitor_hash(self, ip: str, user_agent: str) -> bytes:
        message = f"{ip}\0{user_agent}".encode()
        return hashlib.blake2b(message, key=self._salt, digest_size=16).digest()

    def _open(self) -> sqlite3.Connection:
        if self._connection is None:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            connection = sqlite3.connect(self._path, timeout=1)
            try:
                # WAL without a disk sync per commit keeps writes far below a
                # millisecond, so they can run right in the event loop.
                connection.execute("PRAGMA journal_mode = WAL")
                connection.execute("PRAGMA synchronous = NORMAL")
                connection.executescript(_SCHEMA)
            except sqlite3.Error:
                connection.close()
                raise
            self._connection = connection
        return self._connection


def _add_referrer(db: sqlite3.Connection, day: date, domain: str) -> None:
    """Count a visitor for a domain, or for `OTHER` once the day has too many domains."""
    known = {
        row[0] for row in db.execute("SELECT domain FROM referrers WHERE day = ?", (str(day),))
    }
    if domain not in known and domain != DIRECT and len(known) >= MAX_REFERRERS_PER_DAY:
        domain = OTHER
    db.execute(
        "INSERT INTO referrers (day, domain, visitors) VALUES (?, ?, 1)"
        " ON CONFLICT (day, domain) DO UPDATE SET visitors = visitors + 1",
        (str(day), domain),
    )
