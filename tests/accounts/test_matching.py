"""Assigning tips to fixtures by name."""

from __future__ import annotations

from datetime import timedelta

import pytest

from backend.accounts.matching import find_fixture, search_fixtures, team_similarity
from backend.models import Match, Team
from tests.conftest import KICKOFF, make_match

NAMES = [
    ("Arsenal", "Chelsea"),
    ("Arsenal W", "Chelsea W"),
    ("Manchester City", "Tottenham"),
    ("Manchester United", "Newcastle"),
    ("Liverpool", "Everton"),
    ("Bayern München", "Borussia Dortmund"),
    ("Bayern München U19", "Borussia Dortmund U19"),
    ("Bayer Leverkusen", "1. FC Köln"),
    ("Borussia Mönchengladbach", "FSV Mainz 05"),
    ("Paris Saint Germain", "Marseille"),
    ("Fenerbahçe", "Beşiktaş"),
    ("Atletico Madrid", "Real Madrid"),
    ("Nottingham Forest", "Wolves"),
    ("Hamburger SV", "FC St. Pauli"),
]


def fixtures() -> list[Match]:
    return [
        make_match(id=str(n), home=Team(name=home), away=Team(name=away))
        for n, (home, away) in enumerate(NAMES)
    ]


@pytest.mark.parametrize(
    ("home", "away", "expected"),
    [
        ("ARSENAL", "CHELSEA", "Arsenal"),
        ("Arsenal FC", "Chelsea FC", "Arsenal"),
        ("Arsenal Women", "Chelsea Women", "Arsenal W"),
        ("MAN CITY", "SPURS", "Manchester City"),
        ("Manchester Utd", "Newcastle United", "Manchester United"),
        ("Liverpol", "Everton", "Liverpool"),  # misread letter
        ("FC Bayern München", "BVB", "Bayern München"),
        ("B. München", "Bor. Dortmund", "Bayern München"),
        ("Bayern Muenchen", "Dortmund", "Bayern München"),
        ("FC Bayern U19", "Dortmund U19", "Bayern München U19"),
        ("Bayer 04 Leverkusen", "FC Koeln", "Bayer Leverkusen"),
        ("Gladbach", "1. FSV Mainz 05", "Borussia Mönchengladbach"),
        ("PSG", "Olympique Marseille", "Paris Saint Germain"),
        ("Fenerbahce Istanbul", "Besiktas", "Fenerbahçe"),
        ("Atlético Madrid", "Real Madrid", "Atletico Madrid"),
        ("Nott'm Forest", "Wolverhampton Wanderers", "Nottingham Forest"),
        ("HSV", "St. Pauli", "Hamburger SV"),
    ],
)
def test_names_on_slips(home: str, away: str, expected: str) -> None:
    found = find_fixture(home, away, None, fixtures())
    assert found is not None and found.home.name == expected


@pytest.mark.parametrize(
    ("home", "away"),
    [
        ("Chelsea", "Arsenal"),  # the other leg
        ("Manchester United", "Tottenham"),  # not City
        ("Real Madrid", "Atletico Madrid"),
        ("Bayern München II", "Borussia Dortmund II"),
        ("Arsenal", "Everton"),
        ("Real Sociedad", "Real Betis"),
    ],
)
def test_no_wrong_assignment(home: str, away: str) -> None:
    assert find_fixture(home, away, None, fixtures()) is None


def test_two_equal_fixtures_need_the_kickoff() -> None:
    first = make_match(id="a")
    second = make_match(id="b", kickoff=KICKOFF + timedelta(days=1))
    names = (first.home.name, first.away.name)
    assert find_fixture(*names, None, [first, second]) is None
    assert find_fixture(*names, KICKOFF + timedelta(days=1), [first, second]) == second


def test_similarity_ignores_club_words_but_not_the_club() -> None:
    assert team_similarity("1. FC Union Berlin", "Union Berlin") == 1
    assert team_similarity("Hertha BSC", "Union Berlin") < 0.5
    assert team_similarity("", "Arsenal") == 0


def test_search_by_word_starts() -> None:
    def found(query: str) -> list[str]:
        return [match.home.name for match in search_fixtures(query, fixtures())]

    assert found("mun dort") == ["Bayern München", "Bayern München U19"]
    assert found("besik") == ["Fenerbahçe"]
    assert len(found("")) == len(NAMES)
