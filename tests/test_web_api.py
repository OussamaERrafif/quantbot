import numpy as np
import pandas as pd
import pytest

fastapi_testclient = pytest.importorskip("fastapi.testclient")

from quantbot.app import QuantBotApp  # noqa: E402
from quantbot.settings import Settings  # noqa: E402
from quantbot.web import create_app  # noqa: E402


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


@pytest.fixture()
def client(monkeypatch, tmp_path):
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path}/web-api.db")
    monkeypatch.setenv("REDIS_URL", "")
    settings = Settings()
    bot = QuantBotApp(settings)
    bot.data_pipeline = FakePipeline()
    app = create_app(settings=settings, bot=bot)
    with fastapi_testclient.TestClient(app) as test_client:
        yield test_client


def test_api_markets_lists_both_venues(client):
    payload = client.get("/api/markets").json()
    venues = {v["venue"] for v in payload["venues"]}
    assert venues == {"us", "casablanca"}


def test_api_morocco_universe(client):
    payload = client.get("/api/morocco/universe").json()
    assert payload["market"]["currency"] == "MAD"
    assert any(e["symbol"] == "ATW" for e in payload["equities"])
    assert payload["status"]["venue"] == "casablanca"


def test_api_morocco_calendar(client):
    payload = client.get("/api/morocco/calendar?year=2026").json()
    assert any(h["name"] == "Throne Day" for h in payload["holidays"])
    assert payload["sessions"][0]["name"] == "ramadan"


def test_api_eventstudy(client):
    payload = client.get("/api/eventstudy?symbols=SPY,QQQ").json()
    assert set(payload["components"]) >= {"gap", "breakout", "momentum"}
    assert payload["symbols"] == ["QQQ", "SPY"]
    assert client.get("/api/eventstudy?symbols=SPY&threshold=2").status_code == 422


def test_api_breadth(client):
    payload = client.get("/api/breadth?symbols=SPY,QQQ,IWM&lookback=30").json()
    assert payload["symbols"] == ["SPY", "QQQ", "IWM"]
    assert payload["correlation"]["lookback"] == 30
    assert len(payload["correlation"]["matrix"]) == 3
    assert payload["breadth"]["total"] == 3
    assert {"advancers", "decliners", "pct_above_sma50"} <= set(payload["breadth"]["tiles"])
    assert client.get("/api/breadth?symbols=SPY&lookback=5").status_code == 422


def test_ws_stream_snapshot(client):
    with client.websocket_connect("/ws/stream?symbols=SPY,QQQ&interval=5") as ws:
        payload = ws.receive_json()
    assert payload["type"] == "snapshot"
    assert payload["symbols"] == ["SPY", "QQQ"]
    assert {q["symbol"] for q in payload["quotes"]} == {"SPY", "QQQ"}
    assert "positions" in payload
    assert {m["venue"] for m in payload["markets"]} == {"us", "casablanca"}


def test_api_search(client):
    payload = client.get("/api/search?q=msf").json()
    assert payload["results"][0]["symbol"] == "MSFT"
    payload = client.get("/api/search?q=maroc+telecom").json()
    assert any(r["symbol"] == "IAM" for r in payload["results"])
    assert client.get("/api/search?q=").json()["results"] == []
    assert client.get("/api/search?q=A&limit=99").status_code == 422  # bounded


def test_dashboard_watchlist_assets(client):
    html = client.get("/").text
    assert 'id="symbol-search"' in html
    assert 'id="watch-chips"' in html
    assert "renderWatchChips" in html


def test_api_metals(client):
    payload = client.get("/api/metals").json()
    assert set(payload["metals"]) == {"gold", "silver"}
    gold = payload["metals"]["gold"]
    assert gold["spot"] == "GLD" and gold["future"] == "GC=F"
    assert gold["tsmom"]["direction"] in {"long", "short", "flat"}
    assert "carry" in gold
    allocation = payload["allocation"]
    assert abs(allocation["gold"] + allocation["silver"] + allocation["cash"] - 1.0) < 1e-6
    assert payload["regime"]["label"] == "permissive"  # no FRED key in tests
    assert payload["relative_value"] is not None


def test_dashboard_metals_assets(client):
    html = client.get("/").text
    assert 'data-tab="metals"' in html
    assert "Gold–Silver Relative Value" in html


def test_dashboard_breadth_assets(client):
    html = client.get("/").text
    assert 'data-tab="breadth"' in html
    assert 'id="br-input"' in html
    assert "runBreadth" in html


def test_dashboard_phase4_assets(client):
    html = client.get("/").text
    assert 'id="persona-select"' in html
    assert 'id="cmd-overlay"' in html
    assert 'data-tab="charts"' in html
    assert "restartStream" in html
    assert "loadChartGrid" in html
    assert "openCommandPalette" in html


def test_api_morocco_macro(client):
    payload = client.get("/api/morocco/macro").json()
    assert payload["policy_rate"]["value"] == 2.25
    assert payload["regime"] in {"easing", "tightening", "on-hold"}
    assert len(payload["meetings"]) == 4
    assert "upcoming_events" in payload and "note" in payload


def test_dashboard_morocco_localization_assets(client):
    html = client.get("/").text
    assert "Morocco / Maroc" in html
    assert "fmtMAD" in html
    assert "Séances spéciales / Special Sessions" in html
    assert "Macro — Bank Al-Maghrib / HCP" in html


def test_api_scanner_day_and_swing(client):
    for mode in ("day", "swing"):
        payload = client.get(f"/api/scanner?symbols=AAA,BBB&mode={mode}").json()
        assert payload["mode"] == mode
        assert len(payload["setups"]) == 2
        assert not payload["errors"]
        scores = [s["score"] for s in payload["setups"] if s["direction"] != "flat"]
        assert scores == sorted(scores, reverse=True)


def test_api_insights(client):
    payload = client.get("/api/insights?symbols=AAA,BBB").json()
    assert "insights" in payload
    for insight in payload["insights"]:
        assert {"symbol", "kind", "signal_strength", "confidence", "risk_level", "priority"} <= set(insight)


def test_data_endpoint_validation_uses_http_status(client):
    response = client.get("/api/scanner?symbols=&mode=day")
    assert response.status_code == 400
    assert "at least one symbol" in response.json()["detail"]

    response = client.get("/api/scanner?symbols=SPY&mode=weekly")
    assert response.status_code == 400
    assert "mode must be" in response.json()["detail"]
