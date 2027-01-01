"""Visitor counting: hashing, bots, persistence and the protected endpoint."""

from __future__ import annotations

import hashlib
import sqlite3
from contextlib import closing
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import ValidationError

from backend import stats as stats_module
from backend.config import Settings
from backend.main import INTERN_COOKIE, create_app
from backend.providers import MockProvider
from backend.stats import DIRECT, OTHER, VisitorStats, client_ip, is_bot, referrer_domain
from tests.conftest import NOW

DESKTOP = "Mozilla/5.0 (X11; Linux x86_64; rv:140.0) Gecko/20100101 Firefox/140.0"
PHONE = "Mozilla/5.0 (iPhone; CPU iPhone OS 19_0 like Mac OS X) AppleWebKit/605.1 Mobile/15E148"
TOKEN = "geheim"


class Clock:
    def __init__(self, now: datetime = NOW) -> None:
        self.now = now

    def __call__(self) -> datetime:
        return self.now


def make_app(token: str | None = TOKEN, **values: Any) -> FastAPI:
    settings = Settings(_env_file=None, stats_token=token, **values)  # type: ignore[call-arg, arg-type]
    return create_app(settings, MockProvider(seed=1, clock=lambda: NOW), start_poller=False)


def browser(app: FastAPI, ip: str = "203.0.113.7", user_agent: str = DESKTOP) -> httpx.AsyncClient:
    return httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app, client=(ip, 1234)),
        base_url="http://test",
        headers={"User-Agent": user_agent},
    )


async def read_all(app: FastAPI) -> dict[str, Any]:
    async with browser(app) as http:
        response = await http.get("/api/stats", headers={"Authorization": f"Bearer {TOKEN}"})
    assert response.status_code == 200
    return response.json()  # type: ignore[no-any-return]


async def read_stats(app: FastAPI) -> dict[str, object]:
    data = await read_all(app)
    assert len(data["days"]) == 30
    return data["days"][0]  # type: ignore[no-any-return]


def visit(stats: VisitorStats, ip: str = "203.0.113.7", user_agent: str = DESKTOP) -> None:
    stats.record_visit(ip=ip, user_agent=user_agent)


def stored_hashes(path: Path) -> dict[bytes, str]:
    with closing(sqlite3.connect(path)) as db:
        return dict(db.execute("SELECT hash, day FROM recent_visitors"))


def test_new_and_returning_visitors(stats_db: Path) -> None:
    clock = Clock(datetime(2026, 12, 22, 12, 0, tzinfo=UTC))  # Tuesday
    stats = VisitorStats(stats_db, "Europe/Berlin", clock)
    visit(stats)
    visit(stats)
    visit(stats, ip="198.51.100.1")
    clock.now += timedelta(days=2)
    visit(stats)
    visit(stats)
    visit(stats, user_agent=PHONE)
    clock.now += timedelta(days=1)
    visit(stats)

    friday, thursday, _, tuesday = stats.last_days()[:4]
    assert (tuesday.visitors, tuesday.new, tuesday.returning, tuesday.page_views) == (2, 2, 0, 3)
    assert (thursday.visitors, thursday.new, thursday.returning) == (2, 1, 1)
    assert (friday.visitors, friday.new, friday.returning) == (1, 0, 1)
    assert stats.unique_visitors() == 3


def test_visitor_on_sunday_and_monday_is_returning(stats_db: Path) -> None:
    clock = Clock(datetime(2026, 12, 27, 22, 59, tzinfo=UTC))  # Sunday, 23:59 in Berlin
    stats = VisitorStats(stats_db, "Europe/Berlin", clock)
    visit(stats)
    clock.now += timedelta(minutes=1)
    visit(stats)
    monday, sunday = stats.last_days()[:2]
    assert (monday.day, monday.new, monday.returning) == (date(2026, 12, 28), 0, 1)
    assert (sunday.day, sunday.new, sunday.returning) == (date(2026, 12, 27), 1, 0)
    assert stats.unique_visitors() == 1


@pytest.mark.parametrize(("days_ago", "new", "returning"), [(1, 0, 1), (6, 0, 1), (7, 1, 0)])
@pytest.mark.parametrize("weekday", range(7))
def test_visitor_is_returning_within_seven_days(
    stats_db: Path, weekday: int, days_ago: int, new: int, returning: int
) -> None:
    clock = Clock(datetime(2026, 12, 21 + weekday, 12, 0, tzinfo=UTC))
    stats = VisitorStats(stats_db, "Europe/Berlin", clock)
    visit(stats)
    clock.now += timedelta(days=days_ago)
    visit(stats)
    assert (stats.last_days()[0].new, stats.last_days()[0].returning) == (new, returning)
    assert stats.unique_visitors() == 1


