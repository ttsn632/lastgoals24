"""Match reports: when they are written, and what may be published."""

from __future__ import annotations

import asyncio
import json
import sqlite3
from datetime import timedelta
from pathlib import Path
from typing import Any

import anthropic
import httpx2
import pytest

from backend.config import Settings
from backend.languages import Language, load_languages, site_languages
from backend.leagues import TOP_LEAGUES_BY_KEY
from backend.main import create_app
from backend.models import MatchStatus, Score, Side, Team, TimelineEvent, TimelineKind, Venue
from backend.pages.report import ReportUnavailable, ReportWriter
from backend.pages.report_facts import facts_for, facts_key, problem_with
from backend.providers import MockProvider
from tests.pages.conftest import LOWER, PATH, START, Site, finished, fixture, goal

LANGUAGES = site_languages()
GERMAN = LANGUAGES.default
ENGLISH = LANGUAGES["en"]
TEXT = (
    "Borussia Dortmund hat gegen RB Leipzig mit 2:1 gewonnen. A. Muster traf in der 12. Minute "
    "zum 1:0, B. Beispiel glich in der 50. Minute aus. In der 88. Minute fiel das 2:1."
)
FACTS = facts_for(GERMAN, finished(), TOP_LEAGUES_BY_KEY["bl1"])


class FakeWriter:
    def __init__(self, *answers: str | None) -> None:
        self.answers = list(answers)
        self.facts: list[str] = []
        self.down = False
        self.down_in: set[str] = set()
        self.languages: list[str] = []

    async def write(self, language: Language, facts: str) -> str | None:
        if self.down or language.code in self.down_in:
            raise ReportUnavailable("down")
        self.languages.append(language.code)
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
    assert await site.pages.write_report(GERMAN) is False
    assert "Spielbericht" not in await site.html(PATH)


def test_a_key_switches_the_reports_on() -> None:
    assert Site(anthropic_api_key="key").pages._writer is not None
    assert Site(anthropic_api_key="  ").pages._writer is None


async def test_no_report_about_simulated_matches() -> None:
    settings = Settings(_env_file=None, anthropic_api_key="key")  # type: ignore[call-arg, arg-type]
    pages = create_app(settings, MockProvider(seed=4), start_poller=False).state.lastgoals.pages
    pages.archive.save([finished()], TOP_LEAGUES_BY_KEY, START)
    pages._clock = lambda: START + timedelta(hours=1)
    assert await pages.write_report(GERMAN) is False


async def test_report_is_written_once_after_the_match_and_kept(site: Site) -> None:
    writer = with_writer(site)
    await site.show(finished(league=LOWER.key))
    assert await site.pages.write_report(GERMAN) is False  # the data may still be corrected
    site.clock.now += timedelta(minutes=11)
    assert await site.pages.write_report(GERMAN) is True
    assert await site.pages.write_report(GERMAN) is False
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
    assert await site.pages.write_report(GERMAN) is False
    assert writer.facts == []


async def test_corrected_match_gets_a_new_report(site: Site) -> None:
    with_writer(site, TEXT, TEXT.replace("A. Muster", "C. Korrektur"))
    await site.show(finished())
    site.clock.now += timedelta(minutes=11)
    await site.pages.write_report(GERMAN)
    corrected = (goal(12, player="C. Korrektur"), goal(50, Side.AWAY), goal(88))
    await site.show(finished(timeline=corrected))
    assert "Spielbericht" not in await site.html(PATH)  # rather none than a wrong one
    site.clock.now += timedelta(minutes=11)
    await site.pages.write_report(GERMAN)
    assert "C. Korrektur traf" in await site.html(PATH)


