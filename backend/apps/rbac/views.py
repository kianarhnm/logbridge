"""Organization-scoped RBAC API views under /api/v1/organizations/{slug}/."""

from __future__ import annotations

import csv
import io
import json
import uuid
from datetime import UTC, datetime, time

from django.db.models import Prefetch, Q, QuerySet
from django.http import Http404, HttpResponse
from django.utils import timezone
from django.utils.dateparse import parse_date, parse_datetime
from drf_spectacular.utils import (
    OpenApiParameter,
    OpenApiResponse,
    extend_schema,
    inline_serializer,
)
from rest_framework import status
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.permissions import IsEligibleAccount, IsVerifiedAccount
from apps.core.pagination import StandardResultsSetPagination
from apps.organizations.models import Organization, OrganizationMembership
from apps.organizations.serializers import OrganizationMembershipSummarySerializer
from apps.organizations.tenancy import resolve_organization_for_user
from apps.rbac.catalog import ScopeType
from apps.rbac.engine import (
    get_effective_permissions,
    get_user_organization_roles,
    require_permission,
    resolve_organization_permission,
)
from apps.rbac.models import (
    AuthorizationAuditLog,
    EnvironmentAccessGrant,
    MembershipRole,
    Permission,
    ResourceMembershipRole,
    Role,
    RolePermission,
    ServiceAccessGrant,
)
from apps.rbac.resource_grant_services import (
    assign_role_to_environment_grant,
    assign_role_to_service_grant,
    get_environment_access_grant,
    get_service_access_grant,
    grant_environment_access,
    grant_service_access,
    list_environment_access_grants,
    list_service_access_grants,
    remove_role_from_environment_grant,
    remove_role_from_service_grant,
    revoke_environment_access,
    revoke_service_access,
)
from apps.rbac.serializers import (
    AuthorizationAuditLogSerializer,
    EffectivePermissionsResponseSerializer,
    EnvironmentAccessGrantCreateSerializer,
    EnvironmentAccessGrantSerializer,
    MembershipRoleAssignSerializer,
    MembershipRoleSerializer,
    OwnershipTransferSerializer,
    PermissionSerializer,
    ResourceMembershipRoleSerializer,
    ResourceRoleAssignSerializer,
    RoleCreateSerializer,
    RoleSerializer,
    RoleUpdateSerializer,
    ServiceAccessGrantCreateSerializer,
    ServiceAccessGrantSerializer,
)
from apps.rbac.services import (
    assign_role_to_membership,
    create_custom_role,
    delete_custom_role,
    record_authorization_audit,
    revoke_role_from_membership,
    transfer_organization_ownership,
    update_custom_role,
    update_membership_lifecycle_status,
)


def _get_correlation_id(request: Request) -> str:
    return (
        request.headers.get("X-Correlation-ID")
        or request.headers.get("X-Request-ID")
        or ""
    ).strip()[:128]


def _role_queryset_with_permissions():
    return Role.objects.prefetch_related(
        Prefetch(
            "role_permissions",
            queryset=RolePermission.objects.select_related("permission"),
        )
    )


