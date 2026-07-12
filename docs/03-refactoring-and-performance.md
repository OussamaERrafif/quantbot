# 03 — Refactoring Plan, Database Optimization & Performance Plan

Principle: the codebase is small and healthy — refactor **surgically along the
seams that block the roadmap** (multi-venue data, auth, caching), not
wholesale. Every item lists the rubric fields; sequencing lives in doc 06.

---

## 1. Refactoring plan

### R1. Market-data provider protocol — **Critical**
- **Current issue**: yfinance calls are embedded in `LiveDataService` and
  `MarketDataAdapters`; adding a venue means editing both (A1).
- **Proposed solution**:
  ```python
  class MarketDataProvider(Protocol):
      venue: str
      def quotes(self, symbols: list[str]) -> list[Quote]: ...
      def bars(self, symbol: str, period: str, interval: str) -> pd.DataFrame: ...
      def news(self, symbols: list[str], limit: int) -> list[NewsItem]: ...
  ```
  Registry keyed by venue with fallback chains (`ProviderChain`). yfinance,
  Alpaca, and the future BVC provider become peers. `LiveDataService` keeps its
  public API and delegates.
- **Impact**: unblocks Morocco; contract tests per provider; isolates vendor drift.
- **Complexity**: Medium · **Value**: Very high · **Priority: Critical**

### R2. Unify snapshot & backtested strategy (A5) — **High**
- **Solution**: `run_symbol` takes `direction, confidence` from
  `ensemble_series(...).iloc[-1]` (sign/magnitude) so the traded rule is the
  validated rule; delete the bespoke snapshot mix or move it to `trader.py`
  where the intraday stochastic ensemble is explicitly a different, live-only
  strategy. Low complexity, high signal-integrity value.

### R3. Decompose `TradingWorkflow.run_symbol` — **Medium**
- 130-line method → `_signal(history)`, `_risk_gates(signal, backtest)`,
  `_persist(...)`, `_size_and_route(...)`. Pure-function extraction; no
  behavior change; enables unit-testing gates in isolation.

### R4. Extract shared walk-forward fold logic (A6) — **Medium**
- One `_fold_metrics(returns, n_splits, min_fold_size)`; wrappers keep API.

### R5. FastAPI app factory + dependency injection (A9) — **Medium**
- `create_app(settings) -> FastAPI` with lifespan-managed `QuantBotApp`;
  endpoints take `Depends(get_bot)`. Enables test isolation and future
  multi-config deployments. Include proper HTTP status codes for errors
  (currently every failure is a 200 with `{"error": ...}`).

### R6. Promote magic numbers to settings — **Low**
- `MIN_ORDER_NOTIONAL`, `STOCHASTIC_WEIGHT`, walk-forward thresholds
  (`sharpe>=1.5`, `maxdd<=15%`), scanner floors. Keeps tuning out of code.

### R7. Replace deprecated `alpaca-trade-api` with `alpaca-py` (S8) — **Medium**
- The old SDK is EOL and breaks installs (msgpack pin). Contained to
  `execution/paper.py`, `live.py`, `data/adapters.py`.

### R8. Typed API responses — **Low**
- Pydantic response models for the new endpoints (scanner/insights already
  return stable dict shapes from dataclasses — formalize) → OpenAPI docs
  become a real integration contract.

---

## 2. Caching & API-efficiency plan

| Layer | Today | Plan | TTL |
|---|---|---|---|
| Quotes | every client poll hits yfinance | in-process TTL cache + single-flight lock (one fetch per key regardless of concurrent clients); Redis backend when available | 5–10 s |
| Intraday bars | per chart refresh (30 s) hits vendor | cache per (symbol, period, interval); serve stale-while-revalidate | 30–60 s |
| News + sentiment | 90 s poll per client | cache scored items; sentiment scoring memoized by title hash | 120 s |
| Daily history (scanner/insights) | fetched per request per symbol | cache full frames per symbol/day; invalidate at venue close | 1 trading day |
| Market status / calendar | computed per request (cheap) | leave as-is | — |

Then cut client polling in half where the cache makes responses cheap, and in
Phase 3 move quotes/positions to a WebSocket broadcast (`/ws/stream`) fed by
one server-side refresher — N clients, 1 vendor call.

**Expected impact**: vendor calls drop ~90%; dashboard first-paint under 1 s
(quotes served from warm cache); rate-limit bans avoided.
**Complexity**: Low–Medium · **Priority: High**

---

## 3. Database optimization plan

Current state: SQLite via SQLAlchemy 2.0; four tables; per-row sessions; DDL
executed per request in one endpoint; full-table scans in `list_signals`.

| # | Issue | Solution | Impact | Complexity | Priority |
|---|---|---|---|---|---|
| D1 | `create_schema()` on hot path (`/api/positions`) | Create once at app startup (lifespan); Alembic owns DDL thereafter | Removes per-request DDL + lock contention | Low | High |
| D2 | No migrations (A4) | Alembic baseline + autogenerate; CI check that models == head | Safe evolution | Low | High |
| D3 | Missing composite indexes | `(symbol, created_at)` on signals/orders; `(symbol, timestamp)` unique on market_bars (also dedupes re-runs) | O(log n) recent-by-symbol queries | Low | High |
| D4 | Unbounded `list_signals()` | `list_signals(symbol=None, since=None, limit=500)` + repository pagination | Memory-safe dashboards | Low | Medium |
| D5 | Bar storage duplicates rows on every run | Upsert on `(symbol, timestamp)`; retention job (e.g. keep 2 y daily, 30 d intraday) | Bounded DB size | Low-Medium | Medium |
| D6 | Per-row session/commit in `save_*` | `save_many` batch APIs for universe runs (30 signals = 1 commit) | 10–30× faster universe persist | Low | Medium |
| D7 | SQLite under concurrent web + trader writes | Enable WAL mode now; document Postgres cutover (URL already supported) at first multi-process deployment | No `database is locked` surprises | Low | Medium |
| D8 | No backup story | Nightly `.backup`/`pg_dump` to object storage + restore runbook | Recovery guarantee | Low | High (ops) |

---

## 4. Performance plan (targets & measures)

| Metric | Baseline (measured/estimated) | Target | How |
|---|---|---|---|
| Dashboard first meaningful paint | 2–6 s (blocked on first yfinance quote batch) | < 1 s | Warm server cache + skeleton rows |
| `/api/quotes` p50 (cached) | 1–4 s | < 50 ms | §2 cache |
| `/api/insights` for 6 symbols | 6–20 s cold (6 serial history fetches) | < 2 s warm, < 6 s cold | Daily-frame cache + `ThreadPoolExecutor` fan-out fetch |
| Vendor calls per client-hour | ~700 (5 pollers) | < 60 | Cache + WebSocket push |
| Bundle size | ~210 KB JS (lightweight-charts) + 30 KB page — already lean; keep zero-framework discipline | ≤ 250 KB | Budget check in CI |
| Trader cycle jitter | grows with cycle time | < 1 s | R7 fixed-rate scheduling |
| Universe persist (30 symbols) | ~30 commits | 1 commit | D6 |

Instrumentation before optimization: add timing middleware (request duration
histogram by route) and a `X-Cache: hit|miss` header so improvements are
measurable, not vibes.
