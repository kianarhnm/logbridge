"""Phase 4.6 Advanced Observability, Golden Signals, Metrics Explorer, Tracing & Anomaly Engine.

Design invariants:
- Strictly tenant-isolated (404 on unknown org/service/env) and RBAC-scoped per
  `(Organization, Service, Environment)` prior to pagination/aggregation.
- Zero fabricated telemetry: missing signals always yield `status="unavailable"` and
  `null` values rather than synthetic zeros; healthy zero errors with observed traffic
  yields `error_rate_pct=0.0` with `status="available"`.
- Zero raw payload disclosure (`RawTelemetryRecord` is never returned).
- Statistical anomaly detection uses deterministic rolling mean, sample stddev,
  z-score, moving average, and day-over-day seasonal comparisons over persisted buckets,
  and explicitly labels findings as analytical signals distinct from confirmed incidents.
"""

from __future__ import annotations

import math
import re
import uuid
from collections import Counter, defaultdict
from datetime import datetime, timedelta
from typing import Any

from django.db.models import OuterRef, Q, Subquery
from django.http import Http404
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied, ValidationError

from apps.alerts.models import Alert
from apps.incidents.models import Incident
from apps.integrations.models import ServiceIntegration
from apps.organizations.models import Organization, OrganizationMembership
from apps.rbac.engine import ScopedPermissionEvaluator, has_permission
from apps.rbac.resource_access import ResourceAccessPolicy
from apps.services.dependency_engine import compute_services_health_map
from apps.services.models import (
    Environment,
    Service,
    ServiceDependency,
    ServiceDependencyHistory,
)
from apps.slos.engine import (
    _compute_counter_contributions,
    _extract_numeric_attr,
    _latency_to_ms,
    ensure_utc_aware,
)
from apps.slos.intelligence import _compute_forecast
from apps.slos.models import ServiceLevelObjective, SLOEvaluationSnapshot
from apps.telemetry.models import LogEvent, MetricPoint, MetricSeries, TraceSpan
from apps.telemetry.services import (
    _resolve_allowed_telemetry_environment_ids,
    _resolve_optional_telemetry_scope_filter,
)

OBSERVABILITY_RANGE_SPECS: dict[str, tuple[timedelta, int, str]] = {
    "1h": (timedelta(hours=1), 12, "%H:%M"),
    "6h": (timedelta(hours=6), 18, "%H:%M"),
    "24h": (timedelta(hours=24), 24, "%H:%M"),
    "7d": (timedelta(days=7), 28, "%m-%d %H:%M"),
    "30d": (timedelta(days=30), 30, "%m-%d"),
}
DEFAULT_OBSERVABILITY_RANGE = "24h"
MAX_OBSERVABILITY_LOOKBACK_DAYS = 30
MAX_POINTS_FETCH = 10000
MAX_LOG_SCAN = 2500
MAX_SPAN_SCAN = 2500

_LATENCY_MARKERS: tuple[str, ...] = ("latency", "duration", "response_time", "elapsed")
_LATENCY_UNITS: frozenset[str] = frozenset(
    {"ms", "millisecond", "milliseconds", "s", "sec", "second", "seconds", "us", "µs", "ns"}
)
_LATENCY_ATTR_KEYS: tuple[str, ...] = (
    "duration_ms",
    "latency_ms",
    "response_time_ms",
    "elapsed_ms",
)
_TRAFFIC_MARKERS: tuple[str, ...] = (
    "request",
    "requests",
    "throughput",
    "rps",
    "traffic",
    "invocations",
    "calls",
    "hits",
)
_ERROR_MARKERS: tuple[str, ...] = ("error", "errors", "5xx", "fault", "failure", "failed")
_SATURATION_GROUPS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("cpu", ("cpu", "processor", "load_average")),
    ("memory", ("memory", "mem.", "mem_", "heap", "rss", "ram")),
    ("disk", ("disk", "filesystem", "storage", "iops", "io_wait")),
    ("queue_pool", ("queue", "pool", "connection", "thread", "worker", "saturation", "utilization")),
)
_TRACE_ATTR_KEYS: tuple[str, ...] = ("otel.trace_id", "trace_id", "correlation_id")
_UUID_OR_HEX_RE = re.compile(
    r"\b(?:[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}|[0-9a-f]{16,64})\b",
    re.IGNORECASE,
)
_NUMBER_RE = re.compile(
    r"\b\d+(?:\.\d+)?(?=(?:ns|us|µs|ms|s|m|h|d|b|kb|mb|gb|tb)?\b)",
    re.IGNORECASE,
)


def parse_observability_window(
    *,
    range_key: str | None = None,
    since: datetime | None = None,
    until: datetime | None = None,
) -> tuple[str, datetime, datetime, int, str]:
    """Validate and resolve bounded observability window & bucketing geometry."""
    now = timezone.now()
    if since is not None or until is not None:
        resolved_until = ensure_utc_aware(until or now)
        resolved_since = ensure_utc_aware(since or (resolved_until - timedelta(hours=24)))
        if resolved_since >= resolved_until:
            raise ValidationError({"since": ["'since' must be earlier than 'until'."]})
        span = resolved_until - resolved_since
        if span > timedelta(days=MAX_OBSERVABILITY_LOOKBACK_DAYS):
            raise ValidationError(
                {"since": [f"Observability time window cannot exceed {MAX_OBSERVABILITY_LOOKBACK_DAYS} days."]}
            )
        if span <= timedelta(hours=2):
            buckets, fmt = 12, "%H:%M"
        elif span <= timedelta(hours=12):
            buckets, fmt = 18, "%H:%M"
        elif span <= timedelta(days=2):
            buckets, fmt = 24, "%H:%M"
        elif span <= timedelta(days=10):
            buckets, fmt = 28, "%m-%d %H:%M"
        else:
            buckets, fmt = 30, "%m-%d"
        return "custom", resolved_since, resolved_until, buckets, fmt

    cleaned = (range_key or DEFAULT_OBSERVABILITY_RANGE).strip().lower()
    if cleaned not in OBSERVABILITY_RANGE_SPECS:
        raise ValidationError(
            {"range": ["range must be one of: 1h, 6h, 24h, 7d, 30d."]}
        )
    delta, buckets, fmt = OBSERVABILITY_RANGE_SPECS[cleaned]
    return cleaned, now - delta, now, buckets, fmt


def _percentile(sorted_values: list[float], pct: float) -> float | None:
    if not sorted_values:
        return None
    if len(sorted_values) == 1:
        return float(sorted_values[0])
    rank = (pct / 100.0) * (len(sorted_values) - 1)
    lower = int(math.floor(rank))
    upper = int(math.ceil(rank))
    if lower == upper:
        return float(sorted_values[lower])
    fraction = rank - lower
    return float(
        sorted_values[lower] + (sorted_values[upper] - sorted_values[lower]) * fraction
    )


