# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Commands

```bash
# Install dependencies
pip install -r requirements-dev.txt
pip install -e .[dev]          # dev extras (pytest, ruff, mypy)
pip install -e .[all]          # all optional extras

# Run
quantbot describe              # list available strategies
quantbot run SPY               # run workflow for a symbol
quantbot universe SPY QQQ IWM  # cross-sectional momentum across a universe
quantbot terminal run AAPL     # terminal-rendered output
quantbot terminal universe SPY QQQ IWM  # terminal-rendered universe report
quantbot terminal live SPY QQQ NVDA --interval 15  # Bloomberg-style live terminal (rich TUI)
quantbot trade SPY QQQ --interval 60  # real-time trading loop (quant ensemble + stochastic + sentiment)
quantbot trade SPY --once      # single trade cycle, prints JSON decision summary
quantbot scan SPY QQQ NVDA     # ranked insights (or --mode day / --mode swing for raw setups)
quantbot backup --dest backups --keep 14  # online SQLite snapshot + state file, with retention
quantbot web --port 8000       # live web dashboard (FastAPI + static/index.html)
run_live.bat                   # Windows launcher: menu to pick web dashboard or live terminal
run_live.bat web               # skip the menu (QB_PORT overrides port 8000)
run_live.bat terminal SPY QQQ  # skip the menu, straight into the live terminal

# Test
pytest -q                      # all tests
pytest -q tests/test_smoke.py::test_signal_mean_reversion  # single test

# Lint / type-check
ruff check src tests
mypy src
```

## Architecture

**QuantBot** is a quantitative trading system. The execution flow is a linear pipeline:

```
Data Pipeline → Signal Generation → Risk Engine → Portfolio Allocator → Backtest → Order Router
```

The central **`QuantBotApp`** (`src/quantbot/app.py`) is an IoC container that wires all components together. `TradingWorkflow.run_symbol()` (`src/quantbot/workflow.py`) drives a complete end-to-end execution of that pipeline.

### Layer responsibilities

| Layer | Location | Responsibility |
|---|---|---|
| Data | `data/adapters.py`, `data/pipeline.py`, `data/providers.py` | Fetch OHLCV bars from yfinance/Alpaca/Marketaux/FRED; `MarketDataProvider` protocol + venue registry (yfinance implements it for US; BVC provider is the Morocco roadmap slot) |
| Signals | `strategies/signals.py`, `strategies/regime.py`, `strategies/allocation.py` | Compute `(SignalDirection, confidence)` — cross-sectional momentum + vol-normalized TSMOM + carry-basis proxy (core), mean-reversion (ADF gate, overlay), regime-gated gold/silver relative value, stochastic (confirmation-only), trend-dominant ensemble; `RegimeFilter` gate from FRED macro stress flags + realized-vol state; `strategic_weights` gold/silver/cash allocation sleeve with drawdown overlay (docs/08) |
| Risk | `risk/engine.py` | Volatility-targeted sizing (`TARGET_ANNUAL_VOL`); kill switches on drawdown, daily loss, leverage; regime scalar (high vol → cut risk). Limits configurable via settings |
| Portfolio | `portfolio/allocator.py` | Convert signal + constraints → order quantity |
| Backtest | `backtest/engine.py` | Vectorized equity curve with fee/slippage costs, Sharpe, max drawdown, walk-forward validation (research mode, not production sim) |
| Execution | `execution/router.py` | Build `OrderIntent`, route to Alpaca paper/live |
| Persistence | `db/repository.py`, `db/migrations/` | SQLAlchemy 2.0 ORM → SQLite (default, WAL mode) or PostgreSQL; Alembic migrations run at web startup via `repository.migrate()` (legacy DBs auto-stamped); market bars upsert on `(symbol, timestamp)`; `list_signals(symbol, since, limit)` returns recent-first windows |
| State | `state/store.py` | Redis KV store with in-memory fallback for portfolio state |
| Live data | `live.py` | `LiveDataService`: real quotes/intraday (yfinance), news (Marketaux → yfinance fallback, plus X cashtag posts when `X_BEARER_TOKEN` set, plus Moroccan press RSS via `MoroccanNewsProvider` when BVC symbols requested), executions (Alpaca → local DB fallback) |
| Sentiment | `sentiment.py` | VADER + financial lexicon headline scoring; French financial lexicon with heuristic language detection for Moroccan press headlines; per-symbol aggregation; bounded confidence tilt for the trader |
| Live trading | `trader.py`, `execution/paper.py` | `LiveTrader` loop (ensemble + stochastic + sentiment → risk-sized orders); `PaperBroker` instant fills with position/PnL accounting, `AlpacaBroker` when keys set |
| Live UIs | `terminal_live.py`, `web.py` + `static/index.html` | Bloomberg-style rich TUI and FastAPI dashboard (light/dark themes, Scanner/Insights/Morocco/Metals tabs), both fed by `LiveDataService` |
| Markets | `markets/base.py`, `markets/casablanca.py`, `markets/macro.py` | Venue-aware clocks (US + Bourse de Casablanca), BVC holiday calendar, curated Moroccan instrument catalog with sectors, BAM policy-rate calendar/regime + seeded macro indicators |
| Intelligence | `intelligence/` | Day-trading suite (gap/breakout/volume-surge/momentum/reversal + ATR trade plans; liquidity gate blocks thin names, shock gate blocks fading unresolved volatility, session-flatten guidance), swing scanner (EMA trend + ADX + support/resistance), `InsightEngine` (ranked explainable opportunities), portfolio analytics |

