"""HTTP API for the Lastgoals24 app, and its wiring. Mounted only with `ENABLE_ACCOUNTS`.

The website shows live scores only and uses nothing of this. Everything except the login
needs the session token as `Authorization: Bearer <token>`, and every query is limited to
the user it belongs to. There are no cookies, so other websites cannot act for a user; the
app is no browser and needs no CORS headers.
"""

# No `from __future__ import annotations`: FastAPI has to read the aliases (`User`) that
# are local to `Accounts._routes`.

import asyncio
import contextlib
import logging
from collections.abc import Awaitable, Callable
from datetime import UTC, date, datetime
from typing import Annotated, Literal
from uuid import UUID
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, Field, StringConstraints

from backend.accounts import auth
from backend.accounts.ai import AIError, Assistant, ScannedSlip, ScannedTip
from backend.accounts.app_links import HideLoginTokens, link_router, login_link
from backend.accounts.bookmakers import BOOKMAKERS, canonical_bookmaker
from backend.accounts.database import Database, Row
from backend.accounts.evaluate import Bet, Market, is_valid_bet
from backend.accounts.fixtures import Fixtures, FixturesUnavailable
from backend.accounts.images import MAX_BYTES, ImageError, prepare_photo
from backend.accounts.mail import MailError, send_login_link
from backend.accounts.page_text import without_customer_data
from backend.accounts.recognition import CUT_OFF, BetReader
from backend.accounts.slips import (
    MAX_BET_TEXT,
    MAX_TICKET,
    MAX_TIPS,
    DraftChanged,
    FixtureView,
    SlipBook,
    SlipInput,
    SlipLabels,
    SlipView,
    TipChange,
)
from backend.config import Settings
from backend.providers.base import MatchProvider
from backend.store import MatchStore

logger = logging.getLogger(__name__)

PREFIX = "/api/app"
KEEP_MESSAGES = 60
SCAN, CHAT = "scan", "chat"


class LoginLinkRequest(BaseModel):
    email: Annotated[str, Field(max_length=300)]


class LoginRequest(BaseModel):
    token: Annotated[str, Field(max_length=100)]
    adult: bool = False


class Feature(BaseModel):
    """Something that needs Claude."""

    available: bool
    """False without `ANTHROPIC_API_KEY`."""
    left_today: int


class AccountView(BaseModel):
    """Who is logged in and what is switched on."""

    email: str | None
    scan: Feature
    chat: Feature
    bookmakers: tuple[str, ...] = BOOKMAKERS
    """The choices of the slip form; the last one stands for a betting shop."""


class LoginView(AccountView):
    """The account after logging in."""

    session: str
    """Token for the `Authorization` header. Only sent here, so the app has to keep it safe."""


class DraftTip(BaseModel):
    """A tip as it was read, for the user to check."""

    home: str
    away: str
    kickoff: datetime | None
    """As printed; the time of the assigned match is in `fixture`."""
    kickoff_date: date | None
    """The day, if a slip prints no time. Counts only while `kickoff` is not known."""
    market: Market
    selection: str | None
    line: float | None
    text: str
    odds: float | None
    fixture: FixtureView | None


class PageText(BaseModel):
    """The visible text of a bookmaker's page with a slip, sent by the app."""

    text: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=20_000)]


class DraftSlip(BaseModel):
    """A slip as it was read. Nothing of it is stored."""

    bookmaker: str
    ticket: str
    supported: bool
    """False for system bets and several bets on one slip."""
    stake_cents: int | None
    payout_cents: int | None
    tips: list[DraftTip]
    """Empty if the slip is not supported."""


class Question(BaseModel):
    text: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]


class MessageView(BaseModel):
    """A chat message. Cards show the slips as they stand now."""

    role: Literal["user", "assistant"]
    text: str
    slips: list[SlipView] = []
    note: str = ""


def utc_now() -> datetime:
    return datetime.now(UTC)


