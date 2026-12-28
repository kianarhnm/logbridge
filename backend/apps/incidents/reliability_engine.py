"""Deterministic, evidence-based L5 Reliability Intelligence & Recurrence Analysis engine.

Design invariants:
- Strictly organization-scoped: never correlates or leaks incidents across tenants.
- Never uses incident title similarity as sufficient evidence of confirmed recurrence.
- Never silently converts POTENTIAL_MATCH into CONFIRMED_RELATIONSHIP; only explicit
  authorized operator decisions stored in IncidentRecurrenceLink are human-confirmed.
- Never claims causality from chronological order alone when evaluating L4 action-item
  effectiveness, and never mutates historical verification records.
- Uses bounded DB queries (capped windows and sample sizes) and explicit RBAC filtering.
- Reuses existing Incident, IncidentEvidenceItem, IncidentActionItem,
  IncidentRootCauseAssessment, IncidentAffectedService, and apps.slos intelligence.
"""

from __future__ import annotations

import statistics
import uuid
from collections import Counter, defaultdict
from datetime import UTC, datetime, timedelta
from typing import Any

from django.db import transaction
from django.db.models import Q
from django.http import Http404
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied, ValidationError

from apps.accounts.models import User
from apps.incidents.models import (
    Incident,
    IncidentActionItem,
    IncidentAffectedService,
    IncidentEvidenceItem,
    IncidentRecurrenceLink,
    IncidentRootCauseAssessment,
    IncidentTimelineEvent,
)
from apps.organizations.models import Organization, OrganizationMembership
from apps.rbac.engine import has_permission, require_permission
from apps.rbac.models import AuthorizationAuditLog
from apps.rbac.resource_access import ResourceAccessPolicy
from apps.rbac.services import (
    _record_denied_if_active_member,
    _sanitize_audit_metadata,
    record_authorization_audit,
)
from apps.services.models import Environment, Service

# Explicit L5 bounds to prevent unbounded memory loading.
MAX_WINDOW_DAYS = 180
DEFAULT_WINDOW_DAYS = 30
MIN_WINDOW_DAYS = 1
MAX_ANALYZED_INCIDENTS = 200
MAX_ANALYZED_ACTIONS = 150
MAX_SUBSEQUENT_PER_ACTION = 10
DEFAULT_OBSERVATION_WINDOW_DAYS = 30
MIN_OBSERVATION_WINDOW_DAYS = 7
MAX_OBSERVATION_WINDOW_DAYS = 180
MIN_RELIABLE_SAMPLE_SIZE = 5
MIN_RELIABLE_WINDOW_DAYS = 14
DEFAULT_PAGE_LIMIT = 20
MAX_PAGE_LIMIT = 100

# Recurrence relationship taxonomy
CLASS_CONFIRMED = IncidentRecurrenceLink.Classification.CONFIRMED_RELATIONSHIP
CLASS_POTENTIAL = IncidentRecurrenceLink.Classification.POTENTIAL_MATCH
CLASS_UNCONFIRMED = IncidentRecurrenceLink.Classification.UNCONFIRMED
CLASS_INSUFFICIENT = IncidentRecurrenceLink.Classification.INSUFFICIENT_DATA

# Effectiveness taxonomy
EFF_REC_AFTER_VERIFIED = "recurrence_after_verification"
EFF_REC_AFTER_COMPLETED = "recurrence_after_completion"
EFF_NO_REC_AFTER_VERIFIED = "no_observed_recurrence_after_verification"
EFF_INSUFFICIENT_WINDOW = "insufficient_observation_period"
EFF_UNKNOWN = "effectiveness_unknown"

METRIC_DEFINITIONS: dict[str, str] = {
    "total_incidents": "Count of RBAC-visible incidents detected within the selected time window (bounded sample).",
    "confirmed_recurring_count": "Incidents in the window having at least one operator-confirmed prior recurrence relationship.",
    "potential_recurring_count": "Incidents in the window having at least one structured candidate match without operator confirmation.",
    "recurrence_rate_pct": "Percentage of total_incidents with confirmed_recurring_count. Returns null when total_incidents is 0.",
    "potential_recurrence_rate_pct": "Percentage of total_incidents with potential_recurring_count (kept strictly distinct from confirmed rate).",
    "avg_time_between_recurrences_seconds": "Mean positive elapsed seconds between linked recurring incident pairs. Null when no pairs exist.",
    "median_time_between_recurrences_seconds": "Median positive elapsed seconds between linked recurring incident pairs. Null when no pairs exist.",
    "action_effectiveness": "Chronological observation of subsequent related incidents relative to L4 completion/verification timestamps; never a causal proof.",
}


def _to_utc(dt: datetime) -> datetime:
    if timezone.is_naive(dt):
        return timezone.make_aware(dt, UTC)
    return dt.astimezone(UTC)


def _clamp_window_days(raw: int | None, default: int = DEFAULT_WINDOW_DAYS) -> int:
    if raw is None:
        return default
    return max(MIN_WINDOW_DAYS, min(int(raw), MAX_WINDOW_DAYS))


def _clamp_observation_days(raw: int | None) -> int:
    if raw is None:
        return DEFAULT_OBSERVATION_WINDOW_DAYS
    return max(MIN_OBSERVATION_WINDOW_DAYS, min(int(raw), MAX_OBSERVATION_WINDOW_DAYS))


def _clamp_limit(raw: int | None) -> int:
    if raw is None:
        return DEFAULT_PAGE_LIMIT
    return max(1, min(int(raw), MAX_PAGE_LIMIT))


