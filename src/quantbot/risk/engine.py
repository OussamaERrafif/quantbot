from __future__ import annotations

from dataclasses import dataclass

from ..models import PortfolioState, Signal
from ..settings import Settings


@dataclass(slots=True)
class RiskEngine:
    settings: Settings

    def risk_limits(self) -> dict[str, float | bool]:
        return {
            "paper_trading": self.settings.paper_trading,
            "target_annual_vol": self.settings.target_annual_vol,
            "max_daily_loss": self.settings.daily_loss_limit,
            "max_drawdown": self.settings.max_drawdown_limit,
            "max_position_size": self.settings.max_position_size,
            "max_leverage": self.settings.max_leverage,
            "max_gross_exposure": self.settings.max_gross_exposure,
            "max_net_exposure": self.settings.max_net_exposure,
            "max_sector_exposure": self.settings.max_sector_exposure,
        }

    def should_halt(self, portfolio: PortfolioState, daily_pnl_pct: float = 0.0) -> bool:
        limits = self.risk_limits()
        if portfolio.drawdown >= float(limits["max_drawdown"]):
            return True
        if portfolio.exposure >= float(limits["max_leverage"]):
            return True
        return daily_pnl_pct <= -float(limits["max_daily_loss"])

    def position_fraction(self, confidence: float, realized_volatility: float) -> float:
        # Volatility targeting: size inversely to realized vol so each position
        # contributes roughly the same risk, then cap by the per-asset limit.
        limits = self.risk_limits()
        volatility_floor = max(realized_volatility, 0.01)
        scaled_confidence = min(max(confidence, 0.0), 1.0)
        raw_fraction = (float(limits["target_annual_vol"]) / volatility_floor) * scaled_confidence
        return min(float(limits["max_position_size"]), raw_fraction)

    def strategy_stop_scalar(self, trailing_sharpe: float | None, threshold: float = 0.5) -> float:
        # Signal stability filter: pause the strategy when its own recent
        # performance degrades. None means not enough history to judge.
        if trailing_sharpe is None:
            return 1.0
        return 0.0 if trailing_sharpe < threshold else 1.0

    def regime_scalar(self, vol_percentile: float) -> float:
        # Low vol -> full risk; high vol -> scale down; extreme vol -> cash
        if vol_percentile <= 0.7:
            return 1.0
        if vol_percentile >= 0.95:
            return 0.0
        return (0.95 - vol_percentile) / 0.25

    def is_actionable(self, signal: Signal) -> bool:
        return signal.confidence > 0.0 and signal.direction.value != "flat"
