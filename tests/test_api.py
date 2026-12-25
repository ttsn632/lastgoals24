"""HTTP and SSE tests against the real FastAPI app (mock provider, no poller task)."""

from __future__ import annotations

import json
import threading
import time
from collections.abc import AsyncIterator, Iterator

import httpx
import pytest
import uvicorn
from fastapi import FastAPI

from backend.config import Settings
from backend.main import AppState, create_app
from backend.providers import ApiFootballProvider, MockProvider
from tests.conftest import NOW


@pytest.fixture
async def app() -> AsyncIterator[FastAPI]:
    settings = Settings(_env_file=None, mock_seed=4, enable_dev_endpoints=True)  # type: ignore[call-arg]
    application = create_app(settings, MockProvider(seed=4, clock=lambda: NOW), start_poller=False)
    await state(application).poller.poll_once()
    yield application


def state(app: FastAPI) -> AppState:
    return app.state.lastgoals  # type: ignore[no-any-return]


def client(app: FastAPI) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")


async def test_matches_snapshot(app: FastAPI) -> None:
    async with client(app) as http:
        response = await http.get("/api/matches")
    assert response.status_code == 200
    data = response.json()
    assert data["provider"] == "mock"
    assert data["version"] == 1
    # Nine top leagues plus the four simulated other leagues, top leagues first.
    assert len(data["leagues"]) == 13
    assert [league["top"] for league in data["leagues"]] == [True] * 9 + [False] * 4
    assert {league["key"]: league["color"] for league in data["leagues"]}["bl1"] == "#c8102e"
    assert {league["league"] for league in data["matches"]} <= {
        league["key"] for league in data["leagues"]
    }
    ids = {match["id"] for match in data["matches"]}
    layout_ids = {
        match_id
        for section in data["layout"].values()
        for block in section
        for match_id in block["matches"]
    }
    assert layout_ids == ids
    assert response.headers["cache-control"] == "no-store"


async def test_frontend_is_served_with_security_headers(app: FastAPI) -> None:
    async with client(app) as http:
        response = await http.get("/")
    assert response.status_code == 200
    assert "Letzte Tore" in response.text
    assert "default-src 'self'" in response.headers["content-security-policy"]


async def csp_with(**logos: bool) -> str:
    settings = Settings(_env_file=None, **logos)  # type: ignore[call-arg]
    application = create_app(settings, MockProvider(seed=1, clock=lambda: NOW), start_poller=False)
    async with client(application) as http:
        return (await http.get("/")).headers["content-security-policy"]


async def test_csp_allows_crest_host_only_when_logos_are_on(app: FastAPI) -> None:
    async with client(app) as http:
        on = (await http.get("/")).headers["content-security-policy"]
    league_logos_only = await csp_with(show_team_logos=False)
    off = await csp_with(show_team_logos=False, show_league_logos=False)
    assert "img-src 'self' data: https://media.api-sports.io;" in on
    assert "img-src 'self' data: https://media.api-sports.io;" in league_logos_only
    assert "media.api-sports.io" not in off


async def test_only_top_leagues_filter_keeps_exactly_the_top_league_matches(
    app: FastAPI,
) -> None:
    """The "Nur Top-Ligen" switch in the frontend filters by `league.top`."""
    async with client(app) as http:
        data = (await http.get("/api/matches")).json()
    top = {league["key"] for league in data["leagues"] if league["top"]}
    assert top == {"bl1", "bl2", "pl", "laliga", "seriea", "ligue1", "ucl", "uel", "uecl"}
    top_matches = [m for m in data["matches"] if m["league"] in top]
    other_matches = [m for m in data["matches"] if m["league"] not in top]
    assert len(top_matches) == 36 and len(other_matches) == 16
    assert {m["league"] for m in other_matches} == {"mock-ir", "mock-eg", "mock-dz", "mock-sa"}
    countries = {league["country"] for league in data["leagues"] if not league["top"]}
    assert countries == {"Iran", "Egypt", "Algeria", "Saudi-Arabia"}


