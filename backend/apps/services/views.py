"""Organization-scoped API views for Service Registry, Environments, and Dependencies."""

from __future__ import annotations

import uuid

from drf_spectacular.utils import OpenApiResponse, extend_schema
from rest_framework import status
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.permissions import IsEligibleAccount, IsVerifiedAccount
from apps.core.pagination import StandardResultsSetPagination
from apps.organizations.tenancy import resolve_organization_for_user
from apps.services.serializers import (
    EnvironmentCreateSerializer,
    EnvironmentSerializer,
    EnvironmentUpdateSerializer,
    ObservedSyncRequestSerializer,
    OrgDependencyCreateSerializer,
    OrgDependencyUpdateSerializer,
    ServiceCreateSerializer,
    ServiceDependencyCreateSerializer,
    ServiceDependencyHistorySerializer,
    ServiceDependencySerializer,
    ServiceSerializer,
    ServiceUpdateSerializer,
)
from apps.services.services import (
    archive_environment,
    archive_org_dependency,
    archive_service,
    create_environment,
    create_org_dependency,
    create_service,
    create_service_dependency,
    delete_service_dependency,
    get_dependency_topology,
    get_environment,
    get_org_dependency_detail,
    get_service,
    inspect_observed_dependencies,
    list_dependency_history,
    list_environments,
    list_org_dependencies,
    list_service_dependencies,
    list_services,
    run_dependency_impact_analysis,
    sync_observed_dependencies,
    update_environment,
    update_org_dependency,
    update_service,
)


def _get_correlation_id(request: Request) -> str:
    return (
        request.headers.get("X-Correlation-ID")
        or request.headers.get("X-Request-ID")
        or ""
    ).strip()[:128]


