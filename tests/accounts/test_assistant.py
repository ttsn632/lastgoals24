"""Reading photos and the chat, against a scripted Claude."""

from __future__ import annotations

import json
from collections.abc import Callable
from io import BytesIO
from typing import Any

import pytest
from PIL import Image

from backend.accounts.ai import euros
from backend.accounts.images import MAX_BYTES
from backend.models import MatchStatus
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
    values = {"is_bet_slip": True, "bet_type": "combo", "bookmaker": "Wettbüro", "stake": 10}
    return values | {"total_odds": 5.09, "payout": None, "tips": tips} | changes


async def test_a_photo_becomes_a_draft_and_nothing_is_stored(site: Site) -> None:
    await site.poll(
        game("m1", "Arsenal", "Chelsea", (2, 0)), game("m2", "Liverpool", "Everton", (1, 1))
    )
    site.claude.says(scanned())
    async with site.user() as http:
        response = await http.post("/api/slips/scan", content=photo())
        assert response.status_code == 200
        draft = response.json()
        assert (draft["stake_cents"], draft["payout_cents"]) == (1000, 5090)
        assert (draft["supported"], draft["bookmaker"]) == (True, "Wettbüro")
        first, second, third = draft["tips"]
        assert first["fixture"]["id"] == "m1"
        assert (second["market"], second["line"]) == ("over_under", 2.5)
        # A quarter line cannot be evaluated: it stays as text. The match is unknown.
        assert (third["market"], third["selection"], third["line"]) == ("other", None, None)
        assert (third["text"], third["fixture"], third["kickoff"]) == ("HC 0:1 Tipp 1", None, None)

        assert (await http.get("/api/slips")).json() == []
        assert (await http.get("/api/account")).json()["scan"]["left_today"] == 14

    [request] = site.claude.requests
    assert request["model"] == "claude-sonnet-5-5"
    assert request["output_config"]["format"]["type"] == "json_schema"
    assert request["output_config"]["effort"] == "medium"
    image, text = request["messages"][0]["content"]
    assert image["source"]["media_type"] == "image/jpeg"
    assert "Today is 2026-12-25" in text["text"]


@pytest.mark.parametrize("kind", ["system", "several_bets"])
async def test_system_bets_are_marked_as_unsupported(site: Site, kind: str) -> None:
    site.claude.says(scanned(bet_type=kind, tips=scanned()["tips"][:1]))
    async with site.user() as http:
        draft = (await http.post("/api/slips/scan", content=photo())).json()
    assert draft["supported"] is False


async def test_photos_that_cannot_be_used(site: Site) -> None:
    async with site.user() as http:
        assert (await http.post("/api/slips/scan", content=b"nope")).status_code == 422
        too_large = await http.post("/api/slips/scan", content=b"x" * (MAX_BYTES + 1))
        assert too_large.status_code == 413

        async def stream() -> Any:
            for _ in range(9):
                yield b"x" * 1024 * 1024

        assert (await http.post("/api/slips/scan", content=stream())).status_code == 413
        assert site.claude.requests == []
        assert (await http.get("/api/account")).json()["scan"]["left_today"] == 15

        site.claude.says(scanned(is_bet_slip=False, tips=[]))
        no_slip = await http.post("/api/slips/scan", content=photo())
        assert no_slip.status_code == 422 and "kein Fußball-Wettschein" in no_slip.text

        site.claude.says(scanned(), stop="max_tokens")
        assert (await http.post("/api/slips/scan", content=photo())).status_code == 502


async def test_without_a_key_photos_and_chat_are_off(make_site: Callable[..., Site]) -> None:
    site = make_site(anthropic_api_key="")
    async with site.user() as http:
        account = (await http.get("/api/account")).json()
        assert not account["scan"]["available"] and not account["chat"]["available"]
        assert (await http.post("/api/slips/scan", content=photo())).status_code == 503
        assert (await http.post("/api/chat", json={"text": "Hallo"})).status_code == 503
        # Slips can still be typed in.
        assert (await http.post("/api/slips", json=slip(tip("A", "B")))).status_code == 201


