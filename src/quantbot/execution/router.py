from __future__ import annotations

from dataclasses import dataclass

from ..models import OrderIntent, Signal, SignalDirection
from ..settings import Settings


@dataclass(slots=True)
class OrderRouter:
    settings: Settings

    def venue(self) -> str:
        return "alpaca-paper" if self.settings.paper_trading else "alpaca-live"

    def build_order(self, signal: Signal, quantity: float) -> OrderIntent:
        if signal.direction is SignalDirection.FLAT:
            raise ValueError("Cannot build an order for a flat signal")

        return OrderIntent(
            symbol=signal.symbol,
            direction=signal.direction,
            quantity=quantity,
            order_type="limit",
            limit_price=signal.price,
        )
