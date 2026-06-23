from __future__ import annotations

from datetime import datetime, timezone
import json

from sqlalchemy import create_engine, select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import sessionmaker

from ..models import MarketBar, OrderIntent, Signal
from .models import Base, MarketBarRecord, OrderRecord, PositionRecord, SignalRecord


class QuantBotRepository:
    def __init__(self, database_url: str) -> None:
        self.engine: Engine = create_engine(database_url, future=True)
        self.session_factory = sessionmaker(bind=self.engine, expire_on_commit=False, future=True)

    def create_schema(self) -> None:
        Base.metadata.create_all(self.engine)

    def save_market_bar(self, bar: MarketBar) -> int:
        with self.session_factory() as session:
            record = MarketBarRecord(
                symbol=bar.symbol,
                timestamp=bar.timestamp,
                open=bar.open,
                high=bar.high,
                low=bar.low,
                close=bar.close,
                volume=bar.volume,
            )
            session.add(record)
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

    def list_signals(self) -> list[dict[str, object]]:
        with self.session_factory() as session:
            result = session.execute(select(SignalRecord).order_by(SignalRecord.id.asc()))
            rows: list[dict[str, object]] = []
            for record in result.scalars():
                rows.append(
                    {
                        "symbol": record.symbol,
                        "direction": record.direction,
                        "confidence": record.confidence,
                        "price": record.price,
                        "metadata": json.loads(record.metadata_json),
                    }
                )
            return rows