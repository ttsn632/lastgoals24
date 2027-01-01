"""German wording around the TV channels, all in one place so that it can be translated.

Used by the box "Wo läuft das Spiel?" of the match pages and of the "Spielstatistik" dialog
(the server sends it these texts, see `TvGuide`) and for the title, description and structured
data of the match pages. The names of channels are data, see `backend/tv_rights.py`.
"""

from __future__ import annotations

from collections.abc import Iterable

BOX_TITLE = "Wo läuft das Spiel?"
ALL_COUNTRIES = "Alle Länder"
NO_CHANNEL = "Kein Sender bekannt"
NOTE = "TV-Rechte je Wettbewerb und Land. Nicht jeder Sender zeigt jedes Spiel."

FREE_TV_LABELS = {
    "all": "Free-TV",
    "some": "teils Free-TV",
    "final": "Finale im Free-TV",
}

COUNTRY_NAMES: dict[str, str] = {
    # Where most visitors are.
    "DE": "Deutschland",
    "AT": "Österreich",
    "CH": "Schweiz",
    "TR": "Türkei",
    # Everyone else by name.
    "AL": "Albanien",
    "AR": "Argentinien",
    "AU": "Australien",
    "BE": "Belgien",
    "BA": "Bosnien und Herzegowina",
    "BR": "Brasilien",
    "DK": "Dänemark",
    "FR": "Frankreich",
    "GR": "Griechenland",
    "GB": "Großbritannien",
    "IN": "Indien",
    "IE": "Irland",
    "IT": "Italien",
    "JP": "Japan",
    "CA": "Kanada",
    "XK": "Kosovo",
    "HR": "Kroatien",
    "MX": "Mexiko",
    "NL": "Niederlande",
    "NO": "Norwegen",
    "PL": "Polen",
    "PT": "Portugal",
    "SA": "Saudi-Arabien / MENA",
    "SE": "Schweden",
    "RS": "Serbien",
    "ES": "Spanien",
    "CZ": "Tschechien",
    "US": "USA",
}
"""Every country of the table, in the order of the box."""


def question(teams: str, date: str, *, today: bool, finished: bool) -> str:
    """The question the box answers, e.g. "Wer zeigt Bayern – Liverpool am 18.09.2026?".

    Args:
        teams: Both names, e.g. "Bayern – Liverpool".
        date: Day of the match, "" while it is open.
    """
    when = f" heute ({date})" if date and today else f" am {date}" if date else ""
    return f"Wer hat {teams}{when} gezeigt?" if finished else f"Wer zeigt {teams}{when}?"


def page_title(teams: str, date: str) -> str:
    """Title of the page before the match; `date` is "" while it is open."""
    return f"{teams}: Wer zeigt es? TV & Livestream{f' ({date})' if date else ''}"


def page_description(
    teams: str, league: str, kickoff: str, channels: Iterable[tuple[str, str]]
) -> str:
    """Description of the page before the match.

    Args:
        kickoff: Day and time, "" while they are open.
        channels: Country and its channels, the most important first.
    """
    when = f" am {kickoff}" if kickoff else ""
    return f"Wer zeigt {teams} ({league}){when} live im TV und Stream? {_list(channels)}"


def faq(
    home: str, away: str, date: str, channels: Iterable[tuple[str, str]], *, finished: bool
) -> tuple[str, str]:
    """Question and answer for the structured data of the page."""
    when = f" am {date}" if date else ""
    verb = "lief" if finished else "läuft"
    return (
        f"Wo {verb} {home} gegen {away}?",
        f"{home} gegen {away}{when} im TV und Livestream: {_list(channels)} {NOTE}",
    )


def _list(channels: Iterable[tuple[str, str]]) -> str:
    return " ".join(f"{country}: {text}." for country, text in channels)
