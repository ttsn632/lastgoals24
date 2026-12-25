"""Tests for top leagues, dynamic league creation and the league ranking."""

from __future__ import annotations

import pytest

from backend.leagues import (
    DYNAMIC_PALETTE,
    TOP_LEAGUES,
    League,
    LeagueRegistry,
    country_code,
    dynamic_color,
    league_rank,
    sorted_leagues,
)


def contrast_with_white(hex_color: str) -> float:
    """WCAG contrast ratio of white text on `hex_color`."""
    channels = []
    for i in (1, 3, 5):
        c = int(hex_color[i : i + 2], 16) / 255
        channels.append(c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4)
    luminance = 0.2126 * channels[0] + 0.7152 * channels[1] + 0.0722 * channels[2]
    return 1.05 / (luminance + 0.05)


def dynamic(key: str, name: str, country: str) -> League:
    return LeagueRegistry().ensure(key=key, name=name, country=country)


@pytest.mark.parametrize("color", DYNAMIC_PALETTE)
def test_dynamic_palette_is_readable_with_white_text(color: str) -> None:
    assert contrast_with_white(color) >= 4.5


def test_top_leagues_are_nine_in_fixed_order_with_conference_league_last() -> None:
    assert [league.key for league in TOP_LEAGUES] == [
        "bl1",
        "bl2",
        "pl",
        "laliga",
        "seriea",
        "ligue1",
        "ucl",
        "uel",
        "uecl",
    ]
    assert all(league.top for league in TOP_LEAGUES)
    assert [league.sort_order for league in TOP_LEAGUES] == list(range(1, 10))
    assert TOP_LEAGUES[-1].api_football_id == 848


def test_dynamic_colour_is_stable_per_key() -> None:
    assert dynamic_color("af290") == dynamic_color("af290")
    assert dynamic_color("af290") in DYNAMIC_PALETTE
    # Not everything ends up in one colour.
    assert len({dynamic_color(f"af{i}") for i in range(100)}) > 3


def test_registry_creates_a_league_once_and_keeps_it() -> None:
    registry = LeagueRegistry()
    first = registry.from_api_football(233, name="Premier League", country="Egypt", flag=None)
    again = registry.from_api_football(233, name="Other name", country="Egypt", flag=None)
    assert first == again
    assert (first.key, first.name, first.country, first.flag, first.top) == (
        "af233",
        "Premier League",
        "Egypt",
        "",
        False,
    )
    assert registry.get("af233") == first


def test_registry_maps_top_league_ids_to_the_top_leagues() -> None:
    registry = LeagueRegistry()
    league = registry.from_api_football(39, name="Premier League", country="England", flag=None)
    assert league.key == "pl" and league.top
    conference = registry.from_api_football(
        848, name="UEFA Europa Conference League", country="World", flag=None
    )
    assert conference.key == "uecl" and conference.name == "Conference League"


def test_registry_without_a_name_uses_the_id() -> None:
    league = LeagueRegistry().from_api_football(5, name=None, country=None, flag=None)
    assert (league.name, league.country) == ("Liga 5", "")


@pytest.mark.parametrize(
    ("flag", "code"),
    [
        ("https://media.api-sports.io/flags/ir.svg", "ir"),
        ("https://media.api-sports.io/flags/gb-eng.svg", "gb-eng"),
        ("eg", "eg"),
        (None, ""),
        ("", ""),
        ("https://media.api-sports.io/flags/world.svg", ""),
    ],
)
def test_country_code(flag: object, code: str) -> None:
    assert country_code(flag) == code


def test_rank_puts_top_leagues_first_then_country_and_name() -> None:
    egypt = dynamic("af233", "Premier League", "Egypt")
    algeria = dynamic("af186", "Ligue 1", "Algeria")
    algeria_cup = dynamic("af514", "Cup", "Algeria")
    iran = dynamic("af290", "Persian Gulf Pro League", "iran")  # case-insensitive
    ranked = sorted_leagues([iran, egypt, TOP_LEAGUES[8], algeria, TOP_LEAGUES[0], algeria_cup])
    assert [league.key for league in ranked] == [
        "bl1",
        "uecl",
        "af514",
        "af186",
        "af233",
        "af290",
    ]
    assert league_rank(None, "x") > league_rank(iran)
