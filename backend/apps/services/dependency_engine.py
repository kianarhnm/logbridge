"""Deterministic Service Dependency Topology, Observed Telemetry Discovery & Impact Analysis."""

from __future__ import annotations

import uuid
from collections import deque
from dataclasses import dataclass
from datetime import timedelta
from typing import Any

from django.db.models import OuterRef, Q, Subquery
from django.utils import timezone

from apps.alerts.models import Alert
from apps.incidents.models import Incident
from apps.integrations.models import ServiceIntegration
from apps.organizations.models import Organization
from apps.rbac.engine import ScopedPermissionEvaluator, has_permission
from apps.services.models import Environment, Service, ServiceDependency
from apps.slos.models import ServiceLevelObjective, SLOEvaluationSnapshot
from apps.telemetry.models import LogEvent, MetricSeries

_OBSERVED_TARGET_ATTR_KEYS: tuple[str, ...] = (
    "peer.service",
    "peer_service",
    "target_service",
    "dependency.service",
    "upstream.service",
    "rpc.service",
)

_OBSERVED_PROTOCOL_ATTR_KEYS: tuple[str, ...] = (
    "dependency.protocol",
    "rpc.system",
    "db.system",
    "messaging.system",
    "network.protocol.name",
    "http.scheme",
)

_PROTOCOL_NORMALIZATION: dict[str, str] = {
    "http": ServiceDependency.Protocol.HTTP,
    "https": ServiceDependency.Protocol.HTTPS,
    "grpc": ServiceDependency.Protocol.GRPC,
    "postgresql": ServiceDependency.Protocol.SQL,
    "postgres": ServiceDependency.Protocol.SQL,
    "mysql": ServiceDependency.Protocol.SQL,
    "sqlite": ServiceDependency.Protocol.SQL,
    "sql": ServiceDependency.Protocol.SQL,
    "mssql": ServiceDependency.Protocol.SQL,
    "oracle": ServiceDependency.Protocol.SQL,
    "redis": ServiceDependency.Protocol.REDIS,
    "kafka": ServiceDependency.Protocol.KAFKA,
    "rabbitmq": ServiceDependency.Protocol.AMQP,
    "amqp": ServiceDependency.Protocol.AMQP,
    "dns": ServiceDependency.Protocol.DNS,
    "webhook": ServiceDependency.Protocol.WEBHOOK,
}


@dataclass(frozen=True, slots=True)
class ServiceHealthSummary:
    service_id: uuid.UUID
    health_status: str
    has_monitoring_data: bool
    health_reasons: list[str]
    active_incidents_count: int
    active_alerts_count: int
    slo_count: int
    breaching_slo_count: int
    healthy_integration_count: int
    failing_integration_count: int
    recent_telemetry_present: bool


