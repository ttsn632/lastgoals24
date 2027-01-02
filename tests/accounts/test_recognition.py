"""From the text of a bet to its result: reading it, loading the facts, settling it."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Callable
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest

from backend.accounts import recognition
from backend.accounts.fixtures import FACTS_REQUESTS_PER_HOUR
from backend.accounts.rules import BetReading
from backend.match_facts import GoalFact, MatchFacts, PlayerFacts
from backend.models import Match, MatchStatus, Score, Side
from backend.providers.base import ProviderError
from tests.accounts.conftest import Site
from tests.accounts.test_assistant import photo, scanned
from tests.accounts.test_slips import game, slip, tip
from tests.conftest import KICKOFF

GULER = "Spieler erzielt 2 oder mehr Tore - reguläre Spielzeit? Tipp: Arda Guler"
DONE = MatchStatus.FINISHED


def reading(market: str = "unclear", **fields: Any) -> dict[str, Any]:
    return dict.fromkeys(BetReading.model_fields) | {"market": market, "period": "regular"} | fields


TWO_GOALS = reading("scorer", player="Arda Guler", operator="at_least", threshold=2)
CORNERS = reading("corners", operator="over", threshold=9.5)


def other(text: str, home: str = "Real Madrid", away: str = "Sevilla") -> dict[str, Any]:
    return tip(home, away, market="other", selection=None, text=text)


def real(score: tuple[int, int] = (2, 0), **extra: Any) -> Match:
    return game("m1", "Real Madrid", "Sevilla", score, **extra)


def facts(**changes: Any) -> MatchFacts:
    values: dict[str, Any] = {
        "score": Score(home=2, away=0),
        "goals": (GoalFact(minute=10, player="g"), GoalFact(minute=70, player="g")),
        "cards": (),
        "corners": Score(home=8, away=3),
        "shots": Score(home=9, away=3),
        "shots_on_target": Score(home=5, away=1),
        "players": (
            PlayerFacts(key="g", side=Side.HOME, names=("Arda Güler",), minutes=90, started=True),
        ),
    }
    return MatchFacts(**(values | changes))


async def read(site: Site) -> None:
    assert site.accounts.bet_reader is not None
    await site.accounts.bet_reader.read_new()


async def one_tip(http: Any) -> dict[str, Any]:
    [view] = (await http.get("/api/app/slips")).json()
    [found] = view["tips"]
    return found  # type: ignore[no-any-return]


async def test_a_goalscorer_bet_settles_itself(site: Site) -> None:
    await site.poll(real((0, 0), status=MatchStatus.SCHEDULED, minute=None))
    fixtures = site.accounts.fixtures
    async with site.user() as http:
        created = await http.post("/api/app/slips", json=slip(other(GULER)))
        assert created.status_code == 201
        assert created.json()["tips"][0]["note"] == "wird nicht automatisch ausgewertet"
        assert site.claude.requests == []  # saving does not wait for Claude

        site.claude.says(TWO_GOALS)
        await read(site)
        await read(site)
        [request] = site.claude.requests  # once per bet
        assert request["model"] == "claude-haiku-5-5"
        assert request["output_config"]["format"]["type"] == "json_schema"
        assert json.loads(request["messages"][0]["content"]) == {
            "home": "Real Madrid",
            "away": "Sevilla",
            "bet": GULER,
        }
        found = await one_tip(http)
        assert (found["label"], found["note"]) == (GULER, "noch nicht angefangen")

        await site.poll(real((1, 0)))
        [view] = (await http.get("/api/app/slips")).json()
        assert view["summary"] == "1 wird nach Abpfiff ausgewertet"
        assert view["tips"][0]["note"] == "wird nach dem Abpfiff ausgewertet"
        await fixtures.load_facts()

        await site.poll(real(status=DONE))
        site.provider.facts = [(real(status=DONE), facts())]
        await fixtures.sync()
        await fixtures.load_facts()
        assert (await one_tip(http))["note"] == "wartet auf die Spieldaten"
        assert site.provider.facts_requests == []  # not right after the final whistle
        site.clock.advance(minutes=10)
        for _ in range(3):
            await fixtures.load_facts()
        assert site.provider.facts_requests == [["m1"]]  # once per match

        found = await one_tip(http)
        assert (found["status"], found["note"]) == ("won", "Arda Güler: 2 Tore")
        # Another bet on the match uses what is stored.
        await http.post("/api/app/slips", json=slip(other("Ecken über 9,5")))
        site.claude.says(CORNERS)
        await read(site)
        await fixtures.load_facts()
        [view, _] = (await http.get("/api/app/slips")).json()
        assert (view["status"], view["tips"][0]["note"]) == ("won", "11 Ecken")
        assert len(site.provider.facts_requests) == 1
        # The user has the last word.
        await http.patch(f"/api/app/tips/{view['tips'][0]['id']}", json={"result": "lost"})
        [view, _] = (await http.get("/api/app/slips")).json()
        assert (view["status"], view["tips"][0]["manual"]) == ("lost", True)


async def test_an_unclear_bet_stays_with_the_user(site: Site) -> None:
    await site.poll(real(status=DONE))
    async with site.user() as http:
        await http.post("/api/app/slips", json=slip(other("Spezialwette 4711")))
        site.claude.says(reading())
        await read(site)
        await read(site)
        assert len(site.claude.requests) == 1
        found = await one_tip(http)
        assert (found["status"], found["note"]) == ("open", "wird nicht automatisch ausgewertet")
        site.clock.advance(hours=1)
        await site.accounts.fixtures.load_facts()
    assert site.provider.facts_requests == []


async def test_what_is_never_sent_to_claude(site: Site) -> None:
    async with site.user() as http:
        await http.post("/api/app/slips", json=slip(tip("A", "B")))
        for text in ("Torschütze mit sehr langem Namen…", "Ecken über ..."):
            await http.post("/api/app/slips", json=slip(other(text)))
        view = (await http.post("/api/app/slips", json=slip(other("Ecken")))).json()
        await http.patch(f"/api/app/tips/{view['tips'][0]['id']}", json={"result": "won"})
        await read(site)
    assert site.claude.requests == []


async def test_a_failing_claude_is_asked_again_later(
    site: Site, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with site.user() as http:
        await http.post("/api/app/slips", json=slip(other(GULER)))
        site.claude.replies = [529]
        await read(site)
        await read(site)
        assert len(site.claude.requests) == 1  # pauses first
        assert site.accounts.database.usage(1, "2026-12-25", recognition.BET) == 0
        assert site.accounts.bet_reader is not None
        site.accounts.bet_reader._paused_until = 0
        site.claude.says(TWO_GOALS)
        await read(site)
        await site.poll(real())
        [row] = site.accounts.database.slips(1)
        assert json.loads(row["tips"][0]["rule"])["player"] == "Arda Guler"


async def test_the_daily_limit_of_one_user_does_not_stop_others(
    make_site: Callable[..., Site],
) -> None:
    site = make_site(bet_daily_limit=2)
    async with site.user() as http, site.user("b@example.com") as other_user:
        await other_user.post("/api/app/slips", json=slip(other("Ecken")))
        await http.post("/api/app/slips", json=slip(*[other("Ecken")] * 3))
        for _ in range(3):
            site.claude.says(reading())
        for _ in range(3):
            await read(site)
        assert len(site.claude.requests) == 3
        site.clock.advance(days=1)
        site.claude.says(reading())
        await read(site)
        assert len(site.claude.requests) == 4


async def test_without_a_key_nothing_is_read(make_site: Callable[..., Site]) -> None:
    assert make_site(anthropic_api_key="").accounts.bet_reader is None


async def test_missing_facts_are_asked_for_twice_more(site: Site) -> None:
    await site.poll(real(status=DONE))
    fixtures = site.accounts.fixtures
    async with site.user() as http:
        await http.post("/api/app/slips", json=slip(other("Ecken über 9,5")))
        site.claude.says(CORNERS)
        await read(site)
        site.provider.facts = [(real(status=DONE), facts(corners=None))]
        await fixtures.load_facts()
        asked = []
        for minutes in (10, 59, 1, 11 * 60, 60, 24 * 60):
            site.clock.advance(minutes=minutes)
            await fixtures.load_facts()
            asked.append(len(site.provider.facts_requests))
        assert asked == [1, 1, 2, 2, 3, 3]
        found = await one_tip(http)
        assert found["status"] == "open"
        assert found["note"] == "keine Statistik, trag das Ergebnis selbst ein"


async def test_bets_on_the_score_need_no_request(site: Site) -> None:
    await site.poll(real(status=DONE, halftime_score=Score(home=0, away=0)))
    async with site.user() as http:
        await http.post("/api/app/slips", json=slip(other("Halbzeit/Endstand X/1")))
        half = {"half_time_selection": "X", "selection": "1"}
        site.claude.says(reading("half_time_full_time", **half))
        await read(site)
        await site.accounts.fixtures.sync()
        site.clock.advance(days=1)
        await site.accounts.fixtures.load_facts()
        for _ in range(2):  # from the live list, then as stored
            found = await one_tip(http)
            assert (found["status"], found["note"]) == ("won", "Halbzeit 0:0")
            await site.poll()
    assert site.provider.facts_requests == []


async def test_requests_for_facts_are_limited_and_shared(
    site: Site, monkeypatch: pytest.MonkeyPatch
) -> None:
    names = [f"Team{number}" for number in range(25)]
    games = [game(f"g{n}", name, "Gegner", status=DONE) for n, name in enumerate(names)]
    await site.poll(*games)

    async def fail(match_ids: list[str]) -> Any:
        site.provider.facts_requests.append(match_ids)
        raise ProviderError("down")

    monkeypatch.setattr(site.provider, "fetch_facts", fail)
    async with site.user() as http:
        for start in (0, 13):
            tips = [
                other("Ecken über 9,5", name, "Gegner") | {"fixture_id": f"g{start + n}"}
                for n, name in enumerate(names[start : start + 13])
            ]
            await http.post("/api/app/slips", json=slip(*tips))
        for _ in names:
            site.claude.says(CORNERS)
        await read(site)
        await read(site)
        await site.accounts.fixtures.load_facts()
        site.clock.advance(minutes=10)
        for _ in range(3):
            await site.accounts.fixtures.load_facts()
        assert [len(ids) for ids in site.provider.facts_requests] == [20, 5]
        for _ in range(FACTS_REQUESTS_PER_HOUR + 5):
            site.accounts.database._db.execute(
                "UPDATE match_facts SET next_try = ?", (KICKOFF.isoformat(),)
            )
            await site.accounts.fixtures.load_facts()
        assert len(site.provider.facts_requests) == FACTS_REQUESTS_PER_HOUR


async def test_a_photo_keeps_the_whole_text_of_a_bet(site: Site) -> None:
    [first, *_] = scanned()["tips"]
    bet = first | {"market": "other", "selection": None}
    async with site.user() as http:
        site.claude.says(scanned(tips=[bet | {"text": "x" * 150}, bet | {"text": "y" * 300}]))
        draft = (await http.post("/api/app/slips/scan", content=photo())).json()
        fits, cut = (found["text"] for found in draft["tips"])
        assert fits == "x" * 150
        assert len(cut) == 200 and cut.endswith("…")
        saved = await http.post("/api/app/slips", json=slip(other(fits), other(cut)))
        assert saved.status_code == 201


async def test_open_bets_from_before_the_rules_are_read_once(
    make_site: Callable[..., Site], tmp_path: Path
) -> None:
    site = make_site()
    async with site.user() as http:
        tips = [other(GULER), other("z" * 80), tip("A", "B")]
        await http.post("/api/app/slips", json=slip(*tips))
        session = http.headers["Authorization"]
    old = sqlite3.connect(tmp_path / "app.sqlite")
    old.executescript(
        "DROP TABLE match_facts; ALTER TABLE tips DROP COLUMN rule;"
        "ALTER TABLE tips DROP COLUMN rule_tried; PRAGMA user_version = 4;"
    )
    old.close()

    site = make_site()
    site.claude.says(TWO_GOALS)
    await read(site)
    await read(site)
    assert len(site.claude.requests) == 1  # not the text that may have been cut off
    async with site.visitor() as http:
        http.headers["Authorization"] = session
        assert len((await http.get("/api/app/slips")).json()) == 1


async def test_deleting_a_slip_forgets_the_facts(site: Site) -> None:
    await site.poll(real(status=DONE))
    async with site.user() as http:
        view = (await http.post("/api/app/slips", json=slip(other("Ecken über 9,5")))).json()
        site.claude.says(CORNERS)
        await read(site)
        site.provider.facts = [(real(status=DONE), facts())]
        await site.accounts.fixtures.load_facts()
        site.clock.advance(minutes=10)
        await site.accounts.fixtures.load_facts()
        assert site.accounts.fixtures.facts(["m1"])["m1"] == (facts(), False)
        await http.delete(f"/api/app/slips/{view['id']}")
        assert site.accounts.fixtures.facts(["m1"]) == {}


async def test_an_old_match_is_asked_for_at_once(site: Site) -> None:
    kickoff = KICKOFF - timedelta(days=1)
    old = real(status=DONE, kickoff=kickoff)
    site.provider.days[kickoff.date()] = [old]
    site.provider.facts = [(old, facts())]
    async with site.user() as http:
        body = slip(other(GULER) | {"kickoff": kickoff.isoformat()})
        await http.post("/api/app/slips", json=body)
        site.claude.says(TWO_GOALS)
        await read(site)
        await site.accounts.fixtures.load_facts()
        assert (await one_tip(http))["status"] == "won"
