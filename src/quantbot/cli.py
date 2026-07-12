from __future__ import annotations

import argparse
import json
import logging
from typing import Any

import pandas as pd

from .app import QuantBotApp
from .rendering import render_terminal_describe, render_terminal_run, render_terminal_universe
from .workflow import TradingWorkflow


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="quantbot")
    subparsers = parser.add_subparsers(dest="command", required=True)

    describe_parser = subparsers.add_parser("describe", help="Show the current foundation state")
    describe_parser.set_defaults(command_handler=_describe_command)

    terminal_parser = subparsers.add_parser("terminal", help="Render a terminal report using Jinja templates")
    terminal_subparsers = terminal_parser.add_subparsers(dest="terminal_command", required=True)

    terminal_describe_parser = terminal_subparsers.add_parser("describe", help="Render the app description in terminal format")
    terminal_describe_parser.set_defaults(command_handler=_terminal_describe_command)

    terminal_run_parser = terminal_subparsers.add_parser("run", help="Render a workflow run in terminal format")
    terminal_run_parser.add_argument("symbol", help="Ticker symbol to process")
    terminal_run_parser.add_argument("--persist", action="store_true", default=True, help="Persist the workflow outputs")
    terminal_run_parser.add_argument("--no-persist", action="store_false", dest="persist", help="Disable persistence for the workflow outputs")
    terminal_run_parser.set_defaults(command_handler=_terminal_run_command)

    terminal_universe_parser = terminal_subparsers.add_parser("universe", help="Render a cross-sectional universe run in terminal format")
    terminal_universe_parser.add_argument("symbols", nargs="+", help="Ticker symbols forming the universe")
    terminal_universe_parser.add_argument("--persist", action="store_true", default=True, help="Persist the workflow outputs")
    terminal_universe_parser.add_argument("--no-persist", action="store_false", dest="persist", help="Disable persistence for the workflow outputs")
    terminal_universe_parser.set_defaults(command_handler=_terminal_universe_command)

    terminal_live_parser = terminal_subparsers.add_parser(
        "live", help="Bloomberg-style live terminal with real quotes, news, and executions"
    )
    terminal_live_parser.add_argument(
        "symbols", nargs="*", default=["SPY", "QQQ", "AAPL", "MSFT", "NVDA", "TSLA"],
        help="Watchlist symbols (default: SPY QQQ AAPL MSFT NVDA TSLA)",
    )
    terminal_live_parser.add_argument(
        "--interval", type=int, default=15, help="Seconds between data refreshes (default 15)"
    )
    terminal_live_parser.set_defaults(command_handler=_terminal_live_command)

    trade_parser = subparsers.add_parser(
        "trade", help="Real-time trading loop: quant + stochastic + sentiment on live data"
    )
    trade_parser.add_argument("symbols", nargs="+", help="Symbols to trade")
    trade_parser.add_argument(
        "--interval", type=int, default=None, help="Seconds between cycles (default TRADE_INTERVAL=60)"
    )
    trade_parser.add_argument(
        "--once", action="store_true", help="Run a single cycle and print the JSON summary"
    )
    trade_parser.set_defaults(command_handler=_trade_command)

    scan_parser = subparsers.add_parser(
        "scan", help="Scan symbols for day/swing setups and ranked insights"
    )
    scan_parser.add_argument("symbols", nargs="+", help="Symbols to scan")
    scan_parser.add_argument(
        "--mode", choices=["day", "swing", "insights"], default="insights",
        help="day = intraday setups, swing = multi-day setups, insights = ranked opportunities (default)",
    )
    scan_parser.set_defaults(command_handler=_scan_command)

    backup_parser = subparsers.add_parser("backup", help="Snapshot the database and state file")
    backup_parser.add_argument("--dest", default="backups", help="Backup directory (default ./backups)")
    backup_parser.add_argument("--keep", type=int, default=14, help="Snapshots to retain per artifact (default 14)")
    backup_parser.set_defaults(command_handler=_backup_command)

    web_parser = subparsers.add_parser("web", help="Start the live web dashboard")
    web_parser.add_argument("--host", default="127.0.0.1", help="Bind host (default 127.0.0.1)")
    web_parser.add_argument("--port", type=int, default=8000, help="Bind port (default 8000)")
    web_parser.set_defaults(command_handler=_web_command)

    run_parser = subparsers.add_parser("run", help="Run one symbol through ingest, signal, backtest, and persistence")
    run_parser.add_argument("symbol", help="Ticker symbol to process")
    run_parser.add_argument("--persist", action="store_true", default=True, help="Persist the workflow outputs")
    run_parser.add_argument("--no-persist", action="store_false", dest="persist", help="Disable persistence for the workflow outputs")
    run_parser.set_defaults(command_handler=_run_command)

    universe_parser = subparsers.add_parser("universe", help="Run cross-sectional momentum across a universe of symbols")
    universe_parser.add_argument("symbols", nargs="+", help="Ticker symbols forming the universe")
    universe_parser.add_argument("--persist", action="store_true", default=True, help="Persist the workflow outputs")
    universe_parser.add_argument("--no-persist", action="store_false", dest="persist", help="Disable persistence for the workflow outputs")
    universe_parser.set_defaults(command_handler=_universe_command)

    return parser


