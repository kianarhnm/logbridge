"""L7 Alert Intelligence services: transition history, explainable correlation,
deduplication decisions, noise analytics, controlled incident coordination,
and on-demand escalation evaluation.

Invariants:
- Original Alert records and their history are never deleted or discarded.
- Correlation never confirms relationships based solely on matching titles/descriptions.
- False positives are never auto-confirmed; explicit human confirmation + rationale required.
- Resolving an Alert never auto-resolves a linked Incident.
- Escalation/overdue calculations are strictly on-demand (no background scheduler,
  no fabricated external notification delivery).
- All read/write paths enforce organization isolation and RBAC per (service, environment).
"""

from __future__ import annotations

import statistics
import uuid
from collections import defaultdict
from datetime import UTC, datetime, timedelta
from typing import Any

from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import IntegrityError, transaction
from django.db.models import Count, F, prefetch_related_objects
from django.http import Http404
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied, ValidationError

from apps.accounts.models import User
from apps.alerts.advanced_services import ALERT_SEVERITY_RANK, max_alert_severity
from apps.alerts.models import (
    Alert,
    AlertDuplicateLink,
    AlertGroup,
    AlertGroupMembership,
    AlertRule,
    AlertRuleEvaluation,
    AlertStateTransition,
)
from apps.incidents.models import Incident, IncidentAlert, IncidentTimelineEvent
from apps.incidents.services import default_priority_for_severity
from apps.organizations.models import Organization, OrganizationMembership, Team
from apps.rbac.engine import has_permission, require_permission
from apps.rbac.resource_access import ResourceAccessPolicy
from apps.rbac.services import (
    _raise_drf_validation,
    _record_denied_if_active_member,
    record_authorization_audit,
)
from apps.telemetry.models import LogEvent

DEFAULT_ACK_SLA_MINUTES: dict[str, int] = {
    LogEvent.Severity.CRITICAL: 15,
    LogEvent.Severity.ERROR: 30,
    LogEvent.Severity.WARNING: 120,
    LogEvent.Severity.INFO: 240,
    LogEvent.Severity.DEBUG: 240,
}

CORRELATION_WINDOW_SECONDS = 86400  # 24 hours
MAX_CANDIDATE_ALERTS = 100
MAX_ANALYTICS_ALERTS = 500


# ---------------------------------------------------------------------------
# Immutable Transition Audit Recording
# ---------------------------------------------------------------------------


def record_alert_transition(
    *,
    organization: Organization,
    alert: Alert,
    action: str,
    from_status: str = "",
    to_status: str = "",
    actor: User | None = None,
    actor_membership: OrganizationMembership | None = None,
    reason: str = "",
    metadata: dict[str, Any] | None = None,
    occurred_at: datetime | None = None,
) -> AlertStateTransition:
    """Append an immutable AlertStateTransition audit entry."""
    transition = AlertStateTransition(
        organization=organization,
        alert=alert,
        from_status=(from_status or "")[:24],
        to_status=(to_status or alert.status)[:24],
        action=action,
        actor=actor,
        actor_membership=actor_membership,
        reason=(reason or "").strip()[:1000],
        metadata=metadata if isinstance(metadata, dict) else {},
        occurred_at=occurred_at or timezone.now(),
    )
    transition.save()
    return transition


# ---------------------------------------------------------------------------
# On-Demand Escalation & Overdue Computation (No Scheduler / No Fake Paging)
# ---------------------------------------------------------------------------


