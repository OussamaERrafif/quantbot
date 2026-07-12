"""Trading intelligence: day-trading signals, swing scanner, and the insights engine."""

from .daytrading import day_trade_setup
from .insights import Insight, InsightEngine
from .swing import swing_setup

__all__ = ["day_trade_setup", "swing_setup", "Insight", "InsightEngine"]
