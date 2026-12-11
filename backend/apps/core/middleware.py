"""Request correlation ID, latency tracking, and structured safe logging middleware."""

from __future__ import annotations

import logging
import re
import time
import uuid
from collections.abc import Callable

from django.conf import settings
from django.http import HttpRequest, HttpResponse

from apps.core.observability import observability_collector

logger = logging.getLogger("logbridge.http")

_SAFE_CORRELATION_ID_RE = re.compile(r"^[A-Za-z0-9._-]{1,64}$")


def _extract_or_create_correlation_id(request: HttpRequest) -> str:
    candidate = (
        request.headers.get("X-Correlation-ID")
        or request.headers.get("X-Request-ID")
        or ""
    ).strip()
    if candidate and _SAFE_CORRELATION_ID_RE.match(candidate):
        return candidate
    return str(uuid.uuid4())


class RequestObservabilityMiddleware:
    """Attach X-Correlation-ID & X-Response-Time-Ms headers and record safe request telemetry."""

    def __init__(self, get_response: Callable[[HttpRequest], HttpResponse]) -> None:
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponse:
        correlation_id = _extract_or_create_correlation_id(request)
        request.correlation_id = correlation_id  # type: ignore[attr-defined]
        slow_threshold_ms = float(getattr(settings, "LOGBRIDGE_SLOW_REQUEST_MS", 1000.0))

        started = time.perf_counter()
        try:
            response = self.get_response(request)
        except Exception:
            duration_ms = (time.perf_counter() - started) * 1000.0
            observability_collector.record(
                method=request.method or "GET",
                path=request.path or "/",
                status_code=500,
                duration_ms=duration_ms,
                correlation_id=correlation_id,
                slow_threshold_ms=slow_threshold_ms,
            )
            logger.exception(
                "Unhandled request exception method=%s path=%s correlation_id=%s duration_ms=%.2f",
                request.method,
                request.path,
                correlation_id,
                duration_ms,
            )
            raise

        duration_ms = (time.perf_counter() - started) * 1000.0
        status_code = getattr(response, "status_code", 200)
        observability_collector.record(
            method=request.method or "GET",
            path=request.path or "/",
            status_code=status_code,
            duration_ms=duration_ms,
            correlation_id=correlation_id,
            slow_threshold_ms=slow_threshold_ms,
        )

        response["X-Correlation-ID"] = correlation_id
        response["X-Response-Time-Ms"] = f"{duration_ms:.2f}"

        if status_code >= 500:
            logger.error(
                "Server error response method=%s path=%s status=%s correlation_id=%s duration_ms=%.2f",
                request.method,
                request.path,
                status_code,
                correlation_id,
                duration_ms,
            )
        elif duration_ms >= slow_threshold_ms:
            logger.warning(
                "Slow request detected method=%s path=%s status=%s correlation_id=%s duration_ms=%.2f",
                request.method,
                request.path,
                status_code,
                correlation_id,
                duration_ms,
            )
        return response