def test_hashes_differ_every_day_and_only_the_latest_is_kept(stats_db: Path) -> None:
    clock = Clock()
    stats = VisitorStats(stats_db, "Europe/Berlin", clock)
    visit(stats)
    first = stored_hashes(stats_db)
    clock.now += timedelta(days=1)
    visit(stats)
    second = stored_hashes(stats_db)
    assert list(first.values()) == ["2026-12-25"]
    assert list(second.values()) == ["2026-12-26"]
    assert first.keys().isdisjoint(second)


def test_hashes_are_deleted_after_seven_days(stats_db: Path) -> None:
    clock = Clock()
    stats = VisitorStats(stats_db, "Europe/Berlin", clock)
    visit(stats)
    [visitor_hash] = stored_hashes(stats_db)
    clock.now += timedelta(days=6)
    stats.delete_expired_hashes()
    assert len(stored_hashes(stats_db)) == stats.unique_visitors() == 1

    clock.now += timedelta(days=1)
    assert stats.unique_visitors() == 0  # even before the timer runs
    stats.delete_expired_hashes()
    assert stored_hashes(stats_db) == {}
    assert visitor_hash not in all_bytes(stats_db)
    assert stats.last_days()[7].visitors == 1  # the totals stay


def test_hashes_are_deleted_without_any_visitor(stats_db: Path) -> None:
    old = VisitorStats(stats_db, "Europe/Berlin", Clock(datetime.now(UTC) - timedelta(days=8)))
    visit(old)
    old.close()
    assert len(stored_hashes(stats_db)) == 1
    with TestClient(make_app()):  # runs the start-up code
        assert stored_hashes(stats_db) == {}


def test_visitor_with_changing_ipv6_address_is_recognised(stats_db: Path) -> None:
    clock = Clock()
    stats = VisitorStats(stats_db, "Europe/Berlin", clock)
    visit(stats, ip="2001:db8:1:2:aaaa::1")
    clock.now += timedelta(days=1)
    visit(stats, ip="2001:db8:1:2:bbbb::9")
    visit(stats, ip="2001:db8:1:3::1")
    assert (stats.last_days()[0].new, stats.last_days()[0].returning) == (1, 1)


def all_bytes(path: Path) -> bytes:
    """The database file together with its write-ahead log."""
    return b"".join(file.read_bytes() for file in sorted(path.parent.glob(f"{path.name}*")))


@pytest.mark.parametrize("secret", ["", "s3cret-from-env"])
def test_database_contains_no_personal_data(stats_db: Path, secret: str) -> None:
    stats = VisitorStats(stats_db, "Europe/Berlin", Clock(), secret=secret)
    stats.record_visit(
        ip="203.0.113.7", user_agent=PHONE, referrer="https://www.google.com/search?q=private"
    )
    day = date(2026, 12, 25)
    unkeyed = hashlib.blake2b(f"203.0.113.7\0{PHONE}".encode(), digest_size=16).digest()
    assert stats._visitor_hash(day, "203.0.113.7", PHONE) in stored_hashes(stats_db)
    for stored in (all_bytes(stats_db), stats.close() or all_bytes(stats_db)):
        for private in (b"203.0.113", b"iPhone", b"private", unkeyed):
            assert private not in stored
        for key in (stats._secret, stats._day_key(day)):
            assert key not in stored
            assert key.hex().encode() not in stored


def test_restart_with_a_secret_recognises_visitors(stats_db: Path) -> None:
    clock = Clock()
    for secret, visitors in (("s3cret", 1), ("s3cret", 1), ("", 2)):
        stats = VisitorStats(stats_db, "Europe/Berlin", clock, secret=secret)
        visit(stats)
        assert (stats.last_days()[0].visitors, stats.unique_visitors()) == (visitors, visitors)
        stats.close()


