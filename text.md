Here is the markdown conversion of the provided HTML document, preserving the structure, tables, code blocks, and key visual elements like badges and callout boxes.
```markdown
# AI Quant Trading Bot — Full Blueprint

> ⚡ Full System Blueprint

A production-grade quantitative trading system using real algorithms, real market data APIs, live news sentiment, and institutional-level risk management.

- **Python 3.11+**
- **Real Data APIs**
- **6 Quant Strategies**
- **AI/ML Layer**

---

## 📍 Overview

### System Architecture Overview
*Six interconnected layers from raw data ingestion to live order execution.*

> 💡 This blueprint covers **equities, crypto, and forex**. Every API, library, and algorithm referenced is real and currently operational as of 2026.

#### Layer 1 — Data Ingestion
Pull real-time tick data, OHLCV candles, order book depth, and fundamentals from market APIs. Normalize and store in TimescaleDB + Redis cache.

- `polygon.io`
- `alpha_vantage`
- `yfinance`
- `ccxt`
- `fredapi`
- `Redis`
- `TimescaleDB`

#### Layer 2 — News & Sentiment
Ingest financial news headlines tagged by ticker. Run NLP sentiment scoring via FinBERT transformer model. Feed signals into strategy layer.

- `marketaux`
- `benzinga`
- `FinBERT`
- `HuggingFace`
- `LunarCrush`

#### Layer 3 — Signal Generation (Quant Algos)
Six real quant strategies: Mean Reversion, Momentum, Stat Arb, Factor Models, ML prediction, and News-driven. Signals normalized to [-1, +1] confidence scores.

- `pandas`
- `statsmodels`
- `numpy`
- `scipy`
- `xgboost`
- `pytorch`

#### Layer 4 — Portfolio & Risk Engine
Kelly Criterion position sizing. Max drawdown circuit breakers. VaR limits. Correlation-based exposure caps. Dynamic leverage control.

- `PyPortfolioOpt`
- `riskfolio-lib`
- `quantstats`

#### Layer 5 — Backtesting & Research
Simulate strategies on years of historical data with realistic slippage, fees, and market impact. Walk-forward validation to prevent overfitting.

- `vectorbt`
- `NautilusTrader`
- `backtrader`
- `QuantConnect LEAN`

#### Layer 6 — Live Execution
Route orders to broker via API. Smart order routing, slippage control, partial fills. Async event loop for sub-second response. Paper trading first.

- `Alpaca API`
- `Interactive Brokers`
- `ccxt (crypto)`
- `asyncio`

---

### Key System Principles

| | | |
|:---:|:---:|:---:|
| **🔄 Walk-Forward Validation**<br>Never optimize on the same data you test on. Split data into rolling train/test windows to simulate real deployment conditions and avoid overfitting. | **🛡 Risk First, Alpha Second**<br>Every position is sized by the Kelly Criterion. Hard stops on max daily loss (2%), max drawdown (10%), and per-position size (5% of capital). | **📜 Paper Trade Before Live**<br>Minimum 3 months paper trading before capital is deployed. All systems run parallel paper + live for the first 30 days of live deployment. |

---

## 📡 Data Sources

### Real Data Sources
*Every API below is real, currently active, and used in production quant systems.*

> **⚠ Important:** Free tiers have rate limits. For live trading, Polygon.io Starter ($29/mo) or Alpaca Data ($0 with brokerage account) are the minimum viable paid options.

---

### 📈 Market Data APIs

| API | Asset Classes | Free Tier | Best For | Cost |
|:---|:---|:---|:---|:---|
| **Yahoo Finance** (yfinance) | Stocks, ETFs, FX, Crypto | ✅ Full historical OHLCV | Backtesting, research | **Free** |
| **Alpha Vantage** | Stocks, FX, Crypto, Tech Indicators | 25 req/day free | Built-in RSI, MACD, EMA | Freemium |
| **Polygon.io** | US Stocks, Options, Crypto | 15 API calls/min EOD data | Real-time tick data, HFT | $29+/mo |
| **Twelve Data** | Stocks, FX, Crypto, ETFs, Indices | 800 req/day | Global coverage, Forex | Freemium |
| **Alpaca Markets** | US Stocks, Crypto | Free with account | Data + execution in one | Free* |
| **CCXT (Binance/Bybit)** | Crypto 100+ exchanges | Full API free | Crypto tick data, DEX | Free |

---

### 📰 News & Sentiment APIs

| API | Coverage | Sentiment? | Notes | Cost |
|:---|:---|:---|:---|:---|
| **Marketaux** | 80+ markets, 5,000 sources | ✅ Built-in score | Free tier: 100 req/day, ticker-tagged | Free tier |
| **Benzinga Pro** | US stocks, real-time | ✅ Headline speed | Used by Alpaca News API bundled | $40+/mo |
| **Alpha Vantage News** | 200K+ tickers | ✅ AI sentiment | Global breadth, easy integration | Freemium |
| **Finnhub** | Stocks, Forex, Crypto | ✅ Buzz + sentiment | 60 req/min free, websocket | Free tier |
| **LunarCrush** | Crypto social media | ✅ Social volume | Twitter/Reddit crypto signal | Freemium |

---

### 🏛 Macro & Alternative Data

| Source | Data Type | Use Case | Cost |
|:---|:---|:---|:---|
| **FRED API** (Federal Reserve) | GDP, CPI, Fed Funds Rate, Unemployment | Macro regime filters, factor models | **Free** |
| **Quandl / Nasdaq Data Link** | Commodities, economic, alternative | Diversified quantitative datasets | Freemium |
| **SEC EDGAR** | 10-K, 10-Q, insider filings | Fundamental factor signals | **Free** |
| **EODHD** | Fundamentals, earnings, dividends | Valuation-based strategies | $20+/mo |

> 💡 **Start here:** `yfinance` (free, no key needed) + `Marketaux` free tier + `FRED API` (free key) gives you a complete working system for under $0/month during development.

---

## 🧮 Algorithms

### Real Quantitative Algorithms
*Six battle-tested strategies from academic research and institutional quant practice.*

---

#### 1. Mean Reversion — Bollinger Bands + Z-Score
*Pairs / Single Asset*

Prices deviate from their historical mean and eventually revert. We quantify this deviation using Z-scores and trade the extremes. Based on the Ornstein-Uhlenbeck process from stochastic calculus.

```python
# Mean Reversion with Bollinger Bands + OU Process
import numpy as np
import pandas as pd
from statsmodels.tsa.stattools import adfuller

