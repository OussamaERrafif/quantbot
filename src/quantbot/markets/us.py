"""US instrument catalog: curated liquid large caps + major ETFs (roadmap 4.4).

A maintained seed like the Casablanca catalog — enough for symbol search and
sector mapping without a reference-data vendor. Any US ticker still works
everywhere; this list only powers search suggestions and heatmap sectors.
"""

from __future__ import annotations

from .casablanca import Instrument

US_ETFS: tuple[Instrument, ...] = (
    Instrument("SPY", "SPDR S&P 500 ETF", "Index ETF", kind="etf"),
    Instrument("QQQ", "Invesco Nasdaq-100 ETF", "Index ETF", kind="etf"),
    Instrument("IWM", "iShares Russell 2000 ETF", "Index ETF", kind="etf"),
    Instrument("DIA", "SPDR Dow Jones Industrial ETF", "Index ETF", kind="etf"),
    Instrument("GLD", "SPDR Gold Shares", "Commodity ETF", kind="etf"),
    Instrument("SLV", "iShares Silver Trust", "Commodity ETF", kind="etf"),
    Instrument("USO", "United States Oil Fund", "Commodity ETF", kind="etf"),
    Instrument("TLT", "iShares 20+ Year Treasury ETF", "Bond ETF", kind="etf"),
    Instrument("HYG", "iShares High Yield Corporate ETF", "Bond ETF", kind="etf"),
    Instrument("XLE", "Energy Select Sector SPDR", "Sector ETF", kind="etf"),
    Instrument("XLF", "Financial Select Sector SPDR", "Sector ETF", kind="etf"),
    Instrument("XLK", "Technology Select Sector SPDR", "Sector ETF", kind="etf"),
)

US_EQUITIES: tuple[Instrument, ...] = (
    # Technology
    Instrument("AAPL", "Apple", "Technology"),
    Instrument("MSFT", "Microsoft", "Technology"),
    Instrument("NVDA", "NVIDIA", "Technology"),
    Instrument("AVGO", "Broadcom", "Technology"),
    Instrument("AMD", "Advanced Micro Devices", "Technology"),
    Instrument("INTC", "Intel", "Technology"),
    Instrument("CRM", "Salesforce", "Technology"),
    Instrument("ORCL", "Oracle", "Technology"),
    Instrument("ADBE", "Adobe", "Technology"),
    Instrument("QCOM", "Qualcomm", "Technology"),
    # Communication & media
    Instrument("GOOGL", "Alphabet Class A", "Communication"),
    Instrument("META", "Meta Platforms", "Communication"),
    Instrument("NFLX", "Netflix", "Communication"),
    Instrument("DIS", "Walt Disney", "Communication"),
    # Consumer
    Instrument("AMZN", "Amazon", "Consumer Discretionary"),
    Instrument("TSLA", "Tesla", "Consumer Discretionary"),
    Instrument("HD", "Home Depot", "Consumer Discretionary"),
    Instrument("MCD", "McDonald's", "Consumer Discretionary"),
    Instrument("NKE", "Nike", "Consumer Discretionary"),
    Instrument("SBUX", "Starbucks", "Consumer Discretionary"),
    Instrument("WMT", "Walmart", "Consumer Staples"),
    Instrument("COST", "Costco", "Consumer Staples"),
    Instrument("PG", "Procter & Gamble", "Consumer Staples"),
    Instrument("KO", "Coca-Cola", "Consumer Staples"),
    Instrument("PEP", "PepsiCo", "Consumer Staples"),
    # Financials
    Instrument("JPM", "JPMorgan Chase", "Financials"),
    Instrument("BAC", "Bank of America", "Financials"),
    Instrument("GS", "Goldman Sachs", "Financials"),
    Instrument("MS", "Morgan Stanley", "Financials"),
    Instrument("V", "Visa", "Financials"),
    Instrument("MA", "Mastercard", "Financials"),
    Instrument("BRK-B", "Berkshire Hathaway B", "Financials"),
    # Healthcare
    Instrument("UNH", "UnitedHealth", "Healthcare"),
    Instrument("JNJ", "Johnson & Johnson", "Healthcare"),
    Instrument("LLY", "Eli Lilly", "Healthcare"),
    Instrument("PFE", "Pfizer", "Healthcare"),
    Instrument("MRK", "Merck", "Healthcare"),
    Instrument("ABBV", "AbbVie", "Healthcare"),
    # Energy & industrials
    Instrument("XOM", "Exxon Mobil", "Energy"),
    Instrument("CVX", "Chevron", "Energy"),
    Instrument("CAT", "Caterpillar", "Industrials"),
    Instrument("BA", "Boeing", "Industrials"),
    Instrument("GE", "GE Aerospace", "Industrials"),
    Instrument("UPS", "United Parcel Service", "Industrials"),
    # Metals & materials (pairs with the metals sleeve)
    Instrument("NEM", "Newmont", "Materials"),
    Instrument("FCX", "Freeport-McMoRan", "Materials"),
)


def us_instruments() -> list[dict[str, str]]:
    return [
        {"symbol": i.symbol, "name": i.name, "sector": i.sector, "kind": i.kind}
        for i in US_ETFS + US_EQUITIES
    ]


def us_sector_map() -> dict[str, str]:
    return {i.symbol: i.sector for i in US_ETFS + US_EQUITIES}
