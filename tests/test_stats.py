"""Visitor counting: hashing, bots, persistence and the protected endpoint."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import httpx
import pytest
from fastapi import FastAPI

from backend import stats as stats_module
from backend.config import Settings
from backend.main import create_app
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


def make_app(token: str | None = TOKEN) -> FastAPI:
    settings = Settings(_env_file=None, stats_token=token)  # type: ignore[call-arg, arg-type]
    return create_app(settings, MockProvider(seed=1, clock=lambda: NOW), start_poller=False)


def browser(app: FastAPI, ip: str = "203.0.113.7", user_agent: str = DESKTOP) -> httpx.AsyncClient:
    return httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app, client=(ip, 1234)),
        base_url="http://test",
        headers={"User-Agent": user_agent},
    )


async def read_stats(app: FastAPI) -> dict[str, object]:
    async with browser(app) as http:
        response = await http.get("/api/stats", headers={"Authorization": f"Bearer {TOKEN}"})
    assert response.status_code == 200
    data = response.json()
    assert len(data["days"]) == 30
    return data["days"][0]  # type: ignore[no-any-return]


def test_hash_and_salt_rotate_daily_at_local_midnight(stats_db: Path) -> None:
    clock = Clock(datetime(2026, 12, 25, 22, 59, tzinfo=UTC))  # 23:59 in Berlin
    stats = VisitorStats(stats_db, "Europe/Berlin", clock)
    stats.record_visit(ip="203.0.113.7", user_agent=DESKTOP)
    first_hashes, first_salt = set(stats._seen), stats._salt
    stats.record_visit(ip="203.0.113.7", user_agent=DESKTOP)
    assert stats._seen == first_hashes
    assert stats._salt == first_salt

    clock.now += timedelta(minutes=1)
    stats.record_visit(ip="203.0.113.7", user_agent=DESKTOP)
    assert stats._salt != first_salt
    assert len(stats._seen) == 1
    assert stats._seen.isdisjoint(first_hashes)

    today, yesterday = stats.last_days()[:2]
    assert (today.day, today.visitors, today.page_views) == (date(2026, 12, 26), 1, 1)
    assert (yesterday.day, yesterday.visitors, yesterday.page_views) == (date(2026, 12, 25), 1, 2)


def test_totals_survive_a_restart_and_contain_no_personal_data(stats_db: Path) -> None:
    before = VisitorStats(stats_db, "Europe/Berlin", Clock())
    before.record_visit(
        ip="203.0.113.7", user_agent=PHONE, referrer="https://www.google.com/search?q=secret"
    )
    before.record_live(5)
    [visitor_hash] = before._seen
    before.close()

    after = VisitorStats(stats_db, "Europe/Berlin", Clock())
    after.record_live(2)
    after.record_visit(ip="198.51.100.1", user_agent=DESKTOP)
    today = after.last_days()[0]
    assert (today.visitors, today.page_views) == (2, 2)
    assert today.live_peak == 5
    assert today.referrers == {DIRECT: 1, "google.com": 1}

    after.close()
    stored = stats_db.read_bytes()
    for private in (b"203.0.113.7", b"iPhone", b"secret", visitor_hash):
        assert private not in stored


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
