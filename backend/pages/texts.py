"""German wording of the match pages. Pure functions.

The labels match those of the "Spielstatistik" dialog (`frontend/js/format.js`). The sentences
about TV channels are in `backend/tv_texts.py`.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from zoneinfo import ZoneInfo

from backend import tv_texts
from backend.leagues import League
from backend.models import Match, MatchStatus, Phase, Score, Side, TimelineEvent, TimelineKind
from backend.pages.countries import COUNTRIES_DE
from backend.pages.lifecycle import (
    GOAL_KINDS,
    MATCH_LASTS,
    goals_match_score,
    has_score,
    is_planned_again,
    was_abandoned,
)
from backend.pages.slugs import short_names
from backend.tv_rights import CountryChannels

SITE_NAME = "Lastgoals24"
DESCRIPTION_COUNTRIES = 3
"""So many countries with their channels fit into the description."""

_WEEKDAYS = ("Montag", "Dienstag", "Mittwoch", "Donnerstag", "Freitag", "Samstag", "Sonntag")
_REGIONS = {
    "World": "International",
    "Europe": "Europa",
    "Asia": "Asien",
    "Africa": "Afrika",
    "South-America": "Südamerika",
    "North-America": "Nordamerika",
    "Oceania": "Ozeanien",
    "England": "England",
    "Scotland": "Schottland",
    "Wales": "Wales",
    "Northern-Ireland": "Nordirland",
}
_KIND_LABELS = {
    TimelineKind.GOAL: "Tor",
    TimelineKind.PENALTY_GOAL: "Tor (Elfmeter)",
    TimelineKind.OWN_GOAL: "Eigentor",
    TimelineKind.MISSED_PENALTY: "Elfmeter verschossen",
    TimelineKind.SHOOTOUT_SCORED: "Elfmeter verwandelt",
    TimelineKind.SHOOTOUT_MISSED: "Elfmeter verschossen",
    TimelineKind.YELLOW_CARD: "Gelbe Karte",
    TimelineKind.SECOND_YELLOW: "Gelb-Rote Karte",
    TimelineKind.RED_CARD: "Rote Karte",
    TimelineKind.SUBSTITUTION: "Wechsel",
    TimelineKind.VAR: "VAR",
}
_VAR_DECISIONS = {
    "goal cancelled": "Tor aberkannt",
    "goal disallowed": "Tor aberkannt",
    "goal confirmed": "Tor bestätigt",
    "penalty confirmed": "Elfmeter bestätigt",
    "penalty cancelled": "Elfmeter zurückgenommen",
    "card upgrade": "Karte geändert",
    "card reviewed": "Karte überprüft",
}
_VAR_REASONS = {"offside": "Abseits", "foul": "Foul", "handball": "Handspiel"}
_LIVE_LABELS = {
    MatchStatus.HALF_TIME: "Halbzeit",
    MatchStatus.EXTRA_TIME_BREAK: "Pause",
    MatchStatus.PENALTIES: "Elfmeterschießen",
}


def country_label(league: League) -> str:
    """The league's country in German; top leagues have a German name already."""
    if league.top:
        return league.country
    return (
        _REGIONS.get(league.country)
        or COUNTRIES_DE.get(league.flag)
        or league.country.replace("-", " ")
        or "International"
    )


def short_date(moment: datetime, zone: ZoneInfo) -> str:
    """E.g. "26.12.2026"."""
    return f"{moment.astimezone(zone):%d.%m.%Y}"


def long_date(moment: datetime, zone: ZoneInfo) -> str:
    """E.g. "Samstag, 26.12.2026, 18:30 Uhr"."""
    local = moment.astimezone(zone)
    return f"{_WEEKDAYS[local.weekday()]}, {local:%d.%m.%Y, %H:%M} Uhr"


def score_text(score: Score) -> str:
    return f"{score.home}:{score.away}"


def minute_text(minute: int, added_time: int | None) -> str:
    """E.g. "67'" or "45+2'"."""
    return f"{minute}+{added_time}'" if added_time else f"{minute}'"


def shootout_score(match: Match) -> Score | None:
    """Result of the penalty shootout, None without one."""
    kicks = [e for e in match.timeline if e.kind is TimelineKind.SHOOTOUT_SCORED]
    if not kicks and not any(e.kind is TimelineKind.SHOOTOUT_MISSED for e in match.timeline):
        return None
    home = sum(kick.side is Side.HOME for kick in kicks)
    return Score(home=home, away=len(kicks) - home)


