"""HTML of the pages: complete on the server, scripts only keep a live match page current."""

from __future__ import annotations

import colorsys
import json
import re
from collections.abc import Mapping
from dataclasses import dataclass, replace
from datetime import datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from jinja2 import Environment, FileSystemLoader, StrictUndefined
from markupsafe import Markup

from backend.config import Settings
from backend.languages import Language, Languages
from backend.models import Match, MatchStatus, Phase, Score, Side, Team, TimelineEvent, TimelineKind
from backend.pages import texts
from backend.pages.archive import ArchivedMatch, PageLink
from backend.pages.lifecycle import has_score, is_planned_again
from backend.pages.links import PathOf, alternates, language_menu, match_path, start_path
from backend.pages.start import render_start_page
from backend.providers.api_football import is_allowed_logo_url
from backend.security import content_security_policy
from backend.static_files import add_version, asset_version
from backend.tv_rights import CountryChannels, TvRights

_TEMPLATES = Path(__file__).parent / "templates"
_SHOOTOUT = (TimelineKind.SHOOTOUT_SCORED, TimelineKind.SHOOTOUT_MISSED)
NO_SCORE = "–:–"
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
    """Turns archive entries into pages.

    Args:
        tv: The TV channels by language.
    """

    def __init__(
        self, settings: Settings, languages: Languages, tv: Mapping[str, TvRights]
    ) -> None:
        self._languages = languages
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
        language: Language,
        entry: ArchivedMatch,
        now: datetime,
        *,
        current: bool,
        report: str | None,
        others: list[PageLink],
        country: str,
    ) -> Page:
        """The page of a match.

        Args:
            current: The match is in the live data right now.
            report: What Claude wrote about the match in this language, if it did.
            others: Pages to link to, of the same league and day (in the zone of the language).
            country: Where the visitor is, for the TV channels.
        """
        match, league = entry.match, entry.league
        if (
            entry.moved_from
            and match.kickoff_known
            and language.date(entry.moved_from, self._zone)
            == language.date(match.kickoff, self._zone)
        ):
            entry = replace(entry, moved_from=None)
        path_of = match_path(entry.slug)
        url = self._site_url + path_of(language)
        day = match.kickoff.astimezone(self._zone).date()
        # Title, description and structured data are the same for every visitor.
        tv = self._tv[language.code]
        channels = tv.channels(day, league.api_football_id, match)
        if channels and texts.is_ahead(match, now):
            title = texts.tv_title(language, match, self._zone)
            description = texts.tv_description(language, match, league, self._zone, channels)
        else:
            title = texts.page_title(language, match, self._zone)
            description = texts.page_description(
                language, match, league, self._zone, current=current
            )
        question = texts.tv_question(language, match, self._zone, now)
        style = _style(match, league.color)
        moved = (
            texts.moved_text(language, entry.moved_from, match, self._zone)
            if entry.moved_from
            and match.status is not MatchStatus.CANCELLED
            and not (match.status is MatchStatus.POSTPONED and match.kickoff_known)
            else ""
        )
        if match.status is not MatchStatus.FINISHED or match.score_outdated:
            report = None
        return self._page(
            "match.html",
            style,
            language,
            path_of,
            alternates=alternates(self._languages, self._site_url, path_of),
            title=title,
            description=description,
            url=url,
            image=f"{self._site_url}/apple-touch-icon.png",
            indexable=entry.indexable,
            structured_data=self._structured_data(language, entry, url, description),
            faq=self._faq(language, match, question, channels),
            match_id=match.id,
            follow=current and match.phase is not Phase.FINISHED,
            phase=match.phase.value,
            league=language.league_name(league),
            league_logo=self._logo(league.logo, self._league_logos),
            country=language.country_name(league),
            home=self._team(match.home),
            away=self._team(match.away),
            red_cards=match.red_cards,
            score=language.score(match.score) if has_score(match) else NO_SCORE,
            status=texts.status_text(language, match, now, current=current),
            halftime=language.score(match.halftime_score)
            if match.halftime_score and has_score(match)
            else "",
            kickoff=language.date_time(match.kickoff, self._zone),
            kickoff_iso=match.kickoff.astimezone(self._zone).isoformat(),
            kickoff_known=match.kickoff_known,
            postponed=match.status is MatchStatus.POSTPONED and not is_planned_again(match),
            cancelled=match.status is MatchStatus.CANCELLED,
            upcoming=match.phase is Phase.UPCOMING and not is_planned_again(match),
            moved=moved,
            tv=tv.box(country, channels),
            tv_question=question,
            venue=texts.venue_text(match),
            goals=texts.goal_texts(language, match),
            report=report,
            article="" if report else texts.article(language, match, league, self._zone),
            timeline=_timeline_rows(language, match),
            timeline_empty=language.text("page.no_events")
            if match.phase is Phase.LIVE and not match.events_missing
            else language.text("page.events_missing"),
            others=[
                replace(other, score=_in_language(language, other.score) or NO_SCORE)
                for other in others
            ],
            day=language.date(match.kickoff, self._zone),
        )

    def start_page(self, language: Language) -> Page:
        """The live list. Its data come from the API, so only the frame is made here."""
        html = render_start_page(
            (self._frontend_dir / "index.html").read_text(encoding="utf-8"),
            self._languages,
            language,
            site_url=self._site_url,
            tv_season=self._tv[language.code].season,
        )
        return self._versioned(html, "")

    def not_found(self, language: Language) -> Page:
        return self._page("not_found.html", "", language, start_path)

    def _page(
        self, template: str, style: str, language: Language, path_of: PathOf, **values: Any
    ) -> Page:
        """
        Args:
            path_of: Where the language menu leads to.
        """
        html = self._templates.get_template(template).render(
            t=language.text,
            language=language,
            menu=language_menu(self._languages, language, path_of),
            site=texts.SITE_NAME,
            style=Markup(style),
            year=datetime.now(self._zone).year,
            tv_season=self._tv[language.code].season,
            **values,
        )
        return self._versioned(html, style)

    def _versioned(self, html: str, style: str) -> Page:
        return Page(
            html=add_version(html, ".html", asset_version(self._frontend_dir)),
            csp=content_security_policy(allow_team_logos=self._any_logos, inline_style=style),
        )

    def _logo(self, url: str | None, enabled: bool) -> str | None:
        """The settings of today decide, whatever was allowed when the match was stored."""
        return url if enabled and is_allowed_logo_url(url) else None

    def _team(self, team: Team) -> TeamView:
        return TeamView(team.name, self._logo(team.logo, self._team_logos), _initials(team.name))

    def _structured_data(
        self, language: Language, entry: ArchivedMatch, url: str, description: str
    ) -> Markup:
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
            "superEvent": {"@type": "SportsEvent", "name": language.league_name(entry.league)},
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
        self,
        language: Language,
        match: Match,
        question: str,
        channels: tuple[CountryChannels, ...],
    ) -> Markup | None:
        """schema.org `FAQPage`: who shows the match. None without a known channel."""
        if not channels:
            return None
        answer = texts.tv_answer(language, match, self._zone, channels)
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