Portfolio state (cash, peak equity) persists to Redis when available, else to `quantbot_state.json` (only when wired via `QuantBotApp`; bare `QuantBotStateStore()` stays in-memory for tests).

### Domain models (`src/quantbot/models.py`)

All core types are `@dataclass(slots=True)`:
- `MarketBar` — OHLCV row
- `Signal(symbol, direction, confidence, price?, metadata?)`
- `OrderIntent(symbol, direction, quantity, order_type, limit_price?)`
- `PortfolioState(cash, equity, exposure, drawdown)`
- `SignalDirection` — `Enum("long", "short", "flat")`

### Configuration

Settings are Pydantic `BaseSettings` loaded from `.env` (see `.env.example`). Key vars: `ALPACA_API_KEY`, `ALPACA_API_SECRET`, `ALPACA_BASE_URL`, `DATABASE_URL` (default: `sqlite:///quantbot.db`), `REDIS_URL` (default: `redis://localhost:6379/0`). Risk knobs: `TARGET_ANNUAL_VOL` (0.12), `MAX_POSITION_SIZE` (0.10), `DAILY_LOSS_LIMIT` (0.02), `MAX_DRAWDOWN_LIMIT` (0.10), `MAX_LEVERAGE` (1.5), `STARTING_EQUITY` (10000), `MAX_GROSS_EXPOSURE` (1.0), `MAX_NET_EXPOSURE` (1.0), `MAX_SECTOR_EXPOSURE` (0.3), `REBALANCE_EVERY` (21). Data hierarchy: `PRIMARY_DATA_SOURCE` (yfinance), `FALLBACK_DATA_SOURCE` (alpaca) — fetched via `DataPipeline.fetch_history()`, which normalizes vendor column schemas.

Web auth (off by default): `QB_AUTH_ENABLED`, `QB_AUTH_SECRET`, `QB_VIEWER_PASSWORD` / `QB_TRADER_PASSWORD` / `QB_ADMIN_PASSWORD` (role hierarchy viewer < trader < admin; run/universe endpoints need trader), `QB_SESSION_TTL_HOURS`, `QB_COOKIE_SECURE`. Server-side cache TTLs: `QB_QUOTES_CACHE_TTL` (8s), `QB_BARS_CACHE_TTL` (30s), `QB_NEWS_CACHE_TTL` (120s), `QB_HISTORY_CACHE_TTL` (900s). Observability: `QB_LOG_JSON`, `QB_LOG_LEVEL`, `QB_SENTRY_DSN` (needs `pip install -e .[monitoring]`); `/metrics` serves Prometheus text. Execution uses `alpaca-py` (the deprecated `alpaca-trade-api` is gone).

Access via `from quantbot.settings import get_settings` (cached with `@lru_cache`).

### CLI & rendering

`cli.py` uses `argparse`. Terminal output is rendered via Jinja2 templates in `src/quantbot/templates/`. JSON output is also available for all commands.

### Strategy registry

`strategies/registry.py` holds strategy metadata. Adding a strategy means registering it there and implementing a signal function with signature `(bars: list[MarketBar]) -> tuple[SignalDirection, float]`.

### Web API

`web.py` exposes: `/api/quotes`, `/api/intraday/{symbol}`, `/api/news`, `/api/positions`, `/api/executions`, `/api/run/{symbol}`, `/api/universe`, `/api/describe`, plus intelligence endpoints `/api/scanner` (day|swing), `/api/insights`, `/api/heatmap`, `/api/analytics`, `/api/metals` (gold/silver trend+carry, regime-gated relative value, strategic allocation), `/api/markets`, `/api/morocco/universe|calendar|macro`, alert endpoints `/api/alerts` (CRUD + `/check` polling; mutations need trader role), and auth/ops endpoints `/api/login|logout|me`, `/healthz`. Apps are built by `create_app(settings, bot, live_service)` (module-level `app` is the default instance). Quotes/bars/news/history responses are served through a TTL cache (`cache.py`, single-flight) — check the `X-Cache` header; every response carries `X-Response-Time-Ms`.

### Testing

`tests/test_smoke.py` covers all layers with fixtures that inject mock adapters/brokers; `tests/test_intelligence.py`, `tests/test_markets.py`, and `tests/test_web_api.py` cover the intelligence engine, venue calendars, and the new API endpoints. Tests are fast; no live network calls required.