def status_text(match: Match, now: datetime, *, current: bool) -> str:
    """The line below the score.

    Args:
        current: `match` is in the live data. Otherwise it is only what was known last.
    """
    if is_planned_again(match):
        return "Unterbrochen – Fortsetzung geplant"
    if match.status is MatchStatus.POSTPONED:
        return "Verschoben"
    if match.status is MatchStatus.CANCELLED:
        if match.score_outdated:
            return "Abgebrochen, letzter bekannter Stand"
        return "Abgebrochen" if was_abandoned(match) else "Abgesagt"
    if match.phase is Phase.FINISHED:
        if match.score_outdated:
            return "Beendet, Ergebnis nicht bekannt, letzter bekannter Stand"
        if not match.score_known:
            return "Beendet, Ergebnis nicht bekannt"
        if (shootout := shootout_score(match)) is not None:
            return f"Beendet, {score_text(shootout)} im Elfmeterschießen"
        if match.fulltime_score is not None and match.fulltime_score != match.score:
            return "Beendet nach Verlängerung"
        return "Beendet"
    if match.status is MatchStatus.INTERRUPTED:
        return "Unterbrochen"
    if not match.kickoff_known:
        return "Termin noch offen"
    if match.phase is Phase.UPCOMING:
        late = now - match.kickoff > MATCH_LASTS
        return "Noch kein Ergebnis gemeldet" if late else "Noch nicht angepfiffen"
    if not current:
        return "Letzter bekannter Stand"
    if label := _LIVE_LABELS.get(match.status):
        return label
    if match.minute is None:
        return "Live"
    return f"Live, {minute_text(match.minute, match.added_time)}"


def page_title(match: Match, zone: ZoneInfo) -> str:
    """E.g. "Dortmund – Leipzig 2:1 (26.12.2026) · Live-Ticker & Ergebnis · Lastgoals24"."""
    teams = _teams(match)
    date = f" ({short_date(match.kickoff, zone)})" if match.kickoff_known else ""
    if is_planned_again(match):
        return f"{teams} unterbrochen{date} · {SITE_NAME}"
    if match.status is MatchStatus.POSTPONED:
        return f"{teams} verschoben{date} · {SITE_NAME}"
    if match.status is MatchStatus.CANCELLED:
        word = "abgebrochen" if was_abandoned(match) else "abgesagt"
        return f"{teams} {word}{date} · {SITE_NAME}"
    result = f" {score_text(match.score)}" if has_score(match) and not match.score_outdated else ""
    return f"{teams}{result}{date} · Live-Ticker & Ergebnis · {SITE_NAME}"


def page_description(match: Match, league: League, zone: ZoneInfo, *, current: bool) -> str:
    """The snippet below the title in search results.

    Args:
        current: See `status_text`.
    """
    teams = f"{match.home.name} gegen {match.away.name}"
    if is_planned_again(match):
        at = f" beim Stand von {score_text(match.score)}" if has_score(match) else ""
        text = f"{teams} ({league.name}) wurde{at} unterbrochen."
        return f"{text} Die Fortsetzung ist geplant."
    if match.status is MatchStatus.POSTPONED:
        text = f"{teams} ({league.name}) ist verschoben."
        return f"{text} Hier steht der neue Termin, sobald er fest ist."
    if match.status is MatchStatus.CANCELLED:
        word = "abgebrochen" if was_abandoned(match) else "abgesagt"
        day = f" am {short_date(match.kickoff, zone)}" if match.kickoff_known else ""
        return f"{teams} ({league.name}){day} wurde {word}."
    if not match.kickoff_known:
        text = f"{teams} ({league.name}): Der Termin ist noch offen."
        return f"{text} Hier steht er, sobald er fest ist."
    if match.phase is Phase.UPCOMING:
        return (
            f"{teams} live: Anstoß in der {league.name} am {long_date(match.kickoff, zone)}. "
            "Spielstand, Torschützen und Spielverlauf im Live-Ticker."
        )
    if not has_score(match):
        return f"{teams}, {league.name} am {short_date(match.kickoff, zone)}."
    if match.phase is Phase.FINISHED and not match.score_outdated:
        state = " endet"
    elif match.status is MatchStatus.INTERRUPTED:
        state = ", unterbrochen beim Stand von"
    else:
        live = current and match.phase is Phase.LIVE
        state = " steht es live" if live else ", letzter bekannter Stand"
    text = f"{teams}{state} {score_text(match.score)}"
    if match.halftime_score is not None:
        text += f" (Halbzeit {score_text(match.halftime_score)})"
    text += f", {league.name} am {short_date(match.kickoff, zone)}."
    scorers = [
        f"{event.player} ({minute_text(event.minute, event.added_time)})"
        for event in match.timeline
        if event.kind in GOAL_KINDS and not event.cancelled and event.player
    ]
    more = " und weitere" if len(scorers) > 5 else ""
    return f"{text} Tore: {', '.join(scorers[:5])}{more}." if scorers else text


def is_ahead(match: Match, now: datetime) -> bool:
    """Is the match still to come, so that people ask who shows it?"""
    return (
        match.status is MatchStatus.SCHEDULED
        and not is_planned_again(match)
        and (not match.kickoff_known or now - match.kickoff <= MATCH_LASTS)
    )


def tv_title(match: Match, zone: ZoneInfo) -> str:
    """E.g. "Bayern – Liverpool: Wer zeigt es? TV & Livestream (18.09.2026)"."""
    return tv_texts.page_title(_teams(match), _known_date(match, zone))


