"""TV channels by league and country: the table, the mapping and the visitor's country."""

from __future__ import annotations

import json
from datetime import UTC, date, datetime
from typing import Any
from xml.etree import ElementTree

import pytest
from pydantic import ValidationError

from backend.languages import site_languages
from backend.leagues import TOP_LEAGUES
from backend.models import MatchStatus, Team
from backend.tv_rights import (
    COUNTRIES,
    CURRENT_TABLE,
    LEAGUE_IDS,
    TvLine,
    TvRights,
    TvTable,
    current_tv_rights,
    prepare,
    visitor_country,
)
from tests.conftest import make_match

DAY = date(2026, 12, 26)


@pytest.fixture(scope="module")
def table() -> TvTable:
    return TvTable.model_validate_json(CURRENT_TABLE.read_text(encoding="utf-8"))


def rights(**entry: Any) -> TvRights:
    """A table with a single entry."""
    values = {
        "league": "Bundesliga",
        "country": "DE",
        "confidence": "hoch",
        "subscription": ["Sky"],
        "free_tv": [],
        "note": "",
        "sources": [],
    }
    season = {"season": "2026/27", "valid_from": "2026-07-01", "valid_until": "2027-06-30"}
    return prepare(TvTable.model_validate(season | {"entries": [values | entry]}))


def test_table_has_a_league_at_most_once_per_country(table: TvTable) -> None:
    pairs = [(entry.league, entry.country) for entry in table.entries]
    assert len(pairs) == len(set(pairs))
    assert {league for league, _ in pairs} == set(LEAGUE_IDS)
    assert {country for _, country in pairs} == set(COUNTRIES)
    assert len(COUNTRIES) == 32


def test_every_country_has_channels_and_a_flag() -> None:
    sprite = ElementTree.parse(CURRENT_TABLE.parents[2] / "frontend" / "flags.svg")
    svg = "{http://www.w3.org/2000/svg}"
    shapes = {f"{svg}{name}" for name in ("rect", "circle", "path")}
    flags = [
        symbol.get("id", "")
        for symbol in sprite.iter(f"{svg}symbol")
        if any(element.tag in shapes for element in symbol.iter())
    ]
    assert sorted(flags) == sorted(country.lower() for country in COUNTRIES)
    for country in current_tv_rights().countries.values():
        assert country.leagues, country.name


def test_league_ids_are_unique_and_match_the_top_leagues() -> None:
    ids = [league_id for ids in LEAGUE_IDS.values() for league_id in ids]
    assert len(ids) == len(set(ids))
    for league in TOP_LEAGUES:
        assert LEAGUE_IDS[league.name] == (league.api_football_id,)


def leagues_of(rights: TvRights, country: str) -> dict[int, TvLine]:
    return rights.countries[country].leagues


def test_every_reliable_entry_is_shown_and_no_other(table: TvTable) -> None:
    for entry in table.entries:
        shown = leagues_of(current_tv_rights(), entry.country)
        for league_id in LEAGUE_IDS[entry.league]:
            assert (league_id in shown) == (entry.confidence != "niedrig"), entry.league
        assert set(entry.subscription).isdisjoint(entry.free_tv)


@pytest.mark.parametrize(
    ("country", "league_id", "text"),
    [
        ("DE", 78, "Sky · DAZN · teils Free-TV: SAT.1, RTL"),
        ("DE", 2, "DAZN · Prime Video · Finale im Free-TV: ZDF"),
        ("AT", 218, "Sky · teils Free-TV: ORF 1"),
        ("CH", 207, "blue Sport · teils Free-TV: SRG"),
        ("TR", 203, "beIN Sports"),
        ("GB", 39, "Sky Sports · TNT Sports"),
        ("ES", 140, "Movistar Plus+ · DAZN · teils Free-TV: Teledeporte"),
        ("US", 253, "Apple TV"),
        ("ES", 78, "DAZN"),
        ("IT", 78, "Sky Sport · NOW"),
        ("SE", 78, "Viaplay"),
        # The free channel shows some of the matches only.
        ("IT", 307, "teils Free-TV: Sportitalia"),
        ("PL", 45, "teils Free-TV: TVP Sport"),
        ("BR", 848, "teils Free-TV: CazéTV"),
        # The Turkish Cup (Ziraat Türkiye Kupası) is league 206 of API-Football.
        ("TR", 206, "Free-TV: ATV, A Spor, A Haber"),
        ("DE", 206, "Sportdigital · DAZN"),
        # Albania and Kosovo have different channels.
        ("AL", 135, "Tring Sport"),
        ("XK", 135, "ArtSport"),
    ],
)
def test_lines(country: str, league_id: int, text: str) -> None:
    assert leagues_of(current_tv_rights(), country)[league_id].text == text


