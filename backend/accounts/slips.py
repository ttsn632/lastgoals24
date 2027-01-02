"""Bet slips: what users send, what is stored and what they see.

`SlipBook` is the one way to a user's slips. Every method takes the user's id, and both
the HTTP API and the assistant's tools go through it.
"""

from __future__ import annotations

import contextlib
import hashlib
from collections import Counter
from collections.abc import Callable, Iterable, Sequence
from datetime import date, datetime
from enum import StrEnum
from typing import Annotated, Literal
from uuid import UUID
from zoneinfo import ZoneInfo

from pydantic import (
    AfterValidator,
    AwareDatetime,
    BaseModel,
    Field,
    StringConstraints,
    model_validator,
)

from backend.accounts.bookmakers import BETTING_SHOP, canonical_bookmaker
from backend.accounts.database import Database, Row
from backend.accounts.evaluate import (
    Bet,
    Market,
    TipStatus,
    evaluate_slip,
    evaluate_tip,
    is_valid_bet,
    possible_payout,
)
from backend.accounts.fixtures import Fixtures, FixturesUnavailable
from backend.accounts.matching import same_sides
from backend.accounts.rules import BetRule, mirrored_selection
from backend.accounts.settle import (
    AFTER_THE_MATCH,
    SECOND_HALF_ONLY,
    WAITING,
    evaluate_rule,
    rule_for_match,
)
from backend.match_facts import MatchFacts
from backend.models import Match, MatchStatus, Phase, Score

MAX_TIPS = 20
MAX_SLIPS = 1000
MAX_TICKET = 40
MAX_CENTS = 100_000_000
MAX_BET_TEXT = 200

ShortText = Annotated[str, StringConstraints(strip_whitespace=True, max_length=80)]
BetText = Annotated[str, StringConstraints(strip_whitespace=True, max_length=MAX_BET_TEXT)]
TeamName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]
Cents = Annotated[int, Field(ge=0, le=MAX_CENTS)]


class TipInput(BaseModel):
    """One tip as the user confirmed it."""

    home: TeamName
    away: TeamName
    kickoff: AwareDatetime | None = None
    kickoff_date: date | None = None
    """The day, if a slip prints no time. Counts only while `kickoff` is not known."""
    market: Market
    selection: str | None = None
    line: float | None = None
    text: BetText = ""
    """The bet as printed; needed for `other`. Claude reads it after saving (see
    `recognition.py`)."""
    odds: float | None = Field(default=None, ge=1, le=10_000)
    fixture_id: Annotated[str, Field(max_length=40)] | None = None

    @model_validator(mode="after")
    def _fits(self) -> TipInput:
        if self.market is Market.OTHER:
            if self.selection is not None or self.line is not None or not self.text:
                raise ValueError("other bets carry only their text")
        elif not is_valid_bet(Bet(self.market, self.selection, self.line)):
            raise ValueError("market, selection and line do not fit together")
        return self


class SlipOrigin(StrEnum):
    """How a slip got here."""

    PHOTO = "photo"
    MANUAL = "manual"
    ACCOUNT = "account"
    """Read by the app from the user's betting account."""


class SlipLabels(BaseModel):
    """What a slip is called and where it was placed. Can be changed after filing."""

    name: ShortText = ""
    """Empty for the default name."""
    bookmaker: Annotated[ShortText, AfterValidator(canonical_bookmaker)] = BETTING_SHOP
    ticket: Annotated[str, StringConstraints(strip_whitespace=True, max_length=MAX_TICKET)] = ""
    """Ticket number as printed, if any."""


class SlipInput(SlipLabels):
    """A slip as the user confirmed it: a single or an accumulator bet."""

    origin: SlipOrigin = SlipOrigin.MANUAL
    stake_cents: Cents
    payout_cents: Cents
    """Possible payout including the stake, as printed on the slip."""
    tips: Annotated[list[TipInput], Field(min_length=1, max_length=MAX_TIPS)]


class TipChange(BaseModel):
    """Changes to a stored tip: another fixture, or a result set by hand."""

    fixture_id: Annotated[str, Field(max_length=40)] | None = None
    kickoff: AwareDatetime | None = None
    """Kickoff of that fixture, so that the server finds it."""
    result: Literal["won", "lost", "void", "auto"] | None = None
    """`auto` goes back to the automatic evaluation."""


