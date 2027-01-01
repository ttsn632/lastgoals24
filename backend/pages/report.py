"""Claude writes a short report about a finished match, from its events only.

The instructions are in the language of the report (`report.prompt` in its language file).
"""

from __future__ import annotations

import logging

import anthropic

from backend.config import Settings
from backend.languages import Language
from backend.pages.report_facts import problem_with

logger = logging.getLogger(__name__)


class ReportUnavailable(RuntimeError):
    """Claude cannot be reached or does not accept the request; try again later."""


class ReportWriter:
    """Created only when `ANTHROPIC_API_KEY` is set, and never in mock mode."""

    def __init__(self, settings: Settings, client: anthropic.AsyncAnthropic | None = None) -> None:
        self._client = client or anthropic.AsyncAnthropic(
            api_key=settings.anthropic_api_key.get_secret_value().strip(),
            timeout=60,
            max_retries=1,
        )
        self._model = settings.anthropic_model_report

    async def aclose(self) -> None:
        await self._client.close()

    async def write(self, language: Language, facts: str) -> str | None:
        """A report in a language, or None if what came back must not be published.

        Raises:
            ReportUnavailable: if there was no answer at all.
        """
        try:
            response = await self._client.messages.create(
                model=self._model,
                max_tokens=4000,
                system=language.text("report.prompt"),
                output_config={"effort": "medium"},
                messages=[{"role": "user", "content": f"<match_data>\n{facts}\n</match_data>"}],
            )
        except anthropic.APIStatusError as error:
            raise ReportUnavailable(f"HTTP {error.status_code} ({error.request_id})") from error
        except anthropic.APIError as error:
            raise ReportUnavailable(type(error).__name__) from error
        text = " ".join(
            " ".join(block.text for block in response.content if block.type == "text").split()
        )
        if response.stop_reason != "end_turn":
            logger.warning("Report (%s) stopped with %s", language.code, response.stop_reason)
            return None
        if problem := problem_with(language, text, facts):
            logger.warning("Report (%s) not used: %s", language.code, problem)
            return None
        return text
