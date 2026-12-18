"""Deterministic Incident Correlation & Evidence-Based Root Cause Analysis Engine.

Design invariants:
- Correlation NEVER relies solely on timestamp proximity: every link requires
  a structural (same service, dependency topology path, shared failing upstream)
  or explicit telemetry trace/correlation relationship.
- Epistemic boundaries are strictly enforced:
  * `observed_facts`: verified persisted Alerts, Incidents, LogEvents, MetricPoints, SLOs.
  * `inferred_relationships`: derived topology/correlation edges & candidate rankings.
  * `potential_causes`: system-ranked root cause hypotheses (never auto-confirmed).
  * `confirmed_root_cause`: set ONLY by an explicit authorized operator decision.
- Degrading a dependency NEVER marks a healthy dependent service as degraded;
  each service retains its own observed health status.
- Prior IncidentRootCauseAssessment versions and append-only
  IncidentCorrelationDecision records are never overwritten when new/late
  evidence shifts rankings.
"""

from __future__ import annotations

import re
import uuid
from collections import deque
from datetime import datetime, timedelta
from typing import Any

from django.db import IntegrityError, transaction
from django.db.models import Max, OuterRef, Q, Subquery
from django.utils import timezone

from apps.accounts.models import User
from apps.alerts.models import Alert
from apps.incidents.models import (
    Incident,
    IncidentAlert,
    IncidentCorrelationDecision,
    IncidentCorrelationLink,
    IncidentRootCauseAssessment,
    IncidentTimelineEvent,
)
from apps.organizations.models import Organization
from apps.services.dependency_engine import (
    ServiceHealthSummary,
    compute_services_health_map,
)
from apps.services.models import Environment, Service, ServiceDependency
from apps.slos.models import ServiceLevelObjective, SLOEvaluationSnapshot
from apps.telemetry.models import LogEvent, MetricPoint, MetricSeries

DEFAULT_CORRELATION_WINDOW_MINUTES = 30
MIN_CORRELATION_WINDOW_MINUTES = 5
MAX_CORRELATION_WINDOW_MINUTES = 240
MIN_PERSISTABLE_CORRELATION_SCORE = 0.35

_SEVERITY_WEIGHT: dict[str, int] = {
    LogEvent.Severity.DEBUG: 1,
    LogEvent.Severity.INFO: 2,
    LogEvent.Severity.WARNING: 3,
    LogEvent.Severity.ERROR: 4,
    LogEvent.Severity.CRITICAL: 5,
}

_TRACE_ATTR_KEYS: tuple[str, ...] = (
    "trace_id",
    "traceId",
    "correlation_id",
    "correlationId",
    "request_id",
)

_LATENCY_MARKERS: tuple[str, ...] = (
    "latency",
    "slow",
    "timeout",
    "timed out",
    "deadlock",
    "lock",
    "pool",
    "exhausted",
    "saturation",
    "p95",
    "p99",
    "duration",
)

_ERROR_MARKERS: tuple[str, ...] = (
    "5xx",
    "500",
    "502",
    "503",
    "504",
    "error",
    "exception",
    "fail",
    "unavailable",
    "connection refused",
    "reset",
    "burn",
)

_TOKEN_RE = re.compile(r"[a-z0-9]{3,}")


def clamp_window_minutes(raw: int | None) -> int:
    if raw is None:
        return DEFAULT_CORRELATION_WINDOW_MINUTES
    return max(MIN_CORRELATION_WINDOW_MINUTES, min(MAX_CORRELATION_WINDOW_MINUTES, int(raw)))


def _score_to_confidence_level(score: float) -> str:
    if score >= 0.72:
        return IncidentCorrelationLink.ConfidenceLevel.HIGH
    if score >= 0.48:
        return IncidentCorrelationLink.ConfidenceLevel.MEDIUM
    return IncidentCorrelationLink.ConfidenceLevel.LOW


def _tokenize_text(*parts: str) -> set[str]:
    joined = " ".join(p.lower() for p in parts if p)
    return set(_TOKEN_RE.findall(joined))


def _contains_any_marker(text: str, markers: tuple[str, ...]) -> bool:
    lowered = text.lower()
    return any(marker in lowered for marker in markers)


def _environments_compatible(
    *,
    focal_service_id: uuid.UUID,
    focal_env: Environment | None,
    other_service_id: uuid.UUID,
    other_env: Environment | None,
) -> tuple[bool, bool, str]:
    """Return (compatible, exact_env_match, note).

    Same service: requires exact same environment_id unless one is service-wide (None).
    Cross-service: requires matching environment_type (e.g. production==production)
    unless one side is service-wide (None). Prevents staging faults correlating with
    production incidents.
    """
    if focal_service_id == other_service_id:
        if focal_env is None or other_env is None:
            return True, False, "service_wide_scope"
        if focal_env.id == other_env.id:
            return True, True, f"same_environment:{focal_env.slug}"
        return False, False, f"different_environment:{focal_env.slug}!={other_env.slug}"

    if focal_env is None or other_env is None:
        return True, False, "service_wide_compatible"
    if focal_env.environment_type == other_env.environment_type:
        return True, True, f"matching_env_type:{focal_env.environment_type}"
    return (
        False,
        False,
        f"incompatible_env_type:{focal_env.environment_type}!={other_env.environment_type}",
    )


def _compute_topology_maps(
    *,
    focal_service_id: uuid.UUID,
    active_edges: list[ServiceDependency],
    max_hops: int = 5,
) -> tuple[
    dict[uuid.UUID, dict[str, Any]],
    dict[uuid.UUID, dict[str, Any]],
    dict[uuid.UUID, set[uuid.UUID]],
]:
    """Compute upstream deps of focal, downstream consumers of focal, and full upstream sets."""
    # source_service -> target_service means source depends on target.
    outgoing: dict[uuid.UUID, list[tuple[uuid.UUID, ServiceDependency]]] = {}
    incoming: dict[uuid.UUID, list[tuple[uuid.UUID, ServiceDependency]]] = {}
    for edge in active_edges:
        outgoing.setdefault(edge.source_service_id, []).append((edge.target_service_id, edge))
        incoming.setdefault(edge.target_service_id, []).append((edge.source_service_id, edge))

    def _edge_weight(dep_type: str) -> int:
        if dep_type == ServiceDependency.DependencyType.HARD:
            return 3
        if dep_type == ServiceDependency.DependencyType.ASYNC:
            return 2
        return 1

    # Upstream BFS from focal_service_id
    upstream_info: dict[uuid.UUID, dict[str, Any]] = {}
    up_q: deque[tuple[uuid.UUID, list[uuid.UUID], int, str, str]] = deque(
        [(focal_service_id, [focal_service_id], 0, ServiceDependency.DependencyType.HARD, "unspecified")]
    )
    up_seen: dict[uuid.UUID, int] = {focal_service_id: 0}
    while up_q:
        cur_id, path, hop, weakest_type, first_proto = up_q.popleft()
        if hop >= max_hops:
            continue
        for tgt_id, edge in outgoing.get(cur_id, ()):
            if tgt_id in path:
                continue
            next_hop = hop + 1
            eff_type = (
                edge.dependency_type
                if next_hop == 1 or _edge_weight(edge.dependency_type) < _edge_weight(weakest_type)
                else weakest_type
            )
            eff_proto = edge.protocol if next_hop == 1 else first_proto
            next_path = [*path, tgt_id]
            prev = upstream_info.get(tgt_id)
            if prev is None or next_hop < prev["hop_distance"] or (
                next_hop == prev["hop_distance"] and _edge_weight(eff_type) > _edge_weight(prev["dependency_type"])
            ):
                upstream_info[tgt_id] = {
                    "hop_distance": next_hop,
                    "path_ids": next_path,
                    "dependency_type": eff_type,
                    "protocol": eff_proto,
                    "source_mode": edge.source_mode,
                }
            if tgt_id not in up_seen or next_hop <= up_seen[tgt_id]:
                up_seen[tgt_id] = next_hop
                up_q.append((tgt_id, next_path, next_hop, eff_type, eff_proto))

    # Downstream BFS from focal_service_id
    downstream_info: dict[uuid.UUID, dict[str, Any]] = {}
    dn_q: deque[tuple[uuid.UUID, list[uuid.UUID], int, str, str]] = deque(
        [(focal_service_id, [focal_service_id], 0, ServiceDependency.DependencyType.HARD, "unspecified")]
    )
    dn_seen: dict[uuid.UUID, int] = {focal_service_id: 0}
    while dn_q:
        cur_id, rev_path, hop, weakest_type, first_proto = dn_q.popleft()
        if hop >= max_hops:
            continue
        for consumer_id, edge in incoming.get(cur_id, ()):
            if consumer_id in rev_path:
                continue
            next_hop = hop + 1
            eff_type = (
                edge.dependency_type
                if next_hop == 1 or _edge_weight(edge.dependency_type) < _edge_weight(weakest_type)
                else weakest_type
            )
            eff_proto = edge.protocol if next_hop == 1 else first_proto
            # Path ordered consumer -> ... -> focal
            forward_path = [consumer_id, *rev_path]
            prev = downstream_info.get(consumer_id)
            if prev is None or next_hop < prev["hop_distance"] or (
                next_hop == prev["hop_distance"] and _edge_weight(eff_type) > _edge_weight(prev["dependency_type"])
            ):
                downstream_info[consumer_id] = {
                    "hop_distance": next_hop,
                    "path_ids": forward_path,
                    "dependency_type": eff_type,
                    "protocol": eff_proto,
                    "source_mode": edge.source_mode,
                }
            if consumer_id not in dn_seen or next_hop <= dn_seen[consumer_id]:
                dn_seen[consumer_id] = next_hop
                dn_q.append((consumer_id, forward_path, next_hop, eff_type, eff_proto))

    # All-service upstream reachability set (used for common-upstream & RCA centrality)
    all_upstreams: dict[uuid.UUID, set[uuid.UUID]] = {}
    all_svcs = set(outgoing.keys()) | set(incoming.keys())
    for sid in all_svcs:
        reachable: set[uuid.UUID] = set()
        q = deque([sid])
        while q:
            cur = q.popleft()
            for tgt_id, _ in outgoing.get(cur, ()):
                if tgt_id != sid and tgt_id not in reachable:
                    reachable.add(tgt_id)
                    q.append(tgt_id)
        all_upstreams[sid] = reachable

    return upstream_info, downstream_info, all_upstreams


