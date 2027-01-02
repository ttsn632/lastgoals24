"""Find the fixture a tip means, by team names and kickoff, and the player a bet is on.
Pure functions.

Slips shorten names ("MAN CITY", "SPURS", "B. MÜNCHEN"), the provider has its own
spelling, and the worldwide list holds women's, youth and reserve teams of the same
clubs. A wrong assignment is worse than none: when in doubt the user picks.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable
from datetime import datetime, timedelta
from difflib import SequenceMatcher
from functools import lru_cache

from backend.match_facts import PlayerFacts
from backend.models import Match, Side

MIN_SIMILAR = 0.8
"""Similarity both teams need for an automatic assignment."""
MIN_LEAD = 0.05
"""How much better than the second best fixture the assigned one must be."""
MIN_SIDE_LEAD = 0.1
"""How much better one order of the two teams must fit a fixture than the other."""

ALIASES = {
    "spurs": "tottenham",
    "man city": "manchester city",
    "man utd": "manchester united",
    "man united": "manchester united",
    "manchester utd": "manchester united",
    "wolves": "wolverhampton",
    "nottm forest": "nottingham forest",
    "bvb": "borussia dortmund",
    "gladbach": "borussia monchengladbach",
    "m gladbach": "borussia monchengladbach",
    "bor mgladbach": "borussia monchengladbach",
    "bayern munich": "bayern munchen",
    "hsv": "hamburger sv",
    "cologne": "koln",
    "psg": "paris saint germain",
    "paris sg": "paris saint germain",
    "inter mailand": "inter",
    "inter milan": "inter",
    "ac mailand": "ac milan",
    "juve": "juventus",
    "juventus turin": "juventus",
    "neapel": "napoli",
    "ssc neapel": "napoli",
    "as rom": "as roma",
    "lazio rom": "lazio",
    "florenz": "fiorentina",
    "atl madrid": "atletico madrid",
    "barca": "barcelona",
    "sporting lissabon": "sporting cp",
    "benfica lissabon": "benfica",
}
NOISE = frozenset(
    {"fc", "sc", "ac", "as", "sv", "afc", "cf", "cd", "ca", "fk", "sk", "bk", "if", "ff", "nk"}
    | {"ssc", "rc", "rcd", "ud", "sd", "ogc", "vfb", "vfl", "tsg", "tsv", "fsv", "spvgg", "bsc"}
    | {"club", "de", "1", "04", "05", "07", "09", "96", "98", "1846", "1860", "1899", "1900"}
)
"""Words that rarely tell two clubs apart; slips often leave them out."""
WOMEN = frozenset({"w", "women", "frauen", "fem", "femenino", "ladies"})
RESERVES = frozenset({"ii", "b", "reserves", "res"})


@lru_cache(maxsize=8192)
def _split(name: str) -> tuple[tuple[str, ...], frozenset[str]]:
    """(name words, markers such as "w", "u19", "ii") of a team name."""
    words = _words(name)
    markers = set()
    rest = []
    for position, word in enumerate(words):
        if position and word in WOMEN:
            markers.add("w")
        elif position and word in RESERVES:
            markers.add("ii")
        elif re.fullmatch(r"u\d{2}", word):
            markers.add(word)
        else:
            rest.append(word)
    plain = " ".join(rest)
    rest = ALIASES.get(plain, plain).split()
    significant = tuple(word for word in rest if word not in NOISE) or tuple(rest)
    return significant, frozenset(markers)


def team_similarity(a: str, b: str) -> float:
    """0 to 1. Women's, youth and reserve teams never equal the first team."""
    words_a, markers_a = _split(a)
    words_b, markers_b = _split(b)
    if not words_a or not words_b or markers_a != markers_b:
        return 0.0
    if words_a == words_b:
        return 1.0
    joined = SequenceMatcher(None, " ".join(words_a), " ".join(words_b)).ratio()
    short, long = sorted((words_a, words_b), key=len)
    if all(any(_same_word(word, other) for other in long) for word in short):
        # "Bayer Leverkusen" in "Bayer 04 Leverkusen", "Union" in "Union Berlin"
        return max(joined, 0.9 - 0.05 * (len(long) - len(short)))
    return joined * 0.9


def _same_word(a: str, b: str) -> bool:
    """Equal, abbreviated ("b" or "bay" for "bayern") or misread by a letter."""
    short, long = sorted((a, b), key=len)
    if len(short) != 2 and long.startswith(short):
        return True
    return len(short) >= 5 and SequenceMatcher(None, a, b).ratio() >= 0.85


