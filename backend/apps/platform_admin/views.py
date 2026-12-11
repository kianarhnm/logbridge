"""DRF views for platform governance and organization support consent endpoints."""

from __future__ import annotations

import uuid

from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import status
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.permissions import IsEligibleAccount, IsVerifiedAccount
from apps.organizations.models import Organization
from apps.organizations.tenancy import resolve_organization_for_user
from apps.platform_admin.serializers import (
    PlatformAuditLogSerializer,
    PlatformExpertModerationSerializer,
    PlatformExpertSerializer,
    PlatformExpertVerifySkillsSerializer,
    PlatformMarketplaceOpsSerializer,
    PlatformOrganizationActionSerializer,
    PlatformOrganizationSummarySerializer,
    SupportAccessSessionApproveSerializer,
    SupportAccessSessionCreateSerializer,
    SupportAccessSessionDenySerializer,
    SupportAccessSessionSerializer,
)
from apps.platform_admin.services import (
    approve_org_support_session,
    deny_org_support_session,
    get_platform_observability,
    get_platform_overview,
    inspect_org_via_support_session,
    list_org_support_sessions,
    list_platform_audit_logs,
    list_platform_experts,
    list_platform_marketplace_ops,
    list_platform_organizations,
    list_platform_support_sessions,
    moderate_platform_expert,
    request_support_access_session,
    revoke_org_support_session,
    revoke_platform_support_session,
    update_platform_organization_status,
    verify_platform_expert_skills,
)


def _get_correlation_id(request: Request) -> str:
    return (
        request.headers.get("X-Correlation-ID")
        or request.headers.get("X-Request-ID")
        or ""
    ).strip()[:128]


def _parse_optional_uuid(raw_value: str | None, param_name: str) -> uuid.UUID | None:
    if raw_value is None or not raw_value.strip():
        return None
    try:
        return uuid.UUID(raw_value.strip())
    except ValueError as exc:
        raise ValidationError({param_name: [f"Query parameter '{param_name}' must be a valid UUID."]}) from exc


class PlatformOverviewView(APIView):
    """Platform-wide governance KPI overview."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(tags=["Platform Governance"], summary="Get platform governance overview counts")
    def get(self, request: Request) -> Response:
        overview = get_platform_overview(actor=request.user)
        return Response({"overview": overview}, status=status.HTTP_200_OK)


class PlatformObservabilityView(APIView):
    """Platform-wide sanitized health, latency, and pipeline backlog observability."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(tags=["Platform Governance"], summary="Get platform runtime and pipeline observability")
    def get(self, request: Request) -> Response:
        observability = get_platform_observability(actor=request.user)
        return Response({"observability": observability}, status=status.HTTP_200_OK)


class PlatformOrganizationListView(APIView):
    """List tenant organizations with sanitized operational counts for platform governance."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Platform Governance"],
        summary="List tenant organizations for platform governance",
        parameters=[
            OpenApiParameter(name="status", type=str, required=False),
            OpenApiParameter(name="search", type=str, required=False),
        ],
        responses={200: PlatformOrganizationSummarySerializer(many=True)},
    )
    def get(self, request: Request) -> Response:
        orgs = list_platform_organizations(
            actor=request.user,
            status_filter=request.query_params.get("status"),
            search=request.query_params.get("search"),
        )
        return Response(
            {"results": PlatformOrganizationSummarySerializer(orgs, many=True).data},
            status=status.HTTP_200_OK,
        )


class PlatformOrganizationSuspendView(APIView):
    """Suspend a tenant organization with mandatory reason."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Platform Governance"],
        summary="Suspend tenant organization",
        request=PlatformOrganizationActionSerializer,
        responses={200: PlatformOrganizationSummarySerializer()},
    )
    def post(self, request: Request, org_id: uuid.UUID) -> Response:
        serializer = PlatformOrganizationActionSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        org = update_platform_organization_status(
            actor=request.user,
            org_id=org_id,
            target_status=Organization.Status.SUSPENDED,
            reason=serializer.validated_data["reason"],
            correlation_id=_get_correlation_id(request),
        )
        refreshed = next(
            (o for o in list_platform_organizations(actor=request.user) if o.id == org.id),
            org,
        )
        return Response(
            {"organization": PlatformOrganizationSummarySerializer(refreshed).data},
            status=status.HTTP_200_OK,
        )


