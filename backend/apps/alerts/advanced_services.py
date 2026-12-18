"""Phase 4.5 Advanced Alerting services:

- AlertSuppressionRule CRUD, revocation, active maintenance window resolution, and
  critical/security signal guardrails.
- Deterministic evaluation of SLO Compliance (`slo_compliance`), SLO Burn Rate
  (`slo_burn_rate`), and Service Health (`service_health`) rules, plus overdue alert
  escalation sweeps.
- Fail-closed handling for missing, insufficient, or unsupported telemetry (never
  fabricating healthy baselines or false recoveries).
- RBAC-filtered alert grouping (`service`, `dependency_cluster`, `incident`, `rule`,
  `group_key`) with strict non-leakage across hidden services/environments.
- Alert evaluation history retrieval scoped by `alerts.view`.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from collections import defaultdict, deque
from datetime import datetime, timedelta
from typing import Any

from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import IntegrityError, transaction
from django.db.models import F, Q
from django.http import Http404
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied, ValidationError

from apps.accounts.models import User
from apps.alerts.models import (
    Alert,
    AlertRule,
    AlertRuleEvaluation,
    AlertSuppressionRule,
)
from apps.incidents.services import correlate_alert_to_incident
from apps.monitoring.models import normalize_canonical_module_code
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
from apps.services.dependency_engine import compute_services_health_map
from apps.services.models import Environment, Service, ServiceDependency
from apps.slos.engine import compute_slo_evaluation
from apps.slos.models import ServiceLevelObjective, SLOEvaluationSnapshot
from apps.telemetry.models import LogEvent

ALERT_SEVERITY_RANK: dict[str, int] = {
    LogEvent.Severity.DEBUG: 1,
    LogEvent.Severity.INFO: 2,
    LogEvent.Severity.WARNING: 3,
    LogEvent.Severity.ERROR: 4,
    LogEvent.Severity.CRITICAL: 5,
}

_UNVERIFIED_SLO_STATUSES: frozenset[str] = frozenset(
    {
        SLOEvaluationSnapshot.DataStatus.NO_DATA,
        SLOEvaluationSnapshot.DataStatus.INSUFFICIENT_TELEMETRY,
        SLOEvaluationSnapshot.DataStatus.UNSUPPORTED_TELEMETRY,
    }
)


def max_alert_severity(*severities: str) -> str:
    valid = [sev for sev in severities if sev in ALERT_SEVERITY_RANK]
    if not valid:
        return LogEvent.Severity.ERROR
    return max(valid, key=lambda sev: ALERT_SEVERITY_RANK[sev])


def resolve_rule_initial_routing(
    *,
    rule: AlertRule,
    service: Service,
) -> tuple[Team | None, OrganizationMembership | None]:
    """Resolve initial (assigned_team, assigned_membership) from rule & service ownership."""
    routing_cfg = rule.routing_config if isinstance(rule.routing_config, dict) else {}
    auto_assign_owner = routing_cfg.get("auto_assign_owner_team", True)

    assigned_team: Team | None = rule.owner_team
    if assigned_team is None and auto_assign_owner and service.owner_team_id is not None:
        assigned_team = service.owner_team

    assigned_membership: OrganizationMembership | None = None
    if (
        rule.assigned_membership_id is not None
        and rule.assigned_membership.is_active_member
        and rule.assigned_membership.organization_id == rule.organization_id
    ):
        assigned_membership = rule.assigned_membership

    return assigned_team, assigned_membership


def compute_alert_group_key(
    *,
    rule: AlertRule,
    service: Service,
    environment: Environment | None,
    attributes: dict[str, Any] | None = None,
    resource_attributes: dict[str, Any] | None = None,
) -> str:
    """Compute a deterministic group key for alert clustering and UI display."""
    grouping_cfg = rule.grouping_config if isinstance(rule.grouping_config, dict) else {}
    explicit_key = grouping_cfg.get("group_key")
    parts: list[str] = []
    if explicit_key:
        parts.append(str(explicit_key))
    else:
        env_part = environment.slug if environment is not None else "all"
        parts.append(f"{service.slug}:{env_part}:{rule.monitoring_module}")

    cond_cfg = rule.condition_config if isinstance(rule.condition_config, dict) else {}
    dims = grouping_cfg.get("correlation_dimensions") or cond_cfg.get("correlation_dimensions") or []
    if dims:
        attrs = attributes if isinstance(attributes, dict) else {}
        res_attrs = resource_attributes if isinstance(resource_attributes, dict) else {}
        for dim in dims:
            val = attrs.get(dim, res_attrs.get(dim, "_missing_"))
            parts.append(f"{dim}={val}")

    joined = "|".join(parts)
    if len(joined) <= 128:
        return joined
    digest = hashlib.sha256(joined.encode("utf-8")).hexdigest()[:16]
    return f"{joined[:108]}#{digest}"


# ---------------------------------------------------------------------------
# Alert Suppression / Maintenance Windows
# ---------------------------------------------------------------------------


def _suppression_specificity_key(supp: AlertSuppressionRule) -> tuple[int, datetime]:
    score = 0
    if supp.rule_id is not None:
        score += 8
    if supp.environment_id is not None:
        score += 4
    if supp.service_id is not None:
        score += 2
    if supp.monitoring_module:
        score += 1
    return (-score, supp.created_at)


def find_active_suppression_for_signal(
    *,
    organization: Organization,
    service: Service,
    environment: Environment | None,
    rule: AlertRule | None,
    monitoring_module: str,
    severity: str,
    now: datetime | None = None,
) -> AlertSuppressionRule | None:
    """Return the most specific active non-expired suppression matching the signal, or None.

    Security guardrails:
    - Expired windows (`ends_at <= now`) NEVER suppress alerts.
    - Critical alerts are never suppressed unless `allow_critical_suppression=True`.
    - Critical security-module alerts cannot be suppressed by wildcard/non-security windows;
      they require an explicit security-scoped suppression rule with `allow_critical_suppression=True`.
    """
    ref = now or timezone.now()
    sev_rank = ALERT_SEVERITY_RANK.get(severity, ALERT_SEVERITY_RANK[LogEvent.Severity.ERROR])

    candidates = list(
        AlertSuppressionRule.objects.filter(
            organization=organization,
            is_revoked=False,
            starts_at__lte=ref,
            ends_at__gt=ref,
        )
        .filter(Q(service__isnull=True) | Q(service=service))
        .filter(
            Q(environment__isnull=True)
            | (Q(environment=environment) if environment is not None else Q(pk__isnull=True))
        )
        .filter(
            Q(rule__isnull=True)
            | (Q(rule=rule) if rule is not None else Q(pk__isnull=True))
        )
        .filter(Q(monitoring_module="") | Q(monitoring_module=monitoring_module))
    )
    if not candidates:
        return None

    candidates.sort(key=_suppression_specificity_key)
    for supp in candidates:
        max_rank = ALERT_SEVERITY_RANK.get(supp.max_severity, ALERT_SEVERITY_RANK[LogEvent.Severity.ERROR])
        if sev_rank > max_rank:
            continue
        if severity == LogEvent.Severity.CRITICAL and not supp.allow_critical_suppression:
            continue
        if (
            monitoring_module == CanonicalModule.SECURITY
            and severity == LogEvent.Severity.CRITICAL
            and supp.monitoring_module != CanonicalModule.SECURITY
        ):
            continue
        return supp
    return None


def list_suppression_rules(
    *,
    organization: Organization,
    actor: User,
    service_id: uuid.UUID | None = None,
    environment_id: uuid.UUID | None = None,
    include_expired: bool = True,
    include_revoked: bool = False,
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> list[AlertSuppressionRule]:
    """List AlertSuppressionRule windows visible to actor within organization."""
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
        AlertSuppressionRule.objects.select_related(
            "service",
            "environment",
            "rule",
            "created_by",
            "revoked_by",
        )
        .filter(organization=organization)
        .order_by("-starts_at", "-created_at")
    )
    if filter_service is not None:
        qs = qs.filter(Q(service=filter_service) | Q(service__isnull=True))
    if filter_env is not None:
        qs = qs.filter(Q(environment=filter_env) | Q(environment__isnull=True))
    if not include_revoked:
        qs = qs.filter(is_revoked=False)
    if not include_expired:
        qs = qs.filter(ends_at__gt=timezone.now())

    rules = list(qs)
    perm_cache: dict[tuple[uuid.UUID | None, uuid.UUID | None], bool] = {}

    def _can_view(supp: AlertSuppressionRule) -> bool:
        key = (supp.service_id, supp.environment_id)
        allowed = perm_cache.get(key)
        if allowed is None:
            allowed = has_permission(
                actor,
                "alert_rules.view",
                organization,
                resource=supp.service,
                environment=supp.environment,
                resource_access_policy=resource_access_policy,
            )
            perm_cache[key] = allowed
        return allowed

    visible = [supp for supp in rules if _can_view(supp)]
    if not visible:
        if filter_env is not None:
            require_permission(
                actor,
                "alert_rules.view",
                organization,
                resource=filter_env.service,
                environment=filter_env,
                resource_access_policy=resource_access_policy,
            )
        elif filter_service is not None:
            allowed_svc = has_permission(
                actor,
                "alert_rules.view",
                organization,
                resource=filter_service,
                resource_access_policy=resource_access_policy,
            ) or any(
                has_permission(
                    actor,
                    "alert_rules.view",
                    organization,
                    resource=filter_service,
                    environment=env,
                    resource_access_policy=resource_access_policy,
                )
                for env in Environment.objects.filter(service=filter_service)
            )
            if not allowed_svc:
                raise PermissionDenied(
                    detail="Missing required permission 'alert_rules.view'.",
                    code="permission_denied",
                )
        else:
            allowed_org = has_permission(
                actor,
                "alert_rules.view",
                organization,
                resource_access_policy=resource_access_policy,
            ) or any(
                has_permission(
                    actor,
                    "alert_rules.view",
                    organization,
                    resource=svc,
                    resource_access_policy=resource_access_policy,
                )
                for svc in Service.objects.filter(organization=organization)
            ) or any(
                has_permission(
                    actor,
                    "alert_rules.view",
                    organization,
                    resource=env.service,
                    environment=env,
                    resource_access_policy=resource_access_policy,
                )
                for env in Environment.objects.select_related("service").filter(
                    service__organization=organization
                )
            )
            if not allowed_org:
                raise PermissionDenied(
                    detail="Missing required permission 'alert_rules.view'.",
                    code="permission_denied",
                )
    return visible


def create_suppression_rule(
    *,
    organization: Organization,
    actor: User,
    name: str,
    description: str = "",
    service_id: uuid.UUID | None = None,
    environment_id: uuid.UUID | None = None,
    rule_id: uuid.UUID | None = None,
    monitoring_module: str = "",
    max_severity: str = LogEvent.Severity.ERROR,
    allow_critical_suppression: bool = False,
    starts_at: datetime,
    ends_at: datetime,
    reason: str = "",
    correlation_id: str = "",
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> AlertSuppressionRule:
    """Create a validated, RBAC-checked maintenance/suppression window."""
    try:
        with transaction.atomic():
            Organization.objects.select_for_update(no_key=True).get(pk=organization.pk)
            service: Service | None = None
            environment: Environment | None = None
            rule: AlertRule | None = None

            if rule_id is not None:
                rule = (
                    AlertRule.objects.select_related("service", "environment")
                    .filter(organization=organization, pk=rule_id)
                    .first()
                )
                if rule is None:
                    raise Http404("Alert rule not found.")
                service = rule.service
                if rule.environment_id is not None:
                    environment = rule.environment

            if service_id is not None:
                found_svc = Service.objects.filter(organization=organization, pk=service_id).first()
                if found_svc is None:
                    raise Http404("Service not found.")
                if service is not None and service.id != found_svc.id:
                    raise ValidationError(
                        {"service_id": ["Specified service_id does not match the target rule's service."]}
                    )
                service = found_svc

            if environment_id is not None:
                found_env = (
                    Environment.objects.select_related("service")
                    .filter(pk=environment_id, service__organization=organization)
                    .first()
                )
                if found_env is None:
                    raise Http404("Environment not found.")
                if service is not None and found_env.service_id != service.id:
                    raise ValidationError(
                        {"environment_id": ["Environment does not belong to the specified service."]}
                    )
                if rule is not None and rule.environment_id is not None and rule.environment_id != found_env.id:
                    raise ValidationError(
                        {"environment_id": ["Environment does not match the target rule's environment."]}
                    )
                environment = found_env
                service = found_env.service

            actor_membership = require_permission(
                actor,
                "alert_rules.manage",
                organization,
                resource=service,
                environment=environment,
                require_operational=True,
                resource_access_policy=resource_access_policy,
            )

            normalized_mod = ""
            if monitoring_module and monitoring_module.strip():
                try:
                    normalized_mod = normalize_canonical_module_code(monitoring_module)
                except DjangoValidationError as exc:
                    _raise_drf_validation(exc)
                    raise

            supp = AlertSuppressionRule(
                organization=organization,
                name=name,
                description=description,
                service=service,
                environment=environment,
                rule=rule,
                monitoring_module=normalized_mod,
                max_severity=(max_severity or LogEvent.Severity.ERROR).strip().lower(),
                allow_critical_suppression=allow_critical_suppression,
                starts_at=starts_at,
                ends_at=ends_at,
                reason=reason,
                created_by=actor,
                created_by_membership=actor_membership,
            )
            try:
                supp.full_clean()
            except DjangoValidationError as exc:
                _raise_drf_validation(exc)
            supp.save()

            record_authorization_audit(
                organization=organization,
                actor=actor,
                action="alert_suppression.created",
                target_type="alert_suppression",
                target_id=supp.id,
                correlation_id=correlation_id,
                metadata={
                    "service_id": str(service.id) if service else None,
                    "environment_id": str(environment.id) if environment else None,
                    "rule_id": str(rule.id) if rule else None,
                    "monitoring_module": supp.monitoring_module or None,
                    "max_severity": supp.max_severity,
                    "allow_critical_suppression": supp.allow_critical_suppression,
                    "starts_at": supp.starts_at.isoformat(),
                    "ends_at": supp.ends_at.isoformat(),
                    "actor_membership_id": str(actor_membership.id),
                },
            )
            return supp
    except PermissionDenied as exc:
        _record_denied_if_active_member(
            organization=organization,
            actor=actor,
            action="alert_suppression.create_denied",
            target_type="environment" if environment_id else ("service" if service_id else "organization"),
            target_id=environment_id or service_id or organization.id,
            correlation_id=correlation_id,
            exc=exc,
        )
        raise


def revoke_suppression_rule(
    *,
    organization: Organization,
    actor: User,
    suppression_id: uuid.UUID,
    correlation_id: str = "",
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> AlertSuppressionRule:
    """Revoke an AlertSuppressionRule immediately."""
    try:
        with transaction.atomic():
            Organization.objects.select_for_update(no_key=True).get(pk=organization.pk)
            supp = (
                AlertSuppressionRule.objects.select_for_update(of=("self",), no_key=True)
                .select_related("service", "environment", "rule")
                .filter(organization=organization, pk=suppression_id)
                .first()
            )
            if supp is None:
                raise Http404("Alert suppression rule not found.")

            actor_membership = require_permission(
                actor,
                "alert_rules.manage",
                organization,
                resource=supp.service,
                environment=supp.environment,
                require_operational=True,
                resource_access_policy=resource_access_policy,
            )

            if supp.is_revoked:
                raise ValidationError(
                    {"is_revoked": ["Suppression rule is already revoked."]}
                )

            now = timezone.now()
            supp.is_revoked = True
            supp.revoked_at = now
            supp.revoked_by = actor
            supp.revoked_by_membership = actor_membership
            supp.save(
                update_fields=[
                    "is_revoked",
                    "revoked_at",
                    "revoked_by",
                    "revoked_by_membership",
                    "updated_at",
                ]
            )

            record_authorization_audit(
                organization=organization,
                actor=actor,
                action="alert_suppression.revoked",
                target_type="alert_suppression",
                target_id=supp.id,
                correlation_id=correlation_id,
                metadata={
                    "service_id": str(supp.service_id) if supp.service_id else None,
                    "environment_id": str(supp.environment_id) if supp.environment_id else None,
                    "actor_membership_id": str(actor_membership.id),
                },
            )
            return supp
    except PermissionDenied as exc:
        _record_denied_if_active_member(
            organization=organization,
            actor=actor,
            action="alert_suppression.revoke_denied",
            target_type="alert_suppression",
            target_id=suppression_id,
            correlation_id=correlation_id,
            exc=exc,
        )
        raise


# ---------------------------------------------------------------------------
# SLO Compliance, Service Health Evaluation & Overdue Escalation Sweeps
# ---------------------------------------------------------------------------


def _consecutive_prior_condition_met_count(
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
            metric_snapshot__scope_key=scope_key,
        )
        .order_by("-created_at", "-id")[:limit]
        .values_list("metric_snapshot", flat=True)
    )
    streak = 0
    for snap in rows:
        if not isinstance(snap, dict):
            continue
        if snap.get("condition_met") is True:
            streak += 1
            if streak >= limit:
                break
        else:
            break
    return streak


def _record_non_telemetry_evaluation(
    *,
    organization: Organization,
    rule: AlertRule,
    evaluation_source: str,
    alert: Alert | None,
    suppression_rule: AlertSuppressionRule | None,
    matched: bool,
    outcome: str,
    metric_snapshot: dict[str, Any],
) -> AlertRuleEvaluation:
    ev = AlertRuleEvaluation(
        organization=organization,
        rule=rule,
        evaluation_source=evaluation_source,
        alert=alert,
        suppression_rule=suppression_rule,
        matched=matched,
        outcome=outcome,
        metric_snapshot=metric_snapshot,
    )
    ev.full_clean()
    ev.save()
    return ev


def _handle_stateful_rule_match(
    *,
    locked_org: Organization,
    locked_svc: Service,
    locked_env: Environment | None,
    rule: AlertRule,
    evaluation_source: str,
    fingerprint: str,
    title: str,
    description: str,
    effective_severity: str,
    now: datetime,
    metrics: dict[str, Any],
) -> AlertRuleEvaluation:
    suppression = find_active_suppression_for_signal(
        organization=locked_org,
        service=locked_svc,
        environment=locked_env,
        rule=rule,
        monitoring_module=rule.monitoring_module,
        severity=effective_severity,
        now=now,
    )
    if suppression is not None:
        ev = _record_non_telemetry_evaluation(
            organization=locked_org,
            rule=rule,
            evaluation_source=evaluation_source,
            alert=None,
            suppression_rule=suppression,
            matched=True,
            outcome=AlertRuleEvaluation.Outcome.MAINTENANCE_SUPPRESSED,
            metric_snapshot={
                **metrics,
                "suppression_rule_id": str(suppression.id),
                "suppression_rule_name": suppression.name,
                "suppression_ends_at": suppression.ends_at.isoformat(),
            },
        )
        record_authorization_audit(
            organization=locked_org,
            actor=None,
            action="alert.maintenance_suppressed",
            target_type="alert_rule",
            target_id=rule.id,
            metadata={
                "rule_id": str(rule.id),
                "service_id": str(locked_svc.id),
                "environment_id": str(locked_env.id) if locked_env else None,
                "suppression_rule_id": str(suppression.id),
                "suppression_name": suppression.name,
                "severity": effective_severity,
            },
        )
        return ev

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
        if active_alert.status == Alert.Status.SNOOZED:
            if active_alert.snoozed_until is not None and active_alert.snoozed_until > now:
                Alert.objects.filter(pk=active_alert.pk).update(
                    occurrence_count=F("occurrence_count") + 1,
                    last_detected_at=now,
                    severity=max_alert_severity(active_alert.severity, effective_severity),
                    description=description,
                    updated_at=now,
                )
                active_alert.refresh_from_db()
                return _record_non_telemetry_evaluation(
                    organization=locked_org,
                    rule=rule,
                    evaluation_source=evaluation_source,
                    alert=active_alert,
                    suppression_rule=None,
                    matched=True,
                    outcome=AlertRuleEvaluation.Outcome.SNOOZE_SUPPRESSED,
                    metric_snapshot=metrics,
                )
            # Snooze expired -> auto-reopen
            Alert.objects.filter(pk=active_alert.pk).update(
                status=Alert.Status.REOPENED,
                reopened_at=now,
                snoozed_until=None,
                occurrence_count=F("occurrence_count") + 1,
                last_detected_at=now,
                last_notified_at=now,
                severity=max_alert_severity(active_alert.severity, effective_severity),
                description=description,
                updated_at=now,
            )
            active_alert.refresh_from_db()
            ev = _record_non_telemetry_evaluation(
                organization=locked_org,
                rule=rule,
                evaluation_source=evaluation_source,
                alert=active_alert,
                suppression_rule=None,
                matched=True,
                outcome=AlertRuleEvaluation.Outcome.REOPENED_ALERT,
                metric_snapshot=metrics,
            )
            correlate_alert_to_incident(
                alert=active_alert,
                rule=rule,
                triggered_at=now,
                in_cooldown=False,
            )
            record_authorization_audit(
                organization=locked_org,
                actor=None,
                action="alert.snooze_expired_reopened",
                target_type="alert",
                target_id=active_alert.id,
                metadata={"rule_id": str(rule.id), "service_id": str(locked_svc.id)},
            )
            return ev

        in_cooldown = bool(
            rule.cooldown_seconds > 0
            and active_alert.last_notified_at is not None
            and (now - active_alert.last_notified_at) < timedelta(seconds=rule.cooldown_seconds)
        )
        upd_kwargs: dict[str, Any] = {
            "occurrence_count": F("occurrence_count") + 1,
            "last_detected_at": now,
            "severity": max_alert_severity(active_alert.severity, effective_severity),
            "description": description,
            "updated_at": now,
        }
        if not in_cooldown:
            upd_kwargs["last_notified_at"] = now
        Alert.objects.filter(pk=active_alert.pk).update(**upd_kwargs)
        active_alert.refresh_from_db()
        ev = _record_non_telemetry_evaluation(
            organization=locked_org,
            rule=rule,
            evaluation_source=evaluation_source,
            alert=active_alert,
            suppression_rule=None,
            matched=True,
            outcome=(
                AlertRuleEvaluation.Outcome.COOLDOWN_SUPPRESSED
                if in_cooldown
                else AlertRuleEvaluation.Outcome.UPDATED_ALERT
            ),
            metric_snapshot=metrics,
        )
        correlate_alert_to_incident(
            alert=active_alert,
            rule=rule,
            triggered_at=now,
            in_cooldown=in_cooldown,
        )
        return ev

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
        Alert.objects.filter(pk=resolved_alert.pk).update(
            status=Alert.Status.REOPENED,
            severity=max_alert_severity(resolved_alert.severity, effective_severity),
            description=description,
            reopened_at=now,
            reopened_by=None,
            reopened_by_membership=None,
            occurrence_count=F("occurrence_count") + 1,
            last_detected_at=now,
            last_notified_at=now,
            updated_at=now,
        )
        resolved_alert.refresh_from_db()
        ev = _record_non_telemetry_evaluation(
            organization=locked_org,
            rule=rule,
            evaluation_source=evaluation_source,
            alert=resolved_alert,
            suppression_rule=None,
            matched=True,
            outcome=AlertRuleEvaluation.Outcome.REOPENED_ALERT,
            metric_snapshot=metrics,
        )
        correlate_alert_to_incident(
            alert=resolved_alert,
            rule=rule,
            triggered_at=now,
            in_cooldown=False,
        )
        record_authorization_audit(
            organization=locked_org,
            actor=None,
            action="alert.reopened",
            target_type="alert",
            target_id=resolved_alert.id,
            metadata={"rule_id": str(rule.id), "service_id": str(locked_svc.id)},
        )
        return ev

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
            return _record_non_telemetry_evaluation(
                organization=locked_org,
                rule=rule,
                evaluation_source=evaluation_source,
                alert=resolved_alert,
                suppression_rule=None,
                matched=True,
                outcome=AlertRuleEvaluation.Outcome.RESOLVED_RETAINED,
                metric_snapshot=metrics,
            )

    assigned_team, assigned_membership = resolve_rule_initial_routing(
        rule=rule,
        service=locked_svc,
    )
    group_key = compute_alert_group_key(
        rule=rule,
        service=locked_svc,
        environment=locked_env,
    )
    new_alert = Alert(
        organization=locked_org,
        service=locked_svc,
        environment=locked_env,
        rule=rule,
        monitoring_module=rule.monitoring_module,
        title=title[:200],
        description=description,
        severity=effective_severity,
        status=Alert.Status.OPEN,
        first_detected_at=now,
        last_detected_at=now,
        last_notified_at=now,
        occurrence_count=1,
        fingerprint=fingerprint,
        group_key=group_key,
        assigned_team=assigned_team,
        assigned_membership=assigned_membership,
    )
    try:
        new_alert.full_clean()
        with transaction.atomic():
            new_alert.save()
        created = True
    except IntegrityError:
        created = False
        new_alert = Alert.objects.select_for_update(of=("self",), no_key=True).get(
            organization=locked_org,
            service=locked_svc,
            fingerprint=fingerprint,
            status__in=Alert.ACTIVE_STATUSES,
        )

    if not created:
        Alert.objects.filter(pk=new_alert.pk).update(
            occurrence_count=F("occurrence_count") + 1,
            last_detected_at=now,
            updated_at=now,
        )
        new_alert.refresh_from_db()
        return _record_non_telemetry_evaluation(
            organization=locked_org,
            rule=rule,
            evaluation_source=evaluation_source,
            alert=new_alert,
            suppression_rule=None,
            matched=True,
            outcome=AlertRuleEvaluation.Outcome.UPDATED_ALERT,
            metric_snapshot=metrics,
        )

    ev = _record_non_telemetry_evaluation(
        organization=locked_org,
        rule=rule,
        evaluation_source=evaluation_source,
        alert=new_alert,
        suppression_rule=None,
        matched=True,
        outcome=AlertRuleEvaluation.Outcome.CREATED_ALERT,
        metric_snapshot=metrics,
    )
    correlate_alert_to_incident(
        alert=new_alert,
        rule=rule,
        triggered_at=now,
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
            "environment_id": str(locked_env.id) if locked_env else None,
            "severity": new_alert.severity,
            "evaluation_source": evaluation_source,
            "assigned_team_id": str(assigned_team.id) if assigned_team else None,
        },
    )
    return ev


def _handle_stateful_rule_recovery(
    *,
    locked_org: Organization,
    locked_svc: Service,
    rule: AlertRule,
    evaluation_source: str,
    fingerprint: str,
    recovery_reason: str,
    now: datetime,
    metrics: dict[str, Any],
) -> AlertRuleEvaluation:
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
        Alert.objects.filter(pk=active_alert.pk).update(
            status=Alert.Status.RESOLVED,
            resolved_at=now,
            snoozed_until=None,
            description=recovery_reason,
            updated_at=now,
        )
        active_alert.refresh_from_db()
        record_authorization_audit(
            organization=locked_org,
            actor=None,
            action="alert.auto_resolved",
            target_type="alert",
            target_id=active_alert.id,
            metadata={
                "rule_id": str(rule.id),
                "service_id": str(locked_svc.id),
                "evaluation_source": evaluation_source,
            },
        )
        return _record_non_telemetry_evaluation(
            organization=locked_org,
            rule=rule,
            evaluation_source=evaluation_source,
            alert=active_alert,
            suppression_rule=None,
            matched=False,
            outcome=AlertRuleEvaluation.Outcome.AUTO_RESOLVED,
            metric_snapshot=metrics,
        )

    return _record_non_telemetry_evaluation(
        organization=locked_org,
        rule=rule,
        evaluation_source=evaluation_source,
        alert=None,
        suppression_rule=None,
        matched=False,
        outcome=AlertRuleEvaluation.Outcome.NOT_MATCHED,
        metric_snapshot=metrics,
    )


def _compute_slo_alert_fingerprint(*, rule: AlertRule, slo: ServiceLevelObjective) -> str:
    basis = {
        "v": 1,
        "org": str(rule.organization_id),
        "svc": str(rule.service_id),
        "env": str(slo.environment_id or ""),
        "rule": str(rule.id),
        "slo": str(slo.id),
        "rule_type": rule.rule_type,
    }
    canonical = json.dumps(basis, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _compute_service_health_fingerprint(*, rule: AlertRule, service: Service) -> str:
    basis = {
        "v": 1,
        "org": str(rule.organization_id),
        "svc": str(service.id),
        "env": str(rule.environment_id or ""),
        "rule": str(rule.id),
        "rule_type": rule.rule_type,
    }
    canonical = json.dumps(basis, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _escalate_overdue_alerts_in_org(
    *,
    organization: Organization,
    now: datetime,
    service_id: uuid.UUID | None = None,
    rule_id: uuid.UUID | None = None,
) -> int:
    """Deterministically advance escalation_level on overdue unacknowledged active alerts."""
    qs = Alert.objects.select_related("rule", "service", "assigned_team", "assigned_membership").filter(
        organization=organization,
        status__in=[Alert.Status.OPEN, Alert.Status.REOPENED],
    )
    if service_id is not None:
        qs = qs.filter(service_id=service_id)
    if rule_id is not None:
        qs = qs.filter(rule_id=rule_id)

    escalated_count = 0
    for alert_candidate in list(qs):
        routing_cfg = (
            alert_candidate.rule.routing_config
            if isinstance(alert_candidate.rule.routing_config, dict)
            else {}
        )
        esc_minutes = routing_cfg.get("escalate_after_minutes")
        if not isinstance(esc_minutes, int) or esc_minutes <= 0:
            continue
        max_level = int(routing_cfg.get("max_escalation_level", 3))
        if alert_candidate.escalation_level >= max_level:
            continue

        ref_ts = alert_candidate.last_escalated_at or alert_candidate.first_detected_at
        if (now - ref_ts) < timedelta(minutes=esc_minutes):
            continue

        with transaction.atomic():
            locked = (
                Alert.objects.select_for_update(of=("self",), no_key=True)
                .select_related("rule", "service")
                .filter(pk=alert_candidate.pk)
                .first()
            )
            if (
                locked is None
                or locked.status not in {Alert.Status.OPEN, Alert.Status.REOPENED}
                or locked.escalation_level >= max_level
            ):
                continue

            next_level = min(locked.escalation_level + 1, max_level)
            upd: dict[str, Any] = {
                "escalation_level": next_level,
                "last_escalated_at": now,
                "updated_at": now,
            }
            esc_team_id = routing_cfg.get("escalation_team_id")
            if esc_team_id:
                esc_team = Team.objects.filter(organization=organization, pk=esc_team_id).first()
                if esc_team is not None:
                    upd["assigned_team"] = esc_team
            esc_mem_id = routing_cfg.get("escalation_membership_id")
            if esc_mem_id:
                esc_mem = OrganizationMembership.objects.filter(
                    organization=organization,
                    pk=esc_mem_id,
                    status=OrganizationMembership.Status.ACTIVE,
                ).first()
                if esc_mem is not None and has_permission(
                    esc_mem.user,
                    "alerts.view",
                    organization,
                    resource=locked.service,
                    environment=locked.environment,
                ):
                    upd["assigned_membership"] = esc_mem

            Alert.objects.filter(pk=locked.pk).update(**upd)
            record_authorization_audit(
                organization=organization,
                actor=None,
                action="alert.auto_escalated",
                target_type="alert",
                target_id=locked.id,
                metadata={
                    "rule_id": str(locked.rule_id),
                    "service_id": str(locked.service_id),
                    "previous_level": locked.escalation_level,
                    "new_level": next_level,
                },
            )
            escalated_count += 1
    return escalated_count


def evaluate_organization_alert_rules(
    *,
    organization: Organization,
    actor: User,
    rule_id: uuid.UUID | None = None,
    service_id: uuid.UUID | None = None,
    evaluated_at: datetime | None = None,
    correlation_id: str = "",
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> dict[str, Any]:
    """Evaluate active SLO compliance, SLO burn rate, and service health rules + overdue escalations.

    Strict invariants:
    - Enforces RBAC (`alert_rules.manage` or `alerts.manage` on each rule's scope when invoked via API).
    - Missing, insufficient, or unsupported telemetry ALWAYS records `INSUFFICIENT_TELEMETRY`
      and NEVER creates false alerts or falsely resolves active alerts.
    - Respects active non-expired `AlertSuppressionRule` windows and `SNOOZED` alerts.
    """
    membership = OrganizationMembership.objects.filter(
        organization=organization,
        user=actor,
        status=OrganizationMembership.Status.ACTIVE,
    ).first()
    if membership is None:
        raise Http404("Organization not found.")

    if not organization.is_operational:
        raise ValidationError(
            {"organization": ["Organization is not operational."]}
        )

    filter_service: Service | None = None
    if service_id is not None:
        filter_service = Service.objects.filter(organization=organization, pk=service_id).first()
        if filter_service is None:
            raise Http404("Service not found.")

    target_rule_types = [
        AlertRule.RuleType.SLO_COMPLIANCE,
        AlertRule.RuleType.SLO_BURN_RATE,
        AlertRule.RuleType.SERVICE_HEALTH,
    ]
    qs = (
        AlertRule.objects.select_related("service", "environment", "owner_team", "assigned_membership")
        .filter(
            organization=organization,
            is_enabled=True,
            is_archived=False,
            rule_type__in=target_rule_types,
        )
        .order_by("created_at")
    )
    if filter_service is not None:
        qs = qs.filter(service=filter_service)
    if rule_id is not None:
        single_rule = (
            AlertRule.objects.select_related("service", "environment")
            .filter(organization=organization, pk=rule_id)
            .first()
        )
        if single_rule is None:
            raise Http404("Alert rule not found.")
        allowed_single = has_permission(
            actor,
            "alert_rules.manage",
            organization,
            resource=single_rule.service,
            environment=single_rule.environment,
            require_operational=True,
            resource_access_policy=resource_access_policy,
        ) or has_permission(
            actor,
            "alerts.manage",
            organization,
            resource=single_rule.service,
            environment=single_rule.environment,
            require_operational=True,
            resource_access_policy=resource_access_policy,
        )
        if not allowed_single:
            raise PermissionDenied(
                detail="Missing required permission to evaluate alert rule.",
                code="permission_denied",
            )
        qs = qs.filter(pk=single_rule.pk)

    candidate_rules = list(qs)
    authorized_rules: list[AlertRule] = []
    for r in candidate_rules:
        if has_permission(
            actor,
            "alert_rules.manage",
            organization,
            resource=r.service,
            environment=r.environment,
            require_operational=True,
            resource_access_policy=resource_access_policy,
        ) or has_permission(
            actor,
            "alerts.manage",
            organization,
            resource=r.service,
            environment=r.environment,
            require_operational=True,
            resource_access_policy=resource_access_policy,
        ):
            authorized_rules.append(r)

    if rule_id is None and not authorized_rules:
        # Check caller has at least org/service-level manage permission when empty
        has_any_perm = (
            has_permission(
                actor,
                "alert_rules.manage",
                organization,
                resource=filter_service,
                require_operational=True,
                resource_access_policy=resource_access_policy,
            )
            or has_permission(
                actor,
                "alerts.manage",
                organization,
                resource=filter_service,
                require_operational=True,
                resource_access_policy=resource_access_policy,
            )
            or any(
                has_permission(
                    actor,
                    "alert_rules.manage",
                    organization,
                    resource=svc,
                    require_operational=True,
                    resource_access_policy=resource_access_policy,
                )
                or has_permission(
                    actor,
                    "alerts.manage",
                    organization,
                    resource=svc,
                    require_operational=True,
                    resource_access_policy=resource_access_policy,
                )
                for svc in (
                    [filter_service]
                    if filter_service is not None
                    else Service.objects.filter(organization=organization)
                )
            )
        )
        if not has_any_perm:
            raise PermissionDenied(
                detail="Missing required permission 'alert_rules.manage' or 'alerts.manage'.",
                code="permission_denied",
            )

    now = evaluated_at or timezone.now()
    evaluations: list[AlertRuleEvaluation] = []

    authorized_rules.sort(
        key=lambda r: (1 if r.rule_type == AlertRule.RuleType.SERVICE_HEALTH else 0, r.created_at)
    )
    for candidate in authorized_rules:
        with transaction.atomic():
            locked_org = Organization.objects.select_for_update(no_key=True).get(pk=organization.pk)
            locked_svc = Service.objects.select_for_update(no_key=True).get(pk=candidate.service_id)
            locked_env = (
                Environment.objects.select_for_update(no_key=True).get(pk=candidate.environment_id)
                if candidate.environment_id is not None
                else None
            )
            rule = (
                AlertRule.objects.select_for_update(of=("self",), no_key=True)
                .select_related("owner_team", "assigned_membership")
                .filter(pk=candidate.pk)
                .first()
            )
            if rule is None or not rule.is_enabled or rule.is_archived:
                continue
            if not locked_org.is_operational or locked_svc.is_archived:
                continue
            if locked_env is not None and locked_env.is_archived:
                continue
            if not default_module_active_checker(locked_org, rule.monitoring_module):
                continue
            if not default_service_module_active_checker(locked_svc, rule.monitoring_module):
                continue

            cfg = rule.condition_config or {}

            if rule.rule_type in {
                AlertRule.RuleType.SLO_COMPLIANCE,
                AlertRule.RuleType.SLO_BURN_RATE,
            }:
                slo_qs = ServiceLevelObjective.objects.select_related("environment").filter(
                    organization=locked_org,
                    service=locked_svc,
                    status=ServiceLevelObjective.Status.ACTIVE,
                )
                if cfg.get("slo_id"):
                    slo_qs = slo_qs.filter(pk=cfg["slo_id"])
                elif locked_env is not None:
                    slo_qs = slo_qs.filter(environment=locked_env)

                slos = list(slo_qs)
                if not slos:
                    ev = _record_non_telemetry_evaluation(
                        organization=locked_org,
                        rule=rule,
                        evaluation_source=AlertRuleEvaluation.EvaluationSource.SLO_EVALUATION,
                        alert=None,
                        suppression_rule=None,
                        matched=False,
                        outcome=AlertRuleEvaluation.Outcome.INSUFFICIENT_TELEMETRY,
                        metric_snapshot={
                            "rule_type": rule.rule_type,
                            "reason": "no_matching_active_slo",
                            "condition_met": False,
                        },
                    )
                    evaluations.append(ev)
                    continue

                for slo in slos:
                    calc = compute_slo_evaluation(slo=slo, evaluated_at=now)
                    fp = _compute_slo_alert_fingerprint(rule=rule, slo=slo)
                    scope_key = f"slo:{slo.id}"
                    min_events = int(cfg.get("min_events", 1))
                    if (
                        calc.data_status in _UNVERIFIED_SLO_STATUSES
                        or calc.total_events < min_events
                    ):
                        ev = _record_non_telemetry_evaluation(
                            organization=locked_org,
                            rule=rule,
                            evaluation_source=AlertRuleEvaluation.EvaluationSource.SLO_EVALUATION,
                            alert=None,
                            suppression_rule=None,
                            matched=False,
                            outcome=AlertRuleEvaluation.Outcome.INSUFFICIENT_TELEMETRY,
                            metric_snapshot={
                                "rule_type": rule.rule_type,
                                "scope_key": scope_key,
                                "slo_id": str(slo.id),
                                "data_status": calc.data_status,
                                "total_events": calc.total_events,
                                "min_events": min_events,
                                "condition_met": False,
                            },
                        )
                        evaluations.append(ev)
                        continue

                    if rule.rule_type == AlertRule.RuleType.SLO_COMPLIANCE:
                        breach_statuses = set(cfg.get("breach_statuses") or ["breaching", "exhausted"])
                        target_sli_min = cfg.get("target_sli_min")
                        sli_below_min = bool(
                            target_sli_min is not None
                            and calc.sli_value is not None
                            and float(calc.sli_value) < float(target_sli_min)
                        )
                        raw_matched = (calc.data_status in breach_statuses) or sli_below_min
                        needed_consecutive = int(cfg.get("consecutive_breaches", 1))
                    else:
                        burn_thr = float(cfg.get("burn_rate_threshold", 2.0))
                        observed_burn = max(
                            [float(v) for v in (calc.burn_rate, calc.short_window_burn_rate) if v is not None]
                            or [0.0]
                        )
                        raw_matched = bool(calc.breaching_burn_rate or observed_burn >= burn_thr)
                        needed_consecutive = 1

                    metrics_snap = {
                        "rule_type": rule.rule_type,
                        "scope_key": scope_key,
                        "slo_id": str(slo.id),
                        "slo_name": slo.name,
                        "data_status": calc.data_status,
                        "sli_value": calc.sli_value,
                        "burn_rate": calc.burn_rate,
                        "short_window_burn_rate": calc.short_window_burn_rate,
                        "total_events": calc.total_events,
                        "condition_met": raw_matched,
                    }

                    if raw_matched:
                        prior_streak = _consecutive_prior_condition_met_count(
                            rule=rule,
                            scope_key=scope_key,
                            limit=max(needed_consecutive - 1, 0),
                        )
                        if (prior_streak + 1) < needed_consecutive:
                            ev = _record_non_telemetry_evaluation(
                                organization=locked_org,
                                rule=rule,
                                evaluation_source=AlertRuleEvaluation.EvaluationSource.SLO_EVALUATION,
                                alert=None,
                                suppression_rule=None,
                                matched=False,
                                outcome=AlertRuleEvaluation.Outcome.NOT_MATCHED,
                                metric_snapshot={
                                    **metrics_snap,
                                    "consecutive_breaches_seen": prior_streak + 1,
                                    "consecutive_breaches_required": needed_consecutive,
                                },
                            )
                            evaluations.append(ev)
                            continue

                        eff_sev = (
                            max_alert_severity(rule.severity, LogEvent.Severity.CRITICAL)
                            if calc.data_status == SLOEvaluationSnapshot.DataStatus.EXHAUSTED
                            else rule.severity
                        )
                        ev = _handle_stateful_rule_match(
                            locked_org=locked_org,
                            locked_svc=locked_svc,
                            locked_env=slo.environment or locked_env,
                            rule=rule,
                            evaluation_source=AlertRuleEvaluation.EvaluationSource.SLO_EVALUATION,
                            fingerprint=fp,
                            title=f"[{locked_svc.slug}] {rule.name}: {slo.name}",
                            description=calc.status_reason,
                            effective_severity=eff_sev,
                            now=now,
                            metrics=metrics_snap,
                        )
                        evaluations.append(ev)
                    else:
                        ev = _handle_stateful_rule_recovery(
                            locked_org=locked_org,
                            locked_svc=locked_svc,
                            rule=rule,
                            evaluation_source=AlertRuleEvaluation.EvaluationSource.SLO_EVALUATION,
                            fingerprint=fp,
                            recovery_reason=f"Recovered: {calc.status_reason}",
                            now=now,
                            metrics=metrics_snap,
                        )
                        evaluations.append(ev)

            elif rule.rule_type == AlertRule.RuleType.SERVICE_HEALTH:
                health_map = compute_services_health_map(
                    organization=locked_org,
                    services=[locked_svc],
                    telemetry_lookback_days=7,
                    actor=None,
                    exclude_rule_ids={rule.id},
                )
                summary = health_map.get(locked_svc.id)
                scope_key = f"svc_health:{locked_svc.id}"
                if summary is None or summary.health_status == "unknown":
                    ev = _record_non_telemetry_evaluation(
                        organization=locked_org,
                        rule=rule,
                        evaluation_source=AlertRuleEvaluation.EvaluationSource.SERVICE_HEALTH,
                        alert=None,
                        suppression_rule=None,
                        matched=False,
                        outcome=AlertRuleEvaluation.Outcome.INSUFFICIENT_TELEMETRY,
                        metric_snapshot={
                            "rule_type": rule.rule_type,
                            "scope_key": scope_key,
                            "health_status": summary.health_status if summary else "unknown",
                            "condition_met": False,
                        },
                    )
                    evaluations.append(ev)
                    continue

                targets = set(cfg.get("target_health_statuses") or ["degraded"])
                include_upstream = bool(cfg.get("include_upstream_degradation", False))
                upstream_degraded_names: list[str] = []
                if include_upstream:
                    upstream_svcs = [
                        dep.target_service
                        for dep in ServiceDependency.objects.select_related("target_service").filter(
                            source_service=locked_svc,
                            target_service__organization=locked_org,
                            status=ServiceDependency.Status.ACTIVE,
                        )
                    ]
                    if upstream_svcs:
                        up_map = compute_services_health_map(
                            organization=locked_org,
                            services=upstream_svcs,
                            telemetry_lookback_days=7,
                            actor=None,
                        )
                        for up_svc in upstream_svcs:
                            up_h = up_map.get(up_svc.id)
                            if up_h and up_h.health_status in targets:
                                upstream_degraded_names.append(up_svc.slug)

                raw_matched = (summary.health_status in targets) or bool(upstream_degraded_names)
                needed_checks = int(cfg.get("consecutive_checks", 1))
                fp = _compute_service_health_fingerprint(rule=rule, service=locked_svc)
                metrics_snap = {
                    "rule_type": rule.rule_type,
                    "scope_key": scope_key,
                    "health_status": summary.health_status,
                    "health_reasons": summary.health_reasons,
                    "upstream_degraded": upstream_degraded_names,
                    "condition_met": raw_matched,
                }

                if raw_matched:
                    prior_streak = _consecutive_prior_condition_met_count(
                        rule=rule,
                        scope_key=scope_key,
                        limit=max(needed_checks - 1, 0),
                    )
                    if (prior_streak + 1) < needed_checks:
                        ev = _record_non_telemetry_evaluation(
                            organization=locked_org,
                            rule=rule,
                            evaluation_source=AlertRuleEvaluation.EvaluationSource.SERVICE_HEALTH,
                            alert=None,
                            suppression_rule=None,
                            matched=False,
                            outcome=AlertRuleEvaluation.Outcome.NOT_MATCHED,
                            metric_snapshot={
                                **metrics_snap,
                                "consecutive_checks_seen": prior_streak + 1,
                                "consecutive_checks_required": needed_checks,
                            },
                        )
                        evaluations.append(ev)
                        continue

                    reasons_text = "; ".join(summary.health_reasons) if summary.health_reasons else summary.health_status
                    if upstream_degraded_names:
                        reasons_text = (
                            f"{reasons_text} | Degraded upstream: {', '.join(upstream_degraded_names)}"
                        )
                    eff_sev = (
                        max_alert_severity(rule.severity, LogEvent.Severity.CRITICAL)
                        if summary.health_status == "degraded"
                        else rule.severity
                    )
                    ev = _handle_stateful_rule_match(
                        locked_org=locked_org,
                        locked_svc=locked_svc,
                        locked_env=locked_env,
                        rule=rule,
                        evaluation_source=AlertRuleEvaluation.EvaluationSource.SERVICE_HEALTH,
                        fingerprint=fp,
                        title=f"[{locked_svc.slug}] Service Health {summary.health_status.upper()}: {rule.name}",
                        description=reasons_text,
                        effective_severity=eff_sev,
                        now=now,
                        metrics=metrics_snap,
                    )
                    evaluations.append(ev)
                elif summary.health_status == "healthy":
                    ev = _handle_stateful_rule_recovery(
                        locked_org=locked_org,
                        locked_svc=locked_svc,
                        rule=rule,
                        evaluation_source=AlertRuleEvaluation.EvaluationSource.SERVICE_HEALTH,
                        fingerprint=fp,
                        recovery_reason=f"Recovered: service '{locked_svc.slug}' returned to healthy.",
                        now=now,
                        metrics=metrics_snap,
                    )
                    evaluations.append(ev)
                else:
                    ev = _record_non_telemetry_evaluation(
                        organization=locked_org,
                        rule=rule,
                        evaluation_source=AlertRuleEvaluation.EvaluationSource.SERVICE_HEALTH,
                        alert=None,
                        suppression_rule=None,
                        matched=False,
                        outcome=AlertRuleEvaluation.Outcome.NOT_MATCHED,
                        metric_snapshot=metrics_snap,
                    )
                    evaluations.append(ev)

    escalated_alerts = _escalate_overdue_alerts_in_org(
        organization=organization,
        now=now,
        service_id=service_id,
        rule_id=rule_id,
    )

    if evaluations or escalated_alerts:
        record_authorization_audit(
            organization=organization,
            actor=actor,
            action="alert_rules.evaluated",
            target_type="organization",
            target_id=organization.id,
            correlation_id=correlation_id,
            metadata={
                "rules_evaluated": len(authorized_rules),
                "evaluation_records_created": len(evaluations),
                "escalated_alerts": escalated_alerts,
            },
        )

    outcome_counts: dict[str, int] = {}
    for ev in evaluations:
        outcome_counts[ev.outcome] = outcome_counts.get(ev.outcome, 0) + 1

    return {
        "evaluated_at": now.isoformat(),
        "rules_evaluated": len(authorized_rules),
        "evaluations_count": len(evaluations),
        "escalated_alerts_count": escalated_alerts,
        "outcome_counts": outcome_counts,
    }


# ---------------------------------------------------------------------------
# Alert Evaluation History & RBAC-Safe Alert Grouping
# ---------------------------------------------------------------------------


def list_alert_evaluations(
    *,
    organization: Organization,
    actor: User,
    alert_id: uuid.UUID,
    limit: int = 50,
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> list[AlertRuleEvaluation]:
    """Return recent AlertRuleEvaluation history for a single authorized Alert."""
    alert = (
        Alert.objects.select_related("service", "environment")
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
    safe_limit = max(1, min(limit, 100))
    return list(
        AlertRuleEvaluation.objects.select_related(
            "rule",
            "suppression_rule",
            "log_event",
            "metric_point__series",
        )
        .filter(organization=organization, alert=alert)
        .order_by("-created_at")[:safe_limit]
    )


def build_alert_groups(
    *,
    organization: Organization,
    actor: User,
    visible_alerts: list[Alert],
    group_by: str = "service",
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> list[dict[str, Any]]:
    """Aggregate RBAC-filtered alerts into deterministic groups without leaking hidden objects.

    Supported `group_by` modes:
    - `service`
    - `dependency_cluster` (connected components over active ServiceDependency edges strictly
      within visible services so unauthorized services never merge or appear in clusters)
    - `incident` (only links incidents authorized by `incident.view` for actor)
    - `rule`
    - `group_key`
    """
    valid_modes = {"service", "dependency_cluster", "incident", "rule", "group_key"}
    mode = (group_by or "service").strip().lower()
    if mode not in valid_modes:
        raise ValidationError(
            {"group_by": [f"group_by must be one of: {', '.join(sorted(valid_modes))}."]}
        )

    if not visible_alerts:
        return []

    incident_perm_cache: dict[tuple[uuid.UUID | None, uuid.UUID | None], bool] = {}

    def _visible_incidents_for_alert(alert: Alert) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        links = sorted(
            alert.incident_links.all(),
            key=lambda lnk: (not lnk.is_primary, lnk.correlated_at),
        )
        for lnk in links:
            inc = lnk.incident
            if inc.organization_id != organization.id:
                continue
            key = (inc.service_id, inc.environment_id)
            allowed = incident_perm_cache.get(key)
            if allowed is None:
                allowed = has_permission(
                    actor,
                    "incident.view",
                    organization,
                    resource=inc.service,
                    environment=inc.environment,
                    resource_access_policy=resource_access_policy,
                )
                incident_perm_cache[key] = allowed
            if allowed:
                out.append(
                    {
                        "id": str(inc.id),
                        "title": inc.title,
                        "status": inc.status,
                        "priority": inc.priority,
                    }
                )
        return out

    cluster_for_service: dict[uuid.UUID, tuple[str, str, list[str]]] = {}
    if mode == "dependency_cluster":
        # Strictly restrict dependency graph vertices to services already visible via alerts
        # AND for which actor holds service.view or alerts.view so hidden services cannot leak.
        visible_services_by_id: dict[uuid.UUID, Service] = {
            a.service_id: a.service for a in visible_alerts
        }
        visible_svc_ids = set(visible_services_by_id.keys())
        adj: dict[uuid.UUID, set[uuid.UUID]] = defaultdict(set)
        for src_id, tgt_id in ServiceDependency.objects.filter(
            source_service__organization=organization,
            target_service__organization=organization,
            status=ServiceDependency.Status.ACTIVE,
            source_service_id__in=visible_svc_ids,
            target_service_id__in=visible_svc_ids,
        ).values_list("source_service_id", "target_service_id"):
            adj[src_id].add(tgt_id)
            adj[tgt_id].add(src_id)

        visited: set[uuid.UUID] = set()
        for svc_id in sorted(visible_svc_ids, key=lambda sid: visible_services_by_id[sid].slug):
            if svc_id in visited:
                continue
            comp: list[uuid.UUID] = []
            q: deque[uuid.UUID] = deque([svc_id])
            visited.add(svc_id)
            while q:
                cur = q.popleft()
                comp.append(cur)
                for nxt in adj.get(cur, set()):
                    if nxt not in visited:
                        visited.add(nxt)
                        q.append(nxt)
            comp_slugs = sorted(visible_services_by_id[sid].slug for sid in comp)
            cluster_id = f"cluster:{'+'.join(comp_slugs)}"
            cluster_title = (
                f"Dependency Cluster: {', '.join(comp_slugs)}"
                if len(comp_slugs) > 1
                else f"Service: {comp_slugs[0]}"
            )
            for sid in comp:
                cluster_for_service[sid] = (cluster_id, cluster_title, comp_slugs)

    grouped: dict[str, dict[str, Any]] = {}
    for alert in visible_alerts:
        vis_incs = _visible_incidents_for_alert(alert)
        if mode == "service":
            g_key = str(alert.service_id)
            g_title = f"{alert.service.name} ({alert.service.slug})"
            cluster_services = [alert.service.slug]
        elif mode == "dependency_cluster":
            g_key, g_title, cluster_services = cluster_for_service[alert.service_id]
        elif mode == "rule":
            g_key = str(alert.rule_id)
            g_title = f"{alert.rule.name} [{alert.rule.rule_type}]"
            cluster_services = [alert.service.slug]
        elif mode == "group_key":
            g_key = alert.group_key or f"{alert.service.slug}:{alert.rule_id}"
            g_title = g_key
            cluster_services = [alert.service.slug]
        else:  # incident
            if vis_incs:
                primary = vis_incs[0]
                g_key = f"incident:{primary['id']}"
                g_title = f"{primary['priority']} · {primary['title']} ({primary['status']})"
            else:
                g_key = f"uncorrelated:{alert.service_id}"
                g_title = f"Uncorrelated · {alert.service.slug}"
            cluster_services = [alert.service.slug]

        entry = grouped.get(g_key)
        if entry is None:
            entry = {
                "group_key": g_key,
                "group_by": mode,
                "title": g_title,
                "service_slugs": sorted(set(cluster_services)),
                "total_alerts": 0,
                "open_count": 0,
                "acknowledged_count": 0,
                "snoozed_count": 0,
                "resolved_count": 0,
                "total_occurrences": 0,
                "highest_severity": alert.severity,
                "latest_detected_at": alert.last_detected_at,
                "correlated_incidents": [],
                "_incident_ids_seen": set(),
                "alerts": [],
            }
            grouped[g_key] = entry

        entry["total_alerts"] += 1
        entry["total_occurrences"] += alert.occurrence_count
        if alert.status in {Alert.Status.OPEN, Alert.Status.REOPENED}:
            entry["open_count"] += 1
        elif alert.status == Alert.Status.ACKNOWLEDGED:
            entry["acknowledged_count"] += 1
        elif alert.status == Alert.Status.SNOOZED:
            entry["snoozed_count"] += 1
        elif alert.status == Alert.Status.RESOLVED:
            entry["resolved_count"] += 1

        entry["highest_severity"] = max_alert_severity(entry["highest_severity"], alert.severity)
        if alert.last_detected_at > entry["latest_detected_at"]:
            entry["latest_detected_at"] = alert.last_detected_at
        if alert.service.slug not in entry["service_slugs"]:
            entry["service_slugs"] = sorted(set(entry["service_slugs"] + [alert.service.slug]))
        for inc in vis_incs:
            if inc["id"] not in entry["_incident_ids_seen"]:
                entry["_incident_ids_seen"].add(inc["id"])
                entry["correlated_incidents"].append(inc)
        entry["alerts"].append(alert)

    result = list(grouped.values())
    for item in result:
        item.pop("_incident_ids_seen", None)
    result.sort(
        key=lambda g: (
            -ALERT_SEVERITY_RANK.get(g["highest_severity"], 0),
            -g["open_count"],
            -g["latest_detected_at"].timestamp(),
        )
    )
    return result
