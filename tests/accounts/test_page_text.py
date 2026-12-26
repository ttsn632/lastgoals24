"""Customer data is removed from the text of a bookmaker's page, the slip stays."""

from __future__ import annotations

import time

import pytest

from backend.accounts.page_text import without_customer_data

SLIP = "Ticket 48213-77\nArsenal – Chelsea\nTipp 1 1,85\nEinsatz 10,00 €"


@pytest.mark.parametrize(
    "line",
    [
        "Aktueller Kontostand 99,00 €",
        "Ihre Kundennummer 123",
        "Kunden Nr. 123456",
        "Konto Nr. 5",
        "Kunde: 123456",
        "Name: Max Muster",
        "Vorname: Max",
        "Max M. · Kundennummer: 123",
        "Max M. · Guthaben 120,50 €",
        "Verfügbares Guthaben: 5,00\u00a0€",
        "Bonusguthaben 5,00 €",
        "Wettkonto: 123",
        "IBAN: DE89 3704 0044 0532 0130 00",
        "Adresse: Musterweg 5",
        "Adresse: Musterweg 5\n61231 Bad Nauheim",
        "Hallo Max",
        "Willkommen zurück, Max Muster!",
        "Angemeldet als max77",
        "Herr Max Muster",
        "Kontostand\n99,00 €",
        "Kundennummer:\r\n\r\n123456",
        "Name\nMax Muster",
        "Anschrift\nAm Markt 5\n61231 Bad Nauheim",
    ],
)
def test_lines_on_the_customer_are_dropped(line: str) -> None:
    assert without_customer_data(f"{line}\n{SLIP}") == SLIP


@pytest.mark.parametrize(
    ("line", "expected"),
    [
        ("Konto DE89370400440532013000", "Konto …"),
        ("DE89 3704 0044 0532 0130 00", "…"),
        ("Kontakt max.muster@example.co.uk", "Kontakt …"),
        ("Musterstraße 7c", "…"),
        ("Musterstr. 7, 61231 Bad Nauheim", "…"),
        ("Frankfurter Straße 12\n61231 Bad Nauheim", "…"),
    ],
)
def test_patterns_are_blacked_out(line: str, expected: str) -> None:
    assert without_customer_data(f"{line}\n{SLIP}") == f"{expected}\n{SLIP}"


def test_the_slip_stays_complete() -> None:
    lines = [
        "Mein Einsatz: 10,00 €",
        "Einsatz (Bonusguthaben): 10,00 €",
        "Gesamtquote 5,09",
        "Auszahlung: 50,90 €",
        "Ticketnummer: 367374",
        "Schein-ID 48213",
        "48213 Kombi",
        "Union Berlin – Hertha BSC",
        "Bodø/Glimt – Molde",
        "Norwegen 2",
        "Tabellenplatz 1",
        "Ibanez trifft",
        "Frauen Bundesliga",
        "26.12.2026 18:30",
    ]
    assert without_customer_data("\n".join(lines)) == "\n".join(lines)


def test_nothing_may_be_left() -> None:
    assert without_customer_data("Kontostand\n99,00 €\n") == ""


@pytest.mark.parametrize(
    "part", ["a", "mein", "mein-", "-", "konto-", ", ", "a.", "A1", "DE12", "@a", "a a", "a@a."]
)
def test_hostile_text_is_handled_quickly(part: str) -> None:
    start = time.perf_counter()
    without_customer_data(("mein" + part * 20_000)[:20_000])
    without_customer_data((part * 20_000)[:20_000])
    assert time.perf_counter() - start < 1
