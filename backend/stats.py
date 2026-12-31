"""Visitor counting without tracking cookies, browser identifiers or third parties.

A visitor is recognised by a keyed hash of IP address and user agent. The salt
changes every week (Monday, local time) and is derived from a secret that is never
written to the database. Each day has its own key derived from that salt, so the
stored hashes of one visitor on two days cannot be linked without the secret.

The database holds one hash per visitor, the one of the last day they came. It is
deleted after `HASH_DAYS` days. Daily totals stay. An IP address or a user agent
never reaches the disk.

Without a configured secret a random one is used until the server stops. Somebody
who visits before and after a restart is then counted twice.
"""

from __future__ import annotations

import hashlib
import hmac
import ipaddress
import logging
import re
import secrets
import sqlite3
from collections.abc import Callable, Iterable, Mapping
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
"""Upper bound for the hashes stored per day; further visitors are not counted."""
HASH_DAYS = 7
"""How many days, including today, the hash of a visitor is kept."""

IpNetwork = ipaddress.IPv4Network | ipaddress.IPv6Network

_BOT = re.compile(
    r"bot|crawler|spider|preview|externalhit|headless|curl|wget|python|go-http-client|okhttp|zgrab"
    r"|^whatsapp/",
    re.IGNORECASE,
)
_DOMAIN = re.compile(r"(?:[a-z0-9_-]{1,63}\.)+[a-z][a-z0-9-]{1,62}")

_SCHEMA = """
CREATE TABLE IF NOT EXISTS daily (
    day TEXT PRIMARY KEY,
    visitors INTEGER NOT NULL DEFAULT 0,
    page_views INTEGER NOT NULL DEFAULT 0,
    live_peak INTEGER NOT NULL DEFAULT 0,
    new_visitors INTEGER DEFAULT 0,
    returning_visitors INTEGER DEFAULT 0
);
CREATE TABLE IF NOT EXISTS referrers (
    day TEXT NOT NULL,
    domain TEXT NOT NULL,
    visitors INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (day, domain)
);
CREATE TABLE IF NOT EXISTS recent_visitors (
    hash BLOB PRIMARY KEY,
    day TEXT NOT NULL
) WITHOUT ROWID;
"""

_ADD_NEW_AND_RETURNING = """
BEGIN IMMEDIATE;
ALTER TABLE daily ADD COLUMN new_visitors INTEGER DEFAULT 0;
ALTER TABLE daily ADD COLUMN returning_visitors INTEGER DEFAULT 0;
UPDATE daily SET new_visitors = NULL, returning_visitors = NULL WHERE visitors > 0;
COMMIT;
"""
"""For files from before the split. Days already counted stay unknown (NULL), also the
day of the update: NULL + 1 is NULL."""


class DayStats(BaseModel):
    """Totals of one day. Referrers count visitors, not page views."""

    day: date
    visitors: int = 0
    new: int | None = 0
    """Visitors not seen before in the same week (Monday to Sunday). None for days
    counted before this was recorded."""
    returning: int | None = 0
    """Visitors already seen on an earlier day of the same week. None like `new`."""
    page_views: int = 0
    live_peak: int = 0
    """Most SSE connections open at the same time."""
    referrers: dict[str, int] = {}
    """Visitors per referring domain, most frequent first."""


class StatsResponse(BaseModel):
    """Result of `GET /api/stats`."""

    live_viewers: int
    unique_7d: int
    """Distinct visitors of the last 7 days including today."""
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


def parse_networks(raw: str) -> tuple[IpNetwork, ...]:
    """Read comma-separated IP addresses and networks (CIDR).

    Raises:
        ValueError: if an entry is neither.
    """
    return tuple(
        ipaddress.ip_network(entry.strip(), strict=False)
        for entry in raw.split(",")
        if entry.strip()
    )