async def test_match_followed_live_gets_its_report_after_the_final_whistle(site: Site) -> None:
    writer = with_writer(site)
    await site.show(finished(status=MatchStatus.SECOND_HALF, minute=90))
    site.clock.now += timedelta(minutes=11)
    await site.show(finished())
    site.clock.now += timedelta(minutes=9)
    assert await site.pages.write_report(GERMAN) is False
    site.clock.now += timedelta(minutes=2)
    assert await site.pages.write_report(GERMAN) is True
    assert TEXT in await site.html(PATH)
    await site.show(finished(venue=Venue(name="Stadion")))  # no other facts, no other report
    site.clock.now += timedelta(hours=1)
    assert await site.pages.write_report(GERMAN) is False
    assert TEXT in await site.html(PATH)
    assert len(writer.facts) == 1


async def test_cancelled_after_the_end_is_no_longer_due(site: Site) -> None:
    writer = with_writer(site)
    await site.show(finished())
    await site.show(finished(status=MatchStatus.CANCELLED))
    site.clock.now += timedelta(hours=1)
    assert await site.pages.write_report(GERMAN) is False
    assert writer.facts == []


async def test_cancelled_while_an_unusable_report_is_written(site: Site) -> None:
    class CancelledMeanwhile(FakeWriter):
        async def write(self, language: Language, facts: str) -> str | None:
            await site.show(finished(status=MatchStatus.CANCELLED))
            return await super().write(language, facts)

    writer = CancelledMeanwhile(None)
    site.pages._writer = writer  # type: ignore[assignment]
    await site.show(finished())
    site.clock.now += timedelta(hours=1)
    assert await site.pages.write_report(GERMAN) is True
    site.clock.now += timedelta(hours=1)
    assert await site.pages.write_report(GERMAN) is False
    assert len(writer.facts) == 1


async def test_daily_limit_and_order(pages_db: object) -> None:
    site = Site(report_daily_limit=1)
    writer = with_writer(site)
    await site.show(finished(id="af-2", league=LOWER.key), finished())
    site.clock.now += timedelta(hours=1)
    assert await site.pages.write_report(GERMAN) is True
    assert "Bundesliga" in writer.facts[0]  # top leagues first
    site.restart()  # the count survives
    with_writer(site)
    assert await site.pages.write_report(GERMAN) is False
    site.clock.now += timedelta(days=1)
    assert await site.pages.write_report(GERMAN) is True


async def test_unusable_reports_are_given_up(site: Site) -> None:
    writer = with_writer(site, None, None, None, None)
    await site.show(finished())
    site.clock.now += timedelta(hours=1)
    assert [await site.pages.write_report(GERMAN) for _ in range(4)] == [True, True, True, False]
    await site.show(finished(venue=Venue(name="Stadion")))  # saved again with the same facts
    site.clock.now += timedelta(hours=1)
    assert await site.pages.write_report(GERMAN) is False
    assert len(writer.facts) == 3


async def test_outage_does_not_use_up_the_attempts(site: Site) -> None:
    writer = with_writer(site)
    writer.down = True
    await site.show(finished())
    site.clock.now += timedelta(hours=1)
    for _ in range(4):
        with pytest.raises(ReportUnavailable):
            await site.pages.write_report(GERMAN)
    writer.down = False
    assert await site.pages.write_report(GERMAN) is True
    assert TEXT in await site.html(PATH)


def test_facts_hold_the_course_of_the_match() -> None:
    red = TimelineEvent(kind=TimelineKind.RED_CARD, side=Side.AWAY, minute=70, player="R. Rot")
    taken_back = goal(60).model_copy(update={"cancelled": True})
    match = finished(timeline=(goal(12), goal(50, Side.AWAY), taken_back, red, goal(88)))
    facts = facts_for(GERMAN, match, LOWER)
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
    found = problem_with(GERMAN, text, FACTS)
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
        requests.append(json.loads(request.content))
        return httpx2.Response(200, json=message(TEXT.replace(". ", ".\n")))

    assert await claude(respond).write(GERMAN, FACTS) == TEXT
    assert requests[0]["model"] == "claude-haiku-5-5"
    assert requests[0]["system"] == GERMAN.text("report.prompt")
    assert FACTS in requests[0]["messages"][0]["content"]


