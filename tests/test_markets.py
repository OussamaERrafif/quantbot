from datetime import datetime, timezone

from quantbot.markets import (
    get_venue,
    list_venues,
    market_calendar,
    moroccan_equities,
    sector_map,
    session_calendar,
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


def test_casablanca_ramadan_shortened_session():
    bvc = get_venue("casablanca")
    midday = bvc.status(datetime(2026, 2, 25, 12, 0, tzinfo=timezone.utc))
    assert midday["status"] == "open"
    assert midday["session"] == "ramadan"
    assert "shortened" in midday["session_note"]

    after_ramadan_close = bvc.status(datetime(2026, 2, 25, 14, 0, tzinfo=timezone.utc))
    assert after_ramadan_close["status"] == "closed"
    assert after_ramadan_close["is_trading_day"] is True


def test_market_calendar_and_upcoming():
    calendar = market_calendar(2026)
    names = {entry["name"] for entry in calendar}
    assert "Throne Day" in names and "Green March Day" in names
    assert all(entry["date"].startswith("2026") for entry in calendar)
    upcoming = upcoming_holidays(datetime(2026, 1, 1, tzinfo=timezone.utc), limit=3)
    assert len(upcoming) == 3
    assert upcoming[0]["date"] == "2026-01-01"
    sessions = session_calendar(2026)
    assert sessions[0]["name"] == "ramadan"
    assert sessions[0]["start_date"] == "2026-02-18"
    assert "open 09:30-13:20" in sessions[0]["phases"]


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


def test_search_instruments_across_venues():
    from quantbot.markets import search_instruments

    # symbol-prefix hit, US catalog
    hits = search_instruments("AAP")
    assert hits[0]["symbol"] == "AAPL" and hits[0]["venue"] == "us"

    # BVC catalog included
    hits = search_instruments("ATW")
    assert hits[0]["symbol"] == "ATW" and hits[0]["venue"] == "casablanca"

    # name-substring fallback, prefix matches ranked first
    hits = search_instruments("gold")
    assert any(h["symbol"] == "GLD" for h in hits)

    # cross-venue name search reaches Moroccan names too
    hits = search_instruments("attijari")
    assert hits and hits[0]["symbol"] == "ATW"

    assert search_instruments("") == []
    assert search_instruments("ZZZZZZ") == []
    assert len(search_instruments("A", limit=5)) == 5


def test_us_catalog_shape():
    from quantbot.markets.us import us_instruments, us_sector_map

    instruments = us_instruments()
    assert all({"symbol", "name", "sector", "kind"} <= set(i) for i in instruments)
    sectors = us_sector_map()
    assert sectors["SPY"] == "Index ETF" and sectors["JPM"] == "Financials"


def test_bam_macro_summary():
    from quantbot.markets import macro

    summary = macro.macro_summary(datetime(2026, 7, 12, tzinfo=timezone.utc))
    assert summary["policy_rate"]["value"] == 2.25
    assert summary["regime"] == "easing"  # last two moves were cuts
    assert summary["next_meeting"] == "2026-09-22"
    assert len(summary["meetings"]) == 4
    assert all(m["date"].startswith("2026") for m in summary["meetings"])
    names = {ind["name"] for ind in summary["indicators"]}
    assert any("Taux directeur" in n for n in names)
    assert all({"value", "unit", "as_of", "source"} <= set(ind) for ind in summary["indicators"])


def test_bam_macro_upcoming_events_window():
    from quantbot.markets import macro

    # 2026-09-01 is 21 days before the expected September council
    events = macro.macro_events_upcoming(datetime(2026, 9, 1, tzinfo=timezone.utc), days=45)
    assert [e["date"] for e in events] == ["2026-09-22"]
    assert events[0]["days_away"] == "21"
    # nothing within 10 days of mid-July
    assert macro.macro_events_upcoming(datetime(2026, 7, 12, tzinfo=timezone.utc), days=10) == []
    # after the December meeting there is no next meeting in the seed
    assert macro.next_meeting(datetime(2026, 12, 23, tzinfo=timezone.utc)) is None
