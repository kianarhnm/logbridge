"""Deterministic Operational Intelligence & Incident Analytics services.

Security & architectural invariants:
- Strictly organization-scoped using resolve_organization_for_user + centralized RBAC
  require_permission('analytics.view' / 'analytics.export').
- Bounded query windows (max 366 days) using database-level aggregations (no unbounded
  Python ORM loops and zero N+1 queries).
- Zero exposure of raw telemetry records, private payloads, user emails, or credentials.
- CSV export neutralizes spreadsheet formula-injection prefixes.
"""

from __future__ import annotations

import csv
import io
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from django.db.models import Avg, Count, DurationField, ExpressionWrapper, F, Max, Q, Sum
from django.db.models.functions import Coalesce, TruncDay, TruncWeek
from django.http import Http404
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from apps.accounts.models import User
from apps.alerts.models import Alert
from apps.collaboration.models import CollaborationRequest, KnowledgeArticle
from apps.incidents.models import Incident
from apps.organizations.models import Organization
from apps.rbac.catalog import CanonicalModule
from apps.rbac.engine import require_permission
from apps.services.models import Service
from apps.telemetry.models import LogEvent

DEFAULT_RANGE_KEY = "30d"
MAX_ANALYTICS_SPAN_DAYS = 366
RANGE_PRESETS_DAYS: dict[str, int] = {
    "7d": 7,
    "30d": 30,
    "90d": 90,
    "365d": 365,
}
SEVERITY_ORDER: tuple[str, ...] = (
    LogEvent.Severity.CRITICAL,
    LogEvent.Severity.ERROR,
    LogEvent.Severity.WARNING,
    LogEvent.Severity.INFO,
    LogEvent.Severity.DEBUG,
)
STATUS_ORDER: tuple[str, ...] = (
    Incident.Status.OPEN,
    Incident.Status.ACKNOWLEDGED,
    Incident.Status.INVESTIGATING,
    Incident.Status.RESOLVED,
    Incident.Status.CLOSED,
)


def _ensure_utc_aware(dt: datetime) -> datetime:
    if timezone.is_naive(dt):
        return timezone.make_aware(dt, UTC)
    return dt.astimezone(UTC)


def resolve_analytics_window(
    *,
    range_key: str | None = None,
    since: datetime | None = None,
    until: datetime | None = None,
    now: datetime | None = None,
) -> tuple[str, datetime, datetime]:
    """Validate and resolve a bounded [since, until] UTC analytics window."""
    reference_now = _ensure_utc_aware(now or timezone.now())
    cleaned_range = (range_key or "").strip().lower()

    if since is not None or until is not None:
        resolved_until = _ensure_utc_aware(until) if until is not None else reference_now
        resolved_since = (
            _ensure_utc_aware(since)
            if since is not None
            else resolved_until - timedelta(days=RANGE_PRESETS_DAYS[DEFAULT_RANGE_KEY])
        )
        if resolved_until < resolved_since:
            raise ValidationError(
                {"until": ["Query parameter 'until' must be greater than or equal to 'since'."]}
            )
        if (resolved_until - resolved_since) > timedelta(days=MAX_ANALYTICS_SPAN_DAYS):
            raise ValidationError(
                {
                    "since": [
                        f"Analytics date range cannot exceed {MAX_ANALYTICS_SPAN_DAYS} days."
                    ]
                }
            )
        effective_key = cleaned_range if cleaned_range in RANGE_PRESETS_DAYS else "custom"
        return effective_key, resolved_since, resolved_until

    preset = cleaned_range or DEFAULT_RANGE_KEY
    if preset not in RANGE_PRESETS_DAYS:
        allowed = ", ".join(RANGE_PRESETS_DAYS.keys())
        raise ValidationError(
            {"range": [f"Unsupported range '{preset}'. Choose one of: {allowed}."]}
        )

    days = RANGE_PRESETS_DAYS[preset]
    return preset, reference_now - timedelta(days=days), reference_now


