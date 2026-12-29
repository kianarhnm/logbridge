"""Organization-scoped REST API for PolicyException governance.

Invariants enforced:
- Mandatory regulatory/legal policies (domain='regulatory' and is_mandatory=True)
  can NEVER receive an exception/waiver.
- Policy exceptions require a reason, compensating controls, and a future expires_at.
- Separation of duties (SoD): requester cannot approve their own exception.
- Every create, approve, reject, and revoke action writes an immutable AuthorizationAuditLog.
- Cross-tenant access always fails closed (404 / 403).

Endpoints mounted under /api/v1/organizations/<slug>/:
- GET/POST  policies/exceptions/
- GET       policies/exceptions/<uuid:exception_id>/
- POST      policies/exceptions/<uuid:exception_id>/decide/
- POST      policies/exceptions/<uuid:exception_id>/revoke/
"""

from __future__ import annotations

import uuid
from typing import Any

from django.db import transaction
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
from apps.core.pagination import StandardResultsSetPagination
from apps.organizations.models import Organization
from apps.organizations.tenancy import resolve_organization_for_user
from apps.policies.models import OperationalPolicy, PolicyDomain, PolicyException
from apps.policies.services import _require_policy_access
from apps.rbac.engine import require_permission
from apps.rbac.models import AuthorizationAuditLog
from apps.rbac.services import record_authorization_audit


def _corr_id(request: Request) -> str:
    return (
        request.headers.get("X-Correlation-ID")
        or request.headers.get("X-Request-ID")
        or ""
    ).strip()[:128]


def _get_exception(org: Organization, exception_id: uuid.UUID) -> PolicyException:
    exc = (
        PolicyException.objects.select_related("policy", "requested_by", "approved_by")
        .filter(organization=org, pk=exception_id)
        .first()
    )
    if exc is None:
        raise Http404("Policy exception not found.")
    return exc


class PolicyExceptionSerializer(serializers.ModelSerializer):
    policy_name = serializers.CharField(source="policy.name", read_only=True)
    policy_domain = serializers.CharField(source="policy.domain", read_only=True)
    policy_is_mandatory = serializers.BooleanField(source="policy.is_mandatory", read_only=True)
    requested_by_email = serializers.EmailField(source="requested_by.email", read_only=True)
    approved_by_email = serializers.EmailField(source="approved_by.email", read_only=True, default=None)

    class Meta:
        model = PolicyException
        fields = [
            "id",
            "organization",
            "policy",
            "policy_name",
            "policy_domain",
            "policy_is_mandatory",
            "reason",
            "compensating_controls",
            "status",
            "requested_by",
            "requested_by_email",
            "approved_by",
            "approved_by_email",
            "approved_at",
            "expires_at",
            "created_at",
            "updated_at",
        ]
        read_only_fields = fields


class PolicyExceptionCreateSerializer(serializers.Serializer):
    policy_id = serializers.UUIDField()
    reason = serializers.CharField(min_length=10, max_length=2000)
    compensating_controls = serializers.CharField(min_length=10, max_length=2000)
    expires_at = serializers.DateTimeField()

    def validate_expires_at(self, value: Any) -> Any:
        if value <= timezone.now():
            raise serializers.ValidationError("Exception expiration timestamp must be in the future.")
        return value


class PolicyExceptionDecisionSerializer(serializers.Serializer):
    decision = serializers.ChoiceField(choices=[("approve", "Approve"), ("reject", "Reject")])
    notes = serializers.CharField(required=False, allow_blank=True, default="", max_length=1000)


class PolicyExceptionRevokeSerializer(serializers.Serializer):
    reason = serializers.CharField(required=False, allow_blank=True, default="", max_length=1000)


