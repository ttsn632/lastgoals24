"""The match pages over the life of a match, through the real app."""

from __future__ import annotations

import json
import re
from datetime import timedelta
from html import unescape
from pathlib import Path

import pytest

from backend.config import Settings
from backend.main import create_app
from backend.models import Match, MatchStatus, Score, Side, Team, TimelineEvent, TimelineKind, Venue
from backend.providers import MockProvider
from backend.tv_rights import current_tv_rights
from tests.pages.conftest import (
    LOWER,
    PATH,
    START,
    TURKISH_CUP,
    FakeProvider,
    Site,
    finished,
    fixture,
    goal,
)


def title(html: str) -> str:
    return re.search(r"<title>(.*?)</title>", html)[1]  # type: ignore[index]


def robots(html: str) -> str:
    return re.search(r'<meta name="robots" content="(.*?)">', html)[1]  # type: ignore[index]


def structured(html: str) -> dict[str, object]:
    found = re.search(r'<script type="application/ld\+json">(.*?)</script>', html, re.S)
    assert found
    return json.loads(found[1])  # type: ignore[no-any-return]


def faq(html: str) -> tuple[str, str] | None:
    """Question and answer of the FAQ structured data."""
    for data in re.findall(r'<script type="application/ld\+json">(.*?)</script>', html, re.S):
        page = json.loads(data)
        if page["@type"] == "FAQPage":
            [question] = page["mainEntity"]
            return question["name"], question["acceptedAnswer"]["text"]
    return None


def visible_question(html: str) -> str:
    return unescape(re.search(r'<p class="tv-question">(.*?)</p>', html)[1])  # type: ignore[index]


def description(html: str) -> str:
    return unescape(re.search(r'<meta name="description" content="(.*?)">', html)[1])  # type: ignore[index]


def rows(html: str) -> list[tuple[str, str, str]]:
    """(flag, country, channels) of every line in the box, the visitor's country first."""
    found = re.findall(
        r'flags\.svg#(\w+)".*?class="tv-country">(.*?)<.*?class="tv-channels.*?">(.*?)<', html
    )
    return [(flag, unescape(country), unescape(text)) for flag, country, text in found]


async def sitemap_paths(site: Site) -> set[str]:
    """Paths of all match pages the sitemaps list right now."""
    site.pages._sitemap = None  # skip its cache
    index = (await site.get("/sitemap.xml")).text
    paths: set[str] = set()
    for day in re.findall(r"<loc>https://lastgoals24.com(/sitemap-spiele-.*?)</loc>", index):
        listed = (await site.get(day)).text
        paths |= set(re.findall(r"<loc>https://lastgoals24.com(.*?)</loc>", listed))
    return paths


async def test_finished_match_has_everything_in_the_html(site: Site) -> None:
    await site.show(finished(venue=Venue(name="Signal Iduna Park", city="Dortmund")))
    html = await site.html(PATH)
    assert title(html) == (
        "Dortmund – Leipzig 2:1 (26.12.2026) · Live-Ticker &amp; Ergebnis · Lastgoals24"
    )
    assert '<link rel="canonical" href="https://lastgoals24.com' + PATH in html
    assert '<meta property="og:url" content="https://lastgoals24.com' + PATH in html
    assert "Borussia Dortmund gegen RB Leipzig endet 2:1 (Halbzeit 1:0)" in html
    assert robots(html) == "index, follow"
    for text in ("Torschützen", "B. Beispiel", "88&#39;", "2. Halbzeit", "Stadion: Signal Iduna"):
        assert text in html
    assert "Samstag, 26.12.2026, 15:30 Uhr" in html  # Berlin time
    data = structured(html)
    assert data["@type"] == "SportsEvent"
    assert data["startDate"] == "2026-12-26T15:30:00+01:00"
    assert data["homeTeam"] == {"@type": "SportsTeam", "name": "Borussia Dortmund"}
    assert data["eventStatus"] == "https://schema.org/EventScheduled"
    assert data["location"] == {
        "@type": "Place",
        "name": "Signal Iduna Park",
        "address": "Dortmund",
    }
    assert "match.js" not in html  # nothing will change any more


async def test_life_of_a_top_league_match(site: Site) -> None:
    await site.show(fixture())
    preview = await site.html(PATH)
    assert title(preview).startswith("Dortmund – Leipzig: Wer zeigt es?")
    assert "Noch nicht angepfiffen" in preview
    assert robots(preview) == "index, follow"

    site.clock.now += timedelta(minutes=50)
    running = {"status": MatchStatus.FIRST_HALF, "timeline": (goal(12),)}
    await site.show(fixture(minute=20, score=Score(home=1), **running))
    live = await site.html(PATH)
    assert "Live, 20&#39;" in live and "<b>1:0</b>" in live
    assert "/js/match.js?v=" in live

    # Only the minute changed: nothing to store, but the page knows.
    await site.show(fixture(minute=21, score=Score(home=1), **running))
    assert "Live, 21&#39;" in await site.html(PATH)

    site.clock.now += timedelta(hours=2)
    await site.show(finished())
    assert "Beendet" in await site.html(PATH)


