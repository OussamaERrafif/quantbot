"""Precious-metals sleeve surface (docs/08): carry, relative value, regime, allocation.

Runs the metals strategies on free data — COMEX front-month continuations
(GC=F, SI=F) against ETF spot proxies (GLD, SLV) — and assembles one payload
for the dashboard/API. The carry z-score is scale-invariant, so the constant
futures-vs-ETF price offset (GLD ~ 1/10 oz) drops out of the signal.

Per-symbol fetch failures degrade the affected block instead of killing the
snapshot; the allocation and regime blocks never need price data at all.
"""

from __future__ import annotations

import logging
from typing import Any, Callable

import pandas as pd

from ..strategies.allocation import strategic_weights
from ..strategies.regime import RegimeFilter, classify_regime
from ..strategies.signals import (
    carry_basis_snapshot,
    momentum_snapshot,
    relative_value_snapshot,
)

logger = logging.getLogger("quantbot.metals")

METALS: dict[str, dict[str, str]] = {
    "gold": {"future": "GC=F", "spot": "GLD"},
    "silver": {"future": "SI=F", "spot": "SLV"},
}


def metals_snapshot(
    fetch_history: Callable[[str], pd.DataFrame],
    regime: RegimeFilter,
    drawdown: float = 0.0,
) -> dict[str, Any]:
    closes: dict[str, pd.Series] = {}
    errors: dict[str, str] = {}
    for pair in METALS.values():
        for symbol in pair.values():
            try:
                closes[symbol] = fetch_history(symbol)["Close"].astype(float)
            except Exception as exc:
                logger.warning("metals history failed for %s: %s", symbol, exc)
                errors[symbol] = str(exc)

    flags = regime.macro_flags()
    state = classify_regime(None, flags)

    per_metal: dict[str, Any] = {}
    for metal, pair in METALS.items():
        block: dict[str, Any] = {"future": pair["future"], "spot": pair["spot"]}
        spot = closes.get(pair["spot"])
        future = closes.get(pair["future"])
        if spot is not None and len(spot) > 2:
            returns = spot.pct_change().fillna(0.0)
            direction, confidence = momentum_snapshot(
                returns, lookback=min(126, max(2, len(returns) - 1))
            )
            block["tsmom"] = {"direction": direction.value, "confidence": round(confidence, 3)}
            block["last"] = round(float(spot.iloc[-1]), 4)
        if spot is not None and future is not None:
            direction, confidence = carry_basis_snapshot(future, spot)
            block["carry"] = {"direction": direction.value, "confidence": round(confidence, 3)}
        per_metal[metal] = block

    gold_spot = closes.get(METALS["gold"]["spot"])
    silver_spot = closes.get(METALS["silver"]["spot"])
    relative_value: dict[str, Any] | None = None
    if gold_spot is not None and silver_spot is not None:
        relative_value = relative_value_snapshot(gold_spot, silver_spot)

    return {
        "metals": per_metal,
        "relative_value": relative_value,
        "regime": {
            "label": state.label,
            "scalar": state.scalar,
            "stress_flags": state.components.get("stress_flags", []),
        },
        "allocation": strategic_weights(flags, drawdown=drawdown).to_dict(),
        "errors": errors,
    }
