"""Deterministic Change Impact Analysis engine & RBAC-safe snapshot projection.

Reuses existing LogBridge infrastructure:
- `ServiceDependency` & `compute_services_health_map` (`apps.services`)
- `_compute_golden_signals_for_env_scope` & `_build_permitted_scope_q` (`apps.telemetry.observability`)
- `Alert` (`apps.alerts`), `Incident` (`apps.incidents`), `ServiceLevelObjective` /
  `SLOEvaluationSnapshot` (`apps.slos`)
- `classify_change_impact` (`apps.changes.scoring`)
"""

from __future__ import annotations

import uuid
from collections import deque
from datetime import datetime, timedelta
from typing import Any

from django.db.models import OuterRef, Q, Subquery

from apps.alerts.models import Alert
from apps.changes.models import (
    DEFAULT_ANALYSIS_WINDOW_MINUTES,
    ChangeEvent,
    ChangeEventService,
    ChangeImpactAnalysis,
    ChangeIncidentLink,
)
from apps.changes.scoring import (
    SLO_BUDGET_JUMP_PP,
    SLO_STATUS_RANK,
    build_metric_delta,
    classify_change_impact,
)
from apps.incidents.models import Incident
from apps.organizations.models import Organization
from apps.rbac.engine import has_permission
from apps.rbac.resource_access import ResourceAccessPolicy
from apps.services.dependency_engine import compute_services_health_map
from apps.services.models import Environment, Service, ServiceDependency
from apps.slos.engine import ensure_utc_aware
from apps.slos.models import ServiceLevelObjective, SLOEvaluationSnapshot
from apps.telemetry.observability import (
    _build_permitted_scope_q,
    _compute_golden_signals_for_env_scope,
)

DEFAULT_MAX_DEPENDENCY_DEPTH = 3
MAX_DEPENDENCY_DEPTH = 5


def _can_inspect_service(
    *,
    actor: Any,
    organization: Organization,
    service: Service,
    service_envs: list[Environment],
    resource_access_policy: ResourceAccessPolicy | None,
) -> bool:
    for code in ("change.view", "service.view", "dependency.view"):
        if has_permission(
            actor,
            code,
            organization,
            resource=service,
            resource_access_policy=resource_access_policy,
        ):
            return True
    for env in service_envs:
        if has_permission(
            actor,
            "change.view",
            organization,
            resource=service,
            environment=env,
            resource_access_policy=resource_access_policy,
        ):
            return True
    return False


