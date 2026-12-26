"""Reading photos and the chat, against a scripted Claude."""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import UTC, date, datetime
from io import BytesIO
from typing import Any

import pytest
from PIL import Image

from backend.accounts.ai import euros
from backend.accounts.images import MAX_BYTES
from backend.models import Match, MatchStatus
from backend.providers.base import ProviderError
from tests.accounts.conftest import Site
from tests.accounts.test_slips import game, slip, tip


def photo() -> bytes:
    out = BytesIO()
    Image.new("RGB", (600, 900), "white").save(out, "PNG")
    return out.getvalue()


def scanned(**changes: Any) -> dict[str, Any]:
    base = {"date": "2026-12-25", "time": "15:30", "text": "", "line": None}
    tips = [
        base
        | {"home": "ARSENAL", "away": "CHELSEA"}
        | {"market": "1x2", "selection": "1", "odds": 1.85},
        base
        | {"home": "LIVERPOOL", "away": "EVERTON", "text": "Ü2,5", "odds": 1.6}
        | {"market": "over_under", "selection": "over", "line": 2.5},
        base
        | {"home": "FOO", "away": "BAR", "time": None, "text": "HC 0:1 Tipp 1", "odds": None}
        | {"market": "over_under", "selection": "over", "line": 2.25},
    ]
    values = {"is_bet_slip": True, "bet_type": "combo", "bookmaker": "TIPICO Shop", "stake": 10}
    values["ticket"] = " 48213-77 "
    return values | {"total_odds": 5.09, "payout": None, "tips": tips} | changes


async def test_a_photo_becomes_a_draft_and_nothing_is_stored(site: Site) -> None:
    await site.poll(
        game("m1", "Arsenal", "Chelsea", (2, 0)), game("m2", "Liverpool", "Everton", (1, 1))
    )
    site.claude.says(scanned())
    async with site.user() as http:
        response = await http.post("/api/app/slips/scan", content=photo())
        assert response.status_code == 200
        draft = response.json()
        assert (draft["stake_cents"], draft["payout_cents"]) == (1000, 5090)
        assert (draft["supported"], draft["bookmaker"]) == (True, "Tipico")
        assert draft["ticket"] == "48213-77"
        first, second, third = draft["tips"]
        assert first["fixture"]["id"] == "m1"
        assert (second["market"], second["line"]) == ("over_under", 2.5)
        # A quarter line cannot be evaluated: it stays as text. The match is unknown.
        assert (third["market"], third["selection"], third["line"]) == ("other", None, None)
        assert (third["text"], third["fixture"], third["kickoff"]) == ("HC 0:1 Tipp 1", None, None)

        assert (await http.get("/api/app/slips")).json() == []
        assert (await http.get("/api/app/account")).json()["scan"]["left_today"] == 14

    [request] = site.claude.requests
    assert request["model"] == "claude-sonnet-5-5"
    assert request["output_config"]["format"]["type"] == "json_schema"
    assert request["output_config"]["effort"] == "medium"
    image, text = request["messages"][0]["content"]
    assert image["source"]["media_type"] == "image/jpeg"
    assert "Today is 2026-12-25" in text["text"]


@pytest.mark.parametrize("kind", ["system", "several_bets"])
async def test_system_bets_are_refused_without_looking_up_matches(site: Site, kind: str) -> None:
    [first, *_] = scanned()["tips"]
    site.claude.says(scanned(bet_type=kind, tips=[first | {"date": "2026-12-27"}]))
    async with site.user() as http:
        draft = (await http.post("/api/app/slips/scan", content=photo())).json()
    assert draft["supported"] is False
    assert site.provider.requests == []


async def scan_one(http: Any, site: Site, **changes: Any) -> dict[str, Any]:
    [first, *_] = scanned()["tips"]
    site.claude.says(scanned(tips=[first | changes]))
    return (await http.post("/api/app/slips/scan", content=photo())).json()["tips"][0]


def day_game(id: str, day: date) -> Match:
    kickoff = datetime(day.year, day.month, day.day, 17, 30, tzinfo=UTC)
    return game(id, "Arsenal", "Chelsea", kickoff=kickoff, status=MatchStatus.SCHEDULED)


