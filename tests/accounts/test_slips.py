"""Filing slips, following their matches, and keeping users apart."""

from __future__ import annotations

import asyncio
import sqlite3
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import pytest

from backend.accounts import slips
from backend.accounts.bookmakers import canonical_bookmaker
from backend.accounts.fixtures import REQUESTS_PER_HOUR
from backend.models import Match, MatchStatus, Score, Team
from backend.providers.base import ProviderError
from tests.accounts.conftest import Site
from tests.conftest import KICKOFF, NOW, make_match

TOMORROW = KICKOFF + timedelta(days=1)


def game(id: str, home: str, away: str, score: tuple[int, int] = (0, 0), **extra: Any) -> Match:
    return make_match(
        id=id,
        home=Team(name=home),
        away=Team(name=away),
        score=Score(home=score[0], away=score[1]),
        **extra,
    )


def tip(home: str, away: str, selection: str = "1", **extra: Any) -> dict[str, Any]:
    kickoff = KICKOFF.isoformat()
    base = {"home": home, "away": away, "market": "1x2", "selection": selection, "odds": 2.0}
    return base | {"kickoff": kickoff} | extra


def slip(*tips: dict[str, Any], **extra: Any) -> dict[str, Any]:
    return {"stake_cents": 1000, "payout_cents": 5090, "tips": list(tips)} | extra


async def test_a_slip_follows_its_matches(site: Site) -> None:
    done = MatchStatus.FINISHED
    await site.poll(
        game("m1", "Arsenal", "Chelsea", (2, 0), status=done),
        game("m2", "Liverpool", "Everton", (1, 1)),
        game("m3", "Manchester City", "Tottenham", status=MatchStatus.SCHEDULED, minute=None),
    )
    async with site.user() as http:
        over = {"market": "over_under", "selection": "over", "line": 2.5}
        both = {"market": "btts", "selection": "yes"}
        body = slip(
            tip("ARSENAL", "CHELSEA"),
            tip("LIVERPOOL", "EVERTON", **over),
            tip("MAN CITY", "SPURS", **both),
        )
        created = await http.post("/api/app/slips", json=body)
        assert created.status_code == 201
        view = created.json()
        assert view["name"] == "Kombi · 3 Tipps"
        assert view["status"] == "shaky"
        assert view["summary"] == "1 sitzt · 1 wackelt · 1 noch nicht angefangen"
        assert [t["label"] for t in view["tips"]] == ["1", "Über 2,5", "Beide treffen"]
        assert [t["fixture"]["id"] for t in view["tips"]] == ["m1", "m2", "m3"]
        assert view["tips"][1]["note"] == "noch 1 Tor nötig"

        await site.poll(
            game("m1", "Arsenal", "Chelsea", (2, 0), status=done),
            game("m2", "Liverpool", "Everton", (2, 1), status=done),
            game("m3", "Manchester City", "Tottenham", (1, 1), status=done),
        )
        [view] = (await http.get("/api/app/slips")).json()
        assert (view["status"], view["payout_cents"]) == ("won", 5090)


async def test_results_stay_when_matches_leave_the_list(site: Site) -> None:
    await site.poll(game("m1", "Arsenal", "Chelsea", (1, 0), status=MatchStatus.FINISHED))
    async with site.user() as http:
        await http.post("/api/app/slips", json=slip(tip("Arsenal", "Chelsea")))
        await site.accounts.fixtures.sync()
        site.clock.advance(days=1)
        await site.poll()
        await site.accounts.fixtures.sync()
        [view] = (await http.get("/api/app/slips")).json()
    assert view["status"] == "won"
    assert view["tips"][0]["fixture"]["score"] == {"home": 1, "away": 0}
    assert site.provider.requests == []  # nothing had to be asked for


