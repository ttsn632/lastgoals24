"""The language files and how they are read."""

from __future__ import annotations

import json
import re
from collections.abc import Iterator, Mapping
from datetime import UTC, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from backend.languages import Language, Languages, load_languages, site_languages
from backend.leagues import TOP_LEAGUES, League
from backend.tv_rights import COUNTRIES

FOLDER = Path(__file__).parents[1] / "frontend" / "i18n"
FILES = {path.stem: json.loads(path.read_text(encoding="utf-8")) for path in FOLDER.glob("*.json")}
OTHERS = sorted(FILES.keys() - {"de"})
BERLIN = ZoneInfo("Europe/Berlin")


def texts(content: Mapping[str, object], path: str = "") -> Iterator[tuple[str, object]]:
    for key, value in content.items():
        if isinstance(value, Mapping):
            yield from texts(value, f"{path}{key}.")
        else:
            yield path + key, value


def placeholders(text: object) -> set[str]:
    return set(re.findall(r"\{(\w+)\}", str(text)))


GERMAN = dict(texts(FILES["de"]))


def test_german_is_first_and_all_languages_of_the_first_wave_are_there() -> None:
    assert list(site_languages()) == ["de", "en", "es", "fr", "it", "pt", "tr"]


@pytest.mark.parametrize("code", OTHERS)
def test_every_text_is_translated_with_the_same_values(code: str) -> None:
    translated = dict(texts(FILES[code]))
    assert GERMAN.keys() - translated.keys() == set()
    unknown = {key for key in translated.keys() - GERMAN.keys() if not key.startswith("leagues.")}
    assert unknown == set(), "no such text in German"
    for key, text in translated.items():
        if key in GERMAN and not key.startswith("format."):
            assert placeholders(text) <= placeholders(GERMAN[key]), key
        if key.startswith("report."):
            assert placeholders(text) == placeholders(GERMAN[key]), key
    for key in ("weekdays", "months"):
        assert len(FILES[code]["format"][key]) == len(FILES["de"]["format"][key])


def test_addresses_differ() -> None:
    languages = site_languages()
    assert [language.home for language in languages.values()][:3] == ["/", "/en/", "/es/"]
    assert {code: lang.match_prefix for code, lang in languages.items()} == {
        "de": "/spiel/",
        "en": "/en/match/",
        "es": "/es/partido/",
        "fr": "/fr/match/",
        "it": "/it/partita/",
        "pt": "/pt/jogo/",
        "tr": "/tr/mac/",
    }


@pytest.mark.parametrize(
    ("path", "is_page"),
    [
        ("/", True),
        ("/spiel/a-b", True),
        ("/tr/", True),
        ("/tr/mac/a-b", True),
        ("/tr", False),  # only leads to /tr/
        ("/tr/spiel/a-b", False),
        ("/js/app.js", False),
        ("/api/matches", False),
    ],
)
def test_which_paths_are_pages(path: str, is_page: bool) -> None:
    assert site_languages().is_page(path) is is_page


def test_a_missing_text_is_shown_in_german() -> None:
    new = {
        "language": {"code": "nl", "match_path": "wedstrijd"},
        "page": {"status": {"live": "Nu"}},
    }
    dutch = Languages({"nl": new, "de": FILES["de"]})["nl"]
    assert dutch.match_prefix == "/nl/wedstrijd/"
    assert dutch.text("page.status.live") == "Nu"
    assert dutch.text("page.status.half_time") == "Halbzeit"
    assert dutch.text("index.leagues") == "Ligen"
    with pytest.raises(KeyError):
        dutch.text("page.nope")


def test_a_language_is_one_more_file(tmp_path: Path) -> None:
    for code in ("de", "en"):
        (tmp_path / f"{code}.json").write_text(json.dumps(FILES[code]), encoding="utf-8")
    dutch = {"language": {"code": "nl", "name": "Nederlands"}}
    (tmp_path / "nl.json").write_text(json.dumps(dutch), encoding="utf-8")
    assert list(load_languages(tmp_path)) == ["de", "en", "nl"]


def test_the_file_must_be_named_after_its_language(tmp_path: Path) -> None:
    (tmp_path / "xx.json").write_text(json.dumps(FILES["de"]), encoding="utf-8")
    with pytest.raises(ValueError, match=r"xx\.json"):
        load_languages(tmp_path)


@pytest.mark.parametrize(
    ("code", "expected"),
    [
        ("de", "Samstag, 04.07.2026, 20:30 Uhr"),
        ("en", "Saturday, 4 July 2026, 19:30 BST"),
        ("tr", "4 Temmuz 2026 Cumartesi, 21:30 (TSİ)"),
        ("es", "sábado, 4 de julio de 2026, 20:30 (hora peninsular española)"),
        ("it", "sabato 4 luglio 2026, ore 20:30 (ora italiana)"),
        ("fr", "samedi 4 juillet 2026 à 20h30 (heure de Paris)"),
        ("pt", "sábado, 4 de julho de 2026, 15h30 (horário de Brasília)"),
    ],
)
def test_date_and_time(code: str, expected: str) -> None:
    moment = datetime(2026, 7, 4, 18, 30, tzinfo=UTC)
    assert site_languages()[code].date_time(moment, BERLIN) == expected


def names(language: Language, league: League) -> tuple[str, str]:
    return language.league_name(league), language.country_name(league)


def test_names_of_leagues_and_countries() -> None:
    turkish = site_languages()["tr"]
    german = site_languages().default
    top = {league.key: league for league in TOP_LEAGUES}
    assert names(turkish, top["ucl"]) == ("Şampiyonlar Ligi", "Avrupa")
    assert names(turkish, top["pl"]) == ("Premier League", "İngiltere")
    assert names(turkish, top["laliga"])[1] == "İspanya"
    for league in TOP_LEAGUES:
        assert names(german, league) == (league.name, league.country)

    def other(country: str, flag: str) -> League:
        return League(key="x", name="X", short="X", country=country, flag=flag, color="#123456")

    assert turkish.country_name(other("Egypt", "eg")) == "Mısır"
    assert turkish.country_name(other("World", "")) == "Uluslararası"
    assert turkish.country_name(other("New-Land", "")) == "New Land"


@pytest.mark.parametrize("code", FILES)
def test_every_country_of_the_tv_table_has_its_words(code: str) -> None:
    named = FILES[code]["tv"]["countries"].keys()
    assert named == FILES["de"]["tv"]["countries"].keys() <= set(COUNTRIES)
    assert {country.lower() for country in COUNTRIES} <= FILES[code]["countries"].keys()