async def test_page_shows_a_teased_goal_together_with_the_live_list(pages_db: Path) -> None:
    site = Site(goal_teaser_seconds=6)
    running = {"status": MatchStatus.SECOND_HALF, "minute": 87}
    before = (goal(12), goal(50, Side.AWAY, "B. Beispiel"))
    await site.show(fixture(score=Score(home=1, away=1), timeline=before, **running))
    await site.show(finished())
    teased = await site.html(PATH)
    assert "<b>1:1</b>" in teased and "88&#39;" not in teased and "Beendet" not in teased

    site.clock.now += timedelta(seconds=6)
    await site.show(finished())
    site.restart()  # the archive has the goal too
    html = await site.html(PATH)
    assert "<b>2:1</b>" in html and "Beendet" in html


async def test_finished_match_stays_online_after_a_restart(site: Site) -> None:
    match = finished(
        fulltime_score=Score(home=1, away=1), venue=Venue(name="Stadion"), red_cards=Score(away=1)
    )
    await site.show(match)
    before = await site.html(PATH)
    site.restart()
    await site.show()  # the match is long gone from the live data
    assert await site.html(PATH) == before
    entry = site.pages.archive.find("af-1")
    assert entry is not None and entry.match == match.model_copy(
        update={"minute": None, "kicked_off": True}
    )
    assert PATH in await sitemap_paths(site)


async def test_events_survive_data_without_events(site: Site) -> None:
    await site.show(finished())
    site.restart()
    await site.show(finished(timeline=()))  # the daily list after a restart
    assert "B. Beispiel" in await site.html(PATH)


@pytest.mark.parametrize(
    ("match", "listed"),
    [
        (fixture(), True),
        (fixture(league=LOWER.key), False),
        (fixture(status=MatchStatus.POSTPONED), False),
        (fixture(status=MatchStatus.POSTPONED, league=LOWER.key), False),
        (fixture(status=MatchStatus.FIRST_HALF, league=LOWER.key), True),
        (finished(league=LOWER.key), True),
        (finished(timeline=()), True),  # a result is data
        (finished(timeline=(), score=Score(), halftime_score=None, score_known=False), False),
        (fixture(status=MatchStatus.CANCELLED), False),
        (fixture(status=MatchStatus.CANCELLED, kicked_off=True, league=LOWER.key), True),
        (finished(status=MatchStatus.CANCELLED), True),  # abandoned
        (finished(status=MatchStatus.CANCELLED, league=LOWER.key), True),
    ],
)
async def test_what_search_engines_may_list(site: Site, match: Match, listed: bool) -> None:
    await site.show(match)
    assert robots(await site.html(PATH)) == ("index, follow" if listed else "noindex, follow")
    assert await sitemap_paths(site) == ({PATH} if listed else set())


async def test_lower_league_is_listed_from_kickoff_on(site: Site) -> None:
    await site.show(fixture(league=LOWER.key))
    assert await sitemap_paths(site) == set()
    await site.show(fixture(league=LOWER.key, status=MatchStatus.FIRST_HALF))
    assert await sitemap_paths(site) == {PATH}
    assert ">Iran<" in await site.html(PATH)


async def test_postponed_match_shows_its_new_date_and_the_old_address_leads_there(
    site: Site,
) -> None:
    await site.show(fixture(status=MatchStatus.POSTPONED))
    html = await site.html(PATH)
    assert "Verschoben" in html and "Der neue Termin steht noch nicht fest" in html
    assert title(html).startswith("Dortmund – Leipzig verschoben (26.12.2026)")
    assert structured(html)["eventStatus"] == "https://schema.org/EventPostponed"
    assert robots(html) == "noindex, follow"
    assert await sitemap_paths(site) == set()

    # Weeks later the provider names a date. Nobody but the daily recheck would notice.
    site.restart()
    site.provider.live = []
    site.provider.known["af-1"] = fixture(kickoff=START + timedelta(days=30))
    site.clock.now += timedelta(days=1, hours=1)
    await site.pages.sync_once()
    assert ["af-1"] in site.provider.asked_ids

    moved = await site.get(PATH)
    assert moved.status_code == 301
    assert moved.headers["location"] == "/spiel/dortmund-leipzig-2027-01-25"
    html = await site.html(moved.headers["location"])
    assert "Verschoben: Das Spiel war für den 26.12.2026 angesetzt." in html
    assert "Neuer Termin: Montag, 25.01.2027, 15:00 Uhr" in html
    data = structured(html)
    assert data["eventStatus"] == "https://schema.org/EventRescheduled"
    assert data["previousStartDate"] == "2026-12-26T15:30:00+01:00"
    assert robots(html) == "index, follow"
    assert await sitemap_paths(site) == {moved.headers["location"]}


