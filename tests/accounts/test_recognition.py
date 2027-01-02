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
from backend.match_facts import CardFact, GoalFact, MatchFacts, PlayerFacts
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


async def test_old_bets_are_read_only_if_claude_has_seen_them(
    make_site: Callable[..., Site], tmp_path: Path
) -> None:
    site = make_site()
    async with site.user() as http:
        for origin in ("photo", "manual", "account"):
            tips = [other(f"Ecken {origin}"), other("z" * 80), tip("A", "B")]
            await http.post("/api/app/slips", json=slip(*tips, origin=origin))
        session = http.headers["Authorization"]
    old = sqlite3.connect(tmp_path / "app.sqlite")
    old.executescript(
        "DROP TABLE match_facts; ALTER TABLE tips DROP COLUMN rule;"
        "ALTER TABLE tips DROP COLUMN rule_tried; PRAGMA user_version = 4;"
    )
    old.close()

    def sent() -> list[str]:
        contents = [request["messages"][0]["content"] for request in site.claude.requests]
        return sorted(json.loads(content)["bet"] for content in contents)

    site = make_site()
    for _ in range(3):
        site.claude.says(reading())
    await read(site)
    await read(site)
    assert sent() == ["Ecken account", "Ecken photo"]
    async with site.visitor() as http:
        http.headers["Authorization"] = session
        assert len((await http.get("/api/app/slips")).json()) == 3
        await http.post("/api/app/slips", json=slip(other("Ecken neu"), origin="manual"))
        await read(site)
    assert sent() == ["Ecken account", "Ecken neu", "Ecken photo"]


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
        assert site.accounts.fixtures.facts(["m1"])["m1"][0] == facts()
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


async def test_only_missing_data_of_an_open_bet_is_asked_for_again(site: Site) -> None:
    await site.poll(real(status=DONE))
    fixtures = site.accounts.fixtures
    asked = site.provider.facts_requests
    site.provider.facts = [(real(status=DONE), facts(corners=None))]
    async with site.user() as http:
        await http.post("/api/app/slips", json=slip(other(GULER)))
        site.claude.says(TWO_GOALS)
        await read(site)
        await fixtures.load_facts()
        site.clock.advance(minutes=10)
        await fixtures.load_facts()
        assert (await one_tip(http))["status"] == "won"
        for _ in range(3):
            site.clock.advance(hours=13)
            await fixtures.load_facts()
        assert len(asked) == 1  # the corners are missing, but nobody bet on them

        # A later slip needs them and may use the tries that are left.
        await http.post("/api/app/slips", json=slip(other("Ecken über 9,5")))
        site.claude.says(CORNERS)
        await read(site)
        [view, _] = (await http.get("/api/app/slips")).json()
        assert view["tips"][0]["note"] == "wartet auf die Spieldaten"
        await fixtures.load_facts()
        assert len(asked) == 2
        # Once the user has settled it, nobody needs them any more.
        address = f"/api/app/tips/{view['tips'][0]['id']}"
        await http.patch(address, json={"result": "won"})
        site.clock.advance(hours=13)
        await fixtures.load_facts()
        assert len(asked) == 2
        await http.patch(address, json={"result": "auto"})
        for _ in range(3):
            await fixtures.load_facts()
            site.clock.advance(hours=13)
        assert len(asked) == 3
        [view, _] = (await http.get("/api/app/slips")).json()
        assert view["tips"][0]["note"] == "keine Statistik, trag das Ergebnis selbst ein"


async def test_a_bet_more_data_cannot_settle_is_left_to_the_user_at_once(site: Site) -> None:
    await site.poll(real(status=DONE))
    site.provider.facts = [(real(status=DONE), facts(corners=None))]
    async with site.user() as http:
        await http.post("/api/app/slips", json=slip(other("Torschütze Ronaldo")))
        ronaldo = {"player": "Ronaldo", "operator": "at_least", "threshold": 1}
        site.claude.says(reading("scorer", **ronaldo))
        await read(site)
        await site.accounts.fixtures.load_facts()
        site.clock.advance(minutes=10)
        await site.accounts.fixtures.load_facts()
        note = "Spieler nicht eindeutig gefunden, trag das Ergebnis selbst ein"
        assert (await one_tip(http))["note"] == note
        site.clock.advance(hours=2)
        await site.accounts.fixtures.load_facts()
    assert len(site.provider.facts_requests) == 1


