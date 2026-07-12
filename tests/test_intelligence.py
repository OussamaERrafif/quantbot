import numpy as np
import pandas as pd
import pytest

from quantbot.intelligence.analytics import portfolio_analytics
from quantbot.intelligence.breadth import correlation_matrix, market_breadth
from quantbot.intelligence.daytrading import (
    breakout_component,
    day_trade_setup,
    gap_component,
    volume_surge_component,
)
from quantbot.intelligence.indicators import (
    adx_series,
    atr_series,
    rsi_series,
    support_resistance_levels,
    volume_ratio,
)
from quantbot.intelligence.insights import InsightEngine
from quantbot.intelligence.swing import scan_universe, swing_setup
from quantbot.models import SignalDirection


def make_frame(closes, volumes=None, opens=None):
    closes = pd.Series(closes, dtype=float)
    index = pd.date_range("2026-01-01", periods=len(closes), freq="D")
    closes.index = index
    opens = pd.Series(opens, dtype=float, index=index) if opens is not None else closes.shift(1).fillna(closes.iloc[0])
    high = pd.concat([opens, closes], axis=1).max(axis=1) * 1.005
    low = pd.concat([opens, closes], axis=1).min(axis=1) * 0.995
    volume = pd.Series(volumes, dtype=float, index=index) if volumes is not None else pd.Series(1_000_000.0, index=index)
    return pd.DataFrame({"Open": opens, "High": high, "Low": low, "Close": closes, "Volume": volume})


def trending_frame(n=120, drift=0.004, seed=7):
    rng = np.random.default_rng(seed)
    closes = 100.0 * np.cumprod(1.0 + drift + rng.normal(0.0, 0.004, n))
    return make_frame(closes)


def choppy_frame(n=120, seed=11):
    # directionless oscillation around 100 with noise so highs/lows vary bar to bar
    rng = np.random.default_rng(seed)
    closes = 100.0 + 2.5 * np.sin(np.arange(n) * 2.0 * np.pi / 10.0) + rng.normal(0.0, 0.4, n)
    return make_frame(closes)


# ------------------------------------------------------------------ indicators

def test_rsi_bounds_and_direction():
    up = trending_frame()
    rsi = rsi_series(up["Close"])
    assert rsi.between(0.0, 100.0).all()
    assert float(rsi.iloc[-1]) > 55.0


def test_atr_positive():
    frame = trending_frame()
    atr = atr_series(frame["High"], frame["Low"], frame["Close"])
    assert float(atr.iloc[-1]) > 0.0


def test_adx_trend_vs_chop():
    trend_adx = float(adx_series(*[trending_frame()[c] for c in ("High", "Low", "Close")]).iloc[-1])
    chop_adx = float(adx_series(*[choppy_frame()[c] for c in ("High", "Low", "Close")]).iloc[-1])
    assert trend_adx > chop_adx


def test_support_resistance_levels():
    closes = ([100, 102, 104, 102, 100, 98, 100, 102, 104, 102, 100, 98] * 8) + [101]
    frame = make_frame(closes)
    levels = support_resistance_levels(frame["High"], frame["Low"], frame["Close"])
    assert levels, "expected clustered levels from a ranging market"
    kinds = {lvl["kind"] for lvl in levels}
    assert kinds <= {"support", "resistance"}
    assert all(lvl["touches"] >= 1 for lvl in levels)


def test_volume_ratio_surge():
    volumes = [1_000_000.0] * 59 + [4_000_000.0]
    frame = make_frame([100.0 + i * 0.1 for i in range(60)], volumes=volumes)
    assert volume_ratio(frame["Volume"]) == pytest.approx(4.0, rel=0.05)


# ------------------------------------------------------------------ day trading

def test_gap_component_detects_gap_and_go():
    closes = [100.0] * 59 + [105.5]
    opens = [100.0] * 59 + [104.0]  # opens 4% above prior close, keeps running
    frame = make_frame(closes, opens=opens)
    component = gap_component(frame)
    assert component.score > 0.3
    assert component.detail["mode"] == "gap-and-go"


def test_breakout_component_long():
    closes = [100.0 + (i % 3) * 0.2 for i in range(59)] + [104.0]
    volumes = [1_000_000.0] * 59 + [3_000_000.0]
    frame = make_frame(closes, volumes=volumes)
    component = breakout_component(frame)
    assert component.score > 0.2
    assert component.detail["broke"] == "high"


def test_volume_surge_component():
    closes = [100.0] * 59 + [103.0]
    volumes = [1_000_000.0] * 59 + [5_000_000.0]
    frame = make_frame(closes, volumes=volumes)
    component = volume_surge_component(frame)
    assert component.score > 0.0
    assert component.detail["volume_x"] > 2.0


