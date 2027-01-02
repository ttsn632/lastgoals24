"""What a rule may say, and that it says nothing the text does not."""

from __future__ import annotations

from typing import Any

import pytest

from backend.accounts.matching import find_player
from backend.accounts.rules import BetReading, checked_rule
from backend.match_facts import PlayerFacts
from backend.models import Side


def reading(market: str, **fields: Any) -> BetReading:
    empty = dict.fromkeys(BetReading.model_fields)
    return BetReading.model_validate(empty | {"market": market, "period": "regular"} | fields)


NUMBER = {"operator": "over", "threshold": 9.5}
KANE = {"player": "Kane", "operator": "at_least", "threshold": 1}
HT_10 = {"home_goals": 1, "away_goals": 0, "period": "first_half"}


@pytest.mark.parametrize(
    ("text", "market", "fields"),
    [
        (
            "Spieler erzielt 2 oder mehr Tore - reguläre Spielzeit? Tipp: Arda Guler",
            "scorer",
            {"player": "Arda Guler", "operator": "at_least", "threshold": 2},
        ),
        ("Torschütze Kane", "scorer", {"player": "Kane", "operator": "at_least", "threshold": 1}),
        ("Hattrick Kane", "scorer", {"player": "Kane", "operator": "at_least", "threshold": 3}),
        ("Kane 2+ Tore", "scorer", {"player": "Kane", "operator": "over", "threshold": 1.5}),
        ("Erster Torschütze: Kane", "first_scorer", {"player": "Kane"}),
        ("Ergebnis 2:1", "correct_score", {"home_goals": 2, "away_goals": 1}),
        ("X/2", "half_time_full_time", {"half_time_selection": "X", "selection": "2"}),
        ("HC 0:1 Tipp 1", "handicap", {"home_goals": 0, "away_goals": 1, "selection": "1"}),
        ("AHC Bayern -1,5", "asian_handicap", {"team": "home", "threshold": -1.5}),
        ("AHC Bayern -0.5/-1.0", "asian_handicap", {"team": "home", "threshold": -0.75}),
        ("Ecken über 9,5", "corners", NUMBER),
        ("Ecken Bayern über 9,5", "corners", NUMBER | {"team": "home"}),
        ("Meiste Ecken: Bayern", "corners", {"selection": "1"}),
        ("Karten über 9.5", "cards", NUMBER | {"card": "any"}),
        ("1. HZ Tipp X", "result", {"selection": "X", "period": "first_half"}),
        ("Bayern ohne Gegentor", "goals", {"team": "away", "operator": "at_most", "threshold": 0}),
        # Numbers that count nothing do not stand in the way of an implied one.
        ("Torschütze 2. Halbzeit: Kane", "scorer", KANE | {"period": "second_half"}),
        ("Torschütze Kane, HZ 2", "scorer", KANE | {"period": "second_half"}),
        ("Torschütze Kane (90 Minuten)", "scorer", KANE),
        ("Torschütze (1. FC Köln): Kane", "scorer", KANE),
        ("Kane erzielt ein Tor", "scorer", KANE),
        ("Ergebnis 2 - 1", "correct_score", {"home_goals": 2, "away_goals": 1}),
        ("1. HZ Ergebnis 1:0", "correct_score", HT_10),
        ("Handicap -1 Tipp 2", "handicap", {"home_goals": 1, "away_goals": 0, "selection": "2"}),
        ("AHC 0,5/1 Bayern", "asian_handicap", {"team": "home", "threshold": 0.75}),
    ],
)
def test_complete_rules_are_used(text: str, market: str, fields: dict[str, Any]) -> None:
    rule = checked_rule(reading(market, **fields), text)
    assert rule is not None
    assert {name: getattr(rule, name) for name in fields} == fields


