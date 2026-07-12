"""Market-data provider protocol and implementations.

Vendors plug in behind `MarketDataProvider` so venues are peers: yfinance
serves US equities today, a Casablanca provider slots in without touching the
service layer (docs/05). News-only sources implement just `news()`.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from functools import lru_cache
from typing import Any, Protocol, runtime_checkable

import pandas as pd

from ..settings import Settings

logger = logging.getLogger("quantbot.providers")


def to_float(value: Any) -> float | None:
    try:
        result = float(value)
    except (TypeError, ValueError):
        return None
    return None if pd.isna(result) else result


def sort_news(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return sorted(items, key=lambda item: item.get("published_at") or "", reverse=True)


@runtime_checkable
class MarketDataProvider(Protocol):
    venue: str

    def quotes(self, symbols: list[str]) -> list[dict[str, Any]]: ...

    def bars(self, symbol: str, period: str = "1d", interval: str = "5m") -> pd.DataFrame: ...

    def news(self, symbols: list[str], limit: int = 20) -> list[dict[str, Any]]: ...


class YFinanceProvider:
    """Free delayed US market data (quotes, OHLCV bars, headlines)."""

    venue = "us"

    def __init__(self, downloader: Any | None = None) -> None:
        # injectable batch downloader (yf.download signature) for tests
        self._downloader = downloader

    # ------------------------------------------------------------- quotes

    def quotes(self, symbols: list[str]) -> list[dict[str, Any]]:
        symbols = [s.upper() for s in symbols if s.strip()]
        if not symbols:
            return []

        daily = self._download(symbols, period="10d", interval="1d")
        intra = self._download(symbols, period="1d", interval="5m", prepost=True)

        quotes: list[dict[str, Any]] = []
        for symbol in symbols:
            try:
                quotes.append(self._build_quote(symbol, daily, intra))
            except Exception as exc:  # one bad ticker must not kill the board
                logger.warning("quote failed for %s: %s", symbol, exc)
                quotes.append({"symbol": symbol, "error": str(exc)})
        return quotes

    def _download(self, symbols: list[str], **kwargs: Any) -> pd.DataFrame:
        fetch = self._downloader
        if fetch is None:
            import yfinance as yf

            fetch = yf.download
            kwargs.setdefault("auto_adjust", False)
        frame = fetch(symbols, group_by="ticker", progress=False, threads=True, **kwargs)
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

        last = to_float(spark.iloc[-1]) if not spark.empty else to_float(day_closes.iloc[-1])
        prev_close = to_float(day_closes.iloc[-2]) if len(day_closes) >= 2 else to_float(day_closes.iloc[-1])
        change = (last - prev_close) if last is not None and prev_close is not None else None
        change_pct = (change / prev_close * 100.0) if change is not None and prev_close else None

        as_of = spark.index[-1] if not spark.empty else day_closes.index[-1]
        return {
            "symbol": symbol,
            "last": last,
            "prev_close": prev_close,
            "change": change,
            "change_pct": change_pct,
            "open": to_float(last_session.get("Open")),
            "high": to_float(last_session.get("High")),
            "low": to_float(last_session.get("Low")),
            "volume": to_float(last_session.get("Volume")),
            "spark": [round(v, 4) for v in spark.tolist()][-78:],
            "as_of": str(as_of),
        }

    @staticmethod
    def _symbol_frame(frame: pd.DataFrame, symbol: str) -> pd.DataFrame:
        if frame.empty or symbol not in frame.columns.get_level_values(0):
            return pd.DataFrame()
        return frame[symbol].dropna(how="all")

    # --------------------------------------------------------------- bars

    def bars(self, symbol: str, period: str = "1d", interval: str = "5m") -> pd.DataFrame:
        import yfinance as yf

        history = yf.Ticker(symbol.upper()).history(period=period, interval=interval, prepost=False)
        return pd.DataFrame(history).dropna(subset=["Close"])

    # --------------------------------------------------------------- news

    def news(self, symbols: list[str], limit: int = 20) -> list[dict[str, Any]]:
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
                item = self.parse_news_item(symbol, raw)
                if item and item["title"] and item["title"] not in seen_titles:
                    seen_titles.add(item["title"])
                    items.append(item)
        return sort_news(items)[:limit]

    @staticmethod
    def parse_news_item(symbol: str, raw: dict[str, Any]) -> dict[str, Any] | None:
        # yfinance changed its news schema around 0.2.50: new payloads nest
        # everything under "content"; old ones are flat with epoch timestamps.
        nested = raw.get("content")
        content = nested if isinstance(nested, dict) else raw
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


class MarketauxNewsProvider:
    """News-only provider: ticker-tagged headlines with vendor sentiment."""

    venue = "us"

    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    def news(self, symbols: list[str], limit: int = 20) -> list[dict[str, Any]]:
        from .adapters import MarketDataAdapters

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
        return sort_news(items)[:limit]


class MoroccanNewsProvider:
    """News-only provider: Moroccan financial press via RSS.

    Feeds are configurable (`QB_MOROCCO_NEWS_FEEDS`, comma-separated URLs) and
    each one fails independently. Headlines are tagged with BVC tickers by
    matching instrument names/aliases from the Casablanca catalog; untagged
    items are kept as general Moroccan market news (symbol=None).
    """

    venue = "casablanca"

    def __init__(self, settings: Settings, fetcher: Any | None = None) -> None:
        # fetcher(url) -> bytes, injectable for tests
        self.settings = settings
        self._fetcher = fetcher

    def news(self, symbols: list[str], limit: int = 20) -> list[dict[str, Any]]:
        wanted = {s.upper() for s in symbols if s.strip()}
        items: list[dict[str, Any]] = []
        seen_titles: set[str] = set()
        for url in self._feed_urls():
            try:
                payload = self._fetch(url)
                parsed = self._parse_feed(payload)
            except Exception as exc:
                logger.warning("moroccan news feed failed (%s): %s", url, exc)
                continue
            for item in parsed:
                if item["title"] not in seen_titles:
                    seen_titles.add(item["title"])
                    items.append(item)

        matched = [i for i in items if i["symbol"] and (not wanted or i["symbol"] in wanted)]
        general = [i for i in items if i["symbol"] is None]
        return (sort_news(matched) + sort_news(general))[:limit]

    def _feed_urls(self) -> list[str]:
        raw = getattr(self.settings, "morocco_news_feeds", "") or ""
        return [url.strip() for url in raw.split(",") if url.strip()]

    def _fetch(self, url: str) -> bytes:
        if self._fetcher is not None:
            return bytes(self._fetcher(url))
        import requests

        response = requests.get(url, timeout=10, headers={"User-Agent": "quantbot/1.0"})
        response.raise_for_status()
        return response.content

    def _parse_feed(self, payload: bytes) -> list[dict[str, Any]]:
        import xml.etree.ElementTree as ET

        root = ET.fromstring(payload)
        channel = root.find("channel")
        if channel is None:  # Atom or unexpected shape — skip quietly
            return []
        feed_title = (channel.findtext("title") or "unknown").strip()

        items: list[dict[str, Any]] = []
        for node in channel.findall("item"):
            title = (node.findtext("title") or "").strip()
            if not title:
                continue
            items.append(
                {
                    "symbol": self._tag_symbol(title),
                    "title": title,
                    "source": feed_title,
                    "published_at": self._parse_pubdate(node.findtext("pubDate")),
                    "sentiment": None,
                    "url": (node.findtext("link") or "").strip() or None,
                }
            )
        return items

    @staticmethod
    def _parse_pubdate(raw: str | None) -> str | None:
        if not raw:
            return None
        from email.utils import parsedate_to_datetime

        try:
            return parsedate_to_datetime(raw.strip()).isoformat()
        except (TypeError, ValueError):
            return None

    @staticmethod
    def _tag_symbol(title: str) -> str | None:
        normalized = _normalize_french(title)
        for alias, symbol in _moroccan_aliases().items():
            if alias in normalized:
                return symbol
        return None


def _normalize_french(text: str) -> str:
    """Lowercase and strip accents so 'Société' matches catalog's 'Societe'."""
    import unicodedata

    decomposed = unicodedata.normalize("NFKD", text.lower())
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch))


