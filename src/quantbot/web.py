from __future__ import annotations

import logging
import traceback
from pathlib import Path

import pandas as pd
from fastapi import FastAPI, Query
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles

from .app import QuantBotApp
from .intelligence.analytics import portfolio_analytics
from .intelligence.daytrading import day_trade_setup
from .intelligence.insights import InsightEngine
from .intelligence.swing import swing_setup
from .live import LiveDataService
from .markets import casablanca, list_venues, sector_map, venue_status
from .models import SignalDirection
from .workflow import TradingWorkflow

HERE = Path(__file__).resolve().parent
STATIC = HERE / "static"

logger = logging.getLogger("quantbot.web")

app = FastAPI(title="QuantBot Dashboard")
app.mount("/static", StaticFiles(directory=str(STATIC)), name="static")
bot = QuantBotApp()
workflow = TradingWorkflow(bot)
live = LiveDataService(bot.settings, repository=bot.repository)


def _safe_run(symbol: str) -> dict:
    try:
        history = bot.data_pipeline.fetch_history(symbol)
    except Exception as e:
        return {"error": f"fetch_history failed: {e}"}
    try:
        result = workflow.run_symbol(symbol, history, persist=False)
    except Exception as e:
        tb = traceback.format_exc()
        logger.error("run_symbol failed for %s: %s\n%s", symbol, e, tb)
        return {"error": f"run_symbol failed: {e}"}

    return {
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
        "backtest": {
            "total_return": result.backtest.get("total_return"),
            "max_drawdown": result.backtest.get("max_drawdown"),
            "sharpe": result.backtest.get("sharpe"),
            "annual_turnover": result.backtest.get("annual_turnover"),
            "cost_drag": result.backtest.get("cost_drag"),
            "walk_forward": result.backtest.get("walk_forward"),
        },
    }


def _safe_universe(symbols: list[str]) -> dict:
    histories: dict[str, pd.DataFrame] = {}
    for sym in symbols:
        try:
            histories[sym] = bot.data_pipeline.fetch_history(sym)
        except Exception as e:
            return {"error": f"fetch_history({sym}) failed: {e}"}
    try:
        result = workflow.run_universe(histories, persist=False)
    except Exception as e:
        tb = traceback.format_exc()
        logger.error("run_universe failed: %s\n%s", e, tb)
        return {"error": f"run_universe failed: {e}"}

    return {
        "symbols": result.symbols,
        "metadata": result.metadata,
        "positions": {
            symbol: {
                "direction": pos.signal.direction.value,
                "confidence": pos.signal.confidence,
                "price": pos.signal.price,
                "fraction": pos.fraction,
                "quantity": pos.quantity,
                "signal_id": pos.signal_id,
                "order_id": pos.order_id,
            }
            for symbol, pos in result.positions.items()
        },
        "backtest": {
            "total_return": result.backtest.get("total_return"),
            "max_drawdown": result.backtest.get("max_drawdown"),
            "sharpe": result.backtest.get("sharpe"),
            "annual_turnover": result.backtest.get("annual_turnover"),
            "cost_drag": result.backtest.get("cost_drag"),
            "walk_forward": result.backtest.get("walk_forward"),
        },
    }


@app.get("/api/describe")
def api_describe():
    return bot.describe()


@app.get("/api/market-status")
def api_market_status():
    return live.market_status()


@app.get("/api/quotes")
def api_quotes(symbols: str = Query(..., description="Comma-separated symbols")):
    sym_list = [s.strip().upper() for s in symbols.split(",") if s.strip()]
    try:
        return {"quotes": live.get_quotes(sym_list), "status": live.market_status()}
    except Exception as e:
        logger.error("quotes failed: %s\n%s", e, traceback.format_exc())
        return {"error": f"quotes failed: {e}"}


@app.get("/api/intraday/{symbol}")
def api_intraday(symbol: str, period: str = "1d", interval: str = "5m"):
    try:
        return live.get_intraday(symbol, period=period, interval=interval)
    except Exception as e:
        logger.error("intraday failed for %s: %s", symbol, e)
        return {"error": f"intraday failed: {e}"}


@app.get("/api/news")
def api_news(symbols: str = Query(...), limit: int = 20):
    sym_list = [s.strip().upper() for s in symbols.split(",") if s.strip()]
    try:
        return live.get_news(sym_list, limit=limit)
    except Exception as e:
        logger.error("news failed: %s", e)
        return {"error": f"news failed: {e}"}


@app.get("/api/executions")
def api_executions(limit: int = 50):
    try:
        return live.get_executions(limit=limit)
    except Exception as e:
        logger.error("executions failed: %s", e)
        return {"error": f"executions failed: {e}"}


