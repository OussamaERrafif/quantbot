"""Day-trading signal suite: gap, breakout, volume surge, momentum, reversal.

Each component scores a daily OHLCV history in [-1, 1] (sign = direction,
magnitude = strength). `day_trade_setup` aggregates them into a 0-100 trade
score with an ATR-based trade plan (entry / stop / target / risk-reward).

Gates (docs/08 N4/N5): a liquidity gate blocks setups on thin names; a shock
gate blocks the reversal (fade) component while a volatility shock is
unresolved — breakouts may trade *with* a shock, fades may not — and every
directional plan carries session-flatten guidance.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import numpy as np
import pandas as pd

from ..models import SignalDirection
from .indicators import atr_series, rsi_series, volume_ratio

MIN_BARS = 15


@dataclass(slots=True)
class Component:
    name: str
    score: float  # [-1, 1], sign = direction
    detail: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class TradeSetup:
    symbol: str
    direction: SignalDirection
    score: float  # 0-100
    components: list[Component]
    entry: float | None = None
    stop: float | None = None
    target: float | None = None
    risk_reward: float | None = None
    gates: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        payload = {
            "symbol": self.symbol,
            "direction": self.direction.value,
            "score": round(self.score, 1),
            "entry": self.entry,
            "stop": self.stop,
            "target": self.target,
            "risk_reward": self.risk_reward,
            "components": {
                c.name: {"score": round(c.score, 3), **c.detail} for c in self.components
            },
            "gates": self.gates,
        }
        if self.direction is not SignalDirection.FLAT:
            # Intraday setups do not carry overnight risk (docs/08 N4)
            payload["flatten_by"] = "session close"
        return payload


def _ohlcv(history: pd.DataFrame) -> tuple[pd.Series, pd.Series, pd.Series, pd.Series, pd.Series]:
    close = history["Close"].astype(float)
    high = history["High"].astype(float) if "High" in history else close
    low = history["Low"].astype(float) if "Low" in history else close
    open_ = history["Open"].astype(float) if "Open" in history else close
    volume = history["Volume"].astype(float) if "Volume" in history else pd.Series(0.0, index=close.index)
    return open_, high, low, close, volume


def gap_component(history: pd.DataFrame) -> Component:
    """Overnight gap vs ATR. Large gap + follow-through -> continuation;
    large gap faded intraday -> exhaustion (contrarian)."""
    open_, high, low, close, _ = _ohlcv(history)
    if len(close) < 2:
        return Component("gap", 0.0)

    prev_close = float(close.iloc[-2])
    today_open = float(open_.iloc[-1])
    last = float(close.iloc[-1])
    atr = float(atr_series(high, low, close).iloc[-1]) if len(close) >= MIN_BARS else 0.0
    if prev_close <= 0.0 or atr <= 0.0 or not np.isfinite(atr):
        return Component("gap", 0.0, {"gap_pct": 0.0})

    gap = today_open - prev_close
    gap_pct = gap / prev_close * 100.0
    gap_atr = gap / atr
    if abs(gap_atr) < 0.5:  # not a meaningful gap
        return Component("gap", 0.0, {"gap_pct": round(gap_pct, 2)})

    filled = (last - today_open) * np.sign(gap) < 0  # price moved back into the gap
    strength = float(min(1.0, abs(gap_atr) / 2.0))
    score = -np.sign(gap) * strength * 0.6 if filled else np.sign(gap) * strength
    return Component(
        "gap",
        float(score),
        {
            "gap_pct": round(gap_pct, 2),
            "gap_vs_atr": round(gap_atr, 2),
            "mode": "fade" if filled else "gap-and-go",
        },
    )


def breakout_component(history: pd.DataFrame, lookback: int = 20) -> Component:
    """Close beyond the prior `lookback`-bar range, scaled by penetration/ATR
    and confirmed by volume."""
    _, high, low, close, volume = _ohlcv(history)
    if len(close) < lookback + 2:
        return Component("breakout", 0.0)

    prior_high = float(high.iloc[-lookback - 1 : -1].max())
    prior_low = float(low.iloc[-lookback - 1 : -1].min())
    last = float(close.iloc[-1])
    atr = float(atr_series(high, low, close).iloc[-1])
    if atr <= 0.0 or not np.isfinite(atr):
        return Component("breakout", 0.0)

    vol_conf = min(1.5, max(0.5, volume_ratio(volume)))
    if last > prior_high:
        raw = min(1.0, (last - prior_high) / atr) * (vol_conf / 1.5)
        return Component("breakout", raw, {"broke": "high", "level": round(prior_high, 4), "volume_x": round(vol_conf, 2)})
    if last < prior_low:
        raw = min(1.0, (prior_low - last) / atr) * (vol_conf / 1.5)
        return Component("breakout", -raw, {"broke": "low", "level": round(prior_low, 4), "volume_x": round(vol_conf, 2)})
    return Component("breakout", 0.0, {"range_high": round(prior_high, 4), "range_low": round(prior_low, 4)})


def volume_surge_component(history: pd.DataFrame, window: int = 20, threshold: float = 2.0) -> Component:
    """Volume >= threshold x average is unusual; direction from the bar's move."""
    _, _, _, close, volume = _ohlcv(history)
    ratio = volume_ratio(volume, window=window)
    if ratio < threshold or len(close) < 2:
        return Component("volume_surge", 0.0, {"volume_x": round(ratio, 2)})

    bar_return = float(close.iloc[-1] / close.iloc[-2] - 1.0)
    strength = min(1.0, (ratio - 1.0) / 4.0)
    return Component(
        "volume_surge",
        float(np.sign(bar_return) * strength),
        {"volume_x": round(ratio, 2), "bar_return_pct": round(bar_return * 100.0, 2)},
    )