def test_low_confidence_is_hidden_even_with_channels() -> None:
    assert leagues_of(rights(confidence="mittel"), "DE")[78].text == "Sky"
    hidden = rights(confidence="niedrig")
    assert leagues_of(hidden, "DE") == {}
    assert hidden.channels(DAY, 78, make_match()) == ()


def test_free_tv_is_marked() -> None:
    free = rights(subscription=[], free_tv=["ARD", "ZDF"])
    assert leagues_of(free, "DE")[78].text == "Free-TV: ARD, ZDF"


def test_unknown_league_or_country_is_an_error() -> None:
    with pytest.raises(KeyError):
        rights(league="Kreisliga")
    with pytest.raises(KeyError):
        rights(country="Spanien")


def test_no_channels_outside_of_the_season() -> None:
    table = rights()
    shown = {day: bool(table.guide("DE", date.fromisoformat(day)).countries) for day in (
        "2026-06-30", "2026-07-01", "2027-06-30", "2027-07-01",
    )}  # fmt: skip
    assert list(shown.values()) == [False, True, True, False]


def test_line_of_a_match() -> None:
    current = current_tv_rights()
    match = make_match()
    assert current.line("DE", DAY, 78, match).startswith("Sky")
    assert current.line("DE", DAY, 290, match) == ""
    assert current.line("DE", DAY, None, match) == ""
    for status in (MatchStatus.POSTPONED, MatchStatus.CANCELLED):
        assert current.line("DE", DAY, 78, make_match(status=status)) == ""


def test_box_has_the_visitors_country_first_and_only_others_with_channels() -> None:
    current = current_tv_rights()
    match = make_match(kickoff=datetime(2027, 2, 17, 20, tzinfo=UTC))
    channels = current.channels(DAY, 2, match)
    codes = [country.code for country in channels]
    assert codes == [code for code in COUNTRIES if code in codes]
    assert codes[:5] == ["DE", "AT", "CH", "TR", "AU"]
    assert all(country.text for country in channels)

    box = current.box("TR", channels)
    assert box and box.own.name == "Türkei" and box.own.text.startswith("tabii")
    assert [country.code for country in box.others] == [code for code in codes if code != "TR"]

    # No channel for the visitor: the country still stands on top.
    box = current.box("NO", channels)
    assert box and (box.own.code, box.own.text) == ("NO", "")
    assert len(box.others) == len(channels)
    assert current.box("DE", current.channels(DAY, 290, match)) is None


def test_slots_count_in_every_country_of_the_box() -> None:
    sunday = make_match(kickoff=datetime(2026, 12, 20, 14, 30, tzinfo=UTC))
    texts = {c.code: c.text for c in current_tv_rights().channels(DAY, 78, sunday)}
    assert (texts["DE"], texts["AT"], texts["PL"]) == ("DAZN", "DAZN", "Eleven Sports")


@pytest.mark.parametrize(
    ("language", "first", "then"),
    [
        ("de", "DE AT CH TR", "Albanien Argentinien Australien Belgien"),
        ("en", "GB DE AT CH TR", "Albania Argentina Australia Belgium"),
        ("pt", "BR DE AT CH TR", "Albânia"),
        ("tr", "TR DE AT CH", "ABD Arjantin Arnavutluk"),
    ],
)
def test_order_of_the_countries_in_a_language(language: str, first: str, then: str) -> None:
    countries = list(current_tv_rights(site_languages()[language]).countries.values())
    codes = first.split()
    assert [country.code for country in countries[: len(codes)]] == codes
    names = [country.name for country in countries[len(codes) :]]
    assert " ".join(names).startswith(then)
    assert {country.code for country in countries} == set(COUNTRIES)


