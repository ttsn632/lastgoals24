"""HTML of the match pages: complete on the server, scripts only keep a live page current."""

from __future__ import annotations

import colorsys
import json
import re
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from jinja2 import Environment, FileSystemLoader, StrictUndefined
from markupsafe import Markup

from backend import tv_texts
from backend.config import Settings
from backend.models import Match, MatchStatus, Phase, Side, Team, TimelineEvent, TimelineKind
from backend.pages import texts
from backend.pages.archive import ArchivedMatch, PageLink
from backend.pages.lifecycle import has_score, is_planned_again
from backend.providers.api_football import is_allowed_logo_url
from backend.security import content_security_policy
from backend.static_files import add_version, asset_version
from backend.tv_rights import CountryChannels, TvRights

_TEMPLATES = Path(__file__).parent / "templates"
_SHOOTOUT = (TimelineKind.SHOOTOUT_SCORED, TimelineKind.SHOOTOUT_MISSED)
_HEX_COLOR = re.compile(r"#[0-9a-fA-F]{6}")
_NAME_NOISE = frozenset(
    (
        "FC",
        "SC",
        "AC",
        "AS",
        "SV",
        "VfB",
        "VfL",
        "RC",
        "SSC",
        "OGC",
        "AFC",
        "AJ",
        "TSG",
        "FSV",
        "SpVgg",
        "LOSC",
        "CP",
    )
)


@dataclass(frozen=True)
class Page:
    """A rendered page and the policy it needs."""

    html: str
    csp: str


@dataclass(frozen=True)
class TeamView:
    name: str
    logo: str | None
    initials: str


@dataclass(frozen=True)
class TimelineRow:
    """One line of the timeline: a heading, or an entry on one or both sides."""

    middle: str = ""
    heading: str = ""
    home: texts.EventText | None = None
    away: texts.EventText | None = None


