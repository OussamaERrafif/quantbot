"""Market venue abstraction: trading calendars, sessions, and instrument catalogs."""

from . import macro, us
from .base import MarketVenue, get_venue, list_venues, venue_status
from .casablanca import (
    CASABLANCA,
    Instrument,
    market_calendar,
    moroccan_equities,
    moroccan_indices,
    sector_map,
    session_calendar,
    universe_symbols,
)

def search_instruments(query: str, limit: int = 10) -> list[dict[str, str]]:
    """Symbol-prefix and name-substring search across the US + BVC catalogs."""
    q = query.strip().upper()
    if not q:
        return []

    catalog = [{**entry, "venue": "us"} for entry in us.us_instruments()] + [
        {**entry, "venue": "casablanca"}
        for entry in moroccan_equities() + moroccan_indices()
    ]

    prefix = [e for e in catalog if e["symbol"].upper().startswith(q)]
    seen = {e["symbol"] for e in prefix}
    by_name = [
        e for e in catalog
        if e["symbol"] not in seen and q.lower() in e["name"].lower()
    ]
    return (prefix + by_name)[:limit]


__all__ = [
    "MarketVenue",
    "search_instruments",
    "us",
    "get_venue",
    "list_venues",
    "venue_status",
    "macro",
    "CASABLANCA",
    "Instrument",
    "market_calendar",
    "moroccan_equities",
    "moroccan_indices",
    "sector_map",
    "session_calendar",
    "universe_symbols",
]
