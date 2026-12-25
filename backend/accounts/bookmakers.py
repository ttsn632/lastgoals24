"""Where a slip was placed: one spelling per betting company, so that slips can be grouped.

Names only, used as labels on the user's own slips. No links, no logos, no advertising.
"""

from __future__ import annotations

BETTING_SHOP = "Wettbüro/Papierschein"
"""Used when a slip names no company."""

BOOKMAKERS = (
    "Tipico",
    "bet365",
    "bwin",
    "Betano",
    "Interwetten",
    "ODDSET",
    "Winamax",
    "tipwin",
    "bet-at-home",
    "Betway",
    "Happybet",
    "Merkur Bets",
    "NEO.bet",
    "AdmiralBet",
    BETTING_SHOP,
)
"""The choices of the form. Any other name can be typed in."""


def _key(name: str) -> str:
    return "".join(char for char in name.casefold() if char.isalnum())


_BY_KEY = {_key(name): name for name in BOOKMAKERS} | {
    _key(word): BETTING_SHOP for word in ("Wettbüro", "Papierschein", "Wettannahmestelle")
}


def canonical_bookmaker(name: str) -> str:
    """The spelling used on this site: "TIPICO Sportwetten GmbH" becomes "Tipico".

    Unknown names stay as they are; no name at all means a slip from a betting shop.
    """
    name = " ".join(name.split())
    key = _key(name)
    if not key:
        return BETTING_SHOP
    return next((known for start, known in _BY_KEY.items() if key.startswith(start)), name)