class PlatformOrganizationReactivateView(APIView):
    """Reactivate a suspended tenant organization with mandatory reason."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Platform Governance"],
        summary="Reactivate suspended tenant organization",
        request=PlatformOrganizationActionSerializer,
        responses={200: PlatformOrganizationSummarySerializer()},
    )
    def post(self, request: Request, org_id: uuid.UUID) -> Response:
        serializer = PlatformOrganizationActionSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        org = update_platform_organization_status(
            actor=request.user,
            org_id=org_id,
            target_status=Organization.Status.ACTIVE,
            reason=serializer.validated_data["reason"],
            correlation_id=_get_correlation_id(request),
        )
        refreshed = next(
            (o for o in list_platform_organizations(actor=request.user) if o.id == org.id),
            org,
        )
        return Response(
            {"organization": PlatformOrganizationSummarySerializer(refreshed).data},
            status=status.HTTP_200_OK,
        )


class PlatformExpertListView(APIView):
    """List external expert profiles for platform verification and moderation."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Platform Governance"],
        summary="List external expert profiles",
        parameters=[
            OpenApiParameter(name="search", type=str, required=False),
            OpenApiParameter(name="permitted", type=str, required=False),
        ],
        responses={200: PlatformExpertSerializer(many=True)},
    )
    def get(self, request: Request) -> Response:
        raw_permitted = request.query_params.get("permitted")
        permitted_only: bool | None = None
        if raw_permitted is not None and raw_permitted.strip():
            lowered = raw_permitted.strip().lower()
            if lowered in {"true", "1", "yes"}:
                permitted_only = True
            elif lowered in {"false", "0", "no"}:
                permitted_only = False
            else:
                raise ValidationError({"permitted": ["Query parameter 'permitted' must be boolean."]})

        experts = list_platform_experts(
            actor=request.user,
            search=request.query_params.get("search"),
            permitted_only=permitted_only,
        )
        return Response(
            {"results": PlatformExpertSerializer(experts, many=True).data},
            status=status.HTTP_200_OK,
        )


class PlatformExpertVerifyView(APIView):
    """Approve/verify an external expert for marketplace & collaboration eligibility."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Platform Governance"],
        summary="Verify expert collaboration eligibility",
        request=PlatformExpertModerationSerializer,
        responses={200: PlatformExpertSerializer()},
    )
    def post(self, request: Request, expert_id: uuid.UUID) -> Response:
        serializer = PlatformExpertModerationSerializer(data=request.data or {})
        serializer.is_valid(raise_exception=True)
        expert = moderate_platform_expert(
            actor=request.user,
            expert_id=expert_id,
            is_collaboration_permitted=True,
            reason=serializer.validated_data.get("reason", ""),
            correlation_id=_get_correlation_id(request),
        )
        return Response(
            {"expert": PlatformExpertSerializer(expert).data},
            status=status.HTTP_200_OK,
        )


class PlatformExpertSuspendView(APIView):
    """Suspend an external expert's collaboration eligibility."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Platform Governance"],
        summary="Suspend expert collaboration eligibility",
        request=PlatformExpertModerationSerializer,
        responses={200: PlatformExpertSerializer()},
    )
    def post(self, request: Request, expert_id: uuid.UUID) -> Response:
        serializer = PlatformExpertModerationSerializer(data=request.data or {})
        serializer.is_valid(raise_exception=True)
        expert = moderate_platform_expert(
            actor=request.user,
            expert_id=expert_id,
            is_collaboration_permitted=False,
            reason=serializer.validated_data.get("reason", ""),
            correlation_id=_get_correlation_id(request),
        )
        return Response(
            {"expert": PlatformExpertSerializer(expert).data},
            status=status.HTTP_200_OK,
        )