def _collect_telemetry_signals(
    *,
    organization: Organization,
    window_start: datetime,
    window_end: datetime,
    focal_service_id: uuid.UUID | None = None,
    focal_env: Environment | None = None,
    env_by_id: dict[uuid.UUID, Environment] | None = None,
) -> tuple[dict[uuid.UUID, dict[str, Any]], dict[str, set[uuid.UUID]]]:
    """Summarize safe telemetry logs & metric points per service inside [window_start, window_end]."""
    signals_by_svc: dict[uuid.UUID, dict[str, Any]] = {}
    services_by_trace_id: dict[str, set[uuid.UUID]] = {}

    logs = list(
        LogEvent.objects.filter(
            organization=organization,
            occurred_at__gte=window_start,
            occurred_at__lte=window_end,
        )
        .order_by("occurred_at", "created_at")
        .values("id", "service_id", "environment_id", "severity", "event_type", "message", "occurred_at", "attributes")[:1500]
    )
    for ev in logs:
        sid = ev["service_id"]
        if focal_service_id is not None and env_by_id is not None:
            ev_env = env_by_id.get(ev["environment_id"]) if ev.get("environment_id") else None
            if not _environments_compatible(
                focal_service_id=focal_service_id,
                focal_env=focal_env,
                other_service_id=sid,
                other_env=ev_env,
            )[0]:
                continue
        entry = signals_by_svc.setdefault(
            sid,
            {
                "error_log_count": 0,
                "warning_log_count": 0,
                "total_log_count": 0,
                "earliest_fault_log_at": None,
                "has_latency_signal": False,
                "has_error_signal": False,
                "trace_ids": set(),
                "sample_log_messages": [],
                "metric_anomalies": [],
            },
        )
        entry["total_log_count"] += 1
        sev = str(ev["severity"]).lower()
        msg_blob = f"{ev['event_type']} {ev['message']}"
        if sev in {"error", "critical"}:
            entry["error_log_count"] += 1
            entry["has_error_signal"] = True
            if entry["earliest_fault_log_at"] is None or ev["occurred_at"] < entry["earliest_fault_log_at"]:
                entry["earliest_fault_log_at"] = ev["occurred_at"]
            if len(entry["sample_log_messages"]) < 3:
                entry["sample_log_messages"].append(f"[{sev.upper()}] {ev['message'][:140]}")
        elif sev == "warning":
            entry["warning_log_count"] += 1
            if entry["earliest_fault_log_at"] is None or ev["occurred_at"] < entry["earliest_fault_log_at"]:
                entry["earliest_fault_log_at"] = ev["occurred_at"]

        if _contains_any_marker(msg_blob, _LATENCY_MARKERS):
            entry["has_latency_signal"] = True
        if _contains_any_marker(msg_blob, _ERROR_MARKERS):
            entry["has_error_signal"] = True

        attrs = ev.get("attributes")
        if isinstance(attrs, dict):
            for key in _TRACE_ATTR_KEYS:
                val = attrs.get(key)
                if isinstance(val, str) and 4 <= len(val.strip()) <= 128:
                    tid = val.strip()
                    entry["trace_ids"].add(tid)
                    services_by_trace_id.setdefault(tid, set()).add(sid)

    series_rows = {
        row["id"]: row
        for row in MetricSeries.objects.filter(organization=organization).values(
            "id", "service_id", "name", "unit", "metric_type"
        )
    }
    if series_rows:
        points = list(
            MetricPoint.objects.filter(
                organization=organization,
                series_id__in=list(series_rows.keys()),
                timestamp__gte=window_start,
                timestamp__lte=window_end,
            )
            .order_by("-timestamp")
            .values("series_id", "service_id", "environment_id", "value", "timestamp")[:1000]
        )
        seen_series: set[uuid.UUID] = set()
        for pt in points:
            s_meta = series_rows.get(pt["series_id"])
            if not s_meta:
                continue
            sid = pt["service_id"]
            if focal_service_id is not None and env_by_id is not None:
                pt_env = env_by_id.get(pt["environment_id"]) if pt.get("environment_id") else None
                if not _environments_compatible(
                    focal_service_id=focal_service_id,
                    focal_env=focal_env,
                    other_service_id=sid,
                    other_env=pt_env,
                )[0]:
                    continue
            entry = signals_by_svc.setdefault(
                sid,
                {
                    "error_log_count": 0,
                    "warning_log_count": 0,
                    "total_log_count": 0,
                    "earliest_fault_log_at": None,
                    "has_latency_signal": False,
                    "has_error_signal": False,
                    "trace_ids": set(),
                    "sample_log_messages": [],
                    "metric_anomalies": [],
                },
            )
            mname = str(s_meta["name"])
            if _contains_any_marker(mname, _LATENCY_MARKERS):
                entry["has_latency_signal"] = True
            if _contains_any_marker(mname, _ERROR_MARKERS):
                entry["has_error_signal"] = True
            if pt["series_id"] not in seen_series and len(entry["metric_anomalies"]) < 5:
                seen_series.add(pt["series_id"])
                entry["metric_anomalies"].append(
                    {
                        "metric_name": mname,
                        "latest_value": pt["value"],
                        "unit": s_meta["unit"],
                        "timestamp": pt["timestamp"].isoformat(),
                    }
                )

    return signals_by_svc, services_by_trace_id


def _effective_decisions_for_incident(
    incident: Incident,
) -> tuple[
    dict[uuid.UUID, IncidentCorrelationDecision],
    dict[uuid.UUID, IncidentCorrelationDecision],
    dict[uuid.UUID, IncidentCorrelationDecision],
    list[IncidentCorrelationDecision],
]:
    """Return latest decision per target plus full append-only decision history."""
    all_decisions = list(
        IncidentCorrelationDecision.objects.select_related(
            "decided_by",
            "candidate_service",
            "related_incident",
            "correlation_link",
        )
        .filter(organization=incident.organization, incident=incident)
        .order_by("-decided_at", "-created_at")
    )
    rca_by_service: dict[uuid.UUID, IncidentCorrelationDecision] = {}
    link_by_id: dict[uuid.UUID, IncidentCorrelationDecision] = {}
    dup_by_incident: dict[uuid.UUID, IncidentCorrelationDecision] = {}

    for dec in all_decisions:
        if dec.target_type == IncidentCorrelationDecision.TargetType.ROOT_CAUSE_CANDIDATE and dec.candidate_service_id:
            rca_by_service.setdefault(dec.candidate_service_id, dec)
        elif dec.target_type == IncidentCorrelationDecision.TargetType.CORRELATION_LINK and dec.correlation_link_id:
            link_by_id.setdefault(dec.correlation_link_id, dec)
        elif dec.target_type == IncidentCorrelationDecision.TargetType.DUPLICATE_INCIDENT and dec.related_incident_id:
            dup_by_incident.setdefault(dec.related_incident_id, dec)

    return rca_by_service, link_by_id, dup_by_incident, all_decisions


