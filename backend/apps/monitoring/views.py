"""Organization-scoped API views for monitoring module activation and service mapping."""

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
from apps.monitoring.serializers import (
    CanonicalMonitoringModuleStatusSerializer,
    OrganizationModuleSerializer,
    ServiceMonitoringCapabilitiesSerializer,
    ServiceMonitoringModuleAssignSerializer,
    ServiceMonitoringModuleSerializer,
)
from apps.monitoring.services import (
    activate_organization_module,
    assert_can_manage_service_monitoring,
    assign_service_monitoring_module,
    deactivate_organization_module,
    deactivate_service_monitoring_module,
    get_service_monitoring_capabilities,
    list_organization_monitoring_modules,
    list_service_monitoring_modules,
)
from apps.organizations.tenancy import resolve_organization_for_user


def _get_correlation_id(request: Request) -> str:
    return (
        request.headers.get("X-Correlation-ID")
        or request.headers.get("X-Request-ID")
        or ""
    ).strip()[:128]


class OrganizationMonitoringModuleListView(APIView):
    """List canonical monitoring modules and activation state for {slug}."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Monitoring Modules"],
        summary="List canonical monitoring modules for organization",
        responses={
            200: CanonicalMonitoringModuleStatusSerializer(many=True),
            403: OpenApiResponse(description="Permission denied."),
            404: OpenApiResponse(description="Organization not found."),
        },
    )
    def get(self, request: Request, slug: str) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        entries = list_organization_monitoring_modules(
            organization=org,
            actor=request.user,
        )
        serializer = CanonicalMonitoringModuleStatusSerializer(entries, many=True)
        return Response({"results": serializer.data}, status=status.HTTP_200_OK)


class OrganizationModuleActivateView(APIView):
    """Activate (or reactivate) a canonical monitoring module for {slug}."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Monitoring Modules"],
        summary="Activate canonical monitoring module for organization",
        responses={
            200: OrganizationModuleSerializer(),
            201: OrganizationModuleSerializer(),
            400: OpenApiResponse(description="Invalid module code or already active."),
            403: OpenApiResponse(description="Permission denied."),
            404: OpenApiResponse(description="Organization not found."),
        },
    )
    def post(self, request: Request, slug: str, module_code: str) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        org_module, created = activate_organization_module(
            organization=org,
            actor=request.user,
            module_code=module_code,
            correlation_id=_get_correlation_id(request),
        )
        return Response(
            {"organization_module": OrganizationModuleSerializer(org_module).data},
            status=status.HTTP_201_CREATED if created else status.HTTP_200_OK,
        )


