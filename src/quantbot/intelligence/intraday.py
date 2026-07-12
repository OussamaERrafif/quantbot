"""Intraday scanner: VWAP, opening range, volume profile on 5m/15m bars (roadmap 4.2).

Works on a single session of intraday OHLCV bars (yfinance conventions). The
components follow the day-trading playbook: price relative to VWAP sets the
bias, an opening-range break confirms direction, the volume profile locates
acceptance (POC / value area), and late-session volume validates the move.
Every directional setup is an intraday plan — flatten by session close.
"""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd

from ..models import SignalDirection

MIN_BARS = 12
VALUE_AREA = 0.70  # share of volume inside the value area

WEIGHTS: dict[str, float] = {
    "or_break": 0.30,
    "vwap": 0.30,
    "profile": 0.25,
    "volume_trend": 0.15,
}


def last_session(bars: pd.DataFrame) -> pd.DataFrame:
    """Restrict a multi-day intraday frame to its final session."""
    if bars.empty or not isinstance(bars.index, pd.DatetimeIndex):
        return bars
    last_day = bars.index[-1].date()
    return bars[[ts.date() == last_day for ts in bars.index]]


def vwap_series(bars: pd.DataFrame) -> pd.Series:
    """Cumulative typical-price VWAP across the session."""
    typical = (bars["High"] + bars["Low"] + bars["Close"]) / 3.0
    volume = bars["Volume"].astype(float).clip(lower=0.0)
    cum_volume = volume.cumsum().replace(0.0, np.nan)
    return (typical * volume).cumsum() / cum_volume


def opening_range(bars: pd.DataFrame, bars_in_range: int = 6) -> dict[str, Any]:
    """First `bars_in_range` bars define the range (30min on 5m bars)."""
    head = bars.head(bars_in_range)
    high = float(head["High"].max())
    low = float(head["Low"].min())
    last = float(bars["Close"].iloc[-1])
    state = "above" if last > high else "below" if last < low else "inside"
    return {"high": round(high, 4), "low": round(low, 4), "state": state}


def volume_profile(bars: pd.DataFrame, bins: int = 20) -> dict[str, Any]:
    """Volume-at-price: point of control + value area bounds (70% volume)."""
    closes = bars["Close"].astype(float)
    volumes = bars["Volume"].astype(float).clip(lower=0.0)
    lo, hi = float(closes.min()), float(closes.max())
    if hi <= lo or volumes.sum() <= 0:
        return {"poc": round(float(closes.iloc[-1]), 4), "vah": None, "val": None}

    edges = np.linspace(lo, hi, bins + 1)
    idx = np.clip(np.digitize(closes, edges) - 1, 0, bins - 1)
    by_bin = np.zeros(bins)
    np.add.at(by_bin, idx, volumes.to_numpy())

    poc_bin = int(by_bin.argmax())
    # expand around the POC until the value area holds VALUE_AREA of volume
    total = by_bin.sum()
    lo_bin = hi_bin = poc_bin
    covered = by_bin[poc_bin]
    while covered / total < VALUE_AREA and (lo_bin > 0 or hi_bin < bins - 1):
        below = by_bin[lo_bin - 1] if lo_bin > 0 else -1.0
        above = by_bin[hi_bin + 1] if hi_bin < bins - 1 else -1.0
        if above >= below:
            hi_bin += 1
            covered += by_bin[hi_bin]
        else:
            lo_bin -= 1
            covered += by_bin[lo_bin]

    center = lambda b: float((edges[b] + edges[b + 1]) / 2.0)  # noqa: E731
    return {
        "poc": round(center(poc_bin), 4),
        "vah": round(float(edges[hi_bin + 1]), 4),
        "val": round(float(edges[lo_bin]), 4),
    }


def intraday_setup(symbol: str, bars: pd.DataFrame, interval: str = "5m") -> dict[str, Any]:
    """Score one symbol's session; shape mirrors the day/swing scanner setups."""
    session = last_session(bars).dropna(subset=["Close"])
    if len(session) < MIN_BARS:
        return {
            "symbol": symbol, "direction": SignalDirection.FLAT.value, "score": 0.0,
            "interval": interval, "components": {}, "error": "insufficient intraday bars",
        }

    closes = session["Close"].astype(float)
    last = float(closes.iloc[-1])
    returns = closes.pct_change().dropna()
    sigma = float(returns.std(ddof=0)) or 1e-6

    vwap = vwap_series(session)
    vwap_last = float(vwap.iloc[-1])
    vwap_score = float(np.clip((last - vwap_last) / vwap_last / (2.0 * sigma * np.sqrt(len(session))), -1.0, 1.0))

    or_info = opening_range(session)
    or_span = max(or_info["high"] - or_info["low"], 1e-9)
    if or_info["state"] == "above":
        or_score = min(1.0, (last - or_info["high"]) / or_span)
    elif or_info["state"] == "below":
        or_score = -min(1.0, (or_info["low"] - last) / or_span)
    else:
        or_score = 0.0

    profile = volume_profile(session)
    if profile["vah"] is not None and last > profile["vah"]:
        profile_score = min(1.0, (last - profile["poc"]) / max(profile["vah"] - profile["poc"], 1e-9) / 2.0)
    elif profile["val"] is not None and last < profile["val"]:
        profile_score = -min(1.0, (profile["poc"] - last) / max(profile["poc"] - profile["val"], 1e-9) / 2.0)
    else:
        profile_score = 0.0

    volumes = session["Volume"].astype(float)
    third = max(1, len(volumes) // 3)
    early, late = float(volumes.head(third).mean()), float(volumes.tail(third).mean())
    move = float(np.sign(closes.iloc[-1] - closes.iloc[0]))
    volume_score = move * min(1.0, max(0.0, late / early - 1.0)) if early > 0 else 0.0

    components = {
        "vwap": {"score": round(vwap_score, 3), "vwap": round(vwap_last, 4), "last": round(last, 4)},
        "or_break": {"score": round(float(or_score), 3), **or_info},
        "profile": {"score": round(float(profile_score), 3), **profile},
        "volume_trend": {"score": round(float(volume_score), 3), "late_vs_early": round(late / early, 2) if early > 0 else None},
    }
    raw = sum(WEIGHTS[name] * blob["score"] for name, blob in components.items())
    direction = (
        SignalDirection.LONG if raw > 0.05
        else SignalDirection.SHORT if raw < -0.05
        else SignalDirection.FLAT
    )

    payload: dict[str, Any] = {
        "symbol": symbol,
        "direction": direction.value,
        "score": round(min(100.0, abs(raw) * 100.0 / 0.6), 1),
        "interval": interval,
        "components": components,
    }
    if direction is not SignalDirection.FLAT:
        span = float((session["High"] - session["Low"]).mean())
        sign = 1.0 if direction is SignalDirection.LONG else -1.0
        payload["entry"] = round(last, 4)
        payload["stop"] = round(last - sign * 1.5 * span, 4)
        payload["target"] = round(last + sign * 3.0 * span, 4)
        payload["flatten_by"] = "session close"
    return payload
