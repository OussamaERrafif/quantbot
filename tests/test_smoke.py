import numpy as np
import pandas as pd

from quantbot.app import QuantBotApp
from quantbot.cli import build_parser, run_universe_with_histories, run_with_history
from quantbot.backtest.engine import BacktestEngine
from quantbot.db.repository import QuantBotRepository
from quantbot.models import MarketBar
from quantbot.data.adapters import MarketDataAdapters
from quantbot.models import PortfolioState, Signal, SignalDirection
from quantbot.portfolio.allocator import PortfolioAllocator
from quantbot.rendering import render_terminal_describe, render_terminal_run
from quantbot.state.store import QuantBotStateStore
from quantbot.risk.engine import RiskEngine
from quantbot.strategies.signals import (
    cross_sectional_momentum,
    cross_sectional_weights,
    ensemble_series,
    ensemble_snapshot,
    mean_reversion_signal,
    momentum_snapshot,
    pairs_snapshot,
    regime_weights,
    trend_efficiency,
    tsmom_signal_series,
)
from datetime import datetime, timezone


def test_app_description() -> None:
    app = QuantBotApp()
    description = app.describe()

    assert description["paper_trading"] is True
    assert "mean_reversion" in description["strategies"]
    assert "yfinance" in description["data_sources"]
    assert description["execution_venue"] == "alpaca-paper"
    assert description["portfolio_allocator"] == "PortfolioAllocator"
    assert description["state_store"] == "QuantBotStateStore"


def test_terminal_templates_render() -> None:
    app = QuantBotApp()
    describe_text = render_terminal_describe(app.describe())
    run_text = render_terminal_run(
        {
            "symbol": "SPY",
            "signal": {"direction": "long", "confidence": 0.75, "price": 100.25, "metadata": {}},
            "signal_id": 1,
            "order_id": 2,
            "bar_id": 3,
            "backtest": {"total_return": 0.1, "max_drawdown": -0.05, "sharpe": 1.2},
        }
    )

    assert "QuantBot System Report" in describe_text
    assert "SPY" in run_text
    assert "Total Return" in run_text


def test_mean_reversion_signal_reacts_to_extreme_move() -> None:
    prices = pd.Series([100, 101, 102, 101, 100, 99, 97, 95, 93, 90, 88, 86, 84, 82, 80, 78, 76, 74, 72, 70])

    assert mean_reversion_signal(prices, window=5, threshold=1.0) == SignalDirection.LONG


def test_momentum_and_ensemble_signals_work() -> None:
    returns = pd.Series([0.0, 0.01, 0.02, 0.03, 0.02, 0.01, 0.04])
    momentum = momentum_snapshot(returns, lookback=3)
    combined = ensemble_snapshot((SignalDirection.SHORT, 0.3), momentum)

    assert momentum[0] == SignalDirection.LONG
    assert combined[0] == SignalDirection.LONG


def test_risk_and_backtest_workflow() -> None:
    app = QuantBotApp()
    risk_engine = RiskEngine(app.settings)
    allocator = PortfolioAllocator(risk_engine)
    portfolio = PortfolioState(cash=10_000, equity=9_200, exposure=1.0, drawdown=0.08)

    assert risk_engine.should_halt(portfolio) is False
    assert risk_engine.position_fraction(confidence=0.8, realized_volatility=0.2) <= app.settings.max_position_size
    assert allocator.target_quantity(
        Signal(symbol="SPY", direction=SignalDirection.LONG, confidence=0.8, price=100.0),
        price=100.0,
        realized_volatility=0.2,
        equity=10_000,
    ) > 0

    backtest_engine = BacktestEngine(app.settings)
    prices = pd.Series([100.0, 101.0, 102.0, 104.0, 103.0], index=pd.RangeIndex(5))
    signals = pd.Series([0.0, 1.0, 1.0, 1.0, 0.0], index=pd.RangeIndex(5))

    results = backtest_engine.run(prices, signals)

    assert "equity_curve" in results
    assert results["total_return"] != 0.0


