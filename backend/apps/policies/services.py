"""Transactional domain services for the L8 Operational Policy Engine.

Invariants:
- Organization-scoped tenant isolation and RBAC on every operation.
- Immutable PolicyRevision created on policy creation and every update.
- Missing/insufficient telemetry yields `insufficient_data` (never zero/matched).
- Unsupported conditions yield `unsupported` (never crash or silently pass).
- Evaluations, recommendations, approvals, and executions are strictly separated.
- Consequential actions require explicit human approval + rationale (>= 5 chars).
- NEVER auto-closes incidents, auto-resolves unrelated alerts, deletes history,
  or executes arbitrary code/shell/SQL.
- Reuses existing `record_authorization_audit`, L7 `create_incident_from_alert`,
  L7 `link_alert_to_incident`, and L4 `create_action_item`.
"""

from __future__ import annotations

import hashlib
import uuid
from datetime import datetime
from typing import Any

from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import IntegrityError, transaction
from django.db.models import Count, Q
from django.http import Http404
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied, ValidationError

from apps.accounts.models import User
from apps.alerts.intelligence import create_incident_from_alert, link_alert_to_incident
from apps.alerts.models import Alert, AlertRule
from apps.incidents.models import IncidentActionItem
from apps.incidents.services import create_action_item
from apps.organizations.models import Organization, OrganizationMembership
from apps.policies.models import (
    OperationalPolicy,
    PolicyActionType,
    PolicyCategory,
    PolicyEvaluation,
    PolicyExecution,
    PolicyRevision,
)
from apps.policies.registry import (
    ACTION_REGISTRY,
    evaluate_policy_condition,
    validate_condition_config,
    validate_evaluation_config,
    validate_response_config,
)
from apps.rbac.engine import has_permission, require_permission
from apps.rbac.resource_access import ResourceAccessPolicy
from apps.rbac.services import (
    _raise_drf_validation,
    _record_denied_if_active_member,
    record_authorization_audit,
)
from apps.services.models import Environment, Service

MAX_BATCH_EVALUATION_POLICIES = 50
MIN_DECISION_NOTE_LENGTH = 5


def _resolve_membership(organization: Organization, actor: User) -> OrganizationMembership | None:
    return (
        OrganizationMembership.objects.filter(
            organization=organization,
            user=actor,
            status=OrganizationMembership.Status.ACTIVE,
        ).first()
    )


