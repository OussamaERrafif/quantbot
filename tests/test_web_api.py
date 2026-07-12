import numpy as np
import pandas as pd
import pytest

fastapi_testclient = pytest.importorskip("fastapi.testclient")

from quantbot import web  # noqa: E402

client = fastapi_testclient.TestClient(web.app)


class FakePipeline:
    def fetch_history(self, symbol: str) -> pd.DataFrame:
        rng = np.random.default_rng(abs(hash(symbol)) % 2**32)
        closes = 100.0 * np.cumprod(1.0 + 0.003 + rng.normal(0.0, 0.005, 120))
        index = pd.date_range("2026-01-01", periods=len(closes), freq="D")
        closes = pd.Series(closes, index=index)
        opens = closes.shift(1).fillna(closes.iloc[0])
        return pd.DataFrame(
            {
                "Open": opens,
                "High": pd.concat([opens, closes], axis=1).max(axis=1) * 1.004,
                "Low": pd.concat([opens, closes], axis=1).min(axis=1) * 0.996,
                "Close": closes,
                "Volume": pd.Series(1_000_000.0, index=index),
            }
        )


@pytest.fixture(autouse=True)
def fake_pipeline(monkeypatch):
    monkeypatch.setattr(web.bot, "data_pipeline", FakePipeline())


def test_api_markets_lists_both_venues():
    payload = client.get("/api/markets").json()
    venues = {v["venue"] for v in payload["venues"]}
    assert venues == {"us", "casablanca"}


def test_api_morocco_universe():
    payload = client.get("/api/morocco/universe").json()
    assert payload["market"]["currency"] == "MAD"
    assert any(e["symbol"] == "ATW" for e in payload["equities"])
    assert payload["status"]["venue"] == "casablanca"


def test_api_morocco_calendar():
    payload = client.get("/api/morocco/calendar?year=2026").json()
    assert any(h["name"] == "Throne Day" for h in payload["holidays"])


def test_api_scanner_day_and_swing():
    for mode in ("day", "swing"):
        payload = client.get(f"/api/scanner?symbols=AAA,BBB&mode={mode}").json()
        assert payload["mode"] == mode
        assert len(payload["setups"]) == 2
        assert not payload["errors"]
        scores = [s["score"] for s in payload["setups"] if s["direction"] != "flat"]
        assert scores == sorted(scores, reverse=True)


def test_api_insights():
    payload = client.get("/api/insights?symbols=AAA,BBB").json()
    assert "insights" in payload
    for insight in payload["insights"]:
        assert {"symbol", "kind", "signal_strength", "confidence", "risk_level", "priority"} <= set(insight)
