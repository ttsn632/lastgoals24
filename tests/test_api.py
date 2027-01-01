"""HTTP and SSE tests against the real FastAPI app (mock provider, no poller task)."""

from __future__ import annotations

import asyncio
import json
import threading
import time
from collections.abc import AsyncIterator, Iterator
from contextlib import ExitStack, contextmanager
from dataclasses import replace
from datetime import date
from html.parser import HTMLParser

import httpx
import pytest
import uvicorn
from fastapi import FastAPI

from backend.config import Settings
from backend.main import INTERN_COOKIE, AppState, create_app
from backend.models import ChangeBatch, Match, MatchStatus, Score, Side, TimelineEvent, TimelineKind
from backend.providers import ApiFootballProvider, MatchProvider, MockProvider
from tests.conftest import NOW, make_match


@pytest.fixture
async def app() -> AsyncIterator[FastAPI]:
    settings = Settings(  # type: ignore[call-arg]
        _env_file=None, mock_seed=4, enable_dev_endpoints=True, goal_teaser_seconds=0
    )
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


class TabParser(HTMLParser):
    """Collects filter and selected state of every `role="tab"` element."""

    def __init__(self) -> None:
        super().__init__()
        self.tabs: list[tuple[str | None, str | None]] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        values = dict(attrs)
        if values.get("role") == "tab":
            self.tabs.append((values.get("data-filter"), values.get("aria-selected")))


async def test_frontend_is_served_with_security_headers(app: FastAPI) -> None:
    async with client(app) as http:
        response = await http.get("/")
    assert response.status_code == 200
    assert "Letzte Tore" in response.text
    parser = TabParser()
    parser.feed(response.text)
    assert parser.tabs == [
        ("live", "true"),
        ("all", "false"),
        ("finished", "false"),
        ("upcoming", "false"),
    ]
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


@contextmanager
def serve(application: FastAPI) -> Iterator[str]:
    """Run an app in a real uvicorn server (SSE needs real streaming)."""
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
    try:
        yield f"http://127.0.0.1:{port}"
    finally:
        server.should_exit = True
        thread.join(timeout=10)


@pytest.fixture
def live_server() -> Iterator[str]:
    settings = Settings(  # type: ignore[call-arg]
        _env_file=None, mock_seed=4, enable_dev_endpoints=True, goal_teaser_seconds=0
    )
    application = create_app(settings, MockProvider(seed=4, clock=lambda: NOW), start_poller=True)
    with serve(application) as url:
        yield url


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


def test_own_devices_are_no_live_viewers() -> None:
    settings = Settings(  # type: ignore[call-arg, arg-type]
        _env_file=None,
        stats_token="token",
        stats_exclude_ips="198.51.100.1",
        sse_ping_seconds=0.05,
    )
    application = create_app(settings, MockProvider(seed=4, clock=lambda: NOW), start_poller=False)
    own = [{"Cookie": f"{INTERN_COOKIE}=1"}, {"CF-Connecting-IP": "198.51.100.1"}]
    with (
        serve(application) as url,
        httpx.Client(base_url=url, timeout=5) as http,
        ExitStack() as streams,
    ):
        open_streams = []  # an iterator that is thrown away closes its connection
        for headers in [{}, *own]:
            response = streams.enter_context(http.stream("GET", "/api/stream", headers=headers))
            lines = response.iter_lines()
            assert [e["event"] for e in read_events_from(lines, 2)] == ["hello", "ping"]
            open_streams.append(lines)
        health = http.get("/api/health").json()
        stats = http.get("/api/stats", headers={"Authorization": "Bearer token"}).json()
    assert health["clients"] == 3
    assert (stats["live_viewers"], stats["days"][0]["live_peak"]) == (1, 1)


def test_quiet_stream_sends_pings_between_changes() -> None:
    settings = Settings(  # type: ignore[call-arg]
        _env_file=None, sse_ping_seconds=0.05, enable_dev_endpoints=True
    )
    application = create_app(settings, MockProvider(seed=4, clock=lambda: NOW))
    with (
        serve(application) as url,
        httpx.Client(base_url=url, timeout=5) as http,
        http.stream("GET", "/api/stream") as response,
    ):
        lines = response.iter_lines()
        events = read_events_from(lines, 3)
        assert [event["event"] for event in events] == ["hello", "ping", "ping"]
        # A ping has no id, so a reconnecting browser still names the last batch it got.
        assert "id" not in events[1]
        assert http.post("/api/dev/goal").status_code == 200
        kinds = {event["event"] for event in read_events_from(lines, 20)}
    assert kinds == {"ping", "changes"}