class Renderer:
    """Turns archive entries into pages."""

    def __init__(self, settings: Settings, tv: TvRights) -> None:
        self._tv = tv
        self._site_url = settings.site_url_base()
        self._zone = ZoneInfo(settings.timezone)
        self._team_logos = settings.show_team_logos
        self._league_logos = settings.show_league_logos
        self._any_logos = settings.hotlinks_provider_images()
        self._frontend_dir = settings.frontend_dir
        self._templates = Environment(
            loader=FileSystemLoader(_TEMPLATES),
            autoescape=True,
            undefined=StrictUndefined,
            trim_blocks=True,
            lstrip_blocks=True,
        )

    def match_page(
        self,
        entry: ArchivedMatch,
        now: datetime,
        *,
        current: bool,
        others: list[PageLink],
        country: str,
    ) -> Page:
        """The page of a match.

        Args:
            current: The match is in the live data right now.
            others: Pages to link to, of the same league and day.
            country: Where the visitor is, for the TV channels.
        """
        match, league = entry.match, entry.league
        url = f"{self._site_url}/spiel/{entry.slug}"
        day = match.kickoff.astimezone(self._zone).date()
        # Title, description and structured data are the same for every visitor.
        channels = self._tv.channels(day, league.api_football_id, match)
        if channels and texts.is_ahead(match, now):
            title = texts.tv_title(match, self._zone)
            description = texts.tv_description(match, league, self._zone, channels)
        else:
            title = texts.page_title(match, self._zone)
            description = texts.page_description(match, league, self._zone, current=current)
        question = texts.tv_question(match, self._zone, now)
        style = _style(match, league.color)
        moved = (
            texts.moved_text(entry.moved_from, match, self._zone)
            if entry.moved_from
            and match.status is not MatchStatus.CANCELLED
            and not (match.status is MatchStatus.POSTPONED and match.kickoff_known)
            else ""
        )
        return self._page(
            "match.html",
            style,
            title=title,
            description=description,
            url=url,
            image=f"{self._site_url}/apple-touch-icon.png",
            indexable=entry.indexable,
            structured_data=self._structured_data(entry, url, description),
            faq=self._faq(question, match, channels),
            match_id=match.id,
            follow=current and match.phase is not Phase.FINISHED,
            phase=match.phase.value,
            league=league,
            league_logo=self._logo(league.logo, self._league_logos),
            country=texts.country_label(league),
            home=self._team(match.home),
            away=self._team(match.away),
            red_cards=match.red_cards,
            score=texts.score_text(match.score) if has_score(match) else "–:–",
            status=texts.status_text(match, now, current=current),
            halftime=texts.score_text(match.halftime_score)
            if match.halftime_score and has_score(match)
            else "",
            kickoff=texts.long_date(match.kickoff, self._zone),
            kickoff_iso=match.kickoff.astimezone(self._zone).isoformat(),
            kickoff_known=match.kickoff_known,
            postponed=match.status is MatchStatus.POSTPONED and not is_planned_again(match),
            cancelled=match.status is MatchStatus.CANCELLED,
            upcoming=match.phase is Phase.UPCOMING and not is_planned_again(match),
            moved=moved,
            tv=self._tv.box(country, channels),
            tv_texts=tv_texts,
            tv_question=question,
            venue=", ".join(filter(None, (match.venue.name, match.venue.city)))
            if match.venue
            else "",
            goals=texts.goal_texts(match),
            report=entry.report
            if match.status is MatchStatus.FINISHED and not match.score_outdated
            else None,
            timeline=_timeline_rows(match),
            timeline_empty="Noch keine Ereignisse."
            if match.phase is Phase.LIVE and not match.events_missing
            else "Keine Ereignisdaten verfügbar.",
            others=others,
            day=texts.short_date(match.kickoff, self._zone),
        )

    def not_found(self) -> Page:
        return self._page("not_found.html", "")

    def _page(self, template: str, style: str, **values: Any) -> Page:
        html = self._templates.get_template(template).render(
            style=Markup(style),
            year=datetime.now(self._zone).year,
            tv_season=self._tv.season,
            **values,
        )
        return Page(
            html=add_version(html, ".html", asset_version(self._frontend_dir)),
            csp=content_security_policy(allow_team_logos=self._any_logos, inline_style=style),
        )

    def _logo(self, url: str | None, enabled: bool) -> str | None:
        """The settings of today decide, whatever was allowed when the match was stored."""
        return url if enabled and is_allowed_logo_url(url) else None

    def _team(self, team: Team) -> TeamView:
        return TeamView(team.name, self._logo(team.logo, self._team_logos), _initials(team.name))

    def _structured_data(self, entry: ArchivedMatch, url: str, description: str) -> Markup:
        """schema.org `SportsEvent`. There is no status for "running" or "finished"."""
        match = entry.match
        status = "EventScheduled"
        if match.status is MatchStatus.POSTPONED:
            status = "EventPostponed"
        elif match.status is MatchStatus.CANCELLED:
            status = "EventCancelled"
        elif entry.moved_from:
            status = "EventRescheduled" if match.kickoff_known else "EventPostponed"
        data: dict[str, Any] = {
            "@context": "https://schema.org",
            "@type": "SportsEvent",
            "name": f"{match.home.name} – {match.away.name}",
            "description": description,
            "url": url,
            "sport": "Soccer",
            "eventStatus": f"https://schema.org/{status}",
            "homeTeam": {"@type": "SportsTeam", "name": match.home.name},
            "awayTeam": {"@type": "SportsTeam", "name": match.away.name},
            "superEvent": {"@type": "SportsEvent", "name": entry.league.name},
        }
        if match.kickoff_known:
            data["startDate"] = match.kickoff.astimezone(self._zone).isoformat()
        if status == "EventRescheduled" and entry.moved_from:
            data["previousStartDate"] = entry.moved_from.astimezone(self._zone).isoformat()
        if match.venue:
            place: dict[str, Any] = {"@type": "Place", "name": match.venue.name}
            if match.venue.city:
                place["address"] = match.venue.city
            data["location"] = place
        return _json_ld(data)

    def _faq(
        self, question: str, match: Match, channels: tuple[CountryChannels, ...]
    ) -> Markup | None:
        """schema.org `FAQPage`: who shows the match. None without a known channel."""
        if not channels:
            return None
        answer = texts.tv_answer(match, self._zone, channels)
        return _json_ld(
            {
                "@context": "https://schema.org",
                "@type": "FAQPage",
                "mainEntity": [
                    {
                        "@type": "Question",
                        "name": question,
                        "acceptedAnswer": {"@type": "Answer", "text": answer},
                    }
                ],
            }
        )