def compute_services_health_map(
    *,
    organization: Organization,
    services: list[Service],
    telemetry_lookback_days: int = 7,
    actor: Any | None = None,
    resource_access_policy: Any | None = None,
    exclude_rule_ids: set[uuid.UUID] | None = None,
    permission_evaluator: ScopedPermissionEvaluator | None = None,
) -> dict[uuid.UUID, ServiceHealthSummary]:
    """Compute honest, non-fabricated service health summaries from live repository data."""
    if not services:
        return {}

    service_ids = [svc.id for svc in services]
    now = timezone.now()
    since = now - timedelta(days=telemetry_lookback_days)

    envs_by_service: list[Environment] = (
        list(Environment.objects.select_related("service").filter(service_id__in=service_ids))
        if actor is not None
        else []
    )
    evaluator = (
        permission_evaluator
        if (
            permission_evaluator is not None
            and actor is not None
            and permission_evaluator.user == actor
            and permission_evaluator.organization.pk == organization.pk
        )
        else (
            ScopedPermissionEvaluator(
                user=actor,
                organization=organization,
                resource_access_policy=resource_access_policy,
            )
            if actor is not None
            else None
        )
    )
    if evaluator is not None:
        evaluator.prefetch_permissions(
            (
                "incident.view",
                "alerts.view",
                "slo.view",
                "integration.view",
                "telemetry.logs.view",
                "telemetry.metrics.view",
            )
        )
        evaluator.prefetch_resource_grants(services=services, environments=envs_by_service)
    signal_permitted_svc_ids: set[uuid.UUID] = set()

    def _scope_q(permission_code: str) -> Q | None:
        if actor is None or evaluator is None:
            return Q()
        allowed_svc_ids = [
            svc.id
            for svc in services
            if evaluator.has_permission(
                permission_code,
                resource=svc,
            )
        ]
        allowed_env_ids: list[uuid.UUID] = []
        for env in envs_by_service:
            if evaluator.has_permission(
                permission_code,
                resource=env.service,
                environment=env,
            ):
                allowed_env_ids.append(env.id)
                signal_permitted_svc_ids.add(env.service_id)
        signal_permitted_svc_ids.update(allowed_svc_ids)
        if not allowed_svc_ids and not allowed_env_ids:
            return None
        scope_filter = Q()
        if allowed_svc_ids:
            scope_filter |= Q(environment_id__isnull=True, service_id__in=allowed_svc_ids)
        if allowed_env_ids:
            scope_filter |= Q(environment_id__in=allowed_env_ids)
        return scope_filter

    incidents_by_svc: dict[uuid.UUID, list[str]] = {}
    inc_scope_q = _scope_q("incident.view")
    if inc_scope_q is not None:
        for svc_id, sev in (
            Incident.objects.filter(
                organization=organization,
                service_id__in=service_ids,
                status__in=Incident.ACTIVE_STATUSES,
            )
            .filter(inc_scope_q)
            .values_list("service_id", "severity")
        ):
            incidents_by_svc.setdefault(svc_id, []).append(sev)

    alerts_by_svc: dict[uuid.UUID, list[str]] = {}
    alt_scope_q = _scope_q("alerts.view")
    if alt_scope_q is not None:
        alt_qs = Alert.objects.filter(
            organization=organization,
            service_id__in=service_ids,
            status__in=Alert.ACTIVE_STATUSES,
        ).filter(alt_scope_q)
        if exclude_rule_ids:
            alt_qs = alt_qs.exclude(rule_id__in=exclude_rule_ids)
        for svc_id, sev in alt_qs.values_list("service_id", "severity"):
            alerts_by_svc.setdefault(svc_id, []).append(sev)

    slo_scope_q = _scope_q("slo.view")
    active_slos = (
        list(
            ServiceLevelObjective.objects.filter(
                organization=organization,
                service_id__in=service_ids,
                status=ServiceLevelObjective.Status.ACTIVE,
            )
            .filter(slo_scope_q)
            .values("id", "service_id")
        )
        if slo_scope_q is not None
        else []
    )
    slo_ids = [row["id"] for row in active_slos]
    slo_count_by_svc: dict[uuid.UUID, int] = {}
    slo_service_map: dict[uuid.UUID, uuid.UUID] = {}
    for row in active_slos:
        slo_count_by_svc[row["service_id"]] = slo_count_by_svc.get(row["service_id"], 0) + 1
        slo_service_map[row["id"]] = row["service_id"]

    latest_snap_by_slo: dict[uuid.UUID, str] = {}
    if slo_ids:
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
            for sid in ServiceLevelObjective.objects.filter(id__in=slo_ids)
            .annotate(_latest_snap_id=latest_snap_id_subq)
            .values_list("_latest_snap_id", flat=True)
            if sid is not None
        ]
        if latest_snap_ids:
            for slo_id, data_status in SLOEvaluationSnapshot.objects.filter(
                id__in=latest_snap_ids
            ).values_list("slo_id", "data_status"):
                latest_snap_by_slo[slo_id] = data_status

    slo_statuses_by_svc: dict[uuid.UUID, list[str]] = {}
    for slo_id, st in latest_snap_by_slo.items():
        svc_id = slo_service_map.get(slo_id)
        if svc_id is not None:
            slo_statuses_by_svc.setdefault(svc_id, []).append(st)

    healthy_ints_by_svc: dict[uuid.UUID, int] = {}
    failing_ints_by_svc: dict[uuid.UUID, int] = {}
    int_scope_q = _scope_q("integration.view")
    if int_scope_q is not None:
        for integration in ServiceIntegration.objects.filter(
            organization=organization,
            service_id__in=service_ids,
        ).filter(int_scope_q):
            state = integration.get_health_state()
            if state == "healthy":
                healthy_ints_by_svc[integration.service_id] = (
                    healthy_ints_by_svc.get(integration.service_id, 0) + 1
                )
            elif state == "failing":
                failing_ints_by_svc[integration.service_id] = (
                    failing_ints_by_svc.get(integration.service_id, 0) + 1
                )

    logs_scope_q = _scope_q("telemetry.logs.view")
    log_svc_ids = (
        set(
            LogEvent.objects.filter(
                organization=organization,
                service_id__in=service_ids,
                occurred_at__gte=since,
            )
            .filter(logs_scope_q)
            .values_list("service_id", flat=True)
            .distinct()
        )
        if logs_scope_q is not None
        else set()
    )
    metrics_scope_q = _scope_q("telemetry.metrics.view")
    metric_svc_ids = (
        set(
            MetricSeries.objects.filter(
                organization=organization,
                service_id__in=service_ids,
            )
            .filter(metrics_scope_q)
            .filter(Q(last_point_at__gte=since) | Q(last_point_at__isnull=False))
            .values_list("service_id", flat=True)
            .distinct()
        )
        if metrics_scope_q is not None
        else set()
    )

    health_map: dict[uuid.UUID, ServiceHealthSummary] = {}
    for svc in services:
        inc_sevs = incidents_by_svc.get(svc.id, [])
        alt_sevs = alerts_by_svc.get(svc.id, [])
        slo_statuses = slo_statuses_by_svc.get(svc.id, [])
        slo_count = slo_count_by_svc.get(svc.id, 0)
        healthy_int_cnt = healthy_ints_by_svc.get(svc.id, 0)
        failing_int_cnt = failing_ints_by_svc.get(svc.id, 0)
        recent_telemetry = svc.id in log_svc_ids or svc.id in metric_svc_ids

        breaching_slos = [
            s
            for s in slo_statuses
            if s
            in {
                SLOEvaluationSnapshot.DataStatus.BREACHING,
                SLOEvaluationSnapshot.DataStatus.EXHAUSTED,
            }
        ]
        warning_slos = [
            s for s in slo_statuses if s == SLOEvaluationSnapshot.DataStatus.WARNING
        ]
        healthy_slos = [
            s for s in slo_statuses if s == SLOEvaluationSnapshot.DataStatus.HEALTHY
        ]

        reasons: list[str] = []
        high_inc_cnt = sum(1 for s in inc_sevs if s in {"critical", "error"})
        high_alt_cnt = sum(1 for s in alt_sevs if s in {"critical", "error"})

        if inc_sevs:
            reasons.append(f"{len(inc_sevs)} active incident(s)")
        if alt_sevs:
            reasons.append(f"{len(alt_sevs)} active alert(s)")
        if breaching_slos:
            reasons.append(f"{len(breaching_slos)} breaching/exhausted SLO(s)")
        elif warning_slos:
            reasons.append(f"{len(warning_slos)} SLO(s) in budget warning")
        if failing_int_cnt:
            reasons.append(f"{failing_int_cnt} failing integration(s)")

        has_monitoring_data = bool(
            inc_sevs
            or alt_sevs
            or healthy_slos
            or breaching_slos
            or warning_slos
            or healthy_int_cnt
            or failing_int_cnt
            or recent_telemetry
        )

        if svc.lifecycle_status == Service.LifecycleStatus.ARCHIVED:
            health_status = "archived"
            reasons.insert(0, "Service lifecycle status is archived")
        elif svc.lifecycle_status == Service.LifecycleStatus.MAINTENANCE:
            health_status = "maintenance"
            reasons.insert(0, "Service lifecycle status is maintenance")
        elif (
            svc.lifecycle_status == Service.LifecycleStatus.DEGRADED
            or high_inc_cnt > 0
            or high_alt_cnt > 0
            or len(breaching_slos) > 0
            or failing_int_cnt > 0
        ):
            health_status = "degraded"
            if svc.lifecycle_status == Service.LifecycleStatus.DEGRADED:
                reasons.insert(0, "Service lifecycle status is degraded")
        elif inc_sevs or alt_sevs or warning_slos:
            health_status = "warning"
        elif has_monitoring_data:
            health_status = "healthy"
            if healthy_slos:
                reasons.append(f"{len(healthy_slos)} healthy SLO(s)")
            if healthy_int_cnt:
                reasons.append(f"{healthy_int_cnt} healthy integration(s)")
            if recent_telemetry and not reasons:
                reasons.append("Recent telemetry ingested with zero active incidents/alerts")
        else:
            health_status = "unknown"
            if actor is None or svc.id in signal_permitted_svc_ids:
                reasons.append(
                    "No recent telemetry, evaluated SLOs, or active monitoring integrations available"
                )

        health_map[svc.id] = ServiceHealthSummary(
            service_id=svc.id,
            health_status=health_status,
            has_monitoring_data=has_monitoring_data,
            health_reasons=reasons,
            active_incidents_count=len(inc_sevs),
            active_alerts_count=len(alt_sevs),
            slo_count=slo_count,
            breaching_slo_count=len(breaching_slos),
            healthy_integration_count=healthy_int_cnt,
            failing_integration_count=failing_int_cnt,
            recent_telemetry_present=recent_telemetry,
        )

    return health_map


