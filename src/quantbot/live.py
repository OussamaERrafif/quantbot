"""Live market data service shared by the web dashboard and the terminal.

Pulls real-world data:
- Quotes / intraday bars  -> yfinance (batched downloads, no API key needed)
- News                    -> Marketaux when MARKETAUX_API_KEY is set, else yfinance news
- Executions              -> Alpaca order history when keys are set, else local DB orders
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any
from zoneinfo import ZoneInfo

import pandas as pd

from .settings import Settings

logger = logging.getLogger("quantbot.live")

NY_TZ = ZoneInfo("America/New_York")


def _to_float(value: Any) -> float | None:
    try:
        result = float(value)
    except (TypeError, ValueError):
        return None
    return None if pd.isna(result) else result


@dataclass(slots=True)
class LiveDataService:
    settings: Settings
    repository: Any | None = None

    # ------------------------------------------------------------------ market clock

    def market_status(self) -> dict[str, Any]:
        now = datetime.now(NY_TZ)
        open_t = now.replace(hour=9, minute=30, second=0, microsecond=0)
        close_t = now.replace(hour=16, minute=0, second=0, microsecond=0)
        pre_t = now.replace(hour=4, minute=0, second=0, microsecond=0)
        post_t = now.replace(hour=20, minute=0, second=0, microsecond=0)

        if now.weekday() >= 5:
            status = "closed"
        elif open_t <= now < close_t:
            status = "open"
        elif pre_t <= now < open_t:
            status = "pre-market"
        elif close_t <= now < post_t:
            status = "after-hours"
        else:
            status = "closed"

        return {
            "status": status,
            "exchange": "NYSE/Nasdaq",
            "ny_time": now.strftime("%Y-%m-%d %H:%M:%S"),
            "utc_time": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S"),
        }

    # ------------------------------------------------------------------ quotes

    def get_quotes(self, symbols: list[str]) -> list[dict[str, Any]]:
        """Batched real-time-ish quotes with intraday sparkline data."""
        import yfinance as yf

        symbols = [s.upper() for s in symbols if s.strip()]
        if not symbols:
            return []

        daily = self._download(yf, symbols, period="10d", interval="1d")
        intra = self._download(yf, symbols, period="1d", interval="5m", prepost=True)

        quotes: list[dict[str, Any]] = []
        for symbol in symbols:
            try:
                quotes.append(self._build_quote(symbol, daily, intra))
            except Exception as exc:  # one bad ticker must not kill the board
                logger.warning("quote failed for %s: %s", symbol, exc)
                quotes.append({"symbol": symbol, "error": str(exc)})
        return quotes

    @staticmethod
    def _download(yf: Any, symbols: list[str], **kwargs: Any) -> pd.DataFrame:
        frame = yf.download(
            symbols,
            group_by="ticker",
            progress=False,
            auto_adjust=False,
            threads=True,
            **kwargs,
        )
        if frame is None:
            return pd.DataFrame()
        frame = pd.DataFrame(frame)
        # Single symbol downloads come back with flat columns
        if not isinstance(frame.columns, pd.MultiIndex) and len(symbols) == 1:
            frame.columns = pd.MultiIndex.from_product([[symbols[0]], frame.columns])
        return frame

    def _build_quote(self, symbol: str, daily: pd.DataFrame, intra: pd.DataFrame) -> dict[str, Any]:
        day = self._symbol_frame(daily, symbol)
        live = self._symbol_frame(intra, symbol)

        day_closes = day["Close"].dropna() if "Close" in day else pd.Series(dtype=float)
        if day_closes.empty:
            raise RuntimeError("no price data")

        last_session = day.dropna(subset=["Close"]).iloc[-1]
        spark = live["Close"].dropna() if "Close" in live else pd.Series(dtype=float)

        last = _to_float(spark.iloc[-1]) if not spark.empty else _to_float(day_closes.iloc[-1])
        prev_close = _to_float(day_closes.iloc[-2]) if len(day_closes) >= 2 else _to_float(day_closes.iloc[-1])
        change = (last - prev_close) if last is not None and prev_close is not None else None
        change_pct = (change / prev_close * 100.0) if change is not None and prev_close else None

        as_of = spark.index[-1] if not spark.empty else day_closes.index[-1]
        return {
            "symbol": symbol,
            "last": last,
            "prev_close": prev_close,
            "change": change,
            "change_pct": change_pct,
            "open": _to_float(last_session.get("Open")),
            "high": _to_float(last_session.get("High")),
            "low": _to_float(last_session.get("Low")),
            "volume": _to_float(last_session.get("Volume")),
            "spark": [round(v, 4) for v in spark.tolist()][-78:],
            "as_of": str(as_of),
        }

    @staticmethod
    def _symbol_frame(frame: pd.DataFrame, symbol: str) -> pd.DataFrame:
        if frame.empty or symbol not in frame.columns.get_level_values(0):
            return pd.DataFrame()
        return frame[symbol].dropna(how="all")

    def get_intraday(self, symbol: str, period: str = "1d", interval: str = "5m") -> dict[str, Any]:
        """Bars for charting. period/interval follow yfinance conventions."""
        import yfinance as yf

        history = yf.Ticker(symbol.upper()).history(period=period, interval=interval, prepost=False)
        history = pd.DataFrame(history).dropna(subset=["Close"])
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
                items = self._marketaux_news(symbols, limit)
                source = "marketaux"
            except Exception as exc:
                logger.warning("marketaux news failed, falling back to yfinance: %s", exc)
        if not items:
            items = self._yfinance_news(symbols, limit)

        x_posts = self._x_posts(symbols)
        if x_posts:
            source += "+x"
            items = self._sort_news(items + x_posts)[:limit]

        sentiment.annotate_items(items)
        return {
            "source": source,
            "items": items,
            "symbol_sentiment": sentiment.aggregate_by_symbol(items),
        }

    def _marketaux_news(self, symbols: list[str], limit: int) -> list[dict[str, Any]]:
        from .data.adapters import MarketDataAdapters

        adapters = MarketDataAdapters(self.settings)
        frame = adapters.fetch_marketaux_news(",".join(symbols), limit=limit)
        items = [
            {
                "symbol": row.get("symbol"),
                "title": row.get("title"),
                "source": row.get("source"),
                "published_at": row.get("published_at"),
                "sentiment": row.get("sentiment_score"),
                "url": None,
            }
            for _, row in frame.iterrows()
        ]
        return self._sort_news(items)[:limit]

    def _yfinance_news(self, symbols: list[str], limit: int) -> list[dict[str, Any]]:
        import yfinance as yf

        items: list[dict[str, Any]] = []
        seen_titles: set[str] = set()
        for symbol in symbols[:8]:
            try:
                raw_items = yf.Ticker(symbol).news or []
            except Exception as exc:
                logger.warning("yfinance news failed for %s: %s", symbol, exc)
                continue
            for raw in raw_items[:10]:
                item = self._parse_yf_news_item(symbol, raw)
                if item and item["title"] and item["title"] not in seen_titles:
                    seen_titles.add(item["title"])
                    items.append(item)
        return self._sort_news(items)[:limit]

    @staticmethod
    def _parse_yf_news_item(symbol: str, raw: dict[str, Any]) -> dict[str, Any] | None:
        # yfinance changed its news schema around 0.2.50: new payloads nest
        # everything under "content"; old ones are flat with epoch timestamps.
        content = raw.get("content") if isinstance(raw.get("content"), dict) else raw
        title = content.get("title") or raw.get("title")
        if not title:
            return None

        published: str | None = None
        pub_raw = content.get("pubDate") or raw.get("providerPublishTime")
        if isinstance(pub_raw, (int, float)):
            published = datetime.fromtimestamp(pub_raw, tz=timezone.utc).isoformat()
        elif isinstance(pub_raw, str):
            published = pub_raw

        provider = content.get("provider")
        source = provider.get("displayName") if isinstance(provider, dict) else raw.get("publisher")
        canonical = content.get("canonicalUrl")
        url = canonical.get("url") if isinstance(canonical, dict) else raw.get("link")

        return {
            "symbol": symbol,
            "title": title,
            "source": source or "unknown",
            "published_at": published,
            "sentiment": None,
            "url": url,
        }

    @staticmethod
    def _sort_news(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
        return sorted(items, key=lambda item: item.get("published_at") or "", reverse=True)

    def _x_posts(self, symbols: list[str], limit: int = 10) -> list[dict[str, Any]]:
        """Latest $TICKER cashtag posts via the official X API v2 (needs X_BEARER_TOKEN)."""
        if not self.settings.x_bearer_token:
            return []

        import requests

        query = " OR ".join(f"${s}" for s in symbols[:8]) or "$SPY"
        try:
            response = requests.get(
                "https://api.x.com/2/tweets/search/recent",
                headers={"Authorization": f"Bearer {self.settings.x_bearer_token}"},
                params={
                    "query": f"({query}) -is:retweet lang:en",
                    "max_results": max(10, min(limit, 100)),
                    "tweet.fields": "created_at,public_metrics",
                    "expansions": "author_id",
                    "user.fields": "username",
                },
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
        from alpaca_trade_api import REST

        api = REST(
            self.settings.alpaca_api_key,
            self.settings.alpaca_api_secret,
            base_url=self.settings.alpaca_base_url,
        )
        orders = api.list_orders(status="all", limit=limit, nested=False)
        return [
            {
                "id": str(getattr(order, "id", "")),
                "symbol": getattr(order, "symbol", ""),
                "side": getattr(order, "side", ""),
                "quantity": _to_float(getattr(order, "qty", None)),
                "filled_quantity": _to_float(getattr(order, "filled_qty", None)),
                "filled_avg_price": _to_float(getattr(order, "filled_avg_price", None)),
                "order_type": getattr(order, "type", ""),
                "limit_price": _to_float(getattr(order, "limit_price", None)),
                "status": getattr(order, "status", ""),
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