def mean_reversion_signal(prices: pd.Series, window=20, threshold=2.0):
    rolling_mean = prices.rolling(window).mean()
    rolling_std  = prices.rolling(window).std()
    zscore = (prices - rolling_mean) / rolling_std   # Z-score
    
    adf_pval = adfuller(prices.dropna())[1]           # Stationarity test
    if adf_pval > 0.05:
        return 0  # Not stationary — skip
    
    if zscore.iloc[-1] < -threshold:   return +1  # BUY signal
    elif zscore.iloc[-1] > threshold:  return -1  # SELL signal
    else:                               return  0  # Hold
```

- **Half-life** Ornstein-Uhlenbeck
- **Test** ADF Stationarity
- **Threshold** Z > ±2.0
- **Library** statsmodels

---

#### 2. Pairs Trading / Statistical Arbitrage
*Market Neutral*

Find two cointegrated assets (e.g., AAPL/MSFT, BTC/ETH). Trade the spread when it diverges. Long underperformer, short outperformer. Net market exposure = ~0. Based on Engle-Granger cointegration tests.

```python
from statsmodels.tsa.stattools import coint
import statsmodels.api as sm

def pairs_signal(stock_a, stock_b, zscore_entry=2.0, zscore_exit=0.5):
    score, pval, _ = coint(stock_a, stock_b)      # Cointegration test
    if pval > 0.05: return 0, 0  # Not cointegrated
    
    model  = sm.OLS(stock_a, stock_b).fit()
    hedge  = model.params[0]                       # Hedge ratio
    spread = stock_a - hedge * stock_b              # Dollar-neutral spread
    zscore = (spread - spread.mean()) / spread.std()
    
    z = zscore.iloc[-1]
    if   z > zscore_entry:  return -1, +1  # Short A, Long B
    elif z < -zscore_entry: return +1, -1  # Long A, Short B
    elif abs(z) < zscore_exit: return 0, 0  # Close position
