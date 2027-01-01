"""FastAPI application: REST snapshot, SSE change stream, match pages and the static frontend.

Start locally with:

    uv run python -m backend --reload
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import secrets
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import TYPE_CHECKING, Annotated
from urllib.parse import parse_qsl, quote, urlencode
from zoneinfo import ZoneInfo

from fastapi import FastAPI, Header, HTTPException, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import RedirectResponse
from fastapi.sse import EventSourceResponse, ServerSentEvent
from pydantic import BaseModel

from backend.broadcaster import RESYNC, Broadcaster
from backend.config import Settings, get_settings
from backend.days import (
    DAYS_AHEAD,
    DAYS_BACK,
    DayOutOfRange,
    DayResponse,
    Days,
    DayUnavailable,
)
from backend.languages import DEFAULT_CODE, load_languages
from backend.leagues import League
from backend.models import Chance, ChangeBatch, Layout, Match, MatchEvent, TimelineEvent
from backend.ordering import sort_matches
from backend.pages.routes import create_router
from backend.pages.service import MatchPages
from backend.poller import Poller
from backend.providers import MatchProvider, MockProvider, ProviderError, create_provider
from backend.security import content_security_policy
from backend.static_files import VersionedStaticFiles
from backend.stats import IpNetwork, StatsResponse, VisitorStats, client_ip, in_networks
from backend.store import GOAL_BUFFER_SIZE, MatchStore
from backend.tv_rights import TvGuide, TvRights, current_tv_rights, visitor_country

if TYPE_CHECKING:
    from backend.accounts.routes import Accounts

logger = logging.getLogger("lastgoals24")

SSE_RETRY_MS = 3000
INTERN_COOKIE = "lg24_intern"
"""Marks a browser as one of our own, set with `?intern`. The value is the same for all."""
INTERN_COOKIE_SECONDS = 400 * 24 * 3600
"""The longest that browsers allow. Every page view starts it again."""
HASH_CLEANUP_SECONDS = 60
API_DOCS_PATHS = frozenset({"/docs", "/docs/oauth2-redirect", "/redoc"})


class MatchesResponse(BaseModel):
    """Full state for a fresh page load."""

    stream: str
    version: int
    generated_at: datetime
    provider: str
    leagues: list[League]
    """The top leagues plus every league a match refers to, in display order."""
    matches: list[Match]
    layout: Layout
    """Display order: sections and league blocks of match ids."""
    chances: list[Chance]
    """Running goal teasers; the goals are not in `matches` yet."""
    recent_goals: list[MatchEvent]
    """The whole goal buffer, all leagues, newest first."""
    recent_red_cards: list[MatchEvent]
    """The last red cards, all leagues, newest first; listed among the goals."""
    recent_goals_limit: int
    """How many entries the "Letzte Tore" box shows, after the league filter."""
    goal_buffer_size: int
    """How many goals (and as many red cards) server and client keep."""
    tv: TvGuide
    """TV channels by league, for the country of this visitor."""
    timezone: str
    """Decides when a day begins."""
    days_back: int
    days_ahead: int
    """How far from today `GET /api/days/{day}` reaches."""


class HealthResponse(BaseModel):
    """Liveness and poller status."""

    status: str
    provider: str
    version: int
    matches: int
    clients: int
    last_success: datetime | None
    last_error: str | None


class DevGoalResponse(BaseModel):
    """Result of `POST /api/dev/goal`."""

    match: Match
    version: int


@dataclass
class AppState:
    """Everything the request handlers need, created once per app."""

    settings: Settings
    store: MatchStore
    broadcaster: Broadcaster
    provider: MatchProvider
    poller: Poller
    stats: VisitorStats
    pages: MatchPages
    tv: Mapping[str, TvRights]
    """The TV channels by language."""
    days: Days
    accounts: Accounts | None = None
    """The API for the app, None unless `ENABLE_ACCOUNTS` is set."""


def create_app(
    settings: Settings | None = None,
    provider: MatchProvider | None = None,
    *,
    start_poller: bool = True,
) -> FastAPI:
    """Build the FastAPI app.

    Args:
        settings: Configuration; read from the environment when omitted.
        provider: Data source; chosen from the settings when omitted.
        start_poller: Tests pass False and call `poller.poll_once()` themselves.
    """
    settings = settings or get_settings()
    provider = provider or create_provider(settings)
    store = MatchStore(
        finished_visible_for=timedelta(minutes=settings.finished_visible_minutes),
        goal_teaser=timedelta(seconds=settings.goal_teaser_seconds),
    )
    broadcaster = Broadcaster(replay_size=settings.sse_replay_buffer)
    languages = load_languages(settings.frontend_dir / "i18n")
    tv = {code: current_tv_rights(language) for code, language in languages.items()}
    pages = MatchPages(settings, provider, store, tv=tv)
    state = AppState(
        settings=settings,
        store=store,
        broadcaster=broadcaster,
        provider=provider,
        poller=Poller(provider, store, broadcaster, settings, on_change=pages.record),
        stats=VisitorStats(
            settings.stats_db_path,
            settings.timezone,
            secret=settings.stats_secret.get_secret_value().strip()
            if settings.stats_secret
            else "",
        ),
        pages=pages,
        tv=tv,
        days=Days(provider, store, settings.timezone, pages.with_page),
    )
    excluded_networks = settings.stats_excluded_networks()
    zone = ZoneInfo(settings.timezone)

    accounts: Accounts | None = None
    if settings.enable_accounts:
        # Imported here, so that the live scores alone need none of it (memory).
        from backend.accounts.routes import Accounts, utc_now

        accounts = state.accounts = Accounts(settings, provider, store, utc_now)

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        logger.info("Lastgoals24 starting with provider %s", provider.name)
        cleanup = asyncio.create_task(_delete_expired_hashes(state.stats))
        task: asyncio.Task[None] | None = None
        if start_poller:
            # First poll before serving, so the first visitor sees data at once.
            try:
                await state.poller.poll_once()
            except ProviderError as error:
                state.poller.last_error = str(error)
                logger.warning("Initial poll failed: %s", error)
            task = asyncio.create_task(
                _sleep_then(state.poller.next_interval(), state.poller.run_forever)
            )
            pages.start()
        if accounts is not None:
            accounts.start()
        try:
            yield
        finally:
            for running in (cleanup, task):
                if running is not None:
                    running.cancel()
                    with contextlib.suppress(asyncio.CancelledError):
                        await running
            state.poller.close()
            if accounts is not None:
                await accounts.aclose()
            await pages.aclose()
            await provider.aclose()
            state.stats.close()

    app = FastAPI(title="Lastgoals24", version="0.1.0", lifespan=lifespan)
    app.state.lastgoals = state

    app.add_middleware(GZipMiddleware, compresslevel=5)  # leaves the SSE stream alone
    if settings.cors_origin_list():
        # Only needed when the static frontend is hosted on another domain.
        app.add_middleware(
            CORSMiddleware,
            allow_origins=settings.cors_origin_list(),
            allow_methods=["GET"],
            allow_headers=["Accept", "Last-Event-ID"],
            max_age=600,
        )

    csp = content_security_policy(allow_team_logos=settings.hotlinks_provider_images())

    def is_page(request: Request) -> bool:
        """A page a visitor opened, not one that `match.js` loads again to stay current."""
        return languages.is_page(request.url.path) and "x-lg24-refresh" not in request.headers

    @app.middleware("http")
    async def security_headers(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        response = _switch_intern(request) or await call_next(request)
        if request.url.path not in API_DOCS_PATHS:  # Swagger UI loads from a CDN
            response.headers.setdefault("Content-Security-Policy", csp)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        if request.url.path.startswith("/api/"):
            response.headers.setdefault("Cache-Control", "no-store")
        else:
            response.headers.setdefault("Cache-Control", "no-cache")
        if (
            request.method == "GET"
            and (is_page(request) or request.url.path == "/api/matches")
            and response.status_code in (200, 304)
        ):
            if _is_own_visit(request, excluded_networks):
                if INTERN_COOKIE in request.cookies and is_page(request):
                    _set_intern_cookie(response, request)
            else:
                _count_visit(state.stats, request, is_page=is_page(request))
        return response

    @app.get("/api/matches", response_model=MatchesResponse)
    async def get_matches(request: Request, lang: str = DEFAULT_CODE) -> MatchesResponse:
        """Complete current state: all matches of the day plus the last goals and red cards.

        `lang` is the language of the TV channels ("en"), German if there is no such language.
        """
        now = datetime.now(UTC)
        return MatchesResponse(
            stream=store.stream_id,
            version=store.version,
            generated_at=now,
            provider=provider.name,
            leagues=list(store.leagues.values()),
            matches=sort_matches(store.matches.values(), store.leagues),
            layout=store.layout,
            chances=list(store.chances.values()),
            recent_goals=list(reversed(store.recent_goals)),
            recent_red_cards=list(reversed(store.recent_red_cards)),
            recent_goals_limit=settings.recent_goals_limit,
            goal_buffer_size=GOAL_BUFFER_SIZE,
            tv=state.tv.get(lang, state.tv[DEFAULT_CODE]).guide(
                visitor_country(request.headers), now.astimezone(zone).date()
            ),
            timezone=settings.timezone,
            days_back=DAYS_BACK,
            days_ahead=DAYS_AHEAD,
        )

    @app.get("/api/days/{day}", response_model=DayResponse)
    async def get_day(day: date) -> Response:
        """All matches of another day, for the date bar. Cached, see `backend.days`."""
        try:
            body = await state.days.get(day)
        except DayOutOfRange as error:
            raise HTTPException(status_code=404, detail="Day out of range") from error
        except DayUnavailable as error:
            raise HTTPException(status_code=503, detail="Matches could not be loaded") from error
        return Response(body, media_type="application/json")

    @app.get("/api/matches/{match_id}/timeline")
    async def get_timeline(match_id: str) -> list[TimelineEvent]:
        """Timeline of one match; loads missing events from the provider first.

        A match of another day has the events stored for its match page.
        """
        try:
            timeline = await state.poller.load_timeline(match_id)
        except ProviderError as error:
            logger.warning("Loading events of %s failed: %s", match_id, error)
            raise HTTPException(status_code=502, detail="Events could not be loaded") from error
        if timeline is None:
            timeline = pages.timeline(match_id)
        if timeline is None:
            raise HTTPException(status_code=404, detail="Unknown match")
        return list(timeline)

    @app.get("/api/stream", response_class=EventSourceResponse)
    async def stream(
        request: Request,
        last_event_id: Annotated[str | None, Header()] = None,
    ) -> AsyncIterator[ServerSentEvent]:
        """Server-Sent Events: one `changes` message per poll that changed anything,
        and one when a goal teaser ends.

        Message types: `hello` (current version, sent on connect), `changes`
        (a `ChangeBatch`, SSE id = `<stream>:<version>`), `resync` (the client
        must reload `/api/matches`) and `ping` when nothing else was sent for a
        while. The ping is a real message because browsers hide SSE comments from
        the page, which uses it to notice dead connections. Browsers reconnect
        automatically and send `Last-Event-ID`; missed batches are then replayed.
        """
        subscription = broadcaster.subscribe(internal=_is_own_visit(request, excluded_networks))
        try:
            last_sent = store.version
            replay = _replay_for(last_event_id, store, broadcaster)
            if replay is None:
                yield ServerSentEvent(
                    event="hello",
                    retry=SSE_RETRY_MS,
                    data={"stream": store.stream_id, "version": store.version},
                )
            else:
                for batch in replay:
                    yield _batch_event(batch)
            while True:
                # At least once per ping, so viewers staying past midnight count too.
                state.stats.record_live(broadcaster.viewer_count)
                try:
                    async with asyncio.timeout(settings.sse_ping_seconds):
                        item = await subscription.next()
                except TimeoutError:
                    yield ServerSentEvent(event="ping", data={})
                    continue
                if item == RESYNC:
                    yield ServerSentEvent(event="resync", data={"stream": store.stream_id})
                    continue
                assert isinstance(item, ChangeBatch)
                if item.version <= last_sent:
                    continue  # already delivered by the replay
                last_sent = item.version
                yield _batch_event(item)
        finally:
            broadcaster.unsubscribe(subscription)

    @app.get("/api/health", response_model=HealthResponse)
    async def health() -> HealthResponse:
        """For uptime checks and debugging."""
        return HealthResponse(
            status="ok" if state.poller.last_error is None else "degraded",
            provider=provider.name,
            version=store.version,
            matches=len(store.matches),
            clients=broadcaster.subscriber_count,
            last_success=state.poller.last_success,
            last_error=state.poller.last_error,
        )

    @app.get("/api/stats", response_model=StatsResponse, include_in_schema=False)
    async def get_stats(authorization: Annotated[str, Header()] = "") -> StatsResponse:
        """Visitor totals for the operator. Without the token it looks like an unknown path."""
        if not _has_token(authorization, settings):
            raise HTTPException(status_code=404, detail="Not found")
        return StatsResponse(
            live_viewers=broadcaster.viewer_count,
            unique_7d=state.stats.unique_visitors(),
            days=state.stats.last_days(),
        )

    if settings.enable_dev_endpoints and isinstance(provider, MockProvider):
        mock = provider

        @app.post("/api/dev/goal", response_model=DevGoalResponse)
        async def dev_goal(match_id: str | None = None) -> DevGoalResponse:
            """Mock mode only: score a goal in a running match right now.

            Returns the match with the goal; the live list teases it first.
            """
            match = mock.force_goal(match_id)
            if match is None:
                raise HTTPException(status_code=409, detail="No match is in play right now")
            await state.poller.poll_once()
            return DevGoalResponse(match=store.actual.get(match.id, match), version=store.version)

    if accounts is not None:
        app.include_router(accounts.router)
    app.include_router(create_router(pages))

    @app.api_route(
        "/api/{path:path}",
        methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
        include_in_schema=False,
    )
    async def unknown_api(path: str) -> None:
        """Unknown API paths are a JSON 404, not a static-file lookup."""
        raise HTTPException(status_code=404, detail="Not found")

    frontend = VersionedStaticFiles(directory=settings.frontend_dir, html=True)
    app.mount("/", frontend, name="frontend")
    return app


def _switch_intern(request: Request) -> Response | None:
    """Handle `?intern` and `?intern=off` on any page: stop or resume counting this browser.

    Redirects to the same address without the parameter, so that nobody passes it on
    with a copied link.
    """
    path = request.url.path
    if request.method != "GET" or "intern" not in request.query_params or path.startswith("/api/"):
        return None
    query = [
        (key, value)
        for key, value in parse_qsl(request.url.query, keep_blank_values=True)
        if key != "intern"
    ]
    # Exactly one leading slash: "//host" would lead to another website.
    target = "/" + quote(request.scope["path"].lstrip("/"))
    response = RedirectResponse(target + (f"?{urlencode(query)}" if query else ""), 303)
    if request.query_params["intern"].strip().lower() == "off":
        response.delete_cookie(INTERN_COOKIE)
    else:
        _set_intern_cookie(response, request)
    return response


def _set_intern_cookie(response: Response, request: Request) -> None:
    scheme = request.headers.get("x-forwarded-proto", request.url.scheme)
    response.set_cookie(
        INTERN_COOKIE,
        "1",
        max_age=INTERN_COOKIE_SECONDS,
        secure=scheme == "https",
        httponly=True,
        samesite="lax",
    )


def _client_ip(request: Request) -> str:
    return client_ip(request.headers, request.client.host if request.client else "")


def _is_own_visit(request: Request, excluded: tuple[IpNetwork, ...]) -> bool:
    """True for our own devices: marked with `?intern` or in `STATS_EXCLUDE_IPS`."""
    return INTERN_COOKIE in request.cookies or in_networks(_client_ip(request), excluded)


def _count_visit(stats: VisitorStats, request: Request, *, is_page: bool) -> None:
    """Count a page load, or a data request as a visit if it is the visitor's first today."""
    stats.record_visit(
        ip=_client_ip(request),
        user_agent=request.headers.get("user-agent", ""),
        # The referrer of a data request is our own page, not where the visitor came from.
        referrer=request.headers.get("referer", "") if is_page else "",
        own_host=request.headers.get("host", ""),
        page_view=is_page,
    )


