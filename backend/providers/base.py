"""The interface every data source implements."""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Mapping
from datetime import date

from backend.leagues import TOP_LEAGUES_BY_KEY, League
from backend.match_facts import MatchFacts
from backend.models import Match


class ProviderError(RuntimeError):
    """The data source failed; the poller keeps the last good state and retries."""


class MatchProvider(ABC):
    """A source of match snapshots (mock data, API-Football, later Sportmonks...)."""

    name: str = "provider"

    @abstractmethod
    async def fetch_matches(self) -> list[Match]:
        """Return the full current state of all matches of the day.

        Raises:
            ProviderError: if the data could not be fetched.
        """

    async def load_events(self, match_id: str) -> Match | None:
        """Fetch the events of one match that came without any.

        Returns the match including its events, or None when there is nothing to
        load. Default: None, the snapshots already carry every event.

        Raises:
            ProviderError: if the data could not be fetched.
        """
        return None

    async def fetch_day(self, day: date) -> list[Match]:
        """All matches of a calendar day, for match pages, bet slips and the date bar.

        Default: none.

        Raises:
            ProviderError: if the data could not be fetched.
        """
        return []

    async def fetch_by_ids(self, match_ids: list[str]) -> list[Match]:
        """Current state of single matches, whatever day they are on. Default: none.

        Raises:
            ProviderError: if the data could not be fetched.
        """
        return []

    async def fetch_facts(self, match_ids: list[str]) -> list[tuple[Match, MatchFacts]]:
        """Finished matches with their events and statistics, for bets on them.

        Matches that are not finished or not known are left out. Default: none.

        Raises:
            ProviderError: if the data could not be fetched.
        """
        return []

    def leagues(self) -> Mapping[str, League]:
        """Every league the matches returned so far may refer to, by key.

        Providers that create leagues from their data (see `LeagueRegistry`)
        override this. Default: the top leagues only.
        """
        return TOP_LEAGUES_BY_KEY

    async def aclose(self) -> None:  # noqa: B027 - optional hook, empty by design
        """Release resources (HTTP clients etc.). Default: nothing to do."""