async def test_refused_cut_off_and_failed_answers() -> None:
    for reason in ("refusal", "max_tokens"):
        writer = claude(lambda _, r=reason: httpx2.Response(200, json=message(TEXT, r)))
        assert await writer.write(GERMAN, FACTS) is None
    with pytest.raises(ReportUnavailable):
        await claude(lambda _: httpx2.Response(529, json={})).write(GERMAN, FACTS)


# --- Other languages ------------------------------------------------------------------


def page_of(language: Language) -> str:
    return language.match_prefix + PATH.removeprefix(GERMAN.match_prefix)


async def write_all(site: Site, language: Language) -> int:
    """Write until there is nothing left to do; how many reports were requested."""
    count = 0
    while await site.pages.write_report(language):
        count += 1
    return count


async def test_every_page_shows_the_report_of_its_language_only(site: Site) -> None:
    with_writer(site, *(f"{TEXT} [{code}]" for code in LANGUAGES))
    await site.show(finished())
    site.clock.now += timedelta(minutes=11)
    for language in LANGUAGES.values():  # one report does not delay the next language
        assert language.text("article.heading") in await site.html(page_of(language))
        assert await write_all(site, language) == 1
    site.restart()
    for code, language in LANGUAGES.items():
        html = await site.html(page_of(language))
        assert [other for other in LANGUAGES if f"[{other}]" in html] == [code]
        assert language.text("page.report_note").replace("'", "&#39;") in html


async def test_changed_facts_outdate_the_reports_of_all_languages(site: Site) -> None:
    with_writer(site)
    await site.show(finished())
    site.clock.now += timedelta(minutes=11)
    for language in LANGUAGES.values():
        await write_all(site, language)
    await site.show(finished(timeline=(goal(13), goal(50, Side.AWAY), goal(88))))
    for language in LANGUAGES.values():
        assert TEXT not in await site.html(page_of(language))
    site.clock.now += timedelta(minutes=11)
    for language in LANGUAGES.values():
        assert await write_all(site, language) == 1


async def test_limits_and_attempts_count_per_language(pages_db: Path) -> None:
    site = Site(report_daily_limit=2, report_daily_limit_other_languages=1)
    with_writer(site, None, None, None)
    matches = [finished(id=f"af-{number}") for number in range(4)]
    await site.show(*matches)
    site.clock.now += timedelta(hours=1)
    assert await write_all(site, GERMAN) == 2
    for language in LANGUAGES.values():
        assert await write_all(site, language) == (0 if language is GERMAN else 1)
    site.restart()
    with_writer(site)
    for language in LANGUAGES.values():
        assert await write_all(site, language) == 0
    site.clock.now += timedelta(days=1)
    for language in LANGUAGES.values():
        assert await write_all(site, language) == (2 if language is GERMAN else 1)


async def test_giving_up_in_one_language_leaves_the_others(site: Site) -> None:
    with_writer(site, None, None, None)
    await site.show(finished())
    site.clock.now += timedelta(hours=1)
    assert await write_all(site, ENGLISH) == 3
    assert await write_all(site, GERMAN) == 1
    assert TEXT in await site.html(PATH)
    assert ENGLISH.text("article.heading") in await site.html(page_of(ENGLISH))


async def test_failure_in_one_language_does_not_stop_the_others(site: Site) -> None:
    writer = with_writer(site)
    writer.down_in = {"de"}
    await site.show(finished())
    site.clock.now += timedelta(hours=1)
    site.pages.start()
    try:
        async with asyncio.timeout(5):
            while len(writer.languages) < len(LANGUAGES) - 1:
                await asyncio.sleep(0.01)
    finally:
        await site.pages.aclose()
    assert sorted(writer.languages) == sorted(LANGUAGES.keys() - {"de"})