class OrganizationModuleDeactivateView(APIView):
    """Deactivate a canonical monitoring module for {slug} while preserving history."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Monitoring Modules"],
        summary="Deactivate canonical monitoring module for organization",
        responses={
            200: OrganizationModuleSerializer(),
            400: OpenApiResponse(description="Invalid module code or not currently active."),
            403: OpenApiResponse(description="Permission denied."),
            404: OpenApiResponse(description="Organization not found."),
        },
    )
    def post(self, request: Request, slug: str, module_code: str) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        org_module = deactivate_organization_module(
            organization=org,
            actor=request.user,
            module_code=module_code,
            correlation_id=_get_correlation_id(request),
        )
        return Response(
            {"organization_module": OrganizationModuleSerializer(org_module).data},
            status=status.HTTP_200_OK,
        )


class ServiceMonitoringModuleListCreateView(APIView):
    """List or assign ServiceMonitoringModule mappings for a Service in {slug}."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Monitoring Modules"],
        summary="List monitoring modules assigned to a service",
        responses={
            200: ServiceMonitoringModuleSerializer(many=True),
            403: OpenApiResponse(description="Permission denied."),
            404: OpenApiResponse(description="Organization or service not found."),
        },
    )
    def get(self, request: Request, slug: str, service_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        include_inactive = request.query_params.get("include_inactive", "").lower() in {
            "1",
            "true",
            "yes",
        }
        mappings = list_service_monitoring_modules(
            organization=org,
            actor=request.user,
            service_id=service_id,
            include_inactive=include_inactive,
        )
        paginator = StandardResultsSetPagination()
        page = paginator.paginate_queryset(mappings, request, view=self)
        serializer = ServiceMonitoringModuleSerializer(
            page if page is not None else mappings,
            many=True,
        )
        if page is not None:
            return paginator.get_paginated_response(serializer.data)
        return Response({"results": serializer.data}, status=status.HTTP_200_OK)

    @extend_schema(
        tags=["Monitoring Modules"],
        summary="Assign an active organization monitoring module to a service",
        request=ServiceMonitoringModuleAssignSerializer,
        responses={
            200: ServiceMonitoringModuleSerializer(),
            201: ServiceMonitoringModuleSerializer(),
            400: OpenApiResponse(description="Validation error or inactive org module."),
            403: OpenApiResponse(description="Permission denied."),
            404: OpenApiResponse(description="Organization or service not found."),
        },
    )
    def post(self, request: Request, slug: str, service_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        correlation_id = _get_correlation_id(request)
        assert_can_manage_service_monitoring(
            organization=org,
            actor=request.user,
            service_id=service_id,
            correlation_id=correlation_id,
        )
        serializer = ServiceMonitoringModuleAssignSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        mapping, created = assign_service_monitoring_module(
            organization=org,
            actor=request.user,
            service_id=service_id,
            module_code=serializer.validated_data["module_code"],
            correlation_id=correlation_id,
        )
        return Response(
            {"service_monitoring_module": ServiceMonitoringModuleSerializer(mapping).data},
            status=status.HTTP_201_CREATED if created else status.HTTP_200_OK,
        )


class ServiceMonitoringModuleDeactivateView(APIView):
    """Deactivate a ServiceMonitoringModule mapping for a Service without deleting history."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Monitoring Modules"],
        summary="Deactivate a service monitoring module mapping",
        responses={
            200: ServiceMonitoringModuleSerializer(),
            400: OpenApiResponse(description="Validation error."),
            403: OpenApiResponse(description="Permission denied."),
            404: OpenApiResponse(description="Organization or service not found."),
        },
    )
    def post(
        self,
        request: Request,
        slug: str,
        service_id: uuid.UUID,
        module_code: str,
    ) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        mapping = deactivate_service_monitoring_module(
            organization=org,
            actor=request.user,
            service_id=service_id,
            module_code=module_code,
            correlation_id=_get_correlation_id(request),
        )
        return Response(
            {"service_monitoring_module": ServiceMonitoringModuleSerializer(mapping).data},
            status=status.HTTP_200_OK,
        )

    @extend_schema(
        tags=["Monitoring Modules"],
        summary="Soft-deactivate a service monitoring module mapping via DELETE",
        responses={
            200: ServiceMonitoringModuleSerializer(),
            400: OpenApiResponse(description="Validation error."),
            403: OpenApiResponse(description="Permission denied."),
            404: OpenApiResponse(description="Organization or service not found."),
        },
    )
    def delete(
        self,
        request: Request,
        slug: str,
        service_id: uuid.UUID,
        module_code: str,
    ) -> Response:
        return self.post(request, slug, service_id, module_code)


class ServiceMonitoringCapabilitiesView(APIView):
    """Inspect effective monitoring capabilities for a Service in {slug}."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Monitoring Modules"],
        summary="Inspect effective monitoring capabilities for a service",
        responses={
            200: ServiceMonitoringCapabilitiesSerializer(),
            403: OpenApiResponse(description="Permission denied."),
            404: OpenApiResponse(description="Organization or service not found."),
        },
    )
    def get(self, request: Request, slug: str, service_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        payload = get_service_monitoring_capabilities(
            organization=org,
            actor=request.user,
            service_id=service_id,
        )
        return Response(
            ServiceMonitoringCapabilitiesSerializer(payload).data,
            status=status.HTTP_200_OK,
        )