def test_accents_do_not_change_the_order() -> None:
    countries = current_tv_rights(site_languages()["tr"]).countries.values()
    names = " ".join(country.name for country in countries)
    assert "Brezilya Çekya Danimarka" in names
    assert "Hindistan Hırvatistan Hollanda İrlanda" in names


def test_german_words_in_the_table_are_translated() -> None:
    turkish = current_tv_rights(site_languages()["tr"])
    shown = " ".join(
        text
        for country in turkish.countries.values()
        for line in country.leagues.values()
        for text in (line.text, *(slot.text for slot in line.slots))
    )
    assert "CANAL+ (Fransızca)" in shown
    for word in ("frz.", "ital.", "Dritte Programme", "Konferenz", "Free-TV"):
        assert word not in shown


def test_guide_for_the_browser_starts_with_the_visitors_country() -> None:
    codes = [country.code for country in current_tv_rights().guide("ES", DAY).countries]
    assert codes == ["ES", *(code for code in COUNTRIES if code != "ES")]


def test_national_team_rights_only_count_for_that_team() -> None:
    current = current_tv_rights()
    italy, malta, germany = (Team(name=name) for name in ("Italy", "Malta", "Germany"))
    assert current.line("DE", DAY, 5, make_match(home=italy, away=malta)) == ""
    assert "RTL" in current.line("DE", DAY, 5, make_match(home=italy, away=germany))


LEAGUE_LINE = "Sky · DAZN · teils Free-TV: SAT.1, RTL"


@pytest.mark.parametrize(
    ("country", "league_id", "kickoff", "text"),
    [
        # Bundesliga: Friday 20:30, Saturday 15:30 and 18:30, all of Sunday (times in UTC).
        ("DE", 78, "2026-12-18 19:30", "Sky · teils Free-TV: SAT.1, RTL"),
        ("DE", 78, "2026-12-19 14:30", "Sky · Konferenz: DAZN · teils Free-TV: RTL"),
        ("DE", 78, "2026-08-29 13:30", "Sky · Konferenz: DAZN · teils Free-TV: RTL"),  # summer
        ("DE", 78, "2026-12-19 17:30", "Sky · teils Free-TV: RTL"),
        ("DE", 78, "2026-12-20 14:30", "DAZN"),
        ("DE", 78, "2026-12-20 18:30", "DAZN"),
        # No fixed slot: a midweek round, an unusual time.
        ("DE", 78, "2026-12-15 19:30", LEAGUE_LINE),
        ("DE", 78, "2026-12-19 19:30", LEAGUE_LINE),
        ("AT", 78, "2026-12-19 17:30", "Sky"),
        ("CH", 78, "2026-12-20 16:30", "DAZN"),
        # The United Kingdom has its own slots, in its own time.
        ("GB", 78, "2026-12-18 19:30", "Free-TV: BBC iPlayer"),
        ("GB", 78, "2026-12-19 17:30", "Sky Sports"),
        ("TR", 78, "2026-12-20 14:30", "S Sport Plus"),
        ("DE", 79, "2026-12-19 19:30", "Sky · Free-TV: RTL"),
        ("DE", 79, "2026-12-20 12:30", "Sky · teils Free-TV: RTL, SAT.1"),
        ("DE", 2, "2027-02-16 20:00", "DAZN · Prime Video"),
        ("DE", 2, "2027-02-17 20:00", "DAZN"),
        ("DE", 2, "2027-06-05 19:00", "DAZN · Prime Video · Finale im Free-TV: ZDF"),
        ("AT", 2, "2027-02-16 20:00", "Sky"),
        ("AT", 2, "2027-02-17 20:00", "Sky · CANAL+"),
        ("GB", 2, "2027-02-16 20:00", "TNT Sports · HBO Max · Prime Video"),
        ("GB", 2, "2027-02-17 20:00", "TNT Sports · HBO Max"),
        # The FA Cup has no slots: every kickoff shows the channels of the league.
        ("GB", 45, "2027-01-09 15:00", "TNT Sports · teils Free-TV: BBC"),
        ("GB", 45, "2027-01-09 17:30", "TNT Sports · teils Free-TV: BBC"),
        # The research names no slots of the Premier League.
        ("GB", 39, "2027-01-02 15:00", "Sky Sports · TNT Sports"),
    ],
)
def test_kickoff_slot(country: str, league_id: int, kickoff: str, text: str) -> None:
    at = datetime.fromisoformat(kickoff).replace(tzinfo=UTC)
    match = make_match(kickoff=at)
    assert current_tv_rights().line(country, at.date(), league_id, match) == text