# Words too generic to identify an instrument on their own.
_GENERIC_NAME_WORDS = frozenset(
    {
        "bank", "banque", "banques", "maroc", "morocco", "moroccan", "societe",
        "compagnie", "groupe", "holding", "capital", "credit", "auto", "telecom",
        "index", "shares", "universe", "stock", "systems", "marketing", "delta",
        "promotion", "contractors", "miniere", "metallurgique", "boissons",
    }
)


@lru_cache(maxsize=1)
def _moroccan_aliases() -> dict[str, str]:
    """Normalized instrument-name aliases -> BVC ticker, longest alias first."""
    from ..markets import casablanca

    aliases: dict[str, str] = {}
    instruments = casablanca.MOROCCAN_EQUITIES + casablanca.MOROCCAN_INDICES
    for instrument in instruments:
        name = _normalize_french(instrument.name)
        aliases[name] = instrument.symbol
        if instrument.kind == "index":
            # Index tickers (MASI, MSI20) are the names the press actually uses
            aliases[_normalize_french(instrument.symbol)] = instrument.symbol
        # Distinctive single words ("attijariwafa", "managem", "cosumar")
        for word in name.replace("(", " ").replace(")", " ").split():
            if len(word) >= 6 and word not in _GENERIC_NAME_WORDS:
                aliases.setdefault(word, instrument.symbol)
    # Longest first so "attijariwafa bank" wins over "attijariwafa"
    return dict(sorted(aliases.items(), key=lambda kv: len(kv[0]), reverse=True))


def get_provider(venue: str, settings: Settings | None = None) -> MarketDataProvider:
    """Resolve the market-data provider for a venue.

    Casablanca requires a licensed BVC feed — see docs/05 for the integration
    plan; until then only 'us' resolves.
    """
    key = venue.strip().lower()
    if key == "us":
        return YFinanceProvider()
    raise KeyError(f"no market data provider configured for venue '{venue}' (see docs/05)")
