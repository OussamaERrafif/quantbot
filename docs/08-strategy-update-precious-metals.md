# 08 — Strategy Update from the Precious-Metals Deep Research Report

Source: `deep-research-report.md` (Advanced Quantitative Trading Strategies for
Gold and Silver). This doc translates that research into a concrete
keep / update / new plan for the strategies in `strategies/registry.py` and the
intelligence layer.

**Implementation status**: first wave shipped — ✅ N2 `regime_filter`
(`strategies/regime.py`: FRED stress flags + vol state, wired into the live
trader as a macro gate), ✅ ensemble re-weighting (momentum floor 0.50 / ceiling
0.80 — trend never below half the score), ✅ stochastic demoted to
confirmation-only in `trader.py` (±15% confidence tilt, never sets direction),
✅ N1 `carry_basis` proxy (`carry_basis_series/_snapshot` in `signals.py`),
✅ N3 `gold_silver_rv` (`relative_value_snapshot`: trailing-window cointegration
gate, conditional-vol residual, dollar-vol-parity legs, correlation-breakdown
block; supersedes `pairs_trading` in the registry — `pairs_snapshot` retained
as a low-level helper). Second wave: ✅ N4/N5 shipped as gates inside the day
suite (`liquidity_gate` blocks thin names — same gate docs/05 requires for BVC
scanners; `shock_gate` zeroes the reversal component while a volatility shock
is unresolved; directional plans carry `flatten_by: session close`), ✅ N6
`strategies/allocation.py` (`strategic_weights`: gold-first/silver-second base
50/20/30, macro-flag tilts, drawdown overlay halving metals beyond 8%, leverage
cap, `should_rebalance` cadence). Third wave: ✅ live wiring —
`intelligence/metals.py` (`metals_snapshot`: per-metal TSMOM + carry on
GC=F/GLD and SI=F/SLV, gold–silver relative value, regime block, allocation
plan; per-symbol failures degrade gracefully), `/api/metals` endpoint (cached
histories, portfolio drawdown feeds the overlay), and a Metals dashboard tab
(regime gate, trend/carry per metal, RV diagnostics, allocation weights).
Registry updated to the §5 target state; tests in
`tests/test_strategy_update.py` + `tests/test_web_api.py`. Remaining: an
executable rebalance loop if the allocation sleeve goes live (weights are
advisory today).

The report's core thesis, applied to QuantBot:

1. The most robust, cost-surviving edges are **time-series momentum + carry/basis
   + volatility-normalized sizing**, gated by **regime filters** — not
   single-indicator rules.
2. Sophistication should **gate, size, and execute** robust signals, not rescue
   weak ones. ML/RL come only after transparent baselines beat costs.
3. Gold ≠ silver: gold is a macro/safe-haven asset (real yields, dollar,
   central-bank demand); silver is high-beta cyclical/industrial. Spread trades
   between them are state-dependent, never mechanical.
4. The biggest failure mode is **fragile signal from unrealistic backtests**
   (ignored rolls, costs, margin dynamics, revised macro data, overfitting).

---

## 1. KEEP — validated by the research, no redesign needed

| Strategy | Registry status | Why it stays |
|---|---|---|
| `time_series_momentum` | supporting → **promote to core** | The report's single most robust commodity effect ("persistent across commodity futures"). Already vol-normalized here. Should dominate the metals blended score. |
| `cross_sectional_momentum` | core (unchanged) | Stays core for the US equity universe. Not applicable to a two-metal book (cross-section too small), so it simply doesn't extend to the metals sleeve. |
| `news_sentiment` | supporting (unchanged) | Report confirms sentiment adds value in vol forecasting and as a conditioning input. Our design — bounded confidence **tilt**, never a standalone trigger — is exactly the "gate and size, don't rescue" posture the report prescribes. |
| `insights_engine` | supporting (unchanged) | Matches the report's attribution requirement: every position must answer "what sleeve made money, what factor drove it." Explainable ranked output is the right shape. |
| `swing_scanner` | supporting (unchanged) | Aligns with the swing factor-blend sleeve (trend + strength + structure). Gains a regime gate (see §2) but the core EMA/ADX/S-R logic is consistent with the evidence. |

## 2. UPDATE — keep the strategy, change how it's used

| Strategy | Change | Report rationale |
|---|---|---|
| `ensemble` (in `signals.py`) | From flat blend → **weighted blended score**: trend + carry dominate; mean-reversion/oscillator are conditional overlays; entry only when the score clears a threshold **and** the regime filter is permissive. | "Regime-filtered factor blends rather than single-indicator rules"; momentum and carry "should dominate the score." |
| Vol-regime filter (risk layer) | Upgrade from simple high/low-vol scalar → **HAR-style realized-vol layer** (daily/weekly/monthly RV components, optionally semivariance). Used for sizing, stops, and *when-not-to-trade* gating. | HAR models "directly support stop placement, leverage targeting, and execution scheduling"; regime-switching vol models are "especially useful as gating models for when not to trade." |
| `mean_reversion` | Gate entries: fade **only after** an overshoot when volatility state has normalized; never during an unresolved news/event shock. Keep the ADF gate. | "Fade only after overshoot plus spread normalization"; "no fading during unresolved news shocks." |
| `pairs_trading` | Evolve into **regime-filtered relative value**: (a) enter only when the residual z-score is extreme *and* the cointegration regime is active (rolling stability check), not on z-score alone; (b) hedge ratio from rolling **dollar-volatility parity**, not price ratio; (c) correlation-breakdown alarm as a hard exit. | Gold–silver linkage is "cointegrated but state-dependent rather than constant"; "hedge ratios by rolling dollar-volatility equivalence, not simple ounce ratios." |
| `day_trading_suite` | Add three gates to gap/breakout/volume-surge components: **event awareness** (macro-release calendar → blackout or confirm), **liquidity state** (skip thin books/wide spreads), **session flatten** (intraday setups close before end of session). ATR trade plans stay. | Gold intraday jumps concentrate in "U.S. news-intensive hours"; "execution quality is often more important than incremental forecast accuracy"; "flatten before the session close." |
| `stochastic_oscillator` | **Demote**: no longer an independent trigger for the live trader; becomes a confirmation input inside the ensemble only. | Single-indicator rules are the fragile pattern the report warns against; oscillators have no standing in the evidence hierarchy (trend, carry, vol, regime). |

