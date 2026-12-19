"""DRF views for OpenTelemetry integrations and OTLP/HTTP ingestion receivers."""

from __future__ import annotations

import uuid

from django.core.exceptions import ImproperlyConfigured
from django.http import HttpResponse
from drf_spectacular.utils import OpenApiParameter, OpenApiResponse, extend_schema
from rest_framework import status
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.settings import api_settings
from rest_framework.throttling import SimpleRateThrottle
from rest_framework.views import APIView

from apps.accounts.permissions import IsEligibleAccount, IsVerifiedAccount
from apps.core.pagination import StandardResultsSetPagination
from apps.integrations.serializers import (
    IntegrationCheckRunSerializer,
    IntegrationCredentialCreateSerializer,
    IntegrationCredentialRotateSerializer,
    IntegrationCredentialSecretEnvelopeSerializer,
    IntegrationCredentialSerializer,
    OpenTelemetryIntegrationCreateSerializer,
    OpenTelemetryIntegrationRestoreSerializer,
    OpenTelemetryIntegrationUpdateSerializer,
    ServiceIntegrationSerializer,
)
from apps.integrations.services import (
    assert_can_create_opentelemetry_integration,
    assert_can_update_service_integration,
    create_integration_credential,
    create_opentelemetry_integration,
    delete_service_integration,
    get_service_integration,
    ingest_otlp_logs,
    ingest_otlp_metrics,
    ingest_otlp_traces,
    list_integration_checks,
    list_integration_credentials,
    list_service_integrations,
    restore_service_integration,
    revoke_integration_credential,
    rotate_integration_credential,
    run_integration_connection_check,
    update_service_integration,
)
from apps.organizations.tenancy import resolve_organization_for_user


def _get_correlation_id(request: Request) -> str:
    return (
        request.headers.get("X-Correlation-ID")
        or request.headers.get("X-Request-ID")
        or ""
    ).strip()[:128]


def _parse_optional_uuid_query_param(raw_value: str | None, param_name: str) -> uuid.UUID | None:
    if raw_value is None or not raw_value.strip():
        return None
    try:
        return uuid.UUID(raw_value.strip())
    except ValueError as exc:
        raise ValidationError({param_name: [f"Query parameter '{param_name}' must be a valid UUID."]}) from exc


class OtlpIngestionThrottle(SimpleRateThrottle):
    """Rate limit OTLP/HTTP deliveries per Bearer key_id + client IP."""

    scope = "telemetry_otlp"
    rate: str | None = None

    def get_rate(self) -> str | None:
        if self.rate is not None:
            return self.rate
        if not getattr(self, "scope", None):
            msg = f"You must set either `.scope` or `.rate` for '{self.__class__.__name__}' throttle"
            raise ImproperlyConfigured(msg)
        try:
            return api_settings.DEFAULT_THROTTLE_RATES[self.scope]
        except KeyError as exc:
            msg = f"No default throttle rate set for '{self.scope}' scope"
            raise ImproperlyConfigured(msg) from exc

    def get_cache_key(self, request: Request, view: APIView) -> str:
        ident = self.get_ident(request)
        auth_header = (request.headers.get("Authorization") or "").strip()
        key_id = ""
        parts = auth_header.split(None, 1)
        if len(parts) == 2 and parts[0].lower() == "bearer" and "." in parts[1]:
            key_id = parts[1].split(".", 1)[0].strip()[:64]
        bucket = f"{key_id}:{ident}" if key_id else ident
        return self.cache_format % {"scope": self.scope, "ident": bucket}