def momentum_component(history: pd.DataFrame, lookback: int = 10) -> Component:
    """Short-horizon rate of change normalized by ATR, gated by RSI zone."""
    _, high, low, close, _ = _ohlcv(history)
    if len(close) < max(lookback + 1, MIN_BARS):
        return Component("momentum", 0.0)

    roc = float(close.iloc[-1] - close.iloc[-lookback - 1])
    atr = float(atr_series(high, low, close).iloc[-1])
    if atr <= 0.0 or not np.isfinite(atr):
        return Component("momentum", 0.0)

    rsi = float(rsi_series(close).iloc[-1])
    raw = float(np.clip(roc / (atr * lookback**0.5), -1.0, 1.0))
    # trim momentum chasing into exhaustion zones
    if raw > 0 and rsi > 75.0:
        raw *= 0.4
    if raw < 0 and rsi < 25.0:
        raw *= 0.4
    return Component("momentum", raw, {"roc_pct": round(roc / float(close.iloc[-lookback - 1]) * 100.0, 2), "rsi": round(rsi, 1)})


def reversal_component(history: pd.DataFrame) -> Component:
    """RSI extreme + a rejection bar (close back inside the range) -> fade."""
    open_, high, low, close, _ = _ohlcv(history)
    if len(close) < MIN_BARS:
        return Component("reversal", 0.0)

    rsi = float(rsi_series(close).iloc[-1])
    bar_high, bar_low = float(high.iloc[-1]), float(low.iloc[-1])
    bar_range = max(bar_high - bar_low, 1e-12)
    close_pos = (float(close.iloc[-1]) - bar_low) / bar_range  # 0 = at low, 1 = at high

    if rsi <= 30.0 and close_pos >= 0.6:  # oversold hammer-like close
        strength = min(1.0, (30.0 - rsi) / 15.0 + 0.4)
        return Component("reversal", strength, {"rsi": round(rsi, 1), "close_position": round(close_pos, 2)})
    if rsi >= 70.0 and close_pos <= 0.4:  # overbought rejection close
        strength = min(1.0, (rsi - 70.0) / 15.0 + 0.4)
        return Component("reversal", -strength, {"rsi": round(rsi, 1), "close_position": round(close_pos, 2)})
    return Component("reversal", 0.0, {"rsi": round(rsi, 1)})


def liquidity_gate(
    history: pd.DataFrame,
    window: int = 20,
    thin_dollar_volume: float = 250_000.0,
    medium_dollar_volume: float = 2_000_000.0,
    max_zero_volume_share: float = 0.20,
) -> dict[str, Any]:
    """Classify tradability from rolling average dollar volume (docs/08 N4).

    A scanner that ignores liquidity produces untradeable plans (docs/05 makes
    the same point for BVC names). `passed=False` blocks the setup. A history
    without volume data is unknown, not thin — the gate stays open.
    """
    if "Volume" not in history:
        return {"state": "unknown", "passed": True, "adv_dollar": None, "zero_volume_share": None}
    _, _, _, close, volume = _ohlcv(history)
    window = max(2, min(window, len(close)))
    dollar = (close * volume).tail(window)
    adv = float(dollar.mean()) if len(dollar) else 0.0
    zero_share = float((volume.tail(window) <= 0).mean()) if len(volume) else 1.0

    if adv < thin_dollar_volume or zero_share > max_zero_volume_share:
        state = "thin"
    elif adv < medium_dollar_volume:
        state = "medium"
    else:
        state = "liquid"
    return {
        "state": state,
        "passed": state != "thin",
        "adv_dollar": round(adv, 0),
        "zero_volume_share": round(zero_share, 3),
    }