async def test_a_match_missed_during_downtime_is_fetched_sparingly(site: Site) -> None:
    await site.poll(game("m1", "Arsenal", "Chelsea", (1, 0)))
    async with site.user() as http:
        await http.post("/api/app/slips", json=slip(tip("Arsenal", "Chelsea")))
        await site.poll()
        await site.accounts.fixtures.sync()
        await site.accounts.fixtures.sync()
        assert site.provider.requests == [["m1"]]  # not again within ten minutes
        site.provider.results = [
            game("m1", "Arsenal", "Chelsea", (1, 2), status=MatchStatus.FINISHED)
        ]
        site.clock.advance(minutes=11)
        await site.accounts.fixtures.sync()
        [view] = (await http.get("/api/app/slips")).json()
        assert view["status"] == "lost"
        site.clock.advance(hours=1)
        await site.accounts.fixtures.sync()
        assert len(site.provider.requests) == 2  # final: never asked again


async def test_extra_time_is_remembered_as_such(site: Site) -> None:
    cup = {"status": MatchStatus.FINISHED, "fulltime_score": Score(home=1, away=1)}
    await site.poll(game("m1", "Arsenal", "Chelsea", (2, 1), **cup))
    async with site.user() as http:
        await http.post("/api/app/slips", json=slip(tip("Arsenal", "Chelsea", "X")))
        assert "fulltime_score" not in (await http.get("/api/matches")).json()["matches"][0]
        for matches in ([game("m1", "Arsenal", "Chelsea", (2, 1), **cup)], []):
            await site.poll(*matches)
            [view] = (await http.get("/api/app/slips")).json()
            assert view["status"] == "won"


async def test_other_days_are_loaded_once(site: Site) -> None:
    site.provider.days[date(2026, 12, 26)] = [
        game("t1", "Arsenal", "Chelsea", kickoff=TOMORROW, status=MatchStatus.SCHEDULED)
    ]
    async with site.user() as http:
        body = slip(tip("Arsenal", "Chelsea", kickoff=TOMORROW.isoformat()))
        for _ in range(2):
            view = (await http.post("/api/app/slips", json=body)).json()
            assert view["tips"][0]["fixture"]["id"] == "t1"
            assert view["status"] == "open"
        found = await http.get("/api/app/fixtures", params={"day": "2026-12-26", "q": "chel"})
        assert [fixture["id"] for fixture in found.json()] == ["t1"]
        assert site.provider.requests == [date(2026, 12, 26)]
        # Days far away never cost a request.
        for day in ("2030-01-01", "2020-01-01"):
            assert (await http.get("/api/app/fixtures", params={"day": day})).json() == []
        assert len(site.provider.requests) == 1


