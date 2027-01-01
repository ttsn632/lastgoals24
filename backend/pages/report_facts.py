"""What Claude is told about a match, and the check of what it wrote. Pure functions.

Facts and reports are in the language of the page. The wording of the facts and what the check
needs to know about a language stand in the section `report` of its file.
"""

from __future__ import annotations

import hashlib
import re

from backend.languages import Language, site_languages
from backend.leagues import League
from backend.models import Match, Score, Side, TimelineKind
from backend.pages.lifecycle import GOAL_KINDS
from backend.pages.texts import shootout_score

_OTHER_EVENTS = (TimelineKind.MISSED_PENALTY, TimelineKind.SECOND_YELLOW, TimelineKind.RED_CARD)
_SPECIAL_GOALS = (TimelineKind.PENALTY_GOAL, TimelineKind.OWN_GOAL)

_DASHES = "[-\u2010-\u2014\u2212]"
_NUMBER = re.compile(r"\d+")
_COMMON_NUMBERS = frozenset({"1", "2", "45", "90"})
""" "2. Halbzeit", "nach 90 Minuten"."""
_MARKUP = re.compile(r"[*#<>{}\[\]]")
MIN_LENGTH, MAX_LENGTH = 80, 1400


def describe_events(language: Language, match: Match) -> str:
    """Result, goals, sendings-off and missed penalties, one per line."""

    def say(key: str, **values: str) -> str:
        return language.text(f"report.facts.{key}", **values)

    def named(key: str, player: str | None) -> str:
        return say(key, player=player) if player else ""

    names = {Side.HOME: match.home.name, Side.AWAY: match.away.name}
    lines = [
        say("home", team=match.home.name),
        say("away", team=match.away.name),
        say("final", score=language.score(match.score)),
    ]
    if match.halftime_score is not None:
        lines.append(say("half_time", score=language.score(match.halftime_score)))
    if match.fulltime_score is not None and match.fulltime_score != match.score:
        lines.append(say("after_90", score=language.score(match.fulltime_score)))
    if (shootout := shootout_score(match)) is not None:
        lines.append(say("shootout", score=language.score(shootout)))
    score = Score()
    for event in match.timeline:
        added = f"+{event.added_time}" if event.added_time else ""
        when = say("minute", minute=f"{event.minute}{added}")
        team = names[event.side]
        if event.kind in GOAL_KINDS and not event.cancelled:
            score = score.with_side(event.side, score.get(event.side) + 1)
            lines.append(
                say(
                    "goal",
                    when=when,
                    team=team,
                    how=say(event.kind.value) if event.kind in _SPECIAL_GOALS else "",
                    scorer=named("scorer", event.player),
                    assist=named("assist", event.assist),
                    score=language.score(score),
                )
            )
        elif event.kind in _OTHER_EVENTS:
            what = say(event.kind.value)
            player = named("player", event.player)
            lines.append(say("other", when=when, event=what, team=team, player=player))
    return "\n".join(lines)


def facts_for(language: Language, match: Match, league: League) -> str:
    """Everything the report may be based on."""
    competition = language.text(
        "report.facts.competition",
        league=language.league_name(league),
        country=language.country_name(league),
    )
    return f"{competition}\n{describe_events(language, match)}"


def facts_key(match: Match) -> str:
    """Changes whenever the reports about the match would be out of date, in any language.

    Made from the German facts: another wording of these makes all reports be written again.
    """
    facts = describe_events(site_languages().default, match)
    return hashlib.sha256(facts.encode()).hexdigest()[:16]


def _scores(language: Language, text: str) -> set[tuple[str, str]]:
    """Every score in a text: in the format of the language, with a dash, or "2 to 1"."""
    usual = re.escape(language.text("format.score", home="", away="").strip())
    between = rf"\s?(?:{usual}|{_DASHES})\s?|:|\s?{language.text('report.score_word')}\s"
    return set(re.findall(rf"\b(\d+)(?:{between})(\d+)\b", text, re.IGNORECASE))


def _betting_words(language: Language, text: str) -> set[str]:
    words = re.finditer(rf"\b(?:{language.text('report.betting')})\b", text, re.IGNORECASE)
    return {word[0].casefold() for word in words}


def problem_with(language: Language, text: str, facts: str) -> str | None:
    """Why a report in a language must not be published, None if it may be.

    A model can still get a name or the course of a match wrong, but every score and every
    number must come from the facts. A betting word may only be part of a name in the facts.
    """
    if not MIN_LENGTH <= len(text) <= MAX_LENGTH:
        return f"length {len(text)}"
    if _MARKUP.search(text):
        return "markup"
    if _betting_words(language, text) - _betting_words(language, facts):
        return "betting"
    if unknown := _scores(language, text) - _scores(language, facts):
        return f"unknown score {sorted(unknown)}"
    if invented := set(_NUMBER.findall(text)) - set(_NUMBER.findall(facts)) - _COMMON_NUMBERS:
        return f"unknown number {sorted(invented)}"
    return None
