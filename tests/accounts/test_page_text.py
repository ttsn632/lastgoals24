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
        "120,50 €\nGuthaben",
        "120,50\n€\nGuthaben",
        "120,50 € Guthaben",
        "99,00 € Kontostand",
        "Guthaben\nEUR\n120,50",
        "Guthaben\n120,50\nEUR",
        "Guthaben (EUR)\n1.120,50",
        "Kundennummer\nAB 123456",
        "Kundennummer\nNr. 123456",
        "Benutzer\nKontostand\n99,00 €",
        "61231 Bad Nauheim",
        "D-60311 Frankfurt am Main",
        "15230 Frankfurt (Oder)",
        "63065 Offenbach",
        "1010 Wien",
        "CH-9000 St. Gallen",
        "61348 Bad Homburg v. d. Höhe",
        "91443 Scheinfeld",
        "Adresse\nMusterweg 5 - 61231 Bad Nauheim",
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
        ("Bahnhofstrasse 5, 8001 Zürich", "…"),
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
        "48213 Einzelwette",
        "48213 System",
        "48213 Ticket",
        "48213 Quote",
        "48213 Dreierwette",
        "48213 Kombinationswette",
        "48213 Kombiwetten",
        "48213 Offene Wette",
        "48213 Arsenal vs Chelsea",
        "48213 Arsenal vs. Chelsea",
        "48213 Arsenal v Chelsea",
        "48213 Arsenal gegen Chelsea",
        "48213 Arsenal - Chelsea",
        "48213 Arsenal – Chelsea",
        "1000 EUR",
        "1860 München",
        "1899 Hoffenheim",
        "2026 Arsenal 1,85",
        "Union Berlin – Hertha BSC",
        "Bodø/Glimt – Molde",
        "Norwegen 2",
        "Tabellenplatz 1",
        "Ibanez trifft",
        "Frauen Bundesliga",
        "26.12.2026 18:30",
    ]
    assert without_customer_data("\n".join(lines)) == "\n".join(lines)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Kontostand 99,00 €\n48213 Kombi", "48213 Kombi"),
        ("Guthaben\nTicket 48213-77", "Ticket 48213-77"),
        ("Kundennummer\nTicket 48213-77", "Ticket 48213-77"),
        ("Name\nTicket 48213-77", "Ticket 48213-77"),
        ("Ticketnummer\n48213\nGuthaben", "Ticketnummer\n48213"),
        ("Ticketnummer\n48213\nKundennummer", "Ticketnummer\n48213"),
        ("Einsatz\n10,00 €\nGuthaben", "Einsatz\n10,00 €"),
        ("Einsatz\n10,00 €\nKontostand\n99,00 €", "Einsatz\n10,00 €"),
        ("Chelsea\n1,85\nKontostand\n99,00 €\nEinsatz\n10,00 €", "Chelsea\n1,85\nEinsatz\n10,00 €"),
        ("Auszahlung\n50,90 €\nGuthaben\n120,50 €", "Auszahlung\n50,90 €"),
        ("Einsatz (EUR)\n10,00\nGuthaben", "Einsatz (EUR)\n10,00"),
        ("Wett-ID\n48213\nKundennummer", "Wett-ID\n48213"),
        ("Tipp 1\n1,85\nGuthaben\nEinsatz\n10,00 €", "Tipp 1\n1,85\nEinsatz\n10,00 €"),
        ("Benutzer\nGewinn 50,90 €", "Gewinn 50,90 €"),
        ("Name\nArsenal – Chelsea", "Arsenal – Chelsea"),
        ("120,50 € Guthaben\n10,00 €\nEinsatz", "10,00 €\nEinsatz"),
    ],
)
def test_a_label_takes_only_its_own_value(text: str, expected: str) -> None:
    assert without_customer_data(text) == expected


def test_nothing_may_be_left() -> None:
    assert without_customer_data("Kontostand\n99,00 €\n") == ""


@pytest.mark.parametrize(
    "part",
    [
        "a",
        "mein",
        "mein-",
        "-",
        "konto-",
        ", ",
        "a.",
        "A1",
        "DE12",
        "@a",
        "a a",
        "a@a.",
        "1",
        "1.",
        "1 ",
        ";1",
        "1234 a",
        "quote",
    ],
)
def test_hostile_text_is_handled_quickly(part: str) -> None:
    start = time.perf_counter()
    without_customer_data(("mein" + part * 20_000)[:20_000])
    without_customer_data((part * 20_000)[:20_000])
    assert time.perf_counter() - start < 1