def test_order_router_builds_limit_order() -> None:
    app = QuantBotApp()
    signal = Signal(symbol="SPY", direction=SignalDirection.LONG, confidence=0.8, price=100.5)

    order = app.order_router.build_order(signal, quantity=2)

    assert order.symbol == "SPY"
    assert order.limit_price == 100.5


def test_market_data_adapters_parse_news_and_history() -> None:
    adapters = MarketDataAdapters(QuantBotApp().settings)

    def fake_downloader(symbol: str, period: str, interval: str, progress: bool) -> pd.DataFrame:
        return pd.DataFrame({
            "Open": [100.0, 101.0],
            "Close": [101.0, 102.0],
        }, index=pd.RangeIndex(2, name=symbol))

    history = adapters.fetch_yfinance_history("SPY", downloader=fake_downloader)
    news = adapters.parse_marketaux_news(
        {
            "data": [
                {
                    "symbols": ["SPY"],
                    "title": "Markets rally on macro data",
                    "sentiment_score": 0.72,
                    "published_at": "2026-06-11T00:00:00Z",
                    "source": {"name": "Marketaux"},
                }
            ]
        }
    )

    assert list(history.columns) == ["Open", "Close"]
    assert news.iloc[0]["symbol"] == "SPY"
    assert news.iloc[0]["sentiment_score"] == 0.72


def test_market_data_adapters_live_parsers_use_injected_clients() -> None:
    adapters = MarketDataAdapters(QuantBotApp().settings)

    class FakeBars:
        def __init__(self) -> None:
            self.df = pd.DataFrame({"close": [100.0, 101.0]}, index=pd.RangeIndex(2))

    class FakeAlpacaClient:
        def get_stock_bars(self, symbol: str, timeframe: str, limit: int) -> FakeBars:
            return FakeBars()

    class FakeResponse:
        def __init__(self, payload: dict[str, object]) -> None:
            self._payload = payload

        def raise_for_status(self) -> None:
            return None

        def json(self) -> dict[str, object]:
            return self._payload

    class FakeSession:
        def get(self, url: str, params: dict[str, object], timeout: int) -> FakeResponse:
            if "marketaux" in url:
                return FakeResponse(
                    {
                        "data": [
                            {
                                "symbols": ["QQQ"],
                                "title": "Stocks climb",
                                "sentiment_score": 0.5,
                                "published_at": "2026-06-11T00:00:00Z",
                                "source": {"name": "Marketaux"},
                            }
                        ]
                    }
                )

            return FakeResponse(
                {
                    "observations": [
                        {"date": "2026-06-10", "value": "2.5"},
                        {"date": "2026-06-11", "value": "2.6"},
                    ]
                }
            )

    alpaca_history = adapters.fetch_alpaca_history("SPY", client=FakeAlpacaClient())
    marketaux_news = adapters.fetch_marketaux_news("QQQ", api_key="test", session=FakeSession())
    fred_series = adapters.fetch_fred_series("CPIAUCSL", api_key="test", session=FakeSession())

    assert alpaca_history.iloc[0]["close"] == 100.0
    assert marketaux_news.iloc[0]["symbol"] == "QQQ"
    assert fred_series.iloc[0]["series"] == "CPIAUCSL"


def test_repository_round_trip(tmp_path) -> None:
    repository = QuantBotRepository(f"sqlite:///{tmp_path.as_posix()}/quantbot.db")
    repository.create_schema()

    signal_id = repository.save_signal(
        Signal(symbol="QQQ", direction=SignalDirection.LONG, confidence=0.9, price=500.0, metadata={"source": "test"})
    )
    order_id = repository.save_order(
        QuantBotApp().order_router.build_order(
            Signal(symbol="QQQ", direction=SignalDirection.LONG, confidence=0.9, price=500.0),
            quantity=1.0,
        )
    )
    bar_id = repository.save_market_bar(
        MarketBar(
            symbol="QQQ",
            timestamp=datetime(2026, 6, 11, tzinfo=timezone.utc),
            open=499.0,
            high=505.0,
            low=498.0,
            close=503.0,
            volume=1_000_000,
        )
    )

    signals = repository.list_signals()

    assert signal_id > 0
    assert order_id > 0
    assert bar_id > 0
    assert signals[0]["symbol"] == "QQQ"
    assert signals[0]["metadata"] == {"source": "test"}


