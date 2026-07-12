"""Market-state regime filter (docs/08 N2).

A gate, never standalone alpha: classifies the environment from realized-vol
state plus optional FRED macro series — 10y real yield (DFII10), 10y breakeven
inflation (T10YIE), broad trade-weighted dollar (DTWEXBGS) — and returns a
scalar in [0, 1] that other strategies multiply into confidence, plus a label
(permissive / cautious / blocked).

Macro data is optional by design: without a FRED key (or on fetch failure) the
filter degrades to the vol-only state so research and tests never need the
network.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from typing import Any, Mapping

import pandas as pd

from ..settings import Settings

logger = logging.getLogger("quantbot.regime")

REAL_YIELD_SERIES = "DFII10"
BREAKEVEN_SERIES = "T10YIE"
DOLLAR_SERIES = "DTWEXBGS"

# Stress thresholds over a ~quarter (63 trading days) window
REAL_YIELD_SPIKE_PCT_PTS = 0.50   # real yields repricing sharply higher
DOLLAR_SQUEEZE_PCT = 4.0          # broad dollar squeezing higher
BREAKEVEN_COLLAPSE_PCT_PTS = 0.40  # inflation expectations collapsing (deflation scare)

VOL_BLOWOUT_PERCENTILE = 0.95
VOL_ELEVATED_PERCENTILE = 0.80
STRESS_FLAG_SCALAR = 0.7  # each active macro stress flag multiplies the scalar
BLOCKED_CEILING = 0.25    # scalar at or below this -> blocked
PERMISSIVE_FLOOR = 0.75   # scalar at or above this -> permissive


@dataclass(slots=True)
class RegimeState:
    label: str   # permissive | cautious | blocked
    scalar: float
    components: dict[str, Any] = field(default_factory=dict)

    @property
    def permissive(self) -> bool:
        return self.label == "permissive"

    @property
    def blocked(self) -> bool:
        return self.label == "blocked"


def macro_stress_flags(series: Mapping[str, pd.Series], window: int = 63) -> dict[str, bool]:
    """Stress flags from level changes over the trailing window.

    Keys of `series` are FRED series ids; missing series simply yield no flag.
    """
    flags: dict[str, bool] = {}

    def change(series_id: str) -> float | None:
        values = series.get(series_id)
        if values is None:
            return None
        clean = values.dropna().astype(float)
        if len(clean) < 2:
            return None
        tail = clean.tail(window + 1)
        return float(tail.iloc[-1] - tail.iloc[0])

    real_yield_move = change(REAL_YIELD_SERIES)
    if real_yield_move is not None:
        flags["real_yield_spike"] = real_yield_move >= REAL_YIELD_SPIKE_PCT_PTS

    breakeven_move = change(BREAKEVEN_SERIES)
    if breakeven_move is not None:
        flags["breakeven_collapse"] = breakeven_move <= -BREAKEVEN_COLLAPSE_PCT_PTS

    dollar = series.get(DOLLAR_SERIES)
    if dollar is not None:
        clean = dollar.dropna().astype(float)
        if len(clean) >= 2:
            tail = clean.tail(window + 1)
            pct = (tail.iloc[-1] / tail.iloc[0] - 1.0) * 100.0 if tail.iloc[0] else 0.0
            flags["dollar_squeeze"] = float(pct) >= DOLLAR_SQUEEZE_PCT

    return flags


def classify_regime(
    vol_percentile: float | None,
    flags: Mapping[str, bool] | None = None,
) -> RegimeState:
    """Combine vol state and macro stress flags into one gate.

    Pass `vol_percentile=None` when the caller's risk layer already scales for
    volatility (the live trader does) so vol is not double-counted.
    """
    scalar = 1.0
    components: dict[str, Any] = {}

    if vol_percentile is not None:
        components["vol_percentile"] = round(float(vol_percentile), 3)
        if vol_percentile >= VOL_BLOWOUT_PERCENTILE:
            return RegimeState("blocked", 0.0, {**components, "reason": "volatility blowout"})
        if vol_percentile >= VOL_ELEVATED_PERCENTILE:
            scalar *= 0.5

    active = sorted(name for name, on in (flags or {}).items() if on)
    components["stress_flags"] = active
    for _ in active:
        scalar *= STRESS_FLAG_SCALAR

    if scalar <= BLOCKED_CEILING:
        return RegimeState("blocked", round(scalar, 4), components)
    label = "permissive" if scalar >= PERMISSIVE_FLOOR else "cautious"
    return RegimeState(label, round(scalar, 4), components)


class RegimeFilter:
    """Fetches macro series (cached) and classifies the current regime.

    `macro_series` is injectable for tests / offline research; without it the
    filter pulls FRED via `MarketDataAdapters` when a key is configured.
    """

    def __init__(
        self,
        settings: Settings,
        macro_series: Mapping[str, pd.Series] | None = None,
        cache_ttl: float = 3600.0,
    ) -> None:
        self.settings = settings
        self._injected = macro_series
        self._cache_ttl = cache_ttl
        self._cached_flags: dict[str, bool] | None = None
        self._cached_at = 0.0

    def macro_flags(self) -> dict[str, bool]:
        if self._injected is not None:
            return macro_stress_flags(self._injected)
        if not self.settings.fred_api_key:
            return {}
        if self._cached_flags is not None and time.monotonic() - self._cached_at < self._cache_ttl:
            return self._cached_flags

        series: dict[str, pd.Series] = {}
        try:
            from ..data.adapters import MarketDataAdapters

            adapters = MarketDataAdapters(self.settings)
            for series_id in (REAL_YIELD_SERIES, BREAKEVEN_SERIES, DOLLAR_SERIES):
                frame = adapters.fetch_fred_series(series_id)
                series[series_id] = pd.Series(
                    frame["value"].values, index=pd.to_datetime(frame["date"])
                )
        except Exception as exc:
            logger.warning("macro regime fetch failed, running vol-only: %s", exc)
            return self._cached_flags or {}

        self._cached_flags = macro_stress_flags(series)
        self._cached_at = time.monotonic()
        return self._cached_flags

    def assess(self, vol_percentile: float | None = None) -> RegimeState:
        return classify_regime(vol_percentile, self.macro_flags())
