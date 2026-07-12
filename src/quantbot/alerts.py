"""Alert center: user-defined price/change rules (roadmap 4.1).

Rules persist in the state store (Redis when available, JSON file fallback),
so they survive restarts without a schema migration. Evaluation is pull-based:
the dashboard polls `/api/alerts/check`, the server evaluates enabled rules
against live quotes and returns newly triggered alerts. Triggering is one-shot
— a fired rule disarms until explicitly re-armed — so a level crossed twenty
times produces one notification, not twenty.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

STORE_KEY = "alerts:rules"

Rule = dict[str, Any]
# Aliases keep annotations valid inside AlertCenter, whose `list` method
# shadows the builtin in class scope.
Rules = list[Rule]
Symbols = list[str]

KINDS: dict[str, str] = {
    "price_above": "last price rises to or above the threshold",
    "price_below": "last price falls to or below the threshold",
    "change_pct_above": "day change % rises to or above the threshold",
    "change_pct_below": "day change % falls to or below the threshold",
}

MAX_RULES = 100


class AlertError(ValueError):
    """Invalid alert input (bad kind, threshold, symbol, or rule cap)."""


class AlertCenter:
    def __init__(self, state_store: Any) -> None:
        self.store = state_store

    # ----------------------------------------------------------------- crud

    def list(self) -> Rules:
        payload = self.store.get(STORE_KEY) or {}
        rules = payload.get("rules", [])
        return list(rules) if isinstance(rules, list) else []

    def create(self, symbol: str, kind: str, threshold: float, note: str = "") -> Rule:
        symbol = str(symbol).strip().upper()
        if not symbol or len(symbol) > 12:
            raise AlertError("symbol is required (max 12 chars)")
        if kind not in KINDS:
            raise AlertError(f"kind must be one of: {', '.join(sorted(KINDS))}")
        try:
            threshold = float(threshold)
        except (TypeError, ValueError):
            raise AlertError("threshold must be a number") from None
        if not (-1e9 < threshold < 1e9):
            raise AlertError("threshold out of range")

        rules = self.list()
        if len(rules) >= MAX_RULES:
            raise AlertError(f"alert limit reached ({MAX_RULES})")

        rule = {
            "id": uuid.uuid4().hex[:12],
            "symbol": symbol,
            "kind": kind,
            "threshold": threshold,
            "note": str(note)[:200],
            "enabled": True,
            "created_at": _now(),
            "triggered_at": None,
            "triggered_value": None,
        }
        rules.append(rule)
        self._save(rules)
        return rule

    def delete(self, alert_id: str) -> bool:
        rules = self.list()
        remaining = [r for r in rules if r.get("id") != alert_id]
        if len(remaining) == len(rules):
            return False
        self._save(remaining)
        return True

    def rearm(self, alert_id: str) -> Rule | None:
        rules = self.list()
        for rule in rules:
            if rule.get("id") == alert_id:
                rule["enabled"] = True
                rule["triggered_at"] = None
                rule["triggered_value"] = None
                self._save(rules)
                return rule
        return None

    # ------------------------------------------------------------- evaluate

    def symbols(self) -> Symbols:
        return sorted({r["symbol"] for r in self.list() if r.get("enabled")})

    def evaluate(self, quotes: Rules) -> Rules:
        """Check enabled rules against quotes; disarm and return newly triggered."""
        by_symbol = {q.get("symbol"): q for q in quotes if not q.get("error")}
        rules = self.list()
        triggered: Rules = []

        for rule in rules:
            if not rule.get("enabled"):
                continue
            quote = by_symbol.get(rule["symbol"])
            if not quote:
                continue
            value = _observed_value(rule["kind"], quote)
            if value is None or not _fires(rule["kind"], value, float(rule["threshold"])):
                continue
            rule["enabled"] = False
            rule["triggered_at"] = _now()
            rule["triggered_value"] = round(value, 4)
            triggered.append(rule)

        if triggered:
            self._save(rules)
        return triggered

    # -------------------------------------------------------------- helpers

    def _save(self, rules: Rules) -> None:
        self.store.set(STORE_KEY, {"rules": rules})


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _observed_value(kind: str, quote: Rule) -> float | None:
    field = "change_pct" if kind.startswith("change_pct") else "last"
    raw: Any = quote.get(field)
    try:
        return float(raw)
    except (TypeError, ValueError):
        return None


def _fires(kind: str, value: float, threshold: float) -> bool:
    if kind.endswith("_above"):
        return value >= threshold
    return value <= threshold
