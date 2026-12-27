"""DRF API views for scoped credential management and generic webhook ingestion."""

from __future__ import annotations

import math
import uuid
from datetime import UTC, datetime

from django.core.exceptions import ImproperlyConfigured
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
from apps.organizations.tenancy import resolve_organization_for_user
from apps.rbac.catalog import CanonicalModule
from apps.telemetry.live_logs import (
    DEFAULT_STREAM_LIMIT,
    MAX_STREAM_LIMIT,
    stream_log_events,
)
from apps.telemetry.models import IngestionCredential
from apps.telemetry.observability import (
    detect_observability_anomalies,
    explore_metrics,
    get_golden_signals,
    get_log_intelligence,
    get_service_observability_workspace,
    get_trace_detail,
    list_traces,
)
from apps.telemetry.serializers import (
    GenericWebhookResponseSerializer,
    IngestionCredentialCreateSerializer,
    IngestionCredentialSecretEnvelopeSerializer,
    IngestionCredentialSerializer,
    LogEventSerializer,
    MetricPointSerializer,
    MetricSeriesSerializer,
)
from apps.telemetry.services import (
    assert_can_manage_ingestion_credential,
    create_ingestion_credential,
    ingest_generic_webhook,
    list_ingestion_credentials,
    list_log_events,
    list_metric_points,
    list_metric_series,
    revoke_ingestion_credential,
    rotate_ingestion_credential,
)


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


class TelemetryWebhookThrottle(SimpleRateThrottle):
    """Rate limit generic telemetry webhook deliveries per credential key_id + client IP."""

    scope = "telemetry_webhook"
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
        key_id = (request.headers.get("X-LogBridge-Key-Id") or "").strip()[:64]
        if not key_id:
            auth_header = (request.headers.get("Authorization") or "").strip()
            parts = auth_header.split(None, 1)
            if len(parts) == 2 and parts[0].lower() == "bearer" and "." in parts[1]:
                key_id = parts[1].split(".", 1)[0].strip()[:64]
        bucket = f"{key_id}:{ident}" if key_id else ident
        return self.cache_format % {"scope": self.scope, "ident": bucket}


class TelemetryLogReadThrottle(SimpleRateThrottle):
    """Rate limit authenticated live-log stream polling per user + organization slug."""

    scope = "telemetry_logs_read"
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
        user_pk = getattr(getattr(request, "user", None), "pk", None)
        ident = str(user_pk) if user_pk is not None else self.get_ident(request)
        org_slug = str(getattr(view, "kwargs", {}).get("slug", "") or "").strip()[:80]
        bucket = f"{ident}:{org_slug}" if org_slug else ident
        return self.cache_format % {"scope": self.scope, "ident": bucket}


