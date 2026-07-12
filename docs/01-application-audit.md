# 01 — Complete Application Audit, Architecture Review & Security Assessment

Scope: full codebase as of commit `ccf276c` (~4,500 LOC Python + one-page web
client), audited file-by-file. Verdict up front: **the foundation is unusually
clean for a project this size** — clear layering, dependency injection via
`QuantBotApp`, causal signals, cost-aware backtests, and a fast mock-driven
test suite. The gaps are in production hardening (auth, migrations,
observability), data-vendor coupling, and the absence of any Moroccan market
capability (addressed in Phase 1).

---

## 1. Architecture review

### What works well (keep)

| Strength | Evidence |
|---|---|
| Clean IoC composition | `app.py` wires pipeline → signals → risk → allocator → backtest → router; every component takes `Settings` and is swappable in tests |
| Causal, cost-aware research | `backtest/engine.py` charges fees+slippage on \|Δposition\|, shifts signals one bar, and walk-forward validates on sequential folds |
| Risk engineering is first-class | Vol targeting, kill switches (drawdown / daily loss / leverage), vol-regime scalar, strategy stop on trailing Sharpe, portfolio caps (gross/net/sector) |
| Graceful degradation everywhere | Redis → JSON file; Marketaux → yfinance news; Alpaca → local paper broker; primary → fallback data source |
| Honest self-description | `describe()` surfaces caveats ("research only, no survivorship-bias handling") |
| Fast deterministic tests | 44 baseline tests, no network, mock adapters/brokers |

### Findings

#### A1. Single-vendor data coupling (yfinance) — **Critical**
- **Current issue**: `LiveDataService` and `DataPipeline` are structurally
  vendor-agnostic, but in practice everything resolves to yfinance. yfinance is
  an unofficial scraper: schema drift (already handled twice in code — see
  `_parse_yf_news_item`, `_normalize_history`), rate limits, and zero SLA. It
  has **no Casablanca coverage**, blocking the core product direction.
- **Proposed solution**: formalize a `MarketDataProvider` protocol (quotes,
  bars, news) with per-venue provider registry; add a BVC provider (see doc 05)
  and keep yfinance as the free US default. Cache at the provider boundary.
- **Expected impact**: unblocks Morocco, removes the biggest availability risk.
- **Complexity**: Medium (2–3 weeks incl. caching). **Business value**: Very high. **Priority: Critical**

#### A2. No authentication or authorization on the web API — **Critical**
- **Current issue**: every endpoint (including `/api/run/{symbol}`, which
  writes signals/orders to the DB when persist=true paths are used, and
  `/api/positions` exposing the whole book) is unauthenticated. Binding
  defaults to 127.0.0.1, which is the only mitigation.
- **Proposed solution**: session-based auth (FastAPI + `itsdangerous` signed
  cookies or OAuth2 password flow + JWT), role model (`viewer`, `trader`,
  `admin`), auth middleware, per-role endpoint guards. Rate-limit mutating
  endpoints. Keep localhost-no-auth as an explicit dev mode flag.
- **Expected impact**: prerequisite for any multi-user or hosted deployment.
- **Complexity**: Medium. **Business value**: Required for productization. **Priority: Critical**

#### A3. Blocking I/O inside async-capable server — **High**
- **Current issue**: FastAPI endpoints call yfinance synchronously
  (`def`, not `async def`, so they run in the threadpool — correct), but a
  single slow vendor call still holds a worker ~5–15 s; the dashboard fires 5+
  polling loops per client. No server-side caching, so N clients = N× vendor
  calls for identical data.
- **Proposed solution**: server-side TTL cache (in-process dict or Redis) keyed
  by `(endpoint, symbols, params)` with 5–15 s TTL for quotes, 60 s for news;
  single background refresher task; later, WebSocket push (see doc 03).
- **Expected impact**: ~10× fewer vendor calls, consistent sub-100 ms API reads.
- **Complexity**: Low–Medium. **Business value**: High. **Priority: High**
- **Status**: **Fixed in Phase 2** — `cache.py` TTL cache with single-flight,
  wired to quotes/bars/news/history endpoints with `X-Cache` headers.

#### A4. No schema migrations — **High**
- **Current issue**: `Base.metadata.create_all()` scattered at call sites
  (`web.py` calls `create_schema()` on every `/api/positions` request). Any
  column change breaks existing SQLite/Postgres databases silently.
- **Proposed solution**: adopt Alembic; run migrations at startup; delete
  per-request `create_schema()` calls (create once at app boot).