def shock_gate(history: pd.DataFrame, window: int = 20) -> dict[str, Any]:
    """Detect a recent volatility shock and whether it has resolved (docs/08 N5).

    Shock: a bar in the last 3 sessions with |return| > 3 sigma or range >
    2.5x the median range. Resolved: the latest bar's range is back at or
    under 1.25x the median. Fades are allowed only when there is no shock or
    the shock has resolved; breakouts may trade with the shock.
    """
    _, high, low, close, _ = _ohlcv(history)
    if len(close) < max(window, 5):
        return {"shock": False, "resolved": True}

    returns = close.pct_change()
    sigma = float(returns.tail(window).std(ddof=0))
    ranges = ((high - low) / close.replace(0.0, np.nan)).dropna()
    median_range = float(ranges.tail(window).median())
    if sigma <= 0.0 or median_range <= 0.0 or not np.isfinite(median_range):
        return {"shock": False, "resolved": True}

    recent_returns = returns.tail(3).abs()
    recent_ranges = ranges.tail(3)
    shock = bool((recent_returns > 3.0 * sigma).any() or (recent_ranges > 2.5 * median_range).any())
    last_range = float(ranges.iloc[-1])
    resolved = last_range <= 1.25 * median_range
    return {
        "shock": shock,
        "resolved": resolved,
        "last_range_x_median": round(last_range / median_range, 2),
    }


WEIGHTS: dict[str, float] = {
    "breakout": 0.30,
    "momentum": 0.25,
    "gap": 0.20,
    "volume_surge": 0.15,
    "reversal": 0.10,
}


def day_trade_setup(symbol: str, history: pd.DataFrame, atr_stop: float = 1.5, atr_target: float = 3.0) -> TradeSetup:
    """Aggregate day-trading components into a scored setup with a trade plan."""
    components = [
        gap_component(history),
        breakout_component(history),
        volume_surge_component(history),
        momentum_component(history),
        reversal_component(history),
    ]

    liquidity = liquidity_gate(history)
    shock = shock_gate(history)
    gates: dict[str, Any] = {"liquidity": liquidity, "shock": shock}

    # N5: never fade an unresolved shock — zero the reversal contribution
    if shock["shock"] and not shock["resolved"]:
        for component in components:
            if component.name == "reversal" and component.score != 0.0:
                component.score = 0.0
                component.detail["gated"] = "unresolved volatility shock"

    raw = sum(WEIGHTS[c.name] * c.score for c in components)
    direction = (
        SignalDirection.LONG if raw > 0.05
        else SignalDirection.SHORT if raw < -0.05
        else SignalDirection.FLAT
    )
    score = min(100.0, abs(raw) * 100.0 / 0.6)  # 0.6 weighted agreement ~= max score

    # N4: thin names produce untradeable plans — surface the score, block the trade
    if not liquidity["passed"]:
        direction = SignalDirection.FLAT
        gates["blocked_by"] = "liquidity"

    setup = TradeSetup(symbol=symbol, direction=direction, score=score, components=components, gates=gates)
    if direction is SignalDirection.FLAT:
        return setup

    _, high, low, close, _ = _ohlcv(history)
    entry = float(close.iloc[-1])
    atr = float(atr_series(high, low, close).iloc[-1]) if len(close) >= MIN_BARS else entry * 0.02
    if not np.isfinite(atr) or atr <= 0.0:
        atr = entry * 0.02
    sign = 1.0 if direction is SignalDirection.LONG else -1.0
    setup.entry = round(entry, 4)
    setup.stop = round(entry - sign * atr_stop * atr, 4)
    setup.target = round(entry + sign * atr_target * atr, 4)
    risk = abs(entry - setup.stop)
    setup.risk_reward = round(abs(setup.target - entry) / risk, 2) if risk > 0 else None
    return setup