def _bucket_index(ts: datetime, window_start: datetime, step_seconds: float, bucket_count: int) -> int:
    idx = int((ts - window_start).total_seconds() // max(step_seconds, 1.0))
    return min(max(idx, 0), bucket_count - 1)


def _is_latency_series(series: MetricSeries) -> bool:
    name = (series.name or "").strip().lower()
    unit = (series.unit or "").strip().lower()
    if any(marker in name for marker in _LATENCY_MARKERS):
        return True
    return unit in _LATENCY_UNITS and "time" in name


def _is_error_series(series: MetricSeries) -> bool:
    name = (series.name or "").strip().lower()
    if any(marker in name for marker in _ERROR_MARKERS):
        return True
    attrs = series.attributes or {}
    status_val = str(attrs.get("status_class") or attrs.get("http.status_code") or "").lower()
    return status_val.startswith("5") or status_val == "error"


def _is_traffic_series(series: MetricSeries) -> bool:
    if _is_error_series(series) or _is_latency_series(series):
        return False
    name = (series.name or "").strip().lower()
    return any(marker in name for marker in _TRAFFIC_MARKERS)


def _saturation_category(series: MetricSeries) -> str | None:
    if series.metric_type != MetricSeries.MetricType.GAUGE:
        return None
    name = (series.name or "").strip().lower()
    for category, markers in _SATURATION_GROUPS:
        if any(marker in name for marker in markers):
            return category
    return None


def _normalize_error_signature(message: str) -> str:
    cleaned = _UUID_OR_HEX_RE.sub("<id>", (message or "").strip())
    cleaned = _NUMBER_RE.sub("<n>", cleaned)
    return " ".join(cleaned.split())[:140]


def _extract_trace_id_from_attrs(attrs: Any) -> str:
    if not isinstance(attrs, dict):
        return ""
    for key in _TRACE_ATTR_KEYS:
        val = attrs.get(key)
        if isinstance(val, str) and val.strip():
            return val.strip().lower()[:64]
    return ""


def _resolve_active_membership_and_scope(
    *,
    organization: Organization,
    actor: Any,
    service_id: uuid.UUID | None,
    environment_id: uuid.UUID | None,
) -> tuple[OrganizationMembership, Service | None, Environment | None]:
    membership = OrganizationMembership.objects.filter(
        organization=organization,
        user=actor,
        status=OrganizationMembership.Status.ACTIVE,
    ).first()
    if membership is None:
        raise Http404("Organization not found.")
    filter_service, filter_env = _resolve_optional_telemetry_scope_filter(
        organization=organization,
        actor=actor,
        service_id=service_id,
        environment_id=environment_id,
    )
    return membership, filter_service, filter_env


def _permitted_signal_env_ids(
    *,
    organization: Organization,
    actor: Any,
    permission_code: str,
    filter_service: Service | None,
    filter_env: Environment | None,
    resource_access_policy: ResourceAccessPolicy | None,
    permission_evaluator: ScopedPermissionEvaluator | None = None,
) -> tuple[bool, list[uuid.UUID]]:
    """Return `(is_authorized_for_signal, env_ids)` without raising when another signal may succeed."""
    try:
        env_ids = _resolve_allowed_telemetry_environment_ids(
            actor=actor,
            organization=organization,
            permission_code=permission_code,
            filter_service=filter_service,
            filter_env=filter_env,
            resource_access_policy=resource_access_policy,
            permission_evaluator=permission_evaluator,
        )
        return True, env_ids
    except PermissionDenied:
        return False, []


def _build_permitted_scope_q(
    *,
    organization: Organization,
    actor: Any,
    permission_code: str,
    service_ids: set[uuid.UUID],
    filter_env: Environment | None,
    resource_access_policy: ResourceAccessPolicy | None,
    permission_evaluator: ScopedPermissionEvaluator | None = None,
    preloaded_services: list[Service] | None = None,
    preloaded_envs: list[Environment] | None = None,
) -> Q | None:
    """Build a SQL Q predicate restricting (service, environment) rows to permitted scopes."""
    if not service_ids:
        return None
    if preloaded_services is not None:
        services = [svc for svc in preloaded_services if svc.id in service_ids]
    else:
        services = list(Service.objects.filter(organization=organization, pk__in=service_ids))
    if not services:
        return None

    use_eval = (
        permission_evaluator is not None
        and permission_evaluator.user == actor
        and permission_evaluator.organization.pk == organization.pk
    )

    def _can(resource: Service, environment: Environment | None = None) -> bool:
        if use_eval:
            assert permission_evaluator is not None
            return permission_evaluator.has_permission(
                permission_code,
                resource=resource,
                environment=environment,
            )
        return has_permission(
            actor,
            permission_code,
            organization,
            resource=resource,
            environment=environment,
            resource_access_policy=resource_access_policy,
        )

    svc_allowed_ids = [svc.id for svc in services if _can(svc, None)]
    target_service_ids = {svc.id for svc in services}
    if preloaded_envs is not None:
        env_candidates = [
            env
            for env in preloaded_envs
            if env.service_id in target_service_ids
            and (filter_env is None or env.id == filter_env.id)
        ]
    else:
        env_qs = Environment.objects.select_related("service").filter(
            service_id__in=target_service_ids
        )
        if filter_env is not None:
            env_qs = env_qs.filter(pk=filter_env.id)
        env_candidates = list(env_qs)
    env_allowed_ids = [env.id for env in env_candidates if _can(env.service, env)]
    scoped_svc_ids = (
        [sid for sid in svc_allowed_ids if sid == filter_env.service_id]
        if filter_env is not None
        else svc_allowed_ids
    )
    scope_q = Q()
    has_clause = False
    if scoped_svc_ids:
        scope_q |= Q(service_id__in=scoped_svc_ids, environment_id__isnull=True)
        has_clause = True
    if env_allowed_ids:
        scope_q |= Q(environment_id__in=env_allowed_ids)
        has_clause = True
    return scope_q if has_clause else None


def _compute_golden_signals_for_env_scope(
    *,
    organization: Organization,
    metrics_allowed: bool,
    metrics_env_ids: list[uuid.UUID],
    logs_allowed: bool,
    logs_env_ids: list[uuid.UUID],
    window_start: datetime,
    window_end: datetime,
    bucket_count: int,
    label_fmt: str,
) -> dict[str, Any]:
    total_seconds = max((window_end - window_start).total_seconds(), 1.0)
    step_seconds = total_seconds / bucket_count
    step_delta = timedelta(seconds=step_seconds)

    bucket_latency_samples: list[list[float]] = [[] for _ in range(bucket_count)]
    bucket_traffic_metric: list[float] = [0.0] * bucket_count
    bucket_error_metric: list[float] = [0.0] * bucket_count
    bucket_saturation_vals: list[list[float]] = [[] for _ in range(bucket_count)]
    bucket_log_total: list[int] = [0] * bucket_count
    bucket_log_errors: list[int] = [0] * bucket_count
    bucket_span_total: list[int] = [0] * bucket_count
    bucket_span_errors: list[int] = [0] * bucket_count

    latency_metric_samples: list[float] = []
    latency_span_samples: list[float] = []
    latency_log_samples: list[float] = []

    traffic_metric_total = 0.0
    traffic_metric_seen = False
    error_metric_total = 0.0
    error_metric_seen = False

    saturation_series_count = 0
    saturation_sample_count = 0
    saturation_by_dim: dict[str, list[float]] = defaultdict(list)
    saturation_units: dict[str, str] = {}

    if metrics_allowed and metrics_env_ids:
        candidate_series = list(
            MetricSeries.objects.filter(
                organization=organization,
                environment_id__in=metrics_env_ids,
            )
        )
        latency_series_ids: list[uuid.UUID] = []
        traffic_series_map: dict[uuid.UUID, MetricSeries] = {}
        error_series_map: dict[uuid.UUID, MetricSeries] = {}
        sat_series_map: dict[uuid.UUID, tuple[MetricSeries, str]] = {}

        for s in candidate_series:
            if s.metric_type == MetricSeries.MetricType.GAUGE and _is_latency_series(s):
                latency_series_ids.append(s.id)
            if _is_traffic_series(s):
                traffic_series_map[s.id] = s
            if _is_error_series(s):
                error_series_map[s.id] = s
            sat_cat = _saturation_category(s)
            if sat_cat is not None:
                sat_series_map[s.id] = (s, sat_cat)

        all_target_series_ids = (
            set(latency_series_ids)
            | set(traffic_series_map.keys())
            | set(error_series_map.keys())
            | set(sat_series_map.keys())
        )
        points_by_series: dict[uuid.UUID, list[MetricPoint]] = defaultdict(list)
        if all_target_series_ids:
            pts = list(
                MetricPoint.objects.select_related("series")
                .filter(
                    organization=organization,
                    series_id__in=all_target_series_ids,
                    timestamp__gte=window_start,
                    timestamp__lte=window_end,
                )
                .order_by("timestamp", "created_at")[:MAX_POINTS_FETCH]
            )
            for pt in pts:
                points_by_series[pt.series_id].append(pt)

        # Latency from metric gauges
        for sid in latency_series_ids:
            for pt in points_by_series.get(sid, ()):
                ms_val = _latency_to_ms(pt.value, pt.series.unit)
                if ms_val is not None:
                    latency_metric_samples.append(ms_val)
                    b_idx = _bucket_index(pt.timestamp, window_start, step_seconds, bucket_count)
                    bucket_latency_samples[b_idx].append(ms_val)

        # Traffic & Error counters/gauges
        counter_series_map: dict[uuid.UUID, MetricSeries] = {
            **traffic_series_map,
            **error_series_map,
        }
        cumulative_ids = [
            sid
            for sid, s in counter_series_map.items()
            if s.metric_type == MetricSeries.MetricType.SUM
            and (
                s.temporality == MetricSeries.Temporality.CUMULATIVE
                or (
                    s.temporality == MetricSeries.Temporality.UNSPECIFIED
                    and s.is_monotonic
                )
            )
        ]
        prior_by_series: dict[uuid.UUID, MetricPoint] = {}
        if cumulative_ids:
            # Batched subquery lookup for cumulative counter baselines before window_start
            latest_prior_subq = Subquery(
                MetricPoint.objects.filter(
                    organization=organization,
                    series_id=OuterRef("pk"),
                    timestamp__lt=window_start,
                )
                .order_by("-timestamp", "-created_at", "-id")
                .values("id")[:1]
            )
            prior_pt_ids = list(
                MetricSeries.objects.filter(organization=organization, pk__in=cumulative_ids)
                .annotate(prior_pt_id=latest_prior_subq)
                .values_list("prior_pt_id", flat=True)
            )
            valid_prior_ids = [pid for pid in prior_pt_ids if pid is not None]
            if valid_prior_ids:
                for pt in MetricPoint.objects.filter(
                    organization=organization,
                    pk__in=valid_prior_ids,
                ):
                    prior_by_series[pt.series_id] = pt

        for sid, s in traffic_series_map.items():
            pts = points_by_series.get(sid, [])
            if not pts:
                continue
            if s.metric_type == MetricSeries.MetricType.SUM:
                contribs, skipped = _compute_counter_contributions(
                    series=s,
                    window_points=pts,
                    prior_point=prior_by_series.get(sid),
                    window_start=window_start,
                )
                if skipped < len(pts):
                    traffic_metric_seen = True
                for ts, val in contribs:
                    traffic_metric_total += val
                    b_idx = _bucket_index(ts, window_start, step_seconds, bucket_count)
                    bucket_traffic_metric[b_idx] += val
            else:
                for pt in pts:
                    if (
                        not isinstance(pt.value, bool)
                        and isinstance(pt.value, int | float)
                        and math.isfinite(float(pt.value))
                        and float(pt.value) >= 0.0
                    ):
                        fval = float(pt.value)
                        traffic_metric_seen = True
                        traffic_metric_total += fval
                        b_idx = _bucket_index(pt.timestamp, window_start, step_seconds, bucket_count)
                        bucket_traffic_metric[b_idx] += fval

        for sid, s in error_series_map.items():
            pts = points_by_series.get(sid, [])
            if not pts:
                continue
            if s.metric_type == MetricSeries.MetricType.SUM:
                contribs, skipped = _compute_counter_contributions(
                    series=s,
                    window_points=pts,
                    prior_point=prior_by_series.get(sid),
                    window_start=window_start,
                )
                if skipped < len(pts):
                    error_metric_seen = True
                for ts, val in contribs:
                    error_metric_total += val
                    b_idx = _bucket_index(ts, window_start, step_seconds, bucket_count)
                    bucket_error_metric[b_idx] += val
            else:
                for pt in pts:
                    if (
                        not isinstance(pt.value, bool)
                        and isinstance(pt.value, int | float)
                        and math.isfinite(float(pt.value))
                        and float(pt.value) >= 0.0
                    ):
                        fval = float(pt.value)
                        error_metric_seen = True
                        error_metric_total += fval
                        b_idx = _bucket_index(pt.timestamp, window_start, step_seconds, bucket_count)
                        bucket_error_metric[b_idx] += fval

        # Saturation gauges
        for sid, (s, cat) in sat_series_map.items():
            pts = points_by_series.get(sid, [])
            if not pts:
                continue
            valid_vals = [
                (pt.timestamp, float(pt.value))
                for pt in pts
                if not isinstance(pt.value, bool)
                and isinstance(pt.value, int | float)
                and math.isfinite(float(pt.value))
                and float(pt.value) >= 0.0
            ]
            if not valid_vals:
                continue
            saturation_series_count += 1
            unit_lower = (s.unit or "").strip().lower()
            # Normalize fractional ratio series ("ratio", or unit "1" bounded in 0..1) consistently into %
            scale_to_pct = unit_lower == "ratio" or (
                unit_lower == "1" and max(v for _, v in valid_vals) <= 1.0
            )
            effective_unit = "%" if scale_to_pct else (s.unit or "")
            saturation_units.setdefault(cat, effective_unit)
            for ts, raw_val in valid_vals:
                val = raw_val * 100.0 if scale_to_pct else raw_val
                saturation_sample_count += 1
                saturation_by_dim[cat].append(val)
                b_idx = _bucket_index(ts, window_start, step_seconds, bucket_count)
                bucket_saturation_vals[b_idx].append(val)

    # Trace spans (authorized if logs_allowed or metrics_allowed on those envs)
    trace_env_ids = sorted(set(metrics_env_ids if metrics_allowed else []) | set(logs_env_ids if logs_allowed else []))
    spans_total = 0
    spans_errors = 0
    if trace_env_ids:
        for started_at, dur_ms, st_code in (
            TraceSpan.objects.filter(
                organization=organization,
                environment_id__in=trace_env_ids,
                started_at__gte=window_start,
                started_at__lte=window_end,
            )
            .order_by("-started_at")
            .values_list("started_at", "duration_ms", "status_code")[:MAX_SPAN_SCAN]
        ):
            spans_total += 1
            b_idx = _bucket_index(started_at, window_start, step_seconds, bucket_count)
            bucket_span_total[b_idx] += 1
            if st_code == TraceSpan.StatusCode.ERROR:
                spans_errors += 1
                bucket_span_errors[b_idx] += 1
            if (
                not isinstance(dur_ms, bool)
                and isinstance(dur_ms, int | float)
                and math.isfinite(float(dur_ms))
                and float(dur_ms) >= 0.0
            ):
                latency_span_samples.append(float(dur_ms))
                if not latency_metric_samples:
                    bucket_latency_samples[b_idx].append(float(dur_ms))

    # Log events (counts + error rates + duration fallback)
    logs_total = 0
    logs_errors = 0
    if logs_allowed and logs_env_ids:
        for occurred_at, sev, attrs in (
            LogEvent.objects.filter(
                organization=organization,
                environment_id__in=logs_env_ids,
                occurred_at__gte=window_start,
                occurred_at__lte=window_end,
            )
            .order_by("-occurred_at")
            .values_list("occurred_at", "severity", "attributes")[:MAX_LOG_SCAN]
        ):
            logs_total += 1
            b_idx = _bucket_index(occurred_at, window_start, step_seconds, bucket_count)
            bucket_log_total[b_idx] += 1
            if sev in {LogEvent.Severity.ERROR, LogEvent.Severity.CRITICAL}:
                logs_errors += 1
                bucket_log_errors[b_idx] += 1
            for attr_key in _LATENCY_ATTR_KEYS:
                val = _extract_numeric_attr(attrs, attr_key)
                if val is not None:
                    latency_log_samples.append(val)
                    if not latency_metric_samples and not latency_span_samples:
                        bucket_latency_samples[b_idx].append(val)
                    break

    # Resolve canonical Golden Signals without fabricating zeros for unavailable signals
    if latency_metric_samples:
        lat_samples = latency_metric_samples
        lat_source = "metrics"
    elif latency_span_samples:
        lat_samples = latency_span_samples
        lat_source = "traces"
    elif latency_log_samples:
        lat_samples = latency_log_samples
        lat_source = "logs"
    else:
        lat_samples = []
        lat_source = "none"

    lat_sorted = sorted(lat_samples)
    if lat_sorted:
        latency_signal: dict[str, Any] = {
            "status": "available",
            "source": lat_source,
            "sample_count": len(lat_sorted),
            "avg_ms": round(sum(lat_sorted) / len(lat_sorted), 2),
            "p50_ms": round(_percentile(lat_sorted, 50.0) or 0.0, 2),
            "p95_ms": round(_percentile(lat_sorted, 95.0) or 0.0, 2),
            "p99_ms": round(_percentile(lat_sorted, 99.0) or 0.0, 2),
            "max_ms": round(lat_sorted[-1], 2),
        }
    else:
        latency_signal = {
            "status": "unavailable" if (metrics_allowed or logs_allowed) else "permission_denied",
            "source": "none",
            "sample_count": 0,
            "avg_ms": None,
            "p50_ms": None,
            "p95_ms": None,
            "p99_ms": None,
            "max_ms": None,
        }

    window_minutes = max(total_seconds / 60.0, 1.0)
    if traffic_metric_seen:
        traffic_total = traffic_metric_total
        traffic_source = "metrics"
    elif spans_total > 0:
        traffic_total = float(spans_total)
        traffic_source = "traces"
    elif logs_total > 0:
        traffic_total = float(logs_total)
        traffic_source = "logs"
    else:
        traffic_total = 0.0
        traffic_source = "none"

    if traffic_source != "none":
        traffic_signal: dict[str, Any] = {
            "status": "available",
            "source": traffic_source,
            "total_requests_or_events": round(traffic_total, 2),
            "rate_per_minute": round(traffic_total / window_minutes, 3),
        }
    else:
        traffic_signal = {
            "status": "unavailable" if (metrics_allowed or logs_allowed) else "permission_denied",
            "source": "none",
            "total_requests_or_events": None,
            "rate_per_minute": None,
        }

    # Error rate preserves real 0.0% when traffic/logs/spans were actually observed with 0 errors
    if error_metric_seen and traffic_metric_seen and traffic_metric_total > 0:
        err_rate_pct: float | None = round(
            min(100.0, max(0.0, (error_metric_total / traffic_metric_total) * 100.0)), 2
        )
        err_total = round(error_metric_total, 2)
        err_denominator = round(traffic_metric_total, 2)
        err_source = "metrics"
    elif logs_total > 0:
        err_rate_pct = round((logs_errors / logs_total) * 100.0, 2)
        err_total = logs_errors
        err_denominator = logs_total
        err_source = "logs"
    elif spans_total > 0:
        err_rate_pct = round((spans_errors / spans_total) * 100.0, 2)
        err_total = spans_errors
        err_denominator = spans_total
        err_source = "traces"
    else:
        err_rate_pct = None
        err_total = None
        err_denominator = 0
        err_source = "none"

    error_rate_signal: dict[str, Any] = {
        "status": (
            "available"
            if err_rate_pct is not None
            else ("unavailable" if (metrics_allowed or logs_allowed) else "permission_denied")
        ),
        "source": err_source,
        "error_rate_pct": err_rate_pct,
        "error_count": err_total,
        "total_observed": err_denominator,
    }

    if saturation_sample_count > 0:
        all_sat_vals = [v for vals in saturation_by_dim.values() for v in vals]
        dim_breakdown = {
            dim: {
                "avg": round(sum(vals) / len(vals), 2),
                "peak": round(max(vals), 2),
                "unit": saturation_units.get(dim, ""),
                "sample_count": len(vals),
            }
            for dim, vals in sorted(saturation_by_dim.items())
            if vals
        }
        saturation_signal: dict[str, Any] = {
            "status": "available",
            "source": "metrics",
            "series_count": saturation_series_count,
            "sample_count": saturation_sample_count,
            "avg_value": round(sum(all_sat_vals) / len(all_sat_vals), 2),
            "peak_value": round(max(all_sat_vals), 2),
            "dimensions": dim_breakdown,
        }
    else:
        saturation_signal = {
            "status": "unavailable" if metrics_allowed else "permission_denied",
            "source": "none",
            "series_count": 0,
            "sample_count": 0,
            "avg_value": None,
            "peak_value": None,
            "dimensions": {},
        }

    timeline: list[dict[str, Any]] = []
    for idx in range(bucket_count):
        b_start = window_start + (step_delta * idx)
        b_end = window_end if idx == bucket_count - 1 else (window_start + (step_delta * (idx + 1)))

        lat_b = sorted(bucket_latency_samples[idx])
        b_lat_avg = round(sum(lat_b) / len(lat_b), 2) if lat_b else None
        b_lat_p95 = round(_percentile(lat_b, 95.0) or 0.0, 2) if lat_b else None

        if traffic_source == "metrics":
            b_traffic = round(bucket_traffic_metric[idx], 2)
        elif traffic_source == "traces":
            b_traffic = float(bucket_span_total[idx])
        else:
            b_traffic = float(bucket_log_total[idx])

        if err_source == "metrics":
            b_err_cnt = round(bucket_error_metric[idx], 2)
            b_err_rate = (
                round(min(100.0, (bucket_error_metric[idx] / bucket_traffic_metric[idx]) * 100.0), 2)
                if bucket_traffic_metric[idx] > 0
                else None
            )
        elif err_source == "logs":
            b_err_cnt = bucket_log_errors[idx]
            b_err_rate = (
                round((bucket_log_errors[idx] / bucket_log_total[idx]) * 100.0, 2)
                if bucket_log_total[idx] > 0
                else None
            )
        elif err_source == "traces":
            b_err_cnt = bucket_span_errors[idx]
            b_err_rate = (
                round((bucket_span_errors[idx] / bucket_span_total[idx]) * 100.0, 2)
                if bucket_span_total[idx] > 0
                else None
            )
        else:
            b_err_cnt = 0
            b_err_rate = None

        sat_b = bucket_saturation_vals[idx]
        b_sat_avg = round(sum(sat_b) / len(sat_b), 2) if sat_b else None
        has_tel = bool(
            lat_b
            or bucket_traffic_metric[idx] > 0
            or bucket_log_total[idx] > 0
            or bucket_span_total[idx] > 0
            or sat_b
        )

        timeline.append(
            {
                "bucket_start": b_start.isoformat(),
                "bucket_end": b_end.isoformat(),
                "label": b_start.strftime(label_fmt),
                "has_telemetry": has_tel,
                "latency_avg_ms": b_lat_avg,
                "latency_p95_ms": b_lat_p95,
                "traffic_count": b_traffic if (has_tel and traffic_source != "none") else None,
                "error_count": b_err_cnt if (has_tel and err_source != "none") else None,
                "error_rate_pct": b_err_rate,
                "saturation_avg": b_sat_avg,
            }
        )

    return {
        "window": {
            "since": window_start.isoformat(),
            "until": window_end.isoformat(),
            "bucket_count": bucket_count,
            "bucket_seconds": int(round(step_seconds)),
        },
        "signals": {
            "latency": latency_signal,
            "traffic": traffic_signal,
            "error_rate": error_rate_signal,
            "saturation": saturation_signal,
        },
        "timeline": timeline,
    }


def get_golden_signals(
    *,
    organization: Organization,
    actor: Any,
    service_id: uuid.UUID | None = None,
    environment_id: uuid.UUID | None = None,
    range_key: str | None = None,
    since: datetime | None = None,
    until: datetime | None = None,
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> dict[str, Any]:
    """Return Golden Signals (Latency, Traffic, Error Rate, Saturation) for permitted scope."""
    _, filter_service, filter_env = _resolve_active_membership_and_scope(
        organization=organization,
        actor=actor,
        service_id=service_id,
        environment_id=environment_id,
    )
    resolved_range, window_start, window_end, bucket_count, label_fmt = parse_observability_window(
        range_key=range_key,
        since=since,
        until=until,
    )

    metrics_allowed, metrics_env_ids = _permitted_signal_env_ids(
        organization=organization,
        actor=actor,
        permission_code="telemetry.metrics.view",
        filter_service=filter_service,
        filter_env=filter_env,
        resource_access_policy=resource_access_policy,
    )
    logs_allowed, logs_env_ids = _permitted_signal_env_ids(
        organization=organization,
        actor=actor,
        permission_code="telemetry.logs.view",
        filter_service=filter_service,
        filter_env=filter_env,
        resource_access_policy=resource_access_policy,
    )

    if not metrics_allowed and not logs_allowed:
        raise PermissionDenied(
            detail="Missing required telemetry view permission ('telemetry.metrics.view' or 'telemetry.logs.view').",
            code="permission_denied",
        )

    payload = _compute_golden_signals_for_env_scope(
        organization=organization,
        metrics_allowed=metrics_allowed,
        metrics_env_ids=metrics_env_ids,
        logs_allowed=logs_allowed,
        logs_env_ids=logs_env_ids,
        window_start=window_start,
        window_end=window_end,
        bucket_count=bucket_count,
        label_fmt=label_fmt,
    )
    payload["range"] = resolved_range
    payload["scope"] = {
        "service_id": str(filter_service.id) if filter_service else None,
        "service_slug": filter_service.slug if filter_service else None,
        "environment_id": str(filter_env.id) if filter_env else None,
        "environment_slug": filter_env.slug if filter_env else None,
    }
    return payload


def _aggregate_bucket_values(values: list[float], agg: str) -> float | None:
    if not values:
        return None
    if agg == "min":
        return round(min(values), 4)
    if agg == "max":
        return round(max(values), 4)
    if agg == "sum":
        return round(sum(values), 4)
    if agg == "count":
        return float(len(values))
    if agg == "last":
        return round(values[-1], 4)
    return round(sum(values) / len(values), 4)


def explore_metrics(
    *,
    organization: Organization,
    actor: Any,
    service_id: uuid.UUID | None = None,
    environment_id: uuid.UUID | None = None,
    series_id: uuid.UUID | None = None,
    metric_name: str | None = None,
    aggregation: str = "avg",
    group_by: str = "series",
    range_key: str | None = None,
    since: datetime | None = None,
    until: datetime | None = None,
    compare_previous: bool = False,
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> dict[str, Any]:
    """Interactive time-bucketed metrics explorer with grouping and historical comparison."""
    _, filter_service, filter_env = _resolve_active_membership_and_scope(
        organization=organization,
        actor=actor,
        service_id=service_id,
        environment_id=environment_id,
    )

    agg = (aggregation or "avg").strip().lower()
    if agg not in {"avg", "min", "max", "sum", "count", "last"}:
        raise ValidationError(
            {"aggregation": ["aggregation must be one of: avg, min, max, sum, count, last."]}
        )

    cleaned_group = (group_by or "series").strip()
    if cleaned_group not in {"none", "series", "service", "environment"} and not cleaned_group.startswith("attribute:"):
        raise ValidationError(
            {"group_by": ["group_by must be none, series, service, environment, or attribute:<key>."]}
        )
    group_attr_key = cleaned_group.split(":", 1)[1].strip() if cleaned_group.startswith("attribute:") else ""
    if cleaned_group.startswith("attribute:") and not group_attr_key:
        raise ValidationError(
            {"group_by": ["group_by 'attribute:<key>' requires a non-empty attribute key."]}
        )

    resolved_range, window_start, window_end, bucket_count, label_fmt = parse_observability_window(
        range_key=range_key,
        since=since,
        until=until,
    )

    allowed_env_ids = _resolve_allowed_telemetry_environment_ids(
        actor=actor,
        organization=organization,
        permission_code="telemetry.metrics.view",
        filter_service=filter_service,
        filter_env=filter_env,
        resource_access_policy=resource_access_policy,
    )

    available_series: list[MetricSeries] = []
    if allowed_env_ids:
        qs = (
            MetricSeries.objects.select_related("service", "environment")
            .filter(organization=organization, environment_id__in=allowed_env_ids)
            .order_by("name", "-last_point_at")
        )
        if series_id is not None:
            target = qs.filter(pk=series_id).first()
            if target is None:
                # Check if series exists in org to differentiate 403 (forbidden) vs 404 (outside filter/missing)
                exists_other = (
                    MetricSeries.objects.select_related("service", "environment")
                    .filter(organization=organization, pk=series_id)
                    .first()
                )
                if exists_other is not None and not has_permission(
                    actor,
                    "telemetry.metrics.view",
                    organization,
                    resource=exists_other.service,
                    environment=exists_other.environment,
                    resource_access_policy=resource_access_policy,
                ):
                    raise PermissionDenied(
                        detail="Missing required permission 'telemetry.metrics.view' for target series.",
                        code="permission_denied",
                    )
                raise Http404("Metric series not found.")
            available_series = [target]
        else:
            if metric_name:
                qs = qs.filter(name=metric_name.strip())
            available_series = list(qs[:50])

    total_seconds = max((window_end - window_start).total_seconds(), 1.0)
    step_seconds = total_seconds / bucket_count
    step_delta = timedelta(seconds=step_seconds)

    if not available_series:
        return {
            "status": "unavailable",
            "range": resolved_range,
            "window": {
                "since": window_start.isoformat(),
                "until": window_end.isoformat(),
                "bucket_count": bucket_count,
                "bucket_seconds": int(round(step_seconds)),
            },
            "aggregation": agg,
            "group_by": cleaned_group,
            "matched_series": [],
            "groups": [],
            "summary": {
                "point_count": 0,
                "min": None,
                "max": None,
                "avg": None,
                "sum": None,
                "latest": None,
            },
            "comparison": {
                "enabled": compare_previous,
                "status": "unavailable" if compare_previous else "disabled",
                "previous_avg": None,
                "delta_pct": None,
            },
        }

    series_by_id = {s.id: s for s in available_series}
    points = list(
        MetricPoint.objects.filter(
            organization=organization,
            series_id__in=series_by_id.keys(),
            timestamp__gte=window_start,
            timestamp__lte=window_end,
        )
        .order_by("timestamp", "created_at")[:MAX_POINTS_FETCH]
    )

    def _group_label(s: MetricSeries) -> str:
        if cleaned_group == "none":
            return s.name if not metric_name else metric_name.strip()
        if cleaned_group == "service":
            return s.service.slug
        if cleaned_group == "environment":
            return f"{s.service.slug}/{s.environment.slug}"
        if cleaned_group.startswith("attribute:"):
            raw = (s.attributes or {}).get(group_attr_key)
            return f"{group_attr_key}={raw}" if raw is not None else f"{group_attr_key}=<unset>"
        attr_summary = ", ".join(f"{k}={v}" for k, v in sorted((s.attributes or {}).items())[:2])
        suffix = f" ({attr_summary})" if attr_summary else ""
        return f"{s.name} [{s.service.slug}/{s.environment.slug}]{suffix}"

    grouped_buckets: dict[str, list[list[float]]] = defaultdict(
        lambda: [[] for _ in range(bucket_count)]
    )
    grouped_values: dict[str, list[float]] = defaultdict(list)
    grouped_unit: dict[str, str] = {}
    all_values: list[float] = []

    for pt in points:
        if (
            isinstance(pt.value, bool)
            or not isinstance(pt.value, int | float)
            or not math.isfinite(float(pt.value))
        ):
            continue
        s = series_by_id[pt.series_id]
        g_label = _group_label(s)
        grouped_unit.setdefault(g_label, s.unit or "")
        b_idx = _bucket_index(pt.timestamp, window_start, step_seconds, bucket_count)
        grouped_buckets[g_label][b_idx].append(float(pt.value))
        grouped_values[g_label].append(float(pt.value))
        all_values.append(float(pt.value))

    groups_payload: list[dict[str, Any]] = []
    for g_label in sorted(grouped_buckets.keys()):
        b_lists = grouped_buckets[g_label]
        vals = grouped_values[g_label]
        buckets_out = []
        for idx in range(bucket_count):
            b_start = window_start + (step_delta * idx)
            b_end = window_end if idx == bucket_count - 1 else (window_start + (step_delta * (idx + 1)))
            b_vals = b_lists[idx]
            buckets_out.append(
                {
                    "bucket_start": b_start.isoformat(),
                    "bucket_end": b_end.isoformat(),
                    "label": b_start.strftime(label_fmt),
                    "value": _aggregate_bucket_values(b_vals, agg),
                    "sample_count": len(b_vals),
                }
            )
        groups_payload.append(
            {
                "group_key": g_label,
                "unit": grouped_unit.get(g_label, ""),
                "sample_count": len(vals),
                "min": round(min(vals), 4) if vals else None,
                "max": round(max(vals), 4) if vals else None,
                "avg": round(sum(vals) / len(vals), 4) if vals else None,
                "latest": round(vals[-1], 4) if vals else None,
                "buckets": buckets_out,
            }
        )

    current_avg = (sum(all_values) / len(all_values)) if all_values else None
    comparison_payload: dict[str, Any] = {
        "enabled": compare_previous,
        "status": "disabled",
        "previous_avg": None,
        "delta_pct": None,
    }
    if compare_previous:
        prev_start = window_start - (window_end - window_start)
        prev_vals = [
            float(v)
            for v in MetricPoint.objects.filter(
                organization=organization,
                series_id__in=series_by_id.keys(),
                timestamp__gte=prev_start,
                timestamp__lt=window_start,
            )
            .order_by("timestamp")
            .values_list("value", flat=True)[:MAX_POINTS_FETCH]
            if not isinstance(v, bool) and isinstance(v, int | float) and math.isfinite(float(v))
        ]
        if prev_vals and current_avg is not None:
            prev_avg = sum(prev_vals) / len(prev_vals)
            delta_pct = (
                round(((current_avg - prev_avg) / abs(prev_avg)) * 100.0, 2)
                if abs(prev_avg) > 1e-9
                else None
            )
            comparison_payload = {
                "enabled": True,
                "status": "available",
                "previous_since": prev_start.isoformat(),
                "previous_until": window_start.isoformat(),
                "previous_point_count": len(prev_vals),
                "previous_avg": round(prev_avg, 4),
                "delta_pct": delta_pct,
            }
        else:
            comparison_payload = {
                "enabled": True,
                "status": "insufficient_prior_data",
                "previous_since": prev_start.isoformat(),
                "previous_until": window_start.isoformat(),
                "previous_point_count": len(prev_vals),
                "previous_avg": None,
                "delta_pct": None,
            }

    return {
        "status": "available" if all_values else "unavailable",
        "range": resolved_range,
        "window": {
            "since": window_start.isoformat(),
            "until": window_end.isoformat(),
            "bucket_count": bucket_count,
            "bucket_seconds": int(round(step_seconds)),
        },
        "aggregation": agg,
        "group_by": cleaned_group,
        "matched_series": [
            {
                "id": str(s.id),
                "name": s.name,
                "unit": s.unit,
                "metric_type": s.metric_type,
                "temporality": s.temporality,
                "service_id": str(s.service_id),
                "service_slug": s.service.slug,
                "environment_id": str(s.environment_id),
                "environment_slug": s.environment.slug,
                "attributes": s.attributes,
                "last_value": s.last_value,
                "last_point_at": s.last_point_at.isoformat() if s.last_point_at else None,
            }
            for s in available_series
        ],
        "groups": groups_payload,
        "summary": {
            "point_count": len(all_values),
            "min": round(min(all_values), 4) if all_values else None,
            "max": round(max(all_values), 4) if all_values else None,
            "avg": round(current_avg, 4) if current_avg is not None else None,
            "sum": round(sum(all_values), 4) if all_values else None,
            "latest": round(all_values[-1], 4) if all_values else None,
        },
        "comparison": comparison_payload,
    }


def get_log_intelligence(
    *,
    organization: Organization,
    actor: Any,
    service_id: uuid.UUID | None = None,
    environment_id: uuid.UUID | None = None,
    severity: str | None = None,
    event_type: str | None = None,
    source: str | None = None,
    trace_id: str | None = None,
    search: str | None = None,
    range_key: str | None = None,
    since: datetime | None = None,
    until: datetime | None = None,
    limit: int = 100,
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> dict[str, Any]:
    """Search sanitized logs with severity breakdown, error spikes, and correlated alerts/incidents."""
    _, filter_service, filter_env = _resolve_active_membership_and_scope(
        organization=organization,
        actor=actor,
        service_id=service_id,
        environment_id=environment_id,
    )
    resolved_range, window_start, window_end, bucket_count, label_fmt = parse_observability_window(
        range_key=range_key,
        since=since,
        until=until,
    )

    allowed_env_ids = _resolve_allowed_telemetry_environment_ids(
        actor=actor,
        organization=organization,
        permission_code="telemetry.logs.view",
        filter_service=filter_service,
        filter_env=filter_env,
        resource_access_policy=resource_access_policy,
    )
    bounded_limit = max(1, min(int(limit), 200))

    total_seconds = max((window_end - window_start).total_seconds(), 1.0)
    step_seconds = total_seconds / bucket_count
    step_delta = timedelta(seconds=step_seconds)

    if not allowed_env_ids:
        return {
            "range": resolved_range,
            "window": {"since": window_start.isoformat(), "until": window_end.isoformat()},
            "total_matching": 0,
            "severity_breakdown": {s: 0 for s in LogEvent.Severity.values},
            "event_type_breakdown": [],
            "error_signatures": [],
            "histogram": [],
            "logs": [],
            "correlated_alerts": [],
            "correlated_incidents": [],
        }

    qs = (
        LogEvent.objects.select_related("service", "environment")
        .filter(
            organization=organization,
            environment_id__in=allowed_env_ids,
            occurred_at__gte=window_start,
            occurred_at__lte=window_end,
        )
        .order_by("-occurred_at", "-created_at")
    )
    if severity:
        norm_sev = severity.strip().lower()
        if norm_sev not in LogEvent.Severity.values:
            raise ValidationError({"severity": [f"Unsupported severity '{severity}'."]})
        qs = qs.filter(severity=norm_sev)
    if event_type:
        cleaned_et = event_type.strip()[:120]
        if cleaned_et:
            qs = qs.filter(event_type__iexact=cleaned_et)
    if source:
        qs = qs.filter(source=source.strip())
    if trace_id:
        cleaned_trace = trace_id.strip()[:128]
        if cleaned_trace:
            qs = qs.filter(
                Q(**{"attributes__otel.trace_id__iexact": cleaned_trace})
                | Q(attributes__trace_id__iexact=cleaned_trace)
                | Q(attributes__correlation_id__iexact=cleaned_trace)
            )
    if search:
        term = search.strip()[:120]
        if term:
            qs = qs.filter(
                Q(message__icontains=term)
                | Q(event_type__icontains=term)
                | Q(**{"attributes__otel.trace_id__icontains": term})
                | Q(attributes__trace_id__icontains=term)
                | Q(attributes__correlation_id__icontains=term)
            )

    matched_events = list(qs[:MAX_LOG_SCAN])
    sev_counts: dict[str, int] = {s: 0 for s in LogEvent.Severity.values}
    et_counter: Counter[str] = Counter()
    sig_clusters: dict[str, dict[str, Any]] = {}
    bucket_totals = [0] * bucket_count
    bucket_errors = [0] * bucket_count
    bucket_warnings = [0] * bucket_count
    touched_service_ids: set[uuid.UUID] = set()

    for ev in matched_events:
        sev_counts[ev.severity] = sev_counts.get(ev.severity, 0) + 1
        et_counter[ev.event_type] += 1
        touched_service_ids.add(ev.service_id)
        b_idx = _bucket_index(ev.occurred_at, window_start, step_seconds, bucket_count)
        bucket_totals[b_idx] += 1
        if ev.severity in {LogEvent.Severity.ERROR, LogEvent.Severity.CRITICAL}:
            bucket_errors[b_idx] += 1
            sig = _normalize_error_signature(ev.message)
            cluster = sig_clusters.get(sig)
            if cluster is None:
                sig_clusters[sig] = {
                    "signature": sig,
                    "count": 1,
                    "severity": ev.severity,
                    "service_slug": ev.service.slug,
                    "event_type": ev.event_type,
                    "latest_at": ev.occurred_at.isoformat(),
                    "sample_event_id": str(ev.id),
                }
            else:
                cluster["count"] += 1
        elif ev.severity == LogEvent.Severity.WARNING:
            bucket_warnings[b_idx] += 1

    histogram = []
    for idx in range(bucket_count):
        b_start = window_start + (step_delta * idx)
        b_end = window_end if idx == bucket_count - 1 else (window_start + (step_delta * (idx + 1)))
        histogram.append(
            {
                "bucket_start": b_start.isoformat(),
                "bucket_end": b_end.isoformat(),
                "label": b_start.strftime(label_fmt),
                "total_count": bucket_totals[idx],
                "error_count": bucket_errors[idx],
                "warning_count": bucket_warnings[idx],
            }
        )

    error_signatures = sorted(
        sig_clusters.values(),
        key=lambda c: (-c["count"], -datetime.fromisoformat(c["latest_at"]).timestamp()),
    )[:8]

    target_svc_ids = (
        {filter_service.id}
        if filter_service is not None
        else touched_service_ids
    )
    correlated_alerts: list[dict[str, Any]] = []
    correlated_incidents: list[dict[str, Any]] = []

    if target_svc_ids:
        alerts_scope_q = _build_permitted_scope_q(
            organization=organization,
            actor=actor,
            permission_code="alerts.view",
            service_ids=target_svc_ids,
            filter_env=filter_env,
            resource_access_policy=resource_access_policy,
        )
        if alerts_scope_q is not None:
            for al in (
                Alert.objects.select_related("service", "environment")
                .filter(
                    alerts_scope_q,
                    organization=organization,
                    service_id__in=target_svc_ids,
                    status__in=Alert.ACTIVE_STATUSES,
                )
                .order_by("-last_detected_at")[:10]
            ):
                correlated_alerts.append(
                    {
                        "id": str(al.id),
                        "title": al.title,
                        "severity": al.severity,
                        "status": al.status,
                        "service_id": str(al.service_id),
                        "service_slug": al.service.slug,
                        "environment_id": str(al.environment_id) if al.environment_id else None,
                        "last_detected_at": al.last_detected_at.isoformat(),
                    }
                )

        incidents_scope_q = _build_permitted_scope_q(
            organization=organization,
            actor=actor,
            permission_code="incident.view",
            service_ids=target_svc_ids,
            filter_env=filter_env,
            resource_access_policy=resource_access_policy,
        )
        if incidents_scope_q is not None:
            for inc in (
                Incident.objects.select_related("service", "environment")
                .filter(
                    incidents_scope_q,
                    organization=organization,
                    service_id__in=target_svc_ids,
                    status__in=Incident.ACTIVE_STATUSES,
                )
                .order_by("-first_detected_at")[:10]
            ):
                correlated_incidents.append(
                    {
                        "id": str(inc.id),
                        "title": inc.title,
                        "severity": inc.severity,
                        "priority": inc.priority,
                        "status": inc.status,
                        "service_id": str(inc.service_id),
                        "service_slug": inc.service.slug,
                        "environment_id": str(inc.environment_id) if inc.environment_id else None,
                        "first_detected_at": inc.first_detected_at.isoformat(),
                    }
                )

    logs_out = [
        {
            "id": str(ev.id),
            "service": str(ev.service_id),
            "service_slug": ev.service.slug,
            "environment": str(ev.environment_id),
            "environment_slug": ev.environment.slug,
            "source": ev.source,
            "event_type": ev.event_type,
            "severity": ev.severity,
            "message": ev.message,
            "occurred_at": ev.occurred_at.isoformat(),
            "received_at": ev.received_at.isoformat(),
            "trace_id": _extract_trace_id_from_attrs(ev.attributes) or None,
            "attributes": ev.attributes,
            "fingerprint": ev.fingerprint,
        }
        for ev in matched_events[:bounded_limit]
    ]

    return {
        "range": resolved_range,
        "window": {"since": window_start.isoformat(), "until": window_end.isoformat()},
        "total_matching": len(matched_events),
        "severity_breakdown": sev_counts,
        "event_type_breakdown": [
            {"event_type": et, "count": cnt} for et, cnt in et_counter.most_common(10)
        ],
        "error_signatures": error_signatures,
        "histogram": histogram,
        "logs": logs_out,
        "correlated_alerts": correlated_alerts,
        "correlated_incidents": correlated_incidents,
    }


def list_traces(
    *,
    organization: Organization,
    actor: Any,
    service_id: uuid.UUID | None = None,
    environment_id: uuid.UUID | None = None,
    status_filter: str | None = None,
    min_duration_ms: float | None = None,
    search: str | None = None,
    range_key: str | None = None,
    since: datetime | None = None,
    until: datetime | None = None,
    limit: int = 50,
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> dict[str, Any]:
    """List distributed traces reconstructed from OTLP TraceSpans + trace-tagged LogEvents."""
    _, filter_service, filter_env = _resolve_active_membership_and_scope(
        organization=organization,
        actor=actor,
        service_id=service_id,
        environment_id=environment_id,
    )
    resolved_range, window_start, window_end, _, _ = parse_observability_window(
        range_key=range_key,
        since=since,
        until=until,
    )
    logs_allowed, logs_env_ids = _permitted_signal_env_ids(
        organization=organization,
        actor=actor,
        permission_code="telemetry.logs.view",
        filter_service=filter_service,
        filter_env=filter_env,
        resource_access_policy=resource_access_policy,
    )
    metrics_allowed, metrics_env_ids = _permitted_signal_env_ids(
        organization=organization,
        actor=actor,
        permission_code="telemetry.metrics.view",
        filter_service=filter_service,
        filter_env=filter_env,
        resource_access_policy=resource_access_policy,
    )
    if not logs_allowed and not metrics_allowed:
        raise PermissionDenied(
            detail="Missing required telemetry view permission ('telemetry.logs.view' or 'telemetry.metrics.view').",
            code="permission_denied",
        )

    trace_env_ids = sorted(set(logs_env_ids if logs_allowed else []) | set(metrics_env_ids if metrics_allowed else []))
    bounded_limit = max(1, min(int(limit), 100))

    if not trace_env_ids:
        return {
            "range": resolved_range,
            "window": {"since": window_start.isoformat(), "until": window_end.isoformat()},
            "traces": [],
        }

    span_qs = (
        TraceSpan.objects.select_related("service", "environment")
        .filter(
            organization=organization,
            environment_id__in=trace_env_ids,
            started_at__gte=window_start,
            started_at__lte=window_end,
        )
        .order_by("-started_at")
    )
    if search:
        term = search.strip()[:120]
        if term:
            span_qs = span_qs.filter(
                Q(trace_id__icontains=term)
                | Q(name__icontains=term)
                | Q(service__slug__icontains=term)
            )

    spans = list(span_qs[:MAX_SPAN_SCAN])
    traces_acc: dict[str, dict[str, Any]] = {}

    for sp in spans:
        entry = traces_acc.get(sp.trace_id)
        if entry is None:
            entry = {
                "trace_id": sp.trace_id,
                "started_at": sp.started_at,
                "ended_at": sp.ended_at,
                "span_count": 0,
                "log_count": 0,
                "error_count": 0,
                "root_operation": sp.name,
                "root_service_id": str(sp.service_id),
                "root_service_slug": sp.service.slug,
                "root_has_parent": bool(sp.parent_span_id),
                "root_started_at": sp.started_at,
                "services_map": {},
                "source": "otlp_traces",
            }
            traces_acc[sp.trace_id] = entry

        entry["span_count"] += 1
        if sp.status_code == TraceSpan.StatusCode.ERROR:
            entry["error_count"] += 1
        is_root = not sp.parent_span_id
        if (is_root and (entry["root_has_parent"] or sp.started_at < entry["root_started_at"])) or (
            entry["root_has_parent"] and not is_root and sp.started_at < entry["root_started_at"]
        ):
            entry["root_operation"] = sp.name
            entry["root_service_id"] = str(sp.service_id)
            entry["root_service_slug"] = sp.service.slug
            entry["root_has_parent"] = not is_root
            entry["root_started_at"] = sp.started_at
        if sp.started_at < entry["started_at"]:
            entry["started_at"] = sp.started_at
        if sp.ended_at > entry["ended_at"]:
            entry["ended_at"] = sp.ended_at
        entry["services_map"][str(sp.service_id)] = {
            "service_id": str(sp.service_id),
            "service_slug": sp.service.slug,
            "service_name": sp.service.name,
        }

    # Correlate logs carrying trace IDs (supports log-only trace discovery too)
    if logs_allowed and logs_env_ids:
        log_qs = (
            LogEvent.objects.select_related("service", "environment")
            .filter(
                organization=organization,
                environment_id__in=logs_env_ids,
                occurred_at__gte=window_start,
                occurred_at__lte=window_end,
            )
            .filter(
                Q(**{"attributes__has_key": "otel.trace_id"})
                | Q(**{"attributes__has_key": "trace_id"})
                | Q(**{"attributes__has_key": "correlation_id"})
            )
            .order_by("-occurred_at")
        )
        if search:
            term = search.strip()[:120]
            if term:
                log_qs = log_qs.filter(
                    Q(message__icontains=term)
                    | Q(event_type__icontains=term)
                    | Q(**{"attributes__otel.trace_id__icontains": term})
                    | Q(attributes__trace_id__icontains=term)
                    | Q(attributes__correlation_id__icontains=term)
                )
        for ev in log_qs[:1000]:
            tid = _extract_trace_id_from_attrs(ev.attributes)
            if not tid:
                continue
            entry = traces_acc.get(tid)
            if entry is None:
                entry = {
                    "trace_id": tid,
                    "started_at": ev.occurred_at,
                    "ended_at": ev.occurred_at,
                    "span_count": 0,
                    "log_count": 0,
                    "error_count": 0,
                    "root_operation": ev.event_type,
                    "root_service_id": str(ev.service_id),
                    "root_service_slug": ev.service.slug,
                    "root_has_parent": False,
                    "services_map": {},
                    "source": "log_correlation",
                }
                traces_acc[tid] = entry
            entry["log_count"] += 1
            if ev.severity in {LogEvent.Severity.ERROR, LogEvent.Severity.CRITICAL}:
                entry["error_count"] += 1
            if ev.occurred_at < entry["started_at"]:
                entry["started_at"] = ev.occurred_at
            if ev.occurred_at > entry["ended_at"]:
                entry["ended_at"] = ev.occurred_at
            entry["services_map"][str(ev.service_id)] = {
                "service_id": str(ev.service_id),
                "service_slug": ev.service.slug,
                "service_name": ev.service.name,
            }

    results: list[dict[str, Any]] = []
    for entry in traces_acc.values():
        duration_ms = round(max((entry["ended_at"] - entry["started_at"]).total_seconds() * 1000.0, 0.0), 2)
        has_error = entry["error_count"] > 0
        if status_filter == "error" and not has_error:
            continue
        if status_filter == "ok" and has_error:
            continue
        if min_duration_ms is not None and duration_ms < min_duration_ms:
            continue
        results.append(
            {
                "trace_id": entry["trace_id"],
                "root_operation": entry["root_operation"],
                "root_service_id": entry["root_service_id"],
                "root_service_slug": entry["root_service_slug"],
                "started_at": entry["started_at"].isoformat(),
                "ended_at": entry["ended_at"].isoformat(),
                "duration_ms": duration_ms,
                "span_count": entry["span_count"],
                "log_count": entry["log_count"],
                "error_count": entry["error_count"],
                "status": "error" if has_error else "ok",
                "source": entry["source"],
                "services_involved": sorted(
                    entry["services_map"].values(),
                    key=lambda item: item["service_slug"],
                ),
            }
        )

    results.sort(key=lambda item: item["started_at"], reverse=True)
    return {
        "range": resolved_range,
        "window": {"since": window_start.isoformat(), "until": window_end.isoformat()},
        "traces": results[:bounded_limit],
    }


_INVALID_TRACE_ID_RE = re.compile(r"[\s\x00-\x1f\x7f/\\]")
_REQUEST_ID_ATTR_KEYS: tuple[str, ...] = ("request_id", "http.request_id", "x_request_id")


def _extract_trace_key_and_source(attrs: Any) -> tuple[str, str]:
    if not isinstance(attrs, dict):
        return "", "none"
    for key in _TRACE_ATTR_KEYS:
        val = attrs.get(key)
        if isinstance(val, str) and val.strip():
            return val.strip().lower()[:64], key
    return "", "none"


def _extract_request_id_from_attrs(attrs: Any) -> str | None:
    if not isinstance(attrs, dict):
        return None
    for key in _REQUEST_ID_ATTR_KEYS:
        val = attrs.get(key)
        if isinstance(val, str) and val.strip():
            return val.strip()[:128]
    return None


def get_trace_detail(
    *,
    organization: Organization,
    actor: Any,
    trace_id: str,
    service_id: uuid.UUID | None = None,
    environment_id: uuid.UUID | None = None,
    request_id: str | None = None,
    since: datetime | None = None,
    until: datetime | None = None,
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> dict[str, Any]:
    """Return full trace waterfall, slow-span highlights, service hops, correlated logs & incidents."""
    membership = OrganizationMembership.objects.filter(
        organization=organization,
        user=actor,
        status=OrganizationMembership.Status.ACTIVE,
    ).first()
    if membership is None:
        raise Http404("Organization not found.")

    cleaned_trace = (trace_id or "").strip().lower()
    if not cleaned_trace or len(cleaned_trace) > 64 or _INVALID_TRACE_ID_RE.search(cleaned_trace):
        raise ValidationError(
            {"trace_id": ["trace_id is required, must be <= 64 characters, and cannot contain whitespace or slashes."]}
        )

    # Validate optional navigation context without restricting cross-service waterfall hops.
    if service_id is not None or environment_id is not None:
        _resolve_optional_telemetry_scope_filter(
            organization=organization,
            actor=actor,
            service_id=service_id,
            environment_id=environment_id,
        )

    cleaned_request_id = (request_id or "").strip()[:128] or None
    validated_since: datetime | None = None
    validated_until: datetime | None = None
    if since is not None or until is not None:
        if since is not None:
            validated_since = ensure_utc_aware(since)
        if until is not None:
            validated_until = ensure_utc_aware(until)
        if validated_since is not None and validated_until is not None and validated_since >= validated_until:
            raise ValidationError({"since": ["'since' must be earlier than 'until'."]})

    logs_allowed, logs_env_ids = _permitted_signal_env_ids(
        organization=organization,
        actor=actor,
        permission_code="telemetry.logs.view",
        filter_service=None,
        filter_env=None,
        resource_access_policy=resource_access_policy,
    )
    metrics_allowed, metrics_env_ids = _permitted_signal_env_ids(
        organization=organization,
        actor=actor,
        permission_code="telemetry.metrics.view",
        filter_service=None,
        filter_env=None,
        resource_access_policy=resource_access_policy,
    )
    if not logs_allowed and not metrics_allowed:
        raise PermissionDenied(
            detail="Missing required telemetry view permission ('telemetry.logs.view' or 'telemetry.metrics.view').",
            code="permission_denied",
        )

    span_limit = 500
    log_limit = 300
    trace_env_ids = sorted(set(logs_env_ids if logs_allowed else []) | set(metrics_env_ids if metrics_allowed else []))
    raw_spans = (
        list(
            TraceSpan.objects.select_related("service", "environment")
            .filter(
                organization=organization,
                environment_id__in=trace_env_ids,
                trace_id__iexact=cleaned_trace,
            )
            .order_by("started_at", "created_at", "id")[: span_limit + 1]
        )
        if trace_env_ids
        else []
    )
    spans_truncated = len(raw_spans) > span_limit
    spans = raw_spans[:span_limit]

    raw_logs = (
        list(
            LogEvent.objects.select_related("service", "environment")
            .filter(
                organization=organization,
                environment_id__in=logs_env_ids,
            )
            .filter(
                Q(**{"attributes__otel.trace_id__iexact": cleaned_trace})
                | Q(attributes__trace_id__iexact=cleaned_trace)
                | Q(attributes__correlation_id__iexact=cleaned_trace)
            )
            .order_by("occurred_at", "created_at", "id")[: log_limit + 1]
        )
        if (logs_allowed and logs_env_ids)
        else []
    )
    logs_truncated = len(raw_logs) > log_limit
    logs = raw_logs[:log_limit]

    if not spans and not logs:
        # Check if trace exists in a restricted environment -> 403 vs 404
        hidden_exists = TraceSpan.objects.filter(
            organization=organization, trace_id__iexact=cleaned_trace
        ).exists() or LogEvent.objects.filter(
            organization=organization,
        ).filter(
            Q(**{"attributes__otel.trace_id__iexact": cleaned_trace})
            | Q(attributes__trace_id__iexact=cleaned_trace)
            | Q(attributes__correlation_id__iexact=cleaned_trace)
        ).exists()
        if hidden_exists:
            raise PermissionDenied(
                detail="You do not have permission to view this trace's service/environment scope.",
                code="permission_denied",
            )
        raise Http404("Trace not found.")

    timestamps: list[datetime] = [sp.started_at for sp in spans] + [sp.ended_at for sp in spans] + [ev.occurred_at for ev in logs]
    trace_start = min(timestamps)
    trace_end = max(timestamps)
    total_duration_ms = round(max((trace_end - trace_start).total_seconds() * 1000.0, 0.0), 2)

    durations = sorted([sp.duration_ms for sp in spans if sp.duration_ms >= 0.0])
    p95_dur = _percentile(durations, 95.0) or 0.0
    slow_threshold_ms = round(max(500.0, p95_dur * 0.9 if len(durations) >= 4 else 500.0), 2)

    span_by_sid: dict[str, TraceSpan] = {sp.span_id: sp for sp in spans}
    children_by_parent: dict[str, list[TraceSpan]] = defaultdict(list)
    roots: list[TraceSpan] = []
    missing_parent_span_ids: set[str] = set()
    for sp in spans:
        if sp.parent_span_id and sp.parent_span_id in span_by_sid and sp.parent_span_id != sp.span_id:
            children_by_parent[sp.parent_span_id].append(sp)
        else:
            if sp.parent_span_id and sp.parent_span_id != sp.span_id:
                missing_parent_span_ids.add(sp.span_id)
            roots.append(sp)

    # Order waterfall deterministically via DFS from roots
    waterfall: list[dict[str, Any]] = []
    visited_span_ids: set[str] = set()

    def _visit(node: TraceSpan, depth: int) -> None:
        if node.span_id in visited_span_ids or depth > 32:
            return
        visited_span_ids.add(node.span_id)
        offset_ms = round(max((node.started_at - trace_start).total_seconds() * 1000.0, 0.0), 2)
        is_slow = node.duration_ms >= slow_threshold_ms
        waterfall.append(
            {
                "id": str(node.id),
                "trace_id": node.trace_id,
                "span_id": node.span_id,
                "parent_span_id": node.parent_span_id or None,
                "is_missing_parent": node.span_id in missing_parent_span_ids,
                "name": node.name,
                "kind": node.kind,
                "status_code": node.status_code,
                "status_message": node.status_message,
                "service_id": str(node.service_id),
                "service_slug": node.service.slug,
                "service_name": node.service.name,
                "environment_id": str(node.environment_id),
                "environment_slug": node.environment.slug,
                "started_at": node.started_at.isoformat(),
                "ended_at": node.ended_at.isoformat(),
                "offset_ms": offset_ms,
                "duration_ms": round(node.duration_ms, 3),
                "depth": depth,
                "is_slow": is_slow,
                "attributes": node.attributes,
            }
        )
        for child in sorted(children_by_parent.get(node.span_id, []), key=lambda s: (s.started_at, s.span_id)):
            _visit(child, depth + 1)

    for root in sorted(roots, key=lambda s: (s.started_at, s.span_id)):
        _visit(root, 0)
    for sp in spans:
        if sp.span_id not in visited_span_ids:
            _visit(sp, 0)

    # Service-to-service hops detected across parent -> child span transitions
    hop_stats: dict[tuple[uuid.UUID, uuid.UUID], dict[str, Any]] = {}
    for sp in spans:
        parent = span_by_sid.get(sp.parent_span_id) if sp.parent_span_id else None
        if parent is not None and parent.service_id != sp.service_id:
            pair = (parent.service_id, sp.service_id)
            h = hop_stats.get(pair)
            if h is None:
                h = {
                    "source_service_id": str(parent.service_id),
                    "source_service_slug": parent.service.slug,
                    "target_service_id": str(sp.service_id),
                    "target_service_slug": sp.service.slug,
                    "call_count": 0,
                    "error_count": 0,
                    "max_duration_ms": 0.0,
                }
                hop_stats[pair] = h
            h["call_count"] += 1
            if sp.status_code == TraceSpan.StatusCode.ERROR:
                h["error_count"] += 1
            h["max_duration_ms"] = max(h["max_duration_ms"], round(sp.duration_ms, 2))

    involved_svc_ids = {sp.service_id for sp in spans} | {ev.service_id for ev in logs}
    services_involved = sorted(
        {
            str(obj.service_id): {
                "service_id": str(obj.service_id),
                "service_slug": obj.service.slug,
                "service_name": obj.service.name,
            }
            for obj in [*spans, *logs]
        }.values(),
        key=lambda item: item["service_slug"],
    )

    shared_request_ids_set: set[str] = set()
    for obj in [*spans, *logs]:
        rid = _extract_request_id_from_attrs(obj.attributes)
        if rid and len(shared_request_ids_set) < 10:
            shared_request_ids_set.add(rid)

    correlated_alerts: list[dict[str, Any]] = []
    correlated_incidents: list[dict[str, Any]] = []
    if involved_svc_ids:
        win_lo = trace_start - timedelta(minutes=30)
        win_hi = trace_end + timedelta(minutes=30)
        alerts_scope_q = _build_permitted_scope_q(
            organization=organization,
            actor=actor,
            permission_code="alerts.view",
            service_ids=involved_svc_ids,
            filter_env=None,
            resource_access_policy=resource_access_policy,
        )
        if alerts_scope_q is not None:
            for al in (
                Alert.objects.select_related("service", "environment")
                .filter(
                    alerts_scope_q,
                    organization=organization,
                    service_id__in=involved_svc_ids,
                    last_detected_at__gte=win_lo,
                    first_detected_at__lte=win_hi,
                )
                .order_by("-last_detected_at")[:15]
            ):
                correlated_alerts.append(
                    {
                        "id": str(al.id),
                        "title": al.title,
                        "severity": al.severity,
                        "status": al.status,
                        "service_id": str(al.service_id),
                        "service_slug": al.service.slug,
                        "environment_slug": al.environment.slug if al.environment_id else None,
                        "last_detected_at": al.last_detected_at.isoformat(),
                        "correlation_reason": "time_window_service_overlap",
                    }
                )
        incidents_scope_q = _build_permitted_scope_q(
            organization=organization,
            actor=actor,
            permission_code="incident.view",
            service_ids=involved_svc_ids,
            filter_env=None,
            resource_access_policy=resource_access_policy,
        )
        if incidents_scope_q is not None:
            for inc in (
                Incident.objects.select_related("service", "environment")
                .filter(
                    incidents_scope_q,
                    organization=organization,
                    service_id__in=involved_svc_ids,
                    first_detected_at__lte=win_hi,
                )
                .filter(Q(closed_at__isnull=True) | Q(closed_at__gte=win_lo))
                .order_by("-first_detected_at")[:15]
            ):
                correlated_incidents.append(
                    {
                        "id": str(inc.id),
                        "title": inc.title,
                        "severity": inc.severity,
                        "priority": inc.priority,
                        "status": inc.status,
                        "service_id": str(inc.service_id),
                        "service_slug": inc.service.slug,
                        "environment_id": str(inc.environment_id) if inc.environment_id else None,
                        "environment_slug": inc.environment.slug if inc.environment_id else None,
                        "first_detected_at": inc.first_detected_at.isoformat(),
                        "correlation_reason": "time_window_service_overlap",
                    }
                )

    if spans and logs:
        correlation_source = "mixed"
    elif spans:
        correlation_source = "otlp_traces"
    else:
        correlation_source = "log_correlation"

    error_span_count = sum(1 for sp in spans if sp.status_code == TraceSpan.StatusCode.ERROR)
    error_log_count = sum(
        1 for ev in logs if ev.severity in {LogEvent.Severity.ERROR, LogEvent.Severity.CRITICAL}
    )
    slow_span_count = sum(1 for sp in spans if sp.duration_ms >= slow_threshold_ms)

    serialized_logs: list[dict[str, Any]] = []
    for ev in logs:
        attrs = ev.attributes if isinstance(ev.attributes, dict) else {}
        _, corr_key_source = _extract_trace_key_and_source(attrs)
        serialized_logs.append(
            {
                "id": str(ev.id),
                "service_id": str(ev.service_id),
                "service_slug": ev.service.slug,
                "environment_id": str(ev.environment_id),
                "environment_slug": ev.environment.slug,
                "severity": ev.severity,
                "event_type": ev.event_type,
                "message": ev.message,
                "span_id": attrs.get("otel.span_id") or attrs.get("span_id"),
                "request_id": _extract_request_id_from_attrs(attrs),
                "correlation_key_source": corr_key_source,
                "occurred_at": ev.occurred_at.isoformat(),
                "attributes": ev.attributes,
            }
        )

    return {
        "trace_id": cleaned_trace,
        "correlation_source": correlation_source,
        "started_at": trace_start.isoformat(),
        "ended_at": trace_end.isoformat(),
        "duration_ms": total_duration_ms,
        "slow_threshold_ms": slow_threshold_ms,
        "span_count": len(spans),
        "span_limit": span_limit,
        "spans_truncated": spans_truncated,
        "slow_span_count": slow_span_count,
        "error_span_count": error_span_count,
        "has_missing_parents": bool(missing_parent_span_ids),
        "orphan_span_count": len(missing_parent_span_ids),
        "log_count": len(logs),
        "log_limit": log_limit,
        "logs_truncated": logs_truncated,
        "error_log_count": error_log_count,
        "error_count": error_span_count + error_log_count,
        "shared_request_ids": sorted(shared_request_ids_set),
        "requested_context": {
            "service_id": str(service_id) if service_id else None,
            "environment_id": str(environment_id) if environment_id else None,
            "request_id": cleaned_request_id,
            "since": validated_since.isoformat() if validated_since else None,
            "until": validated_until.isoformat() if validated_until else None,
        },
        "services_involved": services_involved,
        "service_hops": list(hop_stats.values()),
        "spans": waterfall,
        "logs": serialized_logs,
        "correlated_alerts": correlated_alerts,
        "correlated_incidents": correlated_incidents,
    }


def _evaluate_series_anomaly(
    *,
    signal_name: str,
    signal_category: str,
    unit: str,
    values_with_ts: list[tuple[datetime, float]],
    service_id: uuid.UUID | None,
    service_slug: str | None,
    environment_id: uuid.UUID | None,
    environment_slug: str | None,
    series_id: uuid.UUID | None = None,
    min_abs_delta: float = 0.0,
) -> dict[str, Any]:
    """Run deterministic rolling mean, sample stddev, moving-average & z-score anomaly evaluation."""
    clean_pts = [
        (ts, float(v))
        for ts, v in values_with_ts
        if not isinstance(v, bool) and isinstance(v, int | float) and math.isfinite(float(v))
    ]
    if len(clean_pts) < 5:
        return {
            "evaluated": False,
            "insufficient_history": True,
            "sample_buckets": len(clean_pts),
            "anomaly": None,
        }

    baseline_vals = [v for _, v in clean_pts[:-1]]
    latest_ts, latest_val = clean_pts[-1]
    try:
        baseline_mean = sum(baseline_vals) / len(baseline_vals)
        variance = (
            sum((v - baseline_mean) ** 2 for v in baseline_vals) / max(len(baseline_vals) - 1, 1)
        )
        baseline_stddev = math.sqrt(variance)

        ma_slice = baseline_vals[-3:]
        moving_avg_3 = sum(ma_slice) / len(ma_slice)

        # Check day-over-day seasonal bucket if >= 24h span exists
        seasonal_baseline: float | None = None
        day_ago = latest_ts - timedelta(hours=24)
        day_matches = [
            v for ts, v in clean_pts[:-1] if abs((ts - day_ago).total_seconds()) <= 5400
        ]
        if day_matches:
            seasonal_baseline = sum(day_matches) / len(day_matches)

        effective_std = max(baseline_stddev, max(abs(baseline_mean) * 0.05, 1e-6))
        abs_delta = latest_val - baseline_mean
        z_score = abs_delta / effective_std
        deviation_pct = (
            (abs_delta / abs(baseline_mean)) * 100.0
            if abs(baseline_mean) > 1e-9
            else (100.0 if abs(abs_delta) > 0 else 0.0)
        )
    except (OverflowError, ValueError):
        return {
            "evaluated": False,
            "insufficient_history": False,
            "sample_buckets": len(clean_pts),
            "anomaly": None,
        }

    computed_scalars = (
        latest_val,
        baseline_mean,
        baseline_stddev,
        moving_avg_3,
        effective_std,
        abs_delta,
        z_score,
        deviation_pct,
    )
    if not all(math.isfinite(x) for x in computed_scalars) or (
        seasonal_baseline is not None and not math.isfinite(seasonal_baseline)
    ):
        return {
            "evaluated": False,
            "insufficient_history": False,
            "sample_buckets": len(clean_pts),
            "anomaly": None,
        }

    is_anomalous = (
        abs(z_score) >= 2.2
        and abs(abs_delta) >= min_abs_delta
        and (abs(deviation_pct) >= 20.0 or abs(abs_delta) >= max(min_abs_delta, 1.0))
    )

    if not is_anomalous:
        return {
            "evaluated": True,
            "insufficient_history": False,
            "sample_buckets": len(clean_pts),
            "anomaly": None,
        }

    if abs(z_score) >= 3.5:
        severity = "high"
    elif abs(z_score) >= 2.6:
        severity = "medium"
    else:
        severity = "low"

    if latest_val > moving_avg_3 and latest_val > baseline_mean:
        direction = "spike"
        method = "z_score_and_moving_average"
    else:
        direction = "drop"
        method = "z_score_drop"

    if seasonal_baseline is not None and abs(latest_val - seasonal_baseline) > effective_std * 2.0:
        method = f"{method}_seasonal"

    scope_part = str(series_id or environment_id or service_id or "org")
    return {
        "evaluated": True,
        "insufficient_history": False,
        "sample_buckets": len(clean_pts),
        "anomaly": {
            "id": f"anom-{signal_category}-{scope_part}-{signal_name}-{latest_ts.isoformat()}",
            "classification": "statistical_anomaly",
            "is_confirmed_incident": False,
            "signal_name": signal_name,
            "signal_category": signal_category,
            "unit": unit,
            "severity": severity,
            "direction": direction,
            "detection_method": method,
            "observed_at": latest_ts.isoformat(),
            "observed_value": round(latest_val, 3),
            "baseline_mean": round(baseline_mean, 3),
            "baseline_stddev": round(baseline_stddev, 3),
            "moving_average_3": round(moving_avg_3, 3),
            "seasonal_24h_baseline": round(seasonal_baseline, 3) if seasonal_baseline is not None else None,
            "z_score": round(z_score, 2),
            "deviation_pct": round(deviation_pct, 2),
            "sample_buckets": len(clean_pts),
            "service_id": str(service_id) if service_id else None,
            "service_slug": service_slug,
            "environment_id": str(environment_id) if environment_id else None,
            "environment_slug": environment_slug,
            "series_id": str(series_id) if series_id else None,
        },
    }


def detect_observability_anomalies(
    *,
    organization: Organization,
    actor: Any,
    service_id: uuid.UUID | None = None,
    environment_id: uuid.UUID | None = None,
    range_key: str | None = None,
    since: datetime | None = None,
    until: datetime | None = None,
    resource_access_policy: ResourceAccessPolicy | None = None,
    precomputed_golden: dict[str, Any] | None = None,
    permission_evaluator: ScopedPermissionEvaluator | None = None,
    precomputed_service: Service | None = None,
    precomputed_env: Environment | None = None,
    precomputed_metrics_scope: tuple[bool, list[uuid.UUID]] | None = None,
    precomputed_logs_scope: tuple[bool, list[uuid.UUID]] | None = None,
    precomputed_envs: list[Environment] | None = None,
) -> dict[str, Any]:
    """Deterministic statistical anomaly detection over real time-bucketed telemetry."""
    if precomputed_service is not None:
        filter_service: Service | None = precomputed_service
        filter_env: Environment | None = precomputed_env
    else:
        _, filter_service, filter_env = _resolve_active_membership_and_scope(
            organization=organization,
            actor=actor,
            service_id=service_id,
            environment_id=environment_id,
        )
    resolved_range, window_start, window_end, bucket_count, label_fmt = parse_observability_window(
        range_key=range_key or "24h",
        since=since,
        until=until,
    )
    if precomputed_metrics_scope is not None:
        metrics_allowed, metrics_env_ids = precomputed_metrics_scope
    else:
        metrics_allowed, metrics_env_ids = _permitted_signal_env_ids(
            organization=organization,
            actor=actor,
            permission_code="telemetry.metrics.view",
            filter_service=filter_service,
            filter_env=filter_env,
            resource_access_policy=resource_access_policy,
            permission_evaluator=permission_evaluator,
        )
    if precomputed_logs_scope is not None:
        logs_allowed, logs_env_ids = precomputed_logs_scope
    else:
        logs_allowed, logs_env_ids = _permitted_signal_env_ids(
            organization=organization,
            actor=actor,
            permission_code="telemetry.logs.view",
            filter_service=filter_service,
            filter_env=filter_env,
            resource_access_policy=resource_access_policy,
            permission_evaluator=permission_evaluator,
        )
    if not metrics_allowed and not logs_allowed:
        raise PermissionDenied(
            detail="Missing required telemetry view permission.",
            code="permission_denied",
        )

    golden = (
        precomputed_golden
        if precomputed_golden is not None
        else _compute_golden_signals_for_env_scope(
            organization=organization,
            metrics_allowed=metrics_allowed,
            metrics_env_ids=metrics_env_ids,
            logs_allowed=logs_allowed,
            logs_env_ids=logs_env_ids,
            window_start=window_start,
            window_end=window_end,
            bucket_count=bucket_count,
            label_fmt=label_fmt,
        )
    )

    anomalies: list[dict[str, Any]] = []
    evaluated_signals = 0
    insufficient_signals = 0

    def _collect(res: dict[str, Any]) -> None:
        nonlocal evaluated_signals, insufficient_signals
        if res["evaluated"]:
            evaluated_signals += 1
        if res["insufficient_history"]:
            insufficient_signals += 1
        if res["anomaly"] is not None:
            anomalies.append(res["anomaly"])

    timeline = golden["timeline"]
    # 1. Golden Signal series anomaly checks
    lat_pts = [
        (datetime.fromisoformat(b["bucket_start"]), b["latency_p95_ms"])
        for b in timeline
        if b["latency_p95_ms"] is not None
    ]
    _collect(
        _evaluate_series_anomaly(
            signal_name="golden.latency.p95_ms",
            signal_category="latency",
            unit="ms",
            values_with_ts=lat_pts,
            service_id=filter_service.id if filter_service else None,
            service_slug=filter_service.slug if filter_service else None,
            environment_id=filter_env.id if filter_env else None,
            environment_slug=filter_env.slug if filter_env else None,
            min_abs_delta=5.0,
        )
    )

    err_pts = [
        (datetime.fromisoformat(b["bucket_start"]), b["error_rate_pct"])
        for b in timeline
        if b["error_rate_pct"] is not None
    ]
    _collect(
        _evaluate_series_anomaly(
            signal_name="golden.error_rate_pct",
            signal_category="error_rate",
            unit="%",
            values_with_ts=err_pts,
            service_id=filter_service.id if filter_service else None,
            service_slug=filter_service.slug if filter_service else None,
            environment_id=filter_env.id if filter_env else None,
            environment_slug=filter_env.slug if filter_env else None,
            min_abs_delta=1.0,
        )
    )

    trf_pts = [
        (datetime.fromisoformat(b["bucket_start"]), b["traffic_count"])
        for b in timeline
        if b["traffic_count"] is not None
    ]
    _collect(
        _evaluate_series_anomaly(
            signal_name="golden.traffic_count",
            signal_category="traffic",
            unit="events",
            values_with_ts=trf_pts,
            service_id=filter_service.id if filter_service else None,
            service_slug=filter_service.slug if filter_service else None,
            environment_id=filter_env.id if filter_env else None,
            environment_slug=filter_env.slug if filter_env else None,
            min_abs_delta=2.0,
        )
    )

    # 2. Top active MetricSeries anomaly checks
    if metrics_allowed and metrics_env_ids:
        top_series = list(
            MetricSeries.objects.select_related("service", "environment")
            .filter(organization=organization, environment_id__in=metrics_env_ids)
            .order_by("-last_point_at", "name")[:12]
        )
        if top_series:
            step_seconds = max((window_end - window_start).total_seconds(), 1.0) / bucket_count
            step_delta = timedelta(seconds=step_seconds)
            pts_by_sid: dict[uuid.UUID, dict[int, list[float]]] = defaultdict(lambda: defaultdict(list))
            for sid, ts, val in (
                MetricPoint.objects.filter(
                    organization=organization,
                    series_id__in=[s.id for s in top_series],
                    timestamp__gte=window_start,
                    timestamp__lte=window_end,
                )
                .order_by("timestamp")
                .values_list("series_id", "timestamp", "value")[:MAX_POINTS_FETCH]
            ):
                if not isinstance(val, bool) and isinstance(val, int | float) and math.isfinite(float(val)):
                    b_idx = _bucket_index(ts, window_start, step_seconds, bucket_count)
                    pts_by_sid[sid][b_idx].append(float(val))

            for s in top_series:
                bucket_avgs = []
                for idx in sorted(pts_by_sid[s.id].keys()):
                    vals = pts_by_sid[s.id][idx]
                    bucket_avgs.append(
                        (window_start + (step_delta * idx), sum(vals) / len(vals))
                    )
                _collect(
                    _evaluate_series_anomaly(
                        signal_name=s.name,
                        signal_category="metric_series",
                        unit=s.unit,
                        values_with_ts=bucket_avgs,
                        service_id=s.service_id,
                        service_slug=s.service.slug,
                        environment_id=s.environment_id,
                        environment_slug=s.environment.slug,
                        series_id=s.id,
                    )
                )

    # Sort highest z-score first
    anomalies.sort(key=lambda item: abs(item["z_score"]), reverse=True)

    # Annotate correlated active incidents strictly within RBAC
    svc_ids_for_inc = {
        uuid.UUID(a["service_id"]) for a in anomalies if a.get("service_id")
    } | ({filter_service.id} if filter_service else set())
    correlated_incident_ids: list[str] = []
    if svc_ids_for_inc:
        incidents_scope_q = _build_permitted_scope_q(
            organization=organization,
            actor=actor,
            permission_code="incident.view",
            service_ids=svc_ids_for_inc,
            filter_env=filter_env,
            resource_access_policy=resource_access_policy,
            permission_evaluator=permission_evaluator,
            preloaded_services=[filter_service] if filter_service is not None and svc_ids_for_inc == {filter_service.id} else None,
            preloaded_envs=precomputed_envs if filter_service is not None and svc_ids_for_inc == {filter_service.id} else None,
        )
        if incidents_scope_q is not None:
            correlated_incident_ids = [
                str(inc_id)
                for inc_id in (
                    Incident.objects.filter(
                        incidents_scope_q,
                        organization=organization,
                        service_id__in=svc_ids_for_inc,
                        status__in=Incident.ACTIVE_STATUSES,
                    )
                    .order_by("-first_detected_at")
                    .values_list("id", flat=True)[:15]
                )
            ]

    if evaluated_signals == 0:
        analysis_status = "insufficient_history"
    else:
        analysis_status = "evaluated"

    return {
        "analysis_status": analysis_status,
        "classification_note": (
            "Statistical anomalies reflect deterministic deviation from observed baseline buckets "
            "and are NOT automatically confirmed incidents."
        ),
        "range": resolved_range,
        "window": {"since": window_start.isoformat(), "until": window_end.isoformat()},
        "evaluated_signals_count": evaluated_signals,
        "insufficient_history_signals_count": insufficient_signals,
        "anomalies": anomalies,
        "correlated_active_incident_ids": correlated_incident_ids,
    }


def get_service_observability_workspace(
    *,
    organization: Organization,
    actor: Any,
    service_id: uuid.UUID,
    environment_id: uuid.UUID | None = None,
    range_key: str | None = None,
    since: datetime | None = None,
    until: datetime | None = None,
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> dict[str, Any]:
    """Unified Service Observability Workspace: health, Golden Signals, anomalies, topology, SLOs, history."""
    _, service, filter_env = _resolve_active_membership_and_scope(
        organization=organization,
        actor=actor,
        service_id=service_id,
        environment_id=environment_id,
    )
    assert service is not None

    evaluator = ScopedPermissionEvaluator(
        user=actor,
        organization=organization,
        resource_access_policy=resource_access_policy,
    )
    evaluator.prefetch_permissions(
        (
            "service.view",
            "environment.view",
            "telemetry.logs.view",
            "telemetry.metrics.view",
            "incident.view",
            "alerts.view",
            "slo.view",
            "integration.view",
            "dependency.view",
            "dependency.analyze",
        )
    )

    service_envs = list(
        Environment.objects.select_related("service")
        .filter(service=service)
        .exclude(lifecycle_status=Environment.LifecycleStatus.ARCHIVED)
        .order_by("name", "-created_at")
    )
    evaluator.prefetch_resource_grants(services=[service], environments=service_envs)

    def _can_view_env(env: Environment) -> bool:
        return any(
            evaluator.has_permission(
                perm,
                resource=service,
                environment=env,
            )
            for perm in (
                "service.view",
                "environment.view",
                "telemetry.logs.view",
                "telemetry.metrics.view",
            )
        )

    visible_envs = [env for env in service_envs if _can_view_env(env)]

    if filter_env is not None and not any(env.id == filter_env.id for env in visible_envs):
        if not _can_view_env(filter_env):
            raise PermissionDenied(
                detail="Missing required permission to inspect the requested environment.",
                code="permission_denied",
            )

    if not visible_envs and not evaluator.has_permission(
        "service.view",
        resource=service,
    ):
        raise PermissionDenied(
            detail="Missing required permission to inspect this service's observability workspace.",
            code="permission_denied",
        )

    resolved_range, window_start, window_end, bucket_count, label_fmt = parse_observability_window(
        range_key=range_key,
        since=since,
        until=until,
    )

    metrics_allowed, metrics_env_ids = _permitted_signal_env_ids(
        organization=organization,
        actor=actor,
        permission_code="telemetry.metrics.view",
        filter_service=service,
        filter_env=filter_env,
        resource_access_policy=resource_access_policy,
        permission_evaluator=evaluator,
    )
    logs_allowed, logs_env_ids = _permitted_signal_env_ids(
        organization=organization,
        actor=actor,
        permission_code="telemetry.logs.view",
        filter_service=service,
        filter_env=filter_env,
        resource_access_policy=resource_access_policy,
        permission_evaluator=evaluator,
    )

    health_map = compute_services_health_map(
        organization=organization,
        services=[service],
        telemetry_lookback_days=7,
        actor=actor,
        resource_access_policy=resource_access_policy,
        permission_evaluator=evaluator,
    )
    svc_health = health_map[service.id]

    golden = _compute_golden_signals_for_env_scope(
        organization=organization,
        metrics_allowed=metrics_allowed,
        metrics_env_ids=metrics_env_ids,
        logs_allowed=logs_allowed,
        logs_env_ids=logs_env_ids,
        window_start=window_start,
        window_end=window_end,
        bucket_count=bucket_count,
        label_fmt=label_fmt,
    )

    anomaly_report = (
        detect_observability_anomalies(
            organization=organization,
            actor=actor,
            service_id=service.id,
            environment_id=filter_env.id if filter_env else None,
            range_key=None if resolved_range == "custom" else resolved_range,
            since=window_start if resolved_range == "custom" else None,
            until=window_end if resolved_range == "custom" else None,
            resource_access_policy=resource_access_policy,
            precomputed_golden=golden,
            permission_evaluator=evaluator,
            precomputed_service=service,
            precomputed_env=filter_env,
            precomputed_metrics_scope=(metrics_allowed, metrics_env_ids),
            precomputed_logs_scope=(logs_allowed, logs_env_ids),
            precomputed_envs=service_envs,
        )
        if (metrics_allowed or logs_allowed)
        else {
            "analysis_status": "permission_denied",
            "anomalies": [],
            "evaluated_signals_count": 0,
            "insufficient_history_signals_count": 0,
        }
    )

    # RBAC-filtered active alerts, incidents, SLOs, dependencies & service health history
    alerts_out: list[dict[str, Any]] = []
    incidents_out: list[dict[str, Any]] = []
    slos_out: list[dict[str, Any]] = []
    history_events: list[dict[str, Any]] = []

    alerts_scope_q = _build_permitted_scope_q(
        organization=organization,
        actor=actor,
        permission_code="alerts.view",
        service_ids={service.id},
        filter_env=filter_env,
        resource_access_policy=resource_access_policy,
        permission_evaluator=evaluator,
        preloaded_services=[service],
        preloaded_envs=service_envs,
    )
    if alerts_scope_q is not None:
        for al in (
            Alert.objects.select_related("service", "environment")
            .filter(
                alerts_scope_q,
                organization=organization,
                service=service,
            )
            .filter(
                Q(status__in=Alert.ACTIVE_STATUSES)
                | Q(last_detected_at__gte=window_start, last_detected_at__lte=window_end)
            )
            .order_by("-last_detected_at")[:30]
        ):
            if al.status in Alert.ACTIVE_STATUSES:
                alerts_out.append(
                    {
                        "id": str(al.id),
                        "title": al.title,
                        "severity": al.severity,
                        "status": al.status,
                        "occurrence_count": al.occurrence_count,
                        "environment_slug": al.environment.slug if al.environment_id else None,
                        "first_detected_at": al.first_detected_at.isoformat(),
                        "last_detected_at": al.last_detected_at.isoformat(),
                    }
                )
            if window_start <= al.first_detected_at <= window_end:
                history_events.append(
                    {
                        "id": f"al-open-{al.id}",
                        "event_kind": "alert_triggered",
                        "timestamp": al.first_detected_at.isoformat(),
                        "severity": al.severity,
                        "title": f"Alert triggered: {al.title}",
                        "status": al.status,
                        "related_id": str(al.id),
                    }
                )
            if al.resolved_at is not None and window_start <= al.resolved_at <= window_end:
                history_events.append(
                    {
                        "id": f"al-res-{al.id}",
                        "event_kind": "alert_resolved",
                        "timestamp": al.resolved_at.isoformat(),
                        "severity": "info",
                        "title": f"Alert resolved: {al.title}",
                        "status": al.status,
                        "related_id": str(al.id),
                    }
                )

    incidents_scope_q = _build_permitted_scope_q(
        organization=organization,
        actor=actor,
        permission_code="incident.view",
        service_ids={service.id},
        filter_env=filter_env,
        resource_access_policy=resource_access_policy,
        permission_evaluator=evaluator,
        preloaded_services=[service],
        preloaded_envs=service_envs,
    )
    if incidents_scope_q is not None:
        for inc in (
            Incident.objects.select_related("service", "environment")
            .filter(incidents_scope_q, organization=organization, service=service)
            .filter(
                Q(status__in=Incident.ACTIVE_STATUSES)
                | Q(first_detected_at__gte=window_start, first_detected_at__lte=window_end)
                | Q(resolved_at__gte=window_start, resolved_at__lte=window_end)
            )
            .order_by("-first_detected_at")[:30]
        ):
            if inc.status in Incident.ACTIVE_STATUSES:
                incidents_out.append(
                    {
                        "id": str(inc.id),
                        "title": inc.title,
                        "severity": inc.severity,
                        "priority": inc.priority,
                        "status": inc.status,
                        "environment_slug": inc.environment.slug if inc.environment_id else None,
                        "first_detected_at": inc.first_detected_at.isoformat(),
                    }
                )
            if window_start <= inc.first_detected_at <= window_end:
                history_events.append(
                    {
                        "id": f"inc-open-{inc.id}",
                        "event_kind": "incident_opened",
                        "timestamp": inc.first_detected_at.isoformat(),
                        "severity": inc.severity,
                        "title": f"Incident opened ({inc.priority}): {inc.title}",
                        "status": inc.status,
                        "related_id": str(inc.id),
                    }
                )
            if inc.resolved_at is not None and window_start <= inc.resolved_at <= window_end:
                history_events.append(
                    {
                        "id": f"inc-res-{inc.id}",
                        "event_kind": "incident_resolved",
                        "timestamp": inc.resolved_at.isoformat(),
                        "severity": "info",
                        "title": f"Incident resolved: {inc.title}",
                        "status": inc.status,
                        "related_id": str(inc.id),
                    }
                )

    # SLOs & SLO evaluation snapshots history (batched queries; no per-SLO N+1)
    slo_qs = ServiceLevelObjective.objects.select_related("environment").filter(
        organization=organization,
        service=service,
        status=ServiceLevelObjective.Status.ACTIVE,
    )
    if filter_env is not None:
        slo_qs = slo_qs.filter(Q(environment_id__isnull=True) | Q(environment_id=filter_env.id))
    permitted_slos = [
        slo
        for slo in slo_qs
        if evaluator.has_permission(
            "slo.view",
            resource=service,
            environment=slo.environment,
        )
    ]
    if permitted_slos:
        slo_ids = [slo.id for slo in permitted_slos]
        latest_snap_subq = Subquery(
            SLOEvaluationSnapshot.objects.filter(
                organization=organization,
                slo_id=OuterRef("pk"),
            )
            .order_by("-evaluated_at", "-created_at", "-id")
            .values("id")[:1]
        )
        latest_snap_ids = [
            sid
            for sid in ServiceLevelObjective.objects.filter(
                organization=organization,
                pk__in=slo_ids,
            )
            .annotate(latest_snap_id=latest_snap_subq)
            .values_list("latest_snap_id", flat=True)
            if sid is not None
        ]
        latest_by_slo: dict[uuid.UUID, SLOEvaluationSnapshot] = (
            {
                snap.slo_id: snap
                for snap in SLOEvaluationSnapshot.objects.filter(
                    organization=organization,
                    pk__in=latest_snap_ids,
                )
            }
            if latest_snap_ids
            else {}
        )
        alerting_snaps_by_slo: dict[uuid.UUID, list[SLOEvaluationSnapshot]] = defaultdict(list)
        for snap in (
            SLOEvaluationSnapshot.objects.filter(
                organization=organization,
                slo_id__in=slo_ids,
                evaluated_at__gte=window_start,
                evaluated_at__lte=window_end,
                data_status__in=[
                    SLOEvaluationSnapshot.DataStatus.WARNING,
                    SLOEvaluationSnapshot.DataStatus.BREACHING,
                    SLOEvaluationSnapshot.DataStatus.EXHAUSTED,
                ],
            )
            .order_by("-evaluated_at", "-created_at", "-id")[:200]
        ):
            if len(alerting_snaps_by_slo[snap.slo_id]) < 10:
                alerting_snaps_by_slo[snap.slo_id].append(snap)

        for slo in permitted_slos:
            latest = latest_by_slo.get(slo.id)
            forecast = _compute_forecast(slo=slo, snap=latest)
            slos_out.append(
                {
                    "id": str(slo.id),
                    "name": slo.name,
                    "sli_type": slo.sli_type,
                    "target_pct": slo.target_pct,
                    "environment_slug": slo.environment.slug if slo.environment_id else None,
                    "data_status": latest.data_status if latest else "no_data",
                    "sli_value": latest.sli_value if latest else None,
                    "burn_rate": latest.burn_rate if latest else None,
                    "remaining_budget_share_pct": (
                        latest.remaining_budget_share_pct if latest else None
                    ),
                    "forecast": forecast,
                    "evaluated_at": latest.evaluated_at.isoformat() if latest else None,
                }
            )
            for snap in alerting_snaps_by_slo.get(slo.id, ()):
                history_events.append(
                    {
                        "id": f"slo-snap-{snap.id}",
                        "event_kind": f"slo_{snap.data_status}",
                        "timestamp": snap.evaluated_at.isoformat(),
                        "severity": (
                            "critical"
                            if snap.data_status in {"breaching", "exhausted"}
                            else "warning"
                        ),
                        "title": (
                            f"SLO '{slo.name}' {snap.data_status}: "
                            f"SLI={snap.sli_value if snap.sli_value is not None else 'N/A'}%"
                        ),
                        "status": snap.data_status,
                        "related_id": str(slo.id),
                    }
                )

    # Dependencies (non-leaking: exclude hidden peer services)
    dependencies_payload: dict[str, Any] = {
        "visible": False,
        "upstream": [],
        "downstream": [],
        "recent_changes": [],
    }
    if evaluator.has_permission(
        "dependency.view",
        resource=service,
    ) or evaluator.has_permission(
        "dependency.analyze",
        resource=service,
    ):
        dependencies_payload["visible"] = True
        edges = list(
            ServiceDependency.objects.select_related("source_service", "target_service")
            .filter(
                source_service__organization=organization,
                target_service__organization=organization,
                status=ServiceDependency.Status.ACTIVE,
            )
            .filter(Q(source_service=service) | Q(target_service=service))
        )
        peer_services = []
        for e in edges:
            peer = e.target_service if e.source_service_id == service.id else e.source_service
            if evaluator.has_permission(
                "service.view",
                resource=peer,
            ) and (
                evaluator.has_permission(
                    "dependency.view",
                    resource=peer,
                )
                or evaluator.has_permission(
                    "dependency.analyze",
                    resource=peer,
                )
            ):
                peer_services.append(peer)

        peer_by_id = {p.id: p for p in peer_services}
        peer_health = (
            compute_services_health_map(
                organization=organization,
                services=peer_services,
                telemetry_lookback_days=7,
                actor=actor,
                resource_access_policy=resource_access_policy,
                permission_evaluator=evaluator,
            )
            if peer_services
            else {}
        )
        for e in edges:
            if e.source_service_id == service.id and e.target_service_id in peer_by_id:
                peer = peer_by_id[e.target_service_id]
                dependencies_payload["upstream"].append(
                    {
                        "dependency_id": str(e.id),
                        "service_id": str(peer.id),
                        "service_name": peer.name,
                        "service_slug": peer.slug,
                        "dependency_type": e.dependency_type,
                        "protocol": e.protocol,
                        "source_mode": e.source_mode,
                        "health_status": peer_health[peer.id].health_status,
                    }
                )
            elif e.target_service_id == service.id and e.source_service_id in peer_by_id:
                peer = peer_by_id[e.source_service_id]
                dependencies_payload["downstream"].append(
                    {
                        "dependency_id": str(e.id),
                        "service_id": str(peer.id),
                        "service_name": peer.name,
                        "service_slug": peer.slug,
                        "dependency_type": e.dependency_type,
                        "protocol": e.protocol,
                        "source_mode": e.source_mode,
                        "health_status": peer_health[peer.id].health_status,
                    }
                )

        visible_dep_ids = [
            e.id
            for e in edges
            if (e.source_service_id == service.id and e.target_service_id in peer_by_id)
            or (e.target_service_id == service.id and e.source_service_id in peer_by_id)
        ]
        if visible_dep_ids:
            for hist in (
                ServiceDependencyHistory.objects.select_related(
                    "dependency__source_service",
                    "dependency__target_service",
                )
                .filter(
                    organization=organization,
                    dependency_id__in=visible_dep_ids,
                    created_at__gte=window_start,
                    created_at__lte=window_end,
                )
                .order_by("-created_at")[:15]
            ):
                ev_title = (
                    f"Dependency {hist.action}: "
                    f"{hist.dependency.source_service.slug} -> {hist.dependency.target_service.slug}"
                )
                dependencies_payload["recent_changes"].append(
                    {
                        "id": str(hist.id),
                        "action": hist.action,
                        "summary": ev_title,
                        "created_at": hist.created_at.isoformat(),
                    }
                )
                history_events.append(
                    {
                        "id": f"dep-hist-{hist.id}",
                        "event_kind": f"dependency_{hist.action}",
                        "timestamp": hist.created_at.isoformat(),
                        "severity": "info",
                        "title": ev_title,
                        "status": hist.action,
                        "related_id": str(hist.dependency_id),
                    }
                )

    integrations_out: list[dict[str, Any]] = []
    for it in (
        ServiceIntegration.objects.select_related("environment", "definition")
        .filter(organization=organization, service=service)
        .exclude(status=ServiceIntegration.Status.ARCHIVED)
    ):
        if filter_env is not None and it.environment_id != filter_env.id:
            continue
        if evaluator.has_permission(
            "integration.view",
            resource=service,
            environment=it.environment,
        ):
            integrations_out.append(
                {
                    "id": str(it.id),
                    "name": it.name,
                    "environment_slug": it.environment.slug,
                    "status": it.status,
                    "health_state": it.get_health_state(),
                    "last_success_at": it.last_success_at.isoformat() if it.last_success_at else None,
                    "last_failure_at": it.last_failure_at.isoformat() if it.last_failure_at else None,
                }
            )

    history_events.sort(key=lambda item: item["timestamp"], reverse=True)

    return {
        "range": resolved_range,
        "window": {"since": window_start.isoformat(), "until": window_end.isoformat()},
        "service": {
            "id": str(service.id),
            "name": service.name,
            "slug": service.slug,
            "service_type": service.service_type,
            "criticality": service.criticality,
            "lifecycle_status": service.lifecycle_status,
            "health_status": svc_health.health_status,
            "health_reasons": svc_health.health_reasons,
            "has_monitoring_data": svc_health.has_monitoring_data,
        },
        "environments": [
            {
                "id": str(env.id),
                "name": env.name,
                "slug": env.slug,
                "environment_type": env.environment_type,
                "is_restricted": env.is_restricted,
            }
            for env in visible_envs
        ],
        "selected_environment_id": str(filter_env.id) if filter_env else None,
        "permissions": {
            "metrics_visible": metrics_allowed,
            "logs_visible": logs_allowed,
            "dependencies_visible": dependencies_payload["visible"],
        },
        "golden_signals": golden,
        "anomalies": anomaly_report,
        "integrations": integrations_out,
        "correlated_alerts": alerts_out,
        "correlated_incidents": incidents_out,
        "slos": slos_out,
        "dependencies": dependencies_payload,
        "health_history": history_events[:50],
    }