- **Expected impact**: safe schema evolution; removes per-request DDL overhead.
- **Complexity**: Low. **Business value**: Medium-high. **Priority: High**
- **Status**: **Fixed in Phase 2** — `db/migrations/` (baseline + composite
  indexes), legacy databases auto-stamped, startup calls `repository.migrate()`.

#### A5. Workflow snapshot vs backtested strategy mismatch — **Medium**
- **Current issue**: `run_symbol` backtests `ensemble_series` (mean-reversion
  window 20 + TSMOM lookback ≤126) but the live snapshot decision uses
  `momentum_snapshot(lookback=min(5, n))` — a 5-bar momentum — plus
  mean-reversion with `threshold=1.0`. The strategy you validate is not
  exactly the strategy you trade; the trailing-Sharpe strategy stop therefore
  gates the *backtest's* strategy, not the live one.
- **Proposed solution**: derive the snapshot from the same `ensemble_series`
  last value (one code path), or backtest the exact snapshot logic.
- **Expected impact**: removes a silent research/live divergence.
- **Complexity**: Low. **Business value**: High (signal integrity). **Priority: High**
- **Status**: **Fixed in Phase 2** — `run_symbol` now takes direction/confidence
  from the last value of the backtested `ensemble_series` (deadband 0.05); the
  intraday stochastic mix remains, explicitly live-only, in `trader.py`.

#### A6. Duplicate walk-forward implementations — **Low**
- **Current issue**: `walk_forward` and `walk_forward_returns` share ~80% of
  their body (fold loop, pass/fail aggregation).
- **Proposed solution**: extract `_fold_metrics(returns)`; keep two thin wrappers.
- **Complexity**: Low. **Business value**: Maintainability. **Priority: Medium**

#### A7. `LiveTrader` timing drift & no clock alignment — **Medium**
- **Current issue**: `time.sleep(interval)` after each cycle means cycle start
  drifts by cycle duration; no alignment to bar boundaries; no venue-clock
  gating (it will happily trade a closed market on stale data).
- **Proposed solution**: schedule next cycle at `start + interval`; gate cycles
  on `venue_status(...)["status"] == "open"` (markets module now exists);
  optional `--venue` flag.
- **Complexity**: Low. **Business value**: Medium. **Priority: Medium**

#### A8. Repository has no time-range queries or retention — **Medium**
- **Current issue**: `list_signals()` loads the entire table ascending —
  unbounded memory growth; no query by symbol/date; no index on
  `(symbol, created_at)` composite.
- **Proposed solution**: see database plan (doc 03 §3): composite indexes,
  windowed queries, retention job.
- **Priority: Medium**

#### A9. Global module-level singletons in `web.py` — **Medium**
- **Current issue**: `bot`, `workflow`, `live` are created at import time,
  which makes testing awkward (tests monkeypatch module attributes) and blocks
  multi-tenant/multi-config serving.
- **Proposed solution**: FastAPI lifespan + `app.state` + `Depends()` provider
  functions.
- **Complexity**: Low. **Priority: Medium**

#### A10. Dead/underused settings — **Low**
- `polygon_api_key`, `fred_api_key` are configured and cataloged but no code
  path uses Polygon at all and FRED is fetch-only (never wired into signals).
  Either wire them (macro regime filter is a good use of FRED) or remove from
  the catalog to keep `describe()` honest. **Priority: Low**

---

## 2. Code-quality audit (per module)

| Module | Grade | Notes |
|---|---|---|
| `strategies/signals.py` | A− | Causal, well-commented, defensive window clamping. Minor: `momentum_snapshot` confidence (`return/vol`) is not comparable across lookbacks. |
| `backtest/engine.py` | B+ | Correct cost model; A6 duplication; Sharpe assumes daily bars (hardcoded 252) — parameterize for intraday. |
| `risk/engine.py` | A | Small, pure, testable. Strategy-stop threshold (Sharpe<0.5) is aggressive for noisy short windows — consider hysteresis. |
| `portfolio/allocator.py` | A− | Cap ordering documented. Sector cap applies only when `sectors` passed — now wireable to `markets.sector_map`. |
| `workflow.py` | B | A5 mismatch; function bodies long (run_symbol 130 lines) — extract signal/persist/size steps. |
| `trader.py` | B+ | Clear cycle; A7 timing; `MIN_ORDER_NOTIONAL`/`STOCHASTIC_WEIGHT` should be settings. |
| `live.py` | B+ | Robust vendor-drift handling; A1 coupling; `market_status` now venue-aware. |
| `db/*` | B | Clean ORM; A4 migrations; A8 queries. `save_*` open one session per row — fine at current volume. |
| `state/store.py` | A− | Sensible fallback design; JSON flush per `set()` could thrash under high frequency — batch or debounce later. |
| `web.py` | B | A2 auth, A3 caching, A9 singletons; error handling returns `{"error": ...}` with HTTP 200 — should use proper status codes eventually. |
| `static/index.html` | B (was C+) | Pre-audit: no theming, no escaping of vendor strings, div-based tabs without ARIA. Addressed in Phase 1 redesign. |
| `sentiment.py` | A− | Honest fallback; bounded tilt is the right instinct. English-only (see doc 05 for FR/AR). |
| `tests/` | B+ | Excellent layer coverage; was missing intelligence/API coverage (added: 71 tests now). |

