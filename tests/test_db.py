from datetime import datetime, timedelta, timezone

from sqlalchemy import inspect, text

from quantbot.db.repository import QuantBotRepository
from quantbot.models import MarketBar, Signal, SignalDirection

TABLES = {"market_bars", "signals", "positions", "orders"}


def _bar(symbol="SPY", ts=None, close=100.0):
    return MarketBar(
        symbol=symbol,
        timestamp=ts or datetime(2026, 7, 10, tzinfo=timezone.utc),
        open=close - 1.0,
        high=close + 1.0,
        low=close - 2.0,
        close=close,
        volume=1_000_000.0,
    )


def test_migrate_fresh_database(tmp_path):
    repo = QuantBotRepository(f"sqlite:///{tmp_path}/fresh.db")
    repo.migrate()

    inspector = inspect(repo.engine)
    assert TABLES <= set(inspector.get_table_names())
    index_names = {ix["name"] for ix in inspector.get_indexes("signals")}
    assert "ix_signals_symbol_created" in index_names
    with repo.engine.connect() as conn:
        version = conn.execute(text("SELECT version_num FROM alembic_version")).scalar()
    assert version == "0002"

    repo.migrate()  # idempotent


def test_migrate_stamps_legacy_database(tmp_path):
    repo = QuantBotRepository(f"sqlite:///{tmp_path}/legacy.db")
    repo.create_schema()  # pre-Alembic path: tables exist, no version stamp
    repo.save_signal(Signal(symbol="ATW", direction=SignalDirection.LONG, confidence=0.5))

    repo.migrate()

    with repo.engine.connect() as conn:
        version = conn.execute(text("SELECT version_num FROM alembic_version")).scalar()
    assert version == "0002"
    assert repo.list_signals()[0]["symbol"] == "ATW"  # data survives


def test_market_bar_upsert(tmp_path):
    repo = QuantBotRepository(f"sqlite:///{tmp_path}/bars.db")
    repo.migrate()

    first_id = repo.save_market_bar(_bar(close=100.0))
    second_id = repo.save_market_bar(_bar(close=101.5))  # same symbol+timestamp

    assert first_id == second_id
    with repo.engine.connect() as conn:
        count, close = conn.execute(text("SELECT COUNT(*), MAX(close) FROM market_bars")).one()
    assert count == 1
    assert close == 101.5

    other_day = repo.save_market_bar(_bar(ts=datetime(2026, 7, 11, tzinfo=timezone.utc)))
    assert other_day != first_id


def test_list_signals_windowing(tmp_path):
    repo = QuantBotRepository(f"sqlite:///{tmp_path}/signals.db")
    repo.migrate()
    for i in range(5):
        repo.save_signal(Signal(symbol="SPY" if i % 2 == 0 else "QQQ",
                                direction=SignalDirection.LONG, confidence=0.1 * (i + 1)))

    recent = repo.list_signals(limit=2)
    assert len(recent) == 2
    assert recent[0]["confidence"] == 0.5  # most recent first

    spy_only = repo.list_signals(symbol="SPY")
    assert {row["symbol"] for row in spy_only} == {"SPY"}

    future = datetime.now(timezone.utc) + timedelta(days=1)
    assert repo.list_signals(since=future) == []


def test_sqlite_wal_mode(tmp_path):
    repo = QuantBotRepository(f"sqlite:///{tmp_path}/wal.db")
    repo.migrate()
    with repo.engine.connect() as conn:
        assert conn.execute(text("PRAGMA journal_mode")).scalar() == "wal"