```

- **Test** Engle-Granger
- **Advanced** Johansen Test
- **Hedge ratio** OLS regression
- **Research** Gatev et al. (2006)

---

#### 3. Time-Series Momentum (TSMOM)
*Trend Following*

Assets that have performed well over the past 3–12 months tend to continue outperforming. Goes long winners, short losers. Academic basis: Moskowitz, Ooi & Pedersen (2012) — one of the most replicated quant strategies.

```python
def tsmom_signal(returns: pd.Series, lookback=252):  # 252 = 1 year
    past_return = returns.rolling(lookback).sum()       # Cumulative return
    volatility  = returns.rolling(lookback).std() * np.sqrt(252)
    
    # Risk-adjusted signal (Sharpe-style)
    signal = np.sign(past_return) / volatility
    signal = signal.clip(-1, 1)                       # Normalize
    
    # EMA crossover confirmation
    ema_fast = returns.ewm(span=50).mean()
    ema_slow = returns.ewm(span=200).mean()
    trend_confirm = np.sign(ema_fast - ema_slow)
    
    return signal * trend_confirm                       # Combined signal
```

- **Lookback** 3 / 6 / 12 months
- **Research** Moskowitz (2012)
- **Confirm** EMA 50/200
- **Assets** Multi-asset

---

#### 4. Multi-Factor Model (Fama-French + Custom)
*Long/Short Equity*

Score stocks across 5 factors: Market Beta, Size, Value (P/E, P/B), Momentum, and Quality (ROE). Rank universe, long top decile, short bottom decile. This is how the majority of quant hedge funds generate alpha.

```python
def factor_scores(df: pd.DataFrame) -> pd.Series:
    # Normalize each factor to [0, 1] via rank percentile
    score  =  0.20 * percentile_rank(df['momentum_12m'])
    score +=  0.20 * percentile_rank(df['roe'])            # Quality
    score +=  0.20 * percentile_rank(-df['pe_ratio'])       # Value (low P/E)
    score +=  0.20 * percentile_rank(-df['market_cap'])     # Size (small)
    score +=  0.20 * percentile_rank(df['earnings_revision'])
    
    long_basket  = score[score > 0.80]   # Top quintile: BUY
    short_basket = score[score < 0.20]   # Bottom quintile: SELL
    return long_basket, short_basket
```

- **Research** Fama-French (1993)
- **Factors** 5 orthogonal
- **Data** EODHD / SEC EDGAR
- **Rebalance** Monthly

---

#### 5. ML Prediction (XGBoost + LSTM)
*AI/ML Layer*

Feature-engineer 50+ technical and fundamental features. Train XGBoost to predict 5-day forward return direction. LSTM captures sequential market patterns. Outputs a probability-calibrated signal, not a raw price forecast.

```python
from xgboost import XGBClassifier
from sklearn.model_selection import TimeSeriesSplit

# Features: RSI, MACD, Volatility, Volume ratio, Sentiment, Beta...
features = ['rsi_14', 'macd_signal', 'atr_20', 'volume_ratio',
            'sentiment_score', 'beta_60d', 'zscore_20', 'pe_ratio']

# Walk-forward training — NEVER use future data to train
tscv = TimeSeriesSplit(n_splits=5)
model = XGBClassifier(n_estimators=300, learning_rate=0.05,
                      max_depth=4, subsample=0.8)

for train_idx, test_idx in tscv.split(X):
    model.fit(X[train_idx], y[train_idx])
    proba = model.predict_proba(X[test_idx])[:, 1]  # P(up)
    signal = np.where(proba > 0.6, 1, np.where(proba < 0.4, -1, 0))
