"""Intraday scanner (roadmap 4.2): VWAP, opening range, volume profile."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quantbot.intelligence.intraday import (
    intraday_setup,
    last_session,
    opening_range,
    volume_profile,
    vwap_series,
)


def _session(
    closes: np.ndarray,
    volumes: np.ndarray | None = None,
    start: str = "2026-07-10 09:30",
    freq: str = "5min",
) -> pd.DataFrame:
    n = len(closes)
    index = pd.date_range(start, periods=n, freq=freq)
    volumes = volumes if volumes is not None else np.full(n, 10_000.0)
    return pd.DataFrame(
        {
            "Open": closes * 0.999,
            "High": closes * 1.002,
            "Low": closes * 0.998,
            "Close": closes,
            "Volume": volumes,
        },
        index=index,
    )


def _trend_up(n: int = 78) -> np.ndarray:
    return 100.0 * (1.0 + np.linspace(0.0, 0.02, n))  # +2% grind


def test_vwap_and_opening_range() -> None:
    bars = _session(_trend_up())
    vwap = vwap_series(bars)
    last = float(bars["Close"].iloc[-1])
    # steady uptrend: price finishes above its VWAP, VWAP between session extremes
    assert last > float(vwap.iloc[-1]) > float(bars["Close"].iloc[0])

    or_info = opening_range(bars)
    assert or_info["state"] == "above" and or_info["high"] < last


def test_volume_profile_value_area() -> None:
    # volume concentrated mid-session -> POC near the middle prices
    closes = _trend_up()
    volumes = np.full(len(closes), 1_000.0)
    volumes[30:45] = 50_000.0
    profile = volume_profile(_session(closes, volumes))
    assert profile["val"] < profile["poc"] < profile["vah"]
    mid = float(np.mean(closes[30:45]))
    assert abs(profile["poc"] - mid) / mid < 0.01


def test_intraday_setup_long_on_trend_day() -> None:
    volumes = np.linspace(8_000.0, 20_000.0, 78)  # volume building into the move
    setup = intraday_setup("SPY", _session(_trend_up(), volumes))
    assert setup["direction"] == "long"
    assert setup["score"] > 0
    assert setup["flatten_by"] == "session close"
    assert setup["stop"] < setup["entry"] < setup["target"]
    assert setup["components"]["or_break"]["state"] == "above"
    assert setup["components"]["vwap"]["score"] > 0


def test_intraday_setup_short_and_flat() -> None:
    down = 100.0 * (1.0 - np.linspace(0.0, 0.02, 78))
    setup = intraday_setup("QQQ", _session(down))
    assert setup["direction"] == "short"
    assert setup["target"] < setup["entry"] < setup["stop"]

    flat = np.full(78, 100.0)
    assert intraday_setup("IWM", _session(flat))["direction"] == "flat"


def test_intraday_setup_needs_bars() -> None:
    tiny = intraday_setup("SPY", _session(_trend_up(5)))
    assert tiny["direction"] == "flat" and "insufficient" in tiny["error"]


def test_last_session_filters_prior_days() -> None:
    day1 = _session(_trend_up(), start="2026-07-09 09:30")
    day2 = _session(100.0 * (1.0 - np.linspace(0.0, 0.01, 78)), start="2026-07-10 09:30")
    combined = pd.concat([day1, day2])
    session = last_session(combined)
    assert len(session) == 78
    assert session.index[0].date().isoformat() == "2026-07-10"


# ---------------------------------------------------------------- endpoint


fastapi_testclient = pytest.importorskip("fastapi.testclient")


class FakeIntradayLive:
    def intraday_frame(self, symbol: str, period: str = "1d", interval: str = "5m") -> pd.DataFrame:
        return _session(_trend_up())

    def get_quotes(self, symbols):
        return []


def test_api_scanner_intraday(monkeypatch, tmp_path):
    from quantbot.app import QuantBotApp
    from quantbot.settings import Settings
    from quantbot.web import create_app

    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path}/intraday.db")
    monkeypatch.setenv("REDIS_URL", "")
    settings = Settings()
    app = create_app(settings=settings, bot=QuantBotApp(settings), live_service=FakeIntradayLive())
    with fastapi_testclient.TestClient(app) as client:
        payload = client.get("/api/scanner?symbols=SPY,QQQ&mode=intraday&interval=5m").json()
        assert payload["mode"] == "intraday"
        assert all(s["interval"] == "5m" for s in payload["setups"])
        assert payload["setups"][0]["direction"] == "long"

        assert client.get("/api/scanner?symbols=SPY&mode=intraday&interval=1h").status_code == 400
        assert client.get("/api/scanner?symbols=SPY&mode=bogus").status_code == 400