def tv_description(
    match: Match, league: League, zone: ZoneInfo, channels: Sequence[CountryChannels]
) -> str:
    """The snippet below the title in search results while the match is still to come."""
    kickoff = long_date(match.kickoff, zone) if match.kickoff_known else ""
    main = [(c.name, c.text) for c in channels[:DESCRIPTION_COUNTRIES]]
    return tv_texts.page_description(_teams(match), league.name, kickoff, main)


def tv_question(match: Match, zone: ZoneInfo, now: datetime) -> str:
    """The question above the channels, e.g. "Wer zeigt Bayern – Liverpool am 18.09.2026?"."""
    date = _known_date(match, zone)
    finished = match.phase is Phase.FINISHED
    today = date == short_date(now, zone)
    return tv_texts.question(_teams(match), date, today=today, finished=finished)


def tv_faq(match: Match, zone: ZoneInfo, channels: Sequence[CountryChannels]) -> tuple[str, str]:
    """Question and answer for the structured data."""
    home, away = short_names(match.home.name, match.away.name)
    return tv_texts.faq(
        home,
        away,
        _known_date(match, zone),
        [(c.name, c.text) for c in channels],
        finished=match.phase is Phase.FINISHED,
    )


def _teams(match: Match) -> str:
    return " – ".join(short_names(match.home.name, match.away.name))


def _known_date(match: Match, zone: ZoneInfo) -> str:
    return short_date(match.kickoff, zone) if match.kickoff_known else ""


def moved_text(moved_from: datetime, match: Match, zone: ZoneInfo) -> str:
    """What to say about a match that got a new date or lost its date."""
    old = short_date(moved_from, zone)
    if not match.kickoff_known:
        return (
            f"Verschoben: Das Spiel war für den {old} angesetzt. "
            "Der neue Termin steht noch nicht fest."
        )
    if match.phase is Phase.UPCOMING:
        return (
            f"Verschoben: Das Spiel war für den {old} angesetzt. "
            f"Neuer Termin: {long_date(match.kickoff, zone)}."
        )
    return f"Verschoben: Das Spiel war ursprünglich für den {old} angesetzt."


@dataclass(frozen=True)
class EventText:
    """One timeline entry in words."""

    icon: str
    label: str
    title: str
    lines: tuple[str, ...]
    cancelled: bool


def var_decision(detail: str | None) -> str:
    """German text for a decision as the provider words it ("Goal Disallowed - offside")."""
    text = (detail or "").strip()
    for key, label in _VAR_DECISIONS.items():
        if text.lower().startswith(key):
            reason = re.sub(r"^[\s\-–:]+", "", text[len(key) :])
            return f"{label} ({_VAR_REASONS.get(reason.lower(), reason)})" if reason else label
    return f"VAR: {text}" if text else "VAR-Überprüfung"


def event_text(event: TimelineEvent) -> EventText:
    """Main line (usually the player) and extra lines; missing names are left out."""
    label = _KIND_LABELS[event.kind]
    title = event.player or ""
    lines: list[str] = []
    if event.kind is TimelineKind.GOAL and event.assist:
        lines.append(f"Vorlage: {event.assist}")
    elif event.kind is TimelineKind.PENALTY_GOAL:
        lines.append("Elfmeter")
    elif event.kind is TimelineKind.OWN_GOAL:
        lines.append("Eigentor")
    elif event.kind is TimelineKind.SUBSTITUTION:
        title = f"▲ {event.player}" if event.player else ""
        if event.player_off:
            lines.append(f"▼ {event.player_off}")
    elif event.kind is TimelineKind.VAR:
        title = var_decision(event.detail)
        if event.player:
            lines.append(event.player)
    if not title:
        titled_by_line = event.kind in (TimelineKind.PENALTY_GOAL, TimelineKind.OWN_GOAL)
        title = lines.pop(0) if titled_by_line else label
    if event.cancelled:
        lines.append("vom VAR aberkannt")
    return EventText(event.kind.value, label, title, tuple(lines), event.cancelled)


@dataclass(frozen=True)
class GoalText:
    """One goal that counts, with the score after it."""

    side: Side
    minute: str
    score: str
    """Empty while the known goals do not add up to the score of the match."""
    scorer: str
    note: str


def goal_texts(match: Match) -> list[GoalText]:
    """The goals that count, in order, with the running score."""
    notes = {TimelineKind.PENALTY_GOAL: "Elfmeter", TimelineKind.OWN_GOAL: "Eigentor"}
    consistent = goals_match_score(match)
    score = Score()
    goals: list[GoalText] = []
    for event in match.timeline:
        if event.kind not in GOAL_KINDS or event.cancelled:
            continue
        score = score.with_side(event.side, score.get(event.side) + 1)
        goals.append(
            GoalText(
                side=event.side,
                minute=minute_text(event.minute, event.added_time),
                score=score_text(score) if consistent else "",
                scorer=event.player or "Torschütze nicht bekannt",
                note=notes.get(event.kind, ""),
            )
        )
    return goals
