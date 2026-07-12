import numpy as np
import pandas as pd
import pytest

fastapi_testclient = pytest.importorskip("fastapi.testclient")

from quantbot.app import QuantBotApp  # noqa: E402
from quantbot.settings import Settings  # noqa: E402
from quantbot.web import create_app  # noqa: E402


class FakePipeline:
    def sources(self):
        return ["fake"]

    def source_catalog(self):
        return {"fake": "test fixture"}

    def hierarchy(self):
        return {"primary": "fake", "fallback": "fake"}

    def fetch_history(self, symbol: str) -> pd.DataFrame:
        rng = np.random.default_rng(42)
        closes = 100.0 * np.cumprod(1.0 + 0.002 + rng.normal(0.0, 0.004, 120))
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
def auth_client(monkeypatch, tmp_path):
    monkeypatch.setenv("QB_AUTH_ENABLED", "1")
    monkeypatch.setenv("QB_AUTH_SECRET", "unit-test-secret")
    monkeypatch.setenv("QB_VIEWER_PASSWORD", "view-pass")
    monkeypatch.setenv("QB_TRADER_PASSWORD", "trade-pass")
    monkeypatch.setenv("QB_ADMIN_PASSWORD", "admin-pass")
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path}/auth.db")
    monkeypatch.setenv("REDIS_URL", "")
    settings = Settings()
    bot = QuantBotApp(settings)
    bot.data_pipeline = FakePipeline()
    app = create_app(settings=settings, bot=bot)
    with fastapi_testclient.TestClient(app) as client:
        yield client


def _login(client, password):
    return client.post("/api/login", json={"password": password})


def test_public_paths_open_without_session(auth_client):
    assert auth_client.get("/healthz").status_code == 200
    assert auth_client.get("/").status_code == 200
    me = auth_client.get("/api/me").json()
    assert me == {"auth_enabled": True, "role": None}


def test_api_requires_authentication(auth_client):
    response = auth_client.get("/api/markets")
    assert response.status_code == 401


def test_login_rejects_bad_password(auth_client):
    assert _login(auth_client, "wrong").status_code == 401


def test_viewer_can_read_but_not_run(auth_client):
    assert _login(auth_client, "view-pass").status_code == 200
    assert auth_client.get("/api/markets").status_code == 200
    assert auth_client.get("/api/me").json()["role"] == "viewer"
    assert auth_client.get("/api/run/SPY").status_code == 403


def test_trader_can_run_pipeline(auth_client):
    assert _login(auth_client, "trade-pass").status_code == 200
    response = auth_client.get("/api/run/SPY")
    assert response.status_code == 200
    assert response.json().get("symbol") == "SPY"


def test_admin_role_and_describe_redaction(auth_client):
    assert _login(auth_client, "admin-pass").json()["role"] == "admin"
    payload = auth_client.get("/api/describe").json()
    assert ":***@" in payload["database_url"] or "***" not in payload["database_url"]
    # sqlite URL has no credentials; ensure it is untouched
    assert payload["database_url"].startswith("sqlite:///")


def test_logout_clears_session(auth_client):
    _login(auth_client, "view-pass")
    assert auth_client.get("/api/markets").status_code == 200
    auth_client.post("/api/logout")
    assert auth_client.get("/api/markets").status_code == 401


def test_login_rate_limited(auth_client):
    for _ in range(5):
        _login(auth_client, "wrong")
    assert _login(auth_client, "wrong").status_code == 429


def test_timing_header_present(auth_client):
    _login(auth_client, "view-pass")
    response = auth_client.get("/api/scanner?symbols=SPY&mode=day")
    assert response.status_code == 200
    assert "X-Response-Time-Ms" in response.headers


class FakeProvider:
    venue = "us"

    def __init__(self):
        self.calls = 0

    def quotes(self, symbols):
        self.calls += 1
        return [
            {"symbol": s, "last": 100.0, "prev_close": 99.0, "change": 1.0, "change_pct": 1.01}
            for s in symbols
        ]

    def bars(self, symbol, period="1d", interval="5m"):
        self.calls += 1
        index = pd.date_range("2026-07-01 09:30", periods=5, freq="5min")
        return pd.DataFrame(
            {"Open": 100.0, "High": 101.0, "Low": 99.0, "Close": 100.5, "Volume": 1000.0},
            index=index,
        )

    def news(self, symbols, limit=20):
        return []


@pytest.fixture()
def cached_client(monkeypatch, tmp_path):
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path}/cache.db")
    monkeypatch.setenv("REDIS_URL", "")
    settings = Settings()
    bot = QuantBotApp(settings)
    bot.data_pipeline = FakePipeline()
    provider = FakeProvider()
    from quantbot.live import LiveDataService

    live = LiveDataService(settings, repository=bot.repository, provider=provider)
    app = create_app(settings=settings, bot=bot, live_service=live)
    with fastapi_testclient.TestClient(app) as client:
        yield client, provider


def test_cache_headers_and_single_vendor_call(cached_client):
    client, provider = cached_client

    first = client.get("/api/quotes?symbols=SPY,QQQ")
    second = client.get("/api/quotes?symbols=QQQ,SPY")  # different order, same cache key
    assert first.headers["X-Cache"] == "miss"
    assert second.headers["X-Cache"] == "hit"
    assert provider.calls == 1
    # response order follows the request, not the cache key
    assert [q["symbol"] for q in second.json()["quotes"]] == ["QQQ", "SPY"]

    miss = client.get("/api/intraday/SPY?period=1d&interval=5m")
    hit = client.get("/api/intraday/SPY?period=1d&interval=5m")
    assert miss.headers["X-Cache"] == "miss"
    assert hit.headers["X-Cache"] == "hit"
    assert hit.json()["points"][0]["c"] == 100.5
