"""Transactional domain services for SLO CRUD, RBAC, evaluation, alerting & export.

Design invariants:
- Enforce tenant isolation (`resolve_organization_for_user`), resource-scope RBAC
  (`slo.view`, `slo.create`, `slo.update`, `slo.archive`), and `NON_OPERATIONAL_READ_PERMISSION_CODES`
  (suspended orgs can view SLOs but cannot create/update/evaluate/archive).
- Archived SLOs, archived services, and archived environments cannot be edited or evaluated.
- Alerting & Incident creation reuse `alerts.AlertRule` (`slo_burn_rate`), `alerts.Alert`
  (`uniq_active_alert_correlation_fp`), and `incidents.services.correlate_alert_to_incident`.
- CSV export neutralizes spreadsheet formula-injection prefixes.
"""

from __future__ import annotations

import csv
import hashlib
import io
import uuid
from datetime import datetime, timedelta
from typing import Any

from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import IntegrityError, transaction
from django.db.models import F
from django.http import Http404
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied, ValidationError

from apps.accounts.models import User
from apps.alerts.models import Alert, AlertRule
from apps.incidents.models import Incident, IncidentAlert, IncidentTimelineEvent
from apps.incidents.services import (
    ALERT_CORRELATION_SEVERITIES,
    _record_timeline_event,
    correlate_alert_to_incident,
)
from apps.organizations.models import Organization, OrganizationMembership
from apps.rbac.catalog import CanonicalModule
from apps.rbac.engine import has_permission, require_permission
from apps.rbac.resource_access import ResourceAccessPolicy
from apps.rbac.services import (
    _raise_drf_validation,
    _record_denied_if_active_member,
    record_authorization_audit,
)
from apps.services.dependency_engine import (
    analyze_service_impact,
    compute_services_health_map,
)
from apps.services.models import Environment, Service, ServiceDependency
from apps.slos.engine import (
    compute_slo_evaluation,
    inspect_service_telemetry_capabilities,
)
from apps.slos.models import ServiceLevelObjective, SLOEvaluationSnapshot


def _csv_safe(value: Any) -> str:
    """Prevent spreadsheet formula injection while preserving plain text and numerics."""
    if value is None:
        return ""
    text = str(value)
    stripped = text.lstrip(" \t\r\n")
    if stripped.startswith(("=", "+", "-", "@")):
        return f"'{text}"
    return text


def _resolve_target_scope(
    *,
    organization: Organization,
    service_id: uuid.UUID,
    environment_id: uuid.UUID | None = None,
) -> tuple[Service, Environment | None]:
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


def _sync_backing_alert_rule(
    *,
    slo: ServiceLevelObjective,
    actor: User,
    actor_membership: OrganizationMembership | None,
) -> AlertRule | None:
    """Create or synchronize the backing AlertRule (RuleType.SLO_BURN_RATE) for an SLO."""
    config = slo.evaluation_config or {}
    alerting_enabled = bool(config.get("alerting_enabled", True))
    rule_name = f"[SLO:{str(slo.id)[:8]}] {slo.name}"[:160]
    condition_config = {
        "slo_id": str(slo.id),
        "burn_rate_threshold": float(config.get("burn_rate_threshold", 2.0)),
        "short_window_seconds": int(config.get("burn_rate_window_seconds", 3600)),
        "long_window_seconds": int(slo.window_days) * 86400,
        "min_events": int(config.get("min_events", 20)),
    }
    severity = str(config.get("alert_severity", "error"))
    cooldown_seconds = int(config.get("cooldown_seconds", 300))
    short_window = min(86400, max(60, int(config.get("burn_rate_window_seconds", 3600))))

    if slo.alert_rule_id is not None:
        rule = AlertRule.objects.select_for_update(no_key=True).get(pk=slo.alert_rule_id)
        if slo.is_archived:
            if not rule.is_archived:
                rule.is_enabled = False
                rule.is_archived = True
                rule.archived_at = slo.archived_at or timezone.now()
                rule.archived_by = slo.archived_by
                rule.archived_by_membership = slo.archived_by_membership
                rule.updated_by = actor
                rule.updated_by_membership = actor_membership
                rule.save()
            return rule

        rule.name = rule_name
        rule.description = f"Backing burn-rate rule for SLO '{slo.name}'."
        rule.condition_config = condition_config
        rule.severity = severity
        rule.is_enabled = alerting_enabled
        rule.evaluation_window_seconds = short_window
        rule.cooldown_seconds = cooldown_seconds
        rule.reopen_on_recurrence = True
        rule.updated_by = actor
        rule.updated_by_membership = actor_membership
        rule.save()
        return rule

    if slo.is_archived or not alerting_enabled:
        return None

    rule = AlertRule(
        organization=slo.organization,
        service=slo.service,
        environment=slo.environment,
        monitoring_module=CanonicalModule.SOFTWARE,
        name=rule_name,
        description=f"Backing burn-rate rule for SLO '{slo.name}'.",
        rule_type=AlertRule.RuleType.SLO_BURN_RATE,
        condition_config=condition_config,
        severity=severity,
        is_enabled=True,
        evaluation_window_seconds=short_window,
        cooldown_seconds=cooldown_seconds,
        reopen_on_recurrence=True,
        created_by=actor,
        created_by_membership=actor_membership,
    )
    rule.full_clean()
    rule.save()
    slo.alert_rule = rule
    ServiceLevelObjective.objects.filter(pk=slo.pk).update(alert_rule=rule)
    return rule


