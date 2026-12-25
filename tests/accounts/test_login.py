"""Flag, magic-link login, sessions, limits and account deletion."""

from __future__ import annotations

import sqlite3
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

import httpx
import pytest

from backend.accounts import mail
from backend.accounts.auth import SESSION_COOKIE, RateLimiter, normalize_email
from backend.config import Settings
from backend.main import create_app
from backend.providers import MockProvider
from tests.accounts.conftest import Site
from tests.conftest import KICKOFF

SLIP = {
    "stake_cents": 1000,
    "payout_cents": 1850,
    "tips": [{"home": "Arsenal", "away": "Chelsea", "market": "1x2", "selection": "1"}],
}


async def test_without_the_flag_nothing_of_it_exists(tmp_path: Path) -> None:
    settings = Settings(_env_file=None, database_path=tmp_path / "x" / "app.sqlite")
    app = create_app(settings, MockProvider(seed=1), start_poller=False)
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="https://test") as http:
        assert "accounts" not in (await http.get("/api/matches")).json()
        for path in ("/api/account", "/api/slips", "/api/chat", "/api/fixtures"):
            assert (await http.get(path)).status_code == 404
    assert not (tmp_path / "x").exists()


def test_without_the_flag_none_of_its_modules_are_loaded() -> None:
    code = (
        "import sys, backend.main;"
        "print([m for m in ('anthropic', 'PIL', 'backend.accounts') if m in sys.modules])"
    )
    run = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)
    assert run.stdout.strip() == "[]"


async def test_the_flag_is_announced_to_the_page(site: Site) -> None:
    async with site.visitor() as http:
        assert (await http.get("/api/matches")).json()["accounts"] is True


async def test_first_login_needs_18_and_sets_a_strict_cookie(site: Site) -> None:
    async with site.visitor() as http:
        assert (await http.get("/api/account")).json()["email"] is None
        sent = await http.post("/api/account/login-link", json={"email": " New@Example.com "})
        assert (sent.status_code, sent.content) == (202, b"null")
        token = site.links()[-1]
        assert (await http.post("/api/account/login", json={"token": token})).status_code == 409
        assert not http.cookies
        login = await http.post("/api/account/login", json={"token": token, "adult": True})
        assert login.json()["email"] == "new@example.com"
        cookie = login.headers["set-cookie"].lower()
        for flag in ("httponly", "secure", "samesite=lax", "path=/"):
            assert flag in cookie
        assert "domain" not in cookie
        assert (await http.get("/api/account")).json()["email"] == "new@example.com"

        # A link works once.
        again = await http.post("/api/account/login", json={"token": token, "adult": True})
        assert again.status_code == 400


async def test_later_logins_do_not_ask_for_the_age_again(site: Site) -> None:
    async with site.user():
        pass
    async with site.visitor() as http:
        await http.post("/api/account/login-link", json={"email": "a@example.com"})
        login = await http.post("/api/account/login", json={"token": site.links()[-1]})
        assert login.status_code == 200


async def test_links_and_sessions_expire(site: Site) -> None:
    async with site.user() as http:
        await http.post("/api/account/login-link", json={"email": "a@example.com"})
        site.clock.advance(minutes=21)
        late = await http.post("/api/account/login", json={"token": site.links()[-1]})
        assert late.status_code == 400
        assert (await http.get("/api/slips")).status_code == 200
        site.clock.advance(days=60)
        assert (await http.get("/api/slips")).status_code == 401


async def test_logout_ends_the_session_on_the_server(site: Site) -> None:
    async with site.user() as http:
        kept = {"Cookie": f"{SESSION_COOKIE}={http.cookies[SESSION_COOKIE]}"}
        assert (await http.post("/api/account/logout")).status_code == 204
        assert not http.cookies
    async with site.user("b@example.com") as http:
        # A copy of a live cookie works, a copy of the ended one does not.
        live = {"Cookie": f"{SESSION_COOKIE}={http.cookies[SESSION_COOKIE]}"}
    async with site.visitor() as http:
        assert (await http.get("/api/slips", headers=live)).status_code == 200
        assert (await http.get("/api/slips", headers=kept)).status_code == 401


async def test_everything_personal_needs_a_login(site: Site) -> None:
    async with site.visitor() as http:
        for method, path in [
            ("GET", "/api/slips"),
            ("POST", "/api/slips"),
            ("POST", "/api/slips/scan"),
            ("DELETE", "/api/slips/1"),
            ("PATCH", "/api/tips/1"),
            ("GET", "/api/fixtures?day=2026-12-25"),
            ("GET", "/api/chat"),
            ("POST", "/api/chat"),
            ("DELETE", "/api/chat"),
            ("DELETE", "/api/account"),
        ]:
            assert (await http.request(method, path)).status_code == 401, path


async def test_login_mails_are_limited_per_address_and_per_visitor(
    make_site: Callable[..., Site],
) -> None:
    site = make_site(client_ip_header="CF-Connecting-IP")

    async def ask(email: str, ip: str) -> int:
        response = await http.post(
            "/api/account/login-link", json={"email": email}, headers={"CF-Connecting-IP": ip}
        )
        return response.status_code

    async with site.visitor() as http:
        assert [await ask("a@example.com", f"10.0.0.{n}") for n in range(4)] == [202] * 3 + [429]
        many = [await ask(f"u{n}@example.com", "10.1.1.1") for n in range(11)]
        assert many == [202] * 10 + [429]
        assert await ask("other@example.com", "10.1.1.2") == 202


