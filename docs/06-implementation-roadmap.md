# 06 — Prioritized Implementation Roadmap

Consolidated sequencing of every recommendation in docs 01–05. Phases are
scoped to be shippable increments; within a phase, items are ordered by
(value ÷ effort) and dependency.

## Phase 1 — Foundation & Intelligence ✅ (shipped with this audit)

| Item | Refs | Status |
|---|---|---|
| Markets module: US + Casablanca venue clocks, BVC holidays, instrument catalog, sectors | 05 | ✅ |
| Intelligence engine: day suite, swing scanner, insights, portfolio analytics | 04 | ✅ |
| API: scanner / insights / heatmap / analytics / markets / morocco | 01-A1 (partial) | ✅ |
| Dashboard redesign: themes, ARIA, Scanner/Insights/Morocco tabs, heatmap, XSS escaping | 02-U1..U6, S2 | ✅ |
| `quantbot scan` CLI; 27 new tests (71 total) | — | ✅ |

## Phase 2 — Production Hardening (≈ 3–5 weeks)

| # | Item | Refs | Priority | Complexity |
|---|---|---|---|---|
| 2.1 | ✅ Server-side TTL cache + single-flight for quotes/bars/news/history; timing middleware + X-Cache header (`cache.py`, TTLs configurable via `QB_*_CACHE_TTL`) | 03 §2 | **Critical** | Shipped |
| 2.2 | ✅ Authentication (HMAC-signed session cookies) + RBAC (viewer/trader/admin) + login & heavy-endpoint rate limiting; `describe()` credential redaction; login overlay in dashboard (`security.py`; enable with `QB_AUTH_ENABLED` + `QB_*_PASSWORD`) | 01-S1,S4,S5 | **Critical** | Shipped |
| 2.3 | ✅ Provider protocol (R1): `MarketDataProvider` + `YFinanceProvider` + `MarketauxNewsProvider` behind `data/providers.py`; venue registry; contract tests | 01-A1, 03-R1 | **Critical** | Shipped |
| 2.4 | ✅ Alembic migrations (baseline + index revisions, legacy DBs auto-stamped); composite `(symbol, created_at)` indexes; unique `(symbol, timestamp)` bar upsert; windowed `list_signals(symbol, since, limit)`; SQLite WAL mode; startup runs `repository.migrate()` | 03-D1..D5,D7 | High | Shipped |
| 2.5 | ✅ Traded snapshot now IS the last value of the backtested `ensemble_series` (R2 — research/live parity); `run_symbol` decomposed into snapshot/persist/route steps (R3); walk-forward fold logic deduplicated (R4) | 01-A5,A6 | High | Shipped |
| 2.6 | ✅ Structured JSON logging (`QB_LOG_JSON`), `/metrics` in Prometheus text format (requests, durations, cache hit/miss, uptime), optional Sentry via `QB_SENTRY_DSN` + `quantbot[monitoring]` extra, `/healthz`, timing headers | 01 §3 | High | Shipped |
| 2.7 | ✅ Migrated to `alpaca-py` (broker, executions, historical bars); deprecated `alpaca-trade-api` removed (also fixes the msgpack install failure on Py3.11). Remaining: dependency lockfile + pip-audit in CI | 01-S7,S8 | Medium | Shipped (SDK) |
| 2.8 | ✅ `quantbot backup` (SQLite online backup + state file, `--keep` retention) + docs/07-ops-runbook.md (restore steps, pg_dump guidance, monitoring alerts, deploy checklist). Remaining: wire cron/object-storage per deployment | 03-D8 | High (ops) | Shipped (tooling) |
| 2.9 | ✅ FastAPI dependency injection via `app.state` + `Depends()` accessors; default web app no longer exposes module-level `bot`/`live` singletons; data endpoints validate malformed requests with 400 and raise 5xx failures instead of returning `200 {"error": ...}` | 03-R5 | Medium | Shipped |

## Phase 3 — Moroccan Market Launch (≈ 4–8 weeks, gated on data deal)

