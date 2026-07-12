"""Venue-aware market clocks.

Each venue carries its own timezone, session phases, weekend, and holiday
calendar so the dashboard and trader can show accurate open/closed state for
every exchange we cover (NYSE/Nasdaq and the Casablanca Stock Exchange today).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, time, timezone
from typing import Any
from zoneinfo import ZoneInfo


@dataclass(frozen=True, slots=True)
class SessionPhase:
    name: str  # e.g. "open", "pre-market", "closing-auction"
    start: time
    end: time


@dataclass(frozen=True, slots=True)
class SessionOverride:
    name: str
    start_date: date
    end_date: date
    phases: tuple[SessionPhase, ...]
    note: str = ""

    def applies(self, day: date) -> bool:
        return self.start_date <= day <= self.end_date


@dataclass(frozen=True, slots=True)
class MarketVenue:
    code: str
    name: str
    timezone: str
    currency: str
    phases: tuple[SessionPhase, ...]
    special_sessions: tuple[SessionOverride, ...] = ()
    holidays: frozenset[date] = field(default_factory=frozenset)
    weekend: frozenset[int] = frozenset({5, 6})  # Mon=0 .. Sun=6

    def tz(self) -> ZoneInfo:
        return ZoneInfo(self.timezone)

    def is_trading_day(self, day: date) -> bool:
        return day.weekday() not in self.weekend and day not in self.holidays

    def session_override(self, day: date) -> SessionOverride | None:
        for session in self.special_sessions:
            if session.applies(day):
                return session
        return None

    def phases_for(self, day: date) -> tuple[SessionPhase, ...]:
        override = self.session_override(day)
        return override.phases if override else self.phases

    def phase_at(self, now: datetime) -> str:
        if not self.is_trading_day(now.date()):
            return "closed"
        moment = now.timetz().replace(tzinfo=None)
        for phase in self.phases_for(now.date()):
            if phase.start <= moment < phase.end:
                return phase.name
        return "closed"

    def status(self, now: datetime | None = None) -> dict[str, Any]:
        local_now = (now or datetime.now(timezone.utc)).astimezone(self.tz())
        override = self.session_override(local_now.date())
        return {
            "venue": self.code,
            "exchange": self.name,
            "currency": self.currency,
            "status": self.phase_at(local_now),
            "is_trading_day": self.is_trading_day(local_now.date()),
            "session": override.name if override else "regular",
            "session_note": override.note if override else "",
            "local_time": local_now.strftime("%Y-%m-%d %H:%M:%S"),
            "timezone": self.timezone,
            "utc_time": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S"),
        }


US = MarketVenue(
    code="us",
    name="NYSE/Nasdaq",
    timezone="America/New_York",
    currency="USD",
    phases=(
        SessionPhase("pre-market", time(4, 0), time(9, 30)),
        SessionPhase("open", time(9, 30), time(16, 0)),
        SessionPhase("after-hours", time(16, 0), time(20, 0)),
    ),
)


def _venues() -> dict[str, MarketVenue]:
    from .casablanca import CASABLANCA

    return {"us": US, "casablanca": CASABLANCA}


def list_venues() -> list[str]:
    return list(_venues())


def get_venue(code: str) -> MarketVenue:
    venues = _venues()
    key = code.strip().lower()
    if key not in venues:
        raise KeyError(f"unknown venue '{code}' (available: {', '.join(venues)})")
    return venues[key]


def venue_status(code: str, now: datetime | None = None) -> dict[str, Any]:
    return get_venue(code).status(now)
