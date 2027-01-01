"""SQLite storage of the match pages. The only module of this package with SQL.

Every match the site ever showed stays here, with its events and all addresses its page
ever had. One connection, used from the event loop only, opened on first use.

A match without events or score is missing data (the daily list never carries events), so it does
not replace what is already known (see `lifecycle.with_last_known`).
"""

from __future__ import annotations

import json
import sqlite3
import zlib
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from itertools import count
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from backend.leagues import League
from backend.models import Match, MatchStatus, Phase
from backend.pages.lifecycle import (
    STALE_AFTER,
    has_data,
    has_kicked_off,
    has_score,
    is_indexable,
    next_check,
    wants_report,
    with_last_known,
)
from backend.pages.report_facts import facts_key
from backend.pages.slugs import match_slug
from backend.tv_rights import TvRights

SCHEMA_VERSION = 1
SCHEMA = """
CREATE TABLE matches (
    id TEXT PRIMARY KEY,
    slug TEXT NOT NULL,
    slug_base TEXT NOT NULL,
    league TEXT NOT NULL,
    top INTEGER NOT NULL,
    day TEXT NOT NULL,
    kickoff TEXT NOT NULL,
    status TEXT NOT NULL,
    home TEXT NOT NULL,
    away TEXT NOT NULL,
    score TEXT NOT NULL,
    visible INTEGER NOT NULL,
    updated_at TEXT NOT NULL,
    next_check TEXT,
    moved_from TEXT,
    report TEXT,
    report_key TEXT NOT NULL,
    report_due INTEGER NOT NULL,
    report_attempts INTEGER NOT NULL DEFAULT 0,
    state BLOB NOT NULL
);
CREATE INDEX matches_day ON matches (day, league);
CREATE INDEX matches_visible ON matches (day, updated_at) WHERE visible = 1;
CREATE INDEX matches_check ON matches (next_check) WHERE next_check IS NOT NULL;
CREATE INDEX matches_report ON matches (top, kickoff) WHERE report_due = 1;
CREATE TABLE urls (
    slug TEXT PRIMARY KEY,
    match_id TEXT NOT NULL REFERENCES matches
);
CREATE TABLE leagues (
    key TEXT PRIMARY KEY,
    data TEXT NOT NULL
);
CREATE TABLE report_days (
    day TEXT PRIMARY KEY,
    count INTEGER NOT NULL
);
"""

MAX_REPORT_ATTEMPTS = 3
MOVED_AT_LEAST = timedelta(hours=12)
"""A smaller change of the kickoff time is no new date, even across midnight."""

DATE_OPEN = "date_open"
"""In the column `status` instead of the match status while the date is not known."""

_HIDDEN_FIELDS = tuple(name for name, field in Match.model_fields.items() if field.exclude)

Row = dict[str, Any]


@dataclass(frozen=True)
class ArchivedMatch:
    """A match and what belongs to its page."""

    match: Match
    """Without the running minute, which changes too often to be stored."""
    league: League
    slug: str
    indexable: bool
    moved_from: datetime | None
    """The date it was first planned for, if it got a new one or lost it."""
    report: str | None


@dataclass(frozen=True)
class PageLink:
    """A page as other pages and the sitemap refer to it."""

    slug: str
    home: str
    away: str
    score: str
    """Empty while there is none."""


