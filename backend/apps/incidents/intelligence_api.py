"""Organization-scoped REST API for Unified Cross-Incident Operational Intelligence.

Security & honesty invariants:
- Tenant-isolated via resolve_organization_for_user(user=..., slug=...).
- Object-level scoped: requires `incident.view` on target incident's (service, environment)
  AND filters every candidate correlated incident through scoped `incident.view`.
- Correlation != causation: always returns `is_causation_asserted: False`.
- Missing CMDB/dependency graph edges return `INSUFFICIENT_DATA`; never invents edges.
- Intelligence NEVER independently authorizes or executes remediation actions
  (`can_authorize_actions: False`).
"""

from __future__ import annotations

import uuid
from collections import deque
from typing import Any

from django.http import Http404
from drf_spectacular.utils import OpenApiResponse, extend_schema
from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.permissions import IsEligibleAccount, IsVerifiedAccount
from apps.changes.models import ChangeIncidentLink
from apps.collaboration.models import EvidenceShare
from apps.incidents.governance_api import (
    _eval_to_three_state,
    _require_scoped_incident_perm,
)
from apps.incidents.models import (
    Incident,
    IncidentAssetLink,
    IncidentEvidenceItem,
    IncidentRecurrenceLink,
    IncidentTimelineEvent,
)
from apps.incidents.operational_intelligence import (
    IncidentSignalSnapshot,
    build_operational_intelligence_bundle,
    summarize_dependency_impact,
)
from apps.incidents.soc_operations import assess_incident_risk
from apps.organizations.tenancy import resolve_organization_for_user
from apps.policies.governance import ThreeStateResult
from apps.policies.models import PolicyEvaluation
from apps.rbac.engine import has_permission
from apps.services.models import Service, ServiceDependency


def _corr_id(request: Request) -> str:
    return (
        request.headers.get("X-Correlation-ID")
        or request.headers.get("X-Request-ID")
        or ""
    ).strip()[:128]


def _incident_signal_snapshot(
    incident: Incident,
    *,
    asset_ids: frozenset[str],
    canonical_modules: frozenset[str],
    dependency_service_ids: frozenset[str],
    change_ids: frozenset[str],
    reopened_count: int,
    is_recurrence: bool,
) -> IncidentSignalSnapshot:
    signatures = frozenset(
        s.strip().lower()
        for s in (incident.threat_category or "", incident.attack_vector or "")
        if s and s.strip()
    )
    return IncidentSignalSnapshot(
        incident_id=str(incident.id),
        title=incident.title,
        status=incident.status,
        priority=incident.priority,
        severity=incident.severity,
        incident_category=incident.incident_category,
        service_id=str(incident.service_id) if incident.service_id else None,
        service_name=incident.service.name if incident.service_id else "",
        environment_id=str(incident.environment_id) if incident.environment_id else None,
        asset_ids=asset_ids,
        canonical_modules=canonical_modules,
        dependency_service_ids=dependency_service_ids,
        failure_signatures=signatures,
        change_ids=change_ids,
        occurred_at=incident.created_at,
        is_recurrence=is_recurrence,
        reopened_count=reopened_count,
    )


