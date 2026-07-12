"""Swing-trading scanner: multi-day setups from trend, structure, and pullbacks.

`swing_setup` grades one symbol; `scan_universe` ranks a basket. Entries lean
on trend alignment (EMA20/EMA50 + ADX), pullback depth, and the nearest
support/resistance structure; exits are structure-based with an ATR fallback.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import pandas as pd

from ..models import SignalDirection
from .indicators import adx_series, atr_series, nearest_levels, rsi_series, support_resistance_levels

MIN_BARS = 40


@dataclass(slots=True)
class SwingSetup:
    symbol: str
    direction: SignalDirection
    score: float  # 0-100
    trend_strength: float  # ADX
    entry: float | None = None
    stop: float | None = None
    target: float | None = None
    risk_reward: float | None = None
    holding_period: str = "5-15 bars"
    levels: list[dict[str, float]] = field(default_factory=list)
    detail: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "symbol": self.symbol,
            "direction": self.direction.value,
            "score": round(self.score, 1),
            "trend_strength": round(self.trend_strength, 1),
            "entry": self.entry,
            "stop": self.stop,
            "target": self.target,
            "risk_reward": self.risk_reward,
            "holding_period": self.holding_period,
            "levels": self.levels,
            "detail": self.detail,
        }


def swing_setup(symbol: str, history: pd.DataFrame) -> SwingSetup:
    close = history["Close"].astype(float)
    high = history["High"].astype(float) if "High" in history else close
    low = history["Low"].astype(float) if "Low" in history else close

    if len(close) < MIN_BARS:
        return SwingSetup(symbol, SignalDirection.FLAT, 0.0, 0.0, detail={"reason": "insufficient history"})

    ema20 = close.ewm(span=20).mean()
    ema50 = close.ewm(span=50).mean()
    adx = float(adx_series(high, low, close).iloc[-1])
    rsi = float(rsi_series(close).iloc[-1])
    atr = float(atr_series(high, low, close).iloc[-1])
    last = float(close.iloc[-1])
    levels = support_resistance_levels(high, low, close)
    support, resistance = nearest_levels(levels)

    trend_up = float(ema20.iloc[-1]) > float(ema50.iloc[-1])
    trend_score = min(1.0, max(0.0, (adx - 15.0) / 25.0))  # 15 -> 0, 40+ -> 1

    # Pullback quality: in an uptrend, prefer price near EMA20 with RSI reset;
    # symmetric for downtrends.
    dist_ema = (last - float(ema20.iloc[-1])) / atr if atr > 0 else 0.0
    if trend_up:
        pullback = max(0.0, 1.0 - abs(dist_ema) / 2.0)
        rsi_ok = 1.0 if 35.0 <= rsi <= 60.0 else 0.5 if rsi < 70.0 else 0.1
        direction = SignalDirection.LONG
    else:
        pullback = max(0.0, 1.0 - abs(dist_ema) / 2.0)
        rsi_ok = 1.0 if 40.0 <= rsi <= 65.0 else 0.5 if rsi > 30.0 else 0.1
        direction = SignalDirection.SHORT

    structure = 0.5
    if direction is SignalDirection.LONG and support is not None:
        structure = min(1.0, support["touches"] / 4.0) if abs(support["distance_pct"]) < 5.0 else 0.3
    if direction is SignalDirection.SHORT and resistance is not None:
        structure = min(1.0, resistance["touches"] / 4.0) if abs(resistance["distance_pct"]) < 5.0 else 0.3

    score = 100.0 * (0.45 * trend_score + 0.30 * pullback * rsi_ok + 0.25 * structure)
    if adx < 18.0:  # no trend, no swing trade
        direction = SignalDirection.FLAT
        score = min(score, 25.0)

    setup = SwingSetup(
        symbol=symbol,
        direction=direction,
        score=score,
        trend_strength=adx,
        levels=levels,
        detail={
            "ema20": round(float(ema20.iloc[-1]), 4),
            "ema50": round(float(ema50.iloc[-1]), 4),
            "rsi": round(rsi, 1),
            "atr": round(atr, 4),
            "trend": "up" if trend_up else "down",
            "pullback_quality": round(pullback, 2),
        },
    )
    if direction is SignalDirection.FLAT:
        return setup

    sign = 1.0 if direction is SignalDirection.LONG else -1.0
    setup.entry = round(last, 4)
    if direction is SignalDirection.LONG and support is not None and support["level"] < last:
        setup.stop = round(min(support["level"] * 0.995, last - atr), 4)
    elif direction is SignalDirection.SHORT and resistance is not None and resistance["level"] > last:
        setup.stop = round(max(resistance["level"] * 1.005, last + atr), 4)
    else:
        setup.stop = round(last - sign * 2.0 * atr, 4)

    if direction is SignalDirection.LONG and resistance is not None and resistance["level"] > last:
        setup.target = round(resistance["level"], 4)
    elif direction is SignalDirection.SHORT and support is not None and support["level"] < last:
        setup.target = round(support["level"], 4)
    else:
        setup.target = round(last + sign * 3.0 * atr, 4)

    risk = abs(last - setup.stop)
    reward = abs(setup.target - last)
    setup.risk_reward = round(reward / risk, 2) if risk > 0 else None
    if setup.risk_reward is not None and setup.risk_reward < 1.0:
        setup.score *= 0.6  # poor asymmetry demotes the setup
        setup.detail["note"] = "risk-reward below 1:1"
    return setup


def scan_universe(histories: dict[str, pd.DataFrame], min_score: float = 40.0) -> list[dict[str, Any]]:
    """Rank swing setups across a basket, best first."""
    setups = []
    for symbol, history in histories.items():
        try:
            setup = swing_setup(symbol, history)
        except Exception:
            continue
        if setup.direction is not SignalDirection.FLAT and setup.score >= min_score:
            setups.append(setup.to_dict())
    setups.sort(key=lambda s: -s["score"])
    return setups
