from datetime import datetime, timezone

from quantbot.markets import (
    get_venue,
    list_venues,
    market_calendar,
    moroccan_equities,
    sector_map,
    universe_symbols,
    venue_status,
)
from quantbot.markets.casablanca import describe, upcoming_holidays


def test_venue_registry():
    assert set(list_venues()) == {"us", "casablanca"}
    assert get_venue("US").code == "us"
    assert get_venue("casablanca").currency == "MAD"


def test_us_venue_phases():
    us = get_venue("us")
    # Wednesday 2026-07-08 15:00 UTC == 11:00 New York -> open
    assert us.status(datetime(2026, 7, 8, 15, 0, tzinfo=timezone.utc))["status"] == "open"
    # Saturday -> closed
    assert us.status(datetime(2026, 7, 11, 15, 0, tzinfo=timezone.utc))["status"] == "closed"


def test_casablanca_session_and_holidays():
    bvc = get_venue("casablanca")
    # Wednesday 2026-07-08 10:00 UTC == 11:00 Casablanca -> continuous session
    assert bvc.status(datetime(2026, 7, 8, 10, 0, tzinfo=timezone.utc))["status"] == "open"
    # Throne Day (2026-07-30) is a holiday -> closed even mid-morning
    holiday = bvc.status(datetime(2026, 7, 30, 10, 0, tzinfo=timezone.utc))
    assert holiday["status"] == "closed"
    assert holiday["is_trading_day"] is False
    # closing auction phase 15:20-15:30 local
    assert bvc.status(datetime(2026, 7, 8, 14, 25, tzinfo=timezone.utc))["status"] == "closing-auction"


def test_market_calendar_and_upcoming():
    calendar = market_calendar(2026)
    names = {entry["name"] for entry in calendar}
    assert "Throne Day" in names and "Green March Day" in names
    assert all(entry["date"].startswith("2026") for entry in calendar)
    upcoming = upcoming_holidays(datetime(2026, 1, 1, tzinfo=timezone.utc), limit=3)
    assert len(upcoming) == 3
    assert upcoming[0]["date"] == "2026-01-01"


def test_moroccan_universe_catalog():
    equities = moroccan_equities()
    symbols = universe_symbols()
    assert {"ATW", "IAM", "BCP", "MNG", "HPS"} <= set(symbols)
    assert all({"symbol", "name", "sector"} <= set(e) for e in equities)
    sectors = sector_map(["ATW", "IAM", "NOPE"])
    assert sectors["ATW"] == "Banks"
    assert sectors["IAM"] == "Telecom"
    assert sectors["NOPE"] == "Unclassified"
    info = describe()
    assert info["currency"] == "MAD"
    assert info["equities"] == len(equities)


def test_venue_status_shape():
    status = venue_status("casablanca")
    assert {"venue", "exchange", "status", "local_time", "currency"} <= set(status)
