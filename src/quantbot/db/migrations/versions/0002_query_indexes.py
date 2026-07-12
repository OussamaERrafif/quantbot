"""Composite query indexes + market_bars dedupe/uniqueness.

- (symbol, created_at) on signals and orders: recent-by-symbol dashboards.
- Unique (symbol, timestamp) on market_bars: reruns upsert instead of
  duplicating; pre-existing duplicates keep only the newest row.

`if_not_exists` keeps this idempotent for databases whose tables were built
by the post-Alembic `create_schema()` (which already includes these indexes).

Revision ID: 0002
Revises: 0001
"""

from __future__ import annotations

from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "DELETE FROM market_bars WHERE id NOT IN "
        "(SELECT MAX(id) FROM market_bars GROUP BY symbol, timestamp)"
    )
    op.create_index(
        "uq_market_bars_symbol_ts", "market_bars", ["symbol", "timestamp"],
        unique=True, if_not_exists=True,
    )
    op.create_index(
        "ix_signals_symbol_created", "signals", ["symbol", "created_at"],
        if_not_exists=True,
    )
    op.create_index(
        "ix_orders_symbol_created", "orders", ["symbol", "created_at"],
        if_not_exists=True,
    )


def downgrade() -> None:
    op.drop_index("ix_orders_symbol_created", table_name="orders")
    op.drop_index("ix_signals_symbol_created", table_name="signals")
    op.drop_index("uq_market_bars_symbol_ts", table_name="market_bars")