def _require_policy_access(
    *,
    actor: User,
    organization: Organization,
    mode: str,  # "view" | "manage" | "evaluate" | "approve"
    service: Service | None = None,
    environment: Environment | None = None,
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> OrganizationMembership | None:
    """Authorize policy access reusing existing RBAC permissions cleanly."""
    require_operational = mode != "view"
    if mode == "view":
        allowed = (
            has_permission(
                actor,
                "organization.settings.manage",
                organization,
                require_operational=False,
                resource_access_policy=resource_access_policy,
            )
            or has_permission(
                actor,
                "alert_rules.view",
                organization,
                resource=service,
                environment=environment,
                require_operational=False,
                resource_access_policy=resource_access_policy,
            )
        )
        if not allowed:
            # Fallback to standard RBAC denial with audit trail.
            require_permission(
                actor,
                "organization.settings.manage",
                organization,
                require_operational=False,
                resource_access_policy=resource_access_policy,
            )
    else:
        allowed = (
            has_permission(
                actor,
                "organization.settings.manage",
                organization,
                require_operational=require_operational,
                resource_access_policy=resource_access_policy,
            )
            or has_permission(
                actor,
                "alert_rules.manage",
                organization,
                resource=service,
                environment=environment,
                require_operational=require_operational,
                resource_access_policy=resource_access_policy,
            )
        )
        if not allowed:
            exc = PermissionDenied(
                f"You do not have permission to {mode} operational policies in this organization.",
                code=f"denied_policy_{mode}",
            )
            _record_denied_if_active_member(
                organization=organization,
                actor=actor,
                action=f"policy.{mode}.denied",
                target_type="operational_policy",
                target_id=service.id if service is not None else organization.id,
                exc=exc,
                extra_metadata={
                    "permission_code": "organization.settings.manage",
                    "reason": f"denied_policy_{mode}",
                    "service_id": str(service.id) if service is not None else None,
                    "environment_id": str(environment.id) if environment is not None else None,
                },
            )
            raise exc
    return _resolve_membership(organization, actor)


def _resolve_optional_scope(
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
        if service is None:
            raise ValidationError(
                {"environment_id": ["environment_id requires a valid service_id."]}
            )
        environment = (
            Environment.objects.select_related("service")
            .filter(pk=environment_id, service=service)
            .first()
        )
        if environment is None:
            raise Http404("Environment not found.")
    return service, environment


def _create_revision(
    *,
    policy: OperationalPolicy,
    actor: User,
    actor_membership: OrganizationMembership | None,
    change_summary: str,
) -> PolicyRevision:
    revision = PolicyRevision(
        organization=policy.organization,
        policy=policy,
        version=policy.current_version,
        name=policy.name,
        description=policy.description,
        category=policy.category,
        status=policy.status,
        severity=policy.severity,
        condition_config=dict(policy.condition_config or {}),
        evaluation_config=dict(policy.evaluation_config or {}),
        response_config=dict(policy.response_config or {}),
        change_summary=(change_summary or "").strip()[:500],
        created_by=actor,
        created_by_membership=actor_membership,
    )
    revision.save()
    return revision


def _execution_idempotency_key(
    *,
    policy_id: uuid.UUID,
    evaluation_id: uuid.UUID,
    action_index: int,
    action_type: str,
) -> str:
    raw = f"{policy_id}:{evaluation_id}:{action_index}:{action_type}"
    return f"polx_{hashlib.sha256(raw.encode()).hexdigest()[:40]}"


# ---------------------------------------------------------------------------
# Policy Overview & CRUD
# ---------------------------------------------------------------------------


def get_policy_overview_stats(
    *,
    organization: Organization,
    actor: User,
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> dict[str, Any]:
    _require_policy_access(
        actor=actor,
        organization=organization,
        mode="view",
        resource_access_policy=resource_access_policy,
    )
    policy_counts = OperationalPolicy.objects.filter(organization=organization).aggregate(
        total=Count("id"),
        enabled=Count("id", filter=Q(status=OperationalPolicy.Status.ENABLED)),
        disabled=Count("id", filter=Q(status=OperationalPolicy.Status.DISABLED)),
        archived=Count("id", filter=Q(status=OperationalPolicy.Status.ARCHIVED)),
    )
    eval_counts = PolicyEvaluation.objects.filter(organization=organization).aggregate(
        total=Count("id"),
        matched=Count("id", filter=Q(evaluation_status=PolicyEvaluation.EvaluationStatus.MATCHED)),
        insufficient_data=Count(
            "id", filter=Q(evaluation_status=PolicyEvaluation.EvaluationStatus.INSUFFICIENT_DATA)
        ),
        unsupported=Count(
            "id", filter=Q(evaluation_status=PolicyEvaluation.EvaluationStatus.UNSUPPORTED)
        ),
    )
    exec_counts = PolicyExecution.objects.filter(organization=organization).aggregate(
        pending_approval=Count("id", filter=Q(status=PolicyExecution.Status.PENDING_APPROVAL)),
        executed=Count("id", filter=Q(status=PolicyExecution.Status.EXECUTED)),
        recommended=Count("id", filter=Q(status=PolicyExecution.Status.RECOMMENDED)),
        failed=Count("id", filter=Q(status=PolicyExecution.Status.FAILED)),
    )
    return {
        "execution_mode": "on_demand",
        "scheduler_enabled": False,
        "policies": policy_counts,
        "evaluations": eval_counts,
        "executions": exec_counts,
    }


def list_policies(
    *,
    organization: Organization,
    actor: User,
    category: str | None = None,
    status_filter: str | None = None,
    include_archived: bool = False,
    service_id: uuid.UUID | None = None,
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> list[OperationalPolicy]:
    _require_policy_access(
        actor=actor,
        organization=organization,
        mode="view",
        resource_access_policy=resource_access_policy,
    )
    qs = OperationalPolicy.objects.select_related("service", "environment", "created_by", "updated_by").filter(
        organization=organization
    )
    if category:
        if category not in PolicyCategory.values:
            raise ValidationError({"category": [f"Unsupported policy category '{category}'."]})
        qs = qs.filter(category=category)
    if status_filter:
        if status_filter not in OperationalPolicy.Status.values:
            raise ValidationError({"status": [f"Unsupported status '{status_filter}'."]})
        qs = qs.filter(status=status_filter)
    elif not include_archived:
        qs = qs.exclude(status=OperationalPolicy.Status.ARCHIVED)
    if service_id is not None:
        qs = qs.filter(service_id=service_id)
    candidates = list(qs.order_by("-updated_at", "-created_at")[:200])
    return _filter_authorized_policy_objects(
        actor=actor,
        organization=organization,
        items=candidates,
        service_attr="service",
        environment_attr="environment",
        resource_access_policy=resource_access_policy,
    )


def _filter_authorized_policy_objects(
    *,
    actor: User,
    organization: Organization,
    items: list[Any],
    service_attr: str,
    environment_attr: str,
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> list[Any]:
    """Filter policies/evaluations/executions so callers never enumerate restricted scopes."""
    if has_permission(
        actor,
        "organization.settings.manage",
        organization,
        require_operational=False,
        resource_access_policy=resource_access_policy,
    ):
        return items
    allowed: list[Any] = []
    for item in items:
        svc = getattr(item, service_attr, None)
        env = getattr(item, environment_attr, None)
        if has_permission(
            actor,
            "alert_rules.view",
            organization,
            resource=svc,
            environment=env,
            require_operational=False,
            resource_access_policy=resource_access_policy,
        ):
            allowed.append(item)
    return allowed


def get_policy(
    *,
    organization: Organization,
    actor: User,
    policy_id: uuid.UUID,
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> OperationalPolicy:
    policy = (
        OperationalPolicy.objects.select_related("service", "environment", "created_by", "updated_by")
        .filter(organization=organization, pk=policy_id)
        .first()
    )
    if policy is None:
        raise Http404("Operational policy not found.")
    _require_policy_access(
        actor=actor,
        organization=organization,
        mode="view",
        service=policy.service,
        environment=policy.environment,
        resource_access_policy=resource_access_policy,
    )
    return policy


def create_policy(
    *,
    organization: Organization,
    actor: User,
    name: str,
    category: str,
    condition_config: dict[str, Any],
    description: str = "",
    severity: str = "warning",
    service_id: uuid.UUID | None = None,
    environment_id: uuid.UUID | None = None,
    evaluation_config: dict[str, Any] | None = None,
    response_config: dict[str, Any] | None = None,
    enabled: bool = True,
    change_summary: str = "Initial policy creation",
    correlation_id: str = "",
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> OperationalPolicy:
    service, environment = _resolve_optional_scope(
        organization=organization,
        service_id=service_id,
        environment_id=environment_id,
    )
    actor_membership = _require_policy_access(
        actor=actor,
        organization=organization,
        mode="manage",
        service=service,
        environment=environment,
        resource_access_policy=resource_access_policy,
    )
    if category not in PolicyCategory.values:
        raise ValidationError({"category": [f"Unsupported policy category '{category}'."]})
    cleaned_condition = validate_condition_config(category, condition_config)
    cleaned_eval = validate_evaluation_config(evaluation_config)
    cleaned_response = validate_response_config(response_config)

    with transaction.atomic():
        Organization.objects.select_for_update(no_key=True).get(pk=organization.pk)
        policy = OperationalPolicy(
            organization=organization,
            service=service,
            environment=environment,
            name=(name or "").strip(),
            description=(description or "").strip(),
            category=category,
            status=(
                OperationalPolicy.Status.ENABLED
                if enabled
                else OperationalPolicy.Status.DISABLED
            ),
            severity=(severity or "warning").strip().lower(),
            condition_config=cleaned_condition,
            evaluation_config=cleaned_eval,
            response_config=cleaned_response,
            current_version=1,
            created_by=actor,
            created_by_membership=actor_membership,
            updated_by=actor,
            updated_by_membership=actor_membership,
        )
        try:
            policy.save()
        except IntegrityError as exc:
            raise ValidationError(
                {"name": ["An active or disabled policy with this name already exists in the organization."]}
            ) from exc
        except DjangoValidationError as exc:
            _raise_drf_validation(exc)

        _create_revision(
            policy=policy,
            actor=actor,
            actor_membership=actor_membership,
            change_summary=change_summary or "Initial policy creation",
        )
        record_authorization_audit(
            organization=organization,
            actor=actor,
            action="policy.created",
            target_type="operational_policy",
            target_id=policy.id,
            correlation_id=correlation_id,
            metadata={
                "category": policy.category,
                "version": policy.current_version,
                "status": policy.status,
            },
        )
        return policy


def update_policy(
    *,
    organization: Organization,
    actor: User,
    policy_id: uuid.UUID,
    payload: dict[str, Any],
    correlation_id: str = "",
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> OperationalPolicy:
    with transaction.atomic():
        Organization.objects.select_for_update(no_key=True).get(pk=organization.pk)
        policy = (
            OperationalPolicy.objects.select_for_update(of=("self",), no_key=True)
            .select_related("service", "environment")
            .filter(organization=organization, pk=policy_id)
            .first()
        )
        if policy is None:
            raise Http404("Operational policy not found.")
        actor_membership = _require_policy_access(
            actor=actor,
            organization=organization,
            mode="manage",
            service=policy.service,
            environment=policy.environment,
            resource_access_policy=resource_access_policy,
        )
        if policy.is_archived:
            raise ValidationError({"status": ["Archived policies cannot be modified."]})

        next_category = str(payload.get("category", policy.category)).strip()
        if next_category not in PolicyCategory.values:
            raise ValidationError({"category": [f"Unsupported policy category '{next_category}'."]})
        next_condition = (
            validate_condition_config(next_category, payload["condition_config"])
            if "condition_config" in payload
            else validate_condition_config(next_category, policy.condition_config)
        )
        next_eval = (
            validate_evaluation_config(payload["evaluation_config"])
            if "evaluation_config" in payload
            else policy.evaluation_config
        )
        next_response = (
            validate_response_config(payload["response_config"])
            if "response_config" in payload
            else policy.response_config
        )

        if "name" in payload:
            policy.name = str(payload["name"]).strip()
        if "description" in payload:
            policy.description = str(payload["description"] or "").strip()
        if "severity" in payload:
            policy.severity = str(payload["severity"]).strip().lower()
        policy.category = next_category
        policy.condition_config = next_condition
        policy.evaluation_config = next_eval
        policy.response_config = next_response
        policy.current_version = policy.current_version + 1
        policy.updated_by = actor
        policy.updated_by_membership = actor_membership

        try:
            policy.save()
        except IntegrityError as exc:
            raise ValidationError(
                {"name": ["An active or disabled policy with this name already exists."]}
            ) from exc
        except DjangoValidationError as exc:
            _raise_drf_validation(exc)

        change_summary = str(payload.get("change_summary") or f"Updated to v{policy.current_version}").strip()
        _create_revision(
            policy=policy,
            actor=actor,
            actor_membership=actor_membership,
            change_summary=change_summary,
        )
        record_authorization_audit(
            organization=organization,
            actor=actor,
            action="policy.updated",
            target_type="operational_policy",
            target_id=policy.id,
            correlation_id=correlation_id,
            metadata={"version": policy.current_version, "category": policy.category},
        )
        return policy


def set_policy_status(
    *,
    organization: Organization,
    actor: User,
    policy_id: uuid.UUID,
    target_status: str,
    change_summary: str = "",
    correlation_id: str = "",
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> OperationalPolicy:
    if target_status not in OperationalPolicy.Status.values:
        raise ValidationError({"status": [f"Unsupported status '{target_status}'."]})

    with transaction.atomic():
        Organization.objects.select_for_update(no_key=True).get(pk=organization.pk)
        policy = (
            OperationalPolicy.objects.select_for_update(of=("self",), no_key=True)
            .select_related("service", "environment")
            .filter(organization=organization, pk=policy_id)
            .first()
        )
        if policy is None:
            raise Http404("Operational policy not found.")
        actor_membership = _require_policy_access(
            actor=actor,
            organization=organization,
            mode="manage",
            service=policy.service,
            environment=policy.environment,
            resource_access_policy=resource_access_policy,
        )
        if policy.is_archived and target_status != OperationalPolicy.Status.ARCHIVED:
            raise ValidationError({"status": ["Archived policies cannot be re-enabled."]})
        if policy.status == target_status:
            return policy

        policy.status = target_status
        policy.current_version = policy.current_version + 1
        policy.updated_by = actor
        policy.updated_by_membership = actor_membership
        if target_status == OperationalPolicy.Status.ARCHIVED:
            policy.archived_at = timezone.now()
            policy.archived_by = actor
            policy.archived_by_membership = actor_membership
        policy.save()

        _create_revision(
            policy=policy,
            actor=actor,
            actor_membership=actor_membership,
            change_summary=change_summary or f"Status changed to {target_status}",
        )
        record_authorization_audit(
            organization=organization,
            actor=actor,
            action=f"policy.{target_status}",
            target_type="operational_policy",
            target_id=policy.id,
            correlation_id=correlation_id,
            metadata={"version": policy.current_version, "status": target_status},
        )
        return policy


def list_policy_revisions(
    *,
    organization: Organization,
    actor: User,
    policy_id: uuid.UUID,
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> list[PolicyRevision]:
    policy = get_policy(
        organization=organization,
        actor=actor,
        policy_id=policy_id,
        resource_access_policy=resource_access_policy,
    )
    return list(
        PolicyRevision.objects.select_related("created_by")
        .filter(organization=organization, policy=policy)
        .order_by("-version")[:100]
    )


# ---------------------------------------------------------------------------
# On-Demand Policy Evaluation
# ---------------------------------------------------------------------------


def evaluate_policy(
    *,
    organization: Organization,
    actor: User,
    policy_id: uuid.UUID,
    idempotency_key: str = "",
    correlation_id: str = "",
    now: datetime | None = None,
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> tuple[PolicyEvaluation, list[PolicyExecution], bool]:
    """Evaluate one policy on demand against real data with idempotent execution records.

    Returns (evaluation, executions, created_new).
    """
    cleaned_key = (idempotency_key or "").strip()[:160]
    with transaction.atomic():
        Organization.objects.select_for_update(no_key=True).get(pk=organization.pk)
        policy = (
            OperationalPolicy.objects.select_for_update(of=("self",), no_key=True)
            .select_related("service", "environment")
            .filter(organization=organization, pk=policy_id)
            .first()
        )
        if policy is None:
            raise Http404("Operational policy not found.")
        actor_membership = _require_policy_access(
            actor=actor,
            organization=organization,
            mode="evaluate",
            service=policy.service,
            environment=policy.environment,
            resource_access_policy=resource_access_policy,
        )
        if policy.status != OperationalPolicy.Status.ENABLED:
            raise ValidationError(
                {"status": [f"Cannot evaluate policy in '{policy.status}' status. Enable it first."]}
            )

        if cleaned_key:
            existing_eval = (
                PolicyEvaluation.objects.select_related("policy", "policy_revision")
                .filter(policy=policy, idempotency_key=cleaned_key)
                .first()
            )
            if existing_eval is not None:
                existing_execs = list(
                    PolicyExecution.objects.filter(
                        organization=organization, evaluation=existing_eval
                    ).order_by("created_at")
                )
                return existing_eval, existing_execs, False

        latest_revision = (
            PolicyRevision.objects.filter(organization=organization, policy=policy)
            .order_by("-version")
            .first()
        )
        if latest_revision is None:
            latest_revision = _create_revision(
                policy=policy,
                actor=actor,
                actor_membership=actor_membership,
                change_summary="Baseline revision created on evaluation",
            )

        eval_time = now or timezone.now()
        outcome = evaluate_policy_condition(
            organization=organization,
            service=policy.service,
            environment=policy.environment,
            condition_config=latest_revision.condition_config,
            evaluation_config=latest_revision.evaluation_config,
            now=eval_time,
        )

        evaluation = PolicyEvaluation(
            organization=organization,
            policy=policy,
            policy_revision=latest_revision,
            service=policy.service,
            environment=policy.environment,
            idempotency_key=cleaned_key,
            condition_result=outcome.condition_result,
            evaluation_status=outcome.evaluation_status,
            evaluated_at=eval_time,
            execution_mode="on_demand",
            source_references=outcome.source_references,
            data_completeness=outcome.data_completeness,
            explanation=outcome.explanation,
            triggered_by=actor,
            triggered_by_membership=actor_membership,
        )
        evaluation.save()

        policy.last_evaluated_at = eval_time
        policy.save(update_fields=["last_evaluated_at", "updated_at"])

        created_executions: list[PolicyExecution] = []
        if outcome.evaluation_status == PolicyEvaluation.EvaluationStatus.MATCHED:
            actions = (latest_revision.response_config or {}).get("actions") or []
            for idx, action_cfg in enumerate(actions):
                if not isinstance(action_cfg, dict):
                    continue
                action_type = str(action_cfg.get("action_type") or "").strip()
                spec = ACTION_REGISTRY.get(action_type)
                if spec is None:
                    continue
                exec_key = _execution_idempotency_key(
                    policy_id=policy.id,
                    evaluation_id=evaluation.id,
                    action_index=idx,
                    action_type=action_type,
                )
                if spec.advisory_only:
                    exec_status = PolicyExecution.Status.RECOMMENDED
                    requires_approval = False
                    summary = (
                        str(action_cfg.get("summary") or "").strip()
                        or f"Recommendation recorded from policy '{policy.name}': {outcome.explanation}"
                    )
                else:
                    exec_status = PolicyExecution.Status.PENDING_APPROVAL
                    requires_approval = True
                    summary = (
                        f"Awaiting human approval before executing '{action_type}' "
                        f"for policy '{policy.name}'."
                    )

                execution = PolicyExecution(
                    organization=organization,
                    policy=policy,
                    policy_revision=latest_revision,
                    evaluation=evaluation,
                    action_type=action_type,
                    action_config=dict(action_cfg),
                    status=exec_status,
                    requires_approval=requires_approval,
                    idempotency_key=exec_key,
                    result_summary=summary[:1000],
                    attempt_count=0,
                    max_attempts=3,
                )
                execution.save()
                created_executions.append(execution)

        record_authorization_audit(
            organization=organization,
            actor=actor,
            action="policy.evaluated",
            target_type="operational_policy",
            target_id=policy.id,
            correlation_id=correlation_id,
            metadata={
                "evaluation_id": str(evaluation.id),
                "evaluation_status": evaluation.evaluation_status,
                "executions_created": len(created_executions),
            },
        )
        return evaluation, created_executions, True


def evaluate_applicable_policies(
    *,
    organization: Organization,
    actor: User,
    category: str | None = None,
    service_id: uuid.UUID | None = None,
    correlation_id: str = "",
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> list[dict[str, Any]]:
    _require_policy_access(
        actor=actor,
        organization=organization,
        mode="evaluate",
        resource_access_policy=resource_access_policy,
    )
    qs = OperationalPolicy.objects.filter(
        organization=organization,
        status=OperationalPolicy.Status.ENABLED,
    )
    if category:
        if category not in PolicyCategory.values:
            raise ValidationError({"category": [f"Unsupported category '{category}'."]})
        qs = qs.filter(category=category)
    if service_id is not None:
        qs = qs.filter(Q(service_id=service_id) | Q(service_id__isnull=True))

    policies = list(qs.order_by("created_at")[:MAX_BATCH_EVALUATION_POLICIES])
    results: list[dict[str, Any]] = []
    for pol in policies:
        evaluation, executions, created_new = evaluate_policy(
            organization=organization,
            actor=actor,
            policy_id=pol.id,
            correlation_id=correlation_id,
            resource_access_policy=resource_access_policy,
        )
        results.append(
            {
                "policy_id": str(pol.id),
                "policy_name": pol.name,
                "evaluation_id": str(evaluation.id),
                "evaluation_status": evaluation.evaluation_status,
                "condition_result": evaluation.condition_result,
                "explanation": evaluation.explanation,
                "executions_created": len(executions),
                "created_new": created_new,
            }
        )
    return results


# ---------------------------------------------------------------------------
# History & Controlled Execution Approval / Retry
# ---------------------------------------------------------------------------


def list_policy_evaluations(
    *,
    organization: Organization,
    actor: User,
    policy_id: uuid.UUID | None = None,
    evaluation_status: str | None = None,
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> list[PolicyEvaluation]:
    _require_policy_access(
        actor=actor,
        organization=organization,
        mode="view",
        resource_access_policy=resource_access_policy,
    )
    qs = PolicyEvaluation.objects.select_related(
        "policy", "policy_revision", "service", "environment", "triggered_by"
    ).filter(organization=organization)
    if policy_id is not None:
        qs = qs.filter(policy_id=policy_id)
    if evaluation_status:
        if evaluation_status not in PolicyEvaluation.EvaluationStatus.values:
            raise ValidationError({"evaluation_status": [f"Invalid evaluation_status '{evaluation_status}'."]})
        qs = qs.filter(evaluation_status=evaluation_status)
    candidates = list(qs.order_by("-evaluated_at")[:200])
    return _filter_authorized_policy_objects(
        actor=actor,
        organization=organization,
        items=candidates,
        service_attr="service",
        environment_attr="environment",
        resource_access_policy=resource_access_policy,
    )


def list_policy_executions(
    *,
    organization: Organization,
    actor: User,
    policy_id: uuid.UUID | None = None,
    status_filter: str | None = None,
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> list[PolicyExecution]:
    _require_policy_access(
        actor=actor,
        organization=organization,
        mode="view",
        resource_access_policy=resource_access_policy,
    )
    qs = PolicyExecution.objects.select_related(
        "policy",
        "policy__service",
        "policy__environment",
        "policy_revision",
        "evaluation",
        "evaluation__service",
        "evaluation__environment",
        "decided_by",
        "executed_by",
    ).filter(organization=organization)
    if policy_id is not None:
        qs = qs.filter(policy_id=policy_id)
    if status_filter:
        if status_filter not in PolicyExecution.Status.values:
            raise ValidationError({"status": [f"Invalid execution status '{status_filter}'."]})
        qs = qs.filter(status=status_filter)
    candidates = list(qs.order_by("-created_at")[:200])
    return [
        c
        for c in candidates
        if _can_view_execution_scope(actor, organization, c, resource_access_policy)
    ]


def _can_view_execution_scope(
    actor: User,
    organization: Organization,
    execution: PolicyExecution,
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> bool:
    if has_permission(
        actor,
        "organization.settings.manage",
        organization,
        require_operational=False,
        resource_access_policy=resource_access_policy,
    ):
        return True
    eval_obj = execution.evaluation if execution.evaluation_id else None
    return has_permission(
        actor,
        "alert_rules.view",
        organization,
        resource=(eval_obj.service if eval_obj and eval_obj.service_id else execution.policy.service),
        environment=(
            eval_obj.environment if eval_obj and eval_obj.environment_id else execution.policy.environment
        ),
        require_operational=False,
        resource_access_policy=resource_access_policy,
    )


def _execute_controlled_action(
    *,
    organization: Organization,
    execution: PolicyExecution,
    actor: User,
    correlation_id: str = "",
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> None:
    """Execute one approved, bounded, non-destructive domain action idempotently.

    NEVER auto-closes incidents, auto-resolves unrelated alerts, deletes history,
    or runs arbitrary code/shell/SQL.
    """
    cfg = execution.action_config if isinstance(execution.action_config, dict) else {}
    policy = execution.policy
    evaluation = execution.evaluation
    refs = evaluation.source_references if isinstance(evaluation.source_references, dict) else {}

    execution.attempt_count = execution.attempt_count + 1
    now = timezone.now()

    if execution.action_type == PolicyActionType.REQUIRE_HUMAN_REVIEW:
        execution.status = PolicyExecution.Status.EXECUTED
        execution.executed_at = now
        execution.executed_by = actor
        execution.target_type = "policy_review"
        execution.target_id = str(execution.id)
        execution.error_message = ""
        execution.result_summary = "Human review gate completed and approved."
        execution.save()
        return

    if execution.action_type == PolicyActionType.CREATE_INCIDENT_FROM_ALERT:
        raw_alert_id = str(cfg.get("alert_id") or "").strip()
        if not raw_alert_id:
            overdue_ids = refs.get("overdue_alert_ids")
            if isinstance(overdue_ids, list) and overdue_ids:
                raw_alert_id = str(overdue_ids[0])
        if not raw_alert_id:
            raise ValueError("No target alert_id available to create an incident from.")
        incident, created = create_incident_from_alert(
            organization=organization,
            actor=actor,
            alert_id=uuid.UUID(raw_alert_id),
            title=str(cfg.get("title") or f"[Policy] {policy.name}")[:200],
            description=(
                str(cfg.get("summary") or "").strip()
                or f"Created via approved operational policy '{policy.name}' (v{execution.policy_revision.version}). {evaluation.explanation}"
            ),
            priority=str(cfg.get("priority") or "").strip() or None,
            correlation_id=correlation_id,
            resource_access_policy=resource_access_policy,
        )
        execution.status = PolicyExecution.Status.EXECUTED
        execution.executed_at = now
        execution.executed_by = actor
        execution.target_type = "incident"
        execution.target_id = str(incident.id)
        execution.error_message = ""
        execution.result_summary = (
            f"Incident '{incident.title}' created from alert {raw_alert_id}."
            if created
            else f"Idempotent: existing active incident '{incident.title}' already linked to alert {raw_alert_id}."
        )
        execution.save()
        return

    if execution.action_type == PolicyActionType.LINK_EXISTING_INCIDENT:
        raw_alert_id = str(cfg.get("alert_id") or "").strip()
        raw_incident_id = str(cfg.get("incident_id") or "").strip()
        if not raw_alert_id or not raw_incident_id:
            raise ValueError("Both alert_id and incident_id are required to link an existing incident.")
        link, created = link_alert_to_incident(
            organization=organization,
            actor=actor,
            alert_id=uuid.UUID(raw_alert_id),
            incident_id=uuid.UUID(raw_incident_id),
            reason=f"Approved policy execution {execution.id} for '{policy.name}'.",
            correlation_id=correlation_id,
            resource_access_policy=resource_access_policy,
        )
        execution.status = PolicyExecution.Status.EXECUTED
        execution.executed_at = now
        execution.executed_by = actor
        execution.target_type = "incident"
        execution.target_id = str(link.incident_id)
        execution.error_message = ""
        execution.result_summary = (
            f"Linked alert {raw_alert_id} to incident {link.incident_id}."
            if created
            else f"Idempotent: alert {raw_alert_id} was already linked to incident {link.incident_id}."
        )
        execution.save()
        return

    if execution.action_type == PolicyActionType.CREATE_ACTION_ITEM:
        raw_incident_id = str(cfg.get("incident_id") or "").strip()
        if not raw_incident_id:
            inc_ids = refs.get("unresolved_overdue_ids")
            if isinstance(inc_ids, list) and inc_ids:
                raw_incident_id = str(inc_ids[0])
        if not raw_incident_id:
            raise ValueError("No target incident_id available to create a corrective action item.")
        item_dict, created = create_action_item(
            organization=organization,
            actor=actor,
            incident_id=uuid.UUID(raw_incident_id),
            title=str(cfg.get("title") or f"Follow up: {policy.name}")[:240],
            description=(
                str(cfg.get("summary") or "").strip()
                or f"Created via approved operational policy '{policy.name}'. {evaluation.explanation}"
            ),
            priority=str(cfg.get("priority") or IncidentActionItem.Priority.MEDIUM),
            category=str(cfg.get("category") or IncidentActionItem.Category.RELIABILITY),
            legacy_task_id=f"policy_exec:{execution.id}",
            correlation_id=correlation_id,
            resource_access_policy=resource_access_policy,
        )
        execution.status = PolicyExecution.Status.EXECUTED
        execution.executed_at = now
        execution.executed_by = actor
        execution.target_type = "action_item"
        execution.target_id = str(item_dict.get("id") or "")
        execution.error_message = ""
        execution.result_summary = (
            f"Action item created on incident {raw_incident_id}."
            if created
            else f"Idempotent: action item already existed on incident {raw_incident_id}."
        )
        execution.save()
        return

    if execution.action_type == PolicyActionType.CREATE_ALERT:
        raw_rule_id = str(cfg.get("alert_rule_id") or "").strip()
        if not raw_rule_id:
            raise ValueError("alert_rule_id is required to create a real Alert without fabricating rules.")
        rule = (
            AlertRule.objects.select_related("service", "environment")
            .filter(organization=organization, pk=uuid.UUID(raw_rule_id), is_archived=False)
            .first()
        )
        if rule is None:
            raise ValueError("Configured AlertRule was not found or is archived in this organization.")
        fp = hashlib.sha256(f"policy_alert:{policy.id}:{execution.idempotency_key}".encode()).hexdigest()
        existing = Alert.objects.filter(organization=organization, fingerprint=fp).first()
        if existing is not None:
            alert = existing
            created = False
        else:
            alert = Alert(
                organization=organization,
                service=rule.service,
                environment=rule.environment,
                rule=rule,
                monitoring_module=rule.monitoring_module,
                title=str(cfg.get("title") or f"[Policy] {policy.name}")[:200],
                description=(
                    str(cfg.get("summary") or "").strip()
                    or f"Alert emitted from approved policy '{policy.name}': {evaluation.explanation}"
                ),
                severity=policy.severity,
                status=Alert.Status.OPEN,
                first_detected_at=now,
                last_detected_at=now,
                occurrence_count=1,
                fingerprint=fp,
            )
            alert.save()
            created = True
        execution.status = PolicyExecution.Status.EXECUTED
        execution.executed_at = now
        execution.executed_by = actor
        execution.target_type = "alert"
        execution.target_id = str(alert.id)
        execution.error_message = ""
        execution.result_summary = (
            f"Alert '{alert.title}' created under rule '{rule.name}'."
            if created
            else f"Idempotent: existing alert '{alert.title}' already created for this execution."
        )
        execution.save()
        return

    raise ValueError(f"Action '{execution.action_type}' is advisory-only or unsupported for direct execution.")


def decide_policy_execution(
    *,
    organization: Organization,
    actor: User,
    execution_id: uuid.UUID,
    decision: str,  # "approve" | "reject"
    decision_note: str,
    correlation_id: str = "",
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> PolicyExecution:
    cleaned_decision = (decision or "").strip().lower()
    if cleaned_decision not in {"approve", "reject"}:
        raise ValidationError({"decision": ["Decision must be 'approve' or 'reject'."]})
    cleaned_note = (decision_note or "").strip()[:500]
    if len(cleaned_note) < MIN_DECISION_NOTE_LENGTH:
        raise ValidationError(
            {"decision_note": [f"A rationale of at least {MIN_DECISION_NOTE_LENGTH} characters is required."]}
        )

    with transaction.atomic():
        Organization.objects.select_for_update(no_key=True).get(pk=organization.pk)
        execution = (
            PolicyExecution.objects.select_for_update(of=("self",), no_key=True)
            .select_related("policy", "policy__service", "policy__environment", "policy_revision", "evaluation")
            .filter(organization=organization, pk=execution_id)
            .first()
        )
        if execution is None:
            raise Http404("Policy execution not found.")
        actor_membership = _require_policy_access(
            actor=actor,
            organization=organization,
            mode="approve",
            service=execution.policy.service,
            environment=execution.policy.environment,
            resource_access_policy=resource_access_policy,
        )
        if execution.status != PolicyExecution.Status.PENDING_APPROVAL:
            raise ValidationError(
                {"status": [f"Cannot decide execution in '{execution.status}' status."]}
            )
        if cleaned_decision == "approve":
            creator_id = execution.policy.created_by_id
            trigger_id = execution.evaluation.triggered_by_id if execution.evaluation_id else None
            if actor.id in {uid for uid in (creator_id, trigger_id) if uid is not None}:
                raise PermissionDenied(
                    "Separation of duties required: the policy creator or evaluation triggerer cannot approve this execution.",
                    code="policy_execution_sod_violation",
                )

        now = timezone.now()
        execution.decided_by = actor
        execution.decided_by_membership = actor_membership
        execution.decided_at = now
        execution.decision_note = cleaned_note

        if cleaned_decision == "reject":
            execution.status = PolicyExecution.Status.REJECTED
            execution.result_summary = f"Rejected by operator: {cleaned_note}"
            execution.save()
            record_authorization_audit(
                organization=organization,
                actor=actor,
                action="policy.execution_rejected",
                target_type="policy_execution",
                target_id=execution.id,
                correlation_id=correlation_id,
                metadata={"action_type": execution.action_type},
            )
            return execution

        execution.status = PolicyExecution.Status.APPROVED
        execution.save()
        try:
            _execute_controlled_action(
                organization=organization,
                execution=execution,
                actor=actor,
                correlation_id=correlation_id,
                resource_access_policy=resource_access_policy,
            )
        except (ValueError, ValidationError, PermissionDenied, Http404, DjangoValidationError) as exc:
            execution.status = PolicyExecution.Status.FAILED
            execution.error_message = str(exc)[:1000]
            execution.result_summary = "Execution failed safely after approval; inspect error_message before retrying."
            execution.save()

        record_authorization_audit(
            organization=organization,
            actor=actor,
            action=f"policy.execution_{execution.status}",
            target_type="policy_execution",
            target_id=execution.id,
            correlation_id=correlation_id,
            metadata={"action_type": execution.action_type, "status": execution.status},
        )
        return execution


def retry_policy_execution(
    *,
    organization: Organization,
    actor: User,
    execution_id: uuid.UUID,
    correlation_id: str = "",
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> PolicyExecution:
    with transaction.atomic():
        Organization.objects.select_for_update(no_key=True).get(pk=organization.pk)
        execution = (
            PolicyExecution.objects.select_for_update(of=("self",), no_key=True)
            .select_related("policy", "policy__service", "policy__environment", "policy_revision", "evaluation")
            .filter(organization=organization, pk=execution_id)
            .first()
        )
        if execution is None:
            raise Http404("Policy execution not found.")
        _require_policy_access(
            actor=actor,
            organization=organization,
            mode="approve",
            service=execution.policy.service,
            environment=execution.policy.environment,
            resource_access_policy=resource_access_policy,
        )
        if not execution.can_retry:
            raise ValidationError(
                {
                    "status": [
                        f"Execution in '{execution.status}' status with {execution.attempt_count}/{execution.max_attempts} attempts is not eligible for retry."
                    ]
                }
            )
        try:
            _execute_controlled_action(
                organization=organization,
                execution=execution,
                actor=actor,
                correlation_id=correlation_id,
                resource_access_policy=resource_access_policy,
            )
        except (ValueError, ValidationError, PermissionDenied, Http404, DjangoValidationError) as exc:
            execution.status = PolicyExecution.Status.FAILED
            execution.error_message = str(exc)[:1000]
            execution.result_summary = "Retry failed safely; verify target scope and permissions."
            execution.save()

        record_authorization_audit(
            organization=organization,
            actor=actor,
            action="policy.execution_retried",
            target_type="policy_execution",
            target_id=execution.id,
            correlation_id=correlation_id,
            metadata={
                "action_type": execution.action_type,
                "status": execution.status,
                "attempt_count": execution.attempt_count,
            },
        )
        return execution
