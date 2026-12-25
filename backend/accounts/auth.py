"""Login by magic link, without passwords.

1. The visitor enters an address and gets a mail with `<site>/#login=<token>`. The
   token is in the fragment, so it never reaches a server log.
2. The page shows a button that posts the token. Opening the link alone does nothing,
   so mail scanners that follow links do not use it up.
3. A new account needs the 18+ confirmation. The session is a cookie; the database only
   holds hashes of tokens.
"""

from __future__ import annotations

import hashlib
import re
import secrets
import time
from collections import deque
from datetime import datetime, timedelta

from backend.accounts.database import Database, Row

LINK_MINUTES = 20
SESSION_COOKIE = "__Host-lg24_session"
"""The prefix makes browsers insist on Secure, Path=/ and no Domain."""

_EMAIL = re.compile(r"[a-z0-9.!#$%&'*+/=?^_`{|}~-]+@(?:[a-z0-9-]+\.)+[a-z][a-z0-9-]+")


class AgeNotConfirmed(Exception):
    """The link is fine, but a new account needs the 18+ confirmation first."""


def normalize_email(text: str) -> str | None:
    """Lower-case address, or None if it is not one."""
    email = text.strip().lower()
    return email if len(email) <= 254 and _EMAIL.fullmatch(email) else None


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def create_login_token(database: Database, email: str, now: datetime) -> str:
    """A fresh one-time token for the mail."""
    token = secrets.token_urlsafe(32)
    database.add_login_token(_hash(token), email, now, now + timedelta(minutes=LINK_MINUTES))
    return token


def log_in(
    database: Database, token: str, *, adult: bool, now: datetime, session_days: int
) -> str | None:
    """Exchange a login token for a session token. None if the link is used or expired.

    Raises:
        AgeNotConfirmed: for a new account without `adult`; the link stays valid.
    """
    email = database.login_email(_hash(token), now)
    if email is None:
        return None
    if not adult and database.user_by_email(email) is None:
        raise AgeNotConfirmed
    session = secrets.token_urlsafe(32)
    database.start_session(email, _hash(session), now, now + timedelta(days=session_days))
    return session


def session_user(database: Database, session: str | None, now: datetime) -> Row | None:
    """The user of a session cookie."""
    return database.session_user(_hash(session), now) if session else None


def log_out(database: Database, session: str | None) -> None:
    if session:
        database.end_session(_hash(session))


class RateLimiter:
    """At most `limit` hits per key within `seconds`. In memory, for one process."""

    def __init__(self, limit: int, seconds: float) -> None:
        self._limit = limit
        self._seconds = seconds
        self._hits: dict[str, deque[float]] = {}

    def allow(self, key: str) -> bool:
        now = time.monotonic()
        for other in [k for k, hits in self._hits.items() if hits[-1] <= now - self._seconds]:
            del self._hits[other]
        hits = self._hits.setdefault(key, deque())
        while hits and hits[0] <= now - self._seconds:
            hits.popleft()
        if len(hits) >= self._limit:
            return False
        hits.append(now)
        return True
