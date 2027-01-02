"""SQLite storage for accounts and slips. The only module with SQL.

One connection, used from the event loop only. Every statement touches a handful of
rows and takes well under a millisecond, so there is no thread pool and no ORM.

Personal data hangs on `users` with ON DELETE CASCADE: deleting the user deletes it all.
`fixtures` holds public match results only.
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterable, Iterator, Sequence
from contextlib import contextmanager
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

from backend.match_facts import MatchFacts
from backend.models import Match, MatchStatus, Phase, Score, Team

SCHEMA_VERSION = 5
SLIP_KEYS = """
CREATE TABLE slip_keys (
    user_id INTEGER NOT NULL REFERENCES users ON DELETE CASCADE,
    key TEXT NOT NULL,
    digest TEXT NOT NULL,
    slip_id INTEGER NOT NULL REFERENCES slips ON DELETE CASCADE,
    created_at TEXT NOT NULL,
    PRIMARY KEY (user_id, key)
);
CREATE INDEX slip_keys_slip ON slip_keys (slip_id);
"""
MATCH_FACTS = """
CREATE TABLE match_facts (
    fixture_id TEXT PRIMARY KEY REFERENCES fixtures ON DELETE CASCADE,
    tries INTEGER NOT NULL,
    next_try TEXT,
    facts TEXT
);
"""
"""What was loaded about a finished match for bets with a rule. From `next_try` on the provider
may be asked again if an open tip needs it; null means never."""
MAX_OLD_TEXT = 80
"""Longer bet texts were cut off before version 5, so those of this length may be incomplete."""
TIP_RULES = f"""
ALTER TABLE tips ADD COLUMN rule TEXT;
ALTER TABLE tips ADD COLUMN rule_tried INTEGER NOT NULL DEFAULT 0;
UPDATE tips SET rule_tried = 1 WHERE length(text) >= {MAX_OLD_TEXT}
    OR slip_id NOT IN (SELECT id FROM slips WHERE origin IN ('photo', 'account'));
{MATCH_FACTS}"""
"""Of the bets from before version 5, only those Claude had already seen are read: the ones
from a photo or an account import. Users typed in the others under the promise that nothing
is sent."""
SCHEMA = f"""
CREATE TABLE users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    email TEXT NOT NULL UNIQUE,
    created_at TEXT NOT NULL,
    adult_confirmed_at TEXT NOT NULL
);
CREATE TABLE login_tokens (
    token_hash TEXT PRIMARY KEY,
    email TEXT NOT NULL,
    expires_at TEXT NOT NULL
);
CREATE TABLE sessions (
    token_hash TEXT PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users ON DELETE CASCADE,
    expires_at TEXT NOT NULL
);
CREATE TABLE usage (
    user_id INTEGER NOT NULL REFERENCES users ON DELETE CASCADE,
    day TEXT NOT NULL,
    kind TEXT NOT NULL,
    count INTEGER NOT NULL,
    PRIMARY KEY (user_id, day, kind)
);
CREATE TABLE slips (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users ON DELETE CASCADE,
    created_at TEXT NOT NULL,
    name TEXT NOT NULL,
    bookmaker TEXT NOT NULL,
    origin TEXT NOT NULL,
    ticket TEXT NOT NULL,
    stake_cents INTEGER NOT NULL,
    payout_cents INTEGER NOT NULL
);
CREATE INDEX slips_user ON slips (user_id);
CREATE TABLE tips (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    slip_id INTEGER NOT NULL REFERENCES slips ON DELETE CASCADE,
    home TEXT NOT NULL,
    away TEXT NOT NULL,
    kickoff TEXT,
    kickoff_date TEXT,
    market TEXT NOT NULL,
    selection TEXT,
    line REAL,
    text TEXT NOT NULL,
    odds REAL,
    fixture_id TEXT,
    result TEXT,
    rule TEXT,
    rule_tried INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX tips_slip ON tips (slip_id);
CREATE INDEX tips_fixture ON tips (fixture_id);
CREATE TABLE messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users ON DELETE CASCADE,
    created_at TEXT NOT NULL,
    role TEXT NOT NULL,
    text TEXT NOT NULL,
    note TEXT NOT NULL,
    slip_ids TEXT NOT NULL
);
CREATE INDEX messages_user ON messages (user_id);
CREATE TABLE fixtures (
    id TEXT PRIMARY KEY,
    kickoff TEXT NOT NULL,
    final INTEGER NOT NULL,
    checked_at TEXT,
    state TEXT NOT NULL
);
{SLIP_KEYS}{MATCH_FACTS}"""
UPGRADES = {3: SLIP_KEYS, 4: TIP_RULES}
"""What to run on a database of an older version to get to the next one."""

KEY_LIFETIME = timedelta(hours=24)
"""How long a slip is found again by the key it was saved with."""

Row = dict[str, Any]


class Database:
    """Opens (and creates) the database file. Times are passed in, always UTC."""

    def __init__(self, path: Path | str) -> None:
        if path != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        self._db = sqlite3.connect(path, isolation_level=None)
        self._db.row_factory = lambda cursor, row: {
            column[0]: value for column, value in zip(cursor.description, row, strict=True)
        }
        self._db.execute("PRAGMA foreign_keys = ON")
        self._db.execute("PRAGMA journal_mode = WAL")
        self._db.execute("PRAGMA synchronous = NORMAL")
        self._db.execute("PRAGMA secure_delete = ON")  # deleted means gone from the file
        version = self._one("PRAGMA user_version")["user_version"]
        if version == 0:
            self._db.executescript(
                f"BEGIN; {SCHEMA} PRAGMA user_version = {SCHEMA_VERSION}; COMMIT;"
            )
        while version in UPGRADES:
            self._db.executescript(
                f"BEGIN; {UPGRADES[version]} PRAGMA user_version = {version + 1}; COMMIT;"
            )
            version += 1
        if version not in (0, SCHEMA_VERSION):
            raise RuntimeError(f"{path} has schema version {version}, expected {SCHEMA_VERSION}")

    def close(self) -> None:
        self._db.close()

    @contextmanager
    def _transaction(self) -> Iterator[None]:
        self._db.execute("BEGIN IMMEDIATE")
        try:
            yield
        except BaseException:
            self._db.execute("ROLLBACK")
            raise
        self._db.execute("COMMIT")

    def _all(self, sql: str, *values: Any) -> list[Row]:
        return self._db.execute(sql, values).fetchall()

    def _first(self, sql: str, *values: Any) -> Row | None:
        row: Row | None = self._db.execute(sql, values).fetchone()
        return row

    def _one(self, sql: str, *values: Any) -> Row:
        row = self._first(sql, *values)
        assert row is not None
        return row

    # --- Accounts ---------------------------------------------------------------

    def add_login_token(
        self, token_hash: str, email: str, now: datetime, expires: datetime
    ) -> None:
        """Store a login token; expired tokens and sessions are cleaned up on the way."""
        self._db.execute("DELETE FROM login_tokens WHERE expires_at <= ?", (_iso(now),))
        self._db.execute("DELETE FROM sessions WHERE expires_at <= ?", (_iso(now),))
        self._db.execute(
            "INSERT INTO login_tokens VALUES (?, ?, ?)", (token_hash, email, _iso(expires))
        )

    def login_email(self, token_hash: str, now: datetime) -> str | None:
        """The address a valid login token was sent to."""
        row = self._first(
            "SELECT email FROM login_tokens WHERE token_hash = ? AND expires_at > ?",
            token_hash,
            _iso(now),
        )
        return row["email"] if row else None

    def user_by_email(self, email: str) -> Row | None:
        return self._first("SELECT * FROM users WHERE email = ?", email)

    def start_session(
        self, email: str, session_hash: str, now: datetime, expires: datetime
    ) -> None:
        """Create the user if new, open a session and use up every login token of the address."""
        with self._transaction():
            self._db.execute(
                "INSERT INTO users (email, created_at, adult_confirmed_at) VALUES (?, ?, ?)"
                " ON CONFLICT (email) DO NOTHING",
                (email, _iso(now), _iso(now)),
            )
            self._db.execute(
                "INSERT INTO sessions SELECT ?, id, ? FROM users WHERE email = ?",
                (session_hash, _iso(expires), email),
            )
            self._db.execute("DELETE FROM login_tokens WHERE email = ?", (email,))

    def session_user(self, session_hash: str, now: datetime) -> Row | None:
        return self._first(
            "SELECT users.* FROM sessions JOIN users ON users.id = user_id"
            " WHERE token_hash = ? AND expires_at > ?",
            session_hash,
            _iso(now),
        )

    def end_session(self, session_hash: str) -> None:
        self._db.execute("DELETE FROM sessions WHERE token_hash = ?", (session_hash,))

    def delete_user(self, user_id: int) -> None:
        """Delete the account with everything that belongs to it."""
        with self._transaction():
            self._db.execute(
                "DELETE FROM login_tokens WHERE email = (SELECT email FROM users WHERE id = ?)",
                (user_id,),
            )
            self._db.execute("DELETE FROM users WHERE id = ?", (user_id,))
            self._drop_unused_fixtures()
        self._db.execute("PRAGMA wal_checkpoint(TRUNCATE)")  # no copy left in the journal

    def count_usage(self, user_id: int, day: str, kind: str, limit: int) -> bool:
        """Count one use. False (and not counted) if the daily limit is reached."""
        if self.usage(user_id, day, kind) >= limit:
            return False
        self._db.execute("DELETE FROM usage WHERE user_id = ? AND day < ?", (user_id, day))
        self._db.execute(
            "INSERT INTO usage VALUES (?, ?, ?, 1) ON CONFLICT DO UPDATE SET count = count + 1",
            (user_id, day, kind),
        )
        return True

    def refund_usage(self, user_id: int, day: str, kind: str) -> None:
        """Take back one use that did not reach Claude."""
        self._db.execute(
            "UPDATE usage SET count = count - 1 WHERE user_id = ? AND day = ? AND kind = ?",
            (user_id, day, kind),
        )

    def usage(self, user_id: int, day: str, kind: str) -> int:
        row = self._first(
            "SELECT count FROM usage WHERE user_id = ? AND day = ? AND kind = ?", user_id, day, kind
        )
        return row["count"] if row else 0

    # --- Slips ------------------------------------------------------------------

    def add_slip(
        self,
        user_id: int,
        slip: Row,
        tips: Sequence[Row],
        now: datetime,
        *,
        key: str | None = None,
        digest: str = "",
    ) -> int:
        """Store a slip, with the key it was sent with; keys that are too old are cleaned up."""
        with self._transaction():
            cursor = self._db.execute(
                "INSERT INTO slips"
                " (user_id, created_at, name, bookmaker, origin, ticket, stake_cents, payout_cents)"
                " VALUES (:user_id, :created_at, :name, :bookmaker, :origin, :ticket,"
                " :stake_cents, :payout_cents)",
                {**slip, "user_id": user_id, "created_at": _iso(now)},
            )
            slip_id = cursor.lastrowid
            assert slip_id is not None
            self._db.executemany(
                "INSERT INTO tips (slip_id, home, away, kickoff, kickoff_date, market, selection,"
                " line, text, odds, fixture_id) VALUES (:slip_id, :home, :away, :kickoff,"
                " :kickoff_date, :market, :selection, :line, :text, :odds, :fixture_id)",
                [
                    {
                        **tip,
                        "slip_id": slip_id,
                        "kickoff": _iso(tip["kickoff"]) if tip["kickoff"] else None,
                        "kickoff_date": tip["kickoff_date"].isoformat()
                        if tip["kickoff_date"]
                        else None,
                    }
                    for tip in tips
                ],
            )
            self._db.execute(
                "DELETE FROM slip_keys WHERE created_at <= ?", (_iso(now - KEY_LIFETIME),)
            )
            if key is not None:
                self._db.execute(
                    "INSERT INTO slip_keys (user_id, key, digest, slip_id, created_at)"
                    " VALUES (?, ?, ?, ?, ?)",
                    (user_id, key, digest, slip_id, _iso(now)),
                )
        return slip_id

    def slip_key(self, user_id: int, key: str, now: datetime) -> Row | None:
        """`slip_id` and `digest` of what was stored with a key lately."""
        return self._first(
            "SELECT slip_id, digest FROM slip_keys"
            " WHERE user_id = ? AND key = ? AND created_at > ?",
            user_id,
            key,
            _iso(now - KEY_LIFETIME),
        )

    def slips(self, user_id: int) -> list[Row]:
        """All slips of a user, newest first, each with its `tips`."""
        slips = self._all("SELECT * FROM slips WHERE user_id = ? ORDER BY id DESC", user_id)
        by_id: dict[int, Row] = {slip["id"]: slip | {"tips": []} for slip in slips}
        for tip in self._all(
            "SELECT tips.* FROM tips JOIN slips ON slips.id = slip_id"
            " WHERE user_id = ? ORDER BY tips.id",
            user_id,
        ):
            tip["kickoff"] = datetime.fromisoformat(tip["kickoff"]) if tip["kickoff"] else None
            day = tip["kickoff_date"]
            tip["kickoff_date"] = date.fromisoformat(day) if day else None
            by_id[tip["slip_id"]]["tips"].append(tip)
        for slip in by_id.values():
            slip["created_at"] = datetime.fromisoformat(slip["created_at"])
        return list(by_id.values())

    def slip_count(self, user_id: int) -> int:
        count: int = self._one("SELECT count(*) AS n FROM slips WHERE user_id = ?", user_id)["n"]
        return count

    def set_slip_labels(
        self, user_id: int, slip_id: int, *, name: str, bookmaker: str, ticket: str
    ) -> None:
        self._db.execute(
            "UPDATE slips SET name = ?, bookmaker = ?, ticket = ? WHERE id = ? AND user_id = ?",
            (name, bookmaker, ticket, slip_id, user_id),
        )

    def delete_slip(self, user_id: int, slip_id: int) -> bool:
        with self._transaction():
            cursor = self._db.execute(
                "DELETE FROM slips WHERE id = ? AND user_id = ?", (slip_id, user_id)
            )
            self._drop_unused_fixtures()
        return cursor.rowcount > 0

    def set_tip_fixture(self, user_id: int, tip_id: int, fixture_id: str) -> bool:
        with self._transaction():
            found = self._update_tip(user_id, tip_id, "fixture_id", fixture_id)
            self._drop_unused_fixtures()
        return found

    def set_tip_result(self, user_id: int, tip_id: int, result: str | None) -> bool:
        return self._update_tip(user_id, tip_id, "result", result)

    def _update_tip(self, user_id: int, tip_id: int, column: str, value: str | None) -> bool:
        cursor = self._db.execute(
            f"UPDATE tips SET {column} = ? WHERE id = ?"
            " AND slip_id IN (SELECT id FROM slips WHERE user_id = ?)",
            (value, tip_id, user_id),
        )
        return cursor.rowcount > 0

    # --- Rules of bets ------------------------------------------------------------

    def unread_bets(self, day: str, kind: str, limit: int, count: int) -> list[Row]:
        """Open `other` tips whose text Claude has not read yet, newest first, without those
        of users who reached their daily limit (see `count_usage`)."""
        return self._all(
            "SELECT tips.id, home, away, text, user_id FROM tips JOIN slips ON slips.id = slip_id"
            " WHERE market = 'other' AND rule_tried = 0 AND result IS NULL"
            " AND coalesce((SELECT usage.count FROM usage WHERE usage.user_id = slips.user_id"
            " AND day = ? AND kind = ?), 0) < ? ORDER BY tips.id DESC LIMIT ?",
            day,
            kind,
            limit,
            count,
        )

    def set_rule(self, tip_id: int, rule: str | None) -> None:
        """Keep what came of reading a bet; None if it cannot be settled by a rule."""
        self._db.execute("UPDATE tips SET rule = ?, rule_tried = 1 WHERE id = ?", (rule, tip_id))

    # --- Chat -------------------------------------------------------------------

    def add_message(
        self,
        user_id: int,
        now: datetime,
        *,
        role: str,
        text: str,
        note: str = "",
        slip_ids: Sequence[int] = (),
        keep: int,
    ) -> None:
        """Append to the user's chat and forget all but the newest `keep` messages."""
        self._db.execute(
            "INSERT INTO messages (user_id, created_at, role, text, note, slip_ids)"
            " VALUES (?, ?, ?, ?, ?, ?)",
            (user_id, _iso(now), role, text, note, json.dumps(list(slip_ids))),
        )
        self._db.execute(
            "DELETE FROM messages WHERE user_id = ? AND id NOT IN"
            " (SELECT id FROM messages WHERE user_id = ? ORDER BY id DESC LIMIT ?)",
            (user_id, user_id, keep),
        )

    def messages(self, user_id: int) -> list[Row]:
        """The user's chat, oldest first."""
        rows = self._all("SELECT * FROM messages WHERE user_id = ? ORDER BY id", user_id)
        return [row | {"slip_ids": json.loads(row["slip_ids"])} for row in rows]

    def clear_messages(self, user_id: int) -> None:
        self._db.execute("DELETE FROM messages WHERE user_id = ?", (user_id,))

    # --- Match results ------------------------------------------------------------

    def save_fixtures(self, matches: Iterable[Match], checked_at: datetime | None = None) -> None:
        """Remember match states. `checked_at` is set when the provider was asked for them."""
        rows = [
            (
                match.id,
                _iso(match.kickoff),
                match.phase is Phase.FINISHED,
                _iso(checked_at) if checked_at else None,
                _dump_match(match),
            )
            for match in matches
        ]
        with self._transaction():
            self._db.executemany(
                "INSERT INTO fixtures VALUES (?, ?, ?, ?, ?) ON CONFLICT (id) DO UPDATE SET"
                " kickoff = excluded.kickoff, final = excluded.final, state = excluded.state,"
                " checked_at = coalesce(excluded.checked_at, checked_at)"
                " WHERE excluded.state != state OR excluded.checked_at IS NOT NULL",
                rows,
            )

    def mark_checked(self, fixture_ids: Iterable[str], now: datetime) -> None:
        self._db.executemany(
            "UPDATE fixtures SET checked_at = ? WHERE id = ?",
            [(_iso(now), fixture_id) for fixture_id in fixture_ids],
        )

    def fixtures(self, fixture_ids: Iterable[str]) -> dict[str, Match]:
        ids = list(dict.fromkeys(fixture_ids))
        found: dict[str, Match] = {}
        for start in range(0, len(ids), 500):
            chunk = ids[start : start + 500]
            marks = ",".join("?" * len(chunk))
            for row in self._all(f"SELECT state FROM fixtures WHERE id IN ({marks})", *chunk):
                match = _load_match(row["state"])
                found[match.id] = match
        return found

    def tracked_fixtures(self, since: datetime) -> list[tuple[Match, datetime | None]]:
        """Fixtures of tips that may still change, and when the provider was asked for them.

        Those are the ones without a final result, and any with a kickoff after `since`,
        because a result is sometimes corrected shortly after the final whistle.
        """
        return [
            (
                _load_match(row["state"]),
                datetime.fromisoformat(row["checked_at"]) if row["checked_at"] else None,
            )
            for row in self._all(
                "SELECT state, checked_at FROM fixtures WHERE (final = 0 OR kickoff > ?)"
                " AND id IN (SELECT fixture_id FROM tips)",
                _iso(since),
            )
        ]

    # --- Facts of finished matches ------------------------------------------------

    def fixtures_with_rules(self) -> list[Row]:
        """Finished matches the provider may have to be asked about: `match`, their open
        `tips` (`rule`, `home`, `away`), `tries` (None if nothing is planned yet) and `next_try`."""
        found: dict[str, Row] = {}
        for row in self._all(
            "SELECT DISTINCT fixtures.id, state, rule, home, away, tries, next_try FROM fixtures"
            " JOIN tips ON tips.fixture_id = fixtures.id"
            " LEFT JOIN match_facts ON match_facts.fixture_id = fixtures.id"
            " WHERE final = 1 AND rule IS NOT NULL AND result IS NULL"
            " AND (tries IS NULL OR next_try IS NOT NULL)"
        ):
            entry = found.get(row["id"])
            if entry is None:
                due = row["next_try"]
                entry = found[row["id"]] = {
                    "match": _load_match(row["state"]),
                    "tips": [],
                    "tries": row["tries"],
                    "next_try": datetime.fromisoformat(due) if due else None,
                }
            entry["tips"].append({name: row[name] for name in ("rule", "home", "away")})
        return list(found.values())

    def plan_facts(self, fixture_id: str, tries: int, next_try: datetime | None) -> None:
        """Remember how often the provider was asked and when to ask again (None: never)."""
        self._db.execute(
            "INSERT INTO match_facts (fixture_id, tries, next_try) VALUES (?, ?, ?)"
            " ON CONFLICT DO UPDATE SET tries = excluded.tries, next_try = excluded.next_try",
            (fixture_id, tries, _iso(next_try) if next_try else None),
        )

    def save_facts(self, fixture_id: str, facts: MatchFacts) -> None:
        """Store facts of a match `plan_facts` knows."""
        self._db.execute(
            "UPDATE match_facts SET facts = ? WHERE fixture_id = ?",
            (facts.model_dump_json(), fixture_id),
        )

    def match_facts(self, fixture_ids: Iterable[str]) -> dict[str, tuple[MatchFacts | None, bool]]:
        """(facts or None, whether the provider may be asked again) by match id."""
        ids = list(dict.fromkeys(fixture_ids))
        found: dict[str, tuple[MatchFacts | None, bool]] = {}
        for start in range(0, len(ids), 500):
            chunk = ids[start : start + 500]
            marks = ",".join("?" * len(chunk))
            for row in self._all(
                f"SELECT * FROM match_facts WHERE fixture_id IN ({marks})", *chunk
            ):
                facts = MatchFacts.model_validate_json(row["facts"]) if row["facts"] else None
                found[row["fixture_id"]] = (facts, row["next_try"] is not None)
        return found

    def _drop_unused_fixtures(self) -> None:
        self._db.execute(
            "DELETE FROM fixtures WHERE id NOT IN"
            " (SELECT fixture_id FROM tips WHERE fixture_id IS NOT NULL)"
        )