VERSION_1 = """
CREATE TABLE matches (
    id TEXT PRIMARY KEY, slug TEXT NOT NULL, slug_base TEXT NOT NULL, league TEXT NOT NULL,
    top INTEGER NOT NULL, day TEXT NOT NULL, kickoff TEXT NOT NULL, status TEXT NOT NULL,
    home TEXT NOT NULL, away TEXT NOT NULL, score TEXT NOT NULL, visible INTEGER NOT NULL,
    updated_at TEXT NOT NULL, next_check TEXT, moved_from TEXT, report TEXT,
    report_key TEXT NOT NULL, report_due INTEGER NOT NULL,
    report_attempts INTEGER NOT NULL DEFAULT 0, state BLOB NOT NULL
);
CREATE INDEX matches_day ON matches (day, league);
CREATE INDEX matches_visible ON matches (day, updated_at) WHERE visible = 1;
CREATE INDEX matches_check ON matches (next_check) WHERE next_check IS NOT NULL;
CREATE INDEX matches_report ON matches (top, kickoff) WHERE report_due = 1;
CREATE TABLE urls (slug TEXT PRIMARY KEY, match_id TEXT NOT NULL REFERENCES matches);
CREATE TABLE leagues (key TEXT PRIMARY KEY, data TEXT NOT NULL);
CREATE TABLE report_days (day TEXT PRIMARY KEY, count INTEGER NOT NULL);
PRAGMA user_version = 1;
"""


def turn_into_version_1(path: Path, reports: dict[str, tuple[str | None, int, int]]) -> None:
    """Rewrite an archive as version 1. `reports`: match id -> report, due, attempts."""
    new = sqlite3.connect(path)
    new.row_factory = sqlite3.Row
    tables = {
        table: [dict(row) for row in new.execute(f"SELECT * FROM {table}")]
        for table in ("matches", "urls", "leagues")
    }
    new.close()
    for file in path.parent.glob(path.name + "*"):
        file.unlink()
    old = sqlite3.connect(path)
    old.executescript(VERSION_1)
    for row in tables["matches"]:
        del row["changed_at"], row["report_wanted"]
        row["report"], row["report_due"], row["report_attempts"] = reports[row["id"]]
    for table, rows in tables.items():
        for row in rows:
            places = ", ".join(f":{name}" for name in row)
            old.execute(f"INSERT INTO {table} ({', '.join(row)}) VALUES ({places})", row)
    old.execute("INSERT INTO report_days VALUES ('2026-12-26', 2)")
    old.commit()
    old.close()


async def test_archive_of_version_1_keeps_its_german_reports(pages_db: Path) -> None:
    site = Site(report_daily_limit=3)
    written = finished()
    due = finished(id="af-2", kickoff=START - timedelta(hours=3))
    given_up = finished(id="af-3", kickoff=START - timedelta(hours=4))
    planned = fixture(id="af-4", kickoff=START + timedelta(days=1))
    await site.show(written, due, given_up, planned)
    site.close()
    turn_into_version_1(
        pages_db,
        {"af-1": (TEXT, 0, 0), "af-2": (None, 1, 1), "af-3": (None, 0, 3), "af-4": (None, 0, 0)},
    )
    site.open()
    writer = with_writer(site)
    assert TEXT in await site.html(PATH)
    await site.show(written, due, given_up, planned)
    site.clock.now += timedelta(hours=1)
    assert await write_all(site, GERMAN) == 1  # only what was due; 2 of 3 are used up today
    assert await write_all(site, ENGLISH) == 3
    site.clock.now += timedelta(days=1)
    assert await write_all(site, GERMAN) == 0
    assert writer.languages == ["de", "en", "en", "en"]
    site.restart()
    assert TEXT in await site.html(PATH)


def test_key_of_the_facts_stays_the_same() -> None:
    """Another key makes every stored report be written again, in every language."""
    own_goal = TimelineEvent(kind=TimelineKind.OWN_GOAL, side=Side.AWAY, minute=60, player="E. E")
    penalty = TimelineEvent(kind=TimelineKind.PENALTY_GOAL, side=Side.AWAY, minute=45, added_time=2)
    assert facts_key(finished()) == "776e537c4287f45f"
    special = (goal(12), penalty, own_goal, goal(88), goal(110))
    match = finished(
        score=Score(home=3, away=2), fulltime_score=Score(home=2, away=2), timeline=special
    )
    assert facts_key(match) == "36d10ae85c6d35b6"