def _format_path_names(path_ids: list[uuid.UUID], svc_by_id: dict[uuid.UUID, Service]) -> list[dict[str, str]]:
    return [
        {
            "service_id": str(sid),
            "service_name": svc_by_id[sid].name,
            "service_slug": svc_by_id[sid].slug,
        }
        for sid in path_ids
        if sid in svc_by_id
    ]


def evaluate_incident_correlation_and_rca(
    *,
    incident: Incident,
    window_minutes: int = DEFAULT_CORRELATION_WINDOW_MINUTES,
    trigger_reason: str = "manual_evaluation",
    actor: User | None = None,
    record_timeline_on_change: bool = False,
) -> IncidentRootCauseAssessment:
    """Run deterministic correlation & Root Cause Analysis for one Incident and persist snapshot.

    Never executes cross-tenant queries, never correlates purely on timestamp proximity,
    and preserves all prior assessment history and operator decisions.
    """
    bounded_window = clamp_window_minutes(window_minutes)
    org = incident.organization
    now = timezone.now()

    focal_start = incident.first_detected_at
    focal_end = incident.resolved_at or max(incident.last_alert_at or focal_start, focal_start)
    window_start = focal_start - timedelta(minutes=bounded_window)
    window_end = focal_end + timedelta(minutes=bounded_window)

    services = list(Service.objects.filter(organization=org).order_by("name"))
    svc_by_id: dict[uuid.UUID, Service] = {s.id: s for s in services}

    active_edges = list(
        ServiceDependency.objects.select_related("source_service", "target_service")
        .filter(
            source_service__organization=org,
            target_service__organization=org,
            status=ServiceDependency.Status.ACTIVE,
        )
        .order_by("source_service__name", "target_service__name")
    )

    upstream_info, downstream_info, all_upstreams = _compute_topology_maps(
        focal_service_id=incident.service_id,
        active_edges=active_edges,
        max_hops=5,
    )
    focal_upstreams_set = set(upstream_info.keys())

    env_by_id: dict[uuid.UUID, Environment] = {
        env.id: env
        for env in Environment.objects.filter(service__organization=org).select_related("service")
    }

    health_map: dict[uuid.UUID, ServiceHealthSummary] = compute_services_health_map(
        organization=org,
        services=services,
    )
    signals_by_svc, _ = _collect_telemetry_signals(
        organization=org,
        window_start=window_start,
        window_end=window_end,
        focal_service_id=incident.service_id,
        focal_env=incident.environment,
        env_by_id=env_by_id,
    )

    focal_tokens = _tokenize_text(incident.title, incident.description)

    # Fetch alerts and incidents inside org & window (time filter covers both first_detected and last_detected)
    linked_alert_ids_direct = set(
        IncidentAlert.objects.filter(organization=org, incident=incident).values_list("alert_id", flat=True)
    )
    candidate_alerts = list(
        Alert.objects.select_related("service", "environment", "rule")
        .filter(organization=org)
        .filter(
            Q(last_detected_at__gte=window_start, first_detected_at__lte=window_end)
            | Q(pk__in=linked_alert_ids_direct)
        )
        .order_by("first_detected_at", "created_at")
    )
    candidate_incidents = list(
        Incident.objects.select_related("service", "environment", "source_rule")
        .filter(organization=org)
        .exclude(pk=incident.pk)
        .filter(
            first_detected_at__lte=window_end,
        )
        .filter(
            Q(last_alert_at__gte=window_start)
            | Q(last_alert_at__isnull=True, first_detected_at__gte=window_start)
            | Q(status__in=Incident.ACTIVE_STATUSES)
        )
        .order_by("first_detected_at", "created_at")
    )

    alerts_by_svc: dict[uuid.UUID, list[Alert]] = {}
    for alt in candidate_alerts:
        if _environments_compatible(
            focal_service_id=incident.service_id,
            focal_env=incident.environment,
            other_service_id=alt.service_id,
            other_env=alt.environment,
        )[0]:
            alerts_by_svc.setdefault(alt.service_id, []).append(alt)

    incidents_by_svc: dict[uuid.UUID, list[Incident]] = {}
    for inc_item in candidate_incidents:
        if _environments_compatible(
            focal_service_id=incident.service_id,
            focal_env=incident.environment,
            other_service_id=inc_item.service_id,
            other_env=inc_item.environment,
        )[0]:
            incidents_by_svc.setdefault(inc_item.service_id, []).append(inc_item)

    rca_decisions_by_svc, link_decisions_by_id, dup_decisions_by_inc, _ = _effective_decisions_for_incident(
        incident
    )

    existing_alert_links: dict[uuid.UUID, IncidentCorrelationLink] = {
        lnk.related_alert_id: lnk
        for lnk in IncidentCorrelationLink.objects.filter(
            organization=org,
            incident=incident,
            related_alert__isnull=False,
        )
    }
    existing_inc_links: dict[uuid.UUID, IncidentCorrelationLink] = {
        lnk.related_incident_id: lnk
        for lnk in IncidentCorrelationLink.objects.filter(
            organization=org,
            incident=incident,
            related_incident__isnull=False,
        )
    }

    previous_latest = (
        IncidentRootCauseAssessment.objects.filter(
            organization=org,
            incident=incident,
            is_latest=True,
        )
        .order_by("-assessment_version")
        .first()
    )
    next_version = (
        (
            IncidentRootCauseAssessment.objects.filter(incident=incident).aggregate(
                max_ver=Max("assessment_version")
            )["max_ver"]
            or 0
        )
        + 1
    )

    # Helper to evaluate whether a service has active failure evidence inside the correlation window
    def _service_has_window_fault(sid: uuid.UUID) -> bool:
        if any(a.severity in {"warning", "error", "critical"} for a in alerts_by_svc.get(sid, [])):
            return True
        if any(i.status in Incident.ACTIVE_STATUSES for i in incidents_by_svc.get(sid, [])):
            return True
        sig = signals_by_svc.get(sid, {})
        return sig.get("error_log_count", 0) > 0

    def _shared_trace_between(sid_a: uuid.UUID, sid_b: uuid.UUID) -> list[str]:
        traces_a = signals_by_svc.get(sid_a, {}).get("trace_ids", set())
        traces_b = signals_by_svc.get(sid_b, {}).get("trace_ids", set())
        return sorted(traces_a & traces_b)[:5]

    # 1. Evaluate Alert Correlations (deterministic non-proximity rules)
    active_alert_link_ids: set[uuid.UUID] = set()
    correlated_alerts_by_svc: dict[uuid.UUID, list[Alert]] = {}

    for alt in candidate_alerts:
        env_ok, env_exact, env_note = _environments_compatible(
            focal_service_id=incident.service_id,
            focal_env=incident.environment,
            other_service_id=alt.service_id,
            other_env=alt.environment,
        )
        if not env_ok:
            continue

        alt_tokens = _tokenize_text(alt.title, alt.description)
        svc_sig = signals_by_svc.get(alt.service_id, {})
        shared_traces = _shared_trace_between(incident.service_id, alt.service_id)

        link_category: str | None = None
        direction: str | None = None
        rule_key: str | None = None
        score = 0.0
        supporting: list[str] = []
        contradicting: list[str] = []
        topology_path_data: list[dict[str, str]] = []
        evidence_cls = IncidentCorrelationLink.EvidenceClassification.INFERRED_RELATIONSHIP

        delta_sec = int((alt.first_detected_at - focal_start).total_seconds())

        if alt.id in linked_alert_ids_direct:
            link_category = IncidentCorrelationLink.LinkCategory.SAME_SERVICE_SIGNAL
            direction = IncidentCorrelationLink.RelationshipDirection.SAME_SERVICE
            rule_key = "direct_incident_alert_link"
            score = 0.96
            evidence_cls = IncidentCorrelationLink.EvidenceClassification.OBSERVED_FACT
            supporting.append("Alert is directly correlated to this incident via IncidentAlert.")
        elif alt.service_id == incident.service_id:
            link_category = IncidentCorrelationLink.LinkCategory.SAME_SERVICE_SIGNAL
            direction = IncidentCorrelationLink.RelationshipDirection.SAME_SERVICE
            rule_key = "same_service_window_alert"
            score = 0.72
            supporting.append(
                f"Alert fires on the same service ({alt.service.slug}) within +/-{bounded_window}m window."
            )
            if alt.rule_id == incident.source_rule_id:
                score += 0.14
                supporting.append("Matches the incident's source AlertRule.")
            if focal_tokens & alt_tokens:
                score += 0.06
                supporting.append("Alert title/description terms overlap incident context.")
        elif alt.service_id in upstream_info:
            info = upstream_info[alt.service_id]
            hop = info["hop_distance"]
            dep_type = info["dependency_type"]
            proto = info["protocol"]
            link_category = IncidentCorrelationLink.LinkCategory.TOPOLOGY_CASCADE
            direction = IncidentCorrelationLink.RelationshipDirection.UPSTREAM
            rule_key = "upstream_dependency_cascade"
            base = 0.56 if (hop == 1 and dep_type == ServiceDependency.DependencyType.HARD) else max(
                0.30, 0.48 - 0.09 * (hop - 1)
            )
            score = base
            topology_path_data = _format_path_names(info["path_ids"], svc_by_id)
            supporting.append(
                f"Incident service depends on '{alt.service.name}' ({hop}-hop {dep_type}"
                f"{f'/{proto}' if proto != 'unspecified' else ''} dependency)."
            )
            if delta_sec <= 90:
                score += 0.16
                supporting.append(
                    f"Upstream alert began before or aligned with incident ({delta_sec}s offset)."
                )
            elif delta_sec > 180:
                score -= 0.14
                contradicting.append(
                    f"Upstream alert started {delta_sec}s AFTER the focal incident began."
                )
        elif alt.service_id in downstream_info:
            info = downstream_info[alt.service_id]
            hop = info["hop_distance"]
            dep_type = info["dependency_type"]
            proto = info["protocol"]
            link_category = IncidentCorrelationLink.LinkCategory.TOPOLOGY_CASCADE
            direction = IncidentCorrelationLink.RelationshipDirection.DOWNSTREAM
            rule_key = "downstream_symptom_cascade"
            base = 0.50 if (hop == 1 and dep_type == ServiceDependency.DependencyType.HARD) else max(
                0.28, 0.43 - 0.08 * (hop - 1)
            )
            score = base
            topology_path_data = _format_path_names(info["path_ids"], svc_by_id)
            supporting.append(
                f"'{alt.service.name}' depends on incident service ({hop}-hop {dep_type}"
                f"{f'/{proto}' if proto != 'unspecified' else ''} dependency)."
            )
            if delta_sec >= -90:
                score += 0.14
                supporting.append(
                    f"Downstream symptom alert occurred aligned/after focal incident ({delta_sec}s offset)."
                )
            else:
                score -= 0.14
                contradicting.append(
                    f"Downstream alert began {-delta_sec}s BEFORE focal incident."
                )
        else:
            # Check common failing upstream dependency or explicit shared trace_id
            other_ups = all_upstreams.get(alt.service_id, set())
            common_failing_ups = [
                uid for uid in (focal_upstreams_set & other_ups) if _service_has_window_fault(uid)
            ]
            if common_failing_ups:
                link_category = IncidentCorrelationLink.LinkCategory.SHARED_ROOT_CAUSE
                direction = IncidentCorrelationLink.RelationshipDirection.PEER
                rule_key = "shared_failing_upstream"
                score = 0.44
                names = ", ".join(svc_by_id[uid].name for uid in common_failing_ups if uid in svc_by_id)
                supporting.append(
                    f"Both services share failing upstream dependency: {names}."
                )
            elif shared_traces:
                link_category = IncidentCorrelationLink.LinkCategory.TOPOLOGY_CASCADE
                direction = IncidentCorrelationLink.RelationshipDirection.PEER
                rule_key = "telemetry_trace_link"
                score = 0.52
                supporting.append(
                    f"Telemetry logs share trace/correlation identifier(s): {', '.join(shared_traces)}."
                )

        if link_category is None or rule_key is None or direction is None:
            # Explicit non-proximity gate: do NOT correlate unrelated services by time alone.
            continue

        # Pattern, severity, telemetry & env corroboration
        if _contains_any_marker(f"{alt.title} {alt.description}", _LATENCY_MARKERS) and (
            _contains_any_marker(f"{incident.title} {incident.description}", _ERROR_MARKERS)
            or _contains_any_marker(f"{incident.title} {incident.description}", _LATENCY_MARKERS)
        ):
            score += 0.10
            supporting.append("Latency/saturation pattern aligns with downstream error/timeout symptoms.")
        elif _contains_any_marker(f"{alt.title} {alt.description}", _ERROR_MARKERS) and _contains_any_marker(
            f"{incident.title} {incident.description}", _ERROR_MARKERS
        ):
            score += 0.08
            supporting.append("Error-rate / fault pattern matches across correlated services.")

        if svc_sig.get("error_log_count", 0) > 0 or svc_sig.get("metric_anomalies"):
            score += 0.08
            supporting.append(
                f"Corroborated by {svc_sig.get('error_log_count', 0)} error log(s) / "
                f"{len(svc_sig.get('metric_anomalies', []))} metric series on {alt.service.slug}."
            )
        elif alt.id not in linked_alert_ids_direct:
            contradicting.append(
                f"No corroborating telemetry log/metric points found for {alt.service.slug} in window."
            )

        if shared_traces and rule_key != "telemetry_trace_link":
            score += 0.08
            supporting.append(f"Shared trace/correlation ID(s): {', '.join(shared_traces)}.")

        if env_exact:
            score += 0.05
            supporting.append(f"Environment scope aligned ({env_note}).")

        if alt.severity in {LogEvent.Severity.CRITICAL, LogEvent.Severity.ERROR}:
            score += 0.04

        bounded_score = round(max(0.0, min(0.99, score)), 3)
        if bounded_score < MIN_PERSISTABLE_CORRELATION_SCORE and alt.id not in linked_alert_ids_direct:
            continue

        conf_level = _score_to_confidence_level(bounded_score)
        summary_payload = {
            "rule_key": rule_key,
            "window_minutes": bounded_window,
            "time_delta_seconds": delta_sec,
            "environment_match": env_note,
            "topology_path": topology_path_data,
            "shared_trace_ids": shared_traces,
            "supporting_evidence": supporting,
            "contradicting_evidence": contradicting,
            "alert_severity": alt.severity,
            "alert_occurrence_count": alt.occurrence_count,
        }

        existing = existing_alert_links.get(alt.id)
        if existing is not None:
            prior_dec = link_decisions_by_id.get(existing.id)
            next_status = existing.status
            next_cls = existing.evidence_classification
            if prior_dec is not None:
                if prior_dec.decision in {
                    IncidentCorrelationDecision.DecisionType.REJECTED,
                    IncidentCorrelationDecision.DecisionType.DISMISSED,
                }:
                    next_status = IncidentCorrelationLink.Status.REJECTED
                elif prior_dec.decision in {
                    IncidentCorrelationDecision.DecisionType.ACCEPTED,
                    IncidentCorrelationDecision.DecisionType.CONFIRMED,
                }:
                    next_status = IncidentCorrelationLink.Status.ACCEPTED
                    next_cls = IncidentCorrelationLink.EvidenceClassification.OPERATOR_CONFIRMED
            elif existing.status == IncidentCorrelationLink.Status.SUPERSEDED:
                next_status = IncidentCorrelationLink.Status.ACTIVE

            existing.link_category = link_category
            existing.relationship_direction = direction
            existing.correlation_rule_key = rule_key
            existing.correlation_score = bounded_score
            existing.confidence_level = conf_level
            existing.evidence_classification = next_cls
            existing.status = next_status
            existing.evidence_summary = summary_payload
            existing.detected_at = alt.first_detected_at
            existing.last_evaluated_at = now
            existing.evaluation_version = next_version
            existing.full_clean()
            existing.save()
            active_alert_link_ids.add(existing.id)
            if next_status != IncidentCorrelationLink.Status.REJECTED:
                correlated_alerts_by_svc.setdefault(alt.service_id, []).append(alt)
        else:
            created_link = IncidentCorrelationLink(
                organization=org,
                incident=incident,
                related_alert=alt,
                related_incident=None,
                link_category=link_category,
                relationship_direction=direction,
                correlation_rule_key=rule_key,
                correlation_score=bounded_score,
                confidence_level=conf_level,
                evidence_classification=evidence_cls,
                status=IncidentCorrelationLink.Status.ACTIVE,
                evidence_summary=summary_payload,
                detected_at=alt.first_detected_at,
                last_evaluated_at=now,
                evaluation_version=next_version,
            )
            try:
                created_link.full_clean()
                with transaction.atomic():
                    created_link.save()
            except IntegrityError:
                created_link = IncidentCorrelationLink.objects.get(
                    incident=incident, related_alert=alt
                )
            active_alert_link_ids.add(created_link.id)
            correlated_alerts_by_svc.setdefault(alt.service_id, []).append(alt)

    # Mark previously active alert links that fell outside updated rules/window as superseded (preserving operator rejected/accepted)
    for old_link in existing_alert_links.values():
        if old_link.id not in active_alert_link_ids and old_link.status == IncidentCorrelationLink.Status.ACTIVE:
            old_link.status = IncidentCorrelationLink.Status.SUPERSEDED
            old_link.last_evaluated_at = now
            old_link.save()

    # 2. Evaluate Related / Duplicate Incident Correlations
    active_inc_link_ids: set[uuid.UUID] = set()
    duplicate_candidates: list[dict[str, Any]] = []

    for other_inc in candidate_incidents:
        env_ok, env_exact, env_note = _environments_compatible(
            focal_service_id=incident.service_id,
            focal_env=incident.environment,
            other_service_id=other_inc.service_id,
            other_env=other_inc.environment,
        )
        if not env_ok:
            continue

        other_tokens = _tokenize_text(other_inc.title, other_inc.description)
        shared_tokens = focal_tokens & other_tokens
        union_tokens = focal_tokens | other_tokens
        jaccard = (len(shared_tokens) / len(union_tokens)) if union_tokens else 0.0
        shared_traces = _shared_trace_between(incident.service_id, other_inc.service_id)
        delta_sec = int((other_inc.first_detected_at - focal_start).total_seconds())

        link_category: str | None = None
        direction: str | None = None
        rule_key: str | None = None
        score = 0.0
        supporting: list[str] = []
        contradicting: list[str] = []
        topology_path_data: list[dict[str, str]] = []
        is_duplicate_warning = False

        if other_inc.service_id == incident.service_id:
            same_rule = (
                incident.source_rule_id is not None
                and other_inc.source_rule_id == incident.source_rule_id
            )
            if (
                other_inc.status in Incident.ACTIVE_STATUSES
                and (same_rule or jaccard >= 0.25 or incident.correlation_key == other_inc.correlation_key)
            ):
                link_category = IncidentCorrelationLink.LinkCategory.DUPLICATE_CANDIDATE
                direction = IncidentCorrelationLink.RelationshipDirection.DUPLICATE
                rule_key = "possible_duplicate_active_incident"
                score = 0.62 + (0.20 if same_rule else 0.0) + min(0.14, jaccard * 0.35)
                is_duplicate_warning = True
                supporting.append(
                    f"Active incident on identical service/environment with overlapping signature "
                    f"(token overlap={round(jaccard * 100)}%{', same alert rule' if same_rule else ''})."
                )
            elif other_inc.status not in Incident.ACTIVE_STATUSES and (same_rule or jaccard >= 0.40):
                link_category = IncidentCorrelationLink.LinkCategory.SAME_SERVICE_SIGNAL
                direction = IncidentCorrelationLink.RelationshipDirection.SAME_SERVICE
                rule_key = "historical_similar_incident"
                score = 0.45 + (0.15 if same_rule else 0.0)
                supporting.append("Historical incident on same service/environment with matching signature.")
        elif other_inc.service_id in upstream_info:
            info = upstream_info[other_inc.service_id]
            hop = info["hop_distance"]
            link_category = IncidentCorrelationLink.LinkCategory.TOPOLOGY_CASCADE
            direction = IncidentCorrelationLink.RelationshipDirection.UPSTREAM
            rule_key = "upstream_correlated_incident"
            score = max(0.35, 0.62 - 0.08 * (hop - 1))
            topology_path_data = _format_path_names(info["path_ids"], svc_by_id)
            supporting.append(
                f"Upstream dependency '{other_inc.service.name}' ({hop}-hop) has an active/window incident."
            )
            if delta_sec <= 90:
                score += 0.14
            else:
                score -= 0.10
                contradicting.append(f"Upstream incident opened {delta_sec}s after focal incident.")
        elif other_inc.service_id in downstream_info:
            info = downstream_info[other_inc.service_id]
            hop = info["hop_distance"]
            link_category = IncidentCorrelationLink.LinkCategory.TOPOLOGY_CASCADE
            direction = IncidentCorrelationLink.RelationshipDirection.DOWNSTREAM
            rule_key = "downstream_correlated_incident"
            score = max(0.35, 0.56 - 0.08 * (hop - 1))
            topology_path_data = _format_path_names(info["path_ids"], svc_by_id)
            supporting.append(
                f"Downstream dependent '{other_inc.service.name}' ({hop}-hop) has a correlated incident."
            )
            if delta_sec >= -90:
                score += 0.12
            else:
                score -= 0.10
                contradicting.append(f"Downstream incident opened {-delta_sec}s before focal incident.")
        else:
            other_ups = all_upstreams.get(other_inc.service_id, set())
            common_failing_ups = [
                uid for uid in (focal_upstreams_set & other_ups) if _service_has_window_fault(uid)
            ]
            if common_failing_ups:
                link_category = IncidentCorrelationLink.LinkCategory.SHARED_ROOT_CAUSE
                direction = IncidentCorrelationLink.RelationshipDirection.PEER
                rule_key = "shared_failing_upstream_incident"
                score = 0.46
                names = ", ".join(svc_by_id[uid].name for uid in common_failing_ups if uid in svc_by_id)
                supporting.append(f"Both incidents share failing upstream service(s): {names}.")
            elif shared_traces:
                link_category = IncidentCorrelationLink.LinkCategory.TOPOLOGY_CASCADE
                direction = IncidentCorrelationLink.RelationshipDirection.PEER
                rule_key = "telemetry_trace_incident_link"
                score = 0.54
                supporting.append(f"Shared trace/correlation ID(s): {', '.join(shared_traces)}.")

        if link_category is None or direction is None or rule_key is None:
            continue

        if env_exact:
            score += 0.05
        bounded_score = round(max(0.0, min(0.99, score)), 3)
        if bounded_score < MIN_PERSISTABLE_CORRELATION_SCORE:
            continue

        conf_level = _score_to_confidence_level(bounded_score)
        summary_payload = {
            "rule_key": rule_key,
            "window_minutes": bounded_window,
            "time_delta_seconds": delta_sec,
            "environment_match": env_note,
            "topology_path": topology_path_data,
            "shared_trace_ids": shared_traces,
            "supporting_evidence": supporting,
            "contradicting_evidence": contradicting,
            "related_incident_status": other_inc.status,
            "related_incident_severity": other_inc.severity,
        }

        existing = existing_inc_links.get(other_inc.id)
        if existing is not None:
            prior_dec = link_decisions_by_id.get(existing.id) or dup_decisions_by_inc.get(other_inc.id)
            next_status = existing.status
            next_cls = existing.evidence_classification
            if prior_dec is not None:
                if prior_dec.decision in {
                    IncidentCorrelationDecision.DecisionType.REJECTED,
                    IncidentCorrelationDecision.DecisionType.DISMISSED,
                }:
                    next_status = IncidentCorrelationLink.Status.REJECTED
                elif prior_dec.decision in {
                    IncidentCorrelationDecision.DecisionType.ACCEPTED,
                    IncidentCorrelationDecision.DecisionType.CONFIRMED,
                }:
                    next_status = IncidentCorrelationLink.Status.ACCEPTED
                    next_cls = IncidentCorrelationLink.EvidenceClassification.OPERATOR_CONFIRMED
            elif existing.status == IncidentCorrelationLink.Status.SUPERSEDED:
                next_status = IncidentCorrelationLink.Status.ACTIVE

            existing.link_category = link_category
            existing.relationship_direction = direction
            existing.correlation_rule_key = rule_key
            existing.correlation_score = bounded_score
            existing.confidence_level = conf_level
            existing.evidence_classification = next_cls
            existing.status = next_status
            existing.evidence_summary = summary_payload
            existing.detected_at = other_inc.first_detected_at
            existing.last_evaluated_at = now
            existing.evaluation_version = next_version
            existing.full_clean()
            existing.save()
            active_inc_link_ids.add(existing.id)
            link_obj = existing
        else:
            link_obj = IncidentCorrelationLink(
                organization=org,
                incident=incident,
                related_alert=None,
                related_incident=other_inc,
                link_category=link_category,
                relationship_direction=direction,
                correlation_rule_key=rule_key,
                correlation_score=bounded_score,
                confidence_level=conf_level,
                evidence_classification=IncidentCorrelationLink.EvidenceClassification.INFERRED_RELATIONSHIP,
                status=IncidentCorrelationLink.Status.ACTIVE,
                evidence_summary=summary_payload,
                detected_at=other_inc.first_detected_at,
                last_evaluated_at=now,
                evaluation_version=next_version,
            )
            try:
                link_obj.full_clean()
                with transaction.atomic():
                    link_obj.save()
            except IntegrityError:
                link_obj = IncidentCorrelationLink.objects.get(
                    incident=incident, related_incident=other_inc
                )
            active_inc_link_ids.add(link_obj.id)

        if is_duplicate_warning and link_obj.status != IncidentCorrelationLink.Status.REJECTED:
            dup_dec = dup_decisions_by_inc.get(other_inc.id)
            if not (dup_dec and dup_dec.decision == IncidentCorrelationDecision.DecisionType.DISMISSED):
                duplicate_candidates.append(
                    {
                        "incident_id": str(other_inc.id),
                        "title": other_inc.title,
                        "status": other_inc.status,
                        "severity": other_inc.severity,
                        "service_id": str(other_inc.service_id),
                        "service_name": other_inc.service.name,
                        "environment_id": str(other_inc.environment_id) if other_inc.environment_id else None,
                        "environment_slug": other_inc.environment.slug if other_inc.environment_id else None,
                        "score": bounded_score,
                        "confidence_level": conf_level,
                        "reasons": supporting,
                        "operator_decision": dup_dec.decision if dup_dec else None,
                    }
                )

    for old_link in existing_inc_links.values():
        if old_link.id not in active_inc_link_ids and old_link.status == IncidentCorrelationLink.Status.ACTIVE:
            old_link.status = IncidentCorrelationLink.Status.SUPERSEDED
            old_link.last_evaluated_at = now
            old_link.save()

    # 3. Root Cause Candidate Analysis
    # Candidate services: focal service + any upstream service (with fault evidence or referenced in window)
    candidate_service_ids: set[uuid.UUID] = {incident.service_id}
    for uid in upstream_info.keys():
        if _service_has_window_fault(uid) or alerts_by_svc.get(uid) or incidents_by_svc.get(uid):
            candidate_service_ids.add(uid)
    # Include focal service's immediate/2-hop upstreams if explicitly opted into by operator decision
    for sid in rca_decisions_by_svc.keys():
        if sid in svc_by_id:
            candidate_service_ids.add(sid)

    # Downstream services exhibiting actual fault signals in window
    failing_downstream_ids = [
        did for did in downstream_info.keys() if _service_has_window_fault(did)
    ]

    # Collect active SLOs across focal + upstream + downstream scope for impact visibility
    slo_scope_ids = list({incident.service_id, *upstream_info.keys(), *downstream_info.keys()})
    slos = list(
        ServiceLevelObjective.objects.select_related("service", "environment")
        .filter(
            organization=org,
            service_id__in=slo_scope_ids,
            status=ServiceLevelObjective.Status.ACTIVE,
        )
        .order_by("service__name", "name")
    )
    slo_ids = [s.id for s in slos]
    latest_snaps: dict[uuid.UUID, SLOEvaluationSnapshot] = {}
    if slo_ids:
        latest_snap_id_subq = Subquery(
            SLOEvaluationSnapshot.objects.filter(
                organization=org,
                slo_id=OuterRef("pk"),
            )
            .order_by("-evaluated_at", "-created_at")
            .values("id")[:1]
        )
        latest_snap_ids = [
            sid
            for sid in ServiceLevelObjective.objects.filter(id__in=slo_ids)
            .annotate(_latest_snap_id=latest_snap_id_subq)
            .values_list("_latest_snap_id", flat=True)
            if sid is not None
        ]
        if latest_snap_ids:
            for snap in SLOEvaluationSnapshot.objects.filter(id__in=latest_snap_ids):
                latest_snaps[snap.slo_id] = snap

    affected_slos_all: list[dict[str, Any]] = []
    for slo in slos:
        snap = latest_snaps.get(slo.id)
        impact_type = "direct" if slo.service_id == incident.service_id else (
            "upstream_dependency" if slo.service_id in upstream_info else "indirect_dependency"
        )
        affected_slos_all.append(
            {
                "slo_id": str(slo.id),
                "name": slo.name,
                "service_id": str(slo.service_id),
                "service_name": slo.service.name,
                "service_slug": slo.service.slug,
                "environment_id": str(slo.environment_id) if slo.environment_id else None,
                "environment_slug": slo.environment.slug if slo.environment_id else None,
                "sli_type": slo.sli_type,
                "target_pct": slo.target_pct,
                "impact_type": impact_type,
                "current_data_status": snap.data_status if snap else "no_data",
                "current_sli_value": snap.sli_value if snap else None,
                "remaining_budget_share_pct": snap.remaining_budget_share_pct if snap else None,
                "burn_rate": snap.burn_rate if snap else None,
            }
        )

    # Build observed_facts, inferred_relationships, telemetry_gaps
    observed_facts: list[dict[str, Any]] = [
        {
            "fact_type": "focal_incident",
            "service_id": str(incident.service_id),
            "service_name": incident.service.name,
            "environment_id": str(incident.environment_id) if incident.environment_id else None,
            "timestamp": focal_start.isoformat(),
            "summary": (
                f"Focal incident '{incident.title}' ({incident.severity.upper()}, {incident.status.upper()}) "
                f"opened on {incident.service.name}."
            ),
        }
    ]
    for alt in candidate_alerts:
        if alt.service_id == incident.service_id or alt.service_id in upstream_info or alt.service_id in downstream_info:
            env_ok, _, _ = _environments_compatible(
                focal_service_id=incident.service_id,
                focal_env=incident.environment,
                other_service_id=alt.service_id,
                other_env=alt.environment,
            )
            if env_ok:
                observed_facts.append(
                    {
                        "fact_type": "alert",
                        "alert_id": str(alt.id),
                        "service_id": str(alt.service_id),
                        "service_name": alt.service.name,
                        "environment_id": str(alt.environment_id) if alt.environment_id else None,
                        "timestamp": alt.first_detected_at.isoformat(),
                        "summary": (
                            f"Alert '{alt.title}' ({alt.severity.upper()}, {alt.occurrence_count}x) "
                            f"on {alt.service.name}."
                        ),
                    }
                )

    telemetry_gaps: list[str] = []
    if not signals_by_svc.get(incident.service_id):
        telemetry_gaps.append(
            f"No normalized telemetry logs or metric points recorded on {incident.service.name} inside the correlation window."
        )
    if not upstream_info and not downstream_info:
        telemetry_gaps.append(
            f"No active service dependencies configured for {incident.service.name}; correlation is restricted to same-service signals and trace attributes."
        )

    # Evaluate each RCA candidate
    candidates: list[dict[str, Any]] = []
    inferred_relationships: list[dict[str, Any]] = []

    for cand_sid in candidate_service_ids:
        cand_svc = svc_by_id.get(cand_sid)
        if cand_svc is None:
            continue

        cand_alerts = [
            a
            for a in alerts_by_svc.get(cand_sid, [])
            if _environments_compatible(
                focal_service_id=incident.service_id,
                focal_env=incident.environment,
                other_service_id=a.service_id,
                other_env=a.environment,
            )[0]
        ]
        cand_incidents = [
            i
            for i in incidents_by_svc.get(cand_sid, [])
            if _environments_compatible(
                focal_service_id=incident.service_id,
                focal_env=incident.environment,
                other_service_id=i.service_id,
                other_env=i.environment,
            )[0]
        ]
        if cand_sid == incident.service_id:
            cand_incidents_all = [incident, *cand_incidents]
        else:
            cand_incidents_all = cand_incidents

        cand_sig = signals_by_svc.get(cand_sid, {})
        cand_health = health_map.get(cand_sid)
        cand_own_health_status = cand_health.health_status if cand_health else "unknown"
        cand_op_dec = rca_decisions_by_svc.get(cand_sid)

        supporting: list[str] = []
        contradicting: list[str] = []
        topology_paths: list[list[dict[str, str]]] = []
        related_alert_ids = [str(a.id) for a in cand_alerts]
        related_inc_ids = [str(i.id) for i in cand_incidents_all]

        score = 0.0
        # 1) Direct fault evidence on candidate
        if cand_alerts:
            max_sev = max(_SEVERITY_WEIGHT.get(a.severity, 1) for a in cand_alerts)
            score += 0.22 + 0.04 * max_sev
            supporting.append(
                f"{len(cand_alerts)} alert(s) detected on {cand_svc.name} in window (peak severity rank {max_sev}/5)."
            )
        elif cand_incidents and cand_sid != incident.service_id:
            score += 0.20
            supporting.append(
                f"{len(cand_incidents)} incident(s) recorded on {cand_svc.name} in window."
            )
        elif cand_sid == incident.service_id:
            score += 0.22
            supporting.append(f"Focal incident originated on {cand_svc.name}.")
        else:
            contradicting.append(f"No alerts detected on {cand_svc.name} during the correlation window.")

        # 2) Telemetry evidence on candidate
        err_logs = cand_sig.get("error_log_count", 0)
        if err_logs > 0:
            score += min(0.14, 0.06 + 0.02 * min(err_logs, 4))
            supporting.append(f"{err_logs} error/critical log event(s) ingested for {cand_svc.name}.")
        elif cand_sig.get("metric_anomalies"):
            score += 0.08
            supporting.append(
                f"{len(cand_sig['metric_anomalies'])} metric series sampled on {cand_svc.name} in window."
            )
        else:
            contradicting.append(f"No error telemetry logs or anomaly metrics ingested on {cand_svc.name} in window.")

        # 3) Own health vs dependency explanation
        if cand_own_health_status in {"degraded", "warning"}:
            score += 0.08
            supporting.append(
                f"Service's own observed health is '{cand_own_health_status}' ({', '.join(cand_health.health_reasons[:2]) if cand_health else ''})."
            )
        elif cand_own_health_status == "healthy":
            score -= 0.14
            contradicting.append(
                f"{cand_svc.name}'s own observed health is HEALTHY with zero active alerts/breaches."
            )

        # 4) Topological causal position
        cand_downstreams_affected: list[dict[str, Any]] = []
        if cand_sid == incident.service_id:
            # Check if an upstream dependency of focal already exhibits active fault evidence
            faulting_ups = [
                uid for uid in upstream_info.keys() if _service_has_window_fault(uid)
            ]
            if faulting_ups:
                score -= 0.18
                up_names = ", ".join(svc_by_id[u].name for u in faulting_ups if u in svc_by_id)
                contradicting.append(
                    f"Upstream dependency {up_names} already exhibits faults/alerts inside the window, suggesting {cand_svc.name} may be experiencing a cascading symptom."
                )
            else:
                score += 0.16
                supporting.append(
                    f"No faulting upstream dependencies detected for {cand_svc.name}; failure appears localized or self-originated."
                )
            for did, dn_info in downstream_info.items():
                d_svc = svc_by_id.get(did)
                if not d_svc:
                    continue
                d_health = health_map.get(did)
                cand_downstreams_affected.append(
                    {
                        "service_id": str(did),
                        "service_name": d_svc.name,
                        "service_slug": d_svc.slug,
                        "hop_distance": dn_info["hop_distance"],
                        "impact_type": "direct" if dn_info["hop_distance"] == 1 else "indirect",
                        "observed_health_status": d_health.health_status if d_health else "unknown",
                        "has_window_fault": did in failing_downstream_ids,
                    }
                )
        else:
            up_meta = upstream_info.get(cand_sid)
            if up_meta is not None:
                hop = up_meta["hop_distance"]
                topology_paths.append(_format_path_names(up_meta["path_ids"], svc_by_id))
                # Count how many services in the cluster depend on cand_sid AND show fault signals
                affected_consumers = [
                    sid
                    for sid in ({incident.service_id} | set(failing_downstream_ids) | set(upstream_info.keys()))
                    if sid != cand_sid and cand_sid in all_upstreams.get(sid, set()) and (
                        sid == incident.service_id or _service_has_window_fault(sid)
                    )
                ]
                score += 0.18 + min(0.14, 0.06 * len(affected_consumers))
                supporting.append(
                    f"Upstream {hop}-hop dependency of {incident.service.name} with {len(affected_consumers)} affected downstream service(s)."
                )
                inferred_relationships.append(
                    {
                        "relationship_type": "upstream_dependency_path",
                        "from_service": incident.service.name,
                        "to_service": cand_svc.name,
                        "hop_distance": hop,
                        "dependency_type": up_meta["dependency_type"],
                        "protocol": up_meta["protocol"],
                        "path": _format_path_names(up_meta["path_ids"], svc_by_id),
                    }
                )

                # Earliest timestamp comparison against focal incident
                cand_times = [a.first_detected_at for a in cand_alerts] + [i.first_detected_at for i in cand_incidents]
                if cand_sig.get("earliest_fault_log_at"):
                    cand_times.append(cand_sig["earliest_fault_log_at"])
                if cand_times:
                    earliest_cand = min(cand_times)
                    delta = int((earliest_cand - focal_start).total_seconds())
                    if delta <= 30:
                        score += 0.14
                        supporting.append(
                            f"Earliest fault on {cand_svc.name} preceded/aligned with focal incident ({delta}s)."
                        )
                    elif delta > 120:
                        score -= 0.18
                        contradicting.append(
                            f"Fault signals on {cand_svc.name} appeared {delta}s AFTER the focal incident started."
                        )

                # Check if cand_svc itself has a faulting upstream dependency
                cand_own_faulting_ups = [
                    uid for uid in all_upstreams.get(cand_sid, set()) if _service_has_window_fault(uid)
                ]
                if not cand_own_faulting_ups:
                    score += 0.10
                    supporting.append(
                        f"{cand_svc.name} has no deeper faulting upstream dependencies (root of observed cascade)."
                    )
                else:
                    score -= 0.08
                    deeper_names = ", ".join(
                        svc_by_id[u].name for u in cand_own_faulting_ups if u in svc_by_id
                    )
                    contradicting.append(
                        f"{cand_svc.name} itself depends on failing upstream service(s): {deeper_names}."
                    )

                for sid in ({incident.service_id} | set(downstream_info.keys()) | set(upstream_info.keys())):
                    if sid != cand_sid and cand_sid in all_upstreams.get(sid, set()):
                        d_svc = svc_by_id.get(sid)
                        if not d_svc:
                            continue
                        d_health = health_map.get(sid)
                        cand_downstreams_affected.append(
                            {
                                "service_id": str(sid),
                                "service_name": d_svc.name,
                                "service_slug": d_svc.slug,
                                "hop_distance": 1 if sid == incident.service_id and hop == 1 else 2,
                                "impact_type": "direct" if sid == incident.service_id and hop == 1 else "indirect",
                                "observed_health_status": d_health.health_status if d_health else "unknown",
                                "has_window_fault": sid == incident.service_id or _service_has_window_fault(sid),
                            }
                        )

        # Operator decision semantics (never auto-confirm!)
        classification = "potential_cause"
        operator_status = cand_op_dec.decision if cand_op_dec else None
        if cand_op_dec is not None:
            if cand_op_dec.decision == IncidentCorrelationDecision.DecisionType.CONFIRMED:
                classification = "confirmed_root_cause"
                supporting.append(
                    f"Confirmed as root cause by operator {cand_op_dec.decided_by.email}"
                    f"{f': {cand_op_dec.reason}' if cand_op_dec.reason else '.'}"
                )
            elif cand_op_dec.decision == IncidentCorrelationDecision.DecisionType.REJECTED:
                classification = "rejected_by_operator"
                contradicting.append(
                    f"Rejected by operator {cand_op_dec.decided_by.email}"
                    f"{f': {cand_op_dec.reason}' if cand_op_dec.reason else '.'}"
                )

        bounded_score = round(max(0.05, min(0.99, score)), 3)
        conf_level = (
            IncidentRootCauseAssessment.ConfidenceLevel.INSUFFICIENT
            if bounded_score < 0.30 and not cand_alerts and err_logs == 0
            else _score_to_confidence_level(bounded_score)
        )

        # Honest confidence explanation
        explanation = (
            f"Candidate '{cand_svc.name}' scored {round(bounded_score * 100)}% ({conf_level}) "
            f"based on {len(supporting)} supporting signal(s) and {len(contradicting)} counter/gap indicator(s). "
            + (
                "Explicitly confirmed by authorized operator."
                if classification == "confirmed_root_cause"
                else "Explicitly rejected by operator; preserved for audit."
                if classification == "rejected_by_operator"
                else "Inferred hypothesis — requires human verification before marking confirmed."
            )
        )

        candidates.append(
            {
                "service_id": str(cand_svc.id),
                "service_name": cand_svc.name,
                "service_slug": cand_svc.slug,
                "service_type": cand_svc.service_type,
                "criticality": cand_svc.criticality,
                "observed_health_status": cand_own_health_status,
                "score": bounded_score,
                "confidence_level": conf_level,
                "classification": classification,
                "operator_decision": operator_status,
                "operator_decision_by": cand_op_dec.decided_by.email if cand_op_dec else None,
                "operator_decision_at": cand_op_dec.decided_at.isoformat() if cand_op_dec else None,
                "operator_decision_reason": cand_op_dec.reason if cand_op_dec else "",
                "confidence_explanation": explanation,
                "supporting_evidence": supporting,
                "contradicting_evidence": contradicting,
                "related_alert_ids": related_alert_ids,
                "related_incident_ids": related_inc_ids,
                "affected_downstream_services": cand_downstreams_affected,
                "topology_paths": topology_paths,
            }
        )

    # Sort candidates: confirmed first, then non-rejected by score desc, then rejected by score desc
    def _candidate_sort_key(item: dict[str, Any]) -> tuple[int, float]:
        cls = item["classification"]
        tier = 2 if cls == "confirmed_root_cause" else (1 if cls == "potential_cause" else 0)
        return (tier, float(item["score"]))

    candidates.sort(key=_candidate_sort_key, reverse=True)

    # Pure evidence ranking (before operator overrides) to detect evidence shifts cleanly
    evidence_ranked = sorted(candidates, key=lambda c: float(c["score"]), reverse=True)
    system_top = evidence_ranked[0] if evidence_ranked else None

    confirmed_candidate = next(
        (c for c in candidates if c["classification"] == "confirmed_root_cause"),
        None,
    )
    non_rejected_candidates = [c for c in candidates if c["classification"] != "rejected_by_operator"]
    top_candidate = confirmed_candidate or (non_rejected_candidates[0] if non_rejected_candidates else None)

    evidence_shift_detected = False
    if confirmed_candidate and system_top and confirmed_candidate["service_id"] != system_top["service_id"]:
        evidence_shift_detected = True

    top_service_obj = (
        svc_by_id.get(uuid.UUID(top_candidate["service_id"]))
        if top_candidate is not None
        else None
    )
    top_score = float(top_candidate["score"]) if top_candidate is not None else None
    top_conf_level = (
        str(top_candidate["confidence_level"])
        if top_candidate is not None
        else IncidentRootCauseAssessment.ConfidenceLevel.INSUFFICIENT
    )

    payload = {
        "window_minutes": bounded_window,
        "window_start": window_start.isoformat(),
        "window_end": window_end.isoformat(),
        "focal_service": {
            "service_id": str(incident.service_id),
            "service_name": incident.service.name,
            "service_slug": incident.service.slug,
            "observed_health_status": (
                health_map[incident.service_id].health_status
                if incident.service_id in health_map
                else "unknown"
            ),
        },
        "observed_facts": observed_facts,
        "inferred_relationships": inferred_relationships,
        "candidates": candidates,
        "confirmed_root_cause": confirmed_candidate,
        "system_top_candidate_service_id": system_top["service_id"] if system_top else None,
        "evidence_shift_detected": evidence_shift_detected,
        "duplicate_incident_candidates": duplicate_candidates,
        "affected_slos": affected_slos_all,
        "telemetry_gaps": telemetry_gaps,
    }

    # Persist assessment safely with savepoint retry (retaining prior versions!)
    assessment: IncidentRootCauseAssessment | None = None
    for attempt in range(4):
        try:
            with transaction.atomic():
                persisted_version = (
                    IncidentRootCauseAssessment.objects.filter(incident=incident).aggregate(
                        max_ver=Max("assessment_version")
                    )["max_ver"]
                    or 0
                ) + 1
                IncidentRootCauseAssessment.objects.filter(
                    organization=org,
                    incident=incident,
                    is_latest=True,
                ).update(is_latest=False, updated_at=now)

                assessment = IncidentRootCauseAssessment(
                    organization=org,
                    incident=incident,
                    assessment_version=persisted_version,
                    trigger_reason=trigger_reason,
                    window_minutes=bounded_window,
                    top_candidate_service=top_service_obj,
                    top_confidence_score=top_score,
                    top_confidence_level=top_conf_level,
                    is_latest=True,
                    assessment_payload=payload,
                    evaluated_by=actor,
                    evaluated_at=now,
                )
                assessment.full_clean()
                assessment.save()
            break
        except IntegrityError:
            if attempt == 3:
                raise
    assert assessment is not None

    if record_timeline_on_change:
        prev_top_id = str(previous_latest.top_candidate_service_id) if previous_latest and previous_latest.top_candidate_service_id else None
        new_top_id = str(top_service_obj.id) if top_service_obj else None
        if previous_latest is None or prev_top_id != new_top_id:
            top_label = top_service_obj.name if top_service_obj else "Insufficient Telemetry"
            ev = IncidentTimelineEvent(
                organization=org,
                incident=incident,
                actor=actor,
                event_type=IncidentTimelineEvent.EventType.CORRELATION_UPDATED,
                summary=(
                    f"Correlation & RCA v{assessment.assessment_version} evaluated "
                    f"({trigger_reason}): top candidate is '{top_label}'."
                ),
                metadata={
                    "assessment_version": assessment.assessment_version,
                    "trigger_reason": trigger_reason,
                    "top_candidate_service_id": new_top_id,
                    "top_confidence_level": top_conf_level,
                    "window_minutes": bounded_window,
                },
                occurred_at=now,
            )
            ev.full_clean()
            ev.save()

    return assessment