class IngestionCredentialListCreateView(APIView):
    """List authorized ingestion credentials or issue a new scoped webhook credential."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Telemetry Ingestion"],
        summary="List organization ingestion credentials (metadata only)",
        parameters=[
            OpenApiParameter(name="service_id", type=str, required=False),
            OpenApiParameter(name="environment_id", type=str, required=False),
            OpenApiParameter(name="include_inactive", type=bool, required=False),
        ],
        responses={
            200: IngestionCredentialSerializer(many=True),
            403: OpenApiResponse(description="Permission denied."),
            404: OpenApiResponse(description="Organization, service, or environment not found."),
        },
    )
    def get(self, request: Request, slug: str) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        service_id = _parse_optional_uuid_query_param(
            request.query_params.get("service_id"),
            "service_id",
        )
        environment_id = _parse_optional_uuid_query_param(
            request.query_params.get("environment_id"),
            "environment_id",
        )
        include_inactive = request.query_params.get("include_inactive", "").lower() in {
            "1",
            "true",
            "yes",
        }
        credentials = list_ingestion_credentials(
            organization=org,
            actor=request.user,
            service_id=service_id,
            environment_id=environment_id,
            include_inactive=include_inactive,
        )
        paginator = StandardResultsSetPagination()
        page = paginator.paginate_queryset(credentials, request, view=self)
        serializer = IngestionCredentialSerializer(
            page if page is not None else credentials,
            many=True,
        )
        if page is not None:
            return paginator.get_paginated_response(serializer.data)
        return Response({"results": serializer.data}, status=status.HTTP_200_OK)

    @extend_schema(
        tags=["Telemetry Ingestion"],
        summary="Create an environment-scoped software ingestion credential",
        request=IngestionCredentialCreateSerializer,
        responses={
            201: IngestionCredentialSecretEnvelopeSerializer(),
            400: OpenApiResponse(description="Validation error."),
            403: OpenApiResponse(description="Permission denied."),
            404: OpenApiResponse(description="Organization, service, or environment not found."),
        },
    )
    def post(self, request: Request, slug: str) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        correlation_id = _get_correlation_id(request)

        # Enforce service/environment tenant resolution & authorization prior to full payload validation
        # when valid UUID targets are provided, failing closed on cross-tenant/unauthorized attempts.
        raw_service_id = request.data.get("service_id") if isinstance(request.data, dict) else None
        raw_environment_id = (
            request.data.get("environment_id") if isinstance(request.data, dict) else None
        )
        if isinstance(raw_service_id, str) and isinstance(raw_environment_id, str):
            try:
                parsed_service_id = uuid.UUID(raw_service_id.strip())
                parsed_env_id = uuid.UUID(raw_environment_id.strip())
            except ValueError:
                parsed_service_id = None
                parsed_env_id = None
            if parsed_service_id is not None and parsed_env_id is not None:
                assert_can_manage_ingestion_credential(
                    organization=org,
                    actor=request.user,
                    service_id=parsed_service_id,
                    environment_id=parsed_env_id,
                    correlation_id=correlation_id,
                )

        serializer = IngestionCredentialCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        validated = serializer.validated_data
        credential, raw_secret = create_ingestion_credential(
            organization=org,
            actor=request.user,
            service_id=validated["service_id"],
            environment_id=validated["environment_id"],
            name=validated["name"],
            source_type=validated.get(
                "source_type",
                IngestionCredential.SourceType.GENERIC_WEBHOOK,
            ),
            monitoring_module=validated.get(
                "monitoring_module",
                CanonicalModule.SOFTWARE,
            ),
            correlation_id=correlation_id,
        )
        return Response(
            {
                "credential": IngestionCredentialSerializer(credential).data,
                "secret": raw_secret,
                "warning": "Store this webhook secret securely now; it cannot be retrieved again.",
            },
            status=status.HTTP_201_CREATED,
        )


class IngestionCredentialRevokeView(APIView):
    """Revoke an active IngestionCredential immediately while preserving history."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Telemetry Ingestion"],
        summary="Revoke an ingestion credential",
        responses={
            200: IngestionCredentialSerializer(),
            400: OpenApiResponse(description="Credential already inactive."),
            403: OpenApiResponse(description="Permission denied."),
            404: OpenApiResponse(description="Organization or credential not found."),
        },
    )
    def post(self, request: Request, slug: str, credential_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        credential = revoke_ingestion_credential(
            organization=org,
            actor=request.user,
            credential_id=credential_id,
            correlation_id=_get_correlation_id(request),
        )
        return Response(
            {"credential": IngestionCredentialSerializer(credential).data},
            status=status.HTTP_200_OK,
        )


class IngestionCredentialRotateView(APIView):
    """Rotate an active IngestionCredential atomically and return new one-time secret."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Telemetry Ingestion"],
        summary="Rotate an ingestion credential",
        responses={
            201: IngestionCredentialSecretEnvelopeSerializer(),
            400: OpenApiResponse(description="Credential inactive or scope archived."),
            403: OpenApiResponse(description="Permission denied."),
            404: OpenApiResponse(description="Organization or credential not found."),
        },
    )
    def post(self, request: Request, slug: str, credential_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        credential, raw_secret = rotate_ingestion_credential(
            organization=org,
            actor=request.user,
            credential_id=credential_id,
            correlation_id=_get_correlation_id(request),
        )
        return Response(
            {
                "credential": IngestionCredentialSerializer(credential).data,
                "secret": raw_secret,
                "warning": "Store this rotated webhook secret securely now; the previous secret is inactive.",
            },
            status=status.HTTP_201_CREATED,
        )


class GenericTelemetryWebhookView(APIView):
    """Machine-facing generic software telemetry webhook endpoint."""

    authentication_classes: list[type] = []
    permission_classes = [AllowAny]
    throttle_classes = [TelemetryWebhookThrottle]

    def get_authenticate_header(self, request: Request) -> str:
        return 'Bearer realm="api"'

    @extend_schema(
        tags=["Telemetry Ingestion"],
        summary="Ingest structured software telemetry via authenticated generic webhook",
        responses={
            200: GenericWebhookResponseSerializer(),
            201: GenericWebhookResponseSerializer(),
            400: OpenApiResponse(description="Malformed JSON, invalid schema, or out-of-bounds timestamp."),
            401: OpenApiResponse(description="Missing, invalid, or revoked webhook credential."),
            403: OpenApiResponse(description="Machine policy denied ingestion (org/service/env/module gate)."),
            413: OpenApiResponse(description="Payload size exceeds limit."),
            415: OpenApiResponse(description="Content-Type must be application/json."),
            429: OpenApiResponse(description="Webhook rate limit exceeded."),
        },
    )
    def post(self, request: Request) -> Response:
        result = ingest_generic_webhook(
            headers=request.headers,
            content_type=request.META.get("CONTENT_TYPE", ""),
            raw_body=request.body,
            query_params=request.query_params,
        )
        payload = {
            "status": result.status,
            "deduplicated": result.deduplicated,
            "raw_record_id": result.raw_record.id,
            "log_event_id": result.log_event.id,
            "fingerprint": result.log_event.fingerprint,
            "service_id": result.log_event.service_id,
            "environment_id": result.log_event.environment_id,
            "event_type": result.log_event.event_type,
            "severity": result.log_event.severity,
            "occurred_at": result.log_event.occurred_at,
            "received_at": result.log_event.received_at,
        }
        return Response(
            GenericWebhookResponseSerializer(payload).data,
            status=status.HTTP_200_OK if result.deduplicated else status.HTTP_201_CREATED,
        )


def _parse_optional_iso_datetime(raw_value: str | None, param_name: str) -> datetime | None:
    if raw_value is None or not raw_value.strip():
        return None
    candidate = raw_value.strip()
    if candidate.endswith("Z"):
        candidate = candidate[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(candidate)
    except ValueError as exc:
        raise ValidationError({param_name: [f"Query parameter '{param_name}' must be ISO-8601."]}) from exc
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


def _parse_optional_limit(raw_value: str | None, default: int, maximum: int) -> int:
    if raw_value is None or not raw_value.strip():
        return default
    try:
        parsed = int(raw_value.strip())
    except ValueError as exc:
        raise ValidationError({"limit": ["Query parameter 'limit' must be an integer."]}) from exc
    if parsed < 1:
        raise ValidationError({"limit": ["Query parameter 'limit' must be >= 1."]})
    return min(parsed, maximum)


class LogEventListView(APIView):
    """List recent sanitized LogEvents authorized for actor in {slug}."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Telemetry Queries"],
        summary="List recent normalized logs for authorized services/environments",
        parameters=[
            OpenApiParameter(name="service_id", type=str, required=False),
            OpenApiParameter(name="environment_id", type=str, required=False),
            OpenApiParameter(name="severity", type=str, required=False),
            OpenApiParameter(name="event_type", type=str, required=False),
            OpenApiParameter(name="source", type=str, required=False),
            OpenApiParameter(name="trace_id", type=str, required=False),
            OpenApiParameter(name="request_id", type=str, required=False),
            OpenApiParameter(name="correlation_id", type=str, required=False),
            OpenApiParameter(name="attr_key", type=str, required=False),
            OpenApiParameter(name="attr_value", type=str, required=False),
            OpenApiParameter(name="search", type=str, required=False),
            OpenApiParameter(name="since", type=str, required=False),
            OpenApiParameter(name="until", type=str, required=False),
            OpenApiParameter(name="limit", type=int, required=False),
        ],
        responses={200: LogEventSerializer(many=True)},
    )
    def get(self, request: Request, slug: str) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        events = list_log_events(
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
            severity=request.query_params.get("severity"),
            event_type=request.query_params.get("event_type"),
            source=request.query_params.get("source"),
            trace_id=request.query_params.get("trace_id"),
            request_id=request.query_params.get("request_id"),
            correlation_id=request.query_params.get("correlation_id"),
            attr_key=request.query_params.get("attr_key"),
            attr_value=request.query_params.get("attr_value"),
            search=request.query_params.get("search"),
            since=_parse_optional_iso_datetime(request.query_params.get("since"), "since"),
            until=_parse_optional_iso_datetime(request.query_params.get("until"), "until"),
            limit=_parse_optional_limit(request.query_params.get("limit"), 200, 500),
        )
        paginator = StandardResultsSetPagination()
        page = paginator.paginate_queryset(events, request, view=self)
        serializer = LogEventSerializer(page if page is not None else events, many=True)
        if page is not None:
            return paginator.get_paginated_response(serializer.data)
        return Response({"results": serializer.data}, status=status.HTTP_200_OK)