class ServiceIntegrationListView(APIView):
    """List authorized integrations inside {slug}."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["OpenTelemetry Integrations"],
        summary="List service integrations in organization",
        parameters=[
            OpenApiParameter(name="service_id", type=str, required=False),
            OpenApiParameter(name="environment_id", type=str, required=False),
            OpenApiParameter(name="status", type=str, required=False),
            OpenApiParameter(name="definition_code", type=str, required=False),
            OpenApiParameter(name="include_archived", type=bool, required=False),
        ],
        responses={200: ServiceIntegrationSerializer(many=True)},
    )
    def get(self, request: Request, slug: str) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        raw_include_archived = request.query_params.get("include_archived", "").strip().lower()
        if raw_include_archived in {"", "0", "false", "no"}:
            include_archived = False
        elif raw_include_archived in {"1", "true", "yes"}:
            include_archived = True
        else:
            raise ValidationError(
                {"include_archived": ["Query parameter 'include_archived' must be a boolean."]}
            )
        integrations = list_service_integrations(
            organization=org,
            actor=request.user,
            service_id=_parse_optional_uuid_query_param(
                request.query_params.get("service_id"),
                "service_id",
            ),
            environment_id=_parse_optional_uuid_query_param(
                request.query_params.get("environment_id"),
                "environment_id",
            ),
            status_filter=request.query_params.get("status"),
            definition_code=request.query_params.get("definition_code"),
            include_archived=include_archived,
        )
        paginator = StandardResultsSetPagination()
        page = paginator.paginate_queryset(integrations, request, view=self)
        serializer = ServiceIntegrationSerializer(
            page if page is not None else integrations,
            many=True,
        )
        if page is not None:
            return paginator.get_paginated_response(serializer.data)
        return Response({"results": serializer.data}, status=status.HTTP_200_OK)


class OpenTelemetryIntegrationCreateView(APIView):
    """Register an OpenTelemetry OTLP/HTTP integration for a Service + Environment."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["OpenTelemetry Integrations"],
        summary="Connect OpenTelemetry (OTLP/HTTP) for a Service and Environment",
        request=OpenTelemetryIntegrationCreateSerializer,
        responses={
            201: ServiceIntegrationSerializer(),
            400: OpenApiResponse(description="Validation error or SOFTWARE module inactive."),
            403: OpenApiResponse(description="Permission denied."),
            404: OpenApiResponse(description="Organization, service, or environment not found."),
        },
    )
    def post(self, request: Request, slug: str) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        correlation_id = _get_correlation_id(request)

        if isinstance(request.data, dict):
            raw_svc = request.data.get("service_id")
            raw_env = request.data.get("environment_id")
            create_cred_flag = bool(request.data.get("create_credential", False))
            if isinstance(raw_svc, str) and isinstance(raw_env, str):
                try:
                    parsed_svc = uuid.UUID(raw_svc.strip())
                    parsed_env = uuid.UUID(raw_env.strip())
                except ValueError:
                    parsed_svc = None
                    parsed_env = None
                if parsed_svc is not None and parsed_env is not None:
                    assert_can_create_opentelemetry_integration(
                        organization=org,
                        actor=request.user,
                        service_id=parsed_svc,
                        environment_id=parsed_env,
                        create_credential=create_cred_flag,
                        correlation_id=correlation_id,
                    )

        serializer = OpenTelemetryIntegrationCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        validated = serializer.validated_data
        integration, created_cred, raw_secret = create_opentelemetry_integration(
            organization=org,
            actor=request.user,
            service_id=validated["service_id"],
            environment_id=validated["environment_id"],
            name=validated.get("name", "OpenTelemetry OTLP/HTTP"),
            config=validated.get("config", {}),
            create_credential=validated.get("create_credential", False),
            credential_name=validated.get("credential_name", "default-otlp-key"),
            expires_at=validated.get("expires_at"),
            correlation_id=correlation_id,
        )
        payload: dict[str, object] = {
            "integration": ServiceIntegrationSerializer(integration).data,
            "otlp_endpoints": {
                "logs": "/api/v1/otlp/v1/logs",
                "metrics": "/api/v1/otlp/v1/metrics",
                "traces": "/api/v1/otlp/v1/traces",
            },
        }
        if created_cred is not None and raw_secret is not None:
            payload["credential"] = IntegrationCredentialSerializer(created_cred).data
            payload["secret"] = raw_secret
            payload["bearer_token"] = f"{created_cred.key_id}.{raw_secret}"
            payload["warning"] = (
                "Store this OpenTelemetry OTLP secret securely now; it cannot be retrieved again."
            )
        return Response(payload, status=status.HTTP_201_CREATED)