def _validate_module_filter(monitoring_module: str | None) -> str | None:
    if monitoring_module is None or not monitoring_module.strip():
        return None
    normalized = monitoring_module.strip().lower()
    if normalized not in CanonicalModule.values:
        raise ValidationError(
            {"monitoring_module": [f"Unsupported monitoring module '{monitoring_module}'."]}
        )
    return normalized


def _resolve_optional_service(
    *,
    organization: Organization,
    service_id: uuid.UUID | None,
) -> Service | None:
    if service_id is None:
        return None
    service = Service.objects.filter(organization=organization, pk=service_id).first()
    if service is None:
        raise Http404("Service not found.")
    return service


def _round_seconds(duration: timedelta | None) -> float | None:
    if duration is None:
        return None
    seconds = duration.total_seconds()
    if seconds < 0:
        return None
    return round(seconds, 1)


def _share_pct(part: int, whole: int) -> float:
    if whole <= 0:
        return 0.0
    return round((part / whole) * 100.0, 1)


def _build_trend_buckets(
    *,
    incidents_qs: Any,
    since: datetime,
    until: datetime,
) -> tuple[str, list[dict[str, Any]]]:
    span = until - since
    use_daily = span <= timedelta(days=90)
    bucket_kind = "day" if use_daily else "week"
    trunc_fn = TruncDay("created_at", tzinfo=UTC) if use_daily else TruncWeek(
        "created_at", tzinfo=UTC
    )

    rows = (
        incidents_qs.annotate(period=trunc_fn)
        .values("period")
        .annotate(
            total_count=Count("id"),
            critical_error_count=Count(
                "id",
                filter=Q(severity__in=[LogEvent.Severity.CRITICAL, LogEvent.Severity.ERROR]),
            ),
            resolved_count=Count(
                "id",
                filter=Q(status__in=[Incident.Status.RESOLVED, Incident.Status.CLOSED]),
            ),
        )
        .order_by("period")
    )

    by_period: dict[datetime, dict[str, int]] = {}
    for row in rows:
        period_dt = row["period"]
        if period_dt is None:
            continue
        aware_period = _ensure_utc_aware(period_dt)
        if use_daily:
            normalized_key = aware_period.replace(hour=0, minute=0, second=0, microsecond=0)
        else:
            start_of_day = aware_period.replace(hour=0, minute=0, second=0, microsecond=0)
            normalized_key = start_of_day - timedelta(days=start_of_day.weekday())
        existing = by_period.setdefault(
            normalized_key,
            {"total_count": 0, "critical_error_count": 0, "resolved_count": 0},
        )
        existing["total_count"] += int(row["total_count"] or 0)
        existing["critical_error_count"] += int(row["critical_error_count"] or 0)
        existing["resolved_count"] += int(row["resolved_count"] or 0)

    series: list[dict[str, Any]] = []
    if use_daily:
        cursor = since.astimezone(UTC).replace(
            hour=0, minute=0, second=0, microsecond=0
        )
        end_cursor = until.astimezone(UTC).replace(
            hour=0, minute=0, second=0, microsecond=0
        )
        step = timedelta(days=1)
    else:
        since_day = since.astimezone(UTC).replace(
            hour=0, minute=0, second=0, microsecond=0
        )
        until_day = until.astimezone(UTC).replace(
            hour=0, minute=0, second=0, microsecond=0
        )
        cursor = since_day - timedelta(days=since_day.weekday())
        end_cursor = until_day - timedelta(days=until_day.weekday())
        step = timedelta(days=7)

    while cursor <= end_cursor:
        counts = by_period.get(
            cursor,
            {"total_count": 0, "critical_error_count": 0, "resolved_count": 0},
        )
        series.append(
            {
                "period_start": cursor.isoformat(),
                "total_count": counts["total_count"],
                "critical_error_count": counts["critical_error_count"],
                "resolved_count": counts["resolved_count"],
            }
        )
        cursor += step

    return bucket_kind, series


