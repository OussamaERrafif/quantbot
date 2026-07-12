import pandas as pd
import pytest

from quantbot.data.providers import (
    MarketDataProvider,
    YFinanceProvider,
    get_provider,
    sort_news,
    to_float,
)


def _quote_frame(symbol: str, closes: list[float]) -> pd.DataFrame:
    index = pd.date_range("2026-07-01", periods=len(closes), freq="D")
    data = {
        (symbol, "Open"): closes,
        (symbol, "High"): [c * 1.01 for c in closes],
        (symbol, "Low"): [c * 0.99 for c in closes],
        (symbol, "Close"): closes,
        (symbol, "Volume"): [1_000_000.0] * len(closes),
    }
    frame = pd.DataFrame(data, index=index)
    frame.columns = pd.MultiIndex.from_tuples(frame.columns)
    return frame


def test_yfinance_provider_satisfies_protocol():
    assert isinstance(YFinanceProvider(), MarketDataProvider)


def test_provider_quotes_from_injected_downloader():
    def fake_download(symbols, **kwargs):
        closes = [100.0, 101.0, 102.0] if kwargs.get("interval") == "1d" else [102.0, 102.5]
        return _quote_frame("SPY", closes)

    provider = YFinanceProvider(downloader=fake_download)
    quotes = provider.quotes(["spy"])
    assert len(quotes) == 1
    q = quotes[0]
    assert q["symbol"] == "SPY"
    assert q["last"] == pytest.approx(102.5)
    assert q["prev_close"] == pytest.approx(101.0)  # second-to-last daily close
    assert q["change_pct"] == pytest.approx((102.5 / 101.0 - 1.0) * 100.0)
    assert q["spark"] == [102.0, 102.5]


def test_provider_quote_error_is_isolated():
    def fake_download(symbols, **kwargs):
        return _quote_frame("SPY", [100.0, 101.0])

    provider = YFinanceProvider(downloader=fake_download)
    quotes = provider.quotes(["SPY", "MISSING"])
    assert not quotes[0].get("error")
    assert quotes[1]["symbol"] == "MISSING"
    assert quotes[1]["error"]


def test_get_provider_registry():
    assert get_provider("us").venue == "us"
    with pytest.raises(KeyError):
        get_provider("casablanca")  # requires a licensed BVC feed (docs/05)


def test_to_float_and_sort_news():
    assert to_float("3.5") == 3.5
    assert to_float(None) is None
    assert to_float(float("nan")) is None
    items = [{"published_at": "2026-01-01"}, {"published_at": "2026-06-01"}, {"published_at": None}]
    assert sort_news(items)[0]["published_at"] == "2026-06-01"
