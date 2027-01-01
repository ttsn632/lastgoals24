"""Start pages, match pages and sitemaps in every language, through the real app."""

from __future__ import annotations

import html as html_module
import json
import re
from datetime import UTC, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from backend.languages import Language, site_languages
from backend.models import Match, MatchStatus, Score, Side, Team, TimelineEvent, TimelineKind, Venue
from tests.pages.conftest import PATH, Site, finished, fixture, goal
from tests.pages.test_pages import description, faq, rows, visible_question

LANGUAGES = site_languages()
CODES = list(LANGUAGES)
OTHERS = CODES[1:]
URL = "https://lastgoals24.com"
SLUG = "dortmund-leipzig-2026-12-26"
RED = TimelineEvent(kind=TimelineKind.RED_CARD, side=Side.AWAY, minute=70, player="R. Ot")


def address(code: str, slug: str = SLUG) -> str:
    return LANGUAGES[code].match_prefix + slug


def versions(html: str) -> dict[str, str]:
    """hreflang -> address, from the head."""
    return dict(re.findall(r'<link rel="alternate" hreflang="([^"]+)" href="([^"]+)">', html))


def menu(html: str) -> dict[str, str]:
    """Language -> path, from the menu in the top bar."""
    links = re.search(r'<details class="lang-menu".*?</details>', html, re.S)
    assert links
    return {code: path for path, code in re.findall(r'href="([^"]+)" hreflang="(..)"', links[0])}