class FixtureView(BaseModel):
    """The match a tip is on."""

    id: str
    home: str
    away: str
    league: str
    kickoff: datetime
    status: MatchStatus
    minute: int | None
    added_time: int | None
    score: Score

    @classmethod
    def of(cls, match: Match) -> FixtureView:
        return cls(
            id=match.id,
            home=match.home.name,
            away=match.away.name,
            league=match.league,
            kickoff=match.kickoff,
            status=match.status,
            minute=match.minute,
            added_time=match.added_time,
            score=match.score,
        )


class TipView(BaseModel):
    """A tip with its current status."""

    id: int
    home: str
    away: str
    kickoff: datetime | None
    kickoff_date: date | None
    """The day, if a slip prints no time. Counts only while `kickoff` is not known."""
    label: str
    odds: float | None
    status: TipStatus
    note: str
    manual: bool
    """The user set the result."""
    fixture: FixtureView | None


class SlipView(BaseModel):
    """A slip with its current status."""

    id: int
    name: str
    bookmaker: str
    origin: SlipOrigin
    ticket: str
    created_at: datetime
    stake_cents: int
    payout_cents: int
    """What it pays if it wins, void tips taken out."""
    status: TipStatus
    summary: str
    tips: list[TipView]


class MonthSummary(BaseModel):
    """Result of a calendar month. Money counts for decided slips only."""

    month: str
    won: int
    lost: int
    void: int
    open: int
    stake_cents: int
    payout_cents: int
    net_cents: int


SlipFilter = Literal["open", "won", "lost", "void", "all"]


class DraftChanged(Exception):
    """The key belongs to a stored slip, but the draft sent with it is a different one."""


