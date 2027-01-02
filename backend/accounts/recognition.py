"""Has Claude read the text of each `other` bet once, in the background.

Saving a slip never waits for it. Bets from before this existed are read the same way, as
long as they are open. Settling a bet later needs no AI.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Callable

from backend.accounts.ai import AIError, Assistant
from backend.accounts.database import Database, Row

logger = logging.getLogger(__name__)

BET = "bet"
"""Kind of use in `Database.count_usage`."""
CUT_OFF = "…"
"""Last character of a text that was too long. Such a bet is never read: a number or a
name may be missing."""
ROUND_SECONDS = 5
BETS_PER_ROUND = 20
PARALLEL = 4
PAUSE_SECONDS = 600
"""After Claude did not answer."""


class BetReader:
    """Created only when `ANTHROPIC_API_KEY` is set."""

    def __init__(
        self, database: Database, assistant: Assistant, daily_limit: int, today: Callable[[], str]
    ) -> None:
        self._database = database
        self._assistant = assistant
        self._daily_limit = daily_limit
        self._today = today
        self._paused_until = 0.0

    async def read_new(self) -> None:
        """Read the bets that are waiting, up to `BETS_PER_ROUND`."""
        if time.monotonic() < self._paused_until:
            return
        bets = self._database.unread_bets(self._today(), BET, self._daily_limit, BETS_PER_ROUND)
        parallel = asyncio.Semaphore(PARALLEL)

        async def read(bet: Row) -> None:
            async with parallel:
                if time.monotonic() >= self._paused_until:
                    await self._read(bet)

        await asyncio.gather(*(read(bet) for bet in bets))

    async def _read(self, bet: Row) -> None:
        if bet["text"].endswith((CUT_OFF, "...")):
            self._database.set_rule(bet["id"], None)
            return
        user_id, day = bet["user_id"], self._today()
        if not self._database.count_usage(user_id, day, BET, self._daily_limit):
            return
        try:
            rule = await self._assistant.read_bet(bet["home"], bet["away"], bet["text"])
        except AIError as error:
            self._paused_until = time.monotonic() + PAUSE_SECONDS
            if not error.charged:
                self._database.refund_usage(user_id, day, BET)
            return
        self._database.set_rule(bet["id"], rule.model_dump_json() if rule else None)

    async def run_forever(self) -> None:
        while True:
            try:
                await self.read_new()
            except Exception:
                logger.exception("Reading bets failed")
            await asyncio.sleep(ROUND_SECONDS)