def _slo_alert_fingerprint(*, slo: ServiceLevelObjective, rule: AlertRule) -> str:
    raw = f"slo:{slo.id}:rule:{rule.id}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _attach_latest_snapshots_and_links(slos: list[ServiceLevelObjective]) -> list[dict[str, Any]]:
    if not slos:
        return []
    slo_ids = [s.id for s in slos]
    snapshots = list(
        SLOEvaluationSnapshot.objects.select_related("alert", "incident")
        .filter(slo_id__in=slo_ids)
        .order_by("slo_id", "-evaluated_at", "-created_at")
    )
    latest_by_slo: dict[uuid.UUID, SLOEvaluationSnapshot] = {}
    for snap in snapshots:
        if snap.slo_id not in latest_by_slo:
            latest_by_slo[snap.slo_id] = snap

    rule_ids = [s.alert_rule_id for s in slos if s.alert_rule_id is not None]
    active_alert_by_rule: dict[uuid.UUID, Alert] = {}
    active_incident_by_alert: dict[uuid.UUID, Incident] = {}
    if rule_ids:
        for al in Alert.objects.filter(
            rule_id__in=rule_ids,
            status__in=Alert.ACTIVE_STATUSES,
        ).order_by("-last_detected_at"):
            if al.rule_id not in active_alert_by_rule:
                active_alert_by_rule[al.rule_id] = al
        active_alert_ids = [a.id for a in active_alert_by_rule.values()]
        if active_alert_ids:
            for link in (
                IncidentAlert.objects.select_related("incident")
                .filter(
                    alert_id__in=active_alert_ids,
                    incident__status__in=Incident.ACTIVE_STATUSES,
                )
                .order_by("-incident__created_at", "-correlated_at")
            ):
                if link.alert_id not in active_incident_by_alert:
                    active_incident_by_alert[link.alert_id] = link.incident

    results: list[dict[str, Any]] = []
    for slo in slos:
        snap = latest_by_slo.get(slo.id)
        active_alert = active_alert_by_rule.get(slo.alert_rule_id) if slo.alert_rule_id else None
        active_incident = (
            active_incident_by_alert.get(active_alert.id) if active_alert is not None else None
        )
        results.append(
            {
                "slo": slo,
                "latest_evaluation": snap,
                "active_alert": active_alert,
                "active_incident": active_incident,
            }
        )
    return results