class RoleListCreateView(APIView):
    """List organization roles or create a custom role within the resolved tenant."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["RBAC"],
        summary="List organization roles",
        responses={200: RoleSerializer(many=True)},
    )
    def get(self, request: Request, slug: str) -> Response:
        org, _ = resolve_organization_permission(
            user=request.user,
            slug=slug,
            permission_code="organization.roles.view",
        )
        roles = (
            _role_queryset_with_permissions()
            .filter(organization=org)
            .exclude(scope_type=ScopeType.PLATFORM)
            .order_by("-is_system", "name")
        )
        return Response(
            {"results": RoleSerializer(roles, many=True).data},
            status=status.HTTP_200_OK,
        )

    @extend_schema(
        tags=["RBAC"],
        summary="Create custom organization role",
        request=RoleCreateSerializer,
        responses={
            201: RoleSerializer(),
            400: OpenApiResponse(description="Validation error."),
            403: OpenApiResponse(description="Permission denied or privilege escalation blocked."),
            404: OpenApiResponse(description="Organization not found."),
        },
    )
    def post(self, request: Request, slug: str) -> Response:
        org, membership = resolve_organization_permission(
            user=request.user,
            slug=slug,
            permission_code="organization.roles.create",
            require_operational=True,
        )
        serializer = RoleCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        role = create_custom_role(
            organization=org,
            actor=request.user,
            actor_membership=membership,
            correlation_id=_get_correlation_id(request),
            **serializer.validated_data,
        )
        role = _role_queryset_with_permissions().get(pk=role.pk)
        return Response(
            {"role": RoleSerializer(role).data},
            status=status.HTTP_201_CREATED,
        )


class RoleDetailView(APIView):
    """Inspect, update, or delete an organization-bound Role."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["RBAC"],
        summary="Retrieve organization role detail",
        responses={200: RoleSerializer()},
    )
    def get(self, request: Request, slug: str, role_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_permission(
            user=request.user,
            slug=slug,
            permission_code="organization.roles.view",
        )
        role = (
            _role_queryset_with_permissions()
            .filter(organization=org, pk=role_id)
            .exclude(scope_type=ScopeType.PLATFORM)
            .first()
        )
        if role is None:
            raise Http404("Role not found.")
        return Response({"role": RoleSerializer(role).data}, status=status.HTTP_200_OK)

    @extend_schema(
        tags=["RBAC"],
        summary="Update custom organization role",
        request=RoleUpdateSerializer,
        responses={200: RoleSerializer()},
    )
    def patch(self, request: Request, slug: str, role_id: uuid.UUID) -> Response:
        org, membership = resolve_organization_permission(
            user=request.user,
            slug=slug,
            permission_code="organization.roles.update",
            require_operational=True,
        )
        serializer = RoleUpdateSerializer(data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        role = update_custom_role(
            organization=org,
            actor=request.user,
            actor_membership=membership,
            role_id=role_id,
            data=serializer.validated_data,
            correlation_id=_get_correlation_id(request),
        )
        role = _role_queryset_with_permissions().get(pk=role.pk)
        return Response({"role": RoleSerializer(role).data}, status=status.HTTP_200_OK)

    @extend_schema(
        tags=["RBAC"],
        summary="Delete unused custom organization role",
        responses={204: OpenApiResponse(description="Role deleted.")},
    )
    def delete(self, request: Request, slug: str, role_id: uuid.UUID) -> Response:
        org, membership = resolve_organization_permission(
            user=request.user,
            slug=slug,
            permission_code="organization.roles.delete",
            require_operational=True,
        )
        delete_custom_role(
            organization=org,
            actor=request.user,
            actor_membership=membership,
            role_id=role_id,
            correlation_id=_get_correlation_id(request),
        )
        return Response(status=status.HTTP_204_NO_CONTENT)


class PermissionCatalogListView(APIView):
    """List active non-platform permissions from the central LogBridge catalog."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["RBAC"],
        summary="List assignable permission catalog entries",
        responses={200: PermissionSerializer(many=True)},
    )
    def get(self, request: Request, slug: str) -> Response:
        resolve_organization_permission(
            user=request.user,
            slug=slug,
            permission_code="organization.roles.view",
        )
        permissions = (
            Permission.objects.filter(is_active=True, is_implemented=True)
            .exclude(scope_type=ScopeType.PLATFORM)
            .order_by("category", "code")
        )
        return Response(
            {"results": PermissionSerializer(permissions, many=True).data},
            status=status.HTTP_200_OK,
        )


class MembershipRoleListCreateView(APIView):
    """List or assign organization-scoped roles for an active membership."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["RBAC"],
        summary="List roles assigned to an organization membership",
        responses={200: MembershipRoleSerializer(many=True)},
    )
    def get(self, request: Request, slug: str, membership_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_permission(
            user=request.user,
            slug=slug,
            permission_code="organization.roles.view",
        )
        target_membership = OrganizationMembership.objects.filter(
            organization=org,
            pk=membership_id,
        ).first()
        if target_membership is None:
            raise Http404("Organization membership not found.")

        assignments = (
            MembershipRole.objects.select_related("role")
            .filter(organization_membership=target_membership)
            .order_by("created_at")
        )
        return Response(
            {
                "membership_id": str(target_membership.id),
                "results": MembershipRoleSerializer(assignments, many=True).data,
            },
            status=status.HTTP_200_OK,
        )

    @extend_schema(
        tags=["RBAC"],
        summary="Assign role to organization membership",
        request=MembershipRoleAssignSerializer,
        responses={201: MembershipRoleSerializer()},
    )
    def post(self, request: Request, slug: str, membership_id: uuid.UUID) -> Response:
        org, membership = resolve_organization_permission(
            user=request.user,
            slug=slug,
            permission_code="organization.roles.assign",
            require_operational=True,
        )
        serializer = MembershipRoleAssignSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        assignment = assign_role_to_membership(
            organization=org,
            actor=request.user,
            actor_membership=membership,
            membership_id=membership_id,
            role_id=serializer.validated_data["role_id"],
            correlation_id=_get_correlation_id(request),
        )
        assignment = MembershipRole.objects.select_related("role").get(pk=assignment.pk)
        return Response(
            {"membership_role": MembershipRoleSerializer(assignment).data},
            status=status.HTTP_201_CREATED,
        )


class MembershipRoleDeleteView(APIView):
    """Revoke an assigned role from an organization membership."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["RBAC"],
        summary="Revoke role from organization membership",
        responses={204: OpenApiResponse(description="Role assignment revoked.")},
    )
    def delete(
        self,
        request: Request,
        slug: str,
        membership_id: uuid.UUID,
        role_id: uuid.UUID,
    ) -> Response:
        org, membership = resolve_organization_permission(
            user=request.user,
            slug=slug,
            permission_code="organization.roles.assign",
            require_operational=True,
        )
        revoke_role_from_membership(
            organization=org,
            actor=request.user,
            actor_membership=membership,
            membership_id=membership_id,
            role_id=role_id,
            correlation_id=_get_correlation_id(request),
        )
        return Response(status=status.HTTP_204_NO_CONTENT)


class MembershipEffectivePermissionsView(APIView):
    """Return assigned roles and effective permission codes for a membership."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["RBAC"],
        summary="Inspect membership roles and effective permissions",
        responses={200: EffectivePermissionsResponseSerializer()},
    )
    def get(self, request: Request, slug: str, membership_id: uuid.UUID) -> Response:
        org, caller_membership = resolve_organization_for_user(
            user=request.user,
            slug=slug,
        )
        target_membership = (
            OrganizationMembership.objects.select_related("user")
            .filter(organization=org, pk=membership_id)
            .first()
        )
        if target_membership is None:
            raise Http404("Organization membership not found.")

        if target_membership.id != caller_membership.id:
            require_permission(request.user, "organization.roles.view", org)

        roles = get_user_organization_roles(
            user=target_membership.user,
            organization=org,
        ).prefetch_related(
            Prefetch(
                "role_permissions",
                queryset=RolePermission.objects.select_related("permission"),
            )
        )
        effective = get_effective_permissions(target_membership.user, org)
        return Response(
            {
                "membership": OrganizationMembershipSummarySerializer(target_membership).data,
                "is_owner": target_membership.is_owner,
                "roles": RoleSerializer(roles, many=True).data,
                "effective_permissions": effective,
            },
            status=status.HTTP_200_OK,
        )


class MembershipSuspendView(APIView):
    """Suspend an active non-owner organization membership."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["RBAC"],
        summary="Suspend non-owner organization membership",
        request=None,
        responses={200: OrganizationMembershipSummarySerializer()},
    )
    def post(self, request: Request, slug: str, membership_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_permission(
            user=request.user,
            slug=slug,
            permission_code="organization.members.suspend",
            require_operational=True,
        )
        updated = update_membership_lifecycle_status(
            organization=org,
            actor=request.user,
            target_membership_id=membership_id,
            new_status=OrganizationMembership.Status.SUSPENDED,
            correlation_id=_get_correlation_id(request),
        )
        return Response(
            {"membership": OrganizationMembershipSummarySerializer(updated).data},
            status=status.HTTP_200_OK,
        )


class MembershipRemoveView(APIView):
    """Remove a non-owner organization membership from active tenant access."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["RBAC"],
        summary="Remove non-owner organization membership",
        request=None,
        responses={200: OrganizationMembershipSummarySerializer()},
    )
    def post(self, request: Request, slug: str, membership_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_permission(
            user=request.user,
            slug=slug,
            permission_code="organization.members.remove",
            require_operational=True,
        )
        updated = update_membership_lifecycle_status(
            organization=org,
            actor=request.user,
            target_membership_id=membership_id,
            new_status=OrganizationMembership.Status.REMOVED,
            correlation_id=_get_correlation_id(request),
        )
        return Response(
            {"membership": OrganizationMembershipSummarySerializer(updated).data},
            status=status.HTTP_200_OK,
        )


class OwnershipTransferView(APIView):
    """Atomically transfer organization ownership from current owner to another active member."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["RBAC"],
        summary="Transfer organization ownership",
        request=OwnershipTransferSerializer,
        responses={
            200: inline_serializer(
                name="OwnershipTransferResponse",
                fields={
                    "previous_owner": OrganizationMembershipSummarySerializer(),
                    "new_owner": OrganizationMembershipSummarySerializer(),
                },
            ),
            400: OpenApiResponse(description="Invalid target membership."),
            403: OpenApiResponse(description="Current owner required."),
            404: OpenApiResponse(description="Organization not found."),
        },
    )
    def post(self, request: Request, slug: str) -> Response:
        org, _ = resolve_organization_for_user(
            user=request.user,
            slug=slug,
        )
        serializer = OwnershipTransferSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        previous_owner, new_owner = transfer_organization_ownership(
            organization=org,
            actor=request.user,
            target_membership_id=serializer.validated_data["target_membership_id"],
            correlation_id=_get_correlation_id(request),
        )
        return Response(
            {
                "previous_owner": OrganizationMembershipSummarySerializer(previous_owner).data,
                "new_owner": OrganizationMembershipSummarySerializer(new_owner).data,
            },
            status=status.HTTP_200_OK,
        )


class AuthorizationMeView(APIView):
    """Return ONLY the authenticated caller's roles and effective permissions in {slug}."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["RBAC"],
        summary="Get caller authorization context in organization",
        responses={200: EffectivePermissionsResponseSerializer()},
    )
    def get(self, request: Request, slug: str) -> Response:
        org, membership = resolve_organization_for_user(user=request.user, slug=slug)
        roles = get_user_organization_roles(
            user=request.user,
            organization=org,
        ).prefetch_related(
            Prefetch(
                "role_permissions",
                queryset=RolePermission.objects.select_related("permission"),
            )
        )
        effective = get_effective_permissions(request.user, org)
        return Response(
            {
                "organization": {
                    "id": str(org.id),
                    "slug": org.slug,
                    "name": org.name,
                    "status": org.status,
                },
                "membership": OrganizationMembershipSummarySerializer(membership).data,
                "is_owner": membership.is_owner,
                "roles": RoleSerializer(roles, many=True).data,
                "effective_permissions": effective,
            },
            status=status.HTTP_200_OK,
        )