class ServiceListCreateView(APIView):
    """List authorized Services or register a new Service within the resolved Organization."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Services"],
        summary="List services in organization",
        responses={200: ServiceSerializer(many=True)},
    )
    def get(self, request: Request, slug: str) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        services = list_services(organization=org, actor=request.user)
        paginator = StandardResultsSetPagination()
        page = paginator.paginate_queryset(services, request, view=self)
        serializer = ServiceSerializer(page if page is not None else services, many=True)
        if page is not None:
            return paginator.get_paginated_response(serializer.data)
        return Response({"results": serializer.data}, status=status.HTTP_200_OK)

    @extend_schema(
        tags=["Services"],
        summary="Create a service in organization",
        request=ServiceCreateSerializer,
        responses={
            201: ServiceSerializer(),
            400: OpenApiResponse(description="Validation error."),
            403: OpenApiResponse(description="Permission denied."),
            404: OpenApiResponse(description="Organization not found."),
        },
    )
    def post(self, request: Request, slug: str) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        serializer = ServiceCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        service = create_service(
            organization=org,
            actor=request.user,
            correlation_id=_get_correlation_id(request),
            **serializer.validated_data,
        )
        return Response(
            {"service": ServiceSerializer(service).data},
            status=status.HTTP_201_CREATED,
        )


class ServiceDetailView(APIView):
    """Retrieve or update a single Service scoped to the resolved Organization."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Services"],
        summary="Retrieve service detail",
        responses={200: ServiceSerializer()},
    )
    def get(self, request: Request, slug: str, service_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        service = get_service(
            organization=org,
            actor=request.user,
            service_id=service_id,
        )
        return Response({"service": ServiceSerializer(service).data}, status=status.HTTP_200_OK)

    @extend_schema(
        tags=["Services"],
        summary="Update service",
        request=ServiceUpdateSerializer,
        responses={200: ServiceSerializer()},
    )
    def patch(self, request: Request, slug: str, service_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        serializer = ServiceUpdateSerializer(data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        service = update_service(
            organization=org,
            actor=request.user,
            service_id=service_id,
            data=serializer.validated_data,
            correlation_id=_get_correlation_id(request),
        )
        return Response({"service": ServiceSerializer(service).data}, status=status.HTTP_200_OK)


class ServiceArchiveView(APIView):
    """Archive a Service without deleting historical records."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Services"],
        summary="Archive service",
        request=None,
        responses={200: ServiceSerializer()},
    )
    def post(self, request: Request, slug: str, service_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        service = archive_service(
            organization=org,
            actor=request.user,
            service_id=service_id,
            correlation_id=_get_correlation_id(request),
        )
        return Response({"service": ServiceSerializer(service).data}, status=status.HTTP_200_OK)


class EnvironmentListCreateView(APIView):
    """List or create Environments under a specific Service."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Environments"],
        summary="List environments for a service",
        responses={200: EnvironmentSerializer(many=True)},
    )
    def get(self, request: Request, slug: str, service_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        environments = list_environments(
            organization=org,
            actor=request.user,
            service_id=service_id,
        )
        paginator = StandardResultsSetPagination()
        page = paginator.paginate_queryset(environments, request, view=self)
        serializer = EnvironmentSerializer(page if page is not None else environments, many=True)
        if page is not None:
            return paginator.get_paginated_response(serializer.data)
        return Response({"results": serializer.data}, status=status.HTTP_200_OK)

    @extend_schema(
        tags=["Environments"],
        summary="Create an environment for a service",
        request=EnvironmentCreateSerializer,
        responses={201: EnvironmentSerializer()},
    )
    def post(self, request: Request, slug: str, service_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        serializer = EnvironmentCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        environment = create_environment(
            organization=org,
            actor=request.user,
            service_id=service_id,
            correlation_id=_get_correlation_id(request),
            **serializer.validated_data,
        )
        return Response(
            {"environment": EnvironmentSerializer(environment).data},
            status=status.HTTP_201_CREATED,
        )


class EnvironmentDetailView(APIView):
    """Retrieve or update an Environment scoped strictly to parent Service and Organization."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Environments"],
        summary="Retrieve environment detail",
        responses={200: EnvironmentSerializer()},
    )
    def get(
        self,
        request: Request,
        slug: str,
        service_id: uuid.UUID,
        environment_id: uuid.UUID,
    ) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        environment = get_environment(
            organization=org,
            actor=request.user,
            service_id=service_id,
            environment_id=environment_id,
        )
        return Response(
            {"environment": EnvironmentSerializer(environment).data},
            status=status.HTTP_200_OK,
        )

    @extend_schema(
        tags=["Environments"],
        summary="Update environment",
        request=EnvironmentUpdateSerializer,
        responses={200: EnvironmentSerializer()},
    )
    def patch(
        self,
        request: Request,
        slug: str,
        service_id: uuid.UUID,
        environment_id: uuid.UUID,
    ) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        serializer = EnvironmentUpdateSerializer(data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        environment = update_environment(
            organization=org,
            actor=request.user,
            service_id=service_id,
            environment_id=environment_id,
            data=serializer.validated_data,
            correlation_id=_get_correlation_id(request),
        )
        return Response(
            {"environment": EnvironmentSerializer(environment).data},
            status=status.HTTP_200_OK,
        )


class EnvironmentArchiveView(APIView):
    """Archive an Environment without deleting historical records."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Environments"],
        summary="Archive environment",
        request=None,
        responses={200: EnvironmentSerializer()},
    )
    def post(
        self,
        request: Request,
        slug: str,
        service_id: uuid.UUID,
        environment_id: uuid.UUID,
    ) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        environment = archive_environment(
            organization=org,
            actor=request.user,
            service_id=service_id,
            environment_id=environment_id,
            correlation_id=_get_correlation_id(request),
        )
        return Response(
            {"environment": EnvironmentSerializer(environment).data},
            status=status.HTTP_200_OK,
        )


class ServiceDependencyListCreateView(APIView):
    """List or create directed ServiceDependency edges for a source Service."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Services"],
        summary="List outgoing service dependencies",
        responses={200: ServiceDependencySerializer(many=True)},
    )
    def get(self, request: Request, slug: str, service_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        dependencies = list_service_dependencies(
            organization=org,
            actor=request.user,
            service_id=service_id,
        )
        paginator = StandardResultsSetPagination()
        page = paginator.paginate_queryset(dependencies, request, view=self)
        serializer = ServiceDependencySerializer(
            page if page is not None else dependencies,
            many=True,
        )
        if page is not None:
            return paginator.get_paginated_response(serializer.data)
        return Response({"results": serializer.data}, status=status.HTTP_200_OK)

    @extend_schema(
        tags=["Services"],
        summary="Create a directed service dependency",
        request=ServiceDependencyCreateSerializer,
        responses={201: ServiceDependencySerializer()},
    )
    def post(self, request: Request, slug: str, service_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        serializer = ServiceDependencyCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        payload = dict(serializer.validated_data)
        status_value = payload.pop("status", "active")
        dependency = create_service_dependency(
            organization=org,
            actor=request.user,
            source_service_id=service_id,
            status_value=status_value,
            correlation_id=_get_correlation_id(request),
            **payload,
        )
        return Response(
            {"dependency": ServiceDependencySerializer(dependency).data},
            status=status.HTTP_201_CREATED,
        )


class ServiceDependencyDeleteView(APIView):
    """Delete a directed ServiceDependency scoped strictly to source Service and Organization."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Services"],
        summary="Remove a service dependency",
        responses={204: OpenApiResponse(description="Dependency removed.")},
    )
    def delete(
        self,
        request: Request,
        slug: str,
        service_id: uuid.UUID,
        dependency_id: uuid.UUID,
    ) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        delete_service_dependency(
            organization=org,
            actor=request.user,
            service_id=service_id,
            dependency_id=dependency_id,
            correlation_id=_get_correlation_id(request),
        )
        return Response(status=status.HTTP_204_NO_CONTENT)