| # | Item | Refs | Priority |
|---|---|---|---|
| 3.1 | **Secure BVC data feed** (official delayed/EOD subscription) → `CasablancaProvider` | 05 P2 | **Critical — start commercial process immediately** |
| 3.2 | Historical backfill (≥5 y EOD) + local bar store | 05 | Critical |
| 3.3 | Moroccan scanners with liquidity gate; movers; liquidity badges | 05 P3 | Critical |
| 3.4 | MASI/MSI20 charts, breadth, relative strength | 05 | High |
| 3.5 | Corporate actions + dividend tracker; event-aware insights | 05, 04 | High |
| 3.6 | ✅ French financial lexicon in `sentiment.py` (auto language detection, accent-aware tokenizer) + `MoroccanNewsProvider` RSS ingestion (Boursenews/Médias24/LeBoursier via `QB_MOROCCO_NEWS_FEEDS`) with BVC ticker tagging, merged into `/api/news` for Moroccan symbols. Remaining: Arabic sentiment (Phase 5) | 05 | High |
| 3.7 | ✅ Ramadan 2026 BVC shortened-session window exposed via `/api/morocco/calendar`; MAD-aware dashboard formatting for Moroccan tickers; first bilingual French/English Morocco tab labels. Remaining: broader French UI strings across non-Morocco tabs | 05, 02 | High |
| 3.8 | ✅ BAM macro module (`markets/macro.py`): expected 2026 Council meeting calendar, policy-rate history + easing/tightening regime tag, seeded BAM/HCP indicators with `as_of`/`source`; `/api/morocco/macro` endpoint + macro card on the Morocco tab. Remaining: live BAM/HCP open-data fetch to replace the seed | 05 | Medium |

## Phase 4 — Trader Experience & Analytics Depth (≈ 4–6 weeks)

| # | Item | Refs | Priority |
|---|---|---|---|
| 4.1 | ✅ Alert center (`alerts.py`): price/change% rules persisted in the state store, one-shot trigger + re-arm, `/api/alerts` CRUD + `/api/alerts/check` polling endpoint (trader role for mutations), dashboard Alerts card with browser notifications. Remaining: insight-rule kinds, server push (ties into 4.6 WebSockets) | 02-U11 | High |
| 4.2 | ✅ Intraday scanner (`intelligence/intraday.py`): session VWAP, opening-range break, volume profile (POC + 70% value area), late-session volume confirmation; `/api/scanner?mode=intraday&interval=5m|15m` (cached bars) + 5M/15M buttons on the Scanner tab; plans flatten by session close | 04 | High |
| 4.3 | ✅ Event-study backtest (`intelligence/eventstudy.py`): replays each day-suite component over history, pools signed +1/+3/+5d forward returns, publishes per-component hit rates + advisory confidence multipliers via `/api/eventstudy` (rate-limited). Guardrail kept: calibration is published, never auto-applied | 04 | High |
| 4.4 | ✅ Diff-based quote table (rows patched in place, selection/scroll survive refresh); watchlist chips with remove/select; typeahead symbol search over curated US catalog (`markets/us.py`) + BVC catalog via `/api/search` | 02 | High |
| 4.5 | ✅ Persona onboarding: first-run beginner/active/pro chooser, persisted header selector, persona-filtered tabs, density toggle, metric tooltips on generated stat tiles | 02 §3 | Medium |
| 4.6 | ✅ WebSocket streaming via `/ws/stream` for quotes, positions, and venue status; dashboard consumes stream with polling fallback and reconnect on watchlist changes | 03 §2 | Medium |
| 4.7 | ✅ Correlation matrix + market breadth (`intelligence/breadth.py`), `/api/breadth` endpoint, and Breadth dashboard tab with rolling matrix, highest/lowest pairs, advance/decline, SMA participation, and 20D highs/lows | 04 | Medium |
| 4.8 | ✅ Multi-timeframe chart grid tab (1D/5D/1M/6M) with EMA20/EMA50 and volume overlays using the existing intraday endpoint | 02 | Medium |
| 4.9 | ✅ Command palette (Ctrl-K), `/` symbol-search focus, numeric tab jumps, and persisted dense layout preference | 02 | Medium-Low |

## Phase 5 — Scale & Differentiation (opportunistic)

- ML ranking layer over logged insight outcomes (04) — after ≥1 quarter of logs.
- LLM narration of insights (grounded, advisory-only) (04).
- Arabic sentiment; PWA/mobile pass; OPCVM tracking (05, 02).
- Second African venue (Tunis/EGX) via the provider protocol — validates the
  international-expansion thesis (05 P4).
- Postgres cutover when multi-process/multi-user (03-D7).

## Standing guardrails (never scheduled, always enforced)

1. Scanner/insights remain **advisory**; auto-execution requires the
   walk-forward validation gate and paper-first burn-in (04 §2).
2. Every strategy change re-runs the causality (no look-ahead) test.
3. Risk overlays (kill switches, vol regime, caps) wrap every execution path.
4. New data vendors enter only behind the provider protocol with contract tests.

## Effort/value at a glance

```
            high value
                │  3.1 BVC feed        2.1 cache
                │  2.2 auth            2.3 provider protocol
   harder ──────┼───────────────────────────────── easier
                │  4.8 chart grid      2.4 migrations
                │  5.x ML/LLM          2.5 signal unification
            low value
```
Top-left quadrant items are strategic bets (do them for the roadmap);
top-right are quick wins (do them now); bottom-left are deliberate deferrals.