class PlatformExpertVerifySkillsView(APIView):
    """Verify or unverify specific technical skills on an external ExpertProfile."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Platform Governance"],
        summary="Verify or unverify specific expert technical skills",
        request=PlatformExpertVerifySkillsSerializer,
        responses={200: PlatformExpertSerializer()},
    )
    def post(self, request: Request, expert_id: uuid.UUID) -> Response:
        serializer = PlatformExpertVerifySkillsSerializer(data=request.data or {})
        serializer.is_valid(raise_exception=True)
        expert = verify_platform_expert_skills(
            actor=request.user,
            expert_id=expert_id,
            correlation_id=_get_correlation_id(request),
            **serializer.validated_data,
        )
        return Response(
            {"expert": PlatformExpertSerializer(expert).data},
            status=status.HTTP_200_OK,
        )


class PlatformAuditLogListView(APIView):
    """List cross-tenant and platform-scoped authorization audit events."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Platform Governance"],
        summary="List platform-wide immutable audit events",
        parameters=[
            OpenApiParameter(name="organization_id", type=str, required=False),
            OpenApiParameter(name="outcome", type=str, required=False),
            OpenApiParameter(name="action", type=str, required=False),
            OpenApiParameter(name="search", type=str, required=False),
            OpenApiParameter(name="limit", type=int, required=False),
        ],
        responses={200: PlatformAuditLogSerializer(many=True)},
    )
    def get(self, request: Request) -> Response:
        raw_limit = request.query_params.get("limit")
        limit = 100
        if raw_limit:
            try:
                limit = int(raw_limit)
            except ValueError as exc:
                raise ValidationError({"limit": ["Query parameter 'limit' must be an integer."]}) from exc

        logs = list_platform_audit_logs(
            actor=request.user,
            organization_id=_parse_optional_uuid(
                request.query_params.get("organization_id"),
                "organization_id",
            ),
            outcome=request.query_params.get("outcome"),
            action=request.query_params.get("action"),
            search=request.query_params.get("search"),
            limit=limit,
        )
        return Response(
            {"results": PlatformAuditLogSerializer(logs, many=True).data},
            status=status.HTTP_200_OK,
        )


class PlatformSupportSessionListCreateView(APIView):
    """List consented support sessions or request a new session for a tenant organization."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Platform Governance"],
        summary="List consented support access sessions",
        responses={200: SupportAccessSessionSerializer(many=True)},
    )
    def get(self, request: Request) -> Response:
        sessions = list_platform_support_sessions(
            actor=request.user,
            organization_id=_parse_optional_uuid(
                request.query_params.get("organization_id"),
                "organization_id",
            ),
            status_filter=request.query_params.get("status"),
        )
        return Response(
            {"results": SupportAccessSessionSerializer(sessions, many=True).data},
            status=status.HTTP_200_OK,
        )

    @extend_schema(
        tags=["Platform Governance"],
        summary="Request a consented support access session",
        request=SupportAccessSessionCreateSerializer,
        responses={201: SupportAccessSessionSerializer()},
    )
    def post(self, request: Request) -> Response:
        serializer = SupportAccessSessionCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        validated = serializer.validated_data
        session = request_support_access_session(
            actor=request.user,
            organization_id=validated["organization_id"],
            reason=validated["reason"],
            scope_summary=validated.get("scope_summary", "read_only_operational_metadata"),
            duration_hours=validated.get("duration_hours", 4),
            correlation_id=_get_correlation_id(request),
        )
        return Response(
            {"support_session": SupportAccessSessionSerializer(session).data},
            status=status.HTTP_201_CREATED,
        )


class PlatformSupportSessionRevokeView(APIView):
    """Allow platform administrator to cancel or revoke a support access session."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Platform Governance"],
        summary="Revoke a platform support access session",
        request=None,
        responses={200: SupportAccessSessionSerializer()},
    )
    def post(self, request: Request, session_id: uuid.UUID) -> Response:
        session = revoke_platform_support_session(
            actor=request.user,
            session_id=session_id,
            correlation_id=_get_correlation_id(request),
        )
        return Response(
            {"support_session": SupportAccessSessionSerializer(session).data},
            status=status.HTTP_200_OK,
        )