_AUDIT_ALLOWED_ORDERINGS: dict[str, str] = {
    "-created_at": "-created_at",
    "created_at": "created_at",
    "action": "action",
    "-action": "-action",
    "outcome": "outcome",
    "-outcome": "-outcome",
}

MAX_AUDIT_EXPORT_ROWS = 1000


def _csv_safe(value: object) -> str:
    """Prevent spreadsheet formula injection while preserving plain text and scalars."""
    if value is None:
        return ""
    text = str(value)
    stripped = text.lstrip(" \t\r\n")
    if stripped.startswith(("=", "+", "-", "@")):
        return f"'{text}"
    return text


def _parse_audit_datetime_param(
    raw_value: str | None,
    *,
    field_name: str,
    end_of_day: bool = False,
) -> datetime | None:
    cleaned = (raw_value or "").strip()
    if not cleaned:
        return None
    try:
        parsed_d = parse_date(cleaned)
        if parsed_d is not None:
            return datetime.combine(parsed_d, time.max if end_of_day else time.min, tzinfo=UTC)
        parsed_dt = parse_datetime(cleaned)
    except ValueError:
        parsed_dt = None
    if parsed_dt is not None:
        if timezone.is_naive(parsed_dt):
            return timezone.make_aware(parsed_dt, UTC)
        return parsed_dt.astimezone(UTC)
    raise ValidationError(
        {field_name: [f"Invalid ISO-8601 date or datetime for '{field_name}'."]}
    )