def _describe_command(app: QuantBotApp, args: argparse.Namespace) -> dict[str, Any]:
    return app.describe()


def _terminal_describe_command(app: QuantBotApp, args: argparse.Namespace) -> str:
    return render_terminal_describe(app.describe())


def _terminal_live_command(app: QuantBotApp, args: argparse.Namespace) -> None:
    from .terminal_live import run_live_terminal

    # Stray log lines on stderr would corrupt the full-screen live layout
    logging.getLogger().setLevel(logging.ERROR)
    run_live_terminal(app, args.symbols, interval=args.interval)
    return None


def _trade_command(app: QuantBotApp, args: argparse.Namespace) -> dict[str, Any] | None:
    from .trader import LiveTrader

    trader = LiveTrader(app, args.symbols, interval=args.interval)
    if args.once:
        return trader.run_cycle()
    trader.run_forever()
    return None


def _scan_command(app: QuantBotApp, args: argparse.Namespace) -> dict[str, Any]:
    from .intelligence.daytrading import day_trade_setup
    from .intelligence.insights import InsightEngine
    from .intelligence.swing import swing_setup

    histories = _fetch_universe_histories(app, [s.upper() for s in args.symbols])
    if args.mode == "insights":
        return {"mode": "insights", "insights": InsightEngine().scan(histories)}

    build = day_trade_setup if args.mode == "day" else swing_setup
    setups = [build(symbol, history).to_dict() for symbol, history in histories.items()]
    setups.sort(key=lambda s: -s["score"])
    return {"mode": args.mode, "setups": setups}


def _backup_command(app: QuantBotApp, args: argparse.Namespace) -> dict[str, Any]:
    from .db.backup import create_backup

    return create_backup(app.settings, dest=args.dest, keep=args.keep)


def _web_command(app: QuantBotApp, args: argparse.Namespace) -> None:
    import uvicorn

    print(f"QuantBot dashboard -> http://{args.host}:{args.port}")
    uvicorn.run("quantbot.web:app", host=args.host, port=args.port)
    return None


def _run_command(app: QuantBotApp, args: argparse.Namespace) -> dict[str, Any]:
    history = app.data_pipeline.fetch_history(args.symbol)
    workflow = TradingWorkflow(app)
    result = workflow.run_symbol(args.symbol, history, persist=args.persist)

    return {
        "symbol": result.symbol,
        "signal": {
            "symbol": result.signal.symbol,
            "direction": result.signal.direction.value,
            "confidence": result.signal.confidence,
            "price": result.signal.price,
        },
        "signal_id": result.signal_id,
        "order_id": result.order_id,
        "bar_id": result.bar_id,
        "backtest": {
            "total_return": result.backtest["total_return"],
            "max_drawdown": result.backtest["max_drawdown"],
            "sharpe": result.backtest["sharpe"],
            "annual_turnover": result.backtest.get("annual_turnover"),
            "cost_drag": result.backtest.get("cost_drag"),
            "walk_forward": result.backtest.get("walk_forward"),
        },
    }


