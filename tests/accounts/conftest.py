"""An app with accounts switched on, a scripted provider and a scripted Claude."""

from __future__ import annotations

import json
import re
from collections.abc import AsyncIterator, Callable, Iterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

import anthropic
import httpx
import httpx2
import pytest
from fastapi import FastAPI

from backend.accounts import routes
from backend.accounts.routes import Accounts
from backend.config import Settings
from backend.main import create_app
from backend.match_facts import MatchFacts
from backend.models import Match
from backend.providers import MatchProvider
from tests.conftest import NOW


class ScriptedProvider(MatchProvider):
    """Today's matches, other days, single results, and a log of the requests."""

    name = "scripted"

    def __init__(self, today: list[Match]) -> None:
        self.today = today
        self.days: dict[date, list[Match]] = {}
        self.results: list[Match] = []
        self.requests: list[Any] = []
        self.facts: list[tuple[Match, MatchFacts]] = []
        self.facts_requests: list[list[str]] = []

    async def fetch_matches(self) -> list[Match]:
        return self.today

    async def fetch_day(self, day: date) -> list[Match]:
        self.requests.append(day)
        return self.days.get(day, [])

    async def fetch_by_ids(self, match_ids: list[str]) -> list[Match]:
        self.requests.append(match_ids)
        return [match for match in self.results if match.id in match_ids]

    async def fetch_facts(self, match_ids: list[str]) -> list[tuple[Match, MatchFacts]]:
        self.facts_requests.append(match_ids)
        return [(match, facts) for match, facts in self.facts if match.id in match_ids]


@dataclass
class ScriptedClaude:
    """Answers the Messages API from a list and keeps the requests."""

    replies: list[Any] = field(default_factory=list)
    requests: list[dict[str, Any]] = field(default_factory=list)

    def client(self) -> anthropic.AsyncAnthropic:
        transport = httpx2.MockTransport(self._handle)
        return anthropic.AsyncAnthropic(
            api_key="test",
            max_retries=0,
            http_client=anthropic.DefaultAsyncHttpxClient(transport=transport),
        )

    def _handle(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(json.loads(request.content))
        reply = self.replies.pop(0)
        if isinstance(reply, int):
            error = {"type": "error", "error": {"type": "api_error", "message": "broken"}}
            return httpx2.Response(reply, json=error)
        return httpx2.Response(200, json=reply)

    @staticmethod
    def message(*content: dict[str, Any], stop: str = "end_turn") -> dict[str, Any]:
        return {
            "id": "msg_1",
            "type": "message",
            "role": "assistant",
            "model": "test",
            "content": list(content),
            "stop_reason": stop,
            "stop_sequence": None,
            "usage": {"input_tokens": 1, "output_tokens": 1},
        }

    def says(self, data: object, stop: str = "end_turn") -> None:
        """Queue a final JSON answer."""
        self.replies.append(self.message({"type": "text", "text": json.dumps(data)}, stop=stop))

    def calls(self, name: str, **args: Any) -> None:
        """Queue a tool call, with a thinking block as real answers have."""
        self.replies.append(
            self.message(
                {"type": "thinking", "thinking": "", "signature": "sig"},
                {"type": "tool_use", "id": f"call_{name}", "name": name, "input": args},
                stop="tool_use",
            )
        )


class Clock:
    """The accounts' clock, moved by the tests."""

    def __init__(self) -> None:
        self.now = NOW

    def __call__(self) -> datetime:
        return self.now

    def advance(self, **delta: float) -> None:
        self.now += timedelta(**delta)


@dataclass
class Site:
    """The running app and handles to drive it."""

    app: FastAPI
    accounts: Accounts
    provider: ScriptedProvider
    claude: ScriptedClaude
    clock: Clock
    links: Callable[[], list[str]]
    """Tokens of the login mails so far."""

    async def poll(self, *matches: Match) -> None:
        """The provider now reports exactly these matches."""
        self.provider.today = list(matches)
        await self.app.state.lastgoals.poller.poll_once()

    @asynccontextmanager
    async def visitor(self) -> AsyncIterator[httpx.AsyncClient]:
        transport = httpx.ASGITransport(app=self.app)
        async with httpx.AsyncClient(transport=transport, base_url="https://test") as http:
            yield http

    @asynccontextmanager
    async def user(self, email: str = "a@example.com") -> AsyncIterator[httpx.AsyncClient]:
        """A logged-in app."""
        async with self.visitor() as http:
            sent = await http.post("/api/app/account/login-link", json={"email": email})
            assert sent.status_code == 202
            body = {"token": self.links()[-1], "adult": True}
            login = await http.post("/api/app/account/login", json=body)
            assert login.status_code == 200
            http.headers["Authorization"] = f"Bearer {login.json()['session']}"
            yield http


@pytest.fixture
def make_site(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> Iterator[Callable[..., Site]]:
    clock = Clock()
    monkeypatch.setattr(routes, "utc_now", clock)
    sites: list[Site] = []

    def make(**settings: Any) -> Site:
        values = {
            "enable_accounts": True,
            "database_path": tmp_path / "app.sqlite",
            "public_base_url": "https://test/",
            "anthropic_api_key": "test",
        }
        provider = ScriptedProvider([])
        claude = ScriptedClaude()
        if sites:
            sites[-1].accounts.database.close()
        with monkeypatch.context() as patch:
            real = routes.Assistant
            patch.setattr(routes, "Assistant", lambda *args: real(*args, client=claude.client()))
            app = create_app(
                Settings(_env_file=None, **(values | settings)), provider, start_poller=False
            )

        def links() -> list[str]:
            return re.findall(r"https://test/app/login\?token=([\w-]+)", caplog.text)

        accounts = app.state.lastgoals.accounts
        sites.append(Site(app, accounts, provider, claude, clock, links))
        return sites[-1]

    yield make
    for site in sites[-1:]:
        site.accounts.database.close()


@pytest.fixture
def site(make_site: Callable[..., Site]) -> Site:
    return make_site()
