"""Addresses of the match pages."""

from __future__ import annotations

from datetime import date

import pytest

from backend.pages.slugs import match_slug, short_name, slugify


@pytest.mark.parametrize(
    ("text", "slug"),
    [
        ("1. FC Köln", "1-fc-koeln"),
        ("Atlético Madrid", "atletico-madrid"),
        ("Beşiktaş", "besiktas"),
        ("Śląsk Wrocław", "slask-wroclaw"),
        ("Brøndby IF", "brondby-if"),
        ("Brighton & Hove Albion", "brighton-hove-albion"),
        ("Fu\u0308rth", "fuerth"),  # decomposed umlaut
        ("Weiß/Blau '09", "weiss-blau-09"),
        ("東京", ""),
    ],
)
def test_slugify_gives_ascii_words(text: str, slug: str) -> None:
    assert slugify(text) == slug


@pytest.mark.parametrize(
    ("name", "short"),
    [
        ("Borussia Dortmund", "Dortmund"),
        ("RB Leipzig", "Leipzig"),
        ("FC Bayern München", "Bayern"),
        ("Bayern München II", "Bayern II"),
        ("1.FC Köln", "Köln"),
        ("1899 Hoffenheim", "Hoffenheim"),
        ("TSV 1860 München", "1860 München"),
        ("FSV Frankfurt", "FSV Frankfurt"),
        ("Eintracht Frankfurt", "Frankfurt"),
        ("Hamburger SV", "Hamburger SV"),
        ("Manchester United", "Manchester United"),
        ("FC 08", "FC 08"),
        ("VfL Wolfsburg W", "Wolfsburg W"),
        ("Germany U19", "Germany U19"),
        ("12 de Octubre", "12 de Octubre"),
    ],
)
def test_short_names(name: str, short: str) -> None:
    assert short_name(name) == short


def test_match_slug() -> None:
    day = date(2026, 12, 26)
    assert match_slug("Borussia Dortmund", "RB Leipzig", day) == "dortmund-leipzig-2026-12-26"
    # Both would be "oldenburg".
    assert match_slug("VfB Oldenburg", "VfL Oldenburg", day).startswith("vfb-oldenburg-vfl-")
    assert match_slug("東京", "大阪", day) == "heim-gast-2026-12-26"
