from __future__ import annotations

import asyncio
import logging
import secrets as _secrets
import time
import traceback
from contextlib import asynccontextmanager
from dataclasses import dataclass
from functools import partial
from pathlib import Path
from typing import Any, NoReturn, cast

import pandas as pd
from fastapi import Depends, FastAPI, HTTPException, Query, Request, WebSocket, WebSocketDisconnect, status
from fastapi.responses import HTMLResponse, JSONResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles

from .alerts import KINDS as ALERT_KINDS
from .alerts import AlertCenter, AlertError
from .app import QuantBotApp
from .cache import TTLCache
from .intelligence.analytics import portfolio_analytics
from .intelligence.breadth import correlation_matrix, market_breadth
from .intelligence.daytrading import day_trade_setup
from .intelligence.eventstudy import event_study
from .intelligence.insights import InsightEngine
from .intelligence.intraday import intraday_setup
from .intelligence.metals import metals_snapshot
from .intelligence.swing import swing_setup
from .live import LiveDataService
from .markets import (
    casablanca,
    list_venues,
    macro,
    search_instruments,
    sector_map,
    session_calendar,
    venue_status,
)
from .models import SignalDirection
from .observability import MetricsRegistry, init_sentry
from .security import SESSION_COOKIE, RateLimiter, redact_url, role_satisfies, sign_token, verify_token
from .settings import Settings
from .strategies.regime import RegimeFilter
from .workflow import TradingWorkflow

HERE = Path(__file__).resolve().parent
STATIC = HERE / "static"

logger = logging.getLogger("quantbot.web")

# Paths reachable without a session when auth is enabled
PUBLIC_PATHS = {"/", "/healthz", "/metrics", "/api/login", "/api/logout", "/api/me"}
# Expensive endpoints get a per-IP rate limit regardless of auth
HEAVY_PREFIXES = (
    "/api/run",
    "/api/universe",
    "/api/scanner",
    "/api/insights",
    "/api/eventstudy",
    "/api/breadth",
)


@dataclass(slots=True)
class WebServices:
    settings: Settings
    bot: QuantBotApp
    workflow: TradingWorkflow
    live: LiveDataService
    cache: TTLCache
    metrics: MetricsRegistry


def get_services(request: Request) -> WebServices:
    return request.app.state.services


def get_bot(services: WebServices = Depends(get_services)) -> QuantBotApp:
    return services.bot


def get_live_service(services: WebServices = Depends(get_services)) -> LiveDataService:
    return services.live


def _required_role(path: str, method: str = "GET") -> str | None:
    if path.startswith("/api/run") or path.startswith("/api/universe"):
        return "trader"
    if path.startswith("/api/alerts") and method in ("POST", "DELETE", "PUT", "PATCH"):
        return "trader"
    if path.startswith("/api/"):
        return "viewer"
    return None


