"""Real-time trading loop: quant ensemble + confirmations + sentiment on live data.

Every cycle, per symbol:
  1. fetch real daily history (signals) and live intraday bars (price)
  2. score: regime-weighted mean-reversion/momentum ensemble sets the direction;
     the stochastic oscillator is confirmation-only (tilts confidence, never
     flips direction — docs/08: single-indicator rules are fragile)
  3. tilt confidence by aggregated news sentiment (small, bounded effect)
  4. apply gates: macro regime filter (FRED stress flags when configured),
     vol regime scalar, kill switches; then vol-targeted sizing
  5. diff target vs current position and execute the delta
     - Alpaca when API keys are configured, instant paper fills otherwise

Run with:  quantbot trade SPY QQQ --interval 60        (Ctrl+C to stop)
           quantbot trade SPY --once                   (single cycle, prints JSON)
"""

from __future__ import annotations

import logging
import time
from dataclasses import asdict, dataclass, field
from datetime import datetime
from typing import Any

import numpy as np
import pandas as pd

from .app import QuantBotApp
from .execution.paper import AlpacaBroker, PaperBroker
from .live import LiveDataService
from .models import OrderIntent, Signal, SignalDirection
from .sentiment import sentiment_tilt
from .strategies.regime import RegimeFilter
from .strategies.signals import (
    TRADING_DAYS_PER_YEAR,
    ensemble_snapshot,
    mean_reversion_snapshot,
    momentum_snapshot,
    realized_vol_percentile,
    regime_weights,
    stochastic_snapshot,
    trend_efficiency,
)

logger = logging.getLogger("quantbot.trader")

MIN_ORDER_NOTIONAL = 25.0    # skip dust rebalances
STOCHASTIC_TILT = 0.15       # confirmation-only: max ±15% confidence adjustment


@dataclass(slots=True)
class TradeDecision:
    symbol: str
    direction: str
    confidence: float
    price: float | None
    target_quantity: float
    current_quantity: float
    order_quantity: float
    action: str  # buy / sell / hold / halted / error
    sentiment: float | None
    detail: dict[str, Any] = field(default_factory=dict)


