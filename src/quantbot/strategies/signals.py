from __future__ import annotations

import numpy as np
import pandas as pd

from ..models import SignalDirection

TRADING_DAYS_PER_YEAR = 252


def zscore(series: pd.Series, window: int = 20) -> pd.Series:
    rolling_mean = series.rolling(window=window).mean()
    rolling_std = series.rolling(window=window).std(ddof=0)
    return (series - rolling_mean) / rolling_std.replace(0, np.nan)


def annualized_volatility(returns: pd.Series, window: int | None = None) -> float:
    clean = returns.dropna().astype(float)
    if window is not None:
        clean = clean.tail(window)
    if len(clean) < 2:
        return 0.0
    vol = float(clean.std(ddof=0)) * float(np.sqrt(TRADING_DAYS_PER_YEAR))
    return vol if np.isfinite(vol) else 0.0


def is_stationary(prices: pd.Series, significance: float = 0.05, min_observations: int = 30) -> bool:
    # ADF gate for mean reversion; short samples can't reject either way, so don't block them
    clean = prices.dropna().astype(float)
    if len(clean) < min_observations:
        return True

    from statsmodels.tsa.stattools import adfuller

    try:
        return float(adfuller(clean)[1]) <= significance
    except ValueError:
        return True


def mean_reversion_signal(prices: pd.Series, window: int = 20, threshold: float = 2.0) -> SignalDirection:
    return mean_reversion_snapshot(prices, window=window, threshold=threshold)[0]


def mean_reversion_snapshot(
    prices: pd.Series,
    window: int = 20,
    threshold: float = 2.0,
    require_stationarity: bool = False,
) -> tuple[SignalDirection, float]:
    if require_stationarity and not is_stationary(prices):
        return SignalDirection.FLAT, 0.0

    score = zscore(prices.astype(float), window=window).iloc[-1]
    if pd.isna(score):
        return SignalDirection.FLAT, 0.0

    if score <= -threshold:
        confidence = min(1.0, abs(float(score)) / 3.0)
        return SignalDirection.LONG, confidence

    if score >= threshold:
        confidence = min(1.0, abs(float(score)) / 3.0)
        return SignalDirection.SHORT, confidence

    return SignalDirection.FLAT, 0.0


def mean_reversion_series(prices: pd.Series, window: int = 20, clip_z: float = 2.0) -> pd.Series:
    # Fade the z-score: stretched above the mean -> short, below -> long
    score = zscore(prices.astype(float), window=window)
    return (-score / clip_z).clip(-1.0, 1.0).fillna(0.0)


def momentum_signal(returns: pd.Series, lookback: int = 252) -> SignalDirection:
    return momentum_snapshot(returns, lookback=lookback)[0]


def momentum_snapshot(returns: pd.Series, lookback: int = 252) -> tuple[SignalDirection, float]:
    clean = returns.astype(float)
    trailing_return = clean.rolling(lookback).sum().iloc[-1]
    if pd.isna(trailing_return) or trailing_return == 0:
        return SignalDirection.FLAT, 0.0

    volatility = annualized_volatility(clean, window=lookback)
    if volatility <= 0.0:
        return SignalDirection.FLAT, 0.0

    direction = SignalDirection.LONG if trailing_return > 0 else SignalDirection.SHORT
    confidence = min(1.0, abs(float(trailing_return)) / volatility)
    return direction, confidence


