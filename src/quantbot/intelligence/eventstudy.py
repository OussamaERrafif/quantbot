"""Event-study backtest of day-scanner components (roadmap 4.3).

Replays each day-trading component over daily history: every bar where a
component fired (|score| >= threshold) is an event; forward returns at +1/+3/+5
bars, signed by the component's direction, measure whether the component
actually predicted anything. Output: per-component event counts, hit rates,
average signed forward returns, and an advisory confidence multiplier.

Calibration is published, never auto-applied — the standing guardrail (docs/06)
keeps scanner output advisory and weight changes deliberate.
"""

from __future__ import annotations

from typing import Any, Callable

import numpy as np
import pandas as pd

from .daytrading import (
    Component,
    breakout_component,
    gap_component,
    momentum_component,
    reversal_component,
    volume_surge_component,
)

COMPONENTS: dict[str, Callable[[pd.DataFrame], Component]] = {
    "gap": gap_component,
    "breakout": breakout_component,
    "volume_surge": volume_surge_component,
    "momentum": momentum_component,
    "reversal": reversal_component,
}

HORIZONS = (1, 3, 5)
WARMUP_BARS = 30
DEFAULT_THRESHOLD = 0.3
MIN_EVENTS_FOR_CALIBRATION = 10


def component_events(
    history: pd.DataFrame,
    component: Callable[[pd.DataFrame], Component],
    threshold: float = DEFAULT_THRESHOLD,
    max_bars: int = 250,
) -> list[dict[str, Any]]:
    """Fire the component at each historical bar; collect signed forward returns."""
    closes = history["Close"].astype(float)
    n = len(closes)
    start = max(WARMUP_BARS, n - max_bars)
    events: list[dict[str, Any]] = []

    for t in range(start, n - max(HORIZONS)):
        snapshot = component(history.iloc[: t + 1])
        if abs(snapshot.score) < threshold:
            continue
        sign = float(np.sign(snapshot.score))
        entry = float(closes.iloc[t])
        if entry <= 0:
            continue
        forward = {
            f"fwd_{h}": sign * (float(closes.iloc[t + h]) / entry - 1.0)
            for h in HORIZONS
        }
        events.append({"bar": t, "score": snapshot.score, **forward})
    return events


def _summarize(events: list[dict[str, Any]]) -> dict[str, Any]:
    summary: dict[str, Any] = {"events": len(events)}
    for h in HORIZONS:
        returns = [e[f"fwd_{h}"] for e in events]
        if returns:
            summary[f"hit_rate_{h}d"] = round(float(np.mean([r > 0 for r in returns])), 3)
            summary[f"avg_return_{h}d_pct"] = round(float(np.mean(returns)) * 100.0, 3)
        else:
            summary[f"hit_rate_{h}d"] = None
            summary[f"avg_return_{h}d_pct"] = None
    return summary


def confidence_multiplier(hit_rate: float | None, events: int) -> float | None:
    """Advisory scale on a component's confidence from its realized hit rate.

    0.5 hit rate -> 1.0 (no information); linear to 0.5x at 25% and 1.5x at
    75%. Too few events -> None (not enough evidence to say anything).
    """
    if hit_rate is None or events < MIN_EVENTS_FOR_CALIBRATION:
        return None
    return round(float(np.clip(1.0 + 2.0 * (hit_rate - 0.5), 0.5, 1.5)), 3)


def event_study(
    histories: dict[str, pd.DataFrame],
    threshold: float = DEFAULT_THRESHOLD,
    max_bars: int = 250,
) -> dict[str, Any]:
    """Pool events across symbols; summarize per component."""
    pooled: dict[str, list[dict[str, Any]]] = {name: [] for name in COMPONENTS}
    errors: dict[str, str] = {}
    for symbol, history in histories.items():
        for name, component in COMPONENTS.items():
            try:
                pooled[name].extend(component_events(history, component, threshold, max_bars))
            except Exception as exc:
                errors[f"{symbol}:{name}"] = str(exc)

    components: dict[str, Any] = {}
    for name, events in pooled.items():
        summary = _summarize(events)
        summary["confidence_multiplier"] = confidence_multiplier(
            summary["hit_rate_3d"], summary["events"]
        )
        components[name] = summary

    return {
        "components": components,
        "horizons_days": list(HORIZONS),
        "threshold": threshold,
        "symbols": sorted(histories),
        "errors": errors,
        "note": (
            "Signed forward returns per component event; multiplier is advisory "
            "(hit-rate-based, 3-day horizon) and is not auto-applied to weights."
        ),
    }