class Accounts:
    """All parts of the API for the app, created once per server."""

    def __init__(
        self,
        settings: Settings,
        provider: MatchProvider,
        store: MatchStore,
        clock: Callable[[], datetime],
    ) -> None:
        self.settings = settings
        self.clock = clock
        self.database = Database(settings.database_path)
        self.fixtures = Fixtures(provider, store, self.database, settings.timezone, clock)
        self.book = SlipBook(self.database, self.fixtures, settings.timezone, clock)
        self.assistant: Assistant | None = None
        if settings.anthropic_api_key.get_secret_value().strip():
            self.assistant = Assistant(settings, self.book, self.fixtures, clock)
        self.zone = ZoneInfo(settings.timezone)
        self.bet_reader: BetReader | None = None
        if self.assistant is not None:
            self.bet_reader = BetReader(
                self.database, self.assistant, settings.bet_daily_limit, self._today
            )
        self._tasks: list[asyncio.Task[None]] = []
        self._mails_to_address = auth.RateLimiter(3, 15 * 60)
        self._mails_from_ip = auth.RateLimiter(10, 60 * 60)
        self._logins_from_ip = auth.RateLimiter(30, 60 * 60)
        self._decoding = asyncio.Semaphore(1)
        self.router = APIRouter()
        self.router.include_router(self._routes())
        self.router.include_router(link_router(settings))
        access_log = logging.getLogger("uvicorn.access")
        if not any(isinstance(known, HideLoginTokens) for known in access_log.filters):
            access_log.addFilter(HideLoginTokens())

    def start(self) -> None:
        """Keep matches with tips up to date and read new bets in the background."""
        self._tasks.append(asyncio.create_task(self.fixtures.run_forever()))
        if self.bet_reader is not None:
            self._tasks.append(asyncio.create_task(self.bet_reader.run_forever()))

    async def aclose(self) -> None:
        for task in self._tasks:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task
        if self.assistant is not None:
            await self.assistant.aclose()
        self.database.close()

    # --- Helpers --------------------------------------------------------------------

    def _today(self) -> str:
        return self.clock().astimezone(self.zone).date().isoformat()

    def _client_ip(self, request: Request) -> str:
        header = self.settings.client_ip_header
        named = request.headers.get(header, "").strip() if header else ""
        return named or (request.client.host if request.client else "unknown")

    def _view(self, user: Row | None) -> AccountView:
        def feature(kind: str, limit: int) -> Feature:
            used = self.database.usage(user["id"], self._today(), kind) if user else 0
            return Feature(
                available=self.assistant is not None and limit > 0,
                left_today=max(0, limit - used),
            )

        return AccountView(
            email=user["email"] if user else None,
            scan=feature(SCAN, self.settings.scan_daily_limit),
            chat=feature(CHAT, self.settings.chat_daily_limit),
        )

    def _use(self, user_id: int, kind: str, limit: int) -> Assistant:
        """Count one use of Claude, or refuse it."""
        if self.assistant is None:
            raise HTTPException(503, "Diese Funktion ist auf diesem Server nicht eingerichtet.")
        if not self.database.count_usage(user_id, self._today(), kind, limit):
            raise HTTPException(
                429, f"Dein Tageslimit von {limit} ist erreicht. Morgen geht es weiter."
            )
        return self.assistant

    async def _read_slip(
        self,
        user: Row,
        read: Callable[[Assistant], Awaitable[ScannedSlip]],
        not_found: str,
    ) -> DraftSlip:
        """Let Claude read a slip, as one use of the daily limit.

        Args:
            not_found: Message for the user if there is no slip.
        """
        assistant = self._use(user["id"], SCAN, self.settings.scan_daily_limit)
        try:
            scanned = await read(assistant)
        except AIError as error:
            raise self._failed(user, SCAN, error) from error
        if not scanned.is_bet_slip or not scanned.tips:
            raise HTTPException(422, not_found)
        if len(scanned.tips) > MAX_TIPS:
            raise HTTPException(
                422,
                f"Auf dem Schein stehen {len(scanned.tips)} Tipps. "
                f"Lastgoals24 kann höchstens {MAX_TIPS} Tipps je Schein auswerten.",
            )
        return await self._draft(scanned)

    async def _draft(self, scanned: ScannedSlip) -> DraftSlip:
        supported = scanned.bet_type in ("single", "combo")
        tips = [await self._draft_tip(tip) for tip in scanned.tips] if supported else []
        payout = scanned.payout
        if payout is None and scanned.stake is not None and scanned.total_odds is not None:
            payout = scanned.stake * scanned.total_odds
        return DraftSlip(
            bookmaker=canonical_bookmaker((scanned.bookmaker or "")[:80]),
            ticket=(scanned.ticket or "").strip()[:MAX_TICKET],
            supported=supported,
            stake_cents=_cents(scanned.stake),
            payout_cents=_cents(payout),
            tips=tips,
        )

    async def _draft_tip(self, tip: ScannedTip) -> DraftTip:
        """Only the simple bets keep their market. The rest becomes `other` and is read from
        its text after saving, when the user has checked it."""
        bet = Bet(Market(tip.market), tip.selection, tip.line)
        text = _shortened(tip.text.strip())
        if bet.market is Market.OTHER or not is_valid_bet(bet):
            bet = Bet(Market.OTHER)
        home, away = tip.home.strip()[:80], tip.away.strip()[:80]
        kickoff, kickoff_date = _kickoff(tip.date, tip.time, self.zone)
        match = None
        if home and away:
            match = await self.fixtures.assign(home, away, kickoff, kickoff_date)
        return DraftTip(
            home=home,
            away=away,
            kickoff=kickoff,
            kickoff_date=kickoff_date,
            market=bet.market,
            selection=bet.selection,
            line=bet.line,
            text=text,
            odds=tip.odds if tip.odds is not None and 1 <= tip.odds <= 10_000 else None,
            fixture=FixtureView.of(match) if match else None,
        )

    # --- Routes -----------------------------------------------------------------------

    def _routes(self) -> APIRouter:
        router = APIRouter(prefix=PREFIX, tags=["app"])
        settings, database, book = self.settings, self.database, self.book
        bearer = HTTPBearer(auto_error=False, description="Session token from the login")
        Bearer = Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)]

        async def caller(bearer: Bearer) -> Row | None:
            session = bearer.credentials if bearer else None
            return auth.session_user(database, session, self.clock())

        async def logged_in(user: Annotated[Row | None, Depends(caller)]) -> Row:
            if user is None:
                raise HTTPException(
                    401, "Bitte melde dich an.", headers={"WWW-Authenticate": "Bearer"}
                )
            return user

        User = Annotated[Row, Depends(logged_in)]

        async def importer(user: User) -> Row:
            """The user, if this server reads pages.

            Runs before the body is checked. The app asks with an empty text whether to offer
            the import: 422 means yes, and this 503 means no.
            """
            if not self._view(user).scan.available:
                raise HTTPException(503, "Der Import ist auf diesem Server nicht eingerichtet.")
            return user

        # Account

        @router.get("/account")
        async def account(user: Annotated[Row | None, Depends(caller)]) -> AccountView:
            """The logged-in user (`email` is null without a session)."""
            return self._view(user)

        @router.post("/account/login-link", status_code=202)
        async def request_link(body: LoginLinkRequest, request: Request) -> None:
            """Mail a login link. The answer never tells whether an account exists."""
            email = auth.normalize_email(body.email)
            if email is None:
                raise HTTPException(422, "Das ist keine gültige E-Mail-Adresse.")
            ip = self._client_ip(request)
            if not self._mails_from_ip.allow(ip):
                # Behind a proxy without CLIENT_IP_HEADER all users share one address.
                logger.warning(
                    "Too many login mails from one address (CLIENT_IP_HEADER is %s)",
                    "set" if settings.client_ip_header else "not set",
                )
                raise HTTPException(429, "Zu viele Anfragen. Bitte warte eine Stunde.")
            if not self._mails_to_address.allow(email):
                raise HTTPException(429, "Zu viele Anfragen. Bitte warte eine Viertelstunde.")
            token = auth.create_login_token(database, email, self.clock())
            link = login_link(settings, token)
            try:
                await send_login_link(settings, email, link, auth.LINK_MINUTES)
            except MailError as error:
                raise HTTPException(
                    502, "Die E-Mail konnte nicht gesendet werden. Versuch es später noch mal."
                ) from error

        @router.post("/account/login")
        async def login(body: LoginRequest, request: Request) -> LoginView:
            """Exchange the token of a mail for a session. 409: confirm 18+ first."""
            if not self._logins_from_ip.allow(self._client_ip(request)):
                raise HTTPException(429, "Zu viele Anfragen. Bitte warte eine Stunde.")
            try:
                session = auth.log_in(
                    database,
                    body.token,
                    adult=body.adult,
                    now=self.clock(),
                    session_days=settings.session_days,
                )
            except auth.AgeNotConfirmed as error:
                raise HTTPException(409, "Bitte bestätige, dass du mindestens 18 bist.") from error
            if session is None:
                raise HTTPException(
                    400, "Der Link ist abgelaufen oder schon benutzt. Fordere einen neuen an."
                )
            view = self._view(auth.session_user(database, session, self.clock()))
            return LoginView(**view.model_dump(), session=session)

        @router.post("/account/logout", status_code=204)
        async def logout(bearer: Bearer) -> None:
            auth.log_out(database, bearer.credentials if bearer else None)

        @router.delete("/account", status_code=204)
        async def delete_account(user: User) -> None:
            """Delete the account and everything stored for it, at once."""
            database.delete_user(user["id"])

        # Slips

        @router.post("/slips/scan")
        async def scan_slip(request: Request, user: User) -> DraftSlip:
            """Read a photo (the raw image is the request body). Nothing is stored.

            The body is read by hand instead of as a form upload, because form uploads
            are buffered in temporary files.
            """
            if self.assistant is None:
                raise HTTPException(503, "Das Auslesen von Fotos ist nicht eingerichtet.")
            photo = await _read_body(request)
            try:
                async with self._decoding:
                    jpeg = await asyncio.to_thread(prepare_photo, photo)
            except ImageError as error:
                raise HTTPException(422, str(error)) from error
            del photo
            return await self._read_slip(
                user,
                lambda assistant: assistant.read_photo(jpeg),
                "Auf dem Bild ist kein Fußball-Wettschein zu erkennen. Versuch es noch mal.",
            )

        @router.post("/slips/scan-text")
        async def scan_page(page: PageText, user: Annotated[Row, Depends(importer)]) -> DraftSlip:
            """Read the text of a bookmaker's page (import in the app). Nothing is stored.

            An empty text is refused with 422 without counting as a use.
            """
            not_found = (
                "Auf dieser Seite ist kein Fußball-Wettschein zu erkennen. Öffne den Schein "
                "und versuch es noch mal."
            )
            text = without_customer_data(page.text)
            if not text:
                raise HTTPException(422, not_found)
            return await self._read_slip(
                user, lambda assistant: assistant.read_page(text), not_found
            )

        @router.get("/slips")
        async def list_slips(user: User) -> list[SlipView]:
            """The user's slips as they stand now, newest first."""
            return book.list(user["id"])

        @router.post("/slips", status_code=201)
        async def add_slip(
            slip: SlipInput,
            user: User,
            idempotency_key: Annotated[UUID | None, Header()] = None,
        ) -> SlipView:
            """Store a slip. The same draft sent again with its key within 24 hours, because
            the answer got lost, gets the stored slip instead of a second one.
            """
            try:
                if idempotency_key and (known := book.saved(user["id"], slip, idempotency_key)):
                    return known
                if book.is_full(user["id"]):
                    raise HTTPException(409, "Dein Konto ist voll. Lösche bitte alte Scheine.")
                return await book.add(user["id"], slip, idempotency_key)
            except DraftChanged as error:
                raise HTTPException(
                    409,
                    "Dieser Schein ist schon gespeichert, ohne deine letzten Änderungen. Du "
                    "findest ihn unter „Meine Scheine“.",
                ) from error

        @router.patch("/slips/{slip_id}")
        async def change_slip(slip_id: int, labels: SlipLabels, user: User) -> SlipView:
            """Change name, bookmaker or ticket number. Fields that are not sent stay."""
            slip = book.change(user["id"], slip_id, labels)
            if slip is None:
                raise HTTPException(404, "Diesen Schein gibt es nicht.")
            return slip

        @router.delete("/slips/{slip_id}", status_code=204)
        async def delete_slip(slip_id: int, user: User) -> None:
            if not book.delete(user["id"], slip_id):
                raise HTTPException(404, "Diesen Schein gibt es nicht.")

        @router.patch("/tips/{tip_id}", status_code=204)
        async def change_tip(tip_id: int, change: TipChange, user: User) -> None:
            """Choose the match of a tip, or set its result by hand."""
            try:
                found = await book.change_tip(user["id"], tip_id, change)
            except FixturesUnavailable as error:
                raise HTTPException(503, str(error)) from error
            if not found:
                raise HTTPException(404, "Tipp oder Spiel nicht gefunden.")

        @router.get("/fixtures")
        async def fixtures(
            user: User, day: date, q: Annotated[str, Query(max_length=80)] = ""
        ) -> list[FixtureView]:
            """Matches of a day, for choosing one by hand."""
            try:
                found = await self.fixtures.search(day, q)
            except FixturesUnavailable as error:
                raise HTTPException(503, str(error)) from error
            return [FixtureView.of(match) for match in found]

        # Chat

        def message_views(user_id: int, rows: list[Row]) -> list[MessageView]:
            slips = {slip.id: slip for slip in book.list(user_id)}
            return [
                MessageView(
                    role=row["role"],
                    text=row["text"],
                    note=row["note"],
                    slips=[slips[slip_id] for slip_id in row["slip_ids"] if slip_id in slips],
                )
                for row in rows
            ]

        @router.get("/chat")
        async def chat_history(user: User) -> list[MessageView]:
            return message_views(user["id"], database.messages(user["id"]))

        @router.post("/chat")
        async def ask(question: Question, user: User) -> MessageView:
            """Ask the assistant about the own slips."""
            user_id = user["id"]
            assistant = self._use(user_id, CHAT, settings.chat_daily_limit)
            try:
                answer = await assistant.answer(user_id, database.messages(user_id), question.text)
            except AIError as error:
                raise self._failed(user, CHAT, error) from error
            now = self.clock()
            database.add_message(user_id, now, role="user", text=question.text, keep=KEEP_MESSAGES)
            database.add_message(
                user_id,
                now,
                role="assistant",
                text=answer.text,
                note=answer.note,
                slip_ids=answer.slip_ids,
                keep=KEEP_MESSAGES,
            )
            return message_views(user_id, database.messages(user_id)[-1:])[0]

        @router.delete("/chat", status_code=204)
        async def clear_chat(user: User) -> None:
            database.clear_messages(user["id"])

        return router

    def _failed(self, user: Row, kind: str, error: AIError) -> HTTPException:
        if not error.charged:
            self.database.refund_usage(user["id"], self._today(), kind)
        return HTTPException(502, str(error))