def list_slos(
    *,
    organization: Organization,
    actor: User,
    service_id: uuid.UUID | None = None,
    environment_id: uuid.UUID | None = None,
    sli_type: str | None = None,
    include_archived: bool = False,
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> list[dict[str, Any]]:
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

    qs = (
        ServiceLevelObjective.objects.select_related("service", "environment", "alert_rule")
        .filter(organization=organization)
        .order_by("name", "-created_at")
    )
    if filter_service is not None:
        qs = qs.filter(service=filter_service)
    if filter_env is not None:
        qs = qs.filter(environment=filter_env)
    if sli_type:
        cleaned_type = sli_type.strip().lower()
        if cleaned_type not in ServiceLevelObjective.SLIType.values:
            raise ValidationError({"sli_type": [f"Unsupported sli_type '{sli_type}'."]})
        qs = qs.filter(sli_type=cleaned_type)
    if not include_archived:
        qs = qs.filter(status=ServiceLevelObjective.Status.ACTIVE)

    candidates = list(qs)
    perm_cache: dict[tuple[uuid.UUID | None, uuid.UUID | None], bool] = {}

    def _can_view_slo(slo: ServiceLevelObjective) -> bool:
        key = (slo.service_id, slo.environment_id)
        allowed = perm_cache.get(key)
        if allowed is None:
            allowed = has_permission(
                actor,
                "slo.view",
                organization,
                resource=slo.service,
                environment=slo.environment,
                resource_access_policy=resource_access_policy,
            )
            perm_cache[key] = allowed
        return allowed

    visible = [slo for slo in candidates if _can_view_slo(slo)]

    if not visible:
        _assert_any_scope_permission(
            actor=actor,
            organization=organization,
            permission_code="slo.view",
            filter_service=filter_service,
            filter_env=filter_env,
            resource_access_policy=resource_access_policy,
        )

    return _attach_latest_snapshots_and_links(visible)


def get_slo_detail(
    *,
    organization: Organization,
    actor: User,
    slo_id: uuid.UUID,
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> dict[str, Any]:
    slo = (
        ServiceLevelObjective.objects.select_related("organization", "service", "environment", "alert_rule")
        .filter(organization=organization, pk=slo_id)
        .first()
    )
    if slo is None:
        raise Http404("SLO not found.")

    require_permission(
        actor,
        "slo.view",
        organization,
        resource=slo.service,
        environment=slo.environment,
        resource_access_policy=resource_access_policy,
    )
    bundle = _attach_latest_snapshots_and_links([slo])[0]
    history = list(
        SLOEvaluationSnapshot.objects.select_related("alert", "incident")
        .filter(organization=organization, slo=slo)
        .order_by("-evaluated_at", "-created_at")[:20]
    )
    bundle["recent_evaluations"] = history
    bundle["dependency_context"] = _build_slo_dependency_context(
        organization=organization,
        actor=actor,
        slo=slo,
        resource_access_policy=resource_access_policy,
    )
    return bundle


def _build_slo_dependency_context(
    *,
    organization: Organization,
    actor: User,
    slo: ServiceLevelObjective,
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> dict[str, Any]:
    def _can_view(candidate: Service) -> bool:
        if candidate.id == slo.service_id:
            return True
        return any(
            has_permission(
                actor,
                perm,
                organization,
                resource=candidate,
                resource_access_policy=resource_access_policy,
            )
            for perm in ("dependency.view", "dependency.analyze", "service.view", "slo.view")
        )

    visible_services = [
        svc
        for svc in Service.objects.filter(organization=organization).order_by("name")
        if _can_view(svc)
    ]
    visible_ids = {svc.id for svc in visible_services}
    svc_map = {svc.id: svc for svc in visible_services}
    active_edges = list(
        ServiceDependency.objects.select_related("source_service", "target_service")
        .filter(
            source_service__organization=organization,
            target_service__organization=organization,
            status=ServiceDependency.Status.ACTIVE,
            source_service_id__in=visible_ids,
            target_service_id__in=visible_ids,
        )
        .order_by("source_service__name", "target_service__name")
    )
    permitted_envs: dict[uuid.UUID, list[uuid.UUID]] = {sid: [] for sid in visible_ids}
    for env in Environment.objects.filter(service_id__in=visible_ids):
        dep_svc = svc_map.get(env.service_id)
        if dep_svc is not None and has_permission(
            actor,
            "incident.view",
            organization,
            resource=dep_svc,
            environment=env,
            resource_access_policy=resource_access_policy,
        ):
            permitted_envs[dep_svc.id].append(env.id)

    health_map = compute_services_health_map(
        organization=organization,
        services=visible_services,
    )
    impact = analyze_service_impact(
        organization=organization,
        target_service=slo.service,
        visible_services=visible_services,
        visible_active_edges=active_edges,
        health_map=health_map,
        permitted_env_ids_by_svc=permitted_envs,
        max_depth=4,
    )
    return {
        "upstream_dependencies": impact["upstream_dependencies"],
        "direct_dependents": impact["direct_dependents"],
        "inferred_potential_downstream": impact["inferred_potential_downstream"],
        "related_incidents": impact["related_incidents"],
        "associated_slos": impact["associated_slos"],
        "summary": impact["summary"],
    }


def get_slo_telemetry_capabilities(
    *,
    organization: Organization,
    actor: User,
    service_id: uuid.UUID,
    environment_id: uuid.UUID | None = None,
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> dict[str, Any]:
    service, environment = _resolve_target_scope(
        organization=organization,
        service_id=service_id,
        environment_id=environment_id,
    )
    require_permission(
        actor,
        "slo.view",
        organization,
        resource=service,
        environment=environment,
        resource_access_policy=resource_access_policy,
    )
    return inspect_service_telemetry_capabilities(service=service, environment=environment)


def create_slo(
    *,
    organization: Organization,
    actor: User,
    service_id: uuid.UUID,
    name: str,
    description: str = "",
    environment_id: uuid.UUID | None = None,
    sli_type: str = ServiceLevelObjective.SLIType.AVAILABILITY,
    target_pct: float = 99.9,
    window_days: int = 30,
    evaluation_config: dict[str, Any] | None = None,
    correlation_id: str = "",
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> dict[str, Any]:
    service, environment = _resolve_target_scope(
        organization=organization,
        service_id=service_id,
        environment_id=environment_id,
    )
    try:
        actor_membership = require_permission(
            actor,
            "slo.create",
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
            action="slo.create_denied",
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
                {"service_id": ["Cannot create SLOs for an archived service."]},
                code="service_archived",
            )
        if locked_env is not None and locked_env.is_archived:
            raise ValidationError(
                {"environment_id": ["Cannot create SLOs for an archived environment."]},
                code="environment_archived",
            )

        slo = ServiceLevelObjective(
            organization=locked_org,
            service=locked_svc,
            environment=locked_env,
            monitoring_module=CanonicalModule.SOFTWARE,
            name=name,
            description=description or "",
            sli_type=sli_type,
            target_pct=target_pct,
            window_days=window_days,
            evaluation_config=evaluation_config or {},
            status=ServiceLevelObjective.Status.ACTIVE,
            created_by=actor,
            created_by_membership=actor_membership,
        )
        try:
            slo.full_clean()
            slo.save()
        except DjangoValidationError as exc:
            _raise_drf_validation(exc)
        except IntegrityError as exc:
            raise ValidationError(
                {"name": ["An active SLO with this name already exists for this service."]},
                code="duplicate_slo_name",
            ) from exc

        _sync_backing_alert_rule(slo=slo, actor=actor, actor_membership=actor_membership)
        snapshot = _evaluate_locked_slo(
            locked_org=locked_org,
            locked_svc=locked_svc,
            locked_env=locked_env,
            locked_slo=slo,
            actor=actor,
            actor_membership=actor_membership,
        )

        record_authorization_audit(
            organization=locked_org,
            actor=actor,
            action="slo.created",
            target_type="slo",
            target_id=slo.id,
            correlation_id=correlation_id,
            metadata={
                "service_id": str(locked_svc.id),
                "environment_id": str(locked_env.id) if locked_env else None,
                "sli_type": slo.sli_type,
                "target_pct": slo.target_pct,
                "window_days": slo.window_days,
                "actor_membership_id": str(actor_membership.id),
            },
        )
        return _attach_latest_snapshots_and_links([slo])[0] | {"latest_evaluation": snapshot}


def update_slo(
    *,
    organization: Organization,
    actor: User,
    slo_id: uuid.UUID,
    name: str | None = None,
    description: str | None = None,
    target_pct: float | None = None,
    window_days: int | None = None,
    evaluation_config: dict[str, Any] | None = None,
    correlation_id: str = "",
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> dict[str, Any]:
    with transaction.atomic():
        locked_org = Organization.objects.select_for_update(no_key=True).get(pk=organization.pk)
        target = (
            ServiceLevelObjective.objects.select_related("service", "environment", "alert_rule")
            .filter(organization=locked_org, pk=slo_id)
            .first()
        )
        if target is None:
            raise Http404("SLO not found.")

        locked_svc = Service.objects.select_for_update(no_key=True).get(pk=target.service_id)
        locked_env = (
            Environment.objects.select_for_update(no_key=True).get(pk=target.environment_id)
            if target.environment_id is not None
            else None
        )
        locked_slo = ServiceLevelObjective.objects.select_for_update(no_key=True).get(pk=target.pk)

        try:
            actor_membership = require_permission(
                actor,
                "slo.update",
                locked_org,
                resource=locked_svc,
                environment=locked_env,
                require_operational=True,
                resource_access_policy=resource_access_policy,
            )
        except PermissionDenied as exc:
            _record_denied_if_active_member(
                organization=locked_org,
                actor=actor,
                action="slo.update_denied",
                target_type="slo",
                target_id=locked_slo.id,
                correlation_id=correlation_id,
                exc=exc,
            )
            raise

        if locked_slo.is_archived:
            raise ValidationError(
                {"status": ["Archived SLOs cannot be modified."]},
                code="slo_archived",
            )
        if locked_svc.is_archived:
            raise ValidationError(
                {"service_id": ["SLOs on an archived service cannot be modified."]},
                code="service_archived",
            )
        if locked_env is not None and locked_env.is_archived:
            raise ValidationError(
                {"environment_id": ["SLOs on an archived environment cannot be modified."]},
                code="environment_archived",
            )

        if name is not None:
            locked_slo.name = name
        if description is not None:
            locked_slo.description = description
        if target_pct is not None:
            locked_slo.target_pct = target_pct
        if window_days is not None:
            locked_slo.window_days = window_days
        if evaluation_config is not None:
            locked_slo.evaluation_config = evaluation_config

        locked_slo.updated_by = actor
        locked_slo.updated_by_membership = actor_membership

        try:
            locked_slo.full_clean()
            locked_slo.save()
        except DjangoValidationError as exc:
            _raise_drf_validation(exc)
        except IntegrityError as exc:
            raise ValidationError(
                {"name": ["An active SLO with this name already exists for this service."]},
                code="duplicate_slo_name",
            ) from exc

        _sync_backing_alert_rule(slo=locked_slo, actor=actor, actor_membership=actor_membership)
        snapshot = _evaluate_locked_slo(
            locked_org=locked_org,
            locked_svc=locked_svc,
            locked_env=locked_env,
            locked_slo=locked_slo,
            actor=actor,
            actor_membership=actor_membership,
        )

        record_authorization_audit(
            organization=locked_org,
            actor=actor,
            action="slo.updated",
            target_type="slo",
            target_id=locked_slo.id,
            correlation_id=correlation_id,
            metadata={
                "target_pct": locked_slo.target_pct,
                "window_days": locked_slo.window_days,
                "actor_membership_id": str(actor_membership.id),
            },
        )
        return _attach_latest_snapshots_and_links([locked_slo])[0] | {"latest_evaluation": snapshot}


def archive_slo(
    *,
    organization: Organization,
    actor: User,
    slo_id: uuid.UUID,
    correlation_id: str = "",
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> dict[str, Any]:
    with transaction.atomic():
        locked_org = Organization.objects.select_for_update(no_key=True).get(pk=organization.pk)
        target = (
            ServiceLevelObjective.objects.select_related("service", "environment", "alert_rule")
            .filter(organization=locked_org, pk=slo_id)
            .first()
        )
        if target is None:
            raise Http404("SLO not found.")

        locked_svc = Service.objects.select_for_update(no_key=True).get(pk=target.service_id)
        locked_env = (
            Environment.objects.select_for_update(no_key=True).get(pk=target.environment_id)
            if target.environment_id is not None
            else None
        )
        locked_slo = ServiceLevelObjective.objects.select_for_update(no_key=True).get(pk=target.pk)

        try:
            actor_membership = require_permission(
                actor,
                "slo.archive",
                locked_org,
                resource=locked_svc,
                environment=locked_env,
                require_operational=True,
                resource_access_policy=resource_access_policy,
            )
        except PermissionDenied as exc:
            _record_denied_if_active_member(
                organization=locked_org,
                actor=actor,
                action="slo.archive_denied",
                target_type="slo",
                target_id=locked_slo.id,
                correlation_id=correlation_id,
                exc=exc,
            )
            raise

        if locked_slo.is_archived:
            raise ValidationError(
                {"status": ["SLO is already archived."]},
                code="slo_already_archived",
            )

        now = timezone.now()
        locked_slo.status = ServiceLevelObjective.Status.ARCHIVED
        locked_slo.archived_at = now
        locked_slo.archived_by = actor
        locked_slo.archived_by_membership = actor_membership
        locked_slo.updated_by = actor
        locked_slo.updated_by_membership = actor_membership
        locked_slo.save()

        _sync_backing_alert_rule(slo=locked_slo, actor=actor, actor_membership=actor_membership)

        record_authorization_audit(
            organization=locked_org,
            actor=actor,
            action="slo.archived",
            target_type="slo",
            target_id=locked_slo.id,
            correlation_id=correlation_id,
            metadata={"actor_membership_id": str(actor_membership.id)},
        )
        return _attach_latest_snapshots_and_links([locked_slo])[0]


def _evaluate_locked_slo(
    *,
    locked_org: Organization,
    locked_svc: Service,
    locked_env: Environment | None,
    locked_slo: ServiceLevelObjective,
    actor: User | None,
    actor_membership: OrganizationMembership | None,
    evaluated_at: datetime | None = None,
) -> SLOEvaluationSnapshot:
    now = evaluated_at or timezone.now()
    calc = compute_slo_evaluation(slo=locked_slo, evaluated_at=now)
    config = locked_slo.evaluation_config or {}
    alerting_enabled = bool(config.get("alerting_enabled", True))
    auto_create_incident = bool(config.get("auto_create_incident", True))

    rule: AlertRule | None = None
    if locked_slo.alert_rule_id is not None:
        rule = AlertRule.objects.select_for_update(no_key=True).get(pk=locked_slo.alert_rule_id)
    elif alerting_enabled and actor is not None:
        rule = _sync_backing_alert_rule(
            slo=locked_slo, actor=actor, actor_membership=actor_membership
        )

    linked_alert: Alert | None = None
    linked_incident: Incident | None = None

    if rule is not None and rule.is_enabled and not rule.is_archived:
        fp = _slo_alert_fingerprint(slo=locked_slo, rule=rule)
        active_alert = (
            Alert.objects.select_for_update(of=("self",), no_key=True)
            .filter(
                organization=locked_org,
                service=locked_svc,
                fingerprint=fp,
                status__in=Alert.ACTIVE_STATUSES,
            )
            .first()
        )

        should_fire = calc.data_status in {
            SLOEvaluationSnapshot.DataStatus.BREACHING,
            SLOEvaluationSnapshot.DataStatus.EXHAUSTED,
        }
        recovered = (
            calc.data_status == SLOEvaluationSnapshot.DataStatus.HEALTHY
            and calc.is_meeting_target is True
            and not calc.breaching_burn_rate
            and not calc.is_exhausted
        )

        if should_fire:
            in_cooldown = False
            alert_title = f"SLO Breach: {locked_slo.name}"[:200]
            alert_desc = calc.status_reason

            if active_alert is not None:
                cooldown_delta = timedelta(seconds=rule.cooldown_seconds)
                in_cooldown = (now - active_alert.last_detected_at) < cooldown_delta
                update_fields: dict[str, Any] = {
                    "last_detected_at": now,
                    "description": alert_desc,
                    "severity": rule.severity,
                    "updated_at": now,
                }
                if not in_cooldown:
                    update_fields["occurrence_count"] = F("occurrence_count") + 1
                    update_fields["last_notified_at"] = now
                Alert.objects.filter(pk=active_alert.pk).update(**update_fields)
                active_alert.refresh_from_db()
                linked_alert = active_alert
            else:
                resolved_alert = (
                    Alert.objects.select_for_update(of=("self",), no_key=True)
                    .filter(
                        organization=locked_org,
                        service=locked_svc,
                        fingerprint=fp,
                        status=Alert.Status.RESOLVED,
                    )
                    .order_by("-last_detected_at")
                    .first()
                )
                if resolved_alert is not None and rule.reopen_on_recurrence:
                    Alert.objects.filter(pk=resolved_alert.pk).update(
                        status=Alert.Status.REOPENED,
                        reopened_at=now,
                        reopened_by=actor,
                        reopened_by_membership=actor_membership,
                        last_detected_at=now,
                        last_notified_at=now,
                        occurrence_count=F("occurrence_count") + 1,
                        description=alert_desc,
                        severity=rule.severity,
                        updated_at=now,
                    )
                    resolved_alert.refresh_from_db()
                    linked_alert = resolved_alert
                else:
                    candidate_alert = Alert(
                        organization=locked_org,
                        service=locked_svc,
                        environment=locked_env,
                        rule=rule,
                        monitoring_module=CanonicalModule.SOFTWARE,
                        title=alert_title,
                        description=alert_desc,
                        severity=rule.severity,
                        status=Alert.Status.OPEN,
                        first_detected_at=now,
                        last_detected_at=now,
                        last_notified_at=now,
                        occurrence_count=1,
                        fingerprint=fp,
                    )
                    try:
                        candidate_alert.full_clean()
                        with transaction.atomic():
                            candidate_alert.save()
                        linked_alert = candidate_alert
                    except IntegrityError:
                        linked_alert = (
                            Alert.objects.select_for_update(of=("self",), no_key=True)
                            .get(
                                organization=locked_org,
                                service=locked_svc,
                                fingerprint=fp,
                                status__in=Alert.ACTIVE_STATUSES,
                            )
                        )

            if (
                linked_alert is not None
                and auto_create_incident
                and linked_alert.severity in ALERT_CORRELATION_SEVERITIES
            ):
                linked_incident = correlate_alert_to_incident(
                    alert=linked_alert,
                    rule=rule,
                    triggered_at=now,
                    in_cooldown=in_cooldown,
                )

        elif recovered and active_alert is not None:
            Alert.objects.filter(pk=active_alert.pk).update(
                status=Alert.Status.RESOLVED,
                resolved_at=now,
                resolved_by=actor,
                resolved_by_membership=actor_membership,
                description=f"Recovered: {calc.status_reason}",
                updated_at=now,
            )
            active_alert.refresh_from_db()
            linked_alert = active_alert

            active_inc = (
                Incident.objects.select_for_update(of=("self",), no_key=True)
                .filter(
                    organization=locked_org,
                    service=locked_svc,
                    alert_links__alert=active_alert,
                    status__in=Incident.ACTIVE_STATUSES,
                )
                .first()
            )
            if active_inc is not None:
                linked_incident = active_inc
                _record_timeline_event(
                    organization=locked_org,
                    incident=active_inc,
                    actor=actor,
                    actor_membership=actor_membership,
                    event_type=IncidentTimelineEvent.EventType.NOTE_ADDED,
                    summary=(
                        f"SLO '{locked_slo.name}' recovered to healthy "
                        f"({calc.sli_value:.4f}% vs target {calc.target_pct}%). "
                        "Correlated alert was auto-resolved."
                    ),
                    metadata={
                        "slo_id": str(locked_slo.id),
                        "alert_id": str(active_alert.id),
                        "sli_value": calc.sli_value,
                        "burn_rate": calc.burn_rate,
                    },
                    occurred_at=now,
                )

    snapshot = SLOEvaluationSnapshot(
        organization=locked_org,
        slo=locked_slo,
        window_start=calc.window_start,
        window_end=calc.window_end,
        evaluated_at=calc.evaluated_at,
        evaluated_by=actor,
        evaluated_by_membership=actor_membership,
        data_status=calc.data_status,
        status_reason=calc.status_reason,
        telemetry_source_used=calc.telemetry_source_used,
        good_events=calc.good_events,
        bad_events=calc.bad_events,
        total_events=calc.total_events,
        sli_value=calc.sli_value,
        target_pct=calc.target_pct,
        allowed_error_budget_pct=calc.allowed_error_budget_pct,
        consumed_error_budget_pct=calc.consumed_error_budget_pct,
        remaining_error_budget_pct=calc.remaining_error_budget_pct,
        remaining_budget_share_pct=calc.remaining_budget_share_pct,
        burn_rate=calc.burn_rate,
        short_window_burn_rate=calc.short_window_burn_rate,
        window_coverage_pct=calc.window_coverage_pct,
        is_incomplete_window=calc.is_incomplete_window,
        is_meeting_target=calc.is_meeting_target,
        is_exhausted=calc.is_exhausted,
        breaching_burn_rate=calc.breaching_burn_rate,
        alert=linked_alert,
        incident=linked_incident,
        daily_series=calc.daily_series,
        evaluation_metadata=calc.evaluation_metadata,
    )
    snapshot.full_clean()
    snapshot.save()

    ServiceLevelObjective.objects.filter(pk=locked_slo.pk).update(
        last_evaluated_at=calc.evaluated_at,
        updated_at=now,
    )
    locked_slo.last_evaluated_at = calc.evaluated_at
    return snapshot


def evaluate_slo(
    *,
    organization: Organization,
    actor: User,
    slo_id: uuid.UUID,
    evaluated_at: datetime | None = None,
    correlation_id: str = "",
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> dict[str, Any]:
    with transaction.atomic():
        locked_org = Organization.objects.select_for_update(no_key=True).get(pk=organization.pk)
        target = (
            ServiceLevelObjective.objects.select_related("service", "environment", "alert_rule")
            .filter(organization=locked_org, pk=slo_id)
            .first()
        )
        if target is None:
            raise Http404("SLO not found.")

        locked_svc = Service.objects.select_for_update(no_key=True).get(pk=target.service_id)
        locked_env = (
            Environment.objects.select_for_update(no_key=True).get(pk=target.environment_id)
            if target.environment_id is not None
            else None
        )
        locked_slo = ServiceLevelObjective.objects.select_for_update(no_key=True).get(pk=target.pk)

        try:
            actor_membership = require_permission(
                actor,
                "slo.update",
                locked_org,
                resource=locked_svc,
                environment=locked_env,
                require_operational=True,
                resource_access_policy=resource_access_policy,
            )
        except PermissionDenied as exc:
            _record_denied_if_active_member(
                organization=locked_org,
                actor=actor,
                action="slo.evaluate_denied",
                target_type="slo",
                target_id=locked_slo.id,
                correlation_id=correlation_id,
                exc=exc,
            )
            raise

        if locked_slo.is_archived:
            raise ValidationError(
                {"status": ["Archived SLOs cannot be evaluated."]},
                code="slo_archived",
            )
        if locked_svc.is_archived:
            raise ValidationError(
                {"service_id": ["Cannot evaluate an SLO on an archived service."]},
                code="service_archived",
            )
        if locked_env is not None and locked_env.is_archived:
            raise ValidationError(
                {"environment_id": ["Cannot evaluate an SLO on an archived environment."]},
                code="environment_archived",
            )

        snapshot = _evaluate_locked_slo(
            locked_org=locked_org,
            locked_svc=locked_svc,
            locked_env=locked_env,
            locked_slo=locked_slo,
            actor=actor,
            actor_membership=actor_membership,
            evaluated_at=evaluated_at,
        )

        record_authorization_audit(
            organization=locked_org,
            actor=actor,
            action="slo.evaluated",
            target_type="slo",
            target_id=locked_slo.id,
            correlation_id=correlation_id,
            metadata={
                "data_status": snapshot.data_status,
                "sli_value": snapshot.sli_value,
                "burn_rate": snapshot.burn_rate,
                "alert_id": str(snapshot.alert_id) if snapshot.alert_id else None,
                "incident_id": str(snapshot.incident_id) if snapshot.incident_id else None,
                "actor_membership_id": str(actor_membership.id),
            },
        )
        return _attach_latest_snapshots_and_links([locked_slo])[0] | {"latest_evaluation": snapshot}


def build_slo_export_csv(detail_payload: dict[str, Any]) -> str:
    """Serialize SLO detail + latest evaluation + daily trend series safely to CSV."""
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(["section", "field", "value", "extra"])

    slo = detail_payload["slo"]
    writer.writerow(["slo", "id", _csv_safe(slo["id"]), ""])
    writer.writerow(["slo", "name", _csv_safe(slo["name"]), _csv_safe(slo["status"])])
    writer.writerow(
        [
            "slo",
            "service",
            _csv_safe(slo["service_name"]),
            _csv_safe(slo["environment_slug"] or "all"),
        ]
    )
    writer.writerow(["slo", "sli_type", _csv_safe(slo["sli_type"]), _csv_safe(slo["window_days"])])
    writer.writerow(["slo", "target_pct", _csv_safe(slo["target_pct"]), ""])

    latest = detail_payload.get("latest_evaluation")
    if latest:
        for key in (
            "data_status",
            "status_reason",
            "telemetry_source_used",
            "sli_value",
            "good_events",
            "bad_events",
            "total_events",
            "allowed_error_budget_pct",
            "consumed_error_budget_pct",
            "remaining_error_budget_pct",
            "burn_rate",
            "short_window_burn_rate",
            "window_coverage_pct",
            "is_incomplete_window",
            "is_exhausted",
            "breaching_burn_rate",
            "evaluated_at",
        ):
            writer.writerow(["latest_evaluation", key, _csv_safe(latest.get(key)), ""])

        for row in latest.get("daily_series", []):
            writer.writerow(
                [
                    "daily_series",
                    _csv_safe(row["date"]),
                    _csv_safe(row["sli_value"]),
                    _csv_safe(
                        f"good={row['good_events']},bad={row['bad_events']},"
                        f"total={row['total_events']},budget_consumed={row['consumed_error_budget_pct']}"
                    ),
                ]
            )

    return output.getvalue()
