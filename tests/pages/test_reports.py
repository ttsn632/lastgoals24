"""Match reports: when they are written, and what may be published."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

import anthropic
import httpx2
import pytest

from backend.config import Settings
from backend.leagues import TOP_LEAGUES_BY_KEY
from backend.main import create_app
from backend.models import MatchStatus, Score, Side, TimelineEvent, TimelineKind, Venue
from backend.pages.report import ReportUnavailable, ReportWriter
from backend.pages.report_facts import facts_for, problem_with
from backend.providers import MockProvider
from tests.pages.conftest import LOWER, PATH, START, Site, finished, fixture, goal

TEXT = (
    "Borussia Dortmund hat gegen RB Leipzig mit 2:1 gewonnen. A. Muster traf in der 12. Minute "
    "zum 1:0, B. Beispiel glich in der 50. Minute aus. In der 88. Minute fiel das 2:1."
)
FACTS = facts_for(finished(), TOP_LEAGUES_BY_KEY["bl1"])


class FakeWriter:
    def __init__(self, *answers: str | None) -> None:
        self.answers = list(answers)
        self.facts: list[str] = []
        self.down = False

    async def write(self, facts: str) -> str | None:
        if self.down:
            raise ReportUnavailable("down")
        self.facts.append(facts)
        return self.answers.pop(0) if self.answers else TEXT

    async def aclose(self) -> None: ...


def with_writer(site: Site, *answers: str | None) -> FakeWriter:
    writer = FakeWriter(*answers)
    site.pages._writer = writer  # type: ignore[assignment]
    return writer


async def test_no_report_without_a_key(site: Site) -> None:
    assert site.pages._writer is None
    await site.show(finished())
    site.clock.now += timedelta(hours=1)
    assert await site.pages.write_report() is False
    assert "Spielbericht" not in await site.html(PATH)


def test_a_key_switches_the_reports_on() -> None:
    assert Site(anthropic_api_key="key").pages._writer is not None
    assert Site(anthropic_api_key="  ").pages._writer is None


async def test_no_report_about_simulated_matches() -> None:
    settings = Settings(_env_file=None, anthropic_api_key="key")  # type: ignore[call-arg, arg-type]
    pages = create_app(settings, MockProvider(seed=4), start_poller=False).state.lastgoals.pages
    pages.archive.save([finished()], TOP_LEAGUES_BY_KEY, START)
    pages._clock = lambda: START + timedelta(hours=1)
    assert await pages.write_report() is False


async def test_report_is_written_once_after_the_match_and_kept(site: Site) -> None:
    writer = with_writer(site)
    await site.show(finished(league=LOWER.key))
    assert await site.pages.write_report() is False  # the data may still be corrected
    site.clock.now += timedelta(minutes=11)
    assert await site.pages.write_report() is True
    assert await site.pages.write_report() is False
    site.restart()
    html = await site.html(PATH)
    assert TEXT in html
    assert "Spielbericht automatisch aus Spieldaten erstellt" in html
    assert len(writer.facts) == 1


@pytest.mark.parametrize(
    "match",
    [
        fixture(),
        fixture(status=MatchStatus.SECOND_HALF, score=Score(home=1), timeline=(goal(3),)),
        finished(score=Score(), timeline=()),
        finished(timeline=()),  # goals, but nothing is known about them
        finished(timeline=(goal(12),)),  # only one of three
        finished(timeline=(goal(12), goal(50, Side.AWAY), goal(88, Side.AWAY))),  # 1:2, not 2:1
        finished(status=MatchStatus.CANCELLED),
    ],
)
async def test_matches_without_a_report(site: Site, match: Any) -> None:
    writer = with_writer(site)
    await site.show(match)
    site.clock.now += timedelta(hours=1)
    assert await site.pages.write_report() is False
    assert writer.facts == []


async def test_corrected_match_gets_a_new_report(site: Site) -> None:
    with_writer(site, TEXT, TEXT.replace("A. Muster", "C. Korrektur"))
    await site.show(finished())
    site.clock.now += timedelta(minutes=11)
    await site.pages.write_report()
    corrected = (goal(12, player="C. Korrektur"), goal(50, Side.AWAY), goal(88))
    await site.show(finished(timeline=corrected))
    assert "Spielbericht" not in await site.html(PATH)  # rather none than a wrong one
    site.clock.now += timedelta(minutes=11)
    await site.pages.write_report()
    assert "C. Korrektur traf" in await site.html(PATH)


async def test_match_followed_live_gets_its_report_after_the_final_whistle(site: Site) -> None:
    writer = with_writer(site)
    await site.show(finished(status=MatchStatus.SECOND_HALF, minute=90))
    site.clock.now += timedelta(minutes=11)
    await site.show(finished())
    site.clock.now += timedelta(minutes=9)
    assert await site.pages.write_report() is False
    site.clock.now += timedelta(minutes=2)
    assert await site.pages.write_report() is True
    assert TEXT in await site.html(PATH)
    await site.show(finished(venue=Venue(name="Stadion")))  # no other facts, no other report
    site.clock.now += timedelta(hours=1)
    assert await site.pages.write_report() is False
    assert TEXT in await site.html(PATH)
    assert len(writer.facts) == 1


async def test_cancelled_after_the_end_is_no_longer_due(site: Site) -> None:
    writer = with_writer(site)
    await site.show(finished())
    await site.show(finished(status=MatchStatus.CANCELLED))
    site.clock.now += timedelta(hours=1)
    assert await site.pages.write_report() is False
    assert writer.facts == []


async def test_cancelled_while_an_unusable_report_is_written(site: Site) -> None:
    class CancelledMeanwhile(FakeWriter):
        async def write(self, facts: str) -> str | None:
            await site.show(finished(status=MatchStatus.CANCELLED))
            return await super().write(facts)

    writer = CancelledMeanwhile(None)
    site.pages._writer = writer  # type: ignore[assignment]
    await site.show(finished())
    site.clock.now += timedelta(hours=1)
    assert await site.pages.write_report() is True
    site.clock.now += timedelta(hours=1)
    assert await site.pages.write_report() is False
    assert len(writer.facts) == 1


async def test_daily_limit_and_order(pages_db: object) -> None:
    site = Site(report_daily_limit=1)
    writer = with_writer(site)
    await site.show(finished(id="af-2", league=LOWER.key), finished())
    site.clock.now += timedelta(hours=1)
    assert await site.pages.write_report() is True
    assert "Bundesliga" in writer.facts[0]  # top leagues first
    site.restart()  # the count survives
    with_writer(site)
    assert await site.pages.write_report() is False
    site.clock.now += timedelta(days=1)
    assert await site.pages.write_report() is True


async def test_unusable_reports_are_given_up(site: Site) -> None:
    writer = with_writer(site, None, None, None, None)
    await site.show(finished())
    site.clock.now += timedelta(hours=1)
    assert [await site.pages.write_report() for _ in range(4)] == [True, True, True, False]
    await site.show(finished(venue=Venue(name="Stadion")))  # saved again with the same facts
    site.clock.now += timedelta(hours=1)
    assert await site.pages.write_report() is False
    assert len(writer.facts) == 3


async def test_outage_does_not_use_up_the_attempts(site: Site) -> None:
    writer = with_writer(site)
    writer.down = True
    await site.show(finished())
    site.clock.now += timedelta(hours=1)
    for _ in range(4):
        with pytest.raises(ReportUnavailable):
            await site.pages.write_report()
    writer.down = False
    assert await site.pages.write_report() is True
    assert TEXT in await site.html(PATH)


def test_facts_hold_the_course_of_the_match() -> None:
    red = TimelineEvent(kind=TimelineKind.RED_CARD, side=Side.AWAY, minute=70, player="R. Rot")
    taken_back = goal(60).model_copy(update={"cancelled": True})
    match = finished(timeline=(goal(12), goal(50, Side.AWAY), taken_back, red, goal(88)))
    facts = facts_for(match, LOWER)
    assert "Persian Gulf Pro League (Iran)" in facts
    assert "50. Minute: Tor für RB Leipzig, Schütze: A. Muster, neuer Stand 1:1" in facts
    assert "70. Minute: Rote Karte für RB Leipzig, Spieler: R. Rot" in facts
    assert "60. Minute" not in facts


@pytest.mark.parametrize(
    ("text", "problem"),
    [
        (TEXT, None),
        (TEXT.replace("1:0", "3:0"), "unknown score"),
        (TEXT.replace("88.", "87."), "unknown number"),
        (TEXT + " Vor 81365 Zuschauern.", "unknown number"),
        (TEXT + " Die Quote war gut.", "betting"),
        (TEXT + " Der Wettbewerb geht weiter.", None),
        ("**" + TEXT, "markup"),
        ("Kurz.", "length"),
        (TEXT * 20, "length"),
    ],
)
def test_invented_numbers_are_not_published(text: str, problem: str | None) -> None:
    found = problem_with(text, FACTS)
    assert found is None if problem is None else (found or "").startswith(problem)


def claude(respond: Any) -> ReportWriter:
    client = anthropic.AsyncAnthropic(
        api_key="test",
        max_retries=0,
        http_client=anthropic.DefaultAsyncHttpxClient(transport=httpx2.MockTransport(respond)),
    )
    return ReportWriter(Settings(_env_file=None), client)  # type: ignore[call-arg]


def message(text: str, stop_reason: str = "end_turn") -> dict[str, Any]:
    return {
        "id": "msg_1",
        "type": "message",
        "role": "assistant",
        "model": "claude-haiku-5-5",
        "content": [{"type": "text", "text": text}],
        "stop_reason": stop_reason,
        "stop_sequence": None,
        "usage": {"input_tokens": 1, "output_tokens": 1},
    }


async def test_request_to_claude() -> None:
    requests: list[dict[str, Any]] = []

    def respond(request: httpx2.Request) -> httpx2.Response:
        import json

        requests.append(json.loads(request.content))
        return httpx2.Response(200, json=message(TEXT.replace(". ", ".\n")))

    assert await claude(respond).write(FACTS) == TEXT
    assert requests[0]["model"] == "claude-haiku-5-5"
    assert FACTS in requests[0]["messages"][0]["content"]


async def test_refused_cut_off_and_failed_answers() -> None:
    for reason in ("refusal", "max_tokens"):
        writer = claude(lambda _, r=reason: httpx2.Response(200, json=message(TEXT, r)))
        assert await writer.write(FACTS) is None
    with pytest.raises(ReportUnavailable):
        await claude(lambda _: httpx2.Response(529, json={})).write(FACTS)
