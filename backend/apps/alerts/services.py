"""Transactional domain services for Phase 5.5 Alert Engine, Evaluation, Correlation & Lifecycle.

Design invariants:
- Rule creation, inspection, modification, enabling, disabling, and archiving
  enforce tenant isolation, Service/Environment resource grants, module gates,
  and strict allowlisted condition validation.
- Alert listing, inspection, and lifecycle transitions enforce `alerts.view` /
  `alerts.manage` per `(Service, Environment)` scope (protecting restricted
  Production alerts even for Service-scoped roles without Environment grants).
- Evaluation runs deterministically and idempotently (`uniq_alert_eval_rule_event`),
  serializes concurrent threshold checks (`select_for_update()`), handles active
  alert races via inner savepoint + `uniq_active_alert_correlation_fp`, updates
  `occurrence_count` atomically (`F("occurrence_count") + 1`), and enforces
  cooldown without discarding matching LogEvent evidence.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from datetime import timedelta
from typing import Any

from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import IntegrityError, transaction
from django.db.models import F, Q
from django.http import Http404
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied, ValidationError

from apps.accounts.models import User
from apps.alerts.models import Alert, AlertRule, AlertRuleEvaluation
from apps.incidents.services import correlate_alert_to_incident
from apps.monitoring.models import normalize_canonical_module_code
from apps.monitoring.services import require_effective_service_module
from apps.organizations.models import Organization, OrganizationMembership
from apps.rbac.catalog import CanonicalModule
from apps.rbac.engine import has_permission, require_permission
from apps.rbac.resource_access import (
    ResourceAccessPolicy,
    default_module_active_checker,
    default_service_module_active_checker,
)
from apps.rbac.services import (
    _raise_drf_validation,
    _record_denied_if_active_member,
    record_authorization_audit,
)
from apps.services.models import Environment, Service
from apps.telemetry.models import LogEvent, MetricPoint, MetricSeries

ALLOWED_ALERT_TRANSITIONS: dict[str, frozenset[str]] = {
    Alert.Status.OPEN: frozenset({Alert.Status.ACKNOWLEDGED, Alert.Status.RESOLVED}),
    Alert.Status.REOPENED: frozenset({Alert.Status.ACKNOWLEDGED, Alert.Status.RESOLVED}),
    Alert.Status.ACKNOWLEDGED: frozenset({Alert.Status.RESOLVED}),
    Alert.Status.RESOLVED: frozenset({Alert.Status.REOPENED}),
}

_ALERT_SEVERITY_RANK: dict[str, int] = {
    LogEvent.Severity.DEBUG: 1,
    LogEvent.Severity.INFO: 2,
    LogEvent.Severity.WARNING: 3,
    LogEvent.Severity.ERROR: 4,
    LogEvent.Severity.CRITICAL: 5,
}


def _max_severity(*severities: str) -> str:
    """Return the highest-ranking valid LogEvent.Severity among inputs (never downgrades)."""
    valid = [sev for sev in severities if sev in _ALERT_SEVERITY_RANK]
    if not valid:
        return LogEvent.Severity.ERROR
    return max(valid, key=lambda sev: _ALERT_SEVERITY_RANK[sev])


def _resolve_rule_target_scope(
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

    allowed_any = has_permission(
        actor,
        permission_code,
        organization,
        resource_access_policy=resource_access_policy,
    ) or any(
        has_permission(
            actor,
            permission_code,
            organization,
            resource=svc,
            resource_access_policy=resource_access_policy,
        )
        for svc in Service.objects.filter(organization=organization)
    ) or any(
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
    if not allowed_any:
        raise PermissionDenied(
            detail=f"Missing required permission '{permission_code}'.",
            code="permission_denied",
        )


# ---------------------------------------------------------------------------
# AlertRule Management Services
# ---------------------------------------------------------------------------


def list_alert_rules(
    *,
    organization: Organization,
    actor: User,
    service_id: uuid.UUID | None = None,
    environment_id: uuid.UUID | None = None,
    monitoring_module: str | None = None,
    rule_type: str | None = None,
    is_enabled: bool | None = None,
    include_archived: bool = False,
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> list[AlertRule]:
    """List AlertRule records visible to actor within organization."""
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
        AlertRule.objects.select_related("service", "environment")
        .filter(organization=organization)
        .order_by("name", "-created_at")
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
    if rule_type:
        normalized_rt = rule_type.strip().lower()
        if normalized_rt not in AlertRule.RuleType.values:
            raise ValidationError({"rule_type": [f"Unsupported rule_type '{rule_type}'."]})
        qs = qs.filter(rule_type=normalized_rt)
    if is_enabled is not None:
        qs = qs.filter(is_enabled=is_enabled)
    if not include_archived:
        qs = qs.filter(is_archived=False)

    rules = list(qs)
    perm_cache: dict[tuple[uuid.UUID | None, uuid.UUID | None], bool] = {}

    def _can_view_rule(rule: AlertRule) -> bool:
        key = (rule.service_id, rule.environment_id)
        allowed = perm_cache.get(key)
        if allowed is None:
            allowed = has_permission(
                actor,
                "alert_rules.view",
                organization,
                resource=rule.service,
                environment=rule.environment,
                resource_access_policy=resource_access_policy,
            )
            perm_cache[key] = allowed
        return allowed

    visible = [rule for rule in rules if _can_view_rule(rule)]

    if not visible:
        _assert_any_scope_permission(
            actor=actor,
            organization=organization,
            permission_code="alert_rules.view",
            filter_service=filter_service,
            filter_env=filter_env,
            resource_access_policy=resource_access_policy,
        )

    return visible


def assert_can_manage_alert_rule(
    *,
    organization: Organization,
    actor: User,
    service_id: uuid.UUID,
    environment_id: uuid.UUID | None = None,
    correlation_id: str = "",
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> tuple[Service, Environment | None]:
    """Enforce tenant resolution and alert_rules.manage prior to full payload validation."""
    service, environment = _resolve_rule_target_scope(
        organization=organization,
        service_id=service_id,
        environment_id=environment_id,
    )
    try:
        require_permission(
            actor,
            "alert_rules.manage",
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
            action="alert_rule.manage_denied",
            target_type="environment" if environment else "service",
            target_id=environment.id if environment else service.id,
            correlation_id=correlation_id,
            exc=exc,
            extra_metadata={"service_id": str(service.id)},
        )
        raise
    return service, environment


def assert_can_modify_alert_rule(
    *,
    organization: Organization,
    actor: User,
    rule_id: uuid.UUID,
    correlation_id: str = "",
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> AlertRule:
    """Enforce tenant resolution and alert_rules.manage before PATCH payload validation."""
    rule = (
        AlertRule.objects.select_related("service", "environment")
        .filter(organization=organization, pk=rule_id)
        .first()
    )
    if rule is None:
        raise Http404("Alert rule not found.")
    try:
        require_permission(
            actor,
            "alert_rules.manage",
            organization,
            resource=rule.service,
            environment=rule.environment,
            require_operational=True,
            resource_access_policy=resource_access_policy,
        )
    except PermissionDenied as exc:
        _record_denied_if_active_member(
            organization=organization,
            actor=actor,
            action="alert_rule.update_denied",
            target_type="alert_rule",
            target_id=rule.id,
            correlation_id=correlation_id,
            exc=exc,
        )
        raise
    return rule


def create_alert_rule(
    *,
    organization: Organization,
    actor: User,
    service_id: uuid.UUID,
    environment_id: uuid.UUID | None = None,
    monitoring_module: str = CanonicalModule.SOFTWARE,
    name: str,
    description: str = "",
    rule_type: str,
    condition_config: dict[str, Any],
    severity: str = LogEvent.Severity.ERROR,
    is_enabled: bool = True,
    evaluation_window_seconds: int = 300,
    cooldown_seconds: int = 300,
    reopen_on_recurrence: bool = False,
    correlation_id: str = "",
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> AlertRule:
    """Create a validated, resource-authorized AlertRule after checking module activation."""
    try:
        with transaction.atomic():
            Organization.objects.select_for_update().get(pk=organization.pk)
            service = (
                Service.objects.select_for_update()
                .filter(organization=organization, pk=service_id)
                .first()
            )
            if service is None:
                raise Http404("Service not found.")

            environment: Environment | None = None
            if environment_id is not None:
                environment = (
                    Environment.objects.select_for_update()
                    .select_related("service")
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

            actor_membership = require_permission(
                actor,
                "alert_rules.manage",
                organization,
                resource=service,
                environment=environment,
                require_operational=True,
                resource_access_policy=resource_access_policy,
            )

            if service.is_archived:
                raise ValidationError(
                    {"service_id": ["Cannot create alert rules for an archived service."]},
                    code="service_archived",
                )
            if environment is not None and environment.is_archived:
                raise ValidationError(
                    {"environment_id": ["Cannot create alert rules for an archived environment."]},
                    code="environment_archived",
                )

            try:
                normalized_module = normalize_canonical_module_code(monitoring_module)
            except DjangoValidationError as exc:
                _raise_drf_validation(exc)
                raise

            require_effective_service_module(
                service=service,
                module_code=normalized_module,
            )

            rule = AlertRule(
                organization=organization,
                service=service,
                environment=environment,
                monitoring_module=normalized_module,
                name=name,
                description=description,
                rule_type=(rule_type or "").strip().lower(),
                condition_config=condition_config,
                severity=(severity or "").strip().lower(),
                is_enabled=is_enabled,
                evaluation_window_seconds=evaluation_window_seconds,
                cooldown_seconds=cooldown_seconds,
                reopen_on_recurrence=reopen_on_recurrence,
                created_by=actor,
                created_by_membership=actor_membership,
                updated_by=actor,
                updated_by_membership=actor_membership,
            )
            try:
                rule.full_clean()
            except DjangoValidationError as exc:
                _raise_drf_validation(exc)

            try:
                with transaction.atomic():
                    rule.save()
            except IntegrityError as exc:
                raise ValidationError(
                    {"name": ["An active alert rule with this name already exists on this service."]}
                ) from exc

            record_authorization_audit(
                organization=organization,
                actor=actor,
                action="alert_rule.created",
                target_type="alert_rule",
                target_id=rule.id,
                correlation_id=correlation_id,
                metadata={
                    "service_id": str(service.id),
                    "environment_id": str(environment.id) if environment else None,
                    "monitoring_module": rule.monitoring_module,
                    "rule_type": rule.rule_type,
                    "severity": rule.severity,
                    "is_enabled": rule.is_enabled,
                },
            )
            return rule
    except PermissionDenied as exc:
        _record_denied_if_active_member(
            organization=organization,
            actor=actor,
            action="alert_rule.create_denied",
            target_type="environment" if environment_id else "service",
            target_id=environment_id or service_id,
            correlation_id=correlation_id,
            exc=exc,
            extra_metadata={"service_id": str(service_id)},
        )
        raise


def get_alert_rule(
    *,
    organization: Organization,
    actor: User,
    rule_id: uuid.UUID,
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> AlertRule:
    """Retrieve a single AlertRule scoped to organization after authorization check."""
    rule = (
        AlertRule.objects.select_related("service", "environment")
        .filter(organization=organization, pk=rule_id)
        .first()
    )
    if rule is None:
        raise Http404("Alert rule not found.")

    require_permission(
        actor,
        "alert_rules.view",
        organization,
        resource=rule.service,
        environment=rule.environment,
        resource_access_policy=resource_access_policy,
    )
    return rule


def update_alert_rule(
    *,
    organization: Organization,
    actor: User,
    rule_id: uuid.UUID,
    data: dict[str, Any],
    correlation_id: str = "",
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> AlertRule:
    """Update a non-archived AlertRule with strict RBAC and schema validation."""
    try:
        with transaction.atomic():
            Organization.objects.select_for_update().get(pk=organization.pk)
            rule = (
                AlertRule.objects.select_for_update(of=("self",))
                .select_related("service", "environment")
                .filter(organization=organization, pk=rule_id)
                .first()
            )
            if rule is None:
                raise Http404("Alert rule not found.")

            Service.objects.select_for_update().get(pk=rule.service_id)

            actor_membership = require_permission(
                actor,
                "alert_rules.manage",
                organization,
                resource=rule.service,
                environment=rule.environment,
                require_operational=True,
                resource_access_policy=resource_access_policy,
            )

            if rule.is_archived:
                raise ValidationError(
                    {"is_archived": ["Archived alert rules cannot be modified."]}
                )
            if rule.service.is_archived:
                raise ValidationError(
                    {"service": ["Alert rules on an archived service cannot be modified."]},
                    code="service_archived",
                )

            if "environment_id" in data:
                new_env_id = data["environment_id"]
                if new_env_id is None:
                    require_permission(
                        actor,
                        "alert_rules.manage",
                        organization,
                        resource=rule.service,
                        environment=None,
                        require_operational=True,
                        resource_access_policy=resource_access_policy,
                    )
                    rule.environment = None
                else:
                    new_env = (
                        Environment.objects.select_for_update()
                        .select_related("service")
                        .filter(pk=new_env_id, service__organization=organization)
                        .first()
                    )
                    if new_env is None:
                        raise Http404("Environment not found.")
                    if new_env.service_id != rule.service_id:
                        raise ValidationError(
                            {"environment_id": ["Environment does not belong to the rule's service."]},
                            code="environment_service_mismatch",
                        )
                    if new_env.is_archived:
                        raise ValidationError(
                            {"environment_id": ["Cannot assign alert rule to an archived environment."]},
                            code="environment_archived",
                        )
                    require_permission(
                        actor,
                        "alert_rules.manage",
                        organization,
                        resource=rule.service,
                        environment=new_env,
                        require_operational=True,
                        resource_access_policy=resource_access_policy,
                    )
                    rule.environment = new_env

            if rule.environment is not None and rule.environment.is_archived:
                raise ValidationError(
                    {"environment": ["Alert rules on an archived environment cannot be modified."]},
                    code="environment_archived",
                )

            for field in (
                "name",
                "description",
                "monitoring_module",
                "rule_type",
                "condition_config",
                "severity",
                "is_enabled",
                "evaluation_window_seconds",
                "cooldown_seconds",
                "reopen_on_recurrence",
            ):
                if field in data:
                    setattr(rule, field, data[field])

            if rule.is_enabled:
                try:
                    normalized_mod = normalize_canonical_module_code(rule.monitoring_module)
                except DjangoValidationError as exc:
                    _raise_drf_validation(exc)
                    raise
                require_effective_service_module(
                    service=rule.service,
                    module_code=normalized_mod,
                )

            rule.updated_by = actor
            rule.updated_by_membership = actor_membership

            try:
                rule.full_clean()
            except DjangoValidationError as exc:
                _raise_drf_validation(exc)

            try:
                with transaction.atomic():
                    rule.save()
            except IntegrityError as exc:
                raise ValidationError(
                    {"name": ["An active alert rule with this name already exists on this service."]}
                ) from exc

            record_authorization_audit(
                organization=organization,
                actor=actor,
                action="alert_rule.updated",
                target_type="alert_rule",
                target_id=rule.id,
                correlation_id=correlation_id,
                metadata={
                    "service_id": str(rule.service_id),
                    "environment_id": str(rule.environment_id) if rule.environment_id else None,
                    "monitoring_module": rule.monitoring_module,
                    "rule_type": rule.rule_type,
                    "is_enabled": rule.is_enabled,
                },
            )
            return rule
    except PermissionDenied as exc:
        _record_denied_if_active_member(
            organization=organization,
            actor=actor,
            action="alert_rule.update_denied",
            target_type="alert_rule",
            target_id=rule_id,
            correlation_id=correlation_id,
            exc=exc,
        )
        raise


def set_alert_rule_enabled(
    *,
    organization: Organization,
    actor: User,
    rule_id: uuid.UUID,
    enabled: bool,
    correlation_id: str = "",
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> AlertRule:
    """Enable or disable an AlertRule after resource and module gate validation."""
    try:
        with transaction.atomic():
            Organization.objects.select_for_update().get(pk=organization.pk)
            rule = (
                AlertRule.objects.select_for_update(of=("self",))
                .select_related("service", "environment")
                .filter(organization=organization, pk=rule_id)
                .first()
            )
            if rule is None:
                raise Http404("Alert rule not found.")

            actor_membership = require_permission(
                actor,
                "alert_rules.manage",
                organization,
                resource=rule.service,
                environment=rule.environment,
                require_operational=True,
                resource_access_policy=resource_access_policy,
            )

            if rule.is_archived:
                raise ValidationError(
                    {"is_archived": ["Archived alert rules cannot be enabled or disabled."]}
                )
            if enabled:
                if rule.service.is_archived:
                    raise ValidationError(
                        {"service": ["Cannot enable alert rule on an archived service."]},
                        code="service_archived",
                    )
                if rule.environment is not None and rule.environment.is_archived:
                    raise ValidationError(
                        {"environment": ["Cannot enable alert rule on an archived environment."]},
                        code="environment_archived",
                    )
                require_effective_service_module(
                    service=rule.service,
                    module_code=rule.monitoring_module,
                )

            rule.is_enabled = enabled
            rule.updated_by = actor
            rule.updated_by_membership = actor_membership
            try:
                rule.full_clean()
            except DjangoValidationError as exc:
                _raise_drf_validation(exc)
            rule.save(
                update_fields=[
                    "is_enabled",
                    "updated_by",
                    "updated_by_membership",
                    "updated_at",
                ]
            )

            record_authorization_audit(
                organization=organization,
                actor=actor,
                action="alert_rule.enabled" if enabled else "alert_rule.disabled",
                target_type="alert_rule",
                target_id=rule.id,
                correlation_id=correlation_id,
                metadata={
                    "service_id": str(rule.service_id),
                    "environment_id": str(rule.environment_id) if rule.environment_id else None,
                    "monitoring_module": rule.monitoring_module,
                },
            )
            return rule
    except PermissionDenied as exc:
        _record_denied_if_active_member(
            organization=organization,
            actor=actor,
            action="alert_rule.toggle_denied",
            target_type="alert_rule",
            target_id=rule_id,
            correlation_id=correlation_id,
            exc=exc,
            extra_metadata={"requested_enabled": enabled},
        )
        raise


def archive_alert_rule(
    *,
    organization: Organization,
    actor: User,
    rule_id: uuid.UUID,
    correlation_id: str = "",
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> AlertRule:
    """Archive an AlertRule while preserving rule definition and historical Alerts."""
    try:
        with transaction.atomic():
            Organization.objects.select_for_update().get(pk=organization.pk)
            rule = (
                AlertRule.objects.select_for_update(of=("self",))
                .select_related("service", "environment")
                .filter(organization=organization, pk=rule_id)
                .first()
            )
            if rule is None:
                raise Http404("Alert rule not found.")

            actor_membership = require_permission(
                actor,
                "alert_rules.manage",
                organization,
                resource=rule.service,
                environment=rule.environment,
                require_operational=True,
                resource_access_policy=resource_access_policy,
            )

            if rule.is_archived:
                raise ValidationError({"is_archived": ["Alert rule is already archived."]})

            now = timezone.now()
            rule.is_archived = True
            rule.is_enabled = False
            rule.archived_at = now
            rule.archived_by = actor
            rule.archived_by_membership = actor_membership
            rule.updated_by = actor
            rule.updated_by_membership = actor_membership
            try:
                rule.full_clean()
            except DjangoValidationError as exc:
                _raise_drf_validation(exc)
            rule.save(
                update_fields=[
                    "is_archived",
                    "is_enabled",
                    "archived_at",
                    "archived_by",
                    "archived_by_membership",
                    "updated_by",
                    "updated_by_membership",
                    "updated_at",
                ]
            )

            record_authorization_audit(
                organization=organization,
                actor=actor,
                action="alert_rule.archived",
                target_type="alert_rule",
                target_id=rule.id,
                correlation_id=correlation_id,
                metadata={
                    "service_id": str(rule.service_id),
                    "environment_id": str(rule.environment_id) if rule.environment_id else None,
                },
            )
            return rule
    except PermissionDenied as exc:
        _record_denied_if_active_member(
            organization=organization,
            actor=actor,
            action="alert_rule.archive_denied",
            target_type="alert_rule",
            target_id=rule_id,
            correlation_id=correlation_id,
            exc=exc,
        )
        raise


# ---------------------------------------------------------------------------
# Rule Evaluation, Correlation & Alert Emission Engine
# ---------------------------------------------------------------------------


def _attribute_scalar_equals(actual: Any, expected: Any) -> bool:
    """Strict scalar comparison preventing Python bool/int conflation (True == 1)."""
    if isinstance(expected, bool) or isinstance(actual, bool):
        return type(actual) is type(expected) and actual == expected
    if isinstance(expected, int | float) and isinstance(actual, int | float):
        return float(actual) == float(expected)
    return actual == expected


def _event_matches_filters(*, config: dict[str, Any], log_event: LogEvent) -> bool:
    """Return True if log_event satisfies optional event_type, source, severity_in, attribute_match."""
    expected_type = config.get("event_type")
    if expected_type is not None and log_event.event_type != expected_type:
        return False

    expected_source = config.get("source")
    if expected_source is not None and log_event.source != expected_source:
        return False

    severity_in = config.get("severity_in")
    if severity_in is not None and log_event.severity not in severity_in:
        return False

    attr_match = config.get("attribute_match")
    if attr_match:
        attrs = log_event.attributes if isinstance(log_event.attributes, dict) else {}
        for key, expected_val in attr_match.items():
            if key not in attrs or not _attribute_scalar_equals(attrs.get(key), expected_val):
                return False

    return True


def _evaluate_rule_condition(
    *,
    rule: AlertRule,
    log_event: LogEvent,
) -> tuple[bool, dict[str, Any]]:
    """Deterministically evaluate a single AlertRule against log_event and its window."""
    config = rule.condition_config or {}
    anchor = log_event.occurred_at

    if rule.rule_type == AlertRule.RuleType.EVENT_MATCH:
        matched = _event_matches_filters(config=config, log_event=log_event)
        return matched, {"rule_type": rule.rule_type, "matched": matched}

    window_start = anchor - timedelta(seconds=rule.evaluation_window_seconds)
    base_qs = LogEvent.objects.filter(
        organization_id=rule.organization_id,
        service_id=rule.service_id,
        environment_id=log_event.environment_id,
        occurred_at__gte=window_start,
        occurred_at__lte=anchor,
    ).filter(
        Q(monitoring_module=rule.monitoring_module)
        | Q(raw_record__monitoring_module=rule.monitoring_module)
        | Q(raw_record__credential__monitoring_module=rule.monitoring_module)
    )

    if rule.rule_type == AlertRule.RuleType.EVENT_THRESHOLD:
        if not _event_matches_filters(config=config, log_event=log_event):
            return False, {
                "rule_type": rule.rule_type,
                "trigger_event_matched": False,
                "threshold_count": config["threshold_count"],
                "window_seconds": rule.evaluation_window_seconds,
            }
        qs = base_qs
        if config.get("event_type") is not None:
            qs = qs.filter(event_type=config["event_type"])
        if config.get("source") is not None:
            qs = qs.filter(source=config["source"])
        if config.get("severity_in") is not None:
            qs = qs.filter(severity__in=config["severity_in"])

        attr_match = config.get("attribute_match")
        if attr_match:
            matched_count = 0
            for event_attrs in qs.values_list("attributes", flat=True):
                attrs_dict = event_attrs if isinstance(event_attrs, dict) else {}
                if all(
                    k in attrs_dict and _attribute_scalar_equals(attrs_dict.get(k), v)
                    for k, v in attr_match.items()
                ):
                    matched_count += 1
        else:
            matched_count = qs.count()

        threshold = config["threshold_count"]
        matched = matched_count >= threshold
        return matched, {
            "rule_type": rule.rule_type,
            "matched_count": matched_count,
            "threshold_count": threshold,
            "window_seconds": rule.evaluation_window_seconds,
        }

    if rule.rule_type == AlertRule.RuleType.ERROR_RATE:
        if config.get("event_type") is not None and log_event.event_type != config["event_type"]:
            return False, {
                "rule_type": rule.rule_type,
                "trigger_event_in_scope": False,
            }
        if config.get("source") is not None and log_event.source != config["source"]:
            return False, {
                "rule_type": rule.rule_type,
                "trigger_event_in_scope": False,
            }

        qs = base_qs
        if config.get("event_type") is not None:
            qs = qs.filter(event_type=config["event_type"])
        if config.get("source") is not None:
            qs = qs.filter(source=config["source"])

        numerator_severities = config.get("numerator_severities") or [
            LogEvent.Severity.ERROR,
            LogEvent.Severity.CRITICAL,
        ]
        total_count = qs.count()
        error_count = qs.filter(severity__in=numerator_severities).count()
        min_events = config["min_events"]
        threshold_percent = float(config["threshold_percent"])
        error_rate_percent = (error_count / total_count) * 100.0 if total_count > 0 else 0.0
        matched = total_count >= min_events and error_rate_percent >= threshold_percent
        return matched, {
            "rule_type": rule.rule_type,
            "total_count": total_count,
            "error_count": error_count,
            "min_events": min_events,
            "error_rate_percent": round(error_rate_percent, 4),
            "threshold_percent": threshold_percent,
            "window_seconds": rule.evaluation_window_seconds,
        }

    return False, {"rule_type": rule.rule_type, "unsupported": True}


def compute_alert_fingerprint(*, rule: AlertRule, log_event: LogEvent) -> str:
    """Compute deterministic correlation fingerprint pinned to rule, service, and environment."""
    config = rule.condition_config or {}
    basis: dict[str, Any] = {
        "v": 1,
        "org": str(rule.organization_id),
        "svc": str(rule.service_id),
        "env": str(log_event.environment_id),
        "rule": str(rule.id),
        "module": rule.monitoring_module,
        "rule_type": rule.rule_type,
        "event_type": config.get("event_type") or "",
        "source": config.get("source") or "",
        "attribute_match": config.get("attribute_match") or {},
    }
    canonical = json.dumps(basis, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _build_alert_title_and_description(*, rule: AlertRule, log_event: LogEvent) -> tuple[str, str]:
    """Generate clean, non-secret alert title and description."""
    env_label = log_event.environment.slug
    title = f"[{rule.service.slug}/{env_label}] {rule.name}"[:200]
    description = (
        rule.description.strip()
        if rule.description and rule.description.strip()
        else f"Triggered by {rule.rule_type} rule '{rule.name}' on {rule.service.slug}/{env_label}."
    )
    return title, description


def _record_evaluation_idempotent(
    *,
    organization: Organization,
    rule: AlertRule,
    log_event: LogEvent | None = None,
    metric_point: MetricPoint | None = None,
    alert: Alert | None,
    matched: bool,
    outcome: str,
    metric_snapshot: dict[str, Any],
) -> AlertRuleEvaluation | None:
    """Persist AlertRuleEvaluation safely inside a savepoint so duplicate events remain idempotent."""
    try:
        with transaction.atomic():
            evaluation = AlertRuleEvaluation(
                organization=organization,
                rule=rule,
                log_event=log_event,
                metric_point=metric_point,
                alert=alert,
                matched=matched,
                outcome=outcome,
                metric_snapshot=metric_snapshot,
            )
            evaluation.full_clean()
            evaluation.save()
            return evaluation
    except IntegrityError:
        return None


def _increment_existing_active_alert(
    *,
    active_alert: Alert,
    rule: AlertRule,
    log_event: LogEvent,
    now: Any,
) -> tuple[Alert, str, bool]:
    """Atomically increment occurrence_count on an active Alert respecting cooldown."""
    in_cooldown = bool(
        rule.cooldown_seconds > 0
        and active_alert.last_notified_at is not None
        and (now - active_alert.last_notified_at) < timedelta(seconds=rule.cooldown_seconds)
    )
    new_last_detected = max(active_alert.last_detected_at, log_event.occurred_at)
    effective_severity = _max_severity(active_alert.severity, rule.severity, log_event.severity)
    update_kwargs: dict[str, Any] = {
        "occurrence_count": F("occurrence_count") + 1,
        "last_detected_at": new_last_detected,
        "updated_at": now,
    }
    if effective_severity != active_alert.severity:
        update_kwargs["severity"] = effective_severity
    if log_event.occurred_at >= active_alert.last_detected_at:
        update_kwargs["last_log_event"] = log_event
    if not in_cooldown:
        update_kwargs["last_notified_at"] = now

    Alert.objects.filter(pk=active_alert.pk).update(**update_kwargs)
    active_alert.refresh_from_db()
    outcome = (
        AlertRuleEvaluation.Outcome.COOLDOWN_SUPPRESSED
        if in_cooldown
        else AlertRuleEvaluation.Outcome.UPDATED_ALERT
    )
    return active_alert, outcome, in_cooldown


def evaluate_alerts_for_log_event(log_event: LogEvent) -> list[AlertRuleEvaluation]:
    """Evaluate all applicable active AlertRules for a persisted LogEvent."""
    log_event = (
        LogEvent.objects.select_related(
            "organization",
            "service",
            "environment",
            "raw_record__credential",
            "raw_record__integration_credential",
        )
        .get(pk=log_event.pk)
    )
    organization = log_event.organization
    service = log_event.service
    environment = log_event.environment
    monitoring_module = (
        log_event.monitoring_module
        or log_event.raw_record.monitoring_module
        or (
            log_event.raw_record.credential.monitoring_module
            if log_event.raw_record.credential_id
            else CanonicalModule.SOFTWARE
        )
    )

    if not organization.is_operational or service.is_archived or environment.is_archived:
        return []
    if not default_module_active_checker(organization, monitoring_module):
        return []
    if not default_service_module_active_checker(service, monitoring_module):
        return []

    candidate_rules = list(
        AlertRule.objects.filter(
            organization=organization,
            service=service,
            monitoring_module=monitoring_module,
            rule_type__in=[
                AlertRule.RuleType.EVENT_MATCH,
                AlertRule.RuleType.EVENT_THRESHOLD,
                AlertRule.RuleType.ERROR_RATE,
            ],
            is_enabled=True,
            is_archived=False,
        )
        .filter(Q(environment__isnull=True) | Q(environment=environment))
        .order_by("created_at")
    )
    if not candidate_rules:
        return []

    evaluations: list[AlertRuleEvaluation] = []
    for candidate in candidate_rules:
        with transaction.atomic():
            # Canonical lock order: Organization -> Service -> Environment -> AlertRule -> Alert
            # Use FOR NO KEY UPDATE so parent FK FOR KEY SHARE checks from concurrent inserts do not deadlock.
            locked_org = Organization.objects.select_for_update(no_key=True).get(pk=organization.pk)
            locked_svc = Service.objects.select_for_update(no_key=True).get(pk=service.pk)
            locked_env = Environment.objects.select_for_update(no_key=True).get(pk=environment.pk)
            rule = (
                AlertRule.objects.select_for_update(of=("self",), no_key=True)
                .filter(pk=candidate.pk)
                .first()
            )
            if rule is None:
                continue
            if (
                not locked_org.is_operational
                or locked_svc.is_archived
                or locked_env.is_archived
                or not rule.is_enabled
                or rule.is_archived
            ):
                continue
            if not default_module_active_checker(locked_org, rule.monitoring_module):
                continue
            if not default_service_module_active_checker(locked_svc, rule.monitoring_module):
                continue
            if rule.environment_id is not None and rule.environment_id != locked_env.id:
                continue

            if AlertRuleEvaluation.objects.filter(rule=rule, log_event=log_event).exists():
                continue

            matched, metrics = _evaluate_rule_condition(rule=rule, log_event=log_event)
            if not matched:
                ev = _record_evaluation_idempotent(
                    organization=locked_org,
                    rule=rule,
                    log_event=log_event,
                    alert=None,
                    matched=False,
                    outcome=AlertRuleEvaluation.Outcome.NOT_MATCHED,
                    metric_snapshot=metrics,
                )
                if ev is not None:
                    evaluations.append(ev)
                continue

            now = timezone.now()
            fingerprint = compute_alert_fingerprint(rule=rule, log_event=log_event)
            active_alert = (
                Alert.objects.select_for_update(of=("self",), no_key=True)
                .filter(
                    organization=locked_org,
                    service=locked_svc,
                    fingerprint=fingerprint,
                    status__in=Alert.ACTIVE_STATUSES,
                )
                .first()
            )

            if active_alert is not None:
                updated_alert, outcome, in_cooldown = _increment_existing_active_alert(
                    active_alert=active_alert,
                    rule=rule,
                    log_event=log_event,
                    now=now,
                )
                ev = _record_evaluation_idempotent(
                    organization=locked_org,
                    rule=rule,
                    log_event=log_event,
                    alert=updated_alert,
                    matched=True,
                    outcome=outcome,
                    metric_snapshot=metrics,
                )
                if ev is not None:
                    evaluations.append(ev)
                    correlate_alert_to_incident(
                        alert=updated_alert,
                        rule=rule,
                        triggered_at=log_event.occurred_at,
                        in_cooldown=in_cooldown,
                    )
                    record_authorization_audit(
                        organization=locked_org,
                        actor=None,
                        action="alert.cooldown_suppressed" if in_cooldown else "alert.occurrence_updated",
                        target_type="alert",
                        target_id=updated_alert.id,
                        metadata={
                            "rule_id": str(rule.id),
                            "service_id": str(locked_svc.id),
                            "environment_id": str(locked_env.id),
                            "occurrence_count": updated_alert.occurrence_count,
                            "log_event_id": str(log_event.id),
                        },
                    )
                continue

            resolved_alert = (
                Alert.objects.select_for_update(of=("self",), no_key=True)
                .filter(
                    organization=locked_org,
                    service=locked_svc,
                    fingerprint=fingerprint,
                    status=Alert.Status.RESOLVED,
                )
                .order_by("-resolved_at", "-created_at")
                .first()
            )

            if resolved_alert is not None and rule.reopen_on_recurrence:
                new_last_detected = max(resolved_alert.last_detected_at, log_event.occurred_at)
                reopened_severity = _max_severity(
                    resolved_alert.severity,
                    rule.severity,
                    log_event.severity,
                )
                Alert.objects.filter(pk=resolved_alert.pk).update(
                    status=Alert.Status.REOPENED,
                    severity=reopened_severity,
                    reopened_at=now,
                    reopened_by=None,
                    reopened_by_membership=None,
                    occurrence_count=F("occurrence_count") + 1,
                    last_detected_at=new_last_detected,
                    last_notified_at=now,
                    last_log_event=log_event,
                    updated_at=now,
                )
                resolved_alert.refresh_from_db()
                ev = _record_evaluation_idempotent(
                    organization=locked_org,
                    rule=rule,
                    log_event=log_event,
                    alert=resolved_alert,
                    matched=True,
                    outcome=AlertRuleEvaluation.Outcome.REOPENED_ALERT,
                    metric_snapshot=metrics,
                )
                if ev is not None:
                    evaluations.append(ev)
                    correlate_alert_to_incident(
                        alert=resolved_alert,
                        rule=rule,
                        triggered_at=log_event.occurred_at,
                        in_cooldown=False,
                    )
                    record_authorization_audit(
                        organization=locked_org,
                        actor=None,
                        action="alert.reopened",
                        target_type="alert",
                        target_id=resolved_alert.id,
                        metadata={
                            "rule_id": str(rule.id),
                            "service_id": str(locked_svc.id),
                            "environment_id": str(locked_env.id),
                            "policy": "reopen_on_recurrence",
                            "occurrence_count": resolved_alert.occurrence_count,
                            "log_event_id": str(log_event.id),
                        },
                    )
                continue

            if resolved_alert is not None and not rule.reopen_on_recurrence:
                cooldown_ref = (
                    resolved_alert.last_notified_at
                    or resolved_alert.resolved_at
                    or resolved_alert.created_at
                )
                if (
                    rule.cooldown_seconds > 0
                    and (now - cooldown_ref) < timedelta(seconds=rule.cooldown_seconds)
                ):
                    ev = _record_evaluation_idempotent(
                        organization=locked_org,
                        rule=rule,
                        log_event=log_event,
                        alert=resolved_alert,
                        matched=True,
                        outcome=AlertRuleEvaluation.Outcome.RESOLVED_RETAINED,
                        metric_snapshot=metrics,
                    )
                    if ev is not None:
                        evaluations.append(ev)
                        record_authorization_audit(
                            organization=locked_org,
                            actor=None,
                            action="alert.cooldown_suppressed",
                            target_type="alert",
                            target_id=resolved_alert.id,
                            metadata={
                                "rule_id": str(rule.id),
                                "service_id": str(locked_svc.id),
                                "environment_id": str(locked_env.id),
                                "retained_status": Alert.Status.RESOLVED,
                                "log_event_id": str(log_event.id),
                            },
                        )
                    continue

            title, description = _build_alert_title_and_description(
                rule=rule,
                log_event=log_event,
            )
            new_alert = Alert(
                organization=locked_org,
                service=locked_svc,
                environment=locked_env,
                rule=rule,
                monitoring_module=rule.monitoring_module,
                title=title,
                description=description,
                severity=_max_severity(rule.severity, log_event.severity),
                status=Alert.Status.OPEN,
                first_detected_at=log_event.occurred_at,
                last_detected_at=log_event.occurred_at,
                last_notified_at=now,
                occurrence_count=1,
                fingerprint=fingerprint,
                last_log_event=log_event,
            )
            try:
                new_alert.full_clean()
                with transaction.atomic():
                    new_alert.save()
                created_new = True
            except IntegrityError:
                created_new = False
                new_alert = Alert.objects.select_for_update(of=("self",), no_key=True).get(
                    organization=locked_org,
                    service=locked_svc,
                    fingerprint=fingerprint,
                    status__in=Alert.ACTIVE_STATUSES,
                )

            if created_new:
                ev = _record_evaluation_idempotent(
                    organization=locked_org,
                    rule=rule,
                    log_event=log_event,
                    alert=new_alert,
                    matched=True,
                    outcome=AlertRuleEvaluation.Outcome.CREATED_ALERT,
                    metric_snapshot=metrics,
                )
                if ev is not None:
                    evaluations.append(ev)
                    correlate_alert_to_incident(
                        alert=new_alert,
                        rule=rule,
                        triggered_at=log_event.occurred_at,
                        in_cooldown=False,
                    )
                    record_authorization_audit(
                        organization=locked_org,
                        actor=None,
                        action="alert.created",
                        target_type="alert",
                        target_id=new_alert.id,
                        metadata={
                            "rule_id": str(rule.id),
                            "service_id": str(locked_svc.id),
                            "environment_id": str(locked_env.id),
                            "severity": new_alert.severity,
                            "fingerprint": new_alert.fingerprint,
                            "log_event_id": str(log_event.id),
                        },
                    )
            else:
                updated_alert, outcome, in_cooldown = _increment_existing_active_alert(
                    active_alert=new_alert,
                    rule=rule,
                    log_event=log_event,
                    now=now,
                )
                ev = _record_evaluation_idempotent(
                    organization=locked_org,
                    rule=rule,
                    log_event=log_event,
                    alert=updated_alert,
                    matched=True,
                    outcome=outcome,
                    metric_snapshot=metrics,
                )
                if ev is not None:
                    evaluations.append(ev)
                    correlate_alert_to_incident(
                        alert=updated_alert,
                        rule=rule,
                        triggered_at=log_event.occurred_at,
                        in_cooldown=in_cooldown,
                    )
                    record_authorization_audit(
                        organization=locked_org,
                        actor=None,
                        action="alert.cooldown_suppressed" if in_cooldown else "alert.occurrence_updated",
                        target_type="alert",
                        target_id=updated_alert.id,
                        metadata={
                            "rule_id": str(rule.id),
                            "service_id": str(locked_svc.id),
                            "environment_id": str(locked_env.id),
                            "occurrence_count": updated_alert.occurrence_count,
                            "log_event_id": str(log_event.id),
                        },
                    )

    return evaluations


def compute_metric_alert_fingerprint(*, rule: AlertRule, series: MetricSeries) -> str:
    """Compute deterministic correlation fingerprint for a metric threshold rule."""
    config = rule.condition_config or {}
    basis: dict[str, Any] = {
        "v": 1,
        "org": str(rule.organization_id),
        "svc": str(rule.service_id),
        "env": str(series.environment_id),
        "rule": str(rule.id),
        "module": rule.monitoring_module,
        "rule_type": rule.rule_type,
        "metric_name": config.get("metric_name") or "",
        "metric_type": config.get("metric_type") or "",
        "operator": config.get("operator") or "",
        "attribute_match": config.get("attribute_match") or {},
    }
    canonical = json.dumps(basis, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _series_matches_rule_filters(*, config: dict[str, Any], series: MetricSeries) -> bool:
    if series.name != config.get("metric_name"):
        return False
    if series.metric_type != config.get("metric_type"):
        return False
    attr_match = config.get("attribute_match")
    if attr_match:
        attrs = series.attributes if isinstance(series.attributes, dict) else {}
        res_attrs = series.resource_attributes if isinstance(series.resource_attributes, dict) else {}
        for key, expected_val in attr_match.items():
            if key in attrs:
                actual_val = attrs.get(key)
            elif key in res_attrs:
                actual_val = res_attrs.get(key)
            else:
                return False
            if not _attribute_scalar_equals(actual_val, expected_val):
                return False
    return True


def _compare_gauge_value(value: float, operator: str, threshold: float) -> bool:
    if operator == "gt":
        return value > threshold
    if operator == "gte":
        return value >= threshold
    if operator == "lt":
        return value < threshold
    if operator == "lte":
        return value <= threshold
    return False


def _evaluate_metric_rule_condition(
    *,
    rule: AlertRule,
    series: MetricSeries,
    latest_point: MetricPoint,
) -> tuple[bool, dict[str, Any]]:
    config = rule.condition_config or {}
    if not _series_matches_rule_filters(config=config, series=series):
        return False, {"rule_type": rule.rule_type, "series_matched": False}

    anchor = latest_point.timestamp
    window_start = anchor - timedelta(seconds=rule.evaluation_window_seconds)
    operator = str(config.get("operator") or "")
    threshold = float(config["threshold"])
    min_samples = int(config.get("min_samples", 1))

    window_values = list(
        MetricPoint.objects.filter(
            series=series,
            timestamp__gte=window_start,
            timestamp__lte=anchor,
        )
        .order_by("timestamp", "created_at", "id")
        .values_list("value", flat=True)
    )

    if series.metric_type == MetricSeries.MetricType.GAUGE:
        sample_count = len(window_values)
        if sample_count < min_samples:
            return False, {
                "rule_type": rule.rule_type,
                "metric_name": series.name,
                "metric_type": series.metric_type,
                "operator": operator,
                "threshold": threshold,
                "min_samples": min_samples,
                "sample_count": sample_count,
                "latest_value": latest_point.value,
            }
        recent_slice = window_values[-min_samples:]
        matched = all(_compare_gauge_value(float(v), operator, threshold) for v in recent_slice)
        return matched, {
            "rule_type": rule.rule_type,
            "metric_name": series.name,
            "metric_type": series.metric_type,
            "operator": operator,
            "threshold": threshold,
            "min_samples": min_samples,
            "sample_count": sample_count,
            "latest_value": latest_point.value,
        }

    # Sum / Counter evaluation
    sample_count = len(window_values)
    if sample_count < min_samples:
        return False, {
            "rule_type": rule.rule_type,
            "metric_name": series.name,
            "metric_type": series.metric_type,
            "operator": operator,
            "threshold": threshold,
            "min_samples": min_samples,
            "sample_count": sample_count,
            "increase": 0.0,
        }

    if series.temporality == MetricSeries.Temporality.DELTA:
        increase = float(sum(float(v) for v in window_values))
    else:
        prior = (
            MetricPoint.objects.filter(series=series, timestamp__lt=window_start)
            .order_by("-timestamp", "-created_at", "-id")
            .values_list("value", flat=True)
            .first()
        )
        increase = 0.0
        if prior is not None and window_values:
            prev_val = float(prior)
            for cur_raw in window_values:
                cur_val = float(cur_raw)
                if series.is_monotonic:
                    increase += (cur_val - prev_val) if cur_val >= prev_val else cur_val
                else:
                    increase += cur_val - prev_val
                prev_val = cur_val
        elif len(window_values) >= 2:
            prev_val = float(window_values[0])
            for cur_raw in window_values[1:]:
                cur_val = float(cur_raw)
                if series.is_monotonic:
                    increase += (cur_val - prev_val) if cur_val >= prev_val else cur_val
                else:
                    increase += cur_val - prev_val
                prev_val = cur_val

    matched = (
        increase > threshold
        if operator == "increase_gt"
        else increase >= threshold
        if operator == "increase_gte"
        else False
    )
    return matched, {
        "rule_type": rule.rule_type,
        "metric_name": series.name,
        "metric_type": series.metric_type,
        "temporality": series.temporality,
        "operator": operator,
        "threshold": threshold,
        "min_samples": min_samples,
        "sample_count": sample_count,
        "increase": round(increase, 6),
        "latest_value": latest_point.value,
    }


def _build_metric_alert_title_and_description(
    *,
    rule: AlertRule,
    series: MetricSeries,
    latest_point: MetricPoint,
) -> tuple[str, str]:
    env_label = series.environment.slug
    title = f"[{rule.service.slug}/{env_label}] {rule.name}"[:200]
    description = (
        rule.description.strip()
        if rule.description and rule.description.strip()
        else (
            f"Triggered by metric_threshold rule '{rule.name}' on "
            f"{series.name} (latest value={latest_point.value}) for {rule.service.slug}/{env_label}."
        )
    )
    return title, description


def _increment_existing_active_metric_alert(
    *,
    active_alert: Alert,
    rule: AlertRule,
    latest_point: MetricPoint,
    now: Any,
) -> tuple[Alert, str, bool]:
    in_cooldown = bool(
        rule.cooldown_seconds > 0
        and active_alert.last_notified_at is not None
        and (now - active_alert.last_notified_at) < timedelta(seconds=rule.cooldown_seconds)
    )
    new_last_detected = max(active_alert.last_detected_at, latest_point.timestamp)
    update_kwargs: dict[str, Any] = {
        "occurrence_count": F("occurrence_count") + 1,
        "last_detected_at": new_last_detected,
        "updated_at": now,
    }
    if latest_point.timestamp >= active_alert.last_detected_at:
        update_kwargs["last_metric_point"] = latest_point
    if not in_cooldown:
        update_kwargs["last_notified_at"] = now

    Alert.objects.filter(pk=active_alert.pk).update(**update_kwargs)
    active_alert.refresh_from_db()
    outcome = (
        AlertRuleEvaluation.Outcome.COOLDOWN_SUPPRESSED
        if in_cooldown
        else AlertRuleEvaluation.Outcome.UPDATED_ALERT
    )
    return active_alert, outcome, in_cooldown


def evaluate_alerts_for_metric_series(
    *,
    organization: Organization,
    service: Service,
    environment: Environment,
    series: MetricSeries,
    latest_point: MetricPoint,
) -> list[AlertRuleEvaluation]:
    """Evaluate active METRIC_THRESHOLD AlertRules for a newly persisted MetricPoint."""
    monitoring_module = series.monitoring_module or CanonicalModule.SOFTWARE
    if not organization.is_operational or service.is_archived or environment.is_archived:
        return []
    if not default_module_active_checker(organization, monitoring_module):
        return []
    if not default_service_module_active_checker(service, monitoring_module):
        return []

    candidate_rules = list(
        AlertRule.objects.filter(
            organization=organization,
            service=service,
            monitoring_module=monitoring_module,
            rule_type=AlertRule.RuleType.METRIC_THRESHOLD,
            is_enabled=True,
            is_archived=False,
        )
        .filter(Q(environment__isnull=True) | Q(environment=environment))
        .order_by("created_at")
    )
    if not candidate_rules:
        return []

    evaluations: list[AlertRuleEvaluation] = []
    for candidate in candidate_rules:
        with transaction.atomic():
            # Canonical lock order: Organization -> Service -> Environment -> AlertRule -> Alert
            # Use FOR NO KEY UPDATE so parent FK FOR KEY SHARE checks from concurrent inserts do not deadlock.
            locked_org = Organization.objects.select_for_update(no_key=True).get(pk=organization.pk)
            locked_svc = Service.objects.select_for_update(no_key=True).get(pk=service.pk)
            locked_env = Environment.objects.select_for_update(no_key=True).get(pk=environment.pk)
            rule = AlertRule.objects.select_for_update(of=("self",), no_key=True).filter(pk=candidate.pk).first()
            if rule is None:
                continue
            if (
                not locked_org.is_operational
                or locked_svc.is_archived
                or locked_env.is_archived
                or not rule.is_enabled
                or rule.is_archived
                or rule.rule_type != AlertRule.RuleType.METRIC_THRESHOLD
            ):
                continue
            if not default_module_active_checker(locked_org, rule.monitoring_module):
                continue
            if not default_service_module_active_checker(locked_svc, rule.monitoring_module):
                continue
            if rule.environment_id is not None and rule.environment_id != locked_env.id:
                continue

            if AlertRuleEvaluation.objects.filter(rule=rule, metric_point=latest_point).exists():
                continue

            matched, metrics = _evaluate_metric_rule_condition(
                rule=rule,
                series=series,
                latest_point=latest_point,
            )
            if not matched:
                ev = _record_evaluation_idempotent(
                    organization=locked_org,
                    rule=rule,
                    metric_point=latest_point,
                    alert=None,
                    matched=False,
                    outcome=AlertRuleEvaluation.Outcome.NOT_MATCHED,
                    metric_snapshot=metrics,
                )
                if ev is not None:
                    evaluations.append(ev)
                continue

            now = timezone.now()
            fingerprint = compute_metric_alert_fingerprint(rule=rule, series=series)
            active_alert = (
                Alert.objects.select_for_update(of=("self",), no_key=True)
                .filter(
                    organization=locked_org,
                    service=locked_svc,
                    fingerprint=fingerprint,
                    status__in=Alert.ACTIVE_STATUSES,
                )
                .first()
            )
            if active_alert is not None:
                updated_alert, outcome, in_cooldown = _increment_existing_active_metric_alert(
                    active_alert=active_alert,
                    rule=rule,
                    latest_point=latest_point,
                    now=now,
                )
                ev = _record_evaluation_idempotent(
                    organization=locked_org,
                    rule=rule,
                    metric_point=latest_point,
                    alert=updated_alert,
                    matched=True,
                    outcome=outcome,
                    metric_snapshot=metrics,
                )
                if ev is not None:
                    evaluations.append(ev)
                    correlate_alert_to_incident(
                        alert=updated_alert,
                        rule=rule,
                        triggered_at=latest_point.timestamp,
                        in_cooldown=in_cooldown,
                    )
                    record_authorization_audit(
                        organization=locked_org,
                        actor=None,
                        action="alert.cooldown_suppressed" if in_cooldown else "alert.occurrence_updated",
                        target_type="alert",
                        target_id=updated_alert.id,
                        metadata={
                            "rule_id": str(rule.id),
                            "service_id": str(locked_svc.id),
                            "environment_id": str(locked_env.id),
                            "occurrence_count": updated_alert.occurrence_count,
                            "metric_point_id": str(latest_point.id),
                        },
                    )
                continue

            resolved_alert = (
                Alert.objects.select_for_update(of=("self",), no_key=True)
                .filter(
                    organization=locked_org,
                    service=locked_svc,
                    fingerprint=fingerprint,
                    status=Alert.Status.RESOLVED,
                )
                .order_by("-resolved_at", "-created_at")
                .first()
            )

            if resolved_alert is not None and rule.reopen_on_recurrence:
                new_last_detected = max(resolved_alert.last_detected_at, latest_point.timestamp)
                Alert.objects.filter(pk=resolved_alert.pk).update(
                    status=Alert.Status.REOPENED,
                    reopened_at=now,
                    reopened_by=None,
                    reopened_by_membership=None,
                    occurrence_count=F("occurrence_count") + 1,
                    last_detected_at=new_last_detected,
                    last_notified_at=now,
                    last_metric_point=latest_point,
                    updated_at=now,
                )
                resolved_alert.refresh_from_db()
                ev = _record_evaluation_idempotent(
                    organization=locked_org,
                    rule=rule,
                    metric_point=latest_point,
                    alert=resolved_alert,
                    matched=True,
                    outcome=AlertRuleEvaluation.Outcome.REOPENED_ALERT,
                    metric_snapshot=metrics,
                )
                if ev is not None:
                    evaluations.append(ev)
                    correlate_alert_to_incident(
                        alert=resolved_alert,
                        rule=rule,
                        triggered_at=latest_point.timestamp,
                        in_cooldown=False,
                    )
                    record_authorization_audit(
                        organization=locked_org,
                        actor=None,
                        action="alert.reopened",
                        target_type="alert",
                        target_id=resolved_alert.id,
                        metadata={
                            "rule_id": str(rule.id),
                            "service_id": str(locked_svc.id),
                            "environment_id": str(locked_env.id),
                            "policy": "reopen_on_recurrence",
                            "occurrence_count": resolved_alert.occurrence_count,
                            "metric_point_id": str(latest_point.id),
                        },
                    )
                continue

            if resolved_alert is not None and not rule.reopen_on_recurrence:
                cooldown_ref = (
                    resolved_alert.last_notified_at
                    or resolved_alert.resolved_at
                    or resolved_alert.created_at
                )
                if (
                    rule.cooldown_seconds > 0
                    and (now - cooldown_ref) < timedelta(seconds=rule.cooldown_seconds)
                ):
                    ev = _record_evaluation_idempotent(
                        organization=locked_org,
                        rule=rule,
                        metric_point=latest_point,
                        alert=resolved_alert,
                        matched=True,
                        outcome=AlertRuleEvaluation.Outcome.RESOLVED_RETAINED,
                        metric_snapshot=metrics,
                    )
                    if ev is not None:
                        evaluations.append(ev)
                        record_authorization_audit(
                            organization=locked_org,
                            actor=None,
                            action="alert.cooldown_suppressed",
                            target_type="alert",
                            target_id=resolved_alert.id,
                            metadata={
                                "rule_id": str(rule.id),
                                "service_id": str(locked_svc.id),
                                "environment_id": str(locked_env.id),
                                "retained_status": Alert.Status.RESOLVED,
                                "metric_point_id": str(latest_point.id),
                            },
                        )
                    continue

            title, description = _build_metric_alert_title_and_description(
                rule=rule,
                series=series,
                latest_point=latest_point,
            )
            new_alert = Alert(
                organization=locked_org,
                service=locked_svc,
                environment=locked_env,
                rule=rule,
                monitoring_module=rule.monitoring_module,
                title=title,
                description=description,
                severity=rule.severity,
                status=Alert.Status.OPEN,
                first_detected_at=latest_point.timestamp,
                last_detected_at=latest_point.timestamp,
                last_notified_at=now,
                occurrence_count=1,
                fingerprint=fingerprint,
                last_metric_point=latest_point,
            )
            try:
                new_alert.full_clean()
                with transaction.atomic():
                    new_alert.save()
                created_new = True
            except IntegrityError:
                created_new = False
                new_alert = Alert.objects.select_for_update(of=("self",), no_key=True).get(
                    organization=locked_org,
                    service=locked_svc,
                    fingerprint=fingerprint,
                    status__in=Alert.ACTIVE_STATUSES,
                )

            if created_new:
                ev = _record_evaluation_idempotent(
                    organization=locked_org,
                    rule=rule,
                    metric_point=latest_point,
                    alert=new_alert,
                    matched=True,
                    outcome=AlertRuleEvaluation.Outcome.CREATED_ALERT,
                    metric_snapshot=metrics,
                )
                if ev is not None:
                    evaluations.append(ev)
                    correlate_alert_to_incident(
                        alert=new_alert,
                        rule=rule,
                        triggered_at=latest_point.timestamp,
                        in_cooldown=False,
                    )
                    record_authorization_audit(
                        organization=locked_org,
                        actor=None,
                        action="alert.created",
                        target_type="alert",
                        target_id=new_alert.id,
                        metadata={
                            "rule_id": str(rule.id),
                            "service_id": str(locked_svc.id),
                            "environment_id": str(locked_env.id),
                            "severity": new_alert.severity,
                            "fingerprint": new_alert.fingerprint,
                            "metric_point_id": str(latest_point.id),
                        },
                    )
            else:
                updated_alert, outcome, in_cooldown = _increment_existing_active_metric_alert(
                    active_alert=new_alert,
                    rule=rule,
                    latest_point=latest_point,
                    now=now,
                )
                ev = _record_evaluation_idempotent(
                    organization=locked_org,
                    rule=rule,
                    metric_point=latest_point,
                    alert=updated_alert,
                    matched=True,
                    outcome=outcome,
                    metric_snapshot=metrics,
                )
                if ev is not None:
                    evaluations.append(ev)
                    correlate_alert_to_incident(
                        alert=updated_alert,
                        rule=rule,
                        triggered_at=latest_point.timestamp,
                        in_cooldown=in_cooldown,
                    )
                    record_authorization_audit(
                        organization=locked_org,
                        actor=None,
                        action="alert.cooldown_suppressed" if in_cooldown else "alert.occurrence_updated",
                        target_type="alert",
                        target_id=updated_alert.id,
                        metadata={
                            "rule_id": str(rule.id),
                            "service_id": str(locked_svc.id),
                            "environment_id": str(locked_env.id),
                            "occurrence_count": updated_alert.occurrence_count,
                            "metric_point_id": str(latest_point.id),
                        },
                    )

    return evaluations


# ---------------------------------------------------------------------------
# Alert Query & Lifecycle Management Services
# ---------------------------------------------------------------------------


def list_alerts(
    *,
    organization: Organization,
    actor: User,
    service_id: uuid.UUID | None = None,
    environment_id: uuid.UUID | None = None,
    rule_id: uuid.UUID | None = None,
    monitoring_module: str | None = None,
    status_filter: str | None = None,
    severity: str | None = None,
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> list[Alert]:
    """List Alert records authorized for actor within organization."""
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
        Alert.objects.select_related(
            "service",
            "environment",
            "rule",
            "last_log_event",
            "last_metric_point__series",
        )
        .prefetch_related(
            "incident_links__incident__service",
            "incident_links__incident__environment",
        )
        .filter(organization=organization)
        .order_by("-last_detected_at", "-created_at")
    )
    if filter_service is not None:
        qs = qs.filter(service=filter_service)
    if filter_env is not None:
        qs = qs.filter(environment=filter_env)
    if rule_id is not None:
        rule_obj = AlertRule.objects.filter(organization=organization, pk=rule_id).first()
        if rule_obj is None:
            raise Http404("Alert rule not found.")
        qs = qs.filter(rule=rule_obj)
    if monitoring_module:
        try:
            normalized_mod = normalize_canonical_module_code(monitoring_module)
        except DjangoValidationError as exc:
            _raise_drf_validation(exc)
            raise
        qs = qs.filter(monitoring_module=normalized_mod)
    if status_filter:
        normalized_status = status_filter.strip().lower()
        if normalized_status not in Alert.Status.values:
            raise ValidationError({"status": [f"Unsupported status '{status_filter}'."]})
        qs = qs.filter(status=normalized_status)
    if severity:
        normalized_severity = severity.strip().lower()
        if normalized_severity not in LogEvent.Severity.values:
            raise ValidationError({"severity": [f"Unsupported severity '{severity}'."]})
        qs = qs.filter(severity=normalized_severity)

    alerts = list(qs)
    perm_cache: dict[tuple[uuid.UUID | None, uuid.UUID | None], bool] = {}

    def _can_view_alert(alert: Alert) -> bool:
        key = (alert.service_id, alert.environment_id)
        allowed = perm_cache.get(key)
        if allowed is None:
            allowed = has_permission(
                actor,
                "alerts.view",
                organization,
                resource=alert.service,
                environment=alert.environment,
                resource_access_policy=resource_access_policy,
            )
            perm_cache[key] = allowed
        return allowed

    visible = [alert for alert in alerts if _can_view_alert(alert)]

    if not visible:
        _assert_any_scope_permission(
            actor=actor,
            organization=organization,
            permission_code="alerts.view",
            filter_service=filter_service,
            filter_env=filter_env,
            resource_access_policy=resource_access_policy,
        )

    return visible


def get_alert(
    *,
    organization: Organization,
    actor: User,
    alert_id: uuid.UUID,
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> Alert:
    """Retrieve a single Alert scoped strictly to organization after RBAC check."""
    alert = (
        Alert.objects.select_related(
            "service",
            "environment",
            "rule",
            "last_log_event",
            "last_metric_point__series",
        )
        .prefetch_related(
            "incident_links__incident__service",
            "incident_links__incident__environment",
        )
        .filter(organization=organization, pk=alert_id)
        .first()
    )
    if alert is None:
        raise Http404("Alert not found.")

    require_permission(
        actor,
        "alerts.view",
        organization,
        resource=alert.service,
        environment=alert.environment,
        resource_access_policy=resource_access_policy,
    )
    return alert


def _transition_alert_status(
    *,
    organization: Organization,
    actor: User,
    alert_id: uuid.UUID,
    target_status: str,
    audit_action: str,
    denied_action: str,
    correlation_id: str = "",
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> Alert:
    """Transition an Alert through validated lifecycle states with locking and audit logging."""
    try:
        with transaction.atomic():
            Organization.objects.select_for_update(no_key=True).get(pk=organization.pk)
            alert = (
                Alert.objects.select_for_update(of=("self",), no_key=True)
                .select_related("service", "environment", "rule")
                .filter(organization=organization, pk=alert_id)
                .first()
            )
            if alert is None:
                raise Http404("Alert not found.")

            actor_membership = require_permission(
                actor,
                "alerts.manage",
                organization,
                resource=alert.service,
                environment=alert.environment,
                require_operational=True,
                resource_access_policy=resource_access_policy,
            )

            allowed_next = ALLOWED_ALERT_TRANSITIONS.get(alert.status, frozenset())
            if target_status not in allowed_next:
                raise ValidationError(
                    {
                        "status": [
                            f"Cannot transition alert from '{alert.status}' to '{target_status}'."
                        ]
                    },
                    code="invalid_alert_transition",
                )

            previous_status = alert.status
            now = timezone.now()
            alert.status = target_status
            update_fields = ["status", "updated_at"]

            if target_status == Alert.Status.ACKNOWLEDGED:
                alert.acknowledged_at = now
                alert.acknowledged_by = actor
                alert.acknowledged_by_membership = actor_membership
                update_fields.extend(
                    ["acknowledged_at", "acknowledged_by", "acknowledged_by_membership"]
                )
            elif target_status == Alert.Status.RESOLVED:
                alert.resolved_at = now
                alert.resolved_by = actor
                alert.resolved_by_membership = actor_membership
                update_fields.extend(
                    ["resolved_at", "resolved_by", "resolved_by_membership"]
                )
            elif target_status == Alert.Status.REOPENED:
                if alert.service.is_archived:
                    raise ValidationError(
                        {"service": ["Cannot reopen alerts on an archived service."]},
                        code="service_archived",
                    )
                if alert.environment is not None and alert.environment.is_archived:
                    raise ValidationError(
                        {"environment": ["Cannot reopen alerts on an archived environment."]},
                        code="environment_archived",
                    )
                alert.reopened_at = now
                alert.reopened_by = actor
                alert.reopened_by_membership = actor_membership
                update_fields.extend(
                    ["reopened_at", "reopened_by", "reopened_by_membership"]
                )

            try:
                alert.full_clean()
            except DjangoValidationError as exc:
                _raise_drf_validation(exc)
            alert.save(update_fields=update_fields)

            record_authorization_audit(
                organization=organization,
                actor=actor,
                action=audit_action,
                target_type="alert",
                target_id=alert.id,
                correlation_id=correlation_id,
                metadata={
                    "previous_status": previous_status,
                    "new_status": target_status,
                    "rule_id": str(alert.rule_id),
                    "service_id": str(alert.service_id),
                    "environment_id": str(alert.environment_id) if alert.environment_id else None,
                    "actor_membership_id": str(actor_membership.id),
                },
            )
            return alert
    except PermissionDenied as exc:
        _record_denied_if_active_member(
            organization=organization,
            actor=actor,
            action=denied_action,
            target_type="alert",
            target_id=alert_id,
            correlation_id=correlation_id,
            exc=exc,
            extra_metadata={"requested_status": target_status},
        )
        raise


def acknowledge_alert(
    *,
    organization: Organization,
    actor: User,
    alert_id: uuid.UUID,
    correlation_id: str = "",
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> Alert:
    """Acknowledge an OPEN or REOPENED alert."""
    return _transition_alert_status(
        organization=organization,
        actor=actor,
        alert_id=alert_id,
        target_status=Alert.Status.ACKNOWLEDGED,
        audit_action="alert.acknowledged",
        denied_action="alert.acknowledge_denied",
        correlation_id=correlation_id,
        resource_access_policy=resource_access_policy,
    )


def resolve_alert(
    *,
    organization: Organization,
    actor: User,
    alert_id: uuid.UUID,
    correlation_id: str = "",
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> Alert:
    """Resolve an OPEN, REOPENED, or ACKNOWLEDGED alert."""
    return _transition_alert_status(
        organization=organization,
        actor=actor,
        alert_id=alert_id,
        target_status=Alert.Status.RESOLVED,
        audit_action="alert.resolved",
        denied_action="alert.resolve_denied",
        correlation_id=correlation_id,
        resource_access_policy=resource_access_policy,
    )


def reopen_alert(
    *,
    organization: Organization,
    actor: User,
    alert_id: uuid.UUID,
    correlation_id: str = "",
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> Alert:
    """Explicitly reopen a RESOLVED alert."""
    return _transition_alert_status(
        organization=organization,
        actor=actor,
        alert_id=alert_id,
        target_status=Alert.Status.REOPENED,
        audit_action="alert.reopened",
        denied_action="alert.reopen_denied",
        correlation_id=correlation_id,
        resource_access_policy=resource_access_policy,
    )