def test_state_store_round_trip_and_fallback() -> None:
    store = QuantBotStateStore(None)
    state = PortfolioState(cash=1000.0, equity=980.0, exposure=0.25, drawdown=0.02)

    store.save_portfolio_state(state)
    loaded = store.load_portfolio_state()

    assert loaded is not None
    assert loaded.equity == 980.0
    assert store.get("missing") is None


def test_cli_workflow_runs_offline() -> None:
    history = pd.DataFrame(
        {
            "Open": [100.0, 101.0, 102.0, 101.0, 99.0, 96.0, 94.0, 92.0],
            "High": [101.0, 102.0, 103.0, 102.0, 100.0, 97.0, 95.0, 93.0],
            "Low": [99.0, 100.0, 101.0, 100.0, 98.0, 95.0, 93.0, 91.0],
            "Close": [100.0, 101.0, 100.5, 99.0, 97.0, 95.0, 93.0, 90.0],
            "Volume": [1000, 1100, 1200, 1300, 1400, 1500, 1600, 1700],
        },
        index=pd.date_range("2026-06-01", periods=8, freq="D", tz="UTC"),
    )

    result = run_with_history("SPY", history, persist=False)

    assert result["symbol"] == "SPY"
    assert result["direction"] in {"long", "short"}
    assert result["confidence"] > 0.0
    assert result["backtest"]["sharpe"] != 0.0


def test_tsmom_series_is_bounded_and_causal() -> None:
    rng = np.random.default_rng(7)
    prices = pd.Series(100.0 * np.exp(np.cumsum(rng.normal(0.0005, 0.01, 300))))

    full = tsmom_signal_series(prices, lookback=60, fast_span=10, slow_span=30)
    truncated = tsmom_signal_series(prices.iloc[:250], lookback=60, fast_span=10, slow_span=30)

    assert float(full.abs().max()) <= 1.0
    pd.testing.assert_series_equal(full.iloc[:250], truncated)


def test_cross_sectional_momentum_ranks_winners_and_losers() -> None:
    index = pd.RangeIndex(120)
    prices = pd.DataFrame(
        {
            "UP": np.linspace(100.0, 200.0, 120),
            "MID": 100.0 + np.sin(np.linspace(0.0, 10.0, 120)),
            "DOWN": np.linspace(100.0, 50.0, 120),
        },
        index=index,
    )

    signals = cross_sectional_momentum(prices, lookback=60, long_quantile=0.7, short_quantile=0.34)

    assert signals["UP"][0] == SignalDirection.LONG
    assert signals["DOWN"][0] == SignalDirection.SHORT
    assert signals["MID"][0] == SignalDirection.FLAT


def test_pairs_snapshot_trades_cointegrated_divergence() -> None:
    rng = np.random.default_rng(42)
    base = np.cumsum(rng.normal(0.0, 1.0, 250)) + 100.0
    asset_a = pd.Series(base + rng.normal(0.0, 0.5, 250))
    asset_b = pd.Series(base + rng.normal(0.0, 0.5, 250))
    asset_a.iloc[-1] += 10.0

    position_a, position_b = pairs_snapshot(asset_a, asset_b, zscore_entry=2.0)

    assert (position_a, position_b) == (-1.0, 1.0)


def test_regime_scalar_and_kill_switches() -> None:
    app = QuantBotApp()
    risk_engine = RiskEngine(app.settings)

    assert risk_engine.regime_scalar(0.5) == 1.0
    assert risk_engine.regime_scalar(0.99) == 0.0
    assert 0.0 < risk_engine.regime_scalar(0.85) < 1.0

    healthy = PortfolioState(cash=10_000, equity=10_000, exposure=0.5, drawdown=0.02)
    assert risk_engine.should_halt(healthy) is False
    assert risk_engine.should_halt(healthy, daily_pnl_pct=-0.03) is True

    drawn_down = PortfolioState(cash=10_000, equity=9_000, exposure=0.5, drawdown=0.12)
    assert risk_engine.should_halt(drawn_down) is True