```

- **Model** XGBoost + LSTM
- **Validation** TimeSeriesSplit
- **Features** 50+ indicators
- **Output** P(up) calibrated

---

#### 6. News Sentiment (FinBERT NLP)
*Alternative Data*

FinBERT is a BERT model fine-tuned on 10,000+ financial documents. Classifies each headline as Positive / Negative / Neutral with a confidence score. Aggregate by ticker, decay-weight by recency, and generate a rolling sentiment momentum signal.

```python
from transformers import pipeline
import requests

finbert = pipeline("text-classification",
                   model="ProsusAI/finbert",
                   return_all_scores=True)

def get_sentiment_signal(ticker: str, api_key: str) -> float:
    # Fetch headlines from Marketaux (free)
    news = requests.get(f"https://api.marketaux.com/v1/news/all",
        params={"symbols": ticker, "filter_entities": True, "api_token": api_key}).json()
    
    scores = []
    for article in news["data"][:10]:
        result = finbert(article["title"])[0]
        pos = next(r["score"] for r in result if r["label"] == "positive")
        neg = next(r["score"] for r in result if r["label"] == "negative")
        scores.append(pos - neg)   # Net sentiment score
    
    return np.mean(scores)  # Aggregate: +1 = bullish, -1 = bearish
```

- **Model** ProsusAI/FinBERT
- **News API** Marketaux (free)
- **HuggingFace** transformers
- **Decay** Exponential recency

---

## 📊 Backtesting

### Backtesting Frameworks
*Choose based on your use case. Use multiple in sequence.*

| | | |
|:---|:---|:---|
| **⚡ VectorBT**<br>**Best for: Research & Optimization**<br>NumPy/Numba-powered vectorized backtesting. Can simulate **millions of parameter combinations** in seconds. The fastest Python backtester.<br>`pip install vectorbt` | **🚀 NautilusTrader**<br>**Best for: Production Deployment**<br>Rust-core event-driven engine. Bridges research to live trading with **identical code**. Handles order book depth, slippage, partial fills.<br>`pip install nautilus_trader` | **🔬 Backtrader**<br>**Best for: Strategy Prototyping**<br>Event-driven, broker-integrated, easiest path from idea to live execution. Supports Interactive Brokers natively. Large community.<br>`pip install backtrader` |
| **☁ QuantConnect (LEAN)**<br>**Best for: Cloud Research**<br>Free cloud platform. Multi-asset, research notebooks, 20+ years of historical data included. Deploys to live brokers in one click.<br>quantconnect.com | | |

---

### Walk-Forward Validation Protocol

The #1 cause of strategy failure is overfitting. Walk-forward validation is mandatory — it's how institutional quants test whether alpha is real.

| **TRAIN**<br>2020–2022 | **TEST**<br>Q1 2023 | **TRAIN**<br>2020–Q1 '23 | **TEST**<br>Q2 2023 | **LIVE**<br>2024+ |
|:---:|:---:|:---:|:---:|:---:|

| | | |
|:---:|:---:|:---:|
| **Sharpe > 1.5**<br>Minimum viable | **MaxDD < 15%**<br>Required threshold | **5+ Folds**<br>Minimum folds |

---

## 🛡 Risk Management

### Risk Management Engine
*The most important layer. Most quants lose money because of risk management failures, not bad alpha.*

> **Rule #1:** A strategy with a 60% win rate and no risk management will lose money. A strategy with a 45% win rate with proper sizing will make money.

---

#### 📐 Position Sizing — Kelly Criterion
- `f* = (bp - q) / b` where b=win/loss ratio, p=win rate
- Use Half-Kelly in practice (f = f*/2) to reduce variance
- Never exceed 5% of capital on any single position
- Scale position inversely with realized volatility (ATR)
- Reduce size in trending-adverse market regimes

#### 🛑 Stop-Loss Rules
- Hard stop: 2× ATR below entry (volatility-adjusted)
- Time stop: Exit if no profit in 5 bars (reduces opportunity cost)
- Trailing stop: Lock in 50% of unrealized gains
- News stop: Exit on surprise earnings / macro shock
- Strategy stop: Pause if Sharpe drops below 0.5 in 30 days

#### 📉 Drawdown Circuit Breakers
- Daily loss limit: 2% of portfolio → halt all trading
- Weekly loss limit: 5% → reduce position sizes 50%
- Max drawdown: 10% → full system pause + review
- Correlation check: If all positions move together → hedge
- Margin check: Never exceed 1.5× leverage

#### 📊 VaR & Portfolio Metrics
- Historical VaR 95%: Max expected daily loss over 1 year
- Monitor Sharpe, Sortino, Calmar ratios daily
- Beta-neutralize portfolio if factor exposure > 0.3
- Sector concentration cap: 20% per sector max
- Real-time PnL streaming to Redis + alerting

#### 🔄 Regime Detection
- HMM (Hidden Markov Model) to detect Bull/Bear/Sideways
- VIX-based volatility regime filter (VIX > 30 → reduce)
- Mean reversion only works in low-trend regimes
- Momentum only works in trending regimes
- Switch strategy weights dynamically per regime

#### ⚡ Execution Risk
- Slippage model: 0.05–0.15% per trade included in backtest
- Market impact: Limit orders only for positions > 1% of ADV
- VWAP execution for large orders (spread across 30 min)
- API error handling: Retry logic + dead-man's switch
- Order confirmation: Verify fill before recording position

---

## ⚡ Execution

### Live Execution Layer
*Broker APIs, order routing, and async event loop architecture.*

> 💡 Start with **Alpaca paper trading** (100% free). Move to live only after 3+ months of consistent paper results. Use Interactive Brokers for professional multi-asset trading.

| | | |
|:---|:---|:---|
| **🦙 Alpaca**<br>US stocks + crypto. Commission-free. Paper trading API identical to live. Data API bundled free.<br>`alpaca-trade-api`<br><br>**Free paper** **$0 commission** | **🏦 Interactive Brokers**<br>Professional multi-asset. Stocks, options, futures, forex. Low margin rates. Institutional grade.<br>`ib_insync`<br><br>**$1/trade min** | **🔄 CCXT (Crypto)**<br>Unified API for 100+ exchanges. Binance, Bybit, Kraken, OKX. Write once, trade everywhere.<br>`pip install ccxt`<br><br>**Free library** |

---

```python
# Async execution engine — handles data, signals, orders simultaneously
import asyncio
import alpaca_trade_api as tradeapi

