"""Casablanca Stock Exchange (Bourse de Casablanca / BVC) intelligence.

Provides the venue clock (Africa/Casablanca, continuous session + closing
auction), the exchange holiday calendar, and a curated instrument catalog of
the liquid MASI names with local sector classification. The catalog is a
maintained seed list — tickers follow BVC codes and are easy to extend.

Islamic holidays are moon-observation dependent; the dates below are the
expected observations and should be confirmed each year.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timezone
from typing import Any

from .base import MarketVenue, SessionOverride, SessionPhase

# --------------------------------------------------------------------- venue

# 2026 BVC non-trading days (civil + expected Islamic observations)
_HOLIDAYS_2026: dict[str, str] = {
    "2026-01-01": "New Year's Day",
    "2026-01-11": "Independence Manifesto Day",
    "2026-01-14": "Amazigh New Year",
    "2026-03-20": "Eid al-Fitr (expected)",
    "2026-03-21": "Eid al-Fitr holiday (expected)",
    "2026-05-01": "Labour Day",
    "2026-05-27": "Eid al-Adha (expected)",
    "2026-05-28": "Eid al-Adha holiday (expected)",
    "2026-06-16": "Hijri New Year (expected)",
    "2026-07-30": "Throne Day",
    "2026-08-14": "Oued Ed-Dahab Day",
    "2026-08-20": "Revolution of the King and the People",
    "2026-08-21": "Youth Day",
    "2026-08-25": "Eid al-Mawlid (expected)",
    "2026-08-26": "Eid al-Mawlid holiday (expected)",
    "2026-11-06": "Green March Day",
    "2026-11-18": "Independence Day",
}

_RAMADAN_SESSIONS_2026: tuple[SessionOverride, ...] = (
    SessionOverride(
        name="ramadan",
        start_date=date(2026, 2, 18),
        end_date=date(2026, 3, 19),
        phases=(
            SessionPhase("pre-open", time(9, 0), time(9, 30)),
            SessionPhase("open", time(9, 30), time(13, 20)),
            SessionPhase("closing-auction", time(13, 20), time(13, 30)),
            SessionPhase("trading-at-last", time(13, 30), time(13, 40)),
        ),
        note="Expected Ramadan shortened session; confirm with BVC circular each year.",
    ),
)

CASABLANCA = MarketVenue(
    code="casablanca",
    name="Bourse de Casablanca",
    timezone="Africa/Casablanca",
    currency="MAD",
    phases=(
        SessionPhase("pre-open", time(9, 0), time(9, 30)),
        SessionPhase("open", time(9, 30), time(15, 20)),
        SessionPhase("closing-auction", time(15, 20), time(15, 30)),
        SessionPhase("trading-at-last", time(15, 30), time(15, 40)),
    ),
    special_sessions=_RAMADAN_SESSIONS_2026,
    holidays=frozenset(date.fromisoformat(d) for d in _HOLIDAYS_2026),
)


def market_calendar(year: int = 2026) -> list[dict[str, str]]:
    """Exchange holiday calendar, sorted by date."""
    return [
        {"date": day, "name": name, "venue": "casablanca"}
        for day, name in sorted(_HOLIDAYS_2026.items())
        if day.startswith(str(year))
    ]


def session_calendar(year: int = 2026) -> list[dict[str, str]]:
    """Special session windows, sorted by start date."""
    sessions: list[dict[str, str]] = []
    for session in CASABLANCA.special_sessions:
        if session.start_date.year <= year <= session.end_date.year:
            sessions.append(
                {
                    "name": session.name,
                    "start_date": session.start_date.isoformat(),
                    "end_date": session.end_date.isoformat(),
                    "phases": ", ".join(
                        f"{phase.name} {phase.start.strftime('%H:%M')}-{phase.end.strftime('%H:%M')}"
                        for phase in session.phases
                    ),
                    "note": session.note,
                    "venue": "casablanca",
                }
            )
    return sessions


def upcoming_holidays(now: datetime | None = None, limit: int = 5) -> list[dict[str, str]]:
    today = (now or datetime.now(timezone.utc)).date().isoformat()
    return [entry for entry in market_calendar() if entry["date"] >= today][:limit]


# --------------------------------------------------------------- instruments


@dataclass(frozen=True, slots=True)
class Instrument:
    symbol: str  # BVC ticker code
    name: str
    sector: str
    kind: str = "equity"  # equity | index


MOROCCAN_INDICES: tuple[Instrument, ...] = (
    Instrument("MASI", "Moroccan All Shares Index", "Index", kind="index"),
    Instrument("MSI20", "Morocco Stock Index 20", "Index", kind="index"),
    Instrument("MASI.ESG", "MASI ESG Universe", "Index", kind="index"),
)

MOROCCAN_EQUITIES: tuple[Instrument, ...] = (
    # Banks
    Instrument("ATW", "Attijariwafa Bank", "Banks"),
    Instrument("BCP", "Banque Centrale Populaire", "Banks"),
    Instrument("BOA", "Bank of Africa", "Banks"),
    Instrument("CIH", "CIH Bank", "Banks"),
    Instrument("BMCI", "BMCI", "Banks"),
    Instrument("CDM", "Credit du Maroc", "Banks"),
    # Telecom
    Instrument("IAM", "Maroc Telecom", "Telecom"),
    # Mining
    Instrument("MNG", "Managem", "Mining"),
    Instrument("CMT", "Compagnie Miniere de Touissit", "Mining"),
    Instrument("SMI", "Societe Metallurgique d'Imiter", "Mining"),
    # Construction & materials
    Instrument("LHM", "LafargeHolcim Maroc", "Construction & Materials"),
    Instrument("CMA", "Ciments du Maroc", "Construction & Materials"),
    Instrument("SID", "Sonasid", "Construction & Materials"),
    Instrument("ALM", "Aluminium du Maroc", "Construction & Materials"),
    Instrument("TGC", "TGCC", "Construction & Materials"),
    Instrument("JET", "Jet Contractors", "Construction & Materials"),
    # Energy & utilities
    Instrument("TQM", "Taqa Morocco", "Utilities"),
    Instrument("LYD", "Lydec", "Utilities"),
    Instrument("TMA", "TotalEnergies Marketing Maroc", "Energy"),
    Instrument("GAZ", "Afriquia Gaz", "Energy"),
    # Insurance
    Instrument("WAA", "Wafa Assurance", "Insurance"),
    Instrument("ATL", "AtlantaSanad", "Insurance"),
    Instrument("SAH", "Sanlam Maroc", "Insurance"),
    # Agri-food & beverages
    Instrument("CSR", "Cosumar", "Food & Beverage"),
    Instrument("LES", "Lesieur Cristal", "Food & Beverage"),
    Instrument("SBM", "Societe des Boissons du Maroc", "Food & Beverage"),
    Instrument("OUL", "Oulmes", "Food & Beverage"),
    Instrument("UMR", "Unimer", "Food & Beverage"),
    Instrument("DRI", "Dari Couspate", "Food & Beverage"),
    Instrument("MUT", "Mutandis", "Consumer Goods"),
    # Retail & distribution
    Instrument("LBV", "Label Vie", "Retail"),
    Instrument("ATH", "Auto Hall", "Retail"),
    Instrument("NEJ", "Auto Nejma", "Retail"),
    # Technology & payments
    Instrument("HPS", "HPS (Hightech Payment Systems)", "Technology"),
    Instrument("DWY", "Disway", "Technology"),
    Instrument("MIC", "Microdata", "Technology"),
    # Health & pharma
    Instrument("SOT", "Sothema", "Healthcare"),
    Instrument("PRO", "Promopharm", "Healthcare"),
    Instrument("AKT", "Akdital", "Healthcare"),
    # Real estate
    Instrument("ADH", "Douja Promotion Addoha", "Real Estate"),
    Instrument("ADI", "Alliances Developpement", "Real Estate"),
    Instrument("RDS", "Residences Dar Saada", "Real Estate"),
    Instrument("ARD", "Aradei Capital", "Real Estate"),
    Instrument("RIS", "Risma", "Hotels & Leisure"),
    # Financial services
    Instrument("EQD", "Eqdom", "Consumer Finance"),
    Instrument("SLF", "Salafin", "Consumer Finance"),
    Instrument("MAB", "Maghrebail", "Consumer Finance"),
    # Transport & logistics
    Instrument("MSA", "Marsa Maroc", "Transport & Logistics"),
    Instrument("CTM", "CTM", "Transport & Logistics"),
    # Holding & diversified
    Instrument("DHO", "Delta Holding", "Industrials"),
    Instrument("SNP", "Snep", "Chemicals"),
    Instrument("COL", "Colorado", "Chemicals"),
)


def moroccan_equities() -> list[dict[str, str]]:
    return [
        {"symbol": i.symbol, "name": i.name, "sector": i.sector, "kind": i.kind}
        for i in MOROCCAN_EQUITIES
    ]


def moroccan_indices() -> list[dict[str, str]]:
    return [
        {"symbol": i.symbol, "name": i.name, "sector": i.sector, "kind": i.kind}
        for i in MOROCCAN_INDICES
    ]


def universe_symbols() -> list[str]:
    return [i.symbol for i in MOROCCAN_EQUITIES]


def sector_map(symbols: list[str] | None = None) -> dict[str, str]:
    """Symbol -> sector for the Moroccan universe (used by heatmaps and caps)."""
    mapping = {i.symbol: i.sector for i in MOROCCAN_EQUITIES}
    if symbols is None:
        return mapping
    return {s: mapping.get(s.upper(), "Unclassified") for s in symbols}


def describe() -> dict[str, Any]:
    sectors: dict[str, int] = {}
    for instrument in MOROCCAN_EQUITIES:
        sectors[instrument.sector] = sectors.get(instrument.sector, 0) + 1
    return {
        "venue": CASABLANCA.code,
        "exchange": CASABLANCA.name,
        "currency": CASABLANCA.currency,
        "equities": len(MOROCCAN_EQUITIES),
        "indices": [i.symbol for i in MOROCCAN_INDICES],
        "sectors": sectors,
        "session": "09:30-15:20 continuous, 15:20-15:30 closing auction (Africa/Casablanca); Ramadan expected shortened session 09:30-13:20",
    }