@app.get("/api/positions")
def api_positions():
    try:
        bot.repository.create_schema()
        positions = bot.repository.list_positions()
        symbols = [str(p["symbol"]) for p in positions]
        prices = {
            q["symbol"]: q.get("last")
            for q in (live.get_quotes(symbols) if symbols else [])
            if not q.get("error")
        }
        for p in positions:
            last = prices.get(p["symbol"])
            p["last"] = last
            qty, avg = float(p["quantity"]), float(p["avg_price"])
            p["unrealized_pnl"] = round((float(last) - avg) * qty, 2) if last else None
            p["market_value"] = round(float(last) * qty, 2) if last else None
        state = bot.state_store.load_portfolio_state()
        return {
            "positions": positions,
            "portfolio": {
                "cash": state.cash,
                "equity": state.equity,
                "exposure": state.exposure,
                "drawdown": state.drawdown,
            } if state else None,
            "last_cycle": bot.state_store.get("trader:last_cycle"),
        }
    except Exception as e:
        logger.error("positions failed: %s\n%s", e, traceback.format_exc())
        return {"error": f"positions failed: {e}"}


def _fetch_histories(symbols: list[str]) -> tuple[dict[str, pd.DataFrame], dict[str, str]]:
    histories: dict[str, pd.DataFrame] = {}
    errors: dict[str, str] = {}
    for symbol in symbols:
        try:
            histories[symbol] = bot.data_pipeline.fetch_history(symbol)
        except Exception as exc:
            errors[symbol] = str(exc)
    return histories, errors


@app.get("/api/markets")
def api_markets():
    return {"venues": [venue_status(code) for code in list_venues()]}


@app.get("/api/scanner")
def api_scanner(symbols: str = Query(...), mode: str = "day"):
    sym_list = [s.strip().upper() for s in symbols.split(",") if s.strip()]
    histories, errors = _fetch_histories(sym_list)
    setups = []
    for symbol, history in histories.items():
        try:
            setup = day_trade_setup(symbol, history) if mode == "day" else swing_setup(symbol, history)
            setups.append(setup.to_dict())
        except Exception as exc:
            errors[symbol] = str(exc)
    actionable = [s for s in setups if s["direction"] != SignalDirection.FLAT.value]
    actionable.sort(key=lambda s: -s["score"])
    flat = [s for s in setups if s["direction"] == SignalDirection.FLAT.value]
    return {"mode": mode, "setups": actionable + flat, "errors": errors}


@app.get("/api/insights")
def api_insights(symbols: str = Query(...), news: bool = False, limit: int = 20):
    sym_list = [s.strip().upper() for s in symbols.split(",") if s.strip()]
    histories, errors = _fetch_histories(sym_list)
    sentiments: dict[str, dict] = {}
    if news:
        try:
            sentiments = live.get_news(sym_list, limit=25).get("symbol_sentiment", {})
        except Exception as exc:
            errors["news"] = str(exc)
    engine = InsightEngine()
    return {"insights": engine.scan(histories, sentiments, limit=limit), "errors": errors}


@app.get("/api/heatmap")
def api_heatmap(symbols: str = Query(...)):
    sym_list = [s.strip().upper() for s in symbols.split(",") if s.strip()]
    try:
        quotes = live.get_quotes(sym_list)
    except Exception as exc:
        return {"error": f"heatmap failed: {exc}"}
    sectors = sector_map(sym_list)
    tiles = [
        {
            "symbol": q["symbol"],
            "sector": sectors.get(q["symbol"], "Unclassified"),
            "last": q.get("last"),
            "change_pct": q.get("change_pct"),
            "volume": q.get("volume"),
        }
        for q in quotes
        if not q.get("error")
    ]
    return {"tiles": tiles}


@app.get("/api/analytics")
def api_analytics():
    try:
        bot.repository.create_schema()
        positions = bot.repository.list_positions()
        symbols = [str(p["symbol"]) for p in positions]
        prices = {
            q["symbol"]: float(q["last"])
            for q in (live.get_quotes(symbols) if symbols else [])
            if not q.get("error") and q.get("last")
        }
        state = bot.state_store.load_portfolio_state()
        equity = state.equity if state else bot.settings.starting_equity
        return portfolio_analytics(
            positions,
            prices,
            equity,
            sectors=sector_map(symbols),
            max_position_size=bot.settings.max_position_size,
        )
    except Exception as e:
        logger.error("analytics failed: %s\n%s", e, traceback.format_exc())
        return {"error": f"analytics failed: {e}"}


@app.get("/api/morocco/universe")
def api_morocco_universe():
    return {
        "market": casablanca.describe(),
        "status": venue_status("casablanca"),
        "indices": casablanca.moroccan_indices(),
        "equities": casablanca.moroccan_equities(),
    }


@app.get("/api/morocco/calendar")
def api_morocco_calendar(year: int = 2026):
    return {
        "holidays": casablanca.market_calendar(year),
        "upcoming": casablanca.upcoming_holidays(),
        "status": venue_status("casablanca"),
    }


@app.get("/api/run/{symbol}")
def api_run(symbol: str):
    return _safe_run(symbol.upper())


@app.get("/api/universe")
def api_universe(symbols: str = Query(..., description="Comma-separated symbols")):
    sym_list = [s.strip().upper() for s in symbols.split(",") if s.strip()]
    return _safe_universe(sym_list)


@app.get("/")
def index():
    html_path = STATIC / "index.html"
    if html_path.exists():
        return HTMLResponse(html_path.read_text(encoding="utf-8"))
    return HTMLResponse("<h1>QuantBot Dashboard</h1><p>index.html not found</p>")