def _build_filtered_audit_log_queryset(
    request: Request,
    org: Organization,
) -> tuple[QuerySet[AuthorizationAuditLog], dict[str, str]]:
    qs = AuthorizationAuditLog.objects.select_related("actor").filter(organization=org)
    applied_filters: dict[str, str] = {}

    outcome_filter = (request.query_params.get("outcome") or "").strip().lower()
    if outcome_filter:
        if outcome_filter not in AuthorizationAuditLog.Outcome.values:
            raise ValidationError(
                {"outcome": ["Unsupported audit outcome. Must be 'success' or 'denied'."]}
            )
        qs = qs.filter(outcome=outcome_filter)
        applied_filters["outcome"] = outcome_filter

    action_filter = (request.query_params.get("action") or "").strip()
    if action_filter:
        qs = qs.filter(action__icontains=action_filter[:64])
        applied_filters["action"] = action_filter[:64]

    actor_filter = (request.query_params.get("actor") or "").strip()
    if actor_filter:
        try:
            actor_uuid = uuid.UUID(actor_filter)
            qs = qs.filter(actor_id=actor_uuid)
            applied_filters["actor"] = str(actor_uuid)
        except ValueError:
            qs = qs.filter(actor__email__icontains=actor_filter[:128])
            applied_filters["actor"] = actor_filter[:128]

    target_type_filter = (request.query_params.get("target_type") or "").strip()
    if target_type_filter:
        qs = qs.filter(target_type__iexact=target_type_filter[:64])
        applied_filters["target_type"] = target_type_filter[:64]

    target_id_filter = (request.query_params.get("target_id") or "").strip()
    if target_id_filter:
        qs = qs.filter(target_id__icontains=target_id_filter[:64])
        applied_filters["target_id"] = target_id_filter[:64]

    start_dt = _parse_audit_datetime_param(
        request.query_params.get("start_date"),
        field_name="start_date",
        end_of_day=False,
    )
    end_dt = _parse_audit_datetime_param(
        request.query_params.get("end_date"),
        field_name="end_date",
        end_of_day=True,
    )
    if start_dt is not None and end_dt is not None and start_dt > end_dt:
        raise ValidationError(
            {"end_date": ["end_date must be greater than or equal to start_date."]}
        )
    if start_dt is not None:
        qs = qs.filter(created_at__gte=start_dt)
        applied_filters["start_date"] = start_dt.isoformat()
    if end_dt is not None:
        qs = qs.filter(created_at__lte=end_dt)
        applied_filters["end_date"] = end_dt.isoformat()

    search_filter = (request.query_params.get("search") or "").strip()[:128]
    if search_filter:
        qs = qs.filter(
            Q(action__icontains=search_filter)
            | Q(target_type__icontains=search_filter)
            | Q(target_id__icontains=search_filter)
            | Q(correlation_id__icontains=search_filter)
            | Q(actor__email__icontains=search_filter)
        )
        applied_filters["search"] = search_filter

    raw_ordering = (request.query_params.get("ordering") or "-created_at").strip()
    order_field = _AUDIT_ALLOWED_ORDERINGS.get(raw_ordering)
    if order_field is None:
        raise ValidationError(
            {
                "ordering": [
                    "Unsupported ordering. Allowed values: -created_at, created_at, action, -action, outcome, -outcome."
                ]
            }
        )
    applied_filters["ordering"] = raw_ordering
    return qs.order_by(order_field, "-id"), applied_filters


