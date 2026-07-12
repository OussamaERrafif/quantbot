"""Alert center (roadmap 4.1): rules engine + API endpoints."""

from __future__ import annotations

import pytest

fastapi_testclient = pytest.importorskip("fastapi.testclient")

from quantbot.alerts import AlertCenter, AlertError  # noqa: E402
from quantbot.app import QuantBotApp  # noqa: E402
from quantbot.settings import Settings  # noqa: E402
from quantbot.state import QuantBotStateStore  # noqa: E402
from quantbot.web import create_app  # noqa: E402


def _center() -> AlertCenter:
    return AlertCenter(QuantBotStateStore(redis_url=None))


# ------------------------------------------------------------------- engine


def test_create_validate_delete() -> None:
    center = _center()
    rule = center.create("spy", "price_above", "500", note="breakout level")
    assert rule["symbol"] == "SPY" and rule["enabled"] is True
    assert center.list()[0]["id"] == rule["id"]

    with pytest.raises(AlertError):
        center.create("", "price_above", 1.0)
    with pytest.raises(AlertError):
        center.create("SPY", "nonsense", 1.0)
    with pytest.raises(AlertError):
        center.create("SPY", "price_above", "not-a-number")

    assert center.delete(rule["id"]) is True
    assert center.delete(rule["id"]) is False
    assert center.list() == []


def test_evaluate_one_shot_and_rearm() -> None:
    center = _center()
    rule = center.create("SPY", "price_above", 500.0)
    center.create("QQQ", "change_pct_below", -2.0)

    quotes = [
        {"symbol": "SPY", "last": 505.0, "change_pct": 0.5},
        {"symbol": "QQQ", "last": 400.0, "change_pct": -1.0},
    ]
    triggered = center.evaluate(quotes)
    assert [t["symbol"] for t in triggered] == ["SPY"]
    assert triggered[0]["triggered_value"] == 505.0

    # one-shot: same quotes fire nothing the second time
    assert center.evaluate(quotes) == []
    stored = {r["symbol"]: r for r in center.list()}
    assert stored["SPY"]["enabled"] is False and stored["QQQ"]["enabled"] is True

    # re-arm restores the rule
    rearmed = center.rearm(rule["id"])
    assert rearmed is not None and rearmed["enabled"] is True
    assert [t["symbol"] for t in center.evaluate(quotes)] == ["SPY"]
    assert center.rearm("missing") is None


def test_evaluate_ignores_bad_quotes() -> None:
    center = _center()
    center.create("SPY", "price_below", 100.0)
    assert center.evaluate([{"symbol": "SPY", "error": "feed down"}]) == []
    assert center.evaluate([{"symbol": "SPY", "last": None}]) == []
    assert center.evaluate([]) == []
    assert center.symbols() == ["SPY"]


# ---------------------------------------------------------------- endpoints


class FakeLive:
    def get_quotes(self, symbols):
        return [{"symbol": s, "last": 505.0, "prev_close": 500.0, "change_pct": 1.0} for s in symbols]


@pytest.fixture()
def client(monkeypatch, tmp_path):
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path}/alerts.db")
    monkeypatch.setenv("REDIS_URL", "")
    settings = Settings()
    bot = QuantBotApp(settings)
    bot.state_store = QuantBotStateStore(redis_url=None)
    app = create_app(settings=settings, bot=bot, live_service=FakeLive())
    with fastapi_testclient.TestClient(app) as test_client:
        yield test_client


def test_alerts_api_lifecycle(client):
    created = client.post("/api/alerts", json={"symbol": "SPY", "kind": "price_above", "threshold": 500})
    assert created.status_code == 200
    alert_id = created.json()["alert"]["id"]

    listing = client.get("/api/alerts").json()
    assert len(listing["alerts"]) == 1 and "price_above" in listing["kinds"]

    check = client.get("/api/alerts/check").json()
    assert [t["id"] for t in check["triggered"]] == [alert_id]
    assert check["alerts"][0]["enabled"] is False

    # second check: nothing new fires
    assert client.get("/api/alerts/check").json()["triggered"] == []

    rearmed = client.post(f"/api/alerts/{alert_id}/rearm")
    assert rearmed.status_code == 200 and rearmed.json()["alert"]["enabled"] is True

    assert client.delete(f"/api/alerts/{alert_id}").status_code == 200
    assert client.delete(f"/api/alerts/{alert_id}").status_code == 404
    assert client.post("/api/alerts/nope/rearm").status_code == 404


def test_alerts_api_validation(client):
    bad = client.post("/api/alerts", json={"symbol": "SPY", "kind": "bogus", "threshold": 1})
    assert bad.status_code == 400
    assert "kind" in bad.json()["detail"]


def test_alerts_mutations_require_trader_role(monkeypatch, tmp_path):
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path}/auth.db")
    monkeypatch.setenv("REDIS_URL", "")
    monkeypatch.setenv("QB_AUTH_ENABLED", "true")
    monkeypatch.setenv("QB_AUTH_SECRET", "s3cret")
    monkeypatch.setenv("QB_VIEWER_PASSWORD", "view")
    monkeypatch.setenv("QB_TRADER_PASSWORD", "trade")
    settings = Settings()
    bot = QuantBotApp(settings)
    bot.state_store = QuantBotStateStore(redis_url=None)
    app = create_app(settings=settings, bot=bot, live_service=FakeLive())
    with fastapi_testclient.TestClient(app) as test_client:
        # anonymous: blocked
        assert test_client.post("/api/alerts", json={"symbol": "A", "kind": "price_above", "threshold": 1}).status_code == 401
        # viewer: can read, cannot mutate
        test_client.post("/api/login", json={"password": "view"})
        assert test_client.get("/api/alerts").status_code == 200
        assert test_client.post("/api/alerts", json={"symbol": "A", "kind": "price_above", "threshold": 1}).status_code == 403
        # trader: can mutate
        test_client.post("/api/login", json={"password": "trade"})
        assert test_client.post("/api/alerts", json={"symbol": "A", "kind": "price_above", "threshold": 1}).status_code == 200


def test_dashboard_alert_assets(client):
    html = client.get("/").text
    assert 'id="alert-add"' in html
    assert "checkAlerts" in html
