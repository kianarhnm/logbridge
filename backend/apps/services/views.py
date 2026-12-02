"""Organization-scoped API views for Service Registry, Environments, and Dependencies."""

from __future__ import annotations

import uuid

from drf_spectacular.utils import OpenApiResponse, extend_schema
from rest_framework import status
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
    ServiceCreateSerializer,
    ServiceDependencyCreateSerializer,
    ServiceDependencySerializer,
    ServiceSerializer,
    ServiceUpdateSerializer,
)
from apps.services.services import (
    archive_environment,
    archive_service,
    create_environment,
    create_service,
    create_service_dependency,
    delete_service_dependency,
    get_environment,
    get_service,
    list_environments,
    list_service_dependencies,
    list_services,
    update_environment,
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
        dependency = create_service_dependency(
            organization=org,
            actor=request.user,
            source_service_id=service_id,
            correlation_id=_get_correlation_id(request),
            **serializer.validated_data,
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