def find_fixture(
    home: str, away: str, kickoff: datetime | None, fixtures: Iterable[Match]
) -> Match | None:
    """The fixture a tip means, or None when nothing fits or two fit about equally."""
    ranked = []
    for match in fixtures:
        home_score = team_similarity(home, match.home.name)
        if home_score < MIN_SIMILAR:
            continue
        away_score = team_similarity(away, match.away.name)
        if away_score < MIN_SIMILAR:
            continue
        score = (home_score + away_score) / 2
        if kickoff is not None and abs(match.kickoff - kickoff) > timedelta(hours=3):
            score -= 0.1
        ranked.append((score, match))
    ranked.sort(key=lambda item: -item[0])
    if not ranked or (len(ranked) > 1 and ranked[0][0] - ranked[1][0] < MIN_LEAD):
        return None
    return ranked[0][1]


@lru_cache(maxsize=8192)
def same_sides(home: str, away: str, fixture_home: str, fixture_away: str) -> bool | None:
    """Whether two printed teams are the home and away team of a fixture in this order.

    False if they are the other way round, None if the names do not clearly say.
    """
    straight = (team_similarity(home, fixture_home), team_similarity(away, fixture_away))
    swapped = (team_similarity(home, fixture_away), team_similarity(away, fixture_home))
    lead = (sum(straight) - sum(swapped)) / 2
    if abs(lead) < MIN_SIDE_LEAD or max(straight if lead > 0 else swapped) < MIN_SIMILAR:
        return None
    return lead > 0


def search_fixtures(query: str, fixtures: Iterable[Match], limit: int = 20) -> list[Match]:
    """Fixtures for the manual choice: every word of `query` starts a word of a team name."""
    wanted = _words(query)
    found = []
    for match in fixtures:
        names = _words(f"{match.home.name} {match.away.name}")
        if all(any(name.startswith(word) for name in names) for word in wanted):
            found.append(match)
    found.sort(key=lambda match: (match.kickoff, match.home.name))
    return found[:limit]


def find_player(
    name: str, players: Iterable[PlayerFacts], side: Side | None = None
) -> PlayerFacts | None:
    """The player a bet names, or None when nobody or more than one fits.

    Accents, word order and initials may differ ("Arda Guler", "A. Güler"), and a slip may
    leave out first names. Spelling mistakes are never corrected: the wrong player would
    settle the bet wrongly.

    Args:
        side: The player's team, if the slip says it.
    """
    wanted = name_words(name)
    if not wanted:
        return None
    squad = [player for player in players if side is None or player.side is side]
    spellings = [[name_words(spelling) for spelling in player.names] for player in squad]
    if len(wanted) > 1 and all(len(word) > 1 for word in wanted):
        same = [
            player
            for player, names in zip(squad, spellings, strict=True)
            if any(sorted(words) == sorted(wanted) for words in names)
        ]
        if same:
            return same[0] if len(same) == 1 else None
    close = [
        player
        for player, names in zip(squad, spellings, strict=True)
        if any(_may_be_same_person(wanted, words) for words in names)
    ]
    return close[0] if len(close) == 1 else None


def _may_be_same_person(a: list[str], b: list[str]) -> bool:
    """True if the shorter name is the longer one with words left out or as initials.

    One word alone has to be the last name: "Silva" may be "Bernardo Silva", but
    "Bernardo" is not enough.
    """
    short, long = sorted((a, b), key=len)
    if not short or not any(len(word) > 1 for word in short):
        return False
    if len(short) == 1:
        return bool(long) and short[0] == long[-1]
    # With words left out, only the shorter name may have initials.
    same_length = len(short) == len(long)

    def fits(word: str, other: str) -> bool:
        return (
            word == other
            or (len(word) == 1 and other.startswith(word))
            or (same_length and len(other) == 1 and word.startswith(other))
        )

    rest = iter(long)
    return (
        fits(short[0], long[0])
        and bool({word for word in short if len(word) > 1} & set(long))
        and all(any(fits(word, other) for other in rest) for word in short)
    )


_LETTERS = str.maketrans({"ł": "l", "đ": "d", "ð": "d", "þ": "th", "æ": "ae", "œ": "oe"})


def name_words(text: str) -> list[str]:
    """`_words`, also for letters that are no accented ones, as in "Łukasz"."""
    return _words(text.lower().translate(_LETTERS))


def _words(text: str) -> list[str]:
    """Lower-case words without accents and punctuation; "koeln" and "Köln" are the same."""
    text = text.lower().replace("ß", "ss").replace("ø", "o").replace("ı", "i")
    text = re.sub(r"(?<=\w)['’`](?=\w)", "", text)
    decomposed = unicodedata.normalize("NFKD", text)
    text = "".join(char for char in decomposed if not unicodedata.combining(char))
    text = re.sub(r"([aou])e", r"\1", text)
    return re.sub(r"[^\w]+", " ", text).split()