async def test_a_printed_date_is_searched_before_the_days_around_it(site: Site) -> None:
    printed, after = date(2026, 12, 29), date(2026, 12, 30)
    site.provider.days = {printed: [day_game("same", printed)], after: [day_game("next", after)]}
    async with site.user() as http:
        found = await scan_one(http, site, date="2026-12-29", time=None)
        assert found["fixture"]["id"] == "same"
        assert (found["kickoff"], found["kickoff_date"]) == (None, "2026-12-29")
        assert found["fixture"]["kickoff"] == "2026-12-29T17:30:00Z"
        assert site.provider.requests == [printed]
        found = await scan_one(http, site, date="2026-12-31", time=None)
        assert found["fixture"]["id"] == "next"
        found = await scan_one(http, site, date="0001-01-01", time=None)
        assert found["fixture"] is None


async def test_the_draft_keeps_the_time_of_the_slip_apart_from_the_match(site: Site) -> None:
    await site.poll(game("m1", "Arsenal", "Chelsea"))
    async with site.user() as http:
        for time, kickoff in (("16:00", "2026-12-25T16:00:00+01:00"), (None, None)):
            day = "2026-12-25" if time else None
            found = await scan_one(http, site, date=day, time=time)
            assert (found["kickoff"], found["kickoff_date"]) == (kickoff, None)
            assert found["fixture"]["kickoff"] == "2026-12-25T14:30:00Z"


async def test_a_date_without_a_match_is_kept_and_searched_again_on_save(site: Site) -> None:
    async with site.user() as http:
        day = date(2027, 1, 5)
        found = await scan_one(http, site, date="2027-01-05", time=None)
        assert (found["fixture"], found["kickoff"]) == (None, None)
        assert found["kickoff_date"] == "2027-01-05"

        body = slip(tip("Arsenal", "Chelsea", kickoff=None, kickoff_date=found["kickoff_date"]))
        [saved] = (await http.post("/api/app/slips", json=body)).json()["tips"]
        assert (saved["fixture"], saved["kickoff"]) == (None, None)
        assert saved["kickoff_date"] == "2027-01-05"
        assert site.accounts.book.month_summary(1, "2027-01").open == 1

        site.accounts.fixtures._days.clear()
        site.provider.days[day] = [day_game("later", day)]
        [saved] = (await http.post("/api/app/slips", json=body)).json()["tips"]
        assert saved["fixture"]["id"] == "later"

        # A kickoff the user entered wins over the printed date.
        other = day_game("typed", date(2026, 12, 28))
        site.provider.days[date(2026, 12, 28)] = [other]
        body["tips"][0]["kickoff"] = other.kickoff.isoformat()
        [saved] = (await http.post("/api/app/slips", json=body)).json()["tips"]
        assert saved["fixture"]["id"] == "typed"


async def test_no_neighbouring_day_is_used_while_the_printed_one_is_unknown(
    site: Site, monkeypatch: pytest.MonkeyPatch
) -> None:
    asked = []

    async def fail(day: date) -> list[Match]:
        asked.append(day)
        raise ProviderError("down")

    monkeypatch.setattr(site.provider, "fetch_day", fail)
    async with site.user() as http:
        found = await scan_one(http, site, date="2026-12-29", time=None)
    assert (found["fixture"], found["kickoff_date"]) == (None, "2026-12-29")
    assert asked == [date(2026, 12, 29)]


async def test_a_slip_with_too_many_tips_is_refused(site: Site) -> None:
    [first, *_] = scanned()["tips"]
    async with site.user() as http:
        site.claude.says(scanned(tips=[first] * 20))
        accepted = await http.post("/api/app/slips/scan", content=photo())
        assert len(accepted.json()["tips"]) == 20
        site.claude.says(scanned(tips=[first] * 22))
        refused = await http.post("/api/app/slips/scan", content=photo())
        assert refused.status_code == 422
        assert "22 Tipps" in refused.json()["detail"] and "höchstens 20" in refused.json()["detail"]


async def test_photos_that_cannot_be_used(site: Site) -> None:
    async with site.user() as http:
        assert (await http.post("/api/app/slips/scan", content=b"nope")).status_code == 422
        too_large = await http.post("/api/app/slips/scan", content=b"x" * (MAX_BYTES + 1))
        assert too_large.status_code == 413

        async def stream() -> Any:
            for _ in range(9):
                yield b"x" * 1024 * 1024

        assert (await http.post("/api/app/slips/scan", content=stream())).status_code == 413
        assert site.claude.requests == []
        assert (await http.get("/api/app/account")).json()["scan"]["left_today"] == 15

        site.claude.says(scanned(is_bet_slip=False, tips=[]))
        no_slip = await http.post("/api/app/slips/scan", content=photo())
        assert no_slip.status_code == 422 and "kein Fußball-Wettschein" in no_slip.text

        site.claude.says(scanned(), stop="max_tokens")
        assert (await http.post("/api/app/slips/scan", content=photo())).status_code == 502


