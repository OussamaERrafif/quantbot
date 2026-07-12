"""Portfolio analytics: exposure, concentration, and sector allocation.

Operates on the repository's position rows plus live prices, so both the web
dashboard and CLI can explain what the book owns and where the risk sits.
"""

from __future__ import annotations

from typing import Any


def portfolio_analytics(
    positions: list[dict[str, Any]],
    prices: dict[str, float],
    equity: float,
    sectors: dict[str, str] | None = None,
    max_position_size: float = 0.10,
) -> dict[str, Any]:
    rows: list[dict[str, Any]] = []
    gross = 0.0
    net = 0.0
    sector_alloc: dict[str, float] = {}

    for position in positions:
        symbol = str(position["symbol"])
        quantity = float(position["quantity"])
        price = float(prices.get(symbol) or position.get("avg_price") or 0.0)
        value = quantity * price
        weight = value / equity if equity > 0 else 0.0
        gross += abs(weight)
        net += weight
        sector = (sectors or {}).get(symbol, "Unclassified")
        sector_alloc[sector] = sector_alloc.get(sector, 0.0) + abs(weight)
        rows.append(
            {
                "symbol": symbol,
                "quantity": quantity,
                "price": price,
                "market_value": round(value, 2),
                "weight": round(weight, 4),
                "sector": sector,
                "over_limit": abs(weight) > max_position_size,
            }
        )

    weights = [abs(r["weight"]) for r in rows]
    hhi = sum(w * w for w in weights) / (gross * gross) if gross > 0 else 0.0
    top_weight = max(weights, default=0.0)

    warnings: list[str] = []
    if top_weight > max_position_size:
        warnings.append(f"largest position is {top_weight:.1%}, above the {max_position_size:.0%} per-asset cap")
    if hhi > 0.4 and len(rows) > 1:
        warnings.append("book is highly concentrated (normalized HHI > 0.4)")
    dominant = max(sector_alloc.items(), key=lambda kv: kv[1], default=None)
    if dominant and gross > 0 and dominant[1] / gross > 0.5 and len(sector_alloc) > 1:
        warnings.append(f"over half of gross exposure sits in {dominant[0]}")

    return {
        "positions": sorted(rows, key=lambda r: -abs(r["weight"])),
        "gross_exposure": round(gross, 4),
        "net_exposure": round(net, 4),
        "concentration_hhi": round(hhi, 4),
        "top_position_weight": round(top_weight, 4),
        "sector_allocation": {k: round(v, 4) for k, v in sorted(sector_alloc.items(), key=lambda kv: -kv[1])},
        "warnings": warnings,
    }