async def test_page_has_no_top_ad_and_a_speaker_toggle(app: FastAPI) -> None:
    async with client(app) as http:
        html = (await http.get("/")).text
    assert 'class="ad"' not in html and "728" not in html
    assert 'id="sound-toggle"' in html and 'aria-pressed="true"' in html
    assert "sound-banner" not in html and "Sound aktivieren" not in html
    assert 'href="#impressum"' in html and 'href="#datenschutz"' in html
    assert "github.com" not in html


async def test_health(app: FastAPI) -> None:
    async with client(app) as http:
        data = (await http.get("/api/health")).json()
    assert data["status"] == "ok"
    assert data["matches"] == 52


async def test_dev_goal_creates_goal_event_and_recent_goal(app: FastAPI) -> None:
    async with client(app) as http:
        response = await http.post("/api/dev/goal")
        assert response.status_code == 200
        snapshot = (await http.get("/api/matches")).json()
    assert response.json()["version"] == 2
    [goal] = snapshot["recent_goals"]
    assert goal["type"] == "goal"
    assert goal["match_id"] == response.json()["match"]["id"]


async def test_dev_endpoint_is_off_by_default_even_in_mock_mode() -> None:
    settings = Settings(_env_file=None)  # type: ignore[call-arg]
    application = create_app(settings, MockProvider(seed=1, clock=lambda: NOW), start_poller=False)
    async with client(application) as http:
        assert (await http.post("/api/dev/goal")).status_code == 404


async def test_dev_endpoint_is_absent_for_other_providers() -> None:
    settings = Settings(_env_file=None, enable_dev_endpoints=True)  # type: ignore[call-arg]
    provider = ApiFootballProvider(
        api_key="test-key", base_url="http://api.invalid", timezone="Europe/Berlin"
    )
    application = create_app(settings, provider, start_poller=False)
    async with client(application) as http:
        assert (await http.post("/api/dev/goal")).status_code == 404
    await provider.aclose()


async def test_snapshot_reports_recent_goals_limit() -> None:
    settings = Settings(_env_file=None, recent_goals_limit=20)  # type: ignore[call-arg]
    application = create_app(settings, MockProvider(seed=1, clock=lambda: NOW), start_poller=False)
    async with client(application) as http:
        assert (await http.get("/api/matches")).json()["recent_goals_limit"] == 20


async def test_cors_is_off_by_default(app: FastAPI) -> None:
    async with client(app) as http:
        response = await http.get("/api/matches", headers={"Origin": "https://lastgoals24.com"})
    assert "access-control-allow-origin" not in response.headers


async def test_cors_allows_configured_frontend_origin() -> None:
    settings = Settings(  # type: ignore[call-arg]
        _env_file=None, cors_origins="https://lastgoals24.com/, https://www.lastgoals24.com"
    )
    application = create_app(settings, MockProvider(seed=1, clock=lambda: NOW), start_poller=False)
    async with client(application) as http:
        allowed = await http.get("/api/matches", headers={"Origin": "https://lastgoals24.com"})
        other = await http.get("/api/matches", headers={"Origin": "https://evil.example"})
        preflight = await http.options(
            "/api/stream",
            headers={
                "Origin": "https://www.lastgoals24.com",
                "Access-Control-Request-Method": "GET",
                "Access-Control-Request-Headers": "last-event-id",
            },
        )
    assert allowed.headers["access-control-allow-origin"] == "https://lastgoals24.com"
    assert "access-control-allow-origin" not in other.headers
    assert preflight.status_code == 200
    assert "last-event-id" in preflight.headers["access-control-allow-headers"].lower()