def test_rate_limiter_forgets(monkeypatch: pytest.MonkeyPatch) -> None:
    now = 0.0
    monkeypatch.setattr("backend.accounts.auth.time.monotonic", lambda: now)
    limiter = RateLimiter(1, 60)
    assert limiter.allow("a") and not limiter.allow("a") and limiter.allow("b")
    now = 61
    assert limiter.allow("a")
    assert list(limiter._hits) == ["a"]


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (" Max.Muster+x@Mail.Example.DE ", "max.muster+x@mail.example.de"),
        ("a@b", None),
        ("a b@example.com", None),
        ("a@example.com\nBcc: x@example.com", None),
        ("a@example.com,b@example.com", None),
        ("", None),
    ],
)
def test_addresses(text: str, expected: str | None) -> None:
    assert normalize_email(text) == expected


async def test_no_token_or_session_is_stored_in_clear(site: Site) -> None:
    async with site.user() as http:
        await http.post("/api/account/login-link", json={"email": "a@example.com"})
        dump = "\n".join(site.accounts.database._db.iterdump())
        assert "a@example.com" in dump
        assert site.links()[-1] not in dump
        assert http.cookies[SESSION_COOKIE] not in dump


async def test_deleting_the_account_removes_every_trace(site: Site) -> None:
    async with site.user("keep@example.com") as other, site.user("gone@example.com") as http:
        await other.post("/api/slips", json=SLIP)
        await http.post("/api/slips", json=SLIP | {"name": "Geheimer Schein"})
        site.claude.says({"text": "Hallo Unikat", "slip_ids": [], "note": None})
        assert (await http.post("/api/chat", json={"text": "Frage?"})).status_code == 200
        await http.post("/api/account/login-link", json={"email": "gone@example.com"})

        assert (await http.delete("/api/account")).status_code == 204
        assert (await http.get("/api/account")).json()["email"] is None
        assert len((await other.get("/api/slips")).json()) == 1

        path = Path(site.accounts.settings.database_path)
        files = b"".join(file.read_bytes() for file in path.parent.glob("app.sqlite*"))
        for trace in (b"gone@example.com", b"Geheimer Schein", b"Hallo Unikat"):
            assert trace not in files
        with sqlite3.connect(path) as db:
            tables = ("users", "sessions", "slips", "tips")
            counts = {t: db.execute(f"SELECT count(*) FROM {t}").fetchone()[0] for t in tables}
            rest = [
                db.execute(f"SELECT count(*) FROM {t}").fetchone()[0]
                for t in ("messages", "usage", "login_tokens")
            ]
        assert counts == {"users": 1, "sessions": 1, "slips": 1, "tips": 1}
        assert rest == [0, 0, 0]


async def test_mail_goes_out_by_smtp_with_starttls(
    make_site: Callable[..., Site],
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    calls: list[object] = []

    class Server:
        def __init__(self, host: str, port: int, timeout: float) -> None:
            calls.append((host, port))

        def __enter__(self) -> Server:
            return self

        def __exit__(self, *_: object) -> None: ...

        def starttls(self, context: object) -> None:
            calls.append("starttls")

        def login(self, user: str, password: str) -> None:
            calls.append((user, password))

        def send_message(self, message: object) -> None:
            calls.append(message)

    monkeypatch.setattr(mail.smtplib, "SMTP", Server)
    site = make_site(
        smtp_host="mail.example", smtp_user="u", smtp_pass="p", smtp_from="x@lastgoals24.com"
    )
    async with site.visitor() as http:
        sent = await http.post("/api/account/login-link", json={"email": "a@example.com"})
    assert sent.status_code == 202
    assert calls[:3] == [("mail.example", 587), "starttls", ("u", "p")]
    message = calls[3]
    assert message["To"] == "a@example.com"  # type: ignore[index]
    assert "https://test/#login=" in message.get_content()  # type: ignore[attr-defined]
    assert "#login=" not in caplog.text  # with a mail server, links stay out of the log


async def test_a_broken_mail_server_is_reported(
    make_site: Callable[..., Site], monkeypatch: pytest.MonkeyPatch
) -> None:
    def refuse(*_: object, **__: object) -> None:
        raise ConnectionRefusedError

    monkeypatch.setattr(mail.smtplib, "SMTP", refuse)
    site = make_site(smtp_host="mail.example")
    async with site.visitor() as http:
        sent = await http.post("/api/account/login-link", json={"email": "a@example.com"})
    assert sent.status_code == 502


async def test_data_survives_a_restart(make_site: Callable[..., Site]) -> None:
    site = make_site()
    async with site.user() as http:
        tip = SLIP["tips"][0] | {"kickoff": KICKOFF.isoformat()}  # type: ignore[index]
        await http.post("/api/slips", json=SLIP | {"tips": [tip]})
        cookie = {"Cookie": f"{SESSION_COOKIE}={http.cookies[SESSION_COOKIE]}"}
    restarted = make_site()
    async with restarted.visitor() as http:
        [slip] = (await http.get("/api/slips", headers=cookie)).json()
        assert slip["tips"][0]["kickoff"] == "2026-12-25T14:30:00Z"