async def test_without_a_key_photos_and_chat_are_off(make_site: Callable[..., Site]) -> None:
    site = make_site(anthropic_api_key="")
    async with site.user() as http:
        account = (await http.get("/api/app/account")).json()
        assert not account["scan"]["available"] and not account["chat"]["available"]
        assert (await http.post("/api/app/slips/scan", content=photo())).status_code == 503
        assert (await http.post("/api/app/chat", json={"text": "Hallo"})).status_code == 503
        # Slips can still be typed in.
        assert (await http.post("/api/app/slips", json=slip(tip("A", "B")))).status_code == 201


async def test_the_chat_uses_tools_and_answers_with_cards(site: Site) -> None:
    await site.poll(game("m1", "Arsenal", "Chelsea", (1, 0)))
    async with site.user("other@example.com") as other, site.user() as http:
        foreign = (await other.post("/api/app/slips", json=slip(tip("X", "Y")))).json()
        own = (await http.post("/api/app/slips", json=slip(tip("Arsenal", "Chelsea")))).json()
        site.claude.calls("list_slips", status="open")
        site.claude.says(
            {"text": "Du hast 1 offenen Schein.", "slip_ids": [own["id"], foreign["id"], 99]}
            | {"note": "Läuft."}
        )
        answer = (
            await http.post("/api/app/chat", json={"text": "Welche Scheine sind offen?"})
        ).json()
        assert answer["text"] == "Du hast 1 offenen Schein."
        assert answer["note"] == "Läuft."
        assert [card["id"] for card in answer["slips"]] == [own["id"]]  # never the foreign one

        first, second = site.claude.requests
        assert first["model"] == "claude-haiku-5-5"
        assert {t["name"] for t in first["tools"]} == {
            "list_slips",
            "month_summary",
            "live_match",
        }
        # The assistant turn goes back unchanged, then the tool result.
        assert [b["type"] for b in second["messages"][1]["content"]] == ["thinking", "tool_use"]
        [result] = second["messages"][2]["content"]
        data = json.loads(result["content"])
        assert data["count"] == 1
        assert data["undecided"] == {"count": 1, "stake": "10,00 €", "possible_payout": "50,90 €"}
        assert data["slips"][0]["summary"] == own["summary"] == "1 läuft gut"
        assert data["slips"][0]["tips"][0]["score"] == "1:0"

        # Cards show the current state, and the next question knows the chat.
        await site.poll(game("m1", "Arsenal", "Chelsea", (1, 3), status=MatchStatus.FINISHED))
        history = (await http.get("/api/app/chat")).json()
        assert [message["role"] for message in history] == ["user", "assistant"]
        assert history[1]["slips"][0]["status"] == "lost"
        site.claude.says({"text": "Gern.", "slip_ids": [], "note": None})
        await http.post("/api/app/chat", json={"text": "Danke"})
        roles = [message["role"] for message in site.claude.requests[-1]["messages"]]
        assert roles == ["user", "assistant", "user"]
        assert (await http.delete("/api/app/chat")).status_code == 204
        assert (await http.get("/api/app/chat")).json() == []


async def test_tools_only_know_the_users_own_data(site: Site) -> None:
    await site.poll(game("m1", "Arsenal", "Chelsea", (1, 0)), game("m2", "Foo", "Bar"))
    async with site.user("other@example.com") as other, site.user() as http:
        await other.post("/api/app/slips", json=slip(tip("Foo", "Bar")))
        await http.post("/api/app/slips", json=slip(tip("Arsenal", "Chelsea")))
    assistant = site.accounts.assistant
    assert assistant is not None
    user_id = 2

    assert assistant.tool_result(user_id, "list_slips", {"status": "all"})["count"] == 1
    assert assistant.tool_result(user_id, "live_match", {"fixture_id": "m1"})["score"] == "1:0"
    assert assistant.tool_result(user_id, "month_summary", {"month": None})["undecided_slips"] == 1
    for name, args in [
        ("live_match", {"fixture_id": "m2"}),
        ("drop_tables", {}),
        ("month_summary", {"month": "Dezember"}),
    ]:
        call = assistant._run_tool(user_id, "id", name, args)
        assert call["is_error"], name


