import json
import logging

import pytest

from quantbot.db.backup import create_backup
from quantbot.db.repository import QuantBotRepository
from quantbot.models import Signal, SignalDirection
from quantbot.observability import JsonLogFormatter, MetricsRegistry
from quantbot.settings import Settings


# ------------------------------------------------------------------ logging

def test_json_log_formatter_emits_valid_json():
    record = logging.LogRecord("quantbot.test", logging.WARNING, __file__, 1, "vol %s", ("spike",), None)
    payload = json.loads(JsonLogFormatter().format(record))
    assert payload["level"] == "WARNING"
    assert payload["logger"] == "quantbot.test"
    assert payload["message"] == "vol spike"


# ------------------------------------------------------------------ metrics

def test_metrics_registry_render():
    metrics = MetricsRegistry()
    metrics.inc("quantbot_http_requests_total", {"path": "/healthz", "status": "200"})
    metrics.inc("quantbot_http_requests_total", {"path": "/healthz", "status": "200"})
    metrics.observe("quantbot_http_request_duration_seconds", 0.25, {"path": "/healthz"})

    text = metrics.render()
    assert 'quantbot_http_requests_total{path="/healthz",status="200"} 2' in text
    assert 'quantbot_http_request_duration_seconds_count{path="/healthz"} 1' in text
    assert "quantbot_uptime_seconds" in text


def test_metrics_endpoint_counts_requests(monkeypatch, tmp_path):
    fastapi_testclient = pytest.importorskip("fastapi.testclient")
    from quantbot.app import QuantBotApp
    from quantbot.web import create_app

    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path}/metrics.db")
    settings = Settings()
    app = create_app(settings=settings, bot=QuantBotApp(settings))
    with fastapi_testclient.TestClient(app) as client:
        client.get("/healthz")
        client.get("/healthz")
        text = client.get("/metrics").text
    assert 'quantbot_http_requests_total{method="GET",path="/healthz",status="200"} 2' in text


# ------------------------------------------------------------------ backup

def test_backup_roundtrip_and_retention(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path}/live.db")
    settings = Settings()
    repo = QuantBotRepository(settings.database_url)
    repo.migrate()
    repo.save_signal(Signal(symbol="IAM", direction=SignalDirection.LONG, confidence=0.7))

    dest = tmp_path / "backups"
    results = [create_backup(settings, dest=str(dest), keep=2) for _ in range(3)]

    snapshots = sorted(dest.glob("quantbot-*.db"))
    assert len(snapshots) <= 2, "retention must prune beyond --keep"
    assert results[-1]["created"]

    restored = QuantBotRepository(f"sqlite:///{snapshots[-1]}")
    rows = restored.list_signals()
    assert rows[0]["symbol"] == "IAM"


def test_backup_rejects_non_sqlite(tmp_path):
    settings = Settings(DATABASE_URL="postgresql://bot:pw@db/quant")
    with pytest.raises(ValueError, match="pg_dump"):
        create_backup(settings, dest=str(tmp_path))


def test_backup_missing_database(tmp_path):
    settings = Settings(DATABASE_URL=f"sqlite:///{tmp_path}/missing.db")
    with pytest.raises(FileNotFoundError):
        create_backup(settings, dest=str(tmp_path / "backups"))
