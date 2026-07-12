"""Strategies from the precious-metals research update (docs/08).

Covers the regime filter (N2), carry-basis proxy (N1), regime-gated relative
value (N3), the trend-dominant ensemble re-weighting, and the stochastic
demotion in the live trader.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quantbot.models import SignalDirection
from quantbot.settings import Settings
from quantbot.strategies.regime import (
    BREAKEVEN_SERIES,
    DOLLAR_SERIES,
    REAL_YIELD_SERIES,
    RegimeFilter,
    classify_regime,
    macro_stress_flags,
)
from quantbot.strategies.signals import (
    carry_basis_snapshot,
    ensemble_series,
    regime_weights,
    relative_value_snapshot,
)


def _series(values: list[float]) -> pd.Series:
    return pd.Series(values, index=pd.date_range("2026-01-01", periods=len(values)))


# ------------------------------------------------------------- regime filter


def test_macro_stress_flags() -> None:
    calm = {
        REAL_YIELD_SERIES: _series([1.5] * 80),
        BREAKEVEN_SERIES: _series([2.2] * 80),
        DOLLAR_SERIES: _series([120.0] * 80),
    }
    assert not any(macro_stress_flags(calm).values())

    stressed = {
        REAL_YIELD_SERIES: _series(list(np.linspace(1.5, 2.3, 80))),   # +0.8 pct pts
        BREAKEVEN_SERIES: _series(list(np.linspace(2.2, 1.6, 80))),    # -0.6 pct pts
        DOLLAR_SERIES: _series(list(np.linspace(120.0, 128.0, 80))),   # +6.7%
    }
    flags = macro_stress_flags(stressed)
    assert flags["real_yield_spike"] and flags["breakeven_collapse"] and flags["dollar_squeeze"]


def test_classify_regime_states() -> None:
    assert classify_regime(0.3, {}).label == "permissive"
    assert classify_regime(0.3, {}).scalar == 1.0

    elevated = classify_regime(0.85, {})
    assert elevated.label == "cautious" and elevated.scalar == 0.5

    blowout = classify_regime(0.97, {"real_yield_spike": True})
    assert blowout.blocked and blowout.scalar == 0.0

    # macro-only path (trader leaves vol to the risk engine)
    one_flag = classify_regime(None, {"dollar_squeeze": True})
    assert one_flag.label == "cautious" and one_flag.scalar == 0.7

    three_flags = classify_regime(
        None, {"dollar_squeeze": True, "real_yield_spike": True, "breakeven_collapse": True}
    )
    assert three_flags.label == "cautious" and abs(three_flags.scalar - 0.343) < 1e-6

    # elevated vol on top of full macro stress crosses the blocked ceiling
    assert classify_regime(0.85, {"dollar_squeeze": True, "real_yield_spike": True}).blocked


def test_regime_filter_degrades_without_fred_key() -> None:
    settings = Settings(FRED_API_KEY="", _env_file=None)
    state = RegimeFilter(settings).assess(vol_percentile=0.4)
    assert state.permissive and state.scalar == 1.0


def test_regime_filter_with_injected_series() -> None:
    settings = Settings(FRED_API_KEY="", _env_file=None)
    injected = {REAL_YIELD_SERIES: _series(list(np.linspace(1.0, 2.0, 80)))}
    state = RegimeFilter(settings, macro_series=injected).assess()
    assert state.components["stress_flags"] == ["real_yield_spike"]
    assert state.scalar == 0.7


# ---------------------------------------------------------------- carry/basis


def test_carry_basis_signal_directions() -> None:
    spot = _series([100.0] * 200)
    # contango steepening: futures premium widens -> negative carry -> short
    widening = spot * (1.0 + np.linspace(0.001, 0.05, 200))
    direction, confidence = carry_basis_snapshot(widening, spot)
    assert direction is SignalDirection.SHORT and confidence > 0

    # basis narrowing into backwardation -> positive carry -> long
    narrowing = spot * (1.0 + np.linspace(0.05, -0.02, 200))
    direction, confidence = carry_basis_snapshot(narrowing, spot)
    assert direction is SignalDirection.LONG and confidence > 0

    # stable basis -> flat
    stable = spot * 1.01
    assert carry_basis_snapshot(stable, spot)[0] is SignalDirection.FLAT

    # no overlap -> flat, no crash
    lonely = pd.Series([1.0, 2.0], index=pd.date_range("2020-01-01", periods=2))
    assert carry_basis_snapshot(lonely, _series([1.0, 2.0]))[0] is SignalDirection.FLAT


# ------------------------------------------------------------- relative value


def _cointegrated_pair(shock: float = 0.0, seed: int = 3) -> tuple[pd.Series, pd.Series]:
    rng = np.random.default_rng(seed)
    base = np.cumsum(rng.normal(0, 0.01, 300))
    a = 100.0 * np.exp(base + rng.normal(0, 0.002, 300))
    b = 50.0 * np.exp(base + rng.normal(0, 0.002, 300))
    a[-1] *= 1.0 + shock  # push the spread residual out
    return _series(list(a)), _series(list(b))


def test_relative_value_enters_on_stretched_residual() -> None:
    a, b = _cointegrated_pair(shock=0.06)
    result = relative_value_snapshot(a, b)
    assert result["active"] is True
    assert result["z"] >= 2.0
    assert result["leg_a"] == -1.0 and result["leg_b"] > 0  # short rich leg, vol-parity long
    assert result["vol_parity_b"] > 0


def test_relative_value_stays_flat_inside_band() -> None:
    a, b = _cointegrated_pair(shock=0.0)
    result = relative_value_snapshot(a, b)
    assert result["leg_a"] == 0.0 and result["leg_b"] == 0.0


def test_relative_value_blocks_on_correlation_breakdown() -> None:
    rng = np.random.default_rng(11)
    a = _series(list(100.0 * np.exp(np.cumsum(rng.normal(0, 0.01, 300)))))
    b = _series(list(50.0 * np.exp(np.cumsum(rng.normal(0, 0.01, 300)))))
    result = relative_value_snapshot(a, b)
    assert result["active"] is False
    assert result["leg_a"] == 0.0 and result["leg_b"] == 0.0
    assert result["reason"] in ("correlation breakdown", "cointegration regime inactive")


def test_relative_value_needs_history() -> None:
    short_a, short_b = _series([1.0] * 10), _series([1.0] * 10)
    assert relative_value_snapshot(short_a, short_b)["reason"] == "insufficient history"


# ------------------------------------------------- ensemble & trader demotion


def test_ensemble_is_trend_dominant() -> None:
    mr_weight, mom_weight = regime_weights(0.0)
    assert mom_weight == 0.5  # trend never below half the score
    mr_weight, mom_weight = regime_weights(1.0)
    assert mom_weight == 0.8

    rng = np.random.default_rng(5)
    trend = _series(list(100.0 * np.exp(np.cumsum(rng.normal(0.004, 0.01, 250)))))
    assert float(ensemble_series(trend).iloc[-1]) > 0


def test_registry_reflects_docs08_target_state() -> None:
    from quantbot.strategies.registry import StrategyRegistry

    catalog = StrategyRegistry().catalog()
    assert catalog["time_series_momentum"]["status"] == "core"
    assert catalog["carry_basis"]["status"] == "core"
    assert catalog["regime_filter"]["status"] == "gate"
    assert catalog["stochastic_oscillator"]["status"] == "confirmation"
    assert catalog["gold_silver_rv"]["status"] == "optional"
    assert catalog["strategic_macro_allocation"]["status"] == "supporting"
    assert "pairs_trading" not in catalog  # absorbed into gold_silver_rv


# --------------------------------------------------- intraday gates (N4/N5)


def _ohlcv_history(closes: np.ndarray, volume: float = 5e6, last_volume: float | None = None) -> pd.DataFrame:
    volumes = np.full(len(closes), volume)
    if last_volume is not None:
        volumes[-1] = last_volume
    return pd.DataFrame(
        {
            "Open": closes * 0.999,
            "High": closes * 1.005,
            "Low": closes * 0.995,
            "Close": closes,
            "Volume": volumes,
        },
        index=pd.date_range("2026-01-01", periods=len(closes)),
    )


def test_liquidity_gate_blocks_thin_names() -> None:
    from quantbot.intelligence.daytrading import day_trade_setup, liquidity_gate

    closes = 100.0 * np.exp(np.cumsum(np.full(60, 0.01)))  # strong uptrend
    liquid = _ohlcv_history(closes, volume=5e6)
    assert liquidity_gate(liquid)["state"] == "liquid"

    thin = _ohlcv_history(closes, volume=10.0)  # ~$1k/day traded
    gate = liquidity_gate(thin)
    assert gate["state"] == "thin" and gate["passed"] is False

    setup = day_trade_setup("THIN", thin)
    assert setup.direction.value == "flat"
    assert setup.gates["blocked_by"] == "liquidity"
    # the liquid version of the same tape is tradeable
    assert day_trade_setup("LIQ", liquid).direction.value != "flat"


def test_liquidity_gate_stays_open_without_volume_data() -> None:
    from quantbot.intelligence.daytrading import liquidity_gate

    closes = 100.0 * np.exp(np.cumsum(np.full(60, 0.005)))
    history = _ohlcv_history(closes).drop(columns=["Volume"])
    gate = liquidity_gate(history)
    assert gate["state"] == "unknown" and gate["passed"] is True


def test_shock_gate_blocks_fading_unresolved_shocks() -> None:
    from quantbot.intelligence.daytrading import day_trade_setup, shock_gate

    rng = np.random.default_rng(9)
    calm = 100.0 * np.exp(np.cumsum(rng.normal(0.0, 0.004, 60)))
    assert shock_gate(_ohlcv_history(calm))["shock"] is False

    # crash bar with a huge range on the latest session -> unresolved shock
    shocked = calm.copy()
    shocked[-1] = shocked[-2] * 0.88
    history = _ohlcv_history(shocked)
    history.iloc[-1, history.columns.get_loc("High")] = shocked[-2] * 1.01
    history.iloc[-1, history.columns.get_loc("Low")] = shocked[-1] * 0.97
    # close near the top of the crash bar: reversal component would fire long
    history.iloc[-1, history.columns.get_loc("Close")] = shocked[-2] * 0.99

    gate = shock_gate(history)
    assert gate["shock"] is True and gate["resolved"] is False

    setup = day_trade_setup("SHOCK", history)
    reversal = next(c for c in setup.components if c.name == "reversal")
    if "gated" in reversal.detail:
        assert reversal.score == 0.0
        assert reversal.detail["gated"] == "unresolved volatility shock"


def test_directional_setups_carry_session_flatten_guidance() -> None:
    from quantbot.intelligence.daytrading import day_trade_setup

    closes = 100.0 * np.exp(np.cumsum(np.full(60, 0.01)))
    payload = day_trade_setup("TREND", _ohlcv_history(closes)).to_dict()
    assert payload["flatten_by"] == "session close"
    assert payload["gates"]["liquidity"]["state"] == "liquid"


# ------------------------------------------------- strategic allocation (N6)


def test_strategic_weights_base_case() -> None:
    from quantbot.strategies.allocation import strategic_weights

    plan = strategic_weights()
    assert plan.gold == 0.50 and plan.silver == 0.20
    assert abs(plan.gold + plan.silver + plan.cash - 1.0) < 1e-9
    assert plan.detail["tilts"] == []


def test_strategic_weights_macro_tilts() -> None:
    from quantbot.strategies.allocation import strategic_weights

    # real-yield spike cuts gold into cash
    plan = strategic_weights({"real_yield_spike": True})
    assert plan.gold == 0.35 and plan.silver == 0.20

    # deflation scare: silver cut, gold added
    plan = strategic_weights({"breakeven_collapse": True})
    assert plan.gold == 0.55 and plan.silver == 0.10

    # full stress: every tilt applies, cash absorbs the rest
    plan = strategic_weights(
        {"real_yield_spike": True, "dollar_squeeze": True, "breakeven_collapse": True}
    )
    assert plan.gold < 0.50 and plan.silver < 0.20
    assert plan.cash > 0.30
    assert len(plan.detail["tilts"]) == 3


def test_strategic_weights_drawdown_overlay_and_cap() -> None:
    from quantbot.strategies.allocation import strategic_weights

    plan = strategic_weights(drawdown=0.10)
    assert plan.detail["drawdown_overlay"] is True
    assert plan.gold == 0.25 and plan.silver == 0.10  # halved

    capped = strategic_weights(max_gross=0.5)
    assert capped.gold + capped.silver + capped.cash <= 0.5 + 1e-9


def test_metals_snapshot_degrades_per_symbol() -> None:
    from quantbot.intelligence.metals import metals_snapshot
    from quantbot.strategies.regime import RegimeFilter

    rng = np.random.default_rng(2)
    base = np.cumsum(rng.normal(0.001, 0.008, 200))
    noise = {s: rng.normal(0.0, 0.003, 200) for s in ("GC=F", "GLD", "SLV")}

    def fetch(symbol: str) -> pd.DataFrame:
        if symbol == "SI=F":
            raise RuntimeError("feed down")
        closes = (100.0 if symbol in ("GC=F", "GLD") else 25.0) * np.exp(base + noise[symbol])
        if symbol == "GC=F":
            closes = closes * 1.01  # small futures premium
        return pd.DataFrame({"Close": closes}, index=pd.date_range("2026-01-01", periods=len(closes)))

    settings = Settings(FRED_API_KEY="", _env_file=None)
    payload = metals_snapshot(fetch, RegimeFilter(settings))

    assert "SI=F" in payload["errors"]
    assert "carry" in payload["metals"]["gold"]      # gold pair intact
    assert "carry" not in payload["metals"]["silver"]  # silver future failed
    assert "tsmom" in payload["metals"]["silver"]      # spot leg still works
    assert payload["relative_value"] is not None       # both spots present
    assert payload["regime"]["label"] == "permissive"


def test_rebalance_cadence() -> None:
    from datetime import date

    from quantbot.strategies.allocation import should_rebalance

    assert should_rebalance(None, date(2026, 7, 12))
    assert should_rebalance(date(2026, 6, 1), date(2026, 7, 12))
    assert not should_rebalance(date(2026, 7, 1), date(2026, 7, 12))
