"""Removes customer data from the text of a bookmaker's page before Claude reads it.

The app does the same on the phone (`app/lib/logic/slip_text.dart`); this is the second
line of defence. It knows labels ("Kundennummer: 123") and patterns (IBAN, e-mail, street,
postcode with town).
A name that stands alone on a line cannot be told from a team.
"""

from __future__ import annotations

import re

# Repeats are bounded: the text comes from outside, and matching must stay fast.
_GAP = r"[\s-]{0,3}"

_CURRENCY = r"(?:€|euro?\b|chf\b|fr\.|usd\b|\$)"
_NUMBER = (
    r"[+−-]?(?:\d{1,3}(?:[.,'’ ]\d{3})+(?:[.,]\d{2})?(?!\d)|\d+(?:[.,]\d{1,2}(?!\d)|,[-–]{1,2})?)"
)
_MONEY = rf"(?:{_CURRENCY}\s?)?{_NUMBER}(?:\s?{_CURRENCY})?"

# Each kind of label: words that say enough wherever they stand, as in
# "Max M. Kundennummer: 123", and everyday words that count only at the start of a line or
# of a part of it.
_BALANCE = rf"konto{_GAP}stand"
_BALANCE_AT_START = (
    rf"(?:bonus|wett|spiel|konto)?{_GAP}(?:guthaben|saldo)|balance|verfügbar(?:e[rs]? betrag)?"
)
_ID = rf"(?:kunden|\bkd\.?|konto|customer|account){_GAP}(?:nummer|number|nr\.?|no\.?|id)"
_ID_AT_START = r"(?:wett|spiel)?konto(?=\s*(?::|\d))"
_PERSON = rf"(?:kunden|benutzer|nutzer|user|vor|nach){_GAP}name|geburtsdatum|kontoinhaber"
_PERSON_AT_START = (
    r"benutzer|user|(?:wohn)?adresse|anschrift|wohnort|iban|(?:name|kunde|kundin)(?=\s*(?::|\d|$))"
)

_BEFORE = rf"(?:(?:mein|dein|ihr|aktuell|verfügbar|gesamt)(?:e[rsnm]?)?{_GAP})*"


def _label(anywhere: str, at_start: str) -> str:
    return rf"(?:{anywhere}|(?:^|[·•|,;/])\s*{_BEFORE}(?:{at_start}))(?![^\W\d_])"


def _label_only(anywhere: str, at_start: str) -> re.Pattern[str]:
    end = rf"\s*:?\s*(?:\(?{_CURRENCY}\)?)?\s*:?$"
    return re.compile(_label(anywhere, at_start) + end, re.IGNORECASE)


_PRIVATE_LINE = re.compile(
    _label(f"{_BALANCE}|{_ID}|{_PERSON}", f"{_BALANCE_AT_START}|{_ID_AT_START}|{_PERSON_AT_START}"),
    re.IGNORECASE,
)
_BALANCE_BEFORE_LABEL = re.compile(
    rf"(?:^|[·•|;])\s*{_MONEY}\s*{_BEFORE}(?:{_BALANCE}|{_BALANCE_AT_START})(?![^\W\d_])",
    re.IGNORECASE,
)
_BALANCE_LABEL = _label_only(_BALANCE, _BALANCE_AT_START)
_ID_LABEL = _label_only(_ID, _ID_AT_START)
_PERSON_LABEL = _label_only(_PERSON, _PERSON_AT_START)

