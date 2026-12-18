"""Tenant- and RBAC-scoped Unified Operations Overview aggregation service (Phase 4.2)."""

from __future__ import annotations

import math
import uuid
from datetime import timedelta
from typing import Any

from django.db.models import Count, OuterRef, Q, Subquery
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from apps.accounts.models import User
from apps.alerts.models import Alert
from apps.incidents.models import (
    Incident,
    IncidentAffectedService,
    IncidentTimelineEvent,
    PostIncidentReview,
)
from apps.organizations.models import Organization
from apps.rbac.catalog import CanonicalModule
from apps.rbac.engine import ScopedPermissionEvaluator
from apps.rbac.resource_access import (
    ResourceAccessPolicy,
    default_module_active_checker,
)
from apps.services.dependency_engine import compute_services_health_map
from apps.services.models import Environment, Service, ServiceDependency
from apps.slos.engine import _extract_numeric_attr, _latency_to_ms
from apps.slos.models import ServiceLevelObjective, SLOEvaluationSnapshot
from apps.telemetry.models import LogEvent, MetricPoint, MetricSeries

ALLOWED_OPERATIONS_RANGES: dict[str, timedelta] = {
    "1h": timedelta(hours=1),
    "24h": timedelta(hours=24),
    "7d": timedelta(days=7),
    "30d": timedelta(days=30),
}
DEFAULT_OPERATIONS_RANGE = "24h"

_LATENCY_NAME_MARKERS: tuple[str, ...] = (
    "latency",
    "duration",
    "response_time",
    "elapsed",
)
_LATENCY_UNITS: frozenset[str] = frozenset(
    {
        "ms",
        "millisecond",
        "milliseconds",
        "s",
        "sec",
        "second",
        "seconds",
        "us",
        "µs",
        "microsecond",
        "microseconds",
        "ns",
        "nanosecond",
        "nanoseconds",
    }
)
_LATENCY_ATTR_KEYS: tuple[str, ...] = (
    "duration_ms",
    "latency_ms",
    "response_time_ms",
    "elapsed_ms",
)
_MAX_LATENCY_SAMPLES = 2000
_MAX_QUEUE_ITEMS = 10
_MAX_DEPENDENCY_EDGES = 15
_MAX_RECENT_EVENTS = 15


def parse_operations_range(raw_value: str | None) -> str:
    """Validate optional ?range query parameter strictly against supported presets."""
    if raw_value is None or not raw_value.strip():
        return DEFAULT_OPERATIONS_RANGE
    cleaned = raw_value.strip().lower()
    if cleaned not in ALLOWED_OPERATIONS_RANGES:
        raise ValidationError(
            {"range": ["range must be one of: 1h, 24h, 7d, 30d."]}
        )
    return cleaned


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


def _is_latency_series(series: MetricSeries) -> bool:
    name_lower = (series.name or "").strip().lower()
    unit_lower = (series.unit or "").strip().lower()
    if any(marker in name_lower for marker in _LATENCY_NAME_MARKERS):
        return True
    return unit_lower in _LATENCY_UNITS and "time" in name_lower