def _resolve_related_services_graph(
    *,
    organization: Organization,
    actor: Any,
    direct_service_ids: set[uuid.UUID],
    max_depth: int,
    resource_access_policy: ResourceAccessPolicy | None,
) -> tuple[
    list[dict[str, Any]],
    list[dict[str, Any]],
    list[dict[str, Any]],
    list[dict[str, Any]],
    dict[uuid.UUID, int],
    bool,
]:
    """Resolve visible direct, downstream dependent, and upstream services via BFS."""
    if not direct_service_ids:
        return [], [], [], [], {}, False

    all_active_deps = list(
        ServiceDependency.objects.select_related("source_service", "target_service").filter(
            source_service__organization=organization,
            target_service__organization=organization,
            status=ServiceDependency.Status.ACTIVE,
        )
    )
    # source_service depends on target_service:
    # - incoming_map[target] -> dependents (downstream consumers)
    # - outgoing_map[source] -> upstream dependencies
    incoming_map: dict[uuid.UUID, list[ServiceDependency]] = {}
    outgoing_map: dict[uuid.UUID, list[ServiceDependency]] = {}
    candidate_services: dict[uuid.UUID, Service] = {
        svc.id: svc
        for svc in Service.objects.filter(organization=organization, pk__in=direct_service_ids)
    }
    for dep in all_active_deps:
        incoming_map.setdefault(dep.target_service_id, []).append(dep)
        outgoing_map.setdefault(dep.source_service_id, []).append(dep)
        candidate_services.setdefault(dep.source_service_id, dep.source_service)
        candidate_services.setdefault(dep.target_service_id, dep.target_service)

    envs_by_service: dict[uuid.UUID, list[Environment]] = {}
    for env in Environment.objects.select_related("service").filter(
        service_id__in=list(candidate_services.keys())
    ):
        envs_by_service.setdefault(env.service_id, []).append(env)

    visibility_cache: dict[uuid.UUID, bool] = {}

    def _is_visible(svc_id: uuid.UUID) -> bool:
        cached = visibility_cache.get(svc_id)
        if cached is not None:
            return cached
        svc = candidate_services.get(svc_id)
        if svc is None:
            visibility_cache[svc_id] = False
            return False
        allowed = _can_inspect_service(
            actor=actor,
            organization=organization,
            service=svc,
            service_envs=envs_by_service.get(svc_id, []),
            resource_access_policy=resource_access_policy,
        )
        visibility_cache[svc_id] = allowed
        return allowed

    hidden_dependency_detected = False
    can_view_deps_cache: dict[uuid.UUID, bool] = {}

    def _can_view_dep(svc: Service) -> bool:
        cached = can_view_deps_cache.get(svc.id)
        if cached is not None:
            return cached
        allowed = has_permission(
            actor,
            "dependency.view",
            organization,
            resource=svc,
            resource_access_policy=resource_access_policy,
        ) or has_permission(
            actor,
            "change.view",
            organization,
            resource=svc,
            resource_access_policy=resource_access_policy,
        )
        can_view_deps_cache[svc.id] = allowed
        return allowed

    # BFS downstream dependents (consumers whose target_service is a changed service)
    dependent_depth: dict[uuid.UUID, tuple[int, str, str, uuid.UUID]] = {}
    edges_seen: set[uuid.UUID] = set()
    edge_records: list[dict[str, Any]] = []
    queue: deque[tuple[uuid.UUID, int]] = deque((sid, 0) for sid in sorted(direct_service_ids))
    visited_down: set[uuid.UUID] = set(direct_service_ids)

    while queue:
        current_id, depth = queue.popleft()
        if depth >= max_depth:
            continue
        for dep in incoming_map.get(current_id, ()):
            consumer = dep.source_service
            provider = dep.target_service
            if not _is_visible(consumer.id) or not (_can_view_dep(consumer) or _can_view_dep(provider)):
                hidden_dependency_detected = True
                continue
            if dep.id not in edges_seen:
                edges_seen.add(dep.id)
                edge_records.append(
                    {
                        "id": str(dep.id),
                        "source_service_id": str(consumer.id),
                        "source_service_slug": consumer.slug,
                        "source_service_name": consumer.name,
                        "target_service_id": str(provider.id),
                        "target_service_slug": provider.slug,
                        "target_service_name": provider.name,
                        "dependency_type": dep.dependency_type,
                        "protocol": dep.protocol,
                        "direction": "dependent",
                        "hop_depth": depth + 1,
                    }
                )
            if consumer.id not in visited_down:
                visited_down.add(consumer.id)
                dependent_depth[consumer.id] = (
                    depth + 1,
                    dep.dependency_type,
                    dep.protocol,
                    provider.id,
                )
                queue.append((consumer.id, depth + 1))

    # BFS upstream dependencies (depth 1..min(2, max_depth) for context)
    upstream_limit = min(2, max_depth)
    upstream_depth: dict[uuid.UUID, tuple[int, str, str, uuid.UUID]] = {}
    up_queue: deque[tuple[uuid.UUID, int]] = deque((sid, 0) for sid in sorted(direct_service_ids))
    visited_up: set[uuid.UUID] = set(direct_service_ids)

    while up_queue:
        current_id, depth = up_queue.popleft()
        if depth >= upstream_limit:
            continue
        for dep in outgoing_map.get(current_id, ()):
            consumer = dep.source_service
            provider = dep.target_service
            if not _is_visible(provider.id) or not (_can_view_dep(consumer) or _can_view_dep(provider)):
                hidden_dependency_detected = True
                continue
            if dep.id not in edges_seen:
                edges_seen.add(dep.id)
                edge_records.append(
                    {
                        "id": str(dep.id),
                        "source_service_id": str(consumer.id),
                        "source_service_slug": consumer.slug,
                        "source_service_name": consumer.name,
                        "target_service_id": str(provider.id),
                        "target_service_slug": provider.slug,
                        "target_service_name": provider.name,
                        "dependency_type": dep.dependency_type,
                        "protocol": dep.protocol,
                        "direction": "upstream",
                        "hop_depth": depth + 1,
                    }
                )
            if provider.id not in visited_up and provider.id not in dependent_depth:
                visited_up.add(provider.id)
                upstream_depth[provider.id] = (
                    depth + 1,
                    dep.dependency_type,
                    dep.protocol,
                    consumer.id,
                )
                up_queue.append((provider.id, depth + 1))

    visible_ids = (
        {sid for sid in direct_service_ids if _is_visible(sid)}
        | set(dependent_depth.keys())
        | set(upstream_depth.keys())
    )
    visible_service_objs = [candidate_services[sid] for sid in visible_ids if sid in candidate_services]
    health_map = compute_services_health_map(
        organization=organization,
        services=visible_service_objs,
        actor=actor,
        resource_access_policy=resource_access_policy,
    )

    def _service_node(svc: Service, extra: dict[str, Any]) -> dict[str, Any]:
        h = health_map.get(svc.id)
        return {
            "service_id": str(svc.id),
            "name": svc.name,
            "slug": svc.slug,
            "service_type": svc.service_type,
            "criticality": svc.criticality,
            "health_status": h.health_status if h else "unknown",
            "has_monitoring_data": h.has_monitoring_data if h else False,
            **extra,
        }

    direct_nodes = sorted(
        [
            _service_node(candidate_services[sid], {"relationship": "direct", "hop_depth": 0})
            for sid in direct_service_ids
            if sid in visible_ids
        ],
        key=lambda row: row["slug"],
    )
    dependent_nodes = sorted(
        [
            _service_node(
                candidate_services[sid],
                {
                    "relationship": "direct_dependent" if hop == 1 else "transitive_dependent",
                    "hop_depth": hop,
                    "dependency_type": dep_type,
                    "protocol": protocol,
                    "via_service_id": str(via_id),
                },
            )
            for sid, (hop, dep_type, protocol, via_id) in dependent_depth.items()
        ],
        key=lambda row: (row["hop_depth"], row["slug"]),
    )
    upstream_nodes = sorted(
        [
            _service_node(
                candidate_services[sid],
                {
                    "relationship": "upstream",
                    "hop_depth": hop,
                    "dependency_type": dep_type,
                    "protocol": protocol,
                    "via_service_id": str(via_id),
                },
            )
            for sid, (hop, dep_type, protocol, via_id) in upstream_depth.items()
        ],
        key=lambda row: (row["hop_depth"], row["slug"]),
    )
    depth_lookup = {sid: hop for sid, (hop, _, _, _) in dependent_depth.items()}
    return (
        direct_nodes,
        dependent_nodes,
        upstream_nodes,
        edge_records,
        depth_lookup,
        hidden_dependency_detected,
    )


def _bucket_geometry(window_minutes: int) -> tuple[int, str]:
    if window_minutes <= 120:
        return 12, "%H:%M"
    if window_minutes <= 720:
        return 18, "%H:%M"
    if window_minutes <= 2880:
        return 24, "%H:%M"
    return 28, "%m-%d %H:%M"