class LogEventStreamView(APIView):
    """L0 deterministic historical pagination and best-effort insertion-ordered live-tail logs."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]
    throttle_classes = [TelemetryLogReadThrottle]

    @extend_schema(
        tags=["Telemetry Queries"],
        summary="Stream normalized logs via keyset history pagination or best-effort live tail",
        parameters=[
            OpenApiParameter(name="mode", type=str, required=False, description="'history' (default) or 'tail'"),
            OpenApiParameter(name="cursor", type=str, required=False),
            OpenApiParameter(name="service_id", type=str, required=False),
            OpenApiParameter(name="environment_id", type=str, required=False),
            OpenApiParameter(name="severity", type=str, required=False),
            OpenApiParameter(name="event_type", type=str, required=False),
            OpenApiParameter(name="source", type=str, required=False),
            OpenApiParameter(name="trace_id", type=str, required=False),
            OpenApiParameter(name="request_id", type=str, required=False),
            OpenApiParameter(name="correlation_id", type=str, required=False),
            OpenApiParameter(name="attr_key", type=str, required=False),
            OpenApiParameter(name="attr_value", type=str, required=False),
            OpenApiParameter(name="search", type=str, required=False),
            OpenApiParameter(name="since", type=str, required=False),
            OpenApiParameter(name="until", type=str, required=False),
            OpenApiParameter(name="limit", type=int, required=False),
        ],
        responses={
            200: OpenApiResponse(description="Cursor-paginated or live-tail sanitized log batch with freshness metadata."),
            400: OpenApiResponse(description="Invalid filter, cursor expired, or scope/mode/filter mismatch."),
            403: OpenApiResponse(description="Permission denied."),
            404: OpenApiResponse(description="Organization, service, or environment not found."),
            429: OpenApiResponse(description="Read throttle rate exceeded."),
        },
    )
    def get(self, request: Request, slug: str) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        result = stream_log_events(
            organization=org,
            actor=request.user,
            mode=request.query_params.get("mode") or "history",
            cursor=request.query_params.get("cursor") or None,
            service_id=_parse_optional_uuid_query_param(
                request.query_params.get("service_id"),
                "service_id",
            ),
            environment_id=_parse_optional_uuid_query_param(
                request.query_params.get("environment_id"),
                "environment_id",
            ),
            severity=request.query_params.get("severity"),
            event_type=request.query_params.get("event_type"),
            source=request.query_params.get("source"),
            trace_id=request.query_params.get("trace_id"),
            request_id=request.query_params.get("request_id"),
            correlation_id=request.query_params.get("correlation_id"),
            attr_key=request.query_params.get("attr_key"),
            attr_value=request.query_params.get("attr_value"),
            search=request.query_params.get("search"),
            since=_parse_optional_iso_datetime(request.query_params.get("since"), "since"),
            until=_parse_optional_iso_datetime(request.query_params.get("until"), "until"),
            limit=_parse_optional_limit(
                request.query_params.get("limit"),
                DEFAULT_STREAM_LIMIT,
                MAX_STREAM_LIMIT,
            ),
        )
        return Response(
            {
                "mode": result["mode"],
                "results": LogEventSerializer(result["events"], many=True).data,
                "next_cursor": result["next_cursor"],
                "tail_cursor": result["tail_cursor"],
                "has_more": result["has_more"],
                "truncated": result["truncated"],
                "tail_truncated": result["tail_truncated"],
                "tail_state": result["tail_state"],
                "backlog_remaining": result["backlog_remaining"],
                "backlog_pages_remaining": result["backlog_pages_remaining"],
                "scan_budget_exhausted": result["scan_budget_exhausted"],
                "scan_limit": result["scan_limit"],
                "data_completeness": result["data_completeness"],
                "overlap_seconds": result["overlap_seconds"],
                "delivery_semantics": result["delivery_semantics"],
                "delivery_note": result["delivery_note"],
                "freshness": result["freshness"],
                "retrieval_window": result["retrieval_window"],
                "cursor_state": result["cursor_state"],
                "request_id": _get_correlation_id(request) or None,
                "filters_applied": result["filters_applied"],
                "scope": result["scope"],
            },
            status=status.HTTP_200_OK,
        )


class MetricSeriesListView(APIView):
    """List normalized MetricSeries authorized for actor in {slug}."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Telemetry Queries"],
        summary="List normalized application metric series",
        parameters=[
            OpenApiParameter(name="service_id", type=str, required=False),
            OpenApiParameter(name="environment_id", type=str, required=False),
            OpenApiParameter(name="name", type=str, required=False),
            OpenApiParameter(name="metric_type", type=str, required=False),
            OpenApiParameter(name="search", type=str, required=False),
            OpenApiParameter(name="limit", type=int, required=False),
        ],
        responses={200: MetricSeriesSerializer(many=True)},
    )
    def get(self, request: Request, slug: str) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        series = list_metric_series(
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
            name=request.query_params.get("name"),
            metric_type=request.query_params.get("metric_type"),
            search=request.query_params.get("search"),
            limit=_parse_optional_limit(request.query_params.get("limit"), 200, 500),
        )
        paginator = StandardResultsSetPagination()
        page = paginator.paginate_queryset(series, request, view=self)
        serializer = MetricSeriesSerializer(page if page is not None else series, many=True)
        if page is not None:
            return paginator.get_paginated_response(serializer.data)
        return Response({"results": serializer.data}, status=status.HTTP_200_OK)


