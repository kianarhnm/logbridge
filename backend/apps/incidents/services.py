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

import uuid
from datetime import datetime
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
    IncidentAffectedService,
    IncidentAlert,
    IncidentCorrelationDecision,
    IncidentCorrelationLink,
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
from apps.telemetry.models import LogEvent, MetricPoint, MetricSeries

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


def list_incident_timeline(
    *,
    organization: Organization,
    actor: User,
    incident_id: uuid.UUID,
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> list[IncidentTimelineEvent]:
    """Return chronological timeline events for a permitted Incident."""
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
    return list(
        IncidentTimelineEvent.objects.select_related("actor", "actor_membership")
        .filter(organization=organization, incident=incident)
        .order_by("occurred_at", "created_at")
    )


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

    return {
        "incident": incident,
        "log_events": log_events,
        "metric_series": metric_series_entries,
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
    return {
        "review": review,
        "incident_facts": _build_persisted_incident_facts(incident),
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
