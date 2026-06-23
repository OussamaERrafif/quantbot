from __future__ import annotations

from dataclasses import dataclass, field
import json
from pathlib import Path
from typing import Any

from ..models import PortfolioState

FALLBACK_STATE_FILE = "quantbot_state.json"


@dataclass(slots=True)
class QuantBotStateStore:
    # fallback_path is opt-in (QuantBotApp wires it) so ad-hoc stores in tests
    # stay purely in-memory and never touch the real state file
    redis_url: str | None = None
    fallback_path: str | None = None
    _memory: dict[str, str] = field(default_factory=dict, init=False, repr=False)
    _memory_loaded: bool = field(default=False, init=False, repr=False)
    _redis_client: Any = field(default=None, init=False, repr=False)

    def _client(self) -> Any | None:
        if not self.redis_url:
            return None

        if self._redis_client is not None:
            return self._redis_client

        try:
            import redis

            self._redis_client = redis.from_url(self.redis_url, decode_responses=True)
            self._redis_client.ping()
        except Exception:
            self._redis_client = None

        return self._redis_client

    def _load_memory(self) -> None:
        # Without Redis, persist the KV store to a JSON file so portfolio
        # state (cash, peak equity) survives between process runs.
        if self._memory_loaded:
            return
        self._memory_loaded = True
        if not self.fallback_path:
            return
        try:
            path = Path(self.fallback_path)
            if path.exists():
                self._memory = {str(k): str(v) for k, v in json.loads(path.read_text(encoding="utf-8")).items()}
        except Exception:
            self._memory = {}

    def _flush_memory(self) -> None:
        if not self.fallback_path:
            return
        try:
            Path(self.fallback_path).write_text(
                json.dumps(self._memory, sort_keys=True, indent=1), encoding="utf-8"
            )
        except Exception:
            pass

    def set(self, key: str, value: dict[str, Any]) -> None:
        payload = json.dumps(value, sort_keys=True)
        client = self._client()
        if client is None:
            self._load_memory()
            self._memory[key] = payload
            self._flush_memory()
            return

        client.set(key, payload)

    def get(self, key: str) -> dict[str, Any] | None:
        client = self._client()
        if client is None:
            self._load_memory()
            payload = self._memory.get(key)
        else:
            payload = client.get(key)

        if payload is None:
            return None

        return json.loads(payload)

    def save_portfolio_state(self, state: PortfolioState) -> None:
        self.set(
            "portfolio:state",
            {
                "cash": state.cash,
                "equity": state.equity,
                "exposure": state.exposure,
                "drawdown": state.drawdown,
            },
        )

    def load_portfolio_state(self) -> PortfolioState | None:
        payload = self.get("portfolio:state")
        if payload is None:
            return None

        return PortfolioState(
            cash=float(payload["cash"]),
            equity=float(payload["equity"]),
            exposure=float(payload["exposure"]),
            drawdown=float(payload["drawdown"]),
        )

    def save_run_summary(self, symbol: str, summary: dict[str, Any]) -> None:
        self.set(f"run:{symbol}", summary)