def compute_alert_escalation_state(
    alert: Alert,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Compute severity-based ack expectation and escalation-due state on demand."""
    ref_now = now or timezone.now()
    routing_cfg = (
        alert.rule.routing_config
        if getattr(alert, "rule_id", None) is not None and isinstance(alert.rule.routing_config, dict)
        else {}
    )
    configured_sla = routing_cfg.get("ack_sla_minutes")
    if isinstance(configured_sla, int) and not isinstance(configured_sla, bool) and 1 <= configured_sla <= 10080:
        ack_sla_minutes = configured_sla
    else:
        ack_sla_minutes = DEFAULT_ACK_SLA_MINUTES.get(alert.severity, 120)

    baseline = alert.reopened_at or alert.first_detected_at or alert.created_at
    if baseline is not None and baseline.tzinfo is None:
        baseline = baseline.replace(tzinfo=UTC)
    expected_ack_by = baseline + timedelta(minutes=ack_sla_minutes) if baseline is not None else None

    is_active_unacked = alert.status in {Alert.Status.OPEN, Alert.Status.REOPENED}
    is_ack_overdue = bool(
        is_active_unacked and expected_ack_by is not None and ref_now > expected_ack_by
    )
    overdue_minutes = (
        int((ref_now - expected_ack_by).total_seconds() // 60)
        if is_ack_overdue and expected_ack_by is not None
        else 0
    )

    max_level = int(routing_cfg.get("max_escalation_level", 5))
    if not (1 <= max_level <= 10):
        max_level = 5

    is_escalation_due = bool(is_ack_overdue and alert.escalation_level < max_level)
    if is_escalation_due:
        recommendation = (
            f"Ack SLA ({ack_sla_minutes}m) exceeded by {overdue_minutes}m; "
            f"escalate from L{alert.escalation_level} to L{alert.escalation_level + 1}."
        )
    elif is_active_unacked and alert.assigned_membership_id is None and alert.assigned_team_id is None:
        recommendation = "Assign an owning team or responder to this unacknowledged alert."
    elif is_ack_overdue and alert.escalation_level >= max_level:
        recommendation = f"Alert is at max escalation level L{max_level} and still unacknowledged; coordinate incident response."
    else:
        recommendation = "No immediate escalation action required."

    return {
        "ack_sla_minutes": ack_sla_minutes,
        "expected_ack_by": expected_ack_by.isoformat() if expected_ack_by else None,
        "is_ack_overdue": is_ack_overdue,
        "overdue_minutes": overdue_minutes,
        "is_escalation_due": is_escalation_due,
        "current_escalation_level": alert.escalation_level,
        "max_escalation_level": max_level,
        "recommendation": recommendation,
        "on_demand_calculated": True,
        "external_notification_delivered": False,
    }


# ---------------------------------------------------------------------------
# Explainable Structured Correlation & Duplicate Classification
# ---------------------------------------------------------------------------


def _extract_trace_tokens(alert: Alert) -> dict[str, str]:
    ev = getattr(alert, "last_log_event", None)
    if ev is None:
        return {}
    attrs = ev.attributes if isinstance(ev.attributes, dict) else {}
    res_attrs = ev.resource_attributes if isinstance(ev.resource_attributes, dict) else {}
    out: dict[str, str] = {}
    for key in ("trace_id", "request_id", "correlation_id"):
        val = attrs.get(key) or res_attrs.get(key)
        if isinstance(val, str) and val.strip():
            out[key] = val.strip()[:128]
    return out


def _extract_slo_id(alert: Alert) -> str | None:
    cfg = alert.rule.condition_config if isinstance(alert.rule.condition_config, dict) else {}
    raw = cfg.get("slo_id")
    if isinstance(raw, str) and raw.strip():
        return raw.strip()
    return None


def _shared_incident_ids(alert_a: Alert, alert_b: Alert) -> list[str]:
    ids_a = {str(lnk.incident_id) for lnk in alert_a.incident_links.all()}
    ids_b = {str(lnk.incident_id) for lnk in alert_b.incident_links.all()}
    return sorted(ids_a & ids_b)


def compute_alert_correlation_signals(
    alert_a: Alert,
    alert_b: Alert,
    *,
    window_seconds: int = CORRELATION_WINDOW_SECONDS,
) -> dict[str, Any]:
    """Compare two same-org alerts using strictly structured signals.

    NEVER confirms correlation based solely on title or description text similarity.
    """
    supporting: list[dict[str, Any]] = []
    missing: list[str] = []

    if alert_a.organization_id != alert_b.organization_id:
        return {
            "classification": AlertGroupMembership.RelationshipClassification.UNCONFIRMED,
            "supporting_signals": [],
            "missing_information": ["different_organization"],
            "explanation": "Alerts belong to different organizations and cannot be correlated.",
        }

    same_service = alert_a.service_id == alert_b.service_id
    same_env = (
        alert_a.environment_id is not None
        and alert_a.environment_id == alert_b.environment_id
    )
    same_rule = alert_a.rule_id == alert_b.rule_id
    same_module = alert_a.monitoring_module == alert_b.monitoring_module
    same_fingerprint = bool(alert_a.fingerprint and alert_a.fingerprint == alert_b.fingerprint)
    same_group_key = bool(alert_a.group_key and alert_a.group_key == alert_b.group_key)

    if same_service:
        supporting.append({"signal": "same_service", "value": str(alert_a.service_id)})
    if same_env:
        supporting.append({"signal": "same_environment", "value": str(alert_a.environment_id)})
    elif alert_a.environment_id is None or alert_b.environment_id is None:
        missing.append("environment_scope")
    if same_rule:
        supporting.append({"signal": "same_alert_rule", "value": str(alert_a.rule_id)})
    if same_module:
        supporting.append({"signal": "same_monitoring_module", "value": alert_a.monitoring_module})
    if same_fingerprint:
        supporting.append({"signal": "same_fingerprint", "value": alert_a.fingerprint[:16]})
    if same_group_key:
        supporting.append({"signal": "same_group_key", "value": alert_a.group_key})

    shared_incs = _shared_incident_ids(alert_a, alert_b)
    if shared_incs:
        supporting.append({"signal": "shared_incident", "value": shared_incs})

    slo_a = _extract_slo_id(alert_a)
    slo_b = _extract_slo_id(alert_b)
    if slo_a and slo_b and slo_a == slo_b:
        supporting.append({"signal": "same_slo_source", "value": slo_a})
    elif not slo_a or not slo_b:
        missing.append("slo_source_reference")

    traces_a = _extract_trace_tokens(alert_a)
    traces_b = _extract_trace_tokens(alert_b)
    shared_trace_keys = [k for k in ("trace_id", "request_id", "correlation_id") if k in traces_a and traces_a[k] == traces_b.get(k)]
    for tk in shared_trace_keys:
        supporting.append({"signal": f"shared_{tk}", "value": traces_a[tk]})
    if not traces_a or not traces_b:
        missing.append("trace_or_request_id")

    delta_seconds: float | None = None
    if alert_a.last_detected_at and alert_b.last_detected_at:
        delta_seconds = abs((alert_a.last_detected_at - alert_b.last_detected_at).total_seconds())
        if delta_seconds <= window_seconds:
            supporting.append({"signal": "within_time_window", "value": int(delta_seconds)})
    else:
        missing.append("detection_timestamps")

    # Confirmed ONLY via strong structured evidence (never title/description text!)
    if shared_incs:
        classification = AlertGroupMembership.RelationshipClassification.CONFIRMED_RELATIONSHIP
        explanation = f"Confirmed by shared linked incident(s): {', '.join(shared_incs)}."
    elif shared_trace_keys:
        classification = AlertGroupMembership.RelationshipClassification.CONFIRMED_RELATIONSHIP
        explanation = f"Confirmed by shared distributed correlation token(s): {', '.join(shared_trace_keys)}."
    elif same_fingerprint and same_rule and same_service:
        classification = AlertGroupMembership.RelationshipClassification.CONFIRMED_RELATIONSHIP
        explanation = "Confirmed by identical rule, service, and deterministic alert fingerprint."
    elif (same_service and (same_rule or same_group_key or (slo_a and slo_a == slo_b))) and (
        delta_seconds is not None and delta_seconds <= window_seconds
    ):
        classification = AlertGroupMembership.RelationshipClassification.POTENTIAL_RELATIONSHIP
        explanation = (
            "Potential relationship based on shared service and structured rule/group/SLO signals "
            "within the 24h window. Operator confirmation required."
        )
    elif same_service and same_module and delta_seconds is not None and delta_seconds <= window_seconds:
        classification = AlertGroupMembership.RelationshipClassification.UNCONFIRMED
        explanation = (
            "Temporal overlap on the same service and monitoring module only; "
            "no shared incident, trace ID, or fingerprint."
        )
    elif not supporting:
        classification = AlertGroupMembership.RelationshipClassification.INSUFFICIENT_DATA
        explanation = "Insufficient structured signals to relate these alerts."
    else:
        classification = AlertGroupMembership.RelationshipClassification.UNCONFIRMED
        explanation = "Structured signals are weak or outside the correlation window; relationship remains unconfirmed."

    return {
        "classification": classification,
        "supporting_signals": supporting,
        "missing_information": sorted(set(missing)),
        "explanation": explanation,
    }


def classify_duplicate_pair(
    alert_a: Alert,
    alert_b: Alert,
) -> dict[str, Any]:
    """Classify deduplication relationship between two alerts without discarding either record."""
    corr = compute_alert_correlation_signals(alert_a, alert_b)
    signal_names = {s["signal"] for s in corr["supporting_signals"]}

    delta_seconds: float | None = None
    if alert_a.last_detected_at and alert_b.last_detected_at:
        delta_seconds = abs((alert_a.last_detected_at - alert_b.last_detected_at).total_seconds())

    same_event_id = (
        alert_a.last_log_event_id is not None
        and alert_a.last_log_event_id == alert_b.last_log_event_id
    )
    same_metric_pt = (
        alert_a.last_metric_point_id is not None
        and alert_a.last_metric_point_id == alert_b.last_metric_point_id
    )

    if same_event_id or same_metric_pt:
        cls = AlertDuplicateLink.Classification.EXACT_DUPLICATE
        reason = "Alerts reference the exact same underlying telemetry signal."
        corr["supporting_signals"].append(
            {"signal": "same_source_signal", "value": "log_event" if same_event_id else "metric_point"}
        )
    elif {"same_fingerprint", "same_alert_rule", "same_service"} <= signal_names:
        cls = AlertDuplicateLink.Classification.REPEATED_ALERT
        reason = "Same service, rule, and deterministic fingerprint triggered across distinct windows."
    elif "shared_trace_id" in signal_names or "shared_incident" in signal_names:
        cls = AlertDuplicateLink.Classification.RELATED_DISTINCT
        reason = "Distinct alert rules or fingerprints sharing a trace or incident context."
    elif (
        "same_service" in signal_names
        and "same_alert_rule" in signal_names
        and delta_seconds is not None
        and delta_seconds <= 3600
    ):
        cls = AlertDuplicateLink.Classification.POTENTIAL_DUPLICATE
        reason = "Same service and rule fired within 1 hour with different fingerprints; human review required."
    else:
        cls = AlertDuplicateLink.Classification.INSUFFICIENT_EVIDENCE
        reason = "Insufficient structured evidence to classify these alerts as duplicates."

    return {
        "classification": cls,
        "supporting_signals": corr["supporting_signals"],
        "missing_information": corr["missing_information"],
        "explanation": reason,
    }


def _load_authorized_alert(
    *,
    organization: Organization,
    actor: User,
    alert_id: uuid.UUID,
    permission_code: str = "alerts.view",
    require_operational: bool = False,
    for_update: bool = False,
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> tuple[Alert, OrganizationMembership]:
    qs = Alert.objects.select_related(
        "service",
        "environment",
        "rule",
        "assigned_team",
        "assigned_membership__user",
        "last_log_event",
        "last_metric_point__series",
    ).filter(organization=organization, pk=alert_id)
    if for_update:
        qs = qs.select_for_update(of=("self",), no_key=True)
    alert = qs.first()
    if alert is None:
        raise Http404("Alert not found.")
    membership = require_permission(
        actor,
        permission_code,
        organization,
        resource=alert.service,
        environment=alert.environment,
        require_operational=require_operational,
        resource_access_policy=resource_access_policy,
    )
    prefetch_related_objects([alert], "incident_links__incident")
    return alert, membership


def list_alert_correlation_candidates(
    *,
    organization: Organization,
    actor: User,
    alert_id: uuid.UUID,
    limit: int = 20,
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> dict[str, Any]:
    """Compute explainable correlation and duplicate candidates for a single authorized Alert."""
    target, _ = _load_authorized_alert(
        organization=organization,
        actor=actor,
        alert_id=alert_id,
        permission_code="alerts.view",
        resource_access_policy=resource_access_policy,
    )
    safe_limit = max(1, min(limit, 50))
    window_start = (target.last_detected_at or timezone.now()) - timedelta(seconds=CORRELATION_WINDOW_SECONDS)
    window_end = (target.last_detected_at or timezone.now()) + timedelta(seconds=CORRELATION_WINDOW_SECONDS)

    peers = list(
        Alert.objects.select_related(
            "service",
            "environment",
            "rule",
            "last_log_event",
            "last_metric_point__series",
        )
        .prefetch_related("incident_links__incident")
        .filter(
            organization=organization,
            last_detected_at__gte=window_start,
            last_detected_at__lte=window_end,
        )
        .exclude(pk=target.pk)
        .order_by("-last_detected_at")[:MAX_CANDIDATE_ALERTS]
    )

    existing_dup_map: dict[uuid.UUID, AlertDuplicateLink] = {}
    for lnk in AlertDuplicateLink.objects.filter(organization=organization).filter(
        source_alert=target
    ) | AlertDuplicateLink.objects.filter(organization=organization, target_alert=target):
        other_id = lnk.target_alert_id if lnk.source_alert_id == target.id else lnk.source_alert_id
        existing_dup_map[other_id] = lnk

    perm_cache: dict[tuple[uuid.UUID | None, uuid.UUID | None], bool] = {}
    candidates: list[dict[str, Any]] = []
    for peer in peers:
        key = (peer.service_id, peer.environment_id)
        allowed = perm_cache.get(key)
        if allowed is None:
            allowed = has_permission(
                actor,
                "alerts.view",
                organization,
                resource=peer.service,
                environment=peer.environment,
                resource_access_policy=resource_access_policy,
            )
            perm_cache[key] = allowed
        if not allowed:
            continue

        corr = compute_alert_correlation_signals(target, peer)
        dup = classify_duplicate_pair(target, peer)
        recorded = existing_dup_map.get(peer.id)
        candidates.append(
            {
                "alert_id": str(peer.id),
                "title": peer.title,
                "service_slug": peer.service.slug,
                "environment_slug": peer.environment.slug if peer.environment_id else None,
                "rule_name": peer.rule.name,
                "severity": peer.severity,
                "status": peer.status,
                "last_detected_at": peer.last_detected_at.isoformat(),
                "correlation_classification": corr["classification"],
                "duplicate_classification": recorded.classification if recorded else dup["classification"],
                "decision_origin": recorded.origin if recorded else "system_proposed",
                "is_false_positive_confirmed": recorded.is_false_positive_confirmed if recorded else False,
                "operator_note": recorded.operator_note if recorded else "",
                "supporting_signals": corr["supporting_signals"],
                "missing_information": corr["missing_information"],
                "explanation": corr["explanation"],
            }
        )

    rank = {
        AlertGroupMembership.RelationshipClassification.CONFIRMED_RELATIONSHIP: 0,
        AlertGroupMembership.RelationshipClassification.POTENTIAL_RELATIONSHIP: 1,
        AlertGroupMembership.RelationshipClassification.UNCONFIRMED: 2,
        AlertGroupMembership.RelationshipClassification.INSUFFICIENT_DATA: 3,
    }
    candidates.sort(key=lambda c: (rank.get(c["correlation_classification"], 9), c["last_detected_at"]))
    return {
        "alert_id": str(target.id),
        "escalation": compute_alert_escalation_state(target),
        "candidates": candidates[:safe_limit],
    }


# ---------------------------------------------------------------------------
# Persisted Explainable Alert Groups & Operator Decisions
# ---------------------------------------------------------------------------


def create_or_update_alert_group(
    *,
    organization: Organization,
    actor: User,
    title: str,
    group_key: str,
    alert_ids: list[uuid.UUID],
    correlation_basis: str = "structured_signals",
    summary_notes: str = "",
    correlation_id: str = "",
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> AlertGroup:
    """Create or update a persisted AlertGroup referencing original alerts (never deleting history)."""
    clean_key = (group_key or "").strip()
    clean_title = (title or "").strip()
    if not clean_key:
        raise ValidationError({"group_key": ["group_key is required."]})
    if not clean_title:
        raise ValidationError({"title": ["title is required."]})
    if not alert_ids:
        raise ValidationError({"alert_ids": ["At least one alert_id is required."]})

    with transaction.atomic():
        Organization.objects.select_for_update(no_key=True).get(pk=organization.pk)
        alerts = list(
            Alert.objects.select_related("service", "environment", "rule", "last_log_event")
            .prefetch_related("incident_links__incident")
            .filter(organization=organization, pk__in=set(alert_ids))
        )
        if len(alerts) != len(set(alert_ids)):
            raise Http404("One or more alerts were not found in this organization.")

        actor_membership: OrganizationMembership | None = None
        for alt in alerts:
            actor_membership = require_permission(
                actor,
                "alerts.manage",
                organization,
                resource=alt.service,
                environment=alt.environment,
                require_operational=True,
                resource_access_policy=resource_access_policy,
            )

        highest_sev = LogEvent.Severity.DEBUG
        for alt in alerts:
            highest_sev = max_alert_severity(highest_sev, alt.severity)

        statuses = {alt.status for alt in alerts}
        if Alert.Status.OPEN in statuses or Alert.Status.REOPENED in statuses or Alert.Status.SNOOZED in statuses:
            group_status = AlertGroup.Status.OPEN
        elif Alert.Status.ACKNOWLEDGED in statuses:
            group_status = AlertGroup.Status.ACKNOWLEDGED
        else:
            group_status = AlertGroup.Status.RESOLVED

        first_alert = alerts[0]
        same_svc = all(a.service_id == first_alert.service_id for a in alerts)
        same_env = same_svc and all(a.environment_id == first_alert.environment_id for a in alerts)

        try:
            group = AlertGroup.objects.select_for_update().filter(
                organization=organization,
                group_key=clean_key,
            ).first()
            if group is None:
                group = AlertGroup(
                    organization=organization,
                    group_key=clean_key,
                    title=clean_title,
                    service=first_alert.service if same_svc else None,
                    environment=first_alert.environment if same_env else None,
                    status=group_status,
                    correlation_basis=correlation_basis[:64],
                    highest_severity=highest_sev,
                    summary_notes=(summary_notes or "").strip()[:1000],
                    created_by=actor,
                    created_by_membership=actor_membership,
                )
                group.save()
            else:
                group.title = clean_title
                group.status = group_status
                group.highest_severity = max_alert_severity(group.highest_severity, highest_sev)
                if summary_notes:
                    group.summary_notes = summary_notes.strip()[:1000]
                group.save()
        except IntegrityError as exc:
            raise ValidationError({"group_key": ["Concurrent group update detected; please retry."]}) from exc

        anchor = alerts[0]
        for alt in alerts:
            if alt.id == anchor.id:
                cls = AlertGroupMembership.RelationshipClassification.CONFIRMED_RELATIONSHIP
                signals = [{"signal": "group_anchor", "value": clean_key}]
                missing: list[str] = []
                explanation = "Primary anchor alert for this persisted group."
            else:
                corr = compute_alert_correlation_signals(anchor, alt)
                cls = corr["classification"]
                signals = corr["supporting_signals"]
                missing = corr["missing_information"]
                explanation = corr["explanation"]

            existing_mem = AlertGroupMembership.objects.filter(group=group, alert=alt).first()
            if existing_mem is None:
                AlertGroupMembership(
                    organization=organization,
                    group=group,
                    alert=alt,
                    relationship_classification=cls,
                    origin=AlertGroupMembership.Origin.SYSTEM_PROPOSED,
                    supporting_signals=signals,
                    missing_information=missing,
                    explanation=explanation,
                ).save()
                record_alert_transition(
                    organization=organization,
                    alert=alt,
                    action=AlertStateTransition.Action.GROUP_UPDATED,
                    from_status=alt.status,
                    to_status=alt.status,
                    actor=actor,
                    actor_membership=actor_membership,
                    reason=f"Added to persisted group '{group.group_key}' ({cls}).",
                    metadata={"group_id": str(group.id), "classification": cls},
                )

        record_authorization_audit(
            organization=organization,
            actor=actor,
            action="alert_group.upserted",
            target_type="alert_group",
            target_id=group.id,
            correlation_id=correlation_id,
            metadata={"group_key": group.group_key, "alert_count": len(alerts)},
        )
        return group


def _serialize_persisted_group(
    group: AlertGroup,
    *,
    actor: User,
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> dict[str, Any] | None:
    memberships = list(group.memberships.all())
    visible_members: list[dict[str, Any]] = []
    perm_cache: dict[tuple[uuid.UUID | None, uuid.UUID | None], bool] = {}

    for mem in memberships:
        alt = mem.alert
        key = (alt.service_id, alt.environment_id)
        allowed = perm_cache.get(key)
        if allowed is None:
            allowed = has_permission(
                actor,
                "alerts.view",
                group.organization,
                resource=alt.service,
                environment=alt.environment,
                resource_access_policy=resource_access_policy,
            )
            perm_cache[key] = allowed
        if not allowed:
            continue
        visible_members.append(
            {
                "id": str(mem.id),
                "alert_id": str(alt.id),
                "alert_title": alt.title,
                "service_slug": alt.service.slug,
                "environment_slug": alt.environment.slug if alt.environment_id else None,
                "rule_name": alt.rule.name,
                "severity": alt.severity,
                "status": alt.status,
                "occurrence_count": alt.occurrence_count,
                "last_detected_at": alt.last_detected_at.isoformat(),
                "relationship_classification": mem.relationship_classification,
                "origin": mem.origin,
                "supporting_signals": mem.supporting_signals,
                "missing_information": mem.missing_information,
                "explanation": mem.explanation,
                "operator_note": mem.operator_note,
                "decided_at": mem.decided_at.isoformat() if mem.decided_at else None,
            }
        )

    if not visible_members:
        return None

    incident_payload: dict[str, Any] | None = None
    if group.incident_id is not None and group.incident is not None:
        inc = group.incident
        if has_permission(
            actor,
            "incident.view",
            group.organization,
            resource=inc.service,
            environment=inc.environment,
            resource_access_policy=resource_access_policy,
        ):
            incident_payload = {
                "id": str(inc.id),
                "title": inc.title,
                "status": inc.status,
                "priority": inc.priority,
            }

    confirmed_count = sum(
        1
        for m in visible_members
        if m["relationship_classification"] == AlertGroupMembership.RelationshipClassification.CONFIRMED_RELATIONSHIP
    )
    potential_count = sum(
        1
        for m in visible_members
        if m["relationship_classification"] == AlertGroupMembership.RelationshipClassification.POTENTIAL_RELATIONSHIP
    )

    return {
        "id": str(group.id),
        "group_key": group.group_key,
        "title": group.title,
        "status": group.status,
        "correlation_basis": group.correlation_basis,
        "highest_severity": group.highest_severity,
        "service_slug": group.service.slug if group.service_id else None,
        "environment_slug": group.environment.slug if group.environment_id else None,
        "incident": incident_payload,
        "summary_notes": group.summary_notes,
        "total_members": len(visible_members),
        "confirmed_count": confirmed_count,
        "potential_count": potential_count,
        "members": visible_members,
        "created_at": group.created_at.isoformat(),
        "updated_at": group.updated_at.isoformat(),
    }


def list_persisted_alert_groups(
    *,
    organization: Organization,
    actor: User,
    status_filter: str | None = None,
    limit: int = 50,
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> list[dict[str, Any]]:
    """List RBAC-filtered persisted AlertGroup records with explainable memberships."""
    membership = OrganizationMembership.objects.filter(
        organization=organization,
        user=actor,
        status=OrganizationMembership.Status.ACTIVE,
    ).first()
    if membership is None:
        raise Http404("Organization not found.")

    qs = (
        AlertGroup.objects.select_related("organization", "service", "environment", "incident__service", "incident__environment")
        .prefetch_related("memberships__alert__service", "memberships__alert__environment", "memberships__alert__rule")
        .filter(organization=organization)
        .order_by("-updated_at")
    )
    if status_filter:
        st = status_filter.strip().lower()
        if st not in AlertGroup.Status.values:
            raise ValidationError({"status": [f"Unsupported group status '{status_filter}'."]})
        qs = qs.filter(status=st)

    safe_limit = max(1, min(limit, 100))
    results: list[dict[str, Any]] = []
    for grp in qs[:safe_limit]:
        serialized = _serialize_persisted_group(
            grp,
            actor=actor,
            resource_access_policy=resource_access_policy,
        )
        if serialized is not None:
            results.append(serialized)
    return results


def get_persisted_alert_group(
    *,
    organization: Organization,
    actor: User,
    group_id: uuid.UUID,
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> dict[str, Any]:
    """Retrieve a single persisted AlertGroup strictly filtered to caller's RBAC scope."""
    group = (
        AlertGroup.objects.select_related("organization", "service", "environment", "incident__service", "incident__environment")
        .prefetch_related("memberships__alert__service", "memberships__alert__environment", "memberships__alert__rule")
        .filter(organization=organization, pk=group_id)
        .first()
    )
    if group is None:
        raise Http404("Alert group not found.")
    serialized = _serialize_persisted_group(
        group,
        actor=actor,
        resource_access_policy=resource_access_policy,
    )
    if serialized is None:
        raise PermissionDenied(detail="Missing permission to view alerts in this group.")
    return serialized


def decide_alert_group_membership(
    *,
    organization: Organization,
    actor: User,
    group_id: uuid.UUID,
    alert_id: uuid.UUID,
    relationship_classification: str,
    decision: str,
    operator_note: str = "",
    correlation_id: str = "",
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> dict[str, Any]:
    """Record explicit human decision on an AlertGroupMembership without deleting history."""
    if relationship_classification not in AlertGroupMembership.RelationshipClassification.values:
        raise ValidationError({"relationship_classification": ["Invalid relationship classification."]})
    decision_map = {
        "confirm": AlertGroupMembership.Origin.OPERATOR_CONFIRMED,
        "reject": AlertGroupMembership.Origin.OPERATOR_REJECTED,
    }
    origin = decision_map.get((decision or "").strip().lower())
    if origin is None:
        raise ValidationError({"decision": ["decision must be 'confirm' or 'reject'."]})
    note = (operator_note or "").strip()
    if len(note) < 5:
        raise ValidationError({"operator_note": ["Operator decision requires a rationale (at least 5 characters)."]})

    with transaction.atomic():
        group = AlertGroup.objects.select_for_update().filter(organization=organization, pk=group_id).first()
        if group is None:
            raise Http404("Alert group not found.")
        mem = (
            AlertGroupMembership.objects.select_for_update(of=("self",))
            .select_related("alert__service", "alert__environment", "alert__rule")
            .filter(organization=organization, group=group, alert_id=alert_id)
            .first()
        )
        if mem is None:
            raise Http404("Alert membership not found in this group.")

        actor_membership = require_permission(
            actor,
            "alerts.manage",
            organization,
            resource=mem.alert.service,
            environment=mem.alert.environment,
            require_operational=True,
            resource_access_policy=resource_access_policy,
        )

        now = timezone.now()
        mem.relationship_classification = relationship_classification
        mem.origin = origin
        mem.decided_by = actor
        mem.decided_by_membership = actor_membership
        mem.decided_at = now
        mem.operator_note = note[:1000]
        mem.save()

        record_alert_transition(
            organization=organization,
            alert=mem.alert,
            action=AlertStateTransition.Action.GROUP_UPDATED,
            from_status=mem.alert.status,
            to_status=mem.alert.status,
            actor=actor,
            actor_membership=actor_membership,
            reason=note,
            metadata={
                "group_id": str(group.id),
                "decision": decision,
                "relationship_classification": relationship_classification,
            },
        )
        record_authorization_audit(
            organization=organization,
            actor=actor,
            action="alert_group.membership_decided",
            target_type="alert_group_membership",
            target_id=mem.id,
            correlation_id=correlation_id,
            metadata={
                "group_id": str(group.id),
                "alert_id": str(mem.alert_id),
                "classification": relationship_classification,
                "origin": origin,
            },
        )
    return get_persisted_alert_group(
        organization=organization,
        actor=actor,
        group_id=group_id,
        resource_access_policy=resource_access_policy,
    )


# ---------------------------------------------------------------------------
# Non-Destructive Deduplication & False-Positive Decisions
# ---------------------------------------------------------------------------


def record_duplicate_or_fp_decision(
    *,
    organization: Organization,
    actor: User,
    source_alert_id: uuid.UUID,
    target_alert_id: uuid.UUID,
    classification: str,
    is_false_positive_confirmed: bool = False,
    operator_note: str = "",
    correlation_id: str = "",
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> AlertDuplicateLink:
    """Persist an explicit human duplicate/false-positive decision while preserving both alerts."""
    if source_alert_id == target_alert_id:
        raise ValidationError({"target_alert_id": ["An alert cannot be linked to itself."]})
    if classification not in AlertDuplicateLink.Classification.values:
        raise ValidationError({"classification": ["Invalid duplicate classification."]})
    note = (operator_note or "").strip()
    if is_false_positive_confirmed and len(note) < 5:
        raise ValidationError(
            {"operator_note": ["Confirming a false positive requires a rationale (at least 5 characters)."]}
        )

    with transaction.atomic():
        src, actor_mem = _load_authorized_alert(
            organization=organization,
            actor=actor,
            alert_id=source_alert_id,
            permission_code="alerts.manage",
            require_operational=True,
            for_update=True,
            resource_access_policy=resource_access_policy,
        )
        tgt, _ = _load_authorized_alert(
            organization=organization,
            actor=actor,
            alert_id=target_alert_id,
            permission_code="alerts.manage",
            require_operational=True,
            for_update=True,
            resource_access_policy=resource_access_policy,
        )
        dup_eval = classify_duplicate_pair(src, tgt)
        now = timezone.now()

        link = AlertDuplicateLink.objects.select_for_update().filter(
            organization=organization,
            source_alert=src,
            target_alert=tgt,
        ).first()
        if link is None:
            link = AlertDuplicateLink(
                organization=organization,
                source_alert=src,
                target_alert=tgt,
            )
        link.classification = classification
        link.origin = AlertDuplicateLink.Origin.OPERATOR_CONFIRMED
        link.is_false_positive_confirmed = bool(is_false_positive_confirmed)
        link.supporting_signals = dup_eval["supporting_signals"]
        link.missing_information = dup_eval["missing_information"]
        link.explanation = dup_eval["explanation"]
        link.decided_by = actor
        link.decided_by_membership = actor_mem
        link.decided_at = now
        link.operator_note = note[:1000]
        try:
            link.full_clean()
        except DjangoValidationError as exc:
            _raise_drf_validation(exc)
        link.save()

        action = (
            AlertStateTransition.Action.FALSE_POSITIVE_DECIDED
            if is_false_positive_confirmed
            else AlertStateTransition.Action.DUPLICATE_DECIDED
        )
        record_alert_transition(
            organization=organization,
            alert=src,
            action=action,
            from_status=src.status,
            to_status=src.status,
            actor=actor,
            actor_membership=actor_mem,
            reason=note,
            metadata={
                "target_alert_id": str(tgt.id),
                "classification": classification,
                "is_false_positive_confirmed": bool(is_false_positive_confirmed),
            },
        )
        record_authorization_audit(
            organization=organization,
            actor=actor,
            action="alert.duplicate_decided",
            target_type="alert",
            target_id=src.id,
            correlation_id=correlation_id,
            metadata={
                "target_alert_id": str(tgt.id),
                "classification": classification,
                "is_false_positive_confirmed": bool(is_false_positive_confirmed),
            },
        )
        return link


# ---------------------------------------------------------------------------
# Controlled Incident Response Coordination (Idempotent, Never Auto-Resolves)
# ---------------------------------------------------------------------------


def create_incident_from_alert(
    *,
    organization: Organization,
    actor: User,
    alert_id: uuid.UUID,
    title: str = "",
    description: str = "",
    priority: str | None = None,
    correlation_id: str = "",
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> tuple[Incident, bool]:
    """Create an Incident from an Alert transactionally, preventing duplicate active incidents."""
    with transaction.atomic():
        Organization.objects.select_for_update(no_key=True).get(pk=organization.pk)
        alert, actor_membership = _load_authorized_alert(
            organization=organization,
            actor=actor,
            alert_id=alert_id,
            permission_code="alerts.view",
            require_operational=True,
            for_update=True,
            resource_access_policy=resource_access_policy,
        )
        require_permission(
            actor,
            "incident.create",
            organization,
            resource=alert.service,
            environment=alert.environment,
            require_operational=True,
            resource_access_policy=resource_access_policy,
        )

        # Prevent duplicate active incident creation for the same alert!
        existing_link = (
            IncidentAlert.objects.select_related("incident")
            .filter(
                organization=organization,
                alert=alert,
                incident__status__in=Incident.ACTIVE_STATUSES,
            )
            .order_by("-correlated_at")
            .first()
        )
        if existing_link is not None:
            return existing_link.incident, False

        now = timezone.now()
        inc_title = (title or "").strip() or alert.title[:200]
        inc_desc = (description or "").strip() or (
            alert.description or f"Created from alert '{alert.rule.name}' on service '{alert.service.slug}'."
        )
        inc_priority = (priority or "").strip().upper() or default_priority_for_severity(alert.severity)

        incident = Incident(
            organization=organization,
            service=alert.service,
            environment=alert.environment,
            monitoring_module=alert.monitoring_module,
            title=inc_title[:240],
            description=inc_desc[:4000],
            severity=alert.severity,
            priority=inc_priority,
            status=Incident.Status.OPEN,
            source_alert=alert,
            source_rule=alert.rule,
            occurrence_count=max(1, alert.occurrence_count),
            first_detected_at=alert.first_detected_at or now,
            last_alert_at=alert.last_detected_at or now,
            created_by=actor,
            created_by_membership=actor_membership,
        )
        try:
            incident.full_clean()
        except DjangoValidationError as exc:
            _raise_drf_validation(exc)
        incident.save()

        IncidentAlert(
            organization=organization,
            incident=incident,
            alert=alert,
            correlated_at=now,
            is_primary=True,
            last_correlated_occurrence_count=max(1, alert.occurrence_count),
        ).save()

        IncidentTimelineEvent(
            organization=organization,
            incident=incident,
            actor=actor,
            actor_membership=actor_membership,
            event_type=IncidentTimelineEvent.EventType.ALERT_CORRELATED,
            summary=f"Incident created from alert '{alert.title}'.",
            metadata={"alert_id": str(alert.id), "rule_id": str(alert.rule_id)},
        ).save()

        record_alert_transition(
            organization=organization,
            alert=alert,
            action=AlertStateTransition.Action.INCIDENT_CREATED,
            from_status=alert.status,
            to_status=alert.status,
            actor=actor,
            actor_membership=actor_membership,
            reason=f"Created incident '{incident.title}'.",
            metadata={"incident_id": str(incident.id), "priority": incident.priority},
        )
        record_authorization_audit(
            organization=organization,
            actor=actor,
            action="alert.incident_created",
            target_type="alert",
            target_id=alert.id,
            correlation_id=correlation_id,
            metadata={"incident_id": str(incident.id)},
        )
        return incident, True


def link_alert_to_incident(
    *,
    organization: Organization,
    actor: User,
    alert_id: uuid.UUID,
    incident_id: uuid.UUID,
    reason: str = "",
    correlation_id: str = "",
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> tuple[IncidentAlert, bool]:
    """Idempotently link an Alert to an existing same-org, same-service Incident."""
    with transaction.atomic():
        Organization.objects.select_for_update(no_key=True).get(pk=organization.pk)
        alert, actor_membership = _load_authorized_alert(
            organization=organization,
            actor=actor,
            alert_id=alert_id,
            permission_code="alerts.manage",
            require_operational=True,
            for_update=True,
            resource_access_policy=resource_access_policy,
        )
        incident = (
            Incident.objects.select_for_update(of=("self",), no_key=True)
            .select_related("service", "environment")
            .filter(organization=organization, pk=incident_id)
            .first()
        )
        if incident is None:
            raise Http404("Incident not found.")
        require_permission(
            actor,
            "incident.update",
            organization,
            resource=incident.service,
            environment=incident.environment,
            require_operational=True,
            resource_access_policy=resource_access_policy,
        )
        if incident.service_id != alert.service_id:
            raise ValidationError(
                {"incident_id": ["Alert and Incident must belong to the same service."]}
            )
        if (
            incident.environment_id is not None
            and alert.environment_id is not None
            and incident.environment_id != alert.environment_id
        ):
            raise ValidationError(
                {"incident_id": ["Alert and Incident environments must match."]}
            )

        existing = IncidentAlert.objects.filter(incident=incident, alert=alert).first()
        if existing is not None:
            return existing, False

        now = timezone.now()
        link = IncidentAlert(
            organization=organization,
            incident=incident,
            alert=alert,
            correlated_at=now,
            is_primary=False,
            last_correlated_occurrence_count=max(1, alert.occurrence_count),
        )
        try:
            link.full_clean()
        except DjangoValidationError as exc:
            _raise_drf_validation(exc)
        link.save()

        IncidentTimelineEvent(
            organization=organization,
            incident=incident,
            actor=actor,
            actor_membership=actor_membership,
            event_type=IncidentTimelineEvent.EventType.ALERT_CORRELATED,
            summary=f"Linked alert '{alert.title}' to incident.",
            metadata={"alert_id": str(alert.id), "reason": (reason or "").strip()[:300]},
        ).save()

        record_alert_transition(
            organization=organization,
            alert=alert,
            action=AlertStateTransition.Action.INCIDENT_LINKED,
            from_status=alert.status,
            to_status=alert.status,
            actor=actor,
            actor_membership=actor_membership,
            reason=(reason or f"Linked to incident '{incident.title}'.").strip(),
            metadata={"incident_id": str(incident.id)},
        )
        record_authorization_audit(
            organization=organization,
            actor=actor,
            action="alert.incident_linked",
            target_type="alert",
            target_id=alert.id,
            correlation_id=correlation_id,
            metadata={"incident_id": str(incident.id)},
        )
        return link, True


def get_incident_alert_context(
    *,
    organization: Organization,
    actor: User,
    incident_id: uuid.UUID,
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> dict[str, Any]:
    """Return RBAC-filtered alerts, persisted alert groups, and escalation state for an Incident."""
    incident = (
        Incident.objects.select_related("service", "environment")
        .filter(organization=organization, pk=incident_id)
        .first()
    )
    if incident is None:
        raise Http404("Incident not found.")
    require_permission(
        actor,
        "incident.view",
        organization,
        resource=incident.service,
        environment=incident.environment,
        resource_access_policy=resource_access_policy,
    )

    links = list(
        IncidentAlert.objects.select_related(
            "alert__service",
            "alert__environment",
            "alert__rule",
            "alert__assigned_team",
            "alert__assigned_membership__user",
        )
        .filter(organization=organization, incident=incident)
        .order_by("-is_primary", "-correlated_at")
    )
    linked_alerts: list[dict[str, Any]] = []
    for lnk in links:
        alt = lnk.alert
        if not has_permission(
            actor,
            "alerts.view",
            organization,
            resource=alt.service,
            environment=alt.environment,
            resource_access_policy=resource_access_policy,
        ):
            continue
        linked_alerts.append(
            {
                "id": str(alt.id),
                "title": alt.title,
                "severity": alt.severity,
                "status": alt.status,
                "service_slug": alt.service.slug,
                "rule_name": alt.rule.name,
                "occurrence_count": alt.occurrence_count,
                "is_primary": lnk.is_primary,
                "relationship_type": "confirmed_link",
                "correlated_at": lnk.correlated_at.isoformat(),
                "escalation": compute_alert_escalation_state(alt),
            }
        )

    groups = list(
        AlertGroup.objects.select_related("organization", "service", "environment", "incident__service", "incident__environment")
        .prefetch_related("memberships__alert__service", "memberships__alert__environment", "memberships__alert__rule")
        .filter(organization=organization, incident=incident)
    )
    group_payloads = []
    for grp in groups:
        data = _serialize_persisted_group(grp, actor=actor, resource_access_policy=resource_access_policy)
        if data is not None:
            group_payloads.append(data)

    return {
        "incident_id": str(incident.id),
        "incident_status": incident.status,
        "auto_resolve_disabled": True,
        "linked_alerts": linked_alerts,
        "alert_groups": group_payloads,
    }


# ---------------------------------------------------------------------------
# Chronological Alert History Timeline
# ---------------------------------------------------------------------------


def get_alert_history_timeline(
    *,
    organization: Organization,
    actor: User,
    alert_id: uuid.UUID,
    limit: int = 100,
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> dict[str, Any]:
    """Return unified immutable transition, evaluation, and decision history for an Alert."""
    alert, _ = _load_authorized_alert(
        organization=organization,
        actor=actor,
        alert_id=alert_id,
        permission_code="alerts.view",
        resource_access_policy=resource_access_policy,
    )
    safe_limit = max(1, min(limit, 200))

    transitions = list(
        AlertStateTransition.objects.select_related("actor")
        .filter(organization=organization, alert=alert)
        .order_by("-occurred_at")[:safe_limit]
    )
    evaluations = list(
        AlertRuleEvaluation.objects.select_related("suppression_rule")
        .filter(organization=organization, alert=alert)
        .order_by("-created_at")[:safe_limit]
    )
    dup_links = list(
        AlertDuplicateLink.objects.select_related("source_alert", "target_alert", "decided_by")
        .filter(organization=organization, source_alert=alert)
        .order_by("-updated_at")[:25]
    )

    items: list[dict[str, Any]] = []
    for tr in transitions:
        items.append(
            {
                "id": str(tr.id),
                "entry_type": "transition",
                "action": tr.action,
                "from_status": tr.from_status,
                "to_status": tr.to_status,
                "actor_email": tr.actor.email if tr.actor_id else None,
                "reason": tr.reason,
                "metadata": tr.metadata,
                "occurred_at": tr.occurred_at.isoformat(),
            }
        )
    for ev in evaluations:
        items.append(
            {
                "id": str(ev.id),
                "entry_type": "evaluation",
                "action": ev.outcome,
                "from_status": "",
                "to_status": "",
                "actor_email": None,
                "reason": (
                    f"Suppressed by '{ev.suppression_rule.name}'."
                    if ev.suppression_rule_id
                    else ev.evaluation_source
                ),
                "metadata": ev.metric_snapshot,
                "occurred_at": ev.created_at.isoformat(),
            }
        )

    items.sort(key=lambda row: row["occurred_at"], reverse=True)

    return {
        "alert_id": str(alert.id),
        "escalation": compute_alert_escalation_state(alert),
        "timeline": items[:safe_limit],
        "duplicate_links": [
            {
                "id": str(d.id),
                "target_alert_id": str(d.target_alert_id),
                "target_alert_title": d.target_alert.title,
                "classification": d.classification,
                "origin": d.origin,
                "is_false_positive_confirmed": d.is_false_positive_confirmed,
                "operator_note": d.operator_note,
                "decided_at": d.decided_at.isoformat() if d.decided_at else None,
            }
            for d in dup_links
        ],
    }


# ---------------------------------------------------------------------------
# Org-Level Alert Intelligence & Noise Analytics Dashboard (Bounded & Safe)
# ---------------------------------------------------------------------------


def get_alert_intelligence_dashboard(
    *,
    organization: Organization,
    actor: User,
    service_id: uuid.UUID | None = None,
    window_days: int = 30,
    limit: int = 20,
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> dict[str, Any]:
    """Compute bounded org-level Alert Intelligence & Noise Reduction metrics."""
    membership = OrganizationMembership.objects.filter(
        organization=organization,
        user=actor,
        status=OrganizationMembership.Status.ACTIVE,
    ).first()
    if membership is None:
        raise Http404("Organization not found.")

    safe_days = max(1, min(window_days, 365))
    safe_limit = max(1, min(limit, 50))
    now = timezone.now()
    cutoff = now - timedelta(days=safe_days)

    qs = (
        Alert.objects.select_related(
            "service",
            "environment",
            "rule",
            "assigned_team",
            "assigned_membership__user",
        )
        .prefetch_related("incident_links")
        .filter(organization=organization, last_detected_at__gte=cutoff)
        .order_by("-last_detected_at")
    )
    if service_id is not None:
        qs = qs.filter(service_id=service_id)

    raw_alerts = list(qs[:MAX_ANALYTICS_ALERTS])
    perm_cache: dict[tuple[uuid.UUID | None, uuid.UUID | None], bool] = {}
    visible_alerts: list[Alert] = []
    for alt in raw_alerts:
        key = (alt.service_id, alt.environment_id)
        allowed = perm_cache.get(key)
        if allowed is None:
            allowed = has_permission(
                actor,
                "alerts.view",
                organization,
                resource=alt.service,
                environment=alt.environment,
                resource_access_policy=resource_access_policy,
            )
            perm_cache[key] = allowed
        if allowed:
            visible_alerts.append(alt)

    total_alerts = len(visible_alerts)
    open_count = sum(1 for a in visible_alerts if a.status == Alert.Status.OPEN)
    reopened_count = sum(1 for a in visible_alerts if a.status == Alert.Status.REOPENED)
    acknowledged_count = sum(1 for a in visible_alerts if a.status == Alert.Status.ACKNOWLEDGED)
    snoozed_count = sum(1 for a in visible_alerts if a.status == Alert.Status.SNOOZED)
    resolved_count = sum(1 for a in visible_alerts if a.status == Alert.Status.RESOLVED)
    unacknowledged_count = open_count + reopened_count

    alerts_with_incident = sum(1 for a in visible_alerts if len(a.incident_links.all()) > 0)
    alerts_never_incident = total_alerts - alerts_with_incident
    acked_without_incident = sum(
        1
        for a in visible_alerts
        if a.acknowledged_at is not None and len(a.incident_links.all()) == 0
    )

    conversion_rate: float | None = (
        round(alerts_with_incident / total_alerts, 4) if total_alerts > 0 else None
    )

    ack_durations: list[float] = []
    res_durations: list[float] = []
    for a in visible_alerts:
        if a.acknowledged_at and a.first_detected_at and a.acknowledged_at >= a.first_detected_at:
            ack_durations.append((a.acknowledged_at - a.first_detected_at).total_seconds())
        if a.resolved_at and a.first_detected_at and a.resolved_at >= a.first_detected_at:
            res_durations.append((a.resolved_at - a.first_detected_at).total_seconds())

    mean_ack_seconds = round(statistics.mean(ack_durations), 1) if ack_durations else None
    median_ack_seconds = round(statistics.median(ack_durations), 1) if ack_durations else None
    mean_resolution_seconds = round(statistics.mean(res_durations), 1) if res_durations else None
    median_resolution_seconds = round(statistics.median(res_durations), 1) if res_durations else None

    # Noise analytics grouped by rule and service source
    rule_stats: dict[uuid.UUID, dict[str, Any]] = {}
    source_stats: dict[str, dict[str, Any]] = {}
    overdue_items: list[dict[str, Any]] = []
    reopened_items: list[dict[str, Any]] = []

    for a in visible_alerts:
        rs = rule_stats.setdefault(
            a.rule_id,
            {
                "rule_id": str(a.rule_id),
                "rule_name": a.rule.name,
                "service_slug": a.service.slug,
                "alert_count": 0,
                "total_occurrences": 0,
                "reopened_count": 0,
                "acked_without_incident_count": 0,
                "incident_count": 0,
            },
        )
        rs["alert_count"] += 1
        rs["total_occurrences"] += a.occurrence_count
        if a.status == Alert.Status.REOPENED or a.reopened_at is not None:
            rs["reopened_count"] += 1
        if a.acknowledged_at is not None and len(a.incident_links.all()) == 0:
            rs["acked_without_incident_count"] += 1
        if len(a.incident_links.all()) > 0:
            rs["incident_count"] += 1

        src_key = f"{a.service.slug}:{a.monitoring_module}"
        ss = source_stats.setdefault(
            src_key,
            {
                "source_key": src_key,
                "service_slug": a.service.slug,
                "monitoring_module": a.monitoring_module,
                "alert_count": 0,
                "total_occurrences": 0,
            },
        )
        ss["alert_count"] += 1
        ss["total_occurrences"] += a.occurrence_count

        esc = compute_alert_escalation_state(a, now=now)
        if esc["is_ack_overdue"] or esc["is_escalation_due"]:
            overdue_items.append(
                {
                    "alert_id": str(a.id),
                    "title": a.title,
                    "service_slug": a.service.slug,
                    "severity": a.severity,
                    "status": a.status,
                    "escalation": esc,
                }
            )
        if a.reopened_at is not None or a.status == Alert.Status.REOPENED:
            reopened_items.append(
                {
                    "alert_id": str(a.id),
                    "title": a.title,
                    "service_slug": a.service.slug,
                    "severity": a.severity,
                    "status": a.status,
                    "reopened_at": a.reopened_at.isoformat() if a.reopened_at else None,
                }
            )

    high_noise_rules = sorted(
        rule_stats.values(),
        key=lambda r: (-r["total_occurrences"], -r["alert_count"], -r["reopened_count"]),
    )[:safe_limit]
    high_frequency_sources = sorted(
        source_stats.values(),
        key=lambda s: (-s["total_occurrences"], -s["alert_count"]),
    )[:safe_limit]
    overdue_items.sort(key=lambda o: -o["escalation"]["overdue_minutes"])

    visible_rule_ids = [a.rule_id for a in visible_alerts]
    suppressed_evaluations_count = (
        AlertRuleEvaluation.objects.filter(
            organization=organization,
            rule_id__in=visible_rule_ids,
            created_at__gte=cutoff,
            outcome__in=[
                AlertRuleEvaluation.Outcome.MAINTENANCE_SUPPRESSED,
                AlertRuleEvaluation.Outcome.SNOOZE_SUPPRESSED,
                AlertRuleEvaluation.Outcome.COOLDOWN_SUPPRESSED,
            ],
        ).count()
        if visible_rule_ids
        else 0
    )

    visible_alert_ids = [a.id for a in visible_alerts]
    alert_groups_count = (
        AlertGroupMembership.objects.filter(
            organization=organization,
            alert_id__in=visible_alert_ids,
        )
        .values("group_id")
        .distinct()
        .count()
        if visible_alert_ids
        else 0
    )
    confirmed_fp_count = (
        AlertDuplicateLink.objects.filter(
            organization=organization,
            source_alert_id__in=visible_alert_ids,
            is_false_positive_confirmed=True,
        ).count()
        if visible_alert_ids
        else 0
    )

    return {
        "window_days": safe_days,
        "generated_at": now.isoformat(),
        "truncated_to_max": len(raw_alerts) >= MAX_ANALYTICS_ALERTS,
        "on_demand_calculated": True,
        "external_notification_delivered": False,
        "summary": {
            "total_alerts": total_alerts,
            "open_count": open_count,
            "unacknowledged_count": unacknowledged_count,
            "acknowledged_count": acknowledged_count,
            "snoozed_count": snoozed_count,
            "resolved_count": resolved_count,
            "reopened_count": reopened_count,
            "alert_groups_count": alert_groups_count,
            "suppressed_evaluations_count": suppressed_evaluations_count,
            "alerts_with_incident_count": alerts_with_incident,
            "alerts_never_incident_count": alerts_never_incident,
            "acked_without_incident_count": acked_without_incident,
            "confirmed_false_positive_count": confirmed_fp_count,
            "alert_to_incident_conversion_rate": conversion_rate,
            "mean_ack_seconds": mean_ack_seconds,
            "median_ack_seconds": median_ack_seconds,
            "mean_resolution_seconds": mean_resolution_seconds,
            "median_resolution_seconds": median_resolution_seconds,
            "overdue_ack_count": len(overdue_items),
        },
        "high_noise_rules": high_noise_rules,
        "high_frequency_sources": high_frequency_sources,
        "overdue_alerts": overdue_items[:safe_limit],
        "reopened_alerts": reopened_items[:safe_limit],
    }
