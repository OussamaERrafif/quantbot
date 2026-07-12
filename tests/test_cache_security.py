import threading
import time

from quantbot.cache import TTLCache
from quantbot.security import (
    RateLimiter,
    redact_url,
    role_satisfies,
    sign_token,
    verify_token,
)

SECRET = "test-secret"


# ------------------------------------------------------------------ TTL cache

def test_cache_hit_miss_and_expiry():
    cache = TTLCache()
    calls = []

    def fetch():
        calls.append(1)
        return "value"

    value, hit = cache.get_or_fetch("k", ttl=0.2, fetch=fetch)
    assert value == "value" and hit is False
    value, hit = cache.get_or_fetch("k", ttl=0.2, fetch=fetch)
    assert value == "value" and hit is True
    assert len(calls) == 1

    time.sleep(0.25)
    _, hit = cache.get_or_fetch("k", ttl=0.2, fetch=fetch)
    assert hit is False
    assert len(calls) == 2


def test_cache_single_flight():
    cache = TTLCache()
    calls = []

    def slow_fetch():
        calls.append(1)
        time.sleep(0.1)
        return "shared"

    results = []
    threads = [
        threading.Thread(target=lambda: results.append(cache.get_or_fetch("k", 5.0, slow_fetch)))
        for _ in range(8)
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert len(calls) == 1, "concurrent misses must trigger exactly one fetch"
    assert all(value == "shared" for value, _ in results)
    assert sum(1 for _, hit in results if not hit) == 1


def test_cache_eviction_bounds_size():
    cache = TTLCache(max_entries=5)
    for i in range(20):
        cache.set(f"k{i}", i, ttl=60.0)
    assert len(cache._entries) <= 5


# ------------------------------------------------------------------ tokens

def test_token_roundtrip_and_roles():
    token = sign_token(SECRET, "trader", ttl_seconds=60)
    assert verify_token(SECRET, token) == "trader"


def test_token_rejects_tamper_expiry_and_garbage():
    token = sign_token(SECRET, "admin", ttl_seconds=60)
    assert verify_token(SECRET, token[:-1] + ("0" if token[-1] != "0" else "1")) is None
    assert verify_token("other-secret", token) is None
    expired = sign_token(SECRET, "admin", ttl_seconds=-1)
    assert verify_token(SECRET, expired) is None
    assert verify_token(SECRET, "") is None
    assert verify_token(SECRET, "not-a-token") is None


def test_role_hierarchy():
    assert role_satisfies("admin", "viewer")
    assert role_satisfies("trader", "viewer")
    assert role_satisfies("trader", "trader")
    assert not role_satisfies("viewer", "trader")
    assert not role_satisfies("viewer", "admin")
    assert not role_satisfies(None, "viewer")


# ------------------------------------------------------------------ limiter

def test_rate_limiter_window():
    limiter = RateLimiter(max_requests=3, window_seconds=0.2)
    assert all(limiter.allow("ip") for _ in range(3))
    assert limiter.allow("ip") is False
    assert limiter.allow("other-ip") is True  # per-key isolation
    time.sleep(0.25)
    assert limiter.allow("ip") is True  # window slid


# ------------------------------------------------------------------ redaction

def test_redact_url():
    assert redact_url("postgresql://bot:hunter2@db:5432/quant") == "postgresql://bot:***@db:5432/quant"
    assert redact_url("sqlite:///quantbot.db") == "sqlite:///quantbot.db"
    assert redact_url("postgresql://bot@db/quant") == "postgresql://bot@db/quant"
