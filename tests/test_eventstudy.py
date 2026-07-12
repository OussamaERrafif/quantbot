"""Event-study backtest of scanner components (roadmap 4.3)."""

from __future__ import annotations

import numpy as np
import pandas as pd

from quantbot.intelligence.eventstudy import (
    COMPONENTS,
    component_events,
    confidence_multiplier,
    event_study,
)


def _history(n: int = 200, seed: int = 4) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    closes = 100.0 * np.exp(np.cumsum(rng.normal(0.0008, 0.015, n)))
    index = pd.date_range("2025-10-01", periods=n, freq="D")
    opens = np.roll(closes, 1) * (1.0 + rng.normal(0, 0.004, n))
    opens[0] = closes[0]
    return pd.DataFrame(
        {
            "Open": opens,
            "High": np.maximum(opens, closes) * 1.01,
            "Low": np.minimum(opens, closes) * 0.99,
            "Close": closes,
            "Volume": rng.uniform(5e5, 5e6, n),
        },
        index=index,
    )


def test_component_events_have_signed_forward_returns() -> None:
    history = _history()
    events = component_events(history, COMPONENTS["momentum"], threshold=0.2)
    assert events, "a volatile random walk should fire momentum at least once"
    for event in events:
        assert {"bar", "score", "fwd_1", "fwd_3", "fwd_5"} <= set(event)
        # event bars leave room for the longest horizon
        assert event["bar"] + 5 < len(history)


def test_event_study_summary_shape() -> None:
    result = event_study({"AAA": _history(seed=4), "BBB": _history(seed=9)})
    assert set(result["components"]) == set(COMPONENTS)
    momentum = result["components"]["momentum"]
    assert momentum["events"] > 0
    assert 0.0 <= momentum["hit_rate_3d"] <= 1.0
    assert isinstance(momentum["avg_return_3d_pct"], float)
    assert result["symbols"] == ["AAA", "BBB"]
    assert "not auto-applied" in result["note"]


def test_confidence_multiplier_bounds() -> None:
    assert confidence_multiplier(0.5, 50) == 1.0
    assert confidence_multiplier(0.75, 50) == 1.5
    assert confidence_multiplier(0.25, 50) == 0.5
    assert confidence_multiplier(0.9, 50) == 1.5  # clipped
    assert confidence_multiplier(0.8, 5) is None  # too few events
    assert confidence_multiplier(None, 50) is None


def test_event_study_survives_short_history() -> None:
    result = event_study({"TINY": _history(n=20)})
    assert all(c["events"] == 0 for c in result["components"].values())
    assert all(c["confidence_multiplier"] is None for c in result["components"].values())