class PolicyExceptionListCreateView(APIView):
    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["PolicyExceptions"],
        summary="List policy exceptions for the organization",
        responses={200: PolicyExceptionSerializer(many=True)},
    )
    def get(self, request: Request, slug: str) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        _require_policy_access(actor=request.user, organization=org, mode="view")
        qs = PolicyException.objects.select_related(
            "policy", "requested_by", "approved_by"
        ).filter(organization=org)
        status_filter = (request.query_params.get("status") or "").strip()
        if status_filter:
            if status_filter not in PolicyException.Status.values:
                raise ValidationError({"status": [f"Unsupported status '{status_filter}'."]})
            qs = qs.filter(status=status_filter)
        policy_id = (request.query_params.get("policy_id") or "").strip()
        if policy_id:
            try:
                parsed = uuid.UUID(policy_id)
            except ValueError as exc:
                raise ValidationError({"policy_id": ["Invalid UUID."]}) from exc
            qs = qs.filter(policy_id=parsed)
        paginator = StandardResultsSetPagination()
        page = paginator.paginate_queryset(qs, request)
        return paginator.get_paginated_response(PolicyExceptionSerializer(page, many=True).data)

    @extend_schema(
        tags=["PolicyExceptions"],
        summary="Request a time-bounded policy exception (blocked for mandatory regulatory policies)",
        request=PolicyExceptionCreateSerializer,
        responses={201: PolicyExceptionSerializer},
    )
    def post(self, request: Request, slug: str) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        require_permission(request.user, "policy.exception.request", org, require_operational=True)
        serializer = PolicyExceptionCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        policy = OperationalPolicy.objects.filter(organization=org, pk=data["policy_id"]).first()
        if policy is None:
            raise ValidationError({"policy_id": ["OperationalPolicy not found in this organization."]})

        if policy.domain == PolicyDomain.REGULATORY and policy.is_mandatory:
            record_authorization_audit(
                organization=org,
                actor=request.user,
                action="policy_exception.request.denied",
                target_type="operational_policy",
                target_id=policy.id,
                outcome=AuthorizationAuditLog.Outcome.DENIED,
                correlation_id=_corr_id(request),
                metadata={"reason_code": "mandatory_regulatory_block"},
            )
            raise PermissionDenied(
                "Mandatory legal or regulatory policies cannot be bypassed by policy exceptions.",
                code="mandatory_regulatory_block",
            )

        with transaction.atomic():
            exc_obj = PolicyException.objects.create(
                organization=org,
                policy=policy,
                reason=data["reason"].strip(),
                compensating_controls=data["compensating_controls"].strip(),
                status=PolicyException.Status.REQUESTED,
                requested_by=request.user,
                expires_at=data["expires_at"],
            )
            record_authorization_audit(
                organization=org,
                actor=request.user,
                action="policy_exception.requested",
                target_type="policy_exception",
                target_id=exc_obj.id,
                outcome=AuthorizationAuditLog.Outcome.SUCCESS,
                correlation_id=_corr_id(request),
                metadata={"policy_id": str(policy.id), "expires_at": exc_obj.expires_at.isoformat()},
            )
        return Response(PolicyExceptionSerializer(exc_obj).data, status=status.HTTP_201_CREATED)


