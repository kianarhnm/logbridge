"""Organization-scoped REST API for Tier-governed Remediation actions and safe dry-run executions.

Safety invariants:
- No arbitrary shell, SQL, SSH, or script execution.
- Real firewall/EDR/IAM/VPN/SIEM/network connectors remain disabled by default.
- dry_run=False is rejected unless live_connector_enabled=True AND adapter != dry_run_simulator.
- Simulated executions are strictly recorded as 'dry_run_completed' (never 'executed_live').
- Action Authorization Tiers (1-5) are strictly enforced server-side and decoupled from SOC tier.
- Tier 5 actions are unconditionally blocked for ALL roles including org owners and platform admins.
- Permissions and SOC tier are derived strictly server-side from database role assignments.
"""

from __future__ import annotations

import uuid

from django.db import IntegrityError, transaction
from django.http import Http404
from django.utils import timezone
from drf_spectacular.utils import extend_schema
from rest_framework import serializers, status
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.permissions import IsEligibleAccount, IsVerifiedAccount
from apps.collaboration.models import EvidenceShare
from apps.core.pagination import StandardResultsSetPagination
from apps.incidents.models import Incident, IncidentEvidenceItem
from apps.organizations.models import Organization, OrganizationMembership
from apps.organizations.tenancy import resolve_organization_for_user
from apps.policies.governance import (
    ThreeStateResult,
    evaluate_incident_policy_obligations,
    normalize_condition_state,
)
from apps.policies.models import PolicyDomain, PolicyEnforcementMode, PolicyEvaluation
from apps.rbac.engine import get_effective_permissions, has_permission, require_permission
from apps.rbac.governance import ActionAuthorizationTier, SOCTier
from apps.rbac.models import AuthorizationAuditLog, MembershipRole
from apps.rbac.services import record_authorization_audit
from apps.remediation.models import RemediationActionDefinition, RemediationExecution
from apps.remediation.services import execute_remediation_request
from apps.services.models import Asset


def _corr_id(request: Request) -> str:
    return (
        request.headers.get("X-Correlation-ID")
        or request.headers.get("X-Request-ID")
        or ""
    ).strip()[:128]


def _get_action_def(org: Organization, action_id: uuid.UUID) -> RemediationActionDefinition:
    obj = RemediationActionDefinition.objects.filter(organization=org, pk=action_id).first()
    if obj is None:
        raise Http404("Remediation action definition not found.")
    return obj


def _get_execution(org: Organization, execution_id: uuid.UUID) -> RemediationExecution:
    obj = (
        RemediationExecution.objects.select_related(
            "incident",
            "action_definition",
            "target_asset",
            "policy_evaluation",
            "policy_evaluation__policy",
            "requested_by",
            "approved_by",
        )
        .filter(organization=org, pk=execution_id)
        .first()
    )
    if obj is None:
        raise Http404("Remediation execution not found.")
    return obj


def _resolve_actor_soc_tier(membership: OrganizationMembership) -> str:
    """Derive actor SOC tier conservatively from active MembershipRole slugs (never client input)."""
    role_slugs = {
        s.lower()
        for s in MembershipRole.objects.filter(
            organization_membership=membership,
            role__is_active=True,
        ).values_list("role__slug", flat=True)
    }
    if any("l3" in slug for slug in role_slugs):
        return SOCTier.L3.value
    if any("l2" in slug for slug in role_slugs):
        return SOCTier.L2.value
    if any("l1" in slug for slug in role_slugs):
        return SOCTier.L1.value
    return SOCTier.UNASSIGNED.value


_FAIL_CLOSED_EVAL_STATUSES: frozenset[str] = frozenset(
    {
        PolicyEvaluation.EvaluationStatus.MATCHED,
        PolicyEvaluation.EvaluationStatus.INSUFFICIENT_DATA,
        PolicyEvaluation.EvaluationStatus.UNSUPPORTED,
        PolicyEvaluation.EvaluationStatus.EVALUATION_ERROR,
    }
)