async def test_open_date_is_never_a_new_date(site: Site) -> None:
    await site.show(fixture(status=MatchStatus.POSTPONED))
    site.restart()
    site.provider.live = []
    placeholder = START + timedelta(days=20)
    site.provider.known["af-1"] = fixture(kickoff=placeholder, kickoff_known=False)
    site.clock.now += timedelta(days=1, hours=1)
    await site.pages.sync_once()
    for _ in range(2):  # also from the archive alone, and after the old date is stale
        html = await site.html(PATH)
        assert "Anstoß: Termin noch offen" in html
        assert "Das Spiel war für den 26.12.2026 angesetzt. Der neue Termin steht noch" in html
        assert "15.01.2027" not in html and "Neuer Termin" not in html
        assert "Noch kein Ergebnis" not in html
        assert "startDate" not in structured(html)
        assert structured(html)["eventStatus"] == "https://schema.org/EventPostponed"
        assert robots(html) == "noindex, follow"
        assert await sitemap_paths(site) == set()
        site.restart()
        site.clock.now += timedelta(days=1, hours=1)
        await site.pages.sync_once()

    # Postponed again with the placeholder: still no date.
    site.provider.known["af-1"] = fixture(kickoff=placeholder, status=MatchStatus.POSTPONED)
    site.clock.now += timedelta(days=1, hours=1)
    await site.pages.sync_once()
    html = await site.html(PATH)
    assert "Verschoben" in html and "15.01.2027" not in html

    site.provider.known["af-1"] = fixture(kickoff=START + timedelta(days=30))
    site.clock.now += timedelta(days=1, hours=1)
    await site.pages.sync_once()
    moved = await site.get(PATH)
    assert moved.status_code == 301
    assert moved.headers["location"] == "/spiel/dortmund-leipzig-2027-01-25"
    html = await site.html(moved.headers["location"])
    assert "war für den 26.12.2026 angesetzt. Neuer Termin: Montag, 25.01.2027" in html
    assert structured(html)["previousStartDate"] == "2026-12-26T15:30:00+01:00"


async def test_match_that_never_had_a_date(site: Site) -> None:
    other = fixture(id="af-2", home=Team(name="SC Freiburg"))
    await site.show(fixture(kickoff_known=False), other)
    html = await site.html(PATH)
    assert "Anstoß: Termin noch offen" in html
    assert "26.12.2026" not in html and "Verschoben" not in html
    assert "startDate" not in structured(html)
    assert PATH not in await site.html("/spiel/freiburg-leipzig-2026-12-26")
    response = await site.get("/api/matches")
    # Browsers need to know that the kickoff is a placeholder: it is no TV slot.
    known = {match["id"]: match["kickoff_known"] for match in response.json()["matches"]}
    assert known == {"af-1": False, "af-2": True}
    assert "kicked_off" not in response.text

    # The first real date is not a postponement.
    await site.show(fixture(kickoff=START + timedelta(days=2)), other)
    moved = await site.get(PATH)
    html = await site.html(moved.headers["location"])
    assert "28.12.2026" in html and "Verschoben" not in html


async def test_cancelled_while_the_date_was_open(site: Site) -> None:
    await site.show(fixture(kickoff_known=False))
    await site.show(fixture(kickoff=START + timedelta(days=20), status=MatchStatus.CANCELLED))
    html = await site.html(PATH)
    assert "Abgesagt" in html and "Termin noch offen" not in html
    assert "2026)" not in html and "15.01.2027" not in html


async def test_new_kickoff_time_on_the_same_day_is_not_postponed(site: Site) -> None:
    await site.show(fixture())
    await site.show(fixture(kickoff=START + timedelta(hours=3)))
    html = await site.html(PATH)
    assert "18:00 Uhr" in html and "Verschoben" not in html


@pytest.mark.parametrize("league", ["bl1", LOWER.key])
async def test_abandoned_match_stays_listed_but_one_called_off_does_not(
    site: Site, league: str
) -> None:
    running = {"league": league, "score": Score(home=1), "timeline": (goal(12),)}
    called_off = fixture(id="af-2", home=Team(name="SC Freiburg"), league=league)
    await site.show(fixture(status=MatchStatus.SECOND_HALF, minute=70, **running), called_off)
    assert PATH in await sitemap_paths(site)

    cancelled = called_off.model_copy(update={"status": MatchStatus.CANCELLED})
    await site.show(fixture(status=MatchStatus.CANCELLED, **running), cancelled)
    site.clock.now += timedelta(days=2)
    await site.pages.sync_once()
    html = await site.html(PATH)
    assert "Abgebrochen" in html and "<b>1:0</b>" in html
    assert robots(html) == "index, follow"
    html = await site.html("/spiel/freiburg-leipzig-2026-12-26")
    assert "Abgesagt" in html
    assert robots(html) == "noindex, follow"
    assert await sitemap_paths(site) == {PATH}


