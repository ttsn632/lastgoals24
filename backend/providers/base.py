"""The interface every data source implements."""

from __future__ import annotations

from abc import ABC, abstractmethod

from backend.models import Match


class ProviderError(RuntimeError):
    """The data source failed; the poller keeps the last good state and retries."""


class MatchProvider(ABC):
    """A source of match snapshots (mock data, API-Football, later Sportmonks...)."""

    name: str = "provider"

    @abstractmethod
    async def fetch_matches(self) -> list[Match]:
        """Return the full current state of all followed matches of the day.

        Raises:
            ProviderError: if the data could not be fetched.
        """

    async def aclose(self) -> None:  # noqa: B027 - optional hook, empty by design
        """Release resources (HTTP clients etc.). Default: nothing to do."""
