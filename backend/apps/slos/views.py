"""Organization-scoped DRF views for Service Level Objectives & Error Budgets."""

from __future__ import annotations

import uuid

from django.http import HttpResponse
from drf_spectacular.utils import OpenApiParameter, OpenApiResponse, extend_schema
from rest_framework import status
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.permissions import IsEligibleAccount, IsVerifiedAccount
from apps.organizations.tenancy import resolve_organization_for_user
from apps.rbac.services import record_authorization_audit
from apps.slos.serializers import (
    SLOBulkEvaluateRequestSerializer,
    SLOCreateRequestSerializer,
    SLOUpdateRequestSerializer,
    serialize_slo_bundle,
)
from apps.slos.services import (
    archive_slo,
    build_slo_export_csv,
    bulk_evaluate_slos,
    create_slo,
    evaluate_slo,
    get_slo_detail,
    get_slo_intelligence_overview,
    get_slo_telemetry_capabilities,
    list_slos,
    update_slo,
)


def _parse_optional_uuid(raw_value: str | None, param_name: str) -> uuid.UUID | None:
    if raw_value is None or not raw_value.strip():
        return None
    try:
        return uuid.UUID(raw_value.strip())
    except ValueError as exc:
        raise ValidationError(
            {param_name: [f"Query parameter '{param_name}' must be a valid UUID."]}
        ) from exc


def _parse_required_uuid(raw_value: str | None, param_name: str) -> uuid.UUID:
    if raw_value is None or not raw_value.strip():
        raise ValidationError({param_name: [f"Query parameter '{param_name}' is required."]})
    try:
        return uuid.UUID(raw_value.strip())
    except ValueError as exc:
        raise ValidationError(
            {param_name: [f"Query parameter '{param_name}' must be a valid UUID."]}
        ) from exc


def _parse_bool_param(raw_value: str | None) -> bool:
    return (raw_value or "").strip().lower() in {"1", "true", "yes"}


class SLOListCreateView(APIView):
    """List or create Service Level Objectives within an organization."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["SLOs"],
        summary="List organization SLOs with latest evaluations",
        parameters=[
            OpenApiParameter(name="service_id", type=str, required=False),
            OpenApiParameter(name="environment_id", type=str, required=False),
            OpenApiParameter(name="sli_type", type=str, required=False),
            OpenApiParameter(name="include_archived", type=bool, required=False),
        ],
        responses={200: OpenApiResponse(description="List of SLO bundles")},
    )
    def get(self, request: Request, slug: str) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        bundles = list_slos(
            organization=org,
            actor=request.user,
            service_id=_parse_optional_uuid(request.query_params.get("service_id"), "service_id"),
            environment_id=_parse_optional_uuid(
                request.query_params.get("environment_id"), "environment_id"
            ),
            sli_type=request.query_params.get("sli_type"),
            include_archived=_parse_bool_param(request.query_params.get("include_archived")),
        )
        return Response(
            {"results": [serialize_slo_bundle(b) for b in bundles]},
            status=status.HTTP_200_OK,
        )

    @extend_schema(
        tags=["SLOs"],
        summary="Create a new Service Level Objective",
        request=SLOCreateRequestSerializer,
        responses={201: OpenApiResponse(description="Created SLO bundle")},
    )
    def post(self, request: Request, slug: str) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        serializer = SLOCreateRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        bundle = create_slo(
            organization=org,
            actor=request.user,
            service_id=data["service_id"],
            environment_id=data.get("environment_id"),
            name=data["name"],
            description=data.get("description", ""),
            sli_type=data["sli_type"],
            target_pct=data["target_pct"],
            window_days=data["window_days"],
            evaluation_config=data.get("evaluation_config") or {},
            correlation_id=(request.headers.get("X-Correlation-ID") or "").strip()[:128],
        )
        return Response(serialize_slo_bundle(bundle), status=status.HTTP_201_CREATED)


class SLOIntelligenceOverviewView(APIView):
    """Organization-wide SLO & Reliability Intelligence report."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["SLOs"],
        summary="Get organization SLO reliability intelligence, exhaustion forecasts, and risk triage queue",
        parameters=[
            OpenApiParameter(name="service_id", type=str, required=False),
            OpenApiParameter(name="environment_id", type=str, required=False),
            OpenApiParameter(name="sli_type", type=str, required=False),
            OpenApiParameter(name="include_archived", type=bool, required=False),
            OpenApiParameter(name="stale_minutes", type=int, required=False),
        ],
        responses={200: OpenApiResponse(description="SLO reliability intelligence report")},
    )
    def get(self, request: Request, slug: str) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        raw_stale = request.query_params.get("stale_minutes")
        stale_minutes = 60
        if raw_stale is not None and raw_stale.strip():
            try:
                stale_minutes = int(raw_stale.strip())
            except ValueError as exc:
                raise ValidationError(
                    {"stale_minutes": ["stale_minutes must be an integer between 5 and 1440."]}
                ) from exc
            if stale_minutes < 5 or stale_minutes > 1440:
                raise ValidationError(
                    {"stale_minutes": ["stale_minutes must be between 5 and 1440."]}
                )

        report = get_slo_intelligence_overview(
            organization=org,
            actor=request.user,
            service_id=_parse_optional_uuid(request.query_params.get("service_id"), "service_id"),
            environment_id=_parse_optional_uuid(
                request.query_params.get("environment_id"), "environment_id"
            ),
            sli_type=request.query_params.get("sli_type"),
            include_archived=_parse_bool_param(request.query_params.get("include_archived")),
            stale_after_minutes=stale_minutes,
        )
        return Response(report, status=status.HTTP_200_OK)