class TradingBot:
    def __init__(self):
        self.api = tradeapi.REST(API_KEY, SECRET_KEY, base_url="https://paper-api.alpaca.markets")
        self.redis = aioredis.from_url("redis://localhost")   # Real-time state
    
    async def run(self):
        await asyncio.gather(
            self.stream_market_data(),    # WebSocket: live prices
            self.stream_news(),           # News → FinBERT → sentiment
            self.generate_signals(),      # Quant algos → signals
            self.risk_monitor(),          # Circuit breakers
            self.execute_orders(),        # Submit/cancel orders
        )
    
    async def execute_orders(self):
        while True:
            signal = await self.redis.lpop("signals")
            if signal and self.risk_checks_pass():
                qty = self.kelly_size(signal)
                self.api.submit_order(symbol=signal.ticker,
                    qty=qty, side=signal.direction,
                    type="limit", limit_price=signal.price,
                    time_in_force="day")
            await asyncio.sleep(0.1)   # 100ms polling loop
```

---

## 🔧 Tech Stack

### Complete Tech Stack
*Every library, tool, and infrastructure component you'll need.*

#### Core Python Libraries
- **pandas** — Time-series data manipulation, OHLCV processing
- **numpy** — Vectorized numerical computations
- **scipy** — Statistical tests, optimization
- **statsmodels** — ADF test, cointegration, OLS regression
- **asyncio** — Async event loop for real-time bot

#### Machine Learning
- **xgboost** — Gradient boosted trees for signal prediction
- **scikit-learn** — Feature engineering, preprocessing, metrics
- **pytorch** — LSTM / Transformer models
- **transformers** — FinBERT sentiment (HuggingFace)
- **optuna** — Hyperparameter optimization

#### Backtesting
- **vectorbt** — Fast vectorized backtesting
- **nautilus_trader** — Production-grade event-driven engine
- **quantstats** — Performance reporting (Sharpe, Calmar, etc.)

#### Data & APIs
- **yfinance** — Free historical OHLCV data
- **alpaca-trade-api** — Broker API + data + news
- **ccxt** — 100+ crypto exchange unified API
- **fredapi** — Federal Reserve macro data (free)
- **requests / httpx** — REST API calls (news, data)

#### Infrastructure
- **Redis** — Real-time signal queue, live PnL state
- **TimescaleDB** — PostgreSQL extension for time-series storage
- **Docker** — Containerize bot for reproducible deployment
- **Grafana** — Real-time PnL dashboard, alert monitoring
- **GitHub Actions** — CI/CD, automated backtesting on code push

#### Risk & Portfolio
- **PyPortfolioOpt** — Mean-variance optimization, efficient frontier
- **riskfolio-lib** — Advanced risk parity and factor models
- **hmmlearn** — Hidden Markov Model regime detection

---

## 🗓 Roadmap

### Build Roadmap
*A realistic 16-week timeline to go from zero to live trading.*

> **⚠ Reality check:** Go live only after 3+ months of paper trading with consistent results. Real capital before that is speculation, not quantitative trading.

---

#### Weeks 1–2 · Foundation
**Environment Setup + Data Pipeline**
- Install Python 3.11, set up virtual environment, Jupyter
- Get free API keys: Alpha Vantage, Marketaux, FRED, Alpaca paper
- Build data ingestion: yfinance historical OHLCV → pandas
- Store in local TimescaleDB (Docker)
- Build data quality checks (NaN handling, corporate actions)

#### Weeks 3–4 · First Algorithms
**Mean Reversion + Momentum Signals**
- Implement Bollinger Band Z-score mean reversion
- Run ADF test to verify stationarity
- Implement EMA crossover momentum signal
- Backtest both on SPY 5-year daily data with VectorBT
- Generate quantstats performance report

#### Weeks 5–6 · Pairs Trading + Stat Arb
**Cointegration + Market-Neutral Strategy**
- Screen S&P 500 pairs for cointegration (Engle-Granger)
- Implement spread Z-score trading with OLS hedge ratio
- Walk-forward validation across 5 periods
- Target Sharpe > 1.5 before proceeding

#### Weeks 7–8 · News Sentiment Layer
**FinBERT Integration + News API**
- Set up Marketaux free API → fetch ticker-tagged headlines
- Deploy ProsusAI/FinBERT locally via HuggingFace
- Build sentiment decay model (recent news weighted higher)
- Combine sentiment signal with price signal (ensemble)

#### Weeks 9–10 · ML Layer
**XGBoost Prediction Model**
- Engineer 50 features: technical, fundamental, sentiment
- Train XGBoost with TimeSeriesSplit cross-validation
- Tune with Optuna (Bayesian optimization)
- Probability calibration → convert P(up) to trade signal

#### Weeks 11–12 · Risk Engine
**Kelly Sizing + Circuit Breakers**
- Implement Half-Kelly position sizing
- Build drawdown circuit breakers (2% daily, 10% total)
- HMM regime detection → dynamic strategy weighting
- VaR calculation and real-time monitoring via Redis

#### Weeks 13–14 · Paper Trading
**Live Deployment on Alpaca Paper**
- Build async execution engine with asyncio
- Connect all signals → portfolio → order router
- Deploy to VPS (DigitalOcean $12/mo or AWS t3.small)
- Set up Grafana dashboard for real-time monitoring
- Run paper trading: target 30+ trades before evaluating

#### Weeks 15–16+ · Live Capital
**Production Launch (if paper results pass)**
- Paper Sharpe > 1.2, MaxDD < 8%: proceed to live
- Start with 10% of intended capital, scale gradually
- Run parallel paper + live for 30 days
- Monthly strategy review: walk-forward re-optimization
- Never stop monitoring, never stop improving
```