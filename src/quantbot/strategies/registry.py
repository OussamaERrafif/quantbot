from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class StrategyRegistry:
    # Evidence-ranked set (docs/08): trend + carry dominate, a regime gate wraps
    # everything, mean reversion and oscillators are conditional overlays.
    _catalog: dict[str, dict[str, str]] = field(default_factory=lambda: {
        "cross_sectional_momentum": {
            "status": "core",
            "description": "Rank universe by vol-adjusted trailing return; long winners, short losers",
        },
        "time_series_momentum": {
            "status": "core",
            "description": "Vol-normalized trend signal with EMA crossover confirmation; dominates the ensemble score",
        },
        "carry_basis": {
            "status": "core",
            "description": "Futures-vs-spot basis carry (proxy until a term-structure feed): fade unusually steep contango, ride backwardation",
        },
        "regime_filter": {
            "status": "gate",
            "description": "Macro (FRED real yields, breakevens, dollar) + realized-vol state gate; scales or blocks other strategies, never trades",
        },
        "mean_reversion": {
            "status": "supporting",
            "description": "Bollinger z-score fade with optional ADF stationarity gate; conditional overlay, regime-gated",
        },
        "gold_silver_rv": {
            "status": "optional",
            "description": "Regime-gated relative value: trailing-window cointegration, conditional-vol residual, dollar-vol-parity legs, correlation-breakdown block",
        },
        "stochastic_oscillator": {
            "status": "confirmation",
            "description": "%K/%D crossover as confirmation-only tilt on ensemble confidence; never sets direction",
        },
        "news_sentiment": {
            "status": "supporting",
            "description": "Financial-lexicon (EN+FR) headline sentiment tilt on signal confidence",
        },
        "day_trading_suite": {
            "status": "supporting",
            "description": "Gap, breakout, volume-surge, momentum-burst, and reversal components with ATR trade plans; liquidity gate blocks thin names, shock gate blocks fading unresolved volatility, session-flatten guidance on every plan",
        },
        "strategic_macro_allocation": {
            "status": "supporting",
            "description": "Gold-first/silver-second monthly rebalance from macro stress flags (real yields, dollar, breakevens) with drawdown overlay and leverage cap",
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