def create_app(
    settings: Settings | None = None,
    bot: QuantBotApp | None = None,
    live_service: LiveDataService | None = None,
) -> FastAPI:
    bot = bot or QuantBotApp(settings)
    settings = settings or bot.settings
    workflow = TradingWorkflow(bot)
    live = live_service or LiveDataService(settings, repository=bot.repository)
    cache = TTLCache()
    metrics = MetricsRegistry()
    services = WebServices(
        settings=settings,
        bot=bot,
        workflow=workflow,
        live=live,
        cache=cache,
        metrics=metrics,
    )
    login_limiter = RateLimiter(max_requests=5, window_seconds=60.0)
    heavy_limiter = RateLimiter(max_requests=30, window_seconds=60.0)
    init_sentry(settings.sentry_dsn, environment=settings.environment)

    auth_secret = settings.auth_secret
    if settings.auth_enabled and not auth_secret:
        auth_secret = _secrets.token_hex(32)
        logger.warning("QB_AUTH_SECRET not set; generated an ephemeral secret — sessions reset on restart")
    if settings.auth_enabled and not any(
        (settings.viewer_password, settings.trader_password, settings.admin_password)
    ):
        logger.error("auth is enabled but no QB_*_PASSWORD is configured — every login will fail")

    @asynccontextmanager
    async def _lifespan(_: FastAPI):
        # Bring the schema to head once at startup, never on request hot paths
        try:
            bot.repository.migrate()
        except Exception as exc:
            logger.warning("migration failed at startup (%s); falling back to create_schema", exc)
            try:
                bot.repository.create_schema()
            except Exception as fallback_exc:
                logger.warning("schema creation failed at startup: %s", fallback_exc)
        yield

    app = FastAPI(title="QuantBot Dashboard", lifespan=_lifespan)
    app.state.services = services
    app.mount("/static", StaticFiles(directory=str(STATIC)), name="static")

    # ------------------------------------------------------------- middleware

    @app.middleware("http")
    async def observability(request: Request, call_next):
        started = time.perf_counter()
        response = await call_next(request)
        elapsed = time.perf_counter() - started
        response.headers["X-Response-Time-Ms"] = f"{elapsed * 1000.0:.1f}"
        cache_status = getattr(request.state, "cache_status", None)
        if cache_status:
            response.headers["X-Cache"] = cache_status
            metrics.inc("quantbot_cache_requests_total", {"status": cache_status})

        # Label by route template (e.g. /api/intraday/{symbol}), never raw
        # paths, to keep metric cardinality bounded.
        route = request.scope.get("route")
        path_label = getattr(route, "path", None) or "unmatched"
        labels = {"method": request.method, "path": path_label, "status": str(response.status_code)}
        metrics.inc("quantbot_http_requests_total", labels)
        metrics.observe("quantbot_http_request_duration_seconds", elapsed, {"path": path_label})
        return response

    @app.middleware("http")
    async def guard(request: Request, call_next):
        path = request.url.path
        client_ip = request.client.host if request.client else "unknown"

        if path.startswith(HEAVY_PREFIXES) and not heavy_limiter.allow(f"heavy:{client_ip}"):
            return JSONResponse({"error": "rate limit exceeded, retry shortly"}, status_code=429)

        if settings.auth_enabled and path not in PUBLIC_PATHS and not path.startswith("/static"):
            required = _required_role(path, request.method)
            if required is not None:
                role = verify_token(auth_secret, request.cookies.get(SESSION_COOKIE, ""))
                if role is None:
                    return JSONResponse({"error": "authentication required"}, status_code=401)
                if not role_satisfies(role, required):
                    return JSONResponse(
                        {"error": f"role '{role}' cannot access this endpoint (needs '{required}')"},
                        status_code=403,
                    )
                request.state.role = role
        return await call_next(request)

    # ------------------------------------------------------------- auth

    @app.post("/api/login")
    async def api_login(request: Request):
        client_ip = request.client.host if request.client else "unknown"
        if not login_limiter.allow(f"login:{client_ip}"):
            return JSONResponse({"error": "too many login attempts, retry in a minute"}, status_code=429)
        if not settings.auth_enabled:
            return JSONResponse({"error": "auth is disabled on this server"}, status_code=400)

        try:
            body = await request.json()
        except Exception:
            body = {}
        password = str(body.get("password", ""))
        role = None
        for candidate_role, expected in (
            ("admin", settings.admin_password),
            ("trader", settings.trader_password),
            ("viewer", settings.viewer_password),
        ):
            if expected and _secrets.compare_digest(password, expected):
                role = candidate_role
                break
        if role is None:
            return JSONResponse({"error": "invalid credentials"}, status_code=401)

        ttl = settings.session_ttl_hours * 3600
        response = JSONResponse({"role": role})
        response.set_cookie(
            SESSION_COOKIE,
            sign_token(auth_secret, role, ttl),
            max_age=ttl,
            httponly=True,
            samesite="lax",
            secure=settings.cookie_secure,
        )
        return response

    @app.post("/api/logout")
    def api_logout():
        response = JSONResponse({"ok": True})
        response.delete_cookie(SESSION_COOKIE)
        return response

    @app.get("/api/me")
    def api_me(request: Request):
        if not settings.auth_enabled:
            return {"auth_enabled": False, "role": "admin"}
        role = verify_token(auth_secret, request.cookies.get(SESSION_COOKIE, ""))
        return {"auth_enabled": True, "role": role}

    @app.get("/healthz")
    def healthz():
        return {"status": "ok"}

    @app.get("/metrics")
    def metrics_endpoint():
        return PlainTextResponse(metrics.render(), media_type="text/plain; version=0.0.4")

    # ------------------------------------------------------------- helpers

    def cached(request: Request, key: str, ttl: float, fetch):
        value, hit = cache.get_or_fetch(key, ttl, fetch)
        request.state.cache_status = "hit" if hit else "miss"
        return value

    def bad_request(message: str) -> NoReturn:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=message)

    def upstream_error(message: str) -> NoReturn:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=message)

    def internal_error(message: str) -> NoReturn:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=message)

    def parse_symbols(symbols: str) -> list[str]:
        sym_list = [s.strip().upper() for s in symbols.split(",") if s.strip()]
        if not sym_list:
            bad_request("at least one symbol is required")
        return sym_list

    def cached_quotes(request: Request | None, symbols: list[str]) -> list[dict]:
        ordered = sorted({s.upper() for s in symbols if s.strip()})
        if not ordered:
            return []
        key = "quotes:" + ",".join(ordered)
        value, hit = cache.get_or_fetch(key, settings.quotes_cache_ttl, lambda: live.get_quotes(ordered))
        if request is not None:
            request.state.cache_status = "hit" if hit else "miss"
        return value

    def positions_payload(app_bot: QuantBotApp) -> dict:
        positions = app_bot.repository.list_positions()
        symbols = [str(p["symbol"]) for p in positions]
        prices = {
            q["symbol"]: q.get("last")
            for q in (cached_quotes(None, symbols) if symbols else [])
            if not q.get("error")
        }
        for p in positions:
            last = prices.get(p["symbol"])
            p["last"] = last
            qty = float(cast(Any, p["quantity"]))
            avg = float(cast(Any, p["avg_price"]))
            last_number = cast(Any, last)
            p["unrealized_pnl"] = round((float(last_number) - avg) * qty, 2) if last else None
            p["market_value"] = round(float(last_number) * qty, 2) if last else None
        state = app_bot.state_store.load_portfolio_state()
        return {
            "positions": positions,
            "portfolio": {
                "cash": state.cash,
                "equity": state.equity,
                "exposure": state.exposure,
                "drawdown": state.drawdown,
            } if state else None,
            "last_cycle": app_bot.state_store.get("trader:last_cycle"),
        }

    regime_filter = RegimeFilter(settings)  # app-scoped: macro fetch cache survives requests

    def _fetch_histories(symbols: list[str]) -> tuple[dict[str, pd.DataFrame], dict[str, str]]:
        histories: dict[str, pd.DataFrame] = {}
        errors: dict[str, str] = {}
        for symbol in symbols:
            try:
                histories[symbol], _ = cache.get_or_fetch(
                    f"history:{symbol}",
                    settings.history_cache_ttl,
                    partial(bot.data_pipeline.fetch_history, symbol),
                )
            except Exception as exc:
                errors[symbol] = str(exc)
        return histories, errors

    def _safe_run(symbol: str) -> dict:
        try:
            history = bot.data_pipeline.fetch_history(symbol)
        except Exception as e:
            logger.error("fetch_history failed for %s: %s", symbol, e)
            upstream_error(f"fetch_history failed: {e}")
        try:
            result = workflow.run_symbol(symbol, history, persist=False)
        except Exception as e:
            tb = traceback.format_exc()
            logger.error("run_symbol failed for %s: %s\n%s", symbol, e, tb)
            internal_error(f"run_symbol failed: {e}")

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
                logger.error("fetch_history failed for %s: %s", sym, e)
                upstream_error(f"fetch_history({sym}) failed: {e}")
        try:
            result = workflow.run_universe(histories, persist=False)
        except Exception as e:
            tb = traceback.format_exc()
            logger.error("run_universe failed: %s\n%s", e, tb)
            internal_error(f"run_universe failed: {e}")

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

    # ------------------------------------------------------------- websockets

    @app.websocket("/ws/stream")
    async def ws_stream(websocket: WebSocket, symbols: str = "", interval: float = 12.0):
        if settings.auth_enabled:
            role = verify_token(auth_secret, websocket.cookies.get(SESSION_COOKIE, ""))
            if role is None or not role_satisfies(role, "viewer"):
                await websocket.close(code=1008)
                return

        sym_list = [s.strip().upper() for s in symbols.split(",") if s.strip()]
        if not sym_list:
            sym_list = ["SPY"]
        sym_list = list(dict.fromkeys(sym_list))[:50]
        delay = max(5.0, min(float(interval or 12.0), 60.0))

        await websocket.accept()
        try:
            while True:
                await websocket.send_json(
                    {
                        "type": "snapshot",
                        "ts": time.time(),
                        "symbols": sym_list,
                        "quotes": cached_quotes(None, sym_list),
                        "positions": positions_payload(bot),
                        "markets": [venue_status(code) for code in list_venues()],
                    }
                )
                await asyncio.sleep(delay)
        except WebSocketDisconnect:
            return

    # ------------------------------------------------------------- endpoints

    @app.get("/api/describe")
    def api_describe(app_bot: QuantBotApp = Depends(get_bot)):
        payload = app_bot.describe()
        payload["database_url"] = redact_url(str(payload.get("database_url", "")))
        return payload

    @app.get("/api/market-status")
    def api_market_status(live_data: LiveDataService = Depends(get_live_service)):
        return live_data.market_status()

    @app.get("/api/markets")
    def api_markets():
        return {"venues": [venue_status(code) for code in list_venues()]}

    @app.get("/api/quotes")
    def api_quotes(
        request: Request,
        symbols: str = Query(..., description="Comma-separated symbols"),
        live_data: LiveDataService = Depends(get_live_service),
    ):
        sym_list = parse_symbols(symbols)
        try:
            quotes = cached_quotes(request, sym_list)
            by_symbol = {q["symbol"]: q for q in quotes}
            ordered = [by_symbol[s] for s in dict.fromkeys(sym_list) if s in by_symbol]
            return {"quotes": ordered, "status": live_data.market_status()}
        except Exception as e:
            logger.error("quotes failed: %s\n%s", e, traceback.format_exc())
            upstream_error(f"quotes failed: {e}")

    @app.get("/api/intraday/{symbol}")
    def api_intraday(
        request: Request,
        symbol: str,
        period: str = "1d",
        interval: str = "5m",
        live_data: LiveDataService = Depends(get_live_service),
    ):
        try:
            key = f"bars:{symbol.upper()}:{period}:{interval}"
            return cached(
                request, key, settings.bars_cache_ttl,
                lambda: live_data.get_intraday(symbol, period=period, interval=interval),
            )
        except Exception as e:
            logger.error("intraday failed for %s: %s", symbol, e)
            upstream_error(f"intraday failed: {e}")

    @app.get("/api/news")
    def api_news(
        request: Request,
        symbols: str = Query(...),
        limit: int = 20,
        live_data: LiveDataService = Depends(get_live_service),
    ):
        sym_list = sorted(set(parse_symbols(symbols)))
        try:
            key = f"news:{','.join(sym_list)}:{limit}"
            return cached(
                request,
                key,
                settings.news_cache_ttl,
                lambda: live_data.get_news(sym_list, limit=limit),
            )
        except Exception as e:
            logger.error("news failed: %s", e)
            upstream_error(f"news failed: {e}")

    @app.get("/api/executions")
    def api_executions(limit: int = 50, live_data: LiveDataService = Depends(get_live_service)):
        try:
            return live_data.get_executions(limit=limit)
        except Exception as e:
            logger.error("executions failed: %s", e)
            upstream_error(f"executions failed: {e}")

    @app.get("/api/positions")
    def api_positions(app_bot: QuantBotApp = Depends(get_bot)):
        try:
            return positions_payload(app_bot)
        except Exception as e:
            logger.error("positions failed: %s\n%s", e, traceback.format_exc())
            internal_error(f"positions failed: {e}")

    @app.get("/api/scanner")
    def api_scanner(
        symbols: str = Query(...),
        mode: str = "day",
        interval: str = "5m",
        live_data: LiveDataService = Depends(get_live_service),
    ):
        if mode not in {"day", "swing", "intraday"}:
            bad_request("mode must be 'day', 'swing', or 'intraday'")
        if mode == "intraday" and interval not in {"5m", "15m"}:
            bad_request("interval must be '5m' or '15m'")
        sym_list = parse_symbols(symbols)
        setups = []

        if mode == "intraday":
            errors: dict[str, str] = {}
            for symbol in sym_list:
                try:
                    bars, _ = cache.get_or_fetch(
                        f"ibars:{symbol}:{interval}",
                        settings.bars_cache_ttl,
                        partial(live_data.intraday_frame, symbol, "1d", interval),
                    )
                    setups.append(intraday_setup(symbol, bars, interval=interval))
                except Exception as exc:
                    errors[symbol] = str(exc)
        else:
            histories, errors = _fetch_histories(sym_list)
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

    @app.get("/api/eventstudy")
    def api_eventstudy(symbols: str = Query(...), threshold: float = Query(0.3, ge=0.05, le=1.0)):
        sym_list = parse_symbols(symbols)
        histories, errors = _fetch_histories(sym_list)
        try:
            result = event_study(histories, threshold=threshold)
        except Exception as e:
            logger.error("event study failed: %s\n%s", e, traceback.format_exc())
            internal_error(f"event study failed: {e}")
        result["errors"].update(errors)
        return result

    @app.get("/api/breadth")
    def api_breadth(symbols: str = Query(...), lookback: int = Query(63, ge=10, le=252)):
        sym_list = parse_symbols(symbols)
        histories, errors = _fetch_histories(sym_list)
        try:
            return {
                "symbols": sym_list,
                "correlation": correlation_matrix(histories, lookback=lookback),
                "breadth": market_breadth(histories),
                "errors": errors,
            }
        except Exception as e:
            logger.error("breadth failed: %s\n%s", e, traceback.format_exc())
            internal_error(f"breadth failed: {e}")

    @app.get("/api/insights")
    def api_insights(
        symbols: str = Query(...),
        news: bool = False,
        limit: int = 20,
        live_data: LiveDataService = Depends(get_live_service),
    ):
        sym_list = parse_symbols(symbols)
        histories, errors = _fetch_histories(sym_list)
        sentiments: dict[str, dict] = {}
        if news:
            try:
                sentiments = live_data.get_news(sym_list, limit=25).get("symbol_sentiment", {})
            except Exception as exc:
                errors["news"] = str(exc)
        engine = InsightEngine()
        return {"insights": engine.scan(histories, sentiments, limit=limit), "errors": errors}

    @app.get("/api/heatmap")
    def api_heatmap(request: Request, symbols: str = Query(...)):
        sym_list = parse_symbols(symbols)
        try:
            quotes = cached_quotes(request, sym_list)
        except Exception as exc:
            upstream_error(f"heatmap failed: {exc}")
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
    def api_analytics(app_bot: QuantBotApp = Depends(get_bot)):
        try:
            positions = app_bot.repository.list_positions()
            symbols = [str(p["symbol"]) for p in positions]
            prices = {
                q["symbol"]: float(q["last"])
                for q in (cached_quotes(None, symbols) if symbols else [])
                if not q.get("error") and q.get("last")
            }
            state = app_bot.state_store.load_portfolio_state()
            equity = state.equity if state else settings.starting_equity
            return portfolio_analytics(
                positions,
                prices,
                equity,
                sectors=sector_map(symbols),
                max_position_size=settings.max_position_size,
            )
        except Exception as e:
            logger.error("analytics failed: %s\n%s", e, traceback.format_exc())
            internal_error(f"analytics failed: {e}")

    @app.get("/api/search")
    def api_search(q: str = Query("", max_length=40), limit: int = Query(10, ge=1, le=25)):
        return {"results": search_instruments(q, limit=limit)}

    @app.get("/api/alerts")
    def api_alerts_list(app_bot: QuantBotApp = Depends(get_bot)):
        return {"alerts": AlertCenter(app_bot.state_store).list(), "kinds": ALERT_KINDS}

    @app.post("/api/alerts")
    async def api_alerts_create(request: Request, app_bot: QuantBotApp = Depends(get_bot)):
        try:
            body = await request.json()
        except Exception:
            body = {}
        try:
            rule = AlertCenter(app_bot.state_store).create(
                symbol=body.get("symbol", ""),
                kind=body.get("kind", ""),
                threshold=body.get("threshold"),
                note=body.get("note", ""),
            )
        except AlertError as e:
            raise HTTPException(status_code=400, detail=str(e)) from None
        return {"alert": rule}

    @app.delete("/api/alerts/{alert_id}")
    def api_alerts_delete(alert_id: str, app_bot: QuantBotApp = Depends(get_bot)):
        if not AlertCenter(app_bot.state_store).delete(alert_id):
            raise HTTPException(status_code=404, detail="alert not found")
        return {"deleted": alert_id}

    @app.post("/api/alerts/{alert_id}/rearm")
    def api_alerts_rearm(alert_id: str, app_bot: QuantBotApp = Depends(get_bot)):
        rule = AlertCenter(app_bot.state_store).rearm(alert_id)
        if rule is None:
            raise HTTPException(status_code=404, detail="alert not found")
        return {"alert": rule}

    @app.get("/api/alerts/check")
    def api_alerts_check(request: Request, app_bot: QuantBotApp = Depends(get_bot)):
        center = AlertCenter(app_bot.state_store)
        watched = center.symbols()
        quotes = cached_quotes(request, watched) if watched else []
        triggered = center.evaluate(quotes)
        return {"triggered": triggered, "alerts": center.list()}

    @app.get("/api/metals")
    def api_metals(app_bot: QuantBotApp = Depends(get_bot)):
        def cached_history(symbol: str) -> pd.DataFrame:
            frame, _ = cache.get_or_fetch(
                f"history:{symbol}",
                settings.history_cache_ttl,
                partial(app_bot.data_pipeline.fetch_history, symbol),
            )
            return frame

        state = app_bot.state_store.load_portfolio_state()
        drawdown = state.drawdown if state else 0.0
        try:
            return metals_snapshot(cached_history, regime_filter, drawdown=drawdown)
        except Exception as e:
            logger.error("metals snapshot failed: %s\n%s", e, traceback.format_exc())
            internal_error(f"metals snapshot failed: {e}")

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
            "sessions": session_calendar(year),
            "upcoming": casablanca.upcoming_holidays(),
            "status": venue_status("casablanca"),
        }

    @app.get("/api/morocco/macro")
    def api_morocco_macro():
        return {
            **macro.macro_summary(),
            "upcoming_events": macro.macro_events_upcoming(),
        }

    @app.get("/api/run/{symbol}")
    def api_run(symbol: str):
        return _safe_run(symbol.upper())

    @app.get("/api/universe")
    def api_universe(symbols: str = Query(..., description="Comma-separated symbols")):
        sym_list = parse_symbols(symbols)
        return _safe_universe(sym_list)

    @app.get("/")
    def index():
        html_path = STATIC / "index.html"
        if html_path.exists():
            return HTMLResponse(html_path.read_text(encoding="utf-8"))
        return HTMLResponse("<h1>QuantBot Dashboard</h1><p>index.html not found</p>")

    return app


# Default application (used by `uvicorn quantbot.web:app` and the CLI)
app = create_app()
