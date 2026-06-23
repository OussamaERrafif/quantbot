from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np
import pandas as pd

from ..settings import Settings


@dataclass(slots=True)
class BacktestEngine:
    settings: Settings

    def describe(self) -> dict[str, object]:
        return {
            "engine": "vectorized",
            "mode": "research-first",
            "cost_model": "per-trade |delta position| x (fee + slippage)",
            "default_fee_bps": 5.0,
            "default_slippage_bps": 10.0,
            "validation": "walk-forward, mean Sharpe >= 1.5, worst fold MaxDD <= 15%",
            "caveats": "no survivorship-bias handling or corporate-action adjustment; research only",
        }

    def run(
        self,
        prices: pd.Series,
        signals: pd.Series,
        starting_cash: float = 10_000.0,
        fee_bps: float = 5.0,
        slippage_bps: float = 10.0,
    ) -> dict[str, Any]:
        aligned_prices = prices.astype(float).dropna()
        aligned_signals = signals.reindex(aligned_prices.index).fillna(0.0).clip(-1.0, 1.0)

        returns = aligned_prices.pct_change().fillna(0.0)
        costs = (fee_bps + slippage_bps) / 10_000.0
        positions = aligned_signals.shift(1).fillna(0.0)
        # Charge costs on traded quantity |delta position|: a long->short flip
        # is a full two-unit round trip, and reducing a position is never a rebate
        trades = aligned_signals.diff()
        if len(trades) > 0:
            trades.iloc[0] = aligned_signals.iloc[0]
        traded_quantity = trades.abs().fillna(0.0)
        strategy_returns = positions * returns - traded_quantity * costs
        equity_curve = starting_cash * (1.0 + strategy_returns).cumprod()

        rolling_peak = equity_curve.cummax()
        drawdown = equity_curve / rolling_peak - 1.0
        sharpe = 0.0
        std_val = strategy_returns.std(ddof=0)
        std = float(std_val) if np.isscalar(std_val) else 0.0
        if std > 0:
            sharpe = float(np.sqrt(252.0) * strategy_returns.mean() / std)

        total_turnover = float(traded_quantity.sum())
        periods = len(aligned_prices)
        return {
            "equity_curve": equity_curve,
            "total_return": float(equity_curve.iloc[-1] / starting_cash - 1.0),
            "max_drawdown": float(drawdown.min()),
            "sharpe": sharpe,
            "annual_turnover": total_turnover / periods * 252.0 if periods else 0.0,
            "cost_drag": total_turnover * costs,
        }

    def run_cross_sectional(
        self,
        prices: pd.DataFrame,
        weights: pd.DataFrame,
        starting_cash: float = 10_000.0,
        fee_bps: float = 5.0,
        slippage_bps: float = 10.0,
    ) -> dict[str, Any]:
        aligned_prices = prices.astype(float)
        returns = aligned_prices.pct_change().fillna(0.0)
        aligned_weights = weights.reindex(index=returns.index, columns=returns.columns).fillna(0.0)

        costs = (fee_bps + slippage_bps) / 10_000.0
        positions = aligned_weights.shift(1).fillna(0.0)
        trades = aligned_weights.diff()
        if len(trades) > 0:
            trades.iloc[0] = aligned_weights.iloc[0]
        turnover_per_bar = trades.abs().sum(axis=1)
        portfolio_returns = (positions * returns).sum(axis=1) - turnover_per_bar * costs
        equity_curve = starting_cash * (1.0 + portfolio_returns).cumprod()

        rolling_peak = equity_curve.cummax()
        drawdown = equity_curve / rolling_peak - 1.0
        sharpe = 0.0
        std_val = portfolio_returns.std(ddof=0)
        std = float(std_val) if np.isscalar(std_val) else 0.0
        if std > 0:
            sharpe = float(np.sqrt(252.0) * portfolio_returns.mean() / std)

        total_turnover = float(turnover_per_bar.sum())
        periods = len(returns)
        return {
            "equity_curve": equity_curve,
            "portfolio_returns": portfolio_returns,
            "total_return": float(equity_curve.iloc[-1] / starting_cash - 1.0),
            "max_drawdown": float(drawdown.min()),
            "sharpe": sharpe,
            "annual_turnover": total_turnover / periods * 252.0 if periods else 0.0,
            "cost_drag": total_turnover * costs,
        }

    def walk_forward_returns(
        self,
        strategy_returns: pd.Series,
        n_splits: int = 5,
        min_fold_size: int = 20,
        sharpe_threshold: float = 1.5,
        max_drawdown_threshold: float = 0.15,
    ) -> dict[str, Any]:
        clean = strategy_returns.dropna()
        usable_splits = min(n_splits, len(clean) // min_fold_size)

        folds: list[dict[str, float]] = []
        if usable_splits >= 1:
            edges = np.linspace(0, len(clean), usable_splits + 1, dtype=int)
            for start, end in zip(edges[:-1], edges[1:]):
                fold = clean.iloc[start:end]
                equity = (1.0 + fold).cumprod()
                drawdown = equity / equity.cummax() - 1.0
                std = fold.std(ddof=0)
                sharpe = float(np.sqrt(252.0) * fold.mean() / std) if std > 0 else 0.0
                folds.append(
                    {
                        "total_return": float(equity.iloc[-1] - 1.0),
                        "max_drawdown": float(drawdown.min()),
                        "sharpe": sharpe,
                    }
                )

        if not folds:
            return {
                "folds": [],
                "mean_sharpe": 0.0,
                "worst_drawdown": 0.0,
                "passed": False,
                "reason": "insufficient history for walk-forward validation",
            }

        mean_sharpe = float(np.mean([fold["sharpe"] for fold in folds]))
        worst_drawdown = float(min(fold["max_drawdown"] for fold in folds))
        passed = mean_sharpe >= sharpe_threshold and worst_drawdown >= -max_drawdown_threshold
        return {
            "folds": folds,
            "mean_sharpe": mean_sharpe,
            "worst_drawdown": worst_drawdown,
            "passed": passed,
        }

    def walk_forward(
        self,
        prices: pd.Series,
        signals: pd.Series,
        n_splits: int = 5,
        min_fold_size: int = 20,
        sharpe_threshold: float = 1.5,
        max_drawdown_threshold: float = 0.15,
        fee_bps: float = 5.0,
        slippage_bps: float = 10.0,
    ) -> dict[str, Any]:
        # Signals must be causal (rolling lookbacks only), so each sequential
        # out-of-sample fold approximates a fresh deployment window.
        aligned_prices = prices.astype(float).dropna()
        usable_splits = min(n_splits, len(aligned_prices) // min_fold_size)

        folds: list[dict[str, float]] = []
        if usable_splits >= 1:
            edges = np.linspace(0, len(aligned_prices), usable_splits + 1, dtype=int)
            for start, end in zip(edges[:-1], edges[1:]):
                fold_prices = aligned_prices.iloc[start:end]
                result = self.run(fold_prices, signals, fee_bps=fee_bps, slippage_bps=slippage_bps)
                folds.append(
                    {
                        "total_return": float(result["total_return"]),
                        "max_drawdown": float(result["max_drawdown"]),
                        "sharpe": float(result["sharpe"]),
                    }
                )

        if not folds:
            return {
                "folds": [],
                "mean_sharpe": 0.0,
                "worst_drawdown": 0.0,
                "passed": False,
                "reason": "insufficient history for walk-forward validation",
            }

        mean_sharpe = float(np.mean([fold["sharpe"] for fold in folds]))
        worst_drawdown = float(min(fold["max_drawdown"] for fold in folds))
        passed = mean_sharpe >= sharpe_threshold and worst_drawdown >= -max_drawdown_threshold
        return {
            "folds": folds,
            "mean_sharpe": mean_sharpe,
            "worst_drawdown": worst_drawdown,
            "passed": passed,
        }
