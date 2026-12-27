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
import math
import uuid
from datetime import datetime, timedelta
from typing import Any

from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import IntegrityError, transaction
from django.db.models import F, Q, prefetch_related_objects
from django.http import Http404
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied, ValidationError

from apps.accounts.models import User
from apps.accounts.tokens import is_account_eligible_for_auth
from apps.alerts.advanced_services import (
    ALERT_SEVERITY_RANK,
    build_alert_groups,
    compute_alert_group_key,
    find_active_suppression_for_signal,
    max_alert_severity,
    resolve_rule_initial_routing,
)
from apps.alerts.advanced_services import create_suppression_rule as create_suppression_rule
from apps.alerts.advanced_services import (
    evaluate_organization_alert_rules as evaluate_organization_alert_rules,
)
from apps.alerts.advanced_services import list_alert_evaluations as list_alert_evaluations
from apps.alerts.advanced_services import list_suppression_rules as list_suppression_rules
from apps.alerts.advanced_services import revoke_suppression_rule as revoke_suppression_rule
from apps.alerts.intelligence import record_alert_transition
from apps.alerts.models import (
    Alert,
    AlertRule,
    AlertRuleEvaluation,
    AlertStateTransition,
)
from apps.incidents.services import correlate_alert_to_incident
from apps.monitoring.models import normalize_canonical_module_code
from apps.monitoring.services import require_effective_service_module
from apps.organizations.models import Organization, OrganizationMembership, Team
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
    Alert.Status.OPEN: frozenset(
        {Alert.Status.ACKNOWLEDGED, Alert.Status.SNOOZED, Alert.Status.RESOLVED}
    ),
    Alert.Status.REOPENED: frozenset(
        {Alert.Status.ACKNOWLEDGED, Alert.Status.SNOOZED, Alert.Status.RESOLVED}
    ),
    Alert.Status.ACKNOWLEDGED: frozenset({Alert.Status.SNOOZED, Alert.Status.RESOLVED}),
    Alert.Status.SNOOZED: frozenset(
        {Alert.Status.REOPENED, Alert.Status.ACKNOWLEDGED, Alert.Status.RESOLVED}
    ),
    Alert.Status.RESOLVED: frozenset({Alert.Status.REOPENED}),
}

_ALERT_SEVERITY_RANK = ALERT_SEVERITY_RANK
_max_severity = max_alert_severity