def _iso(moment: datetime) -> str:
    """Fixed-width UTC text, so that times compare as text."""
    return moment.astimezone(UTC).isoformat(timespec="microseconds")


def _dump_match(match: Match) -> str:
    """What slips need of a match: teams, time, status and scores, no events."""
    return json.dumps(
        {
            "id": match.id,
            "league": match.league,
            "kickoff": _iso(match.kickoff),
            "status": match.status,
            "minute": match.minute,
            "added_time": match.added_time,
            "teams": [match.home.name, match.away.name],
            "score": [match.score.home, match.score.away],
            "fulltime": [match.fulltime_score.home, match.fulltime_score.away]
            if match.fulltime_score
            else None,
            "halftime": [match.halftime_score.home, match.halftime_score.away]
            if match.halftime_score
            else None,
            "score_counts": match.score_counts,
        }
    )


def _load_match(state: str) -> Match:
    data = json.loads(state)
    home, away = data["teams"]
    full = data["fulltime"]
    half = data.get("halftime")  # missing in states stored before version 5
    return Match(
        id=data["id"],
        league=data["league"],
        kickoff=datetime.fromisoformat(data["kickoff"]),
        status=MatchStatus(data["status"]),
        minute=data["minute"],
        added_time=data["added_time"],
        home=Team(name=home),
        away=Team(name=away),
        score=Score(home=data["score"][0], away=data["score"][1]),
        halftime_score=Score(home=half[0], away=half[1]) if half else None,
        fulltime_score=Score(home=full[0], away=full[1]) if full else None,
        score_counts=data["score_counts"],
    )
