"""Correlation matrix and market breadth over a watchlist (roadmap 4.7).

Both operate on daily OHLCV histories (the same cached frames the scanner
uses): the correlation matrix explains diversification — or the lack of it —
across the watchlist; breadth summarizes how broad today's move is (advancers,
moving-average participation, fresh 20-day highs/lows).
"""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd

DEFAULT_LOOKBACK = 63
SMA_WINDOWS = (20, 50, 200)
HIGH_LOW_WINDOW = 20


def correlation_matrix(
    histories: dict[str, pd.DataFrame],
    lookback: int = DEFAULT_LOOKBACK,
) -> dict[str, Any]:
    series = {sym: frame["Close"].astype(float) for sym, frame in histories.items() if "Close" in frame}
    if not series:
        return {"symbols": [], "matrix": [], "average": None, "lookback": lookback}

    closes = pd.concat(
        series,
        axis=1,
    )
    closes = closes.dropna(how="all")
    symbols = [str(s) for s in closes.columns]
    if len(symbols) < 2:
        return {"symbols": symbols, "matrix": [], "average": None, "lookback": lookback}

    returns = closes.pct_change().tail(max(2, lookback))
    corr = returns.corr()

    matrix = [[_cell(corr.iloc[i, j]) for j in range(len(symbols))] for i in range(len(symbols))]

    pairs: list[tuple[float, str, str]] = []
    for i in range(len(symbols)):
        for j in range(i + 1, len(symbols)):
            value = _cell(corr.iloc[i, j])
            if value is not None:
                pairs.append((value, symbols[i], symbols[j]))

    payload: dict[str, Any] = {
        "symbols": symbols,
        "matrix": matrix,
        "lookback": lookback,
        "average": round(float(np.mean([p[0] for p in pairs])), 3) if pairs else None,
    }
    if pairs:
        top = max(pairs, key=lambda p: p[0])
        bottom = min(pairs, key=lambda p: p[0])
        payload["highest_pair"] = {"a": top[1], "b": top[2], "correlation": top[0]}
        payload["lowest_pair"] = {"a": bottom[1], "b": bottom[2], "correlation": bottom[0]}
    return payload


def market_breadth(histories: dict[str, pd.DataFrame]) -> dict[str, Any]:
    rows: list[dict[str, Any]] = []
    for symbol, frame in histories.items():
        if "Close" not in frame:
            continue
        closes = frame["Close"].astype(float).dropna()
        if len(closes) < 2:
            continue
        last = float(closes.iloc[-1])
        prev = float(closes.iloc[-2])
        row: dict[str, Any] = {
            "symbol": str(symbol),
            "change_pct": round((last / prev - 1.0) * 100.0, 2) if prev else 0.0,
        }
        for window in SMA_WINDOWS:
            if len(closes) >= window:
                row[f"above_sma{window}"] = last >= float(closes.tail(window).mean())
        recent = closes.tail(HIGH_LOW_WINDOW)
        row["new_high"] = last >= float(recent.max())
        row["new_low"] = last <= float(recent.min())
        rows.append(row)

    total = len(rows)
    if total == 0:
        return {"total": 0, "tiles": {}, "per_symbol": []}

    advancers = sum(1 for r in rows if r["change_pct"] > 0)
    decliners = sum(1 for r in rows if r["change_pct"] < 0)
    tiles: dict[str, Any] = {
        "advancers": advancers,
        "decliners": decliners,
        "unchanged": total - advancers - decliners,
        "advance_decline_ratio": round(advancers / decliners, 2) if decliners else None,
        "avg_change_pct": round(float(np.mean([r["change_pct"] for r in rows])), 2),
        "new_20d_highs": sum(1 for r in rows if r["new_high"]),
        "new_20d_lows": sum(1 for r in rows if r["new_low"]),
    }
    for window in SMA_WINDOWS:
        counted = [r for r in rows if f"above_sma{window}" in r]
        tiles[f"pct_above_sma{window}"] = (
            round(100.0 * sum(r[f"above_sma{window}"] for r in counted) / len(counted), 1)
            if counted else None
        )
    return {"total": total, "tiles": tiles, "per_symbol": rows}


def _cell(value: Any) -> float | None:
    number = float(value)
    return round(number, 3) if np.isfinite(number) else None
