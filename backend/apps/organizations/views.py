"""Tenant-isolated API views under /api/v1/organizations/."""

from __future__ import annotations

import uuid

from drf_spectacular.utils import (
    OpenApiParameter,
    OpenApiResponse,
    extend_schema,
    inline_serializer,
)
from rest_framework import status
from rest_framework.exceptions import PermissionDenied
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.permissions import IsEligibleAccount, IsVerifiedAccount
from apps.organizations.models import (
    Department,
    Organization,
    OrganizationInvitation,
    OrganizationMembership,
    Team,
)
from apps.organizations.operations_overview import (
    get_unified_operations_overview,
    parse_operations_range,
)
from apps.organizations.serializers import (
    DepartmentCreateSerializer,
    DepartmentSerializer,
    OrganizationCreateSerializer,
    OrganizationInvitationAcceptSerializer,
    OrganizationInvitationCreateSerializer,
    OrganizationInvitationSerializer,
    OrganizationMembershipSummarySerializer,
    OrganizationOperationsOverviewSerializer,
    OrganizationSerializer,
    OrganizationUpdateSerializer,
    OrganizationUsageSummarySerializer,
    TeamCreateSerializer,
    TeamMembershipAddSerializer,
    TeamMembershipSerializer,
    TeamSerializer,
)
from apps.organizations.services import (
    accept_organization_invitation,
    add_team_member,
    create_department,
    create_organization,
    create_organization_invitation,
    create_team,
    revoke_organization_invitation,
    update_organization_profile,
)
from apps.organizations.tenancy import (
    resolve_organization_for_user,
    scope_queryset_to_organization,
)
from apps.organizations.usage import get_organization_usage_summary, parse_usage_window_days
from apps.rbac.engine import require_permission, resolve_organization_permission
from apps.rbac.models import AuthorizationAuditLog
from apps.rbac.services import record_authorization_audit