async def test_a_new_language_gets_reports_about_stored_matches(
    pages_db: Path, tmp_path: Path
) -> None:
    source = Path(__file__).parents[2] / "frontend"
    folder = tmp_path / "frontend"
    (folder / "i18n").mkdir(parents=True)
    for code in ("de", "en"):
        text = (source / "i18n" / f"{code}.json").read_text(encoding="utf-8")
        (folder / "i18n" / f"{code}.json").write_text(text, encoding="utf-8")
    site = Site(frontend_dir=folder)
    await site.show(finished())
    site.close()
    italian = (source / "i18n" / "it.json").read_text(encoding="utf-8")
    (folder / "i18n" / "it.json").write_text(italian, encoding="utf-8")
    load_languages.cache_clear()
    site.open()
    with_writer(site)
    site.clock.now += timedelta(hours=1)
    assert await write_all(site, site.pages.languages["it"]) == 1


@pytest.mark.parametrize("code", LANGUAGES)
def test_facts_are_in_the_language_of_the_report(code: str) -> None:
    language = LANGUAGES[code]
    red = TimelineEvent(kind=TimelineKind.RED_CARD, side=Side.AWAY, minute=70, player="R. Rot")
    champions = TOP_LEAGUES_BY_KEY["ucl"]
    facts = facts_for(language, finished(timeline=(goal(12), red, goal(88))), champions)
    assert f"{language.league_name(champions)} ({language.country_name(champions)})" in facts
    assert language.score(Score(home=2, away=1)) in facts
    assert "R. Rot" in facts and "{" not in facts
    if code != "de":
        assert "Tor für" not in facts and "Minute:" not in facts and "2:1" not in facts


PADDING = " Borussia Dortmund, RB Leipzig." * 3


@pytest.mark.parametrize(
    ("code", "text", "problem"),
    [
        ("en", "Dortmund won 2-1. In minute 12: 1-0.", None),
        ("en", "Dortmund won 2\u20131.", None),
        ("en", "Dortmund won 1-2.", "unknown score"),
        ("en", "Dortmund won 1\u20132.", "unknown score"),
        ("en", "Dortmund won 1:2.", "unknown score"),
        ("en", "Dortmund won 1 to 2.", "unknown score"),
        ("en", "Dortmund won 2-1 in front of 81365 fans.", "unknown number"),
        ("en", "Dortmund won 2-1 against the odds.", "betting"),
        ("en", "Dortmund won 2-1, which is better.", None),
        ("tr", "Dortmund 2-1 kazand\u0131.", None),
        ("tr", "Dortmund 1'e 2 kazand\u0131.", "unknown score"),
        ("tr", "\u0130ddaa oranlar\u0131 2-1.", "betting"),
        ("es", "Dortmund gan\u00f3 por 1 a 2.", "unknown score"),
        ("es", "Dortmund gan\u00f3 2-1. Las cuotas eran altas.", "betting"),
        ("fr", "Dortmund gagne 2-1. Les cotes sont basses.", "betting"),
        ("fr", "Dortmund gagne 2-1 \u00e0 Paris.", None),
        ("it", "Il Dortmund vince 2-1. Scommesse aperte.", "betting"),
        ("pt", "O Dortmund venceu por 1 a 2.", "unknown score"),
        ("pt", "O Dortmund venceu por 2-1. Boa aposta.", "betting"),
    ],
)
def test_check_in_other_languages(code: str, text: str, problem: str | None) -> None:
    language = LANGUAGES[code]
    facts = facts_for(language, finished(), TOP_LEAGUES_BY_KEY["bl1"])
    found = problem_with(language, text + PADDING, facts)
    assert found is None if problem is None else (found or "").startswith(problem)


def test_a_name_is_no_betting_word() -> None:
    match = finished(home=Team(name="Odds BK"))
    facts = facts_for(ENGLISH, match, LOWER)
    assert problem_with(ENGLISH, "Odds BK won 2-1." + PADDING, facts) is None