class ServiceIntegrationDetailView(APIView):
    """Retrieve or update a single ServiceIntegration inside {slug}."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["OpenTelemetry Integrations"],
        summary="Retrieve integration detail",
        responses={200: ServiceIntegrationSerializer()},
    )
    def get(self, request: Request, slug: str, integration_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        integration = get_service_integration(
            organization=org,
            actor=request.user,
            integration_id=integration_id,
        )
        return Response(
            {"integration": ServiceIntegrationSerializer(integration).data},
            status=status.HTTP_200_OK,
        )

    @extend_schema(
        tags=["OpenTelemetry Integrations"],
        summary="Update OpenTelemetry integration configuration or status",
        request=OpenTelemetryIntegrationUpdateSerializer,
        responses={200: ServiceIntegrationSerializer()},
    )
    def patch(self, request: Request, slug: str, integration_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        correlation_id = _get_correlation_id(request)
        assert_can_update_service_integration(
            organization=org,
            actor=request.user,
            integration_id=integration_id,
            correlation_id=correlation_id,
        )
        serializer = OpenTelemetryIntegrationUpdateSerializer(data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        integration = update_service_integration(
            organization=org,
            actor=request.user,
            integration_id=integration_id,
            data=serializer.validated_data,
            correlation_id=correlation_id,
        )
        return Response(
            {"integration": ServiceIntegrationSerializer(integration).data},
            status=status.HTTP_200_OK,
        )

    @extend_schema(
        tags=["OpenTelemetry Integrations"],
        summary="Disconnect and archive an OpenTelemetry integration",
        responses={200: ServiceIntegrationSerializer()},
    )
    def delete(self, request: Request, slug: str, integration_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        integration = delete_service_integration(
            organization=org,
            actor=request.user,
            integration_id=integration_id,
            correlation_id=_get_correlation_id(request),
        )
        return Response(
            {"integration": ServiceIntegrationSerializer(integration).data},
            status=status.HTTP_200_OK,
        )


class ServiceIntegrationRestoreView(APIView):
    """Restore an archived ServiceIntegration without re-enabling previously revoked keys."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["OpenTelemetry Integrations"],
        summary="Restore an archived OpenTelemetry integration",
        request=OpenTelemetryIntegrationRestoreSerializer,
        responses={200: ServiceIntegrationSerializer()},
    )
    def post(self, request: Request, slug: str, integration_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        serializer = OpenTelemetryIntegrationRestoreSerializer(data=request.data or {})
        serializer.is_valid(raise_exception=True)
        integration = restore_service_integration(
            organization=org,
            actor=request.user,
            integration_id=integration_id,
            target_status=serializer.validated_data.get("status", "disabled"),
            correlation_id=_get_correlation_id(request),
        )
        return Response(
            {"integration": ServiceIntegrationSerializer(integration).data},
            status=status.HTTP_200_OK,
        )



class IntegrationCredentialListCreateView(APIView):
    """List OTLP credentials (metadata only) or issue a new OTLP credential."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["OpenTelemetry Integrations"],
        summary="List integration credentials (metadata only)",
        parameters=[OpenApiParameter(name="include_inactive", type=bool, required=False)],
        responses={200: IntegrationCredentialSerializer(many=True)},
    )
    def get(self, request: Request, slug: str, integration_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        include_inactive = request.query_params.get("include_inactive", "").lower() in {
            "1",
            "true",
            "yes",
        }
        creds = list_integration_credentials(
            organization=org,
            actor=request.user,
            integration_id=integration_id,
            include_inactive=include_inactive,
        )
        return Response(
            {"results": IntegrationCredentialSerializer(creds, many=True).data},
            status=status.HTTP_200_OK,
        )

    @extend_schema(
        tags=["OpenTelemetry Integrations"],
        summary="Issue a new OpenTelemetry OTLP credential",
        request=IntegrationCredentialCreateSerializer,
        responses={201: IntegrationCredentialSecretEnvelopeSerializer()},
    )
    def post(self, request: Request, slug: str, integration_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        serializer = IntegrationCredentialCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        validated = serializer.validated_data
        cred, raw_secret = create_integration_credential(
            organization=org,
            actor=request.user,
            integration_id=integration_id,
            name=validated["name"],
            expires_at=validated.get("expires_at"),
            correlation_id=_get_correlation_id(request),
        )
        return Response(
            {
                "credential": IntegrationCredentialSerializer(cred).data,
                "secret": raw_secret,
                "bearer_token": f"{cred.key_id}.{raw_secret}",
                "warning": "Store this OpenTelemetry OTLP secret securely now; it cannot be retrieved again.",
            },
            status=status.HTTP_201_CREATED,
        )


class IntegrationCredentialRotateView(APIView):
    """Rotate an active OTLP IntegrationCredential and return a one-time secret."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["OpenTelemetry Integrations"],
        summary="Rotate an OTLP integration credential",
        request=IntegrationCredentialRotateSerializer,
        responses={201: IntegrationCredentialSecretEnvelopeSerializer()},
    )
    def post(
        self,
        request: Request,
        slug: str,
        integration_id: uuid.UUID,
        credential_id: uuid.UUID,
    ) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        serializer = IntegrationCredentialRotateSerializer(data=request.data or {})
        serializer.is_valid(raise_exception=True)
        cred, raw_secret = rotate_integration_credential(
            organization=org,
            actor=request.user,
            integration_id=integration_id,
            credential_id=credential_id,
            expires_at=serializer.validated_data.get("expires_at"),
            correlation_id=_get_correlation_id(request),
        )
        return Response(
            {
                "credential": IntegrationCredentialSerializer(cred).data,
                "secret": raw_secret,
                "bearer_token": f"{cred.key_id}.{raw_secret}",
                "warning": "Store this rotated OpenTelemetry secret securely now; the previous credential is inactive.",
            },
            status=status.HTTP_201_CREATED,
        )