async def test_cancelled_and_abandoned(site: Site) -> None:
    await site.show(fixture(status=MatchStatus.CANCELLED))
    html = await site.html(PATH)
    assert "Abgesagt" in html and "<b>0:0</b>" not in html
    await site.show(finished(status=MatchStatus.CANCELLED))
    html = await site.html(PATH)
    assert "Abgebrochen" in html and "2:1" in html


async def test_unknown_result_is_not_shown_as_nil_nil(site: Site) -> None:
    await site.show(finished(timeline=(), score=Score(), halftime_score=None, score_known=False))
    html = await site.html(PATH)
    assert "Ergebnis nicht bekannt" in html
    assert "<b>0:0</b>" not in html


@pytest.mark.parametrize("known_date", [True, False])
async def test_match_that_never_started_disappears_from_search(
    site: Site, known_date: bool
) -> None:
    await site.show(fixture(kickoff_known=known_date))
    assert await sitemap_paths(site) == {PATH}
    site.restart()
    site.provider.known.clear()
    site.clock.now += timedelta(days=2)
    await site.pages.sync_once()
    html = await site.html(PATH)
    assert robots(html) == "noindex, follow"
    assert await sitemap_paths(site) == set()


@pytest.mark.parametrize("league", ["bl1", LOWER.key])
@pytest.mark.parametrize(
    ("status", "label", "snippet"),
    [
        (MatchStatus.INTERRUPTED, "Unterbrochen", "unterbrochen beim Stand von 1:0"),
        (MatchStatus.SECOND_HALF, "Letzter bekannter Stand", "letzter bekannter Stand 1:0"),
    ],
)
async def test_started_match_without_an_end_stays_listed(
    site: Site, league: str, status: MatchStatus, label: str, snippet: str
) -> None:
    match = fixture(status=status, league=league, score=Score(home=1), timeline=(goal(12),))
    await site.show(match)
    site.restart()
    if status is not MatchStatus.INTERRUPTED:
        site.provider.known.clear()  # gone from the provider altogether
    site.provider.live = []
    for days in (2, 21):
        site.clock.now += timedelta(days=days)
        await site.pages.sync_once()
        html = await site.html(PATH)
        assert label in html and snippet in html and "<b>1:0</b>" in html
        assert "steht es live" not in html
        assert robots(html) == "index, follow"
        assert await sitemap_paths(site) == {PATH}


async def test_goalless_abandoned_match_is_not_called_off(site: Site) -> None:
    running = fixture(status=MatchStatus.FIRST_HALF, minute=30, league=LOWER.key)
    await site.show(running)
    site.restart()
    await site.show(fixture(status=MatchStatus.CANCELLED, league=LOWER.key))
    site.clock.now += timedelta(days=2)
    await site.pages.sync_once()
    html = await site.html(PATH)
    assert "Abgebrochen" in html and "wurde abgebrochen" in html
    assert title(html).startswith("Dortmund – Leipzig abgebrochen")
    assert "bgesagt" not in html
    assert "<b>0:0</b>" in html
    assert robots(html) == "index, follow"
    assert await sitemap_paths(site) == {PATH}


EMPTY = {"score": Score(), "halftime_score": None, "score_known": False, "timeline": ()}


async def test_final_minute_alone_is_no_data(site: Site) -> None:
    await site.show(finished(kicked_off=True, league=LOWER.key, **EMPTY))
    html = await site.html(PATH)
    assert "Ergebnis nicht bekannt" in html
    assert robots(html) == "noindex, follow"
    assert await sitemap_paths(site) == set()


SUSPENDED = {"score": Score(home=1), "timeline": (goal(12, player="E. Erster"),)}


@pytest.mark.parametrize("sent_score", [{"score_known": False}, {}])
async def test_planned_again_keeps_the_last_known_state_until_it_goes_on(
    site: Site, sent_score: dict[str, bool]
) -> None:
    await site.show(fixture(status=MatchStatus.INTERRUPTED, league=LOWER.key, **SUSPENDED))
    for status in (MatchStatus.POSTPONED, MatchStatus.SCHEDULED):
        await site.show(fixture(status=status, league=LOWER.key, **sent_score))
        site.clock.now += timedelta(days=2)
        await site.pages.sync_once()
        html = await site.html(PATH)
        assert "Unterbrochen – Fortsetzung geplant" in html and "Verschoben" not in html
        assert "wurde beim Stand von 1:0 unterbrochen" in html
        assert html.count("<b>1:0</b>") == 2  # the score and the goal
        assert html.count("E. Erster") == 2  # scorers and timeline
        assert robots(html) == "index, follow"
        assert await sitemap_paths(site) == {PATH}

    goals = (*SUSPENDED["timeline"], goal(80, Side.AWAY, "Z. Zweiter"))
    running = {"score": Score(home=1, away=1), "timeline": goals, "league": LOWER.key}
    await site.show(fixture(status=MatchStatus.SECOND_HALF, minute=81, **running))
    html = await site.html(PATH)
    assert "Live, 81" in html and "Z. Zweiter" in html and "Fortsetzung" not in html


