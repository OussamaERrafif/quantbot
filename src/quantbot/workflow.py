from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, timezone

import numpy as np
import pandas as pd

from .app import QuantBotApp
from .models import MarketBar, Signal, SignalDirection
from .strategies.signals import (
    TRADING_DAYS_PER_YEAR,
    annualized_volatility,
    cross_sectional_momentum,
    cross_sectional_weights,
    ensemble_series,
    realized_vol_percentile,
    regime_weights,
    trend_efficiency,
)

STRATEGY_STOP_WINDOW = 30
SIGNAL_DEADBAND = 0.05  # |ensemble| below this is noise, not a position

logger = logging.getLogger("quantbot.workflow")


@dataclass(slots=True)
class WorkflowResult:
    symbol: str
    signal: Signal
    order_id: int | None
    signal_id: int | None
    bar_id: int | None
    backtest: dict[str, object]


@dataclass(slots=True)
class UniversePosition:
    signal: Signal
    fraction: float
    quantity: float
    signal_id: int | None
    order_id: int | None


@dataclass(slots=True)
class UniverseResult:
    symbols: list[str]
    positions: dict[str, UniversePosition]
    backtest: dict[str, object]
    metadata: dict[str, float]


def _trailing_sharpe(equity_curve: pd.Series, window: int = STRATEGY_STOP_WINDOW) -> float | None:
    strategy_returns = equity_curve.pct_change().dropna().tail(window)
    if len(strategy_returns) < window:
        return None
    std = float(strategy_returns.std(ddof=0))
    if std <= 0.0:
        return None
    return float(np.sqrt(TRADING_DAYS_PER_YEAR) * strategy_returns.mean() / std)