class LiveTrader:
    def __init__(
        self,
        app: QuantBotApp,
        symbols: list[str],
        interval: int | None = None,
        history_fetcher: Any | None = None,
        broker: Any | None = None,
        live_service: LiveDataService | None = None,
    ) -> None:
        self.app = app
        self.symbols = [s.upper() for s in symbols]
        self.interval = max(15, interval or app.settings.trade_interval)
        self.live = live_service or LiveDataService(app.settings, repository=app.repository)
        self.fetch_history = history_fetcher or app.data_pipeline.fetch_history
        self.regime = RegimeFilter(app.settings)
        self.cycle_count = 0

        if broker is not None:
            self.broker = broker
        elif app.settings.alpaca_api_key and app.settings.alpaca_api_secret:
            self.broker = AlpacaBroker(app.settings)
            logger.info("execution venue: alpaca (%s)", app.settings.alpaca_base_url)
        else:
            self.broker = PaperBroker(app.settings, app.repository, app.state_store)
            logger.info("execution venue: local paper broker (instant fills, %sbps slippage)", 2)

    # ---------------------------------------------------------------- cycle

    def run_cycle(self) -> dict[str, Any]:
        self.cycle_count += 1
        started = datetime.now()

        news = self._safe_news()
        symbol_sentiment = news.get("symbol_sentiment", {})
        quotes = {q["symbol"]: q for q in self.live.get_quotes(self.symbols) if not q.get("error")}

        # kill-switch check before any new orders
        portfolio = self._mark_to_market(quotes)
        halted = self.app.risk_engine.should_halt(portfolio)
        if halted:
            logger.warning(
                "kill switch active (drawdown %.2f%%, exposure %.2f) - no new risk",
                portfolio.drawdown * 100, portfolio.exposure,
            )

        decisions: list[TradeDecision] = []
        for symbol in self.symbols:
            try:
                decisions.append(
                    self._decide_and_execute(symbol, quotes.get(symbol), symbol_sentiment, portfolio.equity, halted)
                )
            except Exception as exc:
                logger.error("cycle failed for %s: %s", symbol, exc)
                decisions.append(TradeDecision(
                    symbol=symbol, direction="flat", confidence=0.0, price=None,
                    target_quantity=0.0, current_quantity=0.0, order_quantity=0.0,
                    action="error", sentiment=None, detail={"error": str(exc)},
                ))

        portfolio = self._mark_to_market(quotes)
        summary = {
            "cycle": self.cycle_count,
            "started": started.isoformat(timespec="seconds"),
            "elapsed_s": round((datetime.now() - started).total_seconds(), 1),
            "halted": halted,
            "portfolio": {
                "cash": round(portfolio.cash, 2),
                "equity": round(portfolio.equity, 2),
                "exposure": round(portfolio.exposure, 4),
                "drawdown": round(portfolio.drawdown, 4),
            },
            "decisions": [asdict(d) for d in decisions],
            "news_source": news.get("source"),
        }
        self.app.state_store.set("trader:last_cycle", summary)
        return summary

    def _decide_and_execute(
        self,
        symbol: str,
        quote: dict[str, Any] | None,
        symbol_sentiment: dict[str, Any],
        equity: float,
        halted: bool,
    ) -> TradeDecision:
        history = self.fetch_history(symbol)
        closes = history["Close"].astype(float)
        returns = closes.pct_change().fillna(0.0)
        price = float(quote["last"]) if quote and quote.get("last") else float(closes.iloc[-1])

        # --- quant ensemble (regime-weighted mean reversion + momentum) ---
        efficiency_value = trend_efficiency(closes).iloc[-1]
        efficiency = float(efficiency_value) if pd.notna(efficiency_value) else 0.5
        mr_weight, mom_weight = regime_weights(efficiency)
        ensemble = ensemble_snapshot(
            mean_reversion_snapshot(closes, window=min(20, len(closes)), threshold=1.0),
            momentum_snapshot(returns, lookback=min(126, max(2, len(closes) - 1))),
            mean_reversion_weight=mr_weight,
            momentum_weight=mom_weight,
        )

        # --- stochastic oscillator: confirmation only, never sets direction ---
        stochastic = (SignalDirection.FLAT, 0.0)
        if {"High", "Low"}.issubset(history.columns):
            stochastic = stochastic_snapshot(history["High"], history["Low"], closes)

        direction, confidence = ensemble
        if direction is not SignalDirection.FLAT and stochastic[0] is not SignalDirection.FLAT:
            if stochastic[0] is direction:
                confidence = min(1.0, confidence * (1.0 + STOCHASTIC_TILT * stochastic[1]))
            else:
                confidence *= 1.0 - STOCHASTIC_TILT * stochastic[1]

        # --- sentiment tilt (bounded ±20%) ---
        senti = symbol_sentiment.get(symbol, {})
        senti_score = senti.get("score")
        confidence *= sentiment_tilt(senti_score)

        # --- macro regime gate (vol left to the risk engine below) ---
        macro_regime = self.regime.assess(vol_percentile=None)
        confidence *= macro_regime.scalar

        # --- risk gates ---
        vol_percentile = realized_vol_percentile(returns)
        regime_scalar = self.app.risk_engine.regime_scalar(vol_percentile)
        confidence = min(1.0, confidence * regime_scalar)
        if confidence < 0.05:
            direction, confidence = SignalDirection.FLAT, 0.0

        daily_vol = float(returns.std(ddof=0))
        annual_vol = (daily_vol if np.isfinite(daily_vol) and daily_vol > 0 else 0.02) * float(np.sqrt(TRADING_DAYS_PER_YEAR))

        # --- target position ---
        target_qty = 0.0
        if direction is not SignalDirection.FLAT and not halted:
            fraction = self.app.risk_engine.position_fraction(confidence, annual_vol)
            target_qty = round(equity * fraction / price, 4) if price > 0 else 0.0
            if direction is SignalDirection.SHORT:
                target_qty = -target_qty
        current_qty = float(self.broker.position_quantity(symbol))
        delta = round(target_qty - current_qty, 4)

        detail = {
            "ensemble": f"{ensemble[0].value}:{ensemble[1]:.3f}",
            "stochastic": f"{stochastic[0].value}:{stochastic[1]:.3f} (confirm-only)",
            "sentiment_label": senti.get("label", "n/a"),
            "macro_regime": macro_regime.label,
            "macro_scalar": round(macro_regime.scalar, 3),
            "vol_percentile": round(vol_percentile, 3),
            "regime_scalar": round(regime_scalar, 3),
            "trend_efficiency": round(efficiency, 3),
        }

        action = "halted" if halted else "hold"
        order_qty = 0.0
        if not halted and abs(delta) * price >= MIN_ORDER_NOTIONAL:
            side = SignalDirection.LONG if delta > 0 else SignalDirection.SHORT
            order = OrderIntent(symbol=symbol, direction=side, quantity=abs(delta), order_type="market")
            fill = self.broker.execute(order, market_price=price)
            order_qty = abs(delta)
            action = "buy" if delta > 0 else "sell"
            detail["fill_price"] = round(fill.price, 4)
            detail["venue"] = fill.venue
            self._persist_signal(symbol, direction, confidence, price, detail)

        logger.info(
            "%s: %s conf=%.3f price=%.2f target=%.4f current=%.4f -> %s %.4f",
            symbol, direction.value, confidence, price, target_qty, current_qty, action, order_qty,
        )
        return TradeDecision(
            symbol=symbol,
            direction=direction.value,
            confidence=round(confidence, 4),
            price=round(price, 4),
            target_quantity=target_qty,
            current_quantity=current_qty,
            order_quantity=order_qty,
            action=action,
            sentiment=senti_score,
            detail=detail,
        )

    # ---------------------------------------------------------------- helpers

    def _safe_news(self) -> dict[str, Any]:
        try:
            return self.live.get_news(self.symbols, limit=25)
        except Exception as exc:
            logger.warning("news fetch failed: %s", exc)
            return {"source": "none", "items": [], "symbol_sentiment": {}}

    def _mark_to_market(self, quotes: dict[str, dict[str, Any]]) -> Any:
        prices = {s: float(q["last"]) for s, q in quotes.items() if q.get("last")}
        if hasattr(self.broker, "mark_to_market"):
            return self.broker.mark_to_market(prices)
        return self.app.state_store.load_portfolio_state() or self._default_portfolio()

    def _default_portfolio(self) -> Any:
        from .models import PortfolioState

        equity = self.app.settings.starting_equity
        return PortfolioState(cash=equity, equity=equity, exposure=0.0, drawdown=0.0)

    def _persist_signal(
        self, symbol: str, direction: SignalDirection, confidence: float, price: float, detail: dict[str, Any]
    ) -> None:
        try:
            self.app.repository.save_signal(Signal(
                symbol=symbol,
                direction=direction,
                confidence=confidence,
                price=price,
                metadata={k: str(v) for k, v in detail.items()},
            ))
        except Exception as exc:
            logger.warning("signal persist failed: %s", exc)

    # ---------------------------------------------------------------- loop

    def run_forever(self) -> None:
        logger.info(
            "live trader started: %s every %ss (Ctrl+C to stop)",
            ", ".join(self.symbols), self.interval,
        )
        try:
            while True:
                summary = self.run_cycle()
                trades = [d for d in summary["decisions"] if d["action"] in ("buy", "sell")]
                logger.info(
                    "cycle %d done in %.1fs: %d trade(s), equity %.2f, exposure %.2f%s",
                    summary["cycle"], summary["elapsed_s"], len(trades),
                    summary["portfolio"]["equity"], summary["portfolio"]["exposure"],
                    " [HALTED]" if summary["halted"] else "",
                )
                time.sleep(self.interval)
        except KeyboardInterrupt:
            logger.info("live trader stopped after %d cycle(s)", self.cycle_count)