async def test_replay_starts_from_nil_nil(site: Site) -> None:
    await site.show(fixture(status=MatchStatus.INTERRUPTED, **SUSPENDED))
    await site.show(fixture(score_known=False))
    await site.show(fixture(status=MatchStatus.FIRST_HALF, minute=3))
    html = await site.html(PATH)
    assert "<b>0:0</b>" in html and "E. Erster" not in html


@pytest.mark.parametrize(
    ("status", "label"),
    [
        (MatchStatus.CANCELLED, "Abgebrochen, letzter bekannter Stand"),
        (MatchStatus.FINISHED, "Beendet, Ergebnis nicht bekannt, letzter bekannter Stand"),
    ],
)
async def test_last_known_score_is_not_called_the_result(
    site: Site, status: MatchStatus, label: str
) -> None:
    await site.show(fixture(status=MatchStatus.INTERRUPTED, **SUSPENDED))
    await site.show(fixture(status=status, **EMPTY))
    html = await site.html(PATH)
    assert label in html and "<b>1:0</b>" in html and "E. Erster" in html
    assert "<b>0:0</b>" not in html and "endet 1:0" not in html and "1:0" not in title(html)
    assert robots(html) == "index, follow"
    assert site.pages.archive.next_report("de", site.clock.now + timedelta(days=1)) is None

    await site.show(finished())
    html = await site.html(PATH)
    assert "endet 2:1" in html and "letzter bekannter Stand" not in html


async def test_live_score_survives_a_poll_without_goals(site: Site) -> None:
    await site.show(fixture(status=MatchStatus.SECOND_HALF, minute=60, **SUSPENDED))
    await site.show(fixture(status=MatchStatus.SECOND_HALF, minute=61, score_known=False))
    html = await site.html(PATH)
    assert "Live, 61" in html and "<b>1:0</b>" in html and "E. Erster" in html


async def test_known_result_survives_an_answer_without_one(site: Site) -> None:
    await site.show(finished())
    await site.show(finished(**EMPTY))
    html = await site.html(PATH)
    assert "endet 2:1" in html and "letzter bekannter Stand" not in html


async def test_started_match_stays_listed_when_it_is_planned_again(site: Site) -> None:
    await site.show(fixture(status=MatchStatus.INTERRUPTED, league=LOWER.key))
    for status in (MatchStatus.POSTPONED, MatchStatus.SCHEDULED):
        await site.show(fixture(status=status, league=LOWER.key))
        site.clock.now += timedelta(days=2)
        await site.pages.sync_once()
        assert robots(await site.html(PATH)) == "index, follow"
        assert await sitemap_paths(site) == {PATH}
    assert "Unterbrochen" in await site.html(PATH)


async def test_same_teams_twice_on_a_day_get_two_addresses(site: Site) -> None:
    await site.show(fixture(), fixture(id="af-2", league=LOWER.key))
    assert (await site.get("/spiel/af-1")).headers["location"] == PATH
    assert (await site.get("/spiel/af-2")).headers["location"] == f"{PATH}-2"


async def test_shootout(site: Site) -> None:
    def kick(side: Side, scored: bool) -> TimelineEvent:
        kind = TimelineKind.SHOOTOUT_SCORED if scored else TimelineKind.SHOOTOUT_MISSED
        return TimelineEvent(kind=kind, side=side, minute=120, player=f"{side} {scored}")

    kicks = (kick(Side.HOME, True), kick(Side.AWAY, False), kick(Side.HOME, True))
    await site.show(finished(timeline=(goal(12), *kicks), score=Score(home=1, away=1)))
    html = await site.html(PATH)
    assert "Beendet, 2:0 im Elfmeterschießen" in html
    assert "<b>1:1</b>" in html


async def test_names_are_escaped_everywhere(site: Site) -> None:
    evil = "</script><b>x"
    await site.show(finished(home=Team(name=evil), timeline=(goal(1, player=evil),)))
    location = (await site.get("/spiel/af-1")).headers["location"]
    html = await site.html(location)
    assert evil not in html
    assert structured(html)["homeTeam"] == {"@type": "SportsTeam", "name": evil}


async def test_logos_follow_todays_settings_not_those_of_the_past(site: Site) -> None:
    logo = "https://media.api-sports.io/football/teams/165.png"
    await site.show(finished(home=Team(name="Borussia Dortmund", logo=logo)))
    assert logo in await site.html(PATH)
    site.close()
    site.settings = Settings(_env_file=None, show_team_logos=False, show_league_logos=False)  # type: ignore[call-arg]
    site.open()
    response = await site.get(PATH)
    assert logo not in response.text
    assert "media.api-sports.io" not in response.headers["content-security-policy"]


