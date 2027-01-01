"""What Claude is told about a match, and the check of what it wrote. Pure functions.

Facts and reports are in German, whatever the language of the page.
"""

from __future__ import annotations

import hashlib
import re

from backend.languages import site_languages
from backend.leagues import League
from backend.models import Match, Score, Side, TimelineKind
from backend.pages.lifecycle import GOAL_KINDS
from backend.pages.texts import shootout_score

_OTHER_EVENTS = {
    TimelineKind.MISSED_PENALTY: "verschossener Elfmeter",
    TimelineKind.SECOND_YELLOW: "Gelb-Rote Karte",
    TimelineKind.RED_CARD: "Rote Karte",
}
_GOAL_NOTES = {TimelineKind.PENALTY_GOAL: " per Elfmeter", TimelineKind.OWN_GOAL: " per Eigentor"}

_SCORE = re.compile(r"\b(\d+)\s?:\s?(\d+)\b")
_NUMBER = re.compile(r"\d+")
_COMMON_NUMBERS = frozenset({"1", "2", "45", "90"})
""" "2. Halbzeit", "nach 90 Minuten"."""
_BETTING = re.compile(r"\b(?:Wette[nr]?|Wettquoten?|Quoten?|Tipps?)\b", re.IGNORECASE)
_MARKUP = re.compile(r"[*#<>{}\[\]]")
MIN_LENGTH, MAX_LENGTH = 80, 1400


def score_text(score: Score) -> str:
    return f"{score.home}:{score.away}"


def describe_events(match: Match) -> str:
    """Result, goals, sendings-off and missed penalties, one per line."""
    names = {Side.HOME: match.home.name, Side.AWAY: match.away.name}
    lines = [
        f"Heim: {match.home.name}",
        f"Auswärts: {match.away.name}",
        f"Endstand: {score_text(match.score)}",
    ]
    if match.halftime_score is not None:
        lines.append(f"Halbzeitstand: {score_text(match.halftime_score)}")
    if match.fulltime_score is not None and match.fulltime_score != match.score:
        lines.append(f"Nach 90 Minuten: {score_text(match.fulltime_score)}, dann Verlängerung")
    if (shootout := shootout_score(match)) is not None:
        lines.append(f"Elfmeterschießen: {score_text(shootout)}")
    score = Score()
    for event in match.timeline:
        added = f"+{event.added_time}" if event.added_time else ""
        when = f"{event.minute}{added}. Minute"
        if event.kind in GOAL_KINDS and not event.cancelled:
            score = score.with_side(event.side, score.get(event.side) + 1)
            scorer = f", Schütze: {event.player}" if event.player else ""
            assist = f", Vorlage: {event.assist}" if event.assist else ""
            lines.append(
                f"{when}: Tor für {names[event.side]}{_GOAL_NOTES.get(event.kind, '')}"
                f"{scorer}{assist}, neuer Stand {score_text(score)}"
            )
        elif event.kind in _OTHER_EVENTS:
            player = f", Spieler: {event.player}" if event.player else ""
            lines.append(f"{when}: {_OTHER_EVENTS[event.kind]} für {names[event.side]}{player}")
    return "\n".join(lines)


def facts_for(match: Match, league: League) -> str:
    """Everything the report may be based on."""
    country = site_languages().default.country_name(league)
    return f"Wettbewerb: {league.name} ({country})\n{describe_events(match)}"


def facts_key(match: Match) -> str:
    """Changes whenever a report about the match would be out of date."""
    return hashlib.sha256(describe_events(match).encode()).hexdigest()[:16]


def problem_with(text: str, facts: str) -> str | None:
    """Why a report must not be published, None if it may be.

    A model can still get a name or the course of a match wrong, but every score and every
    number must come from the facts.
    """
    if not MIN_LENGTH <= len(text) <= MAX_LENGTH:
        return f"length {len(text)}"
    if _MARKUP.search(text):
        return "markup"
    if _BETTING.search(text):
        return "betting"
    if unknown := set(_SCORE.findall(text)) - set(_SCORE.findall(facts)):
        return f"unknown score {sorted(unknown)}"
    if invented := set(_NUMBER.findall(text)) - set(_NUMBER.findall(facts)) - _COMMON_NUMBERS:
        return f"unknown number {sorted(invented)}"
    return None