def refresh_connected_incidents_for_signal(
    *,
    organization: Organization,
    source_incident: Incident,
    window_minutes: int = DEFAULT_CORRELATION_WINDOW_MINUTES,
) -> list[IncidentRootCauseAssessment]:
    """Re-evaluate active incidents on upstream/downstream/same services when a new or late alert arrives."""
    active_edges = list(
        ServiceDependency.objects.filter(
            source_service__organization=organization,
            target_service__organization=organization,
            status=ServiceDependency.Status.ACTIVE,
        )
    )
    upstream_info, downstream_info, _ = _compute_topology_maps(
        focal_service_id=source_incident.service_id,
        active_edges=active_edges,
        max_hops=5,
    )
    related_svc_ids = {source_incident.service_id, *upstream_info.keys(), *downstream_info.keys()}
    bounded = clamp_window_minutes(window_minutes)
    anchor = source_incident.last_alert_at or source_incident.first_detected_at
    window_start = anchor - timedelta(minutes=bounded)
    window_end = anchor + timedelta(minutes=bounded)

    peer_incidents = list(
        Incident.objects.select_related("organization", "service", "environment")
        .filter(
            organization=organization,
            service_id__in=related_svc_ids,
            status__in=Incident.ACTIVE_STATUSES,
            first_detected_at__lte=window_end,
        )
        .filter(
            Q(last_alert_at__gte=window_start)
            | Q(last_alert_at__isnull=True, first_detected_at__gte=window_start)
        )
        .exclude(pk=source_incident.pk)
        .order_by("id")
    )

    updated: list[IncidentRootCauseAssessment] = []
    for peer in peer_incidents:
        env_ok, _, _ = _environments_compatible(
            focal_service_id=peer.service_id,
            focal_env=peer.environment,
            other_service_id=source_incident.service_id,
            other_env=source_incident.environment,
        )
        if not env_ok:
            continue
        assessment = evaluate_incident_correlation_and_rca(
            incident=peer,
            window_minutes=bounded,
            trigger_reason="late_event_reevaluation",
            actor=None,
            record_timeline_on_change=True,
        )
        updated.append(assessment)
    return updated