async def test_links_to_other_matches_of_the_day(site: Site) -> None:
    other = finished(id="af-2", home=Team(name="SC Freiburg"), away=Team(name="FC Augsburg"))
    foreign = finished(id="af-3", home=Team(name="Persepolis"), league=LOWER.key)
    await site.show(finished(), other, foreign)
    html = await site.html(PATH)
    assert 'href="/spiel/freiburg-augsburg-2026-12-26"' in html
    assert "Persepolis" not in html


async def test_unknown_page_and_unknown_day(site: Site) -> None:
    response = await site.get("/spiel/gibt-es-nicht-2026-12-26")
    assert response.status_code == 404
    assert "Spiel nicht gefunden" in response.text and robots(response.text) == "noindex"
    assert (await site.get("/sitemap-spiele-2020-01-01.xml")).status_code == 404


async def test_etag(site: Site) -> None:
    await site.show(finished())
    etag = (await site.get(PATH)).headers["etag"]
    assert (await site.get(PATH, If_None_Match=etag)).status_code == 304
    assert (await site.get(PATH, If_None_Match='"other"')).status_code == 200


async def test_robots_txt_and_sitemap_index(site: Site) -> None:
    await site.show(finished(), fixture(id="af-9", kickoff=START + timedelta(days=1)))
    text = (await site.get("/robots.txt")).text
    assert "Sitemap: https://lastgoals24.com/sitemap.xml" in text
    index = await site.get("/sitemap.xml")
    assert index.headers["content-type"].startswith("application/xml")
    assert "sitemap-spiele-2026-12-26.xml</loc><lastmod>2026-12-26T14:00:00+00:00" in index.text
    assert "sitemap-spiele-2026-12-27.xml" in index.text
    assert "<loc>https://lastgoals24.com/</loc>" in (await site.get("/sitemap-start.xml")).text


async def test_only_visitors_count_as_page_views(site: Site) -> None:
    await site.show(finished())
    browser = "Mozilla/5.0 (Macintosh)"
    google = "https://www.google.com/"
    await site.get(PATH, User_Agent=browser, Referer=google)
    await site.get(PATH, User_Agent=browser, X_LG24_Refresh="1")
    [today] = [day for day in site.state.stats.last_days() if day.page_views]
    assert (today.page_views, today.referrers) == (1, {"google.com": 1})


async def test_a_broken_archive_does_not_stop_the_live_scores(site: Site) -> None:
    site.settings.seo_db_path.parent.mkdir(parents=True)
    site.settings.seo_db_path.write_bytes(b"this is no database, but long enough to look like one")
    await site.show(finished())
    assert len((await site.get("/api/matches")).json()["matches"]) == 1


async def test_simulated_matches_are_never_listed_nor_stored() -> None:
    settings = Settings(_env_file=None)  # type: ignore[call-arg]
    app = create_app(settings, MockProvider(seed=4), start_poller=False)
    state = app.state.lastgoals
    await state.poller.poll_once()
    assert state.pages.archive.find("mock-bl1-1-0").indexable is False
    assert state.pages.archive.listed_days() == []
    assert not settings.seo_db_path.exists()


# --- Maintenance --------------------------------------------------------------------


async def test_previews_only_of_top_leagues_and_few_requests(site: Site) -> None:
    tomorrow = START + timedelta(days=1)
    site.provider.known = {
        "af-1": fixture(kickoff=tomorrow),
        "af-2": fixture(id="af-2", kickoff=tomorrow, league=LOWER.key),
    }
    await site.pages.sync_once()
    await site.pages.sync_once()
    assert len(site.provider.asked_days) == 14
    assert await sitemap_paths(site) == {"/spiel/dortmund-leipzig-2026-12-27"}
    assert (await site.get("/spiel/af-2")).status_code == 404
    site.clock.now += timedelta(hours=12)
    await site.pages.sync_once()
    assert len(site.provider.asked_days) == 28


async def test_previews_of_a_league_with_known_channels(site: Site) -> None:
    """The Turkish Cup is no top league, but people ask who shows it."""
    in_two_weeks = START + timedelta(days=14)
    site.provider.known = {"af-1": fixture(kickoff=in_two_weeks, league=TURKISH_CUP.key)}
    await site.pages.sync_once()
    path = "/spiel/dortmund-leipzig-2027-01-09"
    assert await sitemap_paths(site) == {path}
    turkey = (await site.get(path, CF_IPCountry="TR")).text
    assert robots(turkey) == "index, follow"
    assert rows(turkey)[:2] == [
        ("tr", "Türkei", "Free-TV: ATV, A Spor, A Haber"),
        ("de", "Deutschland", "Sportdigital · DAZN"),
    ]