@pytest.mark.parametrize(("secret", "warnings"), [("", 1), ("  ", 1), ("s3cret", 0)])
def test_missing_secret_is_logged_once_at_the_start(
    secret: str, warnings: int, caplog: pytest.LogCaptureFixture
) -> None:
    with TestClient(make_app(stats_secret=secret)) as http:
        http.get("/", headers={"User-Agent": DESKTOP})
    messages = [record.getMessage() for record in caplog.records]
    assert sum("STATS_SECRET" in message for message in messages) == warnings
    assert "s3cret" not in caplog.text


def test_totals_survive_a_restart(stats_db: Path) -> None:
    before = VisitorStats(stats_db, "Europe/Berlin", Clock())
    before.record_visit(
        ip="203.0.113.7", user_agent=PHONE, referrer="https://www.google.com/search?q=secret"
    )
    before.record_live(5)
    before.close()

    after = VisitorStats(stats_db, "Europe/Berlin", Clock())
    after.record_live(2)
    after.record_visit(ip="198.51.100.1", user_agent=DESKTOP)
    today = after.last_days()[0]
    assert (today.visitors, today.page_views) == (2, 2)
    assert today.live_peak == 5
    assert today.referrers == {DIRECT: 1, "google.com": 1}


def test_older_database_keeps_its_totals_and_marks_the_split_as_unknown(stats_db: Path) -> None:
    stats_db.parent.mkdir(parents=True)
    with closing(sqlite3.connect(stats_db)) as db:
        db.executescript(
            "CREATE TABLE daily (day TEXT PRIMARY KEY, visitors INTEGER NOT NULL DEFAULT 0,"
            " page_views INTEGER NOT NULL DEFAULT 0, live_peak INTEGER NOT NULL DEFAULT 0);"
            "INSERT INTO daily VALUES ('2026-12-25', 200, 300, 9), ('2026-12-23', 0, 0, 1);"
        )
    clock = Clock()
    for _ in range(2):  # the second start finds the updated file
        stats = VisitorStats(stats_db, "Europe/Berlin", clock, secret="s3cret")
        visit(stats)
        today, _, idle = stats.last_days()[:3]
        assert (today.visitors, today.new, today.returning) == (201, None, None)
        assert (idle.new, idle.returning, idle.live_peak) == (0, 0, 1)
        stats.close()
    clock.now += timedelta(days=1)
    stats = VisitorStats(stats_db, "Europe/Berlin", clock, secret="s3cret")
    visit(stats)
    visit(stats, user_agent=PHONE)
    assert (stats.last_days()[0].new, stats.last_days()[0].returning) == (1, 1)