class PlatformSupportSessionInspectView(APIView):
    """Read-only organization metadata inspection strictly gated on active consented support session."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Platform Governance"],
        summary="Inspect organization metadata via active support session",
    )
    def get(self, request: Request, session_id: uuid.UUID) -> Response:
        snapshot = inspect_org_via_support_session(
            actor=request.user,
            session_id=session_id,
            correlation_id=_get_correlation_id(request),
        )
        return Response(
            {
                "support_session": SupportAccessSessionSerializer(snapshot["session"]).data,
                "organization": snapshot["organization"],
                "counts": snapshot["counts"],
                "services": snapshot["services"],
                "active_alerts": snapshot["active_alerts"],
                "recent_incidents": snapshot["recent_incidents"],
            },
            status=status.HTTP_200_OK,
        )


class PlatformMarketplaceOpsListView(APIView):
    """List cross-tenant sanitized collaboration & marketplace operational records."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Platform Governance"],
        summary="List platform marketplace collaboration operations",
        parameters=[
            OpenApiParameter(name="status", type=str, required=False),
            OpenApiParameter(name="marketplace_only", type=str, required=False),
            OpenApiParameter(name="search", type=str, required=False),
        ],
        responses={200: PlatformMarketplaceOpsSerializer(many=True)},
    )
    def get(self, request: Request) -> Response:
        raw_mp = request.query_params.get("marketplace_only")
        marketplace_only: bool | None = None
        if raw_mp is not None and raw_mp.strip():
            lowered = raw_mp.strip().lower()
            if lowered in {"true", "1", "yes"}:
                marketplace_only = True
            elif lowered in {"false", "0", "no"}:
                marketplace_only = False
            else:
                raise ValidationError(
                    {"marketplace_only": ["Query parameter 'marketplace_only' must be boolean."]}
                )
        rows = list_platform_marketplace_ops(
            actor=request.user,
            status_filter=request.query_params.get("status"),
            marketplace_only=marketplace_only,
            search=request.query_params.get("search"),
        )
        return Response(
            {"results": PlatformMarketplaceOpsSerializer(rows, many=True).data},
            status=status.HTTP_200_OK,
        )


# ---------------------------------------------------------------------------
# Organization-Side Consent Views
# ---------------------------------------------------------------------------


class OrgSupportSessionListView(APIView):
    """List support access requests for the organization."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Organization Support Consent"],
        summary="List support access requests for organization",
        responses={200: SupportAccessSessionSerializer(many=True)},
    )
    def get(self, request: Request, slug: str) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        sessions = list_org_support_sessions(organization=org, actor=request.user)
        return Response(
            {"results": SupportAccessSessionSerializer(sessions, many=True).data},
            status=status.HTTP_200_OK,
        )


class OrgSupportSessionApproveView(APIView):
    """Approve a requested support access session inside {slug}."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Organization Support Consent"],
        summary="Approve support access request",
        request=SupportAccessSessionApproveSerializer,
        responses={200: SupportAccessSessionSerializer()},
    )
    def post(self, request: Request, slug: str, session_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        serializer = SupportAccessSessionApproveSerializer(data=request.data or {})
        serializer.is_valid(raise_exception=True)
        session = approve_org_support_session(
            organization=org,
            actor=request.user,
            session_id=session_id,
            duration_hours=serializer.validated_data.get("duration_hours"),
            correlation_id=_get_correlation_id(request),
        )
        return Response(
            {"support_session": SupportAccessSessionSerializer(session).data},
            status=status.HTTP_200_OK,
        )


class OrgSupportSessionDenyView(APIView):
    """Deny a requested support access session inside {slug}."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Organization Support Consent"],
        summary="Deny support access request",
        request=SupportAccessSessionDenySerializer,
        responses={200: SupportAccessSessionSerializer()},
    )
    def post(self, request: Request, slug: str, session_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        serializer = SupportAccessSessionDenySerializer(data=request.data or {})
        serializer.is_valid(raise_exception=True)
        session = deny_org_support_session(
            organization=org,
            actor=request.user,
            session_id=session_id,
            denial_reason=serializer.validated_data.get("denial_reason", ""),
            correlation_id=_get_correlation_id(request),
        )
        return Response(
            {"support_session": SupportAccessSessionSerializer(session).data},
            status=status.HTTP_200_OK,
        )


class OrgSupportSessionRevokeView(APIView):
    """Revoke an active or approved support access session inside {slug}."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Organization Support Consent"],
        summary="Revoke active support access session",
        request=None,
        responses={200: SupportAccessSessionSerializer()},
    )
    def post(self, request: Request, slug: str, session_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        session = revoke_org_support_session(
            organization=org,
            actor=request.user,
            session_id=session_id,
            correlation_id=_get_correlation_id(request),
        )
        return Response(
            {"support_session": SupportAccessSessionSerializer(session).data},
            status=status.HTTP_200_OK,
        )
