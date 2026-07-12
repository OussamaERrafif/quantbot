"""Bank Al-Maghrib (BAM) macro calendar and key Moroccan indicators.

Like the BVC holiday calendar, this is a maintained seed: BAM Council dates
follow the announced quarterly schedule (typically the last Tuesday of March,
June, September, December) and indicator values are the latest official
BAM/HCP publications at maintenance time — each entry carries `as_of` and
`source` so staleness is visible. A live BAM/HCP open-data fetch can replace
the seed later without changing the API shape.
"""

from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Any

# ------------------------------------------------------------------ calendar

# Expected 2026 BAM Council (policy rate) meetings; confirm against
# bkam.ma each quarter.
BAM_POLICY_MEETINGS_2026: tuple[str, ...] = (
    "2026-03-24",
    "2026-06-23",
    "2026-09-22",
    "2026-12-22",
)

# Recent policy-rate decisions, newest first: (date, rate_pct, move_bps)
POLICY_RATE_HISTORY: tuple[tuple[str, float, int], ...] = (
    ("2025-03-18", 2.25, -25),
    ("2024-12-17", 2.50, -25),
    ("2024-06-25", 2.75, -25),
    ("2023-03-21", 3.00, +50),
)

# --------------------------------------------------------------- indicators

MACRO_INDICATORS: tuple[dict[str, Any], ...] = (
    {
        "name": "Policy rate / Taux directeur",
        "value": 2.25,
        "unit": "%",
        "as_of": "2025-03-18",
        "source": "Bank Al-Maghrib",
    },
    {
        "name": "Inflation (CPI, y/y) / Inflation (IPC)",
        "value": 1.1,
        "unit": "%",
        "as_of": "2025-11",
        "source": "HCP",
    },
    {
        "name": "GDP growth / Croissance du PIB",
        "value": 3.8,
        "unit": "%",
        "as_of": "2025",
        "source": "HCP (annual estimate)",
    },
    {
        "name": "FX reserves / Réserves de change",
        "value": 375.0,
        "unit": "bn MAD",
        "as_of": "2025-12",
        "source": "Bank Al-Maghrib",
    },
)


def policy_regime() -> str:
    """easing / tightening / on-hold from the most recent rate moves."""
    moves = [move for _, _, move in POLICY_RATE_HISTORY[:2]]
    if all(m < 0 for m in moves):
        return "easing"
    if all(m > 0 for m in moves):
        return "tightening"
    return "on-hold"


def policy_meetings(year: int = 2026) -> list[dict[str, str]]:
    return [
        {"date": day, "event": "BAM Council — policy rate decision (expected)"}
        for day in BAM_POLICY_MEETINGS_2026
        if day.startswith(str(year))
    ]


def next_meeting(now: datetime | None = None) -> str | None:
    today = (now or datetime.now(timezone.utc)).date().isoformat()
    upcoming = [day for day in BAM_POLICY_MEETINGS_2026 if day >= today]
    return upcoming[0] if upcoming else None


def macro_summary(now: datetime | None = None) -> dict[str, Any]:
    """Everything the Morocco dashboard macro card needs in one payload."""
    current_rate = POLICY_RATE_HISTORY[0]
    return {
        "policy_rate": {
            "value": current_rate[1],
            "unit": "%",
            "as_of": current_rate[0],
            "last_move_bps": current_rate[2],
        },
        "regime": policy_regime(),
        "next_meeting": next_meeting(now),
        "meetings": policy_meetings(),
        "rate_history": [
            {"date": day, "rate": rate, "move_bps": move}
            for day, rate, move in POLICY_RATE_HISTORY
        ],
        "indicators": list(MACRO_INDICATORS),
        "note": (
            "Seeded from official BAM/HCP publications; meeting dates are the "
            "expected quarterly schedule — confirm on bkam.ma."
        ),
    }


def _within_days(day_iso: str, now: datetime, days: int) -> bool:
    delta = (date.fromisoformat(day_iso) - now.date()).days
    return 0 <= delta <= days


def macro_events_upcoming(now: datetime | None = None, days: int = 45) -> list[dict[str, str]]:
    """Meetings inside the horizon — feeds event-aware insights later (05)."""
    moment = now or datetime.now(timezone.utc)
    return [
        {**meeting, "days_away": str((date.fromisoformat(meeting["date"]) - moment.date()).days)}
        for meeting in policy_meetings()
        if _within_days(meeting["date"], moment, days)
    ]