## 3. NEW — strategies to add, in priority order

| # | Strategy | Sleeve | What it does | Data dependency |
|---|---|---|---|---|
| N1 | `carry_basis` | Swing (core, with TSMOM) | Annualized slope between nearby and deferred futures (roll yield); long positive carry, short negative, vol-sized. | Futures term structure. yfinance has individual COMEX contracts but coverage is spotty — start with GC=F/SI=F vs GLD/SLV spot basis as a proxy, upgrade when a proper futures feed exists. |
| N2 | `regime_filter` | All (gate, **never standalone alpha**) | Market-state classifier from real yields (FRED `DFII10`), breakevens (`T10YIE`), broad dollar (`DTWEXBGS`), VIX, realized-vol state. Output: permissive / cautious / blocked, consumed by ensemble, scanners, and the pairs trade. | **FRED adapter already exists** (`FRED_API_KEY` in settings) — cheapest new item with the widest impact. |
| N3 | `gold_silver_rv` | Swing overlay | The report's flagship relative-value design: rolling cointegration on GC/SI (or GLD/SLV at lower leverage), conditional-vol-normalized residual, regime-gated entry, vol-parity hedge. Implemented as the specialized successor of `pairs_trading` (§2). | GLD/SLV via yfinance today; futures later. |
| N4 | `event_aware_breakout` | Intraday | Opening-range breakout confirmed by direction + vol state + macro-event context; time stop, vol stop, end-of-session flatten. Formalizes the report's intraday sleeve as an upgrade of the day suite's breakout component. | Macro-release calendar (FRED release dates; BAM calendar already shipped for Morocco). |
| N5 | `post_shock_reversion` | Intraday | Fade an overshoot only after the shock resolves (vol normalizing, spread recovery proxy: high-low/close). Sized smaller than the breakout sleeve. Upgrade of the day suite's reversal component. | None new. |
| N6 | `strategic_macro_allocation` | Long-term | Monthly/quarterly rebalance across gold, silver (smaller, cyclical sleeve), and cash: weights from real yields, breakevens, dollar direction, and demand-regime tags. Gold-first, silver-second per the evidence. Drawdown overlay, leverage caps. | FRED series (N2 covers most of it); ETF holdings/COT are nice-to-have later. |

**Deliberately deferred** (report says: only after baselines beat costs):
tree-based ML overlays, deep nets, RL execution/sizing, COT-positioning and
ETF-flow features, CVOL implied-vol inputs (no free source).

## 4. Cross-cutting changes the report mandates (not strategies)

These are backtest/risk items, listed here because they decide whether the new
strategies are trustworthy:

- **Cost realism**: the backtest already models fee/slippage; add a
  doubled-and-tripled-cost robustness pass and one-period-lagged execution as
  the default assumption (the report's walk-forward sketch does exactly this).
- **Overfitting control**: walk-forward exists; add subperiod stability and
  parameter-perturbation checks before any new strategy is promoted to `core`.
  CSCV/PBO diagnostics are the eventual gold standard.
- **Vintage-safe macro**: when N2 lands, macro joins must be lagged to release
  dates (ALFRED vintages later); never join revised values as if known in
  real time.
- **Risk engine**: extend kill switches with a news-blackout window and a
  stale-data/abnormal-range kill switch for the intraday sleeve; margin/leverage
  assumptions treated as variable, not constant.
- **Instruments**: the metals sleeve starts on free data — `GC=F`, `SI=F`,
  `MGC=F`, `GLD`, `SLV` via yfinance — which is sufficient for swing and
  long-term sleeves. True intraday microstructure work (order-flow imbalance,
  depth state) is **data-gated** on exchange-grade feeds and stays on the
  wishlist, mirroring how BVC price data gates the Morocco scanners.

## 5. Resulting registry (target state)

| Strategy | Status | Change |
|---|---|---|
| `cross_sectional_momentum` | core | keep (equities) |
| `time_series_momentum` | **core** | promoted; dominates metals score |
| `carry_basis` | **core (metals)** | NEW |
| `regime_filter` | **gate** | NEW — consumed by everything, trades nothing |
| `mean_reversion` | supporting | regime-gated entries |
| `gold_silver_rv` | optional | NEW — successor of `pairs_trading` |
| `pairs_trading` | optional | absorbed into `gold_silver_rv` design |
| `stochastic_oscillator` | **demoted** | ensemble confirmation only |
| `news_sentiment` | supporting | keep |
| `day_trading_suite` | supporting | event/liquidity/session gates |
| `event_aware_breakout` | supporting | NEW (day-suite upgrade) |
| `post_shock_reversion` | supporting | NEW (day-suite upgrade) |
| `swing_scanner` | supporting | regime gate |
| `strategic_macro_allocation` | supporting | NEW (long-term sleeve) |
| `insights_engine` | supporting | keep; add sleeve/factor attribution fields |

**Suggested build order**: N2 regime_filter (FRED is already wired, biggest
leverage) → ensemble re-weighting + `stochastic` demotion → N1 carry_basis
(proxy version) → N3 gold_silver_rv → N4/N5 intraday gates → N6 allocation
sleeve.