def _require_incident_view_scope(
    *,
    request: Request,
    organization: Organization,
    incident: Incident,
    action_label: str,
) -> None:
    if not has_permission(
        request.user,
        "incident.view",
        organization,
        resource=incident.service,
        environment=incident.environment,
    ):
        record_authorization_audit(
            organization=organization,
            actor=request.user,
            action=action_label,
            target_type="incident",
            target_id=incident.id,
            outcome=AuthorizationAuditLog.Outcome.DENIED,
            correlation_id=_corr_id(request),
            metadata={"reason_code": "incident_scope_denied"},
        )
        raise PermissionDenied(
            "Missing scoped 'incident.view' permission for this incident's service/environment.",
            code="permission_denied",
        )


# --- Serializers ---


class RemediationActionDefinitionSerializer(serializers.ModelSerializer):
    class Meta:
        model = RemediationActionDefinition
        fields = [
            "id",
            "organization",
            "code",
            "name",
            "description",
            "action_tier",
            "target_scope_type",
            "rollback_procedure",
            "preconditions",
            "adapter_name",
            "live_connector_enabled",
            "is_destructive",
            "is_enabled",
            "created_at",
            "updated_at",
        ]
        read_only_fields = fields


class RemediationExecutionSerializer(serializers.ModelSerializer):
    action_code = serializers.CharField(source="action_definition.code", read_only=True)
    action_name = serializers.CharField(source="action_definition.name", read_only=True)
    incident_title = serializers.CharField(source="incident.title", read_only=True)
    requested_by_email = serializers.EmailField(source="requested_by.email", read_only=True)
    approved_by_email = serializers.EmailField(source="approved_by.email", read_only=True, default=None)

    class Meta:
        model = RemediationExecution
        fields = [
            "id",
            "organization",
            "incident",
            "incident_title",
            "action_definition",
            "action_code",
            "action_name",
            "target_asset",
            "policy_evaluation",
            "idempotency_key",
            "action_tier_snapshot",
            "actor_soc_tier_snapshot",
            "is_dry_run",
            "status",
            "requested_by",
            "requested_by_email",
            "approved_by",
            "approved_by_email",
            "approval_rationale",
            "approved_at",
            "executed_at",
            "expires_at",
            "authorization_reason_code",
            "outcome_summary",
            "created_at",
            "updated_at",
        ]
        read_only_fields = fields


class RemediationExecutionRequestSerializer(serializers.Serializer):
    incident_id = serializers.UUIDField()
    action_definition_id = serializers.UUIDField()
    target_asset_id = serializers.UUIDField(required=False, allow_null=True, default=None)
    policy_evaluation_id = serializers.UUIDField(required=False, allow_null=True, default=None)
    idempotency_key = serializers.CharField(min_length=4, max_length=180)
    dry_run = serializers.BooleanField(default=True)
    approval_rationale = serializers.CharField(required=False, allow_blank=True, default="", max_length=1000)


class RemediationApprovalSerializer(serializers.Serializer):
    rationale = serializers.CharField(min_length=5, max_length=1000)


class RemediationDryRunSerializer(serializers.Serializer):
    dry_run = serializers.BooleanField(default=True)


# --- Views ---


class RemediationActionListView(APIView):
    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Remediation"],
        summary="List bounded remediation action definitions",
        responses={200: RemediationActionDefinitionSerializer(many=True)},
    )
    def get(self, request: Request, slug: str) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        require_permission(request.user, "remediation.view", org, require_operational=False)
        qs = RemediationActionDefinition.objects.filter(organization=org).order_by("action_tier", "code")
        paginator = StandardResultsSetPagination()
        page = paginator.paginate_queryset(qs, request)
        return paginator.get_paginated_response(
            RemediationActionDefinitionSerializer(page, many=True).data
        )