class IncidentOperationalIntelligenceView(APIView):
    """Return explainable cross-incident correlation, blast radius, recurrence, and priority."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["OperationalIntelligence"],
        summary="Get unified operational intelligence summary for an incident (read-only; cannot authorize actions)",
        responses={200: OpenApiResponse(description="Operational intelligence summary")},
    )
    def get(self, request: Request, slug: str, incident_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        incident = (
            Incident.objects.select_related("organization", "service", "environment")
            .filter(organization=org, pk=incident_id)
            .first()
        )
        if incident is None:
            raise Http404("Incident not found.")

        _require_scoped_incident_perm(
            actor=request.user,
            organization=org,
            incident=incident,
            permission_code="incident.view",
            action_label="incident.operational_intelligence.view_denied",
            correlation_id=_corr_id(request),
        )

        # Linked assets & canonical modules for target incident (defense-in-depth tenant filter)
        target_asset_links = list(
            IncidentAssetLink.objects.select_related("asset")
            .filter(organization=org, incident=incident, asset__organization=org)
            .order_by("created_at")[:50]
        )
        target_asset_ids = frozenset(str(lk.asset_id) for lk in target_asset_links)
        target_modules = frozenset(
            lk.asset.canonical_module for lk in target_asset_links if lk.asset.canonical_module
        )

        # Reuse real CMDB ServiceDependency graph with bounded multi-level BFS & cycle detection
        upstream_deps: list[dict[str, Any]] = []
        downstream_deps: list[dict[str, Any]] = []
        dep_svc_ids: set[str] = set()
        has_dep_edges = False
        cycle_detected = False
        max_depth_reached = 0
        if incident.service_id is not None:
            max_depth = 3
            seen_edges: set[uuid.UUID] = set()
            seen_upstream: set[uuid.UUID] = {incident.service_id}
            seen_downstream: set[uuid.UUID] = {incident.service_id}
            # Queue items: (service_id, direction, depth)
            queue: deque[tuple[uuid.UUID, str, int]] = deque(
                [(incident.service_id, "up", 0), (incident.service_id, "down", 0)]
            )
            while queue and len(seen_edges) < 100:
                curr_id, direction, depth = queue.popleft()
                if depth >= max_depth:
                    continue
                if direction == "up":
                    edges = list(
                        ServiceDependency.objects.select_related("source_service", "target_service").filter(
                            organization=org,
                            status=ServiceDependency.Status.ACTIVE,
                            source_service_id=curr_id,
                            source_service__organization=org,
                            target_service__organization=org,
                        )[:50]
                    )
                else:
                    edges = list(
                        ServiceDependency.objects.select_related("source_service", "target_service").filter(
                            organization=org,
                            status=ServiceDependency.Status.ACTIVE,
                            target_service_id=curr_id,
                            source_service__organization=org,
                            target_service__organization=org,
                        )[:50]
                    )
                for edge in edges:
                    has_dep_edges = True
                    seen_edges.add(edge.id)
                    if edge.source_service_id == edge.target_service_id:
                        cycle_detected = True
                        continue
                    next_depth = depth + 1
                    if direction == "up":
                        neighbor_id = edge.target_service_id
                        neighbor_svc = edge.target_service
                        if neighbor_id in seen_upstream:
                            cycle_detected = True
                            continue
                        seen_upstream.add(neighbor_id)
                        dep_svc_ids.add(str(neighbor_id))
                        max_depth_reached = max(max_depth_reached, next_depth)
                        upstream_deps.append(
                            {
                                "service_id": str(neighbor_id),
                                "service_name": neighbor_svc.name,
                                "dependency_type": edge.dependency_type,
                                "criticality": getattr(neighbor_svc, "criticality", ""),
                                "depth": next_depth,
                            }
                        )
                        queue.append((neighbor_id, "up", next_depth))
                    else:
                        neighbor_id = edge.source_service_id
                        neighbor_svc = edge.source_service
                        if neighbor_id in seen_downstream:
                            cycle_detected = True
                            continue
                        seen_downstream.add(neighbor_id)
                        dep_svc_ids.add(str(neighbor_id))
                        max_depth_reached = max(max_depth_reached, next_depth)
                        downstream_deps.append(
                            {
                                "service_id": str(neighbor_id),
                                "service_name": neighbor_svc.name,
                                "dependency_type": edge.dependency_type,
                                "criticality": getattr(neighbor_svc, "criticality", ""),
                                "depth": next_depth,
                            }
                        )
                        queue.append((neighbor_id, "down", next_depth))

        dependency_impact = summarize_dependency_impact(
            target_service_id=str(incident.service_id) if incident.service_id else None,
            target_service_name=incident.service.name if incident.service_id else "",
            upstream_dependencies=upstream_deps,
            downstream_consumers=downstream_deps,
            has_dependency_graph_data=has_dep_edges,
            linked_asset_count=len(target_asset_ids),
            cycle_detected=cycle_detected,
            max_depth_reached=max_depth_reached,
        )

        # Recurrence links (observed recurrence != proven root cause; defense-in-depth tenant filter)
        rec_links = list(
            IncidentRecurrenceLink.objects.select_related("related_incident")
            .filter(organization=org, incident=incident, related_incident__organization=org)
            .order_by("-created_at")[:20]
        )
        recurrence_items = [
            {
                "id": str(rl.id),
                "related_incident_id": str(rl.related_incident_id),
                "related_incident_title": rl.related_incident.title,
                "classification": rl.classification,
            }
            for rl in rec_links
            if has_permission(
                request.user,
                "incident.view",
                org,
                resource=rl.related_incident.service,
                environment=rl.related_incident.environment,
            )
        ]

        # Change correlation links (defense-in-depth tenant filter)
        change_links = list(
            ChangeIncidentLink.objects.select_related("change_event")
            .filter(organization=org, incident=incident, change_event__organization=org)
            .order_by("-created_at")[:20]
        )
        target_change_ids = frozenset(str(cl.change_event_id) for cl in change_links)
        related_changes = [
            {
                "change_event_id": str(cl.change_event_id),
                "title": cl.change_event.title,
                "change_type": cl.change_event.change_type,
                "status": cl.change_event.status,
                "started_at": cl.change_event.started_at.isoformat(),
                "is_causation_asserted": False,
            }
            for cl in change_links
        ]

        # Policy exposure (3-state)
        eval_qs = PolicyEvaluation.objects.select_related("policy").filter(organization=org)
        if incident.service_id is not None:
            eval_qs = eval_qs.filter(service_id=incident.service_id)
        if incident.environment_id is not None:
            eval_qs = eval_qs.filter(environment_id=incident.environment_id)
        evaluations = list(eval_qs.order_by("-evaluated_at")[:50])
        policy_violation_count = 0
        insufficient_policy_count = 0
        mandatory_policy_issues = 0
        for ev in evaluations:
            ts = _eval_to_three_state(ev)
            if ts == ThreeStateResult.NOT_MET.value:
                policy_violation_count += 1
                if ev.policy.is_mandatory:
                    mandatory_policy_issues += 1
            elif ts == ThreeStateResult.INSUFFICIENT_DATA.value:
                insufficient_policy_count += 1
                if ev.policy.is_mandatory:
                    mandatory_policy_issues += 1

        evidence_count = (
            IncidentEvidenceItem.objects.filter(organization=org, incident=incident).count()
            + EvidenceShare.objects.filter(organization=org, incident=incident).count()
        )
        reopened_count = IncidentTimelineEvent.objects.filter(
            organization=org,
            incident=incident,
            event_type=IncidentTimelineEvent.EventType.STATUS_CHANGED,
            metadata__to_status="reopened",
        ).count()

        incident_risk = assess_incident_risk(
            severity=incident.severity,
            incident_category=incident.incident_category,
            confidentiality_impact=incident.confidentiality_impact,
            integrity_impact=incident.integrity_impact,
            availability_impact=incident.availability_impact,
            likelihood_score=incident.likelihood_score,
            linked_asset_count=len(target_asset_ids),
            has_dependency_data=has_dep_edges,
            downstream_impacted_count=len(downstream_deps),
            mandatory_policy_issues=mandatory_policy_issues,
            evidence_count=evidence_count,
            breach_assessment_status=incident.breach_assessment_status,
        )

        # Bounded visible candidate incidents for cross-incident correlation
        recent_candidates = list(
            Incident.objects.select_related("service", "environment")
            .filter(organization=org)
            .exclude(pk=incident.id)
            .order_by("-created_at")[:40]
        )
        visible_candidates = [
            cand
            for cand in recent_candidates
            if has_permission(
                request.user,
                "incident.view",
                org,
                resource=cand.service,
                environment=cand.environment,
            )
        ]
        cand_ids = [c.id for c in visible_candidates]
        cand_assets_map: dict[uuid.UUID, set[str]] = {}
        cand_mods_map: dict[uuid.UUID, set[str]] = {}
        for lk in IncidentAssetLink.objects.select_related("asset").filter(
            organization=org, incident_id__in=cand_ids, asset__organization=org
        ):
            cand_assets_map.setdefault(lk.incident_id, set()).add(str(lk.asset_id))
            if lk.asset.canonical_module:
                cand_mods_map.setdefault(lk.incident_id, set()).add(lk.asset.canonical_module)
        cand_changes_map: dict[uuid.UUID, set[str]] = {}
        for cl in ChangeIncidentLink.objects.filter(
            organization=org, incident_id__in=cand_ids, change_event__organization=org
        ):
            cand_changes_map.setdefault(cl.incident_id, set()).add(str(cl.change_event_id))

        target_snap = _incident_signal_snapshot(
            incident,
            asset_ids=target_asset_ids,
            canonical_modules=target_modules,
            dependency_service_ids=frozenset(dep_svc_ids),
            change_ids=target_change_ids,
            reopened_count=reopened_count,
            is_recurrence=len(recurrence_items) > 0,
        )
        cand_snaps = [
            _incident_signal_snapshot(
                cand,
                asset_ids=frozenset(cand_assets_map.get(cand.id, set())),
                canonical_modules=frozenset(cand_mods_map.get(cand.id, set())),
                dependency_service_ids=frozenset(
                    [str(cand.service_id)]
                    if cand.service_id and str(cand.service_id) in dep_svc_ids
                    else []
                ),
                change_ids=frozenset(cand_changes_map.get(cand.id, set())),
                reopened_count=0,
                is_recurrence=False,
            )
            for cand in visible_candidates
        ]

        # Ensure Service import stays valid when referenced for org scoping diagnostics
        total_org_services = Service.objects.filter(organization=org).count()

        bundle = build_operational_intelligence_bundle(
            target=target_snap,
            candidates=cand_snaps,
            dependency_impact=dependency_impact,
            risk_level=incident_risk["risk_level"],
            recurrence_items=recurrence_items,
            related_changes=related_changes,
            policy_violation_count=policy_violation_count,
            insufficient_policy_count=insufficient_policy_count,
            evidence_count=evidence_count,
        )
        bundle["incident_risk"] = incident_risk
        bundle["org_service_count"] = total_org_services
        return Response(bundle, status=status.HTTP_200_OK)
