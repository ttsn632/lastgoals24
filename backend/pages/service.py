"""Keeps the match pages up to date and answers requests for them and the start pages.

The poller hands over every match that changed. Background tasks add the rest:

* maintenance: the fixtures of the coming days for the leagues with a preview (see
  `lifecycle.has_preview`), and single matches that need another look (see
  `lifecycle.next_check`). At most one request for up to 20 matches
  per round, plus one or two per previewed day every 12 hours (the fixtures, and matches
  no longer among them), so a small part of the daily quota.
* reports, one task per language, so that none waits for another; only with an Anthropic key
  and never about simulated matches.

A problem in here is logged and never touches the live scores.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import sqlite3
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime, timedelta
from typing import TYPE_CHECKING
from zoneinfo import ZoneInfo

from backend.config import Settings
from backend.languages import DEFAULT_CODE, Language, load_languages
from backend.models import Match, Phase, TimelineEvent
from backend.pages import sitemap
from backend.pages.archive import Archive
from backend.pages.lifecycle import has_preview
from backend.pages.render import Page, Renderer
from backend.pages.report_facts import facts_for
from backend.providers import MockProvider
from backend.providers.base import MatchProvider, ProviderError
from backend.store import MatchStore
from backend.tv_rights import DEFAULT_COUNTRY, TvRights, current_tv_rights

if TYPE_CHECKING:
    from backend.pages.report import ReportWriter

logger = logging.getLogger(__name__)

SYNC_SECONDS = 120
MATCHES_PER_REQUEST = 20
LIVE_RECHECK = timedelta(minutes=30)

PREVIEW_DAYS = 14
PREVIEW_REFRESH = timedelta(hours=12)

REPORT_SECONDS = 30
REPORT_RETRY_SECONDS = 600
"""After Claude could not be reached."""
REPORT_DELAY = timedelta(minutes=10)
"""Right after the final whistle the provider still corrects scorers and minutes."""

SITEMAP_CACHE = timedelta(minutes=10)


@dataclass(frozen=True)
class Moved:
    """The page has another address."""

    slug: str


class MatchPages:
    """The match pages of one app."""

    def __init__(
        self,
        settings: Settings,
        provider: MatchProvider,
        store: MatchStore,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        writer: ReportWriter | None = None,
        tv: Mapping[str, TvRights] | None = None,
    ) -> None:
        self._provider = provider
        self._store = store
        self._clock = clock
        self._zone = ZoneInfo(settings.timezone)
        self._site_url = settings.site_url_base()
        self._german_report_limit = settings.report_daily_limit
        self._other_report_limit = settings.report_daily_limit_other_languages
        self.languages = load_languages(settings.frontend_dir / "i18n")
        self._tv = tv or {code: current_tv_rights(lang) for code, lang in self.languages.items()}
        self._german_tv = self._tv[DEFAULT_CODE]
        """Which leagues have channels is the same in every language."""
        # Invented matches must neither be found by search engines nor mix with real ones.
        simulated = isinstance(provider, MockProvider)
        self.archive = Archive(
            ":memory:" if simulated else settings.seo_db_path,
            settings.timezone,
            self._german_tv,
            self.languages,
            simulated=simulated,
        )
        self._renderer = Renderer(settings, self.languages, self._tv)
        self._previews: dict[date, datetime] = {}
        """Day -> when its fixtures were loaded."""
        self._sitemap: tuple[datetime, str] | None = None
        self._tasks: list[asyncio.Task[None]] = []
        self._writer = writer
        has_key = bool(settings.anthropic_api_key.get_secret_value().strip())
        if writer is None and has_key and not simulated:
            # Imported here, so that the site alone does not need it (memory).
            from backend.pages.report import ReportWriter

            self._writer = ReportWriter(settings)

    def start(self) -> None:
        self._tasks.append(asyncio.create_task(self._maintain()))
        if self._writer is not None:
            self._tasks += [
                asyncio.create_task(self._write_reports(language))
                for language in self.languages.values()
            ]

    async def aclose(self) -> None:
        for task in self._tasks:
            task.cancel()
        for task in self._tasks:
            with contextlib.suppress(asyncio.CancelledError):
                await task
        if self._writer is not None:
            await self._writer.aclose()
        self.archive.close()

    def record(self, matches: Iterable[Match]) -> None:
        """Store matches the live data brought."""
        try:
            self.archive.save(matches, self._store.leagues, self._clock())
        except (sqlite3.Error, OSError) as error:
            logger.error("Matches not archived: %s", error)

    # --- Requests -----------------------------------------------------------------

    def start_page(self, language: Language) -> Page:
        return self._renderer.start_page(language)

    def page(
        self, language: Language, address: str, country: str = DEFAULT_COUNTRY
    ) -> Page | Moved | None:
        """The page for an address; `Moved` for a former address or a match id.

        `country` decides which TV channels the page names first.
        """
        entry = self.archive.find(address)
        if entry is None:
            return None
        if entry.slug != address:
            return Moved(entry.slug)
        live = self._store.matches.get(entry.match.id)
        if live is not None and live.phase is Phase.LIVE:
            running = live.model_dump(include={"status", "minute", "added_time"})
            entry = replace(entry, match=entry.match.model_copy(update=running))
        return self._renderer.match_page(
            language,
            entry,
            self._clock(),
            current=live is not None,
            report=self.archive.report(entry.match.id, language.code),
            others=self.archive.same_day(entry, language.zone(self._zone)),
            country=country,
        )

    def timeline(self, match_id: str) -> tuple[TimelineEvent, ...] | None:
        """The stored events of a match, None if it has no page."""
        try:
            entry = self.archive.find(match_id)
        except (sqlite3.Error, OSError) as error:
            logger.error("Events of %s not read: %s", match_id, error)
            return None
        return entry.match.timeline if entry is not None else None

    def with_page(self, match_ids: Iterable[str]) -> set[str]:
        """Those of the matches that have a page."""
        try:
            return self.archive.known(match_ids)
        except (sqlite3.Error, OSError) as error:
            logger.error("Match pages not looked up: %s", error)
            return set()

    def not_found(self, language: Language) -> Page:
        return self._renderer.not_found(language)

    def robots_txt(self) -> str:
        return sitemap.robots_txt(self._site_url)

    def sitemap_index(self) -> str:
        """Made at most every 10 minutes, as it looks at every day there is."""
        now = self._clock()
        if self._sitemap is None or now - self._sitemap[0] >= SITEMAP_CACHE:
            index = sitemap.sitemap_index(
                self._site_url, self.languages, self.archive.listed_days()
            )
            self._sitemap = (now, index)
        return self._sitemap[1]

    def start_sitemap(self) -> str:
        return sitemap.start_sitemap(self._site_url, self.languages)

    def day_sitemap(self, language: Language, day: str) -> str | None:
        """The listed pages of a day (YYYY-MM-DD) in a language, None without any."""
        pages = self.archive.listed_pages(day)
        return sitemap.day_sitemap(self._site_url, language, pages) if pages else None

    # --- Maintenance --------------------------------------------------------------

    async def _maintain(self) -> None:
        while True:
            try:
                await self.sync_once()
            except ProviderError as error:
                logger.warning("Match pages not updated: %s", error)
            except Exception:
                logger.exception("Unexpected error while updating the match pages")
            await asyncio.sleep(SYNC_SECONDS)

    async def sync_once(self) -> None:
        """One round of maintenance.

        Raises:
            ProviderError: if the provider failed; the next round tries again.
        """
        self.archive.hide_stale(self._clock())
        await self._recheck()
        await self._load_previews()

    async def _recheck(self) -> None:
        now = self._clock()
        due = self.archive.due(now, limit=10 * MATCHES_PER_REQUEST)
        followed = [i for i in due if self._is_followed(i)]
        self.archive.defer(followed, now + LIVE_RECHECK)
        await self._ask_for([i for i in due if i not in followed][:MATCHES_PER_REQUEST])

    def _is_followed(self, match_id: str) -> bool:
        """The live data will tell when this match changes."""
        match = self._store.matches.get(match_id)
        return match is not None and match.phase is not Phase.FINISHED

    async def _ask_for(self, match_ids: list[str]) -> None:
        if not match_ids:
            return
        matches = await self._provider.fetch_by_ids(match_ids)
        now = self._clock()
        self.archive.save(matches, self._provider.leagues(), now, checked=True)
        self.archive.not_found(set(match_ids) - {match.id for match in matches}, now)

    async def _load_previews(self) -> None:
        today = self._clock().astimezone(self._zone).date()
        self._previews = {day: at for day, at in self._previews.items() if day > today}
        for offset in range(1, PREVIEW_DAYS + 1):
            day = today + timedelta(days=offset)
            loaded_at = self._previews.get(day)
            if loaded_at is not None and self._clock() - loaded_at < PREVIEW_REFRESH:
                continue
            matches = await self._provider.fetch_day(day)
            leagues = self._provider.leagues()
            planned = [
                match
                for match in matches
                if (league := leagues.get(match.league))
                and has_preview(league, day, self._german_tv)
            ]
            self.archive.save(planned, leagues, self._clock())
            self._previews[day] = self._clock()
            if matches:
                # No longer on this day: ask where they went.
                listed = {match.id for match in matches}
                gone = [i for i in self.archive.scheduled_on(day) if i not in listed]
                await self._ask_for(gone[:MATCHES_PER_REQUEST])

    # --- Reports ------------------------------------------------------------------

    async def _write_reports(self, language: Language) -> None:
        while True:
            pause = REPORT_SECONDS
            try:
                while await self.write_report(language):
                    pass
            except Exception as error:
                from backend.pages.report import ReportUnavailable

                if not isinstance(error, ReportUnavailable):
                    logger.exception(
                        "Unexpected error while writing match reports (%s)", language.code
                    )
                else:
                    logger.warning(
                        "Claude is not available for match reports (%s): %s", language.code, error
                    )
                pause = REPORT_RETRY_SECONDS
            await asyncio.sleep(pause)

    async def write_report(self, language: Language) -> bool:
        """Write the next report in a language.

        False if there is nothing to do or the daily limit of the language is reached.

        Raises:
            ReportUnavailable: if Claude did not answer.
        """
        now = self._clock()
        today = now.astimezone(self._zone).date()
        german = language is self.languages.default
        limit = self._german_report_limit if german else self._other_report_limit
        if self._writer is None or self.archive.reports_on(today, language.code) >= limit:
            return False
        entry = self.archive.next_report(language.code, now - REPORT_DELAY)
        if entry is None:
            return False
        self.archive.count_report(today, language.code)
        text = await self._writer.write(language, facts_for(language, entry.match, entry.league))
        if text is None:
            self.archive.report_failed(entry.match, language.code)
        else:
            self.archive.save_report(entry.match, language.code, text, self._clock())
        return True
