"""Wording of the match pages, in the language of the page. Pure functions.

The texts stand in `frontend/i18n/<code>.json` (see `backend.languages`). The labels of
events are shared with the "Spielstatistik" dialog (`frontend/js/format.js`).
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from zoneinfo import ZoneInfo

from backend.languages import Language
from backend.leagues import League
from backend.models import Match, MatchStatus, Phase, Score, Side, TimelineEvent, TimelineKind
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

_VAR_DECISIONS = (
    "goal cancelled",
    "goal disallowed",
    "goal confirmed",
    "penalty confirmed",
    "penalty cancelled",
    "card upgrade",
    "card reviewed",
)
_VAR_REASONS = ("offside", "foul", "handball")
_BREAKS = (MatchStatus.HALF_TIME, MatchStatus.EXTRA_TIME_BREAK, MatchStatus.PENALTIES)
_SENT_OFF = (TimelineKind.RED_CARD, TimelineKind.SECOND_YELLOW)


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


def _after_extra_time(match: Match) -> bool:
    return match.fulltime_score is not None and match.fulltime_score != match.score


def status_text(language: Language, match: Match, now: datetime, *, current: bool) -> str:
    """The line below the score.

    Args:
        current: `match` is in the live data. Otherwise it is only what was known last.
    """
    if match.phase is Phase.FINISHED and match.status is not MatchStatus.CANCELLED:
        shootout = shootout_score(match)
        if shootout is not None and match.score_known and not match.score_outdated:
            return language.text("page.status.finished_shootout", score=language.score(shootout))
    if match.status not in _BREAKS and current and _is_running(match) and match.minute is not None:
        minute = minute_text(match.minute, match.added_time)
        return language.text("page.status.live_minute", minute=minute)
    return language.text(f"page.status.{_status(match, now, current=current)}")


def _is_running(match: Match) -> bool:
    return (
        match.phase is Phase.LIVE
        and match.status is not MatchStatus.INTERRUPTED
        and match.kickoff_known
    )


def _status(match: Match, now: datetime, *, current: bool) -> str:
    """Key of the text for a status without numbers."""
    if is_planned_again(match):
        return "planned_again"
    if match.status is MatchStatus.POSTPONED:
        return "postponed"
    if match.status is MatchStatus.CANCELLED:
        if match.score_outdated:
            return "abandoned_last_known"
        return "abandoned" if was_abandoned(match) else "called_off"
    if match.phase is Phase.FINISHED:
        if match.score_outdated:
            return "finished_last_known"
        if not match.score_known:
            return "finished_unknown"
        return "finished_extra_time" if _after_extra_time(match) else "finished"
    if match.status is MatchStatus.INTERRUPTED:
        return "interrupted"
    if not match.kickoff_known:
        return "date_open"
    if match.phase is Phase.UPCOMING:
        return "no_result" if now - match.kickoff > MATCH_LASTS else "upcoming"
    if not current:
        return "last_known"
    return match.status.value if match.status in _BREAKS else "live"


def page_title(language: Language, match: Match, zone: ZoneInfo) -> str:
    """E.g. "Dortmund – Leipzig 2:1 (26.12.2026) · Live-Ticker & Ergebnis · Lastgoals24"."""
    values = {
        "teams": _teams(match),
        "date": _title_date(language, match, zone),
        "site": SITE_NAME,
    }
    if is_planned_again(match):
        return language.text("page.title_interrupted", **values)
    if match.status is MatchStatus.POSTPONED:
        return language.text("page.title_postponed", **values)
    if match.status is MatchStatus.CANCELLED:
        kind = "abandoned" if was_abandoned(match) else "called_off"
        return language.text(f"page.title_{kind}", **values)
    known = has_score(match) and not match.score_outdated
    result = f" {language.score(match.score)}" if known else ""
    return language.text("page.title", result=result, **values)


def page_description(
    language: Language, match: Match, league: League, zone: ZoneInfo, *, current: bool
) -> str:
    """The snippet below the title in search results.

    Args:
        current: See `status_text`.
    """

    def about(key: str, **more: str) -> str:
        return language.text(f"page.about.{key}", **values, **more)

    values = {
        "teams": language.text("page.versus", home=match.home.name, away=match.away.name),
        "league": language.league_name(league),
    }
    date = language.date(match.kickoff, zone)
    score = language.score(match.score)
    if is_planned_again(match):
        return about("interrupted_at", score=score) if has_score(match) else about("interrupted")
    if match.status is MatchStatus.POSTPONED:
        return about("postponed")
    if match.status is MatchStatus.CANCELLED:
        kind = "abandoned" if was_abandoned(match) else "called_off"
        return about(f"{kind}_on", date=date) if match.kickoff_known else about(kind)
    if not match.kickoff_known:
        return about("date_open")
    if match.phase is Phase.UPCOMING:
        return about("upcoming", date_time=language.date_time(match.kickoff, zone))
    if not has_score(match):
        return about("no_score", date=date)
    if match.phase is Phase.FINISHED and not match.score_outdated:
        state = "ended"
    elif match.status is MatchStatus.INTERRUPTED:
        state = "stopped"
    else:
        state = "live" if current and match.phase is Phase.LIVE else "last_known"
    half_time = (
        language.text("page.about.half_time", score=language.score(match.halftime_score))
        if match.halftime_score is not None
        else ""
    )
    text = about(state, score=score, half_time=half_time, date=date)
    scorers = [
        f"{event.player} ({minute_text(event.minute, event.added_time)})"
        for event in match.timeline
        if event.kind in GOAL_KINDS and not event.cancelled and event.player
    ]
    if not scorers:
        return text
    key = "scorers_more" if len(scorers) > 5 else "scorers"
    return text + language.text(f"page.about.{key}", scorers=", ".join(scorers[:5]))


def is_ahead(match: Match, now: datetime) -> bool:
    """Is the match still to come, so that people ask who shows it?"""
    return (
        match.status is MatchStatus.SCHEDULED
        and not is_planned_again(match)
        and (not match.kickoff_known or now - match.kickoff <= MATCH_LASTS)
    )


def tv_title(language: Language, match: Match, zone: ZoneInfo) -> str:
    """E.g. "Bayern – Liverpool: Wer zeigt es? TV & Livestream (18.09.2026)"."""
    return language.text("tv.title", teams=_teams(match), date=_title_date(language, match, zone))


def tv_description(
    language: Language,
    match: Match,
    league: League,
    zone: ZoneInfo,
    channels: Sequence[CountryChannels],
) -> str:
    """The snippet below the title in search results while the match is still to come."""
    values = {
        "teams": _teams(match),
        "league": language.league_name(league),
        "channels": _channels(language, channels[:DESCRIPTION_COUNTRIES]),
    }
    if not match.kickoff_known:
        return language.text("tv.description_open", **values)
    date_time = language.date_time(match.kickoff, zone)
    return language.text("tv.description", date_time=date_time, **values)


def tv_question(language: Language, match: Match, zone: ZoneInfo, now: datetime) -> str:
    """The question above the channels, e.g. "Wer zeigt Bayern – Liverpool am 18.09.2026?"."""
    key = "tv.question_past" if match.phase is Phase.FINISHED else "tv.question"
    if not match.kickoff_known:
        return language.text(f"{key}_open", teams=_teams(match))
    date = language.date(match.kickoff, zone)
    if date == language.date(now, zone):
        key += "_today"
    return language.text(key, teams=_teams(match), date=date)


def tv_answer(
    language: Language, match: Match, zone: ZoneInfo, channels: Sequence[CountryChannels]
) -> str:
    """The answer to `tv_question` for the structured data."""
    home, away = short_names(match.home.name, match.away.name)
    values = {
        "match": language.text("page.versus", home=home, away=away),
        "channels": _channels(language, channels),
    }
    if match.kickoff_known:
        answer = language.text("tv.answer", date=language.date(match.kickoff, zone), **values)
    else:
        answer = language.text("tv.answer_open", **values)
    return f"{answer} {language.text('tv.note')}"


def _channels(language: Language, channels: Sequence[CountryChannels]) -> str:
    return " ".join(language.text("tv.item", country=c.name, channels=c.text) for c in channels)


def _teams(match: Match) -> str:
    return " – ".join(short_names(match.home.name, match.away.name))


def _title_date(language: Language, match: Match, zone: ZoneInfo) -> str:
    if not match.kickoff_known:
        return ""
    return language.text("page.title_date", date=language.date(match.kickoff, zone))


def moved_text(language: Language, moved_from: datetime, match: Match, zone: ZoneInfo) -> str:
    """What to say about a match that got a new date or lost its date."""
    old = language.date(moved_from, zone)
    if not match.kickoff_known:
        return language.text("page.moved_open", date=old)
    if match.phase is Phase.UPCOMING:
        new = language.date_time(match.kickoff, zone)
        return language.text("page.moved_to", date=old, date_time=new)
    return language.text("page.moved_from", date=old)


def venue_text(match: Match) -> str:
    """E.g. "Signal Iduna Park, Dortmund", "" if it is not known."""
    if match.venue is None:
        return ""
    return ", ".join(filter(None, (match.venue.name, match.venue.city)))


def article(language: Language, match: Match, league: League, zone: ZoneInfo) -> str:
    """A short text about a planned or finished match, from sentence templates.

    "" for every other match, and for one whose result is not known or was not played out.
    """

    def say(key: str, **more: str) -> str:
        return language.text(f"article.{key}", **more)

    teams = {"home": match.home.name, "away": match.away.name}
    about = {"league": language.league_name(league), "country": language.country_name(league)}
    venue = venue_text(match)
    sentences: list[str]
    if match.status is MatchStatus.SCHEDULED and match.kickoff_known:
        if is_planned_again(match):
            return ""
        date_time = language.date_time(match.kickoff, zone)
        sentences = [say("preview", date_time=date_time, **teams, **about)]
        if venue:
            sentences.append(say("venue", venue=venue))
        return " ".join([*sentences, say("preview_follow")])
    decided = match.status is MatchStatus.FINISHED and match.score_known
    if not decided or match.score_outdated or match.awarded:
        return ""

    score = language.score(match.score)
    if match.score.home == match.score.away:
        sentences = [say("draw", score=score, **teams)]
    else:
        home_won = match.score.home > match.score.away
        winner, loser = teams.values() if home_won else reversed(teams.values())
        sentences = [say("win", winner=winner, loser=loser, score=score, **teams)]
    if match.halftime_score is not None:
        sentences.append(say("half_time", score=language.score(match.halftime_score)))
    if match.fulltime_score is not None and _after_extra_time(match):
        sentences.append(say("extra_time", score=language.score(match.fulltime_score)))
    if (shootout := shootout_score(match)) is not None:
        sentences.append(say("shootout", score=language.score(shootout)))
    if (goals := goal_texts(language, match)) and goals_match_score(match):
        sentences.append(say("goals", goals=", ".join(_goal(language, goal) for goal in goals)))
    cards = [
        say(
            "card" if event.player else "card_unknown",
            team=teams[event.side.value],
            minute=minute_text(event.minute, event.added_time),
            **({"player": event.player} if event.player else {}),
        )
        for event in match.timeline
        if event.kind in _SENT_OFF and not event.cancelled
    ]
    if cards:
        sentences.append(say("red_cards", cards=", ".join(cards)))
    if match.kickoff_known:
        sentences.append(say("occasion", date=language.date(match.kickoff, zone), **about))
    if venue:
        sentences.append(say("venue", venue=venue))
    return " ".join(sentences)


@dataclass(frozen=True)
class EventText:
    """One timeline entry in words."""

    icon: str
    label: str
    title: str
    lines: tuple[str, ...]
    cancelled: bool


def var_decision(language: Language, detail: str | None) -> str:
    """Text for a decision as the provider words it ("Goal Disallowed - offside")."""
    text = (detail or "").strip()
    for key in _VAR_DECISIONS:
        if text.lower().startswith(key):
            label = language.text(f"var.{key}")
            reason = re.sub(r"^[\s\-–:]+", "", text[len(key) :])
            if reason.lower() in _VAR_REASONS:
                reason = language.text(f"var.{reason.lower()}")
            return f"{label} ({reason})" if reason else label
    return language.text("var.other", detail=text) if text else language.text("var.check")


def event_text(language: Language, event: TimelineEvent) -> EventText:
    """Main line (usually the player) and extra lines; missing names are left out."""
    label = language.text(f"events.{event.kind.value}")
    title = event.player or ""
    lines: list[str] = []
    if event.kind is TimelineKind.GOAL and event.assist:
        lines.append(language.text("events.assist", player=event.assist))
    elif event.kind is TimelineKind.PENALTY_GOAL:
        lines.append(language.text("events.penalty"))
    elif event.kind is TimelineKind.OWN_GOAL:
        lines.append(language.text("events.own_goal"))
    elif event.kind is TimelineKind.SUBSTITUTION:
        title = f"▲ {event.player}" if event.player else ""
        if event.player_off:
            lines.append(f"▼ {event.player_off}")
    elif event.kind is TimelineKind.VAR:
        title = var_decision(language, event.detail)
        if event.player:
            lines.append(event.player)
    if not title:
        titled_by_line = event.kind in (TimelineKind.PENALTY_GOAL, TimelineKind.OWN_GOAL)
        title = lines.pop(0) if titled_by_line else label
    if event.cancelled:
        lines.append(language.text("events.cancelled"))
    return EventText(event.kind.value, label, title, tuple(lines), event.cancelled)


@dataclass(frozen=True)
class GoalText:
    """One goal that counts, with the score after it."""

    side: Side
    minute: str
    score: str
    """Empty while the known goals do not add up to the score of the match."""
    scorer: str
    """"" if not known."""
    kind: TimelineKind
    note: str
    """What a penalty or an own goal is called in the list of goals."""


def goal_texts(language: Language, match: Match) -> list[GoalText]:
    """The goals that count, in order, with the running score."""
    notes = {
        TimelineKind.PENALTY_GOAL: language.text("events.penalty"),
        TimelineKind.OWN_GOAL: language.text("events.own_goal"),
    }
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
                score=language.score(score) if consistent else "",
                scorer=event.player or "",
                kind=event.kind,
                note=notes.get(event.kind, ""),
            )
        )
    return goals


def _goal(language: Language, goal: GoalText) -> str:
    """A goal within a sentence: "1:0 A. Muster (12', Elfmeter)"."""
    minute = goal.minute
    if goal.note:
        minute += ", " + language.text(f"article.{goal.kind.value}")
    if not goal.scorer:
        return language.text("article.goal_unknown", score=goal.score, minute=minute)
    return language.text("article.goal", score=goal.score, player=goal.scorer, minute=minute)