def test_position_fraction_uses_volatility_targeting() -> None:
    app = QuantBotApp()
    risk_engine = RiskEngine(app.settings)

    low_vol = risk_engine.position_fraction(confidence=0.5, realized_volatility=0.40)
    high_vol = risk_engine.position_fraction(confidence=0.5, realized_volatility=0.80)

    assert high_vol < low_vol
    assert low_vol <= app.settings.max_position_size


def test_walk_forward_validation_reports_folds() -> None:
    app = QuantBotApp()
    engine = BacktestEngine(app.settings)
    rng = np.random.default_rng(11)
    prices = pd.Series(100.0 * np.exp(np.cumsum(rng.normal(0.0004, 0.01, 250))))
    signals = ensemble_series(prices)

    report = engine.walk_forward(prices, signals, n_splits=5, min_fold_size=40)

    assert len(report["folds"]) == 5
    assert isinstance(report["mean_sharpe"], float)
    assert isinstance(report["passed"], bool)


def test_workflow_handles_flat_history_without_nan() -> None:
    history = pd.DataFrame(
        {
            "Open": [100.0] * 6,
            "High": [100.0] * 6,
            "Low": [100.0] * 6,
            "Close": [100.0] * 6,
            "Volume": [0.0] * 6,
        },
        index=pd.date_range("2026-06-01", periods=6, freq="D", tz="UTC"),
    )

    result = run_with_history("FLAT", history, persist=False)

    assert result["direction"] == "flat"
    assert result["confidence"] == 0.0
    assert result["order_id"] is None


def test_trend_efficiency_separates_trend_from_chop() -> None:
    trending = pd.Series(np.linspace(100.0, 150.0, 100))
    choppy = pd.Series(100.0 + np.sin(np.linspace(0.0, 40.0, 100)))

    assert float(trend_efficiency(trending, window=20).iloc[-1]) > 0.8
    assert float(trend_efficiency(choppy, window=20).iloc[-1]) < 0.4


def test_regime_weights_shift_with_efficiency() -> None:
    mr_trending, mom_trending = regime_weights(1.0)
    mr_choppy, mom_choppy = regime_weights(0.0)

    assert mom_trending > mom_choppy
    assert mr_choppy > mr_trending
    assert abs(mr_trending + mom_trending - 1.0) < 1e-9


def test_backtest_charges_costs_on_position_flips() -> None:
    app = QuantBotApp()
    engine = BacktestEngine(app.settings)
    prices = pd.Series(np.full(50, 100.0))
    flips = pd.Series([1.0, -1.0] * 25)

    with_costs = engine.run(prices, flips, fee_bps=5.0, slippage_bps=10.0)
    without_costs = engine.run(prices, flips, fee_bps=0.0, slippage_bps=0.0)

    # Flat prices: any loss must come purely from trading costs
    assert with_costs["total_return"] < 0.0
    assert without_costs["total_return"] == 0.0
    assert with_costs["cost_drag"] > 0.0
    assert with_costs["annual_turnover"] > 0.0


def test_strategy_stop_scalar_pauses_degraded_strategy() -> None:
    app = QuantBotApp()
    risk_engine = RiskEngine(app.settings)

    assert risk_engine.strategy_stop_scalar(None) == 1.0
    assert risk_engine.strategy_stop_scalar(1.2) == 1.0
    assert risk_engine.strategy_stop_scalar(0.3) == 0.0


def _make_universe_histories(n: int = 252) -> dict[str, pd.DataFrame]:
    rng = np.random.default_rng(21)
    index = pd.date_range("2025-06-01", periods=n, freq="B", tz="UTC")
    drifts = {"WIN": 0.0020, "UP": 0.0010, "MID": 0.0001, "DN": -0.0010, "LOSE": -0.0020}

    histories = {}
    for symbol, drift in drifts.items():
        close = 100.0 * np.exp(np.cumsum(rng.normal(drift, 0.004, n)))
        histories[symbol] = pd.DataFrame(
            {
                "Open": close,
                "High": close * 1.003,
                "Low": close * 0.997,
                "Close": close,
                "Volume": np.full(n, 1_000_000.0),
            },
            index=index,
        )
    return histories