def _compute_telemetry_comparison(
    *,
    organization: Organization,
    actor: Any,
    links: list[ChangeEventService],
    environment_type: str,
    baseline_start: datetime,
    baseline_end: datetime,
    post_start: datetime,
    post_end: datetime,
    baseline_window_minutes: int,
    post_window_minutes: int,
    resource_access_policy: ResourceAccessPolicy | None,
) -> tuple[dict[str, Any], list[str], bool]:
    """Compare baseline vs. post-change Golden Signals across permitted target environments."""
    target_envs: dict[uuid.UUID, Environment] = {}
    service_wide_ids: list[uuid.UUID] = []
    for link in links:
        if link.environment_id is not None and link.environment is not None:
            target_envs[link.environment_id] = link.environment
        else:
            service_wide_ids.append(link.service_id)

    if service_wide_ids:
        env_qs = Environment.objects.select_related("service").filter(
            service_id__in=service_wide_ids,
            service__organization=organization,
        )
        if environment_type:
            env_qs = env_qs.filter(environment_type=environment_type)
        for env in env_qs:
            target_envs[env.id] = env

    metrics_env_ids: list[uuid.UUID] = []
    logs_env_ids: list[uuid.UUID] = []
    for env in target_envs.values():
        if has_permission(
            actor,
            "telemetry.metrics.view",
            organization,
            resource=env.service,
            environment=env,
            resource_access_policy=resource_access_policy,
        ):
            metrics_env_ids.append(env.id)
        if has_permission(
            actor,
            "telemetry.logs.view",
            organization,
            resource=env.service,
            environment=env,
            resource_access_policy=resource_access_policy,
        ):
            logs_env_ids.append(env.id)

    metrics_allowed = bool(metrics_env_ids)
    logs_allowed = bool(logs_env_ids)
    analyzed_env_ids = sorted({str(eid) for eid in (set(metrics_env_ids) | set(logs_env_ids))})

    if not metrics_allowed and not logs_allowed:
        return (
            {
                "status": "no_permitted_environments" if not target_envs else "permission_denied",
                "analyzed_environment_count": 0,
                "error_rate_pct": build_metric_delta(
                    baseline_value=None,
                    post_value=None,
                    baseline_status="permission_denied" if target_envs else "unavailable",
                    post_status="permission_denied" if target_envs else "unavailable",
                    baseline_source="none",
                    post_source="none",
                    unit="%",
                    lower_is_better=True,
                ),
                "availability_pct": build_metric_delta(
                    baseline_value=None,
                    post_value=None,
                    baseline_status="permission_denied" if target_envs else "unavailable",
                    post_status="permission_denied" if target_envs else "unavailable",
                    baseline_source="none",
                    post_source="none",
                    unit="%",
                    lower_is_better=False,
                    note="Derived from 100% minus observed error rate when error rate is available.",
                ),
                "latency_p95_ms": build_metric_delta(
                    baseline_value=None,
                    post_value=None,
                    baseline_status="permission_denied" if target_envs else "unavailable",
                    post_status="permission_denied" if target_envs else "unavailable",
                    baseline_source="none",
                    post_source="none",
                    unit="ms",
                    lower_is_better=True,
                ),
                "traffic_count": build_metric_delta(
                    baseline_value=None,
                    post_value=None,
                    baseline_status="permission_denied" if target_envs else "unavailable",
                    post_status="permission_denied" if target_envs else "unavailable",
                    baseline_source="none",
                    post_source="none",
                    unit="events",
                    lower_is_better=None,
                ),
            },
            [],
            not bool(target_envs),
        )

    # Subtract 1 microsecond from baseline_end so exact started_at samples are not double-counted.
    base_query_end = baseline_end - timedelta(microseconds=1)
    if base_query_end <= baseline_start:
        base_query_end = baseline_end

    b_buckets, b_fmt = _bucket_geometry(baseline_window_minutes)
    p_buckets, p_fmt = _bucket_geometry(post_window_minutes)

    baseline_gs = _compute_golden_signals_for_env_scope(
        organization=organization,
        metrics_allowed=metrics_allowed,
        metrics_env_ids=metrics_env_ids,
        logs_allowed=logs_allowed,
        logs_env_ids=logs_env_ids,
        window_start=baseline_start,
        window_end=base_query_end,
        bucket_count=b_buckets,
        label_fmt=b_fmt,
    )
    post_gs = _compute_golden_signals_for_env_scope(
        organization=organization,
        metrics_allowed=metrics_allowed,
        metrics_env_ids=metrics_env_ids,
        logs_allowed=logs_allowed,
        logs_env_ids=logs_env_ids,
        window_start=post_start,
        window_end=post_end,
        bucket_count=p_buckets,
        label_fmt=p_fmt,
    )

    b_sig = baseline_gs["signals"]
    p_sig = post_gs["signals"]

    b_err = b_sig["error_rate"]["error_rate_pct"]
    p_err = p_sig["error_rate"]["error_rate_pct"]
    b_err_status = b_sig["error_rate"]["status"]
    p_err_status = p_sig["error_rate"]["status"]

    b_avail = round(max(0.0, min(100.0, 100.0 - float(b_err))), 2) if (b_err_status == "available" and b_err is not None) else None
    p_avail = round(max(0.0, min(100.0, 100.0 - float(p_err))), 2) if (p_err_status == "available" and p_err is not None) else None

    comparison = {
        "status": "evaluated",
        "analyzed_environment_count": len(analyzed_env_ids),
        "error_rate_pct": build_metric_delta(
            baseline_value=b_err,
            post_value=p_err,
            baseline_status=b_err_status,
            post_status=p_err_status,
            baseline_source=b_sig["error_rate"]["source"],
            post_source=p_sig["error_rate"]["source"],
            unit="%",
            lower_is_better=True,
        ),
        "availability_pct": build_metric_delta(
            baseline_value=b_avail,
            post_value=p_avail,
            baseline_status=b_err_status,
            post_status=p_err_status,
            baseline_source=f"derived_from_{b_sig['error_rate']['source']}" if b_err_status == "available" else "none",
            post_source=f"derived_from_{p_sig['error_rate']['source']}" if p_err_status == "available" else "none",
            unit="%",
            lower_is_better=False,
            note="Derived as 100% minus observed error rate when error rate is available.",
        ),
        "latency_p95_ms": build_metric_delta(
            baseline_value=b_sig["latency"]["p95_ms"],
            post_value=p_sig["latency"]["p95_ms"],
            baseline_status=b_sig["latency"]["status"],
            post_status=p_sig["latency"]["status"],
            baseline_source=b_sig["latency"]["source"],
            post_source=p_sig["latency"]["source"],
            unit="ms",
            lower_is_better=True,
        ),
        "traffic_count": build_metric_delta(
            baseline_value=b_sig["traffic"]["total_requests_or_events"],
            post_value=p_sig["traffic"]["total_requests_or_events"],
            baseline_status=b_sig["traffic"]["status"],
            post_status=p_sig["traffic"]["status"],
            baseline_source=b_sig["traffic"]["source"],
            post_source=p_sig["traffic"]["source"],
            unit="events",
            lower_is_better=None,
        ),
    }
    return comparison, analyzed_env_ids, True