async def test_after_the_season_of_the_channels_only_top_leagues_have_previews(
    site: Site,
) -> None:
    last_day = current_tv_rights().valid_until
    kickoff = START.replace(year=last_day.year, month=last_day.month, day=last_day.day)
    site.clock.now = kickoff - timedelta(days=1)
    cup = {"league": TURKISH_CUP.key}
    site.provider.known = {
        "af-1": fixture(kickoff=kickoff, **cup),
        "af-2": fixture(id="af-2", kickoff=kickoff + timedelta(days=1), **cup),
        "af-3": fixture(
            id="af-3", kickoff=kickoff + timedelta(days=1), home=Team(name="SC Freiburg")
        ),
    }
    await site.pages.sync_once()
    listed = {"/spiel/dortmund-leipzig-2027-06-30", "/spiel/freiburg-leipzig-2027-07-01"}
    assert await sitemap_paths(site) == listed
    assert (await site.get("/spiel/af-2")).status_code == 404

    # The daily list brings the match anyway: a page, but not for search engines.
    await site.show(site.provider.known["af-2"])
    assert robots(await site.html("/spiel/dortmund-leipzig-2027-07-01")) == "noindex, follow"
    assert await sitemap_paths(site) == listed


async def test_preview_follows_a_match_to_another_day(site: Site) -> None:
    day = START + timedelta(days=2)
    site.provider.known = {
        "af-1": fixture(kickoff=day),
        "af-2": fixture(id="af-2", home=Team(name="SC Freiburg"), kickoff=day),
    }
    await site.pages.sync_once()
    site.provider.known["af-1"] = fixture(kickoff=day + timedelta(days=20))
    site.clock.now += timedelta(hours=12)
    await site.pages.sync_once()
    response = await site.get("/spiel/dortmund-leipzig-2026-12-28")
    assert response.headers["location"] == "/spiel/dortmund-leipzig-2027-01-17"


async def test_match_that_ended_while_the_server_was_down(site: Site) -> None:
    await site.show(fixture(status=MatchStatus.FIRST_HALF, minute=5))
    site.restart()
    site.provider.known["af-1"] = finished()
    site.clock.now += timedelta(hours=9)
    await site.pages.sync_once()
    assert "<b>2:1</b>" in await site.html(PATH)


async def test_running_matches_cost_no_extra_requests(site: Site) -> None:
    await site.show(fixture(status=MatchStatus.SECOND_HALF))
    site.clock.now += timedelta(hours=4)
    await site.pages.sync_once()
    assert site.provider.asked_ids == []


async def test_missing_events_are_loaded_and_every_result_is_checked_once_more(
    site: Site,
) -> None:
    await site.show(finished(timeline=()))
    site.provider.known["af-1"] = finished()
    site.clock.now += timedelta(minutes=11)
    await site.pages.sync_once()
    assert "B. Beispiel" in await site.html(PATH)
    site.provider.known["af-1"] = finished(timeline=(goal(12, player="C. Korrektur"),))
    for _ in range(3):
        site.clock.now += timedelta(hours=6)
        await site.pages.sync_once()
    assert "C. Korrektur" in await site.html(PATH)
    # After 11 minutes, 5 hours after kickoff, and once more because that changed something.
    assert len(site.provider.asked_ids) <= 3


async def test_correction_shows_while_the_match_is_still_in_the_live_data(site: Site) -> None:
    await site.show(finished())
    corrected = (goal(12, player="C. Korrektur"), goal(50, Side.AWAY, "B. Beispiel"), goal(88))
    site.provider.known["af-1"] = finished(timeline=corrected)
    site.clock.now += timedelta(hours=6)
    await site.pages.sync_once()
    await site.state.poller.poll_once()
    assert "af-1" in site.state.store.matches
    assert "C. Korrektur" in await site.html(PATH)


async def test_running_score_only_if_the_goals_add_up(site: Site) -> None:
    await site.show(finished())
    assert "<b>1:1</b>" in await site.html(PATH)
    wrong_side = (goal(12), goal(50, Side.AWAY, "B. Beispiel"), goal(88, Side.AWAY))
    await site.show(finished(timeline=wrong_side))
    html = await site.html(PATH)
    assert "B. Beispiel" in html
    assert "<b>1:1</b>" not in html and "<b>1:2</b>" not in html


async def test_provider_failure_is_tried_again(site: Site) -> None:
    provider: FakeProvider = site.provider
    await site.show(finished(timeline=()))
    provider.known["af-1"] = finished()
    provider.down = True
    site.clock.now += timedelta(minutes=11)
    with pytest.raises(Exception, match="down"):
        await site.pages.sync_once()
    provider.down = False
    await site.pages.sync_once()
    assert "B. Beispiel" in await site.html(PATH)