async def test_a_failed_request_is_repeated_for_any_open_bet(
    site: Site, monkeypatch: pytest.MonkeyPatch
) -> None:
    await site.poll(real(status=DONE))
    site.provider.facts = [(real(status=DONE), facts())]
    fixtures = site.accounts.fixtures

    async def fail(match_ids: list[str]) -> Any:
        raise ProviderError("down")

    async with site.user() as http:
        await http.post("/api/app/slips", json=slip(other(GULER)))
        site.claude.says(TWO_GOALS)
        await read(site)
        await fixtures.load_facts()
        site.clock.advance(minutes=10)
        with monkeypatch.context() as patch:
            patch.setattr(site.provider, "fetch_facts", fail)
            await fixtures.load_facts()
        assert (await one_tip(http))["note"] == "wartet auf die Spieldaten"
        site.clock.advance(hours=1)
        await fixtures.load_facts()
        assert (await one_tip(http))["status"] == "won"


@pytest.mark.parametrize(
    ("home", "away", "status", "note"),
    [
        ("Sevilla", "Real Madrid", "won", "8 Ecken"),
        ("Foo", "Bar", "open", "Heim- und Auswärtsteam nicht eindeutig, "),
    ],
)
async def test_a_bet_follows_its_team_to_a_match_chosen_by_hand(
    site: Site, home: str, away: str, status: str, note: str
) -> None:
    """The fixture is Real Madrid - Sevilla, the bet is on the second printed team."""
    await site.poll(real(status=DONE))
    site.provider.facts = [(real(status=DONE), facts())]
    corners = reading("corners", team="away", operator="over", threshold=4.5)
    async with site.user() as http:
        body = slip(other(f"Ecken {away} über 4,5", home, away))
        view = (await http.post("/api/app/slips", json=body)).json()
        assert view["tips"][0]["fixture"] is None
        site.claude.says(corners)
        await read(site)
        chosen = {"fixture_id": "m1", "kickoff": KICKOFF.isoformat()}
        await http.patch(f"/api/app/tips/{view['tips'][0]['id']}", json=chosen)
        await site.accounts.fixtures.load_facts()
        site.clock.advance(minutes=10)
        await site.accounts.fixtures.load_facts()
        found = await one_tip(http)
        assert found["status"] == status
        assert found["note"].startswith(note)
    assert len(site.provider.facts_requests) == (status == "won")


async def test_a_simple_bet_follows_its_team_too(site: Site) -> None:
    await site.poll(real(status=DONE))
    async with site.user() as http:
        view = (await http.post("/api/app/slips", json=slip(tip("Sevilla", "Real Madrid")))).json()
        chosen = {"fixture_id": "m1", "kickoff": KICKOFF.isoformat()}
        await http.patch(f"/api/app/tips/{view['tips'][0]['id']}", json=chosen)
        found = await one_tip(http)
        assert (found["home"], found["label"], found["status"]) == ("Real Madrid", "2", "lost")


async def test_a_reversed_slip_saved_with_its_match_counts_in_the_printed_order(
    site: Site,
) -> None:
    """The slip says Sevilla - Real Madrid, the match is Real Madrid - Sevilla."""
    await site.poll(real((0, 2), status=DONE))
    async with site.user() as http:
        printed = ("Handicap 0:1 Tipp 1", "Sevilla", "Real Madrid")
        tips = [other(*printed), tip("Sevilla", "Real Madrid", "1")]
        body = slip(*(found | {"fixture_id": "m1"} for found in tips))
        await http.post("/api/app/slips", json=body)
        site.claude.says(reading("handicap", home_goals=0, away_goals=1, selection="1"))
        await read(site)
        [request] = site.claude.requests
        sent = json.loads(request["messages"][0]["content"])
        assert (sent["home"], sent["away"]) == ("Sevilla", "Real Madrid")
        [view] = (await http.get("/api/app/slips")).json()
        assert [found["fixture"]["id"] for found in view["tips"]] == ["m1", "m1"]
        assert [found["status"] for found in view["tips"]] == ["won", "won"]


async def test_cards_wait_for_the_players(site: Site) -> None:
    """Without them nobody knows whether a card was for somebody on the pitch."""
    await site.poll(real(status=DONE))
    fixtures = site.accounts.fixtures
    cards = (CardFact(side=Side.HOME, minute=30, player="g", kind="yellow"),)
    site.provider.facts = [(real(status=DONE), facts(cards=cards, players=()))]
    async with site.user() as http:
        await http.post("/api/app/slips", json=slip(other("Karten über 0,5")))
        site.claude.says(reading("cards", card="any", operator="over", threshold=0.5))
        await read(site)
        await fixtures.load_facts()
        site.clock.advance(minutes=10)
        await fixtures.load_facts()
        assert (await one_tip(http))["note"] == "wartet auf die Spieldaten"
        site.provider.facts = [(real(status=DONE), facts(cards=cards))]
        site.clock.advance(hours=1)
        await fixtures.load_facts()
        found = await one_tip(http)
        assert (found["status"], found["note"]) == ("won", "1 Karte")
