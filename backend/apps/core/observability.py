"""Bounded in-process runtime metrics & latency tracker for LogBridge platform observability."""

from __future__ import annotations

import threading
from collections import deque
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

_MAX_RECENT_SAMPLES = 500
_MAX_RECENT_EVENTS = 50


@dataclass(frozen=True, slots=True)
class RequestMetricSample:
    """Single sanitized HTTP request metric observation (never includes secrets/PII)."""

    timestamp: str
    method: str
    path_group: str
    status_code: int
    duration_ms: float
    correlation_id: str


def _normalize_path_group(path: str) -> str:
    """Collapse UUID/numeric segments into placeholders to keep cardinality strictly bounded."""
    parts = [segment for segment in (path or "/").split("/") if segment]
    normalized: list[str] = []
    for part in parts[:6]:
        if len(part) >= 32 and "-" in part:
            normalized.append(":id")
        elif part.isdigit():
            normalized.append(":n")
        else:
            normalized.append(part)
    return "/" + "/".join(normalized)


class RuntimeObservabilityCollector:
    """Thread-safe bounded collector for API latency, status rates, and slow/error counts."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._started_at = datetime.now(UTC)
        self._total_requests = 0
        self._client_error_requests = 0
        self._server_error_requests = 0
        self._slow_requests = 0
        self._latencies: deque[float] = deque(maxlen=_MAX_RECENT_SAMPLES)
        self._recent_incidents: deque[dict[str, Any]] = deque(maxlen=_MAX_RECENT_EVENTS)

    def record(
        self,
        *,
        method: str,
        path: str,
        status_code: int,
        duration_ms: float,
        correlation_id: str,
        slow_threshold_ms: float = 1000.0,
    ) -> None:
        rounded_ms = round(max(0.0, float(duration_ms)), 2)
        path_group = _normalize_path_group(path)
        now_iso = datetime.now(UTC).isoformat()

        with self._lock:
            self._total_requests += 1
            if 400 <= status_code < 500:
                self._client_error_requests += 1
            elif status_code >= 500:
                self._server_error_requests += 1

            is_slow = rounded_ms >= slow_threshold_ms
            if is_slow:
                self._slow_requests += 1

            self._latencies.append(rounded_ms)

            if status_code >= 500 or is_slow:
                self._recent_incidents.appendleft(
                    {
                        "timestamp": now_iso,
                        "method": method.upper()[:8],
                        "path_group": path_group,
                        "status_code": int(status_code),
                        "duration_ms": rounded_ms,
                        "correlation_id": correlation_id,
                        "kind": "server_error" if status_code >= 500 else "slow_request",
                    }
                )

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            samples = sorted(self._latencies)
            count = len(samples)
            if count == 0:
                avg_ms = 0.0
                p95_ms = 0.0
                max_ms = 0.0
            else:
                avg_ms = round(sum(samples) / count, 2)
                p95_idx = min(count - 1, max(0, int(round(0.95 * (count - 1)))))
                p95_ms = round(samples[p95_idx], 2)
                max_ms = round(samples[-1], 2)

            total = self._total_requests
            server_err_rate = (
                round((self._server_error_requests / total) * 100.0, 2) if total > 0 else 0.0
            )
            return {
                "process_started_at": self._started_at.isoformat(),
                "window_sample_size": count,
                "total_requests": total,
                "client_error_requests": self._client_error_requests,
                "server_error_requests": self._server_error_requests,
                "server_error_rate_pct": server_err_rate,
                "slow_requests": self._slow_requests,
                "avg_latency_ms": avg_ms,
                "p95_latency_ms": p95_ms,
                "max_latency_ms": max_ms,
                "recent_anomalies": list(self._recent_incidents)[:20],
            }

    def reset_for_tests(self) -> None:
        with self._lock:
            self._total_requests = 0
            self._client_error_requests = 0
            self._server_error_requests = 0
            self._slow_requests = 0
            self._latencies.clear()
            self._recent_incidents.clear()


observability_collector = RuntimeObservabilityCollector()