_AUDIT_LOG_QUERY_PARAMETERS = [
    OpenApiParameter(
        name="outcome",
        type=str,
        required=False,
        description="Optional audit outcome filter ('success' or 'denied').",
    ),
    OpenApiParameter(
        name="action",
        type=str,
        required=False,
        description="Optional case-insensitive action prefix/substring filter.",
    ),
    OpenApiParameter(
        name="actor",
        type=str,
        required=False,
        description="Optional actor UUID or case-insensitive actor email substring filter.",
    ),
    OpenApiParameter(
        name="target_type",
        type=str,
        required=False,
        description="Optional case-insensitive target_type filter.",
    ),
    OpenApiParameter(
        name="target_id",
        type=str,
        required=False,
        description="Optional case-insensitive target_id substring filter.",
    ),
    OpenApiParameter(
        name="start_date",
        type=str,
        required=False,
        description="Optional inclusive ISO-8601 date or datetime lower bound.",
    ),
    OpenApiParameter(
        name="end_date",
        type=str,
        required=False,
        description="Optional inclusive ISO-8601 date or datetime upper bound.",
    ),
    OpenApiParameter(
        name="search",
        type=str,
        required=False,
        description="Search across action, target_type, target_id, correlation_id, and actor email.",
    ),
    OpenApiParameter(
        name="ordering",
        type=str,
        required=False,
        description="Allowlisted sort field: -created_at, created_at, action, -action, outcome, -outcome.",
    ),
]