class RemediationActionDetailView(APIView):
    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Remediation"],
        summary="Retrieve a remediation action definition",
        responses={200: RemediationActionDefinitionSerializer},
    )
    def get(self, request: Request, slug: str, action_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        require_permission(request.user, "remediation.view", org, require_operational=False)
        return Response(RemediationActionDefinitionSerializer(_get_action_def(org, action_id)).data)


class RemediationExecutionListCreateView(APIView):
    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Remediation"],
        summary="List remediation executions",
        responses={200: RemediationExecutionSerializer(many=True)},
    )
    def get(self, request: Request, slug: str) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        require_permission(request.user, "remediation.view", org, require_operational=False)
        qs = RemediationExecution.objects.select_related(
            "incident", "action_definition", "target_asset", "requested_by", "approved_by"
        ).filter(organization=org)
        st = (request.query_params.get("status") or "").strip()
        if st:
            if st not in RemediationExecution.Status.values:
                raise ValidationError({"status": [f"Unsupported status '{st}'."]})
            qs = qs.filter(status=st)
        paginator = StandardResultsSetPagination()
        page = paginator.paginate_queryset(qs, request)
        return paginator.get_paginated_response(RemediationExecutionSerializer(page, many=True).data)

    @extend_schema(
        tags=["Remediation"],
        summary="Create a remediation request (Tier 5 hard-blocked; Tier 3/4 require independent approval)",
        request=RemediationExecutionRequestSerializer,
        responses={201: RemediationExecutionSerializer},
    )
    def post(self, request: Request, slug: str) -> Response:
        org, membership = resolve_organization_for_user(user=request.user, slug=slug)
        require_permission(request.user, "action.tier.propose", org, require_operational=True)
        serializer = RemediationExecutionRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        incident = (
            Incident.objects.select_related("service", "environment")
            .filter(organization=org, pk=data["incident_id"])
            .first()
        )
        if incident is None:
            raise ValidationError({"incident_id": ["Incident not found in this organization."]})
        _require_incident_view_scope(
            request=request,
            organization=org,
            incident=incident,
            action_label="remediation.request.denied",
        )
        action_def = _get_action_def(org, data["action_definition_id"])

        target_asset = None
        if data["target_asset_id"] is not None:
            target_asset = Asset.objects.filter(organization=org, pk=data["target_asset_id"]).first()
            if target_asset is None:
                raise ValidationError({"target_asset_id": ["Asset not found in this organization."]})
            if target_asset.service_id is not None and target_asset.service_id != incident.service_id:
                raise ValidationError(
                    {"target_asset_id": ["Target asset does not belong to this incident's service."]},
                    code="target_asset_scope_mismatch",
                )
            if (
                target_asset.environment_id is not None
                and target_asset.environment_id != incident.environment_id
            ):
                raise ValidationError(
                    {"target_asset_id": ["Target asset environment does not match this incident's environment."]},
                    code="target_asset_scope_mismatch",
                )
        elif action_def.target_scope_type == "asset":
            raise ValidationError(
                {"target_asset_id": ["Asset-scoped remediation actions require an explicit target_asset_id."]},
                code="target_asset_required",
            )

        policy_eval = None
        if data["policy_evaluation_id"] is not None:
            policy_eval = PolicyEvaluation.objects.select_related("policy").filter(
                organization=org, pk=data["policy_evaluation_id"]
            ).first()
            if policy_eval is None:
                raise ValidationError({"policy_evaluation_id": ["PolicyEvaluation not found in this organization."]})
            if policy_eval.service_id is not None and policy_eval.service_id != incident.service_id:
                raise ValidationError(
                    {"policy_evaluation_id": ["PolicyEvaluation service scope does not match this incident's service."]},
                    code="policy_evaluation_scope_mismatch",
                )
            if (
                policy_eval.environment_id is not None
                and policy_eval.environment_id != incident.environment_id
            ):
                raise ValidationError(
                    {"policy_evaluation_id": ["PolicyEvaluation environment scope does not match this incident's environment."]},
                    code="policy_evaluation_scope_mismatch",
                )
            if (
                policy_eval.policy.domain == PolicyDomain.REGULATORY
                and policy_eval.policy.is_mandatory
                and not policy_eval.policy.source_verified
            ):
                record_authorization_audit(
                    organization=org,
                    actor=request.user,
                    action="remediation.request.denied",
                    target_type="policy_evaluation",
                    target_id=policy_eval.id,
                    outcome=AuthorizationAuditLog.Outcome.DENIED,
                    correlation_id=_corr_id(request),
                    metadata={"reason_code": "mandatory_regulatory_unverified"},
                )
                raise PermissionDenied(
                    "Blocked: mandatory regulatory policy source is unverified; cannot proceed.",
                    code="mandatory_regulatory_unverified",
                )

        tier = int(action_def.action_tier)
        if tier == int(ActionAuthorizationTier.PROHIBITED):
            record_authorization_audit(
                organization=org,
                actor=request.user,
                action="remediation.request.denied",
                target_type="remediation_action_definition",
                target_id=action_def.id,
                outcome=AuthorizationAuditLog.Outcome.DENIED,
                correlation_id=_corr_id(request),
                metadata={"reason_code": "action_tier_prohibited", "action_tier": tier},
            )
            raise PermissionDenied(
                "Blocked: Tier 5 actions are unconditionally prohibited for all roles.",
                code="action_tier_prohibited",
            )

        if not data["dry_run"] and (
            not action_def.live_connector_enabled
            or action_def.adapter_name == "dry_run_simulator"
        ):
            raise ValidationError(
                {
                    "dry_run": [
                        f"Live connector for '{action_def.code}' is disabled. Use dry_run=True to simulate safely."
                    ]
                },
                code="live_connector_disabled",
            )

        idempotency_key = data["idempotency_key"].strip()
        actor_soc_tier = _resolve_actor_soc_tier(membership)
        initial_status = (
            RemediationExecution.Status.PROPOSED
            if tier == int(ActionAuthorizationTier.RECOMMENDED)
            else RemediationExecution.Status.PENDING_APPROVAL
        )
        try:
            with transaction.atomic():
                existing = (
                    RemediationExecution.objects.select_related("incident", "action_definition")
                    .filter(organization=org, idempotency_key=idempotency_key)
                    .first()
                )
                if existing is not None:
                    if (
                        existing.incident_id != incident.id
                        or existing.action_definition_id != action_def.id
                    ):
                        raise ValidationError(
                            {"idempotency_key": ["Idempotency key already belongs to a different incident or action."]},
                            code="idempotency_key_conflict",
                        )
                    return Response(RemediationExecutionSerializer(existing).data, status=status.HTTP_200_OK)

                execution = RemediationExecution.objects.create(
                    organization=org,
                    incident=incident,
                    action_definition=action_def,
                    target_asset=target_asset,
                    policy_evaluation=policy_eval,
                    idempotency_key=idempotency_key,
                    action_tier_snapshot=tier,
                    actor_soc_tier_snapshot=actor_soc_tier,
                    is_dry_run=data["dry_run"],
                    status=initial_status,
                    requested_by=request.user,
                    approval_rationale=data["approval_rationale"].strip(),
                )
                record_authorization_audit(
                    organization=org,
                    actor=request.user,
                    action="remediation.requested",
                    target_type="remediation_execution",
                    target_id=execution.id,
                    outcome=AuthorizationAuditLog.Outcome.SUCCESS,
                    correlation_id=_corr_id(request),
                    metadata={"action_code": action_def.code, "action_tier": tier, "is_dry_run": execution.is_dry_run},
                )
        except IntegrityError as exc:
            existing = (
                RemediationExecution.objects.select_related("incident", "action_definition")
                .filter(organization=org, idempotency_key=idempotency_key)
                .first()
            )
            if (
                existing is not None
                and existing.incident_id == incident.id
                and existing.action_definition_id == action_def.id
            ):
                return Response(RemediationExecutionSerializer(existing).data, status=status.HTTP_200_OK)
            raise ValidationError(
                {"idempotency_key": ["Concurrent idempotency key conflict."]},
                code="idempotency_key_conflict",
            ) from exc
        return Response(RemediationExecutionSerializer(execution).data, status=status.HTTP_201_CREATED)