def _generate_deterministic_insights(
    *,
    total_incidents: int,
    active_incidents: int,
    critical_open_count: int,
    resolution_rate_pct: float,
    mttr_seconds: float | None,
    knowledge_reuse_rate_pct: float,
    resolved_closed_count: int,
    by_module: list[dict[str, Any]],
    top_services: list[dict[str, Any]],
    recurring_patterns: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    insights: list[dict[str, Any]] = []

    if total_incidents == 0:
        insights.append(
            {
                "code": "steady_state_no_incidents",
                "severity": "info",
                "title": "No Incidents Recorded in Selected Window",
                "summary": (
                    "No operational incidents matched the active filters during this time window."
                ),
                "metric_value": "0 incidents",
                "target_service_slug": None,
            }
        )
        return insights

    if recurring_patterns:
        lead_pattern = recurring_patterns[0]
        insights.append(
            {
                "code": "recurring_incident_pattern",
                "severity": "warning",
                "title": f"Recurring Pattern on {lead_pattern['service_name']}",
                "summary": (
                    f"Pattern '{lead_pattern['title']}' generated "
                    f"{lead_pattern['incident_count']} incidents and "
                    f"{lead_pattern['total_occurrences']} total alert occurrences."
                ),
                "metric_value": f"{lead_pattern['total_occurrences']} occurrences",
                "target_service_slug": lead_pattern["service_slug"],
            }
        )

    if critical_open_count > 0:
        insights.append(
            {
                "code": "unresolved_critical_backlog",
                "severity": "critical",
                "title": "Active Critical Incidents Pending Resolution",
                "summary": (
                    f"{critical_open_count} critical incidents remain open, acknowledged, or "
                    "under active investigation in this window."
                ),
                "metric_value": f"{critical_open_count} critical active",
                "target_service_slug": (
                    top_services[0]["service_slug"] if top_services else None
                ),
            }
        )
    elif active_incidents > 0 and resolution_rate_pct < 60.0:
        insights.append(
            {
                "code": "low_resolution_velocity",
                "severity": "warning",
                "title": "Resolution Rate Below Target Threshold",
                "summary": (
                    f"Only {resolution_rate_pct}% of incidents created in this window are "
                    f"resolved or closed ({active_incidents} remain active)."
                ),
                "metric_value": f"{resolution_rate_pct}% resolved",
                "target_service_slug": None,
            }
        )

    slow_modules = [
        item
        for item in by_module
        if item["avg_mttr_seconds"] is not None and item["avg_mttr_seconds"] >= 14400.0
    ]
    if slow_modules:
        slowest = max(slow_modules, key=lambda item: float(item["avg_mttr_seconds"] or 0.0))
        hours = round(float(slowest["avg_mttr_seconds"]) / 3600.0, 1)
        insights.append(
            {
                "code": "module_mttr_bottleneck",
                "severity": "warning",
                "title": f"Elevated Recovery Time in {slowest['module'].replace('_', ' ').title()}",
                "summary": (
                    f"Average time to resolve incidents in the '{slowest['module']}' module "
                    f"is {hours} hours across {slowest['resolved_count']} resolved incidents."
                ),
                "metric_value": f"{hours}h MTTR",
                "target_service_slug": None,
            }
        )

    if resolved_closed_count >= 3 and knowledge_reuse_rate_pct < 30.0:
        insights.append(
            {
                "code": "knowledge_capture_gap",
                "severity": "info",
                "title": "Incident Learnings Opportunity",
                "summary": (
                    f"Knowledge reuse coverage is {knowledge_reuse_rate_pct}% across "
                    f"{resolved_closed_count} resolved incidents; convert proven resolutions into "
                    "reusable knowledge articles."
                ),
                "metric_value": f"{knowledge_reuse_rate_pct}% KB coverage",
                "target_service_slug": None,
            }
        )

    if not insights:
        mttr_label = (
            f"{round(mttr_seconds / 60.0, 1)}m MTTR"
            if mttr_seconds is not None
            else "No closed timings"
        )
        insights.append(
            {
                "code": "operations_nominal",
                "severity": "info",
                "title": "Operational Recovery Metrics Within Baseline",
                "summary": (
                    f"Resolution rate stands at {resolution_rate_pct}% across {total_incidents} "
                    "incidents with no recurring alert correlation spikes."
                ),
                "metric_value": mttr_label,
                "target_service_slug": None,
            }
        )

    return insights


def get_organization_analytics_overview(
    *,
    organization: Organization,
    actor: User,
    range_key: str | None = None,
    since: datetime | None = None,
    until: datetime | None = None,
    monitoring_module: str | None = None,
    service_id: uuid.UUID | None = None,
    require_export_permission: bool = False,
) -> dict[str, Any]:
    """Compute organization-scoped deterministic Operational Intelligence metrics."""
    require_permission(actor, "analytics.view", organization)
    if require_export_permission:
        require_permission(actor, "analytics.export", organization, require_operational=True)

    resolved_range, window_start, window_end = resolve_analytics_window(
        range_key=range_key,
        since=since,
        until=until,
    )
    resolved_module = _validate_module_filter(monitoring_module)
    target_service = _resolve_optional_service(
        organization=organization,
        service_id=service_id,
    )

    incidents_qs = Incident.objects.filter(
        organization=organization,
        created_at__gte=window_start,
        created_at__lte=window_end,
    )
    alerts_qs = Alert.objects.filter(
        organization=organization,
        created_at__gte=window_start,
        created_at__lte=window_end,
    )
    collab_qs = CollaborationRequest.objects.filter(
        organization=organization,
        created_at__gte=window_start,
        created_at__lte=window_end,
    )
    kb_qs = KnowledgeArticle.objects.filter(
        organization=organization,
        created_at__gte=window_start,
        created_at__lte=window_end,
    )

    if resolved_module is not None:
        incidents_qs = incidents_qs.filter(monitoring_module=resolved_module)
        alerts_qs = alerts_qs.filter(monitoring_module=resolved_module)
        collab_qs = collab_qs.filter(incident__monitoring_module=resolved_module)
        kb_qs = kb_qs.filter(
            Q(source_incident__monitoring_module=resolved_module)
            | Q(source_incident__isnull=True)
        )

    if target_service is not None:
        incidents_qs = incidents_qs.filter(service=target_service)
        alerts_qs = alerts_qs.filter(service=target_service)
        collab_qs = collab_qs.filter(incident__service=target_service)
        kb_qs = kb_qs.filter(source_incident__service=target_service)

    detected_expr = F("first_detected_at")
    mtta_expr = ExpressionWrapper(F("acknowledged_at") - detected_expr, output_field=DurationField())
    mttr_expr = ExpressionWrapper(F("resolved_at") - detected_expr, output_field=DurationField())

    totals = incidents_qs.aggregate(
        total_incidents=Count("id"),
        total_alert_occurrences=Coalesce(Sum("occurrence_count"), 0),
        mtta_avg=Avg(
            mtta_expr,
            filter=Q(acknowledged_at__isnull=False) & Q(acknowledged_at__gte=detected_expr),
        ),
        mttr_avg=Avg(
            mttr_expr,
            filter=Q(resolved_at__isnull=False) & Q(resolved_at__gte=detected_expr),
        ),
        critical_open_count=Count(
            "id",
            filter=Q(severity=LogEvent.Severity.CRITICAL)
            & Q(status__in=list(Incident.ACTIVE_STATUSES)),
        ),
    )

    total_incidents = int(totals["total_incidents"] or 0)
    total_alert_occurrences = int(totals["total_alert_occurrences"] or 0)
    critical_open_count = int(totals["critical_open_count"] or 0)
    mtta_seconds = _round_seconds(totals["mtta_avg"])
    mttr_seconds = _round_seconds(totals["mttr_avg"])

    raw_status = {
        row["status"]: int(row["count"] or 0)
        for row in incidents_qs.values("status").annotate(count=Count("id"))
    }
    raw_severity = {
        row["severity"]: int(row["count"] or 0)
        for row in incidents_qs.values("severity").annotate(count=Count("id"))
    }

    open_count = raw_status.get(Incident.Status.OPEN, 0)
    acknowledged_count = raw_status.get(Incident.Status.ACKNOWLEDGED, 0)
    investigating_count = raw_status.get(Incident.Status.INVESTIGATING, 0)
    resolved_count = raw_status.get(Incident.Status.RESOLVED, 0)
    closed_count = raw_status.get(Incident.Status.CLOSED, 0)

    active_incidents = open_count + acknowledged_count + investigating_count
    resolved_closed_count = resolved_count + closed_count
    resolution_rate_pct = _share_pct(resolved_closed_count, total_incidents)

    active_alerts_count = alerts_qs.filter(status__in=list(Alert.ACTIVE_STATUSES)).count()
    escalated_collaborations_count = collab_qs.count()
    approved_resolutions_count = collab_qs.filter(
        resolution_status=CollaborationRequest.ResolutionStatus.APPROVED
    ).count()

    if resolved_module is not None and target_service is None:
        # Filter in memory over bounded KB entries when module filter is specified
        matching_kb_ids = [
            kb_id
            for kb_id, mods, src_mod in kb_qs.values_list(
                "id", "applicable_modules", "source_incident__monitoring_module"
            )
            if src_mod == resolved_module
            or (isinstance(mods, list) and resolved_module in mods)
        ]
        knowledge_articles_count = len(matching_kb_ids)
    else:
        knowledge_articles_count = kb_qs.count()

    resolved_with_kb_count = (
        incidents_qs.filter(status__in=[Incident.Status.RESOLVED, Incident.Status.CLOSED])
        .filter(knowledge_articles__isnull=False)
        .distinct()
        .count()
    )
    knowledge_reuse_rate_pct = _share_pct(resolved_with_kb_count, resolved_closed_count)

    by_severity = [
        {
            "severity": sev,
            "count": raw_severity.get(sev, 0),
            "share_pct": _share_pct(raw_severity.get(sev, 0), total_incidents),
        }
        for sev in SEVERITY_ORDER
    ]

    by_status = [
        {
            "status": st,
            "count": raw_status.get(st, 0),
            "share_pct": _share_pct(raw_status.get(st, 0), total_incidents),
        }
        for st in STATUS_ORDER
    ]

    raw_modules = {
        row["monitoring_module"]: row
        for row in incidents_qs.values("monitoring_module").annotate(
            incident_count=Count("id"),
            active_count=Count("id", filter=Q(status__in=list(Incident.ACTIVE_STATUSES))),
            resolved_count=Count(
                "id",
                filter=Q(status__in=[Incident.Status.RESOLVED, Incident.Status.CLOSED]),
            ),
            avg_mttr=Avg(
                mttr_expr,
                filter=Q(resolved_at__isnull=False) & Q(resolved_at__gte=detected_expr),
            ),
        )
    }

    by_module = []
    for module_code in CanonicalModule.values:
        row = raw_modules.get(module_code)
        mod_total = int(row["incident_count"] or 0) if row else 0
        by_module.append(
            {
                "module": module_code,
                "incident_count": mod_total,
                "active_count": int(row["active_count"] or 0) if row else 0,
                "resolved_count": int(row["resolved_count"] or 0) if row else 0,
                "share_pct": _share_pct(mod_total, total_incidents),
                "avg_mttr_seconds": _round_seconds(row["avg_mttr"]) if row else None,
            }
        )

    trend_bucket, trend_series = _build_trend_buckets(
        incidents_qs=incidents_qs,
        since=window_start,
        until=window_end,
    )

    top_services_rows = (
        incidents_qs.values(
            "service_id",
            "service__name",
            "service__slug",
            "service__criticality",
        )
        .annotate(
            incident_count=Count("id"),
            active_count=Count("id", filter=Q(status__in=list(Incident.ACTIVE_STATUSES))),
            critical_count=Count("id", filter=Q(severity=LogEvent.Severity.CRITICAL)),
            total_occurrences=Coalesce(Sum("occurrence_count"), 0),
            avg_mttr=Avg(
                mttr_expr,
                filter=Q(resolved_at__isnull=False) & Q(resolved_at__gte=detected_expr),
            ),
        )
        .order_by("-incident_count", "-critical_count", "service__name")[:10]
    )
    top_services = [
        {
            "service_id": str(row["service_id"]),
            "service_name": row["service__name"],
            "service_slug": row["service__slug"],
            "criticality": row["service__criticality"],
            "incident_count": int(row["incident_count"] or 0),
            "active_count": int(row["active_count"] or 0),
            "critical_count": int(row["critical_count"] or 0),
            "total_occurrences": int(row["total_occurrences"] or 0),
            "avg_mttr_seconds": _round_seconds(row["avg_mttr"]),
        }
        for row in top_services_rows
    ]

    recurring_rows = (
        incidents_qs.exclude(correlation_key="")
        .values(
            "correlation_key",
            "service__name",
            "service__slug",
            "monitoring_module",
        )
        .annotate(
            title=Max("title"),
            incident_count=Count("id"),
            total_occurrences=Coalesce(Sum("occurrence_count"), 0),
            last_seen_at=Coalesce(Max("last_alert_at"), Max("created_at")),
        )
        .filter(Q(incident_count__gte=2) | Q(total_occurrences__gte=2))
        .order_by("-total_occurrences", "-incident_count", "-last_seen_at")[:10]
    )
    recurring_patterns = [
        {
            "correlation_key": row["correlation_key"],
            "title": row["title"] or "Correlated operational pattern",
            "service_name": row["service__name"],
            "service_slug": row["service__slug"],
            "monitoring_module": row["monitoring_module"],
            "incident_count": int(row["incident_count"] or 0),
            "total_occurrences": int(row["total_occurrences"] or 0),
            "last_seen_at": row["last_seen_at"].isoformat() if row["last_seen_at"] else None,
        }
        for row in recurring_rows
    ]

    insights = _generate_deterministic_insights(
        total_incidents=total_incidents,
        active_incidents=active_incidents,
        critical_open_count=critical_open_count,
        resolution_rate_pct=resolution_rate_pct,
        mttr_seconds=mttr_seconds,
        knowledge_reuse_rate_pct=knowledge_reuse_rate_pct,
        resolved_closed_count=resolved_closed_count,
        by_module=by_module,
        top_services=top_services,
        recurring_patterns=recurring_patterns,
    )

    return {
        "organization_slug": organization.slug,
        "window": {
            "range": resolved_range,
            "since": window_start.isoformat(),
            "until": window_end.isoformat(),
            "monitoring_module": resolved_module,
            "service_id": str(target_service.id) if target_service else None,
        },
        "summary": {
            "total_incidents": total_incidents,
            "active_incidents": active_incidents,
            "open_incidents": open_count,
            "acknowledged_incidents": acknowledged_count,
            "investigating_incidents": investigating_count,
            "resolved_incidents": resolved_count,
            "closed_incidents": closed_count,
            "resolution_rate_pct": resolution_rate_pct,
            "mtta_seconds": mtta_seconds,
            "mttr_seconds": mttr_seconds,
            "total_alert_occurrences": total_alert_occurrences,
            "active_alerts_count": active_alerts_count,
            "escalated_collaborations_count": escalated_collaborations_count,
            "approved_resolutions_count": approved_resolutions_count,
            "knowledge_articles_count": knowledge_articles_count,
            "knowledge_reuse_rate_pct": knowledge_reuse_rate_pct,
        },
        "by_severity": by_severity,
        "by_status": by_status,
        "by_module": by_module,
        "trend": {
            "bucket": trend_bucket,
            "series": trend_series,
        },
        "top_services": top_services,
        "recurring_patterns": recurring_patterns,
        "insights": insights,
    }


def _csv_safe(value: Any) -> str:
    """Neutralize leading spreadsheet formula characters against CSV injection."""
    text = "" if value is None else str(value)
    if text and text[0] in ("=", "+", "-", "@", "\t", "\r"):
        return f"'{text}"
    return text


def build_analytics_export_csv(overview: dict[str, Any]) -> str:
    """Serialize an organization analytics overview into formula-safe CSV."""
    output = io.StringIO()
    writer = csv.writer(output, lineterminator="\n")

    writer.writerow(["section", "dimension", "metric", "value", "extra"])
    window = overview["window"]
    writer.writerow(
        [
            "window",
            _csv_safe(overview["organization_slug"]),
            _csv_safe(window["range"]),
            _csv_safe(window["since"]),
            _csv_safe(window["until"]),
        ]
    )

    for key, val in overview["summary"].items():
        writer.writerow(["summary", _csv_safe(key), "value", _csv_safe(val), ""])

    for item in overview["by_severity"]:
        writer.writerow(
            [
                "by_severity",
                _csv_safe(item["severity"]),
                "count",
                _csv_safe(item["count"]),
                _csv_safe(f"{item['share_pct']}%"),
            ]
        )

    for item in overview["by_status"]:
        writer.writerow(
            [
                "by_status",
                _csv_safe(item["status"]),
                "count",
                _csv_safe(item["count"]),
                _csv_safe(f"{item['share_pct']}%"),
            ]
        )

    for item in overview["by_module"]:
        writer.writerow(
            [
                "by_module",
                _csv_safe(item["module"]),
                "incident_count",
                _csv_safe(item["incident_count"]),
                _csv_safe(f"active={item['active_count']},resolved={item['resolved_count']}"),
            ]
        )

    trend_bucket = overview.get("trend", {}).get("bucket", "day")
    for bucket_row in overview.get("trend", {}).get("series", []):
        writer.writerow(
            [
                "trend",
                _csv_safe(bucket_row["period_start"]),
                _csv_safe(f"total_{trend_bucket}"),
                _csv_safe(bucket_row["total_count"]),
                _csv_safe(
                    f"critical_error={bucket_row['critical_error_count']},"
                    f"resolved={bucket_row['resolved_count']}"
                ),
            ]
        )

    for svc in overview["top_services"]:
        writer.writerow(
            [
                "top_services",
                _csv_safe(svc["service_name"]),
                "incident_count",
                _csv_safe(svc["incident_count"]),
                _csv_safe(
                    f"critical={svc['critical_count']},occurrences={svc['total_occurrences']}"
                ),
            ]
        )

    for pat in overview["recurring_patterns"]:
        writer.writerow(
            [
                "recurring_patterns",
                _csv_safe(pat["title"]),
                "total_occurrences",
                _csv_safe(pat["total_occurrences"]),
                _csv_safe(f"service={pat['service_name']},incidents={pat['incident_count']}"),
            ]
        )

    for ins in overview["insights"]:
        writer.writerow(
            [
                "insights",
                _csv_safe(ins["code"]),
                _csv_safe(ins["severity"]),
                _csv_safe(ins["title"]),
                _csv_safe(ins["summary"]),
            ]
        )

    return output.getvalue()