async def test_the_chat_uses_tools_and_answers_with_cards(site: Site) -> None:
    await site.poll(game("m1", "Arsenal", "Chelsea", (1, 0)))
    async with site.user("other@example.com") as other, site.user() as http:
        foreign = (await other.post("/api/slips", json=slip(tip("X", "Y")))).json()
        own = (await http.post("/api/slips", json=slip(tip("Arsenal", "Chelsea")))).json()
        site.claude.calls("list_slips", status="open")
        site.claude.says(
            {"text": "Du hast 1 offenen Schein.", "slip_ids": [own["id"], foreign["id"], 99]}
            | {"note": "Läuft."}
        )
        answer = (await http.post("/api/chat", json={"text": "Welche Scheine sind offen?"})).json()
        assert answer["text"] == "Du hast 1 offenen Schein."
        assert answer["note"] == "Läuft."
        assert [card["id"] for card in answer["slips"]] == [own["id"]]  # never the foreign one

        first, second = site.claude.requests
        assert first["model"] == "claude-haiku-5-5"
        assert {t["name"] for t in first["tools"]} == {
            "list_slips",
            "get_slip",
            "month_summary",
            "live_match",
        }
        # The assistant turn goes back unchanged, then the tool result.
        assert [b["type"] for b in second["messages"][1]["content"]] == ["thinking", "tool_use"]
        [result] = second["messages"][2]["content"]
        data = json.loads(result["content"])
        assert (data["count"], data["total_stake"]) == (1, "10,00 €")
        assert data["slips"][0]["tips"][0]["score"] == "1:0"

        # Cards show the current state, and the next question knows the chat.
        await site.poll(game("m1", "Arsenal", "Chelsea", (1, 3), status=MatchStatus.FINISHED))
        history = (await http.get("/api/chat")).json()
        assert [message["role"] for message in history] == ["user", "assistant"]
        assert history[1]["slips"][0]["status"] == "lost"
        site.claude.says({"text": "Gern.", "slip_ids": [], "note": None})
        await http.post("/api/chat", json={"text": "Danke"})
        roles = [message["role"] for message in site.claude.requests[-1]["messages"]]
        assert roles == ["user", "assistant", "user"]
        assert (await http.delete("/api/chat")).status_code == 204
        assert (await http.get("/api/chat")).json() == []


async def test_tools_only_know_the_users_own_data(site: Site) -> None:
    await site.poll(game("m1", "Arsenal", "Chelsea", (1, 0)), game("m2", "Foo", "Bar"))
    async with site.user("other@example.com") as other, site.user() as http:
        foreign = (await other.post("/api/slips", json=slip(tip("Foo", "Bar")))).json()
        own = (await http.post("/api/slips", json=slip(tip("Arsenal", "Chelsea")))).json()
    assistant = site.accounts.assistant
    assert assistant is not None
    user_id = 2

    assert assistant.tool_result(user_id, "list_slips", {"status": "all"})["count"] == 1
    assert assistant.tool_result(user_id, "get_slip", {"id": own["id"]})["id"] == own["id"]
    assert assistant.tool_result(user_id, "live_match", {"fixture_id": "m1"})["score"] == "1:0"
    assert assistant.tool_result(user_id, "month_summary", {"month": None})["undecided_slips"] == 1
    for name, args in [
        ("get_slip", {"id": foreign["id"]}),
        ("live_match", {"fixture_id": "m2"}),
        ("drop_tables", {}),
        ("month_summary", {"month": "Dezember"}),
    ]:
        call = assistant._run_tool(user_id, "id", name, args)
        assert call["is_error"], name


async def test_a_lost_slip_pays_nothing_in_the_models_data(site: Site) -> None:
    await site.poll(game("m1", "Arsenal", "Chelsea", (0, 1), status=MatchStatus.FINISHED))
    async with site.user() as http:
        await http.post("/api/slips", json=slip(tip("Arsenal", "Chelsea")))
    assert site.accounts.assistant is not None
    data = site.accounts.assistant.tool_result(1, "list_slips", {"status": "all"})
    assert data["total_payout"] == data["slips"][0]["payout"] == "0,00 €"


async def test_daily_limit_and_refund(make_site: Callable[..., Site]) -> None:
    site = make_site(chat_daily_limit=2)
    async with site.user() as http:

        async def ask() -> int:
            return (await http.post("/api/chat", json={"text": "Hallo"})).status_code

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
            assert (await http.post("/api/chat", json={"text": "Hallo"})).status_code == 502
        assert site.claude.replies == []
        assert (await http.get("/api/chat")).json() == []
        assert (await http.post("/api/chat", json={"text": " "})).status_code == 422


def test_euros() -> None:
    assert [euros(c) for c in (5, 1000, 123450, -700)] == [
        "0,05 €",
        "10,00 €",
        "1.234,50 €",
        "-7,00 €",
    ]