def _normalize_observed_protocol(raw_proto: Any) -> str:
    if not isinstance(raw_proto, str):
        return ServiceDependency.Protocol.UNSPECIFIED
    cleaned = raw_proto.strip().lower()
    if not cleaned:
        return ServiceDependency.Protocol.UNSPECIFIED
    return _PROTOCOL_NORMALIZATION.get(cleaned, ServiceDependency.Protocol.OTHER)


def scan_observed_dependencies(
    *,
    organization: Organization,
    visible_services: list[Service],
    lookback_days: int = 7,
    min_evidence_count: int = 3,
) -> dict[str, Any]:
    """Discover candidate service dependencies strictly from verified telemetry evidence."""
    since = timezone.now() - timedelta(days=max(1, min(30, lookback_days)))
    bounded_min_evidence = max(1, min(100, min_evidence_count))

    non_archived = [svc for svc in visible_services if not svc.is_archived]
    svc_by_id: dict[uuid.UUID, Service] = {svc.id: svc for svc in non_archived}
    lookup_by_token: dict[str, Service] = {}
    for svc in non_archived:
        lookup_by_token[svc.slug.lower()] = svc
        lookup_by_token[svc.name.strip().lower()] = svc
        lookup_by_token[str(svc.id).lower()] = svc

    if not svc_by_id:
        return {
            "telemetry_events_scanned": 0,
            "lookback_days": lookback_days,
            "min_evidence_count": bounded_min_evidence,
            "candidates": [],
            "insufficient_evidence": [],
        }

    events = list(
        LogEvent.objects.filter(
            organization=organization,
            service_id__in=list(svc_by_id.keys()),
            occurred_at__gte=since,
        )
        .order_by("-occurred_at")
        .values("id", "service_id", "occurred_at", "attributes")[:5000]
    )

    pair_evidence: dict[tuple[uuid.UUID, uuid.UUID], dict[str, Any]] = {}
    for ev in events:
        attrs = ev.get("attributes")
        if not isinstance(attrs, dict) or not attrs:
            continue
        source_svc = svc_by_id.get(ev["service_id"])
        if source_svc is None:
            continue

        matched_target: Service | None = None
        matched_key: str | None = None
        for key in _OBSERVED_TARGET_ATTR_KEYS:
            raw_val = attrs.get(key)
            if isinstance(raw_val, str) and raw_val.strip():
                candidate = lookup_by_token.get(raw_val.strip().lower())
                if candidate is not None and candidate.id != source_svc.id:
                    matched_target = candidate
                    matched_key = key
                    break

        if matched_target is None or matched_key is None:
            continue

        detected_proto = ServiceDependency.Protocol.UNSPECIFIED
        for p_key in _OBSERVED_PROTOCOL_ATTR_KEYS:
            if p_key in attrs and isinstance(attrs[p_key], str) and attrs[p_key].strip():
                detected_proto = _normalize_observed_protocol(attrs[p_key])
                break

        pair = (source_svc.id, matched_target.id)
        entry = pair_evidence.get(pair)
        occurred_at = ev["occurred_at"]
        if entry is None:
            entry = {
                "source_service": source_svc,
                "target_service": matched_target,
                "sample_count": 0,
                "matched_attribute_keys": set(),
                "sample_event_ids": [],
                "protocols": {},
                "first_seen_at": occurred_at,
                "last_seen_at": occurred_at,
            }
            pair_evidence[pair] = entry

        entry["sample_count"] += 1
        entry["matched_attribute_keys"].add(matched_key)
        if len(entry["sample_event_ids"]) < 5:
            entry["sample_event_ids"].append(str(ev["id"]))
        if detected_proto != ServiceDependency.Protocol.UNSPECIFIED:
            entry["protocols"][detected_proto] = entry["protocols"].get(detected_proto, 0) + 1
        if occurred_at < entry["first_seen_at"]:
            entry["first_seen_at"] = occurred_at
        if occurred_at > entry["last_seen_at"]:
            entry["last_seen_at"] = occurred_at

    existing_edges = {
        (dep.source_service_id, dep.target_service_id): dep
        for dep in ServiceDependency.objects.filter(
            source_service__organization=organization,
            status__in=[ServiceDependency.Status.ACTIVE, ServiceDependency.Status.INACTIVE],
        )
    }

    # Build quick adjacency of non-archived edges for cycle previews
    adjacency: dict[uuid.UUID, set[uuid.UUID]] = {}
    for src_id, tgt_id in existing_edges:
        adjacency.setdefault(src_id, set()).add(tgt_id)

    def _path_exists_local(start_id: uuid.UUID, end_id: uuid.UUID) -> bool:
        if start_id == end_id:
            return True
        seen = {start_id}
        q = deque([start_id])
        while q:
            cur = q.popleft()
            for nxt in adjacency.get(cur, ()):
                if nxt == end_id:
                    return True
                if nxt not in seen:
                    seen.add(nxt)
                    q.append(nxt)
        return False

    candidates: list[dict[str, Any]] = []
    insufficient_evidence: list[dict[str, Any]] = []

    for (src_id, tgt_id), entry in sorted(
        pair_evidence.items(), key=lambda item: item[1]["sample_count"], reverse=True
    ):
        proto_counts: dict[str, int] = entry["protocols"]
        inferred_protocol = (
            max(proto_counts.items(), key=lambda kv: kv[1])[0]
            if proto_counts
            else ServiceDependency.Protocol.UNSPECIFIED
        )
        sample_count = entry["sample_count"]
        confidence = round(min(0.99, 0.45 + 0.1 * min(sample_count, 5) + (0.04 if proto_counts else 0.0)), 2)
        existing_dep = existing_edges.get((src_id, tgt_id))
        would_cycle = existing_dep is None and _path_exists_local(tgt_id, src_id)

        payload = {
            "source_service_id": str(src_id),
            "source_service_name": entry["source_service"].name,
            "source_service_slug": entry["source_service"].slug,
            "target_service_id": str(tgt_id),
            "target_service_name": entry["target_service"].name,
            "target_service_slug": entry["target_service"].slug,
            "sample_count": sample_count,
            "confidence": confidence,
            "inferred_protocol": inferred_protocol,
            "matched_attribute_keys": sorted(entry["matched_attribute_keys"]),
            "sample_event_ids": entry["sample_event_ids"],
            "first_seen_at": entry["first_seen_at"].isoformat(),
            "last_seen_at": entry["last_seen_at"].isoformat(),
            "existing_dependency_id": str(existing_dep.id) if existing_dep else None,
            "existing_source_mode": existing_dep.source_mode if existing_dep else None,
            "existing_status": existing_dep.status if existing_dep else None,
            "would_create_cycle": would_cycle,
        }
        if sample_count >= bounded_min_evidence:
            candidates.append(payload)
        else:
            insufficient_evidence.append(payload)

    return {
        "telemetry_events_scanned": len(events),
        "lookback_days": lookback_days,
        "min_evidence_count": bounded_min_evidence,
        "candidates": candidates,
        "insufficient_evidence": insufficient_evidence,
    }


