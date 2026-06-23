from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any, Callable

import pandas as pd

from .adapters import MarketDataAdapters
from ..settings import Settings

logger = logging.getLogger("quantbot.data")

HistoryFetcher = Callable[[str], pd.DataFrame]


@dataclass(slots=True)
class DataPipeline:
    settings: Settings

    def adapters(self) -> MarketDataAdapters:
        return MarketDataAdapters(self.settings)

    def sources(self) -> list[str]:
        return ["yfinance", "polygon", "alpaca", "marketaux", "fred"]

    def source_catalog(self) -> dict[str, str]:
        return {
            "yfinance": "Historical market data for research and backtesting",
            "polygon": "Low-latency market data and options coverage",
            "alpaca": "Paper and live execution plus bundled data",
            "marketaux": "Ticker-tagged financial news and sentiment",
            "fred": "Macro regime and factor filters",
        }

    def hierarchy(self) -> dict[str, str]:
        return {
            "primary": self.settings.primary_data_source,
            "fallback": self.settings.fallback_data_source,
        }

    def fetch_history(
        self,
        symbol: str,
        fetchers: dict[str, HistoryFetcher] | None = None,
    ) -> pd.DataFrame:
        # Single entry point with a strict source hierarchy: try the primary
        # source, fall back on failure, and normalize columns so downstream
        # layers always see one schema regardless of vendor.
        adapters = self.adapters()
        available: dict[str, HistoryFetcher] = fetchers or {
            "yfinance": adapters.fetch_yfinance_history,
            "alpaca": adapters.fetch_alpaca_history,
        }

        errors: dict[str, str] = {}
        for source in (self.settings.primary_data_source, self.settings.fallback_data_source):
            fetcher = available.get(source)
            if fetcher is None:
                errors[source] = "no history fetcher registered"
                continue
            try:
                frame = fetcher(symbol)
            except Exception as exc:
                errors[source] = str(exc)
                logger.warning("history fetch failed for %s via %s: %s", symbol, source, exc)
                continue
            if frame is None or len(frame) == 0:
                errors[source] = "empty response"
                continue
            return self._normalize_history(frame)

        raise RuntimeError(f"All data sources failed for {symbol}: {errors}")

    @staticmethod
    def _normalize_history(frame: pd.DataFrame) -> pd.DataFrame:
        normalized = pd.DataFrame(frame).sort_index()
        # yfinance >=0.2.35 returns MultiIndex columns like ('Close', 'SPY')
        if isinstance(normalized.columns, pd.MultiIndex):
            normalized.columns = normalized.columns.get_level_values(0)
        renames: dict[Any, str] = {}
        for column in normalized.columns:
            if isinstance(column, str) and column.title() in {"Open", "High", "Low", "Close", "Volume"}:
                renames[column] = column.title()
        return normalized.rename(columns=renames) if renames else normalized