class MetricPointListView(APIView):
    """Retrieve bounded time-range MetricPoint samples for a MetricSeries."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Telemetry Queries"],
        summary="List metric data points for a series within a bounded time range",
        parameters=[
            OpenApiParameter(name="since", type=str, required=False),
            OpenApiParameter(name="until", type=str, required=False),
            OpenApiParameter(name="limit", type=int, required=False),
        ],
        responses={200: MetricPointSerializer(many=True)},
    )
    def get(self, request: Request, slug: str, series_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        series, points = list_metric_points(
            organization=org,
            actor=request.user,
            series_id=series_id,
            since=_parse_optional_iso_datetime(request.query_params.get("since"), "since"),
            until=_parse_optional_iso_datetime(request.query_params.get("until"), "until"),
            limit=_parse_optional_limit(request.query_params.get("limit"), 500, 1000),
        )
        return Response(
            {
                "series": MetricSeriesSerializer(series).data,
                "results": MetricPointSerializer(points, many=True).data,
            },
            status=status.HTTP_200_OK,
        )


def _parse_optional_non_negative_float(raw_value: str | None, param_name: str) -> float | None:
    if raw_value is None or not raw_value.strip():
        return None
    try:
        parsed = float(raw_value.strip())
    except ValueError as exc:
        raise ValidationError({param_name: [f"Query parameter '{param_name}' must be a number."]}) from exc
    if not math.isfinite(parsed) or parsed < 0:
        raise ValidationError(
            {param_name: [f"Query parameter '{param_name}' must be a finite number >= 0."]}
        )
    return parsed


class ObservabilityGoldenSignalsView(APIView):
    """Retrieve Golden Signals (Latency, Traffic, Error Rate, Saturation) for org or service."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Observability"],
        summary="Compute bounded Golden Signals for an organization or service",
    )
    def get(self, request: Request, slug: str, service_id: uuid.UUID | None = None) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        resolved_service_id = service_id or _parse_optional_uuid_query_param(
            request.query_params.get("service_id"),
            "service_id",
        )
        payload = get_golden_signals(
            organization=org,
            actor=request.user,
            service_id=resolved_service_id,
            environment_id=_parse_optional_uuid_query_param(
                request.query_params.get("environment_id"),
                "environment_id",
            ),
            range_key=request.query_params.get("range"),
            since=_parse_optional_iso_datetime(request.query_params.get("since"), "since"),
            until=_parse_optional_iso_datetime(request.query_params.get("until"), "until"),
        )
        return Response(payload, status=status.HTTP_200_OK)