_MONEY_LINE = re.compile(_MONEY, re.IGNORECASE)
_CURRENCY_SIGN = re.compile(_CURRENCY, re.IGNORECASE)
_ID_LINE = re.compile(r"#?(?=[a-z./-]{0,40}\d)[\w./-]+(?: [\d./-]+)*", re.IGNORECASE)
_SLIP_LABEL = re.compile(
    rf"^\D*(?:einsatz|gewinn|quote|(?:ticket|schein){_GAP}(?:nummer|nr\.?|id)?)\s*:?$",
    re.IGNORECASE,
)
_SLIP_LINE = re.compile(
    r"^(?:ticket|wettschein|schein-|einsatz|gesamtquote|quote|tipp\b|kombi)", re.IGNORECASE
)
_GREETING = re.compile(
    r"^(?:hallo|willkommen|guten (?:morgen|tag|abend)|(?:angemeldet|eingeloggt) als|herr|frau)\b",
    re.IGNORECASE,
)
_POSTCODE = r"(?:(?:DE?|AT?|CH)-)?\d{4,5}"
_STREET = re.compile(
    r"\b(?!tabellenplatz)(?:[^\W\d_][\w.-]{1,40}(?:straße|strasse|str\.|weg|platz|allee|gasse)"
    r"|[^\W\d_][\w.-]{1,40} (?:straße|strasse|str\.|allee))"
    rf" ?\d{{1,4}} ?[a-z]?\b(?:,? {_POSTCODE} .*)?",
    re.IGNORECASE,
)
_TOWN_LINE = re.compile(
    rf"(?!1860 (?:München|Muenchen|Munich)|1899 Hoffenheim){_POSTCODE} "
    rf"(?!(?:kombi|einzel|system|mehrfach)(?:wette|schein|tipp|nation)?\b|{_CURRENCY}"
    r"|(?:einsatz|offen|gewonnen|verloren|storniert|uhr)\b)"
    r"[^\W\d_](?:(?! - )[^\W\d_]|(?! - )[ .,'’/()-])*",
    re.IGNORECASE,
)
"""A postcode and a town, not a ticket number with the kind of bet, an amount or a team."""
_MAIL = re.compile(r"[\w.+-]{1,64}@[\w-]{1,63}(?:\.[\w-]{1,63})+")
_IBAN = re.compile(r"\b[A-Z]{2}\d{2}(?: ?[A-Z0-9]{4}){3,7}(?: ?[A-Z0-9]{1,3})?\b")


def _value(lines: list[str], label: int, step: int, shape: re.Pattern[str]) -> list[int]:
    """The lines next to a label that hold its value: one, or two if the currency is apart."""
    for count in (2, 1):
        found = sorted(label + step * n for n in range(1, count + 1))
        if found[0] < 0 or found[-1] >= len(lines):
            continue
        if count == 2 and not any(_CURRENCY_SIGN.fullmatch(lines[n]) for n in found):
            continue
        if shape.fullmatch(" ".join(lines[n] for n in found)):
            return found
    return []


def _is_slip_label(lines: list[str], index: int) -> bool:
    return 0 <= index < len(lines) and _SLIP_LABEL.search(lines[index]) is not None


def _values(lines: list[str], label: int, shape: re.Pattern[str]) -> list[int]:
    """The value of a label, usually below it. Above it, a slip's own value is left alone."""
    below = _value(lines, label, 1, shape)
    above = _value(lines, label, -1, shape)
    if above and _is_slip_label(lines, above[0] - 1):
        above = []
    if shape is _MONEY_LINE and above and lines[above[0]].isdigit() and len(above) == 1:
        above = []
    if any(_CURRENCY_SIGN.search(lines[n]) for n in above):
        if below and _is_slip_label(lines, below[-1] + 1):
            below = []
    elif below:
        above = []
    return above + below


def _private_lines(lines: list[str]) -> set[int]:
    private: set[int] = set()
    for index, line in enumerate(lines):
        if _BALANCE_BEFORE_LABEL.search(line):
            private.add(index)
        elif _PRIVATE_LINE.search(line):
            private.add(index)
            if _BALANCE_LABEL.search(line):
                private.update(_values(lines, index, _MONEY_LINE))
            elif _ID_LABEL.search(line):
                private.update(_values(lines, index, _ID_LINE))
            elif _PERSON_LABEL.search(line) and not _SLIP_LINE.match(
                "".join(lines[index + 1 : index + 2])
            ):
                private.add(index + 1)
        elif _GREETING.match(line) or _TOWN_LINE.fullmatch(line):
            private.add(index)
    return private


def without_customer_data(text: str) -> str:
    """The lines of a page that may be sent on. Empty if nothing is left."""
    lines = [line for raw in text.splitlines() if (line := " ".join(raw.split()))]
    private = _private_lines(lines)
    return "\n".join(
        _IBAN.sub("…", _MAIL.sub("…", _STREET.sub("…", line)))
        for index, line in enumerate(lines)
        if index not in private
    )