class AuthorizationAuditLogListView(APIView):
    """List authorization audit events strictly for the resolved organization."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["RBAC"],
        summary="List organization authorization audit logs",
        parameters=[
            *_AUDIT_LOG_QUERY_PARAMETERS,
            OpenApiParameter(
                name="page",
                type=int,
                required=False,
                description="1-based page number.",
            ),
            OpenApiParameter(
                name="page_size",
                type=int,
                required=False,
                description="Page size (default 25, max 100).",
            ),
        ],
        responses={200: AuthorizationAuditLogSerializer(many=True)},
    )
    def get(self, request: Request, slug: str) -> Response:
        org, _ = resolve_organization_permission(
            user=request.user,
            slug=slug,
            permission_code="audit.view",
        )
        qs, _ = _build_filtered_audit_log_queryset(request, org)

        paginator = StandardResultsSetPagination()
        page = paginator.paginate_queryset(qs, request, view=self)
        serializer = AuthorizationAuditLogSerializer(
            page if page is not None else qs,
            many=True,
        )
        if page is not None:
            return paginator.get_paginated_response(serializer.data)
        return Response({"results": serializer.data}, status=status.HTTP_200_OK)


class AuthorizationAuditLogExportView(APIView):
    """Export filtered organization authorization audit logs as formula-safe CSV or JSON."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["RBAC"],
        summary="Export organization authorization audit logs",
        parameters=[
            OpenApiParameter(
                name="export_format",
                type=str,
                required=False,
                description="Export format: 'csv' (default) or 'json'.",
            ),
            *_AUDIT_LOG_QUERY_PARAMETERS,
        ],
        responses={200: OpenApiResponse(description="CSV or JSON audit log export.")},
    )
    def get(self, request: Request, slug: str) -> HttpResponse | Response:
        org, membership = resolve_organization_permission(
            user=request.user,
            slug=slug,
            permission_code="audit.view",
        )
        export_format = (request.query_params.get("export_format") or "csv").strip().lower()
        if export_format not in {"csv", "json"}:
            raise ValidationError(
                {"export_format": ["Unsupported export_format. Choose 'csv' or 'json'."]}
            )

        qs, applied_filters = _build_filtered_audit_log_queryset(request, org)
        rows = list(qs[:MAX_AUDIT_EXPORT_ROWS])
        serialized = AuthorizationAuditLogSerializer(rows, many=True).data

        record_authorization_audit(
            organization=org,
            actor=request.user,
            action="audit.exported",
            target_type="organization",
            target_id=org.id,
            correlation_id=_get_correlation_id(request),
            metadata={
                "export_format": export_format,
                "exported_count": len(serialized),
                "max_rows": MAX_AUDIT_EXPORT_ROWS,
                "filters": applied_filters,
                "actor_membership_id": str(membership.id),
            },
        )

        if export_format == "json":
            return Response(
                {
                    "organization_slug": org.slug,
                    "exported_at": timezone.now().isoformat(),
                    "max_rows": MAX_AUDIT_EXPORT_ROWS,
                    "count": len(serialized),
                    "filters": applied_filters,
                    "results": serialized,
                },
                status=status.HTTP_200_OK,
            )

        output = io.StringIO()
        writer = csv.writer(output)
        writer.writerow(
            [
                "id",
                "created_at",
                "outcome",
                "action",
                "actor_id",
                "actor_email",
                "target_type",
                "target_id",
                "correlation_id",
                "metadata_json",
            ]
        )
        for item in serialized:
            writer.writerow(
                [
                    _csv_safe(item.get("id")),
                    _csv_safe(item.get("created_at")),
                    _csv_safe(item.get("outcome")),
                    _csv_safe(item.get("action")),
                    _csv_safe(item.get("actor") or ""),
                    _csv_safe(item.get("actor_email") or ""),
                    _csv_safe(item.get("target_type")),
                    _csv_safe(item.get("target_id")),
                    _csv_safe(item.get("correlation_id") or ""),
                    _csv_safe(
                        json.dumps(item.get("metadata") or {}, sort_keys=True, separators=(",", ":"))
                    ),
                ]
            )

        response = HttpResponse(output.getvalue(), content_type="text/csv; charset=utf-8")
        response["Content-Disposition"] = f'attachment; filename="{org.slug}-audit-logs.csv"'
        return response


def _load_service_grant(grant_id: uuid.UUID) -> ServiceAccessGrant:
    return (
        ServiceAccessGrant.objects.select_related("organization_membership__user", "service")
        .prefetch_related("role_assignments__role")
        .get(pk=grant_id)
    )


def _load_environment_grant(grant_id: uuid.UUID) -> EnvironmentAccessGrant:
    return (
        EnvironmentAccessGrant.objects.select_related(
            "organization_membership__user",
            "environment__service",
        )
        .prefetch_related("role_assignments__role")
        .get(pk=grant_id)
    )