def get_unified_operations_overview(
    *,
    organization: Organization,
    actor: User,
    range_key: str = DEFAULT_OPERATIONS_RANGE,
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> dict[str, Any]:
    """Aggregate real tenant- and RBAC-scoped operations overview without fabricated fallbacks."""
    now = timezone.now()
    window_delta = ALLOWED_OPERATIONS_RANGES[range_key]
    window_start = now - window_delta

    software_module_active = default_module_active_checker(
        organization, CanonicalModule.SOFTWARE
    )

    all_services = list(
        Service.objects.select_related("owner_team")
        .filter(organization=organization)
        .order_by("name", "-created_at")
    )
    archived_services_count = sum(
        1 for svc in all_services if svc.lifecycle_status == Service.LifecycleStatus.ARCHIVED
    )
    active_services_pool = [
        svc for svc in all_services if svc.lifecycle_status != Service.LifecycleStatus.ARCHIVED
    ]

    evaluator = ScopedPermissionEvaluator(
        user=actor,
        organization=organization,
        resource_access_policy=resource_access_policy,
    )
    evaluator.prefetch_permissions(
        (
            "service.view",
            "alerts.view",
            "incident.view",
            "telemetry.logs.view",
            "telemetry.metrics.view",
            "slo.view",
            "dependency.view",
            "dependency.analyze",
            "integration.view",
        )
    )
    evaluator.prefetch_resource_grants(services=active_services_pool)

    def _can(
        code: str,
        service: Service | None = None,
        environment: Environment | None = None,
    ) -> bool:
        return evaluator.has_permission(
            code,
            resource=service,
            environment=environment,
        )

    visible_services = [svc for svc in active_services_pool if _can("service.view", svc, None)]
    visible_service_ids = [svc.id for svc in visible_services]
    svc_by_id: dict[uuid.UUID, Service] = {svc.id: svc for svc in visible_services}
    services_visible = bool(visible_services) or _can("service.view")

    visible_envs = (
        list(
            Environment.objects.select_related("service")
            .filter(service_id__in=visible_service_ids)
            .exclude(lifecycle_status=Environment.LifecycleStatus.ARCHIVED)
            .order_by("name", "-created_at")
        )
        if visible_service_ids
        else []
    )
    if visible_envs:
        evaluator.prefetch_resource_grants(environments=visible_envs)

    def _permitted_scope_ids(code: str) -> tuple[set[uuid.UUID], set[uuid.UUID]]:
        svc_ids = {svc.id for svc in visible_services if _can(code, svc, None)}
        env_ids = {env.id for env in visible_envs if _can(code, env.service, env)}
        return svc_ids, env_ids

    alerts_svc_ids, alerts_env_ids = _permitted_scope_ids("alerts.view")
    incidents_svc_ids, incidents_env_ids = _permitted_scope_ids("incident.view")
    logs_svc_ids, logs_env_ids = _permitted_scope_ids("telemetry.logs.view")
    metrics_svc_ids, metrics_env_ids = _permitted_scope_ids("telemetry.metrics.view")
    slos_svc_ids, slos_env_ids = _permitted_scope_ids("slo.view")

    dep_svc_ids = {
        svc.id
        for svc in visible_services
        if _can("dependency.view", svc, None) or _can("dependency.analyze", svc, None)
    }

    alerts_visible = bool(alerts_svc_ids or alerts_env_ids) or _can("alerts.view")
    incidents_visible = bool(incidents_svc_ids or incidents_env_ids) or _can("incident.view")
    telemetry_logs_visible = bool(logs_svc_ids or logs_env_ids) or _can("telemetry.logs.view")
    telemetry_metrics_visible = bool(metrics_svc_ids or metrics_env_ids) or _can(
        "telemetry.metrics.view"
    )
    slos_visible = bool(slos_svc_ids or slos_env_ids) or _can("slo.view")
    dependencies_visible = (
        bool(dep_svc_ids)
        or _can("dependency.view")
        or _can("dependency.analyze")
    )

    # 1. Service Health via shared canonical dependency_engine helper (RBAC-filtered)
    health_map = compute_services_health_map(
        organization=organization,
        services=visible_services,
        telemetry_lookback_days=7,
        actor=actor,
        resource_access_policy=resource_access_policy,
        permission_evaluator=evaluator,
    )

    # Per-service window log counts & error rate (only for logs-permitted environments)
    svc_log_totals: dict[uuid.UUID, int] = {}
    svc_log_errors: dict[uuid.UUID, int] = {}
    if logs_env_ids:
        for row in (
            LogEvent.objects.filter(
                organization=organization,
                environment_id__in=logs_env_ids,
                occurred_at__gte=window_start,
                occurred_at__lte=now,
            )
            .values("service_id")
            .annotate(
                total=Count("id"),
                errors=Count(
                    "id",
                    filter=Q(
                        severity__in=[
                            LogEvent.Severity.ERROR,
                            LogEvent.Severity.CRITICAL,
                        ]
                    ),
                ),
            )
        ):
            svc_log_totals[row["service_id"]] = int(row["total"])
            svc_log_errors[row["service_id"]] = int(row["errors"])

    healthy_services = 0
    warning_services = 0
    degraded_services = 0
    maintenance_services = 0
    unknown_services = 0
    critical_services_total = 0
    critical_services_degraded = 0
    service_items: list[dict[str, Any]] = []

    for svc in visible_services:
        h = health_map[svc.id]
        if h.health_status == "healthy":
            healthy_services += 1
        elif h.health_status == "warning":
            warning_services += 1
        elif h.health_status == "degraded":
            degraded_services += 1
        elif h.health_status == "maintenance":
            maintenance_services += 1
        else:
            unknown_services += 1

        if svc.criticality == Service.Criticality.TIER_1_CRITICAL:
            critical_services_total += 1
            if h.health_status in {"degraded", "warning"}:
                critical_services_degraded += 1

        svc_logs = svc_log_totals.get(svc.id, 0)
        svc_errs = svc_log_errors.get(svc.id, 0)
        svc_error_rate = (
            round((svc_errs / svc_logs) * 100.0, 2) if svc_logs > 0 else None
        )

        service_items.append(
            {
                "id": str(svc.id),
                "name": svc.name,
                "slug": svc.slug,
                "service_type": svc.service_type,
                "criticality": svc.criticality,
                "lifecycle_status": svc.lifecycle_status,
                "owner_team_name": svc.owner_team.name if svc.owner_team_id else None,
                "health_status": h.health_status,
                "has_monitoring_data": h.has_monitoring_data,
                "health_reasons": h.health_reasons,
                "active_incidents_count": h.active_incidents_count if incidents_visible else 0,
                "active_alerts_count": h.active_alerts_count if alerts_visible else 0,
                "slo_count": h.slo_count if slos_visible else 0,
                "breaching_slo_count": h.breaching_slo_count if slos_visible else 0,
                "error_rate_pct": svc_error_rate,
                "log_events_window": svc_logs,
            }
        )

    # 2. Active & Window Alerts (strictly scoped by permitted (service, environment))
    visible_active_alerts: list[Alert] = []
    alerts_resolved_in_window = 0
    if alerts_svc_ids or alerts_env_ids:
        alert_scope_q = Q()
        if alerts_svc_ids:
            alert_scope_q |= Q(environment_id__isnull=True, service_id__in=alerts_svc_ids)
        if alerts_env_ids:
            alert_scope_q |= Q(environment_id__in=alerts_env_ids)

        visible_active_alerts = list(
            Alert.objects.select_related("service", "environment")
            .prefetch_related(
                "incident_links__incident__service",
                "incident_links__incident__environment",
            )
            .filter(organization=organization, status__in=Alert.ACTIVE_STATUSES)
            .filter(alert_scope_q)
            .order_by("-last_detected_at", "-created_at")
        )
        alerts_resolved_in_window = (
            Alert.objects.filter(
                organization=organization,
                status=Alert.Status.RESOLVED,
                resolved_at__gte=window_start,
                resolved_at__lte=now,
            )
            .filter(alert_scope_q)
            .count()
        )

    active_unacknowledged_alerts = sum(
        1
        for a in visible_active_alerts
        if a.status in {Alert.Status.OPEN, Alert.Status.REOPENED}
    )
    acknowledged_alerts = sum(
        1 for a in visible_active_alerts if a.status == Alert.Status.ACKNOWLEDGED
    )
    snoozed_alerts = sum(
        1 for a in visible_active_alerts if a.status == Alert.Status.SNOOZED
    )
    critical_active_alerts = sum(
        1 for a in visible_active_alerts if a.severity == LogEvent.Severity.CRITICAL
    )

    def _resolve_alert_linked_incident(alert_obj: Alert) -> tuple[str | None, str | None]:
        if not incidents_visible:
            return None, None
        links = sorted(
            alert_obj.incident_links.all(),
            key=lambda lnk: (
                lnk.incident.status not in Incident.ACTIVE_STATUSES,
                not lnk.is_primary,
                lnk.correlated_at,
            ),
        )
        for lnk in links:
            inc_obj = lnk.incident
            if inc_obj.organization_id != organization.id:
                continue
            if _can("incident.view", inc_obj.service, inc_obj.environment):
                return str(inc_obj.id), inc_obj.title
        return None, None

    recent_active_alerts = []
    for a in visible_active_alerts[:_MAX_QUEUE_ITEMS]:
        linked_inc_id, linked_inc_title = _resolve_alert_linked_incident(a)
        recent_active_alerts.append(
            {
                "id": str(a.id),
                "title": a.title,
                "severity": a.severity,
                "status": a.status,
                "service_id": str(a.service_id),
                "service_name": a.service.name,
                "service_slug": a.service.slug,
                "environment_id": str(a.environment_id) if a.environment_id else None,
                "environment_slug": a.environment.slug if a.environment_id else None,
                "occurrence_count": a.occurrence_count,
                "linked_incident_id": linked_inc_id,
                "linked_incident_title": linked_inc_title,
                "first_detected_at": a.first_detected_at.isoformat(),
                "last_detected_at": a.last_detected_at.isoformat(),
            }
        )

    # 3. Active & Window Incidents (strictly scoped by permitted (service, environment))
    visible_active_incidents: list[Incident] = []
    incidents_resolved_in_window = 0
    mtta_minutes: float | None = None
    mtta_sample_count = 0
    mttr_minutes: float | None = None
    mttr_sample_count = 0
    severity_distribution: dict[str, int] = {
        LogEvent.Severity.CRITICAL: 0,
        LogEvent.Severity.ERROR: 0,
        LogEvent.Severity.WARNING: 0,
        LogEvent.Severity.INFO: 0,
        LogEvent.Severity.DEBUG: 0,
    }
    window_severity_distribution: dict[str, int] = {
        LogEvent.Severity.CRITICAL: 0,
        LogEvent.Severity.ERROR: 0,
        LogEvent.Severity.WARNING: 0,
        LogEvent.Severity.INFO: 0,
        LogEvent.Severity.DEBUG: 0,
    }

    bucket_specs: dict[str, tuple[int, timedelta, str]] = {
        "1h": (6, timedelta(minutes=10), "%H:%M"),
        "24h": (12, timedelta(hours=2), "%H:%M"),
        "7d": (7, timedelta(days=1), "%m-%d"),
        "30d": (6, timedelta(days=5), "%m-%d"),
    }
    bucket_count, bucket_step, bucket_label_fmt = bucket_specs[range_key]
    bucket_seconds = max(bucket_step.total_seconds(), 1.0)
    trends: list[dict[str, Any]] = []
    for idx in range(bucket_count):
        b_start = window_start + (bucket_step * idx)
        b_end = now if idx == bucket_count - 1 else (window_start + (bucket_step * (idx + 1)))
        trends.append(
            {
                "bucket_start": b_start.isoformat(),
                "bucket_end": b_end.isoformat(),
                "label": b_start.strftime(bucket_label_fmt),
                "created_count": 0,
                "resolved_count": 0,
            }
        )

    postmortem_summary = {
        "total_reviews": 0,
        "draft": 0,
        "in_review": 0,
        "published": 0,
    }
    affected_services_summary: list[dict[str, Any]] = []

    inc_scope_q = Q()
    has_inc_scope = bool(incidents_svc_ids or incidents_env_ids)
    if has_inc_scope:
        if incidents_svc_ids:
            inc_scope_q |= Q(environment_id__isnull=True, service_id__in=incidents_svc_ids)
        if incidents_env_ids:
            inc_scope_q |= Q(environment_id__in=incidents_env_ids)

        visible_active_incidents = list(
            Incident.objects.select_related("service", "environment", "post_incident_review")
            .filter(organization=organization, status__in=Incident.ACTIVE_STATUSES)
            .filter(inc_scope_q)
            .order_by("-first_detected_at", "-created_at")
        )
        incidents_resolved_in_window = (
            Incident.objects.filter(
                organization=organization,
                status__in=[Incident.Status.RESOLVED, Incident.Status.CLOSED],
            )
            .filter(
                Q(resolved_at__gte=window_start, resolved_at__lte=now)
                | Q(closed_at__gte=window_start, closed_at__lte=now)
            )
            .filter(inc_scope_q)
            .count()
        )

        # MTTA & MTTR over incidents acknowledged/resolved within the selected window
        ack_deltas: list[float] = []
        for detected_at, ack_at in (
            Incident.objects.filter(
                organization=organization,
                acknowledged_at__gte=window_start,
                acknowledged_at__lte=now,
            )
            .filter(inc_scope_q)
            .values_list("first_detected_at", "acknowledged_at")
        ):
            if detected_at is not None and ack_at is not None:
                ack_deltas.append(max((ack_at - detected_at).total_seconds() / 60.0, 0.0))
        if ack_deltas:
            mtta_sample_count = len(ack_deltas)
            mtta_minutes = round(sum(ack_deltas) / len(ack_deltas), 2)

        resolve_deltas: list[float] = []
        for detected_at, res_at in (
            Incident.objects.filter(
                organization=organization,
                resolved_at__gte=window_start,
                resolved_at__lte=now,
            )
            .filter(inc_scope_q)
            .values_list("first_detected_at", "resolved_at")
        ):
            if detected_at is not None and res_at is not None:
                resolve_deltas.append(max((res_at - detected_at).total_seconds() / 60.0, 0.0))
        if resolve_deltas:
            mttr_sample_count = len(resolve_deltas)
            mttr_minutes = round(sum(resolve_deltas) / len(resolve_deltas), 2)

        # Window severity distribution & created trends
        for sev, detected_at in (
            Incident.objects.filter(
                organization=organization,
                first_detected_at__gte=window_start,
                first_detected_at__lte=now,
            )
            .filter(inc_scope_q)
            .values_list("severity", "first_detected_at")
        ):
            if sev in window_severity_distribution:
                window_severity_distribution[sev] += 1
            if detected_at is not None:
                idx = min(
                    max(int((detected_at - window_start).total_seconds() // bucket_seconds), 0),
                    bucket_count - 1,
                )
                trends[idx]["created_count"] += 1

        # Resolved bucket trends
        for res_at in (
            Incident.objects.filter(
                organization=organization,
                resolved_at__gte=window_start,
                resolved_at__lte=now,
            )
            .filter(inc_scope_q)
            .values_list("resolved_at", flat=True)
        ):
            if res_at is not None:
                idx = min(
                    max(int((res_at - window_start).total_seconds() // bucket_seconds), 0),
                    bucket_count - 1,
                )
                trends[idx]["resolved_count"] += 1

        # Post-incident review summary scoped by incident access
        pir_scope_q = Q()
        if incidents_svc_ids:
            pir_scope_q |= Q(
                incident__environment_id__isnull=True,
                incident__service_id__in=incidents_svc_ids,
            )
        if incidents_env_ids:
            pir_scope_q |= Q(incident__environment_id__in=incidents_env_ids)
        for row in (
            PostIncidentReview.objects.filter(organization=organization)
            .filter(pir_scope_q)
            .values("status")
            .annotate(cnt=Count("id"))
        ):
            st = row["status"]
            cnt = int(row["cnt"])
            postmortem_summary["total_reviews"] += cnt
            if st in postmortem_summary:
                postmortem_summary[st] = cnt

    open_incidents = sum(
        1 for inc in visible_active_incidents if inc.status == Incident.Status.OPEN
    )
    acknowledged_incidents = sum(
        1 for inc in visible_active_incidents if inc.status == Incident.Status.ACKNOWLEDGED
    )
    investigating_incidents = sum(
        1 for inc in visible_active_incidents if inc.status == Incident.Status.INVESTIGATING
    )
    unacknowledged_incidents = sum(
        1 for inc in visible_active_incidents if inc.acknowledged_at is None
    )
    critical_open_incidents = sum(
        1 for inc in visible_active_incidents if inc.severity == LogEvent.Severity.CRITICAL
    )

    for inc in visible_active_incidents:
        if inc.severity in severity_distribution:
            severity_distribution[inc.severity] += 1

    # Aggregate affected services across visible active incidents + cascade Impact records
    if visible_active_incidents and visible_service_ids:
        svc_focal_inc_ids: dict[uuid.UUID, set[uuid.UUID]] = {}
        svc_impacted_inc_ids: dict[uuid.UUID, set[uuid.UUID]] = {}
        svc_critical_inc_ids: dict[uuid.UUID, set[uuid.UUID]] = {}

        for inc in visible_active_incidents:
            if inc.service_id in svc_by_id:
                svc_focal_inc_ids.setdefault(inc.service_id, set()).add(inc.id)
                if inc.severity == LogEvent.Severity.CRITICAL:
                    svc_critical_inc_ids.setdefault(inc.service_id, set()).add(inc.id)

        active_inc_by_id = {inc.id: inc for inc in visible_active_incidents}
        for aff_svc_id, aff_inc_id in IncidentAffectedService.objects.filter(
            organization=organization,
            incident_id__in=active_inc_by_id.keys(),
            service_id__in=visible_service_ids,
        ).values_list("service_id", "incident_id"):
            parent_inc = active_inc_by_id.get(aff_inc_id)
            if parent_inc is None:
                continue
            if aff_svc_id != parent_inc.service_id:
                svc_impacted_inc_ids.setdefault(aff_svc_id, set()).add(aff_inc_id)
                if parent_inc.severity == LogEvent.Severity.CRITICAL:
                    svc_critical_inc_ids.setdefault(aff_svc_id, set()).add(aff_inc_id)

        all_affected_svc_ids = set(svc_focal_inc_ids.keys()) | set(svc_impacted_inc_ids.keys())
        for svc_id in all_affected_svc_ids:
            svc_obj = svc_by_id.get(svc_id)
            if svc_obj is None:
                continue
            focal_cnt = len(svc_focal_inc_ids.get(svc_id, set()))
            impacted_cnt = len(svc_impacted_inc_ids.get(svc_id, set()))
            critical_cnt = len(svc_critical_inc_ids.get(svc_id, set()))
            affected_services_summary.append(
                {
                    "service_id": str(svc_obj.id),
                    "service_name": svc_obj.name,
                    "service_slug": svc_obj.slug,
                    "active_incidents_count": focal_cnt,
                    "impacted_incidents_count": impacted_cnt,
                    "critical_incidents_count": critical_cnt,
                }
            )
        affected_services_summary.sort(
            key=lambda item: (
                -(item["active_incidents_count"] + item["impacted_incidents_count"]),
                -item["critical_incidents_count"],
                item["service_name"],
            )
        )
        affected_services_summary = affected_services_summary[:_MAX_QUEUE_ITEMS]

    def _postmortem_status_for(inc: Incident) -> str | None:
        try:
            return inc.post_incident_review.status
        except PostIncidentReview.DoesNotExist:
            return None

    recent_active_incidents = [
        {
            "id": str(inc.id),
            "title": inc.title,
            "severity": inc.severity,
            "priority": inc.priority,
            "status": inc.status,
            "postmortem_status": _postmortem_status_for(inc),
            "service_id": str(inc.service_id),
            "service_name": inc.service.name,
            "service_slug": inc.service.slug,
            "environment_id": str(inc.environment_id) if inc.environment_id else None,
            "environment_slug": inc.environment.slug if inc.environment_id else None,
            "occurrence_count": inc.occurrence_count,
            "first_detected_at": inc.first_detected_at.isoformat(),
            "last_alert_at": inc.last_alert_at.isoformat() if inc.last_alert_at else None,
            "updated_at": inc.updated_at.isoformat(),
        }
        for inc in visible_active_incidents[:_MAX_QUEUE_ITEMS]
    ]

    # 4. Telemetry Error Rate & Real Latency (metrics first, then log duration attrs, else None)
    total_log_events = sum(svc_log_totals.values())
    total_error_logs = sum(svc_log_errors.values())
    error_rate_pct = (
        round((total_error_logs / total_log_events) * 100.0, 2)
        if total_log_events > 0
        else None
    )

    latency_samples_ms: list[float] = []
    latency_source = "none"

    if metrics_env_ids:
        gauge_series = [
            s
            for s in MetricSeries.objects.filter(
                organization=organization,
                environment_id__in=metrics_env_ids,
                metric_type=MetricSeries.MetricType.GAUGE,
            )
            if _is_latency_series(s)
        ]
        if gauge_series:
            series_ids = [s.id for s in gauge_series]
            points = list(
                MetricPoint.objects.select_related("series")
                .filter(
                    organization=organization,
                    series_id__in=series_ids,
                    timestamp__gte=window_start,
                    timestamp__lte=now,
                )
                .order_by("-timestamp")[:_MAX_LATENCY_SAMPLES]
            )
            for pt in points:
                ms_val = _latency_to_ms(pt.value, pt.series.unit)
                if ms_val is not None:
                    latency_samples_ms.append(ms_val)
            if latency_samples_ms:
                latency_source = "metrics"

    if not latency_samples_ms and logs_env_ids:
        recent_attrs = (
            LogEvent.objects.filter(
                organization=organization,
                environment_id__in=logs_env_ids,
                occurred_at__gte=window_start,
                occurred_at__lte=now,
            )
            .order_by("-occurred_at")
            .values_list("attributes", flat=True)[:_MAX_LATENCY_SAMPLES]
        )
        for attrs in recent_attrs:
            for attr_key in _LATENCY_ATTR_KEYS:
                val = _extract_numeric_attr(attrs, attr_key)
                if val is not None:
                    latency_samples_ms.append(val)
                    break
        if latency_samples_ms:
            latency_source = "logs"

    latency_samples_sorted = sorted(latency_samples_ms)
    latency_avg_ms = (
        round(sum(latency_samples_sorted) / len(latency_samples_sorted), 2)
        if latency_samples_sorted
        else None
    )
    p95_raw = _percentile(latency_samples_sorted, 95.0)
    latency_p95_ms = round(p95_raw, 2) if p95_raw is not None else None

    metric_points_count = (
        MetricPoint.objects.filter(
            organization=organization,
            environment_id__in=metrics_env_ids,
            timestamp__gte=window_start,
            timestamp__lte=now,
        ).count()
        if metrics_env_ids
        else 0
    )

    # 5. SLOs & Honest Availability
    active_slos: list[ServiceLevelObjective] = []
    if slos_svc_ids or slos_env_ids:
        slo_scope_q = Q()
        if slos_svc_ids:
            slo_scope_q |= Q(environment_id__isnull=True, service_id__in=slos_svc_ids)
        if slos_env_ids:
            slo_scope_q |= Q(environment_id__in=slos_env_ids)
        active_slos = list(
            ServiceLevelObjective.objects.select_related("service", "environment")
            .filter(
                organization=organization,
                service_id__in=visible_service_ids,
                status=ServiceLevelObjective.Status.ACTIVE,
            )
            .filter(slo_scope_q)
        )

    latest_snap_by_slo: dict[uuid.UUID, tuple[str, float | None, float | None, float | None]] = {}
    if active_slos:
        latest_snap_id_subq = Subquery(
            SLOEvaluationSnapshot.objects.filter(
                organization=organization,
                slo_id=OuterRef("pk"),
            )
            .order_by("-evaluated_at", "-created_at")
            .values("id")[:1]
        )
        latest_snap_ids = [
            sid
            for sid in ServiceLevelObjective.objects.filter(
                id__in=[slo.id for slo in active_slos]
            )
            .annotate(_latest_snap_id=latest_snap_id_subq)
            .values_list("_latest_snap_id", flat=True)
            if sid is not None
        ]
        if latest_snap_ids:
            for slo_id, data_status, sli_value, burn_rate, short_burn_rate in (
                SLOEvaluationSnapshot.objects.filter(id__in=latest_snap_ids)
                .values_list(
                    "slo_id",
                    "data_status",
                    "sli_value",
                    "burn_rate",
                    "short_window_burn_rate",
                )
            ):
                latest_snap_by_slo[slo_id] = (
                    data_status,
                    sli_value,
                    burn_rate,
                    short_burn_rate,
                )

    healthy_slos = 0
    warning_slos = 0
    breaching_slos = 0
    exhausted_slos = 0
    no_data_slos = 0
    insufficient_data_slos = 0
    availability_values: list[float] = []
    burn_rate_values: list[float] = []

    for slo in active_slos:
        snap = latest_snap_by_slo.get(slo.id)
        if snap is None:
            no_data_slos += 1
            insufficient_data_slos += 1
            continue
        data_status, sli_value, burn_rate, short_burn_rate = snap
        if data_status == SLOEvaluationSnapshot.DataStatus.HEALTHY:
            healthy_slos += 1
        elif data_status == SLOEvaluationSnapshot.DataStatus.WARNING:
            warning_slos += 1
        elif data_status == SLOEvaluationSnapshot.DataStatus.EXHAUSTED:
            breaching_slos += 1
            exhausted_slos += 1
        elif data_status == SLOEvaluationSnapshot.DataStatus.BREACHING:
            breaching_slos += 1
        else:
            no_data_slos += 1
            insufficient_data_slos += 1

        if data_status in {
            SLOEvaluationSnapshot.DataStatus.HEALTHY,
            SLOEvaluationSnapshot.DataStatus.WARNING,
            SLOEvaluationSnapshot.DataStatus.BREACHING,
            SLOEvaluationSnapshot.DataStatus.EXHAUSTED,
        }:
            if (
                slo.sli_type == ServiceLevelObjective.SLIType.AVAILABILITY
                and sli_value is not None
                and math.isfinite(sli_value)
            ):
                availability_values.append(float(sli_value))
            for b_val in (burn_rate, short_burn_rate):
                if b_val is not None and math.isfinite(float(b_val)):
                    burn_rate_values.append(float(b_val))

    evaluated_qualified_slos = healthy_slos + warning_slos + breaching_slos
    compliance_pct = (
        round(((healthy_slos + warning_slos) / evaluated_qualified_slos) * 100.0, 2)
        if evaluated_qualified_slos > 0
        else None
    )
    highest_burn_rate = round(max(burn_rate_values), 4) if burn_rate_values else None
    availability_pct = (
        round(sum(availability_values) / len(availability_values), 3)
        if availability_values
        else None
    )
    availability_source = "slos" if availability_pct is not None else "none"

    # 6. Service Dependencies Status (both endpoints in same org and permitted)
    dep_edges = (
        list(
            ServiceDependency.objects.select_related("source_service", "target_service")
            .filter(
                source_service__organization=organization,
                target_service__organization=organization,
                status=ServiceDependency.Status.ACTIVE,
                source_service_id__in=dep_svc_ids,
                target_service_id__in=dep_svc_ids,
            )
            .order_by("source_service__name", "target_service__name")
        )
        if dep_svc_ids
        else []
    )

    healthy_edges = 0
    impacted_edges = 0
    serialized_edges: list[dict[str, Any]] = []
    for edge in dep_edges:
        src_h = health_map.get(edge.source_service_id)
        tgt_h = health_map.get(edge.target_service_id)
        src_status = src_h.health_status if src_h else "unknown"
        tgt_status = tgt_h.health_status if tgt_h else "unknown"
        is_impacted = src_status in {"degraded", "warning"} or tgt_status in {
            "degraded",
            "warning",
        }
        if is_impacted:
            impacted_edges += 1
        elif src_status == "healthy" and tgt_status == "healthy":
            healthy_edges += 1

        if len(serialized_edges) < _MAX_DEPENDENCY_EDGES:
            serialized_edges.append(
                {
                    "id": str(edge.id),
                    "source_service_id": str(edge.source_service_id),
                    "source_service_name": edge.source_service.name,
                    "source_service_slug": edge.source_service.slug,
                    "source_health_status": src_status,
                    "target_service_id": str(edge.target_service_id),
                    "target_service_name": edge.target_service.name,
                    "target_service_slug": edge.target_service.slug,
                    "target_health_status": tgt_status,
                    "dependency_type": edge.dependency_type,
                    "protocol": edge.protocol,
                    "is_impacted": is_impacted,
                }
            )

    # 7. Recent Operational Events (IncidentTimelineEvent + recent Alert detections)
    recent_events: list[dict[str, Any]] = []
    if incidents_svc_ids or incidents_env_ids:
        timeline_scope_q = Q()
        if incidents_svc_ids:
            timeline_scope_q |= Q(
                incident__environment_id__isnull=True,
                incident__service_id__in=incidents_svc_ids,
            )
        if incidents_env_ids:
            timeline_scope_q |= Q(incident__environment_id__in=incidents_env_ids)

        timeline_rows = list(
            IncidentTimelineEvent.objects.select_related(
                "incident__service",
                "incident__environment",
            )
            .filter(
                organization=organization,
                occurred_at__gte=window_start,
                occurred_at__lte=now,
            )
            .filter(timeline_scope_q)
            .order_by("-occurred_at", "-created_at")[:_MAX_RECENT_EVENTS]
        )
        for ev in timeline_rows:
            inc = ev.incident
            if inc.service_id not in svc_by_id:
                continue
            recent_events.append(
                {
                    "id": str(ev.id),
                    "source": "incident_timeline",
                    "event_type": ev.event_type,
                    "severity": inc.severity,
                    "summary": ev.summary,
                    "service_id": str(inc.service_id),
                    "service_name": inc.service.name,
                    "service_slug": inc.service.slug,
                    "environment_slug": inc.environment.slug if inc.environment_id else None,
                    "related_incident_id": str(inc.id),
                    "related_alert_id": None,
                    "occurred_at": ev.occurred_at.isoformat(),
                }
            )

    if alerts_svc_ids or alerts_env_ids:
        alert_window_rows = list(
            Alert.objects.select_related("service", "environment")
            .filter(
                organization=organization,
                last_detected_at__gte=window_start,
                last_detected_at__lte=now,
            )
            .filter(alert_scope_q)
            .order_by("-last_detected_at", "-created_at")[:_MAX_RECENT_EVENTS]
        )
        for al in alert_window_rows:
            if al.service_id not in svc_by_id:
                continue
            recent_events.append(
                {
                    "id": f"alert-{al.id}",
                    "source": "alert",
                    "event_type": f"alert.{al.status}",
                    "severity": al.severity,
                    "summary": al.title,
                    "service_id": str(al.service_id),
                    "service_name": al.service.name,
                    "service_slug": al.service.slug,
                    "environment_slug": al.environment.slug if al.environment_id else None,
                    "related_incident_id": None,
                    "related_alert_id": str(al.id),
                    "occurred_at": al.last_detected_at.isoformat(),
                }
            )

    recent_events.sort(key=lambda item: item["occurred_at"], reverse=True)
    recent_events = recent_events[:_MAX_RECENT_EVENTS]

    # 8. Overall System Health Classification
    if degraded_services > 0 or critical_open_incidents > 0 or critical_active_alerts > 0:
        overall_status = "critical"
    elif (
        warning_services > 0
        or len(visible_active_incidents) > 0
        or len(visible_active_alerts) > 0
        or breaching_slos > 0
    ):
        overall_status = "warning"
    elif healthy_services > 0:
        overall_status = "healthy"
    else:
        overall_status = "no_data"

    return {
        "generated_at": now.isoformat(),
        "range": range_key,
        "window_start": window_start.isoformat(),
        "window_end": now.isoformat(),
        "organization": {
            "id": str(organization.id),
            "slug": organization.slug,
            "name": organization.name,
            "status": organization.status,
            "is_operational": organization.is_operational,
        },
        "overall_health": {
            "status": overall_status,
            "total_services": len(visible_services),
            "archived_services": archived_services_count if services_visible else 0,
            "healthy_services": healthy_services,
            "warning_services": warning_services,
            "degraded_services": degraded_services,
            "maintenance_services": maintenance_services,
            "unknown_services": unknown_services,
            "critical_services_total": critical_services_total,
            "critical_services_degraded": critical_services_degraded,
        },
        "alerts": {
            "total_active": len(visible_active_alerts),
            "active_unacknowledged": active_unacknowledged_alerts,
            "acknowledged": acknowledged_alerts,
            "snoozed": snoozed_alerts,
            "critical_active": critical_active_alerts,
            "resolved_in_window": alerts_resolved_in_window,
            "recent_active": recent_active_alerts,
        },
        "incidents": {
            "total_active": len(visible_active_incidents),
            "open": open_incidents,
            "acknowledged": acknowledged_incidents,
            "investigating": investigating_incidents,
            "unacknowledged_incidents": unacknowledged_incidents,
            "critical_open": critical_open_incidents,
            "resolved_or_closed_in_window": incidents_resolved_in_window,
            "mtta_minutes": mtta_minutes,
            "mtta_sample_count": mtta_sample_count,
            "mttr_minutes": mttr_minutes,
            "mttr_sample_count": mttr_sample_count,
            "severity_distribution": severity_distribution,
            "window_severity_distribution": window_severity_distribution,
            "trends": trends,
            "affected_services_summary": affected_services_summary,
            "postmortem_summary": postmortem_summary,
            "recent_active": recent_active_incidents,
        },
        "telemetry": {
            "log_events_count": total_log_events,
            "error_log_events_count": total_error_logs,
            "error_rate_pct": error_rate_pct,
            "metric_points_count": metric_points_count,
            "latency_avg_ms": latency_avg_ms,
            "latency_p95_ms": latency_p95_ms,
            "latency_sample_count": len(latency_samples_sorted),
            "latency_source": latency_source,
        },
        "slos": {
            "availability_pct": availability_pct,
            "availability_source": availability_source,
            "total_active": len(active_slos),
            "healthy": healthy_slos,
            "warning": warning_slos,
            "breaching": breaching_slos,
            "exhausted": exhausted_slos,
            "no_data": no_data_slos,
            "insufficient_data": insufficient_data_slos,
            "compliance_pct": compliance_pct,
            "highest_burn_rate": highest_burn_rate,
        },
        "dependencies": {
            "total_active": len(dep_edges),
            "healthy_edges": healthy_edges,
            "impacted_edges": impacted_edges,
            "edges": serialized_edges,
        },
        "services": service_items,
        "recent_events": recent_events,
        "permissions": {
            "software_module_active": software_module_active,
            "services_visible": services_visible,
            "alerts_visible": alerts_visible,
            "incidents_visible": incidents_visible,
            "telemetry_logs_visible": telemetry_logs_visible,
            "telemetry_metrics_visible": telemetry_metrics_visible,
            "slos_visible": slos_visible,
            "dependencies_visible": dependencies_visible,
        },
    }