def _timeline_rows(language: Language, match: Match) -> list[TimelineRow]:
    """The timeline with its headings; the kicks of a shootout side by side at the end."""
    rows: list[TimelineRow] = []
    second_half = False
    for event in match.timeline:
        if event.kind in _SHOOTOUT:
            continue
        if not second_half and event.minute > 45:
            second_half = True
            rows.append(TimelineRow(heading=language.text("events.second_half")))
        text = texts.event_text(language, event)
        rows.append(
            TimelineRow(
                middle=texts.minute_text(event.minute, event.added_time),
                home=text if event.side is Side.HOME else None,
                away=text if event.side is Side.AWAY else None,
            )
        )
    home, away = (_kicks(language, match.timeline, side) for side in Side)
    if home or away:
        rows.append(TimelineRow(heading=language.text("events.shootout")))
    for index in range(max(len(home), len(away))):
        rows.append(
            TimelineRow(
                middle=f"{index + 1}.",
                home=home[index] if index < len(home) else None,
                away=away[index] if index < len(away) else None,
            )
        )
    return rows


def _kicks(
    language: Language, timeline: tuple[TimelineEvent, ...], side: Side
) -> list[texts.EventText]:
    kicks = [event for event in timeline if event.kind in _SHOOTOUT and event.side is side]
    return [texts.event_text(language, kick) for kick in kicks]


def _in_language(language: Language, score: str) -> str:
    """A score as the archive has it ("2:1" or ""), in the format of the language."""
    home, _, away = score.partition(":")
    return language.score(Score(home=int(home), away=int(away))) if away else ""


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
