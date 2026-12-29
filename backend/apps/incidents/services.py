"""Transactional domain services for Incident Management, Correlation & Lifecycle.

Design invariants:
- All incident operations enforce tenant isolation, (Service, Environment) scope
  evaluation, and RBAC permission checks via the centralized RBAC engine.
- Lifecycle transitions follow strict directed state machine:
  OPEN -> ACKNOWLEDGED / INVESTIGATING / RESOLVED
  ACKNOWLEDGED -> INVESTIGATING / RESOLVED
  INVESTIGATING -> RESOLVED
  RESOLVED -> CLOSED
  CLOSED -> (terminal, immutable, never reopened)
- Alert-to-Incident correlation uses canonical lock order
  (Organization -> Service -> Environment -> AlertRule -> Alert -> Incident -> IncidentAlert)
  with `FOR NO KEY UPDATE` and partial unique constraint `uniq_active_incident_correlation_key`
  to guarantee concurrency safety and prevent silently reopening RESOLVED/CLOSED incidents.
- Assignment validates active OrganizationMembership, account verification, and
  `incident.view` permission inside the incident's (Service, Environment) scope
  without implicitly modifying grants.
"""

from __future__ import annotations

import re
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import IntegrityError, transaction
from django.db.models import Case, Count, F, IntegerField, Q, Value, When
from django.http import Http404
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied, ValidationError

from apps.accounts.models import User
from apps.accounts.tokens import is_account_eligible_for_auth
from apps.alerts.models import Alert, AlertRule
from apps.incidents.correlation_engine import (
    DEFAULT_CORRELATION_WINDOW_MINUTES,
    clamp_window_minutes,
    evaluate_incident_correlation_and_rca,
    refresh_connected_incidents_for_signal,
)
from apps.incidents.models import (
    Incident,
    IncidentActionItem,
    IncidentAffectedService,
    IncidentAlert,
    IncidentCorrelationDecision,
    IncidentCorrelationLink,
    IncidentEvidenceItem,
    IncidentRootCauseAssessment,
    IncidentTimelineEvent,
    PostIncidentReview,
    compute_incident_correlation_key,
)
from apps.integrations.models import ServiceIntegration
from apps.monitoring.models import normalize_canonical_module_code
from apps.organizations.models import Organization, OrganizationMembership
from apps.rbac.catalog import CanonicalModule
from apps.rbac.engine import has_permission, require_permission
from apps.rbac.models import AuthorizationAuditLog
from apps.rbac.resource_access import ResourceAccessPolicy
from apps.rbac.services import (
    _raise_drf_validation,
    _record_denied_if_active_member,
    _sanitize_audit_metadata,
    record_authorization_audit,
)
from apps.services.dependency_engine import (
    analyze_service_impact,
    compute_services_health_map,
)
from apps.services.models import Environment, Service, ServiceDependency
from apps.telemetry.models import LogEvent, MetricPoint, MetricSeries, TraceSpan

ALLOWED_INCIDENT_TRANSITIONS: dict[str, frozenset[str]] = {
    Incident.Status.OPEN: frozenset(
        {
            Incident.Status.ACKNOWLEDGED,
            Incident.Status.INVESTIGATING,
            Incident.Status.RESOLVED,
        }
    ),
    Incident.Status.ACKNOWLEDGED: frozenset(
        {
            Incident.Status.INVESTIGATING,
            Incident.Status.RESOLVED,
        }
    ),
    Incident.Status.INVESTIGATING: frozenset({Incident.Status.RESOLVED}),
    Incident.Status.RESOLVED: frozenset({Incident.Status.CLOSED}),
    Incident.Status.CLOSED: frozenset(),
}

ALERT_CORRELATION_SEVERITIES: frozenset[str] = frozenset(
    {
        LogEvent.Severity.WARNING,
        LogEvent.Severity.ERROR,
        LogEvent.Severity.CRITICAL,
    }
)

_SEVERITY_RANK: dict[str, int] = {
    LogEvent.Severity.DEBUG: 1,
    LogEvent.Severity.INFO: 2,
    LogEvent.Severity.WARNING: 3,
    LogEvent.Severity.ERROR: 4,
    LogEvent.Severity.CRITICAL: 5,
}

_PRIORITY_RANK: dict[str, int] = {
    Incident.Priority.P4: 1,
    Incident.Priority.P3: 2,
    Incident.Priority.P2: 3,
    Incident.Priority.P1: 4,
}


def default_priority_for_severity(severity: str) -> str:
    """Derive deterministic default P1-P4 operational priority from LogEvent severity."""
    mapping = {
        LogEvent.Severity.CRITICAL: Incident.Priority.P1,
        LogEvent.Severity.ERROR: Incident.Priority.P2,
        LogEvent.Severity.WARNING: Incident.Priority.P3,
        LogEvent.Severity.INFO: Incident.Priority.P4,
        LogEvent.Severity.DEBUG: Incident.Priority.P4,
    }
    return mapping.get((severity or "").strip().lower(), Incident.Priority.P2)


def _normalize_priority(raw_priority: str | None) -> str:
    cleaned = (raw_priority or "").strip().upper()
    if cleaned not in Incident.Priority.values:
        raise ValidationError(
            {"priority": [f"Unsupported priority '{raw_priority}'. Expected P1, P2, P3, or P4."]}
        )
    return cleaned


_SEVERITY_ORDER_EXPR = Case(
    When(severity=LogEvent.Severity.CRITICAL, then=Value(5)),
    When(severity=LogEvent.Severity.ERROR, then=Value(4)),
    When(severity=LogEvent.Severity.WARNING, then=Value(3)),
    When(severity=LogEvent.Severity.INFO, then=Value(2)),
    When(severity=LogEvent.Severity.DEBUG, then=Value(1)),
    default=Value(0),
    output_field=IntegerField(),
)

_PRIORITY_ORDER_EXPR = Case(
    When(priority=Incident.Priority.P1, then=Value(4)),
    When(priority=Incident.Priority.P2, then=Value(3)),
    When(priority=Incident.Priority.P3, then=Value(2)),
    When(priority=Incident.Priority.P4, then=Value(1)),
    default=Value(0),
    output_field=IntegerField(),
)

_STATUS_PRIORITY_EXPR = Case(
    When(status=Incident.Status.OPEN, then=Value(0)),
    When(status=Incident.Status.ACKNOWLEDGED, then=Value(1)),
    When(status=Incident.Status.INVESTIGATING, then=Value(2)),
    When(status=Incident.Status.RESOLVED, then=Value(3)),
    When(status=Incident.Status.CLOSED, then=Value(4)),
    default=Value(5),
    output_field=IntegerField(),
)

_ALLOWED_INCIDENT_ORDERINGS: dict[str, tuple[str, ...]] = {
    "-created_at": ("-created_at", "-updated_at"),
    "created_at": ("created_at", "updated_at"),
    "-updated_at": ("-updated_at", "-created_at"),
    "updated_at": ("updated_at", "created_at"),
    "-last_alert_at": ("-last_alert_at", "-created_at"),
    "last_alert_at": ("last_alert_at", "created_at"),
    "severity": ("_severity_rank", "-created_at"),
    "-severity": ("-_severity_rank", "-created_at"),
    "priority": ("_priority_rank", "-created_at"),
    "-priority": ("-_priority_rank", "-created_at"),
    "open_first": ("_status_priority", "-_priority_rank", "-_severity_rank", "-created_at"),
}


def _sanitize_timeline_metadata(metadata: dict[str, Any] | None) -> dict[str, Any]:
    """Strip secret keys and raw telemetry payload markers recursively before persisting."""
    cleaned = _sanitize_audit_metadata(metadata)
    stripped: dict[str, Any] = {}
    for key, val in cleaned.items():
        lowered = str(key).strip().lower()
        if lowered in {"payload", "raw_payload", "raw_record"} or "raw_payload" in lowered or "raw_record" in lowered:
            continue
        stripped[key] = _sanitize_timeline_metadata(val) if isinstance(val, dict) else val
    return stripped


def _record_timeline_event(
    *,
    organization: Organization,
    incident: Incident,
    event_type: str,
    summary: str,
    actor: User | None = None,
    actor_membership: OrganizationMembership | None = None,
    metadata: dict[str, Any] | None = None,
    occurred_at: datetime | None = None,
) -> IncidentTimelineEvent:
    """Persist an append-only sanitized timeline entry."""
    event = IncidentTimelineEvent(
        organization=organization,
        incident=incident,
        actor=actor,
        actor_membership=actor_membership,
        event_type=event_type,
        summary=summary[:500],
        metadata=_sanitize_timeline_metadata(metadata),
        occurred_at=occurred_at or timezone.now(),
    )
    event.full_clean()
    event.save()
    return event


def _resolve_target_scope(
    *,
    organization: Organization,
    service_id: uuid.UUID,
    environment_id: uuid.UUID | None = None,
) -> tuple[Service, Environment | None]:
    """Resolve same-tenant Service and optional Environment, failing closed on mismatch."""
    service = Service.objects.filter(organization=organization, pk=service_id).first()
    if service is None:
        raise Http404("Service not found.")

    environment: Environment | None = None
    if environment_id is not None:
        environment = (
            Environment.objects.select_related("service")
            .filter(pk=environment_id, service__organization=organization)
            .first()
        )
        if environment is None:
            raise Http404("Environment not found.")
        if environment.service_id != service.id:
            raise ValidationError(
                {"environment_id": ["Environment does not belong to the specified service."]},
                code="environment_service_mismatch",
            )
    return service, environment


def _assert_any_scope_permission(
    *,
    actor: User,
    organization: Organization,
    permission_code: str,
    filter_service: Service | None,
    filter_env: Environment | None,
    resource_access_policy: ResourceAccessPolicy | None,
) -> None:
    """Confirm caller holds permission_code in filtered or organization scope when 0 items match."""
    if filter_env is not None:
        require_permission(
            actor,
            permission_code,
            organization,
            resource=filter_env.service,
            environment=filter_env,
            resource_access_policy=resource_access_policy,
        )
        return

    if filter_service is not None:
        service_envs = list(Environment.objects.filter(service=filter_service))
        allowed_any = has_permission(
            actor,
            permission_code,
            organization,
            resource=filter_service,
            resource_access_policy=resource_access_policy,
        ) or any(
            has_permission(
                actor,
                permission_code,
                organization,
                resource=filter_service,
                environment=env,
                resource_access_policy=resource_access_policy,
            )
            for env in service_envs
        )
        if not allowed_any:
            raise PermissionDenied(
                detail=f"Missing required permission '{permission_code}'.",
                code="permission_denied",
            )
        return

    allowed_any = (
        has_permission(
            actor,
            permission_code,
            organization,
            resource_access_policy=resource_access_policy,
        )
        or any(
            has_permission(
                actor,
                permission_code,
                organization,
                resource=svc,
                resource_access_policy=resource_access_policy,
            )
            for svc in Service.objects.filter(organization=organization)
        )
        or any(
            has_permission(
                actor,
                permission_code,
                organization,
                resource=env.service,
                environment=env,
                resource_access_policy=resource_access_policy,
            )
            for env in Environment.objects.select_related("service").filter(
                service__organization=organization
            )
        )
    )
    if not allowed_any:
        raise PermissionDenied(
            detail=f"Missing required permission '{permission_code}'.",
            code="permission_denied",
        )


