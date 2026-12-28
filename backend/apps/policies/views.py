"""Organization-scoped DRF views for the L8 Operational Policy Engine."""

from __future__ import annotations

import uuid

from rest_framework import status
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.permissions import IsEligibleAccount, IsVerifiedAccount
from apps.organizations.tenancy import resolve_organization_for_user
from apps.policies.models import OperationalPolicy
from apps.policies.registry import get_policy_catalog_payload
from apps.policies.serializers import (
    OperationalPolicyCreateSerializer,
    OperationalPolicySerializer,
    OperationalPolicyUpdateSerializer,
    PolicyBatchEvaluateRequestSerializer,
    PolicyEvaluateRequestSerializer,
    PolicyEvaluationSerializer,
    PolicyExecutionDecisionSerializer,
    PolicyExecutionSerializer,
    PolicyRevisionSerializer,
    PolicyStatusChangeSerializer,
)
from apps.policies.services import (
    _require_policy_access,
    create_policy,
    decide_policy_execution,
    evaluate_applicable_policies,
    evaluate_policy,
    get_policy,
    get_policy_overview_stats,
    list_policies,
    list_policy_evaluations,
    list_policy_executions,
    list_policy_revisions,
    retry_policy_execution,
    set_policy_status,
    update_policy,
)


def _correlation_id(request: Request) -> str:
    return str(getattr(request, "correlation_id", "") or request.headers.get("X-Request-ID", ""))[:64]


def _parse_optional_uuid(raw: str | None, *, field_name: str) -> uuid.UUID | None:
    if not raw or not str(raw).strip():
        return None
    try:
        return uuid.UUID(str(raw).strip())
    except ValueError as exc:
        raise ValidationError({field_name: [f"Invalid UUID for {field_name}."]}) from exc


class _BasePolicyAPIView(APIView):
    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]


class PolicyCatalogView(_BasePolicyAPIView):
    """Return bounded categories, conditions, actions, and explicit scheduler limitations."""

    def get(self, request: Request, slug: str) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        _require_policy_access(actor=request.user, organization=org, mode="view")
        return Response(get_policy_catalog_payload(), status=status.HTTP_200_OK)


class PolicyOverviewView(_BasePolicyAPIView):
    """Return real aggregate policy, evaluation, and execution counts."""

    def get(self, request: Request, slug: str) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        stats = get_policy_overview_stats(organization=org, actor=request.user)
        return Response(stats, status=status.HTTP_200_OK)


class PolicyListCreateView(_BasePolicyAPIView):
    """List or create organization-scoped operational policies."""

    def get(self, request: Request, slug: str) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        include_archived = str(request.query_params.get("include_archived", "")).lower() in {
            "1",
            "true",
            "yes",
        }
        service_id = _parse_optional_uuid(request.query_params.get("service_id"), field_name="service_id")
        items = list_policies(
            organization=org,
            actor=request.user,
            category=(request.query_params.get("category") or "").strip() or None,
            status_filter=(request.query_params.get("status") or "").strip() or None,
            include_archived=include_archived,
            service_id=service_id,
        )
        return Response(
            {
                "execution_mode": "on_demand",
                "scheduler_enabled": False,
                "results": OperationalPolicySerializer(items, many=True).data,
            },
            status=status.HTTP_200_OK,
        )

    def post(self, request: Request, slug: str) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        serializer = OperationalPolicyCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        policy = create_policy(
            organization=org,
            actor=request.user,
            name=serializer.validated_data["name"],
            description=serializer.validated_data.get("description", ""),
            category=serializer.validated_data["category"],
            severity=serializer.validated_data["severity"],
            service_id=serializer.validated_data.get("service_id"),
            environment_id=serializer.validated_data.get("environment_id"),
            condition_config=serializer.validated_data["condition_config"],
            evaluation_config=serializer.validated_data.get("evaluation_config"),
            response_config=serializer.validated_data.get("response_config"),
            enabled=serializer.validated_data.get("enabled", True),
            change_summary=serializer.validated_data.get("change_summary", ""),
            correlation_id=_correlation_id(request),
        )
        return Response(
            OperationalPolicySerializer(policy).data,
            status=status.HTTP_201_CREATED,
        )