async def _read_body(request: Request) -> bytes:
    """The request body, given up as soon as it is larger than a photo may be."""
    too_large = HTTPException(413, "Das Bild ist zu groß. Erlaubt sind 8 MB.")
    length = request.headers.get("content-length", "")
    if length.isdigit() and int(length) > MAX_BYTES:
        raise too_large
    body = bytearray()
    async for chunk in request.stream():
        body += chunk
        if len(body) > MAX_BYTES:
            raise too_large
    return bytes(body)


def _shortened(text: str) -> str:
    """A bet text that fits. The mark at the end tells that it is not complete."""
    return text if len(text) <= MAX_BET_TEXT else text[: MAX_BET_TEXT - 1] + CUT_OFF


def _cents(amount: float | None) -> int | None:
    return round(amount * 100) if amount is not None and 0 <= amount <= 1_000_000 else None


def _kickoff(
    day: str | None, time: str | None, zone: ZoneInfo
) -> tuple[datetime | None, date | None]:
    """(kickoff, None) from what was read, or (None, date) if only the date is known."""
    with contextlib.suppress(ValueError):
        return datetime.fromisoformat(f"{day}T{time}").replace(tzinfo=zone), None
    with contextlib.suppress(ValueError):
        return None, date.fromisoformat(day or "")
    return None, None