async def test_page_names_the_channels_of_all_countries(site: Site) -> None:
    await site.show(fixture(), fixture(id="af-2", league=LOWER.key, home=Team(name="Persepolis")))
    default = await site.html(PATH)
    germany = ("de", "Deutschland", "Sky · Konferenz: DAZN · teils Free-TV: RTL")  # Saturday 15:30
    assert rows(default)[0] == germany
    assert ("pl", "Polen", "Eleven Sports") in rows(default)
    assert default.count("is-own") == 1
    assert default.index("is-own") < default.index("tv-more") < default.index(">Österreich<")

    turkey = (await site.get(PATH, CF_IPCountry="TR")).text
    assert rows(turkey)[:2] == [("tr", "Türkei", "S Sport Plus"), germany]
    assert sorted(rows(turkey)) == sorted(rows(default))

    # Nothing is known for the Netherlands, which the page says.
    netherlands = (await site.get(PATH, CF_IPCountry="NL")).text
    assert rows(netherlands)[0] == ("nl", "Niederlande", "Kein Sender bekannt")
    assert "Niederlande" not in default
    assert "tv-box" not in await site.html("/spiel/persepolis-leipzig-2026-12-26")

    await site.show(fixture(status=MatchStatus.CANCELLED))
    html = await site.html(PATH)
    assert "tv-box" not in html and faq(html) is None


async def test_search_engines_see_the_same_whatever_the_country(site: Site) -> None:
    await site.show(fixture())
    pages = [(await site.get(PATH, CF_IPCountry=code)).text for code in ("DE", "US", "TR")]
    assert len({(title(html), description(html), faq(html)) for html in pages}) == 1


async def test_title_asks_who_shows_it_until_kickoff(site: Site) -> None:
    await site.show(fixture())
    html = await site.html(PATH)
    asks = "Dortmund – Leipzig: Wer zeigt es? TV & Livestream (26.12.2026)"
    assert unescape(title(html)) == asks
    assert description(html).startswith(
        "Wer zeigt Dortmund – Leipzig (Bundesliga) am Samstag, 26.12.2026, 15:30 Uhr live im TV "
        "und Stream? Deutschland: Sky · Konferenz: DAZN · teils Free-TV: RTL. Österreich: "
    )
    assert visible_question(html) == "Wer zeigt Dortmund – Leipzig heute (26.12.2026)?"
    assert faq(html)[0] == visible_question(html)  # type: ignore[index]
    assert "Türkei: S Sport Plus. " in faq(html)[1]  # type: ignore[index]

    for match, question in (
        (
            fixture(status=MatchStatus.FIRST_HALF),
            "Wer zeigt Dortmund – Leipzig heute (26.12.2026)?",
        ),
        (finished(), "Wer hat Dortmund – Leipzig heute (26.12.2026) gezeigt?"),
    ):
        await site.show(match)
        html = await site.html(PATH)
        assert "Live-Ticker & Ergebnis" in unescape(title(html))
        assert "Wer zeigt" not in title(html) + description(html)
        assert rows(html)[0][1] == "Deutschland"
        assert faq(html)[0] == visible_question(html) == question  # type: ignore[index]


async def test_question_names_the_day(site: Site) -> None:
    await site.show(fixture(kickoff=START + timedelta(days=1)))
    html = await site.html("/spiel/dortmund-leipzig-2026-12-27")
    assert visible_question(html) == "Wer zeigt Dortmund – Leipzig am 27.12.2026?"
    assert faq(html)[0] == visible_question(html)  # type: ignore[index]
    assert rows(html)[0][2] == "DAZN"  # the slot of Sunday

    await site.show(fixture(id="af-7", home=Team(name="SC Freiburg"), kickoff_known=False))
    html = await site.html((await site.get("/spiel/af-7")).headers["location"])
    assert visible_question(html) == "Wer zeigt Freiburg – Leipzig?"
    assert faq(html)[0] == visible_question(html)  # type: ignore[index]
    assert unescape(title(html)) == "Freiburg – Leipzig: Wer zeigt es? TV & Livestream"


async def test_result_wording_without_channels_or_when_the_match_is_overdue(site: Site) -> None:
    await site.show(fixture(league=LOWER.key))
    html = await site.html(PATH)
    assert "Live-Ticker & Ergebnis" in unescape(title(html)) and faq(html) is None
    await site.show(fixture())
    site.clock.now += timedelta(hours=4)
    assert "Live-Ticker & Ergebnis" in unescape(title(await site.html(PATH)))


async def test_page_outside_of_the_season_names_no_channels(site: Site) -> None:
    later = START + timedelta(days=365)
    site.clock.now = later
    await site.show(fixture(kickoff=later))
    assert "tv-box" not in await site.html("/spiel/dortmund-leipzig-2027-12-26")


async def test_footer_names_the_season_of_the_channels(site: Site) -> None:
    await site.show(fixture())
    for path in ("/", PATH):
        html = re.sub(r"<!--.*?-->", "", await site.html(path), flags=re.S)
        footer = re.search(r"<footer.*?</footer>", html, re.S)
        assert footer, path
        notice = f"TV-Angaben ohne Gewähr, Stand Saison {current_tv_rights().season}<"
        assert notice in footer[0], path