def _build_env_match_q(
    *,
    direct_env_ids_by_service: dict[uuid.UUID, set[uuid.UUID]],
    service_wide_direct_ids: set[uuid.UUID],
    dependent_service_ids: set[uuid.UUID],
    environment_type: str,
) -> Q:
    """Restrict signals on direct services to targeted environments, and dependents by env type."""
    predicate = Q()
    has_clause = False
    for svc_id, env_ids in direct_env_ids_by_service.items():
        if svc_id in service_wide_direct_ids:
            continue
        predicate |= Q(service_id=svc_id) & (
            Q(environment_id__in=env_ids) | Q(environment_id__isnull=True)
        )
        has_clause = True
    if service_wide_direct_ids:
        if environment_type:
            predicate |= Q(service_id__in=service_wide_direct_ids) & (
                Q(environment__environment_type=environment_type) | Q(environment_id__isnull=True)
            )
        else:
            predicate |= Q(service_id__in=service_wide_direct_ids)
        has_clause = True
    if dependent_service_ids:
        if environment_type:
            predicate |= Q(service_id__in=dependent_service_ids) & (
                Q(environment__environment_type=environment_type) | Q(environment_id__isnull=True)
            )
        else:
            predicate |= Q(service_id__in=dependent_service_ids)
        has_clause = True
    return predicate if has_clause else Q(pk__in=[])