def test_stream_sends_a_timeline_only_when_events_changed() -> None:
    card = TimelineEvent(kind=TimelineKind.YELLOW_CARD, side=Side.HOME, minute=20)

    class Provider(MatchProvider):
        minute = 0

        async def fetch_matches(self) -> list[Match]:
            """A new minute with every poll, a new card with every third."""
            self.minute += 1
            return [make_match(minute=self.minute, timeline=(card,) * (self.minute // 3))]

    settings = Settings(  # type: ignore[call-arg]
        _env_file=None, poll_interval_seconds=0.05, night_poll_interval_seconds=0.05
    )
    with (
        serve(create_app(settings, Provider())) as url,
        httpx.Client(base_url=url, timeout=5) as http,
    ):
        with http.stream("GET", "/api/stream") as response:
            batches = [json.loads(e["data"]) for e in read_events(response, 7)[1:]]
        [full] = http.get("/api/matches").json()["matches"]
    sent = {match["minute"]: match.get("timeline") for b in batches for match in b["matches"]}
    assert len(sent) == 6
    for minute, timeline in sent.items():
        assert (timeline is None) == (minute % 3 != 0)
        assert timeline is None or len(timeline) == minute // 3
    assert len(full["timeline"]) == full["minute"] // 3 > 0


def test_stream_tells_when_the_kickoff_gets_known() -> None:
    class Provider(MatchProvider):
        known = True

        async def fetch_matches(self) -> list[Match]:
            """Switches between an open and a fixed date with every poll."""
            self.known = not self.known
            return [make_match(status=MatchStatus.SCHEDULED, kickoff_known=self.known)]

    settings = Settings(  # type: ignore[call-arg]
        _env_file=None, poll_interval_seconds=0.05, night_poll_interval_seconds=0.05
    )
    with (
        serve(create_app(settings, Provider())) as url,
        httpx.Client(base_url=url, timeout=5) as http,
        http.stream("GET", "/api/stream") as response,
    ):
        batches = [json.loads(e["data"]) for e in read_events(response, 3)[1:]]
    sent = [match["kickoff_known"] for batch in batches for match in batch["matches"]]
    assert sorted(sent) == [False, True]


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


async def test_favicons_are_served(app: FastAPI) -> None:
    async with client(app) as http:
        svg = await http.get("/favicon.svg")
        pngs = [await http.get(path) for path in ("/favicon-32.png", "/apple-touch-icon.png")]
    assert svg.status_code == 200
    assert svg.headers["content-type"].startswith("image/svg+xml")
    for png in pngs:
        assert png.status_code == 200
        assert png.content.startswith(b"\x89PNG")


async def test_snapshot_sends_the_whole_goal_buffer_not_only_the_shown_goals() -> None:
    settings = Settings(  # type: ignore[call-arg]
        _env_file=None, recent_goals_limit=1, enable_dev_endpoints=True, goal_teaser_seconds=0
    )
    application = create_app(settings, MockProvider(seed=4, clock=lambda: NOW), start_poller=False)
    await state(application).poller.poll_once()
    async with client(application) as http:
        for _ in range(3):
            assert (await http.post("/api/dev/goal")).status_code == 200
        data = (await http.get("/api/matches")).json()
    assert (data["recent_goals_limit"], data["goal_buffer_size"]) == (1, 200)
    assert len(data["recent_goals"]) == 3


async def test_timeline_entries_carry_no_empty_fields(app: FastAPI) -> None:
    async with client(app) as http:
        response = await http.get("/api/matches")
    entries = [entry for match in response.json()["matches"] for entry in match["timeline"]]
    assert entries
    assert all(value is not None and value is not False for e in entries for value in e.values())
    assert all({"kind", "side", "minute"} <= set(entry) for entry in entries)
    assert response.headers["content-encoding"] == "gzip"


@pytest.mark.parametrize("loaded_by", ["visitor", "poll"])
@pytest.mark.parametrize(
    "bare",
    [
        make_match(status=MatchStatus.FINISHED, minute=None),
        make_match(status=MatchStatus.SECOND_HALF, minute=80, score=Score(home=1)),
    ],
    ids=["finished", "live"],
)
async def test_red_cards_loaded_late_are_no_new_events(bare: Match, loaded_by: str) -> None:
    card = TimelineEvent(kind=TimelineKind.RED_CARD, side=Side.AWAY, minute=55, player="Rot")
    complete = bare.model_copy(update={"red_cards": Score(away=1), "timeline": (card,)})

    class Provider(MatchProvider):
        current = bare

        async def fetch_matches(self) -> list[Match]:
            return [self.current]

        async def load_events(self, match_id: str) -> Match | None:
            return complete

    provider = Provider()
    application = create_app(
        Settings(_env_file=None),  # type: ignore[call-arg]
        provider,
        start_poller=False,
    )
    app_state = state(application)
    await app_state.poller.poll_once()
    subscription = app_state.broadcaster.subscribe()
    async with client(application) as http:
        if loaded_by == "visitor":
            await http.get("/api/matches/m1/timeline")
        else:
            provider.current = complete
            await app_state.poller.poll_once()
        snapshot = (await http.get("/api/matches")).json()
    batch = await subscription.next()
    assert isinstance(batch, ChangeBatch)
    assert batch.events == ()
    assert snapshot["recent_red_cards"] == []
    assert snapshot["matches"][0]["red_cards"] == {"home": 0, "away": 1}
    assert snapshot["matches"][0]["timeline"][0]["player"] == "Rot"


async def test_missing_events_are_loaded_once_and_broadcast() -> None:
    calls: list[str] = []
    finished = make_match(status=MatchStatus.FINISHED, minute=None, score=Score(home=1))
    card = TimelineEvent(kind=TimelineKind.YELLOW_CARD, side=Side.HOME, minute=20, player="Gelb")

    class Provider(MatchProvider):
        async def fetch_matches(self) -> list[Match]:
            return [finished, make_match(id="live")]

        async def load_events(self, match_id: str) -> Match | None:
            calls.append(match_id)
            return finished.model_copy(update={"timeline": (card,)})

    application = create_app(
        Settings(_env_file=None),  # type: ignore[call-arg]
        Provider(),
        start_poller=False,
    )
    app_state = state(application)
    await app_state.poller.poll_once()
    subscription = app_state.broadcaster.subscribe()
    expected = [{"kind": "yellow_card", "side": "home", "minute": 20, "player": "Gelb"}]
    async with client(application) as http:
        both = await asyncio.gather(*(http.get("/api/matches/m1/timeline") for _ in range(2)))
        live = await http.get("/api/matches/live/timeline")
        unknown = await http.get("/api/matches/nope/timeline")
        snapshot = (await http.get("/api/matches")).json()
    assert [response.json() for response in both] == [expected, expected]
    assert live.json() == []
    assert unknown.status_code == 404
    assert calls == ["m1"]
    assert {m["id"]: m["timeline"] for m in snapshot["matches"]}["m1"] == expected
    batch = await subscription.next()
    assert isinstance(batch, ChangeBatch)
    assert [match.id for match in batch.matches] == ["m1"]
    assert batch.version == snapshot["version"] == 2


async def test_matches_name_the_channels_of_the_visitors_country(app: FastAPI) -> None:
    state(app).tv = {
        code: replace(rights, valid_from=date.min, valid_until=date.max)
        for code, rights in state(app).tv.items()
    }
    async with client(app) as http:
        austria = (await http.get("/api/matches", headers={"CF-IPCountry": "AT"})).json()["tv"]
        default = (await http.get("/api/matches")).json()["tv"]
        french = (await http.get("/api/matches?lang=fr", headers={"CF-IPCountry": "AT"})).json()[
            "tv"
        ]
        unknown = (await http.get("/api/matches?lang=xx")).json()["tv"]
    assert [country["code"] for country in austria["countries"][:2]] == ["AT", "DE"]
    assert default["countries"][0]["name"] == "Deutschland"
    assert len(default["countries"]) == 32
    assert default["texts"]["title"] == "Wo läuft das Spiel?"
    leagues = austria["countries"][0]["leagues"]
    assert leagues["218"] == {
        "text": "Sky · teils Free-TV: ORF 1",
        "only_team": None,
        "slots": [],
    }
    assert leagues["78"]["slots"][-1] == {
        "weekday": "Sun",
        "time": None,
        "timezone": "Europe/Berlin",
        "text": "DAZN",
    }
    assert "218" not in default["countries"][0]["leagues"]  # not reliably known for Germany
    assert french["texts"]["title"] == "Sur quelle chaîne voir le match ?"
    assert [country["name"] for country in french["countries"][:2]] == ["Autriche", "France"]
    in_austria = french["countries"][0]["leagues"]
    assert in_austria["218"]["text"] == "Sky · certains matchs en clair: ORF 1"
    assert unknown == default
