from __future__ import annotations

from dataclasses import dataclass

from ..models import Signal, SignalDirection
from ..risk.engine import RiskEngine


@dataclass(slots=True)
class PortfolioAllocator:
    risk_engine: RiskEngine

    def target_fraction(self, signal: Signal, realized_volatility: float) -> float:
        if signal.direction is SignalDirection.FLAT:
            return 0.0

        return self.risk_engine.position_fraction(signal.confidence, realized_volatility)

    def target_quantity(self, signal: Signal, price: float, realized_volatility: float, equity: float) -> float:
        if price <= 0.0:
            return 0.0

        fraction = self.target_fraction(signal, realized_volatility)
        notional = equity * fraction
        return round(notional / price, 6)

    def apply_portfolio_caps(
        self,
        fractions: dict[str, float],
        directions: dict[str, SignalDirection],
        sectors: dict[str, str] | None = None,
    ) -> dict[str, float]:
        # Portfolio-level enforcement on unsigned per-asset fractions:
        # sector cap, then net exposure cap, then gross exposure cap.
        limits = self.risk_engine.risk_limits()
        adjusted = {symbol: max(0.0, fraction) for symbol, fraction in fractions.items()}

        max_sector = float(limits["max_sector_exposure"])
        if sectors and max_sector > 0.0:
            sector_totals: dict[str, float] = {}
            for symbol, fraction in adjusted.items():
                sector = sectors.get(symbol, "unclassified")
                sector_totals[sector] = sector_totals.get(sector, 0.0) + fraction
            for sector, total in sector_totals.items():
                if total > max_sector:
                    scale = max_sector / total
                    for symbol in adjusted:
                        if sectors.get(symbol, "unclassified") == sector:
                            adjusted[symbol] *= scale

        max_net = float(limits["max_net_exposure"])
        long_total = sum(
            fraction for symbol, fraction in adjusted.items()
            if directions.get(symbol) is SignalDirection.LONG
        )
        short_total = sum(
            fraction for symbol, fraction in adjusted.items()
            if directions.get(symbol) is SignalDirection.SHORT
        )
        net = long_total - short_total
        if max_net > 0.0 and abs(net) > max_net:
            if net > 0 and long_total > 0:
                scale = (short_total + max_net) / long_total
                side = SignalDirection.LONG
            else:
                scale = (long_total + max_net) / short_total
                side = SignalDirection.SHORT
            for symbol in adjusted:
                if directions.get(symbol) is side:
                    adjusted[symbol] *= scale

        max_gross = float(limits["max_gross_exposure"])
        gross = sum(adjusted.values())
        if max_gross > 0.0 and gross > max_gross:
            scale = max_gross / gross
            adjusted = {symbol: fraction * scale for symbol, fraction in adjusted.items()}

        return adjusted