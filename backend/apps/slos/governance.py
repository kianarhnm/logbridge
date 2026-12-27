"""L6 SLO Governance, Policy Revision History, Error Budget & Reliability Policy Engine.

Design invariants:
- Strictly advisory & non-destructive: policies NEVER block deployments, restart services,
  auto-resolve incidents, or mutate historical SLO/incident records.
- Never claim a confirmed SLO breach when the underlying measurement window is incomplete
  or sample volume is below the minimum threshold.
- Zero-denominator safety: missing/insufficient telemetry yields `None` ratios, never `0%`.
- Enforces tenant isolation (`organization`), service/environment ownership, and RBAC.
- Reuses existing `ServiceLevelObjective`, `SLOEvaluationSnapshot`, `Incident`,
  `IncidentActionItem` (L4), and `IncidentRecurrenceLink` / `reliability_engine` (L5).
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta
from typing import Any

from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import IntegrityError, transaction
from django.db.models import OuterRef, Q, Subquery
from django.http import Http404
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied, ValidationError

from apps.accounts.models import User
from apps.alerts.models import AlertRule
from apps.incidents.models import Incident, IncidentActionItem, IncidentRecurrenceLink
from apps.organizations.models import Organization, OrganizationMembership
from apps.rbac.engine import has_permission, require_permission
from apps.rbac.resource_access import ResourceAccessPolicy
from apps.rbac.services import (
    _raise_drf_validation,
    _record_denied_if_active_member,
    record_authorization_audit,
)
from apps.services.models import Environment, Service
from apps.slos.engine import ensure_utc_aware
from apps.slos.models import (
    ReliabilityPolicy,
    ReliabilityPolicyReviewItem,
    ServiceLevelObjective,
    SLOEvaluationSnapshot,
    SLOPolicyRevision,
)

DEFAULT_PAGE_LIMIT = 20
MAX_PAGE_LIMIT = 100
DEFAULT_GUIDANCE: dict[str, str] = {
    "on_warning": (
        "Review recent deployments and error trends; consider scheduling a reliability check-in "
        "before error budget approaches exhaustion."
    ),
    "on_critical_burn": (
        "Investigate active error spikes immediately, validate correlated incidents, and consider "
        "pausing high-risk releases through human engineering approval."
    ),
    "on_breach": (
        "Verify telemetry completeness first; if confirmed, open or link an investigation and "
        "track corrective follow-up actions."
    ),
    "on_exhausted": (
        "Prioritize reliability stabilization and follow-up action item verification in the next "
        "team planning cycle."
    ),
    "on_insufficient_data": (
        "Do not treat as a confirmed breach. Verify telemetry ingestion, metric/log coverage, "
        "and service traffic volume before making reliability decisions."
    ),
}
ALLOWED_GUIDANCE_KEYS: frozenset[str] = frozenset(DEFAULT_GUIDANCE.keys())

BURN_RATE_RATIONALE: dict[str, Any] = {
    "normal_max": 1.5,
    "elevated_min": 1.5,
    "rapid_min": 4.0,
    "critical_min": 6.0,
    "explanation": (
        "1.0x consumes the full error budget across the rolling window. "
        "1.5x indicates elevated consumption, 4.0x drains the budget in ~25% of the window, "
        "and 6.0x signals acute fast-burn requiring immediate human review."
    ),
}

UNVERIFIED_DATA_STATUSES: frozenset[str] = frozenset(
    {
        SLOEvaluationSnapshot.DataStatus.NO_DATA,
        SLOEvaluationSnapshot.DataStatus.INSUFFICIENT_TELEMETRY,
        SLOEvaluationSnapshot.DataStatus.UNSUPPORTED_TELEMETRY,
    }
)


def _clamp_limit(raw_limit: Any, default: int = DEFAULT_PAGE_LIMIT) -> int:
    if raw_limit is None or raw_limit == "":
        return default
    try:
        value = int(raw_limit)
    except (TypeError, ValueError) as exc:
        raise ValidationError({"limit": ["limit must be an integer."]}) from exc
    if value < 1:
        return 1
    return min(value, MAX_PAGE_LIMIT)


def _clamp_offset(raw_offset: Any) -> int:
    if raw_offset is None or raw_offset == "":
        return 0
    try:
        value = int(raw_offset)
    except (TypeError, ValueError) as exc:
        raise ValidationError({"offset": ["offset must be an integer."]}) from exc
    return max(0, value)


def _require_active_membership(organization: Organization, actor: User) -> OrganizationMembership:
    membership = OrganizationMembership.objects.filter(
        organization=organization,
        user=actor,
        status=OrganizationMembership.Status.ACTIVE,
    ).first()
    if membership is None:
        raise Http404("Organization not found.")
    return membership


def _resolve_scope(
    *,
    organization: Organization,
    service_id: uuid.UUID | None,
    environment_id: uuid.UUID | None,
) -> tuple[Service | None, Environment | None]:
    service: Service | None = None
    environment: Environment | None = None
    if service_id is not None:
        service = Service.objects.filter(organization=organization, pk=service_id).first()
        if service is None:
            raise Http404("Service not found.")
    if environment_id is not None:
        environment = (
            Environment.objects.select_related("service")
            .filter(pk=environment_id, service__organization=organization)
            .first()
        )
        if environment is None:
            raise Http404("Environment not found.")
        if service is not None and environment.service_id != service.id:
            raise ValidationError(
                {"environment_id": ["Environment does not belong to the specified service."]},
                code="environment_service_mismatch",
            )
        if service is None:
            service = environment.service
    return service, environment


def _validate_guidance_map(raw: Any) -> dict[str, str]:
    if raw is None:
        return dict(DEFAULT_GUIDANCE)
    if not isinstance(raw, dict):
        raise ValidationError(
            {"trigger_actions_guidance": ["trigger_actions_guidance must be a JSON object."]}
        )
    unknown = sorted(set(raw.keys()) - ALLOWED_GUIDANCE_KEYS)
    if unknown:
        raise ValidationError(
            {
                "trigger_actions_guidance": [
                    f"Unsupported guidance key(s): {', '.join(unknown)}."
                ]
            }
        )
    normalized: dict[str, str] = dict(DEFAULT_GUIDANCE)
    for key, value in raw.items():
        if value is None:
            continue
        text = str(value).strip()
        if len(text) > 500:
            raise ValidationError(
                {"trigger_actions_guidance": [f"Guidance text for '{key}' exceeds 500 characters."]}
            )
        if text:
            normalized[key] = text
    return normalized


def is_confirmed_breach(snapshot: SLOEvaluationSnapshot | None) -> bool:
    """Never report a confirmed SLO breach when data is missing or window is incomplete."""
    if snapshot is None:
        return False
    if snapshot.data_status in UNVERIFIED_DATA_STATUSES:
        return False
    if snapshot.is_incomplete_window:
        return False
    return snapshot.data_status in {
        SLOEvaluationSnapshot.DataStatus.BREACHING,
        SLOEvaluationSnapshot.DataStatus.EXHAUSTED,
    }


def classify_burn_rate_state(
    snapshot: SLOEvaluationSnapshot | None,
    *,
    elevated_threshold: float = 1.5,
    rapid_threshold: float = 4.0,
) -> str:
    """Classify burn rate into normal, elevated, rapid, exhausted, or insufficient_data."""
    if snapshot is None or snapshot.data_status in UNVERIFIED_DATA_STATUSES:
        return "insufficient_data"
    if snapshot.is_exhausted or snapshot.data_status == SLOEvaluationSnapshot.DataStatus.EXHAUSTED:
        return "exhausted"
    rates = [
        float(r)
        for r in (snapshot.burn_rate, snapshot.short_window_burn_rate)
        if r is not None
    ]
    if not rates:
        return "insufficient_data"
    peak = max(rates)
    if peak >= rapid_threshold:
        return "rapid"
    if peak >= elevated_threshold:
        return "elevated"
    return "normal"


def _build_measurement_model(
    slo: ServiceLevelObjective,
    snapshot: SLOEvaluationSnapshot | None,
) -> dict[str, Any]:
    formula = (
        "bad_events / total_events * 100"
        if slo.sli_type == ServiceLevelObjective.SLIType.ERROR_RATE
        else "good_events / total_events * 100"
    )
    min_events = int((slo.evaluation_config or {}).get("min_events", 20))
    if snapshot is None:
        return {
            "sli_type": slo.sli_type,
            "formula": formula,
            "good_events": 0,
            "bad_events": 0,
            "total_events": 0,
            "data_completeness_pct": 0.0,
            "min_events_required": min_events,
            "insufficient_data": True,
        }
    return {
        "sli_type": slo.sli_type,
        "formula": formula,
        "good_events": snapshot.good_events,
        "bad_events": snapshot.bad_events,
        "total_events": snapshot.total_events,
        "data_completeness_pct": snapshot.window_coverage_pct,
        "min_events_required": min_events,
        "insufficient_data": (
            snapshot.data_status in UNVERIFIED_DATA_STATUSES
            or snapshot.total_events < min_events
        ),
    }


def record_slo_revision(
    *,
    slo: ServiceLevelObjective,
    actor: User | None,
    actor_membership: OrganizationMembership | None,
    change_reason: str = "",
    effective_from: datetime | None = None,
) -> SLOPolicyRevision:
    """Close any open revision and append an immutable historical policy period."""
    now = ensure_utc_aware(effective_from or timezone.now())
    SLOPolicyRevision.objects.filter(
        organization_id=slo.organization_id,
        slo_id=slo.id,
        effective_until__isnull=True,
    ).update(effective_until=now, updated_at=now)

    revision = SLOPolicyRevision(
        organization_id=slo.organization_id,
        slo=slo,
        version=slo.current_version,
        sli_type=slo.sli_type,
        target_pct=slo.target_pct,
        window_days=slo.window_days,
        evaluation_config=dict(slo.evaluation_config or {}),
        status=slo.status,
        effective_from=now,
        effective_until=None,
        change_reason=(change_reason or "").strip()[:500],
        changed_by=actor,
        changed_by_membership=actor_membership,
    )
    revision.full_clean()
    revision.save()
    return revision


def _set_backing_alert_rule_enabled(
    *,
    slo: ServiceLevelObjective,
    enabled: bool,
    actor: User,
    actor_membership: OrganizationMembership | None,
) -> None:
    if slo.alert_rule_id is None:
        return
    rule = AlertRule.objects.select_for_update(no_key=True).get(pk=slo.alert_rule_id)
    if rule.is_archived:
        return
    rule.is_enabled = enabled
    rule.updated_by = actor
    rule.updated_by_membership = actor_membership
    rule.save()


def pause_slo(
    *,
    organization: Organization,
    actor: User,
    slo_id: uuid.UUID,
    reason: str = "",
    correlation_id: str = "",
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> ServiceLevelObjective:
    """Pause an active SLO without deleting history or evaluation snapshots."""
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
                action="slo.pause_denied",
                target_type="slo",
                target_id=locked_slo.id,
                correlation_id=correlation_id,
                exc=exc,
            )
            raise

        if locked_slo.is_archived:
            raise ValidationError(
                {"status": ["Archived SLOs cannot be paused."]},
                code="slo_archived",
            )
        if locked_slo.is_paused:
            raise ValidationError(
                {"status": ["SLO is already paused."]},
                code="slo_already_paused",
            )

        now = timezone.now()
        locked_slo.status = ServiceLevelObjective.Status.PAUSED
        locked_slo.paused_at = now
        locked_slo.paused_by = actor
        locked_slo.paused_by_membership = actor_membership
        locked_slo.current_version = (locked_slo.current_version or 1) + 1
        locked_slo.updated_by = actor
        locked_slo.updated_by_membership = actor_membership
        locked_slo.save()

        _set_backing_alert_rule_enabled(
            slo=locked_slo,
            enabled=False,
            actor=actor,
            actor_membership=actor_membership,
        )
        record_slo_revision(
            slo=locked_slo,
            actor=actor,
            actor_membership=actor_membership,
            change_reason=reason or "SLO paused",
            effective_from=now,
        )
        record_authorization_audit(
            organization=locked_org,
            actor=actor,
            action="slo.paused",
            target_type="slo",
            target_id=locked_slo.id,
            correlation_id=correlation_id,
            metadata={
                "version": locked_slo.current_version,
                "reason": (reason or "").strip()[:300],
                "actor_membership_id": str(actor_membership.id),
            },
        )
        return locked_slo


def resume_slo(
    *,
    organization: Organization,
    actor: User,
    slo_id: uuid.UUID,
    reason: str = "",
    correlation_id: str = "",
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> ServiceLevelObjective:
    """Resume a paused SLO and restore alerting if configured."""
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
                action="slo.resume_denied",
                target_type="slo",
                target_id=locked_slo.id,
                correlation_id=correlation_id,
                exc=exc,
            )
            raise

        if locked_slo.is_archived:
            raise ValidationError(
                {"status": ["Archived SLOs cannot be resumed."]},
                code="slo_archived",
            )
        if not locked_slo.is_paused:
            raise ValidationError(
                {"status": ["Only paused SLOs can be resumed."]},
                code="slo_not_paused",
            )

        now = timezone.now()
        locked_slo.status = ServiceLevelObjective.Status.ACTIVE
        locked_slo.paused_at = None
        locked_slo.paused_by = None
        locked_slo.paused_by_membership = None
        locked_slo.current_version = (locked_slo.current_version or 1) + 1
        locked_slo.updated_by = actor
        locked_slo.updated_by_membership = actor_membership
        locked_slo.save()

        alerting_enabled = bool((locked_slo.evaluation_config or {}).get("alerting_enabled", True))
        _set_backing_alert_rule_enabled(
            slo=locked_slo,
            enabled=alerting_enabled,
            actor=actor,
            actor_membership=actor_membership,
        )
        record_slo_revision(
            slo=locked_slo,
            actor=actor,
            actor_membership=actor_membership,
            change_reason=reason or "SLO resumed",
            effective_from=now,
        )
        record_authorization_audit(
            organization=locked_org,
            actor=actor,
            action="slo.resumed",
            target_type="slo",
            target_id=locked_slo.id,
            correlation_id=correlation_id,
            metadata={
                "version": locked_slo.current_version,
                "reason": (reason or "").strip()[:300],
                "actor_membership_id": str(actor_membership.id),
            },
        )
        return locked_slo


def list_slo_revisions(
    *,
    organization: Organization,
    actor: User,
    slo_id: uuid.UUID,
    limit: Any = None,
    offset: Any = None,
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> dict[str, Any]:
    """Return bounded historical policy periods for an SLO."""
    slo = (
        ServiceLevelObjective.objects.select_related("service", "environment")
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
    lim = _clamp_limit(limit)
    off = _clamp_offset(offset)
    qs = SLOPolicyRevision.objects.select_related("changed_by").filter(
        organization=organization, slo=slo
    )
    total = qs.count()
    rows = list(qs.order_by("-version", "-effective_from")[off : off + lim])
    return {
        "slo_id": str(slo.id),
        "current_version": slo.current_version,
        "total": total,
        "limit": lim,
        "offset": off,
        "results": rows,
    }


def list_reliability_policies(
    *,
    organization: Organization,
    actor: User,
    service_id: uuid.UUID | None = None,
    include_disabled: bool = True,
    limit: Any = None,
    offset: Any = None,
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> dict[str, Any]:
    """List RBAC-scoped reliability governance policies with bounded pagination."""
    _require_active_membership(organization, actor)
    filter_service, _ = _resolve_scope(
        organization=organization,
        service_id=service_id,
        environment_id=None,
    )
    qs = (
        ReliabilityPolicy.objects.select_related("service", "environment")
        .filter(organization=organization, archived_at__isnull=True)
        .order_by("name", "-created_at")
    )
    if filter_service is not None:
        qs = qs.filter(Q(service=filter_service) | Q(service__isnull=True))
    if not include_disabled:
        qs = qs.filter(is_enabled=True)

    candidates = list(qs)
    visible: list[ReliabilityPolicy] = []
    for pol in candidates:
        if pol.service is not None:
            if has_permission(
                actor,
                "slo.view",
                organization,
                resource=pol.service,
                environment=pol.environment,
                resource_access_policy=resource_access_policy,
            ):
                visible.append(pol)
        elif has_permission(
            actor,
            "slo.view",
            organization,
            resource_access_policy=resource_access_policy,
        ):
            visible.append(pol)

    if not visible and not has_permission(
        actor,
        "slo.view",
        organization,
        resource=filter_service,
        resource_access_policy=resource_access_policy,
    ):
        raise PermissionDenied(
            detail="Missing required permission 'slo.view'.",
            code="permission_denied",
        )

    lim = _clamp_limit(limit)
    off = _clamp_offset(offset)
    total = len(visible)
    return {
        "total": total,
        "limit": lim,
        "offset": off,
        "results": visible[off : off + lim],
    }


def create_reliability_policy(
    *,
    organization: Organization,
    actor: User,
    name: str,
    description: str = "",
    service_id: uuid.UUID | None = None,
    environment_id: uuid.UUID | None = None,
    is_enabled: bool = True,
    warning_budget_consumed_pct: float = 75.0,
    elevated_burn_rate_threshold: float = 1.5,
    rapid_burn_rate_threshold: float = 4.0,
    critical_burn_rate_threshold: float = 6.0,
    min_window_coverage_pct: float = 90.0,
    warning_severity: str = ReliabilityPolicy.Severity.WARNING,
    critical_severity: str = ReliabilityPolicy.Severity.CRITICAL,
    trigger_actions_guidance: dict[str, Any] | None = None,
    correlation_id: str = "",
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> ReliabilityPolicy:
    service, environment = _resolve_scope(
        organization=organization,
        service_id=service_id,
        environment_id=environment_id,
    )
    if environment is not None and service is None:
        raise ValidationError({"service_id": ["Environment scope requires service_id."]})

    guidance = _validate_guidance_map(trigger_actions_guidance)

    with transaction.atomic():
        locked_org = Organization.objects.select_for_update(no_key=True).get(pk=organization.pk)
        try:
            actor_membership = require_permission(
                actor,
                "slo.create",
                locked_org,
                resource=service,
                environment=environment,
                require_operational=True,
                resource_access_policy=resource_access_policy,
            )
        except PermissionDenied as exc:
            _record_denied_if_active_member(
                organization=locked_org,
                actor=actor,
                action="reliability_policy.create_denied",
                target_type="organization" if service is None else "service",
                target_id=locked_org.id if service is None else service.id,
                correlation_id=correlation_id,
                exc=exc,
            )
            raise

        policy = ReliabilityPolicy(
            organization=locked_org,
            service=service,
            environment=environment,
            name=name,
            description=description or "",
            is_enabled=is_enabled,
            warning_budget_consumed_pct=warning_budget_consumed_pct,
            elevated_burn_rate_threshold=elevated_burn_rate_threshold,
            rapid_burn_rate_threshold=rapid_burn_rate_threshold,
            critical_burn_rate_threshold=critical_burn_rate_threshold,
            min_window_coverage_pct=min_window_coverage_pct,
            warning_severity=warning_severity,
            critical_severity=critical_severity,
            trigger_actions_guidance=guidance,
            created_by=actor,
            created_by_membership=actor_membership,
        )
        try:
            policy.full_clean()
            policy.save()
        except DjangoValidationError as exc:
            _raise_drf_validation(exc)
        except IntegrityError as exc:
            raise ValidationError(
                {"name": ["An active reliability policy with this name already exists."]},
                code="duplicate_policy_name",
            ) from exc

        record_authorization_audit(
            organization=locked_org,
            actor=actor,
            action="reliability_policy.created",
            target_type="reliability_policy",
            target_id=policy.id,
            correlation_id=correlation_id,
            metadata={
                "service_id": str(service.id) if service else None,
                "warning_budget_consumed_pct": policy.warning_budget_consumed_pct,
                "critical_burn_rate_threshold": policy.critical_burn_rate_threshold,
                "actor_membership_id": str(actor_membership.id),
            },
        )
        return policy


def update_reliability_policy(
    *,
    organization: Organization,
    actor: User,
    policy_id: uuid.UUID,
    updates: dict[str, Any],
    correlation_id: str = "",
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> ReliabilityPolicy:
    with transaction.atomic():
        locked_org = Organization.objects.select_for_update(no_key=True).get(pk=organization.pk)
        policy = (
            ReliabilityPolicy.objects.select_for_update(of=("self",), no_key=True)
            .select_related("service", "environment")
            .filter(organization=locked_org, pk=policy_id, archived_at__isnull=True)
            .first()
        )
        if policy is None:
            raise Http404("Reliability policy not found.")

        try:
            actor_membership = require_permission(
                actor,
                "slo.update",
                locked_org,
                resource=policy.service,
                environment=policy.environment,
                require_operational=True,
                resource_access_policy=resource_access_policy,
            )
        except PermissionDenied as exc:
            _record_denied_if_active_member(
                organization=locked_org,
                actor=actor,
                action="reliability_policy.update_denied",
                target_type="reliability_policy",
                target_id=policy.id,
                correlation_id=correlation_id,
                exc=exc,
            )
            raise

        for field in (
            "name",
            "description",
            "is_enabled",
            "warning_budget_consumed_pct",
            "elevated_burn_rate_threshold",
            "rapid_burn_rate_threshold",
            "critical_burn_rate_threshold",
            "min_window_coverage_pct",
            "warning_severity",
            "critical_severity",
        ):
            if field in updates and updates[field] is not None:
                setattr(policy, field, updates[field])
        if "trigger_actions_guidance" in updates:
            policy.trigger_actions_guidance = _validate_guidance_map(
                updates["trigger_actions_guidance"]
            )
        if updates.get("archive") is True:
            policy.is_enabled = False
            policy.archived_at = timezone.now()

        policy.updated_by = actor
        policy.updated_by_membership = actor_membership
        try:
            policy.full_clean()
            policy.save()
        except DjangoValidationError as exc:
            _raise_drf_validation(exc)
        except IntegrityError as exc:
            raise ValidationError(
                {"name": ["An active reliability policy with this name already exists."]},
                code="duplicate_policy_name",
            ) from exc

        record_authorization_audit(
            organization=locked_org,
            actor=actor,
            action="reliability_policy.updated",
            target_type="reliability_policy",
            target_id=policy.id,
            correlation_id=correlation_id,
            metadata={
                "is_enabled": policy.is_enabled,
                "archived": policy.archived_at is not None,
                "actor_membership_id": str(actor_membership.id),
            },
        )
        return policy


def _select_matching_policies(
    slo: ServiceLevelObjective,
    policies: list[ReliabilityPolicy],
) -> list[ReliabilityPolicy]:
    matched: list[ReliabilityPolicy] = []
    for pol in policies:
        if not pol.is_enabled or pol.archived_at is not None:
            continue
        if pol.service_id is None:
            matched.append(pol)
        elif pol.service_id == slo.service_id:
            if pol.environment_id is None or pol.environment_id == slo.environment_id:
                matched.append(pol)
    return matched


def _evaluate_policy_against_slo(
    *,
    policy: ReliabilityPolicy,
    slo: ServiceLevelObjective,
    snapshot: SLOEvaluationSnapshot | None,
) -> list[dict[str, Any]]:
    """Return deterministic, advisory-only policy triggers for one (policy, slo) pair."""
    guidance = {**DEFAULT_GUIDANCE, **(policy.trigger_actions_guidance or {})}
    triggers: list[dict[str, Any]] = []
    common = {
        "policy_id": str(policy.id),
        "policy_name": policy.name,
        "slo_id": str(slo.id),
        "slo_name": slo.name,
        "service_id": str(slo.service_id),
        "service_slug": slo.service.slug,
        "service_name": slo.service.name,
        "environment_id": str(slo.environment_id) if slo.environment_id else None,
        "environment_slug": slo.environment.slug if slo.environment_id else None,
        "snapshot_id": str(snapshot.id) if snapshot is not None else None,
        "is_system_recommendation": True,
        "auto_action_taken": False,
    }

    if (
        snapshot is None
        or snapshot.data_status in UNVERIFIED_DATA_STATUSES
        or snapshot.is_incomplete_window
        or snapshot.window_coverage_pct < policy.min_window_coverage_pct
    ):
        coverage = snapshot.window_coverage_pct if snapshot is not None else 0.0
        reason = (
            f"Telemetry coverage is {coverage:.1f}% (policy requires >= "
            f"{policy.min_window_coverage_pct:.1f}%) or sample volume is insufficient. "
            "No confirmed breach is claimed."
        )
        triggers.append(
            common
            | {
                "condition_code": ReliabilityPolicyReviewItem.ConditionCode.INSUFFICIENT_DATA,
                "severity": ReliabilityPolicy.Severity.INFO,
                "title": f"Incomplete telemetry for SLO '{slo.name}'",
                "explanation": reason,
                "recommended_action": guidance["on_insufficient_data"],
                "data_completeness_pct": coverage,
                "remaining_error_budget_pct": snapshot.remaining_error_budget_pct if snapshot else None,
                "burn_rate": snapshot.burn_rate if snapshot else None,
                "confirmed_breach": False,
            }
        )
        # Never emit confirmed breach or budget exhausted when measurement is incomplete
        if snapshot is None or snapshot.data_status in UNVERIFIED_DATA_STATUSES:
            return triggers

    assert snapshot is not None
    burn_peak = max(
        [float(r) for r in (snapshot.burn_rate, snapshot.short_window_burn_rate) if r is not None],
        default=0.0,
    )
    confirmed = is_confirmed_breach(snapshot)

    if snapshot.is_exhausted and confirmed:
        triggers.append(
            common
            | {
                "condition_code": ReliabilityPolicyReviewItem.ConditionCode.BUDGET_EXHAUSTED,
                "severity": policy.critical_severity,
                "title": f"Error budget exhausted on '{slo.name}'",
                "explanation": (
                    f"Consumed {snapshot.consumed_error_budget_pct:.2f}% of the allowed "
                    f"{snapshot.allowed_error_budget_pct:.4f}% error budget (SLI={snapshot.sli_value}% "
                    f"vs target {snapshot.target_pct}%)."
                ),
                "recommended_action": guidance["on_exhausted"],
                "data_completeness_pct": snapshot.window_coverage_pct,
                "remaining_error_budget_pct": snapshot.remaining_error_budget_pct,
                "burn_rate": snapshot.burn_rate,
                "confirmed_breach": True,
            }
        )
    elif confirmed and snapshot.data_status == SLOEvaluationSnapshot.DataStatus.BREACHING:
        triggers.append(
            common
            | {
                "condition_code": ReliabilityPolicyReviewItem.ConditionCode.SLO_BREACH,
                "severity": policy.critical_severity,
                "title": f"Confirmed SLO breach on '{slo.name}'",
                "explanation": (
                    f"SLI {snapshot.sli_value}% breached target {snapshot.target_pct}% "
                    f"with {snapshot.window_coverage_pct:.1f}% window coverage."
                ),
                "recommended_action": guidance["on_breach"],
                "data_completeness_pct": snapshot.window_coverage_pct,
                "remaining_error_budget_pct": snapshot.remaining_error_budget_pct,
                "burn_rate": snapshot.burn_rate,
                "confirmed_breach": True,
            }
        )

    if burn_peak >= policy.critical_burn_rate_threshold:
        triggers.append(
            common
            | {
                "condition_code": ReliabilityPolicyReviewItem.ConditionCode.CRITICAL_BURN_RATE,
                "severity": policy.critical_severity,
                "title": f"Critical burn rate ({burn_peak:.2f}x) on '{slo.name}'",
                "explanation": (
                    f"Peak burn rate {burn_peak:.2f}x exceeded policy critical threshold "
                    f"{policy.critical_burn_rate_threshold:.2f}x."
                ),
                "recommended_action": guidance["on_critical_burn"],
                "data_completeness_pct": snapshot.window_coverage_pct,
                "remaining_error_budget_pct": snapshot.remaining_error_budget_pct,
                "burn_rate": burn_peak,
                "confirmed_breach": confirmed,
            }
        )

    if (
        snapshot.consumed_error_budget_pct is not None
        and snapshot.consumed_error_budget_pct >= policy.warning_budget_consumed_pct
        and not snapshot.is_exhausted
    ):
        triggers.append(
            common
            | {
                "condition_code": ReliabilityPolicyReviewItem.ConditionCode.BUDGET_WARNING,
                "severity": policy.warning_severity,
                "title": f"Error budget warning ({snapshot.consumed_error_budget_pct:.1f}%) on '{slo.name}'",
                "explanation": (
                    f"Budget consumption ({snapshot.consumed_error_budget_pct:.1f}%) exceeded "
                    f"policy warning threshold ({policy.warning_budget_consumed_pct:.1f}%)."
                ),
                "recommended_action": guidance["on_warning"],
                "data_completeness_pct": snapshot.window_coverage_pct,
                "remaining_error_budget_pct": snapshot.remaining_error_budget_pct,
                "burn_rate": snapshot.burn_rate,
                "confirmed_breach": confirmed,
            }
        )

    return triggers


def _latest_snapshots_map(
    organization: Organization,
    slos: list[ServiceLevelObjective],
) -> dict[uuid.UUID, SLOEvaluationSnapshot]:
    if not slos:
        return {}
    slo_ids = [s.id for s in slos]
    latest_sq = (
        SLOEvaluationSnapshot.objects.filter(
            organization=organization, slo_id=OuterRef("pk")
        )
        .order_by("-evaluated_at", "-created_at")
        .values("id")[:1]
    )
    snap_ids = list(
        ServiceLevelObjective.objects.filter(id__in=slo_ids)
        .annotate(latest_snap_id=Subquery(latest_sq))
        .exclude(latest_snap_id__isnull=True)
        .values_list("latest_snap_id", flat=True)
    )
    snaps = SLOEvaluationSnapshot.objects.select_related("incident", "alert").filter(
        id__in=snap_ids
    )
    return {snap.slo_id: snap for snap in snaps}


def evaluate_reliability_policies(
    *,
    organization: Organization,
    actor: User,
    service_id: uuid.UUID | None = None,
    persist_review_items: bool = False,
    correlation_id: str = "",
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> dict[str, Any]:
    """Evaluate enabled reliability policies on demand without destructive side effects."""
    membership = _require_active_membership(organization, actor)
    filter_service, _ = _resolve_scope(
        organization=organization,
        service_id=service_id,
        environment_id=None,
    )
    if persist_review_items:
        require_permission(
            actor,
            "slo.update",
            organization,
            resource=filter_service,
            require_operational=True,
            resource_access_policy=resource_access_policy,
        )

    policies = list(
        ReliabilityPolicy.objects.select_related("service", "environment").filter(
            organization=organization,
            is_enabled=True,
            archived_at__isnull=True,
        )
    )
    slo_qs = (
        ServiceLevelObjective.objects.select_related("service", "environment")
        .filter(organization=organization, status=ServiceLevelObjective.Status.ACTIVE)
        .order_by("name")
    )
    if filter_service is not None:
        slo_qs = slo_qs.filter(service=filter_service)

    slos = [
        s
        for s in slo_qs
        if has_permission(
            actor,
            "slo.view",
            organization,
            resource=s.service,
            environment=s.environment,
            resource_access_policy=resource_access_policy,
        )
    ]
    snap_map = _latest_snapshots_map(organization, slos)

    triggers: list[dict[str, Any]] = []
    created_items: list[ReliabilityPolicyReviewItem] = []

    with transaction.atomic():
        for slo in slos:
            matched_policies = _select_matching_policies(slo, policies)
            snap = snap_map.get(slo.id)
            for pol in matched_policies:
                pol_triggers = _evaluate_policy_against_slo(
                    policy=pol, slo=slo, snapshot=snap
                )
                for trig in pol_triggers:
                    triggers.append(trig)
                    if persist_review_items:
                        exists = ReliabilityPolicyReviewItem.objects.filter(
                            organization=organization,
                            policy=pol,
                            slo=slo,
                            condition_code=trig["condition_code"],
                            status__in=[
                                ReliabilityPolicyReviewItem.Status.OPEN,
                                ReliabilityPolicyReviewItem.Status.ACKNOWLEDGED,
                            ],
                        ).exists()
                        if not exists:
                            item = ReliabilityPolicyReviewItem(
                                organization=organization,
                                policy=pol,
                                slo=slo,
                                service=slo.service,
                                environment=slo.environment,
                                evaluation_snapshot=snap,
                                condition_code=trig["condition_code"],
                                severity=trig["severity"],
                                title=trig["title"][:240],
                                explanation=trig["explanation"],
                                recommended_action=trig["recommended_action"],
                                status=ReliabilityPolicyReviewItem.Status.OPEN,
                                is_system_recommendation=True,
                                metadata={
                                    "data_completeness_pct": trig["data_completeness_pct"],
                                    "remaining_error_budget_pct": trig["remaining_error_budget_pct"],
                                    "burn_rate": trig["burn_rate"],
                                    "confirmed_breach": trig["confirmed_breach"],
                                    "auto_action_taken": False,
                                },
                            )
                            item.full_clean()
                            item.save()
                            created_items.append(item)

        if persist_review_items:
            record_authorization_audit(
                organization=organization,
                actor=actor,
                action="reliability_policy.evaluated",
                target_type="organization" if filter_service is None else "service",
                target_id=organization.id if filter_service is None else filter_service.id,
                correlation_id=correlation_id,
                metadata={
                    "policies_evaluated": len(policies),
                    "slos_evaluated": len(slos),
                    "triggers_found": len(triggers),
                    "review_items_created": len(created_items),
                    "actor_membership_id": str(membership.id),
                },
            )

    return {
        "evaluated_at": timezone.now().isoformat(),
        "policies_count": len(policies),
        "slos_evaluated": len(slos),
        "triggers_count": len(triggers),
        "review_items_created": len(created_items),
        "triggers": triggers[:200],
        "advisory_only": True,
    }


def list_policy_review_items(
    *,
    organization: Organization,
    actor: User,
    status_filter: str | None = None,
    condition_code: str | None = None,
    service_id: uuid.UUID | None = None,
    limit: Any = None,
    offset: Any = None,
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> dict[str, Any]:
    """List auditable policy review items with bounded pagination."""
    _require_active_membership(organization, actor)
    filter_service, _ = _resolve_scope(
        organization=organization,
        service_id=service_id,
        environment_id=None,
    )
    qs = ReliabilityPolicyReviewItem.objects.select_related(
        "policy", "slo", "service", "environment", "acknowledged_by", "resolved_by"
    ).filter(organization=organization)
    if filter_service is not None:
        qs = qs.filter(service=filter_service)
    if status_filter and status_filter.strip():
        st = status_filter.strip().lower()
        if st not in ReliabilityPolicyReviewItem.Status.values:
            raise ValidationError({"status": [f"Unsupported status '{status_filter}'."]})
        qs = qs.filter(status=st)
    if condition_code and condition_code.strip():
        cc = condition_code.strip().lower()
        if cc not in ReliabilityPolicyReviewItem.ConditionCode.values:
            raise ValidationError({"condition_code": [f"Unsupported condition_code '{condition_code}'."]})
        qs = qs.filter(condition_code=cc)

    visible = [
        item
        for item in qs.order_by("-created_at")
        if has_permission(
            actor,
            "slo.view",
            organization,
            resource=item.service,
            environment=item.environment,
            resource_access_policy=resource_access_policy,
        )
    ]
    lim = _clamp_limit(limit)
    off = _clamp_offset(offset)
    return {
        "total": len(visible),
        "limit": lim,
        "offset": off,
        "results": visible[off : off + lim],
    }


def decide_policy_review_item(
    *,
    organization: Organization,
    actor: User,
    item_id: uuid.UUID,
    decision: str,
    note: str = "",
    correlation_id: str = "",
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> ReliabilityPolicyReviewItem:
    """Record explicit human decision on a reliability policy review item."""
    allowed_decisions = {
        ReliabilityPolicyReviewItem.Status.ACKNOWLEDGED,
        ReliabilityPolicyReviewItem.Status.DISMISSED,
        ReliabilityPolicyReviewItem.Status.RESOLVED,
    }
    cleaned = (decision or "").strip().lower()
    if cleaned not in allowed_decisions:
        raise ValidationError(
            {"decision": ["decision must be one of: acknowledged, dismissed, resolved."]}
        )

    with transaction.atomic():
        locked_org = Organization.objects.select_for_update(no_key=True).get(pk=organization.pk)
        item = (
            ReliabilityPolicyReviewItem.objects.select_for_update(of=("self",), no_key=True)
            .select_related("service", "environment", "policy", "slo")
            .filter(organization=locked_org, pk=item_id)
            .first()
        )
        if item is None:
            raise Http404("Policy review item not found.")

        membership = require_permission(
            actor,
            "slo.update",
            locked_org,
            resource=item.service,
            environment=item.environment,
            require_operational=True,
            resource_access_policy=resource_access_policy,
        )

        now = timezone.now()
        item.status = cleaned
        item.operator_note = (note or "").strip()[:1000]
        if cleaned == ReliabilityPolicyReviewItem.Status.ACKNOWLEDGED:
            item.acknowledged_by = actor
            item.acknowledged_by_membership = membership
            item.acknowledged_at = now
        else:
            item.resolved_by = actor
            item.resolved_by_membership = membership
            item.resolved_at = now
            if item.acknowledged_at is None:
                item.acknowledged_by = actor
                item.acknowledged_by_membership = membership
                item.acknowledged_at = now
        item.save()

        record_authorization_audit(
            organization=locked_org,
            actor=actor,
            action="reliability_policy_review.decided",
            target_type="reliability_policy_review_item",
            target_id=item.id,
            correlation_id=correlation_id,
            metadata={
                "decision": cleaned,
                "condition_code": item.condition_code,
                "actor_membership_id": str(membership.id),
            },
        )
        return item


def get_slo_governance_dashboard(
    *,
    organization: Organization,
    actor: User,
    service_id: uuid.UUID | None = None,
    environment_id: uuid.UUID | None = None,
    status_filter: str | None = None,
    data_status: str | None = None,
    limit: Any = None,
    offset: Any = None,
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> dict[str, Any]:
    """Return bounded, RBAC-scoped L6 organization SLO & Error Budget governance dashboard."""
    _require_active_membership(organization, actor)
    filter_service, filter_env = _resolve_scope(
        organization=organization,
        service_id=service_id,
        environment_id=environment_id,
    )

    qs = (
        ServiceLevelObjective.objects.select_related("service", "environment", "alert_rule")
        .filter(organization=organization)
        .order_by("service__name", "name")
    )
    if filter_service is not None:
        qs = qs.filter(service=filter_service)
    if filter_env is not None:
        qs = qs.filter(environment=filter_env)
    if status_filter and status_filter.strip():
        st = status_filter.strip().lower()
        if st not in ServiceLevelObjective.Status.values:
            raise ValidationError({"status": [f"Unsupported status '{status_filter}'."]})
        qs = qs.filter(status=st)

    visible = [
        s
        for s in qs
        if has_permission(
            actor,
            "slo.view",
            organization,
            resource=s.service,
            environment=s.environment,
            resource_access_policy=resource_access_policy,
        )
    ]
    snap_map = _latest_snapshots_map(organization, visible)
    policies = list(
        ReliabilityPolicy.objects.filter(
            organization=organization, is_enabled=True, archived_at__isnull=True
        )
    )

    visible_service_ids = {s.service_id for s in visible}
    open_reviews_qs = ReliabilityPolicyReviewItem.objects.select_related(
        "service", "environment"
    ).filter(
        organization=organization,
        status=ReliabilityPolicyReviewItem.Status.OPEN,
        service_id__in=visible_service_ids,
    ) if visible_service_ids else ReliabilityPolicyReviewItem.objects.none()
    open_policy_reviews_count = sum(
        1
        for item in open_reviews_qs
        if has_permission(
            actor,
            "slo.view",
            organization,
            resource=item.service,
            environment=item.environment,
            resource_access_policy=resource_access_policy,
        )
    )

    summary = {
        "total_slos": len(visible),
        "active_slos": 0,
        "paused_slos": 0,
        "archived_slos": 0,
        "healthy_slos": 0,
        "approaching_exhaustion": 0,
        "exhausted_slos": 0,
        "burn_rate_warnings": 0,
        "confirmed_breaches": 0,
        "provisional_breaches": 0,
        "insufficient_data": 0,
        "open_policy_reviews": open_policy_reviews_count,
        "enabled_policies": len(policies),
    }

    items: list[dict[str, Any]] = []
    completeness_warnings: list[dict[str, Any]] = []

    for slo in visible:
        snap = snap_map.get(slo.id)
        if slo.status == ServiceLevelObjective.Status.ACTIVE:
            summary["active_slos"] += 1
        elif slo.status == ServiceLevelObjective.Status.PAUSED:
            summary["paused_slos"] += 1
        else:
            summary["archived_slos"] += 1

        burn_state = classify_burn_rate_state(snap)
        confirmed = is_confirmed_breach(snap)
        snap_status = snap.data_status if snap is not None else "no_data"

        if data_status and data_status.strip().lower() != snap_status:
            continue

        if slo.status == ServiceLevelObjective.Status.ACTIVE:
            if snap is None or snap_status in UNVERIFIED_DATA_STATUSES:
                summary["insufficient_data"] += 1
                completeness_warnings.append(
                    {
                        "slo_id": str(slo.id),
                        "slo_name": slo.name,
                        "service_slug": slo.service.slug,
                        "data_status": snap_status,
                        "window_coverage_pct": snap.window_coverage_pct if snap else 0.0,
                        "reason": (
                            snap.status_reason
                            if snap
                            else "SLO has not been evaluated yet; no telemetry snapshot exists."
                        ),
                    }
                )
            elif snap.is_incomplete_window:
                completeness_warnings.append(
                    {
                        "slo_id": str(slo.id),
                        "slo_name": slo.name,
                        "service_slug": slo.service.slug,
                        "data_status": snap_status,
                        "window_coverage_pct": snap.window_coverage_pct,
                        "reason": "Rolling window coverage is incomplete; breach status is provisional.",
                    }
                )

            if snap is not None and snap_status not in UNVERIFIED_DATA_STATUSES:
                if snap.is_exhausted:
                    summary["exhausted_slos"] += 1
                elif snap_status == SLOEvaluationSnapshot.DataStatus.HEALTHY:
                    summary["healthy_slos"] += 1
                elif (
                    snap.consumed_error_budget_pct is not None
                    and snap.consumed_error_budget_pct >= 75.0
                ):
                    summary["approaching_exhaustion"] += 1

                if burn_state in {"elevated", "rapid", "exhausted"}:
                    summary["burn_rate_warnings"] += 1

                if confirmed:
                    summary["confirmed_breaches"] += 1
                elif snap_status in {
                    SLOEvaluationSnapshot.DataStatus.BREACHING,
                    SLOEvaluationSnapshot.DataStatus.EXHAUSTED,
                }:
                    summary["provisional_breaches"] += 1

        matched_pols = _select_matching_policies(slo, policies)
        policy_warnings_count = 0
        for pol in matched_pols:
            policy_warnings_count += len(
                _evaluate_policy_against_slo(policy=pol, slo=slo, snapshot=snap)
            )

        items.append(
            {
                "slo_id": str(slo.id),
                "name": slo.name,
                "status": slo.status,
                "current_version": slo.current_version,
                "effective_start_at": slo.effective_start_at.isoformat() if slo.effective_start_at else None,
                "effective_end_at": slo.effective_end_at.isoformat() if slo.effective_end_at else None,
                "paused_at": slo.paused_at.isoformat() if slo.paused_at else None,
                "service_id": str(slo.service_id),
                "service_slug": slo.service.slug,
                "service_name": slo.service.name,
                "environment_id": str(slo.environment_id) if slo.environment_id else None,
                "environment_slug": slo.environment.slug if slo.environment_id else None,
                "sli_type": slo.sli_type,
                "target_pct": slo.target_pct,
                "window_days": slo.window_days,
                "data_status": snap_status,
                "sli_value": snap.sli_value if snap else None,
                "allowed_error_budget_pct": slo.allowed_error_budget_pct,
                "consumed_error_budget_pct": snap.consumed_error_budget_pct if snap else None,
                "remaining_error_budget_pct": snap.remaining_error_budget_pct if snap else None,
                "remaining_budget_share_pct": snap.remaining_budget_share_pct if snap else None,
                "burn_rate": snap.burn_rate if snap else None,
                "short_window_burn_rate": snap.short_window_burn_rate if snap else None,
                "burn_rate_state": burn_state,
                "window_coverage_pct": snap.window_coverage_pct if snap else 0.0,
                "is_incomplete_window": snap.is_incomplete_window if snap else True,
                "is_confirmed_breach": confirmed,
                "measurement_model": _build_measurement_model(slo, snap),
                "policy_warnings_count": policy_warnings_count,
                "last_evaluated_at": snap.evaluated_at.isoformat() if snap else None,
                "active_incident_id": str(snap.incident_id) if snap and snap.incident_id else None,
                "daily_series": (snap.daily_series or [])[-14:] if snap else [],
            }
        )

    lim = _clamp_limit(limit)
    off = _clamp_offset(offset)
    return {
        "generated_at": timezone.now().isoformat(),
        "summary": summary,
        "burn_rate_thresholds_rationale": BURN_RATE_RATIONALE,
        "data_completeness_warnings": completeness_warnings[:50],
        "total": len(items),
        "limit": lim,
        "offset": off,
        "results": items[off : off + lim],
    }


def get_service_reliability_detail(
    *,
    organization: Organization,
    actor: User,
    service_id: uuid.UUID,
    environment_id: uuid.UUID | None = None,
    window_days: int = 30,
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> dict[str, Any]:
    """Build complete L6 Service-Level Reliability View joining SLOs, Incidents, L5 & L4."""
    service, env = _resolve_scope(
        organization=organization,
        service_id=service_id,
        environment_id=environment_id,
    )
    assert service is not None
    require_permission(
        actor,
        "slo.view",
        organization,
        resource=service,
        environment=env,
        resource_access_policy=resource_access_policy,
    )

    clamped_window = min(90, max(7, int(window_days or 30)))
    now = timezone.now()
    window_start = now - timedelta(days=clamped_window)

    slo_qs = ServiceLevelObjective.objects.select_related("environment").filter(
        organization=organization, service=service
    )
    if env is not None:
        slo_qs = slo_qs.filter(environment=env)
    slos = list(slo_qs.order_by("status", "name"))
    snap_map = _latest_snapshots_map(organization, slos)
    policies = list(
        ReliabilityPolicy.objects.filter(
            organization=organization, is_enabled=True, archived_at__isnull=True
        ).filter(Q(service=service) | Q(service__isnull=True))
    )

    slo_rows: list[dict[str, Any]] = []
    policy_warnings: list[dict[str, Any]] = []
    slo_ids = [s.id for s in slos]

    for slo in slos:
        snap = snap_map.get(slo.id)
        burn_state = classify_burn_rate_state(snap)
        confirmed = is_confirmed_breach(snap)
        slo_rows.append(
            {
                "id": str(slo.id),
                "name": slo.name,
                "status": slo.status,
                "current_version": slo.current_version,
                "sli_type": slo.sli_type,
                "target_pct": slo.target_pct,
                "window_days": slo.window_days,
                "environment_slug": slo.environment.slug if slo.environment_id else None,
                "data_status": snap.data_status if snap else "no_data",
                "sli_value": snap.sli_value if snap else None,
                "allowed_error_budget_pct": slo.allowed_error_budget_pct,
                "consumed_error_budget_pct": snap.consumed_error_budget_pct if snap else None,
                "remaining_error_budget_pct": snap.remaining_error_budget_pct if snap else None,
                "remaining_budget_share_pct": snap.remaining_budget_share_pct if snap else None,
                "burn_rate": snap.burn_rate if snap else None,
                "short_window_burn_rate": snap.short_window_burn_rate if snap else None,
                "burn_rate_state": burn_state,
                "window_coverage_pct": snap.window_coverage_pct if snap else 0.0,
                "is_incomplete_window": snap.is_incomplete_window if snap else True,
                "is_confirmed_breach": confirmed,
                "measurement_model": _build_measurement_model(slo, snap),
                "daily_series": (snap.daily_series or [])[-30:] if snap else [],
                "evaluated_at": snap.evaluated_at.isoformat() if snap else None,
            }
        )
        if slo.status == ServiceLevelObjective.Status.ACTIVE:
            for pol in _select_matching_policies(slo, policies):
                policy_warnings.extend(
                    _evaluate_policy_against_slo(policy=pol, slo=slo, snapshot=snap)
                )

    recent_revisions = [
        {
            "id": str(rev.id),
            "slo_id": str(rev.slo_id),
            "slo_name": rev.slo.name,
            "version": rev.version,
            "sli_type": rev.sli_type,
            "target_pct": rev.target_pct,
            "window_days": rev.window_days,
            "status": rev.status,
            "effective_from": rev.effective_from.isoformat(),
            "effective_until": rev.effective_until.isoformat() if rev.effective_until else None,
            "change_reason": rev.change_reason,
        }
        for rev in SLOPolicyRevision.objects.select_related("slo")
        .filter(organization=organization, slo_id__in=slo_ids)
        .order_by("-effective_from")[:20]
    ]

    # Related Incidents + SLO state around incident timestamp (temporal vs confirmed link)
    incidents_qs = Incident.objects.filter(
        organization=organization,
        service=service,
        created_at__gte=window_start,
    ).order_by("-created_at")
    if env is not None:
        incidents_qs = incidents_qs.filter(environment=env)
    related_incidents_objs = list(incidents_qs[:25])

    service_snapshots = list(
        SLOEvaluationSnapshot.objects.select_related("slo")
        .filter(
            organization=organization,
            slo_id__in=slo_ids,
            evaluated_at__gte=window_start - timedelta(days=1),
        )
        .order_by("-evaluated_at")[:100]
    )

    related_incidents: list[dict[str, Any]] = []
    for inc in related_incidents_objs:
        linked_snap = next((s for s in service_snapshots if s.incident_id == inc.id), None)
        if linked_snap is not None:
            slo_context = {
                "relation_type": "confirmed_link",
                "slo_id": str(linked_snap.slo_id),
                "slo_name": linked_snap.slo.name,
                "data_status": linked_snap.data_status,
                "burn_rate": linked_snap.burn_rate,
                "consumed_error_budget_pct": linked_snap.consumed_error_budget_pct,
                "is_confirmed_breach": is_confirmed_breach(linked_snap),
                "evaluated_at": linked_snap.evaluated_at.isoformat(),
            }
        else:
            inc_ts = ensure_utc_aware(inc.created_at)
            nearest = min(
                (
                    s
                    for s in service_snapshots
                    if abs((ensure_utc_aware(s.evaluated_at) - inc_ts).total_seconds()) <= 86400
                ),
                key=lambda s: abs((ensure_utc_aware(s.evaluated_at) - inc_ts).total_seconds()),
                default=None,
            )
            slo_context = (
                {
                    "relation_type": "temporal_correlation",
                    "slo_id": str(nearest.slo_id),
                    "slo_name": nearest.slo.name,
                    "data_status": nearest.data_status,
                    "burn_rate": nearest.burn_rate,
                    "consumed_error_budget_pct": nearest.consumed_error_budget_pct,
                    "is_confirmed_breach": is_confirmed_breach(nearest),
                    "evaluated_at": nearest.evaluated_at.isoformat(),
                }
                if nearest is not None
                else None
            )
        related_incidents.append(
            {
                "id": str(inc.id),
                "title": inc.title,
                "status": inc.status,
                "severity": inc.severity,
                "created_at": inc.created_at.isoformat(),
                "slo_context": slo_context,
            }
        )

    # L5 Recurrence summary (read-only reuse of IncidentRecurrenceLink)
    confirmed_recurrence_count = IncidentRecurrenceLink.objects.filter(
        organization=organization,
        incident__service=service,
        classification=IncidentRecurrenceLink.Classification.CONFIRMED_RELATIONSHIP,
        origin=IncidentRecurrenceLink.Origin.OPERATOR_CONFIRMED,
    ).count()

    # L4 Action items summary (read-only reuse of IncidentActionItem)
    action_qs = IncidentActionItem.objects.filter(
        organization=organization,
        incident__service=service,
    )
    action_summary = {
        "total": action_qs.count(),
        "open": action_qs.filter(status__in=IncidentActionItem.ACTIVE_STATUSES).count(),
        "pending_verification": action_qs.filter(
            verification_status=IncidentActionItem.VerificationStatus.PENDING
        ).count(),
        "verified": action_qs.filter(
            verification_status=IncidentActionItem.VerificationStatus.VERIFIED
        ).count(),
    }

    open_reviews = ReliabilityPolicyReviewItem.objects.filter(
        organization=organization,
        service=service,
        status=ReliabilityPolicyReviewItem.Status.OPEN,
    ).count()

    recommended_followups: list[str] = []
    if any(r["is_confirmed_breach"] for r in slo_rows):
        recommended_followups.append(
            "Review confirmed SLO breaches against recent incidents and confirm whether follow-up action items are verified."
        )
    if any(r["is_incomplete_window"] or r["data_status"] in UNVERIFIED_DATA_STATUSES for r in slo_rows):
        recommended_followups.append(
            "Improve telemetry coverage before treating incomplete SLO windows as confirmed breaches."
        )
    if confirmed_recurrence_count > 0:
        recommended_followups.append(
            "Inspect confirmed L5 recurring incidents for this service to assess corrective action effectiveness."
        )
    if action_summary["pending_verification"] > 0:
        recommended_followups.append(
            f"Complete verification for {action_summary['pending_verification']} pending L4 corrective action item(s)."
        )

    return {
        "generated_at": now.isoformat(),
        "window_days": clamped_window,
        "service": {
            "id": str(service.id),
            "slug": service.slug,
            "name": service.name,
            "environment_id": str(env.id) if env else None,
            "environment_slug": env.slug if env else None,
        },
        "burn_rate_thresholds_rationale": BURN_RATE_RATIONALE,
        "slos": slo_rows,
        "recent_revisions": recent_revisions,
        "related_incidents": related_incidents,
        "recurrence_summary": {
            "confirmed_recurrence_links": confirmed_recurrence_count,
            "note": "Read-only L5 recurrence count; confirmed links reflect explicit operator decisions.",
        },
        "action_items_summary": action_summary,
        "policy_warnings": policy_warnings[:50],
        "open_policy_reviews": open_reviews,
        "recommended_followups": recommended_followups,
    }
