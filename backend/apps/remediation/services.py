"""Service-layer enforcement for Tier-governed remediation actions.

Every execution MUST pass:
1. Organization membership & tenant isolation.
2. Independent Action Authorization Tier evaluation (Tier 1-5) decoupled from SOC tier.
3. Mandatory verified regulatory non-bypass check.
4. Separation of duties (SoD) for Tier 3 & Tier 4 approvals.
5. Explicit dry-run labeling (simulated execution is NEVER recorded as 'executed_live').
6. Immutable AuthorizationAuditLog entry on both allowed and denied outcomes.
"""

from __future__ import annotations

from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied, ValidationError

from apps.accounts.models import User
from apps.incidents.models import Incident
from apps.organizations.models import Organization
from apps.rbac.governance import evaluate_action_authorization
from apps.rbac.models import AuthorizationAuditLog
from apps.rbac.services import record_authorization_audit
from apps.remediation.models import RemediationActionDefinition, RemediationExecution
from apps.services.models import Asset


def execute_remediation_request(
    *,
    organization: Organization,
    actor: User,
    incident: Incident,
    action_definition: RemediationActionDefinition,
    idempotency_key: str,
    actor_soc_tier: str,
    actor_permissions: set[str] | frozenset[str],
    target_asset: Asset | None = None,
    requested_by: User | None = None,
    approved_by: User | None = None,
    approval_rationale: str = "",
    is_within_policy_scope: bool = False,
    policy_allows_auto_execution: bool = False,
    is_emergency: bool = False,
    violates_mandatory_regulatory: bool = False,
    is_platform_admin: bool = False,
    is_org_owner: bool = False,
    correlation_id: str = "",
    dry_run: bool = True,
) -> RemediationExecution:
    """Evaluate authorization and perform a safe dry-run (or blocked) remediation record."""
    if incident.organization_id != organization.id:
        raise PermissionDenied("Cross-tenant incident access denied.", code="cross_tenant_denied")
    if action_definition.organization_id != organization.id:
        raise PermissionDenied("Cross-tenant remediation action denied.", code="cross_tenant_denied")
    if target_asset is not None and target_asset.organization_id != organization.id:
        raise PermissionDenied("Cross-tenant target asset denied.", code="cross_tenant_denied")

    requester = requested_by or actor
    decision = evaluate_action_authorization(
        action_tier=action_definition.action_tier,
        actor_soc_tier=actor_soc_tier,
        actor_permissions=actor_permissions,
        actor_id=actor.id,
        requester_id=requester.id,
        has_explicit_approval=approved_by is not None,
        approver_id=approved_by.id if approved_by is not None else None,
        is_within_policy_scope=is_within_policy_scope,
        policy_allows_auto_execution=policy_allows_auto_execution,
        is_emergency=is_emergency,
        violates_mandatory_regulatory=violates_mandatory_regulatory,
        is_platform_admin=is_platform_admin,
        is_org_owner=is_org_owner,
    )

    if not decision.allowed:
        record_authorization_audit(
            organization=organization,
            actor=actor,
            action="remediation.execute.denied",
            target_type="remediation_action_definition",
            target_id=action_definition.id,
            outcome=AuthorizationAuditLog.Outcome.DENIED,
            correlation_id=correlation_id,
            metadata={
                "incident_id": str(incident.id),
                "action_code": action_definition.code,
                "action_tier": int(action_definition.action_tier),
                "actor_soc_tier": actor_soc_tier,
                "reason_code": decision.reason_code,
            },
        )
        raise PermissionDenied(decision.message, code=decision.reason_code)

    # Live connector execution is intentionally blocked until adapter is independently approved.
    if not dry_run and (
        not action_definition.live_connector_enabled
        or action_definition.adapter_name == "dry_run_simulator"
    ):
        raise ValidationError(
            {
                "dry_run": [
                    f"Live connector for '{action_definition.code}' is disabled. Use dry_run=True to simulate safely."
                ]
            },
            code="live_connector_disabled",
        )

    now = timezone.now()
    with transaction.atomic():
        existing = RemediationExecution.objects.filter(
            organization=organization,
            idempotency_key=idempotency_key,
        ).first()
        if existing is not None:
            if (
                existing.incident_id != incident.id
                or existing.action_definition_id != action_definition.id
            ):
                raise ValidationError(
                    {"idempotency_key": ["Idempotency key already belongs to a different incident or action."]},
                    code="idempotency_key_conflict",
                )
            return existing

        execution_status = (
            RemediationExecution.Status.DRY_RUN_COMPLETED
            if dry_run
            else RemediationExecution.Status.EXECUTED_LIVE
        )
        execution = RemediationExecution.objects.create(
            organization=organization,
            incident=incident,
            action_definition=action_definition,
            target_asset=target_asset,
            idempotency_key=idempotency_key,
            action_tier_snapshot=int(action_definition.action_tier),
            actor_soc_tier_snapshot=actor_soc_tier,
            is_dry_run=dry_run,
            status=execution_status,
            requested_by=requester,
            approved_by=approved_by,
            approval_rationale=(approval_rationale or "").strip()[:1000],
            approved_at=now if approved_by is not None else None,
            executed_at=now,
            authorization_reason_code=decision.reason_code,
            outcome_summary=(
                f"SIMULATED DRY-RUN: '{action_definition.code}' evaluated and simulated safely without modifying live infrastructure."
                if dry_run
                else f"Live connector '{action_definition.adapter_name}' executed '{action_definition.code}'."
            ),
        )
        record_authorization_audit(
            organization=organization,
            actor=actor,
            action="remediation.execute.simulated" if dry_run else "remediation.execute.live",
            target_type="remediation_execution",
            target_id=execution.id,
            outcome=AuthorizationAuditLog.Outcome.SUCCESS,
            correlation_id=correlation_id,
            metadata={
                "incident_id": str(incident.id),
                "action_code": action_definition.code,
                "action_tier": int(action_definition.action_tier),
                "actor_soc_tier": actor_soc_tier,
                "is_dry_run": dry_run,
                "reason_code": decision.reason_code,
            },
        )
        return execution