class PolicyDetailView(_BasePolicyAPIView):
    """Retrieve or update an operational policy (updates create immutable revisions)."""

    def get(self, request: Request, slug: str, policy_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        policy = get_policy(organization=org, actor=request.user, policy_id=policy_id)
        return Response(OperationalPolicySerializer(policy).data, status=status.HTTP_200_OK)

    def patch(self, request: Request, slug: str, policy_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        serializer = OperationalPolicyUpdateSerializer(data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        policy = update_policy(
            organization=org,
            actor=request.user,
            policy_id=policy_id,
            payload=dict(serializer.validated_data),
            correlation_id=_correlation_id(request),
        )
        return Response(OperationalPolicySerializer(policy).data, status=status.HTTP_200_OK)


class _PolicyStatusView(_BasePolicyAPIView):
    target_status: str = OperationalPolicy.Status.ENABLED

    def post(self, request: Request, slug: str, policy_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        serializer = PolicyStatusChangeSerializer(data=request.data or {})
        serializer.is_valid(raise_exception=True)
        policy = set_policy_status(
            organization=org,
            actor=request.user,
            policy_id=policy_id,
            target_status=self.target_status,
            change_summary=serializer.validated_data.get("change_summary", ""),
            correlation_id=_correlation_id(request),
        )
        return Response(OperationalPolicySerializer(policy).data, status=status.HTTP_200_OK)


class PolicyEnableView(_PolicyStatusView):
    target_status = OperationalPolicy.Status.ENABLED


class PolicyDisableView(_PolicyStatusView):
    target_status = OperationalPolicy.Status.DISABLED


class PolicyArchiveView(_PolicyStatusView):
    target_status = OperationalPolicy.Status.ARCHIVED


class PolicyRevisionListView(_BasePolicyAPIView):
    """Return immutable revision history for one operational policy."""

    def get(self, request: Request, slug: str, policy_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        revisions = list_policy_revisions(
            organization=org, actor=request.user, policy_id=policy_id
        )
        return Response(
            {"results": PolicyRevisionSerializer(revisions, many=True).data},
            status=status.HTTP_200_OK,
        )


class PolicyEvaluateSingleView(_BasePolicyAPIView):
    """Evaluate one operational policy on demand."""

    def post(self, request: Request, slug: str, policy_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        serializer = PolicyEvaluateRequestSerializer(data=request.data or {})
        serializer.is_valid(raise_exception=True)
        evaluation, executions, created_new = evaluate_policy(
            organization=org,
            actor=request.user,
            policy_id=policy_id,
            idempotency_key=serializer.validated_data.get("idempotency_key", ""),
            correlation_id=_correlation_id(request),
        )
        return Response(
            {
                "created_new": created_new,
                "execution_mode": "on_demand",
                "scheduler_enabled": False,
                "evaluation": PolicyEvaluationSerializer(evaluation).data,
                "executions": PolicyExecutionSerializer(executions, many=True).data,
            },
            status=status.HTTP_201_CREATED if created_new else status.HTTP_200_OK,
        )


class PolicyBatchEvaluateView(_BasePolicyAPIView):
    """Evaluate all applicable enabled policies on demand (bounded batch)."""

    def post(self, request: Request, slug: str) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        serializer = PolicyBatchEvaluateRequestSerializer(data=request.data or {})
        serializer.is_valid(raise_exception=True)
        results = evaluate_applicable_policies(
            organization=org,
            actor=request.user,
            category=serializer.validated_data.get("category"),
            service_id=serializer.validated_data.get("service_id"),
            correlation_id=_correlation_id(request),
        )
        return Response(
            {
                "execution_mode": "on_demand",
                "scheduler_enabled": False,
                "evaluated_count": len(results),
                "results": results,
            },
            status=status.HTTP_200_OK,
        )


class PolicyEvaluationHistoryView(_BasePolicyAPIView):
    """List immutable policy evaluation history."""

    def get(self, request: Request, slug: str) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        policy_id = _parse_optional_uuid(request.query_params.get("policy_id"), field_name="policy_id")
        items = list_policy_evaluations(
            organization=org,
            actor=request.user,
            policy_id=policy_id,
            evaluation_status=(request.query_params.get("evaluation_status") or "").strip() or None,
        )
        return Response(
            {"results": PolicyEvaluationSerializer(items, many=True).data},
            status=status.HTTP_200_OK,
        )


class PolicyExecutionHistoryView(_BasePolicyAPIView):
    """List controlled policy execution / recommendation / approval history."""

    def get(self, request: Request, slug: str) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        policy_id = _parse_optional_uuid(request.query_params.get("policy_id"), field_name="policy_id")
        items = list_policy_executions(
            organization=org,
            actor=request.user,
            policy_id=policy_id,
            status_filter=(request.query_params.get("status") or "").strip() or None,
        )
        return Response(
            {"results": PolicyExecutionSerializer(items, many=True).data},
            status=status.HTTP_200_OK,
        )


class PolicyExecutionDecideView(_BasePolicyAPIView):
    """Approve or reject a pending_approval policy execution with required rationale."""

    def post(self, request: Request, slug: str, execution_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        serializer = PolicyExecutionDecisionSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        execution = decide_policy_execution(
            organization=org,
            actor=request.user,
            execution_id=execution_id,
            decision=serializer.validated_data["decision"],
            decision_note=serializer.validated_data["decision_note"],
            correlation_id=_correlation_id(request),
        )
        return Response(PolicyExecutionSerializer(execution).data, status=status.HTTP_200_OK)


class PolicyExecutionRetryView(_BasePolicyAPIView):
    """Safely retry an eligible failed policy execution."""

    def post(self, request: Request, slug: str, execution_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        execution = retry_policy_execution(
            organization=org,
            actor=request.user,
            execution_id=execution_id,
            correlation_id=_correlation_id(request),
        )
        return Response(PolicyExecutionSerializer(execution).data, status=status.HTTP_200_OK)