def _terminal_run_command(app: QuantBotApp, args: argparse.Namespace) -> str:
    history = app.data_pipeline.fetch_history(args.symbol)
    workflow = TradingWorkflow(app)
    result = workflow.run_symbol(args.symbol, history, persist=args.persist)

    return render_terminal_run(
        {
            "symbol": result.symbol,
            "signal": {
                "direction": result.signal.direction.value,
                "confidence": result.signal.confidence,
                "price": result.signal.price,
                "metadata": result.signal.metadata,
            },
            "signal_id": result.signal_id,
            "order_id": result.order_id,
            "bar_id": result.bar_id,
            "backtest": result.backtest,
        }
    )


def _universe_payload(result: Any) -> dict[str, Any]:
    return {
        "symbols": result.symbols,
        "metadata": result.metadata,
        "positions": {
            symbol: {
                "direction": position.signal.direction.value,
                "confidence": position.signal.confidence,
                "price": position.signal.price,
                "fraction": position.fraction,
                "quantity": position.quantity,
                "signal_id": position.signal_id,
                "order_id": position.order_id,
            }
            for symbol, position in result.positions.items()
        },
        "backtest": {
            "total_return": result.backtest["total_return"],
            "max_drawdown": result.backtest["max_drawdown"],
            "sharpe": result.backtest["sharpe"],
            "annual_turnover": result.backtest["annual_turnover"],
            "cost_drag": result.backtest["cost_drag"],
            "walk_forward": result.backtest.get("walk_forward"),
        },
    }


def _fetch_universe_histories(app: QuantBotApp, symbols: list[str]) -> dict[str, pd.DataFrame]:
    return {symbol: app.data_pipeline.fetch_history(symbol) for symbol in symbols}


def _universe_command(app: QuantBotApp, args: argparse.Namespace) -> dict[str, Any]:
    histories = _fetch_universe_histories(app, args.symbols)
    workflow = TradingWorkflow(app)
    result = workflow.run_universe(histories, persist=args.persist)
    return _universe_payload(result)


def _terminal_universe_command(app: QuantBotApp, args: argparse.Namespace) -> str:
    histories = _fetch_universe_histories(app, args.symbols)
    workflow = TradingWorkflow(app)
    result = workflow.run_universe(histories, persist=args.persist)
    return render_terminal_universe(_universe_payload(result))


def main(argv: list[str] | None = None) -> None:
    # Logs go to stderr so JSON output on stdout stays machine-readable
    from .observability import configure_logging
    from .settings import get_settings

    _settings = get_settings()
    configure_logging(json_logs=_settings.log_json, level=_settings.log_level)
    parser = build_parser()
    args = parser.parse_args(argv)
    app = QuantBotApp()
    handler = getattr(args, "command_handler")
    payload = handler(app, args)
    if payload is None:
        return
    if isinstance(payload, str):
        print(payload)
    else:
        print(json.dumps(payload, indent=2, default=str))


def run_with_history(symbol: str, history: pd.DataFrame, persist: bool = True) -> dict[str, Any]:
    app = QuantBotApp()
    workflow = TradingWorkflow(app)
    result = workflow.run_symbol(symbol, history, persist=persist)
    return {
        "symbol": result.symbol,
        "direction": result.signal.direction.value,
        "confidence": result.signal.confidence,
        "signal_id": result.signal_id,
        "order_id": result.order_id,
        "bar_id": result.bar_id,
        "backtest": result.backtest,
    }


def run_universe_with_histories(histories: dict[str, pd.DataFrame], persist: bool = True, **kwargs: Any) -> dict[str, Any]:
    app = QuantBotApp()
    workflow = TradingWorkflow(app)
    result = workflow.run_universe(histories, persist=persist, **kwargs)
    return _universe_payload(result)