def text(html: str) -> str:
    """What a visitor reads."""
    body = html[html.index("<body") :]
    body = re.sub(r"<!--.*?-->|<script.*?</script>", "", body, flags=re.S)
    return html_module.unescape(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", body)))


def played() -> Match:
    return finished(venue=Venue(name="Signal Iduna Park", city="Dortmund"))


@pytest.mark.parametrize("code", CODES)
async def test_every_page_names_all_its_versions(site: Site, code: str) -> None:
    await site.show(played())
    for path_of in (address, lambda code: LANGUAGES[code].home):
        html = await site.html(path_of(code))
        assert f'<html lang="{code}"' in html
        assert html.count('rel="canonical"') == 1
        assert f'<link rel="canonical" href="{URL}{path_of(code)}">' in html
        expected = {other: URL + path_of(other) for other in CODES}
        assert versions(html) == expected | {"x-default": URL + path_of("de")}
        assert menu(html) == {other: path_of(other) for other in CODES}
        assert html.count('aria-current="true"') == 1


@pytest.mark.parametrize(
    ("code", "title", "words"),
    [
        (
            "en",
            "Dortmund – Leipzig 2-1 (26 December 2026) · Live score &amp; result · Lastgoals24",
            ["Full time", "Goalscorers", "Match summary", "Borussia Dortmund beat RB Leipzig."],
        ),
        (
            "tr",
            "Dortmund – Leipzig 2-1 (26.12.2026) · Canlı skor ve maç sonucu · Lastgoals24",
            ["Maç sonucu", "Golleri atanlar", "Kazanan taraf: Borussia Dortmund."],
        ),
        (
            "es",
            "Dortmund – Leipzig 2-1 (26/12/2026) · Resultado y marcador en directo · Lastgoals24",
            ["Finalizado", "Goleadores", "Victoria de Borussia Dortmund ante RB Leipzig."],
        ),
    ],
)
async def test_finished_match_in_its_language(
    site: Site, code: str, title: str, words: list[str]
) -> None:
    await site.show(played())
    html = await site.html(address(code))
    assert f"<title>{title}</title>" in html
    for word in words:
        assert word in text(html)
    data = json.loads(re.search(r'ld\+json">(.*?)</script>', html, re.S)[1])  # type: ignore[index]
    event = data["@graph"][0] if "@graph" in data else data
    assert URL + address(code) in json.dumps(event)


@pytest.mark.parametrize("code", OTHERS)
@pytest.mark.parametrize(
    "match",
    [
        fixture(),
        played(),
        finished(timeline=[goal(10), goal(20), RED, goal(80, Side.AWAY)]),
        fixture(status=MatchStatus.POSTPONED, kickoff_known=False),
        fixture(status=MatchStatus.CANCELLED),
        fixture(status=MatchStatus.HALF_TIME, minute=45, score=Score(home=1, away=0)),
        fixture(status=MatchStatus.INTERRUPTED, minute=60, score=Score(home=1, away=0)),
    ],
)
async def test_no_german_is_left(site: Site, code: str, match: Match) -> None:
    await site.show(match)
    html = await site.html(address(code))
    german = (
        r"Spiel(?!e\b)|Uhr\b|Anstoß|Halbzeit|Tor(e|schütze)|Ergebnis|Datenschutz|Impressum"
        r"|Stadion|Wappen|verschoben|abgesagt|unterbrochen|Karte|Deutschland|Elfmeter|Rechte"
    )
    head = html[: html.index("<body")]
    assert not re.search(german, text(html)), re.search(f".{{30}}({german}).{{30}}", text(html))
    assert not re.search(german, re.sub(r"<(style|link).*?>", "", head))
    assert "{" not in text(html)


@pytest.mark.parametrize("code", CODES)
async def test_start_page_is_complete(site: Site, code: str) -> None:
    html = await site.html(LANGUAGES[code].home)
    assert "data-i18n" not in html
    assert "lg24:" not in html
    assert f"<title>{LANGUAGES[code].text('index.title')}</title>" in html
    visible = text(html)
    for key in ("index.tab_upcoming", "index.leagues", "index.no_goals", "index.imprint"):
        assert LANGUAGES[code].text(key) in visible
    embedded = re.search(r'id="lg24-texts">(.*?)</script>', html, re.S)
    assert embedded
    texts = json.loads(embedded[1])
    assert texts["language"]["code"] == code
    assert texts["ui"] == LANGUAGES[code].texts["ui"]
    assert "<" not in embedded[1]


async def test_german_start_page_says_the_same_as_the_file(site: Site) -> None:
    """The texts stand twice: in index.html (for a plain web server) and in de.json."""
    file = (Path(__file__).parents[2] / "frontend" / "index.html").read_text(encoding="utf-8")
    html = await site.html("/")
    without_menu = re.sub(r'<details class="lang-menu".*?</details>', "", html, flags=re.S)
    season = re.search(r"Saison (\d{4}/\d{2})", file)
    assert season
    assert re.sub(r"Saison \d{4}/\d{2}", season[0], text(without_menu)) == text(file)
    marks = re.compile(r' data-i18n(?:-[a-z-]+)?="[^"]+"')
    attributes = re.compile(r'(?:title|aria-label|placeholder|content)="[^"]*"')
    plain = marks.sub("", re.sub(r"<!--.*?-->", "", file, flags=re.S))
    rendered = re.sub(r"<!--.*?-->", "", without_menu, flags=re.S)
    assert attributes.findall(rendered) == attributes.findall(plain)


@pytest.mark.parametrize("code", OTHERS)
async def test_legal_texts_are_only_linked_from_other_languages(site: Site, code: str) -> None:
    await site.show(played())
    for path in (LANGUAGES[code].home, address(code)):
        html = await site.html(path)
        for anchor in ("impressum", "datenschutz"):
            assert f'<a href="/#{anchor}" hreflang="de">' in html
            assert f'id="{anchor}"' not in html
        assert LANGUAGES[code].text("legal.german_only") in text(html)
    german = await site.html("/")
    assert 'id="impressum"' in german
    assert 'id="datenschutz"' in german
    assert LANGUAGES["de"].text("legal.german_only") not in text(german)


async def test_addresses_of_every_language(site: Site) -> None:
    await site.show(played())
    without_slash = await site.get("/en?live=1")
    assert (without_slash.status_code, without_slash.headers["location"]) == (301, "/en/?live=1")
    for path in ("/en/spiel/" + SLUG, "/xx/", "/nl/match/" + SLUG):
        assert (await site.get(path)).status_code == 404, path
    unknown = await site.get("/it/partita/nope")
    assert unknown.status_code == 404
    assert "Partita non trovata" in unknown.text
    assert "noindex" in unknown.text
    page = await site.get(address("it"))
    again = await site.get(address("it"), if_none_match=page.headers["etag"])
    assert again.status_code == 304


async def test_a_former_address_leads_to_the_new_one_in_the_same_language(site: Site) -> None:
    await site.show(fixture())
    by_id = await site.get("/tr/mac/af-1")
    assert (by_id.status_code, by_id.headers["location"]) == (301, address("tr"))


async def test_sitemaps_list_every_language(site: Site) -> None:
    await site.show(played())
    index = (await site.get("/sitemap.xml")).text
    for code in CODES:
        name = "spiele" if code == "de" else code
        assert f"{URL}/sitemap-{name}-2026-12-26.xml" in index
        day = (await site.get(f"/sitemap-{name}-2026-12-26.xml")).text
        assert re.findall("<loc>(.*?)</loc>", day) == [URL + address(code)]
        assert (await site.get(f"/sitemap-{name}-2020-01-01.xml")).status_code == 404
    start = (await site.get("/sitemap-start.xml")).text
    assert re.findall("<loc>(.*?)</loc>", start) == [URL + LANGUAGES[c].home for c in CODES]


async def test_visits_count_in_every_language(site: Site) -> None:
    for path in ("/", "/fr/", "/fr/match/nope", "/fr"):
        await site.get(path, User_Agent="Mozilla/5.0 (Macintosh)")
    [today] = [day for day in site.state.stats.last_days() if day.page_views]
    assert (today.page_views, today.visitors) == (2, 1)


async def test_a_page_without_a_report_in_its_language_has_the_text_from_the_data(
    site: Site,
) -> None:
    await site.show(played())
    entry = site.pages.archive.find(SLUG)
    assert entry is not None
    site.pages.archive.save_report(entry.match, "de", "Ein Bericht von Claude.", site.clock())
    assert "Ein Bericht von Claude." in await site.html(address("de"))
    english = await site.html(address("en"))
    assert "Claude" not in english
    assert "The half-time score was 1-0." in english


async def test_other_matches_are_those_of_the_day_in_the_heading(site: Site) -> None:
    """27.12. 01:00 in Berlin is still the evening of the 26th in Brasilia."""
    late = datetime(2026, 12, 27, 0, 0, tzinfo=UTC)

    def match(number: int, home: str, kickoff: datetime) -> Match:
        return finished(id=f"af-{number}", home=Team(name=home), kickoff=kickoff)

    await site.show(
        match(1, "Santos", late),
        match(2, "Gremio", late - timedelta(hours=5)),  # 26th in both
        match(3, "Bahia", late + timedelta(hours=19)),  # 27th in both
        match(4, "Recife", late + timedelta(hours=2, minutes=59)),  # 26th 23:59 in Brasilia
        match(5, "Ceara", late + timedelta(hours=3)),  # 27th 00:00 in Brasilia
        match(6, "Goias", late - timedelta(hours=22)),  # 25th 23:00 in Brasilia
    )
    expected = {
        "pt": ("26/12/2026", {"Gremio", "Recife"}),
        "de": ("27.12.2026", {"Bahia", "Recife", "Ceara"}),
    }
    for code, (date, teams) in expected.items():
        html = await site.html(address(code, "santos-leipzig-2026-12-27"))
        others = re.search(r'<h2>([^<]*)</h2>\s*<ul class="mp-others">(.*?)</ul>', html, re.S)
        assert others
        assert date in others[1]
        names = ("Gremio", "Bahia", "Recife", "Ceara", "Goias")
        assert {name for name in names if name in others[2]} == teams


async def test_moved_only_where_the_date_is_another_one(site: Site) -> None:
    """26.12. 04:00 and 27.12. 00:30 in Berlin are both the 26th in Brasilia. 28.12. 00:30 and
    23:30 in Berlin are the same day there, but not in London."""
    early = datetime(2026, 12, 26, 3, 0, tzinfo=UTC)
    await site.show(fixture(kickoff=early))
    await site.show(fixture(kickoff=early + timedelta(hours=20, minutes=30)))
    berlin = await site.html(address("de", "dortmund-leipzig-2026-12-27"))
    brasilia = await site.html(address("pt", "dortmund-leipzig-2026-12-27"))
    assert "Verschoben" in berlin and "EventRescheduled" in berlin
    assert "mp-moved" not in brasilia and "EventRescheduled" not in brasilia

    night = datetime(2026, 12, 27, 23, 30, tzinfo=UTC)
    await site.show(fixture(id="af-2", kickoff=night, home=Team(name="Santos")))
    await site.show(
        fixture(id="af-2", kickoff=night + timedelta(hours=23), home=Team(name="Santos"))
    )
    slug = "santos-leipzig-2026-12-28"
    assert "mp-moved" not in await site.html(address("de", slug))
    assert "mp-moved" in await site.html(address("en", slug))


async def test_article_of_a_shootout_and_a_sending_off(site: Site) -> None:
    kicks = [
        TimelineEvent(kind=TimelineKind.SHOOTOUT_SCORED, side=side, minute=120, player="X")
        for side in (Side.HOME, Side.HOME, Side.AWAY)
    ]
    penalty = TimelineEvent(
        kind=TimelineKind.PENALTY_GOAL, side=Side.HOME, minute=100, player="A. Muster"
    )
    await site.show(
        finished(
            score=Score(home=1, away=1),
            fulltime_score=Score(home=0, away=0),
            halftime_score=Score(home=0, away=0),
            timeline=[RED, penalty, goal(110, Side.AWAY, None), *kicks],
        )
    )
    html = text(await site.html(address("en")))
    assert "Borussia Dortmund and RB Leipzig drew 1-1." in html
    assert "It was 0-0 after 90 minutes, and the match went to extra time." in html
    assert "The penalty shoot-out ended 2-1." in html
    assert "The goals: 1-0 A. Muster (100', penalty), 1-1 (110')." in html
    assert "Sent off: R. Ot (RB Leipzig, 70')." in html


async def test_names_are_escaped_in_every_language(site: Site) -> None:
    await site.show(fixture(home=Team(name="<b>{home}</b>")))
    page = re.search(
        r"/en/match/([^<]+)</loc>", (await site.get("/sitemap-en-2026-12-26.xml")).text
    )
    assert page
    html = await site.html(address("en", page[1]))
    assert "<b>{home}</b>" not in html
    assert "&lt;b&gt;{home}&lt;/b&gt; face RB Leipzig" in html


@pytest.mark.parametrize(
    ("code", "title", "question", "own", "about"),
    [
        (
            "en",
            "Dortmund – Leipzig: where to watch? TV channel & live stream (26 December 2026)",
            "Who is showing Dortmund – Leipzig today (26 December 2026)?",
            ("se", "Sweden", "Viaplay"),
            "United Kingdom: ",
        ),
        (
            "tr",
            "Dortmund – Leipzig maçı hangi kanalda? TV ve canlı yayın (26.12.2026)",
            "Dortmund – Leipzig maçı bugün (26.12.2026) hangi kanalda?",
            ("se", "İsveç", "Viaplay"),
            "Türkiye: S Sport Plus. Almanya: Sky · Konferans yayını: DAZN · "
            "bazı maçlar şifresiz: RTL. ",
        ),
        (
            "es",
            "Dortmund – Leipzig: ¿dónde ver? TV y streaming en directo (26/12/2026)",
            "¿Dónde ver Dortmund – Leipzig hoy (26/12/2026)?",
            ("se", "Suecia", "Viaplay"),
            "España: DAZN. Alemania: Sky · Multipartido: DAZN · algunos partidos en abierto: RTL. ",
        ),
    ],
)
async def test_who_shows_the_match(
    site: Site, code: str, title: str, question: str, own: tuple[str, str, str], about: str
) -> None:
    """The country of the visitor leads the box, that of the language the search result."""
    await site.show(fixture())
    html = (await site.get(address(code), CF_IPCountry="SE")).text
    assert f"<title>{title}</title>" in html_module.unescape(html)
    assert visible_question(html) == question
    assert rows(html)[0] == own
    assert f"? {about}" in description(html) or f". {about}" in description(html)
    asked = faq(html)
    assert asked and asked[0] == question
    assert about in asked[1] and asked[1].endswith(LANGUAGES[code].text("tv.note"))
    german = {"Deutschland", "Schweden", "Wer zeigt", "Konferenz", "Free-TV", "Kein Sender"}
    assert not [word for word in german if word in html]


@pytest.mark.parametrize("code", CODES)
async def test_box_has_the_same_countries_in_every_language(site: Site, code: str) -> None:
    await site.show(fixture())
    german, page = rows(await site.html(PATH)), rows(await site.html(address(code)))
    assert sorted(flag for flag, _, _ in page) == sorted(flag for flag, _, _ in german)
    # Nothing is known for the Netherlands.
    dutch = (await site.get(address(code), CF_IPCountry="NL")).text
    language = LANGUAGES[code]
    assert rows(dutch)[0] == ("nl", language.text("countries.nl"), language.text("tv.no_channel"))


@pytest.mark.parametrize("code", CODES)
async def test_question_after_the_match_and_while_the_date_is_open(site: Site, code: str) -> None:
    language = LANGUAGES[code]
    await site.show(played(), fixture(id="af-7", home=Team(name="Santos"), kickoff_known=False))
    past = visible_question(await site.html(address(code)))
    teams = "Dortmund – Leipzig"
    assert past == language.text("tv.question_past_today", teams=teams, date=date(language))
    address_of_open = (await site.get(address(code, "af-7"))).headers["location"]
    html = await site.html(address_of_open)
    assert visible_question(html) == language.text("tv.question_open", teams="Santos – Leipzig")
    assert "{" not in description(html)


def date(language: Language) -> str:
    return language.date(fixture().kickoff, ZoneInfo("Europe/Berlin"))