def test_day_trade_setup_produces_plan():
    closes = [100.0 + (i % 3) * 0.2 for i in range(59)] + [104.0]
    volumes = [1_000_000.0] * 59 + [3_000_000.0]
    setup = day_trade_setup("TEST", make_frame(closes, volumes=volumes))
    assert setup.direction is SignalDirection.LONG
    assert setup.score > 0.0
    assert setup.stop < setup.entry < setup.target
    assert setup.risk_reward and setup.risk_reward >= 1.5
    payload = setup.to_dict()
    assert {"symbol", "direction", "score", "entry", "stop", "target", "components"} <= set(payload)


def test_day_trade_setup_flat_on_quiet_market():
    setup = day_trade_setup("TEST", make_frame([100.0] * 80))
    assert setup.direction is SignalDirection.FLAT
    assert setup.entry is None


# ------------------------------------------------------------------ swing

def test_swing_setup_long_in_uptrend():
    setup = swing_setup("TEST", trending_frame())
    assert setup.direction is SignalDirection.LONG
    assert setup.entry is not None and setup.stop is not None and setup.target is not None
    assert setup.stop < setup.entry
    assert setup.trend_strength > 18.0


def test_swing_setup_flat_in_chop():
    setup = swing_setup("TEST", choppy_frame())
    assert setup.direction is SignalDirection.FLAT


def test_swing_scan_ranks_best_first():
    ranked = scan_universe({"UP": trending_frame(), "CHOP": choppy_frame()}, min_score=10.0)
    assert [s["symbol"] for s in ranked] == ["UP"] or ranked[0]["symbol"] == "UP"


# ------------------------------------------------------------------ insights

def test_insight_engine_scan_shape_and_ranking():
    engine = InsightEngine(day_score_floor=5.0, swing_score_floor=5.0)
    closes = [100.0 + (i % 3) * 0.2 for i in range(59)] + [104.0]
    volumes = [1_000_000.0] * 59 + [4_000_000.0]
    histories = {"BRK": make_frame(closes, volumes=volumes), "QUIET": make_frame([100.0] * 80)}
    insights = engine.scan(histories, {"BRK": {"score": 0.6, "label": "bullish", "articles": 4}})
    assert insights, "expected at least one insight"
    first = insights[0]
    assert {"symbol", "kind", "headline", "explanation", "signal_strength", "confidence", "risk_level", "priority"} <= set(first)
    priorities = [i["priority"] for i in insights]
    assert priorities == sorted(priorities, reverse=True)
    assert all(i["symbol"] == "BRK" for i in insights)  # quiet market yields nothing


def test_insight_unusual_volume():
    engine = InsightEngine()
    closes = [100.0] * 59 + [104.0]
    volumes = [1_000_000.0] * 59 + [6_000_000.0]
    insights = engine.generate("VOL", make_frame(closes, volumes=volumes))
    kinds = {i.kind for i in insights}
    assert "unusual-volume" in kinds


# ------------------------------------------------------------------ analytics

def test_portfolio_analytics():
    positions = [
        {"symbol": "ATW", "quantity": 100.0, "avg_price": 500.0},
        {"symbol": "IAM", "quantity": 50.0, "avg_price": 100.0},
    ]
    prices = {"ATW": 520.0, "IAM": 95.0}
    result = portfolio_analytics(
        positions, prices, equity=100_000.0,
        sectors={"ATW": "Banks", "IAM": "Telecom"}, max_position_size=0.10,
    )
    assert result["gross_exposure"] == pytest.approx(0.56750, rel=1e-3)
    assert result["positions"][0]["symbol"] == "ATW"  # largest weight first
    assert result["positions"][0]["over_limit"] is True
    assert result["sector_allocation"]["Banks"] > result["sector_allocation"]["Telecom"]
    assert any("cap" in w for w in result["warnings"])


# ------------------------------------------------------------------ breadth

def test_correlation_matrix_shape_and_pairs():
    histories = {
        "AAA": trending_frame(seed=1),
        "BBB": trending_frame(seed=2),
        "CCC": choppy_frame(seed=3),
    }
    result = correlation_matrix(histories, lookback=30)
    assert result["symbols"] == ["AAA", "BBB", "CCC"]
    assert len(result["matrix"]) == 3
    assert len(result["matrix"][0]) == 3
    assert result["average"] is not None
    assert {"a", "b", "correlation"} <= set(result["highest_pair"])
    assert {"a", "b", "correlation"} <= set(result["lowest_pair"])


def test_market_breadth_tiles_and_empty_input():
    histories = {
        "UP": trending_frame(drift=0.006, seed=4),
        "DOWN": trending_frame(drift=-0.004, seed=5),
    }
    result = market_breadth(histories)
    assert result["total"] == 2
    assert result["tiles"]["advancers"] + result["tiles"]["decliners"] + result["tiles"]["unchanged"] == 2
    assert "pct_above_sma50" in result["tiles"]
    assert all({"symbol", "change_pct", "new_high", "new_low"} <= set(row) for row in result["per_symbol"])
    assert market_breadth({}) == {"total": 0, "tiles": {}, "per_symbol": []}