def _parse_optional_uuid(raw_value: str | None, *, field_name: str) -> uuid.UUID | None:
    if not raw_value:
        return None
    try:
        return uuid.UUID(raw_value)
    except ValueError as exc:
        raise ValidationError({field_name: [f"Invalid UUID for {field_name}."]}) from exc


def _parse_bounded_int(
    raw_value: str | None,
    *,
    field_name: str,
    default: int,
    minimum: int,
    maximum: int,
) -> int:
    if raw_value is None or raw_value == "":
        return default
    try:
        parsed = int(raw_value)
    except ValueError as exc:
        raise ValidationError({field_name: [f"{field_name} must be an integer."]}) from exc
    if parsed < minimum or parsed > maximum:
        raise ValidationError(
            {field_name: [f"{field_name} must be between {minimum} and {maximum}."]}
        )
    return parsed


class OrgDependencyListCreateView(APIView):
    """List organization-wide dependencies or create a manual directed dependency."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Dependencies"],
        summary="List organization service dependencies",
        responses={200: ServiceDependencySerializer(many=True)},
    )
    def get(self, request: Request, slug: str) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        service_id = _parse_optional_uuid(
            request.query_params.get("service_id"), field_name="service_id"
        )
        include_archived = request.query_params.get("include_archived", "").lower() in {
            "1",
            "true",
            "yes",
        }
        deps = list_org_dependencies(
            organization=org,
            actor=request.user,
            service_id=service_id,
            direction=(request.query_params.get("direction") or "all").strip().lower(),
            status_filter=(request.query_params.get("status") or "").strip().lower() or None,
            dependency_type=(request.query_params.get("dependency_type") or "").strip().lower()
            or None,
            protocol=(request.query_params.get("protocol") or "").strip().lower() or None,
            source_mode=(request.query_params.get("source_mode") or "").strip().lower() or None,
            include_archived=include_archived,
        )
        paginator = StandardResultsSetPagination()
        page = paginator.paginate_queryset(deps, request, view=self)
        serializer = ServiceDependencySerializer(page if page is not None else deps, many=True)
        if page is not None:
            return paginator.get_paginated_response(serializer.data)
        return Response({"results": serializer.data}, status=status.HTTP_200_OK)

    @extend_schema(
        tags=["Dependencies"],
        summary="Create manual service dependency",
        request=OrgDependencyCreateSerializer,
        responses={201: ServiceDependencySerializer()},
    )
    def post(self, request: Request, slug: str) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        serializer = OrgDependencyCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        payload = dict(serializer.validated_data)
        status_value = payload.pop("status", "active")
        dep = create_org_dependency(
            organization=org,
            actor=request.user,
            status_value=status_value,
            correlation_id=_get_correlation_id(request),
            **payload,
        )
        return Response(
            {"dependency": ServiceDependencySerializer(dep).data},
            status=status.HTTP_201_CREATED,
        )


class OrgDependencyDetailView(APIView):
    """Retrieve or update a ServiceDependency within an Organization."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Dependencies"],
        summary="Retrieve dependency detail",
        responses={200: ServiceDependencySerializer()},
    )
    def get(self, request: Request, slug: str, dependency_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        dep = get_org_dependency_detail(
            organization=org,
            actor=request.user,
            dependency_id=dependency_id,
        )
        return Response(
            {"dependency": ServiceDependencySerializer(dep).data},
            status=status.HTTP_200_OK,
        )

    @extend_schema(
        tags=["Dependencies"],
        summary="Update service dependency",
        request=OrgDependencyUpdateSerializer,
        responses={200: ServiceDependencySerializer()},
    )
    def patch(self, request: Request, slug: str, dependency_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        serializer = OrgDependencyUpdateSerializer(data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        dep = update_org_dependency(
            organization=org,
            actor=request.user,
            dependency_id=dependency_id,
            data=serializer.validated_data,
            correlation_id=_get_correlation_id(request),
        )
        return Response(
            {"dependency": ServiceDependencySerializer(dep).data},
            status=status.HTTP_200_OK,
        )


class OrgDependencyArchiveView(APIView):
    """Archive a ServiceDependency while preserving history."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Dependencies"],
        summary="Archive service dependency",
        request=None,
        responses={200: ServiceDependencySerializer()},
    )
    def post(self, request: Request, slug: str, dependency_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        dep = archive_org_dependency(
            organization=org,
            actor=request.user,
            dependency_id=dependency_id,
            correlation_id=_get_correlation_id(request),
        )
        return Response(
            {"dependency": ServiceDependencySerializer(dep).data},
            status=status.HTTP_200_OK,
        )


class OrgDependencyHistoryView(APIView):
    """List append-only change history for a ServiceDependency."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Dependencies"],
        summary="List service dependency history",
        responses={200: ServiceDependencyHistorySerializer(many=True)},
    )
    def get(self, request: Request, slug: str, dependency_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        entries = list_dependency_history(
            organization=org,
            actor=request.user,
            dependency_id=dependency_id,
        )
        return Response(
            {"results": ServiceDependencyHistorySerializer(entries, many=True).data},
            status=status.HTTP_200_OK,
        )


class DependencyTopologyView(APIView):
    """Return dependency topology graph nodes, edges, and factual service health."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Dependencies"],
        summary="Get dependency topology graph",
    )
    def get(self, request: Request, slug: str) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        include_archived = request.query_params.get("include_archived", "").lower() in {
            "1",
            "true",
            "yes",
        }
        service_id = _parse_optional_uuid(
            request.query_params.get("service_id"), field_name="service_id"
        )
        search = request.query_params.get("search") or ""
        topology = get_dependency_topology(
            organization=org,
            actor=request.user,
            include_archived=include_archived,
            service_id=service_id,
            search=search,
        )
        return Response(topology, status=status.HTTP_200_OK)


class ObservedDependencyView(APIView):
    """Inspect telemetry-derived dependency candidates or promote verified edges."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Dependencies"],
        summary="Inspect observed dependency candidates from telemetry",
    )
    def get(self, request: Request, slug: str) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        lookback_days = _parse_bounded_int(
            request.query_params.get("lookback_days"),
            field_name="lookback_days",
            default=7,
            minimum=1,
            maximum=30,
        )
        min_evidence_count = _parse_bounded_int(
            request.query_params.get("min_evidence_count"),
            field_name="min_evidence_count",
            default=3,
            minimum=1,
            maximum=100,
        )
        result = inspect_observed_dependencies(
            organization=org,
            actor=request.user,
            lookback_days=lookback_days,
            min_evidence_count=min_evidence_count,
        )
        return Response(result, status=status.HTTP_200_OK)

    @extend_schema(
        tags=["Dependencies"],
        summary="Sync verified observed dependencies from telemetry",
        request=ObservedSyncRequestSerializer,
    )
    def post(self, request: Request, slug: str) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        serializer = ObservedSyncRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        outcome = sync_observed_dependencies(
            organization=org,
            actor=request.user,
            lookback_days=serializer.validated_data["lookback_days"],
            min_evidence_count=serializer.validated_data["min_evidence_count"],
            pairs=serializer.validated_data["pairs"],
            correlation_id=_get_correlation_id(request),
        )
        return Response(
            {
                "telemetry_events_scanned": outcome["telemetry_events_scanned"],
                "created": ServiceDependencySerializer(outcome["created"], many=True).data,
                "refreshed": ServiceDependencySerializer(outcome["refreshed"], many=True).data,
                "skipped_manual": outcome["skipped_manual"],
                "skipped_cycle": outcome["skipped_cycle"],
            },
            status=status.HTTP_200_OK,
        )


class DependencyImpactAnalysisView(APIView):
    """Run deterministic upstream/downstream impact analysis for a Service or Incident."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Dependencies"],
        summary="Run dependency impact analysis",
    )
    def get(self, request: Request, slug: str) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        service_id = _parse_optional_uuid(
            request.query_params.get("service_id"), field_name="service_id"
        )
        incident_id = _parse_optional_uuid(
            request.query_params.get("incident_id"), field_name="incident_id"
        )
        max_depth = _parse_bounded_int(
            request.query_params.get("max_depth"),
            field_name="max_depth",
            default=8,
            minimum=1,
            maximum=12,
        )
        analysis = run_dependency_impact_analysis(
            organization=org,
            actor=request.user,
            service_id=service_id,
            incident_id=incident_id,
            max_depth=max_depth,
        )
        return Response(analysis, status=status.HTTP_200_OK)