@pytest.mark.parametrize(
    ("text", "market", "fields"),
    [
        ("irgendwas", "unclear", {}),
        ("Kane trifft", "scorer", {"player": "Kane"}),  # no number
        ("Über 9,5", "corners", NUMBER | {"selection": "1"}),  # two bets in one
        ("Ecken", "corners", {}),
        ("Ecken über 9,5 1. HZ", "corners", NUMBER | {"period": "first_half"}),
        ("Tipp 1X", "result", {"selection": "1X"}),
        ("Tipp X", "draw_no_bet", {"selection": "X"}),
        ("Tipp 1", "result", {"selection": "1", "team": "home"}),
        ("Handicap 1:1 Tipp 1", "handicap", {"home_goals": 1, "away_goals": 1, "selection": "1"}),
        ("AHC -1,3", "asian_handicap", {"team": "home", "threshold": -1.3}),
        ("mindestens 2,5", "goals", {"operator": "at_least", "threshold": 2.5}),
        ("mindestens 0", "goals", {"operator": "at_least", "threshold": 0}),
        ("Ergebnis 99:1", "correct_score", {"home_goals": 99, "away_goals": 1}),
        # Not in the text:
        ("Torschütze Müller", "scorer", {"player": "Kane", "operator": "over", "threshold": 0.5}),
        ("Torschütze Kane", "scorer", {"player": "Kane", "operator": "at_least", "threshold": 2}),
        ("Ecken über 8,5", "corners", NUMBER),
        ("Ergebnis 2:1", "correct_score", {"home_goals": 3, "away_goals": 1}),
        ("Handicap 0:2", "handicap", {"home_goals": 0, "away_goals": 1, "selection": "1"}),
        # The text says another number:
        ("Kane 2 oder mehr Tore", "scorer", KANE),
        ("Erzielt Kane einen Doppelpack", "scorer", KANE),
        ("Kane 2+ Tore 1. Halbzeit", "scorer", KANE | {"period": "first_half"}),
        ("Ecken über 10,5", "corners", {"operator": "over", "threshold": 0.5}),
        ("Über 2 Tore", "goals", {"operator": "over", "threshold": 1.5}),
        ("Über 2,5/3 Tore", "goals", {"operator": "over", "threshold": 2.5}),
        ("Ergebnis 1:2", "correct_score", {"home_goals": 2, "away_goals": 1}),
        ("Ergebnis 2:1, 2:0", "correct_score", {"home_goals": 2, "away_goals": 1}),
        ("Handicap 0:1", "handicap", {"home_goals": 1, "away_goals": 0, "selection": "1"}),
        ("Handicap -1 Tipp 1", "handicap", {"home_goals": 1, "away_goals": 0, "selection": "1"}),
        ("AHC Bayern -1,5", "asian_handicap", {"team": "home", "threshold": 1.5}),
        ("AHC Bayern -0.5/1.0", "asian_handicap", {"team": "home", "threshold": 0.75}),
    ],
)
def test_everything_else_stays_with_the_user(
    text: str, market: str, fields: dict[str, Any]
) -> None:
    assert checked_rule(reading(market, **fields), text) is None


SQUADS = {
    "Arda Güler": Side.HOME,
    "Vinícius Júnior": Side.HOME,
    "Rodri": Side.HOME,
    "Bernardo Silva": Side.HOME,
    "Álvaro Fernández Carreras": Side.HOME,
    "Kevin De Bruyne": Side.HOME,
    "Łukasz Fabiański": Side.HOME,
    "T. Müller": Side.AWAY,
    "André Silva": Side.AWAY,
    "Son Heung-Min": Side.AWAY,
    "Lucas Hernández": Side.AWAY,
    "L. Hernández": Side.HOME,
}


@pytest.mark.parametrize(
    ("printed", "side", "found"),
    [
        ("Arda Guler", None, "Arda Güler"),
        ("A. Güler", None, "Arda Güler"),
        ("Gueler, Arda", None, "Arda Güler"),
        ("GÜLER", None, "Arda Güler"),
        ("VINICIUS JUNIOR", None, "Vinícius Júnior"),
        ("Rodri", None, "Rodri"),
        ("K. De Bruyne", None, "Kevin De Bruyne"),
        ("Lukasz Fabianski", None, "Łukasz Fabiański"),
        ("Thomas Müller", None, "T. Müller"),
        ("Heung-min Son", None, "Son Heung-Min"),
        ("Alvaro Fernandez", None, "Álvaro Fernández Carreras"),
        ("Bernardo Silva", None, "Bernardo Silva"),
        ("Lucas Hernandez", None, "Lucas Hernández"),
        ("Silva", Side.AWAY, "André Silva"),
        ("Silva", None, None),  # two of them
        ("L. Hernandez", Side.AWAY, "Lucas Hernández"),
        ("Arda Guler", Side.AWAY, None),  # the other team
        ("Arda Gular", None, None),  # misspelt: no guess
        ("Gerd Müller", None, None),
        ("Bernardo", None, None),
        ("A. Guler Turan", None, None),
        ("A. Carreras", None, "Álvaro Fernández Carreras"),
        ("Kane", None, None),
        ("", None, None),
    ],
)
def test_players_are_found_only_if_certain(
    printed: str, side: Side | None, found: str | None
) -> None:
    players = [
        PlayerFacts(key=str(n), side=team, names=(name,))
        for n, (name, team) in enumerate(SQUADS.items())
    ]
    player = find_player(printed, players, side)
    assert (player.names[0] if player else None) == found


def test_an_initial_has_to_fit_only_one_player() -> None:
    """Only who scored or was booked also has the short spelling of the events."""
    lucas = PlayerFacts(key="1", side=Side.HOME, names=("Lucas Silva", "L. Silva"))
    luis = PlayerFacts(key="2", side=Side.HOME, names=("Luis Silva",))
    bruno = PlayerFacts(key="3", side=Side.HOME, names=("Bruno Silva",))
    assert find_player("L. Silva", [lucas, luis]) is None
    assert find_player("L. Silva", [lucas, bruno]) == lucas
    assert find_player("Luis Silva", [lucas, luis]) == luis