def tsmom_signal_series(
    prices: pd.Series,
    lookback: int = 252,
    fast_span: int = 50,
    slow_span: int = 200,
) -> pd.Series:
    clean = prices.astype(float)
    n = len(clean)
    returns = clean.pct_change()

    lookback = max(2, min(lookback, n - 1))
    fast_span = max(2, min(fast_span, max(2, n // 4)))
    slow_span = max(fast_span * 2, min(slow_span, max(2, n // 2)))

    trailing = returns.rolling(lookback).sum()
    volatility = returns.rolling(lookback).std(ddof=0) * np.sqrt(TRADING_DAYS_PER_YEAR)
    raw = (trailing / volatility.replace(0.0, np.nan)).clip(-1.0, 1.0)

    ema_fast = clean.ewm(span=fast_span).mean()
    ema_slow = clean.ewm(span=slow_span).mean()
    trend_confirm = np.sign(ema_fast - ema_slow)

    # Trade momentum only when the EMA trend agrees; never flip against it
    confirmed = raw.where(np.sign(raw) == trend_confirm, 0.0)
    return confirmed.fillna(0.0)


def trend_efficiency(prices: pd.Series, window: int = 20) -> pd.Series:
    # Kaufman efficiency ratio: |net move| / path length, in [0, 1].
    # High -> trending market, low -> chop.
    clean = prices.astype(float)
    window = max(2, min(window, len(clean) - 1)) if len(clean) > 2 else 2
    net_move = (clean - clean.shift(window)).abs()
    path_length = clean.diff().abs().rolling(window).sum()
    return (net_move / path_length.replace(0.0, np.nan)).clip(0.0, 1.0)


def regime_weights(
    efficiency: float,
    momentum_floor: float = 0.35,
    momentum_ceiling: float = 0.75,
) -> tuple[float, float]:
    # Trending regime -> overweight momentum; choppy regime -> overweight mean reversion.
    # Switches strategy weights, never strategy logic.
    clamped = min(max(efficiency, 0.0), 1.0)
    momentum_weight = momentum_floor + (momentum_ceiling - momentum_floor) * clamped
    return 1.0 - momentum_weight, momentum_weight


def ensemble_series(
    prices: pd.Series,
    mean_reversion_window: int = 20,
    momentum_lookback: int = 126,
    mean_reversion_weight: float = 0.45,
    momentum_weight: float = 0.55,
    regime_adaptive: bool = True,
) -> pd.Series:
    clean = prices.astype(float)
    n = len(clean)
    window = max(2, min(mean_reversion_window, max(2, n // 2)))
    lookback = max(2, min(momentum_lookback, max(2, n // 2)))

    mean_reversion = mean_reversion_series(clean, window=window)
    momentum = tsmom_signal_series(clean, lookback=lookback)

    if regime_adaptive:
        efficiency = trend_efficiency(clean, window=window).fillna(0.5)
        momentum_weights = (0.35 + 0.40 * efficiency).clip(0.35, 0.75)
        mean_reversion_weights = 1.0 - momentum_weights
        combined = mean_reversion_weights * mean_reversion + momentum_weights * momentum
    else:
        combined = mean_reversion_weight * mean_reversion + momentum_weight * momentum

    return combined.clip(-1.0, 1.0)


def cross_sectional_momentum(
    prices: pd.DataFrame,
    lookback: int = 126,
    long_quantile: float = 0.8,
    short_quantile: float = 0.2,
) -> dict[str, tuple[SignalDirection, float]]:
    closes = prices.astype(float)
    returns = closes.pct_change()
    lookback = max(2, min(lookback, len(returns) - 1))

    trailing = returns.rolling(lookback).sum().iloc[-1]
    volatility = (returns.rolling(lookback).std(ddof=0) * np.sqrt(TRADING_DAYS_PER_YEAR)).iloc[-1]
    scores = trailing / volatility.replace(0.0, np.nan)
    ranks = scores.rank(pct=True)

    signals: dict[str, tuple[SignalDirection, float]] = {}
    for symbol, rank in ranks.items():
        if pd.isna(rank):
            signals[str(symbol)] = (SignalDirection.FLAT, 0.0)
            continue

        confidence = min(1.0, abs(2.0 * float(rank) - 1.0))
        if rank >= long_quantile:
            signals[str(symbol)] = (SignalDirection.LONG, confidence)
        elif rank <= short_quantile:
            signals[str(symbol)] = (SignalDirection.SHORT, confidence)
        else:
            signals[str(symbol)] = (SignalDirection.FLAT, 0.0)

    return signals


def cross_sectional_weights(
    prices: pd.DataFrame,
    lookback: int = 126,
    long_quantile: float = 0.8,
    short_quantile: float = 0.2,
    rebalance_every: int = 21,
) -> pd.DataFrame:
    # Historical weight matrix for the cross-sectional momentum portfolio:
    # long the top quantile, short the bottom, 0.5 gross per side (≈ market neutral),
    # rebalanced every `rebalance_every` bars to keep turnover in check.
    closes = prices.astype(float)
    returns = closes.pct_change()
    lookback = max(2, min(lookback, len(returns) - 1))

    trailing = returns.rolling(lookback).sum()
    volatility = returns.rolling(lookback).std(ddof=0) * np.sqrt(TRADING_DAYS_PER_YEAR)
    scores = trailing / volatility.replace(0.0, np.nan)
    ranks = scores.rank(axis=1, pct=True)

    long_mask = (ranks >= long_quantile).astype(float)
    short_mask = (ranks <= short_quantile).astype(float)
    n_long = long_mask.sum(axis=1).replace(0.0, np.nan)
    n_short = short_mask.sum(axis=1).replace(0.0, np.nan)
    weights = (
        long_mask.div(n_long, axis=0).fillna(0.0) * 0.5
        - short_mask.div(n_short, axis=0).fillna(0.0) * 0.5
    )

    rebalance_every = max(1, rebalance_every)
    is_rebalance_bar = pd.Series(
        np.arange(len(weights)) % rebalance_every == 0,
        index=weights.index,
    )
    return weights.where(is_rebalance_bar, np.nan).ffill().fillna(0.0)


def pairs_snapshot(
    asset_a: pd.Series,
    asset_b: pd.Series,
    zscore_entry: float = 2.0,
    zscore_exit: float = 0.5,
    significance: float = 0.05,
    min_observations: int = 30,
) -> tuple[float, float]:
    import statsmodels.api as sm
    from statsmodels.tsa.stattools import coint

    aligned = pd.concat([asset_a, asset_b], axis=1, keys=["a", "b"]).dropna().astype(float)
    if len(aligned) < min_observations:
        return 0.0, 0.0

    series_a, series_b = aligned["a"], aligned["b"]
    _, pvalue, _ = coint(series_a, series_b)
    if pvalue > significance:
        return 0.0, 0.0

    hedge_ratio = float(sm.OLS(series_a, series_b).fit().params.iloc[0])
    spread = series_a - hedge_ratio * series_b
    spread_std = float(spread.std(ddof=0))
    if spread_std == 0.0:
        return 0.0, 0.0

    z = float((spread.iloc[-1] - spread.mean()) / spread_std)
    if z > zscore_entry:
        return -1.0, +1.0
    if z < -zscore_entry:
        return +1.0, -1.0
    return 0.0, 0.0


def stochastic_series(
    highs: pd.Series,
    lows: pd.Series,
    closes: pd.Series,
    k_window: int = 14,
    d_window: int = 3,
) -> pd.DataFrame:
    """Stochastic oscillator: %K = position of close in the k-window range, %D = SMA of %K."""
    high = highs.astype(float)
    low = lows.astype(float)
    close = closes.astype(float)
    k_window = max(2, min(k_window, len(close)))

    lowest = low.rolling(k_window).min()
    highest = high.rolling(k_window).max()
    span = (highest - lowest).replace(0.0, np.nan)
    percent_k = (100.0 * (close - lowest) / span).clip(0.0, 100.0)
    percent_d = percent_k.rolling(max(1, d_window)).mean()
    return pd.DataFrame({"k": percent_k, "d": percent_d})


def stochastic_snapshot(
    highs: pd.Series,
    lows: pd.Series,
    closes: pd.Series,
    k_window: int = 14,
    d_window: int = 3,
    oversold: float = 20.0,
    overbought: float = 80.0,
) -> tuple[SignalDirection, float]:
    """Long when oversold with %K crossing above %D, short when overbought crossing below."""
    osc = stochastic_series(highs, lows, closes, k_window=k_window, d_window=d_window).dropna()
    if len(osc) < 2:
        return SignalDirection.FLAT, 0.0

    k_now, d_now = float(osc["k"].iloc[-1]), float(osc["d"].iloc[-1])
    k_prev, d_prev = float(osc["k"].iloc[-2]), float(osc["d"].iloc[-2])
    crossed_up = k_prev <= d_prev and k_now > d_now
    crossed_down = k_prev >= d_prev and k_now < d_now

    if k_now <= oversold and crossed_up:
        return SignalDirection.LONG, min(1.0, (oversold - min(k_now, oversold)) / oversold + 0.5)
    if k_now >= overbought and crossed_down:
        return SignalDirection.SHORT, min(1.0, (max(k_now, overbought) - overbought) / (100.0 - overbought) + 0.5)
    return SignalDirection.FLAT, 0.0


def realized_vol_percentile(returns: pd.Series, window: int = 20, history: int = 252) -> float:
    clean = returns.astype(float)
    window = max(2, min(window, len(clean)))
    volatility = clean.rolling(window).std(ddof=0)
    recent = volatility.dropna().tail(history)
    current = volatility.iloc[-1] if len(volatility) else np.nan
    if len(recent) < 2 or pd.isna(current):
        return 0.5
    return float((recent <= current).mean())


def ensemble_snapshot(
    mean_reversion: tuple[SignalDirection, float],
    momentum: tuple[SignalDirection, float],
    mean_reversion_weight: float = 0.45,
    momentum_weight: float = 0.55,
) -> tuple[SignalDirection, float]:
    score = 0.0

    if mean_reversion[0] is SignalDirection.LONG:
        score += mean_reversion_weight * mean_reversion[1]
    elif mean_reversion[0] is SignalDirection.SHORT:
        score -= mean_reversion_weight * mean_reversion[1]

    if momentum[0] is SignalDirection.LONG:
        score += momentum_weight * momentum[1]
    elif momentum[0] is SignalDirection.SHORT:
        score -= momentum_weight * momentum[1]

    if abs(score) < 0.05:
        return SignalDirection.FLAT, 0.0

    direction = SignalDirection.LONG if score > 0 else SignalDirection.SHORT
    return direction, min(1.0, abs(score))