class SLOBulkEvaluateView(APIView):
    """Evaluate active permitted SLOs in bulk."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["SLOs"],
        summary="Bulk evaluate active SLOs within permitted scope",
        request=SLOBulkEvaluateRequestSerializer,
        responses={200: OpenApiResponse(description="Bulk evaluation summary and results")},
    )
    def post(self, request: Request, slug: str) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        serializer = SLOBulkEvaluateRequestSerializer(data=request.data or {})
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        outcome = bulk_evaluate_slos(
            organization=org,
            actor=request.user,
            service_id=data.get("service_id"),
            environment_id=data.get("environment_id"),
            stale_only=bool(data.get("stale_only", False)),
            stale_minutes=int(data.get("stale_minutes", 60)),
            correlation_id=(request.headers.get("X-Correlation-ID") or "").strip()[:128],
        )
        return Response(
            {
                "evaluated_at": outcome["evaluated_at"],
                "evaluated_count": outcome["evaluated_count"],
                "skipped_count": outcome["skipped_count"],
                "results": [serialize_slo_bundle(b) for b in outcome["results"]],
                "skipped": outcome["skipped"],
            },
            status=status.HTTP_200_OK,
        )


class SLOTelemetryCapabilitiesView(APIView):
    """Inspect real telemetry capabilities (metrics/logs) for an SLO target service scope."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["SLOs"],
        summary="Inspect available telemetry signals for SLO configuration",
        parameters=[
            OpenApiParameter(name="service_id", type=str, required=True),
            OpenApiParameter(name="environment_id", type=str, required=False),
        ],
        responses={200: OpenApiResponse(description="Telemetry capability inventory")},
    )
    def get(self, request: Request, slug: str) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        service_id = _parse_required_uuid(request.query_params.get("service_id"), "service_id")
        env_id = _parse_optional_uuid(request.query_params.get("environment_id"), "environment_id")
        capabilities = get_slo_telemetry_capabilities(
            organization=org,
            actor=request.user,
            service_id=service_id,
            environment_id=env_id,
        )
        return Response(capabilities, status=status.HTTP_200_OK)


