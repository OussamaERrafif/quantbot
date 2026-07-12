# 04 — Trading Strategy Framework, Intelligence Upgrade & Feature Recommendations

The framework has three tiers: **validated portfolio strategies** (the
existing ensemble/cross-sectional machinery, walk-forward gated),
**discretionary decision support** (the new scanner + insights engine —
explainable setups a human acts on), and **overlays** (sentiment, vol regime,
strategy stops) that scale risk rather than pick trades. Keeping the tiers
separate is deliberate: research-validated systematic trading must never
silently inherit heuristics from the discretionary layer.

---

## 1. What shipped in Phase 1 (`quantbot.intelligence`)

### Day trading (`daytrading.py`)
Five causal components, each scoring [-1, 1] (sign = direction):

| Component | Logic | Weight |
|---|---|---|
| `breakout` | Close beyond prior 20-bar range, scaled by penetration/ATR, volume-confirmed | 0.30 |
| `momentum` | 10-bar ROC normalized by ATR·√n, damped in RSI exhaustion zones | 0.25 |
| `gap` | Overnight gap vs ATR; continuation (gap-and-go) vs intraday fill (fade, contrarian sign) | 0.20 |
| `volume_surge` | ≥2× average volume, direction from the bar's move | 0.15 |
| `reversal` | RSI extreme + rejection bar (close position in range) | 0.10 |

`day_trade_setup()` aggregates → direction, 0–100 score, and an ATR trade
plan (entry, 1.5-ATR stop, 3-ATR target ⇒ 2:1 base R:R) — the **trade scoring
system** and **risk-reward analysis** in one artifact.

### Swing trading (`swing.py`)
- Trend: EMA20 vs EMA50 direction, **ADX** strength (no-trade below ADX 18).
- **Support/resistance**: swing-pivot clustering ranked by touch count.
- Entry: pullback-to-EMA20 quality with RSI reset gating.
- Exits: structure-based (nearest level) with ATR fallback; setups with R:R
  < 1:1 are demoted. `scan_universe()` ranks a basket.

### Insights engine (`insights.py`)
Detectors: unusual volume, day setups, swing setups, overextension
(mean-reversion risk), sentiment skew. Every `Insight` carries **signal
strength (0–100), confidence (0–1), risk level (vol-derived low/med/high),
supporting indicators, and a trade plan**; ranking = strength × confidence ×
risk discount. Explanations are generated text tied to the actual numbers —
"explain why it's moving" comes from the volume/gap/news detectors.

### Portfolio intelligence (`analytics.py`, `/api/analytics`)
Exposure (gross/net), weights vs the per-asset cap, normalized HHI
concentration, sector allocation (wired to the Moroccan sector map), and
plain-language warnings. Position-sizing recommendations reuse the risk
engine's vol targeting.

---

## 2. Framework rules (how new strategies enter)

1. **Register** in `strategies/registry.py` with status
   (`core|supporting|optional`) and an honest description.
2. **Causality check**: rolling windows only; a test must assert no look-ahead
   (shift-invariance on truncated history).
3. **Validation gate**: cost-aware backtest + walk-forward (mean Sharpe ≥ 1.5,
   worst fold MaxDD ≤ 15%) before any `core` promotion. Discretionary-layer
   scanners are exempt from the gate but must publish their score components
   (explainability requirement).
4. **Risk overlay always applies**: vol-regime scalar, strategy stop, kill
   switches, and portfolio caps are non-negotiable wrappers.
5. **Paper first**: any new strategy trades the `PaperBroker` for ≥ 20 sessions
   before touching Alpaca live routing.

---

## 3. Recommendations

| Rec | Current issue | Proposed solution | Impact | Complexity | Biz value | Priority |
|---|---|---|---|---|---|---|
| Intraday bars in scanner | Day components run on daily bars; "day trading" is really next-day prep | Provider protocol (R1) exposes 5m/15m bars; ATR/VWAP on intraday; session-aware gap logic | True intraday setups | Medium | High | High |
| VWAP + volume profile | No intraday value reference | VWAP series + session volume-at-price histogram; feed scanner + chart overlay | Standard day-trader toolkit | Medium | High | High |
| Backtest the scanner | Scanner is heuristically weighted (0.30/0.25/…) | Event-study harness: forward returns after each component fires; re-fit weights quarterly; publish hit rates in UI | Turns heuristics into measured edges; feeds confidence calibration | Medium | Very high | High |
| Confidence calibration | `confidence` values are designed, not measured | Log every insight → outcome; calibrate (isotonic) so "70%" means 70% | Trust in the product's core number | Medium | Very high | High (after logging exists) |
| Multi-timeframe confluence | Signals are single-timeframe | Daily trend gate × intraday trigger ("trade with the tide") | Fewer counter-trend day setups | Low-Medium | High | Medium |
| Correlation matrix + market breadth | No cross-asset view | Rolling correlation endpoint + advance/decline, %>MA50 breadth for watchlist & MASI | Pro analytics tab | Low | Medium | Medium |
| Earnings/dividend event overlay | Insights ignore known events | Corporate-actions calendar (doc 05) flags "earnings in 2d" on insights | Avoids event-blind trade plans | Medium | High | Medium |
| ML ranking layer | Hand-weighted ensemble | Gradient-boosted ranker over component features once outcome logs exist (optuna/xgboost extras already declared) | Data-driven prioritization | High | Medium-High | Low (Phase 4) |
| LLM insight narration | Template-generated explanations | Optional LLM pass that narrates the numeric evidence (never generates signals) with strict grounding | Beginner-persona readability | Low-Medium | Medium | Low |
| Options/derivatives support | Equities only | Out of scope until BVC core is done; revisit with international expansion | — | High | Unclear | Low |

**Guardrail recommendation (Critical, ongoing)**: keep the insights engine
advisory. Auto-execution of scanner output must remain behind an explicit
`core` promotion through the validation gate — the current separation between
`LiveTrader` (validated ensemble) and the scanner (advisory) is correct;
document it and enforce in review.