class OrganizationListCreateView(APIView):
    """List caller's active organizations or create a new organization."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Organizations"],
        summary="List organizations for authenticated user",
        responses={200: OrganizationSerializer(many=True)},
    )
    def get(self, request: Request) -> Response:
        memberships = (
            OrganizationMembership.objects.select_related("organization")
            .filter(user=request.user, status=OrganizationMembership.Status.ACTIVE)
            .order_by("organization__name", "-created_at")
        )
        results = [
            {
                "organization": OrganizationSerializer(m.organization).data,
                "membership": OrganizationMembershipSummarySerializer(m).data,
            }
            for m in memberships
        ]
        return Response({"results": results}, status=status.HTTP_200_OK)

    @extend_schema(
        tags=["Organizations"],
        summary="Create a new organization",
        request=OrganizationCreateSerializer,
        responses={
            201: inline_serializer(
                name="OrganizationCreateResponse",
                fields={
                    "organization": OrganizationSerializer(),
                    "membership": OrganizationMembershipSummarySerializer(),
                },
            ),
            400: OpenApiResponse(description="Validation error."),
            403: OpenApiResponse(description="Email verification required."),
        },
    )
    def post(self, request: Request) -> Response:
        serializer = OrganizationCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        org, membership = create_organization(
            user=request.user,
            **serializer.validated_data,
        )
        return Response(
            {
                "organization": OrganizationSerializer(org).data,
                "membership": OrganizationMembershipSummarySerializer(membership).data,
            },
            status=status.HTTP_201_CREATED,
        )


class OrganizationDetailView(APIView):
    """Retrieve or update an organization scoped strictly to active members/owners."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Organizations"],
        summary="Retrieve organization detail",
        responses={
            200: inline_serializer(
                name="OrganizationDetailResponse",
                fields={
                    "organization": OrganizationSerializer(),
                    "membership": OrganizationMembershipSummarySerializer(),
                },
            ),
            404: OpenApiResponse(description="Not found or not an active member."),
        },
    )
    def get(self, request: Request, slug: str) -> Response:
        org, membership = resolve_organization_for_user(user=request.user, slug=slug)
        return Response(
            {
                "organization": OrganizationSerializer(org).data,
                "membership": OrganizationMembershipSummarySerializer(membership).data,
            },
            status=status.HTTP_200_OK,
        )

    @extend_schema(
        tags=["Organizations"],
        summary="Update organization profile",
        request=OrganizationUpdateSerializer,
        responses={
            200: OrganizationSerializer(),
            403: OpenApiResponse(description="Permission required or organization not operational."),
            404: OpenApiResponse(description="Not found or not an active member."),
        },
    )
    def patch(self, request: Request, slug: str) -> Response:
        org, membership = resolve_organization_permission(
            user=request.user,
            slug=slug,
            permission_code="organization.update",
            require_operational=True,
        )
        serializer = OrganizationUpdateSerializer(data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        target_status = serializer.validated_data.get("status")
        correlation_id = (
            request.headers.get("X-Correlation-ID")
            or request.headers.get("X-Request-ID")
            or ""
        ).strip()[:128]
        if target_status == Organization.Status.CLOSED and org.status != Organization.Status.CLOSED:
            try:
                require_permission(request.user, "organization.close", org)
            except PermissionDenied:
                record_authorization_audit(
                    organization=org,
                    actor=request.user,
                    action="organization.close_denied",
                    target_type="organization",
                    target_id=org.id,
                    outcome=AuthorizationAuditLog.Outcome.DENIED,
                    correlation_id=correlation_id,
                    metadata={"reason_code": "privilege_escalation_denied"},
                )
                raise
        if (
            target_status == Organization.Status.SUSPENDED
            and org.status != Organization.Status.SUSPENDED
            and not membership.is_owner
        ):
            record_authorization_audit(
                organization=org,
                actor=request.user,
                action="organization.suspend_denied",
                target_type="organization",
                target_id=org.id,
                outcome=AuthorizationAuditLog.Outcome.DENIED,
                correlation_id=correlation_id,
                metadata={"reason_code": "organization_owner_required"},
            )
            raise PermissionDenied(
                detail="Only the organization owner can suspend the organization.",
                code="organization_owner_required",
            )
        updated = update_organization_profile(
            organization=org,
            data=serializer.validated_data,
        )
        return Response({"organization": OrganizationSerializer(updated).data}, status=status.HTTP_200_OK)


class OrganizationMemberListView(APIView):
    """List memberships strictly within the resolved organization."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Organizations"],
        summary="List organization memberships",
        responses={200: OrganizationMembershipSummarySerializer(many=True)},
    )
    def get(self, request: Request, slug: str) -> Response:
        org, _ = resolve_organization_permission(
            user=request.user,
            slug=slug,
            permission_code="organization.members.view",
        )
        memberships = scope_queryset_to_organization(
            OrganizationMembership.objects.select_related("user"),
            org,
        ).order_by("-is_owner", "created_at")
        return Response(
            {"results": OrganizationMembershipSummarySerializer(memberships, many=True).data},
            status=status.HTTP_200_OK,
        )


class OrganizationInvitationListCreateView(APIView):
    """List or create organization invitations using centralized RBAC permissions."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Organizations"],
        summary="List organization invitations",
        responses={200: OrganizationInvitationSerializer(many=True)},
    )
    def get(self, request: Request, slug: str) -> Response:
        org, _ = resolve_organization_permission(
            user=request.user,
            slug=slug,
            permission_code="organization.members.invite",
        )
        invitations = scope_queryset_to_organization(
            OrganizationInvitation.objects.select_related("invited_by__user"),
            org,
        ).order_by("-created_at")
        return Response(
            {"results": OrganizationInvitationSerializer(invitations, many=True).data},
            status=status.HTTP_200_OK,
        )

    @extend_schema(
        tags=["Organizations"],
        summary="Send an organization invitation",
        request=OrganizationInvitationCreateSerializer,
        responses={201: OrganizationInvitationSerializer()},
    )
    def post(self, request: Request, slug: str) -> Response:
        org, membership = resolve_organization_permission(
            user=request.user,
            slug=slug,
            permission_code="organization.members.invite",
            require_operational=True,
        )
        serializer = OrganizationInvitationCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        invitation = create_organization_invitation(
            organization=org,
            invited_by_membership=membership,
            invited_email=serializer.validated_data["invited_email"],
        )
        return Response(
            {"invitation": OrganizationInvitationSerializer(invitation).data},
            status=status.HTTP_201_CREATED,
        )


