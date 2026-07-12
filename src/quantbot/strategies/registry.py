from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class StrategyRegistry:
    # Minimal institutional set: one core alpha family, one optional stat-arb,
    # plus the supporting single-asset signals used by the daily workflow.
    _catalog: dict[str, dict[str, str]] = field(default_factory=lambda: {
        "cross_sectional_momentum": {
            "status": "core",
            "description": "Rank universe by vol-adjusted trailing return; long winners, short losers",
        },
        "time_series_momentum": {
            "status": "supporting",
            "description": "Vol-normalized trend signal with EMA crossover confirmation",
        },
        "mean_reversion": {
            "status": "supporting",
            "description": "Bollinger z-score fade with optional ADF stationarity gate",
        },
        "pairs_trading": {
            "status": "optional",
            "description": "Engle-Granger cointegration spread reversion, market neutral",
        },
        "stochastic_oscillator": {
            "status": "supporting",
            "description": "%K/%D crossover in oversold/overbought zones, used by the live trader",
        },
        "news_sentiment": {
            "status": "supporting",
            "description": "Financial-lexicon headline sentiment tilt on signal confidence",
        },
        "day_trading_suite": {
            "status": "supporting",
            "description": "Gap, breakout, volume-surge, momentum-burst, and reversal components with ATR trade plans",
        },
        "swing_scanner": {
            "status": "supporting",
            "description": "Multi-day setups from EMA20/50 trend, ADX strength, and support/resistance structure",
        },
        "insights_engine": {
            "status": "supporting",
            "description": "Ranked, explainable opportunities with confidence, risk level, and trade plan",
        },
    })

    def names(self) -> list[str]:
        return list(self._catalog)

    def catalog(self) -> dict[str, dict[str, str]]:
        return {name: dict(meta) for name, meta in self._catalog.items()}

    def count(self) -> int:
        return len(self._catalog)