def _has_token(authorization: str, settings: Settings) -> bool:
    """Check an `Authorization: Bearer <STATS_TOKEN>` header in constant time."""
    expected = settings.stats_token.get_secret_value().strip() if settings.stats_token else ""
    scheme, _, token = authorization.partition(" ")
    return (
        bool(expected)
        and scheme.lower() == "bearer"
        and secrets.compare_digest(token.strip().encode(), expected.encode())
    )


def _batch_event(batch: ChangeBatch) -> ServerSentEvent:
    return ServerSentEvent(
        event="changes", id=f"{batch.stream}:{batch.version}", data=batch, retry=SSE_RETRY_MS
    )


def _replay_for(
    last_event_id: str | None, store: MatchStore, broadcaster: Broadcaster
) -> list[ChangeBatch] | None:
    """Batches a reconnecting client missed, or None if it must start fresh."""
    if not last_event_id:
        return None
    stream, _, raw_version = last_event_id.partition(":")
    if stream != store.stream_id or not raw_version.isdigit():
        return None
    return broadcaster.replay_since(stream, int(raw_version))


async def _delete_expired_hashes(stats: VisitorStats) -> None:
    """Delete old visitor hashes on time, even if nobody visits."""
    while True:
        stats.delete_expired_hashes()
        await asyncio.sleep(HASH_CLEANUP_SECONDS)


async def _sleep_then(delay: float, run: Callable[[], Awaitable[None]]) -> None:
    await asyncio.sleep(delay)
    await run()


logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
app = create_app()