class SlipBook:
    """Reads and writes the slips of one user at a time."""

    def __init__(
        self,
        database: Database,
        fixtures: Fixtures,
        timezone: str,
        clock: Callable[[], datetime],
    ) -> None:
        self._database = database
        self._fixtures = fixtures
        self._zone = ZoneInfo(timezone)
        self._clock = clock

    def saved(self, user_id: int, slip: SlipInput, key: UUID) -> SlipView | None:
        """The slip that was already filed with this key, None if there is none.

        Raises:
            DraftChanged: if the key was used for a slip with other contents.
        """
        row = self._database.slip_key(user_id, str(key), self._clock())
        if row is None:
            return None
        if row["digest"] != _digest(slip):
            raise DraftChanged
        return self.get(user_id, row["slip_id"])

    async def add(self, user_id: int, slip: SlipInput, key: UUID | None = None) -> SlipView:
        """File a slip; tips without a chosen fixture are assigned if one clearly fits.

        With a key, a slip that was already filed with it is returned instead of a second one.

        Raises:
            DraftChanged: if the key was used for a slip with other contents.
        """
        matches: list[Match | None] = []
        for tip in slip.tips:
            match = None
            if tip.fixture_id:
                with contextlib.suppress(FixturesUnavailable):
                    match = await self._fixtures.by_id(tip.fixture_id, tip.kickoff)
            if match is None:
                match = await self._fixtures.assign(
                    tip.home, tip.away, tip.kickoff, tip.kickoff_date
                )
            matches.append(match)
        tips = [
            {
                **tip.model_dump(exclude={"fixture_id"}),
                "market": tip.market.value,
                "fixture_id": match.id if match else None,
            }
            for tip, match in zip(slip.tips, matches, strict=True)
        ]
        row = slip.model_dump(exclude={"tips"}) | {"name": slip.name or _default_name(tips)}
        # The same draft may have been filed while this one waited for its matches. Nothing
        # is awaited from here to the insert, so no other request gets in between.
        if key and (known := self.saved(user_id, slip, key)):
            return known
        slip_id = self._database.add_slip(
            user_id,
            row,
            tips,
            self._clock(),
            key=str(key) if key else None,
            digest=_digest(slip),
        )
        await self._fixtures.follow([match for match in matches if match])
        view = self.get(user_id, slip_id)
        assert view is not None  # just added
        return view

    def list(self, user_id: int, status: SlipFilter = "all") -> list[SlipView]:
        """The user's slips, newest first. "open" means not decided yet, running included."""
        rows = self._database.slips(user_id)
        states = self._fixtures.states(
            tip["fixture_id"] for row in rows for tip in row["tips"] if tip["fixture_id"]
        )
        facts = self._fixtures.facts(
            tip["fixture_id"]
            for row in rows
            for tip in row["tips"]
            if tip["fixture_id"] and tip["rule"]
        )
        views = [_slip_view(row, states, facts) for row in rows]
        if status == "all":
            return views
        if status == "open":
            return [view for view in views if not view.status.settled]
        return [view for view in views if view.status == status]

    def get(self, user_id: int, slip_id: int) -> SlipView | None:
        return next((view for view in self.list(user_id) if view.id == slip_id), None)

    def is_full(self, user_id: int) -> bool:
        return self._database.slip_count(user_id) >= MAX_SLIPS

    def delete(self, user_id: int, slip_id: int) -> bool:
        return self._database.delete_slip(user_id, slip_id)

    def change(self, user_id: int, slip_id: int, labels: SlipLabels) -> SlipView | None:
        """Change the labels that were sent, keep the rest. None if the slip is unknown."""
        row = next((row for row in self._database.slips(user_id) if row["id"] == slip_id), None)
        if row is None:
            return None
        row |= labels.model_dump(exclude_unset=True)
        self._database.set_slip_labels(
            user_id,
            slip_id,
            name=row["name"] or _default_name(row["tips"]),
            bookmaker=row["bookmaker"],
            ticket=row["ticket"],
        )
        return self.get(user_id, slip_id)

    async def change_tip(self, user_id: int, tip_id: int, change: TipChange) -> bool:
        """Apply a change to a tip. False if the tip or the fixture is unknown.

        Raises:
            FixturesUnavailable: if the fixture cannot be looked up right now.
        """
        found = True
        if change.fixture_id is not None:
            match = await self._fixtures.by_id(change.fixture_id, change.kickoff)
            if match is None:
                return False
            found = self._database.set_tip_fixture(user_id, tip_id, match.id)
            if found:
                await self._fixtures.follow([match])
        if change.result is not None:
            result = None if change.result == "auto" else change.result
            found = self._database.set_tip_result(user_id, tip_id, result) and found
        return found

    def month_summary(self, user_id: int, month: str | None = None) -> MonthSummary:
        """Totals of a month ("2026-12"; default: the current one) in the site's time zone."""
        month = month or self._day(self._clock()).strftime("%Y-%m")
        slips = [slip for slip in self.list(user_id) if self._month(slip) == month]
        count = Counter(slip.status for slip in slips)
        settled = [slip for slip in slips if slip.status.settled]
        stake = sum(slip.stake_cents for slip in settled)
        payout = sum(slip.payout_cents for slip in settled if slip.status is not TipStatus.LOST)
        return MonthSummary(
            month=month,
            won=count[TipStatus.WON],
            lost=count[TipStatus.LOST],
            void=count[TipStatus.VOID],
            open=len(slips) - len(settled),
            stake_cents=stake,
            payout_cents=payout,
            net_cents=payout - stake,
        )

    def _month(self, slip: SlipView) -> str:
        """Month in which the slip is decided: the last match day, else when it was added."""
        days = [self._day(tip.kickoff) if tip.kickoff else tip.kickoff_date for tip in slip.tips]
        last = max((day for day in days if day), default=self._day(slip.created_at))
        return last.strftime("%Y-%m")

    def _day(self, moment: datetime) -> date:
        return moment.astimezone(self._zone).date()


def _digest(slip: SlipInput) -> str:
    return hashlib.sha256(slip.model_dump_json().encode()).hexdigest()


def bet_label(bet: Bet, text: str = "") -> str:
    """Short German name of a bet, e.g. "Über 2,5"."""
    if bet.market is Market.OVER_UNDER:
        word = "Über" if bet.selection == "over" else "Unter"
        return f"{word} {bet.line}".replace(".", ",")
    if bet.market is Market.BOTH_SCORE:
        return "Beide treffen" if bet.selection == "yes" else "Nicht beide treffen"
    return bet.selection or text