def test_number_of_stored_hashes_is_limited(
    stats_db: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(stats_module, "MAX_VISITORS_PER_DAY", 2)
    stats = VisitorStats(stats_db, "Europe/Berlin", Clock())
    for n in range(4):
        visit(stats, ip=f"10.0.0.{n}")
    assert len(stored_hashes(stats_db)) == 2
    assert (stats.last_days()[0].visitors, stats.last_days()[0].page_views) == (2, 4)


def test_live_peak_starts_again_every_day(stats_db: Path) -> None:
    clock = Clock()
    stats = VisitorStats(stats_db, "Europe/Berlin", clock)
    for viewers in (1, 4, 2):
        stats.record_live(viewers)
    clock.now += timedelta(days=1)
    stats.record_live(2)
    assert [day.live_peak for day in stats.last_days()[:3]] == [2, 4, 0]


def test_number_of_stored_referrers_is_limited(
    stats_db: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(stats_module, "MAX_REFERRERS_PER_DAY", 2)
    stats = VisitorStats(stats_db, "Europe/Berlin", Clock())
    for n in range(5):
        stats.record_visit(ip=f"10.0.0.{n}", user_agent=DESKTOP, referrer=f"https://spam{n}.com/")
    assert stats.last_days()[0].referrers == {OTHER: 3, "spam0.com": 1, "spam1.com": 1}


def test_failed_writes_are_made_up_for_later(stats_db: Path) -> None:
    stats = VisitorStats(stats_db, "Europe/Berlin", Clock())
    stats_db.parent.write_text("not a folder")
    stats.record_visit(ip="203.0.113.7", user_agent=DESKTOP)
    stats.record_live(3)

    stats_db.parent.unlink()
    for _ in range(2):
        stats.record_visit(ip="203.0.113.7", user_agent=DESKTOP, referrer="https://www.google.com/")
    stats.record_live(3)
    today = stats.last_days()[0]
    assert (today.visitors, today.page_views, today.live_peak) == (1, 2, 3)
    assert today.referrers == {"google.com": 1}


async def test_unwritable_database_does_not_break_the_page(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "file").write_text("not a folder")
    monkeypatch.setenv("STATS_DB_PATH", str(tmp_path / "file" / "stats.sqlite"))
    async with browser(make_app()) as http:
        assert (await http.get("/")).status_code == 200


@pytest.mark.parametrize(
    ("user_agent", "bot"),
    [
        ("Mozilla/5.0 (compatible; Googlebot/2.1)", True),
        ("SomeCrawler/1.0", True),
        ("Baiduspider", True),
        ("Google-Link-Preview", True),
        ("curl/8.7.1", True),
        ("Python-urllib/3.12", True),
        ("WhatsApp/2.24.1 A", True),
        ("facebookexternalhit/1.1 (+http://www.facebook.com/externalhit_uatext.php)", True),
        ("Mozilla/5.0 (X11; Linux x86_64) HeadlessChrome/140.0.0.0 Safari/537.36", True),
        ("Wget/1.24.5", True),
        ("Go-http-client/2.0", True),
        ("okhttp/4.12.0", True),
        ("Mozilla/5.0 zgrab/0.x", True),
        ("", True),
        (DESKTOP, False),
        (PHONE, False),
        (f"{PHONE} WhatsApp/2.24.1", False),
    ],
)
def test_bot_detection(user_agent: str, bot: bool) -> None:
    assert is_bot(user_agent) is bot


@pytest.mark.parametrize(
    ("referrer", "domain"),
    [
        ("https://www.google.com/search?q=x", "google.com"),
        ("https://News.Example.co.uk:8443/a", "news.example.co.uk"),
        ("https://user:pass@example.com/", "example.com"),
        ("https://www.lastgoals24.com/", DIRECT),
        ("", DIRECT),
        ("https://192.168.0.1/", DIRECT),
        ("http://[broken", DIRECT),
        ("javascript:alert(1)", DIRECT),
    ],
)
def test_referrer_is_reduced_to_the_domain(referrer: str, domain: str) -> None:
    assert referrer_domain(referrer, "lastgoals24.com:443") == domain


def test_client_ip_behind_proxies() -> None:
    forwarded = {"x-forwarded-for": "198.51.100.1, 10.0.0.1"}
    assert client_ip({}, "10.0.0.2") == "10.0.0.2"
    assert client_ip(forwarded, "10.0.0.2") == "198.51.100.1"
    assert client_ip({**forwarded, "cf-connecting-ip": "203.0.113.7"}, "10.0.0.2") == "203.0.113.7"


async def test_page_load_counts_once_and_sets_no_cookie() -> None:
    app = make_app()
    async with browser(app) as http:
        page = await http.get("/", headers={"Referer": "https://www.kicker.de/x"})
        assert "set-cookie" not in page.headers
        await http.get("/api/matches")  # belongs to the page load above
        await http.get("/api/matches")  # resync
        revalidated = await http.get("/", headers={"If-None-Match": page.headers["etag"]})
        assert revalidated.status_code == 304
        await http.get("/js/app.js")
        await http.get("/api/health")
    async with browser(app, ip="198.51.100.1", user_agent=PHONE) as http:
        await http.get("/api/matches")  # frontend hosted elsewhere
        await http.get("/api/matches")
    today = await read_stats(app)
    assert (today["visitors"], today["page_views"]) == (2, 3)
    assert today["referrers"] == {DIRECT: 1, "kicker.de": 1}


async def test_bots_are_not_counted() -> None:
    app = make_app()
    async with browser(app, user_agent="Mozilla/5.0 (compatible; bingbot/2.0)") as http:
        await http.get("/")
        await http.get("/api/matches")
    today = await read_stats(app)
    assert (today["visitors"], today["page_views"]) == (0, 0)


@pytest.mark.parametrize(
    "authorization", [None, "", "Bearer", "Bearer ", "Bearer wrong", "Basic secret", "secret"]
)
async def test_stats_without_the_token_look_like_an_unknown_path(
    authorization: str | None,
) -> None:
    headers = {} if authorization is None else {"Authorization": authorization}
    async with browser(make_app("secret")) as http:
        denied = await http.get("/api/stats", headers=headers)
        unknown = await http.get("/api/nope", headers=headers)
        assert "/api/stats" not in (await http.get("/openapi.json")).text
    assert denied.status_code == unknown.status_code == 404
    assert denied.json() == unknown.json()


@pytest.mark.parametrize("token", [None, "", "  "])
async def test_stats_are_off_without_a_configured_token(token: str | None) -> None:
    async with browser(make_app(token)) as http:
        for authorization in ("", "Bearer ", "Bearer None"):
            response = await http.get("/api/stats", headers={"Authorization": authorization})
            assert response.status_code == 404


async def test_endpoint_returns_new_returning_and_unique_visitors() -> None:
    app = make_app()
    clock = Clock()
    app.state.lastgoals.stats._clock = clock
    async with browser(app) as http, browser(app, user_agent=PHONE) as phone:
        await http.get("/")
        clock.now += timedelta(days=1)
        await http.get("/")
        await phone.get("/")
    data = await read_all(app)
    assert data.keys() == {"live_viewers", "unique_7d", "days"}
    assert data["unique_7d"] == 2
    today = data["days"][0]
    assert today.keys() == {
        "day", "visitors", "new", "returning", "page_views", "live_peak", "referrers"
    }  # fmt: skip
    assert (today["visitors"], today["new"], today["returning"]) == (2, 1, 1)


async def test_intern_marks_the_browser_until_it_is_switched_off() -> None:
    app = make_app()
    async with browser(app) as http:
        marked = await http.get("/?intern")
        assert (marked.status_code, marked.headers["location"]) == (303, "/")
        cookie = marked.headers["set-cookie"]
        assert cookie.startswith(f"{INTERN_COOKIE}=1;")
        assert "HttpOnly" in cookie and "Max-Age=34560000" in cookie and "Secure" not in cookie
        page = await http.get("/")
        assert INTERN_COOKIE in page.headers["set-cookie"]  # lasts as long as it is used
        assert (await http.get("/api/matches")).status_code == 200
        today = await read_stats(app)
        assert (today["visitors"], today["page_views"], today["referrers"]) == (0, 0, {})

        off = await http.get("/?intern=off")
        assert (off.status_code, off.headers["location"]) == (303, "/")
        assert INTERN_COOKIE not in http.cookies
        assert "set-cookie" not in (await http.get("/")).headers
    today = await read_stats(app)
    assert (today["visitors"], today["page_views"]) == (1, 1)


@pytest.mark.parametrize(
    ("url", "target"),
    [
        ("/spiel/a-b-2026-12-26?intern=1&x=a%20b&y=", "/spiel/a-b-2026-12-26?x=a+b&y="),
        ("//evil.example/?intern", "/evil.example/"),
        ("/%5Cevil.example?intern", "/%5Cevil.example"),
        ("/%0d%0aX-Bad:1?intern", "/%0D%0AX-Bad%3A1"),
    ],
)
async def test_intern_works_on_every_page_and_never_leaves_the_site(url: str, target: str) -> None:
    async with browser(make_app()) as http:
        response = await http.get(f"http://test{url}", headers={"X-Forwarded-Proto": "https"})
    assert (response.status_code, response.headers["location"]) == (303, target)
    assert "Secure" in response.headers["set-cookie"]


async def test_intern_is_ignored_for_the_api() -> None:
    async with browser(make_app()) as http:
        response = await http.get("/api/matches?intern")
    assert response.status_code == 200
    assert "set-cookie" not in response.headers


async def test_excluded_addresses_are_not_counted() -> None:
    app = make_app(stats_exclude_ips=" 203.0.113.7, 198.51.100.0/24 ,2001:db8:1:2::/64,")
    own = ["203.0.113.7", "::ffff:203.0.113.7", "198.51.100.200", "2001:db8:1:2:3::4"]
    others = ["203.0.113.8", "2001:db8:1:3::4", "unknown"]
    for ip in own + others:
        async with browser(app, ip="172.17.0.1") as http:
            page = await http.get("/", headers={"CF-Connecting-IP": ip})
            assert "set-cookie" not in page.headers
            await http.get("/api/matches", headers={"CF-Connecting-IP": ip})
    today = await read_stats(app)
    assert (today["visitors"], today["page_views"]) == (len(others), len(others))


def test_wrong_excluded_address_stops_the_start() -> None:
    with pytest.raises(ValidationError, match="stats_exclude_ips"):
        Settings(_env_file=None, stats_exclude_ips="203.0.113.7, home")  # type: ignore[call-arg]
