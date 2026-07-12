# QuantBot

A production-grade Python quantitative trading system — signal generation, risk management, backtesting, live trading, and Bloomberg-style dashboards in one package.

## Features

- **Multi-signal ensemble** — cross-sectional momentum, vol-normalized TSMOM, mean-reversion (ADF-gated), pairs/cointegration, vol-regime filter
- **Risk engine** — volatility-targeted position sizing, drawdown kill-switches, leverage limits, regime scalar
- **Vectorized backtester** — fee/slippage-aware equity curve, Sharpe, max-drawdown, walk-forward validation
- **Live trading loop** — ensemble + stochastic + sentiment → risk-sized orders every N seconds
- **Bloomberg-style rich TUI** — real-time terminal dashboard (`quantbot terminal live`)
- **FastAPI web dashboard** — live quotes, signals, positions, PnL at `localhost:8000`
- **Broker support** — Alpaca paper & live; built-in `PaperBroker` for zero-cost testing
- **Sentiment scoring** — VADER + financial lexicon on Marketaux headlines and X cashtag posts
- **Docker-ready** — single image, all dependencies pinned

## Quick Start

```bash
# 1. Clone and set up environment
git clone https://github.com/OussamaERrafif/quantbot.git
cd quantbot
python -m venv .venv
.\.venv\Scripts\Activate.ps1      # Windows
# source .venv/bin/activate        # macOS/Linux

# 2. Install dependencies
pip install -r requirements-dev.txt
pip install -e .[dev]

# 3. Configure environment
copy .env.example .env            # Windows
# cp .env.example .env            # macOS/Linux
# Edit .env and fill in your API keys

# 4. Smoke test
pytest -q
quantbot describe
```

## Commands

```bash
quantbot describe                          # list registered strategies
quantbot run SPY                           # full pipeline for one symbol (JSON output)
quantbot universe SPY QQQ IWM             # cross-sectional momentum across a universe
quantbot terminal run AAPL                 # terminal-rendered single-symbol report
quantbot terminal universe SPY QQQ IWM    # terminal-rendered universe report
quantbot terminal live SPY QQQ NVDA --interval 15   # Bloomberg-style live TUI
quantbot trade SPY QQQ --interval 60      # live trading loop (ensemble + sentiment)
quantbot trade SPY --once                  # single trade cycle, prints JSON summary
quantbot web --port 8000                   # FastAPI web dashboard
```

Windows launcher shortcuts:

```bat
run.bat                  # one menu: reports, web dashboard, live terminal, trade-once
run.bat web              # jump straight to web dashboard
run.bat terminal SPY QQQ # jump straight to live terminal
run.bat universe SPY QQQ IWM
run.bat trade SPY
```

## Architecture

```
Data Pipeline → Signal Generation → Risk Engine → Portfolio Allocator → Backtest → Order Router
```

| Layer | Location | Responsibility |
|---|---|---|
| Data | `data/adapters.py`, `data/pipeline.py` | Fetch OHLCV bars from yfinance / Alpaca / Marketaux / FRED |
| Signals | `strategies/signals.py` | Compute `(SignalDirection, confidence)` for each strategy |
| Risk | `risk/engine.py` | Vol-targeted sizing; kill switches on drawdown, daily loss, leverage |
| Portfolio | `portfolio/allocator.py` | Signal + constraints → order quantity |
| Backtest | `backtest/engine.py` | Vectorized equity curve, Sharpe, max drawdown |
| Execution | `execution/router.py` | Build `OrderIntent`, route to Alpaca paper/live |
| Persistence | `db/repository.py` | SQLAlchemy 2.0 ORM → SQLite (default) or PostgreSQL |
| State | `state/store.py` | Redis KV store with in-memory fallback |
| Live data | `live.py` | Real-time quotes, news, executions |
| Sentiment | `sentiment.py` | VADER + financial lexicon headline scoring |
| Live trading | `trader.py`, `execution/paper.py` | `LiveTrader` loop; `PaperBroker` / `AlpacaBroker` |
| Live UIs | `terminal_live.py`, `web.py` | Rich TUI and FastAPI dashboard |

The central `QuantBotApp` (`src/quantbot/app.py`) is an IoC container that wires all components. `TradingWorkflow.run_symbol()` (`src/quantbot/workflow.py`) drives a complete end-to-end execution.

## Configuration

Copy `.env.example` to `.env` and set:

| Variable | Default | Description |
|---|---|---|
| `ALPACA_API_KEY` | — | Alpaca paper/live key |
| `ALPACA_API_SECRET` | — | Alpaca secret |
| `ALPACA_BASE_URL` | paper URL | `https://paper-api.alpaca.markets` for paper |
| `DATABASE_URL` | `sqlite:///quantbot.db` | SQLite or `postgresql://...` |
| `REDIS_URL` | `redis://localhost:6379/0` | Portfolio state store |
| `TARGET_ANNUAL_VOL` | `0.12` | Risk target |
| `MAX_POSITION_SIZE` | `0.10` | Per-symbol cap |
| `DAILY_LOSS_LIMIT` | `0.02` | Kill switch |
| `MAX_DRAWDOWN_LIMIT` | `0.10` | Kill switch |
| `STARTING_EQUITY` | `10000` | Paper broker starting capital |
| `MARKETAUX_API_KEY` | — | News feed (optional) |
| `X_BEARER_TOKEN` | — | X cashtag sentiment (optional) |

## Docker

```bash
docker build -t quantbot .
docker run --rm -it \
  -e DATABASE_URL=sqlite:///quantbot.db \
  -e ALPACA_API_KEY=your_key \
  -e ALPACA_API_SECRET=your_secret \
  quantbot quantbot describe
```

## Development

```bash
# Lint
ruff check src tests

# Type-check
mypy src

# Tests
pytest -q

# Single test
pytest -q tests/test_smoke.py::test_signal_mean_reversion
```

## Adding a Strategy

1. Implement a signal function with signature `(bars: list[MarketBar]) -> tuple[SignalDirection, float]`
2. Register it in `strategies/registry.py`
3. It will automatically appear in `quantbot describe` and the ensemble

## License

MIT — see [LICENSE](LICENSE).

## Disclaimer

This software is for **educational and research purposes only**. It does not constitute financial advice. Live trading involves significant risk of financial loss. Always test with paper trading before using real capital.