async def test_a_lost_slip_pays_nothing_in_the_models_data(site: Site) -> None:
    await site.poll(game("m1", "Arsenal", "Chelsea", (0, 1), status=MatchStatus.FINISHED))
    async with site.user() as http:
        await http.post("/api/app/slips", json=slip(tip("Arsenal", "Chelsea")))
    assert site.accounts.assistant is not None
    data = site.accounts.assistant.tool_result(1, "list_slips", {"status": "all"})
    assert data["decided"] == {"count": 1, "stake": "10,00 €", "paid_out": "0,00 €"}
    assert data["slips"][0]["paid_out"] == "0,00 €"


async def test_possible_and_real_payouts_are_never_added_up(site: Site) -> None:
    await site.poll(
        game("m1", "Arsenal", "Chelsea", (1, 0), status=MatchStatus.FINISHED),
        game("m2", "Foo", "Bar", (1, 0)),
    )
    async with site.user() as http:
        await http.post("/api/app/slips", json=slip(tip("Arsenal", "Chelsea"), payout_cents=2500))
        await http.post("/api/app/slips", json=slip(tip("Foo", "Bar"), payout_cents=50000))
    assert site.accounts.assistant is not None
    data = site.accounts.assistant.tool_result(1, "list_slips", {"status": "all"})
    assert data["decided"] == {"count": 1, "stake": "10,00 €", "paid_out": "25,00 €"}
    assert data["undecided"] == {"count": 1, "stake": "10,00 €", "possible_payout": "500,00 €"}
    money = [(s.get("possible_payout"), s.get("paid_out")) for s in data["slips"]]
    assert money == [("500,00 €", None), (None, "25,00 €")]


async def test_a_month_may_be_written_without_the_zero(site: Site) -> None:
    async with site.user() as http:
        body = slip(tip("A", "B", kickoff="2026-07-05T15:00:00Z"))
        view = (await http.post("/api/app/slips", json=body)).json()
        await http.patch(f"/api/app/tips/{view['tips'][0]['id']}", json={"result": "won"})
    assert site.accounts.assistant is not None
    data = site.accounts.assistant.tool_result(1, "month_summary", {"month": "2026-7"})
    assert (data["month"], data["won_slips"]) == ("2026-07", 1)


async def test_daily_limit_and_refund(make_site: Callable[..., Site]) -> None:
    site = make_site(chat_daily_limit=2)
    async with site.user() as http:

        async def ask() -> int:
            return (await http.post("/api/app/chat", json={"text": "Hallo"})).status_code

        site.claude.replies = [529]
        assert await ask() == 502  # not answered, not counted
        for _ in range(2):
            site.claude.says({"text": "Hi", "slip_ids": [], "note": None})
        assert [await ask() for _ in range(3)] == [200, 200, 429]
        site.clock.advance(days=1)
        site.claude.says({"text": "Hi", "slip_ids": [], "note": None})
        assert await ask() == 200


async def test_unusable_answers_are_an_error_and_not_stored(site: Site) -> None:
    async with site.user() as http:
        site.claude.says({"text": "…"}, stop="refusal")
        site.claude.says({"wrong": 1})
        for _ in range(6):  # never stops calling tools
            site.claude.calls("list_slips", status="all")
        for _ in range(3):
            assert (await http.post("/api/app/chat", json={"text": "Hallo"})).status_code == 502
        assert site.claude.replies == []
        assert (await http.get("/api/app/chat")).json() == []
        assert (await http.post("/api/app/chat", json={"text": " "})).status_code == 422


def test_euros() -> None:
    assert [euros(c) for c in (5, 1000, 123450, -700)] == [
        "0,05 €",
        "10,00 €",
        "1.234,50 €",
        "-7,00 €",
    ]