class ServiceAccessGrantListCreateView(APIView):
    """List or create ServiceAccessGrant records scoped to a service in {slug}."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Resource Access Grants"],
        summary="List service access grants",
        responses={200: ServiceAccessGrantSerializer(many=True)},
    )
    def get(self, request: Request, slug: str, service_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        include_revoked = request.query_params.get("include_revoked", "").lower() in {
            "1",
            "true",
            "yes",
        }
        grants = list_service_access_grants(
            organization=org,
            actor=request.user,
            service_id=service_id,
            include_revoked=include_revoked,
        )
        paginator = StandardResultsSetPagination()
        page = paginator.paginate_queryset(grants, request, view=self)
        serializer = ServiceAccessGrantSerializer(
            page if page is not None else grants,
            many=True,
        )
        if page is not None:
            return paginator.get_paginated_response(serializer.data)
        return Response({"results": serializer.data}, status=status.HTTP_200_OK)

    @extend_schema(
        tags=["Resource Access Grants"],
        summary="Create service access grant",
        request=ServiceAccessGrantCreateSerializer,
        responses={201: ServiceAccessGrantSerializer()},
    )
    def post(self, request: Request, slug: str, service_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        serializer = ServiceAccessGrantCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        grant = grant_service_access(
            organization=org,
            actor=request.user,
            service_id=service_id,
            correlation_id=_get_correlation_id(request),
            **serializer.validated_data,
        )
        grant = _load_service_grant(grant.id)
        return Response(
            {"access_grant": ServiceAccessGrantSerializer(grant).data},
            status=status.HTTP_201_CREATED,
        )


class ServiceAccessGrantDetailView(APIView):
    """Retrieve a ServiceAccessGrant scoped to a service in {slug}."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Resource Access Grants"],
        summary="Retrieve service access grant",
        responses={200: ServiceAccessGrantSerializer()},
    )
    def get(
        self,
        request: Request,
        slug: str,
        service_id: uuid.UUID,
        grant_id: uuid.UUID,
    ) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        grant = get_service_access_grant(
            organization=org,
            actor=request.user,
            service_id=service_id,
            grant_id=grant_id,
        )
        return Response(
            {"access_grant": ServiceAccessGrantSerializer(grant).data},
            status=status.HTTP_200_OK,
        )


class ServiceAccessGrantRevokeView(APIView):
    """Revoke an active ServiceAccessGrant without deleting grant history."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Resource Access Grants"],
        summary="Revoke service access grant",
        request=None,
        responses={200: ServiceAccessGrantSerializer()},
    )
    def post(
        self,
        request: Request,
        slug: str,
        service_id: uuid.UUID,
        grant_id: uuid.UUID,
    ) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        grant = revoke_service_access(
            organization=org,
            actor=request.user,
            service_id=service_id,
            grant_id=grant_id,
            correlation_id=_get_correlation_id(request),
        )
        grant = _load_service_grant(grant.id)
        return Response(
            {"access_grant": ServiceAccessGrantSerializer(grant).data},
            status=status.HTTP_200_OK,
        )


class ServiceAccessGrantRoleCreateView(APIView):
    """Assign a SERVICE-scoped role to an active ServiceAccessGrant."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Resource Access Grants"],
        summary="Assign scoped role to service access grant",
        request=ResourceRoleAssignSerializer,
        responses={201: ResourceMembershipRoleSerializer()},
    )
    def post(
        self,
        request: Request,
        slug: str,
        service_id: uuid.UUID,
        grant_id: uuid.UUID,
    ) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        serializer = ResourceRoleAssignSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        assignment = assign_role_to_service_grant(
            organization=org,
            actor=request.user,
            service_id=service_id,
            grant_id=grant_id,
            role_id=serializer.validated_data["role_id"],
            correlation_id=_get_correlation_id(request),
        )
        assignment = ResourceMembershipRole.objects.select_related("role").get(pk=assignment.pk)
        return Response(
            {"resource_role": ResourceMembershipRoleSerializer(assignment).data},
            status=status.HTTP_201_CREATED,
        )