class ServiceObservabilityWorkspaceView(APIView):
    """Unified single-service observability workspace (Golden Signals, anomalies, topology, SLOs, history)."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Observability"],
        summary="Retrieve unified observability workspace for a single service",
    )
    def get(self, request: Request, slug: str, service_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        payload = get_service_observability_workspace(
            organization=org,
            actor=request.user,
            service_id=service_id,
            environment_id=_parse_optional_uuid_query_param(
                request.query_params.get("environment_id"),
                "environment_id",
            ),
            range_key=request.query_params.get("range"),
            since=_parse_optional_iso_datetime(request.query_params.get("since"), "since"),
            until=_parse_optional_iso_datetime(request.query_params.get("until"), "until"),
        )
        return Response(payload, status=status.HTTP_200_OK)


class MetricsExplorerView(APIView):
    """Interactive time-bucketed metrics explorer with grouping and period comparison."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Observability"],
        summary="Explore aggregated time-bucketed application metrics",
    )
    def get(self, request: Request, slug: str) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        compare_raw = (request.query_params.get("compare") or "").strip().lower()
        compare_previous = compare_raw in {"previous_period", "true", "1", "yes"}
        payload = explore_metrics(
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
            series_id=_parse_optional_uuid_query_param(
                request.query_params.get("series_id"),
                "series_id",
            ),
            metric_name=request.query_params.get("metric_name"),
            aggregation=request.query_params.get("aggregation") or "avg",
            group_by=request.query_params.get("group_by") or "series",
            range_key=request.query_params.get("range"),
            since=_parse_optional_iso_datetime(request.query_params.get("since"), "since"),
            until=_parse_optional_iso_datetime(request.query_params.get("until"), "until"),
            compare_previous=compare_previous,
        )
        return Response(payload, status=status.HTTP_200_OK)