async def test_a_failing_provider_leaves_the_tip_unassigned(
    site: Site, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = 0

    async def fail(_: date) -> list[Match]:
        nonlocal calls
        calls += 1
        raise ProviderError("down")

    monkeypatch.setattr(site.provider, "fetch_day", fail)
    async with site.user() as http:
        body = slip(tip("Arsenal", "Chelsea", kickoff=TOMORROW.isoformat()))
        for _ in range(2):
            view = (await http.post("/api/app/slips", json=body)).json()
            assert view["tips"][0]["fixture"] is None
    assert calls == 1


async def test_day_requests_are_limited_for_the_whole_site(site: Site) -> None:
    days = [date(2026, 12, 26) + timedelta(days=offset) for offset in range(8)]
    for day in days:
        kickoff = TOMORROW + (day - days[0])
        site.provider.days[day] = [
            game(f"d{day}", "Arsenal", "Chelsea", kickoff=kickoff, status=MatchStatus.SCHEDULED)
        ]
    async with site.user() as http, site.user("b@example.com") as other:
        for number in range(REQUESTS_PER_HOUR):
            visitor = http if number % 2 else other
            params = {"day": str(days[1 + number % 7])}
            assert (await visitor.get("/api/app/fixtures", params=params)).status_code == 200
        assert len(site.provider.requests) == REQUESTS_PER_HOUR

        params = {"day": str(days[0])}
        refused = await http.get("/api/app/fixtures", params=params)
        assert refused.status_code == 503 and "später" in refused.json()["detail"]
        body = slip(tip("Arsenal", "Chelsea", kickoff=TOMORROW.isoformat(), fixture_id="x"))
        created = await http.post("/api/app/slips", json=body)
        assert created.status_code == 201
        [unassigned] = created.json()["tips"]
        assert unassigned["fixture"] is None
        change = {"fixture_id": "x", "kickoff": TOMORROW.isoformat()}
        changed = await http.patch(f"/api/app/tips/{unassigned['id']}", json=change)
        assert changed.status_code == 503
        # A day that is still cached, and today's matches, need no request.
        cached = await http.get("/api/app/fixtures", params={"day": str(days[1 + 29 % 7])})
        assert len(cached.json()) == 1
        await site.poll(game("m1", "Arsenal", "Chelsea"))
        assert len((await http.get("/api/app/fixtures", params={"day": "2026-12-25"})).json()) == 1
    assert len(site.provider.requests) == REQUESTS_PER_HOUR


async def test_saving_confirmed_matches_needs_no_request(
    site: Site, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Also with more days than the cache holds, and while the provider is down."""
    kickoffs = [TOMORROW + timedelta(days=offset) for offset in range(8)]
    for number, kickoff in enumerate(kickoffs):
        site.provider.days[kickoff.date()] = [
            game(f"d{number}", "Arsenal", "Chelsea", kickoff=kickoff, status=MatchStatus.SCHEDULED)
        ]

    async def fail(_: date) -> list[Match]:
        raise ProviderError("down")

    async with site.user() as http:
        for kickoff in kickoffs:
            found = await http.get("/api/app/fixtures", params={"day": str(kickoff.date())})
            assert len(found.json()) == 1
        monkeypatch.setattr(site.provider, "fetch_day", fail)
        tips = [
            tip("Arsenal", "Chelsea", kickoff=kickoff.isoformat(), fixture_id=f"d{number}")
            for number, kickoff in enumerate(kickoffs[1:], start=1)
        ]
        view = (await http.post("/api/app/slips", json=slip(*tips))).json()
        assert [t["fixture"]["id"] for t in view["tips"]] == [f"d{n}" for n in range(1, 8)]
        change = {"fixture_id": "d0", "kickoff": kickoffs[0].isoformat()}
        changed = await http.patch(f"/api/app/tips/{view['tips'][0]['id']}", json=change)
        assert changed.status_code == 204


async def test_filing_a_slip_never_brings_back_an_older_state(site: Site) -> None:
    """The day was cached while the match was running; its result is known since."""
    site.clock.now = datetime(2026, 12, 25, 23, 10, tzinfo=UTC)  # 00:10 in Berlin
    kickoff = datetime(2026, 12, 25, 21, 30, tzinfo=UTC)
    site.provider.days[date(2026, 12, 25)] = [
        game("m1", "Arsenal", "Chelsea", (1, 0), kickoff=kickoff)
    ]
    site.provider.results = [
        game("m1", "Arsenal", "Chelsea", (1, 2), kickoff=kickoff, status=MatchStatus.FINISHED)
    ]
    body = slip(tip("Arsenal", "Chelsea", kickoff=kickoff.isoformat()))
    async with site.user() as first, site.user("b@example.com") as second:
        assert (await first.post("/api/app/slips", json=body)).json()["status"] == "lost"
        site.clock.advance(hours=5)
        assert (await second.post("/api/app/slips", json=body)).json()["status"] == "lost"
        [view] = (await first.get("/api/app/slips")).json()
        assert view["status"] == "lost"
        assert view["tips"][0]["fixture"]["score"] == {"home": 1, "away": 2}


async def test_a_match_no_tip_is_on_any_more_is_forgotten(site: Site) -> None:
    """Its stored state is not kept up to date, so it must not win later on."""
    await site.poll(
        game("m1", "Arsenal", "Chelsea", (1, 0)), game("m2", "Liverpool", "Everton", (1, 0))
    )
    async with site.user() as http:
        view = (await http.post("/api/app/slips", json=slip(tip("Arsenal", "Chelsea")))).json()
        change = {"fixture_id": "m2", "kickoff": KICKOFF.isoformat()}
        changed = await http.patch(f"/api/app/tips/{view['tips'][0]['id']}", json=change)
        assert changed.status_code == 204
        [view] = (await http.get("/api/app/slips")).json()
        assert view["tips"][0]["fixture"]["id"] == "m2"
        await site.poll()
        assert set(site.accounts.fixtures.states(["m1", "m2"])) == {"m2"}


async def test_looking_up_results_is_limited_too(site: Site) -> None:
    """Filing and deleting the same slip again and again must not ask every time."""
    yesterday = KICKOFF - timedelta(days=1)
    late = game("y1", "Arsenal", "Chelsea", kickoff=yesterday, status=MatchStatus.POSTPONED)
    site.provider.days[yesterday.date()] = [late]
    async with site.user() as http:
        body = slip(tip("Arsenal", "Chelsea", kickoff=yesterday.isoformat()))
        for _ in range(REQUESTS_PER_HOUR + 5):
            view = (await http.post("/api/app/slips", json=body)).json()
            assert view["tips"][0]["fixture"]["id"] == "y1"
            await http.delete(f"/api/app/slips/{view['id']}")
    assert site.provider.requests.count(["y1"]) == REQUESTS_PER_HOUR


async def test_a_walkover_stays_open_until_the_user_settles_it(site: Site) -> None:
    walkover = {"status": MatchStatus.FINISHED, "score_counts": False}
    await site.poll(game("m1", "Arsenal", "Chelsea", (3, 0), **walkover))
    async with site.user() as http:
        await http.post("/api/app/slips", json=slip(tip("Arsenal", "Chelsea")))
        assert "score_counts" not in (await http.get("/api/matches")).json()["matches"][0]
        for matches in ([game("m1", "Arsenal", "Chelsea", (3, 0), **walkover)], []):
            await site.poll(*matches)
            [view] = (await http.get("/api/app/slips")).json()
            assert (view["status"], view["summary"]) == ("open", "1 ohne Auswertung")
            assert "trag es selbst ein" in view["tips"][0]["note"]
        await http.patch(f"/api/app/tips/{view['tips'][0]['id']}", json={"result": "void"})
        [view] = (await http.get("/api/app/slips")).json()
        assert (view["status"], view["summary"]) == ("void", "1 selbst eingetragen")


async def test_the_summary_names_every_kind_of_open_tip(site: Site) -> None:
    await site.poll(
        game("m1", "Arsenal", "Chelsea", (1, 0)),
        game("m2", "Liverpool", "Everton", status=MatchStatus.SCHEDULED, minute=None),
    )
    other = {"market": "other", "selection": None, "text": "Handicap"}
    async with site.user() as http:
        tips = [
            tip("Arsenal", "Chelsea", **other),
            tip("Liverpool", "Everton", **other),
            tip("Foo", "Bar"),
            tip("Foo", "Baz"),
        ]
        view = (await http.post("/api/app/slips", json=slip(*tips))).json()
        await http.patch(f"/api/app/tips/{view['tips'][3]['id']}", json={"result": "won"})
        [view] = (await http.get("/api/app/slips")).json()
    assert view["summary"] == (
        "1 noch nicht angefangen · 1 ohne Auswertung · 1 nicht zugeordnet · 1 selbst eingetragen"
    )


async def test_choosing_the_match_and_the_result_by_hand(site: Site) -> None:
    await site.poll(game("m1", "Al Ahly", "Zamalek", (0, 1)))
    async with site.user() as http:
        other = {"market": "other", "selection": None, "text": "Handicap 0:1 Tipp 1"}
        body = slip(tip("Ahli Kairo", "Samalik"), tip("Arsenal", "Chelsea", **other))
        view = (await http.post("/api/app/slips", json=body)).json()
        first, second = view["tips"]
        assert (first["fixture"], first["note"]) == (None, "kein Spiel zugeordnet")
        assert second["label"] == "Handicap 0:1 Tipp 1"

        async def change(tip_id: int, **values: Any) -> int:
            return (await http.patch(f"/api/app/tips/{tip_id}", json=values)).status_code

        chosen = {"fixture_id": "m1", "kickoff": KICKOFF.isoformat()}
        assert await change(first["id"], **chosen) == 204
        assert await change(first["id"], fixture_id="nope") == 404
        assert await change(second["id"], result="won") == 204
        assert await change(second["id"], result="great") == 422
        [view] = (await http.get("/api/app/slips")).json()
        assert [t["status"] for t in view["tips"]] == ["shaky", "won"]
        assert [t["manual"] for t in view["tips"]] == [False, True]
        assert view["tips"][0]["home"] == "Al Ahly"
        assert await change(second["id"], result="auto") == 204
        [view] = (await http.get("/api/app/slips")).json()
        assert view["tips"][1]["status"] == "open"


async def test_users_never_reach_each_others_slips(site: Site) -> None:
    async with site.user("a@example.com") as owner, site.user("b@example.com") as other:
        view = (await owner.post("/api/app/slips", json=slip(tip("Arsenal", "Chelsea")))).json()
        assert (await other.get("/api/app/slips")).json() == []
        assert (await other.delete(f"/api/app/slips/{view['id']}")).status_code == 404
        change = await other.patch(f"/api/app/tips/{view['tips'][0]['id']}", json={"result": "won"})
        assert change.status_code == 404
        [kept] = (await owner.get("/api/app/slips")).json()
        assert kept["tips"][0]["status"] == "open"
        assert (await owner.delete(f"/api/app/slips/{view['id']}")).status_code == 204
        assert (await owner.get("/api/app/slips")).json() == []


@pytest.mark.parametrize(
    "change",
    [
        {"tips": []},
        {"tips": [tip("Arsenal", "Chelsea")] * 21},
        {"stake_cents": -1},
        {"tips": [tip("", "Chelsea")]},
        {"tips": [tip("Arsenal", "Chelsea", "over")]},
        {"tips": [tip("Arsenal", "Chelsea", market="over_under", selection="over", line=2)]},
        {"tips": [tip("Arsenal", "Chelsea", market="other", selection=None)]},
        {"tips": [tip("Arsenal", "Chelsea", odds=0.5)]},
        {"tips": [tip("Arsenal", "Chelsea", kickoff="2026-12-25T14:30:00")]},  # no time zone
    ],
)
async def test_invalid_slips_are_refused(site: Site, change: dict[str, Any]) -> None:
    async with site.user() as http:
        body = slip(tip("Arsenal", "Chelsea")) | change
        assert (await http.post("/api/app/slips", json=body)).status_code == 422
        assert (await http.get("/api/app/slips")).json() == []


async def test_month_summary_counts_decided_slips_of_the_month(site: Site) -> None:
    async with site.user() as http:

        async def add(result: str | None, kickoff: str, stake: int, payout: int) -> None:
            body = slip(tip("A", "B", kickoff=kickoff), stake_cents=stake, payout_cents=payout)
            view = (await http.post("/api/app/slips", json=body)).json()
            if result:
                await http.patch(f"/api/app/tips/{view['tips'][0]['id']}", json={"result": result})

        await add("won", "2026-12-05T15:00:00Z", 1000, 2500)
        await add("lost", "2026-12-06T15:00:00Z", 700, 9900)
        await add("void", "2026-12-07T15:00:00Z", 300, 900)
        await add(None, "2026-12-27T15:00:00Z", 500, 1000)
        await add("won", "2026-11-30T22:00:00Z", 100, 200)  # still November in Berlin
        await add("won", "2026-11-30T23:30:00Z", 100, 200)  # already December in Berlin
    book = site.accounts.book
    december = book.month_summary(1)
    assert december.model_dump() == {
        "month": "2026-12",
        "won": 2,
        "lost": 1,
        "void": 1,
        "open": 1,
        "stake_cents": 2100,
        "payout_cents": 3000,
        "net_cents": 900,
    }
    assert book.month_summary(1, "2026-11").won == 1
    assert NOW.month == 12


async def test_a_slip_remembers_where_it_was_placed(site: Site) -> None:
    async with site.user() as http:
        choices = (await http.get("/api/app/account")).json()["bookmakers"]
        assert choices[0] == "Tipico"
        assert choices[-1] == "Wettbüro/Papierschein"

        photo = {"bookmaker": " tipico  Sportwetten ", "origin": "photo", "ticket": " 48213-77 "}
        for extra in (photo, {}):
            body = slip(tip("Arsenal", "Chelsea"), **extra)
            assert (await http.post("/api/app/slips", json=body)).status_code == 201
        by_hand, scanned = (await http.get("/api/app/slips")).json()
        keys = ("bookmaker", "origin", "ticket")
        assert [scanned[key] for key in keys] == ["Tipico", "photo", "48213-77"]
        assert [by_hand[key] for key in keys] == ["Wettbüro/Papierschein", "manual", ""]


@pytest.mark.parametrize(
    ("change", "stored"),
    [
        ({"name": "  Samstag "}, {"name": "Samstag"}),
        ({"name": " "}, {"name": "Einzel · Arsenal – Chelsea"}),
        ({"bookmaker": " BET 365 "}, {"bookmaker": "bet365"}),
        ({"bookmaker": ""}, {"bookmaker": "Wettbüro/Papierschein"}),
        ({"ticket": " 99-1 "}, {"ticket": "99-1"}),
        ({"ticket": ""}, {"ticket": ""}),
        ({}, {}),
        ({"id": 9, "stake_cents": 1, "payout_cents": 1, "origin": "manual", "tips": []}, {}),
    ],
)
async def test_the_labels_of_a_stored_slip_can_be_changed(
    site: Site, change: dict[str, Any], stored: dict[str, Any]
) -> None:
    labels = {"name": "Mein Schein", "bookmaker": "Tipico", "ticket": "48213-77"}
    async with site.user() as http:
        body = slip(tip("Arsenal", "Chelsea"), origin="photo", **labels)
        view = (await http.post("/api/app/slips", json=body)).json()
        await http.patch(f"/api/app/tips/{view['tips'][0]['id']}", json={"result": "won"})
        [before] = (await http.get("/api/app/slips")).json()
        assert before["tips"][0]["manual"]
        site.clock.advance(hours=1)
        changed = await http.patch(f"/api/app/slips/{view['id']}", json=change)
        assert changed.status_code == 200
        assert changed.json() == before | stored
        assert (await http.get("/api/app/slips")).json() == [before | stored]


async def test_the_default_name_is_the_same_when_filing_and_changing(site: Site) -> None:
    await site.poll(game("m1", "Manchester City", "Tottenham"))
    async with site.user() as http:
        for tips in ([tip("Man City", "Spurs")], [tip("Man City", "Spurs"), tip("A", "B")]):
            filed = (await http.post("/api/app/slips", json=slip(*tips))).json()
            url = f"/api/app/slips/{filed['id']}"
            assert (await http.patch(url, json={"name": "x"})).json()["name"] == "x"
            assert (await http.patch(url, json={"name": ""})).json() == filed


@pytest.mark.parametrize(
    "change",
    [{"name": "x" * 81}, {"bookmaker": "x" * 81}, {"ticket": "1" * 41}, {"bookmaker": None}],
)
async def test_invalid_labels_are_refused(site: Site, change: dict[str, Any]) -> None:
    async with site.user() as http:
        body = slip(tip("Arsenal", "Chelsea"))
        view = (await http.post("/api/app/slips", json=body)).json()
        refused = await http.patch(f"/api/app/slips/{view['id']}", json={"name": "Neu"} | change)
        assert refused.status_code == 422
        assert (await http.get("/api/app/slips")).json() == [view]


async def test_only_the_owner_changes_a_slip(site: Site) -> None:
    async with (
        site.user("a@example.com") as owner,
        site.user("b@example.com") as other,
        site.visitor() as visitor,
    ):
        view = (await owner.post("/api/app/slips", json=slip(tip("Arsenal", "Chelsea")))).json()
        url, change = f"/api/app/slips/{view['id']}", {"name": "Fremd"}
        assert (await other.patch(url, json=change)).status_code == 404
        assert (await visitor.patch(url, json=change)).status_code == 401
        assert (await owner.patch("/api/app/slips/999", json=change)).status_code == 404
        assert (await owner.get("/api/app/slips")).json() == [view]


@pytest.mark.parametrize(
    ("printed", "name"),
    [
        ("BET365", "bet365"),
        ("bet 365", "bet365"),
        ("Bet-at-home.com", "bet-at-home"),
        ("Wettbüro Müller", "Wettbüro/Papierschein"),
        ("Papierschein", "Wettbüro/Papierschein"),
        ("  ", "Wettbüro/Papierschein"),
        ("–", "Wettbüro/Papierschein"),
        ("Sport  Bude", "Sport Bude"),
    ],
)
def test_bookmakers_have_one_spelling(printed: str, name: str) -> None:
    assert canonical_bookmaker(printed) == name


def key(value: UUID) -> dict[str, str]:
    return {"Idempotency-Key": str(value)}


async def test_saving_again_after_a_lost_answer_keeps_one_slip(site: Site) -> None:
    await site.poll(game("m1", "Arsenal", "Chelsea"))
    async with site.user() as http:
        body, draft = slip(tip("Arsenal", "Chelsea")), key(uuid4())
        first = await http.post("/api/app/slips", json=body, headers=draft)
        again = await http.post("/api/app/slips", json=body, headers=draft)
        assert (first.status_code, again.status_code) == (201, 201)
        assert again.json() == first.json()
        assert len((await http.get("/api/app/slips")).json()) == 1

        # The same bet again on purpose is another draft, and older apps send no key.
        await http.post("/api/app/slips", json=body, headers=key(uuid4()))
        await http.post("/api/app/slips", json=body)
        await http.post("/api/app/slips", json=body)
        assert len((await http.get("/api/app/slips")).json()) == 4


async def test_saving_again_while_the_first_try_still_runs(
    site: Site, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The app gives up after 20 seconds, the server may still be looking for the match."""
    both_wait = asyncio.Barrier(2)

    async def slow(*_: Any) -> None:
        await both_wait.wait()

    monkeypatch.setattr(site.accounts.fixtures, "assign", slow)
    async with site.user() as http:
        body, draft = slip(tip("Arsenal", "Chelsea")), key(uuid4())
        async with asyncio.timeout(5):
            first, again = await asyncio.gather(
                *(http.post("/api/app/slips", json=body, headers=draft) for _ in range(2))
            )
        assert first.json()["id"] == again.json()["id"]
        assert len((await http.get("/api/app/slips")).json()) == 1


async def test_a_changed_draft_is_not_taken_for_the_stored_slip(site: Site) -> None:
    async with site.user() as http:
        body, draft = slip(tip("Arsenal", "Chelsea")), key(uuid4())
        await http.post("/api/app/slips", json=body, headers=draft)
        changed = await http.post(
            "/api/app/slips", json=body | {"stake_cents": 2000}, headers=draft
        )
        assert changed.status_code == 409
        assert "schon gespeichert" in changed.json()["detail"]
        [view] = (await http.get("/api/app/slips")).json()
        assert view["stake_cents"] == 1000


async def test_a_key_counts_for_one_user_and_one_day(site: Site) -> None:
    body, draft = slip(tip("Arsenal", "Chelsea")), key(uuid4())
    async with site.user() as http, site.user("b@example.com") as other:
        mine = (await http.post("/api/app/slips", json=body, headers=draft)).json()
        theirs = (await other.post("/api/app/slips", json=body, headers=draft)).json()
        assert mine["id"] != theirs["id"]

        site.clock.advance(hours=23, minutes=59)
        again = (await http.post("/api/app/slips", json=body, headers=draft)).json()
        assert again["id"] == mine["id"]
        site.clock.advance(minutes=1)
        later = (await http.post("/api/app/slips", json=body, headers=draft)).json()
        assert later["id"] != mine["id"]


async def test_a_deleted_slip_can_be_saved_again(site: Site) -> None:
    async with site.user() as http:
        body, draft = slip(tip("Arsenal", "Chelsea")), key(uuid4())
        view = (await http.post("/api/app/slips", json=body, headers=draft)).json()
        await http.delete(f"/api/app/slips/{view['id']}")
        again = await http.post("/api/app/slips", json=body, headers=draft)
        assert again.status_code == 201
        [kept] = (await http.get("/api/app/slips")).json()
        assert kept["id"] == again.json()["id"]


async def test_the_last_slip_that_fits_can_be_asked_for_again(
    site: Site, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(slips, "MAX_SLIPS", 1)
    async with site.user() as http:
        body, draft = slip(tip("Arsenal", "Chelsea")), key(uuid4())
        first = await http.post("/api/app/slips", json=body, headers=draft)
        again = await http.post("/api/app/slips", json=body, headers=draft)
        assert again.json() == first.json()
        full = await http.post("/api/app/slips", json=body, headers=key(uuid4()))
        assert full.status_code == 409
        assert "voll" in full.json()["detail"]


async def test_a_key_has_to_be_a_uuid(site: Site) -> None:
    async with site.user() as http:
        body = slip(tip("Arsenal", "Chelsea"))
        bad = await http.post("/api/app/slips", json=body, headers={"Idempotency-Key": "x"})
        assert bad.status_code == 422
        assert (await http.get("/api/app/slips")).json() == []


async def test_a_database_from_before_the_keys_is_upgraded(
    make_site: Callable[..., Site], tmp_path: Path
) -> None:
    body = slip(tip("Arsenal", "Chelsea"))
    async with make_site().user() as http:
        await http.post("/api/app/slips", json=body)
        session = http.headers["Authorization"]
    old = sqlite3.connect(tmp_path / "app.sqlite")
    old.executescript(
        "DROP TABLE slip_keys; DROP TABLE match_facts;"
        "ALTER TABLE tips DROP COLUMN rule; ALTER TABLE tips DROP COLUMN rule_tried;"
        "PRAGMA user_version = 3;"
    )
    old.close()

    for _ in range(2):  # the upgrade, then a start with nothing to do
        async with make_site().visitor() as http:
            http.headers["Authorization"] = session
            assert len((await http.get("/api/app/slips")).json()) == 1
    async with make_site().visitor() as http:
        http.headers["Authorization"] = session
        draft = key(uuid4())
        for _ in range(2):
            await http.post("/api/app/slips", json=body, headers=draft)
        assert len((await http.get("/api/app/slips")).json()) == 2


async def test_slips_do_not_wait_for_the_goal_teaser(make_site: Callable[..., Site]) -> None:
    site = make_site(goal_teaser_seconds=12)
    await site.poll(game("m1", "Arsenal", "Chelsea"))
    async with site.user() as http:
        await http.post("/api/app/slips", json=slip(tip("ARSENAL", "CHELSEA")))
        await site.poll(game("m1", "Arsenal", "Chelsea", (1, 0)))
        [live] = (await http.get("/api/matches")).json()["matches"]
        answer = await http.get("/api/app/slips")
    site.app.state.lastgoals.poller.close()
    assert live["score"] == {"home": 0, "away": 0}
    [filed] = answer.json()
    assert filed["tips"][0]["fixture"]["score"] == {"home": 1, "away": 0}