def _can_view_incident(
    *,
    actor: User,
    organization: Organization,
    incident: Incident,
    perm_cache: dict[tuple[Any, Any], bool],
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> bool:
    key = (incident.service_id, incident.environment_id)
    allowed = perm_cache.get(key)
    if allowed is None:
        allowed = has_permission(
            actor,
            "incident.view",
            organization,
            resource=incident.service,
            environment=incident.environment,
            resource_access_policy=resource_access_policy,
        )
        perm_cache[key] = allowed
    return allowed


def _load_structured_signals(
    *,
    organization: Organization,
    incident_ids: list[uuid.UUID],
) -> dict[str, Any]:
    """Batch-load structured correlation signals in bounded queries (zero N+1)."""
    if not incident_ids:
        return {
            "evidence_refs": {},
            "correlation_ids": {},
            "affected_services": {},
            "rca_top_service": {},
            "manual_links": {},
        }

    evidence_refs: dict[uuid.UUID, set[tuple[str, str]]] = defaultdict(set)
    correlation_ids: dict[uuid.UUID, set[str]] = defaultdict(set)
    for ev in (
        IncidentEvidenceItem.objects.filter(
            organization=organization,
            incident_id__in=incident_ids,
            removed_at__isnull=True,
        )
        .only("incident_id", "source_type", "source_identifier", "snapshot_summary")
    ):
        evidence_refs[ev.incident_id].add((ev.source_type, ev.source_identifier))
        snap = ev.snapshot_summary if isinstance(ev.snapshot_summary, dict) else {}
        for k in ("trace_id", "request_id", "correlation_id"):
            val = str(snap.get(k) or "").strip()
            if val:
                correlation_ids[ev.incident_id].add(f"{k}:{val}")

    affected_services: dict[uuid.UUID, set[uuid.UUID]] = defaultdict(set)
    for row in (
        IncidentAffectedService.objects.filter(
            organization=organization,
            incident_id__in=incident_ids,
        ).values_list("incident_id", "service_id")
    ):
        affected_services[row[0]].add(row[1])

    rca_top_service: dict[uuid.UUID, uuid.UUID] = {}
    for row in (
        IncidentRootCauseAssessment.objects.filter(
            organization=organization,
            incident_id__in=incident_ids,
            is_latest=True,
            top_candidate_service_id__isnull=False,
        ).values_list("incident_id", "top_candidate_service_id")
    ):
        rca_top_service[row[0]] = row[1]

    manual_links: dict[tuple[uuid.UUID, uuid.UUID], IncidentRecurrenceLink] = {}
    for link in (
        IncidentRecurrenceLink.objects.select_related("decided_by")
        .filter(
            organization=organization,
        )
        .filter(Q(incident_id__in=incident_ids) | Q(related_incident_id__in=incident_ids))
    ):
        manual_links[(link.incident_id, link.related_incident_id)] = link

    return {
        "evidence_refs": evidence_refs,
        "correlation_ids": correlation_ids,
        "affected_services": affected_services,
        "rca_top_service": rca_top_service,
        "manual_links": manual_links,
    }


def evaluate_recurrence_pair(
    *,
    prior: Incident,
    focal: Incident,
    signals: dict[str, Any],
) -> dict[str, Any]:
    """Deterministically classify recurrence between (prior, focal) incidents.

    Strictly avoids title similarity as sufficient evidence and never promotes
    a candidate to CONFIRMED_RELATIONSHIP without an explicit operator link.
    """
    manual: IncidentRecurrenceLink | None = signals["manual_links"].get((focal.id, prior.id))
    prior_ts = _to_utc(prior.first_detected_at)
    focal_ts = _to_utc(focal.first_detected_at)
    delta_seconds = max(0, int((focal_ts - prior_ts).total_seconds()))

    supporting_signals: list[str] = []
    reasons: list[str] = []
    missing_info: list[str] = []

    same_service = prior.service_id == focal.service_id
    if same_service:
        supporting_signals.append("same_service")
        reasons.append("Both incidents affected the same primary service.")

    if prior.environment_id and focal.environment_id:
        same_env = prior.environment_id == focal.environment_id
        if same_env:
            supporting_signals.append("same_environment")
            reasons.append("Both incidents occurred in the same environment.")
    else:
        same_env = False
        missing_info.append("environment_unspecified")

    same_module = prior.monitoring_module == focal.monitoring_module
    if same_module:
        supporting_signals.append("same_monitoring_module")
    same_severity = prior.severity == focal.severity
    if same_severity:
        supporting_signals.append("same_severity")

    same_rule = bool(
        prior.source_rule_id and focal.source_rule_id and prior.source_rule_id == focal.source_rule_id
    )
    if same_rule:
        supporting_signals.append("same_source_rule")
        reasons.append("Both incidents were triggered by the same alert rule.")
    elif not prior.source_rule_id or not focal.source_rule_id:
        missing_info.append("source_rule_missing")

    shared_corr_key = bool(
        prior.correlation_key and focal.correlation_key and prior.correlation_key == focal.correlation_key
    )
    if shared_corr_key:
        supporting_signals.append("shared_correlation_key")
        reasons.append("Both incidents share the exact same correlation key.")
    elif not prior.correlation_key or not focal.correlation_key:
        missing_info.append("correlation_key_missing")

    prior_ev = signals["evidence_refs"].get(prior.id, set())
    focal_ev = signals["evidence_refs"].get(focal.id, set())
    shared_ev_count = len(prior_ev & focal_ev)
    if shared_ev_count > 0:
        supporting_signals.append("shared_confirmed_evidence")
        reasons.append(f"Share {shared_ev_count} confirmed evidence reference(s).")
    if not prior_ev or not focal_ev:
        missing_info.append("confirmed_evidence_missing")

    prior_corr = signals["correlation_ids"].get(prior.id, set())
    focal_corr = signals["correlation_ids"].get(focal.id, set())
    shared_trace_count = len(prior_corr & focal_corr)
    if shared_trace_count > 0:
        supporting_signals.append("shared_trace_or_request_id")
        reasons.append(f"Share {shared_trace_count} trace/request correlation identifier(s).")

    prior_rca = signals["rca_top_service"].get(prior.id)
    focal_rca = signals["rca_top_service"].get(focal.id)
    same_rca = bool(prior_rca and focal_rca and prior_rca == focal_rca)
    if same_rca:
        supporting_signals.append("shared_rca_top_service")
        reasons.append("Both incidents share the same top root-cause candidate service.")
    elif not prior_rca or not focal_rca:
        missing_info.append("rca_assessment_missing")

    prior_aff = signals["affected_services"].get(prior.id, set()) | {prior.service_id}
    focal_aff = signals["affected_services"].get(focal.id, set()) | {focal.service_id}
    shared_service_overlap = len(prior_aff & focal_aff) > 0
    if not same_service and shared_service_overlap:
        supporting_signals.append("shared_affected_service")
        reasons.append("Incidents share an overlapping affected service.")

    has_strong_signal = any(
        sig in supporting_signals
        for sig in (
            "same_source_rule",
            "shared_correlation_key",
            "shared_confirmed_evidence",
            "shared_trace_or_request_id",
            "shared_rca_top_service",
        )
    )
    has_any_structured_context = bool(
        prior_ev
        or focal_ev
        or prior.source_rule_id
        or focal.source_rule_id
        or prior.correlation_key
        or focal.correlation_key
        or prior_rca
        or focal_rca
    )

    if manual is not None:
        classification = manual.classification
        is_human_confirmed = True
        decided_by_email = manual.decided_by.email if manual.decided_by_id else None
        decided_at = manual.decided_at.isoformat() if manual.decided_at else None
        operator_rationale = manual.rationale
        confidence_quality = "high" if classification == CLASS_CONFIRMED else "medium"
        if manual.rationale:
            reasons.insert(0, f"Operator decision: {manual.rationale}")
    else:
        is_human_confirmed = False
        decided_by_email = None
        decided_at = None
        operator_rationale = ""
        if not has_any_structured_context:
            classification = CLASS_INSUFFICIENT
            confidence_quality = "insufficient"
            if not reasons:
                reasons.append("Insufficient structured evidence (no alert rule, evidence, correlation key, or RCA).")
        elif (same_service or shared_service_overlap) and has_strong_signal:
            classification = CLASS_POTENTIAL
            confidence_quality = "high" if (same_service and shared_ev_count > 0) or shared_corr_key else "medium"
        elif same_service and same_env and same_module and same_severity:
            classification = CLASS_POTENTIAL
            confidence_quality = "low"
            reasons.append("Same service, environment, module, and severity — requires operator review.")
        else:
            classification = CLASS_UNCONFIRMED
            confidence_quality = "low"
            if not reasons:
                reasons.append("Only weak structural overlap detected; not classified as recurrence.")

    return {
        "classification": classification,
        "is_human_confirmed": is_human_confirmed,
        "confidence_quality": confidence_quality,
        "reasons": reasons,
        "supporting_signals": supporting_signals,
        "missing_information": sorted(set(missing_info)),
        "shared_evidence_count": shared_ev_count,
        "shared_trace_or_request_count": shared_trace_count,
        "time_delta_seconds": delta_seconds,
        "decided_by_email": decided_by_email,
        "decided_at": decided_at,
        "operator_rationale": operator_rationale,
    }


def _safe_slo_context(
    *,
    organization: Organization,
    actor: User,
    service_id: uuid.UUID | None = None,
    environment_id: uuid.UUID | None = None,
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> dict[str, Any]:
    """Reuse existing apps.slos intelligence without duplicating SLO math or leaking access."""
    try:
        from apps.slos.services import get_slo_intelligence_overview

        report = get_slo_intelligence_overview(
            organization=organization,
            actor=actor,
            service_id=service_id,
            environment_id=environment_id,
            resource_access_policy=resource_access_policy,
        )
        return {
            "available": True,
            "summary": report.get("summary", {}) if isinstance(report, dict) else {},
            "note": (
                "SLO compliance is shown alongside recurrence as contextual health data; "
                "SLO breaches do not automatically imply recurring incidents."
            ),
        }
    except (PermissionDenied, Http404, ValidationError):
        return {
            "available": False,
            "summary": None,
            "note": "SLO context unavailable for your current permissions or scope.",
        }
    except Exception:
        return {
            "available": False,
            "summary": None,
            "note": "SLO context could not be retrieved right now.",
        }


def _load_bounded_visible_incidents(
    *,
    organization: Organization,
    actor: User,
    window_start: datetime,
    window_end: datetime,
    service_id: uuid.UUID | None = None,
    environment_id: uuid.UUID | None = None,
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> tuple[list[Incident], bool]:
    qs = (
        Incident.objects.select_related("service", "environment", "source_rule")
        .filter(
            organization=organization,
            first_detected_at__gte=window_start,
            first_detected_at__lte=window_end,
        )
        .order_by("first_detected_at", "id")
    )
    if service_id is not None:
        qs = qs.filter(service_id=service_id)
    if environment_id is not None:
        qs = qs.filter(environment_id=environment_id)

    fetched = list(qs[: MAX_ANALYZED_INCIDENTS + 1])
    truncated = len(fetched) > MAX_ANALYZED_INCIDENTS
    if truncated:
        fetched = fetched[:MAX_ANALYZED_INCIDENTS]

    perm_cache: dict[tuple[Any, Any], bool] = {}
    visible = [
        inc
        for inc in fetched
        if _can_view_incident(
            actor=actor,
            organization=organization,
            incident=inc,
            perm_cache=perm_cache,
            resource_access_policy=resource_access_policy,
        )
    ]
    return visible, truncated


def _evaluate_pairs_for_incidents(
    *,
    incidents: list[Incident],
    signals: dict[str, Any],
) -> tuple[dict[uuid.UUID, list[dict[str, Any]]], dict[uuid.UUID, list[dict[str, Any]]]]:
    """Build prior and subsequent recurrence maps grouped by incident service/overlap."""
    prior_map: dict[uuid.UUID, list[dict[str, Any]]] = defaultdict(list)
    subsequent_map: dict[uuid.UUID, list[dict[str, Any]]] = defaultdict(list)

    by_service: dict[uuid.UUID, list[Incident]] = defaultdict(list)
    for inc in incidents:
        by_service[inc.service_id].append(inc)
        for aff_svc_id in signals["affected_services"].get(inc.id, set()):
            if aff_svc_id != inc.service_id:
                by_service[aff_svc_id].append(inc)

    evaluated_pairs: set[tuple[uuid.UUID, uuid.UUID]] = set()
    for group in by_service.values():
        ordered = sorted(group, key=lambda x: (_to_utc(x.first_detected_at), str(x.id)))
        for idx in range(len(ordered)):
            focal = ordered[idx]
            for j in range(max(0, idx - 15), idx):
                prior = ordered[j]
                if prior.id == focal.id:
                    continue
                pair_key = (prior.id, focal.id)
                if pair_key in evaluated_pairs:
                    continue
                evaluated_pairs.add(pair_key)
                ev = evaluate_recurrence_pair(prior=prior, focal=focal, signals=signals)
                if ev["classification"] in (CLASS_CONFIRMED, CLASS_POTENTIAL, CLASS_INSUFFICIENT):
                    prior_map[focal.id].append({"incident": prior, "evaluation": ev})
                    subsequent_map[prior.id].append({"incident": focal, "evaluation": ev})

    return prior_map, subsequent_map


def _assess_action_item_effectiveness(
    *,
    item: IncidentActionItem,
    subsequent_matches: list[dict[str, Any]],
    observation_window_days: int,
    now: datetime,
) -> dict[str, Any]:
    """Produce an evidence-based, non-causal effectiveness observation for one L4 action item."""
    obs_delta = timedelta(days=observation_window_days)
    completed_at = _to_utc(item.completed_at) if item.completed_at else None
    verified_at = _to_utc(item.verified_at) if item.verified_at else None
    is_completed = item.status == IncidentActionItem.Status.COMPLETED and completed_at is not None
    is_verified = is_completed and item.verification_status == IncidentActionItem.VerificationStatus.VERIFIED and verified_at is not None

    limitations: list[str] = [
        "Chronological recurrence is an observation, not automatic proof that the action failed or succeeded.",
    ]
    supporting_evidence: list[str] = []

    if not is_completed:
        supporting_evidence.append(f"Action item is currently '{item.status}' and has not been completed.")
        return {
            "action_item_id": str(item.id),
            "title": item.title,
            "status": item.status,
            "priority": item.priority,
            "category": item.category,
            "verification_status": item.verification_status,
            "assignee_email": item.assignee.email if item.assignee_id else None,
            "incident_id": str(item.incident_id),
            "incident_title": item.incident.title,
            "service_id": str(item.incident.service_id),
            "service_name": item.incident.service.name,
            "completed_at": completed_at.isoformat() if completed_at else None,
            "verified_at": verified_at.isoformat() if verified_at else None,
            "observation_window_days": observation_window_days,
            "observation_end_at": None,
            "observation_elapsed": False,
            "effectiveness_status": EFF_UNKNOWN,
            "is_human_confirmed_conclusion": False,
            "confidence_quality": "insufficient",
            "subsequent_related_incidents": [],
            "supporting_evidence": supporting_evidence,
            "limitations": limitations + ["Action item is incomplete or cancelled."],
        }

    anchor_at = verified_at if is_verified and verified_at else completed_at
    assert anchor_at is not None
    obs_end_at = anchor_at + obs_delta
    obs_elapsed = now >= obs_end_at

    relevant_subsequent: list[dict[str, Any]] = []
    confirmed_count = 0
    potential_count = 0
    for entry in subsequent_matches:
        sub_inc: Incident = entry["incident"]
        ev: dict[str, Any] = entry["evaluation"]
        if ev["classification"] not in (CLASS_CONFIRMED, CLASS_POTENTIAL):
            continue
        sub_ts = _to_utc(sub_inc.first_detected_at)
        if sub_ts > anchor_at and sub_ts <= obs_end_at:
            if ev["classification"] == CLASS_CONFIRMED:
                confirmed_count += 1
            else:
                potential_count += 1
            relevant_subsequent.append(
                {
                    "incident_id": str(sub_inc.id),
                    "title": sub_inc.title,
                    "service_name": sub_inc.service.name,
                    "severity": sub_inc.severity,
                    "status": sub_inc.status,
                    "first_detected_at": sub_ts.isoformat(),
                    "classification": ev["classification"],
                    "is_human_confirmed": ev["is_human_confirmed"],
                    "seconds_after_anchor": int((sub_ts - anchor_at).total_seconds()),
                }
            )

    relevant_subsequent.sort(key=lambda r: r["first_detected_at"])
    relevant_subsequent = relevant_subsequent[:MAX_SUBSEQUENT_PER_ACTION]

    if relevant_subsequent:
        if is_verified:
            eff_status = EFF_REC_AFTER_VERIFIED
            supporting_evidence.append(
                f"Observed {len(relevant_subsequent)} subsequent related incident(s) "
                f"({confirmed_count} confirmed, {potential_count} potential) after independent verification."
            )
        else:
            eff_status = EFF_REC_AFTER_COMPLETED
            supporting_evidence.append(
                f"Observed {len(relevant_subsequent)} subsequent related incident(s) "
                f"({confirmed_count} confirmed, {potential_count} potential) after completion."
            )
            limitations.append("Action item has not been independently verified.")
        if confirmed_count == 0:
            confidence_quality = "low"
            limitations.append("All subsequent matches are candidate-level (not operator-confirmed).")
        else:
            confidence_quality = "medium"
    elif not obs_elapsed:
        eff_status = EFF_INSUFFICIENT_WINDOW
        supporting_evidence.append(
            f"No recurrence observed so far within the {observation_window_days}-day window "
            f"(window ends {obs_end_at.date().isoformat()})."
        )
        limitations.append("Observation window has not fully elapsed.")
        confidence_quality = "insufficient"
    elif is_verified:
        eff_status = EFF_NO_REC_AFTER_VERIFIED
        supporting_evidence.append(
            f"No confirmed or potential recurrence observed during the full {observation_window_days}-day window after verification."
        )
        limitations.append("Absence of observed recurrence does not prove exclusive causation.")
        confidence_quality = "medium"
    else:
        eff_status = EFF_UNKNOWN
        supporting_evidence.append(
            f"Action completed without independent verification; no recurrence observed during {observation_window_days}-day window."
        )
        limitations.append("Independent verification has not been completed.")
        confidence_quality = "low"

    return {
        "action_item_id": str(item.id),
        "title": item.title,
        "status": item.status,
        "priority": item.priority,
        "category": item.category,
        "verification_status": item.verification_status,
        "assignee_email": item.assignee.email if item.assignee_id else None,
        "incident_id": str(item.incident_id),
        "incident_title": item.incident.title,
        "service_id": str(item.incident.service_id),
        "service_name": item.incident.service.name,
        "completed_at": completed_at.isoformat() if completed_at else None,
        "verified_at": verified_at.isoformat() if verified_at else None,
        "observation_window_days": observation_window_days,
        "observation_end_at": obs_end_at.isoformat(),
        "observation_elapsed": obs_elapsed,
        "effectiveness_status": eff_status,
        "is_human_confirmed_conclusion": False,
        "confidence_quality": confidence_quality,
        "subsequent_related_incidents": relevant_subsequent,
        "supporting_evidence": supporting_evidence,
        "limitations": limitations,
    }


def get_incident_recurrence_detail(
    *,
    organization: Organization,
    actor: User,
    incident_id: uuid.UUID,
    observation_window_days: int | None = None,
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> dict[str, Any]:
    """Return full L5 recurrence history & action-item effectiveness for a single incident."""
    focal = (
        Incident.objects.select_related("service", "environment", "source_rule")
        .filter(organization=organization, pk=incident_id)
        .first()
    )
    if focal is None:
        raise Http404("Incident not found.")
    require_permission(
        actor,
        "incident.view",
        organization,
        resource=focal.service,
        environment=focal.environment,
        resource_access_policy=resource_access_policy,
    )

    now = timezone.now()
    obs_days = _clamp_observation_days(observation_window_days)

    # Bounded same-service + explicitly linked peer incidents in the same org.
    manual_peer_ids = set(
        IncidentRecurrenceLink.objects.filter(organization=organization)
        .filter(Q(incident=focal) | Q(related_incident=focal))
        .values_list("incident_id", "related_incident_id")
        .distinct()
    )
    flat_peer_ids = {pid for pair in manual_peer_ids for pid in pair if pid != focal.id}

    candidate_qs = (
        Incident.objects.select_related("service", "environment", "source_rule")
        .filter(organization=organization)
        .exclude(pk=focal.id)
        .filter(
            Q(service_id=focal.service_id)
            | Q(pk__in=flat_peer_ids)
        )
        .order_by("-first_detected_at", "-id")
    )
    candidates = list(candidate_qs[:MAX_ANALYZED_INCIDENTS])
    perm_cache: dict[tuple[Any, Any], bool] = {}
    visible_peers = [
        inc
        for inc in candidates
        if _can_view_incident(
            actor=actor,
            organization=organization,
            incident=inc,
            perm_cache=perm_cache,
            resource_access_policy=resource_access_policy,
        )
    ]

    all_ids = [focal.id] + [p.id for p in visible_peers]
    signals = _load_structured_signals(organization=organization, incident_ids=all_ids)

    focal_ts = _to_utc(focal.first_detected_at)
    prior_matches: list[dict[str, Any]] = []
    subsequent_matches: list[dict[str, Any]] = []
    all_related_timestamps: list[datetime] = [focal_ts]
    positive_deltas: list[int] = []

    for peer in visible_peers:
        peer_ts = _to_utc(peer.first_detected_at)
        if peer_ts <= focal_ts:
            ev = evaluate_recurrence_pair(prior=peer, focal=focal, signals=signals)
            target_list = prior_matches
        else:
            ev = evaluate_recurrence_pair(prior=focal, focal=peer, signals=signals)
            target_list = subsequent_matches

        if ev["classification"] in (CLASS_CONFIRMED, CLASS_POTENTIAL):
            all_related_timestamps.append(peer_ts)
            if ev["time_delta_seconds"] > 0:
                positive_deltas.append(ev["time_delta_seconds"])

        target_list.append(
            {
                "incident_id": str(peer.id),
                "title": peer.title,
                "status": peer.status,
                "severity": peer.severity,
                "priority": peer.priority,
                "service_id": str(peer.service_id),
                "service_name": peer.service.name,
                "environment_id": str(peer.environment_id) if peer.environment_id else None,
                "environment_name": peer.environment.name if peer.environment_id else None,
                "first_detected_at": peer_ts.isoformat(),
                "investigation_url": f"/org/{organization.slug}/incidents/{peer.id}?tab=evidence",
                "action_items_url": f"/org/{organization.slug}/incidents/{peer.id}?tab=action_items",
                **ev,
            }
        )

    prior_matches.sort(key=lambda r: r["first_detected_at"], reverse=True)
    subsequent_matches.sort(key=lambda r: r["first_detected_at"])

    # Assess L4 Action Items on this focal incident against subsequent matches.
    action_items = list(
        IncidentActionItem.objects.select_related(
            "incident",
            "incident__service",
            "assignee",
        )
        .filter(organization=organization, incident=focal)
        .order_by("-created_at")[:50]
    )
    sub_pair_entries = []
    for peer in visible_peers:
        if _to_utc(peer.first_detected_at) > focal_ts:
            ev = evaluate_recurrence_pair(prior=focal, focal=peer, signals=signals)
            sub_pair_entries.append({"incident": peer, "evaluation": ev})

    action_assessments = [
        _assess_action_item_effectiveness(
            item=item,
            subsequent_matches=sub_pair_entries,
            observation_window_days=obs_days,
            now=now,
        )
        for item in action_items
    ]

    confirmed_rel_count = sum(
        1 for m in prior_matches + subsequent_matches if m["classification"] == CLASS_CONFIRMED
    )
    potential_rel_count = sum(
        1 for m in prior_matches + subsequent_matches if m["classification"] == CLASS_POTENTIAL
    )
    all_related_timestamps.sort()

    return {
        "incident_id": str(focal.id),
        "incident_title": focal.title,
        "service_id": str(focal.service_id),
        "service_name": focal.service.name,
        "environment_id": str(focal.environment_id) if focal.environment_id else None,
        "observation_window_days": obs_days,
        "summary": {
            "total_occurrences_including_focal": 1 + confirmed_rel_count + potential_rel_count,
            "confirmed_related_count": confirmed_rel_count,
            "potential_match_count": potential_rel_count,
            "first_occurrence_at": all_related_timestamps[0].isoformat(),
            "latest_occurrence_at": all_related_timestamps[-1].isoformat(),
            "avg_time_between_seconds": (
                round(statistics.mean(positive_deltas)) if positive_deltas else None
            ),
            "median_time_between_seconds": (
                round(statistics.median(positive_deltas)) if positive_deltas else None
            ),
        },
        "prior_incidents": prior_matches,
        "subsequent_incidents": subsequent_matches,
        "action_effectiveness": action_assessments,
        "can_decide": has_permission(
            actor,
            "incident.update",
            organization,
            resource=focal.service,
            environment=focal.environment,
            require_operational=True,
            resource_access_policy=resource_access_policy,
        ),
    }


def record_recurrence_decision(
    *,
    organization: Organization,
    actor: User,
    incident_id: uuid.UUID,
    related_incident_id: uuid.UUID,
    classification: str,
    rationale: str = "",
    correlation_id: str = "",
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> dict[str, Any]:
    """Persist an explicit human-reviewed recurrence decision (never auto-mutates incident status)."""
    if incident_id == related_incident_id:
        raise ValidationError(
            {"related_incident_id": ["An incident cannot be linked as a recurrence of itself."]},
            code="self_recurrence_invalid",
        )
    cleaned_class = (classification or "").strip().lower()
    if cleaned_class not in (CLASS_CONFIRMED, CLASS_UNCONFIRMED, CLASS_INSUFFICIENT):
        raise ValidationError(
            {
                "classification": [
                    "Operator decision classification must be confirmed_relationship, unconfirmed, or insufficient_data."
                ]
            }
        )
    cleaned_rationale = (rationale or "").strip()[:500]
    if len(cleaned_rationale) < 3:
        raise ValidationError(
            {"rationale": ["A brief rationale (at least 3 characters) is required."]},
            code="rationale_required",
        )

    with transaction.atomic():
        locked_org = Organization.objects.select_for_update(no_key=True).get(pk=organization.pk)
        focal = (
            Incident.objects.select_related("service", "environment")
            .filter(organization=locked_org, pk=incident_id)
            .first()
        )
        related = (
            Incident.objects.select_related("service", "environment")
            .filter(organization=locked_org, pk=related_incident_id)
            .first()
        )
        if focal is None or related is None:
            raise Http404("Incident not found.")

        actor_membership = require_permission(
            actor,
            "incident.update",
            locked_org,
            resource=focal.service,
            environment=focal.environment,
            require_operational=True,
            resource_access_policy=resource_access_policy,
        )
        if not has_permission(
            actor,
            "incident.view",
            locked_org,
            resource=related.service,
            environment=related.environment,
            resource_access_policy=resource_access_policy,
        ):
            exc = PermissionDenied(
                "You do not have access to the related incident.",
                code="related_incident_access_denied",
            )
            _record_denied_if_active_member(
                actor=actor,
                organization=locked_org,
                action="incident.recurrence.decide",
                target_type="incident",
                target_id=related.id,
                exc=exc,
                correlation_id=correlation_id,
                extra_metadata={
                    "permission_code": "incident.view",
                    "service_id": str(related.service_id),
                    "environment_id": str(related.environment_id) if related.environment_id else None,
                },
            )
            raise exc

        signals = _load_structured_signals(
            organization=locked_org,
            incident_ids=[focal.id, related.id],
        )
        prior, later = (
            (related, focal)
            if _to_utc(related.first_detected_at) <= _to_utc(focal.first_detected_at)
            else (focal, related)
        )
        eval_snapshot = evaluate_recurrence_pair(prior=prior, focal=later, signals=signals)
        origin = (
            IncidentRecurrenceLink.Origin.OPERATOR_CONFIRMED
            if cleaned_class == CLASS_CONFIRMED
            else IncidentRecurrenceLink.Origin.OPERATOR_REJECTED
        )
        now = timezone.now()
        link, created = IncidentRecurrenceLink.objects.update_or_create(
            incident=focal,
            related_incident=related,
            defaults={
                "organization": locked_org,
                "classification": cleaned_class,
                "origin": origin,
                "rationale": cleaned_rationale,
                "evidence_summary": _sanitize_audit_metadata(
                    {
                        "supporting_signals": eval_snapshot["supporting_signals"],
                        "shared_evidence_count": eval_snapshot["shared_evidence_count"],
                        "time_delta_seconds": eval_snapshot["time_delta_seconds"],
                    }
                ),
                "decided_by": actor,
                "decided_by_membership": actor_membership,
                "decided_at": now,
            },
        )

        # Reuse existing CORRELATION_UPDATED timeline event type without altering schema check constraints.
        IncidentTimelineEvent.objects.create(
            organization=locked_org,
            incident=focal,
            actor=actor,
            actor_membership=actor_membership,
            event_type=IncidentTimelineEvent.EventType.CORRELATION_UPDATED,
            summary=f"Recurrence review ({cleaned_class}) with incident '{related.title[:80]}'"[:500],
            metadata=_sanitize_audit_metadata(
                {
                    "l5_kind": "recurrence_decision",
                    "recurrence_link_id": str(link.id),
                    "related_incident_id": str(related.id),
                    "classification": cleaned_class,
                    "origin": origin,
                    "rationale": cleaned_rationale[:200],
                }
            ),
            occurred_at=now,
        )
        record_authorization_audit(
            organization=locked_org,
            actor=actor,
            action="incident.recurrence.decide",
            target_type="incident_recurrence_link",
            target_id=link.id,
            outcome=AuthorizationAuditLog.Outcome.SUCCESS,
            correlation_id=correlation_id,
            metadata={
                "permission_code": "incident.update",
                "service_id": str(focal.service_id),
                "environment_id": str(focal.environment_id) if focal.environment_id else None,
                "incident_id": str(focal.id),
                "related_incident_id": str(related.id),
                "classification": cleaned_class,
                "created": created,
            },
        )
        return {
            "id": str(link.id),
            "incident_id": str(focal.id),
            "related_incident_id": str(related.id),
            "classification": link.classification,
            "origin": link.origin,
            "rationale": link.rationale,
            "decided_by_email": actor.email,
            "decided_at": link.decided_at.isoformat(),
            "created": created,
        }


def get_org_reliability_overview(
    *,
    organization: Organization,
    actor: User,
    window_days: int | None = None,
    observation_window_days: int | None = None,
    service_id: uuid.UUID | None = None,
    environment_id: uuid.UUID | None = None,
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> dict[str, Any]:
    """Compute bounded, RBAC-scoped L5 reliability analytics with explicit sample limits."""
    membership = OrganizationMembership.objects.filter(
        organization=organization,
        user=actor,
        status=OrganizationMembership.Status.ACTIVE,
    ).first()
    if membership is None:
        raise Http404("Organization not found.")

    if service_id is not None:
        if not Service.objects.filter(organization=organization, pk=service_id).exists():
            raise Http404("Service not found.")
    if environment_id is not None:
        env = Environment.objects.select_related("service").filter(
            pk=environment_id, service__organization=organization
        ).first()
        if env is None:
            raise Http404("Environment not found.")
        if service_id is not None and env.service_id != service_id:
            raise ValidationError({"environment_id": ["Environment does not belong to the specified service."]})

    now = timezone.now()
    w_days = _clamp_window_days(window_days)
    obs_days = _clamp_observation_days(observation_window_days)
    window_start = now - timedelta(days=w_days)

    incidents, truncated = _load_bounded_visible_incidents(
        organization=organization,
        actor=actor,
        window_start=window_start,
        window_end=now,
        service_id=service_id,
        environment_id=environment_id,
        resource_access_policy=resource_access_policy,
    )
    inc_ids = [inc.id for inc in incidents]
    signals = _load_structured_signals(organization=organization, incident_ids=inc_ids)
    prior_map, subsequent_map = _evaluate_pairs_for_incidents(incidents=incidents, signals=signals)

    confirmed_recurring_ids: set[uuid.UUID] = set()
    potential_recurring_ids: set[uuid.UUID] = set()
    positive_deltas: list[int] = []
    service_stats: dict[uuid.UUID, dict[str, Any]] = {}
    category_counter: Counter[tuple[str, str]] = Counter()
    category_rec_counter: Counter[tuple[str, str]] = Counter()

    for inc in incidents:
        priors = prior_map.get(inc.id, [])
        has_confirmed = any(p["evaluation"]["classification"] == CLASS_CONFIRMED for p in priors)
        has_potential = any(p["evaluation"]["classification"] == CLASS_POTENTIAL for p in priors)
        if has_confirmed:
            confirmed_recurring_ids.add(inc.id)
        elif has_potential:
            potential_recurring_ids.add(inc.id)

        for p in priors:
            ev = p["evaluation"]
            if ev["classification"] in (CLASS_CONFIRMED, CLASS_POTENTIAL) and ev["time_delta_seconds"] > 0:
                positive_deltas.append(ev["time_delta_seconds"])

        st = service_stats.setdefault(
            inc.service_id,
            {
                "service_id": str(inc.service_id),
                "service_name": inc.service.name,
                "incident_count": 0,
                "confirmed_recurring_count": 0,
                "potential_recurring_count": 0,
                "first_occurrence_at": _to_utc(inc.first_detected_at).isoformat(),
                "latest_occurrence_at": _to_utc(inc.first_detected_at).isoformat(),
            },
        )
        st["incident_count"] += 1
        if has_confirmed:
            st["confirmed_recurring_count"] += 1
        elif has_potential:
            st["potential_recurring_count"] += 1
        ts_iso = _to_utc(inc.first_detected_at).isoformat()
        if ts_iso < st["first_occurrence_at"]:
            st["first_occurrence_at"] = ts_iso
        if ts_iso > st["latest_occurrence_at"]:
            st["latest_occurrence_at"] = ts_iso

        cat_key = (inc.monitoring_module, inc.severity)
        category_counter[cat_key] += 1
        if has_confirmed or has_potential:
            category_rec_counter[cat_key] += 1

    # Assess bounded L4 action items on visible incidents
    action_qs = (
        IncidentActionItem.objects.select_related("incident", "incident__service", "assignee")
        .filter(organization=organization, incident_id__in=inc_ids)
        .order_by("-updated_at")[:MAX_ANALYZED_ACTIONS]
    )
    eff_counts: dict[str, int] = {
        EFF_REC_AFTER_VERIFIED: 0,
        EFF_REC_AFTER_COMPLETED: 0,
        EFF_NO_REC_AFTER_VERIFIED: 0,
        EFF_INSUFFICIENT_WINDOW: 0,
        EFF_UNKNOWN: 0,
    }
    completed_actions_count = 0
    verified_actions_count = 0
    for item in action_qs:
        if item.status == IncidentActionItem.Status.COMPLETED:
            completed_actions_count += 1
            if item.verification_status == IncidentActionItem.VerificationStatus.VERIFIED:
                verified_actions_count += 1
        assessment = _assess_action_item_effectiveness(
            item=item,
            subsequent_matches=subsequent_map.get(item.incident_id, []),
            observation_window_days=obs_days,
            now=now,
        )
        eff_counts[assessment["effectiveness_status"]] += 1

    total = len(incidents)
    confirmed_count = len(confirmed_recurring_ids)
    potential_count = len(potential_recurring_ids)
    is_reliable = (total >= MIN_RELIABLE_SAMPLE_SIZE) and (w_days >= MIN_RELIABLE_WINDOW_DAYS) and (not truncated)

    top_services = sorted(
        service_stats.values(),
        key=lambda s: (-(s["confirmed_recurring_count"] + s["potential_recurring_count"]), -s["incident_count"], s["service_name"]),
    )[:10]

    repeated_categories = [
        {
            "monitoring_module": mod,
            "severity": sev,
            "incident_count": cnt,
            "recurring_or_candidate_count": category_rec_counter[(mod, sev)],
        }
        for (mod, sev), cnt in category_counter.most_common(10)
    ]

    slo_context = _safe_slo_context(
        organization=organization,
        actor=actor,
        service_id=service_id,
        environment_id=environment_id,
        resource_access_policy=resource_access_policy,
    )

    return {
        "window_days": w_days,
        "observation_window_days": obs_days,
        "window_start": window_start.isoformat(),
        "window_end": now.isoformat(),
        "sample_size": total,
        "truncated": truncated,
        "max_analyzed_incidents": MAX_ANALYZED_INCIDENTS,
        "is_statistically_reliable": is_reliable,
        "reliability_warning": (
            None
            if is_reliable
            else (
                "Sample truncated at maximum bound; narrow the window or service filter."
                if truncated
                else f"Limited sample size ({total} incidents) or short window ({w_days} days); interpret percentages cautiously."
            )
        ),
        "metrics": {
            "total_incidents": total,
            "confirmed_recurring_count": confirmed_count,
            "potential_recurring_count": potential_count,
            "recurrence_rate_pct": round((confirmed_count / total) * 100.0, 1) if total > 0 else None,
            "potential_recurrence_rate_pct": round((potential_count / total) * 100.0, 1) if total > 0 else None,
            "avg_time_between_recurrences_seconds": (
                round(statistics.mean(positive_deltas)) if positive_deltas else None
            ),
            "median_time_between_recurrences_seconds": (
                round(statistics.median(positive_deltas)) if positive_deltas else None
            ),
            "completed_actions_count": completed_actions_count,
            "verified_actions_count": verified_actions_count,
            "actions_followed_by_recurrence": (
                eff_counts[EFF_REC_AFTER_VERIFIED] + eff_counts[EFF_REC_AFTER_COMPLETED]
            ),
            "verified_actions_no_observed_recurrence": eff_counts[EFF_NO_REC_AFTER_VERIFIED],
        },
        "action_effectiveness_summary": eff_counts,
        "most_frequently_affected_services": top_services,
        "repeated_categories": repeated_categories,
        "slo_context": slo_context,
        "metric_definitions": METRIC_DEFINITIONS,
    }


def list_action_effectiveness(
    *,
    organization: Organization,
    actor: User,
    window_days: int | None = None,
    observation_window_days: int | None = None,
    service_id: uuid.UUID | None = None,
    effectiveness_status: str | None = None,
    limit: int | None = None,
    offset: int = 0,
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> dict[str, Any]:
    """Return bounded, paginated effectiveness observations for authorized L4 Action Items."""
    membership = OrganizationMembership.objects.filter(
        organization=organization,
        user=actor,
        status=OrganizationMembership.Status.ACTIVE,
    ).first()
    if membership is None:
        raise Http404("Organization not found.")
    if service_id is not None:
        if not Service.objects.filter(organization=organization, pk=service_id).exists():
            raise Http404("Service not found.")

    now = timezone.now()
    w_days = _clamp_window_days(window_days)
    obs_days = _clamp_observation_days(observation_window_days)
    safe_limit = _clamp_limit(limit)
    safe_offset = max(0, int(offset or 0))
    window_start = now - timedelta(days=w_days)

    incidents, truncated = _load_bounded_visible_incidents(
        organization=organization,
        actor=actor,
        window_start=window_start,
        window_end=now,
        service_id=service_id,
        resource_access_policy=resource_access_policy,
    )
    inc_ids = [inc.id for inc in incidents]
    signals = _load_structured_signals(organization=organization, incident_ids=inc_ids)
    _, subsequent_map = _evaluate_pairs_for_incidents(incidents=incidents, signals=signals)

    action_items = list(
        IncidentActionItem.objects.select_related("incident", "incident__service", "assignee")
        .filter(organization=organization, incident_id__in=inc_ids)
        .order_by("-updated_at")[:MAX_ANALYZED_ACTIONS]
    )

    assessments = [
        _assess_action_item_effectiveness(
            item=item,
            subsequent_matches=subsequent_map.get(item.incident_id, []),
            observation_window_days=obs_days,
            now=now,
        )
        for item in action_items
    ]
    if effectiveness_status and effectiveness_status.strip():
        target = effectiveness_status.strip().lower()
        valid_eff = {
            EFF_REC_AFTER_VERIFIED,
            EFF_REC_AFTER_COMPLETED,
            EFF_NO_REC_AFTER_VERIFIED,
            EFF_INSUFFICIENT_WINDOW,
            EFF_UNKNOWN,
        }
        if target not in valid_eff:
            raise ValidationError({"effectiveness_status": [f"Unsupported effectiveness_status '{target}'."]})
        assessments = [a for a in assessments if a["effectiveness_status"] == target]

    total = len(assessments)
    page = assessments[safe_offset : safe_offset + safe_limit]
    return {
        "results": page,
        "count": total,
        "limit": safe_limit,
        "offset": safe_offset,
        "has_more": (safe_offset + safe_limit) < total,
        "window_days": w_days,
        "observation_window_days": obs_days,
        "truncated": truncated,
    }


def get_reliability_review(
    *,
    organization: Organization,
    actor: User,
    window_days: int | None = None,
    observation_window_days: int | None = None,
    service_id: uuid.UUID | None = None,
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> dict[str, Any]:
    """Synthesize an evidence-based Reliability Review answering the 7 operational questions."""
    overview = get_org_reliability_overview(
        organization=organization,
        actor=actor,
        window_days=window_days,
        observation_window_days=observation_window_days,
        service_id=service_id,
        resource_access_policy=resource_access_policy,
    )
    effectiveness = list_action_effectiveness(
        organization=organization,
        actor=actor,
        window_days=window_days,
        observation_window_days=observation_window_days,
        service_id=service_id,
        limit=50,
        offset=0,
        resource_access_policy=resource_access_policy,
    )

    now = timezone.now()
    w_days = _clamp_window_days(window_days)
    window_start = now - timedelta(days=w_days)
    incidents, _ = _load_bounded_visible_incidents(
        organization=organization,
        actor=actor,
        window_start=window_start,
        window_end=now,
        service_id=service_id,
        resource_access_policy=resource_access_policy,
    )
    signals = _load_structured_signals(organization=organization, incident_ids=[i.id for i in incidents])
    prior_map, _ = _evaluate_pairs_for_incidents(incidents=incidents, signals=signals)

    recurring_incidents: list[dict[str, Any]] = []
    sufficient_evidence_patterns: list[dict[str, Any]] = []
    needs_investigation: list[dict[str, Any]] = []

    for inc in incidents:
        priors = prior_map.get(inc.id, [])
        if not priors:
            continue
        best = max(
            priors,
            key=lambda p: (
                2 if p["evaluation"]["classification"] == CLASS_CONFIRMED else (1 if p["evaluation"]["classification"] == CLASS_POTENTIAL else 0),
                len(p["evaluation"]["supporting_signals"]),
            ),
        )
        ev = best["evaluation"]
        entry = {
            "incident_id": str(inc.id),
            "title": inc.title,
            "service_name": inc.service.name,
            "severity": inc.severity,
            "first_detected_at": _to_utc(inc.first_detected_at).isoformat(),
            "classification": ev["classification"],
            "is_human_confirmed": ev["is_human_confirmed"],
            "reasons": ev["reasons"],
            "missing_information": ev["missing_information"],
            "recurrence_url": f"/org/{organization.slug}/incidents/{inc.id}?tab=recurrence",
            "investigation_url": f"/org/{organization.slug}/incidents/{inc.id}?tab=evidence",
            "action_items_url": f"/org/{organization.slug}/incidents/{inc.id}?tab=action_items",
        }
        if ev["classification"] in (CLASS_CONFIRMED, CLASS_POTENTIAL):
            recurring_incidents.append(entry)
        if ev["classification"] == CLASS_CONFIRMED or (
            ev["classification"] == CLASS_POTENTIAL and ev["confidence_quality"] in ("high", "medium")
        ):
            sufficient_evidence_patterns.append(entry)
        if ev["classification"] in (CLASS_POTENTIAL, CLASS_INSUFFICIENT) and not ev["is_human_confirmed"]:
            needs_investigation.append(entry)

    eff_rows = effectiveness["results"]
    completed_actions = [a for a in eff_rows if a["status"] == "completed"]
    verified_actions = [a for a in eff_rows if a["verification_status"] == "verified"]
    recurred_after_action = [
        a
        for a in eff_rows
        if a["effectiveness_status"] in (EFF_REC_AFTER_VERIFIED, EFF_REC_AFTER_COMPLETED)
    ]

    return {
        "generated_at": now.isoformat(),
        "is_system_assessment": True,
        "overview": overview,
        "review_sections": {
            "recurring_incidents": recurring_incidents[:20],
            "repeated_services": overview["most_frequently_affected_services"][:10],
            "sufficient_evidence_patterns": sufficient_evidence_patterns[:15],
            "completed_actions": completed_actions[:20],
            "verified_actions": verified_actions[:20],
            "recurred_after_action": recurred_after_action[:20],
            "needs_investigation": needs_investigation[:20],
        },
        "disclaimer": (
            "System-generated observations are distinguished from operator-confirmed relationships. "
            "Chronological recurrence does not automatically establish causation."
        ),
    }
