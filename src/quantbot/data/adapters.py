from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable, cast

import pandas as pd
import requests

from ..settings import Settings


FrameFetcher = Callable[..., Any]


def _parse_alpaca_timeframe(timeframe: str) -> Any:
    """'1Day' / '15Min' / '2Hour' -> alpaca-py TimeFrame."""
    import re

    from alpaca.data.timeframe import TimeFrame, TimeFrameUnit

    match = re.fullmatch(r"(\d*)\s*([A-Za-z]+)", timeframe.strip())
    amount = int(match.group(1) or 1) if match else 1
    unit_text = (match.group(2) if match else "day").lower().rstrip("s")
    units = {
        "min": TimeFrameUnit.Minute,
        "minute": TimeFrameUnit.Minute,
        "hour": TimeFrameUnit.Hour,
        "day": TimeFrameUnit.Day,
        "week": TimeFrameUnit.Week,
        "month": TimeFrameUnit.Month,
    }
    return TimeFrame(amount, units.get(unit_text, TimeFrameUnit.Day))


@dataclass(slots=True)
class MarketDataAdapters:
    settings: Settings

    def fetch_yfinance_history(
        self,
        symbol: str,
        period: str = "1y",
        interval: str = "1d",
        downloader: FrameFetcher | None = None,
    ) -> pd.DataFrame:
        fetcher = downloader
        kwargs: dict[str, Any] = {"period": period, "interval": interval, "progress": False}
        if fetcher is None:
            import yfinance as yf

            fetcher = yf.download
            # silence the auto_adjust default-change notice yfinance prints to stdout
            kwargs["auto_adjust"] = False

        frame = fetcher(symbol, **kwargs)
        if isinstance(frame, pd.Series):
            frame = frame.to_frame().T
        return pd.DataFrame(frame).sort_index()

    def fetch_alpaca_history(
        self,
        symbol: str,
        limit: int = 100,
        timeframe: str = "1Day",
        client: Any | None = None,
    ) -> pd.DataFrame:
        # Injected clients (tests) implement get_stock_bars(symbol, timeframe, limit)
        # without needing the alpaca-py types; the real path builds a typed request.
        if client is not None:
            bars = client.get_stock_bars(symbol=symbol, timeframe=timeframe, limit=limit)
            return pd.DataFrame(getattr(bars, "df", bars)).sort_index()

        from alpaca.data.historical import StockHistoricalDataClient
        from alpaca.data.requests import StockBarsRequest

        if not self.settings.alpaca_api_key or not self.settings.alpaca_api_secret:
            raise ValueError("Alpaca credentials are required for live history fetches")

        data_client = StockHistoricalDataClient(
            self.settings.alpaca_api_key, self.settings.alpaca_api_secret
        )
        request = StockBarsRequest(
            symbol_or_symbols=symbol,
            timeframe=_parse_alpaca_timeframe(timeframe),
            limit=limit,
        )
        bars = cast(Any, data_client.get_stock_bars(request))
        return pd.DataFrame(bars.df).sort_index()

    def parse_marketaux_news(self, payload: dict[str, Any]) -> pd.DataFrame:
        articles = payload.get("data", [])
        rows: list[dict[str, Any]] = []

        for article in articles:
            rows.append(
                {
                    "symbol": article.get("symbols", [None])[0],
                    "title": article.get("title", ""),
                    "sentiment_score": float(article.get("sentiment_score", 0.0) or 0.0),
                    "published_at": article.get("published_at"),
                    "source": article.get("source", {}).get("name", "marketaux"),
                }
            )

        return pd.DataFrame(rows)

    def fetch_marketaux_news(
        self,
        symbol: str,
        limit: int = 10,
        api_key: str | None = None,
        session: requests.Session | None = None,
    ) -> pd.DataFrame:
        token = api_key or self.settings.marketaux_api_key
        if not token:
            raise ValueError("Marketaux API key is required for live news fetches")

        http = session or requests.Session()
        params: dict[str, str | int] = {
            "symbols": symbol,
            "filter_entities": "true",
            "language": "en",
            "limit": limit,
            "api_token": token,
        }
        response = http.get(
            "https://api.marketaux.com/v1/news/all",
            params=params,
            timeout=30,
        )
        response.raise_for_status()
        return self.parse_marketaux_news(response.json())

    def parse_fred_series(self, payload: dict[str, Any], series_name: str) -> pd.DataFrame:
        observations = payload.get("observations", [])
        rows = [
            {
                "series": series_name,
                "date": observation.get("date"),
                "value": pd.to_numeric(observation.get("value"), errors="coerce"),
            }
            for observation in observations
        ]
        return pd.DataFrame(rows)

    def fetch_fred_series(
        self,
        series_name: str,
        api_key: str | None = None,
        session: requests.Session | None = None,
        observation_start: str | None = None,
    ) -> pd.DataFrame:
        token = api_key or self.settings.fred_api_key
        if not token:
            raise ValueError("FRED API key is required for live macro fetches")

        http = session or requests.Session()
        params: dict[str, Any] = {"series_id": series_name, "api_key": token, "file_type": "json"}
        if observation_start:
            params["observation_start"] = observation_start

        response = http.get("https://api.stlouisfed.org/fred/series/observations", params=params, timeout=30)
        response.raise_for_status()
        return self.parse_fred_series(response.json(), series_name)