class SLODetailView(APIView):
    """Retrieve or update a single Service Level Objective."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["SLOs"],
        summary="Get SLO detail and evaluation history",
        responses={200: OpenApiResponse(description="SLO detail bundle")},
    )
    def get(self, request: Request, slug: str, slo_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        bundle = get_slo_detail(organization=org, actor=request.user, slo_id=slo_id)
        return Response(serialize_slo_bundle(bundle), status=status.HTTP_200_OK)

    @extend_schema(
        tags=["SLOs"],
        summary="Update an active Service Level Objective",
        request=SLOUpdateRequestSerializer,
        responses={200: OpenApiResponse(description="Updated SLO bundle")},
    )
    def patch(self, request: Request, slug: str, slo_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        serializer = SLOUpdateRequestSerializer(data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        bundle = update_slo(
            organization=org,
            actor=request.user,
            slo_id=slo_id,
            name=data.get("name"),
            description=data.get("description"),
            target_pct=data.get("target_pct"),
            window_days=data.get("window_days"),
            evaluation_config=data.get("evaluation_config"),
            correlation_id=(request.headers.get("X-Correlation-ID") or "").strip()[:128],
        )
        return Response(serialize_slo_bundle(bundle), status=status.HTTP_200_OK)


class SLOArchiveView(APIView):
    """Archive an active Service Level Objective (hard deletion is blocked)."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["SLOs"],
        summary="Archive an SLO and disable its backing alert rule",
        responses={200: OpenApiResponse(description="Archived SLO bundle")},
    )
    def post(self, request: Request, slug: str, slo_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        bundle = archive_slo(
            organization=org,
            actor=request.user,
            slo_id=slo_id,
            correlation_id=(request.headers.get("X-Correlation-ID") or "").strip()[:128],
        )
        return Response(serialize_slo_bundle(bundle), status=status.HTTP_200_OK)


class SLOEvaluateView(APIView):
    """Trigger deterministic SLO evaluation and alert/incident correlation."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["SLOs"],
        summary="Evaluate an active SLO against current telemetry",
        responses={200: OpenApiResponse(description="Updated SLO bundle with new snapshot")},
    )
    def post(self, request: Request, slug: str, slo_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        bundle = evaluate_slo(
            organization=org,
            actor=request.user,
            slo_id=slo_id,
            correlation_id=(request.headers.get("X-Correlation-ID") or "").strip()[:128],
        )
        return Response(serialize_slo_bundle(bundle), status=status.HTTP_200_OK)


class SLOExportView(APIView):
    """Export SLO compliance report and daily error budget trend as CSV or JSON."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["SLOs"],
        summary="Export SLO compliance report (CSV or JSON)",
        parameters=[OpenApiParameter(name="export_format", type=str, required=False)],
        responses={200: OpenApiResponse(description="CSV or JSON SLO export")},
    )
    def get(self, request: Request, slug: str, slo_id: uuid.UUID) -> HttpResponse | Response:
        org, membership = resolve_organization_for_user(user=request.user, slug=slug)
        export_format = (request.query_params.get("export_format") or "csv").strip().lower()
        if export_format not in {"csv", "json"}:
            raise ValidationError(
                {"export_format": ["Unsupported export_format. Choose 'csv' or 'json'."]}
            )

        bundle = get_slo_detail(organization=org, actor=request.user, slo_id=slo_id)
        serialized = serialize_slo_bundle(bundle)

        record_authorization_audit(
            organization=org,
            actor=request.user,
            action="slo.exported",
            target_type="slo",
            target_id=slo_id,
            metadata={
                "export_format": export_format,
                "actor_membership_id": str(membership.id),
            },
            correlation_id=(request.headers.get("X-Correlation-ID") or "").strip()[:128],
        )

        if export_format == "json":
            return Response(serialized, status=status.HTTP_200_OK)

        csv_body = build_slo_export_csv(serialized)
        response = HttpResponse(csv_body, content_type="text/csv; charset=utf-8")
        response["Content-Disposition"] = (
            f'attachment; filename="{org.slug}-slo-{str(slo_id)[:8]}.csv"'
        )
        return response