class TradingWorkflow:
    def __init__(self, app: QuantBotApp) -> None:
        self.app = app

    def run_symbol(
        self,
        symbol: str,
        history: pd.DataFrame,
        persist: bool = True,
    ) -> WorkflowResult:
        close_prices = history["Close"].astype(float)
        returns = close_prices.pct_change().fillna(0.0)

        # Backtest the full causal ensemble over the supplied history with costs,
        # then walk-forward validate it on sequential out-of-sample folds.
        signal_series = ensemble_series(close_prices)
        backtest = self.app.backtest_engine.run(close_prices, signal_series)
        walk_forward = self.app.backtest_engine.walk_forward(close_prices, signal_series)
        backtest["walk_forward"] = walk_forward

        # The traded snapshot IS the last value of the backtested series, so
        # the strategy we validate is exactly the strategy we trade.
        direction, confidence = self._snapshot_from_series(signal_series)

        # Regime filter: scale risk down (to zero in extremes) when realized vol is elevated
        vol_percentile = realized_vol_percentile(returns)
        regime_scalar = self.app.risk_engine.regime_scalar(vol_percentile)

        # Strategy stop: pause when the strategy's own trailing Sharpe degrades
        trailing_sharpe = _trailing_sharpe(backtest["equity_curve"])
        stop_scalar = self.app.risk_engine.strategy_stop_scalar(trailing_sharpe)

        confidence *= regime_scalar * stop_scalar
        if confidence <= 0.0:
            direction, confidence = SignalDirection.FLAT, 0.0

        # Regime diagnostics for the signal metadata (weights live inside ensemble_series)
        efficiency_value = trend_efficiency(close_prices).iloc[-1]
        efficiency = float(efficiency_value) if pd.notna(efficiency_value) else 0.5
        _, momentum_weight = regime_weights(efficiency)

        if stop_scalar == 0.0:
            logger.warning("strategy stop active for %s (trailing sharpe %.2f)", symbol, trailing_sharpe or 0.0)
        logger.info(
            "signal: %s %s conf=%.3f regime=%.2f efficiency=%.2f",
            symbol,
            direction.value,
            confidence,
            regime_scalar,
            efficiency,
        )

        current_price = float(close_prices.iloc[-1])
        signal = Signal(
            symbol=symbol,
            direction=direction,
            confidence=confidence,
            price=current_price,
            metadata={
                "vol_percentile": f"{vol_percentile:.4f}",
                "regime_scalar": f"{regime_scalar:.4f}",
                "trend_efficiency": f"{efficiency:.4f}",
                "momentum_weight": f"{momentum_weight:.4f}",
                "strategy_stop": "active" if stop_scalar == 0.0 else "inactive",
            },
        )

        signal_id = None
        bar_id = None
        if persist:
            signal_id, bar_id = self._persist_signal_and_bar(symbol, history, signal, current_price)

        order_id = self._route_order(signal, current_price, returns, persist)

        if persist:
            self.app.state_store.save_run_summary(
                symbol,
                {
                    "direction": direction.value,
                    "confidence": confidence,
                    "price": current_price,
                    "vol_percentile": vol_percentile,
                    "regime_scalar": regime_scalar,
                    "trend_efficiency": efficiency,
                    "trailing_sharpe": trailing_sharpe,
                    "total_return": backtest["total_return"],
                    "max_drawdown": backtest["max_drawdown"],
                    "sharpe": backtest["sharpe"],
                    "annual_turnover": backtest["annual_turnover"],
                    "walk_forward_passed": walk_forward["passed"],
                },
            )

        return WorkflowResult(
            symbol=symbol,
            signal=signal,
            order_id=order_id,
            signal_id=signal_id,
            bar_id=bar_id,
            backtest=backtest,
        )

    @staticmethod
    def _snapshot_from_series(signal_series: pd.Series) -> tuple[SignalDirection, float]:
        raw = float(signal_series.iloc[-1]) if len(signal_series) else 0.0
        if not np.isfinite(raw) or abs(raw) < SIGNAL_DEADBAND:
            return SignalDirection.FLAT, 0.0
        direction = SignalDirection.LONG if raw > 0 else SignalDirection.SHORT
        return direction, min(1.0, abs(raw))

    def _persist_signal_and_bar(
        self,
        symbol: str,
        history: pd.DataFrame,
        signal: Signal,
        current_price: float,
    ) -> tuple[int, int]:
        if len(history.index) > 0 and isinstance(history.index[-1], pd.Timestamp):
            timestamp = history.index[-1].to_pydatetime()
        else:
            timestamp = datetime.now(timezone.utc)

        signal_id = self.app.repository.save_signal(signal)
        bar_id = self.app.repository.save_market_bar(
            MarketBar(
                symbol=symbol,
                timestamp=timestamp,
                open=float(history["Open"].iloc[-1]),
                high=float(history["High"].iloc[-1]) if "High" in history else current_price,
                low=float(history["Low"].iloc[-1]) if "Low" in history else current_price,
                close=current_price,
                volume=float(history["Volume"].iloc[-1]) if "Volume" in history else 0.0,
            )
        )
        return signal_id, bar_id

    def _route_order(
        self,
        signal: Signal,
        current_price: float,
        returns: pd.Series,
        persist: bool,
    ) -> int | None:
        if not self.app.risk_engine.is_actionable(signal):
            return None

        daily_volatility = float(returns.std(ddof=0))
        if not np.isfinite(daily_volatility) or daily_volatility <= 0.0:
            daily_volatility = 0.02
        annual_volatility = daily_volatility * float(np.sqrt(TRADING_DAYS_PER_YEAR))

        stored_state = self.app.state_store.load_portfolio_state()
        equity = stored_state.equity if stored_state is not None else self.app.settings.starting_equity

        quantity = self.app.portfolio_allocator.target_quantity(
            signal,
            price=current_price,
            realized_volatility=annual_volatility,
            equity=equity,
        )
        if quantity <= 0.0:
            return None

        order = self.app.order_router.build_order(signal, quantity=quantity)
        return self.app.repository.save_order(order) if persist else None

    def run_universe(
        self,
        histories: dict[str, pd.DataFrame],
        persist: bool = True,
        lookback: int = 126,
        long_quantile: float = 0.8,
        short_quantile: float = 0.2,
        rebalance_every: int | None = None,
        sectors: dict[str, str] | None = None,
    ) -> UniverseResult:
        if rebalance_every is None:
            rebalance_every = self.app.settings.rebalance_every
        closes = pd.DataFrame(
            {symbol: history["Close"].astype(float) for symbol, history in histories.items()}
        ).sort_index().ffill()
        returns = closes.pct_change()

        snapshot = cross_sectional_momentum(
            closes,
            lookback=lookback,
            long_quantile=long_quantile,
            short_quantile=short_quantile,
        )

        # Backtest the cross-sectional portfolio over the shared history with costs,
        # then walk-forward validate the resulting portfolio returns.
        weights = cross_sectional_weights(
            closes,
            lookback=lookback,
            long_quantile=long_quantile,
            short_quantile=short_quantile,
            rebalance_every=rebalance_every,
        )
        backtest = self.app.backtest_engine.run_cross_sectional(closes, weights)
        walk_forward = self.app.backtest_engine.walk_forward_returns(backtest["portfolio_returns"])
        backtest["walk_forward"] = walk_forward

        # Universe-level risk gates: vol regime of the equal-weight basket,
        # plus the strategy stop on the portfolio's own trailing Sharpe
        basket_returns = returns.mean(axis=1).fillna(0.0)
        vol_percentile = realized_vol_percentile(basket_returns)
        regime_scalar = self.app.risk_engine.regime_scalar(vol_percentile)
        trailing_sharpe = _trailing_sharpe(backtest["equity_curve"])
        stop_scalar = self.app.risk_engine.strategy_stop_scalar(trailing_sharpe)
        risk_scalar = regime_scalar * stop_scalar

        stored_state = self.app.state_store.load_portfolio_state()
        equity = stored_state.equity if stored_state is not None else self.app.settings.starting_equity

        fractions: dict[str, float] = {}
        directions: dict[str, SignalDirection] = {}
        for symbol, (direction, confidence) in snapshot.items():
            directions[symbol] = direction
            if direction is SignalDirection.FLAT or confidence * risk_scalar <= 0.0:
                continue
            asset_vol = annualized_volatility(returns[symbol])
            fractions[symbol] = (
                self.app.risk_engine.position_fraction(confidence, asset_vol) * risk_scalar
            )

        fractions = self.app.portfolio_allocator.apply_portfolio_caps(fractions, directions, sectors=sectors)
        gross_exposure = sum(fractions.values())
        net_exposure = sum(
            fraction if directions.get(symbol) is SignalDirection.LONG else -fraction
            for symbol, fraction in fractions.items()
        )

        positions: dict[str, UniversePosition] = {}
        for symbol, (direction, confidence) in snapshot.items():
            price_value = closes[symbol].dropna()
            current_price = float(price_value.iloc[-1]) if len(price_value) else 0.0
            fraction = fractions.get(symbol, 0.0)
            scaled_confidence = confidence * risk_scalar if fraction > 0.0 else 0.0
            if scaled_confidence <= 0.0:
                direction = SignalDirection.FLAT

            signal = Signal(
                symbol=symbol,
                direction=direction,
                confidence=scaled_confidence,
                price=current_price or None,
                metadata={
                    "strategy": "cross_sectional_momentum",
                    "vol_percentile": f"{vol_percentile:.4f}",
                    "regime_scalar": f"{regime_scalar:.4f}",
                    "strategy_stop": "active" if stop_scalar == 0.0 else "inactive",
                },
            )

            quantity = 0.0
            signal_id = None
            order_id = None
            if self.app.risk_engine.is_actionable(signal) and current_price > 0.0:
                quantity = round(equity * fraction / current_price, 6)
                if persist:
                    signal_id = self.app.repository.save_signal(signal)
                if quantity > 0.0:
                    order = self.app.order_router.build_order(signal, quantity=quantity)
                    if persist:
                        order_id = self.app.repository.save_order(order)

            positions[symbol] = UniversePosition(
                signal=signal,
                fraction=fraction,
                quantity=quantity,
                signal_id=signal_id,
                order_id=order_id,
            )

        metadata = {
            "vol_percentile": vol_percentile,
            "regime_scalar": regime_scalar,
            "stop_scalar": stop_scalar,
            "gross_exposure": gross_exposure,
            "net_exposure": net_exposure,
        }

        if stop_scalar == 0.0:
            logger.warning("universe strategy stop active (trailing sharpe %.2f)", trailing_sharpe or 0.0)
        if regime_scalar < 1.0:
            logger.info("vol regime scaling risk by %.2f (percentile %.2f)", regime_scalar, vol_percentile)
        logger.info(
            "universe run: %d symbols, gross %.4f, net %.4f, walk-forward passed=%s",
            len(histories),
            gross_exposure,
            net_exposure,
            walk_forward["passed"],
        )
        for symbol, position in positions.items():
            if position.quantity > 0.0:
                logger.info(
                    "order target: %s %s qty=%.4f fraction=%.4f",
                    position.signal.direction.value,
                    symbol,
                    position.quantity,
                    position.fraction,
                )

        if persist:
            self.app.state_store.save_run_summary(
                "universe:" + ",".join(sorted(histories)),
                {
                    **metadata,
                    "trailing_sharpe": trailing_sharpe,
                    "total_return": backtest["total_return"],
                    "max_drawdown": backtest["max_drawdown"],
                    "sharpe": backtest["sharpe"],
                    "annual_turnover": backtest["annual_turnover"],
                    "walk_forward_passed": walk_forward["passed"],
                    "positions": {
                        symbol: {
                            "direction": position.signal.direction.value,
                            "confidence": position.signal.confidence,
                            "fraction": position.fraction,
                            "quantity": position.quantity,
                        }
                        for symbol, position in positions.items()
                    },
                },
            )

        return UniverseResult(
            symbols=list(histories),
            positions=positions,
            backtest=backtest,
            metadata=metadata,
        )
