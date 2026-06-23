from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum


class SignalDirection(str, Enum):
    LONG = "long"
    SHORT = "short"
    FLAT = "flat"


@dataclass(slots=True)
class MarketBar:
    symbol: str
    timestamp: datetime
    open: float
    high: float
    low: float
    close: float
    volume: float


@dataclass(slots=True)
class Signal:
    symbol: str
    direction: SignalDirection
    confidence: float
    price: float | None = None
    metadata: dict[str, str] = field(default_factory=dict)


@dataclass(slots=True)
class OrderIntent:
    symbol: str
    direction: SignalDirection
    quantity: float
    order_type: str = "limit"
    limit_price: float | None = None


@dataclass(slots=True)
class PortfolioState:
    cash: float
    equity: float
    exposure: float
    drawdown: float
