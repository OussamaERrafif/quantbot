"""Session tokens, role hierarchy, and rate limiting for the web API.

Tokens are HMAC-SHA256-signed JSON payloads (stdlib only, no new deps):
`base64url(payload).hexsig` carrying a role and expiry. Roles form a strict
hierarchy: viewer < trader < admin.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import threading
import time

ROLE_ORDER: dict[str, int] = {"viewer": 0, "trader": 1, "admin": 2}
SESSION_COOKIE = "qb_session"


def _b64encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64decode(text: str) -> bytes:
    padding = "=" * (-len(text) % 4)
    return base64.urlsafe_b64decode(text + padding)


def _signature(secret: str, body: str) -> str:
    return hmac.new(secret.encode("utf-8"), body.encode("ascii"), hashlib.sha256).hexdigest()


def sign_token(secret: str, role: str, ttl_seconds: int) -> str:
    if role not in ROLE_ORDER:
        raise ValueError(f"unknown role '{role}'")
    payload = json.dumps(
        {"role": role, "exp": int(time.time()) + int(ttl_seconds)},
        separators=(",", ":"),
        sort_keys=True,
    )
    body = _b64encode(payload.encode("utf-8"))
    return f"{body}.{_signature(secret, body)}"


def verify_token(secret: str, token: str) -> str | None:
    """Return the token's role, or None for missing/tampered/expired tokens."""
    if not token or "." not in token:
        return None
    body, _, signature = token.rpartition(".")
    if not hmac.compare_digest(_signature(secret, body), signature):
        return None
    try:
        payload = json.loads(_b64decode(body))
    except (ValueError, json.JSONDecodeError):
        return None
    if int(payload.get("exp", 0)) < time.time():
        return None
    role = payload.get("role")
    return role if role in ROLE_ORDER else None


def role_satisfies(role: str | None, required: str) -> bool:
    if role is None:
        return False
    return ROLE_ORDER.get(role, -1) >= ROLE_ORDER.get(required, 99)


class RateLimiter:
    """Sliding-window limiter keyed by caller (e.g. 'login:1.2.3.4')."""

    def __init__(self, max_requests: int, window_seconds: float) -> None:
        self.max_requests = max_requests
        self.window_seconds = window_seconds
        self._hits: dict[str, list[float]] = {}
        self._lock = threading.Lock()

    def allow(self, key: str) -> bool:
        now = time.monotonic()
        cutoff = now - self.window_seconds
        with self._lock:
            hits = [t for t in self._hits.get(key, []) if t > cutoff]
            if len(hits) >= self.max_requests:
                self._hits[key] = hits
                return False
            hits.append(now)
            self._hits[key] = hits
            return True


def redact_url(url: str) -> str:
    """Mask credentials in a connection URL: scheme://user:***@host/db."""
    if "://" not in url or "@" not in url:
        return url
    scheme, _, rest = url.partition("://")
    credentials, _, host = rest.rpartition("@")
    if not credentials:
        return url
    user = credentials.split(":", 1)[0]
    masked = f"{user}:***" if ":" in credentials else user
    return f"{scheme}://{masked}@{host}"