def compute_change_impact_payload(
    *,
    organization: Organization,
    actor: Any,
    change_event: ChangeEvent,
    baseline_window_minutes: int = DEFAULT_ANALYSIS_WINDOW_MINUTES,
    post_window_minutes: int = DEFAULT_ANALYSIS_WINDOW_MINUTES,
    max_depth: int = DEFAULT_MAX_DEPENDENCY_DEPTH,
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> dict[str, Any]:
    """Compute a complete deterministic Change Impact Analysis snapshot payload."""
    started_at = ensure_utc_aware(change_event.started_at)
    anchor_end = ensure_utc_aware(change_event.completed_at) if change_event.completed_at else started_at
    baseline_start = started_at - timedelta(minutes=baseline_window_minutes)
    baseline_end = started_at
    post_start = started_at
    post_end = anchor_end + timedelta(minutes=post_window_minutes)

    links = list(
        ChangeEventService.objects.select_related("service", "environment")
        .filter(organization=organization, change_event=change_event)
        .order_by("service__slug", "created_at")
    )
    direct_service_ids: set[uuid.UUID] = set()
    direct_env_ids_by_service: dict[uuid.UUID, set[uuid.UUID]] = {}
    service_wide_direct_ids: set[uuid.UUID] = set()
    for link in links:
        direct_service_ids.add(link.service_id)
        if link.environment_id is not None:
            direct_env_ids_by_service.setdefault(link.service_id, set()).add(link.environment_id)
        else:
            service_wide_direct_ids.add(link.service_id)

    (
        direct_nodes,
        dependent_nodes,
        upstream_nodes,
        edge_records,
        dependent_depth_map,
        hidden_dependency_detected,
    ) = _resolve_related_services_graph(
        organization=organization,
        actor=actor,
        direct_service_ids=direct_service_ids,
        max_depth=max_depth,
        resource_access_policy=resource_access_policy,
    )

    dependent_service_ids = set(dependent_depth_map.keys())
    all_impact_service_ids = direct_service_ids | dependent_service_ids
    env_match_q = _build_env_match_q(
        direct_env_ids_by_service=direct_env_ids_by_service,
        service_wide_direct_ids=service_wide_direct_ids,
        dependent_service_ids=dependent_service_ids,
        environment_type=change_event.environment_type,
    )

    telemetry_comparison, analyzed_env_ids, telemetry_permitted = _compute_telemetry_comparison(
        organization=organization,
        actor=actor,
        links=links,
        environment_type=change_event.environment_type,
        baseline_start=baseline_start,
        baseline_end=baseline_end,
        post_start=post_start,
        post_end=post_end,
        baseline_window_minutes=baseline_window_minutes,
        post_window_minutes=post_window_minutes,
        resource_access_policy=resource_access_policy,
    )

    # Alerts in post-change window
    alert_items: list[dict[str, Any]] = []
    alert_scope_q = _build_permitted_scope_q(
        organization=organization,
        actor=actor,
        permission_code="alerts.view",
        service_ids=all_impact_service_ids,
        filter_env=None,
        resource_access_policy=resource_access_policy,
    )
    if alert_scope_q is not None:
        alert_qs = (
            Alert.objects.select_related("service", "environment")
            .filter(organization=organization, service_id__in=all_impact_service_ids)
            .filter(alert_scope_q)
            .filter(env_match_q)
            .filter(
                Q(first_detected_at__gte=post_start, first_detected_at__lte=post_end)
                | Q(last_detected_at__gte=post_start, last_detected_at__lte=post_end)
            )
            .order_by("-first_detected_at")[:50]
        )
        for alert in alert_qs:
            is_direct = alert.service_id in direct_service_ids
            alert_items.append(
                {
                    "id": str(alert.id),
                    "title": alert.title,
                    "severity": alert.severity,
                    "status": alert.status,
                    "service_id": str(alert.service_id),
                    "service_slug": alert.service.slug,
                    "service_name": alert.service.name,
                    "environment_id": str(alert.environment_id) if alert.environment_id else None,
                    "environment_slug": alert.environment.slug if alert.environment else None,
                    "occurrence_count": alert.occurrence_count,
                    "detected_at": ensure_utc_aware(alert.first_detected_at).isoformat(),
                    "last_detected_at": ensure_utc_aware(alert.last_detected_at).isoformat(),
                    "impact_scope": "direct" if is_direct else "dependent",
                    "hop_depth": 0 if is_direct else dependent_depth_map.get(alert.service_id, 1),
                }
            )

    # Incidents in post-change window + explicitly linked incidents
    explicit_links = {
        row.incident_id: row
        for row in ChangeIncidentLink.objects.select_related("incident").filter(
            organization=organization,
            change_event=change_event,
        )
    }
    incident_items: list[dict[str, Any]] = []
    inc_service_ids = all_impact_service_ids | {
        link.incident.service_id for link in explicit_links.values()
    }
    inc_scope_q = _build_permitted_scope_q(
        organization=organization,
        actor=actor,
        permission_code="incident.view",
        service_ids=inc_service_ids,
        filter_env=None,
        resource_access_policy=resource_access_policy,
    )
    if inc_scope_q is not None:
        window_q = Q(service_id__in=all_impact_service_ids) & env_match_q & Q(
            first_detected_at__gte=post_start,
            first_detected_at__lte=post_end,
        )
        if explicit_links:
            window_q |= Q(pk__in=list(explicit_links.keys()))
        inc_qs = (
            Incident.objects.select_related("service", "environment")
            .filter(organization=organization)
            .filter(inc_scope_q)
            .filter(window_q)
            .distinct()
            .order_by("-first_detected_at")[:50]
        )
        for inc in inc_qs:
            is_direct = inc.service_id in direct_service_ids
            link_obj = explicit_links.get(inc.id)
            incident_items.append(
                {
                    "id": str(inc.id),
                    "title": inc.title,
                    "severity": inc.severity,
                    "priority": inc.priority,
                    "status": inc.status,
                    "service_id": str(inc.service_id),
                    "service_slug": inc.service.slug,
                    "service_name": inc.service.name,
                    "environment_id": str(inc.environment_id) if inc.environment_id else None,
                    "environment_slug": inc.environment.slug if inc.environment else None,
                    "first_detected_at": ensure_utc_aware(inc.first_detected_at).isoformat(),
                    "impact_scope": "direct" if is_direct else "dependent",
                    "hop_depth": 0 if is_direct else dependent_depth_map.get(inc.service_id, 1),
                    "explicitly_linked": link_obj is not None,
                    "relationship_label": link_obj.relationship_label if link_obj else None,
                    "rationale": link_obj.rationale if link_obj else "",
                }
            )

    # SLO snapshot comparison (latest before post_start vs latest in [post_start, post_end])
    slo_impacts: list[dict[str, Any]] = []
    slo_scope_q = _build_permitted_scope_q(
        organization=organization,
        actor=actor,
        permission_code="slo.view",
        service_ids=all_impact_service_ids,
        filter_env=None,
        resource_access_policy=resource_access_policy,
    )
    if slo_scope_q is not None:
        base_snap_subq = Subquery(
            SLOEvaluationSnapshot.objects.filter(
                organization=organization,
                slo_id=OuterRef("pk"),
                evaluated_at__lt=post_start,
                evaluated_at__gte=baseline_start - timedelta(hours=24),
            )
            .order_by("-evaluated_at", "-created_at")
            .values("id")[:1]
        )
        post_snap_subq = Subquery(
            SLOEvaluationSnapshot.objects.filter(
                organization=organization,
                slo_id=OuterRef("pk"),
                evaluated_at__gte=post_start,
                evaluated_at__lte=post_end,
            )
            .order_by("-evaluated_at", "-created_at")
            .values("id")[:1]
        )
        slos = list(
            ServiceLevelObjective.objects.select_related("service", "environment")
            .filter(
                organization=organization,
                service_id__in=all_impact_service_ids,
                status=ServiceLevelObjective.Status.ACTIVE,
            )
            .filter(slo_scope_q)
            .filter(env_match_q)
            .annotate(_base_snap_id=base_snap_subq, _post_snap_id=post_snap_subq)[:50]
        )
        snap_ids = {
            sid
            for slo in slos
            for sid in (getattr(slo, "_base_snap_id", None), getattr(slo, "_post_snap_id", None))
            if sid is not None
        }
        snaps_by_id = (
            {
                snap.id: snap
                for snap in SLOEvaluationSnapshot.objects.filter(
                    organization=organization,
                    pk__in=snap_ids,
                )
            }
            if snap_ids
            else {}
        )
        for slo in slos:
            base_snap = snaps_by_id.get(getattr(slo, "_base_snap_id", None))
            post_snap = snaps_by_id.get(getattr(slo, "_post_snap_id", None))
            if base_snap is None and post_snap is None:
                continue
            base_status = base_snap.data_status if base_snap else None
            post_status = post_snap.data_status if post_snap else None
            base_consumed = base_snap.consumed_error_budget_pct if base_snap else None
            post_consumed = post_snap.consumed_error_budget_pct if post_snap else None
            budget_delta = (
                round(float(post_consumed) - float(base_consumed), 4)
                if (base_consumed is not None and post_consumed is not None)
                else None
            )
            sli_delta = (
                round(float(post_snap.sli_value) - float(base_snap.sli_value), 4)
                if (
                    base_snap is not None
                    and post_snap is not None
                    and base_snap.sli_value is not None
                    and post_snap.sli_value is not None
                )
                else None
            )
            status_regressed = (
                base_status in SLO_STATUS_RANK
                and post_status in SLO_STATUS_RANK
                and SLO_STATUS_RANK[post_status] > SLO_STATUS_RANK[base_status]
            ) or (
                base_status is None
                and post_status in {"breaching", "exhausted"}
            )
            budget_regressed = budget_delta is not None and budget_delta >= SLO_BUDGET_JUMP_PP
            is_direct = slo.service_id in direct_service_ids
            slo_impacts.append(
                {
                    "slo_id": str(slo.id),
                    "slo_name": slo.name,
                    "sli_type": slo.sli_type,
                    "target_pct": slo.target_pct,
                    "service_id": str(slo.service_id),
                    "service_slug": slo.service.slug,
                    "service_name": slo.service.name,
                    "environment_id": str(slo.environment_id) if slo.environment_id else None,
                    "environment_slug": slo.environment.slug if slo.environment else None,
                    "impact_scope": "direct" if is_direct else "dependent",
                    "baseline_status": base_status,
                    "post_status": post_status,
                    "baseline_sli_value": base_snap.sli_value if base_snap else None,
                    "post_sli_value": post_snap.sli_value if post_snap else None,
                    "sli_delta": sli_delta,
                    "baseline_consumed_budget_pct": base_consumed,
                    "post_consumed_budget_pct": post_consumed,
                    "budget_consumed_delta_pct": budget_delta,
                    "post_evaluated_at": (
                        ensure_utc_aware(post_snap.evaluated_at).isoformat() if post_snap else None
                    ),
                    "regressed": bool(status_regressed or budget_regressed),
                }
            )

    # Concurrent changes (confounders) in [baseline_start, post_end] touching same services
    concurrent_changes: list[dict[str, Any]] = []
    candidate_concurrent = (
        ChangeEvent.objects.prefetch_related("affected_service_links__service", "affected_service_links__environment")
        .filter(
            organization=organization,
            affected_service_links__service_id__in=all_impact_service_ids,
        )
        .filter(
            Q(started_at__gte=baseline_start, started_at__lte=post_end)
            | Q(completed_at__gte=baseline_start, completed_at__lte=post_end)
        )
        .exclude(pk=change_event.pk)
        .exclude(status=ChangeEvent.Status.CANCELLED)
        .distinct()
        .order_by("started_at")[:20]
    )
    for other in candidate_concurrent:
        other_links = list(other.affected_service_links.all())
        if any(
            has_permission(
                actor,
                "change.view",
                organization,
                resource=ol.service,
                environment=ol.environment,
                resource_access_policy=resource_access_policy,
            )
            for ol in other_links
        ):
            concurrent_changes.append(
                {
                    "id": str(other.id),
                    "title": other.title,
                    "change_type": other.change_type,
                    "status": other.status,
                    "started_at": ensure_utc_aware(other.started_at).isoformat(),
                    "service_ids": sorted({str(ol.service_id) for ol in other_links}),
                }
            )

    # Chronological timeline combining change lifecycle, alerts, incidents, SLO regressions, concurrent changes
    timeline: list[dict[str, Any]] = [
        {
            "kind": "change_started",
            "timestamp": started_at.isoformat(),
            "title": f"Change started: {change_event.title}",
            "detail": f"{change_event.change_type} ({change_event.status})",
            "service_id": None,
            "environment_id": None,
            "required_permission": None,
            "entity_id": str(change_event.id),
        }
    ]
    if change_event.completed_at is not None:
        timeline.append(
            {
                "kind": "change_completed",
                "timestamp": ensure_utc_aware(change_event.completed_at).isoformat(),
                "title": f"Change completed: {change_event.title}",
                "detail": change_event.release_identifier or "",
                "service_id": None,
                "environment_id": None,
                "required_permission": None,
                "entity_id": str(change_event.id),
            }
        )
    if change_event.rolled_back_at is not None:
        timeline.append(
            {
                "kind": "change_rolled_back",
                "timestamp": ensure_utc_aware(change_event.rolled_back_at).isoformat(),
                "title": f"Change rolled back: {change_event.title}",
                "detail": change_event.rollback_reference or "",
                "service_id": None,
                "environment_id": None,
                "required_permission": None,
                "entity_id": str(change_event.id),
            }
        )
    for alert in alert_items:
        timeline.append(
            {
                "kind": "alert",
                "timestamp": alert["detected_at"],
                "title": f"Alert ({alert['severity']}): {alert['title']}",
                "detail": f"{alert['service_slug']} ({alert['impact_scope']})",
                "service_id": alert["service_id"],
                "environment_id": alert["environment_id"],
                "required_permission": "alerts.view",
                "entity_id": alert["id"],
            }
        )
    for inc in incident_items:
        timeline.append(
            {
                "kind": "incident",
                "timestamp": inc["first_detected_at"],
                "title": f"Incident [{inc['priority']}]: {inc['title']}",
                "detail": f"{inc['service_slug']} ({inc['status']})",
                "service_id": inc["service_id"],
                "environment_id": inc["environment_id"],
                "required_permission": "incident.view",
                "entity_id": inc["id"],
            }
        )
    for slo in slo_impacts:
        if slo["regressed"] and slo["post_evaluated_at"]:
            timeline.append(
                {
                    "kind": "slo_regression",
                    "timestamp": slo["post_evaluated_at"],
                    "title": f"SLO regressed: {slo['slo_name']}",
                    "detail": f"{slo['baseline_status'] or 'none'} -> {slo['post_status']}",
                    "service_id": slo["service_id"],
                    "environment_id": slo["environment_id"],
                    "required_permission": "slo.view",
                    "entity_id": slo["slo_id"],
                }
            )
    for other in concurrent_changes:
        timeline.append(
            {
                "kind": "concurrent_change",
                "timestamp": other["started_at"],
                "title": f"Concurrent change: {other['title']}",
                "detail": other["change_type"],
                "service_id": other["service_ids"][0] if other["service_ids"] else None,
                "environment_id": None,
                "required_permission": "change.view",
                "entity_id": other["id"],
            }
        )
    timeline.sort(key=lambda item: item["timestamp"])

    verdict = classify_change_impact(
        change_title=change_event.title,
        change_type=change_event.change_type,
        started_at_iso=started_at.isoformat(),
        direct_services=direct_nodes,
        dependent_services=dependent_nodes,
        telemetry_comparison=telemetry_comparison,
        alerts=alert_items,
        incidents=incident_items,
        slo_impacts=slo_impacts,
        concurrent_changes=concurrent_changes,
        telemetry_permitted=telemetry_permitted,
        baseline_window_minutes=baseline_window_minutes,
        post_window_minutes=post_window_minutes,
    )
    if hidden_dependency_detected:
        verdict["limitations"].append(
            "One or more connected services were excluded because your current RBAC scope does not grant access to them."
        )

    slo_regressions_count = sum(1 for s in slo_impacts if s["regressed"])
    result_payload = {
        "max_dependency_depth": max_depth,
        "telemetry_scope_environment_ids": analyzed_env_ids,
        "degraded_dimensions": verdict["degraded_dimensions"],
        "direct_services": direct_nodes,
        "dependent_services": dependent_nodes,
        "upstream_services": upstream_nodes,
        "dependency_edges": edge_records,
        "telemetry_comparison": telemetry_comparison,
        "alerts": alert_items,
        "incidents": incident_items,
        "slo_impacts": slo_impacts,
        "concurrent_changes": concurrent_changes,
        "timeline": timeline,
        "observed_facts": verdict["observed_facts"],
        "temporal_correlations": verdict["temporal_correlations"],
        "potential_relationships": verdict["potential_relationships"],
        "unverified_hypotheses": verdict["unverified_hypotheses"],
        "limitations": verdict["limitations"],
    }

    return {
        "baseline_window_minutes": baseline_window_minutes,
        "post_window_minutes": post_window_minutes,
        "baseline_start": baseline_start,
        "baseline_end": baseline_end,
        "post_start": post_start,
        "post_end": post_end,
        "association_level": verdict["association_level"],
        "confidence_score": verdict["confidence_score"],
        "summary": verdict["summary"],
        "has_sufficient_telemetry": verdict["has_sufficient_telemetry"],
        "direct_services_count": len(direct_nodes),
        "dependent_services_count": len(dependent_nodes),
        "alerts_count": len(alert_items),
        "incidents_count": len(incident_items),
        "slo_regressions_count": slo_regressions_count,
        "result_payload": result_payload,
    }


def filter_analysis_for_actor(
    *,
    analysis: ChangeImpactAnalysis,
    organization: Organization,
    actor: Any,
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> dict[str, Any]:
    """Project a stored ChangeImpactAnalysis snapshot strictly to the actor's current RBAC scope."""
    payload = analysis.result_payload if isinstance(analysis.result_payload, dict) else {}

    referenced_svc_ids: set[uuid.UUID] = set()
    referenced_env_ids: set[uuid.UUID] = set()

    def _collect_uuid(raw: Any, bucket: set[uuid.UUID]) -> None:
        if isinstance(raw, str) and raw:
            try:
                bucket.add(uuid.UUID(raw))
            except ValueError:
                return

    for section in ("direct_services", "dependent_services", "upstream_services"):
        for node in payload.get(section, ()):
            _collect_uuid(node.get("service_id"), referenced_svc_ids)
    for section in ("alerts", "incidents", "slo_impacts", "timeline"):
        for item in payload.get(section, ()):
            _collect_uuid(item.get("service_id"), referenced_svc_ids)
            _collect_uuid(item.get("environment_id"), referenced_env_ids)
    for other in payload.get("concurrent_changes", ()):
        for sid in other.get("service_ids", ()):
            _collect_uuid(sid, referenced_svc_ids)
    for eid in payload.get("telemetry_scope_environment_ids", ()):
        _collect_uuid(eid, referenced_env_ids)

    services_by_id = {
        str(s.id): s
        for s in Service.objects.filter(organization=organization, pk__in=referenced_svc_ids)
    }
    envs_by_id = {
        str(e.id): e
        for e in Environment.objects.select_related("service").filter(
            service__organization=organization,
            pk__in=referenced_env_ids,
        )
    }
    envs_by_service_str: dict[str, list[Environment]] = {}
    for e in Environment.objects.select_related("service").filter(
        service_id__in=referenced_svc_ids
    ):
        envs_by_service_str.setdefault(str(e.service_id), []).append(e)

    perm_cache: dict[tuple[str, str | None, str | None], bool] = {}

    def _allowed(code: str, svc_id: str | None, env_id: str | None) -> bool:
        key = (code, svc_id, env_id)
        cached = perm_cache.get(key)
        if cached is not None:
            return cached
        env = envs_by_id.get(env_id) if env_id else None
        svc = services_by_id.get(svc_id) if svc_id else (env.service if env else None)
        if env_id and env is None:
            perm_cache[key] = False
            return False
        if svc_id and svc is None:
            perm_cache[key] = False
            return False
        if svc is None:
            perm_cache[key] = has_permission(
                actor,
                code,
                organization,
                resource_access_policy=resource_access_policy,
            )
            return perm_cache[key]
        if code == "telemetry":
            res = has_permission(
                actor,
                "telemetry.metrics.view",
                organization,
                resource=svc,
                environment=env,
                resource_access_policy=resource_access_policy,
            ) or has_permission(
                actor,
                "telemetry.logs.view",
                organization,
                resource=svc,
                environment=env,
                resource_access_policy=resource_access_policy,
            )
            perm_cache[key] = res
            return res
        res = has_permission(
            actor,
            code,
            organization,
            resource=svc,
            environment=env,
            resource_access_policy=resource_access_policy,
        )
        perm_cache[key] = res
        return res

    def _service_visible(svc_id: str | None) -> bool:
        if not svc_id:
            return True
        svc = services_by_id.get(svc_id)
        if svc is None:
            return False
        return _can_inspect_service(
            actor=actor,
            organization=organization,
            service=svc,
            service_envs=envs_by_service_str.get(svc_id, []),
            resource_access_policy=resource_access_policy,
        )

    redacted = False

    def _filter_nodes(nodes: list[dict[str, Any]]) -> list[dict[str, Any]]:
        nonlocal redacted
        kept = [n for n in nodes if _service_visible(n.get("service_id"))]
        if len(kept) < len(nodes):
            redacted = True
        return kept

    direct_nodes = _filter_nodes(list(payload.get("direct_services", ())))
    dependent_nodes = _filter_nodes(list(payload.get("dependent_services", ())))
    upstream_nodes = _filter_nodes(list(payload.get("upstream_services", ())))
    visible_node_ids = {
        n["service_id"] for n in (*direct_nodes, *dependent_nodes, *upstream_nodes)
    }

    raw_edges = list(payload.get("dependency_edges", ()))
    edges = [
        e
        for e in raw_edges
        if e.get("source_service_id") in visible_node_ids
        and e.get("target_service_id") in visible_node_ids
    ]
    if len(edges) < len(raw_edges):
        redacted = True

    def _filter_scoped_items(items: list[dict[str, Any]], perm_code: str) -> list[dict[str, Any]]:
        nonlocal redacted
        kept = [
            it
            for it in items
            if _allowed(perm_code, it.get("service_id"), it.get("environment_id"))
        ]
        if len(kept) < len(items):
            redacted = True
        return kept

    alerts = _filter_scoped_items(list(payload.get("alerts", ())), "alerts.view")
    incidents = _filter_scoped_items(list(payload.get("incidents", ())), "incident.view")
    slo_impacts = _filter_scoped_items(list(payload.get("slo_impacts", ())), "slo.view")

    raw_concurrent = list(payload.get("concurrent_changes", ()))
    concurrent_changes = [
        c
        for c in raw_concurrent
        if any(_service_visible(sid) for sid in c.get("service_ids", ()))
    ]
    if len(concurrent_changes) < len(raw_concurrent):
        redacted = True

    # Aggregate telemetry requires telemetry read permission on ALL environments folded into it
    scope_env_ids = list(payload.get("telemetry_scope_environment_ids", ()))
    telemetry_visible = all(
        _allowed("telemetry", None, eid) for eid in scope_env_ids
    )
    if scope_env_ids and not telemetry_visible:
        redacted = True
        telemetry_comparison: dict[str, Any] = {
            "status": "redacted",
            "analyzed_environment_count": 0,
            "reason": (
                "Telemetry comparison is redacted because your current RBAC scope does not include "
                "all environments aggregated into this historical snapshot."
            ),
        }
    else:
        telemetry_comparison = dict(payload.get("telemetry_comparison") or {})

    has_any_alert_perm = any(
        _allowed("alerts.view", n["service_id"], None) or any(
            _allowed("alerts.view", n["service_id"], str(e.id))
            for e in envs_by_service_str.get(n["service_id"], [])
        )
        for n in (*direct_nodes, *dependent_nodes)
    )
    has_any_inc_perm = any(
        _allowed("incident.view", n["service_id"], None) or any(
            _allowed("incident.view", n["service_id"], str(e.id))
            for e in envs_by_service_str.get(n["service_id"], [])
        )
        for n in (*direct_nodes, *dependent_nodes)
    )
    has_any_slo_perm = any(
        _allowed("slo.view", n["service_id"], None) or any(
            _allowed("slo.view", n["service_id"], str(e.id))
            for e in envs_by_service_str.get(n["service_id"], [])
        )
        for n in (*direct_nodes, *dependent_nodes)
    )

    def _entry_visible(entry: dict[str, Any]) -> bool:
        req_perm = entry.get("required_permission")
        svc_id = entry.get("service_id")
        env_id = entry.get("environment_id")
        if svc_id and not _service_visible(svc_id):
            return False
        if req_perm is None:
            return True
        if req_perm == "telemetry":
            return telemetry_visible
        if svc_id:
            if _allowed(req_perm, svc_id, env_id):
                return True
            if env_id is None:
                return any(
                    _allowed(req_perm, svc_id, str(e.id))
                    for e in envs_by_service_str.get(svc_id, [])
                )
            return False
        if req_perm == "alerts.view":
            return has_any_alert_perm
        if req_perm == "incident.view":
            return has_any_inc_perm
        if req_perm == "slo.view":
            return has_any_slo_perm
        return True

    def _filter_entries(entries: list[dict[str, Any]]) -> list[dict[str, Any]]:
        nonlocal redacted
        kept = [e for e in entries if _entry_visible(e)]
        if len(kept) < len(entries):
            redacted = True
        return kept

    timeline = _filter_entries(list(payload.get("timeline", ())))
    observed_facts = _filter_entries(list(payload.get("observed_facts", ())))
    temporal_correlations = _filter_entries(list(payload.get("temporal_correlations", ())))
    potential_relationships = _filter_entries(list(payload.get("potential_relationships", ())))
    unverified_hypotheses = _filter_entries(list(payload.get("unverified_hypotheses", ())))
    limitations = list(payload.get("limitations", ()))
    if redacted:
        aggregate_codes = {
            "change_registered",
            "alerts_temporal_overlap",
            "incidents_temporal_overlap",
            "dependent_service_alerts",
            "dependent_service_incidents",
            "multi_signal_direct_incident",
            "slo_budget_regression",
            "hard_dependency_exposure",
            "concurrent_changes_confounder",
        }
        observed_facts = [e for e in observed_facts if e.get("code") not in aggregate_codes]
        temporal_correlations = [
            e for e in temporal_correlations if e.get("code") not in aggregate_codes
        ]
        potential_relationships = [
            e for e in potential_relationships if e.get("code") not in aggregate_codes
        ]
        unverified_hypotheses = [
            e for e in unverified_hypotheses if e.get("code") not in aggregate_codes
        ]
        limitations.append(
            "Some items from this historical analysis snapshot were hidden based on your current RBAC permissions. "
            "Re-run the analysis to generate a snapshot scoped exclusively to your visible resources."
        )

    return {
        "id": str(analysis.id),
        "change_event_id": str(analysis.change_event_id),
        "created_at": ensure_utc_aware(analysis.created_at).isoformat(),
        "analyzed_by": (
            {"id": str(analysis.analyzed_by.id), "email": analysis.analyzed_by.email}
            if analysis.analyzed_by
            else None
        ),
        "baseline_window_minutes": analysis.baseline_window_minutes,
        "post_window_minutes": analysis.post_window_minutes,
        "baseline_start": ensure_utc_aware(analysis.baseline_start).isoformat(),
        "baseline_end": ensure_utc_aware(analysis.baseline_end).isoformat(),
        "post_start": ensure_utc_aware(analysis.post_start).isoformat(),
        "post_end": ensure_utc_aware(analysis.post_end).isoformat(),
        "association_level": analysis.association_level if not redacted else "insufficient_evidence",
        "confidence_score": analysis.confidence_score if not redacted else None,
        "summary": (
            analysis.summary
            if not redacted
            else (
                "Historical snapshot summary redacted because one or more underlying signals exceed "
                "your current RBAC scope. Re-run the analysis to evaluate strictly within your visible scope."
            )
        ),
        "has_sufficient_telemetry": analysis.has_sufficient_telemetry and telemetry_visible,
        "redacted_for_scope": redacted,
        "direct_services_count": len(direct_nodes),
        "dependent_services_count": len(dependent_nodes),
        "alerts_count": len(alerts),
        "incidents_count": len(incidents),
        "slo_regressions_count": sum(1 for s in slo_impacts if s.get("regressed")),
        "degraded_dimensions": list(payload.get("degraded_dimensions", ())) if not redacted else [],
        "direct_services": direct_nodes,
        "dependent_services": dependent_nodes,
        "upstream_services": upstream_nodes,
        "dependency_edges": edges,
        "telemetry_comparison": telemetry_comparison,
        "alerts": alerts,
        "incidents": incidents,
        "slo_impacts": slo_impacts,
        "concurrent_changes": concurrent_changes,
        "timeline": timeline,
        "observed_facts": observed_facts,
        "temporal_correlations": temporal_correlations,
        "potential_relationships": potential_relationships,
        "unverified_hypotheses": unverified_hypotheses,
        "limitations": limitations,
    }
