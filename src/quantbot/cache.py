"""In-process TTL cache with single-flight fetching.

Used by the web layer so N concurrent dashboard clients cost one vendor call
per key per TTL window. Single-flight: when a key is cold, exactly one caller
runs the fetch while the rest wait on the per-key lock and reuse the result.

Redis is deliberately not required — this process-local cache covers the
single-server deployment; swap the backend when multi-process serving lands
(see docs/03 §2).
"""

from __future__ import annotations

import threading
import time
from typing import Any, Callable


class TTLCache:
    def __init__(self, max_entries: int = 1024) -> None:
        self.max_entries = max_entries
        self._entries: dict[str, tuple[float, Any]] = {}
        self._key_locks: dict[str, threading.Lock] = {}
        self._lock = threading.Lock()

    def get(self, key: str) -> tuple[Any, bool]:
        """(value, fresh). Stale or missing entries return (None, False)."""
        with self._lock:
            entry = self._entries.get(key)
        if entry is None:
            return None, False
        expires_at, value = entry
        if time.monotonic() >= expires_at:
            return None, False
        return value, True

    def set(self, key: str, value: Any, ttl: float) -> None:
        with self._lock:
            if key not in self._entries and len(self._entries) >= self.max_entries:
                self._evict_locked()
            self._entries[key] = (time.monotonic() + ttl, value)

    def _evict_locked(self) -> None:
        # Drop expired entries; if none expired, drop the soonest-to-expire.
        now = time.monotonic()
        expired = [k for k, (expires_at, _) in self._entries.items() if expires_at <= now]
        for key in expired:
            del self._entries[key]
        if not expired and self._entries:
            del self._entries[min(self._entries, key=lambda k: self._entries[k][0])]

    def get_or_fetch(self, key: str, ttl: float, fetch: Callable[[], Any]) -> tuple[Any, bool]:
        """(value, cache_hit). Concurrent misses on one key run `fetch` once."""
        value, fresh = self.get(key)
        if fresh:
            return value, True

        with self._lock:
            key_lock = self._key_locks.setdefault(key, threading.Lock())
        with key_lock:
            value, fresh = self.get(key)  # another caller may have filled it
            if fresh:
                return value, True
            value = fetch()
            self.set(key, value, ttl)
            return value, False

    def clear(self) -> None:
        with self._lock:
            self._entries.clear()