@pytest.fixture
def live_server() -> Iterator[str]:
    """Run the app in a real uvicorn server (SSE needs real streaming)."""
    settings = Settings(_env_file=None, mock_seed=4, enable_dev_endpoints=True)  # type: ignore[call-arg]
    application = create_app(settings, MockProvider(seed=4, clock=lambda: NOW), start_poller=True)
    config = uvicorn.Config(
        application, host="127.0.0.1", port=0, log_level="warning", lifespan="on"
    )
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 10
    while not server.started:
        if time.monotonic() > deadline:
            raise RuntimeError("server did not start")
        time.sleep(0.02)
    port = server.servers[0].sockets[0].getsockname()[1]
    yield f"http://127.0.0.1:{port}"
    server.should_exit = True
    thread.join(timeout=10)


def read_events(response: httpx.Response, count: int) -> list[dict[str, str]]:
    """Parse `count` SSE messages from a streaming response."""
    return read_events_from(response.iter_lines(), count)


def test_stream_sends_hello_then_changes(live_server: str) -> None:
    with (
        httpx.Client(base_url=live_server, timeout=5) as http,
        http.stream("GET", "/api/stream") as response,
    ):
        assert response.headers["content-type"].startswith("text/event-stream")
        lines = response.iter_lines()
        hello = read_events_from(lines, 1)[0]
        assert http.post("/api/dev/goal").status_code == 200
        changes = read_events_from(lines, 1)[0]
    assert hello["event"] == "hello"
    assert json.loads(hello["data"])["version"] == 1
    assert changes["event"] == "changes"
    batch = json.loads(changes["data"])
    assert batch["version"] == 2
    assert changes["id"] == f"{batch['stream']}:2"
    assert [event["type"] for event in batch["events"]] == ["goal"]


def test_stream_replays_missed_batches_after_reconnect(live_server: str) -> None:
    with httpx.Client(base_url=live_server, timeout=5) as http:
        stream_id = http.get("/api/matches").json()["stream"]
        for _ in range(2):
            assert http.post("/api/dev/goal").status_code == 200
        headers = {"Last-Event-ID": f"{stream_id}:1"}
        with http.stream("GET", "/api/stream", headers=headers) as response:
            first, second = read_events(response, 2)
    assert (first["event"], second["event"]) == ("changes", "changes")
    assert [json.loads(e["data"])["version"] for e in (first, second)] == [2, 3]


def test_stream_from_unknown_server_gets_hello(live_server: str) -> None:
    with (
        httpx.Client(base_url=live_server, timeout=5) as http,
        http.stream("GET", "/api/stream", headers={"Last-Event-ID": "old-server:7"}) as response,
    ):
        [hello] = read_events(response, 1)
    assert hello["event"] == "hello"


def read_events_from(lines: Iterator[str], count: int) -> list[dict[str, str]]:
    """Parse `count` SSE messages from a line iterator (ignoring keep-alive comments)."""
    events: list[dict[str, str]] = []
    current: dict[str, str] = {}
    for line in lines:
        if line.startswith(":"):
            continue
        if not line:
            if current:
                events.append(current)
                current = {}
                if len(events) == count:
                    break
            continue
        field, _, value = line.partition(":")
        current[field] = value.strip()
    return events


async def test_favicons_and_web_manifest_are_served(app: FastAPI) -> None:
    async with client(app) as http:
        html = (await http.get("/")).text
        manifest = await http.get("/site.webmanifest")
        icons = {
            path: await http.get(path)
            for path in ("/favicon.svg", "/favicon-32.png", "/apple-touch-icon.png")
        }
        icons |= {f"/icon-{size}.png": await http.get(f"/icon-{size}.png") for size in (192, 512)}
    assert '<meta name="theme-color" content="#111827">' in html
    assert 'rel="manifest" href="/site.webmanifest"' in html
    assert manifest.headers["content-type"].startswith("application/manifest+json")
    data = manifest.json()
    assert (data["name"], data["theme_color"], data["background_color"]) == (
        "Lastgoals24",
        "#111827",
        "#f5f6f8",
    )
    for path, response in icons.items():
        assert response.status_code == 200, path
    assert icons["/favicon.svg"].headers["content-type"].startswith("image/svg+xml")
    assert icons["/icon-512.png"].content.startswith(b"\x89PNG")