def _json_ld(data: dict[str, Any]) -> Markup:
    """Content of a script element; "<" would end it early."""
    return Markup(json.dumps(data, ensure_ascii=False).replace("<", "\\u003c"))


def _timeline_rows(match: Match) -> list[TimelineRow]:
    """The timeline with its headings; the kicks of a shootout side by side at the end."""
    rows: list[TimelineRow] = []
    second_half = False
    for event in match.timeline:
        if event.kind in _SHOOTOUT:
            continue
        if not second_half and event.minute > 45:
            second_half = True
            rows.append(TimelineRow(heading="2. Halbzeit"))
        text = texts.event_text(event)
        rows.append(
            TimelineRow(
                middle=texts.minute_text(event.minute, event.added_time),
                home=text if event.side is Side.HOME else None,
                away=text if event.side is Side.AWAY else None,
            )
        )
    home, away = (_kicks(match.timeline, side) for side in Side)
    if home or away:
        rows.append(TimelineRow(heading="Elfmeterschießen"))
    for index in range(max(len(home), len(away))):
        rows.append(
            TimelineRow(
                middle=f"{index + 1}.",
                home=home[index] if index < len(home) else None,
                away=away[index] if index < len(away) else None,
            )
        )
    return rows


def _kicks(timeline: tuple[TimelineEvent, ...], side: Side) -> list[texts.EventText]:
    return [texts.event_text(e) for e in timeline if e.kind in _SHOOTOUT and e.side is side]


def _style(match: Match, league_color: str) -> str:
    """The colours of this page as CSS variables; the policy forbids style attributes."""
    colors = {"--league": league_color if _HEX_COLOR.fullmatch(league_color) else "#555555"}
    for side, team in (("home", match.home), ("away", match.away)):
        color = _team_color(team)
        colors[f"--club-{side}"] = color
        colors[f"--club-{side}-text"] = _readable_on(color)
    return ".match-page{" + ";".join(f"{name}:{color}" for name, color in colors.items()) + "}"


def _team_color(team: Team) -> str:
    """The club colour, or a stable one made from the name, like in the live list."""
    if team.color and _HEX_COLOR.fullmatch(team.color):
        return team.color.lower()
    hue = 0
    for char in team.name:
        hue = (hue * 31 + ord(char)) & 0xFFFFFFFF
    red, green, blue = colorsys.hls_to_rgb((hue % 360) / 360, 0.42, 0.55)
    return f"#{round(red * 255):02x}{round(green * 255):02x}{round(blue * 255):02x}"


def _readable_on(color: str) -> str:
    """Black or white, whichever reads better (WCAG relative luminance)."""
    channels = [int(color[i : i + 2], 16) / 255 for i in (1, 3, 5)]
    red, green, blue = (
        c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in channels
    )
    return "#111827" if 0.2126 * red + 0.7152 * green + 0.0722 * blue > 0.4 else "#ffffff"


def _initials(name: str) -> str:
    """Up to three letters for a team without a crest, like in the live list."""
    words = [
        word
        for word in re.sub(r"[^\w ]|_", " ", name).split()
        if not word.isdigit() and word not in _NAME_NOISE
    ]
    if not words:
        return re.sub(r"[\W\d_]", "", name)[:3].upper()
    return (words[0][:3] if len(words) == 1 else "".join(word[0] for word in words[:3])).upper()
