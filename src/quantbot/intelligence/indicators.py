"""Technical indicators shared by the day-trading and swing modules.

All functions are causal (rolling windows only) and operate on daily or
intraday OHLCV series without look-ahead.
"""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd


def true_range(high: pd.Series, low: pd.Series, close: pd.Series) -> pd.Series:
    h, lo, c = high.astype(float), low.astype(float), close.astype(float)
    prev_close = c.shift(1)
    ranges = pd.concat([h - lo, (h - prev_close).abs(), (lo - prev_close).abs()], axis=1)
    return ranges.max(axis=1)


def atr_series(high: pd.Series, low: pd.Series, close: pd.Series, window: int = 14) -> pd.Series:
    window = max(2, min(window, len(close)))
    return true_range(high, low, close).rolling(window).mean()


def rsi_series(close: pd.Series, window: int = 14) -> pd.Series:
    clean = close.astype(float)
    window = max(2, min(window, max(2, len(clean) - 1)))
    delta = clean.diff()
    gain = delta.clip(lower=0.0).ewm(alpha=1.0 / window, min_periods=window).mean()
    loss = (-delta.clip(upper=0.0)).ewm(alpha=1.0 / window, min_periods=window).mean()
    rs = gain / loss.replace(0.0, np.nan)
    rsi = 100.0 - 100.0 / (1.0 + rs)
    return rsi.fillna(50.0).clip(0.0, 100.0)


def adx_series(high: pd.Series, low: pd.Series, close: pd.Series, window: int = 14) -> pd.Series:
    """Average Directional Index in [0, 100]: >25 trending, <20 chop."""
    h, lo = high.astype(float), low.astype(float)
    window = max(2, min(window, max(2, len(h) - 1)))

    up_move = h.diff()
    down_move = -lo.diff()
    plus_dm = up_move.where((up_move > down_move) & (up_move > 0.0), 0.0)
    minus_dm = down_move.where((down_move > up_move) & (down_move > 0.0), 0.0)

    tr = true_range(high, low, close).ewm(alpha=1.0 / window, min_periods=window).mean()
    plus_di = 100.0 * plus_dm.ewm(alpha=1.0 / window, min_periods=window).mean() / tr.replace(0.0, np.nan)
    minus_di = 100.0 * minus_dm.ewm(alpha=1.0 / window, min_periods=window).mean() / tr.replace(0.0, np.nan)

    dx = 100.0 * (plus_di - minus_di).abs() / (plus_di + minus_di).replace(0.0, np.nan)
    return dx.ewm(alpha=1.0 / window, min_periods=window).mean().fillna(0.0).clip(0.0, 100.0)


def support_resistance_levels(
    high: pd.Series,
    low: pd.Series,
    close: pd.Series,
    pivot_window: int = 5,
    tolerance: float = 0.01,
    max_levels: int = 6,
) -> list[dict[str, Any]]:
    """Cluster swing highs/lows into horizontal levels ranked by touch count.

    A pivot is a bar whose high (low) is the extreme of the surrounding
    `pivot_window`-bar neighborhood. Pivots within `tolerance` (fraction of
    price) merge into one level; more touches -> stronger level.
    """
    h, lo = high.astype(float), low.astype(float)
    n = len(h)
    if n < pivot_window * 2 + 1:
        return []

    half = pivot_window
    pivots: list[float] = []
    for i in range(half, n - half):
        window_high = h.iloc[i - half : i + half + 1]
        window_low = lo.iloc[i - half : i + half + 1]
        if h.iloc[i] >= window_high.max():
            pivots.append(float(h.iloc[i]))
        if lo.iloc[i] <= window_low.min():
            pivots.append(float(lo.iloc[i]))

    if not pivots:
        return []

    last_price = float(close.astype(float).iloc[-1])
    clusters: list[list[float]] = []
    for price in sorted(pivots):
        if clusters and abs(price - np.mean(clusters[-1])) <= tolerance * last_price:
            clusters[-1].append(price)
        else:
            clusters.append([price])

    levels = [
        {
            "level": round(float(np.mean(cluster)), 4),
            "touches": len(cluster),
            "kind": "resistance" if np.mean(cluster) > last_price else "support",
            "distance_pct": round((float(np.mean(cluster)) / last_price - 1.0) * 100.0, 2),
        }
        for cluster in clusters
    ]
    levels.sort(key=lambda entry: (-int(entry["touches"]), abs(float(entry["distance_pct"]))))
    return levels[:max_levels]


def nearest_levels(levels: list[dict[str, Any]]) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    """(nearest support below price, nearest resistance above price)."""
    supports = [lvl for lvl in levels if lvl["kind"] == "support"]
    resistances = [lvl for lvl in levels if lvl["kind"] == "resistance"]
    support = max(supports, key=lambda lvl: lvl["level"]) if supports else None
    resistance = min(resistances, key=lambda lvl: lvl["level"]) if resistances else None
    return support, resistance


def volume_ratio(volume: pd.Series, window: int = 20) -> float:
    """Last bar volume vs trailing average (1.0 = normal)."""
    clean = volume.astype(float).dropna()
    if len(clean) < 2:
        return 1.0
    window = max(2, min(window, len(clean) - 1))
    average = float(clean.iloc[-window - 1 : -1].mean())
    if average <= 0.0 or not np.isfinite(average):
        return 1.0
    ratio = float(clean.iloc[-1]) / average
    return ratio if np.isfinite(ratio) else 1.0
