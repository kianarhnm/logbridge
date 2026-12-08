"""Organization-scoped DRF views for Operational Intelligence & Analytics."""

from __future__ import annotations

import uuid
from datetime import datetime

from django.http import HttpResponse
from django.utils.dateparse import parse_datetime
from drf_spectacular.utils import OpenApiParameter, OpenApiResponse, extend_schema
from rest_framework import status
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.permissions import IsEligibleAccount, IsVerifiedAccount
from apps.analytics.serializers import AnalyticsOverviewResponseSerializer
from apps.analytics.services import (
    build_analytics_export_csv,
    get_organization_analytics_overview,
)
from apps.organizations.tenancy import resolve_organization_for_user
from apps.rbac.services import record_authorization_audit


def _parse_optional_uuid(raw_value: str | None, param_name: str) -> uuid.UUID | None:
    if raw_value is None or not raw_value.strip():
        return None
    try:
        return uuid.UUID(raw_value.strip())
    except ValueError as exc:
        raise ValidationError(
            {param_name: [f"Query parameter '{param_name}' must be a valid UUID."]}
        ) from exc


def _parse_optional_datetime(raw_value: str | None, param_name: str) -> datetime | None:
    if raw_value is None or not raw_value.strip():
        return None
    parsed = parse_datetime(raw_value.strip())
    if parsed is None:
        raise ValidationError(
            {param_name: [f"Query parameter '{param_name}' must be a valid ISO-8601 datetime."]}
        )
    return parsed


class OrganizationAnalyticsOverviewView(APIView):
    """Return deterministic Operational Intelligence overview for an organization."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Analytics"],
        summary="Get organization operational intelligence overview",
        parameters=[
            OpenApiParameter(name="range", type=str, required=False),
            OpenApiParameter(name="since", type=str, required=False),
            OpenApiParameter(name="until", type=str, required=False),
            OpenApiParameter(name="monitoring_module", type=str, required=False),
            OpenApiParameter(name="service_id", type=str, required=False),
        ],
        responses={200: AnalyticsOverviewResponseSerializer},
    )
    def get(self, request: Request, slug: str) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        overview = get_organization_analytics_overview(
            organization=org,
            actor=request.user,
            range_key=request.query_params.get("range"),
            since=_parse_optional_datetime(request.query_params.get("since"), "since"),
            until=_parse_optional_datetime(request.query_params.get("until"), "until"),
            monitoring_module=request.query_params.get("monitoring_module"),
            service_id=_parse_optional_uuid(request.query_params.get("service_id"), "service_id"),
            require_export_permission=False,
        )
        return Response(overview, status=status.HTTP_200_OK)


class OrganizationAnalyticsExportView(APIView):
    """Export deterministic organization analytics overview as CSV or JSON."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Analytics"],
        summary="Export organization operational intelligence report",
        parameters=[
            OpenApiParameter(name="export_format", type=str, required=False),
            OpenApiParameter(name="range", type=str, required=False),
            OpenApiParameter(name="since", type=str, required=False),
            OpenApiParameter(name="until", type=str, required=False),
            OpenApiParameter(name="monitoring_module", type=str, required=False),
            OpenApiParameter(name="service_id", type=str, required=False),
        ],
        responses={200: OpenApiResponse(description="CSV or JSON analytics export")},
    )
    def get(self, request: Request, slug: str) -> HttpResponse | Response:
        org, membership = resolve_organization_for_user(user=request.user, slug=slug)
        export_format = (request.query_params.get("export_format") or "csv").strip().lower()
        if export_format not in {"csv", "json"}:
            raise ValidationError(
                {"export_format": ["Unsupported export_format. Choose 'csv' or 'json'."]}
            )

        overview = get_organization_analytics_overview(
            organization=org,
            actor=request.user,
            range_key=request.query_params.get("range"),
            since=_parse_optional_datetime(request.query_params.get("since"), "since"),
            until=_parse_optional_datetime(request.query_params.get("until"), "until"),
            monitoring_module=request.query_params.get("monitoring_module"),
            service_id=_parse_optional_uuid(request.query_params.get("service_id"), "service_id"),
            require_export_permission=True,
        )

        record_authorization_audit(
            organization=org,
            actor=request.user,
            action="analytics.exported",
            target_type="organization",
            target_id=org.id,
            metadata={
                "export_format": export_format,
                "range": overview["window"]["range"],
                "monitoring_module": overview["window"]["monitoring_module"],
                "actor_membership_id": str(membership.id),
            },
            correlation_id=(request.headers.get("X-Correlation-ID") or "").strip()[:128],
        )

        if export_format == "json":
            return Response(overview, status=status.HTTP_200_OK)

        csv_body = build_analytics_export_csv(overview)
        response = HttpResponse(csv_body, content_type="text/csv; charset=utf-8")
        response["Content-Disposition"] = (
            f'attachment; filename="{org.slug}-analytics-{overview["window"]["range"]}.csv"'
        )
        return response