def _edge_rank(dep_type: str) -> int:
    if dep_type == ServiceDependency.DependencyType.HARD:
        return 3
    if dep_type == ServiceDependency.DependencyType.ASYNC:
        return 2
    return 1


def _serialize_path_nodes(path_ids: list[uuid.UUID], svc_by_id: dict[uuid.UUID, Service]) -> list[dict[str, str]]:
    return [
        {
            "service_id": str(sid),
            "service_name": svc_by_id[sid].name,
            "service_slug": svc_by_id[sid].slug,
        }
        for sid in path_ids
        if sid in svc_by_id
    ]


def analyze_service_impact(
    *,
    organization: Organization,
    target_service: Service,
    visible_services: list[Service],
    visible_active_edges: list[ServiceDependency],
    health_map: dict[uuid.UUID, ServiceHealthSummary],
    permitted_env_ids_by_svc: dict[uuid.UUID, list[uuid.UUID]] | None = None,
    incident: Incident | None = None,
    max_depth: int = 8,
    actor: Any | None = None,
    resource_access_policy: Any | None = None,
) -> dict[str, Any]:
    """Compute honest direct vs inferred upstream/downstream impact, incidents, alerts, and SLOs."""
    bounded_depth = max(1, min(12, max_depth))
    svc_by_id: dict[uuid.UUID, Service] = {svc.id: svc for svc in visible_services}

    # source_service -> target_service means source depends on target.
    # outgoing[src] = [(tgt, edge), ...] (upstream dependencies of src)
    # incoming[tgt] = [(src, edge), ...] (downstream consumers depending on tgt)
    outgoing: dict[uuid.UUID, list[tuple[uuid.UUID, ServiceDependency]]] = {}
    incoming: dict[uuid.UUID, list[tuple[uuid.UUID, ServiceDependency]]] = {}
    for edge in visible_active_edges:
        if edge.source_service_id not in svc_by_id or edge.target_service_id not in svc_by_id:
            continue
        outgoing.setdefault(edge.source_service_id, []).append((edge.target_service_id, edge))
        incoming.setdefault(edge.target_service_id, []).append((edge.source_service_id, edge))

    # 1. Downstream traversal (who depends on target_service)
    # Path format: [downstream_consumer, ..., target_service]
    downstream_paths: dict[uuid.UUID, list[list[uuid.UUID]]] = {}
    downstream_min_hop: dict[uuid.UUID, int] = {}
    downstream_strongest_edge: dict[uuid.UUID, str] = {}
    downstream_direct_edge: dict[uuid.UUID, ServiceDependency] = {}

    queue: deque[tuple[uuid.UUID, list[uuid.UUID], int, str]] = deque(
        [(target_service.id, [target_service.id], 0, ServiceDependency.DependencyType.HARD)]
    )
    visited_edge_depth: dict[tuple[uuid.UUID, int], int] = {}
    max_paths_collected = 120

    while queue and len(visited_edge_depth) < 500:
        cur_id, rev_path, depth, min_path_strength = queue.popleft()
        if depth >= bounded_depth:
            continue
        for consumer_id, edge in incoming.get(cur_id, ()):
            if consumer_id in rev_path:
                # Cycle guard
                continue
            next_depth = depth + 1
            path_strength = (
                edge.dependency_type
                if next_depth == 1 or _edge_rank(edge.dependency_type) < _edge_rank(min_path_strength)
                else min_path_strength
            )
            forward_path = [consumer_id, *rev_path]
            paths_list = downstream_paths.setdefault(consumer_id, [])
            if len(paths_list) < 4 and sum(len(v) for v in downstream_paths.values()) < max_paths_collected:
                paths_list.append(forward_path)

            if consumer_id not in downstream_min_hop or next_depth < downstream_min_hop[consumer_id]:
                downstream_min_hop[consumer_id] = next_depth
            if (
                consumer_id not in downstream_strongest_edge
                or _edge_rank(path_strength) > _edge_rank(downstream_strongest_edge[consumer_id])
            ):
                downstream_strongest_edge[consumer_id] = path_strength
            if next_depth == 1:
                downstream_direct_edge[consumer_id] = edge

            state_key = (consumer_id, next_depth)
            if visited_edge_depth.get(state_key, 0) < 3:
                visited_edge_depth[state_key] = visited_edge_depth.get(state_key, 0) + 1
                queue.append((consumer_id, forward_path, next_depth, path_strength))

    # 2. Upstream traversal (what target_service depends on)
    upstream_paths: dict[uuid.UUID, list[list[uuid.UUID]]] = {}
    upstream_min_hop: dict[uuid.UUID, int] = {}
    upstream_direct_edge: dict[uuid.UUID, ServiceDependency] = {}

    up_queue: deque[tuple[uuid.UUID, list[uuid.UUID], int]] = deque(
        [(target_service.id, [target_service.id], 0)]
    )
    up_visited: dict[tuple[uuid.UUID, int], int] = {}
    while up_queue and len(up_visited) < 500:
        cur_id, path, depth = up_queue.popleft()
        if depth >= bounded_depth:
            continue
        for dep_target_id, edge in outgoing.get(cur_id, ()):
            if dep_target_id in path:
                continue
            next_depth = depth + 1
            next_path = [*path, dep_target_id]
            paths_list = upstream_paths.setdefault(dep_target_id, [])
            if len(paths_list) < 4:
                paths_list.append(next_path)
            if dep_target_id not in upstream_min_hop or next_depth < upstream_min_hop[dep_target_id]:
                upstream_min_hop[dep_target_id] = next_depth
            if next_depth == 1:
                upstream_direct_edge[dep_target_id] = edge
            state_key = (dep_target_id, next_depth)
            if up_visited.get(state_key, 0) < 3:
                up_visited[state_key] = up_visited.get(state_key, 0) + 1
                up_queue.append((dep_target_id, next_path, next_depth))

    direct_dependents: list[dict[str, Any]] = []
    inferred_potential_downstream: list[dict[str, Any]] = []

    for consumer_id, hop in sorted(
        downstream_min_hop.items(), key=lambda kv: (kv[1], svc_by_id[kv[0]].name.lower())
    ):
        svc = svc_by_id[consumer_id]
        h_summary = health_map.get(consumer_id)
        observed_health = h_summary.health_status if h_summary else "unknown"
        confirmed_degraded = observed_health in {"degraded", "warning"}
        edge_type = (
            downstream_direct_edge[consumer_id].dependency_type
            if hop == 1 and consumer_id in downstream_direct_edge
            else downstream_strongest_edge.get(consumer_id, ServiceDependency.DependencyType.HARD)
        )
        direct_edge = downstream_direct_edge.get(consumer_id)
        entry = {
            "service_id": str(svc.id),
            "service_name": svc.name,
            "service_slug": svc.slug,
            "service_type": svc.service_type,
            "criticality": svc.criticality,
            "lifecycle_status": svc.lifecycle_status,
            "impact_classification": "direct_dependent" if hop == 1 else "inferred_potential",
            "hop_distance": hop,
            "dependency_type": edge_type,
            "protocol": direct_edge.protocol if direct_edge else ServiceDependency.Protocol.UNSPECIFIED,
            "source_mode": direct_edge.source_mode if direct_edge else None,
            "observed_health_status": observed_health,
            "has_monitoring_data": h_summary.has_monitoring_data if h_summary else False,
            "confirmed_degraded": confirmed_degraded,
            "health_reasons": h_summary.health_reasons if h_summary else [],
            "potential_impact_reason": (
                f"Direct {edge_type} dependent of {target_service.name}"
                if hop == 1
                else f"Inferred transitive dependent ({hop} hops) of {target_service.name}"
            ),
            "paths": [
                _serialize_path_nodes(p, svc_by_id) for p in downstream_paths.get(consumer_id, [])
            ],
        }
        if hop == 1:
            direct_dependents.append(entry)
        else:
            inferred_potential_downstream.append(entry)

    upstream_dependencies: list[dict[str, Any]] = []
    for up_id, hop in sorted(
        upstream_min_hop.items(), key=lambda kv: (kv[1], svc_by_id[kv[0]].name.lower())
    ):
        svc = svc_by_id[up_id]
        h_summary = health_map.get(up_id)
        observed_health = h_summary.health_status if h_summary else "unknown"
        direct_edge = upstream_direct_edge.get(up_id)
        upstream_dependencies.append(
            {
                "service_id": str(svc.id),
                "service_name": svc.name,
                "service_slug": svc.slug,
                "service_type": svc.service_type,
                "criticality": svc.criticality,
                "lifecycle_status": svc.lifecycle_status,
                "relationship_tier": "direct_upstream" if hop == 1 else "transitive_upstream",
                "hop_distance": hop,
                "dependency_type": (
                    direct_edge.dependency_type if direct_edge else ServiceDependency.DependencyType.HARD
                ),
                "protocol": (
                    direct_edge.protocol if direct_edge else ServiceDependency.Protocol.UNSPECIFIED
                ),
                "source_mode": direct_edge.source_mode if direct_edge else None,
                "observed_health_status": observed_health,
                "has_monitoring_data": h_summary.has_monitoring_data if h_summary else False,
                "confirmed_degraded": observed_health in {"degraded", "warning"},
                "health_reasons": h_summary.health_reasons if h_summary else [],
                "paths": [
                    _serialize_path_nodes(p, svc_by_id) for p in upstream_paths.get(up_id, [])
                ],
            }
        )

    role_by_svc_id: dict[uuid.UUID, str] = {target_service.id: "target_service"}
    for item in upstream_dependencies:
        sid = uuid.UUID(item["service_id"])
        role_by_svc_id.setdefault(sid, "upstream_dependency")
    for item in direct_dependents:
        sid = uuid.UUID(item["service_id"])
        role_by_svc_id[sid] = "direct_dependent"
    for item in inferred_potential_downstream:
        sid = uuid.UUID(item["service_id"])
        role_by_svc_id.setdefault(sid, "inferred_downstream")

    scope_service_ids = list(role_by_svc_id.keys())
    scope_services = [svc_by_id[sid] for sid in scope_service_ids if sid in svc_by_id]
    scope_envs: list[Environment] = (
        list(Environment.objects.select_related("service").filter(service_id__in=scope_service_ids))
        if actor is not None and scope_service_ids
        else []
    )

    def _impact_scope_q(permission_code: str, target_svc_ids: set[uuid.UUID]) -> Q | None:
        if actor is None:
            return Q()
        allowed_svc_ids = [
            svc.id
            for svc in scope_services
            if svc.id in target_svc_ids
            and has_permission(
                actor,
                permission_code,
                organization,
                resource=svc,
                resource_access_policy=resource_access_policy,
            )
        ]
        allowed_env_ids = [
            env.id
            for env in scope_envs
            if env.service_id in target_svc_ids
            and has_permission(
                actor,
                permission_code,
                organization,
                resource=env.service,
                environment=env,
                resource_access_policy=resource_access_policy,
            )
        ]
        if not allowed_svc_ids and not allowed_env_ids:
            return None
        scope_filter = Q()
        if allowed_svc_ids:
            scope_filter |= Q(environment_id__isnull=True, service_id__in=allowed_svc_ids)
        if allowed_env_ids:
            scope_filter |= Q(environment_id__in=allowed_env_ids)
        return scope_filter

    scope_service_id_set = set(scope_service_ids)

    # Related active incidents (strictly gated by incident.view when actor provided)
    inc_scope_q = _impact_scope_q("incident.view", scope_service_id_set)
    related_incidents: list[dict[str, Any]] = []
    if inc_scope_q is not None and scope_service_ids:
        inc_qs = (
            Incident.objects.select_related("service", "environment")
            .filter(
                organization=organization,
                service_id__in=scope_service_ids,
                status__in=Incident.ACTIVE_STATUSES,
            )
            .filter(inc_scope_q)
            .order_by("-created_at")[:50]
        )
        for inc in inc_qs:
            if actor is None and permitted_env_ids_by_svc is not None and inc.environment_id is not None:
                if inc.environment_id not in permitted_env_ids_by_svc.get(inc.service_id, []):
                    continue
            related_incidents.append(
                {
                    "id": str(inc.id),
                    "title": inc.title,
                    "status": inc.status,
                    "severity": inc.severity,
                    "service_id": str(inc.service_id),
                    "service_name": inc.service.name,
                    "service_slug": inc.service.slug,
                    "environment_slug": inc.environment.slug if inc.environment_id else None,
                    "impact_role": role_by_svc_id.get(inc.service_id, "related"),
                    "is_context_incident": incident is not None and inc.id == incident.id,
                    "created_at": inc.created_at.isoformat(),
                }
            )

    # Related active alerts (strictly gated by alerts.view when actor provided)
    alt_scope_q = _impact_scope_q("alerts.view", scope_service_id_set)
    related_alerts: list[dict[str, Any]] = []
    if alt_scope_q is not None and scope_service_ids:
        alt_qs = (
            Alert.objects.select_related("service", "environment")
            .filter(
                organization=organization,
                service_id__in=scope_service_ids,
                status__in=Alert.ACTIVE_STATUSES,
            )
            .filter(alt_scope_q)
            .order_by("-last_detected_at")[:50]
        )
        for alt in alt_qs:
            if actor is None and permitted_env_ids_by_svc is not None and alt.environment_id is not None:
                if alt.environment_id not in permitted_env_ids_by_svc.get(alt.service_id, []):
                    continue
            related_alerts.append(
                {
                    "id": str(alt.id),
                    "title": alt.title,
                    "status": alt.status,
                    "severity": alt.severity,
                    "occurrence_count": alt.occurrence_count,
                    "service_id": str(alt.service_id),
                    "service_name": alt.service.name,
                    "service_slug": alt.service.slug,
                    "environment_slug": alt.environment.slug if alt.environment_id else None,
                    "impact_role": role_by_svc_id.get(alt.service_id, "related"),
                    "last_detected_at": alt.last_detected_at.isoformat(),
                }
            )

    # Associated SLOs (target + downstream dependents, strictly gated by slo.view when actor provided)
    downstream_scope_ids = [target_service.id] + [
        uuid.UUID(d["service_id"]) for d in direct_dependents + inferred_potential_downstream
    ]
    slo_scope_q = _impact_scope_q("slo.view", set(downstream_scope_ids))
    slos: list[ServiceLevelObjective] = (
        list(
            ServiceLevelObjective.objects.select_related("service", "environment")
            .filter(
                organization=organization,
                service_id__in=downstream_scope_ids,
                status=ServiceLevelObjective.Status.ACTIVE,
            )
            .filter(slo_scope_q)
            .order_by("service__name", "name")
        )
        if slo_scope_q is not None and downstream_scope_ids
        else []
    )
    slo_ids = [s.id for s in slos]
    latest_snaps: dict[uuid.UUID, SLOEvaluationSnapshot] = {}
    if slo_ids:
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
            for sid in ServiceLevelObjective.objects.filter(id__in=slo_ids)
            .annotate(_latest_snap_id=latest_snap_id_subq)
            .values_list("_latest_snap_id", flat=True)
            if sid is not None
        ]
        if latest_snap_ids:
            for snap in SLOEvaluationSnapshot.objects.filter(id__in=latest_snap_ids):
                latest_snaps[snap.slo_id] = snap

    target_health = health_map.get(target_service.id)
    target_has_risk = bool(
        incident is not None
        or (target_health and target_health.health_status in {"degraded", "warning"})
    )

    associated_slos: list[dict[str, Any]] = []
    for slo in slos:
        if actor is None and permitted_env_ids_by_svc is not None and slo.environment_id is not None:
            if slo.environment_id not in permitted_env_ids_by_svc.get(slo.service_id, []):
                continue
        snap = latest_snaps.get(slo.id)
        role = role_by_svc_id.get(slo.service_id, "downstream")
        associated_slos.append(
            {
                "id": str(slo.id),
                "name": slo.name,
                "sli_type": slo.sli_type,
                "target_pct": slo.target_pct,
                "window_days": slo.window_days,
                "service_id": str(slo.service_id),
                "service_name": slo.service.name,
                "service_slug": slo.service.slug,
                "environment_slug": slo.environment.slug if slo.environment_id else None,
                "impact_role": role,
                "current_data_status": snap.data_status if snap else "no_data",
                "current_sli_value": snap.sli_value if snap else None,
                "remaining_budget_share_pct": snap.remaining_budget_share_pct if snap else None,
                "potentially_at_risk": target_has_risk and role != "upstream_dependency",
            }
        )

    confirmed_degraded_downstream = sum(
        1 for d in (direct_dependents + inferred_potential_downstream) if d["confirmed_degraded"]
    )
    degraded_upstream = sum(1 for u in upstream_dependencies if u["confirmed_degraded"])

    return {
        "target_service": {
            "service_id": str(target_service.id),
            "service_name": target_service.name,
            "service_slug": target_service.slug,
            "service_type": target_service.service_type,
            "criticality": target_service.criticality,
            "lifecycle_status": target_service.lifecycle_status,
            "observed_health_status": target_health.health_status if target_health else "unknown",
            "has_monitoring_data": target_health.has_monitoring_data if target_health else False,
            "health_reasons": target_health.health_reasons if target_health else [],
        },
        "context_incident": (
            {
                "id": str(incident.id),
                "title": incident.title,
                "status": incident.status,
                "severity": incident.severity,
            }
            if incident is not None
            else None
        ),
        "max_depth": bounded_depth,
        "direct_dependents": direct_dependents,
        "inferred_potential_downstream": inferred_potential_downstream,
        "upstream_dependencies": upstream_dependencies,
        "related_incidents": related_incidents,
        "related_alerts": related_alerts,
        "associated_slos": associated_slos,
        "summary": {
            "direct_dependent_count": len(direct_dependents),
            "inferred_potential_count": len(inferred_potential_downstream),
            "confirmed_degraded_downstream_count": confirmed_degraded_downstream,
            "upstream_count": len(upstream_dependencies),
            "degraded_upstream_count": degraded_upstream,
            "related_active_incidents_count": len(related_incidents),
            "related_active_alerts_count": len(related_alerts),
            "associated_slos_count": len(associated_slos),
            "potentially_at_risk_slos_count": sum(
                1 for s in associated_slos if s["potentially_at_risk"]
            ),
        },
    }
