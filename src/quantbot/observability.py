"""Structured logging, in-process metrics, and optional error monitoring.

Stdlib-only by design: JSON logs are one env var away (`QB_LOG_JSON=1`),
metrics render in Prometheus text format without the prometheus_client
dependency, and Sentry initializes only when a DSN is configured *and*
sentry-sdk is installed (`pip install quantbot[monitoring]`).
"""

from __future__ import annotations

import json
import logging
import threading
import time
from typing import Any

logger = logging.getLogger("quantbot.observability")


# ------------------------------------------------------------------- logging


class JsonLogFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "ts": self.formatTime(record, "%Y-%m-%dT%H:%M:%S%z"),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        if record.exc_info and record.exc_info[0] is not None:
            payload["exception"] = self.formatException(record.exc_info)
        return json.dumps(payload, ensure_ascii=False)


def configure_logging(json_logs: bool = False, level: str = "INFO") -> None:
    """Root logging setup; call once at process start (CLI/web entrypoints)."""
    root = logging.getLogger()
    root.setLevel(getattr(logging, level.upper(), logging.INFO))
    handler = logging.StreamHandler()
    if json_logs:
        handler.setFormatter(JsonLogFormatter())
    else:
        handler.setFormatter(logging.Formatter("%(asctime)s %(name)s %(levelname)s %(message)s"))
    root.handlers = [handler]


# ------------------------------------------------------------------- metrics


def _label_key(labels: dict[str, str] | None) -> tuple[tuple[str, str], ...]:
    return tuple(sorted((labels or {}).items()))


def _label_text(labels: tuple[tuple[str, str], ...]) -> str:
    if not labels:
        return ""
    inner = ",".join(f'{name}="{value}"' for name, value in labels)
    return "{" + inner + "}"


class MetricsRegistry:
    """Thread-safe counters and duration summaries in Prometheus text format."""

    def __init__(self) -> None:
        self._counters: dict[str, dict[tuple[tuple[str, str], ...], float]] = {}
        self._summaries: dict[str, dict[tuple[tuple[str, str], ...], tuple[int, float]]] = {}
        self._lock = threading.Lock()
        self._started = time.time()

    def inc(self, name: str, labels: dict[str, str] | None = None, value: float = 1.0) -> None:
        key = _label_key(labels)
        with self._lock:
            series = self._counters.setdefault(name, {})
            series[key] = series.get(key, 0.0) + value

    def observe(self, name: str, seconds: float, labels: dict[str, str] | None = None) -> None:
        key = _label_key(labels)
        with self._lock:
            series = self._summaries.setdefault(name, {})
            count, total = series.get(key, (0, 0.0))
            series[key] = (count + 1, total + seconds)

    def render(self) -> str:
        lines: list[str] = [
            "# TYPE quantbot_uptime_seconds gauge",
            f"quantbot_uptime_seconds {time.time() - self._started:.1f}",
        ]
        with self._lock:
            for name in sorted(self._counters):
                lines.append(f"# TYPE {name} counter")
                for key, value in sorted(self._counters[name].items()):
                    lines.append(f"{name}{_label_text(key)} {value:g}")
            for name in sorted(self._summaries):
                lines.append(f"# TYPE {name} summary")
                for key, (count, total) in sorted(self._summaries[name].items()):
                    lines.append(f"{name}_count{_label_text(key)} {count}")
                    lines.append(f"{name}_sum{_label_text(key)} {total:.6f}")
        return "\n".join(lines) + "\n"


# ------------------------------------------------------------------- sentry


def init_sentry(dsn: str, environment: str = "development") -> bool:
    """Initialize Sentry if a DSN is set and the SDK is installed."""
    if not dsn:
        return False
    try:
        import sentry_sdk
    except ImportError:
        logger.warning("QB_SENTRY_DSN set but sentry-sdk is not installed (pip install quantbot[monitoring])")
        return False
    sentry_sdk.init(dsn=dsn, environment=environment, traces_sample_rate=0.0)
    logger.info("sentry error monitoring enabled (environment=%s)", environment)
    return True