def test_cross_sectional_weights_are_market_neutral_and_rebalanced() -> None:
    histories = _make_universe_histories()
    closes = pd.DataFrame({symbol: history["Close"] for symbol, history in histories.items()})

    weights = cross_sectional_weights(closes, lookback=60, rebalance_every=21)
    active = weights[weights.abs().sum(axis=1) > 0]

    assert len(active) > 0
    assert (active.sum(axis=1).abs() < 1e-9).all()
    assert (active.abs().sum(axis=1) <= 1.0 + 1e-9).all()
    changes = weights.diff().abs().sum(axis=1)
    assert (changes.iloc[1:] > 0).sum() <= len(weights) // 21 + 1


def test_cross_sectional_backtest_profits_on_persistent_spread() -> None:
    app = QuantBotApp()
    engine = BacktestEngine(app.settings)
    histories = _make_universe_histories()
    closes = pd.DataFrame({symbol: history["Close"] for symbol, history in histories.items()})

    weights = cross_sectional_weights(closes, lookback=60, rebalance_every=21)
    result = engine.run_cross_sectional(closes, weights)

    assert result["total_return"] > 0.0
    assert result["sharpe"] > 1.0
    assert result["annual_turnover"] > 0.0


def test_run_universe_ranks_and_allocates_offline() -> None:
    histories = _make_universe_histories()

    result = run_universe_with_histories(histories, persist=False)
    positions = result["positions"]

    assert positions["WIN"]["direction"] == "long"
    assert positions["LOSE"]["direction"] == "short"
    assert positions["MID"]["direction"] == "flat"
    assert positions["WIN"]["quantity"] > 0.0

    gross = sum(p["fraction"] for p in positions.values())
    assert gross <= 1.0 + 1e-9
    app = QuantBotApp()
    for position in positions.values():
        assert position["fraction"] <= app.settings.max_position_size + 1e-9

    assert result["backtest"]["sharpe"] != 0.0
    assert result["metadata"]["regime_scalar"] >= 0.0


def test_portfolio_caps_enforce_sector_net_and_gross_limits() -> None:
    from quantbot.settings import Settings

    settings = Settings(
        MAX_SECTOR_EXPOSURE=0.15,
        MAX_NET_EXPOSURE=0.05,
        MAX_GROSS_EXPOSURE=0.25,
    )
    allocator = PortfolioAllocator(RiskEngine(settings))

    fractions = {"AAA": 0.10, "BBB": 0.10, "CCC": 0.10}
    directions = {
        "AAA": SignalDirection.LONG,
        "BBB": SignalDirection.LONG,
        "CCC": SignalDirection.SHORT,
    }
    sectors = {"AAA": "tech", "BBB": "tech", "CCC": "energy"}

    capped = allocator.apply_portfolio_caps(fractions, directions, sectors=sectors)

    tech_total = capped["AAA"] + capped["BBB"]
    net = capped["AAA"] + capped["BBB"] - capped["CCC"]
    gross = sum(capped.values())

    assert tech_total <= 0.15 + 1e-9
    assert abs(net) <= 0.05 + 1e-9
    assert gross <= 0.25 + 1e-9


def test_data_pipeline_falls_back_when_primary_fails() -> None:
    app = QuantBotApp()
    fallback_frame = pd.DataFrame(
        {"open": [100.0, 101.0], "close": [101.0, 102.0]},
        index=pd.RangeIndex(2),
    )

    def failing_primary(symbol: str) -> pd.DataFrame:
        raise ConnectionError("primary down")

    def working_fallback(symbol: str) -> pd.DataFrame:
        return fallback_frame

    history = app.data_pipeline.fetch_history(
        "SPY",
        fetchers={"yfinance": failing_primary, "alpaca": working_fallback},
    )

    assert list(history.columns) == ["Open", "Close"]
    assert float(history["Close"].iloc[-1]) == 102.0

    try:
        app.data_pipeline.fetch_history(
            "SPY",
            fetchers={"yfinance": failing_primary, "alpaca": failing_primary},
        )
        raised = False
    except RuntimeError:
        raised = True
    assert raised


