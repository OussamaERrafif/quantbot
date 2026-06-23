# How-To Guide

Practical recipes for common QuantBot tasks.

---

## Table of Contents

1. [Paper trade a single symbol](#1-paper-trade-a-single-symbol)
2. [Run the Bloomberg-style live terminal](#2-run-the-bloomberg-style-live-terminal)
3. [Launch the web dashboard](#3-launch-the-web-dashboard)
4. [Backtest a strategy](#4-backtest-a-strategy)
5. [Add a custom strategy](#5-add-a-custom-strategy)
6. [Run a universe screen](#6-run-a-universe-screen)
7. [Connect Alpaca live trading](#7-connect-alpaca-live-trading)
8. [Switch to PostgreSQL](#8-switch-to-postgresql)
9. [Enable Redis state store](#9-enable-redis-state-store)
10. [Enable sentiment / news feed](#10-enable-sentiment--news-feed)
11. [Run inside Docker](#11-run-inside-docker)
12. [Run the test suite](#12-run-the-test-suite)

---

## 1. Paper Trade a Single Symbol

```bash
# One cycle — inspect the JSON decision
quantbot trade SPY --once

# Continuous loop every 60 seconds
quantbot trade SPY --interval 60
```

The loop runs the full ensemble signal → risk sizing → `PaperBroker` fill pipeline. Output is printed to stdout. Press `Ctrl+C` to stop.

---

## 2. Run the Bloomberg-style Live Terminal

```bash
quantbot terminal live SPY QQQ NVDA --interval 15
```

- Refreshes every 15 seconds (default 30)
- Shows real-time quotes, signals, positions, PnL, news headlines
- Press `q` or `Ctrl+C` to exit

Windows shortcut:

```bat
run_live.bat terminal SPY QQQ NVDA
```

---

## 3. Launch the Web Dashboard

```bash
quantbot web --port 8000
# then open http://localhost:8000
```

The FastAPI server streams live data to `static/index.html`. Override the port:

```bat
set QB_PORT=9000
run_live.bat web
```

---

## 4. Backtest a Strategy

```bash
quantbot run SPY
```

This executes the full pipeline for SPY and prints a JSON report including:

- Signal direction and confidence
- Risk-adjusted position size
- Backtest equity curve stats (Sharpe, max drawdown, total return)

For a universe backtest:

```bash
quantbot universe SPY QQQ IWM GLD TLT
```

---

## 5. Add a Custom Strategy

**Step 1** — implement the signal function in `src/quantbot/strategies/signals.py`:

```python
def my_strategy(bars: list[MarketBar]) -> tuple[SignalDirection, float]:
    # bars is sorted oldest → newest
    close = [b.close for b in bars]
    # ... your logic ...
    return SignalDirection.long, 0.75   # direction, confidence ∈ [0, 1]
```

**Step 2** — register it in `src/quantbot/strategies/registry.py`:

```python
STRATEGY_REGISTRY = {
    ...
    "my_strategy": StrategyMeta(
        name="my_strategy",
        fn=my_strategy,
        description="One-line description",
    ),
}
```

**Step 3** — verify:

```bash
quantbot describe          # your strategy should appear
quantbot run SPY           # ensemble now includes your signal
```

---

## 6. Run a Universe Screen

```bash
quantbot universe SPY QQQ IWM GLD TLT EEM
```

Ranks symbols by cross-sectional momentum signal strength. Pass `--json` for machine-readable output.

Terminal rendering:

```bash
quantbot terminal universe SPY QQQ IWM GLD TLT
```

---

## 7. Connect Alpaca Live Trading

1. Create an Alpaca account at <https://alpaca.markets>
2. Generate paper API keys (Dashboard → Paper Trading → API Keys)
3. Set in `.env`:

```env
ALPACA_API_KEY=PKxxxxxxxxxxxxxxxx
ALPACA_API_SECRET=xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx
ALPACA_BASE_URL=https://paper-api.alpaca.markets
```

4. Test connectivity:

```bash
quantbot trade SPY --once
```

Switch to live trading by changing `ALPACA_BASE_URL` to `https://api.alpaca.markets`. **Only do this with capital you can afford to lose.**

---

## 8. Switch to PostgreSQL

```env
DATABASE_URL=postgresql+psycopg2://user:password@localhost:5432/quantbot
```

Then run the app once — SQLAlchemy auto-creates tables on first use.

---

## 9. Enable Redis State Store

```env
REDIS_URL=redis://localhost:6379/0
```

Without Redis, `QuantBotApp` falls back to a JSON file (`quantbot_state.json`). Bare `QuantBotStateStore()` (used in tests) stays fully in-memory.

---

## 10. Enable Sentiment / News Feed

**Marketaux** (news headlines):

```env
MARKETAUX_API_KEY=your_key_here
```

**X cashtag posts** (requires Elevated access):

```env
X_BEARER_TOKEN=your_bearer_token_here
```

When keys are absent, `LiveDataService` falls back to yfinance news.

---

## 11. Run Inside Docker

```bash
docker build -t quantbot .

# One-off backtest
docker run --rm -it \
  --env-file .env \
  quantbot quantbot run SPY

# Web dashboard (bind port)
docker run --rm -it \
  --env-file .env \
  -p 8000:8000 \
  quantbot quantbot web --port 8000
```

---

## 12. Run the Test Suite

```bash
# All tests
pytest -q

# Single test
pytest -q tests/test_smoke.py::test_signal_mean_reversion

# With coverage
pytest --cov=quantbot --cov-report=term-missing

# Lint
ruff check src tests

# Type-check
mypy src
```

Tests use injected mock adapters — no live network calls required.
