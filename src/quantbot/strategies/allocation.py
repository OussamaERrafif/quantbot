"""Strategic macro allocation sleeve for precious metals (docs/08 N6).

Slow capital allocation, not fast alpha: monthly/quarterly weights across
gold, silver, and cash, tilted by the same macro stress flags the regime
filter produces (real-yield spike, dollar squeeze, breakeven collapse) and
wrapped in a drawdown overlay.

Gold-first, silver-second by design: gold is the durable safe-haven /
real-yield diversifier; silver's industrial demand makes it a smaller,
cyclical sleeve that must not be mistaken for a crisis hedge.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Any, Mapping

# Base strategic weights (fractions of the sleeve's risk budget)
BASE_GOLD = 0.50
BASE_SILVER = 0.20
# remainder is cash

# Macro tilts, applied to the base weights before the drawdown overlay
REAL_YIELD_GOLD_CUT = 0.15     # rising real yields are gold's main headwind
DOLLAR_GOLD_CUT = 0.10         # broad dollar squeeze pressures both metals
DOLLAR_SILVER_CUT = 0.05
DEFLATION_SILVER_CUT = 0.10    # growth scare: cyclical silver suffers ...
DEFLATION_GOLD_ADD = 0.05      # ... while safe-haven gold benefits

DRAWDOWN_TRIGGER = 0.08        # overlay engages beyond this sleeve drawdown
DRAWDOWN_RISK_SCALAR = 0.5     # halve metal exposure while it is active
REBALANCE_EVERY_DAYS = 30


@dataclass(slots=True)
class AllocationPlan:
    gold: float
    silver: float
    cash: float
    detail: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "gold": round(self.gold, 4),
            "silver": round(self.silver, 4),
            "cash": round(self.cash, 4),
            "detail": self.detail,
        }


def strategic_weights(
    flags: Mapping[str, bool] | None = None,
    drawdown: float = 0.0,
    max_gross: float = 1.0,
) -> AllocationPlan:
    """Gold/silver/cash weights from macro stress flags plus a drawdown overlay.

    `flags` uses the regime filter's vocabulary (`real_yield_spike`,
    `dollar_squeeze`, `breakeven_collapse`); no flags means base weights.
    Weights are long-only fractions summing to `max_gross`, cash as remainder.
    """
    active = {name for name, on in (flags or {}).items() if on}
    gold, silver = BASE_GOLD, BASE_SILVER
    tilts: list[str] = []

    if "real_yield_spike" in active:
        gold -= REAL_YIELD_GOLD_CUT
        tilts.append("real_yield_spike: gold cut")
    if "dollar_squeeze" in active:
        gold -= DOLLAR_GOLD_CUT
        silver -= DOLLAR_SILVER_CUT
        tilts.append("dollar_squeeze: both metals cut")
    if "breakeven_collapse" in active:
        silver -= DEFLATION_SILVER_CUT
        gold += DEFLATION_GOLD_ADD
        tilts.append("breakeven_collapse: silver cut, gold added")

    overlay_active = drawdown >= DRAWDOWN_TRIGGER
    if overlay_active:
        gold *= DRAWDOWN_RISK_SCALAR
        silver *= DRAWDOWN_RISK_SCALAR

    gold = min(max(gold, 0.0), max_gross)
    silver = min(max(silver, 0.0), max_gross)
    if gold + silver > max_gross:  # leverage cap: scale down proportionally
        scale = max_gross / (gold + silver)
        gold *= scale
        silver *= scale
    cash = max(0.0, max_gross - gold - silver)

    return AllocationPlan(
        gold=gold,
        silver=silver,
        cash=cash,
        detail={
            "tilts": tilts,
            "drawdown_overlay": overlay_active,
            "drawdown": round(float(drawdown), 4),
            "max_gross": max_gross,
        },
    )


def should_rebalance(
    last_rebalance: date | None,
    today: date,
    every_days: int = REBALANCE_EVERY_DAYS,
) -> bool:
    """Scheduled cadence; the drawdown overlay in `strategic_weights` is the
    only intra-period adjustment (no reactive weight chasing)."""
    if last_rebalance is None:
        return True
    return (today - last_rebalance).days >= every_days