def test_describe_reports_data_hierarchy_and_cost_model() -> None:
    app = QuantBotApp()
    description = app.describe()

    assert description["data_hierarchy"]["primary"] == "yfinance"
    assert description["data_hierarchy"]["fallback"] == "alpaca"
    assert description["risk_limits"]["max_gross_exposure"] == 1.0
    assert description["risk_limits"]["max_sector_exposure"] == 0.3
    assert "cost_model" in description["backtest_engine"]


def test_run_universe_applies_sector_cap() -> None:
    from quantbot.settings import Settings
    from quantbot.workflow import TradingWorkflow

    histories = _make_universe_histories()
    settings = Settings(MAX_SECTOR_EXPOSURE=0.12)
    app = QuantBotApp(settings)
    result = TradingWorkflow(app).run_universe(
        histories,
        persist=False,
        sectors={"WIN": "tech", "UP": "tech", "MID": "tech", "DN": "energy", "LOSE": "energy"},
    )

    tech_total = sum(
        position.fraction
        for symbol, position in result.positions.items()
        if symbol in {"WIN", "UP", "MID"}
    )
    assert tech_total <= 0.12 + 1e-9
    assert result.metadata["net_exposure"] <= app.settings.max_net_exposure + 1e-9


def test_cli_parser_accepts_universe_command() -> None:
    parser = build_parser()
    args = parser.parse_args(["universe", "SPY", "QQQ", "IWM", "--no-persist"])

    assert args.command == "universe"
    assert args.symbols == ["SPY", "QQQ", "IWM"]
    assert args.persist is False


def test_cli_parser_accepts_run_command() -> None:
    parser = build_parser()
    args = parser.parse_args(["run", "SPY"])

    assert args.command == "run"
    assert args.symbol == "SPY"
    assert args.persist is True


def test_cli_parser_accepts_no_persist_flag() -> None:
    parser = build_parser()
    args = parser.parse_args(["run", "SPY", "--no-persist"])

    assert args.persist is False


def test_cli_parser_accepts_terminal_command() -> None:
    parser = build_parser()
    args = parser.parse_args(["terminal", "describe"])

    assert args.command == "terminal"
    assert args.terminal_command == "describe"


def test_cli_parser_accepts_terminal_live_command() -> None:
    parser = build_parser()
    args = parser.parse_args(["terminal", "live", "SPY", "QQQ", "--interval", "30"])

    assert args.terminal_command == "live"
    assert args.symbols == ["SPY", "QQQ"]
    assert args.interval == 30


def test_cli_parser_accepts_web_command() -> None:
    parser = build_parser()
    args = parser.parse_args(["web", "--port", "9000"])

    assert args.command == "web"
    assert args.port == 9000


def test_live_parses_old_and_new_yfinance_news_schemas() -> None:
    from quantbot.data.providers import YFinanceProvider

    old_item = YFinanceProvider.parse_news_item(
        "SPY",
        {"title": "Old format", "publisher": "Reuters", "providerPublishTime": 1718000000, "link": "http://x"},
    )
    assert old_item is not None
    assert old_item["source"] == "Reuters"
    assert old_item["url"] == "http://x"
    assert old_item["published_at"].startswith("2024-")

    new_item = YFinanceProvider.parse_news_item(
        "SPY",
        {
            "content": {
                "title": "New format",
                "pubDate": "2026-06-11T14:00:00Z",
                "provider": {"displayName": "Bloomberg"},
                "canonicalUrl": {"url": "http://y"},
            }
        },
    )
    assert new_item is not None
    assert new_item["source"] == "Bloomberg"
    assert new_item["url"] == "http://y"
    assert YFinanceProvider.parse_news_item("SPY", {"content": {}}) is None


def test_terminal_sparkline_and_chart_handle_sparse_data() -> None:
    from quantbot.terminal_live import block_chart, sparkline

    assert sparkline([], width=10) == "·" * 10
    spark = sparkline([1.0, 2.0, 3.0, 2.0, 1.0], width=5)
    assert len(spark) == 5
    assert block_chart([1.0], width=10, height=4) == ["  awaiting data..."]
    rows = block_chart([1.0, 5.0, 3.0, 4.0], width=4, height=4)
    assert len(rows) == 4


