"""Execution backends for the live trader.

PaperBroker fills orders instantly at the live market price (plus slippage),
tracks signed positions, average cost, realized PnL, cash, and equity in the
local DB + state store. AlpacaBroker submits the same orders to Alpaca's API
(paper or live URL per settings) when credentials are configured.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any, cast

from ..models import OrderIntent, PortfolioState, SignalDirection
from ..settings import Settings

logger = logging.getLogger("quantbot.execution")

DEFAULT_SLIPPAGE_BPS = 2.0


@dataclass(slots=True)
class Fill:
    symbol: str
    side: str
    quantity: float
    price: float
    order_id: int | str | None
    venue: str


class PaperBroker:
    """Instant-fill simulator backed by the positions table and state store."""

    def __init__(self, settings: Settings, repository: Any, state_store: Any) -> None:
        self.settings = settings
        self.repository = repository
        self.state_store = state_store
        self.repository.create_schema()

    # ------------------------------------------------------------ portfolio

    def portfolio(self) -> PortfolioState:
        stored = self.state_store.load_portfolio_state()
        if stored is not None:
            return stored
        equity = self.settings.starting_equity
        return PortfolioState(cash=equity, equity=equity, exposure=0.0, drawdown=0.0)

    def positions(self) -> dict[str, dict[str, Any]]:
        return {str(row["symbol"]): row for row in self.repository.list_positions()}

    def position_quantity(self, symbol: str) -> float:
        row = self.positions().get(symbol)
        return float(row["quantity"]) if row else 0.0

    # ------------------------------------------------------------ execution

    def execute(self, order: OrderIntent, market_price: float) -> Fill:
        if market_price <= 0.0:
            raise ValueError(f"invalid market price {market_price} for {order.symbol}")

        signed_qty = order.quantity if order.direction is SignalDirection.LONG else -order.quantity
        slip = market_price * DEFAULT_SLIPPAGE_BPS / 10_000.0
        fill_price = market_price + slip if signed_qty > 0 else market_price - slip

        old = self.positions().get(order.symbol, {"quantity": 0.0, "avg_price": 0.0, "realized_pnl": 0.0})
        old_qty = float(old["quantity"])
        old_avg = float(old["avg_price"])
        realized = float(old["realized_pnl"])

        new_qty = old_qty + signed_qty
        if old_qty * signed_qty >= 0:
            # extending (or opening) a position: blend the average cost
            total = abs(old_qty) + abs(signed_qty)
            new_avg = (abs(old_qty) * old_avg + abs(signed_qty) * fill_price) / total if total else 0.0
        else:
            # reducing / flipping: realize PnL on the closed portion
            closed = min(abs(signed_qty), abs(old_qty))
            direction = 1.0 if old_qty > 0 else -1.0
            realized += closed * (fill_price - old_avg) * direction
            new_avg = old_avg if abs(new_qty) > 1e-9 and abs(signed_qty) < abs(old_qty) else fill_price
            if abs(new_qty) < 1e-9:
                new_avg = 0.0

        portfolio = self.portfolio()
        cash = portfolio.cash - signed_qty * fill_price

        self.repository.upsert_position(order.symbol, new_qty, new_avg, realized)
        order_id = self.repository.save_order(order, status="filled")
        self._save_portfolio(cash)

        logger.info(
            "paper fill: %s %s %.4f @ %.2f (position %.4f -> %.4f)",
            order.direction.value, order.symbol, order.quantity, fill_price, old_qty, new_qty,
        )
        return Fill(order.symbol, order.direction.value, order.quantity, fill_price, order_id, "paper")

    # ------------------------------------------------------------ accounting

    def mark_to_market(self, prices: dict[str, float]) -> PortfolioState:
        """Recompute equity/exposure from current prices and persist the snapshot."""
        portfolio = self.portfolio()
        positions = self.positions()

        market_value = 0.0
        gross = 0.0
        for symbol, row in positions.items():
            price = prices.get(symbol)
            if price is None or price <= 0:
                price = float(row["avg_price"])
            market_value += float(row["quantity"]) * price
            gross += abs(float(row["quantity"])) * price

        equity = portfolio.cash + market_value
        stored_peak = self.state_store.get("portfolio:peak_equity")
        peak = max(equity, float(stored_peak["v"])) if stored_peak else equity
        self.state_store.set("portfolio:peak_equity", {"v": peak})
        drawdown = (peak - equity) / peak if peak > 0 else 0.0
        exposure = gross / equity if equity > 0 else 0.0

        state = PortfolioState(cash=portfolio.cash, equity=equity, exposure=exposure, drawdown=drawdown)
        self.state_store.save_portfolio_state(state)
        return state

    def _save_portfolio(self, cash: float) -> None:
        current = self.portfolio()
        self.state_store.save_portfolio_state(
            PortfolioState(cash=cash, equity=current.equity, exposure=current.exposure, drawdown=current.drawdown)
        )


class AlpacaBroker:
    """Routes orders to Alpaca via alpaca-py (paper unless configured live)."""

    def __init__(self, settings: Settings) -> None:
        from alpaca.trading.client import TradingClient

        self.settings = settings
        paper = settings.paper_trading or "paper" in settings.alpaca_base_url
        self.api = TradingClient(settings.alpaca_api_key, settings.alpaca_api_secret, paper=paper)

    def position_quantity(self, symbol: str) -> float:
        try:
            position = cast(Any, self.api.get_open_position(symbol))
            return float(position.qty)
        except Exception:
            return 0.0

    def execute(self, order: OrderIntent, market_price: float) -> Fill:
        from alpaca.trading.enums import OrderSide, TimeInForce
        from alpaca.trading.requests import MarketOrderRequest

        side = OrderSide.BUY if order.direction is SignalDirection.LONG else OrderSide.SELL
        submitted = cast(Any, self.api.submit_order(
            MarketOrderRequest(
                symbol=order.symbol,
                qty=round(order.quantity, 4),
                side=side,
                time_in_force=TimeInForce.DAY,
            )
        ))
        logger.info(
            "alpaca order submitted: %s %s %.4f (id %s)",
            side.value, order.symbol, order.quantity, submitted.id,
        )
        return Fill(order.symbol, order.direction.value, order.quantity, market_price, str(submitted.id), "alpaca")