class IntegrationCredentialRevokeView(APIView):
    """Revoke an active OTLP IntegrationCredential immediately."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["OpenTelemetry Integrations"],
        summary="Revoke an OTLP integration credential",
        request=None,
        responses={200: IntegrationCredentialSerializer()},
    )
    def post(
        self,
        request: Request,
        slug: str,
        integration_id: uuid.UUID,
        credential_id: uuid.UUID,
    ) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        cred = revoke_integration_credential(
            organization=org,
            actor=request.user,
            integration_id=integration_id,
            credential_id=credential_id,
            correlation_id=_get_correlation_id(request),
        )
        return Response(
            {"credential": IntegrationCredentialSerializer(cred).data},
            status=status.HTTP_200_OK,
        )


class IntegrationCheckView(APIView):
    """Execute a readiness/health check or list past check runs for an integration."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["OpenTelemetry Integrations"],
        summary="List integration health check runs",
        responses={200: IntegrationCheckRunSerializer(many=True)},
    )
    def get(self, request: Request, slug: str, integration_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        checks = list_integration_checks(
            organization=org,
            actor=request.user,
            integration_id=integration_id,
        )
        return Response(
            {"results": IntegrationCheckRunSerializer(checks, many=True).data},
            status=status.HTTP_200_OK,
        )

    @extend_schema(
        tags=["OpenTelemetry Integrations"],
        summary="Run an OpenTelemetry integration readiness check",
        request=None,
        responses={201: IntegrationCheckRunSerializer()},
    )
    def post(self, request: Request, slug: str, integration_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        check_run = run_integration_connection_check(
            organization=org,
            actor=request.user,
            integration_id=integration_id,
            correlation_id=_get_correlation_id(request),
        )
        return Response(
            {"check_run": IntegrationCheckRunSerializer(check_run).data},
            status=status.HTTP_201_CREATED,
        )


class OtlpLogsIngestionView(APIView):
    """Machine-facing OTLP/HTTP Logs receiver (`POST /api/v1/otlp/v1/logs`)."""

    authentication_classes: list[type] = []
    permission_classes = [AllowAny]
    throttle_classes = [OtlpIngestionThrottle]
    parser_classes: list[type] = []

    def get_authenticate_header(self, request: Request) -> str:
        return 'Bearer realm="api"'

    @extend_schema(
        tags=["OpenTelemetry OTLP Receiver"],
        summary="Ingest OpenTelemetry OTLP/HTTP application logs (Protobuf or JSON)",
        responses={
            200: OpenApiResponse(description="OTLP ExportLogsServiceResponse"),
            400: OpenApiResponse(description="Invalid OTLP payload or schema."),
            401: OpenApiResponse(description="Invalid, missing, revoked, or expired OTLP credential."),
            403: OpenApiResponse(description="Integration disabled or SOFTWARE module inactive."),
            413: OpenApiResponse(description="OTLP payload exceeds size limit."),
            415: OpenApiResponse(description="Unsupported Content-Type or Content-Encoding."),
            429: OpenApiResponse(description="OTLP ingestion rate limit exceeded."),
        },
    )
    def post(self, request: Request) -> HttpResponse:
        resp_bytes, resp_ct, http_status = ingest_otlp_logs(
            headers=request.headers,
            content_type=request.META.get("CONTENT_TYPE", ""),
            raw_body=request.body,
            content_encoding=request.META.get("HTTP_CONTENT_ENCODING", ""),
            query_params=request.query_params,
        )
        return HttpResponse(resp_bytes, content_type=resp_ct, status=http_status)


class OtlpMetricsIngestionView(APIView):
    """Machine-facing OTLP/HTTP Metrics receiver (`POST /api/v1/otlp/v1/metrics`)."""

    authentication_classes: list[type] = []
    permission_classes = [AllowAny]
    throttle_classes = [OtlpIngestionThrottle]
    parser_classes: list[type] = []

    def get_authenticate_header(self, request: Request) -> str:
        return 'Bearer realm="api"'

    @extend_schema(
        tags=["OpenTelemetry OTLP Receiver"],
        summary="Ingest OpenTelemetry OTLP/HTTP application metrics (Protobuf or JSON)",
        responses={
            200: OpenApiResponse(description="OTLP ExportMetricsServiceResponse"),
            400: OpenApiResponse(description="Invalid OTLP payload or schema."),
            401: OpenApiResponse(description="Invalid, missing, revoked, or expired OTLP credential."),
            403: OpenApiResponse(description="Integration disabled or SOFTWARE module inactive."),
            413: OpenApiResponse(description="OTLP payload exceeds size limit."),
            415: OpenApiResponse(description="Unsupported Content-Type or Content-Encoding."),
            429: OpenApiResponse(description="OTLP ingestion rate limit exceeded."),
        },
    )
    def post(self, request: Request) -> HttpResponse:
        resp_bytes, resp_ct, http_status = ingest_otlp_metrics(
            headers=request.headers,
            content_type=request.META.get("CONTENT_TYPE", ""),
            raw_body=request.body,
            content_encoding=request.META.get("HTTP_CONTENT_ENCODING", ""),
            query_params=request.query_params,
        )
        return HttpResponse(resp_bytes, content_type=resp_ct, status=http_status)


class OtlpTracesIngestionView(APIView):
    """Machine-facing OTLP/HTTP Traces receiver (`POST /api/v1/otlp/v1/traces`)."""

    authentication_classes: list[type] = []
    permission_classes = [AllowAny]
    throttle_classes = [OtlpIngestionThrottle]
    parser_classes: list[type] = []

    def get_authenticate_header(self, request: Request) -> str:
        return 'Bearer realm="api"'

    @extend_schema(
        tags=["OpenTelemetry OTLP Receiver"],
        summary="Ingest OpenTelemetry OTLP/HTTP distributed trace spans (Protobuf or JSON)",
        responses={
            200: OpenApiResponse(description="OTLP ExportTraceServiceResponse"),
            400: OpenApiResponse(description="Invalid OTLP payload or schema."),
            401: OpenApiResponse(description="Invalid, missing, revoked, or expired OTLP credential."),
            403: OpenApiResponse(description="Integration disabled or SOFTWARE module inactive."),
            413: OpenApiResponse(description="OTLP payload exceeds size limit."),
            415: OpenApiResponse(description="Unsupported Content-Type or Content-Encoding."),
            429: OpenApiResponse(description="OTLP ingestion rate limit exceeded."),
        },
    )
    def post(self, request: Request) -> HttpResponse:
        resp_bytes, resp_ct, http_status = ingest_otlp_traces(
            headers=request.headers,
            content_type=request.META.get("CONTENT_TYPE", ""),
            raw_body=request.body,
            content_encoding=request.META.get("HTTP_CONTENT_ENCODING", ""),
            query_params=request.query_params,
        )
        return HttpResponse(resp_bytes, content_type=resp_ct, status=http_status)
