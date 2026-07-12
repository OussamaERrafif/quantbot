"""Insights engine: explainable, prioritized trading intelligence.

Combines the day-trading suite, swing scanner, unusual-activity detection,
and news sentiment into `Insight` records that each carry signal strength,
a confidence score, a risk level, supporting indicators, and a trade plan —
so every opportunity is explained, not just flagged.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Any

import numpy as np
import pandas as pd

from ..models import SignalDirection
from .daytrading import day_trade_setup
from .indicators import atr_series, rsi_series, volume_ratio
from .swing import swing_setup

RISK_LOW, RISK_MEDIUM, RISK_HIGH = "low", "medium", "high"


@dataclass(slots=True)
class Insight:
    symbol: str
    kind: str  # unusual-volume | gap | breakout | day-setup | swing-setup | overextension | sentiment
    direction: str
    headline: str
    explanation: str
    signal_strength: float  # 0-100
    confidence: float  # 0-1
    risk_level: str
    supporting: list[str] = field(default_factory=list)
    trade_plan: dict[str, Any] | None = None
    as_of: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat(timespec="seconds"))

    @property
    def priority(self) -> float:
        risk_discount = {RISK_LOW: 1.0, RISK_MEDIUM: 0.85, RISK_HIGH: 0.65}[self.risk_level]
        return self.signal_strength * self.confidence * risk_discount

    def to_dict(self) -> dict[str, Any]:
        payload = asdict(self)
        payload["signal_strength"] = round(self.signal_strength, 1)
        payload["confidence"] = round(self.confidence, 2)
        payload["priority"] = round(self.priority, 1)
        return payload


def _risk_from_vol(returns: pd.Series) -> str:
    vol = float(returns.dropna().tail(20).std(ddof=0)) * float(np.sqrt(252.0)) if len(returns) > 2 else 0.0
    if vol < 0.20:
        return RISK_LOW
    if vol < 0.40:
        return RISK_MEDIUM
    return RISK_HIGH


class InsightEngine:
    """Generates and ranks explainable insights for one symbol or a universe."""

    def __init__(self, day_score_floor: float = 35.0, swing_score_floor: float = 45.0) -> None:
        self.day_score_floor = day_score_floor
        self.swing_score_floor = swing_score_floor

    # ------------------------------------------------------------- per symbol

    def generate(
        self,
        symbol: str,
        history: pd.DataFrame,
        sentiment: dict[str, Any] | None = None,
    ) -> list[Insight]:
        close = history["Close"].astype(float)
        returns = close.pct_change()
        risk = _risk_from_vol(returns)
        insights: list[Insight] = []

        insights.extend(self._unusual_activity(symbol, history, risk))
        insights.extend(self._day_setup(symbol, history, risk))
        insights.extend(self._swing_setup(symbol, history, risk))
        insights.extend(self._overextension(symbol, history, risk))
        if sentiment:
            insights.extend(self._sentiment(symbol, sentiment, risk))
        return insights

    def scan(
        self,
        histories: dict[str, pd.DataFrame],
        sentiments: dict[str, dict[str, Any]] | None = None,
        limit: int = 20,
    ) -> list[dict[str, Any]]:
        """Universe scan, ranked by priority (strength x confidence, risk-discounted)."""
        all_insights: list[Insight] = []
        for symbol, history in histories.items():
            try:
                all_insights.extend(
                    self.generate(symbol, history, (sentiments or {}).get(symbol))
                )
            except Exception:
                continue
        all_insights.sort(key=lambda i: -i.priority)
        return [insight.to_dict() for insight in all_insights[:limit]]

    # ------------------------------------------------------------- detectors

    def _unusual_activity(self, symbol: str, history: pd.DataFrame, risk: str) -> list[Insight]:
        if "Volume" not in history:
            return []
        ratio = volume_ratio(history["Volume"])
        if ratio < 2.5:
            return []
        close = history["Close"].astype(float)
        move = float(close.iloc[-1] / close.iloc[-2] - 1.0) * 100.0 if len(close) >= 2 else 0.0
        direction = "long" if move > 0 else "short" if move < 0 else "flat"
        return [
            Insight(
                symbol=symbol,
                kind="unusual-volume",
                direction=direction,
                headline=f"{symbol}: volume {ratio:.1f}x the 20-bar average",
                explanation=(
                    f"Last bar traded {ratio:.1f}x normal volume with a {move:+.2f}% move. "
                    "Abnormal participation often precedes continuation or marks event-driven repricing; "
                    "check the news feed for a catalyst before acting."
                ),
                signal_strength=min(100.0, 30.0 + (ratio - 2.5) * 20.0),
                confidence=0.6,
                risk_level=RISK_HIGH if abs(move) > 5.0 else risk,
                supporting=[f"volume_ratio={ratio:.2f}", f"bar_move={move:+.2f}%"],
            )
        ]

    def _day_setup(self, symbol: str, history: pd.DataFrame, risk: str) -> list[Insight]:
        setup = day_trade_setup(symbol, history)
        if setup.direction is SignalDirection.FLAT or setup.score < self.day_score_floor:
            return []
        active = [c for c in setup.components if abs(c.score) >= 0.2]
        supporting = [f"{c.name}={c.score:+.2f}" for c in active]
        top = max(active, key=lambda c: abs(c.score)).name if active else "momentum"
        return [
            Insight(
                symbol=symbol,
                kind="day-setup",
                direction=setup.direction.value,
                headline=f"{symbol}: {setup.direction.value} day-trade setup ({top}-led), score {setup.score:.0f}/100",
                explanation=(
                    f"{len(active)} of 5 day-trading components agree on {setup.direction.value}. "
                    f"Leading driver: {top}. Plan is ATR-based with "
                    f"{setup.risk_reward or '—'}:1 reward-to-risk."
                ),
                signal_strength=setup.score,
                confidence=min(0.9, 0.35 + 0.15 * len(active)),
                risk_level=risk,
                supporting=supporting,
                trade_plan={
                    "entry": setup.entry,
                    "stop": setup.stop,
                    "target": setup.target,
                    "risk_reward": setup.risk_reward,
                    "horizon": "intraday to 2 days",
                },
            )
        ]

    def _swing_setup(self, symbol: str, history: pd.DataFrame, risk: str) -> list[Insight]:
        setup = swing_setup(symbol, history)
        if setup.direction is SignalDirection.FLAT or setup.score < self.swing_score_floor:
            return []
        return [
            Insight(
                symbol=symbol,
                kind="swing-setup",
                direction=setup.direction.value,
                headline=(
                    f"{symbol}: {setup.detail.get('trend', '?')}-trend swing entry, "
                    f"ADX {setup.trend_strength:.0f}, score {setup.score:.0f}/100"
                ),
                explanation=(
                    f"Trend is {setup.detail.get('trend')} (EMA20 vs EMA50) with ADX {setup.trend_strength:.0f}; "
                    f"pullback quality {setup.detail.get('pullback_quality')} and structure-based exits. "
                    f"Stop uses the nearest level; target is the opposing level or 3 ATR."
                ),
                signal_strength=setup.score,
                confidence=min(0.85, 0.4 + setup.trend_strength / 100.0),
                risk_level=risk,
                supporting=[
                    f"adx={setup.trend_strength:.1f}",
                    f"rsi={setup.detail.get('rsi')}",
                    f"levels={len(setup.levels)}",
                ],
                trade_plan={
                    "entry": setup.entry,
                    "stop": setup.stop,
                    "target": setup.target,
                    "risk_reward": setup.risk_reward,
                    "horizon": setup.holding_period,
                },
            )
        ]

    def _overextension(self, symbol: str, history: pd.DataFrame, risk: str) -> list[Insight]:
        close = history["Close"].astype(float)
        high = history["High"].astype(float) if "High" in history else close
        low = history["Low"].astype(float) if "Low" in history else close
        if len(close) < 20:
            return []
        rsi = float(rsi_series(close).iloc[-1])
        atr = float(atr_series(high, low, close).iloc[-1])
        ema20 = float(close.ewm(span=20).mean().iloc[-1])
        stretch = (float(close.iloc[-1]) - ema20) / atr if atr > 0 else 0.0
        if abs(stretch) < 2.5 or not (rsi >= 75.0 or rsi <= 25.0):
            return []
        side = "short" if stretch > 0 else "long"
        return [
            Insight(
                symbol=symbol,
                kind="overextension",
                direction=side,
                headline=f"{symbol}: {abs(stretch):.1f} ATR from EMA20 with RSI {rsi:.0f} — mean-reversion risk",
                explanation=(
                    "Price is stretched far from its 20-bar mean while RSI sits in an exhaustion zone. "
                    "Statistically these conditions favor consolidation or a snap-back; tighten stops on "
                    "trend positions or consider a contrarian scalp with strict risk."
                ),
                signal_strength=min(100.0, abs(stretch) * 20.0),
                confidence=0.55,
                risk_level=RISK_HIGH,
                supporting=[f"stretch_atr={stretch:+.2f}", f"rsi={rsi:.1f}"],
            )
        ]

    def _sentiment(self, symbol: str, sentiment: dict[str, Any], risk: str) -> list[Insight]:
        score = sentiment.get("score")
        articles = int(sentiment.get("articles", 0) or 0)
        if score is None or abs(float(score)) < 0.35 or articles < 2:
            return []
        score_f = float(score)
        side = "long" if score_f > 0 else "short"
        return [
            Insight(
                symbol=symbol,
                kind="sentiment",
                direction=side,
                headline=f"{symbol}: news flow is {sentiment.get('label', 'n/a')} ({score_f:+.2f} across {articles} items)",
                explanation=(
                    "Aggregated headline sentiment is strongly one-sided. Sentiment alone is a weak "
                    "standalone signal — treat it as a tilt that strengthens same-direction technical setups."
                ),
                signal_strength=min(100.0, abs(score_f) * 80.0),
                confidence=min(0.6, 0.3 + articles * 0.05),
                risk_level=risk,
                supporting=[f"sentiment={score_f:+.2f}", f"articles={articles}"],
            )
        ]
