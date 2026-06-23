from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable

import pandas as pd
import requests

from ..settings import Settings


FrameFetcher = Callable[..., Any]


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
        broker = client
        if broker is None:
            from alpaca_trade_api import REST

            if not self.settings.alpaca_api_key or not self.settings.alpaca_api_secret:
                raise ValueError("Alpaca credentials are required for live history fetches")

            broker = REST(
                self.settings.alpaca_api_key,
                self.settings.alpaca_api_secret,
                base_url=self.settings.alpaca_base_url,
            )

        bars = broker.get_bars(symbol, timeframe, limit=limit)
        frame = getattr(bars, "df", bars)
        return pd.DataFrame(frame).sort_index()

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
        response = http.get(
            "https://api.marketaux.com/v1/news/all",
            params={
                "symbols": symbol,
                "filter_entities": True,
                "language": "en",
                "limit": limit,
                "api_token": token,
            },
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