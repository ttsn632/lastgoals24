"""TV channels by league and country: the table, the mapping and the visitor's country."""

from __future__ import annotations

import json
from datetime import UTC, date, datetime
from typing import Any

import pytest
from pydantic import ValidationError

from backend.leagues import TOP_LEAGUES
from backend.models import MatchStatus, Team
from backend.tv_rights import (
    COUNTRIES,
    CURRENT_TABLE,
    LEAGUE_IDS,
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


def test_table_has_every_league_once_per_country(table: TvTable) -> None:
    pairs = [(entry.league, entry.country) for entry in table.entries]
    assert len(pairs) == len(set(pairs)) == 110
    assert set(pairs) == {(league, country) for league in LEAGUE_IDS for country in COUNTRIES}


def test_league_ids_are_unique_and_match_the_top_leagues() -> None:
    ids = [league_id for ids in LEAGUE_IDS.values() for league_id in ids]
    assert len(ids) == len(set(ids))
    for league in TOP_LEAGUES:
        assert LEAGUE_IDS[league.name] == (league.api_football_id,)


def test_every_reliable_entry_is_shown_and_no_other(table: TvTable) -> None:
    for entry in table.entries:
        shown = current_tv_rights().guide(entry.country, DAY).leagues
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
    ],
)
def test_lines(country: str, league_id: int, text: str) -> None:
    assert current_tv_rights().guide(country, DAY).leagues[league_id].text == text


def test_low_confidence_is_hidden_even_with_channels() -> None:
    assert rights(confidence="mittel").guide("DE", DAY).leagues[78].text == "Sky"
    assert rights(confidence="niedrig").guide("DE", DAY).leagues == {}


def test_free_tv_is_marked() -> None:
    free = rights(subscription=[], free_tv=["ARD", "ZDF"])
    assert free.guide("DE", DAY).leagues[78].text == "Free-TV: ARD, ZDF"


def test_unknown_league_name_is_an_error() -> None:
    with pytest.raises(KeyError):
        rights(league="Kreisliga")


def test_no_channels_outside_of_the_season() -> None:
    table = rights()
    shown = {day: bool(table.guide("DE", date.fromisoformat(day)).leagues) for day in (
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
        ("FR", "de-CH,de;q=0.9", "DE"),  # a known country outside the table
        ("XX", "de-CH,de;q=0.9", "CH"),
        ("T1", "de-CH,de;q=0.9", "CH"),
        ("", "de-CH,de;q=0.9", "CH"),
        (None, "de-CH,de;q=0.9", "CH"),
        ("XX", "tr-TR,tr;q=0.9", "TR"),
        ("T1", "", "DE"),
        ("FR", "fr-FR,fr;q=0.9", "DE"),
        (None, "en-US,en;q=0.9,de-AT;q=0.8", "AT"),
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