def test_repository_lists_orders_newest_first(tmp_path) -> None:
    from quantbot.db.repository import QuantBotRepository
    from quantbot.models import OrderIntent, SignalDirection

    repo = QuantBotRepository(f"sqlite:///{tmp_path}/orders.db")
    repo.create_schema()
    repo.save_order(OrderIntent(symbol="SPY", direction=SignalDirection.LONG, quantity=1.0, order_type="limit", limit_price=500.0))
    repo.save_order(OrderIntent(symbol="QQQ", direction=SignalDirection.SHORT, quantity=2.0, order_type="limit", limit_price=400.0))

    orders = repo.list_orders(limit=10)
    assert [o["symbol"] for o in orders] == ["QQQ", "SPY"]
    assert orders[0]["side"] == "short"
    assert orders[0]["created_at"] is not None


def test_terminal_candle_chart_renders_and_degrades() -> None:
    from quantbot.terminal_live import candle_chart

    points = [
        {"t": f"2026-06-11 09:{30 + i:02d}:00-04:00", "o": 100.0 + i, "h": 101.5 + i, "l": 99.5 + i, "c": 101.0 + i, "v": 1000}
        for i in range(10)
    ]
    rendered = candle_chart(points, width=50, height=10)
    assert rendered is not None
    assert rendered.plain.strip() != ""

    assert candle_chart([], width=50, height=10) is None
    assert candle_chart(points[:1], width=50, height=10) is None
    assert candle_chart(points, width=10, height=2) is None
    assert candle_chart([{**p, "o": None} for p in points], width=50, height=10) is None


def test_sentiment_scores_financial_headlines() -> None:
    from quantbot.sentiment import aggregate_by_symbol, label, score_text, sentiment_tilt

    assert score_text("Company beats estimates, shares surge to record") > 0.25
    assert score_text("Stock plunges after SEC fraud probe and layoffs") < -0.25
    assert score_text("") == 0.0
    assert label(0.5) == "bullish" and label(-0.5) == "bearish" and label(0.0) == "neutral"

    items = [
        {"symbol": "SPY", "sentiment": 0.8},
        {"symbol": "SPY", "sentiment": 0.2},
        {"symbol": "QQQ", "sentiment": -0.6},
    ]
    agg = aggregate_by_symbol(items)
    assert agg["SPY"]["score"] == 0.5 and agg["SPY"]["articles"] == 2
    assert agg["QQQ"]["label"] == "bearish"

    assert sentiment_tilt(None) == 1.0
    assert sentiment_tilt(1.0) == 1.2
    assert sentiment_tilt(-1.0) == 0.8


def test_stochastic_snapshot_signals() -> None:
    import pandas as pd

    from quantbot.models import SignalDirection
    from quantbot.strategies.signals import stochastic_snapshot

    # falling to the bottom of the range then turning up -> oversold cross -> long
    closes = pd.Series([100.0 - i for i in range(20)] + [81.0])
    highs = closes + 1.0
    lows = closes - 1.0
    direction, confidence = stochastic_snapshot(highs, lows, closes)
    assert direction is SignalDirection.LONG
    assert confidence > 0.0

    # flat tape -> no signal
    flat = pd.Series([100.0] * 30)
    direction, _ = stochastic_snapshot(flat + 1, flat - 1, flat)
    assert direction is SignalDirection.FLAT


