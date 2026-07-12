"""Live market data service shared by the web dashboard and the terminal.

Delegates market data to venue providers (`data/providers.py`):
- Quotes / intraday bars  -> venue provider (yfinance for US, no API key needed)
- News                    -> Marketaux when MARKETAUX_API_KEY is set, else the
                             venue provider's headlines (plus X cashtag posts
                             when X_BEARER_TOKEN is set)
- Executions              -> Alpaca order history when keys are set, else local DB orders
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any

import pandas as pd

from .data.providers import MarketauxNewsProvider, MarketDataProvider, YFinanceProvider, sort_news, to_float
from .settings import Settings

logger = logging.getLogger("quantbot.live")

_to_float = to_float


@dataclass(slots=True)
class LiveDataService:
    settings: Settings
    repository: Any | None = None
    provider: MarketDataProvider | None = None

    def market_provider(self) -> MarketDataProvider:
        if self.provider is None:
            self.provider = YFinanceProvider()
        return self.provider

    # ------------------------------------------------------------------ market clock

    def market_status(self, venue: str = "us") -> dict[str, Any]:
        from .markets import venue_status

        status = venue_status(venue)
        if venue == "us":
            # legacy key still consumed by the terminal and dashboard header
            status["ny_time"] = status["local_time"]
        return status

    # ------------------------------------------------------------------ quotes

    def get_quotes(self, symbols: list[str]) -> list[dict[str, Any]]:
        """Batched real-time-ish quotes with intraday sparkline data."""
        return self.market_provider().quotes(symbols)

    def intraday_frame(self, symbol: str, period: str = "1d", interval: str = "5m") -> pd.DataFrame:
        """Raw intraday OHLCV bars (used by the intraday scanner)."""
        return self.market_provider().bars(symbol.upper(), period=period, interval=interval)

    def get_intraday(self, symbol: str, period: str = "1d", interval: str = "5m") -> dict[str, Any]:
        """Bars for charting. period/interval follow yfinance conventions."""
        history = self.market_provider().bars(symbol.upper(), period=period, interval=interval)
        return {
            "symbol": symbol.upper(),
            "period": period,
            "interval": interval,
            "points": [
                {
                    "t": str(index),
                    # Epoch seconds shifted to exchange wall-clock time, because
                    # Lightweight Charts renders timestamps as UTC.
                    "ts": self._chart_epoch(index),
                    "o": _to_float(row.get("Open")),
                    "h": _to_float(row.get("High")),
                    "l": _to_float(row.get("Low")),
                    "c": _to_float(row.get("Close")),
                    "v": _to_float(row.get("Volume")),
                }
                for index, row in history.iterrows()
            ],
        }

    @staticmethod
    def _chart_epoch(index: Any) -> int | None:
        try:
            stamp = pd.Timestamp(index)
            offset = stamp.utcoffset()
            shift = offset.total_seconds() if offset is not None else 0.0
            return int(stamp.timestamp() + shift)
        except (TypeError, ValueError):
            return None

    # ------------------------------------------------------------------ news

    def get_news(self, symbols: list[str], limit: int = 20) -> dict[str, Any]:
        from . import sentiment

        symbols = [s.upper() for s in symbols if s.strip()]
        source = "yfinance"
        items: list[dict[str, Any]] = []

        if self.settings.marketaux_api_key:
            try:
                items = MarketauxNewsProvider(self.settings).news(symbols, limit)
                source = "marketaux"
            except Exception as exc:
                logger.warning("marketaux news failed, falling back to venue provider: %s", exc)
        if not items:
            items = self.market_provider().news(symbols, limit)

        moroccan = self._moroccan_news(symbols, limit)
        if moroccan:
            source += "+ma"
            items = (moroccan + items)[:limit]

        x_posts = self._x_posts(symbols)
        if x_posts:
            source += "+x"
            items = sort_news(items + x_posts)[:limit]

        sentiment.annotate_items(items)
        return {
            "source": source,
            "items": items,
            "symbol_sentiment": sentiment.aggregate_by_symbol(items),
        }

    def _moroccan_news(self, symbols: list[str], limit: int) -> list[dict[str, Any]]:
        """Moroccan press headlines when the request includes BVC tickers."""
        from .data.providers import MoroccanNewsProvider
        from .markets import casablanca

        bvc = {i.symbol for i in casablanca.MOROCCAN_EQUITIES + casablanca.MOROCCAN_INDICES}
        requested = [s for s in symbols if s in bvc]
        if not requested:
            return []
        try:
            return MoroccanNewsProvider(self.settings).news(requested, limit)
        except Exception as exc:
            logger.warning("moroccan news failed: %s", exc)
            return []

    def _x_posts(self, symbols: list[str], limit: int = 10) -> list[dict[str, Any]]:
        """Latest $TICKER cashtag posts via the official X API v2 (needs X_BEARER_TOKEN)."""
        if not self.settings.x_bearer_token:
            return []

        import requests

        query = " OR ".join(f"${s}" for s in symbols[:8]) or "$SPY"
        try:
            params: dict[str, str | int] = {
                "query": f"({query}) -is:retweet lang:en",
                "max_results": max(10, min(limit, 100)),
                "tweet.fields": "created_at,public_metrics",
                "expansions": "author_id",
                "user.fields": "username",
            }
            response = requests.get(
                "https://api.x.com/2/tweets/search/recent",
                headers={"Authorization": f"Bearer {self.settings.x_bearer_token}"},
                params=params,
                timeout=15,
            )
            response.raise_for_status()
            payload = response.json()
        except Exception as exc:
            logger.warning("X posts fetch failed: %s", exc)
            return []
        return self.parse_x_payload(payload, symbols)[:limit]

    @staticmethod
    def parse_x_payload(payload: dict[str, Any], symbols: list[str]) -> list[dict[str, Any]]:
        users = {
            user.get("id"): user.get("username", "?")
            for user in (payload.get("includes") or {}).get("users", [])
        }
        items: list[dict[str, Any]] = []
        for tweet in payload.get("data") or []:
            text = (tweet.get("text") or "").strip()
            if not text:
                continue
            upper = text.upper()
            matched = next((s for s in symbols if f"${s}" in upper), None)
            username = users.get(tweet.get("author_id"), "?")
            items.append(
                {
                    "symbol": matched,
                    "title": text.replace("\n", " ")[:200],
                    "source": f"X @{username}",
                    "published_at": tweet.get("created_at"),
                    "sentiment": None,  # scored by sentiment.annotate_items
                    "url": f"https://x.com/{username}/status/{tweet.get('id')}",
                }
            )
        return items

    # ------------------------------------------------------------------ executions

    def get_executions(self, limit: int = 50) -> dict[str, Any]:
        if self.settings.alpaca_api_key and self.settings.alpaca_api_secret:
            try:
                return {"source": "alpaca", "orders": self._alpaca_orders(limit)}
            except Exception as exc:
                logger.warning("alpaca order fetch failed, falling back to local DB: %s", exc)
        return {"source": "local", "orders": self._local_orders(limit)}

    def _alpaca_orders(self, limit: int) -> list[dict[str, Any]]:
        from alpaca.trading.client import TradingClient
        from alpaca.trading.enums import QueryOrderStatus
        from alpaca.trading.requests import GetOrdersRequest

        paper = self.settings.paper_trading or "paper" in self.settings.alpaca_base_url
        api = TradingClient(self.settings.alpaca_api_key, self.settings.alpaca_api_secret, paper=paper)
        orders = api.get_orders(GetOrdersRequest(status=QueryOrderStatus.ALL, limit=limit, nested=False))

        def _enum_str(value: Any) -> str:
            return str(getattr(value, "value", value) or "")

        return [
            {
                "id": str(getattr(order, "id", "")),
                "symbol": getattr(order, "symbol", ""),
                "side": _enum_str(getattr(order, "side", "")),
                "quantity": _to_float(getattr(order, "qty", None)),
                "filled_quantity": _to_float(getattr(order, "filled_qty", None)),
                "filled_avg_price": _to_float(getattr(order, "filled_avg_price", None)),
                "order_type": _enum_str(getattr(order, "order_type", "")),
                "limit_price": _to_float(getattr(order, "limit_price", None)),
                "status": _enum_str(getattr(order, "status", "")),
                "created_at": str(getattr(order, "submitted_at", "")),
            }
            for order in orders
        ]

    def _local_orders(self, limit: int) -> list[dict[str, Any]]:
        if self.repository is None:
            return []
        try:
            self.repository.create_schema()
            return self.repository.list_orders(limit=limit)
        except Exception as exc:
            logger.warning("local order fetch failed: %s", exc)
            return []