class ServiceAccessGrantRoleDeleteView(APIView):
    """Remove a SERVICE-scoped role assignment from a ServiceAccessGrant."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Resource Access Grants"],
        summary="Remove scoped role from service access grant",
        responses={204: OpenApiResponse(description="Resource role removed.")},
    )
    def delete(
        self,
        request: Request,
        slug: str,
        service_id: uuid.UUID,
        grant_id: uuid.UUID,
        role_id: uuid.UUID,
    ) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        remove_role_from_service_grant(
            organization=org,
            actor=request.user,
            service_id=service_id,
            grant_id=grant_id,
            role_id=role_id,
            correlation_id=_get_correlation_id(request),
        )
        return Response(status=status.HTTP_204_NO_CONTENT)


class EnvironmentAccessGrantListCreateView(APIView):
    """List or create EnvironmentAccessGrant records scoped to an environment in {slug}."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Resource Access Grants"],
        summary="List environment access grants",
        responses={200: EnvironmentAccessGrantSerializer(many=True)},
    )
    def get(self, request: Request, slug: str, environment_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        include_revoked = request.query_params.get("include_revoked", "").lower() in {
            "1",
            "true",
            "yes",
        }
        grants = list_environment_access_grants(
            organization=org,
            actor=request.user,
            environment_id=environment_id,
            include_revoked=include_revoked,
        )
        paginator = StandardResultsSetPagination()
        page = paginator.paginate_queryset(grants, request, view=self)
        serializer = EnvironmentAccessGrantSerializer(
            page if page is not None else grants,
            many=True,
        )
        if page is not None:
            return paginator.get_paginated_response(serializer.data)
        return Response({"results": serializer.data}, status=status.HTTP_200_OK)

    @extend_schema(
        tags=["Resource Access Grants"],
        summary="Create environment access grant",
        request=EnvironmentAccessGrantCreateSerializer,
        responses={201: EnvironmentAccessGrantSerializer()},
    )
    def post(self, request: Request, slug: str, environment_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        serializer = EnvironmentAccessGrantCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        grant = grant_environment_access(
            organization=org,
            actor=request.user,
            environment_id=environment_id,
            correlation_id=_get_correlation_id(request),
            **serializer.validated_data,
        )
        grant = _load_environment_grant(grant.id)
        return Response(
            {"access_grant": EnvironmentAccessGrantSerializer(grant).data},
            status=status.HTTP_201_CREATED,
        )


class EnvironmentAccessGrantDetailView(APIView):
    """Retrieve an EnvironmentAccessGrant scoped to an environment in {slug}."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Resource Access Grants"],
        summary="Retrieve environment access grant",
        responses={200: EnvironmentAccessGrantSerializer()},
    )
    def get(
        self,
        request: Request,
        slug: str,
        environment_id: uuid.UUID,
        grant_id: uuid.UUID,
    ) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        grant = get_environment_access_grant(
            organization=org,
            actor=request.user,
            environment_id=environment_id,
            grant_id=grant_id,
        )
        return Response(
            {"access_grant": EnvironmentAccessGrantSerializer(grant).data},
            status=status.HTTP_200_OK,
        )


class EnvironmentAccessGrantRevokeView(APIView):
    """Revoke an active EnvironmentAccessGrant without deleting grant history."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Resource Access Grants"],
        summary="Revoke environment access grant",
        request=None,
        responses={200: EnvironmentAccessGrantSerializer()},
    )
    def post(
        self,
        request: Request,
        slug: str,
        environment_id: uuid.UUID,
        grant_id: uuid.UUID,
    ) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        grant = revoke_environment_access(
            organization=org,
            actor=request.user,
            environment_id=environment_id,
            grant_id=grant_id,
            correlation_id=_get_correlation_id(request),
        )
        grant = _load_environment_grant(grant.id)
        return Response(
            {"access_grant": EnvironmentAccessGrantSerializer(grant).data},
            status=status.HTTP_200_OK,
        )


class EnvironmentAccessGrantRoleCreateView(APIView):
    """Assign an ENVIRONMENT-scoped role to an active EnvironmentAccessGrant."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Resource Access Grants"],
        summary="Assign scoped role to environment access grant",
        request=ResourceRoleAssignSerializer,
        responses={201: ResourceMembershipRoleSerializer()},
    )
    def post(
        self,
        request: Request,
        slug: str,
        environment_id: uuid.UUID,
        grant_id: uuid.UUID,
    ) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        serializer = ResourceRoleAssignSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        assignment = assign_role_to_environment_grant(
            organization=org,
            actor=request.user,
            environment_id=environment_id,
            grant_id=grant_id,
            role_id=serializer.validated_data["role_id"],
            correlation_id=_get_correlation_id(request),
        )
        assignment = ResourceMembershipRole.objects.select_related("role").get(pk=assignment.pk)
        return Response(
            {"resource_role": ResourceMembershipRoleSerializer(assignment).data},
            status=status.HTTP_201_CREATED,
        )


class EnvironmentAccessGrantRoleDeleteView(APIView):
    """Remove an ENVIRONMENT-scoped role assignment from an EnvironmentAccessGrant."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Resource Access Grants"],
        summary="Remove scoped role from environment access grant",
        responses={204: OpenApiResponse(description="Resource role removed.")},
    )
    def delete(
        self,
        request: Request,
        slug: str,
        environment_id: uuid.UUID,
        grant_id: uuid.UUID,
        role_id: uuid.UUID,
    ) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        remove_role_from_environment_grant(
            organization=org,
            actor=request.user,
            environment_id=environment_id,
            grant_id=grant_id,
            role_id=role_id,
            correlation_id=_get_correlation_id(request),
        )
        return Response(status=status.HTTP_204_NO_CONTENT)
