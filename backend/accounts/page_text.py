"""Removes customer data from the text of a bookmaker's page before Claude reads it.

The app does the same on the phone (`app/lib/logic/slip_text.dart`); this is the second
line of defence. It knows labels ("Kundennummer: 123") and patterns (IBAN, e-mail, street).
A name that stands alone on a line cannot be told from a team.
"""

from __future__ import annotations

import re

# Repeats are bounded: the text comes from outside, and matching must stay fast.
_GAP = r"[\s-]{0,3}"

_LABEL = (
    rf"(?:kunden|\bkd\.?|konto|customer|account){_GAP}(?:nummer|number|nr\.?|no\.?|id)|"
    rf"konto{_GAP}stand|(?:kunden|benutzer|nutzer|user|vor|nach){_GAP}name|geburtsdatum|"
    r"kontoinhaber"
)
"""Labels that say enough wherever they stand, as in "Max M. Kundennummer: 123"."""

_LABEL_AT_START = (
    rf"(?:bonus|wett|spiel|konto)?{_GAP}(?:guthaben|saldo)|balance|benutzer|user|"
    r"(?:wohn)?adresse|anschrift|wohnort|"
    r"verfügbar(?:e[rs]? betrag)?|iban|(?:name|kunde|kundin)(?=\s*(?::|\d|$))|"
    r"(?:wett|spiel)?konto(?=\s*(?::|\d))"
)
"""Everyday words, or money as on a slip: only at the start of a line or of a part of it."""

_BEFORE = rf"(?:(?:mein|dein|ihr|aktuell|verfügbar|gesamt)(?:e[rsnm]?)?{_GAP})*"
_PRIVATE = rf"(?:{_LABEL}|(?:^|[·•|,;/])\s*{_BEFORE}(?:{_LABEL_AT_START}))(?![^\W\d_])"

_PRIVATE_LINE = re.compile(_PRIVATE, re.IGNORECASE)
_PRIVATE_LABEL_ONLY = re.compile(rf"{_PRIVATE}\s*:?\s*$", re.IGNORECASE)
_GREETING = re.compile(
    r"^(?:hallo|willkommen|guten (?:morgen|tag|abend)|(?:angemeldet|eingeloggt) als|herr|frau)\b",
    re.IGNORECASE,
)
_STREET = re.compile(
    r"\b(?!tabellenplatz)(?:[^\W\d_][\w.-]{1,40}(?:straße|strasse|str\.|weg|platz|allee|gasse)"
    r"|[^\W\d_][\w.-]{1,40} (?:straße|strasse|str\.|allee))"
    r" ?\d{1,4} ?[a-z]?\b(?:,? (?:D-)?\d{5} .*)?",
    re.IGNORECASE,
)
_POSTCODE_LINE = re.compile(r"^(?:D-)?\d{5} [^\W\d_]")
_MAIL = re.compile(r"[\w.+-]{1,64}@[\w-]{1,63}(?:\.[\w-]{1,63})+")
_IBAN = re.compile(r"\b[A-Z]{2}\d{2}(?: ?[A-Z0-9]{4}){3,7}(?: ?[A-Z0-9]{1,3})?\b")


def without_customer_data(text: str) -> str:
    """The lines of a page that may be sent on. Empty if nothing is left."""
    kept: list[str] = []
    skip_next = after_address = False
    for raw in text.splitlines():
        line = " ".join(raw.split())
        if not line:
            continue
        if skip_next:
            skip_next = False
            after_address = True  # it may have been a street, the town comes next
            continue
        if after_address and _POSTCODE_LINE.match(line):
            after_address = False
            continue
        after_address = False
        if _PRIVATE_LINE.search(line):
            # The value may stand on the next line.
            skip_next = _PRIVATE_LABEL_ONLY.search(line) is not None
            after_address = not skip_next
            continue
        if _GREETING.match(line):
            continue
        line, streets = _STREET.subn("…", line)
        after_address = streets > 0
        kept.append(_IBAN.sub("…", _MAIL.sub("…", line)))
    return "\n".join(kept)