def in_networks(ip: str, networks: Iterable[IpNetwork]) -> bool:
    """True if the address belongs to one of the networks."""
    address = _parse_ip(ip)
    return address is not None and any(address in network for network in networks)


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
        secret: str = "",
    ) -> None:
        self._path = path
        self._timezone = ZoneInfo(timezone)
        self._clock = clock
        self._connection: sqlite3.Connection | None = None
        self._secret = secret.encode() or secrets.token_bytes(32)
        self._day: date | None = None
        self._cleaned: date | None = None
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
        try:
            with self._open() as db:
                last_visit = self._last_visit(db, day, ip, user_agent)
                is_first_today = last_visit != day and _visitors_on(db, day) < MAX_VISITORS_PER_DAY
                if not is_first_today and not page_view:
                    return
                is_returning = (
                    is_first_today and last_visit is not None and _week(last_visit) == _week(day)
                )
                db.execute(
                    "INSERT INTO daily"
                    " (day, visitors, new_visitors, returning_visitors, page_views)"
                    " VALUES (?, ?, ?, ?, 1) ON CONFLICT (day) DO UPDATE SET"
                    " visitors = visitors + excluded.visitors,"
                    " new_visitors = new_visitors + excluded.new_visitors,"
                    " returning_visitors = returning_visitors + excluded.returning_visitors,"
                    " page_views = page_views + 1",
                    (
                        day.isoformat(),
                        is_first_today,
                        is_first_today and not is_returning,
                        is_returning,
                    ),
                )
                if is_first_today:
                    if last_visit is not None:
                        # One hash per visitor, so that counting them gives distinct visitors.
                        db.execute(
                            "DELETE FROM recent_visitors WHERE hash = ?",
                            (self._visitor_hash(last_visit, ip, user_agent),),
                        )
                    db.execute(
                        "INSERT INTO recent_visitors (hash, day) VALUES (?, ?)",
                        (self._visitor_hash(day, ip, user_agent), day.isoformat()),
                    )
                    _add_referrer(db, day, referrer_domain(referrer, own_host))
        except (sqlite3.Error, OSError) as error:
            logger.warning("Visit not counted: %s", error)

    def record_live(self, viewers: int) -> None:
        """Remember the day's highest number of simultaneous viewers."""
        day = self._today()
        if viewers <= self._live_peak:
            return
        try:
            with self._open() as db:
                db.execute(
                    "INSERT INTO daily (day, live_peak) VALUES (?, ?) ON CONFLICT (day)"
                    " DO UPDATE SET live_peak = max(live_peak, excluded.live_peak)",
                    (day.isoformat(), viewers),
                )
        except (sqlite3.Error, OSError) as error:
            logger.warning("Live peak not saved: %s", error)
            return
        self._live_peak = viewers

    def delete_expired_hashes(self) -> None:
        """Delete the hashes older than `HASH_DAYS` days.

        Meant to be called all the time by a timer; it does something once a day.
        """
        day = self._today()
        if day == self._cleaned:
            return
        try:
            db = self._open()
            with db:
                db.execute("DELETE FROM recent_visitors WHERE day < ?", (_first_hash_day(day),))
            # The write-ahead log may still contain the deleted rows.
            db.execute("PRAGMA wal_checkpoint(TRUNCATE)").close()
        except (sqlite3.Error, OSError) as error:
            logger.warning("Old visitor hashes not deleted: %s", error)
            return
        self._cleaned = day

    def unique_visitors(self) -> int:
        """Distinct visitors of the last `HASH_DAYS` days including today."""
        [count] = (
            self._open()
            .execute(
                "SELECT count(*) FROM recent_visitors WHERE day >= ?",
                (_first_hash_day(self._today()),),
            )
            .fetchone()
        )
        return int(count)

    def last_days(self, count: int = 30) -> list[DayStats]:
        """Totals of the last `count` days, newest first; days without visits are zero."""
        today = self._today()
        days = {day: DayStats(day=day) for day in (today - timedelta(days=n) for n in range(count))}
        first = min(days).isoformat()
        db = self._open()
        with closing(
            db.execute(
                "SELECT day, visitors, new_visitors, returning_visitors, page_views, live_peak"
                " FROM daily WHERE day >= ?",
                (first,),
            )
        ) as rows:
            for raw_day, visitors, new, returning, page_views, live_peak in rows:
                if (day := date.fromisoformat(raw_day)) in days:
                    days[day] = DayStats(
                        day=day,
                        visitors=visitors,
                        new=new,
                        returning=returning,
                        page_views=page_views,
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
        """The current local day. A new day starts with a live peak of zero."""
        day = self._clock().astimezone(self._timezone).date()
        if day != self._day:
            self._day = day
            self._live_peak = 0
        return day

    def _last_visit(
        self, db: sqlite3.Connection, today: date, ip: str, user_agent: str
    ) -> date | None:
        """The last day this visitor came, if their hash is still stored."""
        for age in range(HASH_DAYS):
            day = today - timedelta(days=age)
            visitor = self._visitor_hash(day, ip, user_agent)
            if db.execute("SELECT 1 FROM recent_visitors WHERE hash = ?", (visitor,)).fetchone():
                return day
        return None

    def _week_salt(self, day: date) -> bytes:
        """The salt of the week the day belongs to. Exists in memory only."""
        year, week = _week(day)
        return hmac.digest(self._secret, f"{year}-W{week:02}".encode(), "sha256")

    def _visitor_hash(self, day: date, ip: str, user_agent: str) -> bytes:
        """What is stored for a visitor on a day; a different value every day."""
        key = hmac.digest(self._week_salt(day), day.isoformat().encode(), "sha256")
        message = f"{_household(ip)}\0{user_agent}".encode()
        return hashlib.blake2b(message, key=key, digest_size=16).digest()

    def _open(self) -> sqlite3.Connection:
        if self._connection is None:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            connection = sqlite3.connect(self._path, timeout=1)
            try:
                # WAL without a disk sync per commit keeps writes far below a
                # millisecond, so they can run right in the event loop.
                connection.execute("PRAGMA journal_mode = WAL")
                connection.execute("PRAGMA synchronous = NORMAL")
                # Overwrite deleted hashes instead of only marking their space as free.
                connection.execute("PRAGMA secure_delete = ON").close()
                connection.executescript(_SCHEMA)
                columns = {row[1] for row in connection.execute("PRAGMA table_info(daily)")}
                if "new_visitors" not in columns:
                    connection.executescript(_ADD_NEW_AND_RETURNING)
            except sqlite3.Error:
                connection.close()
                raise
            self._connection = connection
        return self._connection


def _week(day: date) -> tuple[int, int]:
    """ISO year and week; weeks start on Monday."""
    year, week, _ = day.isocalendar()
    return year, week


def _first_hash_day(today: date) -> str:
    return (today - timedelta(days=HASH_DAYS - 1)).isoformat()


def _parse_ip(ip: str) -> ipaddress.IPv4Address | ipaddress.IPv6Address | None:
    """The address, with IPv4 in IPv6 notation (::ffff:192.0.2.1) as IPv4."""
    try:
        address = ipaddress.ip_address(ip)
    except ValueError:
        return None
    return getattr(address, "ipv4_mapped", None) or address


def _household(ip: str) -> str:
    """An IPv6 address reduced to its /64 network, anything else unchanged.

    Devices change the second half of their IPv6 address about once a day, which would
    make every returning visitor look new. The first half is what IPv4 shows as well:
    the connection.
    """
    address = _parse_ip(ip)
    if isinstance(address, ipaddress.IPv6Address):
        return str(ipaddress.ip_network((address.packed, 64), strict=False))
    return ip if address is None else str(address)


def _visitors_on(db: sqlite3.Connection, day: date) -> int:
    row = db.execute("SELECT visitors FROM daily WHERE day = ?", (str(day),)).fetchone()
    return int(row[0]) if row else 0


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
