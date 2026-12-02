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
from django.db.models import Case, F, IntegerField, Q, Value, When
from django.http import Http404
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied, ValidationError

from apps.accounts.models import User
from apps.accounts.tokens import is_account_eligible_for_auth
from apps.alerts.models import Alert, AlertRule
from apps.incidents.models import (
    Incident,
    IncidentAlert,
    IncidentTimelineEvent,
    compute_incident_correlation_key,
)
from apps.integrations.models import ServiceIntegration
from apps.monitoring.models import normalize_canonical_module_code
from apps.organizations.models import Organization, OrganizationMembership
from apps.rbac.catalog import CanonicalModule
from apps.rbac.engine import has_permission, require_permission
from apps.rbac.resource_access import ResourceAccessPolicy
from apps.rbac.services import (
    _raise_drf_validation,
    _record_denied_if_active_member,
    _sanitize_audit_metadata,
    record_authorization_audit,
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

_SEVERITY_ORDER_EXPR = Case(
    When(severity=LogEvent.Severity.CRITICAL, then=Value(5)),
    When(severity=LogEvent.Severity.ERROR, then=Value(4)),
    When(severity=LogEvent.Severity.WARNING, then=Value(3)),
    When(severity=LogEvent.Severity.INFO, then=Value(2)),
    When(severity=LogEvent.Severity.DEBUG, then=Value(1)),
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
    "open_first": ("_status_priority", "-_severity_rank", "-created_at"),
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
        return active_incident

    new_incident = Incident(
        organization=alert.organization,
        service=alert.service,
        environment=alert.environment,
        monitoring_module=alert.monitoring_module,
        title=alert.title,
        description=alert.description,
        severity=alert.severity,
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
        Incident.objects.filter(pk=new_incident.pk).update(
            occurrence_count=F("occurrence_count") + 1,
            last_alert_at=new_last_alert,
            updated_at=now,
        )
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
            "service",
            "environment",
            "assigned_to",
            "assigned_membership",
            "source_alert",
            "source_rule",
        )
        .filter(organization=organization)
        .annotate(
            _severity_rank=_SEVERITY_ORDER_EXPR,
            _status_priority=_STATUS_PRIORITY_EXPR,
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
    visible = [
        inc
        for inc in candidates
        if has_permission(
            actor,
            "incident.view",
            organization,
            resource=inc.service,
            environment=inc.environment,
            resource_access_policy=resource_access_policy,
        )
    ]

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
    source_alert_id: uuid.UUID | None = None,
    assigned_membership_id: uuid.UUID | None = None,
    correlation_id: str = "",
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> Incident:
    """Create a manual Incident with strict RBAC, lifecycle, and assignee checks."""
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
        )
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
        .filter(organization=organization, incident=incident)
        .order_by("-is_primary", "-correlated_at")
    )
    return [
        link.alert
        for link in links
        if has_permission(
            actor,
            "incident.view",
            organization,
            resource=link.alert.service,
            environment=link.alert.environment,
            resource_access_policy=resource_access_policy,
        )
    ]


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

    outgoing_deps = list(
        ServiceDependency.objects.select_related("target_service")
        .filter(source_service=service, target_service__organization=organization)
        .order_by("target_service__name")
    )
    incoming_deps = list(
        ServiceDependency.objects.select_related("source_service")
        .filter(target_service=service, source_service__organization=organization)
        .order_by("source_service__name")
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
                    }
                    for dep in incoming_deps
                ],
            },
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
            if "title" in data and data["title"] != incident.title:
                incident.title = data["title"]
                changed_fields.append("title")
            if "description" in data and data["description"] != incident.description:
                incident.description = data["description"]
                changed_fields.append("description")

            if changed_fields:
                try:
                    incident.full_clean()
                except DjangoValidationError as exc:
                    _raise_drf_validation(exc)
                incident.save(update_fields=[*changed_fields, "updated_at"])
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