class OrganizationInvitationAcceptView(APIView):
    """Accept a single-use organization invitation token as an email-verified user."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Organizations"],
        summary="Accept an organization invitation",
        request=OrganizationInvitationAcceptSerializer,
        responses={
            200: inline_serializer(
                name="OrganizationInvitationAcceptResponse",
                fields={
                    "organization": OrganizationSerializer(),
                    "membership": OrganizationMembershipSummarySerializer(),
                    "invitation": OrganizationInvitationSerializer(),
                },
            ),
            400: OpenApiResponse(description="Invalid or expired token."),
            403: OpenApiResponse(description="Email mismatch or unverified account."),
        },
    )
    def post(self, request: Request) -> Response:
        serializer = OrganizationInvitationAcceptSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        invitation, membership = accept_organization_invitation(
            user=request.user,
            raw_token=serializer.validated_data["token"],
        )
        return Response(
            {
                "organization": OrganizationSerializer(invitation.organization).data,
                "membership": OrganizationMembershipSummarySerializer(membership).data,
                "invitation": OrganizationInvitationSerializer(invitation).data,
            },
            status=status.HTTP_200_OK,
        )


class OrganizationInvitationRevokeView(APIView):
    """Revoke a pending organization invitation."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Organizations"],
        summary="Revoke a pending organization invitation",
        request=None,
        responses={200: OrganizationInvitationSerializer()},
    )
    def post(
        self,
        request: Request,
        slug: str,
        invitation_id: uuid.UUID,
    ) -> Response:
        org, _ = resolve_organization_permission(
            user=request.user,
            slug=slug,
            permission_code="organization.members.invite",
            require_operational=True,
        )
        invitation = revoke_organization_invitation(
            organization=org,
            invitation_id=invitation_id,
        )
        return Response(
            {"invitation": OrganizationInvitationSerializer(invitation).data},
            status=status.HTTP_200_OK,
        )


class DepartmentListCreateView(APIView):
    """List or create departments within the resolved organization."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Organizations"],
        summary="List organization departments",
        responses={200: DepartmentSerializer(many=True)},
    )
    def get(self, request: Request, slug: str) -> Response:
        org, _ = resolve_organization_permission(
            user=request.user,
            slug=slug,
            permission_code="organization.departments.view",
        )
        departments = scope_queryset_to_organization(Department.objects.all(), org).order_by("name")
        return Response(
            {"results": DepartmentSerializer(departments, many=True).data},
            status=status.HTTP_200_OK,
        )

    @extend_schema(
        tags=["Organizations"],
        summary="Create organization department",
        request=DepartmentCreateSerializer,
        responses={201: DepartmentSerializer()},
    )
    def post(self, request: Request, slug: str) -> Response:
        org, _ = resolve_organization_permission(
            user=request.user,
            slug=slug,
            permission_code="organization.departments.manage",
            require_operational=True,
        )
        serializer = DepartmentCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        dept = create_department(organization=org, **serializer.validated_data)
        return Response(
            {"department": DepartmentSerializer(dept).data},
            status=status.HTTP_201_CREATED,
        )


class TeamListCreateView(APIView):
    """List or create teams within the resolved organization."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Organizations"],
        summary="List organization teams",
        responses={200: TeamSerializer(many=True)},
    )
    def get(self, request: Request, slug: str) -> Response:
        org, _ = resolve_organization_permission(
            user=request.user,
            slug=slug,
            permission_code="organization.teams.view",
        )
        teams = scope_queryset_to_organization(
            Team.objects.select_related("department"),
            org,
        ).order_by("name")
        return Response(
            {"results": TeamSerializer(teams, many=True).data},
            status=status.HTTP_200_OK,
        )

    @extend_schema(
        tags=["Organizations"],
        summary="Create organization team",
        request=TeamCreateSerializer,
        responses={201: TeamSerializer()},
    )
    def post(self, request: Request, slug: str) -> Response:
        org, _ = resolve_organization_permission(
            user=request.user,
            slug=slug,
            permission_code="organization.teams.manage",
            require_operational=True,
        )
        serializer = TeamCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        team = create_team(organization=org, **serializer.validated_data)
        return Response(
            {"team": TeamSerializer(team).data},
            status=status.HTTP_201_CREATED,
        )