class LogIntelligenceView(APIView):
    """Enhanced log intelligence: severity distribution, error spikes, clustering, and alert/incident correlation."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Observability"],
        summary="Analyze logs with severity breakdown, error signatures, spike histogram, and correlations",
    )
    def get(self, request: Request, slug: str) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        payload = get_log_intelligence(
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
            severity=request.query_params.get("severity"),
            event_type=request.query_params.get("event_type"),
            source=request.query_params.get("source"),
            trace_id=request.query_params.get("trace_id"),
            search=request.query_params.get("search"),
            range_key=request.query_params.get("range"),
            since=_parse_optional_iso_datetime(request.query_params.get("since"), "since"),
            until=_parse_optional_iso_datetime(request.query_params.get("until"), "until"),
            limit=_parse_optional_limit(request.query_params.get("limit"), 100, 200),
        )
        return Response(payload, status=status.HTTP_200_OK)


class DistributedTraceListView(APIView):
    """List distributed traces from OTLP TraceSpans and trace-correlated LogEvents."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Observability"],
        summary="List distributed traces for authorized services/environments",
    )
    def get(self, request: Request, slug: str) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        raw_status = (request.query_params.get("status") or "").strip().lower() or None
        if raw_status is not None and raw_status not in {"error", "ok"}:
            raise ValidationError({"status": ["status must be 'error' or 'ok'."]})
        payload = list_traces(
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
            status_filter=raw_status,
            min_duration_ms=_parse_optional_non_negative_float(
                request.query_params.get("min_duration_ms"),
                "min_duration_ms",
            ),
            search=request.query_params.get("search"),
            range_key=request.query_params.get("range"),
            since=_parse_optional_iso_datetime(request.query_params.get("since"), "since"),
            until=_parse_optional_iso_datetime(request.query_params.get("until"), "until"),
            limit=_parse_optional_limit(request.query_params.get("limit"), 50, 100),
        )
        return Response(payload, status=status.HTTP_200_OK)


class DistributedTraceDetailView(APIView):
    """Inspect full parent/child span waterfall, service hops, correlated logs, alerts & incidents."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Observability"],
        summary="Retrieve distributed trace span waterfall and correlations",
    )
    def get(self, request: Request, slug: str, trace_id: str) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        payload = get_trace_detail(
            organization=org,
            actor=request.user,
            trace_id=trace_id,
            service_id=_parse_optional_uuid_query_param(
                request.query_params.get("service_id"),
                "service_id",
            ),
            environment_id=_parse_optional_uuid_query_param(
                request.query_params.get("environment_id"),
                "environment_id",
            ),
            request_id=request.query_params.get("request_id"),
            since=_parse_optional_iso_datetime(request.query_params.get("since"), "since"),
            until=_parse_optional_iso_datetime(request.query_params.get("until"), "until"),
        )
        return Response(payload, status=status.HTTP_200_OK)


class ObservabilityAnomaliesView(APIView):
    """Deterministic statistical anomaly detection over real time-bucketed telemetry."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Observability"],
        summary="Detect statistical telemetry anomalies (z-score, moving average, seasonal)",
    )
    def get(self, request: Request, slug: str) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        payload = detect_observability_anomalies(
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
            range_key=request.query_params.get("range"),
            since=_parse_optional_iso_datetime(request.query_params.get("since"), "since"),
            until=_parse_optional_iso_datetime(request.query_params.get("until"), "until"),
        )
        return Response(payload, status=status.HTTP_200_OK)