async def test_the_text_of_a_page_becomes_a_draft(site: Site) -> None:
    await site.poll(game("m1", "Arsenal", "Chelsea"), game("m2", "Liverpool", "Everton"))
    site.claude.says(scanned(bookmaker=None))
    async with site.user() as http:
        page = {"text": "Ticket 48213-77\nArsenal – Chelsea\nEinsatz 10,00 €"}
        response = await http.post("/api/app/slips/scan-text", json=page)
        assert response.status_code == 200
        assert response.json()["tips"][0]["fixture"]["id"] == "m1"
        assert (await http.get("/api/app/slips")).json() == []
        assert (await http.get("/api/app/account")).json()["scan"]["left_today"] == 14
    text, prompt = site.claude.requests[0]["messages"][0]["content"]
    assert "Ticket 48213-77" in text["text"]
    assert "text of a bookmaker's page" in prompt["text"]


async def test_a_page_is_sent_to_claude_without_customer_data(site: Site) -> None:
    site.claude.says(scanned())
    page = "Max M. · Kundennummer: 987654\nKontostand\n120,50 €\nTicket 48213-77"
    async with site.user() as http:
        response = await http.post("/api/app/slips/scan-text", json={"text": page})
        assert response.status_code == 200
    sent = json.dumps(site.claude.requests)
    assert "48213-77" in sent
    for secret in ("987654", "120,50", "Max M."):
        assert secret not in sent


@pytest.mark.parametrize(
    ("read", "hint", "expected"),
    [
        (None, "tipico", "Tipico"),
        ("bwin", "tipico", "bwin"),
        (None, None, "Wettbüro/Papierschein"),
    ],
)
async def test_the_bookmaker_hint_fills_a_gap(
    site: Site, read: str | None, hint: str | None, expected: str
) -> None:
    site.claude.says(scanned(bookmaker=read))
    page = {"text": "Einsatz 10,00 €"} | ({"bookmaker": hint} if hint else {})
    async with site.user() as http:
        draft = (await http.post("/api/app/slips/scan-text", json=page)).json()
    assert draft["bookmaker"] == expected


async def test_photos_and_pages_share_the_daily_limit(make_site: Callable[..., Site]) -> None:
    site = make_site(scan_daily_limit=2)
    page = {"text": "Einsatz 10,00 €"}
    async with site.user() as http:
        site.claude.says(scanned())
        assert (await http.post("/api/app/slips/scan", content=photo())).status_code == 200
        site.claude.replies.append(429)  # Claude is busy: not counted
        assert (await http.post("/api/app/slips/scan-text", json=page)).status_code == 502
        site.claude.says(scanned())
        assert (await http.post("/api/app/slips/scan-text", json=page)).status_code == 200
        refused = await http.post("/api/app/slips/scan-text", json=page)
        assert refused.status_code == 429
        assert "Tageslimit" in refused.json()["detail"]
        # The import is still offered, as the app asks for it.
        probe = await http.post("/api/app/slips/scan-text", json={"text": ""})
        assert probe.status_code == 422
    assert len(site.claude.requests) == 3


@pytest.mark.parametrize(
    ("settings", "status"),
    [({}, 422), ({"anthropic_api_key": ""}, 503), ({"scan_daily_limit": 0}, 503)],
)
async def test_the_app_learns_from_an_empty_text_whether_there_is_an_import(
    make_site: Callable[..., Site], settings: dict[str, Any], status: int
) -> None:
    """`Api.readsText` in the app: 422 shows the import, 503 keeps it hidden."""
    site = make_site(**settings)
    async with site.visitor() as http:
        answer = await http.post("/api/app/slips/scan-text", json={"text": ""})
        assert answer.status_code == 401
    async with site.user() as http:
        before = (await http.get("/api/app/account")).json()["scan"]
        answer = await http.post("/api/app/slips/scan-text", json={"text": ""})
        assert answer.status_code == status
        assert (await http.get("/api/app/account")).json()["scan"] == before
    assert site.claude.requests == []


async def test_pages_that_cannot_be_used(site: Site) -> None:
    async with site.visitor() as http:
        assert (await http.post("/api/app/slips/scan-text", json={"text": "x"})).status_code == 401
    async with site.user() as http:
        for text in ("  ", "x" * 20_001, "Kontostand: 5,00 €"):
            answer = await http.post("/api/app/slips/scan-text", json={"text": text})
            assert answer.status_code == 422
        assert site.claude.requests == []
        site.claude.says(scanned(is_bet_slip=False, tips=[]))
        answer = await http.post("/api/app/slips/scan-text", json={"text": "Hallo"})
        assert answer.status_code == 422
        assert "Öffne den Schein" in answer.json()["detail"]