def _validate_and_resolve_assignee(
    *,
    organization: Organization,
    service: Service,
    environment: Environment | None,
    assignee_membership_id: uuid.UUID,
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> OrganizationMembership:
    """Validate assignee belongs to organization, is active/verified, and holds incident.view."""
    membership = (
        OrganizationMembership.objects.select_related("user")
        .filter(organization=organization, pk=assignee_membership_id)
        .first()
    )
    if membership is None:
        raise ValidationError(
            {"assigned_membership_id": ["Assignee membership does not belong to this organization."]},
            code="invalid_assignee_membership",
        )
    if membership.status != OrganizationMembership.Status.ACTIVE:
        raise ValidationError(
            {"assigned_membership_id": ["Assignee membership must be active."]},
            code="inactive_assignee_membership",
        )
    target_user = membership.user
    if not is_account_eligible_for_auth(target_user) or not target_user.is_email_verified:
        raise ValidationError(
            {"assigned_membership_id": ["Assignee user account must be active and email-verified."]},
            code="ineligible_assignee_account",
        )
    if not has_permission(
        target_user,
        "incident.view",
        organization,
        resource=service,
        environment=environment,
        resource_access_policy=resource_access_policy,
    ):
        raise ValidationError(
            {
                "assigned_membership_id": [
                    "Assignee lacks 'incident.view' access for this service/environment scope."
                ]
            },
            code="assignee_lacks_scope_access",
        )
    return membership


# ---------------------------------------------------------------------------
# Alert-to-Incident Automated Correlation (called inside Alert evaluation tx)
# ---------------------------------------------------------------------------


def correlate_alert_to_incident(
    *,
    alert: Alert,
    rule: AlertRule,
    triggered_at: datetime | None = None,
    in_cooldown: bool = False,
) -> Incident | None:
    """Correlate a qualifying Alert into an active Incident or create a new OPEN Incident.

    Invariants:
    - Called inside an active transaction where Organization, Service, Environment,
      AlertRule, and Alert are already locked in canonical order.
    - Correlates only qualifying severities (warning, error, critical).
    - Never silently reopens RESOLVED or CLOSED incidents: when no active
      (OPEN/ACKNOWLEDGED/INVESTIGATING) incident matches the correlation key, a new
      OPEN incident is created atomically via `uniq_active_incident_correlation_key`.
    """
    if alert.severity not in ALERT_CORRELATION_SEVERITIES:
        return None

    now = timezone.now()
    detected_at = triggered_at or alert.last_detected_at or now
    corr_key = compute_incident_correlation_key(
        organization_id=alert.organization_id,
        service_id=alert.service_id,
        environment_id=alert.environment_id,
        rule_id=rule.id,
        monitoring_module=alert.monitoring_module,
        alert_fingerprint=alert.fingerprint,
    )

    active_incident = (
        Incident.objects.select_for_update(of=("self",), no_key=True)
        .filter(
            organization_id=alert.organization_id,
            service_id=alert.service_id,
            correlation_key=corr_key,
            status__in=Incident.ACTIVE_STATUSES,
        )
        .first()
    )

    if active_incident is not None:
        link = (
            IncidentAlert.objects.select_for_update(of=("self",), no_key=True)
            .filter(incident=active_incident, alert=alert)
            .first()
        )
        is_new_link = link is None
        should_increment = is_new_link or link.last_correlated_occurrence_count < alert.occurrence_count
        if not should_increment:
            return active_incident

        new_last_alert = (
            max(active_incident.last_alert_at, detected_at)
            if active_incident.last_alert_at is not None
            else detected_at
        )
        update_kwargs: dict[str, Any] = {
            "occurrence_count": F("occurrence_count") + 1,
            "last_alert_at": new_last_alert,
            "updated_at": now,
        }
        if _SEVERITY_RANK.get(alert.severity, 0) > _SEVERITY_RANK.get(active_incident.severity, 0):
            update_kwargs["severity"] = alert.severity
            derived_pri = default_priority_for_severity(alert.severity)
            if _PRIORITY_RANK.get(derived_pri, 0) > _PRIORITY_RANK.get(active_incident.priority, 0):
                update_kwargs["priority"] = derived_pri

        Incident.objects.filter(pk=active_incident.pk).update(**update_kwargs)
        active_incident.refresh_from_db()

        if link is None:
            IncidentAlert.objects.create(
                organization=active_incident.organization,
                incident=active_incident,
                alert=alert,
                correlated_at=detected_at,
                is_primary=False,
                last_correlated_occurrence_count=alert.occurrence_count,
            )
        else:
            IncidentAlert.objects.filter(pk=link.pk).update(
                correlated_at=detected_at,
                last_correlated_occurrence_count=alert.occurrence_count,
                updated_at=now,
            )

        if is_new_link or not in_cooldown:
            _record_timeline_event(
                organization=active_incident.organization,
                incident=active_incident,
                event_type=IncidentTimelineEvent.EventType.ALERT_CORRELATED,
                summary=f"Correlated alert '{alert.title}' (occurrence #{alert.occurrence_count}).",
                metadata={
                    "alert_id": str(alert.id),
                    "rule_id": str(rule.id),
                    "alert_occurrence_count": alert.occurrence_count,
                    "incident_occurrence_count": active_incident.occurrence_count,
                    "severity": alert.severity,
                },
                occurred_at=now,
            )
        evaluate_incident_correlation_and_rca(
            incident=active_incident,
            trigger_reason="alert_correlated",
            record_timeline_on_change=False,
        )
        if is_new_link:
            refresh_connected_incidents_for_signal(
                organization=active_incident.organization,
                source_incident=active_incident,
            )
        return active_incident

    new_incident = Incident(
        organization=alert.organization,
        service=alert.service,
        environment=alert.environment,
        monitoring_module=alert.monitoring_module,
        title=alert.title,
        description=alert.description,
        severity=alert.severity,
        priority=default_priority_for_severity(alert.severity),
        status=Incident.Status.OPEN,
        source_alert=alert,
        source_rule=rule,
        correlation_key=corr_key,
        occurrence_count=1,
        first_detected_at=alert.first_detected_at,
        last_alert_at=detected_at,
    )
    try:
        new_incident.full_clean()
        with transaction.atomic():
            new_incident.save()
        created_new = True
    except IntegrityError:
        created_new = False
        new_incident = (
            Incident.objects.select_for_update(of=("self",), no_key=True)
            .get(
                organization_id=alert.organization_id,
                service_id=alert.service_id,
                correlation_key=corr_key,
                status__in=Incident.ACTIVE_STATUSES,
            )
        )

    if created_new:
        IncidentAlert.objects.create(
            organization=new_incident.organization,
            incident=new_incident,
            alert=alert,
            correlated_at=detected_at,
            is_primary=True,
            last_correlated_occurrence_count=alert.occurrence_count,
        )
        _record_timeline_event(
            organization=new_incident.organization,
            incident=new_incident,
            event_type=IncidentTimelineEvent.EventType.INCIDENT_CREATED,
            summary=f"Incident opened automatically from alert '{alert.title}'.",
            metadata={
                "source": "alert_correlation",
                "alert_id": str(alert.id),
                "rule_id": str(rule.id),
                "severity": new_incident.severity,
                "service_id": str(new_incident.service_id),
                "environment_id": str(new_incident.environment_id) if new_incident.environment_id else None,
            },
            occurred_at=now,
        )
        record_authorization_audit(
            organization=new_incident.organization,
            actor=None,
            action="incident.auto_created",
            target_type="incident",
            target_id=new_incident.id,
            metadata={
                "alert_id": str(alert.id),
                "rule_id": str(rule.id),
                "service_id": str(new_incident.service_id),
                "environment_id": str(new_incident.environment_id) if new_incident.environment_id else None,
                "severity": new_incident.severity,
            },
        )
        evaluate_incident_correlation_and_rca(
            incident=new_incident,
            trigger_reason="alert_correlated",
            record_timeline_on_change=False,
        )
        refresh_connected_incidents_for_signal(
            organization=new_incident.organization,
            source_incident=new_incident,
        )
        return new_incident

    # Concurrency race lost to another worker: update winner cleanly.
    existing_link = (
        IncidentAlert.objects.select_for_update(of=("self",), no_key=True)
        .filter(incident=new_incident, alert=alert)
        .first()
    )
    if existing_link is None or existing_link.last_correlated_occurrence_count < alert.occurrence_count:
        new_last_alert = (
            max(new_incident.last_alert_at, detected_at)
            if new_incident.last_alert_at is not None
            else detected_at
        )
        race_update_kwargs: dict[str, Any] = {
            "occurrence_count": F("occurrence_count") + 1,
            "last_alert_at": new_last_alert,
            "updated_at": now,
        }
        if _SEVERITY_RANK.get(alert.severity, 0) > _SEVERITY_RANK.get(new_incident.severity, 0):
            race_update_kwargs["severity"] = alert.severity
        Incident.objects.filter(pk=new_incident.pk).update(**race_update_kwargs)
        new_incident.refresh_from_db()
        if existing_link is None:
            IncidentAlert.objects.create(
                organization=new_incident.organization,
                incident=new_incident,
                alert=alert,
                correlated_at=detected_at,
                is_primary=False,
                last_correlated_occurrence_count=alert.occurrence_count,
            )
        else:
            IncidentAlert.objects.filter(pk=existing_link.pk).update(
                correlated_at=detected_at,
                last_correlated_occurrence_count=alert.occurrence_count,
                updated_at=now,
            )
        _record_timeline_event(
            organization=new_incident.organization,
            incident=new_incident,
            event_type=IncidentTimelineEvent.EventType.ALERT_CORRELATED,
            summary=f"Correlated alert '{alert.title}' (occurrence #{alert.occurrence_count}).",
            metadata={
                "alert_id": str(alert.id),
                "rule_id": str(rule.id),
                "alert_occurrence_count": alert.occurrence_count,
                "incident_occurrence_count": new_incident.occurrence_count,
                "severity": alert.severity,
            },
            occurred_at=now,
        )
        evaluate_incident_correlation_and_rca(
            incident=new_incident,
            trigger_reason="alert_correlated",
            record_timeline_on_change=False,
        )
        refresh_connected_incidents_for_signal(
            organization=new_incident.organization,
            source_incident=new_incident,
        )
    return new_incident


# ---------------------------------------------------------------------------
# Incident Query, Creation & Lifecycle Services
# ---------------------------------------------------------------------------


def assert_can_create_incident(
    *,
    organization: Organization,
    actor: User,
    service_id: uuid.UUID,
    environment_id: uuid.UUID | None = None,
    correlation_id: str = "",
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> tuple[Service, Environment | None, OrganizationMembership]:
    """Enforce incident.create authorization on target scope before input validation."""
    service, environment = _resolve_target_scope(
        organization=organization,
        service_id=service_id,
        environment_id=environment_id,
    )
    try:
        actor_membership = require_permission(
            actor,
            "incident.create",
            organization,
            resource=service,
            environment=environment,
            require_operational=True,
            resource_access_policy=resource_access_policy,
        )
    except PermissionDenied as exc:
        _record_denied_if_active_member(
            organization=organization,
            actor=actor,
            action="incident.create_denied",
            target_type="service",
            target_id=service.id,
            correlation_id=correlation_id,
            exc=exc,
            extra_metadata={
                "environment_id": str(environment.id) if environment else None,
            },
        )
        raise
    return service, environment, actor_membership


def list_incidents(
    *,
    organization: Organization,
    actor: User,
    service_id: uuid.UUID | None = None,
    environment_id: uuid.UUID | None = None,
    monitoring_module: str | None = None,
    status_filter: str | None = None,
    severity: str | None = None,
    priority: str | None = None,
    assignee_membership_id: uuid.UUID | None = None,
    search: str | None = None,
    since: datetime | None = None,
    until: datetime | None = None,
    ordering: str | None = None,
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> list[Incident]:
    """List Incident records authorized for actor within organization."""
    membership = OrganizationMembership.objects.filter(
        organization=organization,
        user=actor,
        status=OrganizationMembership.Status.ACTIVE,
    ).first()
    if membership is None:
        raise Http404("Organization not found.")

    filter_service: Service | None = None
    filter_env: Environment | None = None
    if service_id is not None:
        filter_service = Service.objects.filter(organization=organization, pk=service_id).first()
        if filter_service is None:
            raise Http404("Service not found.")

    if environment_id is not None:
        filter_env = (
            Environment.objects.select_related("service")
            .filter(pk=environment_id, service__organization=organization)
            .first()
        )
        if filter_env is None:
            raise Http404("Environment not found.")
        if filter_service is not None and filter_env.service_id != filter_service.id:
            raise ValidationError(
                {"environment_id": ["Environment does not belong to the specified service."]},
                code="environment_service_mismatch",
            )
        if filter_service is None:
            filter_service = filter_env.service

    order_key = (ordering or "-created_at").strip()
    if order_key not in _ALLOWED_INCIDENT_ORDERINGS:
        raise ValidationError(
            {"ordering": [f"Unsupported ordering '{order_key}'."]},
            code="invalid_ordering",
        )

    qs = (
        Incident.objects.select_related(
            "organization",
            "service",
            "environment",
            "assigned_to",
            "assigned_membership",
            "source_alert",
            "source_rule",
            "post_incident_review",
        )
        .prefetch_related("affected_services__service")
        .filter(organization=organization)
        .annotate(
            _severity_rank=_SEVERITY_ORDER_EXPR,
            _priority_rank=_PRIORITY_ORDER_EXPR,
            _status_priority=_STATUS_PRIORITY_EXPR,
            _linked_alert_count=Count("alert_links", distinct=True),
        )
        .order_by(*_ALLOWED_INCIDENT_ORDERINGS[order_key])
    )
    if filter_service is not None:
        qs = qs.filter(service=filter_service)
    if filter_env is not None:
        qs = qs.filter(environment=filter_env)
    if monitoring_module:
        try:
            normalized_mod = normalize_canonical_module_code(monitoring_module)
        except DjangoValidationError as exc:
            _raise_drf_validation(exc)
            raise
        qs = qs.filter(monitoring_module=normalized_mod)
    if status_filter:
        normalized_status = status_filter.strip().lower()
        if normalized_status not in Incident.Status.values:
            raise ValidationError({"status": [f"Unsupported status '{status_filter}'."]})
        qs = qs.filter(status=normalized_status)
    if severity:
        normalized_severity = severity.strip().lower()
        if normalized_severity not in LogEvent.Severity.values:
            raise ValidationError({"severity": [f"Unsupported severity '{severity}'."]})
        qs = qs.filter(severity=normalized_severity)
    if priority:
        normalized_priority = _normalize_priority(priority)
        qs = qs.filter(priority=normalized_priority)
    if assignee_membership_id is not None:
        qs = qs.filter(assigned_membership_id=assignee_membership_id)
    if since is not None:
        qs = qs.filter(created_at__gte=since)
    if until is not None:
        qs = qs.filter(created_at__lte=until)
    if search and search.strip():
        q = search.strip()
        qs = qs.filter(
            Q(title__icontains=q)
            | Q(description__icontains=q)
            | Q(service__name__icontains=q)
            | Q(service__slug__icontains=q)
        )

    candidates = list(qs)
    perm_cache: dict[tuple[uuid.UUID | None, uuid.UUID | None], bool] = {}

    def _can_view_inc(inc: Incident) -> bool:
        key = (inc.service_id, inc.environment_id)
        allowed = perm_cache.get(key)
        if allowed is None:
            allowed = has_permission(
                actor,
                "incident.view",
                organization,
                resource=inc.service,
                environment=inc.environment,
                resource_access_policy=resource_access_policy,
            )
            perm_cache[key] = allowed
        return allowed

    visible = [inc for inc in candidates if _can_view_inc(inc)]

    if not visible:
        _assert_any_scope_permission(
            actor=actor,
            organization=organization,
            permission_code="incident.view",
            filter_service=filter_service,
            filter_env=filter_env,
            resource_access_policy=resource_access_policy,
        )

    return visible


def create_incident(
    *,
    organization: Organization,
    actor: User,
    service_id: uuid.UUID,
    title: str,
    description: str = "",
    environment_id: uuid.UUID | None = None,
    monitoring_module: str = CanonicalModule.SOFTWARE,
    severity: str = LogEvent.Severity.ERROR,
    priority: str | None = None,
    source_alert_id: uuid.UUID | None = None,
    assigned_membership_id: uuid.UUID | None = None,
    correlation_id: str = "",
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> Incident:
    """Create a manual Incident with strict RBAC, lifecycle, and assignee checks."""
    resolved_priority = (
        _normalize_priority(priority)
        if priority is not None and str(priority).strip()
        else default_priority_for_severity(severity)
    )
    service, environment, actor_membership = assert_can_create_incident(
        organization=organization,
        actor=actor,
        service_id=service_id,
        environment_id=environment_id,
        correlation_id=correlation_id,
        resource_access_policy=resource_access_policy,
    )

    if assigned_membership_id is not None:
        try:
            require_permission(
                actor,
                "incident.assign",
                organization,
                resource=service,
                environment=environment,
                require_operational=True,
                resource_access_policy=resource_access_policy,
            )
        except PermissionDenied as exc:
            _record_denied_if_active_member(
                organization=organization,
                actor=actor,
                action="incident.assign_denied",
                target_type="service",
                target_id=service.id,
                correlation_id=correlation_id,
                exc=exc,
            )
            raise

    with transaction.atomic():
        locked_org = Organization.objects.select_for_update(no_key=True).get(pk=organization.pk)
        locked_svc = Service.objects.select_for_update(no_key=True).get(pk=service.pk)
        locked_env = (
            Environment.objects.select_for_update(no_key=True).get(pk=environment.pk)
            if environment is not None
            else None
        )
        if not locked_org.is_operational:
            raise PermissionDenied(
                detail="Organization is not operational.",
                code="organization_not_operational",
            )
        if locked_svc.is_archived:
            raise ValidationError(
                {"service_id": ["Cannot create incidents for an archived service."]},
                code="service_archived",
            )
        if locked_env is not None and locked_env.is_archived:
            raise ValidationError(
                {"environment_id": ["Cannot create incidents for an archived environment."]},
                code="environment_archived",
            )

        linked_alert: Alert | None = None
        if source_alert_id is not None:
            linked_alert = (
                Alert.objects.select_for_update(of=("self",), no_key=True)
                .select_related("service", "environment", "rule")
                .filter(organization=locked_org, pk=source_alert_id)
                .first()
            )
            if linked_alert is None:
                raise Http404("Source alert not found.")
            if linked_alert.service_id != locked_svc.id:
                raise ValidationError(
                    {"source_alert_id": ["Source alert must belong to the target service."]},
                    code="alert_service_mismatch",
                )
            if (
                locked_env is not None
                and linked_alert.environment_id is not None
                and linked_alert.environment_id != locked_env.id
            ):
                raise ValidationError(
                    {"source_alert_id": ["Source alert must match the target environment."]},
                    code="alert_environment_mismatch",
                )
            require_permission(
                actor,
                "alerts.view",
                locked_org,
                resource=linked_alert.service,
                environment=linked_alert.environment,
                resource_access_policy=resource_access_policy,
            )

        assignee_membership: OrganizationMembership | None = None
        if assigned_membership_id is not None:
            assignee_membership = _validate_and_resolve_assignee(
                organization=locked_org,
                service=locked_svc,
                environment=locked_env,
                assignee_membership_id=assigned_membership_id,
                resource_access_policy=resource_access_policy,
            )

        now = timezone.now()
        incident = Incident(
            organization=locked_org,
            service=locked_svc,
            environment=locked_env,
            monitoring_module=monitoring_module,
            title=title,
            description=description,
            severity=severity,
            priority=resolved_priority,
            status=Incident.Status.OPEN,
            source_alert=linked_alert,
            source_rule=linked_alert.rule if linked_alert else None,
            occurrence_count=linked_alert.occurrence_count if linked_alert else 1,
            first_detected_at=linked_alert.first_detected_at if linked_alert else now,
            last_alert_at=linked_alert.last_detected_at if linked_alert else None,
            created_by=actor,
            created_by_membership=actor_membership,
            assigned_to=assignee_membership.user if assignee_membership else None,
            assigned_membership=assignee_membership,
        )
        try:
            incident.full_clean()
            incident.save()
        except DjangoValidationError as exc:
            _raise_drf_validation(exc)

        if linked_alert is not None:
            IncidentAlert.objects.create(
                organization=locked_org,
                incident=incident,
                alert=linked_alert,
                correlated_at=linked_alert.last_detected_at,
                is_primary=True,
                last_correlated_occurrence_count=linked_alert.occurrence_count,
            )

        _record_timeline_event(
            organization=locked_org,
            incident=incident,
            actor=actor,
            actor_membership=actor_membership,
            event_type=IncidentTimelineEvent.EventType.INCIDENT_CREATED,
            summary=f"Incident created by {actor.email}: {incident.title}",
            metadata={
                "source": "manual",
                "service_id": str(locked_svc.id),
                "environment_id": str(locked_env.id) if locked_env else None,
                "severity": incident.severity,
                "source_alert_id": str(linked_alert.id) if linked_alert else None,
            },
            occurred_at=now,
        )
        if assignee_membership is not None:
            _record_timeline_event(
                organization=locked_org,
                incident=incident,
                actor=actor,
                actor_membership=actor_membership,
                event_type=IncidentTimelineEvent.EventType.ASSIGNMENT_CHANGED,
                summary=f"Assigned to {assignee_membership.user.email}.",
                metadata={
                    "assigned_to_user_id": str(assignee_membership.user_id),
                    "assigned_membership_id": str(assignee_membership.id),
                },
                occurred_at=now,
            )

        record_authorization_audit(
            organization=locked_org,
            actor=actor,
            action="incident.created",
            target_type="incident",
            target_id=incident.id,
            correlation_id=correlation_id,
            metadata={
                "service_id": str(locked_svc.id),
                "environment_id": str(locked_env.id) if locked_env else None,
                "severity": incident.severity,
                "actor_membership_id": str(actor_membership.id),
                "assigned_membership_id": str(assignee_membership.id) if assignee_membership else None,
            },
        )
        evaluate_incident_correlation_and_rca(
            incident=incident,
            trigger_reason="incident_created",
            actor=actor,
            record_timeline_on_change=False,
        )
        refresh_connected_incidents_for_signal(
            organization=locked_org,
            source_incident=incident,
        )
        return incident


def get_incident(
    *,
    organization: Organization,
    actor: User,
    incident_id: uuid.UUID,
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> Incident:
    """Retrieve a single Incident scoped to organization after RBAC verification."""
    incident = (
        Incident.objects.select_related(
            "organization",
            "service",
            "service__owner_team",
            "environment",
            "assigned_to",
            "assigned_membership",
            "source_alert",
            "source_rule",
            "created_by",
            "acknowledged_by",
            "investigating_started_by",
            "resolved_by",
            "closed_by",
            "post_incident_review",
        )
        .prefetch_related("affected_services__service")
        .annotate(_linked_alert_count=Count("alert_links", distinct=True))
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
    return incident


_SAFE_CONTEXT_TOKEN_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:-]{1,127}$")
_ALLOWED_INVESTIGATION_RANGES = frozenset({"15m", "1h", "6h", "24h", "7d"})
_TIMELINE_NOTE_TYPES = frozenset({IncidentTimelineEvent.EventType.NOTE_ADDED})
_TIMELINE_EVIDENCE_TYPES = frozenset(
    {
        IncidentTimelineEvent.EventType.EVIDENCE_ATTACHED,
        IncidentTimelineEvent.EventType.EVIDENCE_REMOVED,
    }
)


def classify_timeline_actor_kind(event: IncidentTimelineEvent) -> str:
    """Classify the real origin of a timeline event without fabricating identities."""
    if event.actor_id is not None:
        return "user"
    meta = event.metadata if isinstance(event.metadata, dict) else {}
    raw_kind = str(meta.get("actor_kind") or "").strip().lower()
    if raw_kind == "external":
        return "external"
    return "system"


def list_incident_timeline(
    *,
    organization: Organization,
    actor: User,
    incident_id: uuid.UUID,
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> list[IncidentTimelineEvent]:
    """Return chronological timeline events for a permitted Incident with deterministic tiebreaker."""
    incident = get_incident(
        organization=organization,
        actor=actor,
        incident_id=incident_id,
        resource_access_policy=resource_access_policy,
    )
    require_permission(
        actor,
        "incident.timeline.view",
        organization,
        resource=incident.service,
        environment=incident.environment,
        resource_access_policy=resource_access_policy,
    )
    from apps.incidents.outbox import INTERNAL_OUTBOX_EVENT_KINDS

    return list(
        IncidentTimelineEvent.objects.select_related("actor", "actor_membership")
        .filter(organization=organization, incident=incident)
        .exclude(
            Q(event_type=IncidentTimelineEvent.EventType.NOTE_ADDED)
            & Q(metadata__has_key="event_kind")
            & Q(metadata__event_kind__in=list(INTERNAL_OUTBOX_EVENT_KINDS))
        )
        .order_by("occurred_at", "created_at", "id")
    )


def list_incident_timeline_page(
    *,
    organization: Organization,
    actor: User,
    incident_id: uuid.UUID,
    limit: int = 50,
    offset: int = 0,
    event_type: str | None = None,
    event_group: str | None = None,
    actor_kind: str | None = None,
    include_internal_outbox: bool = False,
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> dict[str, Any]:
    """Return bounded, deterministically ordered timeline page for a permitted Incident."""
    bounded_limit = max(1, min(int(limit), 100))
    bounded_offset = max(0, int(offset))

    incident = get_incident(
        organization=organization,
        actor=actor,
        incident_id=incident_id,
        resource_access_policy=resource_access_policy,
    )
    require_permission(
        actor,
        "incident.timeline.view",
        organization,
        resource=incident.service,
        environment=incident.environment,
        resource_access_policy=resource_access_policy,
    )

    qs = (
        IncidentTimelineEvent.objects.select_related("actor", "actor_membership")
        .filter(organization=organization, incident=incident)
        .order_by("occurred_at", "created_at", "id")
    )
    if not include_internal_outbox:
        from apps.incidents.outbox import INTERNAL_OUTBOX_EVENT_KINDS

        qs = qs.exclude(
            Q(event_type=IncidentTimelineEvent.EventType.NOTE_ADDED)
            & Q(metadata__has_key="event_kind")
            & Q(metadata__event_kind__in=list(INTERNAL_OUTBOX_EVENT_KINDS))
        )
    cleaned_type = (event_type or "").strip()
    if cleaned_type:
        if cleaned_type not in IncidentTimelineEvent.EventType.values:
            raise ValidationError({"event_type": [f"Unsupported event_type '{cleaned_type}'."]})
        qs = qs.filter(event_type=cleaned_type)

    cleaned_group = (event_group or "").strip().lower()
    if cleaned_group == "notes":
        qs = qs.filter(event_type__in=list(_TIMELINE_NOTE_TYPES))
    elif cleaned_group == "evidence":
        qs = qs.filter(event_type__in=list(_TIMELINE_EVIDENCE_TYPES))
    elif cleaned_group == "system":
        qs = qs.filter(actor__isnull=True)
    elif cleaned_group == "user":
        qs = qs.filter(actor__isnull=False)
    elif cleaned_group and cleaned_group != "all":
        raise ValidationError({"event_group": [f"Unsupported event_group '{cleaned_group}'."]})

    cleaned_actor_kind = (actor_kind or "").strip().lower()
    if cleaned_actor_kind == "user":
        qs = qs.filter(actor__isnull=False)
    elif cleaned_actor_kind in {"system", "external"}:
        qs = qs.filter(actor__isnull=True)
    elif cleaned_actor_kind:
        raise ValidationError({"actor_kind": [f"Unsupported actor_kind '{cleaned_actor_kind}'."]})

    total = qs.count()
    if cleaned_actor_kind in {"system", "external"}:
        matched = [
            ev
            for ev in qs
            if classify_timeline_actor_kind(ev) == cleaned_actor_kind
        ]
        total = len(matched)
        results = matched[bounded_offset : bounded_offset + bounded_limit]
    else:
        results = list(qs[bounded_offset : bounded_offset + bounded_limit])

    return {
        "results": results,
        "total": total,
        "limit": bounded_limit,
        "offset": bounded_offset,
        "has_more": (bounded_offset + len(results)) < total,
    }


def list_incident_alerts(
    *,
    organization: Organization,
    actor: User,
    incident_id: uuid.UUID,
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> list[Alert]:
    """Return Alerts correlated with a permitted Incident (never exposing raw payloads)."""
    incident = get_incident(
        organization=organization,
        actor=actor,
        incident_id=incident_id,
        resource_access_policy=resource_access_policy,
    )
    links = list(
        IncidentAlert.objects.select_related(
            "alert",
            "alert__service",
            "alert__environment",
            "alert__rule",
            "alert__last_log_event",
            "alert__last_metric_point__series",
        )
        .prefetch_related(
            "alert__incident_links__incident",
            "alert__incident_links__incident__service",
            "alert__incident_links__incident__environment",
        )
        .filter(organization=organization, incident=incident)
        .order_by("-is_primary", "-correlated_at")
    )
    perm_cache: dict[tuple[uuid.UUID | None, uuid.UUID | None], bool] = {}

    def _can_view_alert(alert: Alert) -> bool:
        key = (alert.service_id, alert.environment_id)
        allowed = perm_cache.get(key)
        if allowed is None:
            allowed = has_permission(
                actor,
                "incident.view",
                organization,
                resource=alert.service,
                environment=alert.environment,
                resource_access_policy=resource_access_policy,
            )
            perm_cache[key] = allowed
        return allowed

    return [link.alert for link in links if _can_view_alert(link.alert)]


def get_incident_evidence_and_health_context(
    *,
    organization: Organization,
    actor: User,
    incident_id: uuid.UUID,
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> dict[str, Any]:
    """Return safe normalized LogEvent / MetricSeries evidence and Service health context.

    Strictly omits RawTelemetryRecord payloads, secrets, and unpermitted restricted environments.
    """
    incident = get_incident(
        organization=organization,
        actor=actor,
        incident_id=incident_id,
        resource_access_policy=resource_access_policy,
    )
    service = incident.service

    permitted_envs: list[Environment]
    if incident.environment is not None:
        permitted_envs = [incident.environment]
    else:
        permitted_envs = [
            env
            for env in Environment.objects.select_related("service").filter(service=service)
            if has_permission(
                actor,
                "incident.view",
                organization,
                resource=service,
                environment=env,
                resource_access_policy=resource_access_policy,
            )
        ]
    permitted_env_ids = [env.id for env in permitted_envs]

    window_end = incident.resolved_at or timezone.now()
    log_events: list[LogEvent] = []
    metric_series_entries: list[dict[str, Any]] = []
    if permitted_env_ids:
        log_events = list(
            LogEvent.objects.select_related("service", "environment")
            .filter(
                organization=organization,
                service=service,
                environment_id__in=permitted_env_ids,
                occurred_at__lte=window_end,
            )
            .order_by("-occurred_at", "-created_at")[:25]
        )
        series_list = list(
            MetricSeries.objects.select_related("service", "environment")
            .filter(
                organization=organization,
                service=service,
                environment_id__in=permitted_env_ids,
            )
            .order_by("-last_point_at", "name")[:10]
        )
        for idx, series in enumerate(series_list):
            points = (
                list(
                    MetricPoint.objects.filter(series=series, timestamp__lte=window_end)
                    .order_by("-timestamp", "-created_at")[:10]
                )
                if idx < 4
                else []
            )
            metric_series_entries.append({"series": series, "recent_points": points})

    integrations_qs = ServiceIntegration.objects.select_related("definition", "environment").filter(
        organization=organization,
        service=service,
    )
    if permitted_env_ids:
        integrations_qs = integrations_qs.filter(environment_id__in=permitted_env_ids)
    else:
        integrations_qs = integrations_qs.none()

    active_alerts_count = (
        Alert.objects.filter(
            organization=organization,
            service=service,
            status__in=Alert.ACTIVE_STATUSES,
        )
        .filter(Q(environment__isnull=True) | Q(environment_id__in=permitted_env_ids))
        .count()
    )
    active_incidents_count = (
        Incident.objects.filter(
            organization=organization,
            service=service,
            status__in=Incident.ACTIVE_STATUSES,
        )
        .filter(Q(environment__isnull=True) | Q(environment_id__in=permitted_env_ids))
        .count()
    )

    def _can_inspect_connected_service(candidate: Service) -> bool:
        if candidate.id == service.id:
            return True
        return any(
            has_permission(
                actor,
                perm,
                organization,
                resource=candidate,
                resource_access_policy=resource_access_policy,
            )
            for perm in ("dependency.view", "dependency.analyze", "service.view", "incident.view")
        )

    outgoing_deps = list(
        ServiceDependency.objects.select_related("target_service")
        .filter(
            source_service=service,
            target_service__organization=organization,
            status=ServiceDependency.Status.ACTIVE,
        )
        .order_by("target_service__name")
    )
    incoming_deps = list(
        ServiceDependency.objects.select_related("source_service")
        .filter(
            target_service=service,
            source_service__organization=organization,
            status=ServiceDependency.Status.ACTIVE,
        )
        .order_by("source_service__name")
    )

    visible_dep_services = [
        svc
        for svc in Service.objects.filter(organization=organization).order_by("name")
        if _can_inspect_connected_service(svc)
    ]
    visible_dep_ids = {svc.id for svc in visible_dep_services}
    visible_dep_map = {svc.id: svc for svc in visible_dep_services}
    visible_active_edges = list(
        ServiceDependency.objects.select_related("source_service", "target_service")
        .filter(
            source_service__organization=organization,
            target_service__organization=organization,
            status=ServiceDependency.Status.ACTIVE,
            source_service_id__in=visible_dep_ids,
            target_service_id__in=visible_dep_ids,
        )
        .order_by("source_service__name", "target_service__name")
    )
    dep_permitted_envs: dict[uuid.UUID, list[uuid.UUID]] = {sid: [] for sid in visible_dep_ids}
    for env in Environment.objects.filter(service_id__in=visible_dep_ids):
        dep_svc = visible_dep_map.get(env.service_id)
        if dep_svc is not None and has_permission(
            actor,
            "incident.view",
            organization,
            resource=dep_svc,
            environment=env,
            resource_access_policy=resource_access_policy,
        ):
            dep_permitted_envs[dep_svc.id].append(env.id)

    dep_health_map = compute_services_health_map(
        organization=organization,
        services=visible_dep_services,
        actor=actor,
        resource_access_policy=resource_access_policy,
    )
    dependency_impact = analyze_service_impact(
        organization=organization,
        target_service=service,
        visible_services=visible_dep_services,
        visible_active_edges=visible_active_edges,
        health_map=dep_health_map,
        permitted_env_ids_by_svc=dep_permitted_envs,
        incident=incident,
        max_depth=6,
        actor=actor,
        resource_access_policy=resource_access_policy,
    )

    confirmed_evidence = _serialize_confirmed_evidence_for_incident(
        organization=organization,
        actor=actor,
        incident=incident,
        resource_access_policy=resource_access_policy,
    )
    candidate_classifications: dict[str, dict[str, Any]] = {}
    for ev in log_events:
        attrs = ev.attributes if isinstance(ev.attributes, dict) else {}
        trace_id = str(attrs.get("trace_id") or "").strip()
        request_id = str(attrs.get("request_id") or "").strip()
        correlation_id = str(attrs.get("correlation_id") or "").strip()
        if trace_id or request_id or correlation_id:
            candidate_classifications[str(ev.id)] = {
                "confidence_class": "identifier_correlation",
                "is_confirmed": False,
                "reason": "explicit_identifier_present",
                "trace_id": trace_id or None,
                "request_id": request_id or None,
                "correlation_id": correlation_id or None,
            }
        else:
            candidate_classifications[str(ev.id)] = {
                "confidence_class": "time_window_service_overlap",
                "is_confirmed": False,
                "reason": "time_window_service_overlap",
                "trace_id": None,
                "request_id": None,
                "correlation_id": None,
            }

    return {
        "incident": incident,
        "log_events": log_events,
        "metric_series": metric_series_entries,
        "confirmed_evidence": confirmed_evidence,
        "candidate_classifications": candidate_classifications,
        "service_health": {
            "service_id": service.id,
            "service_name": service.name,
            "service_slug": service.slug,
            "service_type": service.service_type,
            "criticality": service.criticality,
            "lifecycle_status": service.lifecycle_status,
            "owner_team_name": service.owner_team.name if service.owner_team_id else None,
            "environment": (
                {
                    "id": incident.environment.id,
                    "name": incident.environment.name,
                    "slug": incident.environment.slug,
                    "environment_type": incident.environment.environment_type,
                    "is_restricted": incident.environment.is_restricted,
                    "lifecycle_status": incident.environment.lifecycle_status,
                }
                if incident.environment is not None
                else None
            ),
            "active_alerts_count": active_alerts_count,
            "active_incidents_count": active_incidents_count,
            "integrations": [
                {
                    "id": it.id,
                    "name": it.name,
                    "definition_code": it.definition.code,
                    "environment_slug": it.environment.slug,
                    "status": it.status,
                    "health_state": it.get_health_state(),
                    "last_success_at": it.last_success_at,
                    "last_failure_at": it.last_failure_at,
                    "last_error_code": it.last_error_code,
                    "last_error_summary": it.last_error_summary,
                }
                for it in integrations_qs
            ],
            "dependencies": {
                "depends_on": [
                    {
                        "service_id": dep.target_service_id,
                        "service_name": dep.target_service.name,
                        "service_slug": dep.target_service.slug,
                        "lifecycle_status": dep.target_service.lifecycle_status,
                        "dependency_type": dep.dependency_type,
                        "protocol": dep.protocol,
                        "source_mode": dep.source_mode,
                    }
                    for dep in outgoing_deps
                ],
                "depended_on_by": [
                    {
                        "service_id": dep.source_service_id,
                        "service_name": dep.source_service.name,
                        "service_slug": dep.source_service.slug,
                        "lifecycle_status": dep.source_service.lifecycle_status,
                        "dependency_type": dep.dependency_type,
                        "protocol": dep.protocol,
                        "source_mode": dep.source_mode,
                    }
                    for dep in incoming_deps
                ],
            },
            "dependency_impact": dependency_impact,
        },
    }


def _lock_incident_for_mutation(
    *,
    organization: Organization,
    actor: User,
    incident_id: uuid.UUID,
    permission_code: str,
    denied_action: str,
    correlation_id: str = "",
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> tuple[Organization, Service, Environment | None, Incident, OrganizationMembership]:
    """Acquire canonical locks and check RBAC inside an active transaction."""
    locked_org = Organization.objects.select_for_update(no_key=True).get(pk=organization.pk)
    target = (
        Incident.objects.select_related("service", "environment")
        .filter(organization=locked_org, pk=incident_id)
        .first()
    )
    if target is None:
        raise Http404("Incident not found.")

    locked_svc = Service.objects.select_for_update(no_key=True).get(pk=target.service_id)
    locked_env = (
        Environment.objects.select_for_update(no_key=True).get(pk=target.environment_id)
        if target.environment_id is not None
        else None
    )
    incident = (
        Incident.objects.select_for_update(of=("self",), no_key=True)
        .select_related(
            "service",
            "environment",
            "assigned_to",
            "assigned_membership",
            "source_alert",
            "source_rule",
        )
        .get(pk=target.pk)
    )
    actor_membership = require_permission(
        actor,
        permission_code,
        locked_org,
        resource=locked_svc,
        environment=locked_env,
        require_operational=True,
        resource_access_policy=resource_access_policy,
    )
    return locked_org, locked_svc, locked_env, incident, actor_membership


def assert_can_update_incident_metadata(
    *,
    organization: Organization,
    actor: User,
    incident_id: uuid.UUID,
    correlation_id: str = "",
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> None:
    """Enforce incident.update authorization before payload validation on PATCH."""
    incident = (
        Incident.objects.select_related("service", "environment")
        .filter(organization=organization, pk=incident_id)
        .first()
    )
    if incident is None:
        raise Http404("Incident not found.")
    try:
        require_permission(
            actor,
            "incident.update",
            organization,
            resource=incident.service,
            environment=incident.environment,
            require_operational=True,
            resource_access_policy=resource_access_policy,
        )
    except PermissionDenied as exc:
        _record_denied_if_active_member(
            organization=organization,
            actor=actor,
            action="incident.update_denied",
            target_type="incident",
            target_id=incident.id,
            correlation_id=correlation_id,
            exc=exc,
        )
        raise


def update_incident_metadata(
    *,
    organization: Organization,
    actor: User,
    incident_id: uuid.UUID,
    data: dict[str, Any],
    correlation_id: str = "",
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> Incident:
    """Update title/description of a non-closed Incident using incident.update."""
    try:
        with transaction.atomic():
            locked_org, locked_svc, locked_env, incident, actor_membership = _lock_incident_for_mutation(
                organization=organization,
                actor=actor,
                incident_id=incident_id,
                permission_code="incident.update",
                denied_action="incident.update_denied",
                correlation_id=correlation_id,
                resource_access_policy=resource_access_policy,
            )
            if incident.status == Incident.Status.CLOSED:
                raise ValidationError(
                    {"status": ["Closed incidents are immutable and cannot be edited."]},
                    code="incident_closed",
                )

            changed_fields: list[str] = []
            previous_priority = incident.priority
            if "title" in data and data["title"] != incident.title:
                incident.title = data["title"]
                changed_fields.append("title")
            if "description" in data and data["description"] != incident.description:
                incident.description = data["description"]
                changed_fields.append("description")
            if "priority" in data and data["priority"] is not None:
                normalized_pri = _normalize_priority(data["priority"])
                if normalized_pri != incident.priority:
                    incident.priority = normalized_pri
                    changed_fields.append("priority")

            if changed_fields:
                try:
                    incident.full_clean()
                except DjangoValidationError as exc:
                    _raise_drf_validation(exc)
                incident.save(update_fields=[*changed_fields, "updated_at"])
                if "priority" in changed_fields:
                    _record_timeline_event(
                        organization=locked_org,
                        incident=incident,
                        actor=actor,
                        actor_membership=actor_membership,
                        event_type=IncidentTimelineEvent.EventType.PRIORITY_CHANGED,
                        summary=(
                            f"Priority changed from '{previous_priority}' to '{incident.priority}' "
                            f"by {actor.email}."
                        ),
                        metadata={
                            "previous_priority": previous_priority,
                            "new_priority": incident.priority,
                        },
                    )
                if any(f in {"title", "description"} for f in changed_fields):
                    _record_timeline_event(
                        organization=locked_org,
                        incident=incident,
                        actor=actor,
                        actor_membership=actor_membership,
                        event_type=IncidentTimelineEvent.EventType.NOTE_ADDED,
                        summary=f"Incident details updated by {actor.email}.",
                        metadata={"updated_fields": changed_fields},
                    )
                record_authorization_audit(
                    organization=locked_org,
                    actor=actor,
                    action="incident.updated",
                    target_type="incident",
                    target_id=incident.id,
                    correlation_id=correlation_id,
                    metadata={
                        "updated_fields": changed_fields,
                        "service_id": str(locked_svc.id),
                        "environment_id": str(locked_env.id) if locked_env else None,
                        "actor_membership_id": str(actor_membership.id),
                    },
                )
            return incident
    except PermissionDenied as exc:
        _record_denied_if_active_member(
            organization=organization,
            actor=actor,
            action="incident.update_denied",
            target_type="incident",
            target_id=incident_id,
            correlation_id=correlation_id,
            exc=exc,
        )
        raise


_SENSITIVE_CLOSURE_CATEGORIES: frozenset[str] = frozenset(
    {"security", "privacy", "compliance", "hybrid"}
)

_UNIVERSAL_CLOSURE_GATES: frozenset[str] = frozenset(
    {
        "resolution_recorded",
        "required_approvals_complete",
        "no_unresolved_mandatory_control",
        "no_pending_rollback_requirement",
    }
)


def _enforce_incident_closure_gates(
    *,
    organization: Organization,
    incident: Incident,
) -> None:
    """Enforce closure readiness gates inside the close_incident transaction.

    Reuses apps.incidents.soc_operations.evaluate_closure_readiness so gate
    semantics stay consistent between display and enforcement.

    - Universal blockers (all incidents): resolution_recorded,
      required_approvals_complete, no_unresolved_mandatory_control,
      no_pending_rollback_requirement.
    - Full 7-gate enforcement (P1 or security/privacy/compliance/hybrid):
      also enforces required_evidence_available, policy_obligations_evaluated,
      and required_verification_complete.
    """
    from apps.collaboration.models import EvidenceShare
    from apps.incidents.soc_operations import evaluate_closure_readiness
    from apps.policies.governance import ThreeStateResult, normalize_condition_state
    from apps.policies.models import PolicyEvaluation
    from apps.remediation.models import RemediationExecution

    evidence_count = (
        IncidentEvidenceItem.objects.filter(organization=organization, incident=incident).count()
        + EvidenceShare.objects.filter(organization=organization, incident=incident).count()
    )

    eval_qs = PolicyEvaluation.objects.select_related("policy").filter(organization=organization)
    if incident.service_id is not None:
        eval_qs = eval_qs.filter(Q(service_id=incident.service_id) | Q(service_id__isnull=True))
    else:
        eval_qs = eval_qs.filter(service_id__isnull=True)
    if incident.environment_id is not None:
        eval_qs = eval_qs.filter(
            Q(environment_id=incident.environment_id) | Q(environment_id__isnull=True)
        )
    else:
        eval_qs = eval_qs.filter(environment_id__isnull=True)
    eval_qs = eval_qs.order_by("-evaluated_at", "-created_at")

    policy_evaluation_count = 0
    unresolved_mandatory = 0
    for ev in eval_qs.iterator(chunk_size=100):
        policy_evaluation_count += 1
        three_state = (
            ThreeStateResult.INSUFFICIENT_DATA.value
            if ev.evaluation_status == PolicyEvaluation.EvaluationStatus.EVALUATION_ERROR
            else normalize_condition_state(ev.evaluation_status, ev.condition_result).value
        )
        if ev.policy.is_mandatory and three_state in {
            ThreeStateResult.NOT_MET.value,
            ThreeStateResult.INSUFFICIENT_DATA.value,
        }:
            unresolved_mandatory += 1

    exec_qs = RemediationExecution.objects.filter(organization=organization, incident=incident)
    pending_approvals = exec_qs.filter(status=RemediationExecution.Status.PENDING_APPROVAL).count()
    pending_rollbacks = exec_qs.filter(
        status=RemediationExecution.Status.FAILED,
        action_definition__is_destructive=True,
    ).count()

    readiness = evaluate_closure_readiness(
        incident_status=incident.status,
        resolution_recorded=bool((incident.resolution_summary or "").strip()),
        evidence_count=evidence_count,
        pending_approval_count=pending_approvals,
        policy_evaluation_count=policy_evaluation_count,
        unresolved_mandatory_control_count=unresolved_mandatory,
        closure_verified=incident.closure_verified_at is not None,
        pending_rollback_count=pending_rollbacks,
    )

    is_governed = (
        incident.priority == Incident.Priority.P1
        or getattr(incident, "incident_category", "operational") in _SENSITIVE_CLOSURE_CATEGORIES
    )
    enforced_blockers = (
        list(readiness["blockers"])
        if is_governed
        else [b for b in readiness["blockers"] if b in _UNIVERSAL_CLOSURE_GATES]
    )
    if enforced_blockers:
        check_details = {
            c["key"]: c["detail"] for c in readiness["checks"] if c["key"] in enforced_blockers
        }
        raise ValidationError(
            {
                "closure_gates": [check_details[k] for k in enforced_blockers],
                "blockers": enforced_blockers,
            },
            code="closure_gates_not_met",
        )


def _transition_incident_status(
    *,
    organization: Organization,
    actor: User,
    incident_id: uuid.UUID,
    target_status: str,
    permission_code: str,
    audit_action: str,
    denied_action: str,
    resolution_summary: str | None = None,
    note: str = "",
    correlation_id: str = "",
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> Incident:
    """Execute a strictly validated Incident lifecycle transition."""
    try:
        with transaction.atomic():
            locked_org, locked_svc, locked_env, incident, actor_membership = _lock_incident_for_mutation(
                organization=organization,
                actor=actor,
                incident_id=incident_id,
                permission_code=permission_code,
                denied_action=denied_action,
                correlation_id=correlation_id,
                resource_access_policy=resource_access_policy,
            )

            allowed_next = ALLOWED_INCIDENT_TRANSITIONS.get(incident.status, frozenset())
            if target_status not in allowed_next:
                raise ValidationError(
                    {
                        "status": [
                            f"Cannot transition incident from '{incident.status}' to '{target_status}'."
                        ]
                    },
                    code="invalid_incident_transition",
                )

            previous_status = incident.status
            now = timezone.now()
            incident.status = target_status
            update_fields = ["status", "updated_at"]

            if target_status == Incident.Status.ACKNOWLEDGED:
                incident.acknowledged_at = now
                incident.acknowledged_by = actor
                incident.acknowledged_by_membership = actor_membership
                update_fields.extend(
                    ["acknowledged_at", "acknowledged_by", "acknowledged_by_membership"]
                )
                timeline_type = IncidentTimelineEvent.EventType.STATUS_CHANGED
                timeline_summary = f"Incident acknowledged by {actor.email}."
            elif target_status == Incident.Status.INVESTIGATING:
                if incident.acknowledged_at is None:
                    incident.acknowledged_at = now
                    incident.acknowledged_by = actor
                    incident.acknowledged_by_membership = actor_membership
                    update_fields.extend(
                        ["acknowledged_at", "acknowledged_by", "acknowledged_by_membership"]
                    )
                incident.investigating_started_at = now
                incident.investigating_started_by = actor
                incident.investigating_started_by_membership = actor_membership
                update_fields.extend(
                    [
                        "investigating_started_at",
                        "investigating_started_by",
                        "investigating_started_by_membership",
                    ]
                )
                timeline_type = IncidentTimelineEvent.EventType.STATUS_CHANGED
                timeline_summary = f"Investigation started by {actor.email}."
            elif target_status == Incident.Status.RESOLVED:
                cleaned_summary = (resolution_summary or "").strip()
                if not cleaned_summary:
                    raise ValidationError(
                        {"resolution_summary": ["A non-empty resolution_summary is required to resolve an incident."]},
                        code="resolution_summary_required",
                    )
                incident.resolved_at = now
                incident.resolved_by = actor
                incident.resolved_by_membership = actor_membership
                incident.resolution_summary = cleaned_summary
                update_fields.extend(
                    [
                        "resolved_at",
                        "resolved_by",
                        "resolved_by_membership",
                        "resolution_summary",
                    ]
                )
                timeline_type = IncidentTimelineEvent.EventType.RESOLUTION_RECORDED
                timeline_summary = f"Incident resolved by {actor.email}."
            elif target_status == Incident.Status.CLOSED:
                _enforce_incident_closure_gates(organization=locked_org, incident=incident)
                incident.closed_at = now
                incident.closed_by = actor
                incident.closed_by_membership = actor_membership
                update_fields.extend(["closed_at", "closed_by", "closed_by_membership"])
                timeline_type = IncidentTimelineEvent.EventType.INCIDENT_CLOSED
                timeline_summary = f"Incident closed by {actor.email}."
            else:
                raise ValidationError({"status": ["Unsupported target status."]})

            try:
                incident.full_clean()
            except DjangoValidationError as exc:
                _raise_drf_validation(exc)
            incident.save(update_fields=update_fields)

            meta: dict[str, Any] = {
                "previous_status": previous_status,
                "new_status": target_status,
            }
            if note and note.strip():
                meta["note"] = note.strip()[:500]
            if target_status == Incident.Status.RESOLVED:
                meta["resolution_summary"] = incident.resolution_summary[:500]

            _record_timeline_event(
                organization=locked_org,
                incident=incident,
                actor=actor,
                actor_membership=actor_membership,
                event_type=timeline_type,
                summary=timeline_summary,
                metadata=meta,
                occurred_at=now,
            )

            if target_status == Incident.Status.CLOSED:
                from apps.collaboration.models import (
                    CollaborationAccessGrant,
                    CollaborationMessage,
                    CollaborationRequest,
                )

                open_collabs = list(
                    CollaborationRequest.objects.select_for_update(of=("self",), no_key=True)
                    .filter(
                        organization=locked_org,
                        incident=incident,
                        status__in=list(CollaborationRequest.NON_TERMINAL_STATUSES),
                    )
                    .order_by("id")
                )
                revoked_grants_count = CollaborationAccessGrant.objects.filter(
                    organization=locked_org,
                    incident=incident,
                    status=CollaborationAccessGrant.Status.ACTIVE,
                ).update(
                    status=CollaborationAccessGrant.Status.REVOKED,
                    revoked_at=now,
                    revoked_by=actor,
                    revoked_by_membership=actor_membership,
                    revocation_reason="Incident closed.",
                    updated_at=now,
                )
                terminated_collab_ids: list[str] = []
                for collab in open_collabs:
                    prev_collab_status = collab.status
                    if prev_collab_status in {
                        CollaborationRequest.Status.ACCEPTED,
                        CollaborationRequest.Status.ACTIVE,
                    }:
                        collab.status = CollaborationRequest.Status.COMPLETED
                        collab.completed_at = now
                        collab.completed_by = actor
                        collab.completed_by_membership = actor_membership
                    else:
                        collab.status = CollaborationRequest.Status.CANCELLED
                        collab.cancelled_at = now
                        collab.cancelled_by = actor
                        collab.cancelled_by_membership = actor_membership
                    collab.full_clean()
                    collab.save()
                    terminated_collab_ids.append(str(collab.id))
                    if prev_collab_status != CollaborationRequest.Status.DRAFT:
                        CollaborationMessage.objects.create(
                            organization=locked_org,
                            collaboration_request=collab,
                            sender=actor,
                            sender_role=CollaborationMessage.SenderRole.SYSTEM,
                            message_type=CollaborationMessage.MessageType.SYSTEM,
                            content=(
                                f"Incident closed by {actor.email}. "
                                "External collaboration terminated and access grants revoked."
                            ),
                        )

                if revoked_grants_count > 0 or terminated_collab_ids:
                    record_authorization_audit(
                        organization=locked_org,
                        actor=actor,
                        action="collaboration.access_revoked",
                        target_type="incident",
                        target_id=incident.id,
                        correlation_id=correlation_id,
                        metadata={
                            "reason": "incident_closed",
                            "revoked_grants_count": revoked_grants_count,
                            "terminated_collaboration_ids": terminated_collab_ids,
                        },
                    )

            record_authorization_audit(
                organization=locked_org,
                actor=actor,
                action=audit_action,
                target_type="incident",
                target_id=incident.id,
                correlation_id=correlation_id,
                metadata={
                    "previous_status": previous_status,
                    "new_status": target_status,
                    "service_id": str(locked_svc.id),
                    "environment_id": str(locked_env.id) if locked_env else None,
                    "actor_membership_id": str(actor_membership.id),
                },
            )
            return incident
    except PermissionDenied as exc:
        _record_denied_if_active_member(
            organization=organization,
            actor=actor,
            action=denied_action,
            target_type="incident",
            target_id=incident_id,
            correlation_id=correlation_id,
            exc=exc,
        )
        raise


def acknowledge_incident(
    *,
    organization: Organization,
    actor: User,
    incident_id: uuid.UUID,
    note: str = "",
    correlation_id: str = "",
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> Incident:
    """Acknowledge an OPEN incident."""
    return _transition_incident_status(
        organization=organization,
        actor=actor,
        incident_id=incident_id,
        target_status=Incident.Status.ACKNOWLEDGED,
        permission_code="incident.acknowledge",
        audit_action="incident.acknowledged",
        denied_action="incident.acknowledge_denied",
        note=note,
        correlation_id=correlation_id,
        resource_access_policy=resource_access_policy,
    )


def start_investigation(
    *,
    organization: Organization,
    actor: User,
    incident_id: uuid.UUID,
    note: str = "",
    correlation_id: str = "",
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> Incident:
    """Transition an OPEN or ACKNOWLEDGED incident into INVESTIGATING."""
    return _transition_incident_status(
        organization=organization,
        actor=actor,
        incident_id=incident_id,
        target_status=Incident.Status.INVESTIGATING,
        permission_code="incident.investigate",
        audit_action="incident.investigating",
        denied_action="incident.investigate_denied",
        note=note,
        correlation_id=correlation_id,
        resource_access_policy=resource_access_policy,
    )


def resolve_incident(
    *,
    organization: Organization,
    actor: User,
    incident_id: uuid.UUID,
    resolution_summary: str,
    correlation_id: str = "",
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> Incident:
    """Resolve an active incident with an explicit resolution summary."""
    return _transition_incident_status(
        organization=organization,
        actor=actor,
        incident_id=incident_id,
        target_status=Incident.Status.RESOLVED,
        permission_code="incident.resolve",
        audit_action="incident.resolved",
        denied_action="incident.resolve_denied",
        resolution_summary=resolution_summary,
        correlation_id=correlation_id,
        resource_access_policy=resource_access_policy,
    )


def close_incident(
    *,
    organization: Organization,
    actor: User,
    incident_id: uuid.UUID,
    note: str = "",
    correlation_id: str = "",
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> Incident:
    """Close a RESOLVED incident permanently (terminal state)."""
    return _transition_incident_status(
        organization=organization,
        actor=actor,
        incident_id=incident_id,
        target_status=Incident.Status.CLOSED,
        permission_code="incident.close",
        audit_action="incident.closed",
        denied_action="incident.close_denied",
        note=note,
        correlation_id=correlation_id,
        resource_access_policy=resource_access_policy,
    )


def reopen_incident(
    *,
    organization: Organization,
    actor: User,
    incident_id: uuid.UUID,
    reason: str,
    target_status: str = Incident.Status.OPEN,
    correlation_id: str = "",
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> Incident:
    """Reopen a RESOLVED or CLOSED incident on operational regression using incident.reopen."""
    cleaned_reason = (reason or "").strip()
    if len(cleaned_reason) < 3:
        raise ValidationError(
            {"reason": ["A reason of at least 3 characters is required to reopen an incident."]},
            code="reopen_reason_required",
        )
    normalized_target = (target_status or Incident.Status.OPEN).strip().lower()
    if normalized_target not in {Incident.Status.OPEN, Incident.Status.INVESTIGATING}:
        raise ValidationError(
            {"target_status": ["Reopened incidents can only transition to 'open' or 'investigating'."]},
            code="invalid_reopen_target",
        )

    try:
        with transaction.atomic():
            locked_org, locked_svc, locked_env, incident, actor_membership = _lock_incident_for_mutation(
                organization=organization,
                actor=actor,
                incident_id=incident_id,
                permission_code="incident.reopen",
                denied_action="incident.reopen_denied",
                correlation_id=correlation_id,
                resource_access_policy=resource_access_policy,
            )
            if incident.status not in {Incident.Status.RESOLVED, Incident.Status.CLOSED}:
                raise ValidationError(
                    {
                        "status": [
                            f"Only resolved or closed incidents can be reopened (current: '{incident.status}')."
                        ]
                    },
                    code="incident_not_reopenable",
                )

            if incident.correlation_key:
                conflict = (
                    Incident.objects.filter(
                        organization=locked_org,
                        service=locked_svc,
                        correlation_key=incident.correlation_key,
                        status__in=Incident.ACTIVE_STATUSES,
                    )
                    .exclude(pk=incident.pk)
                    .first()
                )
                if conflict is not None:
                    raise ValidationError(
                        {
                            "correlation_key": [
                                f"Cannot reopen while an active correlated incident ('{conflict.title}') is open."
                            ]
                        },
                        code="active_correlated_incident_exists",
                    )

            now = timezone.now()
            previous_status = incident.status
            previous_resolution_summary = incident.resolution_summary

            incident.status = normalized_target
            incident.resolved_at = None
            incident.resolved_by = None
            incident.resolved_by_membership = None
            incident.resolution_summary = ""
            incident.closed_at = None
            incident.closed_by = None
            incident.closed_by_membership = None

            update_fields = [
                "status",
                "resolved_at",
                "resolved_by",
                "resolved_by_membership",
                "resolution_summary",
                "closed_at",
                "closed_by",
                "closed_by_membership",
                "updated_at",
            ]
            if normalized_target == Incident.Status.INVESTIGATING:
                if incident.acknowledged_at is None:
                    incident.acknowledged_at = now
                    incident.acknowledged_by = actor
                    incident.acknowledged_by_membership = actor_membership
                    update_fields.extend(
                        ["acknowledged_at", "acknowledged_by", "acknowledged_by_membership"]
                    )
                incident.investigating_started_at = now
                incident.investigating_started_by = actor
                incident.investigating_started_by_membership = actor_membership
                update_fields.extend(
                    [
                        "investigating_started_at",
                        "investigating_started_by",
                        "investigating_started_by_membership",
                    ]
                )

            try:
                incident.full_clean()
                with transaction.atomic():
                    incident.save(update_fields=update_fields)
            except DjangoValidationError as exc:
                _raise_drf_validation(exc)
            except IntegrityError as exc:
                raise ValidationError(
                    {
                        "correlation_key": [
                            "Cannot reopen while another active incident shares the same correlation key."
                        ]
                    },
                    code="active_correlated_incident_exists",
                ) from exc

            _record_timeline_event(
                organization=locked_org,
                incident=incident,
                actor=actor,
                actor_membership=actor_membership,
                event_type=IncidentTimelineEvent.EventType.STATUS_CHANGED,
                summary=f"Incident reopened from '{previous_status}' to '{normalized_target}' by {actor.email}: {cleaned_reason}",
                metadata={
                    "action": "reopened",
                    "previous_status": previous_status,
                    "new_status": normalized_target,
                    "reason": cleaned_reason[:500],
                    "previous_resolution_summary": previous_resolution_summary[:500],
                },
                occurred_at=now,
            )
            record_authorization_audit(
                organization=locked_org,
                actor=actor,
                action="incident.reopened",
                target_type="incident",
                target_id=incident.id,
                correlation_id=correlation_id,
                metadata={
                    "previous_status": previous_status,
                    "new_status": normalized_target,
                    "reason": cleaned_reason[:500],
                    "service_id": str(locked_svc.id),
                    "environment_id": str(locked_env.id) if locked_env else None,
                    "actor_membership_id": str(actor_membership.id),
                },
            )
            return incident
    except PermissionDenied as exc:
        _record_denied_if_active_member(
            organization=organization,
            actor=actor,
            action="incident.reopen_denied",
            target_type="incident",
            target_id=incident_id,
            correlation_id=correlation_id,
            exc=exc,
        )
        raise


def assign_incident(
    *,
    organization: Organization,
    actor: User,
    incident_id: uuid.UUID,
    assigned_membership_id: uuid.UUID | None,
    correlation_id: str = "",
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> Incident:
    """Assign or unassign an active Incident after verifying assignee scope authority."""
    try:
        with transaction.atomic():
            locked_org, locked_svc, locked_env, incident, actor_membership = _lock_incident_for_mutation(
                organization=organization,
                actor=actor,
                incident_id=incident_id,
                permission_code="incident.assign",
                denied_action="incident.assign_denied",
                correlation_id=correlation_id,
                resource_access_policy=resource_access_policy,
            )
            if not incident.is_active:
                raise ValidationError(
                    {"status": ["Only active incidents (OPEN, ACKNOWLEDGED, INVESTIGATING) can be reassigned."]},
                    code="incident_not_active",
                )

            previous_membership_id = incident.assigned_membership_id
            previous_user_id = incident.assigned_to_id

            assignee_membership: OrganizationMembership | None = None
            if assigned_membership_id is not None:
                assignee_membership = _validate_and_resolve_assignee(
                    organization=locked_org,
                    service=locked_svc,
                    environment=locked_env,
                    assignee_membership_id=assigned_membership_id,
                    resource_access_policy=resource_access_policy,
                )

            incident.assigned_membership = assignee_membership
            incident.assigned_to = assignee_membership.user if assignee_membership else None
            try:
                incident.full_clean()
            except DjangoValidationError as exc:
                _raise_drf_validation(exc)
            incident.save(update_fields=["assigned_membership", "assigned_to", "updated_at"])

            summary = (
                f"Assigned to {assignee_membership.user.email} by {actor.email}."
                if assignee_membership is not None
                else f"Incident unassigned by {actor.email}."
            )
            _record_timeline_event(
                organization=locked_org,
                incident=incident,
                actor=actor,
                actor_membership=actor_membership,
                event_type=IncidentTimelineEvent.EventType.ASSIGNMENT_CHANGED,
                summary=summary,
                metadata={
                    "previous_assigned_membership_id": str(previous_membership_id) if previous_membership_id else None,
                    "previous_assigned_user_id": str(previous_user_id) if previous_user_id else None,
                    "new_assigned_membership_id": str(assignee_membership.id) if assignee_membership else None,
                    "new_assigned_user_id": str(assignee_membership.user_id) if assignee_membership else None,
                },
            )
            record_authorization_audit(
                organization=locked_org,
                actor=actor,
                action="incident.assigned",
                target_type="incident",
                target_id=incident.id,
                correlation_id=correlation_id,
                metadata={
                    "service_id": str(locked_svc.id),
                    "environment_id": str(locked_env.id) if locked_env else None,
                    "assigned_membership_id": str(assignee_membership.id) if assignee_membership else None,
                    "actor_membership_id": str(actor_membership.id),
                },
            )
            return incident
    except PermissionDenied as exc:
        _record_denied_if_active_member(
            organization=organization,
            actor=actor,
            action="incident.assign_denied",
            target_type="incident",
            target_id=incident_id,
            correlation_id=correlation_id,
            exc=exc,
        )
        raise


def update_incident_severity(
    *,
    organization: Organization,
    actor: User,
    incident_id: uuid.UUID,
    severity: str,
    reason: str = "",
    correlation_id: str = "",
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> Incident:
    """Change severity of an active Incident and record timeline + audit events."""
    normalized = (severity or "").strip().lower()
    if normalized not in LogEvent.Severity.values:
        raise ValidationError({"severity": [f"Unsupported severity '{severity}'."]})

    try:
        with transaction.atomic():
            locked_org, locked_svc, locked_env, incident, actor_membership = _lock_incident_for_mutation(
                organization=organization,
                actor=actor,
                incident_id=incident_id,
                permission_code="incident.update",
                denied_action="incident.severity_change_denied",
                correlation_id=correlation_id,
                resource_access_policy=resource_access_policy,
            )
            if not incident.is_active:
                raise ValidationError(
                    {"status": ["Only active incidents can change severity."]},
                    code="incident_not_active",
                )
            previous_severity = incident.severity
            if previous_severity == normalized:
                return incident

            incident.severity = normalized
            try:
                incident.full_clean()
            except DjangoValidationError as exc:
                _raise_drf_validation(exc)
            incident.save(update_fields=["severity", "updated_at"])

            _record_timeline_event(
                organization=locked_org,
                incident=incident,
                actor=actor,
                actor_membership=actor_membership,
                event_type=IncidentTimelineEvent.EventType.SEVERITY_CHANGED,
                summary=f"Severity changed from '{previous_severity}' to '{normalized}' by {actor.email}.",
                metadata={
                    "previous_severity": previous_severity,
                    "new_severity": normalized,
                    "reason": (reason or "").strip()[:300],
                },
            )
            record_authorization_audit(
                organization=locked_org,
                actor=actor,
                action="incident.severity_changed",
                target_type="incident",
                target_id=incident.id,
                correlation_id=correlation_id,
                metadata={
                    "previous_severity": previous_severity,
                    "new_severity": normalized,
                    "service_id": str(locked_svc.id),
                    "environment_id": str(locked_env.id) if locked_env else None,
                    "actor_membership_id": str(actor_membership.id),
                },
            )
            return incident
    except PermissionDenied as exc:
        _record_denied_if_active_member(
            organization=organization,
            actor=actor,
            action="incident.severity_change_denied",
            target_type="incident",
            target_id=incident_id,
            correlation_id=correlation_id,
            exc=exc,
        )
        raise


def add_incident_note(
    *,
    organization: Organization,
    actor: User,
    incident_id: uuid.UUID,
    note: str,
    correlation_id: str = "",
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> IncidentTimelineEvent:
    """Append an operational investigation note to an unclosed Incident timeline."""
    cleaned = (note or "").strip()
    if not cleaned:
        raise ValidationError({"note": ["Note cannot be blank."]})
    if len(cleaned) > 500:
        raise ValidationError({"note": ["Note exceeds 500 characters."]})

    try:
        with transaction.atomic():
            locked_org, locked_svc, locked_env, incident, actor_membership = _lock_incident_for_mutation(
                organization=organization,
                actor=actor,
                incident_id=incident_id,
                permission_code="incident.timeline.create",
                denied_action="incident.note_denied",
                correlation_id=correlation_id,
                resource_access_policy=resource_access_policy,
            )
            if incident.status == Incident.Status.CLOSED:
                raise ValidationError(
                    {"status": ["Cannot add notes to a closed incident."]},
                    code="incident_closed",
                )

            event = _record_timeline_event(
                organization=locked_org,
                incident=incident,
                actor=actor,
                actor_membership=actor_membership,
                event_type=IncidentTimelineEvent.EventType.NOTE_ADDED,
                summary=cleaned,
                metadata={"author_email": actor.email},
            )
            record_authorization_audit(
                organization=locked_org,
                actor=actor,
                action="incident.note_added",
                target_type="incident",
                target_id=incident.id,
                correlation_id=correlation_id,
                metadata={
                    "timeline_event_id": str(event.id),
                    "service_id": str(locked_svc.id),
                    "environment_id": str(locked_env.id) if locked_env else None,
                    "actor_membership_id": str(actor_membership.id),
                },
            )
            return event
    except PermissionDenied as exc:
        _record_denied_if_active_member(
            organization=organization,
            actor=actor,
            action="incident.note_denied",
            target_type="incident",
            target_id=incident_id,
            correlation_id=correlation_id,
            exc=exc,
        )
        raise


def update_incident_priority(
    *,
    organization: Organization,
    actor: User,
    incident_id: uuid.UUID,
    priority: str,
    reason: str = "",
    correlation_id: str = "",
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> Incident:
    """Change operational priority (P1-P4) of an active Incident and log timeline + audit."""
    normalized = _normalize_priority(priority)
    cleaned_reason = (reason or "").strip()[:300]

    try:
        with transaction.atomic():
            locked_org, locked_svc, locked_env, incident, actor_membership = _lock_incident_for_mutation(
                organization=organization,
                actor=actor,
                incident_id=incident_id,
                permission_code="incident.update",
                denied_action="incident.priority_change_denied",
                correlation_id=correlation_id,
                resource_access_policy=resource_access_policy,
            )
            if not incident.is_active:
                raise ValidationError(
                    {"status": ["Only active incidents can change priority."]},
                    code="incident_not_active",
                )
            previous_priority = incident.priority
            if previous_priority == normalized:
                return incident

            incident.priority = normalized
            try:
                incident.full_clean()
            except DjangoValidationError as exc:
                _raise_drf_validation(exc)
            incident.save(update_fields=["priority", "updated_at"])

            _record_timeline_event(
                organization=locked_org,
                incident=incident,
                actor=actor,
                actor_membership=actor_membership,
                event_type=IncidentTimelineEvent.EventType.PRIORITY_CHANGED,
                summary=f"Priority changed from '{previous_priority}' to '{normalized}' by {actor.email}.",
                metadata={
                    "previous_priority": previous_priority,
                    "new_priority": normalized,
                    "reason": cleaned_reason,
                },
            )
            record_authorization_audit(
                organization=locked_org,
                actor=actor,
                action="incident.priority_changed",
                target_type="incident",
                target_id=incident.id,
                correlation_id=correlation_id,
                metadata={
                    "previous_priority": previous_priority,
                    "new_priority": normalized,
                    "service_id": str(locked_svc.id),
                    "environment_id": str(locked_env.id) if locked_env else None,
                    "actor_membership_id": str(actor_membership.id),
                },
            )
            return incident
    except PermissionDenied as exc:
        _record_denied_if_active_member(
            organization=organization,
            actor=actor,
            action="incident.priority_change_denied",
            target_type="incident",
            target_id=incident_id,
            correlation_id=correlation_id,
            exc=exc,
        )
        raise


def add_incident_affected_service(
    *,
    organization: Organization,
    actor: User,
    incident_id: uuid.UUID,
    service_id: uuid.UUID,
    impact_role: str = IncidentAffectedService.ImpactRole.IMPACTED,
    notes: str = "",
    correlation_id: str = "",
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> IncidentAffectedService:
    """Attach or update a secondary affected Service on an unclosed Incident."""
    cleaned_role = (impact_role or IncidentAffectedService.ImpactRole.IMPACTED).strip().lower()
    if cleaned_role not in {
        IncidentAffectedService.ImpactRole.UPSTREAM,
        IncidentAffectedService.ImpactRole.DOWNSTREAM,
        IncidentAffectedService.ImpactRole.IMPACTED,
    }:
        raise ValidationError(
            {"impact_role": ["Affected service impact_role must be 'upstream', 'downstream', or 'impacted'."]}
        )

    try:
        with transaction.atomic():
            locked_org, locked_svc, locked_env, incident, actor_membership = _lock_incident_for_mutation(
                organization=organization,
                actor=actor,
                incident_id=incident_id,
                permission_code="incident.update",
                denied_action="incident.affected_service_denied",
                correlation_id=correlation_id,
                resource_access_policy=resource_access_policy,
            )
            if incident.status == Incident.Status.CLOSED:
                raise ValidationError(
                    {"status": ["Cannot modify affected services on a closed incident."]},
                    code="incident_closed",
                )
            if service_id == incident.service_id:
                raise ValidationError(
                    {"service_id": ["The incident's primary service is already associated."]},
                    code="primary_service_already_linked",
                )
            target_svc = Service.objects.filter(organization=locked_org, pk=service_id).first()
            if target_svc is None:
                raise Http404("Affected service not found.")
            if not (
                has_permission(
                    actor,
                    "service.view",
                    locked_org,
                    resource=target_svc,
                    resource_access_policy=resource_access_policy,
                )
                or has_permission(
                    actor,
                    "incident.view",
                    locked_org,
                    resource=target_svc,
                    resource_access_policy=resource_access_policy,
                )
            ):
                raise PermissionDenied(
                    detail="Missing permission to view target service scope.",
                    code="permission_denied",
                )

            existing = (
                IncidentAffectedService.objects.select_related("service")
                .filter(incident=incident, service=target_svc)
                .first()
            )
            cleaned_notes = (notes or "").strip()[:300]
            if existing is not None:
                existing.impact_role = cleaned_role
                existing.notes = cleaned_notes
                existing.added_by = actor
                existing.added_by_membership = actor_membership
                try:
                    existing.full_clean()
                except DjangoValidationError as exc:
                    _raise_drf_validation(exc)
                existing.save()
                record_obj = existing
                action_verb = "updated"
            else:
                record_obj = IncidentAffectedService(
                    organization=locked_org,
                    incident=incident,
                    service=target_svc,
                    impact_role=cleaned_role,
                    notes=cleaned_notes,
                    added_by=actor,
                    added_by_membership=actor_membership,
                )
                try:
                    record_obj.full_clean()
                except DjangoValidationError as exc:
                    _raise_drf_validation(exc)
                record_obj.save()
                action_verb = "added"

            _record_timeline_event(
                organization=locked_org,
                incident=incident,
                actor=actor,
                actor_membership=actor_membership,
                event_type=IncidentTimelineEvent.EventType.AFFECTED_SERVICE_UPDATED,
                summary=f"Affected service '{target_svc.name}' ({cleaned_role}) {action_verb} by {actor.email}.",
                metadata={
                    "action": action_verb,
                    "affected_service_id": str(target_svc.id),
                    "affected_service_slug": target_svc.slug,
                    "impact_role": cleaned_role,
                },
            )
            record_authorization_audit(
                organization=locked_org,
                actor=actor,
                action="incident.affected_service_updated",
                target_type="incident",
                target_id=incident.id,
                correlation_id=correlation_id,
                metadata={
                    "action": action_verb,
                    "affected_service_id": str(target_svc.id),
                    "impact_role": cleaned_role,
                    "service_id": str(locked_svc.id),
                    "environment_id": str(locked_env.id) if locked_env else None,
                    "actor_membership_id": str(actor_membership.id),
                },
            )
            return record_obj
    except PermissionDenied as exc:
        _record_denied_if_active_member(
            organization=organization,
            actor=actor,
            action="incident.affected_service_denied",
            target_type="incident",
            target_id=incident_id,
            correlation_id=correlation_id,
            exc=exc,
        )
        raise


def remove_incident_affected_service(
    *,
    organization: Organization,
    actor: User,
    incident_id: uuid.UUID,
    service_id: uuid.UUID,
    correlation_id: str = "",
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> None:
    """Remove a secondary affected Service link from an unclosed Incident."""
    try:
        with transaction.atomic():
            locked_org, locked_svc, locked_env, incident, actor_membership = _lock_incident_for_mutation(
                organization=organization,
                actor=actor,
                incident_id=incident_id,
                permission_code="incident.update",
                denied_action="incident.affected_service_denied",
                correlation_id=correlation_id,
                resource_access_policy=resource_access_policy,
            )
            if incident.status == Incident.Status.CLOSED:
                raise ValidationError(
                    {"status": ["Cannot modify affected services on a closed incident."]},
                    code="incident_closed",
                )
            if service_id == incident.service_id:
                raise ValidationError(
                    {"service_id": ["Cannot remove the incident's primary service."]},
                    code="cannot_remove_primary_service",
                )
            link = (
                IncidentAffectedService.objects.select_related("service")
                .filter(organization=locked_org, incident=incident, service_id=service_id)
                .first()
            )
            if link is None:
                raise Http404("Affected service link not found.")
            svc_name = link.service.name
            svc_slug = link.service.slug
            link.delete()

            _record_timeline_event(
                organization=locked_org,
                incident=incident,
                actor=actor,
                actor_membership=actor_membership,
                event_type=IncidentTimelineEvent.EventType.AFFECTED_SERVICE_UPDATED,
                summary=f"Affected service '{svc_name}' removed by {actor.email}.",
                metadata={
                    "action": "removed",
                    "affected_service_id": str(service_id),
                    "affected_service_slug": svc_slug,
                },
            )
            record_authorization_audit(
                organization=locked_org,
                actor=actor,
                action="incident.affected_service_removed",
                target_type="incident",
                target_id=incident.id,
                correlation_id=correlation_id,
                metadata={
                    "affected_service_id": str(service_id),
                    "service_id": str(locked_svc.id),
                    "environment_id": str(locked_env.id) if locked_env else None,
                    "actor_membership_id": str(actor_membership.id),
                },
            )
    except PermissionDenied as exc:
        _record_denied_if_active_member(
            organization=organization,
            actor=actor,
            action="incident.affected_service_denied",
            target_type="incident",
            target_id=incident_id,
            correlation_id=correlation_id,
            exc=exc,
        )
        raise


def link_alert_to_incident(
    *,
    organization: Organization,
    actor: User,
    incident_id: uuid.UUID,
    alert_id: uuid.UUID,
    correlation_id: str = "",
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> tuple[Incident, bool]:
    """Manually link an existing same-tenant Alert into an unclosed Incident."""
    try:
        with transaction.atomic():
            locked_org, locked_svc, locked_env, incident, actor_membership = _lock_incident_for_mutation(
                organization=organization,
                actor=actor,
                incident_id=incident_id,
                permission_code="incident.update",
                denied_action="incident.alert_link_denied",
                correlation_id=correlation_id,
                resource_access_policy=resource_access_policy,
            )
            if incident.status == Incident.Status.CLOSED:
                raise ValidationError(
                    {"status": ["Cannot link alerts to a closed incident."]},
                    code="incident_closed",
                )

            alert = (
                Alert.objects.select_for_update(of=("self",), no_key=True)
                .select_related("service", "environment", "rule")
                .filter(organization=locked_org, pk=alert_id)
                .first()
            )
            if alert is None:
                raise Http404("Alert not found.")

            require_permission(
                actor,
                "alerts.view",
                locked_org,
                resource=alert.service,
                environment=alert.environment,
                resource_access_policy=resource_access_policy,
            )

            if alert.service_id != incident.service_id:
                raise ValidationError(
                    {"alert_id": ["Alert and Incident must belong to the same service."]},
                    code="alert_service_mismatch",
                )
            if (
                incident.environment_id is not None
                and alert.environment_id is not None
                and incident.environment_id != alert.environment_id
            ):
                raise ValidationError(
                    {"alert_id": ["Alert environment must match the incident environment."]},
                    code="alert_environment_mismatch",
                )

            now = timezone.now()
            existing_link = (
                IncidentAlert.objects.select_for_update(of=("self",), no_key=True)
                .filter(incident=incident, alert=alert)
                .first()
            )
            if existing_link is not None:
                if existing_link.last_correlated_occurrence_count < alert.occurrence_count:
                    IncidentAlert.objects.filter(pk=existing_link.pk).update(
                        last_correlated_occurrence_count=alert.occurrence_count,
                        correlated_at=now,
                        updated_at=now,
                    )
                return incident, False

            link = IncidentAlert(
                organization=locked_org,
                incident=incident,
                alert=alert,
                correlated_at=alert.last_detected_at or now,
                is_primary=False,
                last_correlated_occurrence_count=alert.occurrence_count,
            )
            try:
                link.full_clean()
            except DjangoValidationError as exc:
                _raise_drf_validation(exc)
            link.save()

            detected_at = alert.last_detected_at or now
            new_last_alert = (
                max(incident.last_alert_at, detected_at)
                if incident.last_alert_at is not None
                else detected_at
            )
            update_kwargs: dict[str, Any] = {
                "occurrence_count": F("occurrence_count") + max(1, int(alert.occurrence_count)),
                "last_alert_at": new_last_alert,
                "updated_at": now,
            }
            if _SEVERITY_RANK.get(alert.severity, 0) > _SEVERITY_RANK.get(incident.severity, 0):
                update_kwargs["severity"] = alert.severity
                derived_pri = default_priority_for_severity(alert.severity)
                if _PRIORITY_RANK.get(derived_pri, 0) > _PRIORITY_RANK.get(incident.priority, 0):
                    update_kwargs["priority"] = derived_pri

            Incident.objects.filter(pk=incident.pk).update(**update_kwargs)
            incident.refresh_from_db()

            _record_timeline_event(
                organization=locked_org,
                incident=incident,
                actor=actor,
                actor_membership=actor_membership,
                event_type=IncidentTimelineEvent.EventType.ALERT_CORRELATED,
                summary=f"Alert '{alert.title}' manually linked by {actor.email}.",
                metadata={
                    "source": "manual_link",
                    "alert_id": str(alert.id),
                    "rule_id": str(alert.rule_id),
                    "severity": alert.severity,
                    "alert_occurrence_count": alert.occurrence_count,
                },
                occurred_at=now,
            )
            record_authorization_audit(
                organization=locked_org,
                actor=actor,
                action="incident.alert_linked",
                target_type="incident",
                target_id=incident.id,
                correlation_id=correlation_id,
                metadata={
                    "alert_id": str(alert.id),
                    "rule_id": str(alert.rule_id),
                    "service_id": str(locked_svc.id),
                    "environment_id": str(locked_env.id) if locked_env else None,
                    "actor_membership_id": str(actor_membership.id),
                },
            )
            evaluate_incident_correlation_and_rca(
                incident=incident,
                trigger_reason="manual_alert_linked",
                actor=actor,
                record_timeline_on_change=False,
            )
            refresh_connected_incidents_for_signal(
                organization=locked_org,
                source_incident=incident,
            )
            return incident, True
    except PermissionDenied as exc:
        _record_denied_if_active_member(
            organization=organization,
            actor=actor,
            action="incident.alert_link_denied",
            target_type="incident",
            target_id=incident_id,
            correlation_id=correlation_id,
            exc=exc,
        )
        raise


def list_incident_audit_logs(
    *,
    organization: Organization,
    actor: User,
    incident_id: uuid.UUID,
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> list[AuthorizationAuditLog]:
    """Return RBAC-gated incident-scoped authorization and operational audit history."""
    get_incident(
        organization=organization,
        actor=actor,
        incident_id=incident_id,
        resource_access_policy=resource_access_policy,
    )
    require_permission(
        actor,
        "audit.view",
        organization,
        resource_access_policy=resource_access_policy,
    )
    return list(
        AuthorizationAuditLog.objects.select_related("actor")
        .filter(
            organization=organization,
            target_type="incident",
            target_id=incident_id,
        )
        .order_by("-created_at")[:100]
    )


def _assert_postmortem_write_permission(
    *,
    organization: Organization,
    actor: User,
    service: Service,
    environment: Environment | None,
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> OrganizationMembership:
    if has_permission(
        actor,
        "incident.update",
        organization,
        resource=service,
        environment=environment,
        require_operational=True,
        resource_access_policy=resource_access_policy,
    ):
        return require_permission(
            actor,
            "incident.update",
            organization,
            resource=service,
            environment=environment,
            require_operational=True,
            resource_access_policy=resource_access_policy,
        )
    return require_permission(
        actor,
        "incident.resolve",
        organization,
        resource=service,
        environment=environment,
        require_operational=True,
        resource_access_policy=resource_access_policy,
    )


def _build_persisted_incident_facts(incident: Incident) -> dict[str, Any]:
    """Collect strictly persisted facts (never fabricated) to assist drafting a review."""
    milestones: list[dict[str, str]] = [
        {
            "timestamp": incident.first_detected_at.isoformat(),
            "event_type": "detected",
            "summary": f"Incident detected on {incident.service.name} ({incident.severity.upper()} / {incident.priority}).",
        }
    ]
    if incident.acknowledged_at:
        milestones.append(
            {
                "timestamp": incident.acknowledged_at.isoformat(),
                "event_type": "acknowledged",
                "summary": (
                    f"Acknowledged by {incident.acknowledged_by.email}."
                    if incident.acknowledged_by_id
                    else "Incident acknowledged."
                ),
            }
        )
    if incident.investigating_started_at:
        milestones.append(
            {
                "timestamp": incident.investigating_started_at.isoformat(),
                "event_type": "investigating",
                "summary": (
                    f"Investigation started by {incident.investigating_started_by.email}."
                    if incident.investigating_started_by_id
                    else "Investigation started."
                ),
            }
        )
    if incident.resolved_at:
        milestones.append(
            {
                "timestamp": incident.resolved_at.isoformat(),
                "event_type": "resolved",
                "summary": incident.resolution_summary or "Incident marked resolved.",
            }
        )
    if incident.closed_at:
        milestones.append(
            {
                "timestamp": incident.closed_at.isoformat(),
                "event_type": "closed",
                "summary": (
                    f"Closed by {incident.closed_by.email}."
                    if incident.closed_by_id
                    else "Incident closed."
                ),
            }
        )
    for ev in (
        IncidentTimelineEvent.objects.filter(
            organization=incident.organization,
            incident=incident,
        )
        .order_by("occurred_at", "created_at")[:30]
    ):
        milestones.append(
            {
                "timestamp": ev.occurred_at.isoformat(),
                "event_type": ev.event_type,
                "summary": ev.summary,
            }
        )
    milestones.sort(key=lambda item: item["timestamp"])
    return {
        "incident_id": str(incident.id),
        "incident_status": incident.status,
        "resolution_summary": incident.resolution_summary,
        "detected_at": incident.first_detected_at.isoformat(),
        "acknowledged_at": incident.acknowledged_at.isoformat() if incident.acknowledged_at else None,
        "resolved_at": incident.resolved_at.isoformat() if incident.resolved_at else None,
        "closed_at": incident.closed_at.isoformat() if incident.closed_at else None,
        "suggested_timeline": milestones,
    }


def _validate_follow_up_tasks(
    *,
    organization: Organization,
    tasks: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    normalized: list[dict[str, Any]] = []
    membership_ids: set[uuid.UUID] = set()
    for idx, task in enumerate(tasks):
        if not isinstance(task, dict):
            raise ValidationError({"follow_up_tasks": [f"Task at index {idx} must be an object."]})
        raw_owner = task.get("owner_membership_id")
        if raw_owner:
            try:
                membership_ids.add(uuid.UUID(str(raw_owner)))
            except (TypeError, ValueError) as exc:
                raise ValidationError(
                    {"follow_up_tasks": [f"Task at index {idx} has an invalid owner_membership_id."]}
                ) from exc

    active_memberships: dict[uuid.UUID, OrganizationMembership] = {}
    if membership_ids:
        for m in (
            OrganizationMembership.objects.select_related("user")
            .filter(
                organization=organization,
                pk__in=membership_ids,
                status=OrganizationMembership.Status.ACTIVE,
            )
        ):
            active_memberships[m.id] = m
        missing = membership_ids - set(active_memberships.keys())
        if missing:
            raise ValidationError(
                {
                    "follow_up_tasks": [
                        "Follow-up task owner_membership_id must refer to an active member of this organization."
                    ]
                },
                code="invalid_follow_up_owner",
            )

    for idx, task in enumerate(tasks):
        title = str(task.get("title") or "").strip()
        if not title:
            raise ValidationError({"follow_up_tasks": [f"Follow-up task at index {idx} requires a non-empty title."]})
        task_status = str(task.get("status") or "open").strip().lower()
        if task_status not in {"open", "in_progress", "done"}:
            raise ValidationError(
                {"follow_up_tasks": [f"Follow-up task status '{task_status}' must be open, in_progress, or done."]}
            )
        task_priority = str(task.get("priority") or "P2").strip().upper()
        if task_priority not in Incident.Priority.values:
            raise ValidationError(
                {"follow_up_tasks": [f"Follow-up task priority '{task_priority}' must be P1, P2, P3, or P4."]}
            )
        raw_owner = task.get("owner_membership_id")
        owner_uuid = uuid.UUID(str(raw_owner)) if raw_owner else None
        owner_member = active_memberships.get(owner_uuid) if owner_uuid else None
        raw_id = str(task.get("id") or "").strip() or str(uuid.uuid4())
        due_date_raw = task.get("due_date")
        due_date = str(due_date_raw).strip()[:32] if due_date_raw else None
        description = str(task.get("description") or "").strip()[:500]
        normalized.append(
            {
                "id": raw_id,
                "title": title[:240],
                "description": description,
                "owner_membership_id": str(owner_member.id) if owner_member else None,
                "owner_email": owner_member.user.email if owner_member else None,
                "status": task_status,
                "priority": task_priority,
                "due_date": due_date,
            }
        )
    return normalized


def get_post_incident_review(
    *,
    organization: Organization,
    actor: User,
    incident_id: uuid.UUID,
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> dict[str, Any]:
    """Retrieve structured Post-Incident Review plus persisted incident facts."""
    incident = get_incident(
        organization=organization,
        actor=actor,
        incident_id=incident_id,
        resource_access_policy=resource_access_policy,
    )
    review = (
        PostIncidentReview.objects.select_related(
            "organization",
            "incident",
            "created_by",
            "updated_by",
            "published_by",
        )
        .prefetch_related("affected_services")
        .filter(organization=organization, incident=incident)
        .first()
    )
    confirmed_evidence = _serialize_confirmed_evidence_for_incident(
        organization=organization,
        actor=actor,
        incident=incident,
        resource_access_policy=resource_access_policy,
    )
    action_items = _serialize_action_items_for_incident(
        organization=organization,
        actor=actor,
        incident=incident,
        resource_access_policy=resource_access_policy,
    )
    return {
        "review": review,
        "incident_facts": _build_persisted_incident_facts(incident),
        "confirmed_evidence": confirmed_evidence,
        "action_items": action_items,
        "investigation_url_path": f"/org/{organization.slug}/incidents/{incident.id}?tab=evidence",
    }


def upsert_post_incident_review(
    *,
    organization: Organization,
    actor: User,
    incident_id: uuid.UUID,
    data: dict[str, Any],
    correlation_id: str = "",
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> PostIncidentReview:
    """Create or update a structured Post-Incident Review with strict org/RBAC checks."""
    try:
        with transaction.atomic():
            locked_org = Organization.objects.select_for_update(no_key=True).get(pk=organization.pk)
            target = (
                Incident.objects.select_related("service", "environment")
                .filter(organization=locked_org, pk=incident_id)
                .first()
            )
            if target is None:
                raise Http404("Incident not found.")

            locked_svc = Service.objects.select_for_update(no_key=True).get(pk=target.service_id)
            locked_env = (
                Environment.objects.select_for_update(no_key=True).get(pk=target.environment_id)
                if target.environment_id is not None
                else None
            )
            incident = (
                Incident.objects.select_for_update(of=("self",), no_key=True)
                .select_related("service", "environment")
                .get(pk=target.pk)
            )
            actor_membership = _assert_postmortem_write_permission(
                organization=locked_org,
                actor=actor,
                service=locked_svc,
                environment=locked_env,
                resource_access_policy=resource_access_policy,
            )

            review = (
                PostIncidentReview.objects.select_for_update(of=("self",), no_key=True)
                .prefetch_related("affected_services")
                .filter(organization=locked_org, incident=incident)
                .first()
            )
            is_new = review is None
            if review is None:
                default_service_ids = [incident.service_id] + list(
                    IncidentAffectedService.objects.filter(
                        organization=locked_org,
                        incident=incident,
                    ).values_list("service_id", flat=True)
                )
                review = PostIncidentReview(
                    organization=locked_org,
                    incident=incident,
                    status=PostIncidentReview.Status.DRAFT,
                    created_by=actor,
                    updated_by=actor,
                )
            else:
                default_service_ids = None
                review.updated_by = actor

            if "status" in data and data["status"] is not None:
                requested_status = str(data["status"]).strip().lower()
                if requested_status == PostIncidentReview.Status.PUBLISHED:
                    raise ValidationError(
                        {"status": ["Use the explicit publish action to publish a post-incident review."]},
                        code="use_publish_endpoint",
                    )
                if requested_status not in {
                    PostIncidentReview.Status.DRAFT,
                    PostIncidentReview.Status.IN_REVIEW,
                }:
                    raise ValidationError({"status": [f"Unsupported review status '{requested_status}'."]})
                review.status = requested_status
                if review.published_at is not None and requested_status != PostIncidentReview.Status.PUBLISHED:
                    review.published_at = None
                    review.published_by = None

            for text_field in (
                "summary",
                "root_cause",
                "customer_and_service_impact",
                "resolution_actions",
                "lessons_learned",
            ):
                if text_field in data and data[text_field] is not None:
                    setattr(review, text_field, data[text_field])

            if "contributing_factors" in data and data["contributing_factors"] is not None:
                review.contributing_factors = data["contributing_factors"]

            if "detection_and_response_timeline" in data and data["detection_and_response_timeline"] is not None:
                timeline_entries: list[dict[str, Any]] = []
                for idx, entry in enumerate(data["detection_and_response_timeline"]):
                    if not isinstance(entry, dict):
                        raise ValidationError(
                            {"detection_and_response_timeline": [f"Timeline entry {idx} must be an object."]}
                        )
                    ts = str(entry.get("timestamp") or "").strip()[:64]
                    ev_type = str(entry.get("event_type") or "note").strip()[:64]
                    ev_summary = str(entry.get("summary") or "").strip()[:500]
                    if not ev_summary:
                        raise ValidationError(
                            {"detection_and_response_timeline": [f"Timeline entry {idx} requires a summary."]}
                        )
                    timeline_entries.append(
                        {"timestamp": ts, "event_type": ev_type, "summary": ev_summary}
                    )
                review.detection_and_response_timeline = timeline_entries

            if "follow_up_tasks" in data and data["follow_up_tasks"] is not None:
                review.follow_up_tasks = _validate_follow_up_tasks(
                    organization=locked_org,
                    tasks=data["follow_up_tasks"],
                )

            resolved_affected_services: list[Service] | None = None
            if "affected_service_ids" in data and data["affected_service_ids"] is not None:
                requested_svc_ids = list(dict.fromkeys(data["affected_service_ids"]))
                services_found = list(
                    Service.objects.filter(organization=locked_org, pk__in=requested_svc_ids)
                )
                found_map = {s.id: s for s in services_found}
                if len(found_map) != len(requested_svc_ids):
                    raise ValidationError(
                        {"affected_service_ids": ["All affected_service_ids must belong to this organization."]},
                        code="invalid_affected_services",
                    )
                for svc in services_found:
                    if svc.id != incident.service_id and not (
                        has_permission(
                            actor,
                            "service.view",
                            locked_org,
                            resource=svc,
                            resource_access_policy=resource_access_policy,
                        )
                        or has_permission(
                            actor,
                            "incident.view",
                            locked_org,
                            resource=svc,
                            resource_access_policy=resource_access_policy,
                        )
                    ):
                        raise PermissionDenied(
                            detail="Missing access to one or more specified affected services.",
                            code="permission_denied",
                        )
                if not is_new:
                    preserved_hidden = [
                        existing_svc
                        for existing_svc in review.affected_services.all()
                        if existing_svc.id != incident.service_id
                        and not (
                            has_permission(
                                actor,
                                "service.view",
                                locked_org,
                                resource=existing_svc,
                                resource_access_policy=resource_access_policy,
                            )
                            or has_permission(
                                actor,
                                "incident.view",
                                locked_org,
                                resource=existing_svc,
                                resource_access_policy=resource_access_policy,
                            )
                        )
                    ]
                    seen_svc_ids = {s.id for s in services_found}
                    for hidden_svc in preserved_hidden:
                        if hidden_svc.id not in seen_svc_ids:
                            services_found.append(hidden_svc)
                            seen_svc_ids.add(hidden_svc.id)
                resolved_affected_services = services_found
            elif default_service_ids is not None:
                resolved_affected_services = list(
                    Service.objects.filter(organization=locked_org, pk__in=default_service_ids)
                )

            try:
                review.full_clean()
            except DjangoValidationError as exc:
                _raise_drf_validation(exc)
            review.save()

            if resolved_affected_services is not None:
                review.affected_services.set(resolved_affected_services)

            if incident.status != Incident.Status.CLOSED:
                _record_timeline_event(
                    organization=locked_org,
                    incident=incident,
                    actor=actor,
                    actor_membership=actor_membership,
                    event_type=IncidentTimelineEvent.EventType.POSTMORTEM_UPDATED,
                    summary=(
                        f"Post-incident review {'created' if is_new else 'updated'} "
                        f"({review.status}) by {actor.email}."
                    ),
                    metadata={
                        "review_id": str(review.id),
                        "review_status": review.status,
                    },
                )
            record_authorization_audit(
                organization=locked_org,
                actor=actor,
                action="incident.postmortem_created" if is_new else "incident.postmortem_updated",
                target_type="incident",
                target_id=incident.id,
                correlation_id=correlation_id,
                metadata={
                    "review_id": str(review.id),
                    "review_status": review.status,
                    "service_id": str(locked_svc.id),
                    "environment_id": str(locked_env.id) if locked_env else None,
                    "actor_membership_id": str(actor_membership.id),
                },
            )
            return (
                PostIncidentReview.objects.select_related(
                    "organization",
                    "incident",
                    "created_by",
                    "updated_by",
                    "published_by",
                )
                .prefetch_related("affected_services")
                .get(pk=review.pk)
            )
    except PermissionDenied as exc:
        _record_denied_if_active_member(
            organization=organization,
            actor=actor,
            action="incident.postmortem_update_denied",
            target_type="incident",
            target_id=incident_id,
            correlation_id=correlation_id,
            exc=exc,
        )
        raise


def publish_post_incident_review(
    *,
    organization: Organization,
    actor: User,
    incident_id: uuid.UUID,
    correlation_id: str = "",
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> PostIncidentReview:
    """Publish a structured Post-Incident Review after validating required findings."""
    try:
        with transaction.atomic():
            locked_org = Organization.objects.select_for_update(no_key=True).get(pk=organization.pk)
            target = (
                Incident.objects.select_related("service", "environment")
                .filter(organization=locked_org, pk=incident_id)
                .first()
            )
            if target is None:
                raise Http404("Incident not found.")

            locked_svc = Service.objects.select_for_update(no_key=True).get(pk=target.service_id)
            locked_env = (
                Environment.objects.select_for_update(no_key=True).get(pk=target.environment_id)
                if target.environment_id is not None
                else None
            )
            incident = (
                Incident.objects.select_for_update(of=("self",), no_key=True)
                .select_related("service", "environment")
                .get(pk=target.pk)
            )
            actor_membership = _assert_postmortem_write_permission(
                organization=locked_org,
                actor=actor,
                service=locked_svc,
                environment=locked_env,
                resource_access_policy=resource_access_policy,
            )

            review = (
                PostIncidentReview.objects.select_for_update(of=("self",), no_key=True)
                .filter(organization=locked_org, incident=incident)
                .first()
            )
            if review is None:
                raise Http404("Post-incident review draft has not been created yet.")
            if not (review.summary or "").strip():
                raise ValidationError(
                    {"summary": ["A non-empty summary is required before publishing the post-incident review."]}
                )
            if not (review.root_cause or "").strip():
                raise ValidationError(
                    {"root_cause": ["Root cause findings are required before publishing the post-incident review."]}
                )

            now = timezone.now()
            review.status = PostIncidentReview.Status.PUBLISHED
            review.published_at = now
            review.published_by = actor
            review.updated_by = actor
            try:
                review.full_clean()
            except DjangoValidationError as exc:
                _raise_drf_validation(exc)
            review.save()

            if incident.status != Incident.Status.CLOSED:
                _record_timeline_event(
                    organization=locked_org,
                    incident=incident,
                    actor=actor,
                    actor_membership=actor_membership,
                    event_type=IncidentTimelineEvent.EventType.POSTMORTEM_UPDATED,
                    summary=f"Post-incident review published by {actor.email}.",
                    metadata={"review_id": str(review.id), "review_status": review.status},
                    occurred_at=now,
                )
            record_authorization_audit(
                organization=locked_org,
                actor=actor,
                action="incident.postmortem_published",
                target_type="incident",
                target_id=incident.id,
                correlation_id=correlation_id,
                metadata={
                    "review_id": str(review.id),
                    "service_id": str(locked_svc.id),
                    "environment_id": str(locked_env.id) if locked_env else None,
                    "actor_membership_id": str(actor_membership.id),
                },
            )
            return (
                PostIncidentReview.objects.select_related(
                    "organization",
                    "incident",
                    "created_by",
                    "updated_by",
                    "published_by",
                )
                .prefetch_related("affected_services")
                .get(pk=review.pk)
            )
    except PermissionDenied as exc:
        _record_denied_if_active_member(
            organization=organization,
            actor=actor,
            action="incident.postmortem_publish_denied",
            target_type="incident",
            target_id=incident_id,
            correlation_id=correlation_id,
            exc=exc,
        )
        raise


# ---------------------------------------------------------------------------
# Advanced Incident Correlation & Evidence-Based Root Cause Analysis (RCA)
# ---------------------------------------------------------------------------


def _serialize_correlation_link_for_api(link: IncidentCorrelationLink) -> dict[str, Any]:
    target_alert = link.related_alert
    target_incident = link.related_incident
    return {
        "id": str(link.id),
        "link_category": link.link_category,
        "relationship_direction": link.relationship_direction,
        "correlation_rule_key": link.correlation_rule_key,
        "correlation_score": link.correlation_score,
        "confidence_level": link.confidence_level,
        "evidence_classification": link.evidence_classification,
        "status": link.status,
        "evidence_summary": link.evidence_summary,
        "detected_at": link.detected_at.isoformat(),
        "last_evaluated_at": link.last_evaluated_at.isoformat(),
        "evaluation_version": link.evaluation_version,
        "related_alert": (
            {
                "id": str(target_alert.id),
                "title": target_alert.title,
                "severity": target_alert.severity,
                "status": target_alert.status,
                "service_id": str(target_alert.service_id),
                "service_name": target_alert.service.name,
                "service_slug": target_alert.service.slug,
                "environment_id": str(target_alert.environment_id) if target_alert.environment_id else None,
                "environment_slug": target_alert.environment.slug if target_alert.environment_id else None,
                "first_detected_at": target_alert.first_detected_at.isoformat(),
                "last_detected_at": target_alert.last_detected_at.isoformat(),
                "occurrence_count": target_alert.occurrence_count,
            }
            if target_alert is not None
            else None
        ),
        "related_incident": (
            {
                "id": str(target_incident.id),
                "title": target_incident.title,
                "severity": target_incident.severity,
                "status": target_incident.status,
                "service_id": str(target_incident.service_id),
                "service_name": target_incident.service.name,
                "service_slug": target_incident.service.slug,
                "environment_id": (
                    str(target_incident.environment_id) if target_incident.environment_id else None
                ),
                "environment_slug": (
                    target_incident.environment.slug if target_incident.environment_id else None
                ),
                "first_detected_at": target_incident.first_detected_at.isoformat(),
            }
            if target_incident is not None
            else None
        ),
    }


def _serialize_assessment_summary(assessment: IncidentRootCauseAssessment) -> dict[str, Any]:
    return {
        "id": str(assessment.id),
        "assessment_version": assessment.assessment_version,
        "trigger_reason": assessment.trigger_reason,
        "window_minutes": assessment.window_minutes,
        "top_candidate_service_id": (
            str(assessment.top_candidate_service_id) if assessment.top_candidate_service_id else None
        ),
        "top_candidate_service_name": (
            assessment.top_candidate_service.name if assessment.top_candidate_service_id else None
        ),
        "top_confidence_score": assessment.top_confidence_score,
        "top_confidence_level": assessment.top_confidence_level,
        "is_latest": assessment.is_latest,
        "evaluated_by_email": assessment.evaluated_by.email if assessment.evaluated_by_id else None,
        "evaluated_at": assessment.evaluated_at.isoformat(),
    }


def _serialize_correlation_decision(decision: IncidentCorrelationDecision) -> dict[str, Any]:
    return {
        "id": str(decision.id),
        "target_type": decision.target_type,
        "decision": decision.decision,
        "candidate_service_id": (
            str(decision.candidate_service_id) if decision.candidate_service_id else None
        ),
        "candidate_service_name": (
            decision.candidate_service.name if decision.candidate_service_id else None
        ),
        "correlation_link_id": (
            str(decision.correlation_link_id) if decision.correlation_link_id else None
        ),
        "related_incident_id": (
            str(decision.related_incident_id) if decision.related_incident_id else None
        ),
        "related_incident_title": (
            decision.related_incident.title if decision.related_incident_id else None
        ),
        "reason": decision.reason,
        "evidence_snapshot": decision.evidence_snapshot,
        "decided_by_email": decision.decided_by.email,
        "decided_at": decision.decided_at.isoformat(),
    }


def _build_actor_scope_filter(
    *,
    organization: Organization,
    actor: User,
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> tuple[
    dict[uuid.UUID, Service],
    dict[uuid.UUID, Environment],
    set[uuid.UUID],
    set[uuid.UUID],
    set[uuid.UUID],
    set[uuid.UUID],
]:
    """Precompute actor's permitted Service and Environment IDs inside organization."""
    services = {s.id: s for s in Service.objects.filter(organization=organization)}
    envs = {
        e.id: e
        for e in Environment.objects.select_related("service").filter(service__organization=organization)
    }
    permitted_inc_svcs: set[uuid.UUID] = set()
    permitted_inc_envs: set[uuid.UUID] = set()
    permitted_slo_svcs: set[uuid.UUID] = set()
    permitted_slo_envs: set[uuid.UUID] = set()

    for sid, svc in services.items():
        if any(
            has_permission(
                actor,
                perm,
                organization,
                resource=svc,
                resource_access_policy=resource_access_policy,
            )
            for perm in ("incident.view", "service.view", "dependency.view")
        ):
            permitted_inc_svcs.add(sid)
        if any(
            has_permission(
                actor,
                perm,
                organization,
                resource=svc,
                resource_access_policy=resource_access_policy,
            )
            for perm in ("slo.view", "incident.view", "service.view")
        ):
            permitted_slo_svcs.add(sid)

    for eid, env in envs.items():
        svc = env.service
        if has_permission(
            actor,
            "incident.view",
            organization,
            resource=svc,
            environment=env,
            resource_access_policy=resource_access_policy,
        ):
            permitted_inc_envs.add(eid)
        if any(
            has_permission(
                actor,
                perm,
                organization,
                resource=svc,
                environment=env,
                resource_access_policy=resource_access_policy,
            )
            for perm in ("slo.view", "incident.view", "service.view")
        ):
            permitted_slo_envs.add(eid)

    return (
        services,
        envs,
        permitted_inc_svcs,
        permitted_inc_envs,
        permitted_slo_svcs,
        permitted_slo_envs,
    )


def _format_filtered_correlation_response(
    *,
    organization: Organization,
    actor: User,
    incident: Incident,
    latest: IncidentRootCauseAssessment,
    links: list[IncidentCorrelationLink],
    history: list[IncidentRootCauseAssessment],
    decisions: list[IncidentCorrelationDecision],
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> dict[str, Any]:
    (
        _,
        _,
        permitted_inc_svcs,
        permitted_inc_envs,
        permitted_slo_svcs,
        permitted_slo_envs,
    ) = _build_actor_scope_filter(
        organization=organization,
        actor=actor,
        resource_access_policy=resource_access_policy,
    )

    def _can_view_inc_scope(svc_id: uuid.UUID, env_id: uuid.UUID | None) -> bool:
        if svc_id == incident.service_id and env_id == incident.environment_id:
            return True
        if env_id is not None:
            return env_id in permitted_inc_envs
        return svc_id in permitted_inc_svcs

    def _can_view_slo_scope(svc_id: uuid.UUID, env_id: uuid.UUID | None) -> bool:
        if env_id is not None:
            return env_id in permitted_slo_envs
        return svc_id in permitted_slo_svcs

    filtered_links: list[dict[str, Any]] = []
    allowed_alert_ids: set[str] = set()
    allowed_inc_ids: set[str] = {str(incident.id)}

    for lnk in links:
        if lnk.related_alert is not None:
            if not _can_view_inc_scope(lnk.related_alert.service_id, lnk.related_alert.environment_id):
                continue
            allowed_alert_ids.add(str(lnk.related_alert_id))
        elif lnk.related_incident is not None:
            if not _can_view_inc_scope(lnk.related_incident.service_id, lnk.related_incident.environment_id):
                continue
            allowed_inc_ids.add(str(lnk.related_incident_id))
        filtered_links.append(_serialize_correlation_link_for_api(lnk))

    raw_payload = dict(latest.assessment_payload or {})

    observed_facts = []
    for fact in raw_payload.get("observed_facts", []):
        sid_str = fact.get("service_id")
        eid_str = fact.get("environment_id")
        try:
            sid = uuid.UUID(sid_str)
            eid = uuid.UUID(eid_str) if eid_str else None
        except (TypeError, ValueError):
            continue
        if _can_view_inc_scope(sid, eid):
            observed_facts.append(fact)
            if fact.get("alert_id"):
                allowed_alert_ids.add(str(fact["alert_id"]))

    filtered_candidates = []
    allowed_service_names: set[str] = {incident.service.name}
    for cand in raw_payload.get("candidates", []):
        try:
            csid = uuid.UUID(cand.get("service_id", ""))
        except (TypeError, ValueError):
            continue
        if csid != incident.service_id and csid not in permitted_inc_svcs:
            continue
        allowed_service_names.add(str(cand.get("service_name", "")))
        filtered_downstreams = [
            d
            for d in cand.get("affected_downstream_services", [])
            if _is_uuid_in_set(d.get("service_id"), permitted_inc_svcs | {incident.service_id})
        ]
        filtered_candidates.append(
            {
                **cand,
                "related_alert_ids": [
                    aid for aid in cand.get("related_alert_ids", []) if aid in allowed_alert_ids
                ],
                "related_incident_ids": [
                    iid for iid in cand.get("related_incident_ids", []) if iid in allowed_inc_ids
                ],
                "affected_downstream_services": filtered_downstreams,
            }
        )

    confirmed_cand = next(
        (c for c in filtered_candidates if c.get("classification") == "confirmed_root_cause"),
        None,
    )

    inferred_relationships = [
        rel
        for rel in raw_payload.get("inferred_relationships", [])
        if rel.get("from_service") in allowed_service_names
        and rel.get("to_service") in allowed_service_names
    ]

    duplicate_candidates = []
    for dup in raw_payload.get("duplicate_incident_candidates", []):
        try:
            dsid = uuid.UUID(dup.get("service_id", ""))
            deid = uuid.UUID(dup["environment_id"]) if dup.get("environment_id") else None
        except (TypeError, ValueError):
            continue
        if _can_view_inc_scope(dsid, deid):
            duplicate_candidates.append(dup)

    affected_slos = []
    for slo in raw_payload.get("affected_slos", []):
        try:
            ssid = uuid.UUID(slo.get("service_id", ""))
            seid = uuid.UUID(slo["environment_id"]) if slo.get("environment_id") else None
        except (TypeError, ValueError):
            continue
        if _can_view_slo_scope(ssid, seid):
            affected_slos.append(slo)

    visible_decisions = []
    for dec in decisions:
        if dec.candidate_service_id and dec.candidate_service_id not in permitted_inc_svcs and dec.candidate_service_id != incident.service_id:
            continue
        if dec.related_incident is not None and not _can_view_inc_scope(
            dec.related_incident.service_id, dec.related_incident.environment_id
        ):
            continue
        visible_decisions.append(_serialize_correlation_decision(dec))

    return {
        "incident_id": str(incident.id),
        "assessment": _serialize_assessment_summary(latest),
        "window_minutes": raw_payload.get("window_minutes", latest.window_minutes),
        "window_start": raw_payload.get("window_start"),
        "window_end": raw_payload.get("window_end"),
        "focal_service": raw_payload.get("focal_service"),
        "observed_facts": observed_facts,
        "inferred_relationships": inferred_relationships,
        "candidates": filtered_candidates,
        "confirmed_root_cause": confirmed_cand,
        "system_top_candidate_service_id": (
            raw_payload.get("system_top_candidate_service_id")
            if any(
                c.get("service_id") == raw_payload.get("system_top_candidate_service_id")
                for c in filtered_candidates
            )
            else None
        ),
        "evidence_shift_detected": bool(raw_payload.get("evidence_shift_detected", False)),
        "duplicate_incident_candidates": duplicate_candidates,
        "affected_slos": affected_slos,
        "telemetry_gaps": raw_payload.get("telemetry_gaps", []),
        "correlation_links": filtered_links,
        "assessment_history": [_serialize_assessment_summary(item) for item in history],
        "operator_decisions": visible_decisions,
    }


def _is_uuid_in_set(raw: Any, allowed: set[uuid.UUID]) -> bool:
    try:
        return uuid.UUID(str(raw)) in allowed
    except (TypeError, ValueError):
        return False


def get_incident_correlation_and_rca(
    *,
    organization: Organization,
    actor: User,
    incident_id: uuid.UUID,
    window_minutes: int | None = None,
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> dict[str, Any]:
    """Retrieve latest deterministic correlation & RCA assessment for an Incident."""
    incident = get_incident(
        organization=organization,
        actor=actor,
        incident_id=incident_id,
        resource_access_policy=resource_access_policy,
    )
    requested_window = (
        clamp_window_minutes(window_minutes)
        if window_minutes is not None
        else None
    )
    latest = (
        IncidentRootCauseAssessment.objects.select_related(
            "top_candidate_service",
            "evaluated_by",
        )
        .filter(organization=organization, incident=incident, is_latest=True)
        .order_by("-assessment_version")
        .first()
    )
    if latest is None or (requested_window is not None and requested_window != latest.window_minutes):
        latest = evaluate_incident_correlation_and_rca(
            incident=incident,
            window_minutes=requested_window or DEFAULT_CORRELATION_WINDOW_MINUTES,
            trigger_reason="on_demand_read",
            actor=actor,
            record_timeline_on_change=False,
        )
        latest = (
            IncidentRootCauseAssessment.objects.select_related(
                "top_candidate_service",
                "evaluated_by",
            )
            .get(pk=latest.pk)
        )

    links = list(
        IncidentCorrelationLink.objects.select_related(
            "related_alert",
            "related_alert__service",
            "related_alert__environment",
            "related_incident",
            "related_incident__service",
            "related_incident__environment",
        )
        .filter(organization=organization, incident=incident)
        .order_by("-correlation_score", "-detected_at")
    )
    history = list(
        IncidentRootCauseAssessment.objects.select_related(
            "top_candidate_service",
            "evaluated_by",
        )
        .filter(organization=organization, incident=incident)
        .order_by("-assessment_version")[:20]
    )
    decisions = list(
        IncidentCorrelationDecision.objects.select_related(
            "decided_by",
            "candidate_service",
            "related_incident",
            "correlation_link",
        )
        .filter(organization=organization, incident=incident)
        .order_by("-decided_at", "-created_at")
    )
    return _format_filtered_correlation_response(
        organization=organization,
        actor=actor,
        incident=incident,
        latest=latest,
        links=links,
        history=history,
        decisions=decisions,
        resource_access_policy=resource_access_policy,
    )


def reevaluate_incident_correlation(
    *,
    organization: Organization,
    actor: User,
    incident_id: uuid.UUID,
    window_minutes: int | None = None,
    correlation_id: str = "",
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> dict[str, Any]:
    """Re-run correlation & RCA for an Incident using `incident.investigate`."""
    bounded_window = clamp_window_minutes(window_minutes)
    try:
        with transaction.atomic():
            locked_org, locked_svc, locked_env, incident, actor_membership = _lock_incident_for_mutation(
                organization=organization,
                actor=actor,
                incident_id=incident_id,
                permission_code="incident.investigate",
                denied_action="incident.correlation_reevaluate_denied",
                correlation_id=correlation_id,
                resource_access_policy=resource_access_policy,
            )
            if incident.status == Incident.Status.CLOSED:
                raise ValidationError(
                    {"status": ["Cannot re-evaluate correlation on a closed incident."]},
                    code="incident_closed",
                )

            assessment = evaluate_incident_correlation_and_rca(
                incident=incident,
                window_minutes=bounded_window,
                trigger_reason="manual_evaluation",
                actor=actor,
                record_timeline_on_change=True,
            )
            record_authorization_audit(
                organization=locked_org,
                actor=actor,
                action="incident.correlation_reevaluated",
                target_type="incident",
                target_id=incident.id,
                correlation_id=correlation_id,
                metadata={
                    "assessment_id": str(assessment.id),
                    "assessment_version": assessment.assessment_version,
                    "window_minutes": bounded_window,
                    "top_candidate_service_id": (
                        str(assessment.top_candidate_service_id)
                        if assessment.top_candidate_service_id
                        else None
                    ),
                    "service_id": str(locked_svc.id),
                    "environment_id": str(locked_env.id) if locked_env else None,
                    "actor_membership_id": str(actor_membership.id),
                },
            )
    except PermissionDenied as exc:
        _record_denied_if_active_member(
            organization=organization,
            actor=actor,
            action="incident.correlation_reevaluate_denied",
            target_type="incident",
            target_id=incident_id,
            correlation_id=correlation_id,
            exc=exc,
        )
        raise

    return get_incident_correlation_and_rca(
        organization=organization,
        actor=actor,
        incident_id=incident_id,
        resource_access_policy=resource_access_policy,
    )


def record_incident_correlation_decision(
    *,
    organization: Organization,
    actor: User,
    incident_id: uuid.UUID,
    target_type: str,
    decision: str,
    candidate_service_id: uuid.UUID | None = None,
    correlation_link_id: uuid.UUID | None = None,
    related_incident_id: uuid.UUID | None = None,
    reason: str = "",
    correlation_id: str = "",
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> dict[str, Any]:
    """Record an append-only operator decision on a root cause candidate, correlation link, or duplicate candidate."""
    cleaned_reason = (reason or "").strip()[:500]
    try:
        with transaction.atomic():
            locked_org, locked_svc, locked_env, incident, actor_membership = _lock_incident_for_mutation(
                organization=organization,
                actor=actor,
                incident_id=incident_id,
                permission_code="incident.update",
                denied_action="incident.correlation_decision_denied",
                correlation_id=correlation_id,
                resource_access_policy=resource_access_policy,
            )
            if incident.status == Incident.Status.CLOSED:
                raise ValidationError(
                    {"status": ["Cannot record correlation decisions on a closed incident."]},
                    code="incident_closed",
                )

            latest_before = (
                IncidentRootCauseAssessment.objects.filter(
                    organization=locked_org,
                    incident=incident,
                    is_latest=True,
                )
                .order_by("-assessment_version")
                .first()
            )
            latest_window = latest_before.window_minutes if latest_before else DEFAULT_CORRELATION_WINDOW_MINUTES
            latest_payload = latest_before.assessment_payload if latest_before else {}

            candidate_service: Service | None = None
            corr_link: IncidentCorrelationLink | None = None
            related_incident: Incident | None = None
            evidence_snapshot: dict[str, Any] = {}
            summary_target_label = ""

            if target_type == IncidentCorrelationDecision.TargetType.ROOT_CAUSE_CANDIDATE:
                if decision not in {
                    IncidentCorrelationDecision.DecisionType.CONFIRMED,
                    IncidentCorrelationDecision.DecisionType.REJECTED,
                }:
                    raise ValidationError(
                        {"decision": ["Root cause candidate decisions must be 'confirmed' or 'rejected'."]},
                        code="invalid_decision_for_target",
                    )
                if candidate_service_id is None:
                    raise ValidationError(
                        {"candidate_service_id": ["candidate_service_id is required for root_cause_candidate."]},
                        code="missing_candidate_service",
                    )
                candidate_service = Service.objects.filter(
                    organization=locked_org, pk=candidate_service_id
                ).first()
                if candidate_service is None:
                    raise Http404("Candidate service not found.")
                if candidate_service.id != incident.service_id and not any(
                    has_permission(
                        actor,
                        perm,
                        locked_org,
                        resource=candidate_service,
                        resource_access_policy=resource_access_policy,
                    )
                    for perm in ("incident.view", "service.view", "dependency.view")
                ):
                    raise PermissionDenied(
                        detail="Missing access to inspect candidate service scope.",
                        code="permission_denied",
                    )
                summary_target_label = f"root-cause candidate '{candidate_service.name}'"
                cand_entry = next(
                    (
                        c
                        for c in latest_payload.get("candidates", [])
                        if c.get("service_id") == str(candidate_service.id)
                    ),
                    None,
                )
                if cand_entry:
                    evidence_snapshot = {
                        "assessment_version": latest_before.assessment_version if latest_before else None,
                        "score": cand_entry.get("score"),
                        "confidence_level": cand_entry.get("confidence_level"),
                        "supporting_evidence": cand_entry.get("supporting_evidence", [])[:5],
                    }

            elif target_type == IncidentCorrelationDecision.TargetType.CORRELATION_LINK:
                if decision not in {
                    IncidentCorrelationDecision.DecisionType.ACCEPTED,
                    IncidentCorrelationDecision.DecisionType.REJECTED,
                    IncidentCorrelationDecision.DecisionType.DISMISSED,
                }:
                    raise ValidationError(
                        {"decision": ["Correlation link decisions must be 'accepted', 'rejected', or 'dismissed'."]},
                        code="invalid_decision_for_target",
                    )
                if correlation_link_id is None:
                    raise ValidationError(
                        {"correlation_link_id": ["correlation_link_id is required for correlation_link."]},
                        code="missing_correlation_link",
                    )
                corr_link = (
                    IncidentCorrelationLink.objects.select_related(
                        "related_alert",
                        "related_alert__service",
                        "related_alert__environment",
                        "related_incident",
                        "related_incident__service",
                        "related_incident__environment",
                    )
                    .filter(organization=locked_org, incident=incident, pk=correlation_link_id)
                    .first()
                )
                if corr_link is None:
                    raise Http404("Correlation link not found.")
                if corr_link.related_alert is not None:
                    require_permission(
                        actor,
                        "incident.view",
                        locked_org,
                        resource=corr_link.related_alert.service,
                        environment=corr_link.related_alert.environment,
                        resource_access_policy=resource_access_policy,
                    )
                elif corr_link.related_incident is not None:
                    require_permission(
                        actor,
                        "incident.view",
                        locked_org,
                        resource=corr_link.related_incident.service,
                        environment=corr_link.related_incident.environment,
                        resource_access_policy=resource_access_policy,
                    )
                summary_target_label = f"correlation link '{corr_link.correlation_rule_key}'"
                evidence_snapshot = {
                    "correlation_score": corr_link.correlation_score,
                    "confidence_level": corr_link.confidence_level,
                    "rule_key": corr_link.correlation_rule_key,
                }

            elif target_type == IncidentCorrelationDecision.TargetType.DUPLICATE_INCIDENT:
                if decision not in {
                    IncidentCorrelationDecision.DecisionType.ACCEPTED,
                    IncidentCorrelationDecision.DecisionType.REJECTED,
                    IncidentCorrelationDecision.DecisionType.DISMISSED,
                }:
                    raise ValidationError(
                        {"decision": ["Duplicate incident decisions must be 'accepted', 'rejected', or 'dismissed'."]},
                        code="invalid_decision_for_target",
                    )
                if related_incident_id is None:
                    raise ValidationError(
                        {"related_incident_id": ["related_incident_id is required for duplicate_incident."]},
                        code="missing_related_incident",
                    )
                if related_incident_id == incident.id:
                    raise ValidationError(
                        {"related_incident_id": ["Cannot mark an incident as a duplicate of itself."]},
                        code="self_duplicate_invalid",
                    )
                related_incident = (
                    Incident.objects.select_related("service", "environment")
                    .filter(organization=locked_org, pk=related_incident_id)
                    .first()
                )
                if related_incident is None:
                    raise Http404("Related incident not found.")
                require_permission(
                    actor,
                    "incident.view",
                    locked_org,
                    resource=related_incident.service,
                    environment=related_incident.environment,
                    resource_access_policy=resource_access_policy,
                )
                summary_target_label = f"duplicate incident '{related_incident.title}'"
                evidence_snapshot = {
                    "related_incident_status": related_incident.status,
                    "related_incident_service": related_incident.service.slug,
                }
            else:
                raise ValidationError(
                    {"target_type": [f"Unsupported decision target_type '{target_type}'."]},
                    code="invalid_target_type",
                )

            now = timezone.now()
            dec_obj = IncidentCorrelationDecision(
                organization=locked_org,
                incident=incident,
                target_type=target_type,
                candidate_service=candidate_service,
                correlation_link=corr_link,
                related_incident=related_incident,
                decision=decision,
                reason=cleaned_reason,
                evidence_snapshot=evidence_snapshot,
                decided_by=actor,
                decided_by_membership=actor_membership,
                decided_at=now,
            )
            try:
                dec_obj.full_clean()
                dec_obj.save()
            except DjangoValidationError as exc:
                _raise_drf_validation(exc)

            # Re-evaluate so the latest assessment reflects operator confirmation/rejection cleanly
            # while keeping all historical versions and decisions intact.
            evaluate_incident_correlation_and_rca(
                incident=incident,
                window_minutes=latest_window,
                trigger_reason="operator_decision",
                actor=actor,
                record_timeline_on_change=False,
            )

            _record_timeline_event(
                organization=locked_org,
                incident=incident,
                actor=actor,
                actor_membership=actor_membership,
                event_type=IncidentTimelineEvent.EventType.ROOT_CAUSE_DECISION,
                summary=(
                    f"Operator {actor.email} recorded '{decision}' on {summary_target_label}"
                    f"{f': {cleaned_reason}' if cleaned_reason else '.'}"
                ),
                metadata={
                    "decision_id": str(dec_obj.id),
                    "target_type": target_type,
                    "decision": decision,
                    "candidate_service_id": str(candidate_service.id) if candidate_service else None,
                    "correlation_link_id": str(corr_link.id) if corr_link else None,
                    "related_incident_id": str(related_incident.id) if related_incident else None,
                    "reason": cleaned_reason,
                },
                occurred_at=now,
            )
            record_authorization_audit(
                organization=locked_org,
                actor=actor,
                action="incident.correlation_decision_recorded",
                target_type="incident",
                target_id=incident.id,
                correlation_id=correlation_id,
                metadata={
                    "decision_id": str(dec_obj.id),
                    "target_type": target_type,
                    "decision": decision,
                    "candidate_service_id": str(candidate_service.id) if candidate_service else None,
                    "correlation_link_id": str(corr_link.id) if corr_link else None,
                    "related_incident_id": str(related_incident.id) if related_incident else None,
                    "service_id": str(locked_svc.id),
                    "environment_id": str(locked_env.id) if locked_env else None,
                    "actor_membership_id": str(actor_membership.id),
                },
            )
    except PermissionDenied as exc:
        _record_denied_if_active_member(
            organization=organization,
            actor=actor,
            action="incident.correlation_decision_denied",
            target_type="incident",
            target_id=incident_id,
            correlation_id=correlation_id,
            exc=exc,
        )
        raise

    result = get_incident_correlation_and_rca(
        organization=organization,
        actor=actor,
        incident_id=incident_id,
        resource_access_policy=resource_access_policy,
    )
    result["decision"] = _serialize_correlation_decision(dec_obj)
    return result


def get_organization_correlation_overview(
    *,
    organization: Organization,
    actor: User,
    window_minutes: int = DEFAULT_CORRELATION_WINDOW_MINUTES,
    include_resolved: bool = False,
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> dict[str, Any]:
    """Return RBAC-filtered correlation clusters, duplicate warnings, and suspected root causes."""
    bounded_window = clamp_window_minutes(window_minutes)
    visible_incidents = list_incidents(
        organization=organization,
        actor=actor,
        ordering="open_first",
        resource_access_policy=resource_access_policy,
    )
    if not include_resolved:
        visible_incidents = [
            inc for inc in visible_incidents if inc.status in Incident.ACTIVE_STATUSES
        ]
    visible_incidents = visible_incidents[:40]

    (
        _,
        _,
        permitted_inc_svcs,
        permitted_inc_envs,
        _,
        _,
    ) = _build_actor_scope_filter(
        organization=organization,
        actor=actor,
        resource_access_policy=resource_access_policy,
    )

    def _can_view_scope(svc_id: uuid.UUID, env_id: uuid.UUID | None) -> bool:
        if env_id is not None:
            return env_id in permitted_inc_envs
        return svc_id in permitted_inc_svcs

    incident_assessments: list[dict[str, Any]] = []
    duplicate_clusters: list[dict[str, Any]] = []
    cascade_clusters: list[dict[str, Any]] = []
    seen_dup_pairs: set[tuple[str, str]] = set()
    root_cause_counts: dict[str, dict[str, Any]] = {}
    confirmed_count = 0

    visible_ids = [inc.id for inc in visible_incidents]
    latest_by_incident: dict[uuid.UUID, IncidentRootCauseAssessment] = {}
    if visible_ids:
        for row in (
            IncidentRootCauseAssessment.objects.select_related("top_candidate_service")
            .filter(organization=organization, incident_id__in=visible_ids, is_latest=True)
            .order_by("-assessment_version")
        ):
            latest_by_incident.setdefault(row.incident_id, row)

    links_by_incident: dict[uuid.UUID, list[IncidentCorrelationLink]] = {}
    if visible_ids:
        for lnk in (
            IncidentCorrelationLink.objects.select_related("related_alert", "related_incident")
            .filter(organization=organization, incident_id__in=visible_ids)
            .exclude(status=IncidentCorrelationLink.Status.REJECTED)
        ):
            links_by_incident.setdefault(lnk.incident_id, []).append(lnk)

    for inc in visible_incidents:
        latest = latest_by_incident.get(inc.id)
        if latest is None:
            latest = evaluate_incident_correlation_and_rca(
                incident=inc,
                window_minutes=bounded_window,
                trigger_reason="overview_read",
                actor=None,
                record_timeline_on_change=False,
            )

        payload = latest.assessment_payload or {}
        candidates = [
            c
            for c in payload.get("candidates", [])
            if _is_uuid_in_set(c.get("service_id"), permitted_inc_svcs | {inc.service_id})
        ]
        confirmed = next(
            (c for c in candidates if c.get("classification") == "confirmed_root_cause"),
            None,
        )
        if confirmed:
            confirmed_count += 1
        top_cand = confirmed or next(
            (c for c in candidates if c.get("classification") != "rejected_by_operator"),
            None,
        )
        if top_cand:
            rc_sid = str(top_cand["service_id"])
            entry = root_cause_counts.setdefault(
                rc_sid,
                {
                    "service_id": rc_sid,
                    "service_name": top_cand.get("service_name"),
                    "service_slug": top_cand.get("service_slug"),
                    "incident_count": 0,
                    "confirmed_count": 0,
                },
            )
            entry["incident_count"] += 1
            if confirmed and confirmed.get("service_id") == rc_sid:
                entry["confirmed_count"] += 1

        visible_dups = []
        for dup in payload.get("duplicate_incident_candidates", []):
            try:
                dsid = uuid.UUID(dup.get("service_id", ""))
                deid = uuid.UUID(dup["environment_id"]) if dup.get("environment_id") else None
            except (TypeError, ValueError):
                continue
            if _can_view_scope(dsid, deid):
                visible_dups.append(dup)
                pair = tuple(sorted([str(inc.id), str(dup["incident_id"])]))
                if pair not in seen_dup_pairs:
                    seen_dup_pairs.add(pair)
                    duplicate_clusters.append(
                        {
                            "primary_incident_id": str(inc.id),
                            "primary_incident_title": inc.title,
                            "duplicate_incident_id": dup["incident_id"],
                            "duplicate_incident_title": dup["title"],
                            "service_id": dup["service_id"],
                            "service_name": dup["service_name"],
                            "score": dup["score"],
                            "confidence_level": dup["confidence_level"],
                            "reasons": dup.get("reasons", []),
                        }
                    )

        visible_links_count = sum(
            1
            for lnk in links_by_incident.get(inc.id, ())
            if (
                (lnk.related_alert and _can_view_scope(lnk.related_alert.service_id, lnk.related_alert.environment_id))
                or (lnk.related_incident and _can_view_scope(lnk.related_incident.service_id, lnk.related_incident.environment_id))
            )
        )

        if top_cand and top_cand.get("service_id") != str(inc.service_id):
            cascade_clusters.append(
                {
                    "incident_id": str(inc.id),
                    "incident_title": inc.title,
                    "incident_service_id": str(inc.service_id),
                    "incident_service_name": inc.service.name,
                    "suspected_root_cause_service_id": top_cand["service_id"],
                    "suspected_root_cause_service_name": top_cand["service_name"],
                    "score": top_cand["score"],
                    "confidence_level": top_cand["confidence_level"],
                    "classification": top_cand["classification"],
                }
            )

        incident_assessments.append(
            {
                "incident_id": str(inc.id),
                "title": inc.title,
                "status": inc.status,
                "severity": inc.severity,
                "service_id": str(inc.service_id),
                "service_name": inc.service.name,
                "environment_slug": inc.environment.slug if inc.environment_id else None,
                "assessment_version": latest.assessment_version,
                "top_candidate_service_id": top_cand["service_id"] if top_cand else None,
                "top_candidate_service_name": top_cand["service_name"] if top_cand else None,
                "top_confidence_score": top_cand["score"] if top_cand else None,
                "top_confidence_level": (
                    top_cand["confidence_level"]
                    if top_cand
                    else IncidentRootCauseAssessment.ConfidenceLevel.INSUFFICIENT
                ),
                "is_confirmed": bool(confirmed),
                "duplicate_candidates_count": len(visible_dups),
                "correlated_links_count": visible_links_count,
            }
        )

    top_suspected = sorted(
        root_cause_counts.values(),
        key=lambda x: (x["confirmed_count"], x["incident_count"]),
        reverse=True,
    )[:5]

    return {
        "window_minutes": bounded_window,
        "summary": {
            "total_incidents": len(incident_assessments),
            "incidents_with_confirmed_root_cause": confirmed_count,
            "duplicate_cluster_count": len(duplicate_clusters),
            "cascade_cluster_count": len(cascade_clusters),
            "top_suspected_services": top_suspected,
        },
        "duplicate_clusters": duplicate_clusters,
        "cascade_clusters": cascade_clusters,
        "incident_assessments": incident_assessments,
    }


def _can_view_evidence_source(
    *,
    actor: User,
    organization: Organization,
    service: Service | None,
    environment: Environment | None,
    resource_access_policy: ResourceAccessPolicy | None = None,
    perm_cache: dict[tuple[uuid.UUID | None, uuid.UUID | None], bool] | None = None,
) -> bool:
    if service is None:
        return True
    key = (service.id, environment.id if environment is not None else None)
    if perm_cache is not None and key in perm_cache:
        return perm_cache[key]
    allowed = has_permission(
        actor,
        "incident.view",
        organization,
        resource=service,
        environment=environment,
        resource_access_policy=resource_access_policy,
    ) or has_permission(
        actor,
        "service.view",
        organization,
        resource=service,
        environment=environment,
        resource_access_policy=resource_access_policy,
    )
    if perm_cache is not None:
        perm_cache[key] = allowed
    return allowed


def _build_safe_evidence_snapshot(
    source_type: str,
    source_obj: Any,
    extra: dict[str, Any] | None = None,
) -> tuple[str, dict[str, Any]]:
    """Build strictly allowlisted non-secret summary snapshot for an attached evidence item."""
    if source_type == IncidentEvidenceItem.SourceType.LOG_EVENT:
        ev: LogEvent = source_obj
        attrs = ev.attributes if isinstance(ev.attributes, dict) else {}
        summary = {
            "severity": ev.severity,
            "message": (ev.message or "")[:240],
            "occurred_at": ev.occurred_at.isoformat() if ev.occurred_at else None,
            "source": (ev.source or "")[:64],
            "trace_id": str(attrs.get("trace_id") or "").strip()[:128] or None,
            "request_id": str(attrs.get("request_id") or "").strip()[:128] or None,
            "correlation_id": str(attrs.get("correlation_id") or "").strip()[:128] or None,
        }
        label = f"{ev.severity.upper()} log: {str(ev.message or ev.id)[:160]}"
        return label[:255], {k: v for k, v in summary.items() if v is not None}

    if source_type == IncidentEvidenceItem.SourceType.TRACE:
        spans: list[TraceSpan] = source_obj
        first = spans[0]
        trace_id = first.trace_id
        error_count = sum(1 for sp in spans if sp.status_code == TraceSpan.StatusCode.ERROR)
        max_duration = max((float(sp.duration_ms) for sp in spans), default=0.0)
        summary = {
            "trace_id": trace_id,
            "span_count": len(spans),
            "error_span_count": error_count,
            "max_duration_ms": round(max_duration, 2),
            "root_span_name": (first.name or "")[:160],
        }
        label = f"Trace {trace_id[:24]} ({len(spans)} spans)"
        return label[:255], summary

    if source_type == IncidentEvidenceItem.SourceType.TRACE_SPAN:
        sp: TraceSpan = source_obj
        summary = {
            "trace_id": sp.trace_id,
            "span_id": sp.span_id,
            "parent_span_id": sp.parent_span_id or None,
            "name": (sp.name or "")[:160],
            "status_code": sp.status_code,
            "duration_ms": round(float(sp.duration_ms), 2),
            "started_at": sp.started_at.isoformat() if sp.started_at else None,
        }
        label = f"Span {sp.name} ({sp.span_id[:16]})"
        return label[:255], {k: v for k, v in summary.items() if v is not None}

    if source_type == IncidentEvidenceItem.SourceType.ALERT:
        alert: Alert = source_obj
        summary = {
            "alert_title": (alert.title or "")[:180],
            "severity": alert.severity,
            "status": alert.status,
            "fingerprint": (alert.fingerprint or "")[:64],
            "last_detected_at": alert.last_detected_at.isoformat() if alert.last_detected_at else None,
        }
        label = f"Alert: {str(alert.title or alert.id)[:180]}"
        return label[:255], {k: v for k, v in summary.items() if v is not None}

    if source_type == IncidentEvidenceItem.SourceType.METRIC_SERIES:
        series: MetricSeries = source_obj
        summary = {
            "metric_name": (series.name or "")[:160],
            "unit": (series.unit or "")[:32],
            "last_point_at": series.last_point_at.isoformat() if series.last_point_at else None,
        }
        label = f"Metric: {str(series.name or series.id)[:180]}"
        return label[:255], {k: v for k, v in summary.items() if v is not None}

    return str(extra or ""), {}


def _serialize_confirmed_evidence_for_incident(
    *,
    organization: Organization,
    actor: User,
    incident: Incident,
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> list[dict[str, Any]]:
    """Return active IncidentEvidenceItems enriched with batched live source status and RBAC redaction."""
    items = list(
        IncidentEvidenceItem.objects.select_related(
            "source_service",
            "source_environment",
            "attached_by",
        )
        .filter(
            organization=organization,
            incident=incident,
            removed_at__isnull=True,
        )
        .order_by("-created_at", "-id")
    )
    if not items:
        return []

    log_ids: list[uuid.UUID] = []
    alert_ids: list[uuid.UUID] = []
    metric_ids: list[uuid.UUID] = []
    trace_ids: list[str] = []
    span_ids: list[str] = []
    for item in items:
        if item.source_type == IncidentEvidenceItem.SourceType.LOG_EVENT:
            try:
                log_ids.append(uuid.UUID(item.source_identifier))
            except ValueError:
                pass
        elif item.source_type == IncidentEvidenceItem.SourceType.ALERT:
            try:
                alert_ids.append(uuid.UUID(item.source_identifier))
            except ValueError:
                pass
        elif item.source_type == IncidentEvidenceItem.SourceType.METRIC_SERIES:
            try:
                metric_ids.append(uuid.UUID(item.source_identifier))
            except ValueError:
                pass
        elif item.source_type == IncidentEvidenceItem.SourceType.TRACE:
            trace_ids.append(item.source_identifier)
        elif item.source_type == IncidentEvidenceItem.SourceType.TRACE_SPAN:
            span_ids.append(item.source_identifier)

    existing_logs = (
        set(
            str(pk)
            for pk in LogEvent.objects.filter(organization=organization, id__in=log_ids).values_list(
                "id", flat=True
            )
        )
        if log_ids
        else set()
    )
    existing_alerts = (
        set(
            str(pk)
            for pk in Alert.objects.filter(organization=organization, id__in=alert_ids).values_list(
                "id", flat=True
            )
        )
        if alert_ids
        else set()
    )
    existing_metrics = (
        set(
            str(pk)
            for pk in MetricSeries.objects.filter(
                organization=organization, id__in=metric_ids
            ).values_list("id", flat=True)
        )
        if metric_ids
        else set()
    )
    existing_traces = (
        set(
            TraceSpan.objects.filter(organization=organization, trace_id__in=trace_ids).values_list(
                "trace_id", flat=True
            )
        )
        if trace_ids
        else set()
    )
    existing_spans_by_id = (
        set(
            TraceSpan.objects.filter(organization=organization, span_id__in=span_ids).values_list(
                "span_id", flat=True
            )
        )
        if span_ids
        else set()
    )

    perm_cache: dict[tuple[uuid.UUID | None, uuid.UUID | None], bool] = {}
    results: list[dict[str, Any]] = []
    for item in items:
        can_view = _can_view_evidence_source(
            actor=actor,
            organization=organization,
            service=item.source_service,
            environment=item.source_environment,
            resource_access_policy=resource_access_policy,
            perm_cache=perm_cache,
        )
        if not can_view:
            results.append(
                {
                    "id": str(item.id),
                    "incident": str(item.incident_id),
                    "source_type": item.source_type,
                    "source_identifier": None,
                    "source_label": "Restricted evidence source",
                    "confidence_class": item.confidence_class,
                    "is_confirmed": True,
                    "source_status": "restricted",
                    "source_service_id": None,
                    "source_service_name": None,
                    "source_environment_id": None,
                    "source_environment_name": None,
                    "evidence_note": "",
                    "snapshot_summary": {},
                    "attached_by_email": item.attached_by.email if item.attached_by_id else None,
                    "created_at": item.created_at.isoformat(),
                    "redacted": True,
                }
            )
            continue

        if item.source_type == IncidentEvidenceItem.SourceType.LOG_EVENT:
            available = item.source_identifier in existing_logs
        elif item.source_type == IncidentEvidenceItem.SourceType.ALERT:
            available = item.source_identifier in existing_alerts
        elif item.source_type == IncidentEvidenceItem.SourceType.METRIC_SERIES:
            available = item.source_identifier in existing_metrics
        elif item.source_type == IncidentEvidenceItem.SourceType.TRACE:
            available = item.source_identifier in existing_traces
        else:
            available = item.source_identifier in existing_spans_by_id

        results.append(
            {
                "id": str(item.id),
                "incident": str(item.incident_id),
                "source_type": item.source_type,
                "source_identifier": item.source_identifier,
                "source_label": item.source_label,
                "confidence_class": item.confidence_class,
                "is_confirmed": True,
                "source_status": "available" if available else "unavailable",
                "source_service_id": str(item.source_service_id) if item.source_service_id else None,
                "source_service_name": item.source_service.name if item.source_service_id else None,
                "source_environment_id": (
                    str(item.source_environment_id) if item.source_environment_id else None
                ),
                "source_environment_name": (
                    item.source_environment.name if item.source_environment_id else None
                ),
                "evidence_note": item.evidence_note,
                "snapshot_summary": item.snapshot_summary if isinstance(item.snapshot_summary, dict) else {},
                "attached_by_email": item.attached_by.email if item.attached_by_id else None,
                "created_at": item.created_at.isoformat(),
                "redacted": False,
            }
        )
    return results


def list_incident_evidence_items(
    *,
    organization: Organization,
    actor: User,
    incident_id: uuid.UUID,
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> list[dict[str, Any]]:
    """List explicitly confirmed evidence items attached to a permitted Incident."""
    incident = get_incident(
        organization=organization,
        actor=actor,
        incident_id=incident_id,
        resource_access_policy=resource_access_policy,
    )
    return _serialize_confirmed_evidence_for_incident(
        organization=organization,
        actor=actor,
        incident=incident,
        resource_access_policy=resource_access_policy,
    )


def _resolve_evidence_source(
    *,
    organization: Organization,
    source_type: str,
    source_identifier: str,
) -> tuple[Any, Service | None, Environment | None, str]:
    """Resolve real tenant-scoped source record or raise Http404 / ValidationError."""
    cleaned_id = (source_identifier or "").strip()
    if not cleaned_id:
        raise ValidationError({"source_identifier": ["Source identifier is required."]})

    if source_type == IncidentEvidenceItem.SourceType.LOG_EVENT:
        try:
            pk = uuid.UUID(cleaned_id)
        except ValueError as exc:
            raise ValidationError(
                {"source_identifier": ["log_event identifier must be a valid UUID."]}
            ) from exc
        obj = (
            LogEvent.objects.select_related("service", "environment")
            .filter(organization=organization, pk=pk)
            .first()
        )
        if obj is None:
            raise Http404("Log event not found.")
        return obj, obj.service, obj.environment, str(obj.id)

    if source_type == IncidentEvidenceItem.SourceType.ALERT:
        try:
            pk = uuid.UUID(cleaned_id)
        except ValueError as exc:
            raise ValidationError(
                {"source_identifier": ["alert identifier must be a valid UUID."]}
            ) from exc
        obj = (
            Alert.objects.select_related("service", "environment")
            .filter(organization=organization, pk=pk)
            .first()
        )
        if obj is None:
            raise Http404("Alert not found.")
        return obj, obj.service, obj.environment, str(obj.id)

    if source_type == IncidentEvidenceItem.SourceType.METRIC_SERIES:
        try:
            pk = uuid.UUID(cleaned_id)
        except ValueError as exc:
            raise ValidationError(
                {"source_identifier": ["metric_series identifier must be a valid UUID."]}
            ) from exc
        obj = (
            MetricSeries.objects.select_related("service", "environment")
            .filter(organization=organization, pk=pk)
            .first()
        )
        if obj is None:
            raise Http404("Metric series not found.")
        return obj, obj.service, obj.environment, str(obj.id)

    if source_type == IncidentEvidenceItem.SourceType.TRACE:
        if not _SAFE_CONTEXT_TOKEN_RE.match(cleaned_id):
            raise ValidationError(
                {"source_identifier": ["trace identifier contains invalid characters."]}
            )
        spans = list(
            TraceSpan.objects.select_related("service", "environment")
            .filter(organization=organization, trace_id=cleaned_id)
            .order_by("started_at", "id")[:50]
        )
        if not spans:
            raise Http404("Trace not found.")
        return spans, spans[0].service, spans[0].environment, cleaned_id

    if source_type == IncidentEvidenceItem.SourceType.TRACE_SPAN:
        if not _SAFE_CONTEXT_TOKEN_RE.match(cleaned_id):
            raise ValidationError(
                {"source_identifier": ["trace_span identifier contains invalid characters."]}
            )
        obj = (
            TraceSpan.objects.select_related("service", "environment")
            .filter(organization=organization, span_id=cleaned_id)
            .order_by("started_at", "id")
            .first()
        )
        if obj is None:
            raise Http404("Trace span not found.")
        return obj, obj.service, obj.environment, obj.span_id

    raise ValidationError({"source_type": [f"Unsupported source_type '{source_type}'."]})


def attach_incident_evidence(
    *,
    organization: Organization,
    actor: User,
    incident_id: uuid.UUID,
    source_type: str,
    source_identifier: str,
    evidence_note: str = "",
    correlation_id: str = "",
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> tuple[dict[str, Any], bool]:
    """Attach an existing, permitted, same-org telemetry/alert record as confirmed Incident evidence."""
    cleaned_note = (evidence_note or "").strip()[:500]
    try:
        with transaction.atomic():
            locked_org, locked_svc, locked_env, incident, actor_membership = _lock_incident_for_mutation(
                organization=organization,
                actor=actor,
                incident_id=incident_id,
                permission_code="incident.update",
                denied_action="incident.evidence_attach_denied",
                correlation_id=correlation_id,
                resource_access_policy=resource_access_policy,
            )
            if incident.status == Incident.Status.CLOSED:
                raise ValidationError(
                    {"status": ["Cannot attach evidence to a closed incident."]},
                    code="incident_closed",
                )

            source_obj, src_svc, src_env, canonical_id = _resolve_evidence_source(
                organization=locked_org,
                source_type=source_type,
                source_identifier=source_identifier,
            )
            if not _can_view_evidence_source(
                actor=actor,
                organization=locked_org,
                service=src_svc,
                environment=src_env,
                resource_access_policy=resource_access_policy,
            ):
                exc = PermissionDenied(
                    "You do not have permission to attach evidence from this source scope.",
                    code="source_scope_denied",
                )
                _record_denied_if_active_member(
                    organization=locked_org,
                    actor=actor,
                    action="incident.evidence_attach_denied",
                    target_type="incident",
                    target_id=incident.id,
                    exc=exc,
                    correlation_id=correlation_id,
                    extra_metadata={"source_type": source_type, "reason": "source_scope_denied"},
                )
                raise exc

            existing = (
                IncidentEvidenceItem.objects.select_related(
                    "source_service",
                    "source_environment",
                    "attached_by",
                )
                .filter(
                    organization=locked_org,
                    incident=incident,
                    source_type=source_type,
                    source_identifier=canonical_id,
                    removed_at__isnull=True,
                )
                .first()
            )
            if existing is not None:
                serialized = [
                    row
                    for row in _serialize_confirmed_evidence_for_incident(
                        organization=locked_org,
                        actor=actor,
                        incident=incident,
                        resource_access_policy=resource_access_policy,
                    )
                    if row["id"] == str(existing.id)
                ]
                return serialized[0], False

            source_label, snapshot_summary = _build_safe_evidence_snapshot(source_type, source_obj)
            try:
                item = IncidentEvidenceItem.objects.create(
                    organization=locked_org,
                    incident=incident,
                    source_type=source_type,
                    source_identifier=canonical_id,
                    source_label=source_label,
                    confidence_class=IncidentEvidenceItem.ConfidenceClass.EXPLICIT_CONFIRMED,
                    source_service=src_svc,
                    source_environment=src_env,
                    evidence_note=cleaned_note,
                    snapshot_summary=snapshot_summary,
                    attached_by=actor,
                    attached_by_membership=actor_membership,
                )
            except IntegrityError:
                existing = IncidentEvidenceItem.objects.get(
                    organization=locked_org,
                    incident=incident,
                    source_type=source_type,
                    source_identifier=canonical_id,
                    removed_at__isnull=True,
                )
                serialized = [
                    row
                    for row in _serialize_confirmed_evidence_for_incident(
                        organization=locked_org,
                        actor=actor,
                        incident=incident,
                        resource_access_policy=resource_access_policy,
                    )
                    if row["id"] == str(existing.id)
                ]
                return serialized[0], False

            _record_timeline_event(
                organization=locked_org,
                incident=incident,
                actor=actor,
                actor_membership=actor_membership,
                event_type=IncidentTimelineEvent.EventType.EVIDENCE_ATTACHED,
                summary=f"Attached {source_type} evidence: {source_label}"[:500],
                metadata={
                    "evidence_item_id": str(item.id),
                    "source_type": source_type,
                    "source_identifier": canonical_id,
                    "confidence_class": item.confidence_class,
                },
            )
            record_authorization_audit(
                organization=locked_org,
                actor=actor,
                action="incident.evidence_attached",
                target_type="incident",
                target_id=incident.id,
                correlation_id=correlation_id,
                metadata={
                    "evidence_item_id": str(item.id),
                    "source_type": source_type,
                    "service_id": str(locked_svc.id),
                    "environment_id": str(locked_env.id) if locked_env else None,
                    "actor_membership_id": str(actor_membership.id),
                },
            )
            serialized = [
                row
                for row in _serialize_confirmed_evidence_for_incident(
                    organization=locked_org,
                    actor=actor,
                    incident=incident,
                    resource_access_policy=resource_access_policy,
                )
                if row["id"] == str(item.id)
            ]
            return serialized[0], True
    except PermissionDenied:
        raise


def remove_incident_evidence(
    *,
    organization: Organization,
    actor: User,
    incident_id: uuid.UUID,
    evidence_id: uuid.UUID,
    reason: str = "",
    correlation_id: str = "",
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> dict[str, Any]:
    """Soft-remove a confirmed evidence item while preserving audit history."""
    cleaned_reason = (reason or "").strip()[:300]
    with transaction.atomic():
        locked_org, locked_svc, locked_env, incident, actor_membership = _lock_incident_for_mutation(
            organization=organization,
            actor=actor,
            incident_id=incident_id,
            permission_code="incident.update",
            denied_action="incident.evidence_remove_denied",
            correlation_id=correlation_id,
            resource_access_policy=resource_access_policy,
        )
        if incident.status == Incident.Status.CLOSED:
            raise ValidationError(
                {"status": ["Cannot remove evidence from a closed incident."]},
                code="incident_closed",
            )
        item = (
            IncidentEvidenceItem.objects.select_for_update()
            .filter(
                organization=locked_org,
                incident=incident,
                pk=evidence_id,
                removed_at__isnull=True,
            )
            .first()
        )
        if item is None:
            raise Http404("Evidence item not found.")

        item.removed_at = timezone.now()
        item.removed_by = actor
        item.removed_reason = cleaned_reason
        item.save(update_fields=["removed_at", "removed_by", "removed_reason", "updated_at"])

        summary_suffix = f" ({cleaned_reason})" if cleaned_reason else ""
        _record_timeline_event(
            organization=locked_org,
            incident=incident,
            actor=actor,
            actor_membership=actor_membership,
            event_type=IncidentTimelineEvent.EventType.EVIDENCE_REMOVED,
            summary=f"Removed {item.source_type} evidence: {item.source_label}{summary_suffix}"[:500],
            metadata={
                "evidence_item_id": str(item.id),
                "source_type": item.source_type,
                "source_identifier": item.source_identifier,
                "removed_reason": cleaned_reason,
            },
        )
        record_authorization_audit(
            organization=locked_org,
            actor=actor,
            action="incident.evidence_removed",
            target_type="incident",
            target_id=incident.id,
            correlation_id=correlation_id,
            metadata={
                "evidence_item_id": str(item.id),
                "source_type": item.source_type,
                "service_id": str(locked_svc.id),
                "environment_id": str(locked_env.id) if locked_env else None,
                "actor_membership_id": str(actor_membership.id),
            },
        )
        return {
            "id": str(item.id),
            "removed": True,
            "removed_at": item.removed_at.isoformat(),
            "removed_reason": item.removed_reason,
        }


def get_incident_investigation_context(
    *,
    organization: Organization,
    actor: User,
    incident_id: uuid.UUID,
    trace_id: str | None = None,
    request_id: str | None = None,
    correlation_id: str | None = None,
    service_id: str | None = None,
    environment_id: str | None = None,
    evidence_id: str | None = None,
    time_range: str | None = None,
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> dict[str, Any]:
    """Validate shareable investigation URL parameters against org tenancy and caller RBAC.

    Never leaks cross-org record existence or secrets.
    """
    incident = get_incident(
        organization=organization,
        actor=actor,
        incident_id=incident_id,
        resource_access_policy=resource_access_policy,
    )
    issues: list[dict[str, str]] = []
    validated: dict[str, str | None] = {
        "trace_id": None,
        "request_id": None,
        "correlation_id": None,
        "service_id": None,
        "environment_id": None,
        "evidence_id": None,
        "range": None,
    }

    if time_range and time_range.strip():
        cleaned_range = time_range.strip()
        if cleaned_range in _ALLOWED_INVESTIGATION_RANGES:
            validated["range"] = cleaned_range
        else:
            issues.append({"param": "range", "code": "invalid_format", "message": "Unsupported time range."})

    if trace_id and trace_id.strip():
        cleaned_trace = trace_id.strip()
        if not _SAFE_CONTEXT_TOKEN_RE.match(cleaned_trace):
            issues.append({"param": "traceId", "code": "invalid_format", "message": "Malformed trace identifier."})
        else:
            spans = list(
                TraceSpan.objects.select_related("service", "environment")
                .filter(organization=organization, trace_id=cleaned_trace)[:10]
            )
            if not spans:
                issues.append(
                    {"param": "traceId", "code": "unavailable", "message": "Referenced trace is unavailable."}
                )
            elif not any(
                _can_view_evidence_source(
                    actor=actor,
                    organization=organization,
                    service=sp.service,
                    environment=sp.environment,
                    resource_access_policy=resource_access_policy,
                )
                for sp in spans
            ):
                issues.append(
                    {"param": "traceId", "code": "unauthorized", "message": "You do not have access to this trace."}
                )
            else:
                validated["trace_id"] = cleaned_trace

    for key, param_name, raw_val in (
        ("request_id", "requestId", request_id),
        ("correlation_id", "correlationId", correlation_id),
    ):
        if raw_val and raw_val.strip():
            cleaned = raw_val.strip()
            if _SAFE_CONTEXT_TOKEN_RE.match(cleaned):
                validated[key] = cleaned
            else:
                issues.append(
                    {"param": param_name, "code": "invalid_format", "message": f"Malformed {param_name}."}
                )

    if service_id and service_id.strip():
        try:
            svc_pk = uuid.UUID(service_id.strip())
            svc = Service.objects.filter(organization=organization, pk=svc_pk).first()
            if svc is None:
                issues.append(
                    {"param": "serviceId", "code": "unavailable", "message": "Referenced service is unavailable."}
                )
            elif not _can_view_evidence_source(
                actor=actor,
                organization=organization,
                service=svc,
                environment=None,
                resource_access_policy=resource_access_policy,
            ):
                issues.append(
                    {"param": "serviceId", "code": "unauthorized", "message": "You do not have access to this service."}
                )
            else:
                validated["service_id"] = str(svc.id)
        except ValueError:
            issues.append(
                {"param": "serviceId", "code": "invalid_format", "message": "serviceId must be a valid UUID."}
            )

    if environment_id and environment_id.strip():
        try:
            env_pk = uuid.UUID(environment_id.strip())
            env = Environment.objects.select_related("service").filter(
                service__organization=organization, pk=env_pk
            ).first()
            if env is None:
                issues.append(
                    {"param": "environmentId", "code": "unavailable", "message": "Referenced environment is unavailable."}
                )
            elif not _can_view_evidence_source(
                actor=actor,
                organization=organization,
                service=env.service,
                environment=env,
                resource_access_policy=resource_access_policy,
            ):
                issues.append(
                    {
                        "param": "environmentId",
                        "code": "unauthorized",
                        "message": "You do not have access to this environment.",
                    }
                )
            else:
                validated["environment_id"] = str(env.id)
        except ValueError:
            issues.append(
                {
                    "param": "environmentId",
                    "code": "invalid_format",
                    "message": "environmentId must be a valid UUID.",
                }
            )

    if evidence_id and evidence_id.strip():
        try:
            ev_pk = uuid.UUID(evidence_id.strip())
            ev = (
                IncidentEvidenceItem.objects.select_related("source_service", "source_environment")
                .filter(
                    organization=organization,
                    incident=incident,
                    pk=ev_pk,
                    removed_at__isnull=True,
                )
                .first()
            )
            if ev is None:
                issues.append(
                    {"param": "evidenceId", "code": "unavailable", "message": "Referenced evidence item is unavailable."}
                )
            elif not _can_view_evidence_source(
                actor=actor,
                organization=organization,
                service=ev.source_service,
                environment=ev.source_environment,
                resource_access_policy=resource_access_policy,
            ):
                issues.append(
                    {
                        "param": "evidenceId",
                        "code": "unauthorized",
                        "message": "You do not have access to this evidence item.",
                    }
                )
            else:
                validated["evidence_id"] = str(ev.id)
        except ValueError:
            issues.append(
                {"param": "evidenceId", "code": "invalid_format", "message": "evidenceId must be a valid UUID."}
            )

    return {
        "incident_id": str(incident.id),
        "validated_context": validated,
        "issues": issues,
        "is_complete": len(issues) == 0,
    }


# ---------------------------------------------------------------------------
# L4 Action Items Tracking, Ownership, Due Dates & Follow-up Verification
# ---------------------------------------------------------------------------

ALLOWED_ACTION_ITEM_TRANSITIONS: dict[str, frozenset[str]] = {
    IncidentActionItem.Status.OPEN: frozenset(
        {
            IncidentActionItem.Status.IN_PROGRESS,
            IncidentActionItem.Status.BLOCKED,
            IncidentActionItem.Status.CANCELLED,
        }
    ),
    IncidentActionItem.Status.IN_PROGRESS: frozenset(
        {
            IncidentActionItem.Status.BLOCKED,
            IncidentActionItem.Status.COMPLETED,
            IncidentActionItem.Status.CANCELLED,
        }
    ),
    IncidentActionItem.Status.BLOCKED: frozenset(
        {
            IncidentActionItem.Status.IN_PROGRESS,
            IncidentActionItem.Status.CANCELLED,
        }
    ),
    # Reopen from COMPLETED uses explicit reopen_action_item() for audit preservation.
    IncidentActionItem.Status.COMPLETED: frozenset(),
    # CANCELLED is terminal to preserve operational accountability.
    IncidentActionItem.Status.CANCELLED: frozenset(),
}

DUE_SOON_WINDOW = timedelta(hours=48)
MAX_ACTION_ITEMS_LIMIT = 100
DEFAULT_ACTION_ITEMS_LIMIT = 25


def compute_action_item_due_state(
    item: IncidentActionItem,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Compute server-authoritative overdue status and due timing classification.

    Completed and cancelled action items are never marked overdue.
    """
    ref_now = now or timezone.now()
    if item.due_at is None:
        return {"is_overdue": False, "due_timing": "none"}

    due_at = item.due_at
    if timezone.is_naive(due_at):
        due_at = timezone.make_aware(due_at, UTC)

    if item.status == IncidentActionItem.Status.COMPLETED:
        if item.completed_at is not None:
            completed_at = item.completed_at
            if timezone.is_naive(completed_at):
                completed_at = timezone.make_aware(completed_at, UTC)
            if completed_at > due_at:
                return {"is_overdue": False, "due_timing": "completed_late"}
        return {"is_overdue": False, "due_timing": "completed_on_time"}

    if item.status == IncidentActionItem.Status.CANCELLED:
        return {"is_overdue": False, "due_timing": "none"}

    if due_at < ref_now:
        return {"is_overdue": True, "due_timing": "overdue"}

    if due_at.date() == ref_now.date():
        return {"is_overdue": False, "due_timing": "due_today"}

    if due_at <= ref_now + DUE_SOON_WINDOW:
        return {"is_overdue": False, "due_timing": "due_soon"}

    return {"is_overdue": False, "due_timing": "on_track"}


def _normalize_due_at(raw_due_at: datetime | None) -> datetime | None:
    if raw_due_at is None:
        return None
    if timezone.is_naive(raw_due_at):
        raise ValidationError(
            {"due_at": ["due_at must include a timezone offset (UTC recommended)."]},
            code="naive_due_at",
        )
    return raw_due_at.astimezone(UTC)


def _assert_action_item_write_permission(
    *,
    organization: Organization,
    actor: User,
    service: Service,
    environment: Environment | None,
    denied_action: str,
    correlation_id: str = "",
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> OrganizationMembership:
    for perm_code in (
        "incident.update",
        "incident.investigate",
        "incident.resolve",
        "incident.close",
    ):
        if has_permission(
            actor,
            perm_code,
            organization,
            resource=service,
            environment=environment,
            require_operational=True,
            resource_access_policy=resource_access_policy,
        ):
            return require_permission(
                actor,
                perm_code,
                organization,
                resource=service,
                environment=environment,
                require_operational=True,
                resource_access_policy=resource_access_policy,
            )
    exc = PermissionDenied(
        "You do not have permission to manage action items for this incident scope.",
        code="action_item_permission_denied",
    )
    _record_denied_if_active_member(
        actor=actor,
        organization=organization,
        action=denied_action,
        target_type="service",
        target_id=service.id,
        exc=exc,
        correlation_id=correlation_id,
        extra_metadata={
            "permission_code": "incident.update",
            "service_id": str(service.id),
            "environment_id": str(environment.id) if environment else None,
        },
    )
    raise exc


def _assert_action_item_verify_permission(
    *,
    organization: Organization,
    actor: User,
    service: Service,
    environment: Environment | None,
    correlation_id: str = "",
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> OrganizationMembership:
    for perm_code in ("incident.resolve", "incident.close", "incident.update"):
        if has_permission(
            actor,
            perm_code,
            organization,
            resource=service,
            environment=environment,
            require_operational=True,
            resource_access_policy=resource_access_policy,
        ):
            return require_permission(
                actor,
                perm_code,
                organization,
                resource=service,
                environment=environment,
                require_operational=True,
                resource_access_policy=resource_access_policy,
            )
    exc = PermissionDenied(
        "You do not have permission to verify action items for this incident scope.",
        code="action_item_verify_permission_denied",
    )
    _record_denied_if_active_member(
        actor=actor,
        organization=organization,
        action="incident.action_item.verify",
        target_type="service",
        target_id=service.id,
        exc=exc,
        correlation_id=correlation_id,
        extra_metadata={
            "permission_code": "incident.resolve",
            "service_id": str(service.id),
            "environment_id": str(environment.id) if environment else None,
        },
    )
    raise exc


def _validate_and_resolve_action_item_evidence(
    *,
    organization: Organization,
    incident: Incident,
    evidence_ids: list[uuid.UUID],
) -> list[IncidentEvidenceItem]:
    if not evidence_ids:
        return []
    unique_ids = list(dict.fromkeys(evidence_ids))
    items = list(
        IncidentEvidenceItem.objects.select_related("source_service", "source_environment").filter(
            organization=organization,
            incident=incident,
            pk__in=unique_ids,
            removed_at__isnull=True,
        )
    )
    found_ids = {item.id for item in items}
    missing = [str(eid) for eid in unique_ids if eid not in found_ids]
    if missing:
        raise ValidationError(
            {
                "linked_evidence_ids": [
                    "One or more linked evidence items are missing, removed, or belong to another incident/organization."
                ]
            },
            code="invalid_evidence_reference",
        )
    return items


def _serialize_action_items(
    *,
    items: list[IncidentActionItem],
    organization: Organization,
    actor: User,
    resource_access_policy: ResourceAccessPolicy | None = None,
    now: datetime | None = None,
) -> list[dict[str, Any]]:
    ref_now = now or timezone.now()
    perm_cache: dict[tuple[Any, Any], bool] = {}
    results: list[dict[str, Any]] = []
    for item in items:
        due_state = compute_action_item_due_state(item, now=ref_now)
        linked_evidence_payload: list[dict[str, Any]] = []
        for ev in item.linked_evidence.all():
            if ev.removed_at is not None:
                continue
            can_view = _can_view_evidence_source(
                actor=actor,
                organization=organization,
                service=ev.source_service,
                environment=ev.source_environment,
                resource_access_policy=resource_access_policy,
                perm_cache=perm_cache,
            )
            if not can_view:
                linked_evidence_payload.append(
                    {
                        "id": str(ev.id),
                        "source_type": ev.source_type,
                        "source_identifier": None,
                        "source_label": "Restricted evidence source",
                        "redacted": True,
                    }
                )
            else:
                linked_evidence_payload.append(
                    {
                        "id": str(ev.id),
                        "source_type": ev.source_type,
                        "source_identifier": ev.source_identifier,
                        "source_label": ev.source_label,
                        "redacted": False,
                    }
                )

        results.append(
            {
                "id": str(item.id),
                "organization": str(item.organization_id),
                "incident": str(item.incident_id),
                "incident_title": item.incident.title,
                "incident_status": item.incident.status,
                "service_id": str(item.incident.service_id),
                "service_name": item.incident.service.name,
                "environment_id": (
                    str(item.incident.environment_id) if item.incident.environment_id else None
                ),
                "environment_name": (
                    item.incident.environment.name if item.incident.environment_id else None
                ),
                "post_incident_review": (
                    str(item.post_incident_review_id) if item.post_incident_review_id else None
                ),
                "legacy_task_id": item.legacy_task_id or None,
                "title": item.title,
                "description": item.description,
                "status": item.status,
                "priority": item.priority,
                "category": item.category,
                "assignee_id": str(item.assignee_id) if item.assignee_id else None,
                "assignee_membership_id": (
                    str(item.assignee_membership_id) if item.assignee_membership_id else None
                ),
                "assignee_email": item.assignee.email if item.assignee_id else None,
                "due_at": item.due_at.isoformat() if item.due_at else None,
                "is_overdue": due_state["is_overdue"],
                "due_timing": due_state["due_timing"],
                "started_at": item.started_at.isoformat() if item.started_at else None,
                "completed_at": item.completed_at.isoformat() if item.completed_at else None,
                "completed_by_id": str(item.completed_by_id) if item.completed_by_id else None,
                "completed_by_email": item.completed_by.email if item.completed_by_id else None,
                "completion_summary": item.completion_summary,
                "cancelled_at": item.cancelled_at.isoformat() if item.cancelled_at else None,
                "cancelled_by_email": item.cancelled_by.email if item.cancelled_by_id else None,
                "cancellation_reason": item.cancellation_reason,
                "requires_verification": item.requires_verification,
                "verification_status": item.verification_status,
                "verified_at": item.verified_at.isoformat() if item.verified_at else None,
                "verified_by_id": str(item.verified_by_id) if item.verified_by_id else None,
                "verified_by_email": item.verified_by.email if item.verified_by_id else None,
                "verification_notes": item.verification_notes,
                "reopened_at": item.reopened_at.isoformat() if item.reopened_at else None,
                "reopen_reason": item.reopen_reason,
                "last_completion_snapshot": (
                    item.last_completion_snapshot
                    if isinstance(item.last_completion_snapshot, dict)
                    else {}
                ),
                "linked_evidence": linked_evidence_payload,
                "allowed_transitions": sorted(ALLOWED_ACTION_ITEM_TRANSITIONS.get(item.status, frozenset())),
                "can_verify": (
                    item.status == IncidentActionItem.Status.COMPLETED
                    and item.verification_status
                    in {
                        IncidentActionItem.VerificationStatus.PENDING,
                        IncidentActionItem.VerificationStatus.FAILED,
                    }
                    and (item.completed_by_id is None or item.completed_by_id != actor.id)
                ),
                "created_by_email": item.created_by.email if item.created_by_id else None,
                "created_at": item.created_at.isoformat(),
                "updated_at": item.updated_at.isoformat(),
            }
        )
    return results


def _action_item_base_queryset(organization: Organization):
    return (
        IncidentActionItem.objects.select_related(
            "organization",
            "incident",
            "incident__service",
            "incident__environment",
            "post_incident_review",
            "assignee",
            "assignee_membership",
            "created_by",
            "completed_by",
            "cancelled_by",
            "verified_by",
        )
        .prefetch_related(
            "linked_evidence",
            "linked_evidence__source_service",
            "linked_evidence__source_environment",
        )
        .filter(organization=organization)
    )


def _serialize_action_items_for_incident(
    *,
    organization: Organization,
    actor: User,
    incident: Incident,
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> list[dict[str, Any]]:
    items = list(
        _action_item_base_queryset(organization)
        .filter(incident=incident)
        .order_by("-created_at", "-id")
    )
    return _serialize_action_items(
        items=items,
        organization=organization,
        actor=actor,
        resource_access_policy=resource_access_policy,
    )


def _filter_visible_action_items_qs(
    *,
    organization: Organization,
    actor: User,
    resource_access_policy: ResourceAccessPolicy | None = None,
    status: str | None = None,
    priority: str | None = None,
    category: str | None = None,
    verification_status: str | None = None,
    assignee_membership_id: uuid.UUID | None = None,
    incident_id: uuid.UUID | None = None,
    overdue: bool | None = None,
    due_before: datetime | None = None,
    due_after: datetime | None = None,
    search: str | None = None,
    now: datetime | None = None,
):
    ref_now = now or timezone.now()
    qs = _action_item_base_queryset(organization)

    if incident_id is not None:
        qs = qs.filter(incident_id=incident_id)
    if status:
        cleaned_status = status.strip().lower()
        if cleaned_status not in IncidentActionItem.Status.values:
            raise ValidationError({"status": [f"Unsupported status '{cleaned_status}'."]})
        qs = qs.filter(status=cleaned_status)
    if priority:
        cleaned_priority = priority.strip().lower()
        if cleaned_priority not in IncidentActionItem.Priority.values:
            raise ValidationError({"priority": [f"Unsupported priority '{cleaned_priority}'."]})
        qs = qs.filter(priority=cleaned_priority)
    if category:
        cleaned_category = category.strip().lower()
        if cleaned_category not in IncidentActionItem.Category.values:
            raise ValidationError({"category": [f"Unsupported category '{cleaned_category}'."]})
        qs = qs.filter(category=cleaned_category)
    if verification_status:
        cleaned_vs = verification_status.strip().lower()
        if cleaned_vs not in IncidentActionItem.VerificationStatus.values:
            raise ValidationError(
                {"verification_status": [f"Unsupported verification_status '{cleaned_vs}'."]}
            )
        qs = qs.filter(verification_status=cleaned_vs)
    if assignee_membership_id is not None:
        qs = qs.filter(assignee_membership_id=assignee_membership_id)
    if due_before is not None:
        qs = qs.filter(due_at__lte=_normalize_due_at(due_before))
    if due_after is not None:
        qs = qs.filter(due_at__gte=_normalize_due_at(due_after))
    if overdue is True:
        qs = qs.filter(
            status__in=list(IncidentActionItem.ACTIVE_STATUSES),
            due_at__isnull=False,
            due_at__lt=ref_now,
        )
    elif overdue is False:
        qs = qs.exclude(
            status__in=list(IncidentActionItem.ACTIVE_STATUSES),
            due_at__isnull=False,
            due_at__lt=ref_now,
        )
    if search and search.strip():
        needle = search.strip()[:120]
        qs = qs.filter(
            Q(title__icontains=needle)
            | Q(description__icontains=needle)
            | Q(incident__title__icontains=needle)
        )

    # Filter strictly by incident.view permission on each (service, environment) scope.
    perm_cache: dict[tuple[Any, Any], bool] = {}
    visible_items: list[IncidentActionItem] = []
    for item in qs:
        key = (item.incident.service_id, item.incident.environment_id)
        if key not in perm_cache:
            perm_cache[key] = has_permission(
                actor,
                "incident.view",
                organization,
                resource=item.incident.service,
                environment=item.incident.environment,
                resource_access_policy=resource_access_policy,
            )
        if perm_cache[key]:
            visible_items.append(item)
    return visible_items


def list_org_action_items(
    *,
    organization: Organization,
    actor: User,
    status: str | None = None,
    priority: str | None = None,
    category: str | None = None,
    verification_status: str | None = None,
    assignee_membership_id: uuid.UUID | None = None,
    incident_id: uuid.UUID | None = None,
    overdue: bool | None = None,
    due_before: datetime | None = None,
    due_after: datetime | None = None,
    search: str | None = None,
    limit: int = DEFAULT_ACTION_ITEMS_LIMIT,
    offset: int = 0,
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> dict[str, Any]:
    """List RBAC-filtered corrective action items across an organization with bounded pagination."""
    safe_limit = max(1, min(int(limit or DEFAULT_ACTION_ITEMS_LIMIT), MAX_ACTION_ITEMS_LIMIT))
    safe_offset = max(0, int(offset or 0))
    now = timezone.now()

    visible = _filter_visible_action_items_qs(
        organization=organization,
        actor=actor,
        resource_access_policy=resource_access_policy,
        status=status,
        priority=priority,
        category=category,
        verification_status=verification_status,
        assignee_membership_id=assignee_membership_id,
        incident_id=incident_id,
        overdue=overdue,
        due_before=due_before,
        due_after=due_after,
        search=search,
        now=now,
    )
    total = len(visible)
    page_items = visible[safe_offset : safe_offset + safe_limit]
    return {
        "results": _serialize_action_items(
            items=page_items,
            organization=organization,
            actor=actor,
            resource_access_policy=resource_access_policy,
            now=now,
        ),
        "count": total,
        "limit": safe_limit,
        "offset": safe_offset,
        "has_more": (safe_offset + safe_limit) < total,
    }


def get_org_action_items_summary(
    *,
    organization: Organization,
    actor: User,
    incident_id: uuid.UUID | None = None,
    assignee_membership_id: uuid.UUID | None = None,
    priority: str | None = None,
    category: str | None = None,
    due_before: datetime | None = None,
    due_after: datetime | None = None,
    search: str | None = None,
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> dict[str, int]:
    """Return consistent server-authoritative summary counts for RBAC-visible action items."""
    now = timezone.now()
    visible = _filter_visible_action_items_qs(
        organization=organization,
        actor=actor,
        resource_access_policy=resource_access_policy,
        incident_id=incident_id,
        assignee_membership_id=assignee_membership_id,
        priority=priority,
        category=category,
        due_before=due_before,
        due_after=due_after,
        search=search,
        now=now,
    )
    summary = {
        "total_active": 0,
        "open": 0,
        "in_progress": 0,
        "blocked": 0,
        "overdue": 0,
        "completed": 0,
        "cancelled": 0,
        "awaiting_verification": 0,
        "failed_verification": 0,
    }
    for item in visible:
        if item.status == IncidentActionItem.Status.OPEN:
            summary["open"] += 1
            summary["total_active"] += 1
        elif item.status == IncidentActionItem.Status.IN_PROGRESS:
            summary["in_progress"] += 1
            summary["total_active"] += 1
        elif item.status == IncidentActionItem.Status.BLOCKED:
            summary["blocked"] += 1
            summary["total_active"] += 1
        elif item.status == IncidentActionItem.Status.COMPLETED:
            summary["completed"] += 1
            if item.verification_status == IncidentActionItem.VerificationStatus.PENDING:
                summary["awaiting_verification"] += 1
            elif item.verification_status == IncidentActionItem.VerificationStatus.FAILED:
                summary["failed_verification"] += 1
        elif item.status == IncidentActionItem.Status.CANCELLED:
            summary["cancelled"] += 1

        if compute_action_item_due_state(item, now=now)["is_overdue"]:
            summary["overdue"] += 1
    return summary


def list_incident_action_items(
    *,
    organization: Organization,
    actor: User,
    incident_id: uuid.UUID,
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> list[dict[str, Any]]:
    """List structured action items attached to a permitted Incident."""
    incident = get_incident(
        organization=organization,
        actor=actor,
        incident_id=incident_id,
        resource_access_policy=resource_access_policy,
    )
    return _serialize_action_items_for_incident(
        organization=organization,
        actor=actor,
        incident=incident,
        resource_access_policy=resource_access_policy,
    )


def get_action_item(
    *,
    organization: Organization,
    actor: User,
    action_item_id: uuid.UUID,
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> dict[str, Any]:
    """Retrieve a single action item with strict org and (service, environment) RBAC check."""
    item = (
        _action_item_base_queryset(organization)
        .filter(pk=action_item_id)
        .first()
    )
    if item is None:
        raise Http404("Action item not found.")
    if not has_permission(
        actor,
        "incident.view",
        organization,
        resource=item.incident.service,
        environment=item.incident.environment,
        resource_access_policy=resource_access_policy,
    ):
        raise PermissionDenied("You do not have permission to view this action item.")
    return _serialize_action_items(
        items=[item],
        organization=organization,
        actor=actor,
        resource_access_policy=resource_access_policy,
    )[0]


def _lock_action_item_for_mutation(
    *,
    organization: Organization,
    actor: User,
    action_item_id: uuid.UUID,
    denied_action: str,
    require_verify: bool = False,
    correlation_id: str = "",
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> tuple[Organization, Service, Environment | None, Incident, IncidentActionItem, OrganizationMembership]:
    locked_org = Organization.objects.select_for_update(no_key=True).get(pk=organization.pk)
    target = (
        IncidentActionItem.objects.select_related(
            "incident",
            "incident__service",
            "incident__environment",
        )
        .filter(organization=locked_org, pk=action_item_id)
        .first()
    )
    if target is None:
        raise Http404("Action item not found.")

    locked_svc = Service.objects.select_for_update(no_key=True).get(pk=target.incident.service_id)
    locked_env = (
        Environment.objects.select_for_update(no_key=True).get(pk=target.incident.environment_id)
        if target.incident.environment_id is not None
        else None
    )
    incident = (
        Incident.objects.select_for_update(of=("self",), no_key=True)
        .select_related("service", "environment")
        .get(pk=target.incident_id)
    )
    item = (
        IncidentActionItem.objects.select_for_update(of=("self",), no_key=True)
        .select_related("assignee", "assignee_membership", "completed_by", "verified_by", "cancelled_by")
        .get(pk=target.pk)
    )
    if require_verify:
        actor_membership = _assert_action_item_verify_permission(
            organization=locked_org,
            actor=actor,
            service=locked_svc,
            environment=locked_env,
            correlation_id=correlation_id,
            resource_access_policy=resource_access_policy,
        )
    else:
        actor_membership = _assert_action_item_write_permission(
            organization=locked_org,
            actor=actor,
            service=locked_svc,
            environment=locked_env,
            denied_action=denied_action,
            correlation_id=correlation_id,
            resource_access_policy=resource_access_policy,
        )
    return locked_org, locked_svc, locked_env, incident, item, actor_membership


def create_action_item(
    *,
    organization: Organization,
    actor: User,
    incident_id: uuid.UUID,
    title: str,
    description: str = "",
    priority: str = IncidentActionItem.Priority.MEDIUM,
    category: str = IncidentActionItem.Category.RELIABILITY,
    assignee_membership_id: uuid.UUID | None = None,
    due_at: datetime | None = None,
    linked_evidence_ids: list[uuid.UUID] | None = None,
    requires_verification: bool = True,
    attach_to_pir: bool = False,
    legacy_task_id: str = "",
    correlation_id: str = "",
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> tuple[dict[str, Any], bool]:
    """Create a structured corrective action item tied to an Incident (and optionally its PIR)."""
    cleaned_title = (title or "").strip()[:240]
    if not cleaned_title:
        raise ValidationError({"title": ["Action item title cannot be blank."]})
    cleaned_priority = (priority or IncidentActionItem.Priority.MEDIUM).strip().lower()
    if cleaned_priority not in IncidentActionItem.Priority.values:
        raise ValidationError({"priority": [f"Unsupported priority '{cleaned_priority}'."]})
    cleaned_category = (category or IncidentActionItem.Category.RELIABILITY).strip().lower()
    if cleaned_category not in IncidentActionItem.Category.values:
        raise ValidationError({"category": [f"Unsupported category '{cleaned_category}'."]})
    normalized_due_at = _normalize_due_at(due_at)
    cleaned_legacy_id = (legacy_task_id or "").strip()[:128]

    with transaction.atomic():
        locked_org = Organization.objects.select_for_update(no_key=True).get(pk=organization.pk)
        target = (
            Incident.objects.select_related("service", "environment")
            .filter(organization=locked_org, pk=incident_id)
            .first()
        )
        if target is None:
            raise Http404("Incident not found.")
        locked_svc = Service.objects.select_for_update(no_key=True).get(pk=target.service_id)
        locked_env = (
            Environment.objects.select_for_update(no_key=True).get(pk=target.environment_id)
            if target.environment_id is not None
            else None
        )
        incident = (
            Incident.objects.select_for_update(of=("self",), no_key=True)
            .select_related("service", "environment")
            .get(pk=target.pk)
        )
        actor_membership = _assert_action_item_write_permission(
            organization=locked_org,
            actor=actor,
            service=locked_svc,
            environment=locked_env,
            denied_action="incident.action_item.create",
            correlation_id=correlation_id,
            resource_access_policy=resource_access_policy,
        )

        # Idempotent retry guard for legacy_task_id
        if cleaned_legacy_id:
            existing = (
                _action_item_base_queryset(locked_org)
                .filter(incident=incident, legacy_task_id=cleaned_legacy_id)
                .first()
            )
            if existing is not None:
                return (
                    _serialize_action_items(
                        items=[existing],
                        organization=locked_org,
                        actor=actor,
                        resource_access_policy=resource_access_policy,
                    )[0],
                    False,
                )

        assignee_membership = None
        if assignee_membership_id is not None:
            assignee_membership = _validate_and_resolve_assignee(
                organization=locked_org,
                service=locked_svc,
                environment=locked_env,
                assignee_membership_id=assignee_membership_id,
                resource_access_policy=resource_access_policy,
            )

        evidence_objs = _validate_and_resolve_action_item_evidence(
            organization=locked_org,
            incident=incident,
            evidence_ids=linked_evidence_ids or [],
        )

        pir = None
        if attach_to_pir:
            pir = PostIncidentReview.objects.filter(
                organization=locked_org,
                incident=incident,
            ).first()

        try:
            item = IncidentActionItem.objects.create(
                organization=locked_org,
                incident=incident,
                post_incident_review=pir,
                legacy_task_id=cleaned_legacy_id,
                title=cleaned_title,
                description=(description or "").strip()[:4000],
                status=IncidentActionItem.Status.OPEN,
                priority=cleaned_priority,
                category=cleaned_category,
                assignee=assignee_membership.user if assignee_membership else None,
                assignee_membership=assignee_membership,
                due_at=normalized_due_at,
                requires_verification=bool(requires_verification),
                verification_status=(
                    IncidentActionItem.VerificationStatus.PENDING
                    if requires_verification
                    else IncidentActionItem.VerificationStatus.NOT_REQUIRED
                ),
                created_by=actor,
                created_by_membership=actor_membership,
            )
        except DjangoValidationError as exc:
            _raise_drf_validation(exc)
        except IntegrityError as exc:
            raise ValidationError(
                {"legacy_task_id": ["An action item with this legacy task identifier already exists."]}
            ) from exc

        if evidence_objs:
            item.linked_evidence.set(evidence_objs)

        IncidentTimelineEvent.objects.create(
            organization=locked_org,
            incident=incident,
            actor=actor,
            actor_membership=actor_membership,
            event_type=IncidentTimelineEvent.EventType.ACTION_ITEM_CREATED,
            summary=f"Action item created: {item.title}"[:500],
            metadata=_sanitize_audit_metadata(
                {
                    "action_item_id": str(item.id),
                    "title": item.title,
                    "priority": item.priority,
                    "category": item.category,
                    "assignee_email": assignee_membership.user.email if assignee_membership else None,
                    "due_at": item.due_at.isoformat() if item.due_at else None,
                    "requires_verification": item.requires_verification,
                    "linked_evidence_count": len(evidence_objs),
                }
            ),
            occurred_at=timezone.now(),
        )
        record_authorization_audit(
            organization=locked_org,
            actor=actor,
            action="incident.action_item.create",
            target_type="incident_action_item",
            target_id=item.id,
            outcome=AuthorizationAuditLog.Outcome.SUCCESS,
            correlation_id=correlation_id,
            metadata={
                "permission_code": "incident.update",
                "service_id": str(locked_svc.id),
                "environment_id": str(locked_env.id) if locked_env else None,
                "incident_id": str(incident.id),
                "action_item_id": str(item.id),
            },
        )

        refreshed = _action_item_base_queryset(locked_org).get(pk=item.pk)
        return (
            _serialize_action_items(
                items=[refreshed],
                organization=locked_org,
                actor=actor,
                resource_access_policy=resource_access_policy,
            )[0],
            True,
        )


def update_action_item(
    *,
    organization: Organization,
    actor: User,
    action_item_id: uuid.UUID,
    data: dict[str, Any],
    correlation_id: str = "",
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> dict[str, Any]:
    """Update editable fields of a non-cancelled action item with field-level audit diff."""
    with transaction.atomic():
        locked_org, locked_svc, locked_env, incident, item, actor_membership = (
            _lock_action_item_for_mutation(
                organization=organization,
                actor=actor,
                action_item_id=action_item_id,
                denied_action="incident.action_item.update",
                correlation_id=correlation_id,
                resource_access_policy=resource_access_policy,
            )
        )
        if item.status == IncidentActionItem.Status.CANCELLED:
            raise ValidationError(
                {"status": ["Cancelled action items are read-only and cannot be edited."]},
                code="action_item_cancelled",
            )

        changes: dict[str, dict[str, Any]] = {}
        if "title" in data and data["title"] is not None:
            new_title = str(data["title"]).strip()[:240]
            if not new_title:
                raise ValidationError({"title": ["Action item title cannot be blank."]})
            if new_title != item.title:
                changes["title"] = {"from": item.title, "to": new_title}
                item.title = new_title
        if "description" in data and data["description"] is not None:
            new_desc = str(data["description"]).strip()[:4000]
            if new_desc != item.description:
                changes["description"] = {"updated": True}
                item.description = new_desc
        if "priority" in data and data["priority"] is not None:
            new_priority = str(data["priority"]).strip().lower()
            if new_priority not in IncidentActionItem.Priority.values:
                raise ValidationError({"priority": [f"Unsupported priority '{new_priority}'."]})
            if new_priority != item.priority:
                changes["priority"] = {"from": item.priority, "to": new_priority}
                item.priority = new_priority
        if "category" in data and data["category"] is not None:
            new_category = str(data["category"]).strip().lower()
            if new_category not in IncidentActionItem.Category.values:
                raise ValidationError({"category": [f"Unsupported category '{new_category}'."]})
            if new_category != item.category:
                changes["category"] = {"from": item.category, "to": new_category}
                item.category = new_category
        if "due_at" in data:
            new_due_at = _normalize_due_at(data["due_at"])
            if new_due_at != item.due_at:
                changes["due_at"] = {
                    "from": item.due_at.isoformat() if item.due_at else None,
                    "to": new_due_at.isoformat() if new_due_at else None,
                }
                item.due_at = new_due_at
        if "requires_verification" in data and data["requires_verification"] is not None:
            new_req = bool(data["requires_verification"])
            if new_req != item.requires_verification:
                if item.status == IncidentActionItem.Status.COMPLETED and item.verification_status == IncidentActionItem.VerificationStatus.VERIFIED:
                    raise ValidationError(
                        {"requires_verification": ["Cannot alter verification requirement after item is already verified."]}
                    )
                changes["requires_verification"] = {"from": item.requires_verification, "to": new_req}
                item.requires_verification = new_req
                if item.status != IncidentActionItem.Status.COMPLETED:
                    item.verification_status = (
                        IncidentActionItem.VerificationStatus.PENDING
                        if new_req
                        else IncidentActionItem.VerificationStatus.NOT_REQUIRED
                    )

        if "linked_evidence_ids" in data and data["linked_evidence_ids"] is not None:
            evidence_objs = _validate_and_resolve_action_item_evidence(
                organization=locked_org,
                incident=incident,
                evidence_ids=list(data["linked_evidence_ids"]),
            )
            old_ids = set(item.linked_evidence.values_list("id", flat=True))
            new_ids = {ev.id for ev in evidence_objs}
            if old_ids != new_ids:
                item.linked_evidence.set(evidence_objs)
                changes["linked_evidence_count"] = {"from": len(old_ids), "to": len(new_ids)}

        if changes:
            try:
                item.save()
            except DjangoValidationError as exc:
                _raise_drf_validation(exc)
            IncidentTimelineEvent.objects.create(
                organization=locked_org,
                incident=incident,
                actor=actor,
                actor_membership=actor_membership,
                event_type=IncidentTimelineEvent.EventType.ACTION_ITEM_UPDATED,
                summary=f"Action item updated: {item.title}"[:500],
                metadata=_sanitize_audit_metadata(
                    {
                        "action_item_id": str(item.id),
                        "changes": changes,
                    }
                ),
                occurred_at=timezone.now(),
            )
            record_authorization_audit(
                organization=locked_org,
                actor=actor,
                action="incident.action_item.update",
                target_type="incident_action_item",
                target_id=item.id,
                outcome=AuthorizationAuditLog.Outcome.SUCCESS,
                correlation_id=correlation_id,
                metadata={
                    "permission_code": "incident.update",
                    "service_id": str(locked_svc.id),
                    "environment_id": str(locked_env.id) if locked_env else None,
                    "incident_id": str(incident.id),
                    "action_item_id": str(item.id),
                    "fields": sorted(changes.keys()),
                },
            )

        refreshed = _action_item_base_queryset(locked_org).get(pk=item.pk)
        return _serialize_action_items(
            items=[refreshed],
            organization=locked_org,
            actor=actor,
            resource_access_policy=resource_access_policy,
        )[0]


def assign_action_item(
    *,
    organization: Organization,
    actor: User,
    action_item_id: uuid.UUID,
    assignee_membership_id: uuid.UUID | None,
    correlation_id: str = "",
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> dict[str, Any]:
    """Assign or unassign an action item using same-org active membership validation."""
    with transaction.atomic():
        locked_org, locked_svc, locked_env, incident, item, actor_membership = (
            _lock_action_item_for_mutation(
                organization=organization,
                actor=actor,
                action_item_id=action_item_id,
                denied_action="incident.action_item.assign",
                correlation_id=correlation_id,
                resource_access_policy=resource_access_policy,
            )
        )
        if item.status == IncidentActionItem.Status.CANCELLED:
            raise ValidationError(
                {"status": ["Cancelled action items cannot be reassigned."]},
                code="action_item_cancelled",
            )

        new_membership = None
        if assignee_membership_id is not None:
            new_membership = _validate_and_resolve_assignee(
                organization=locked_org,
                service=locked_svc,
                environment=locked_env,
                assignee_membership_id=assignee_membership_id,
                resource_access_policy=resource_access_policy,
            )

        old_membership_id = item.assignee_membership_id
        old_email = item.assignee.email if item.assignee_id else None
        new_membership_id = new_membership.id if new_membership else None
        new_email = new_membership.user.email if new_membership else None

        if old_membership_id != new_membership_id:
            item.assignee_membership = new_membership
            item.assignee = new_membership.user if new_membership else None
            item.save()

            IncidentTimelineEvent.objects.create(
                organization=locked_org,
                incident=incident,
                actor=actor,
                actor_membership=actor_membership,
                event_type=IncidentTimelineEvent.EventType.ACTION_ITEM_ASSIGNED,
                summary=(
                    f"Action item assigned to {new_email}: {item.title}"
                    if new_email
                    else f"Action item unassigned: {item.title}"
                )[:500],
                metadata=_sanitize_audit_metadata(
                    {
                        "action_item_id": str(item.id),
                        "old_assignee_email": old_email,
                        "new_assignee_email": new_email,
                    }
                ),
                occurred_at=timezone.now(),
            )
            record_authorization_audit(
                organization=locked_org,
                actor=actor,
                action="incident.action_item.assign",
                target_type="incident_action_item",
                target_id=item.id,
                outcome=AuthorizationAuditLog.Outcome.SUCCESS,
                correlation_id=correlation_id,
                metadata={
                    "permission_code": "incident.update",
                    "service_id": str(locked_svc.id),
                    "environment_id": str(locked_env.id) if locked_env else None,
                    "incident_id": str(incident.id),
                    "action_item_id": str(item.id),
                    "old_assignee_email": old_email,
                    "new_assignee_email": new_email,
                },
            )

        refreshed = _action_item_base_queryset(locked_org).get(pk=item.pk)
        return _serialize_action_items(
            items=[refreshed],
            organization=locked_org,
            actor=actor,
            resource_access_policy=resource_access_policy,
        )[0]


def transition_action_item_status(
    *,
    organization: Organization,
    actor: User,
    action_item_id: uuid.UUID,
    target_status: str,
    reason: str = "",
    correlation_id: str = "",
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> dict[str, Any]:
    """Perform a validated action item status transition (in_progress, blocked, cancelled)."""
    cleaned_status = (target_status or "").strip().lower()
    if cleaned_status == IncidentActionItem.Status.COMPLETED:
        raise ValidationError(
            {"status": ["Use the complete endpoint with a completion_summary to complete an action item."]},
            code="use_complete_endpoint",
        )
    if cleaned_status not in IncidentActionItem.Status.values:
        raise ValidationError({"status": [f"Unsupported status '{cleaned_status}'."]})
    cleaned_reason = (reason or "").strip()[:500]

    with transaction.atomic():
        locked_org, locked_svc, locked_env, incident, item, actor_membership = (
            _lock_action_item_for_mutation(
                organization=organization,
                actor=actor,
                action_item_id=action_item_id,
                denied_action="incident.action_item.status",
                correlation_id=correlation_id,
                resource_access_policy=resource_access_policy,
            )
        )
        old_status = item.status
        if old_status == cleaned_status:
            refreshed = _action_item_base_queryset(locked_org).get(pk=item.pk)
            return _serialize_action_items(
                items=[refreshed],
                organization=locked_org,
                actor=actor,
                resource_access_policy=resource_access_policy,
            )[0]

        allowed = ALLOWED_ACTION_ITEM_TRANSITIONS.get(old_status, frozenset())
        if cleaned_status not in allowed:
            raise ValidationError(
                {
                    "status": [
                        f"Invalid action item transition from '{old_status}' to '{cleaned_status}'."
                    ]
                },
                code="invalid_action_item_transition",
            )

        now = timezone.now()
        item.status = cleaned_status
        if cleaned_status == IncidentActionItem.Status.IN_PROGRESS and item.started_at is None:
            item.started_at = now
        if cleaned_status == IncidentActionItem.Status.CANCELLED:
            item.cancelled_at = now
            item.cancelled_by = actor
            item.cancellation_reason = cleaned_reason
        item.save()

        event_type = (
            IncidentTimelineEvent.EventType.ACTION_ITEM_CANCELLED
            if cleaned_status == IncidentActionItem.Status.CANCELLED
            else IncidentTimelineEvent.EventType.ACTION_ITEM_STATUS_CHANGED
        )
        summary = (
            f"Action item cancelled: {item.title}"
            if cleaned_status == IncidentActionItem.Status.CANCELLED
            else f"Action item moved from {old_status} to {cleaned_status}: {item.title}"
        )[:500]
        IncidentTimelineEvent.objects.create(
            organization=locked_org,
            incident=incident,
            actor=actor,
            actor_membership=actor_membership,
            event_type=event_type,
            summary=summary,
            metadata=_sanitize_audit_metadata(
                {
                    "action_item_id": str(item.id),
                    "old_status": old_status,
                    "new_status": cleaned_status,
                    "reason": cleaned_reason,
                }
            ),
            occurred_at=now,
        )
        record_authorization_audit(
            organization=locked_org,
            actor=actor,
            action="incident.action_item.status",
            target_type="incident_action_item",
            target_id=item.id,
            outcome=AuthorizationAuditLog.Outcome.SUCCESS,
            correlation_id=correlation_id,
            metadata={
                "permission_code": "incident.update",
                "service_id": str(locked_svc.id),
                "environment_id": str(locked_env.id) if locked_env else None,
                "incident_id": str(incident.id),
                "action_item_id": str(item.id),
                "old_status": old_status,
                "new_status": cleaned_status,
            },
        )

        refreshed = _action_item_base_queryset(locked_org).get(pk=item.pk)
        return _serialize_action_items(
            items=[refreshed],
            organization=locked_org,
            actor=actor,
            resource_access_policy=resource_access_policy,
        )[0]


def complete_action_item(
    *,
    organization: Organization,
    actor: User,
    action_item_id: uuid.UUID,
    completion_summary: str,
    correlation_id: str = "",
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> dict[str, Any]:
    """Complete an in-progress action item WITHOUT resolving the parent Incident or self-verifying."""
    cleaned_summary = (completion_summary or "").strip()[:2000]
    if len(cleaned_summary) < 3:
        raise ValidationError(
            {"completion_summary": ["A completion summary of at least 3 characters is required."]},
            code="completion_summary_required",
        )

    with transaction.atomic():
        locked_org, locked_svc, locked_env, incident, item, actor_membership = (
            _lock_action_item_for_mutation(
                organization=organization,
                actor=actor,
                action_item_id=action_item_id,
                denied_action="incident.action_item.complete",
                correlation_id=correlation_id,
                resource_access_policy=resource_access_policy,
            )
        )
        if item.status == IncidentActionItem.Status.COMPLETED:
            refreshed = _action_item_base_queryset(locked_org).get(pk=item.pk)
            return _serialize_action_items(
                items=[refreshed],
                organization=locked_org,
                actor=actor,
                resource_access_policy=resource_access_policy,
            )[0]

        allowed = ALLOWED_ACTION_ITEM_TRANSITIONS.get(item.status, frozenset())
        if IncidentActionItem.Status.COMPLETED not in allowed:
            raise ValidationError(
                {
                    "status": [
                        f"Cannot complete an action item from '{item.status}'. Move it to 'in_progress' first."
                    ]
                },
                code="invalid_action_item_transition",
            )

        now = timezone.now()
        old_status = item.status
        item.status = IncidentActionItem.Status.COMPLETED
        item.completed_at = now
        item.completed_by = actor
        item.completion_summary = cleaned_summary
        item.verification_status = (
            IncidentActionItem.VerificationStatus.PENDING
            if item.requires_verification
            else IncidentActionItem.VerificationStatus.NOT_REQUIRED
        )
        # Clear any stale prior verification verdict upon a fresh completion submission.
        item.verified_at = None
        item.verified_by = None
        item.verification_notes = ""
        item.save()

        IncidentTimelineEvent.objects.create(
            organization=locked_org,
            incident=incident,
            actor=actor,
            actor_membership=actor_membership,
            event_type=IncidentTimelineEvent.EventType.ACTION_ITEM_COMPLETED,
            summary=f"Action item completed: {item.title}"[:500],
            metadata=_sanitize_audit_metadata(
                {
                    "action_item_id": str(item.id),
                    "old_status": old_status,
                    "new_status": item.status,
                    "verification_status": item.verification_status,
                    "completion_summary": cleaned_summary[:300],
                    "incident_status_unchanged": incident.status,
                }
            ),
            occurred_at=now,
        )
        record_authorization_audit(
            organization=locked_org,
            actor=actor,
            action="incident.action_item.complete",
            target_type="incident_action_item",
            target_id=item.id,
            outcome=AuthorizationAuditLog.Outcome.SUCCESS,
            correlation_id=correlation_id,
            metadata={
                "permission_code": "incident.update",
                "service_id": str(locked_svc.id),
                "environment_id": str(locked_env.id) if locked_env else None,
                "incident_id": str(incident.id),
                "action_item_id": str(item.id),
                "verification_status": item.verification_status,
            },
        )

        refreshed = _action_item_base_queryset(locked_org).get(pk=item.pk)
        return _serialize_action_items(
            items=[refreshed],
            organization=locked_org,
            actor=actor,
            resource_access_policy=resource_access_policy,
        )[0]


def verify_action_item(
    *,
    organization: Organization,
    actor: User,
    action_item_id: uuid.UUID,
    decision: str,
    verification_notes: str = "",
    correlation_id: str = "",
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> dict[str, Any]:
    """Independently verify or fail verification of a completed action item.

    Enforces separation of duties: the user who completed the item cannot
    verify their own completion. Failing verification preserves completion details.
    """
    cleaned_decision = (decision or "").strip().lower()
    if cleaned_decision not in {"verified", "failed"}:
        raise ValidationError({"decision": ["Decision must be 'verified' or 'failed'."]})
    cleaned_notes = (verification_notes or "").strip()[:2000]
    if cleaned_decision == "failed" and len(cleaned_notes) < 3:
        raise ValidationError(
            {"verification_notes": ["A failure reason of at least 3 characters is required."]},
            code="verification_failure_reason_required",
        )

    denied_audit_payload: dict[str, Any] | None = None
    with transaction.atomic():
        locked_org, locked_svc, locked_env, incident, item, actor_membership = (
            _lock_action_item_for_mutation(
                organization=organization,
                actor=actor,
                action_item_id=action_item_id,
                denied_action="incident.action_item.verify",
                require_verify=True,
                correlation_id=correlation_id,
                resource_access_policy=resource_access_policy,
            )
        )
        if item.status != IncidentActionItem.Status.COMPLETED:
            raise ValidationError(
                {"status": ["Only completed action items can be verified."]},
                code="action_item_not_completed",
            )
        if item.completed_by_id is not None and item.completed_by_id == actor.id:
            denied_audit_payload = {
                "organization": locked_org,
                "actor": actor,
                "action": "incident.action_item.verify",
                "target_type": "incident_action_item",
                "target_id": item.id,
                "outcome": AuthorizationAuditLog.Outcome.DENIED,
                "correlation_id": correlation_id,
                "metadata": {
                    "permission_code": "incident.resolve",
                    "service_id": str(locked_svc.id),
                    "environment_id": str(locked_env.id) if locked_env else None,
                    "incident_id": str(incident.id),
                    "action_item_id": str(item.id),
                    "reason": "self_verification_forbidden",
                },
            }
        else:
            if item.verification_status == cleaned_decision and item.verification_notes == cleaned_notes:
                refreshed = _action_item_base_queryset(locked_org).get(pk=item.pk)
                return _serialize_action_items(
                    items=[refreshed],
                    organization=locked_org,
                    actor=actor,
                    resource_access_policy=resource_access_policy,
                )[0]

            now = timezone.now()
            old_verif = item.verification_status
            item.verification_status = cleaned_decision
            item.verified_at = now
            item.verified_by = actor
            item.verification_notes = cleaned_notes
            item.save()

            event_type = (
                IncidentTimelineEvent.EventType.ACTION_ITEM_VERIFIED
                if cleaned_decision == "verified"
                else IncidentTimelineEvent.EventType.ACTION_ITEM_VERIFICATION_FAILED
            )
            summary = (
                f"Action item verified: {item.title}"
                if cleaned_decision == "verified"
                else f"Action item verification failed: {item.title}"
            )[:500]
            IncidentTimelineEvent.objects.create(
                organization=locked_org,
                incident=incident,
                actor=actor,
                actor_membership=actor_membership,
                event_type=event_type,
                summary=summary,
                metadata=_sanitize_audit_metadata(
                    {
                        "action_item_id": str(item.id),
                        "old_verification_status": old_verif,
                        "new_verification_status": cleaned_decision,
                        "verification_notes": cleaned_notes[:300],
                        "completed_by_id": str(item.completed_by_id) if item.completed_by_id else None,
                        "verified_by_id": str(actor.id),
                    }
                ),
                occurred_at=now,
            )
            record_authorization_audit(
                organization=locked_org,
                actor=actor,
                action="incident.action_item.verify",
                target_type="incident_action_item",
                target_id=item.id,
                outcome=AuthorizationAuditLog.Outcome.SUCCESS,
                correlation_id=correlation_id,
                metadata={
                    "permission_code": "incident.resolve",
                    "service_id": str(locked_svc.id),
                    "environment_id": str(locked_env.id) if locked_env else None,
                    "incident_id": str(incident.id),
                    "action_item_id": str(item.id),
                    "decision": cleaned_decision,
                },
            )

            refreshed = _action_item_base_queryset(locked_org).get(pk=item.pk)
            return _serialize_action_items(
                items=[refreshed],
                organization=locked_org,
                actor=actor,
                resource_access_policy=resource_access_policy,
            )[0]

    if denied_audit_payload is not None:
        record_authorization_audit(**denied_audit_payload)
        raise PermissionDenied(
            "Independent verification required: the user who completed this action item cannot verify it themselves.",
            code="self_verification_forbidden",
        )
    raise AssertionError("Unreachable state in verify_action_item")


def reopen_action_item(
    *,
    organization: Organization,
    actor: User,
    action_item_id: uuid.UUID,
    reason: str,
    correlation_id: str = "",
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> dict[str, Any]:
    """Reopen a completed action item to in_progress while preserving completion & verification audit history."""
    cleaned_reason = (reason or "").strip()[:500]
    if len(cleaned_reason) < 3:
        raise ValidationError(
            {"reason": ["A reopen reason of at least 3 characters is required."]},
            code="reopen_reason_required",
        )

    with transaction.atomic():
        locked_org, locked_svc, locked_env, incident, item, actor_membership = (
            _lock_action_item_for_mutation(
                organization=organization,
                actor=actor,
                action_item_id=action_item_id,
                denied_action="incident.action_item.reopen",
                correlation_id=correlation_id,
                resource_access_policy=resource_access_policy,
            )
        )
        if item.status != IncidentActionItem.Status.COMPLETED:
            raise ValidationError(
                {"status": ["Only completed action items can be reopened."]},
                code="action_item_not_completed",
            )

        now = timezone.now()
        snapshot = _sanitize_audit_metadata(
            {
                "completed_at": item.completed_at.isoformat() if item.completed_at else None,
                "completed_by_id": str(item.completed_by_id) if item.completed_by_id else None,
                "completed_by_email": item.completed_by.email if item.completed_by_id else None,
                "completion_summary": item.completion_summary[:500],
                "previous_verification_status": item.verification_status,
                "verified_at": item.verified_at.isoformat() if item.verified_at else None,
                "verified_by_email": item.verified_by.email if item.verified_by_id else None,
                "verification_notes": item.verification_notes[:300],
                "reopened_at": now.isoformat(),
                "reopened_by_email": actor.email,
                "reason": cleaned_reason,
            }
        )
        item.last_completion_snapshot = snapshot
        item.status = IncidentActionItem.Status.IN_PROGRESS
        item.verification_status = IncidentActionItem.VerificationStatus.REOPENED
        item.reopened_at = now
        item.reopen_reason = cleaned_reason
        item.save()

        IncidentTimelineEvent.objects.create(
            organization=locked_org,
            incident=incident,
            actor=actor,
            actor_membership=actor_membership,
            event_type=IncidentTimelineEvent.EventType.ACTION_ITEM_REOPENED,
            summary=f"Action item reopened: {item.title}"[:500],
            metadata=snapshot,
            occurred_at=now,
        )
        record_authorization_audit(
            organization=locked_org,
            actor=actor,
            action="incident.action_item.reopen",
            target_type="incident_action_item",
            target_id=item.id,
            outcome=AuthorizationAuditLog.Outcome.SUCCESS,
            correlation_id=correlation_id,
            metadata={
                "permission_code": "incident.update",
                "service_id": str(locked_svc.id),
                "environment_id": str(locked_env.id) if locked_env else None,
                "incident_id": str(incident.id),
                "action_item_id": str(item.id),
                "reason": cleaned_reason[:200],
            },
        )

        refreshed = _action_item_base_queryset(locked_org).get(pk=item.pk)
        return _serialize_action_items(
            items=[refreshed],
            organization=locked_org,
            actor=actor,
            resource_access_policy=resource_access_policy,
        )[0]