class PolicyExceptionDetailView(APIView):
    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["PolicyExceptions"],
        summary="Retrieve a policy exception",
        responses={200: PolicyExceptionSerializer},
    )
    def get(self, request: Request, slug: str, exception_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        _require_policy_access(actor=request.user, organization=org, mode="view")
        return Response(PolicyExceptionSerializer(_get_exception(org, exception_id)).data)


class PolicyExceptionDecideView(APIView):
    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["PolicyExceptions"],
        summary="Approve or reject a requested policy exception (enforces SoD)",
        request=PolicyExceptionDecisionSerializer,
        responses={200: PolicyExceptionSerializer},
    )
    def post(self, request: Request, slug: str, exception_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        require_permission(request.user, "policy.exception.approve", org, require_operational=True)
        serializer = PolicyExceptionDecisionSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        decision = serializer.validated_data["decision"]
        notes = serializer.validated_data["notes"].strip()

        denied_payload: tuple[uuid.UUID, str, str] | None = None
        with transaction.atomic():
            exc_obj = (
                PolicyException.objects.select_for_update()
                .select_related("policy", "requested_by", "approved_by")
                .filter(organization=org, pk=exception_id)
                .first()
            )
            if exc_obj is None:
                raise Http404("Policy exception not found.")
            if exc_obj.status != PolicyException.Status.REQUESTED:
                raise ValidationError(
                    {"status": [f"Only requested exceptions can be decided (current status: '{exc_obj.status}')."]}
                )

            if exc_obj.policy.domain == PolicyDomain.REGULATORY and exc_obj.policy.is_mandatory:
                denied_payload = (
                    exc_obj.id,
                    "mandatory_regulatory_block",
                    "Mandatory legal or regulatory policies cannot be bypassed by policy exceptions.",
                )
            elif exc_obj.requested_by_id == request.user.id:
                denied_payload = (
                    exc_obj.id,
                    "sod_self_approval_denied",
                    "Separation of duties required: requester cannot approve or reject their own exception.",
                )
            else:
                if decision == "approve" and exc_obj.expires_at <= timezone.now():
                    raise ValidationError(
                        {"expires_at": ["Cannot approve a policy exception whose expiration timestamp has already passed."]}
                    )

                exc_obj.approved_by = request.user
                exc_obj.approved_at = timezone.now()
                exc_obj.status = (
                    PolicyException.Status.APPROVED
                    if decision == "approve"
                    else PolicyException.Status.REJECTED
                )
                exc_obj.save()
                record_authorization_audit(
                    organization=org,
                    actor=request.user,
                    action=f"policy_exception.{decision}d" if decision == "approve" else "policy_exception.rejected",
                    target_type="policy_exception",
                    target_id=exc_obj.id,
                    outcome=AuthorizationAuditLog.Outcome.SUCCESS,
                    correlation_id=_corr_id(request),
                    metadata={"policy_id": str(exc_obj.policy_id), "notes": notes[:250]},
                )
        if denied_payload is not None:
            target_id, reason_code, message = denied_payload
            record_authorization_audit(
                organization=org,
                actor=request.user,
                action="policy_exception.decision.denied",
                target_type="policy_exception",
                target_id=target_id,
                outcome=AuthorizationAuditLog.Outcome.DENIED,
                correlation_id=_corr_id(request),
                metadata={"reason_code": reason_code},
            )
            raise PermissionDenied(message, code=reason_code)
        return Response(PolicyExceptionSerializer(exc_obj).data)


class PolicyExceptionRevokeView(APIView):
    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["PolicyExceptions"],
        summary="Revoke an active/requested policy exception",
        request=PolicyExceptionRevokeSerializer,
        responses={200: PolicyExceptionSerializer},
    )
    def post(self, request: Request, slug: str, exception_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        require_permission(request.user, "policy.exception.approve", org, require_operational=True)
        serializer = PolicyExceptionRevokeSerializer(data=request.data or {})
        serializer.is_valid(raise_exception=True)
        reason = serializer.validated_data["reason"].strip()

        with transaction.atomic():
            exc_obj = (
                PolicyException.objects.select_for_update()
                .select_related("policy", "requested_by", "approved_by")
                .filter(organization=org, pk=exception_id)
                .first()
            )
            if exc_obj is None:
                raise Http404("Policy exception not found.")
            if exc_obj.status not in {PolicyException.Status.REQUESTED, PolicyException.Status.APPROVED}:
                raise ValidationError(
                    {"status": [f"Cannot revoke exception in status '{exc_obj.status}'."]}
                )
            exc_obj.status = PolicyException.Status.REVOKED
            exc_obj.save()
            record_authorization_audit(
                organization=org,
                actor=request.user,
                action="policy_exception.revoked",
                target_type="policy_exception",
                target_id=exc_obj.id,
                outcome=AuthorizationAuditLog.Outcome.SUCCESS,
                correlation_id=_corr_id(request),
                metadata={"policy_id": str(exc_obj.policy_id), "reason": reason[:250]},
            )
        return Response(PolicyExceptionSerializer(exc_obj).data)