def _default_name(tips: Sequence[Row]) -> str:
    if len(tips) == 1:
        return f"Einzel · {tips[0]['home']} – {tips[0]['away']}"
    return f"Kombi · {len(tips)} Tipps"


_Facts = tuple[MatchFacts | None, bool]


def _slip_view(row: Row, states: dict[str, Match], facts: dict[str, _Facts]) -> SlipView:
    tips = [
        # Nothing stored means that nobody has asked the provider yet.
        _tip_view(tip, states.get(tip["fixture_id"]), facts.get(tip["fixture_id"], (None, True)))
        for tip in row["tips"]
    ]
    return SlipView(
        id=row["id"],
        name=row["name"],
        bookmaker=row["bookmaker"],
        origin=SlipOrigin(row["origin"]),
        ticket=row["ticket"],
        created_at=row["created_at"],
        stake_cents=row["stake_cents"],
        payout_cents=possible_payout(
            row["stake_cents"], row["payout_cents"], [(tip.status, tip.odds) for tip in tips]
        ),
        status=evaluate_slip([tip.status for tip in tips]),
        summary=_summary(tips),
        tips=tips,
    )


def _tip_view(row: Row, match: Match | None, facts: _Facts) -> TipView:
    selection = row["selection"]
    if match and same_sides(row["home"], row["away"], match.home.name, match.away.name) is False:
        selection = mirrored_selection(selection)
    bet = Bet(Market(row["market"]), selection, row["line"])
    manual = TipStatus(row["result"]) if row["result"] else None
    if row["rule"]:
        rule = BetRule.model_validate_json(row["rule"])
        fitting = rule_for_match(rule, row["home"], row["away"], match) if match else rule
        result = evaluate_rule(
            fitting or rule,
            match,
            facts[0],
            manual,
            facts_expected=facts[1],
            sides_clear=fitting is not None,
        )
    else:
        result = evaluate_tip(bet, match, manual)
    return TipView(
        id=row["id"],
        home=match.home.name if match else row["home"],
        away=match.away.name if match else row["away"],
        kickoff=match.kickoff if match else row["kickoff"],
        kickoff_date=row["kickoff_date"],
        label=bet_label(bet, row["text"]),
        odds=row["odds"],
        status=result.status,
        note=result.note,
        manual=manual is not None,
        fixture=FixtureView.of(match) if match else None,
    )


_SUMMARY = (
    (TipStatus.WON, "sitzt", "sitzen"),
    (TipStatus.LOST, "verloren", "verloren"),
    (TipStatus.GOOD, "läuft gut", "laufen gut"),
    (TipStatus.SHAKY, "wackelt", "wackeln"),
    ("not_started", "noch nicht angefangen", "noch nicht angefangen"),
    ("later", "wird nach Abpfiff ausgewertet", "werden nach Abpfiff ausgewertet"),
    ("not_evaluated", "ohne Auswertung", "ohne Auswertung"),
    ("unassigned", "nicht zugeordnet", "nicht zugeordnet"),
    ("manual", "selbst eingetragen", "selbst eingetragen"),
    (TipStatus.VOID, "storniert", "storniert"),
)


def _summary(tips: Iterable[TipView]) -> str:
    """E.g. "1 sitzt · 1 wackelt · 1 noch nicht angefangen"."""
    count = Counter(_summary_group(tip) for tip in tips)
    return " · ".join(
        f"{count[group]} {one if count[group] == 1 else many}"
        for group, one, many in _SUMMARY
        if count[group]
    )


def _summary_group(tip: TipView) -> str:
    """The entry of `_SUMMARY` a tip counts for."""
    if tip.manual:
        return "manual"
    if tip.status is not TipStatus.OPEN:
        return tip.status
    if tip.fixture is None:
        return "unassigned"
    if tip.fixture.status.phase is Phase.UPCOMING:
        return "not_started"
    later = (AFTER_THE_MATCH, WAITING, SECOND_HALF_ONLY)
    return "later" if tip.note in later else "not_evaluated"