class RemediationExecutionDetailView(APIView):
    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Remediation"],
        summary="Retrieve a remediation execution record",
        responses={200: RemediationExecutionSerializer},
    )
    def get(self, request: Request, slug: str, execution_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        require_permission(request.user, "remediation.view", org, require_operational=False)
        return Response(RemediationExecutionSerializer(_get_execution(org, execution_id)).data)


class RemediationExecutionApproveView(APIView):
    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Remediation"],
        summary="Independently approve a pending remediation execution (enforces SoD)",
        request=RemediationApprovalSerializer,
        responses={200: RemediationExecutionSerializer},
    )
    def post(self, request: Request, slug: str, execution_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        require_permission(request.user, "action.tier.approve", org, require_operational=True)
        serializer = RemediationApprovalSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        denied_payload: tuple[str, str, uuid.UUID, str, str] | None = None
        with transaction.atomic():
            execution = (
                RemediationExecution.objects.select_for_update()
                .select_related(
                    "incident",
                    "incident__service",
                    "incident__environment",
                    "action_definition",
                    "target_asset",
                    "requested_by",
                    "approved_by",
                )
                .filter(organization=org, pk=execution_id)
                .first()
            )
            if execution is None:
                raise Http404("Remediation execution not found.")
            if not has_permission(
                request.user,
                "incident.view",
                org,
                resource=execution.incident.service,
                environment=execution.incident.environment,
            ):
                denied_payload = (
                    "incident",
                    "remediation.approve.denied",
                    execution.incident.id,
                    "incident_scope_denied",
                    "Missing scoped 'incident.view' permission for this incident's service/environment.",
                )
            elif (
                int(execution.action_tier_snapshot) == int(ActionAuthorizationTier.PROHIBITED)
                or int(execution.action_definition.action_tier) == int(ActionAuthorizationTier.PROHIBITED)
            ):
                denied_payload = (
                    "remediation_execution",
                    "remediation.approve.denied",
                    execution.id,
                    "action_tier_prohibited",
                    "Blocked: Tier 5 actions are unconditionally prohibited for all roles.",
                )
            elif execution.status != RemediationExecution.Status.PENDING_APPROVAL:
                raise ValidationError(
                    {"status": [f"Only pending_approval executions can be approved (current: '{execution.status}')."]}
                )
            elif execution.requested_by_id == request.user.id:
                denied_payload = (
                    "remediation_execution",
                    "remediation.approve.denied",
                    execution.id,
                    "sod_self_approval_denied",
                    "Separation of duties required: requester cannot approve their own remediation.",
                )
            else:
                execution.approved_by = request.user
                execution.approved_at = timezone.now()
                execution.approval_rationale = serializer.validated_data["rationale"].strip()
                execution.status = RemediationExecution.Status.APPROVED
                execution.save()
                record_authorization_audit(
                    organization=org,
                    actor=request.user,
                    action="remediation.approved",
                    target_type="remediation_execution",
                    target_id=execution.id,
                    outcome=AuthorizationAuditLog.Outcome.SUCCESS,
                    correlation_id=_corr_id(request),
                    metadata={"action_tier": execution.action_tier_snapshot},
                )
        if denied_payload is not None:
            target_type, action_label, target_id, reason_code, message = denied_payload
            record_authorization_audit(
                organization=org,
                actor=request.user,
                action=action_label,
                target_type=target_type,
                target_id=target_id,
                outcome=AuthorizationAuditLog.Outcome.DENIED,
                correlation_id=_corr_id(request),
                metadata={"reason_code": reason_code},
            )
            raise PermissionDenied(message, code=reason_code)
        return Response(RemediationExecutionSerializer(execution).data)


class RemediationExecutionDryRunView(APIView):
    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Remediation"],
        summary="Execute a safe simulated dry-run through the tier authorization engine",
        request=RemediationDryRunSerializer,
        responses={200: RemediationExecutionSerializer},
    )
    def post(self, request: Request, slug: str, execution_id: uuid.UUID) -> Response:
        org, membership = resolve_organization_for_user(user=request.user, slug=slug)
        require_permission(request.user, "remediation.execute", org, require_operational=True)
        serializer = RemediationDryRunSerializer(data=request.data or {})
        serializer.is_valid(raise_exception=True)
        dry_run = serializer.validated_data["dry_run"]

        execution = _get_execution(org, execution_id)
        _require_incident_view_scope(
            request=request,
            organization=org,
            incident=execution.incident,
            action_label="remediation.dry_run.denied",
        )
        if not dry_run and (
            not execution.action_definition.live_connector_enabled
            or execution.action_definition.adapter_name == "dry_run_simulator"
        ):
            raise ValidationError(
                {
                    "dry_run": [
                        f"Live connector for '{execution.action_definition.code}' is disabled. Use dry_run=True."
                    ]
                },
                code="live_connector_disabled",
            )

        target_env = execution.target_asset.environment if execution.target_asset_id else None
        actor_permissions = frozenset(
            get_effective_permissions(
                request.user,
                org,
                resource=execution.incident.service,
                environment=target_env or execution.incident.environment,
            )
        )
        actor_soc_tier = _resolve_actor_soc_tier(membership)
        violates_mandatory = False
        policy_state_value: str | None = None
        policy_scope_matches = False
        obligation_blocked = False
        if execution.policy_evaluation_id is not None:
            from apps.incidents.governance_api import _resolve_policy_control_mapping

            ev = execution.policy_evaluation
            if ev.service_id is not None and ev.service_id != execution.incident.service_id:
                raise ValidationError(
                    {"policy_evaluation": ["PolicyEvaluation service scope does not match this incident's service."]},
                    code="policy_evaluation_scope_mismatch",
                )
            if (
                ev.environment_id is not None
                and ev.environment_id != execution.incident.environment_id
            ):
                raise ValidationError(
                    {"policy_evaluation": ["PolicyEvaluation environment scope does not match this incident's environment."]},
                    code="policy_evaluation_scope_mismatch",
                )
            policy_state_value = (
                ThreeStateResult.INSUFFICIENT_DATA.value
                if ev.evaluation_status == PolicyEvaluation.EvaluationStatus.EVALUATION_ERROR
                else normalize_condition_state(ev.evaluation_status, ev.condition_result).value
            )
            policy_scope_matches = policy_state_value == ThreeStateResult.MET.value
            pol = ev.policy
            control_map = _resolve_policy_control_mapping(org, pol)
            evidence_count = (
                IncidentEvidenceItem.objects.filter(
                    organization=org, incident=execution.incident
                ).count()
                + EvidenceShare.objects.filter(
                    organization=org, incident=execution.incident
                ).count()
            )
            has_indep_approval = bool(
                execution.approved_by_id is not None
                and execution.approved_by_id != execution.requested_by_id
            )
            obligation_eval = evaluate_incident_policy_obligations(
                framework_code=control_map["framework_code"],
                requirement_ref=control_map["requirement_ref"],
                control_code=control_map["control_code"],
                control_applicable=control_map["control_applicable"],
                control_not_applicable_justification=control_map["control_not_applicable_justification"],
                policy_id=str(pol.id),
                policy_domain=pol.domain,
                is_mandatory=bool(pol.is_mandatory),
                regulatory_source_verified=control_map["regulatory_source_verified"],
                enforcement_mode=pol.enforcement_mode,
                policy_condition_state=policy_state_value,
                incident_id=str(execution.incident_id),
                incident_category=execution.incident.incident_category,
                incident_priority=getattr(execution.incident, "priority", "") or execution.incident.severity,
                incident_service_id=(
                    str(execution.incident.service_id) if execution.incident.service_id else None
                ),
                incident_environment_id=(
                    str(execution.incident.environment_id)
                    if execution.incident.environment_id
                    else None
                ),
                policy_service_id=str(ev.service_id) if ev.service_id else None,
                policy_environment_id=str(ev.environment_id) if ev.environment_id else None,
                target_asset_id=str(execution.target_asset_id) if execution.target_asset_id else None,
                target_asset_service_id=(
                    str(execution.target_asset.service_id)
                    if execution.target_asset_id and execution.target_asset.service_id is not None
                    else None
                ),
                target_asset_environment_id=(
                    str(execution.target_asset.environment_id)
                    if execution.target_asset_id and execution.target_asset.environment_id is not None
                    else None
                ),
                target_scope_type=execution.action_definition.target_scope_type,
                soc_tier=actor_soc_tier,
                action_code=execution.action_definition.code,
                action_tier=int(execution.action_tier_snapshot),
                is_destructive=bool(execution.action_definition.is_destructive),
                has_rollback_procedure=bool(
                    (execution.action_definition.rollback_procedure or "").strip()
                ),
                has_independent_approval=has_indep_approval,
                requester_id=str(execution.requested_by_id) if execution.requested_by_id else None,
                approver_id=str(execution.approved_by_id) if execution.approved_by_id else None,
                evidence_count=evidence_count,
                is_emergency=False,
                audit_reference=_corr_id(request),
            )
            if (
                "mandatory_regulatory_source_unverified" in obligation_eval.blockers
                or "mandatory_regulatory_not_met" in obligation_eval.blockers
            ):
                violates_mandatory = True
            elif pol.domain == PolicyDomain.REGULATORY and pol.is_mandatory:
                if not pol.source_verified:
                    violates_mandatory = True
                elif (
                    pol.enforcement_mode == PolicyEnforcementMode.ENFORCE_BLOCK
                    and ev.evaluation_status in _FAIL_CLOSED_EVAL_STATUSES
                ):
                    violates_mandatory = True
            if obligation_eval.decision == "block" or (
                not dry_run and obligation_eval.decision == "insufficient_data"
            ):
                obligation_blocked = True

        has_required_target = (
            execution.action_definition.target_scope_type != "asset"
            or execution.target_asset_id is not None
        )
        is_within_policy_scope = bool(
            has_required_target and policy_scope_matches and not obligation_blocked
        )
        if execution.target_asset_id is not None and (
            (
                execution.target_asset.service_id is not None
                and execution.target_asset.service_id != execution.incident.service_id
            )
            or (
                execution.target_asset.environment_id is not None
                and execution.target_asset.environment_id != execution.incident.environment_id
            )
        ):
            is_within_policy_scope = False

        # Idempotent call: delegate core tier/SoD/audit enforcement to execute_remediation_request.
        sim_key = f"{execution.idempotency_key}:run"
        result = execute_remediation_request(
            organization=org,
            actor=request.user,
            incident=execution.incident,
            action_definition=execution.action_definition,
            idempotency_key=sim_key,
            actor_soc_tier=actor_soc_tier,
            actor_permissions=actor_permissions,
            target_asset=execution.target_asset,
            requested_by=execution.requested_by,
            approved_by=execution.approved_by,
            approval_rationale=execution.approval_rationale,
            is_within_policy_scope=is_within_policy_scope,
            policy_allows_auto_execution=False,
            is_emergency=False,
            violates_mandatory_regulatory=violates_mandatory,
            is_platform_admin=bool(
                getattr(request.user, "is_superuser", False) or getattr(request.user, "is_staff", False)
            ),
            is_org_owner=bool(membership.is_owner),
            correlation_id=_corr_id(request),
            dry_run=dry_run,
        )
        return Response(RemediationExecutionSerializer(result).data)