---

## 3. Security assessment

Threat model: single-operator research tool today → multi-user hosted
platform tomorrow. Ordered by severity.

| # | Finding | Severity | Status / Remediation |
|---|---|---|---|
| S1 | No authentication on API or dashboard (A2) | **Critical** (hosted) / Low (localhost) | **Fixed in Phase 2** — HMAC-signed session cookies, viewer/trader/admin RBAC, login rate limiting (`QB_AUTH_ENABLED`); disabled by default for local single-user use |
| S2 | XSS via vendor-controlled strings: news titles, sources, order fields were interpolated into `innerHTML` unescaped | **High** | **Fixed in Phase 1** — all API-derived strings go through `esc()`; news URLs escaped; `rel="noopener"` already present |
| S3 | Secrets in `.env` with no vault story; keys readable by any local process | Medium | Document `.env` permissions; support env-var-only deployment; consider SOPS/Doppler for teams |
| S4 | `DATABASE_URL` / internals exposed by `/api/describe` to any viewer | Medium | **Fixed in Phase 2** — credentials redacted in `describe()` output |
| S5 | No rate limiting → yfinance abuse can get the host IP banned (availability) | Medium | **Fixed in Phase 2** — TTL cache with single-flight + per-IP limits on login and heavy endpoints |
| S6 | Error messages leak stack context to clients (`{"error": f"...: {e}"}`) | Low-Medium | Map to generic client messages; keep detail in server logs |
| S7 | No dependency scanning / pinning (ranges like `yfinance>=0.2`) | Medium | Add `pip-audit` + Dependabot; pin with a lockfile (uv/pip-tools) |
| S8 | `alpaca-trade-api` is deprecated & pins old msgpack (fails to build on Py3.11 here) | Medium | Migrate to `alpaca-py` (also removes the lazy-import failure mode) |
| S9 | No CSRF story for future mutating endpoints | Low (GET-only today) | Use POST + same-site cookies + CSRF token when order endpoints arrive |
| S10 | Paper broker trusts client-supplied `market_price` in `execute()` | Low | Internal call today; validate against quote source when order API is exposed |
| S11 | No audit trail of who did what (single user today) | Low | Add `actor` column to orders/signals with auth rollout |

**Reliability/observability gaps** (fail-safe, not fail-silent):
- Logging is `logging.basicConfig` only — add structured logging (JSON),
  request IDs, and error monitoring (Sentry) — Phase 2.
- No health endpoint (`/healthz`), no metrics (Prometheus counters for vendor
  failures, cycle latency, kill-switch trips) — Phase 2.
- Backup/recovery: SQLite file + `quantbot_state.json` have no backup story.
  Plan: nightly `sqlite3 .backup` (or pg_dump), versioned to object storage,
  restore runbook. State store keys are re-derivable except realized PnL —
  document that positions table is the source of truth.

---

## 4. Testing assessment

- Baseline: 44 tests, all layers, no network. Strong.
- Gaps found: zero coverage of the web API surface, no property-style tests of
  signal math bounds, no UI tests.
- Phase 1 added 27 tests: indicators (bounds, trend-vs-chop ADX), day
  components (gap/breakout/volume), setups (plans, R:R), swing (trend/chop),
  insight ranking/shape, portfolio analytics, venue calendars/holidays, and
  FastAPI endpoint tests with a fake pipeline.
- Recommended next: contract tests for the provider protocol (A1), golden-file
  test for `/api/describe`, Playwright smoke of the dashboard tabs, and a
  regression test asserting snapshot == last ensemble value once A5 lands.