def _resolve_validated_rule_routing_actors(
    *,
    organization: Organization,
    service: Service,
    environment: Environment | None,
    owner_team_id: uuid.UUID | None,
    assigned_membership_id: uuid.UUID | None,
    routing_config: dict[str, Any] | None,
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> tuple[Team | None, OrganizationMembership | None]:
    """Validate optional rule team ownership, assignee, and routing_config escalation targets."""
    owner_team: Team | None = None
    if owner_team_id is not None:
        owner_team = Team.objects.filter(organization=organization, pk=owner_team_id).first()
        if owner_team is None:
            raise Http404("Team not found.")

    assigned_membership: OrganizationMembership | None = None
    if assigned_membership_id is not None:
        assigned_membership = (
            OrganizationMembership.objects.select_related("user")
            .filter(
                organization=organization,
                pk=assigned_membership_id,
                status=OrganizationMembership.Status.ACTIVE,
            )
            .first()
        )
        if assigned_membership is None:
            raise ValidationError(
                {"assigned_membership_id": ["Assignee must be an active member of this organization."]}
            )
        if not is_account_eligible_for_auth(assigned_membership.user) or not assigned_membership.user.is_email_verified:
            raise ValidationError(
                {"assigned_membership_id": ["Assignee account must be active and verified."]}
            )
        if not has_permission(
            assigned_membership.user,
            "alerts.view",
            organization,
            resource=service,
            environment=environment,
            resource_access_policy=resource_access_policy,
        ):
            raise ValidationError(
                {"assigned_membership_id": ["Assignee does not hold alerts.view permission on this target scope."]}
            )

    if isinstance(routing_config, dict):
        esc_team_id = routing_config.get("escalation_team_id")
        if esc_team_id is not None:
            if not Team.objects.filter(organization=organization, pk=esc_team_id).exists():
                raise ValidationError(
                    {"routing_config": ["escalation_team_id does not belong to this organization."]}
                )
        esc_mem_id = routing_config.get("escalation_membership_id")
        if esc_mem_id is not None:
            esc_mem = (
                OrganizationMembership.objects.select_related("user")
                .filter(
                    organization=organization,
                    pk=esc_mem_id,
                    status=OrganizationMembership.Status.ACTIVE,
                )
                .first()
            )
            if esc_mem is None or not is_account_eligible_for_auth(esc_mem.user) or not esc_mem.user.is_email_verified:
                raise ValidationError(
                    {"routing_config": ["escalation_membership_id must reference an active verified member."]}
                )
            if not has_permission(
                esc_mem.user,
                "alerts.view",
                organization,
                resource=service,
                environment=environment,
                resource_access_policy=resource_access_policy,
            ):
                raise ValidationError(
                    {"routing_config": ["Escalation target member lacks alerts.view permission on this scope."]}
                )

    return owner_team, assigned_membership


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
        AlertRule.objects.select_related(
            "service",
            "environment",
            "owner_team",
            "assigned_membership__user",
        )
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
    owner_team_id: uuid.UUID | None = None,
    assigned_membership_id: uuid.UUID | None = None,
    routing_config: dict[str, Any] | None = None,
    grouping_config: dict[str, Any] | None = None,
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

            owner_team, assigned_membership = _resolve_validated_rule_routing_actors(
                organization=organization,
                service=service,
                environment=environment,
                owner_team_id=owner_team_id,
                assigned_membership_id=assigned_membership_id,
                routing_config=routing_config,
                resource_access_policy=resource_access_policy,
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
                owner_team=owner_team,
                assigned_membership=assigned_membership,
                routing_config=routing_config if routing_config is not None else {},
                grouping_config=grouping_config if grouping_config is not None else {},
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
        AlertRule.objects.select_related(
            "service",
            "environment",
            "owner_team",
            "assigned_membership__user",
        )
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
                "routing_config",
                "grouping_config",
            ):
                if field in data:
                    setattr(rule, field, data[field])

            if (
                "owner_team_id" in data
                or "assigned_membership_id" in data
                or "routing_config" in data
            ):
                next_team_id = data["owner_team_id"] if "owner_team_id" in data else rule.owner_team_id
                next_mem_id = (
                    data["assigned_membership_id"]
                    if "assigned_membership_id" in data
                    else rule.assigned_membership_id
                )
                resolved_team, resolved_mem = _resolve_validated_rule_routing_actors(
                    organization=organization,
                    service=rule.service,
                    environment=rule.environment,
                    owner_team_id=next_team_id,
                    assigned_membership_id=next_mem_id,
                    routing_config=rule.routing_config,
                    resource_access_policy=resource_access_policy,
                )
                if "owner_team_id" in data:
                    rule.owner_team = resolved_team
                if "assigned_membership_id" in data:
                    rule.assigned_membership = resolved_mem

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


def _consecutive_prior_telemetry_breaches(
    *,
    rule: AlertRule,
    scope_key: str,
    limit: int,
) -> int:
    if limit <= 0:
        return 0
    rows = list(
        AlertRuleEvaluation.objects.filter(
            organization_id=rule.organization_id,
            rule=rule,
        )
        .order_by("-created_at")[:limit]
        .values_list("metric_snapshot", flat=True)
    )
    streak = 0
    for snap in rows:
        if not isinstance(snap, dict) or snap.get("scope_key") != scope_key:
            continue
        if snap.get("condition_met") is True:
            streak += 1
        else:
            break
    return streak


def _extract_correlation_dimension_values(
    *,
    rule: AlertRule,
    attributes: dict[str, Any] | None,
    resource_attributes: dict[str, Any] | None = None,
) -> dict[str, Any] | None:
    config = rule.condition_config if isinstance(rule.condition_config, dict) else {}
    dims = config.get("correlation_dimensions")
    if not isinstance(dims, list) or not dims:
        return None
    attrs = attributes if isinstance(attributes, dict) else {}
    res_attrs = resource_attributes if isinstance(resource_attributes, dict) else {}
    out: dict[str, Any] = {}
    for key in dims:
        if key in attrs:
            out[key] = attrs[key]
        elif key in res_attrs:
            out[key] = res_attrs[key]
        else:
            out[key] = None
    return out


def _evaluate_rule_condition(
    *,
    rule: AlertRule,
    log_event: LogEvent,
) -> tuple[bool, dict[str, Any]]:
    """Deterministically evaluate a single AlertRule against log_event and its window."""
    config = rule.condition_config or {}
    anchor = log_event.occurred_at
    scope_key = f"log:{log_event.service_id}:{log_event.environment_id}"

    if rule.rule_type == AlertRule.RuleType.EVENT_MATCH:
        matched = _event_matches_filters(config=config, log_event=log_event)
        return matched, {
            "rule_type": rule.rule_type,
            "scope_key": scope_key,
            "matched": matched,
            "condition_met": matched,
        }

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
                "scope_key": scope_key,
                "trigger_event_matched": False,
                "threshold_count": config["threshold_count"],
                "window_seconds": rule.evaluation_window_seconds,
                "condition_met": False,
            }
        qs = base_qs
        if config.get("event_type") is not None:
            qs = qs.filter(event_type=config["event_type"])
        if config.get("source") is not None:
            qs = qs.filter(source=config["source"])
        if config.get("severity_in") is not None:
            qs = qs.filter(severity__in=config["severity_in"])

        attr_match = config.get("attribute_match")
        matched_timestamps: list[datetime] = []
        if attr_match:
            for occurred_at_val, event_attrs in qs.order_by("occurred_at").values_list(
                "occurred_at", "attributes"
            ):
                attrs_dict = event_attrs if isinstance(event_attrs, dict) else {}
                if all(
                    k in attrs_dict and _attribute_scalar_equals(attrs_dict.get(k), v)
                    for k, v in attr_match.items()
                ):
                    matched_timestamps.append(occurred_at_val)
            matched_count = len(matched_timestamps)
        else:
            matched_timestamps = list(qs.order_by("occurred_at").values_list("occurred_at", flat=True))
            matched_count = len(matched_timestamps)

        threshold = config["threshold_count"]
        condition_met = matched_count >= threshold

        sustained_seconds = config.get("sustained_seconds")
        sustained_ok = True
        observed_span_seconds = 0.0
        if sustained_seconds is not None:
            if matched_timestamps:
                observed_span_seconds = max((anchor - matched_timestamps[0]).total_seconds(), 0.0)
            sustained_ok = condition_met and observed_span_seconds >= float(sustained_seconds)

        mw_cfg = config.get("multi_window")
        mw_ok = True
        short_count: int | None = None
        long_count: int | None = None
        if isinstance(mw_cfg, dict):
            s_cut = anchor - timedelta(seconds=int(mw_cfg["short_window_seconds"]))
            l_cut = anchor - timedelta(seconds=int(mw_cfg["long_window_seconds"]))
            l_qs = LogEvent.objects.filter(
                organization_id=rule.organization_id,
                service_id=rule.service_id,
                environment_id=log_event.environment_id,
                occurred_at__gte=l_cut,
                occurred_at__lte=anchor,
            ).filter(
                Q(monitoring_module=rule.monitoring_module)
                | Q(raw_record__monitoring_module=rule.monitoring_module)
                | Q(raw_record__credential__monitoring_module=rule.monitoring_module)
            )
            if config.get("event_type") is not None:
                l_qs = l_qs.filter(event_type=config["event_type"])
            if config.get("source") is not None:
                l_qs = l_qs.filter(source=config["source"])
            if config.get("severity_in") is not None:
                l_qs = l_qs.filter(severity__in=config["severity_in"])
            long_ts = list(l_qs.values_list("occurred_at", "attributes"))
            if attr_match:
                long_filtered = [
                    ts
                    for ts, attrs_raw in long_ts
                    if isinstance(attrs_raw, dict)
                    and all(
                        k in attrs_raw and _attribute_scalar_equals(attrs_raw.get(k), v)
                        for k, v in attr_match.items()
                    )
                ]
            else:
                long_filtered = [ts for ts, _ in long_ts]
            long_count = len(long_filtered)
            short_count = sum(1 for ts in long_filtered if ts >= s_cut)
            mw_ok = (
                short_count >= int(mw_cfg["short_threshold"])
                and long_count >= int(mw_cfg["long_threshold"])
            )

        raw_breach = condition_met and sustained_ok and mw_ok
        needed_consecutive = int(config.get("consecutive_breaches", 1))
        matched = raw_breach
        prior_streak = 0
        if raw_breach and needed_consecutive > 1:
            prior_streak = _consecutive_prior_telemetry_breaches(
                rule=rule,
                scope_key=scope_key,
                limit=needed_consecutive - 1,
            )
            matched = (prior_streak + 1) >= needed_consecutive

        return matched, {
            "rule_type": rule.rule_type,
            "scope_key": scope_key,
            "matched_count": matched_count,
            "threshold_count": threshold,
            "window_seconds": rule.evaluation_window_seconds,
            "sustained_seconds": sustained_seconds,
            "observed_span_seconds": round(observed_span_seconds, 2) if sustained_seconds else None,
            "multi_window_short_count": short_count,
            "multi_window_long_count": long_count,
            "consecutive_breaches": needed_consecutive,
            "consecutive_streak": (prior_streak + 1) if raw_breach else 0,
            "condition_met": raw_breach,
        }

    if rule.rule_type == AlertRule.RuleType.ERROR_RATE:
        if config.get("event_type") is not None and log_event.event_type != config["event_type"]:
            return False, {
                "rule_type": rule.rule_type,
                "scope_key": scope_key,
                "trigger_event_in_scope": False,
                "condition_met": False,
            }
        if config.get("source") is not None and log_event.source != config["source"]:
            return False, {
                "rule_type": rule.rule_type,
                "scope_key": scope_key,
                "trigger_event_in_scope": False,
                "condition_met": False,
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
        error_qs = qs.filter(severity__in=numerator_severities)
        error_count = error_qs.count()
        min_events = config["min_events"]
        threshold_percent = float(config["threshold_percent"])
        error_rate_percent = (error_count / total_count) * 100.0 if total_count > 0 else 0.0
        if total_count < min_events:
            return False, {
                "rule_type": rule.rule_type,
                "scope_key": scope_key,
                "total_count": total_count,
                "error_count": error_count,
                "min_events": min_events,
                "error_rate_percent": round(error_rate_percent, 4),
                "threshold_percent": threshold_percent,
                "window_seconds": rule.evaluation_window_seconds,
                "insufficient_telemetry": True,
                "condition_met": False,
            }

        condition_met = error_rate_percent >= threshold_percent
        sustained_seconds = config.get("sustained_seconds")
        sustained_ok = True
        if sustained_seconds is not None:
            earliest_err = error_qs.order_by("occurred_at").values_list("occurred_at", flat=True).first()
            if earliest_err is None:
                sustained_ok = False
            else:
                span = (anchor - earliest_err).total_seconds()
                sub_cut = anchor - timedelta(seconds=int(sustained_seconds))
                sub_total = qs.filter(occurred_at__gte=sub_cut).count()
                sub_err = error_qs.filter(occurred_at__gte=sub_cut).count()
                sub_rate = (sub_err / sub_total) * 100.0 if sub_total > 0 else 0.0
                sustained_ok = (
                    condition_met
                    and span >= float(sustained_seconds)
                    and sub_total > 0
                    and sub_rate >= threshold_percent
                )

        mw_cfg = config.get("multi_window")
        mw_ok = True
        short_rate: float | None = None
        long_rate: float | None = None
        if isinstance(mw_cfg, dict):
            s_cut = anchor - timedelta(seconds=int(mw_cfg["short_window_seconds"]))
            l_cut = anchor - timedelta(seconds=int(mw_cfg["long_window_seconds"]))
            l_qs = LogEvent.objects.filter(
                organization_id=rule.organization_id,
                service_id=rule.service_id,
                environment_id=log_event.environment_id,
                occurred_at__gte=l_cut,
                occurred_at__lte=anchor,
            ).filter(
                Q(monitoring_module=rule.monitoring_module)
                | Q(raw_record__monitoring_module=rule.monitoring_module)
                | Q(raw_record__credential__monitoring_module=rule.monitoring_module)
            )
            if config.get("event_type") is not None:
                l_qs = l_qs.filter(event_type=config["event_type"])
            if config.get("source") is not None:
                l_qs = l_qs.filter(source=config["source"])
            l_total = l_qs.count()
            l_err = l_qs.filter(severity__in=numerator_severities).count()
            s_qs = l_qs.filter(occurred_at__gte=s_cut)
            s_total = s_qs.count()
            s_err = s_qs.filter(severity__in=numerator_severities).count()
            long_rate = (l_err / l_total) * 100.0 if l_total > 0 else 0.0
            short_rate = (s_err / s_total) * 100.0 if s_total > 0 else 0.0
            mw_ok = (
                s_total > 0
                and l_total >= min_events
                and short_rate >= float(mw_cfg["short_threshold"])
                and long_rate >= float(mw_cfg["long_threshold"])
            )

        raw_breach = condition_met and sustained_ok and mw_ok
        needed_consecutive = int(config.get("consecutive_breaches", 1))
        matched = raw_breach
        prior_streak = 0
        if raw_breach and needed_consecutive > 1:
            prior_streak = _consecutive_prior_telemetry_breaches(
                rule=rule,
                scope_key=scope_key,
                limit=needed_consecutive - 1,
            )
            matched = (prior_streak + 1) >= needed_consecutive

        return matched, {
            "rule_type": rule.rule_type,
            "scope_key": scope_key,
            "total_count": total_count,
            "error_count": error_count,
            "min_events": min_events,
            "error_rate_percent": round(error_rate_percent, 4),
            "threshold_percent": threshold_percent,
            "window_seconds": rule.evaluation_window_seconds,
            "sustained_seconds": sustained_seconds,
            "multi_window_short_rate": round(short_rate, 4) if short_rate is not None else None,
            "multi_window_long_rate": round(long_rate, 4) if long_rate is not None else None,
            "consecutive_breaches": needed_consecutive,
            "consecutive_streak": (prior_streak + 1) if raw_breach else 0,
            "condition_met": raw_breach,
        }

    return False, {"rule_type": rule.rule_type, "unsupported": True, "condition_met": False}


def compute_alert_fingerprint(*, rule: AlertRule, log_event: LogEvent) -> str:
    """Compute deterministic correlation fingerprint pinned to rule, service, environment, and dimensions."""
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
    dim_values = _extract_correlation_dimension_values(
        rule=rule,
        attributes=log_event.attributes if isinstance(log_event.attributes, dict) else {},
    )
    if dim_values is not None:
        basis["dim_values"] = dim_values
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
    suppression_rule: Any = None,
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
                suppression_rule=suppression_rule,
                evaluation_source=AlertRuleEvaluation.EvaluationSource.TELEMETRY,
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
    """Atomically increment occurrence_count on an active Alert respecting cooldown and snooze."""
    new_last_detected = max(active_alert.last_detected_at, log_event.occurred_at)
    effective_severity = _max_severity(active_alert.severity, rule.severity, log_event.severity)

    if active_alert.status == Alert.Status.SNOOZED:
        if active_alert.snoozed_until is not None and active_alert.snoozed_until > now:
            upd_snooze: dict[str, Any] = {
                "occurrence_count": F("occurrence_count") + 1,
                "last_detected_at": new_last_detected,
                "updated_at": now,
            }
            if effective_severity != active_alert.severity:
                upd_snooze["severity"] = effective_severity
            if log_event.occurred_at >= active_alert.last_detected_at:
                upd_snooze["last_log_event"] = log_event
            Alert.objects.filter(pk=active_alert.pk).update(**upd_snooze)
            active_alert.refresh_from_db()
            return active_alert, AlertRuleEvaluation.Outcome.SNOOZE_SUPPRESSED, True

        # Snooze expired -> transition back to REOPENED and notify
        upd_unsnooze: dict[str, Any] = {
            "status": Alert.Status.REOPENED,
            "reopened_at": now,
            "snoozed_until": None,
            "occurrence_count": F("occurrence_count") + 1,
            "last_detected_at": new_last_detected,
            "last_notified_at": now,
            "updated_at": now,
        }
        if effective_severity != active_alert.severity:
            upd_unsnooze["severity"] = effective_severity
        if log_event.occurred_at >= active_alert.last_detected_at:
            upd_unsnooze["last_log_event"] = log_event
        Alert.objects.filter(pk=active_alert.pk).update(**upd_unsnooze)
        active_alert.refresh_from_db()
        return active_alert, AlertRuleEvaluation.Outcome.REOPENED_ALERT, False

    in_cooldown = bool(
        rule.cooldown_seconds > 0
        and active_alert.last_notified_at is not None
        and (now - active_alert.last_notified_at) < timedelta(seconds=rule.cooldown_seconds)
    )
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
            locked_org = Organization.objects.select_for_update(no_key=True).get(pk=organization.pk)
            locked_svc = Service.objects.select_for_update(no_key=True).get(pk=service.pk)
            locked_env = Environment.objects.select_for_update(no_key=True).get(pk=environment.pk)
            rule = (
                AlertRule.objects.select_for_update(of=("self",), no_key=True)
                .select_related("owner_team", "assigned_membership")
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
                non_match_outcome = (
                    AlertRuleEvaluation.Outcome.INSUFFICIENT_TELEMETRY
                    if metrics.get("insufficient_telemetry")
                    else AlertRuleEvaluation.Outcome.NOT_MATCHED
                )
                ev = _record_evaluation_idempotent(
                    organization=locked_org,
                    rule=rule,
                    log_event=log_event,
                    alert=None,
                    matched=False,
                    outcome=non_match_outcome,
                    metric_snapshot=metrics,
                )
                if ev is not None:
                    evaluations.append(ev)
                continue

            now = timezone.now()
            effective_sev = _max_severity(rule.severity, log_event.severity)
            suppression = find_active_suppression_for_signal(
                organization=locked_org,
                service=locked_svc,
                environment=locked_env,
                rule=rule,
                monitoring_module=rule.monitoring_module,
                severity=effective_sev,
                now=now,
            )
            if suppression is not None:
                ev = _record_evaluation_idempotent(
                    organization=locked_org,
                    rule=rule,
                    log_event=log_event,
                    alert=None,
                    suppression_rule=suppression,
                    matched=True,
                    outcome=AlertRuleEvaluation.Outcome.MAINTENANCE_SUPPRESSED,
                    metric_snapshot={
                        **metrics,
                        "suppression_rule_id": str(suppression.id),
                        "suppression_rule_name": suppression.name,
                    },
                )
                if ev is not None:
                    evaluations.append(ev)
                    record_authorization_audit(
                        organization=locked_org,
                        actor=None,
                        action="alert.maintenance_suppressed",
                        target_type="alert_rule",
                        target_id=rule.id,
                        metadata={
                            "rule_id": str(rule.id),
                            "service_id": str(locked_svc.id),
                            "environment_id": str(locked_env.id),
                            "suppression_rule_id": str(suppression.id),
                            "log_event_id": str(log_event.id),
                            "severity": effective_sev,
                        },
                    )
                continue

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
                    audit_act = (
                        "alert.snooze_suppressed"
                        if outcome == AlertRuleEvaluation.Outcome.SNOOZE_SUPPRESSED
                        else (
                            "alert.snooze_expired_reopened"
                            if outcome == AlertRuleEvaluation.Outcome.REOPENED_ALERT
                            else (
                                "alert.cooldown_suppressed"
                                if in_cooldown
                                else "alert.occurrence_updated"
                            )
                        )
                    )
                    record_authorization_audit(
                        organization=locked_org,
                        actor=None,
                        action=audit_act,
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
            assigned_team, assigned_membership = resolve_rule_initial_routing(
                rule=rule,
                service=locked_svc,
            )
            group_key = compute_alert_group_key(
                rule=rule,
                service=locked_svc,
                environment=locked_env,
                attributes=log_event.attributes if isinstance(log_event.attributes, dict) else {},
            )
            new_alert = Alert(
                organization=locked_org,
                service=locked_svc,
                environment=locked_env,
                rule=rule,
                monitoring_module=rule.monitoring_module,
                title=title,
                description=description,
                severity=effective_sev,
                status=Alert.Status.OPEN,
                first_detected_at=log_event.occurred_at,
                last_detected_at=log_event.occurred_at,
                last_notified_at=now,
                occurrence_count=1,
                fingerprint=fingerprint,
                group_key=group_key,
                assigned_team=assigned_team,
                assigned_membership=assigned_membership,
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
    dim_values = _extract_correlation_dimension_values(
        rule=rule,
        attributes=series.attributes if isinstance(series.attributes, dict) else {},
        resource_attributes=series.resource_attributes if isinstance(series.resource_attributes, dict) else {},
    )
    if dim_values is not None:
        basis["dim_values"] = dim_values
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


def _compute_counter_increase_for_window(
    *,
    series: MetricSeries,
    window_start: datetime,
    anchor: datetime,
) -> tuple[float | None, int, bool]:
    """Compute counter increase for [window_start, anchor]; returns (increase, count, is_valid)."""
    pts = list(
        MetricPoint.objects.filter(
            series=series,
            timestamp__gte=window_start,
            timestamp__lte=anchor,
        )
        .order_by("timestamp", "created_at", "id")
        .values_list("value", flat=True)
    )
    if not pts:
        return None, 0, True
    vals: list[float] = []
    for raw_v in pts:
        f_v = float(raw_v)
        if not math.isfinite(f_v) or (series.is_monotonic and f_v < 0.0):
            return None, len(pts), False
        vals.append(f_v)

    if series.temporality == MetricSeries.Temporality.DELTA:
        return float(sum(vals)), len(vals), True

    prior = (
        MetricPoint.objects.filter(series=series, timestamp__lt=window_start)
        .order_by("-timestamp", "-created_at", "-id")
        .values_list("value", flat=True)
        .first()
    )
    increase = 0.0
    if prior is not None:
        prev_val = float(prior)
        if not math.isfinite(prev_val) or (series.is_monotonic and prev_val < 0.0):
            return None, len(vals), False
        for cur_val in vals:
            if series.is_monotonic:
                increase += (cur_val - prev_val) if cur_val >= prev_val else cur_val
            else:
                increase += cur_val - prev_val
            prev_val = cur_val
    elif len(vals) >= 2:
        prev_val = vals[0]
        for cur_val in vals[1:]:
            if series.is_monotonic:
                increase += (cur_val - prev_val) if cur_val >= prev_val else cur_val
            else:
                increase += cur_val - prev_val
            prev_val = cur_val
    return increase, len(vals), True


def _evaluate_metric_rule_condition(
    *,
    rule: AlertRule,
    series: MetricSeries,
    latest_point: MetricPoint,
) -> tuple[bool, dict[str, Any]]:
    config = rule.condition_config or {}
    scope_key = f"metric:{series.id}"
    if not _series_matches_rule_filters(config=config, series=series):
        return False, {"rule_type": rule.rule_type, "scope_key": scope_key, "series_matched": False, "condition_met": False}

    if not math.isfinite(float(latest_point.value)):
        return False, {
            "rule_type": rule.rule_type,
            "scope_key": scope_key,
            "metric_name": series.name,
            "insufficient_telemetry": True,
            "reason": "non_finite_metric_value",
            "condition_met": False,
        }

    anchor = latest_point.timestamp
    window_start = anchor - timedelta(seconds=rule.evaluation_window_seconds)
    operator = str(config.get("operator") or "")
    threshold = float(config["threshold"])
    min_samples = int(config.get("min_samples", 1))
    consecutive_breaches = int(config.get("consecutive_breaches", 1))
    sustained_seconds = config.get("sustained_seconds")
    mw_cfg = config.get("multi_window")

    window_rows = list(
        MetricPoint.objects.filter(
            series=series,
            timestamp__gte=window_start,
            timestamp__lte=anchor,
        )
        .order_by("timestamp", "created_at", "id")
        .values_list("timestamp", "value")
    )

    if series.metric_type == MetricSeries.MetricType.GAUGE:
        sample_count = len(window_rows)
        valid_rows: list[tuple[datetime, float]] = []
        for ts, raw_v in window_rows:
            f_v = float(raw_v)
            if not math.isfinite(f_v):
                return False, {
                    "rule_type": rule.rule_type,
                    "scope_key": scope_key,
                    "metric_name": series.name,
                    "insufficient_telemetry": True,
                    "reason": "non_finite_metric_sample",
                    "condition_met": False,
                }
            valid_rows.append((ts, f_v))

        required_samples = max(min_samples, consecutive_breaches)
        if sample_count < required_samples:
            return False, {
                "rule_type": rule.rule_type,
                "scope_key": scope_key,
                "metric_name": series.name,
                "metric_type": series.metric_type,
                "operator": operator,
                "threshold": threshold,
                "min_samples": min_samples,
                "sample_count": sample_count,
                "latest_value": latest_point.value,
                "insufficient_telemetry": True,
                "condition_met": False,
            }

        recent_slice = valid_rows[-required_samples:]
        condition_met = all(_compare_gauge_value(v, operator, threshold) for _, v in recent_slice)

        sustained_ok = True
        if sustained_seconds is not None:
            # All samples inside [anchor - sustained_seconds, anchor] must breach and oldest must cover span
            sust_cut = anchor - timedelta(seconds=int(sustained_seconds))
            sust_rows = [(ts, v) for ts, v in valid_rows if ts >= sust_cut]
            span = (anchor - valid_rows[0][0]).total_seconds() if valid_rows else 0.0
            sustained_ok = (
                condition_met
                and span >= float(sustained_seconds)
                and bool(sust_rows)
                and all(_compare_gauge_value(v, operator, threshold) for _, v in sust_rows)
            )

        mw_ok = True
        if isinstance(mw_cfg, dict):
            s_cut = anchor - timedelta(seconds=int(mw_cfg["short_window_seconds"]))
            l_cut = anchor - timedelta(seconds=int(mw_cfg["long_window_seconds"]))
            l_vals = [
                float(v)
                for v in MetricPoint.objects.filter(
                    series=series,
                    timestamp__gte=l_cut,
                    timestamp__lte=anchor,
                ).values_list("value", flat=True)
                if math.isfinite(float(v))
            ]
            s_vals = [
                float(v)
                for v in MetricPoint.objects.filter(
                    series=series,
                    timestamp__gte=s_cut,
                    timestamp__lte=anchor,
                ).values_list("value", flat=True)
                if math.isfinite(float(v))
            ]
            s_avg = sum(s_vals) / len(s_vals) if s_vals else None
            l_avg = sum(l_vals) / len(l_vals) if l_vals else None
            mw_ok = bool(
                s_avg is not None
                and l_avg is not None
                and _compare_gauge_value(s_avg, operator, float(mw_cfg["short_threshold"]))
                and _compare_gauge_value(l_avg, operator, float(mw_cfg["long_threshold"]))
            )

        matched = condition_met and sustained_ok and mw_ok
        return matched, {
            "rule_type": rule.rule_type,
            "scope_key": scope_key,
            "metric_name": series.name,
            "metric_type": series.metric_type,
            "operator": operator,
            "threshold": threshold,
            "min_samples": min_samples,
            "sample_count": sample_count,
            "latest_value": latest_point.value,
            "sustained_seconds": sustained_seconds,
            "condition_met": matched,
        }

    # Sum / Counter evaluation
    increase, sample_count, is_valid = _compute_counter_increase_for_window(
        series=series,
        window_start=window_start,
        anchor=anchor,
    )
    if not is_valid or increase is None or sample_count < min_samples:
        return False, {
            "rule_type": rule.rule_type,
            "scope_key": scope_key,
            "metric_name": series.name,
            "metric_type": series.metric_type,
            "operator": operator,
            "threshold": threshold,
            "min_samples": min_samples,
            "sample_count": sample_count,
            "increase": 0.0,
            "insufficient_telemetry": True,
            "condition_met": False,
        }

    condition_met = (
        increase > threshold
        if operator == "increase_gt"
        else increase >= threshold
        if operator == "increase_gte"
        else False
    )

    sustained_ok = True
    if sustained_seconds is not None and window_rows:
        span = (anchor - window_rows[0][0]).total_seconds()
        sustained_ok = condition_met and span >= float(sustained_seconds)

    mw_ok = True
    if isinstance(mw_cfg, dict):
        s_inc, s_cnt, s_ok = _compute_counter_increase_for_window(
            series=series,
            window_start=anchor - timedelta(seconds=int(mw_cfg["short_window_seconds"])),
            anchor=anchor,
        )
        l_inc, l_cnt, l_ok = _compute_counter_increase_for_window(
            series=series,
            window_start=anchor - timedelta(seconds=int(mw_cfg["long_window_seconds"])),
            anchor=anchor,
        )
        if not (s_ok and l_ok and s_inc is not None and l_inc is not None and s_cnt >= 1 and l_cnt >= min_samples):
            mw_ok = False
        elif operator == "increase_gt":
            mw_ok = s_inc > float(mw_cfg["short_threshold"]) and l_inc > float(mw_cfg["long_threshold"])
        else:
            mw_ok = s_inc >= float(mw_cfg["short_threshold"]) and l_inc >= float(mw_cfg["long_threshold"])

    raw_breach = condition_met and sustained_ok and mw_ok
    matched = raw_breach
    prior_streak = 0
    if raw_breach and consecutive_breaches > 1:
        prior_streak = _consecutive_prior_telemetry_breaches(
            rule=rule,
            scope_key=scope_key,
            limit=consecutive_breaches - 1,
        )
        matched = (prior_streak + 1) >= consecutive_breaches

    return matched, {
        "rule_type": rule.rule_type,
        "scope_key": scope_key,
        "metric_name": series.name,
        "metric_type": series.metric_type,
        "temporality": series.temporality,
        "operator": operator,
        "threshold": threshold,
        "min_samples": min_samples,
        "sample_count": sample_count,
        "increase": round(increase, 6),
        "latest_value": latest_point.value,
        "consecutive_breaches": consecutive_breaches,
        "consecutive_streak": (prior_streak + 1) if raw_breach else 0,
        "condition_met": raw_breach,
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
    new_last_detected = max(active_alert.last_detected_at, latest_point.timestamp)

    if active_alert.status == Alert.Status.SNOOZED:
        if active_alert.snoozed_until is not None and active_alert.snoozed_until > now:
            upd_snooze: dict[str, Any] = {
                "occurrence_count": F("occurrence_count") + 1,
                "last_detected_at": new_last_detected,
                "updated_at": now,
            }
            if latest_point.timestamp >= active_alert.last_detected_at:
                upd_snooze["last_metric_point"] = latest_point
            Alert.objects.filter(pk=active_alert.pk).update(**upd_snooze)
            active_alert.refresh_from_db()
            return active_alert, AlertRuleEvaluation.Outcome.SNOOZE_SUPPRESSED, True

        upd_unsnooze: dict[str, Any] = {
            "status": Alert.Status.REOPENED,
            "reopened_at": now,
            "snoozed_until": None,
            "occurrence_count": F("occurrence_count") + 1,
            "last_detected_at": new_last_detected,
            "last_notified_at": now,
            "updated_at": now,
        }
        if latest_point.timestamp >= active_alert.last_detected_at:
            upd_unsnooze["last_metric_point"] = latest_point
        Alert.objects.filter(pk=active_alert.pk).update(**upd_unsnooze)
        active_alert.refresh_from_db()
        return active_alert, AlertRuleEvaluation.Outcome.REOPENED_ALERT, False

    in_cooldown = bool(
        rule.cooldown_seconds > 0
        and active_alert.last_notified_at is not None
        and (now - active_alert.last_notified_at) < timedelta(seconds=rule.cooldown_seconds)
    )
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
            locked_org = Organization.objects.select_for_update(no_key=True).get(pk=organization.pk)
            locked_svc = Service.objects.select_for_update(no_key=True).get(pk=service.pk)
            locked_env = Environment.objects.select_for_update(no_key=True).get(pk=environment.pk)
            rule = (
                AlertRule.objects.select_for_update(of=("self",), no_key=True)
                .select_related("owner_team", "assigned_membership")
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
                non_match_outcome = (
                    AlertRuleEvaluation.Outcome.INSUFFICIENT_TELEMETRY
                    if metrics.get("insufficient_telemetry")
                    else AlertRuleEvaluation.Outcome.NOT_MATCHED
                )
                ev = _record_evaluation_idempotent(
                    organization=locked_org,
                    rule=rule,
                    metric_point=latest_point,
                    alert=None,
                    matched=False,
                    outcome=non_match_outcome,
                    metric_snapshot=metrics,
                )
                if ev is not None:
                    evaluations.append(ev)
                continue

            now = timezone.now()
            suppression = find_active_suppression_for_signal(
                organization=locked_org,
                service=locked_svc,
                environment=locked_env,
                rule=rule,
                monitoring_module=rule.monitoring_module,
                severity=rule.severity,
                now=now,
            )
            if suppression is not None:
                ev = _record_evaluation_idempotent(
                    organization=locked_org,
                    rule=rule,
                    metric_point=latest_point,
                    alert=None,
                    suppression_rule=suppression,
                    matched=True,
                    outcome=AlertRuleEvaluation.Outcome.MAINTENANCE_SUPPRESSED,
                    metric_snapshot={
                        **metrics,
                        "suppression_rule_id": str(suppression.id),
                        "suppression_rule_name": suppression.name,
                    },
                )
                if ev is not None:
                    evaluations.append(ev)
                    record_authorization_audit(
                        organization=locked_org,
                        actor=None,
                        action="alert.maintenance_suppressed",
                        target_type="alert_rule",
                        target_id=rule.id,
                        metadata={
                            "rule_id": str(rule.id),
                            "service_id": str(locked_svc.id),
                            "environment_id": str(locked_env.id),
                            "suppression_rule_id": str(suppression.id),
                            "metric_point_id": str(latest_point.id),
                            "severity": rule.severity,
                        },
                    )
                continue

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
                    audit_act = (
                        "alert.snooze_suppressed"
                        if outcome == AlertRuleEvaluation.Outcome.SNOOZE_SUPPRESSED
                        else (
                            "alert.snooze_expired_reopened"
                            if outcome == AlertRuleEvaluation.Outcome.REOPENED_ALERT
                            else (
                                "alert.cooldown_suppressed"
                                if in_cooldown
                                else "alert.occurrence_updated"
                            )
                        )
                    )
                    record_authorization_audit(
                        organization=locked_org,
                        actor=None,
                        action=audit_act,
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
            assigned_team, assigned_membership = resolve_rule_initial_routing(
                rule=rule,
                service=locked_svc,
            )
            group_key = compute_alert_group_key(
                rule=rule,
                service=locked_svc,
                environment=locked_env,
                attributes=series.attributes if isinstance(series.attributes, dict) else {},
                resource_attributes=series.resource_attributes if isinstance(series.resource_attributes, dict) else {},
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
                group_key=group_key,
                assigned_team=assigned_team,
                assigned_membership=assigned_membership,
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
    assigned_team_id: uuid.UUID | None = None,
    group_key: str | None = None,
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
            "assigned_team",
            "assigned_membership__user",
            "snoozed_by",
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
    if assigned_team_id is not None:
        team_obj = Team.objects.filter(organization=organization, pk=assigned_team_id).first()
        if team_obj is None:
            raise Http404("Team not found.")
        qs = qs.filter(assigned_team=team_obj)
    if group_key is not None and group_key.strip():
        qs = qs.filter(group_key=group_key.strip())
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
            "assigned_team",
            "assigned_membership__user",
            "snoozed_by",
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
                .select_related(
                    "service",
                    "environment",
                    "rule",
                    "assigned_team",
                    "assigned_membership__user",
                    "snoozed_by",
                    "last_log_event",
                    "last_metric_point__series",
                )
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
                alert.snoozed_until = None
                update_fields.extend(
                    ["acknowledged_at", "acknowledged_by", "acknowledged_by_membership", "snoozed_until"]
                )
            elif target_status == Alert.Status.RESOLVED:
                alert.resolved_at = now
                alert.resolved_by = actor
                alert.resolved_by_membership = actor_membership
                alert.snoozed_until = None
                update_fields.extend(
                    ["resolved_at", "resolved_by", "resolved_by_membership", "snoozed_until"]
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
                alert.snoozed_until = None
                update_fields.extend(
                    ["reopened_at", "reopened_by", "reopened_by_membership", "snoozed_until"]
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
            _action_map = {
                "alert.acknowledged": AlertStateTransition.Action.ACKNOWLEDGED,
                "alert.resolved": AlertStateTransition.Action.RESOLVED,
                "alert.reopened": AlertStateTransition.Action.REOPENED,
                "alert.unsnoozed": AlertStateTransition.Action.UNSNOOZED,
            }
            record_alert_transition(
                organization=organization,
                alert=alert,
                action=_action_map.get(audit_action, AlertStateTransition.Action.REOPENED),
                from_status=previous_status,
                to_status=target_status,
                actor=actor,
                actor_membership=actor_membership,
                metadata={
                    "audit_action": audit_action,
                    "note": "Alert resolution never auto-resolves linked incidents."
                    if target_status == Alert.Status.RESOLVED
                    else "",
                },
                occurred_at=now,
            )
            prefetch_related_objects(
                [alert],
                "incident_links__incident__service",
                "incident_links__incident__environment",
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
    """Acknowledge an OPEN, SNOOZED, or REOPENED alert."""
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
    """Resolve an OPEN, REOPENED, ACKNOWLEDGED, or SNOOZED alert."""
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
    """Explicitly reopen a RESOLVED or SNOOZED alert."""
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


def snooze_alert(
    *,
    organization: Organization,
    actor: User,
    alert_id: uuid.UUID,
    duration_minutes: int = 60,
    snoozed_until: datetime | None = None,
    reason: str = "",
    correlation_id: str = "",
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> Alert:
    """Temporarily snooze an active Alert without dropping recurring event evidence."""
    try:
        with transaction.atomic():
            Organization.objects.select_for_update(no_key=True).get(pk=organization.pk)
            alert = (
                Alert.objects.select_for_update(of=("self",), no_key=True)
                .select_related(
                    "service",
                    "environment",
                    "rule",
                    "assigned_team",
                    "assigned_membership__user",
                    "snoozed_by",
                    "last_log_event",
                    "last_metric_point__series",
                )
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
            if Alert.Status.SNOOZED not in allowed_next:
                raise ValidationError(
                    {"status": [f"Cannot snooze alert in '{alert.status}' status."]},
                    code="invalid_alert_transition",
                )

            now = timezone.now()
            if snoozed_until is not None:
                target_until = snoozed_until
            else:
                if isinstance(duration_minutes, bool) or not isinstance(duration_minutes, int) or duration_minutes < 1 or duration_minutes > 43200:
                    raise ValidationError(
                        {"duration_minutes": ["duration_minutes must be between 1 and 43200."]}
                    )
                target_until = now + timedelta(minutes=duration_minutes)

            if target_until <= now:
                raise ValidationError(
                    {"snoozed_until": ["snoozed_until must be in the future."]}
                )
            if (target_until - now) > timedelta(days=30):
                raise ValidationError(
                    {"snoozed_until": ["Alerts cannot be snoozed for more than 30 days."]}
                )

            previous_status = alert.status
            alert.status = Alert.Status.SNOOZED
            alert.snoozed_until = target_until
            alert.snoozed_at = now
            alert.snoozed_by = actor
            alert.snoozed_by_membership = actor_membership
            alert.snooze_reason = (reason or "").strip()[:500]
            try:
                alert.full_clean()
            except DjangoValidationError as exc:
                _raise_drf_validation(exc)
            alert.save(
                update_fields=[
                    "status",
                    "snoozed_until",
                    "snoozed_at",
                    "snoozed_by",
                    "snoozed_by_membership",
                    "snooze_reason",
                    "updated_at",
                ]
            )
            record_authorization_audit(
                organization=organization,
                actor=actor,
                action="alert.snoozed",
                target_type="alert",
                target_id=alert.id,
                correlation_id=correlation_id,
                metadata={
                    "previous_status": previous_status,
                    "snoozed_until": target_until.isoformat(),
                    "reason": alert.snooze_reason,
                    "service_id": str(alert.service_id),
                    "environment_id": str(alert.environment_id) if alert.environment_id else None,
                    "actor_membership_id": str(actor_membership.id),
                },
            )
            record_alert_transition(
                organization=organization,
                alert=alert,
                action=AlertStateTransition.Action.SNOOZED,
                from_status=previous_status,
                to_status=Alert.Status.SNOOZED,
                actor=actor,
                actor_membership=actor_membership,
                reason=alert.snooze_reason,
                metadata={"snoozed_until": target_until.isoformat()},
                occurred_at=now,
            )
            prefetch_related_objects(
                [alert],
                "incident_links__incident__service",
                "incident_links__incident__environment",
            )
            return alert
    except PermissionDenied as exc:
        _record_denied_if_active_member(
            organization=organization,
            actor=actor,
            action="alert.snooze_denied",
            target_type="alert",
            target_id=alert_id,
            correlation_id=correlation_id,
            exc=exc,
        )
        raise


def unsnooze_alert(
    *,
    organization: Organization,
    actor: User,
    alert_id: uuid.UUID,
    correlation_id: str = "",
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> Alert:
    """Manually unsnooze a SNOOZED alert back to REOPENED."""
    return _transition_alert_status(
        organization=organization,
        actor=actor,
        alert_id=alert_id,
        target_status=Alert.Status.REOPENED,
        audit_action="alert.unsnoozed",
        denied_action="alert.unsnooze_denied",
        correlation_id=correlation_id,
        resource_access_policy=resource_access_policy,
    )


def assign_alert(
    *,
    organization: Organization,
    actor: User,
    alert_id: uuid.UUID,
    team_id: uuid.UUID | None = None,
    membership_id: uuid.UUID | None = None,
    clear_team: bool = False,
    clear_membership: bool = False,
    correlation_id: str = "",
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> Alert:
    """Assign an Alert to a validated same-organization Team and/or active verified Member."""
    try:
        with transaction.atomic():
            Organization.objects.select_for_update(no_key=True).get(pk=organization.pk)
            alert = (
                Alert.objects.select_for_update(of=("self",), no_key=True)
                .select_related(
                    "service",
                    "environment",
                    "rule",
                    "assigned_team",
                    "assigned_membership__user",
                    "snoozed_by",
                    "last_log_event",
                    "last_metric_point__series",
                )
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

            update_fields: list[str] = ["updated_at"]
            if clear_team:
                alert.assigned_team = None
                update_fields.append("assigned_team")
            elif team_id is not None:
                team = Team.objects.filter(organization=organization, pk=team_id).first()
                if team is None:
                    raise Http404("Team not found.")
                alert.assigned_team = team
                update_fields.append("assigned_team")

            if clear_membership:
                alert.assigned_membership = None
                update_fields.append("assigned_membership")
            elif membership_id is not None:
                target_mem = (
                    OrganizationMembership.objects.select_related("user")
                    .filter(
                        organization=organization,
                        pk=membership_id,
                        status=OrganizationMembership.Status.ACTIVE,
                    )
                    .first()
                )
                if target_mem is None:
                    raise ValidationError(
                        {"membership_id": ["Assignee must be an active member of this organization."]}
                    )
                if not is_account_eligible_for_auth(target_mem.user) or not target_mem.user.is_email_verified:
                    raise ValidationError(
                        {"membership_id": ["Assignee account must be active and verified."]}
                    )
                if not has_permission(
                    target_mem.user,
                    "alerts.view",
                    organization,
                    resource=alert.service,
                    environment=alert.environment,
                    resource_access_policy=resource_access_policy,
                ):
                    raise ValidationError(
                        {"membership_id": ["Assignee does not hold alerts.view permission on this scope."]}
                    )
                alert.assigned_membership = target_mem
                update_fields.append("assigned_membership")

            try:
                alert.full_clean()
            except DjangoValidationError as exc:
                _raise_drf_validation(exc)
            alert.save(update_fields=update_fields)

            record_authorization_audit(
                organization=organization,
                actor=actor,
                action="alert.assigned",
                target_type="alert",
                target_id=alert.id,
                correlation_id=correlation_id,
                metadata={
                    "assigned_team_id": str(alert.assigned_team_id) if alert.assigned_team_id else None,
                    "assigned_membership_id": str(alert.assigned_membership_id) if alert.assigned_membership_id else None,
                    "actor_membership_id": str(actor_membership.id),
                },
            )
            record_alert_transition(
                organization=organization,
                alert=alert,
                action=AlertStateTransition.Action.ASSIGNED,
                from_status=alert.status,
                to_status=alert.status,
                actor=actor,
                actor_membership=actor_membership,
                metadata={
                    "assigned_team_id": str(alert.assigned_team_id) if alert.assigned_team_id else None,
                    "assigned_membership_id": str(alert.assigned_membership_id) if alert.assigned_membership_id else None,
                },
            )
            prefetch_related_objects(
                [alert],
                "incident_links__incident__service",
                "incident_links__incident__environment",
            )
            return alert
    except PermissionDenied as exc:
        _record_denied_if_active_member(
            organization=organization,
            actor=actor,
            action="alert.assign_denied",
            target_type="alert",
            target_id=alert_id,
            correlation_id=correlation_id,
            exc=exc,
        )
        raise


def escalate_alert(
    *,
    organization: Organization,
    actor: User,
    alert_id: uuid.UUID,
    reason: str = "",
    correlation_id: str = "",
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> Alert:
    """Manually escalate an active Alert to the next escalation level and configured escalation target."""
    try:
        with transaction.atomic():
            Organization.objects.select_for_update(no_key=True).get(pk=organization.pk)
            alert = (
                Alert.objects.select_for_update(of=("self",), no_key=True)
                .select_related(
                    "service",
                    "environment",
                    "rule",
                    "assigned_team",
                    "assigned_membership__user",
                    "snoozed_by",
                    "last_log_event",
                    "last_metric_point__series",
                )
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

            if alert.status == Alert.Status.RESOLVED:
                raise ValidationError(
                    {"status": ["Resolved alerts cannot be escalated."]}
                )

            routing_cfg = (
                alert.rule.routing_config
                if isinstance(alert.rule.routing_config, dict)
                else {}
            )
            max_level = int(routing_cfg.get("max_escalation_level", 5))
            if alert.escalation_level >= max_level:
                raise ValidationError(
                    {"escalation_level": [f"Alert is already at maximum escalation level ({max_level})."]}
                )

            now = timezone.now()
            previous_level = alert.escalation_level
            alert.escalation_level = min(alert.escalation_level + 1, max_level)
            alert.last_escalated_at = now
            update_fields = ["escalation_level", "last_escalated_at", "updated_at"]

            esc_team_id = routing_cfg.get("escalation_team_id")
            if esc_team_id:
                esc_team = Team.objects.filter(organization=organization, pk=esc_team_id).first()
                if esc_team is not None:
                    alert.assigned_team = esc_team
                    update_fields.append("assigned_team")
            esc_mem_id = routing_cfg.get("escalation_membership_id")
            if esc_mem_id:
                esc_mem = (
                    OrganizationMembership.objects.select_related("user")
                    .filter(
                        organization=organization,
                        pk=esc_mem_id,
                        status=OrganizationMembership.Status.ACTIVE,
                    )
                    .first()
                )
                if (
                    esc_mem is not None
                    and is_account_eligible_for_auth(esc_mem.user)
                    and esc_mem.user.is_email_verified
                    and has_permission(
                        esc_mem.user,
                        "alerts.view",
                        organization,
                        resource=alert.service,
                        environment=alert.environment,
                        resource_access_policy=resource_access_policy,
                    )
                ):
                    alert.assigned_membership = esc_mem
                    update_fields.append("assigned_membership")

            alert.save(update_fields=update_fields)
            record_authorization_audit(
                organization=organization,
                actor=actor,
                action="alert.escalated",
                target_type="alert",
                target_id=alert.id,
                correlation_id=correlation_id,
                metadata={
                    "previous_level": previous_level,
                    "new_level": alert.escalation_level,
                    "reason": (reason or "").strip()[:300],
                    "assigned_team_id": str(alert.assigned_team_id) if alert.assigned_team_id else None,
                    "actor_membership_id": str(actor_membership.id),
                },
            )
            record_alert_transition(
                organization=organization,
                alert=alert,
                action=AlertStateTransition.Action.ESCALATED,
                from_status=alert.status,
                to_status=alert.status,
                actor=actor,
                actor_membership=actor_membership,
                reason=(reason or "").strip()[:300],
                metadata={
                    "previous_level": previous_level,
                    "new_level": alert.escalation_level,
                },
                occurred_at=now,
            )
            prefetch_related_objects(
                [alert],
                "incident_links__incident__service",
                "incident_links__incident__environment",
            )
            return alert
    except PermissionDenied as exc:
        _record_denied_if_active_member(
            organization=organization,
            actor=actor,
            action="alert.escalate_denied",
            target_type="alert",
            target_id=alert_id,
            correlation_id=correlation_id,
            exc=exc,
        )
        raise


def list_alert_groups(
    *,
    organization: Organization,
    actor: User,
    group_by: str = "service",
    service_id: uuid.UUID | None = None,
    environment_id: uuid.UUID | None = None,
    rule_id: uuid.UUID | None = None,
    monitoring_module: str | None = None,
    status_filter: str | None = None,
    severity: str | None = None,
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> list[dict[str, Any]]:
    """List RBAC-filtered alert groups without leaking hidden alerts, services, or incidents."""
    visible_alerts = list_alerts(
        organization=organization,
        actor=actor,
        service_id=service_id,
        environment_id=environment_id,
        rule_id=rule_id,
        monitoring_module=monitoring_module,
        status_filter=status_filter,
        severity=severity,
        resource_access_policy=resource_access_policy,
    )
    return build_alert_groups(
        organization=organization,
        actor=actor,
        visible_alerts=visible_alerts,
        group_by=group_by,
        resource_access_policy=resource_access_policy,
    )


__all__ = [
    "ALLOWED_ALERT_TRANSITIONS",
    "acknowledge_alert",
    "archive_alert_rule",
    "assert_can_manage_alert_rule",
    "assert_can_modify_alert_rule",
    "assign_alert",
    "compute_alert_fingerprint",
    "compute_metric_alert_fingerprint",
    "create_alert_rule",
    "create_suppression_rule",
    "escalate_alert",
    "evaluate_alerts_for_log_event",
    "evaluate_alerts_for_metric_series",
    "evaluate_organization_alert_rules",
    "get_alert",
    "get_alert_rule",
    "list_alert_evaluations",
    "list_alert_groups",
    "list_alert_rules",
    "list_alerts",
    "list_suppression_rules",
    "reopen_alert",
    "resolve_alert",
    "revoke_suppression_rule",
    "set_alert_rule_enabled",
    "snooze_alert",
    "unsnooze_alert",
    "update_alert_rule",
]