def test_placeholder_kickoff_is_no_slot() -> None:
    at = datetime(2026, 12, 19, 14, 30, tzinfo=UTC)
    match = make_match(kickoff=at, kickoff_known=False)
    assert current_tv_rights().line("DE", at.date(), 78, match) == LEAGUE_LINE


@pytest.mark.parametrize(
    "slots",
    [
        [{"weekday": "Sun"}, {"weekday": "Sun", "time": "15:30"}],
        [{"weekday": "Sat", "time": "15:30"}, {"weekday": "Sat", "time": "15:30"}],
        [{"weekday": "Sat", "time": "3:30"}],
        [{"weekday": "Samstag"}],
    ],
)
def test_ambiguous_or_invalid_slots_are_an_error(slots: list[dict[str, str]]) -> None:
    channels = {"subscription": ["Sky"], "free_tv": []}
    with pytest.raises(ValidationError):
        rights(slots=[slot | channels for slot in slots])


def test_european_championship_qualifiers_name_no_channels() -> None:
    match = make_match(home=Team(name="Germany"), away=Team(name="Malta"))
    assert "RTL" in current_tv_rights().line("DE", DAY, 32, match)
    assert current_tv_rights().line("DE", DAY, 960, match) == ""


@pytest.mark.parametrize(
    ("cloudflare", "language", "country"),
    [
        ("AT", "de-DE,de;q=0.9", "AT"),  # where the visitor is counts more than the language
        ("gb", "", "GB"),
        ("RO", "de-CH,de;q=0.9", "DE"),  # a known country outside the table
        ("FR", "de-CH,de;q=0.9", "FR"),
        ("EG", "", "SA"),  # the rights are sold for the whole region
        ("XX", "de-CH,de;q=0.9", "CH"),
        ("T1", "de-CH,de;q=0.9", "CH"),
        ("", "de-CH,de;q=0.9", "CH"),
        (None, "de-CH,de;q=0.9", "CH"),
        ("XX", "tr-TR,tr;q=0.9", "TR"),
        ("T1", "", "DE"),
        ("RO", "ro-RO,ro;q=0.9", "DE"),
        (None, "en-NZ,en;q=0.9,de-AT;q=0.8", "AT"),
        (None, "ar-AE,ar;q=0.9", "SA"),
        (None, "de-AT;q=0.5, en-GB;q=0.9", "GB"),
        (None, "de-AT;q=0", "DE"),
        (None, "de-AT;q=x,,;;-", "DE"),
        (None, "de", "DE"),
        (None, None, "DE"),
    ],
)
def test_visitor_country(cloudflare: str | None, language: str | None, country: str) -> None:
    headers = {"cf-ipcountry": cloudflare, "accept-language": language}
    assert visitor_country({k: v for k, v in headers.items() if v is not None}) == country


def test_sources_are_kept_for_every_shown_entry() -> None:
    data = json.loads(CURRENT_TABLE.read_text(encoding="utf-8"))
    for entry in data["entries"]:
        assert entry["confidence"] == "niedrig" or entry["sources"], entry["league"]
