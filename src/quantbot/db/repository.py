from __future__ import annotations

from datetime import datetime, timezone
import json
import logging
from pathlib import Path

from sqlalchemy import create_engine, event, inspect, select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import sessionmaker

from ..models import MarketBar, OrderIntent, Signal
from .models import Base, MarketBarRecord, OrderRecord, PositionRecord, SignalRecord

logger = logging.getLogger("quantbot.db")

MIGRATIONS_DIR = Path(__file__).resolve().parent / "migrations"
LEGACY_BASELINE_REVISION = "0001"


class QuantBotRepository:
    def __init__(self, database_url: str) -> None:
        self.database_url = database_url
        self.engine: Engine = create_engine(database_url, future=True)
        if database_url.startswith("sqlite"):
            # WAL lets the web server and trader share one file without
            # `database is locked` errors; harmless for in-memory DBs.
            @event.listens_for(self.engine, "connect")
            def _set_sqlite_pragmas(dbapi_connection, _record):  # pragma: no cover - driver hook
                cursor = dbapi_connection.cursor()
                cursor.execute("PRAGMA journal_mode=WAL")
                cursor.close()

        self.session_factory = sessionmaker(bind=self.engine, expire_on_commit=False, future=True)

    def create_schema(self) -> None:
        Base.metadata.create_all(self.engine)

    def migrate(self) -> None:
        """Bring the database to the latest Alembic revision.

        Databases created before Alembic adoption (via `create_schema`) have
        tables but no version stamp — stamp those at the baseline so only the
        newer migrations apply.
        """
        from alembic import command
        from alembic.config import Config

        config = Config()
        config.set_main_option("script_location", str(MIGRATIONS_DIR))
        # escape %: ConfigParser would treat it as interpolation
        config.set_main_option("sqlalchemy.url", self.database_url.replace("%", "%%"))

        inspector = inspect(self.engine)
        if not inspector.has_table("alembic_version") and inspector.has_table("signals"):
            logger.info("legacy schema detected; stamping baseline revision %s", LEGACY_BASELINE_REVISION)
            command.stamp(config, LEGACY_BASELINE_REVISION)
        command.upgrade(config, "head")

    def save_market_bar(self, bar: MarketBar) -> int:
        # Upsert on (symbol, timestamp): re-running a workflow on the same
        # session updates the bar instead of accumulating duplicates.
        with self.session_factory() as session:
            record = session.execute(
                select(MarketBarRecord).where(
                    MarketBarRecord.symbol == bar.symbol,
                    MarketBarRecord.timestamp == bar.timestamp,
                )
            ).scalar_one_or_none()
            if record is None:
                record = MarketBarRecord(symbol=bar.symbol, timestamp=bar.timestamp)
                session.add(record)
            record.open = bar.open
            record.high = bar.high
            record.low = bar.low
            record.close = bar.close
            record.volume = bar.volume
            session.commit()
            return record.id

    def save_signal(self, signal: Signal) -> int:
        with self.session_factory() as session:
            record = SignalRecord(
                symbol=signal.symbol,
                direction=signal.direction.value,
                confidence=signal.confidence,
                price=signal.price,
                metadata_json=json.dumps(signal.metadata, sort_keys=True),
                created_at=datetime.now(timezone.utc),
            )
            session.add(record)
            session.commit()
            return record.id

    def save_order(self, order: OrderIntent, status: str = "queued") -> int:
        with self.session_factory() as session:
            record = OrderRecord(
                symbol=order.symbol,
                direction=order.direction.value,
                quantity=order.quantity,
                order_type=order.order_type,
                limit_price=order.limit_price,
                status=status,
                created_at=datetime.now(timezone.utc),
            )
            session.add(record)
            session.commit()
            return record.id

    def upsert_position(
        self, symbol: str, quantity: float, avg_price: float, realized_pnl: float
    ) -> None:
        with self.session_factory() as session:
            record = session.execute(
                select(PositionRecord).where(PositionRecord.symbol == symbol)
            ).scalar_one_or_none()
            if record is None:
                record = PositionRecord(
                    symbol=symbol,
                    quantity=quantity,
                    avg_price=avg_price,
                    realized_pnl=realized_pnl,
                    updated_at=datetime.now(timezone.utc),
                )
                session.add(record)
            else:
                record.quantity = quantity
                record.avg_price = avg_price
                record.realized_pnl = realized_pnl
                record.updated_at = datetime.now(timezone.utc)
            session.commit()

    def list_positions(self, include_flat: bool = False) -> list[dict[str, object]]:
        with self.session_factory() as session:
            result = session.execute(select(PositionRecord).order_by(PositionRecord.symbol))
            rows = []
            for record in result.scalars():
                if not include_flat and abs(record.quantity) < 1e-9:
                    continue
                rows.append(
                    {
                        "symbol": record.symbol,
                        "quantity": record.quantity,
                        "avg_price": record.avg_price,
                        "realized_pnl": record.realized_pnl,
                        "updated_at": record.updated_at.isoformat() if record.updated_at else None,
                    }
                )
            return rows

    def list_orders(self, limit: int = 50) -> list[dict[str, object]]:
        with self.session_factory() as session:
            result = session.execute(
                select(OrderRecord).order_by(OrderRecord.id.desc()).limit(limit)
            )
            return [
                {
                    "id": record.id,
                    "symbol": record.symbol,
                    "side": record.direction,
                    "quantity": record.quantity,
                    "filled_quantity": None,
                    "filled_avg_price": None,
                    "order_type": record.order_type,
                    "limit_price": record.limit_price,
                    "status": record.status,
                    "created_at": record.created_at.isoformat() if record.created_at else None,
                }
                for record in result.scalars()
            ]

    def list_signals(
        self,
        symbol: str | None = None,
        since: datetime | None = None,
        limit: int = 500,
    ) -> list[dict[str, object]]:
        """Most-recent-first signal window; unbounded scans are not offered."""
        with self.session_factory() as session:
            query = select(SignalRecord).order_by(SignalRecord.id.desc()).limit(max(1, limit))
            if symbol is not None:
                query = query.where(SignalRecord.symbol == symbol)
            if since is not None:
                query = query.where(SignalRecord.created_at >= since)
            result = session.execute(query)
            rows: list[dict[str, object]] = []
            for record in result.scalars():
                rows.append(
                    {
                        "symbol": record.symbol,
                        "direction": record.direction,
                        "confidence": record.confidence,
                        "price": record.price,
                        "created_at": record.created_at.isoformat() if record.created_at else None,
                        "metadata": json.loads(record.metadata_json),
                    }
                )
            return rows