class Archive:
    """Matches by id and by address. Times are passed in.

    Args:
        path: The database file, or ":memory:".
        tv: Decides with the league which matches are listed before kickoff.
        simulated: The matches are invented (mock mode), so no page may be listed.
    """

    def __init__(
        self, path: Path | str, timezone: str, tv: TvRights, *, simulated: bool = False
    ) -> None:
        self._path = path
        self._tv = tv
        self._zone = ZoneInfo(timezone)
        self._simulated = simulated
        self._connection: sqlite3.Connection | None = None

    def close(self) -> None:
        if self._connection is not None:
            self._connection.close()
            self._connection = None

    # --- Matches ------------------------------------------------------------------

    def save(
        self,
        matches: Iterable[Match],
        leagues: Mapping[str, League],
        now: datetime,
        *,
        checked: bool = False,
    ) -> None:
        """Store new and changed matches; unchanged ones cost a read only.

        Args:
            checked: The matches are the answer to a recheck (see `lifecycle.next_check`).
        """
        with self._open() as db:
            saved_leagues: set[str] = set()
            for match in matches:
                league = leagues.get(match.league)
                if league is None:
                    continue
                if league.key not in saved_leagues:
                    saved_leagues.add(league.key)
                    db.execute(
                        "INSERT INTO leagues VALUES (?, ?) ON CONFLICT (key) DO UPDATE"
                        " SET data = excluded.data WHERE data <> excluded.data",
                        (league.key, league.model_dump_json()),
                    )
                self._save(db, match, league, now, checked=checked)

    def _save(
        self, db: sqlite3.Connection, match: Match, league: League, now: datetime, *, checked: bool
    ) -> None:
        match = match.model_copy(update={"minute": None, "added_time": None})
        row = self._one("SELECT * FROM matches WHERE id = ?", match.id)
        known = _decode(row["state"]) if row else None
        match = match.model_copy(update={"kicked_off": has_kicked_off(match)})
        if known:
            match = with_last_known(match, known)
        if known and _names_no_date(match):
            match = match.model_copy(
                update={
                    "kickoff": known.kickoff,
                    "kickoff_known": known.kickoff_known and match.kickoff_known,
                }
            )
        check = _iso(next_check(match, now, checked=checked))
        if row and match == known:
            if checked:
                db.execute("UPDATE matches SET next_check = ? WHERE id = ?", (check, match.id))
            return

        day = match.kickoff.astimezone(self._zone).date()
        base = match_slug(match.home.name, match.away.name, day)
        slug = row["slug"] if row and row["slug_base"] == base else self._claim(db, base, match.id)
        key = facts_key(match)
        same_facts = row is not None and row["report_key"] == key
        report = row["report"] if row and same_facts else None
        attempts = row["report_attempts"] if row and same_facts else 0
        moved_from = self._moved_from(row, known, match)
        values: Row = {
            "id": match.id,
            "slug": slug,
            "slug_base": base,
            "league": league.key,
            "top": league.top,
            "day": day.isoformat(),
            "kickoff": _iso(match.kickoff),
            "status": match.status.value if match.kickoff_known else DATE_OPEN,
            "home": match.home.name,
            "away": match.away.name,
            "score": f"{match.score.home}:{match.score.away}" if has_score(match) else "",
            "visible": not self._simulated
            and is_indexable(
                match, league, now, day=day, tv=self._tv, moved=moved_from is not None
            ),
            "updated_at": _iso(now),
            "next_check": check,
            "moved_from": moved_from,
            "report": report,
            "report_key": key,
            "report_due": wants_report(match) and report is None and attempts < MAX_REPORT_ATTEMPTS,
            "report_attempts": attempts,
            "state": _encode(match),
        }
        columns = ", ".join(values)
        places = ", ".join(f":{name}" for name in values)
        db.execute(f"INSERT OR REPLACE INTO matches ({columns}) VALUES ({places})", values)

    def _claim(self, db: sqlite3.Connection, base: str, match_id: str) -> str:
        """The first free address for a match: `base`, `base-2`, ..."""
        for number in count(1):
            slug = base if number == 1 else f"{base}-{number}"
            owner = self._one("SELECT match_id FROM urls WHERE slug = ?", slug)
            if owner is None:
                db.execute("INSERT INTO urls VALUES (?, ?)", (slug, match_id))
                return slug
            if owner["match_id"] == match_id:
                return slug
        raise AssertionError("unreachable")

    def _moved_from(self, row: Row | None, known: Match | None, match: Match) -> str | None:
        if row is None or known is None:
            return None
        first: str | None = row["moved_from"]
        if (
            first is None
            and known.phase is Phase.UPCOMING
            and not has_kicked_off(known)
            and known.kickoff_known
            and (not match.kickoff_known or abs(match.kickoff - known.kickoff) >= MOVED_AT_LEAST)
        ):
            first = _iso(known.kickoff)
        if first is None or not match.kickoff_known:
            return first
        old_day = datetime.fromisoformat(first).astimezone(self._zone).date()
        return first if old_day != match.kickoff.astimezone(self._zone).date() else None

    def find(self, address: str) -> ArchivedMatch | None:
        """The match for a current or former address, or for a match id."""
        url = self._one("SELECT match_id FROM urls WHERE slug = ?", address)
        row = self._one("SELECT * FROM matches WHERE id = ?", url["match_id"] if url else address)
        return self._archived(row) if row else None

    def known(self, match_ids: Iterable[str]) -> set[str]:
        """Those of the ids that are stored."""
        rows = self._all(
            "SELECT id FROM matches WHERE id IN (SELECT value FROM json_each(?))",
            json.dumps(list(match_ids)),
        )
        return {row["id"] for row in rows}

    def _archived(self, row: Row) -> ArchivedMatch:
        league = self._one("SELECT data FROM leagues WHERE key = ?", row["league"])
        assert league is not None, "saved together with the match"
        return ArchivedMatch(
            match=_decode(row["state"]),
            league=League.model_validate_json(league["data"]),
            slug=row["slug"],
            indexable=bool(row["visible"]),
            moved_from=datetime.fromisoformat(row["moved_from"]) if row["moved_from"] else None,
            report=row["report"],
        )

    def same_day(self, entry: ArchivedMatch, limit: int = 12) -> list[PageLink]:
        """Other listed matches of the same league and day, none while the date is open."""
        if not entry.match.kickoff_known:
            return []
        day = entry.match.kickoff.astimezone(self._zone).date()
        rows = self._all(
            "SELECT slug, home, away, score FROM matches"
            " WHERE day = ? AND league = ? AND visible = 1 AND id <> ?"
            " AND status <> ?"
            " ORDER BY kickoff, id LIMIT ?",
            day.isoformat(),
            entry.league.key,
            entry.match.id,
            DATE_OPEN,
            limit,
        )
        return [PageLink(**row) for row in rows]

    # --- Rechecks -----------------------------------------------------------------

    def due(self, now: datetime, limit: int) -> list[str]:
        """Ids of the matches to ask the provider for, the longest due first."""
        rows = self._all(
            "SELECT id FROM matches WHERE next_check <= ? ORDER BY next_check LIMIT ?",
            _iso(now),
            limit,
        )
        return [row["id"] for row in rows]

    def defer(self, match_ids: Iterable[str], until: datetime) -> None:
        """Do not ask for these matches before `until`."""
        with self._open() as db:
            db.executemany(
                "UPDATE matches SET next_check = ? WHERE id = ?",
                [(_iso(until), match_id) for match_id in match_ids],
            )

    def not_found(self, match_ids: Iterable[str], now: datetime) -> None:
        """The provider had no answer for these matches: plan the next recheck."""
        with self._open() as db:
            for match_id in match_ids:
                row = self._one("SELECT state FROM matches WHERE id = ?", match_id)
                if row:
                    check = _iso(next_check(_decode(row["state"]), now, checked=True))
                    db.execute("UPDATE matches SET next_check = ? WHERE id = ?", (check, match_id))

    def scheduled_on(self, day: date) -> list[str]:
        """Ids of the matches known to be planned for a day."""
        rows = self._all(
            "SELECT id FROM matches WHERE day = ? AND status = ?",
            day.isoformat(),
            MatchStatus.SCHEDULED.value,
        )
        return [row["id"] for row in rows]

    def hide_stale(self, now: datetime) -> None:
        """Take matches off the search engines that should have started but never did."""
        rows = self._all(
            "SELECT id, state FROM matches WHERE visible = 1 AND kickoff < ?"
            " AND day >= ? AND status IN (?, ?)",
            _iso(now - STALE_AFTER),
            (now - 30 * STALE_AFTER).date().isoformat(),  # keeps the scan short
            MatchStatus.SCHEDULED.value,
            DATE_OPEN,
        )
        stale = [(row["id"],) for row in rows if not has_data(_decode(row["state"]))]
        with self._open() as db:
            db.executemany("UPDATE matches SET visible = 0 WHERE id = ?", stale)

    # --- Sitemap ------------------------------------------------------------------

    def listed_days(self) -> list[tuple[str, str]]:
        """(day, time of the last change) of every day with listed pages, newest first."""
        rows = self._all(
            "SELECT day, max(updated_at) AS changed FROM matches WHERE visible = 1"
            " GROUP BY day ORDER BY day DESC"
        )
        return [(row["day"], row["changed"]) for row in rows]

    def listed_pages(self, day: str) -> list[tuple[str, str]]:
        """(address, time of the last change) of every listed page of a day."""
        rows = self._all(
            "SELECT slug, updated_at FROM matches WHERE visible = 1 AND day = ? ORDER BY slug", day
        )
        return [(row["slug"], row["updated_at"]) for row in rows]

    # --- Reports ------------------------------------------------------------------

    def next_report(self, settled_since: datetime) -> ArchivedMatch | None:
        """The next match to write about: top leagues first, then the latest.

        Args:
            settled_since: Only matches that have not changed after this time.
        """
        row = self._one(
            "SELECT * FROM matches WHERE report_due = 1 AND updated_at <= ?"
            " ORDER BY top DESC, kickoff DESC LIMIT 1",
            _iso(settled_since),
        )
        return self._archived(row) if row else None

    def save_report(self, match: Match, text: str, now: datetime) -> None:
        """Keep a report, unless the match has changed since it was written."""
        with self._open() as db:
            db.execute(
                "UPDATE matches SET report = ?, report_due = 0, updated_at = ?"
                " WHERE id = ? AND report_key = ?",
                (text, _iso(now), match.id, facts_key(match)),
            )

    def report_failed(self, match: Match) -> None:
        """Count an unusable report; after a few the match goes without."""
        with self._open() as db:
            db.execute(
                "UPDATE matches SET report_attempts = report_attempts + 1,"
                " report_due = report_due AND report_attempts + 1 < ?"
                " WHERE id = ? AND report_key = ?",
                (MAX_REPORT_ATTEMPTS, match.id, facts_key(match)),
            )

    def reports_on(self, day: date) -> int:
        """Reports requested on a day, usable or not."""
        row = self._one("SELECT count FROM report_days WHERE day = ?", day.isoformat())
        return int(row["count"]) if row else 0

    def count_report(self, day: date) -> None:
        with self._open() as db:
            db.execute(
                "INSERT INTO report_days VALUES (?, 1)"
                " ON CONFLICT (day) DO UPDATE SET count = count + 1",
                (day.isoformat(),),
            )

    # --- Access -------------------------------------------------------------------

    def _one(self, sql: str, *params: object) -> Row | None:
        rows = self._all(sql, *params)
        return rows[0] if rows else None

    def _all(self, sql: str, *params: object) -> list[Row]:
        return self._open().execute(sql, params).fetchall()

    def _open(self) -> sqlite3.Connection:
        """The connection; `with` on it is one transaction."""
        if self._connection is None:
            if self._path != ":memory:":
                Path(self._path).parent.mkdir(parents=True, exist_ok=True)
            connection = sqlite3.connect(self._path, timeout=1)
            try:
                connection.row_factory = lambda cursor, row: {
                    column[0]: value for column, value in zip(cursor.description, row, strict=True)
                }
                connection.execute("PRAGMA journal_mode = WAL")
                connection.execute("PRAGMA synchronous = NORMAL")
                version = connection.execute("PRAGMA user_version").fetchone()["user_version"]
                if version == 0:
                    connection.executescript(
                        f"BEGIN; {SCHEMA} PRAGMA user_version = {SCHEMA_VERSION}; COMMIT;"
                    )
                elif version != SCHEMA_VERSION:
                    raise sqlite3.DatabaseError(
                        f"{self._path} has schema version {version}, expected {SCHEMA_VERSION}"
                    )
            except sqlite3.Error:
                connection.close()
                raise
            self._connection = connection
        return self._connection


def _names_no_date(match: Match) -> bool:
    """The kickoff the provider sends with such a match is no new date."""
    return not match.kickoff_known or match.status in (
        MatchStatus.POSTPONED,
        MatchStatus.CANCELLED,
    )


def _iso(moment: datetime | None) -> str | None:
    """UTC in one fixed format, so that text order is time order."""
    return moment.astimezone(UTC).isoformat(timespec="seconds") if moment else None


def _encode(match: Match) -> bytes:
    data = match.model_dump(mode="json")
    for name in _HIDDEN_FIELDS:  # not for browsers, but the archive needs them
        value = getattr(match, name)
        data[name] = value.model_dump(mode="json") if hasattr(value, "model_dump") else value
    return zlib.compress(json.dumps(data, ensure_ascii=False).encode())


def _decode(state: bytes) -> Match:
    return Match.model_validate_json(zlib.decompress(state))