def test_paper_broker_fills_and_pnl(tmp_path) -> None:
    from quantbot.db.repository import QuantBotRepository
    from quantbot.execution.paper import PaperBroker
    from quantbot.models import OrderIntent, SignalDirection
    from quantbot.settings import Settings
    from quantbot.state import QuantBotStateStore

    settings = Settings(STARTING_EQUITY=10_000.0, _env_file=None)
    repo = QuantBotRepository(f"sqlite:///{tmp_path}/paper.db")
    store = QuantBotStateStore(redis_url=None, fallback_path=str(tmp_path / "state.json"))
    broker = PaperBroker(settings, repo, store)

    fill = broker.execute(OrderIntent("SPY", SignalDirection.LONG, 10.0, "market"), market_price=100.0)
    assert fill.price > 100.0  # slippage applied
    assert broker.position_quantity("SPY") == 10.0
    assert broker.portfolio().cash < 9_001.0

    # close half at a higher price -> realized PnL positive
    broker.execute(OrderIntent("SPY", SignalDirection.SHORT, 5.0, "market"), market_price=110.0)
    pos = broker.positions()["SPY"]
    assert pos["quantity"] == 5.0
    assert float(pos["realized_pnl"]) > 0.0

    state = broker.mark_to_market({"SPY": 110.0})
    assert state.equity > 10_000.0  # winning trade lifted equity
    assert 0.0 < state.exposure < 1.0


def test_x_payload_parsing() -> None:
    from quantbot.live import LiveDataService

    payload = {
        "data": [
            {"id": "1", "author_id": "u1", "created_at": "2026-06-11T14:00:00Z",
             "text": "$SPY breaking out to new highs!"},
            {"id": "2", "author_id": "u2", "created_at": "2026-06-11T13:00:00Z",
             "text": "no cashtag here"},
        ],
        "includes": {"users": [{"id": "u1", "username": "trader1"}, {"id": "u2", "username": "x"}]},
    }
    items = LiveDataService.parse_x_payload(payload, ["SPY", "QQQ"])
    assert len(items) == 2
    assert items[0]["symbol"] == "SPY"
    assert items[0]["source"] == "X @trader1"
    assert items[0]["url"].endswith("/status/1")
    assert items[1]["symbol"] is None


def test_live_trader_cycle_with_fakes(tmp_path) -> None:
    import numpy as np
    import pandas as pd

    from quantbot.app import QuantBotApp
    from quantbot.db.repository import QuantBotRepository
    from quantbot.execution.paper import PaperBroker
    from quantbot.settings import Settings
    from quantbot.state import QuantBotStateStore
    from quantbot.trader import LiveTrader

    settings = Settings(STARTING_EQUITY=10_000.0, DATABASE_URL=f"sqlite:///{tmp_path}/t.db", _env_file=None)
    app = QuantBotApp(settings)
    app.state_store = QuantBotStateStore(redis_url=None, fallback_path=str(tmp_path / "state.json"))
    repo = QuantBotRepository(settings.database_url)
    broker = PaperBroker(settings, repo, app.state_store)

    rng = np.random.default_rng(7)
    steps = rng.normal(0.004, 0.01, 300)  # gentle uptrend -> momentum long
    closes = 100.0 * np.exp(np.cumsum(steps))
    history = pd.DataFrame({
        "Open": closes, "High": closes * 1.01, "Low": closes * 0.99,
        "Close": closes, "Volume": 1e6,
    })

    class FakeLive:
        def get_quotes(self, symbols):
            return [{"symbol": s, "last": float(closes[-1])} for s in symbols]

        def get_news(self, symbols, limit=25):
            return {
                "source": "fake",
                "items": [],
                "symbol_sentiment": {"TEST": {"score": 0.5, "label": "bullish", "articles": 3}},
            }

    trader = LiveTrader(
        app, ["TEST"], interval=60,
        history_fetcher=lambda s: history,
        broker=broker,
        live_service=FakeLive(),
    )
    summary = trader.run_cycle()

    decision = summary["decisions"][0]
    assert decision["action"] in ("buy", "hold")
    assert summary["portfolio"]["equity"] > 0
    # docs/08: stochastic is confirmation-only; macro regime gate active (permissive offline)
    assert "confirm-only" in decision["detail"]["stochastic"]
    assert decision["detail"]["macro_regime"] == "permissive"
    assert decision["detail"]["macro_scalar"] == 1.0
    if decision["action"] == "buy":
        assert broker.position_quantity("TEST") > 0.0
        assert repo.list_orders(limit=5)[0]["status"] == "filled"
    # second cycle should converge (no churn on identical data)
    second = trader.run_cycle()
    assert second["decisions"][0]["order_quantity"] == 0.0 or second["decisions"][0]["action"] == "hold"