class TeamMemberAddView(APIView):
    """Assign an active organization member to a team within the same organization."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Organizations"],
        summary="Add an organization member to a team",
        request=TeamMembershipAddSerializer,
        responses={201: TeamMembershipSerializer()},
    )
    def post(
        self,
        request: Request,
        slug: str,
        team_id: uuid.UUID,
    ) -> Response:
        org, _ = resolve_organization_permission(
            user=request.user,
            slug=slug,
            permission_code="organization.teams.manage",
            require_operational=True,
        )
        serializer = TeamMembershipAddSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        team_membership = add_team_member(
            organization=org,
            team_id=team_id,
            membership_id=serializer.validated_data["membership_id"],
        )
        return Response(
            {"team_membership": TeamMembershipSerializer(team_membership).data},
            status=status.HTTP_201_CREATED,
        )


class OrganizationUsageView(APIView):
    """Retrieve live tenant-scoped resource, telemetry, and governance usage metrics."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Organizations"],
        summary="Retrieve live organization usage and governance summary",
        parameters=[
            OpenApiParameter(
                name="window_days",
                type=int,
                required=False,
                description="Rolling usage lookback window in days (7, 30, or 90; default 30).",
            ),
        ],
        responses={
            200: inline_serializer(
                name="OrganizationUsageResponse",
                fields={"usage": OrganizationUsageSummarySerializer()},
            ),
            400: OpenApiResponse(description="Invalid window_days parameter."),
            403: OpenApiResponse(description="Permission 'organization.view' required."),
            404: OpenApiResponse(description="Not found or not an active member."),
        },
    )
    def get(self, request: Request, slug: str) -> Response:
        org, _ = resolve_organization_permission(
            user=request.user,
            slug=slug,
            permission_code="organization.view",
        )
        window_days = parse_usage_window_days(request.query_params.get("window_days"))
        usage = get_organization_usage_summary(
            organization=org,
            actor=request.user,
            window_days=window_days,
        )
        return Response({"usage": usage}, status=status.HTTP_200_OK)


class OrganizationOperationsOverviewView(APIView):
    """Retrieve live tenant- and RBAC-scoped Unified Operations Overview."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Organizations"],
        summary="Retrieve unified operations dashboard overview",
        parameters=[
            OpenApiParameter(
                name="range",
                type=str,
                required=False,
                description="Time-range window for telemetry and event metrics (1h, 24h, 7d, 30d; default 24h).",
            ),
        ],
        responses={
            200: inline_serializer(
                name="OrganizationOperationsOverviewResponse",
                fields={"overview": OrganizationOperationsOverviewSerializer()},
            ),
            400: OpenApiResponse(description="Invalid range parameter."),
            403: OpenApiResponse(description="Permission 'organization.view' required."),
            404: OpenApiResponse(description="Not found or not an active member."),
        },
    )
    def get(self, request: Request, slug: str) -> Response:
        org, _ = resolve_organization_permission(
            user=request.user,
            slug=slug,
            permission_code="organization.view",
        )
        range_key = parse_operations_range(request.query_params.get("range"))
        overview = get_unified_operations_overview(
            organization=org,
            actor=request.user,
            range_key=range_key,
        )
        return Response({"overview": overview}, status=status.HTTP_200_OK)

