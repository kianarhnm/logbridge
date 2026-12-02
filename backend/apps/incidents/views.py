"""Organization-scoped DRF views for Incident Management."""

from __future__ import annotations

import uuid

from django.utils.dateparse import parse_datetime
from drf_spectacular.utils import OpenApiParameter, OpenApiResponse, extend_schema
from rest_framework import status
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.permissions import IsEligibleAccount, IsVerifiedAccount
from apps.alerts.serializers import AlertSerializer
from apps.core.pagination import StandardResultsSetPagination
from apps.incidents.serializers import (
    IncidentAssignSerializer,
    IncidentCreateSerializer,
    IncidentNoteActionSerializer,
    IncidentResolveSerializer,
    IncidentSerializer,
    IncidentSeveritySerializer,
    IncidentTimelineEventSerializer,
    IncidentTimelineNoteCreateSerializer,
    IncidentUpdateSerializer,
)
from apps.incidents.services import (
    acknowledge_incident,
    add_incident_note,
    assert_can_create_incident,
    assign_incident,
    close_incident,
    create_incident,
    get_incident,
    get_incident_evidence_and_health_context,
    list_incident_alerts,
    list_incident_timeline,
    list_incidents,
    resolve_incident,
    start_investigation,
    update_incident_metadata,
    update_incident_severity,
)
from apps.organizations.tenancy import resolve_organization_for_user
from apps.telemetry.serializers import (
    LogEventSerializer,
    MetricPointSerializer,
    MetricSeriesSerializer,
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
        raise ValidationError(
            {param_name: [f"Query parameter '{param_name}' must be a valid UUID."]}
        ) from exc


def _parse_optional_datetime_query_param(raw_value: str | None, param_name: str):
    if raw_value is None or not raw_value.strip():
        return None
    parsed = parse_datetime(raw_value.strip())
    if parsed is None:
        raise ValidationError(
            {param_name: [f"Query parameter '{param_name}' must be a valid ISO-8601 datetime."]}
        )
    return parsed


class IncidentListCreateView(APIView):
    """List authorized Incidents or create a new Incident inside {slug}."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Incidents"],
        summary="List incidents in organization",
        parameters=[
            OpenApiParameter(name="service_id", type=str, required=False),
            OpenApiParameter(name="environment_id", type=str, required=False),
            OpenApiParameter(name="monitoring_module", type=str, required=False),
            OpenApiParameter(name="status", type=str, required=False),
            OpenApiParameter(name="severity", type=str, required=False),
            OpenApiParameter(name="assignee_membership_id", type=str, required=False),
            OpenApiParameter(name="search", type=str, required=False),
            OpenApiParameter(name="since", type=str, required=False),
            OpenApiParameter(name="until", type=str, required=False),
            OpenApiParameter(name="ordering", type=str, required=False),
        ],
        responses={200: IncidentSerializer(many=True)},
    )
    def get(self, request: Request, slug: str) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        incidents = list_incidents(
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
            monitoring_module=request.query_params.get("monitoring_module"),
            status_filter=request.query_params.get("status"),
            severity=request.query_params.get("severity"),
            assignee_membership_id=_parse_optional_uuid_query_param(
                request.query_params.get("assignee_membership_id"),
                "assignee_membership_id",
            ),
            search=request.query_params.get("search"),
            since=_parse_optional_datetime_query_param(
                request.query_params.get("since"),
                "since",
            ),
            until=_parse_optional_datetime_query_param(
                request.query_params.get("until"),
                "until",
            ),
            ordering=request.query_params.get("ordering"),
        )
        paginator = StandardResultsSetPagination()
        page = paginator.paginate_queryset(incidents, request, view=self)
        serializer = IncidentSerializer(page if page is not None else incidents, many=True)
        if page is not None:
            return paginator.get_paginated_response(serializer.data)
        return Response({"results": serializer.data}, status=status.HTTP_200_OK)

    @extend_schema(
        tags=["Incidents"],
        summary="Create an incident",
        request=IncidentCreateSerializer,
        responses={
            201: IncidentSerializer(),
            400: OpenApiResponse(description="Validation error."),
            403: OpenApiResponse(description="Permission denied."),
            404: OpenApiResponse(description="Organization, service, or environment not found."),
        },
    )
    def post(self, request: Request, slug: str) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        correlation_id = _get_correlation_id(request)

        if isinstance(request.data, dict):
            raw_service_id = request.data.get("service_id")
            raw_env_id = request.data.get("environment_id")
            if isinstance(raw_service_id, str):
                try:
                    parsed_service_id = uuid.UUID(raw_service_id.strip())
                except ValueError:
                    parsed_service_id = None
                if parsed_service_id is not None:
                    try:
                        parsed_env_id = (
                            uuid.UUID(raw_env_id.strip())
                            if isinstance(raw_env_id, str) and raw_env_id.strip()
                            else None
                        )
                    except ValueError:
                        parsed_env_id = None
                    assert_can_create_incident(
                        organization=org,
                        actor=request.user,
                        service_id=parsed_service_id,
                        environment_id=parsed_env_id,
                        correlation_id=correlation_id,
                    )

        serializer = IncidentCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        incident = create_incident(
            organization=org,
            actor=request.user,
            correlation_id=correlation_id,
            **serializer.validated_data,
        )
        return Response(
            {"incident": IncidentSerializer(incident).data},
            status=status.HTTP_201_CREATED,
        )


class IncidentDetailView(APIView):
    """Retrieve or safely update metadata (title/description) of a single Incident."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Incidents"],
        summary="Retrieve incident detail",
        responses={200: IncidentSerializer()},
    )
    def get(self, request: Request, slug: str, incident_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        incident = get_incident(
            organization=org,
            actor=request.user,
            incident_id=incident_id,
        )
        return Response({"incident": IncidentSerializer(incident).data}, status=status.HTTP_200_OK)

    @extend_schema(
        tags=["Incidents"],
        summary="Update incident metadata",
        request=IncidentUpdateSerializer,
        responses={200: IncidentSerializer()},
    )
    def patch(self, request: Request, slug: str, incident_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        get_incident(organization=org, actor=request.user, incident_id=incident_id)
        serializer = IncidentUpdateSerializer(data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        incident = update_incident_metadata(
            organization=org,
            actor=request.user,
            incident_id=incident_id,
            data=serializer.validated_data,
            correlation_id=_get_correlation_id(request),
        )
        return Response({"incident": IncidentSerializer(incident).data}, status=status.HTTP_200_OK)


class IncidentTimelineView(APIView):
    """Retrieve chronological audit timeline for an Incident."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Incidents"],
        summary="List incident timeline events",
        responses={200: IncidentTimelineEventSerializer(many=True)},
    )
    def get(self, request: Request, slug: str, incident_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        events = list_incident_timeline(
            organization=org,
            actor=request.user,
            incident_id=incident_id,
        )
        return Response(
            {"results": IncidentTimelineEventSerializer(events, many=True).data},
            status=status.HTTP_200_OK,
        )


class IncidentAlertsView(APIView):
    """Retrieve correlated Alerts linked to an Incident."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Incidents"],
        summary="List alerts correlated to incident",
        responses={200: AlertSerializer(many=True)},
    )
    def get(self, request: Request, slug: str, incident_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        alerts = list_incident_alerts(
            organization=org,
            actor=request.user,
            incident_id=incident_id,
        )
        return Response(
            {"results": AlertSerializer(alerts, many=True).data},
            status=status.HTTP_200_OK,
        )


class IncidentEvidenceView(APIView):
    """Retrieve sanitized telemetry evidence and Service health/dependency context."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Incidents"],
        summary="Retrieve incident evidence and service health context",
    )
    def get(self, request: Request, slug: str, incident_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        context = get_incident_evidence_and_health_context(
            organization=org,
            actor=request.user,
            incident_id=incident_id,
        )
        return Response(
            {
                "incident_id": str(context["incident"].id),
                "log_events": LogEventSerializer(context["log_events"], many=True).data,
                "metric_series": [
                    {
                        "series": MetricSeriesSerializer(item["series"]).data,
                        "recent_points": MetricPointSerializer(item["recent_points"], many=True).data,
                    }
                    for item in context["metric_series"]
                ],
                "service_health": context["service_health"],
            },
            status=status.HTTP_200_OK,
        )


class IncidentAcknowledgeView(APIView):
    """Acknowledge an OPEN Incident."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(tags=["Incidents"], summary="Acknowledge incident", request=IncidentNoteActionSerializer)
    def post(self, request: Request, slug: str, incident_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        serializer = IncidentNoteActionSerializer(data=request.data or {})
        serializer.is_valid(raise_exception=True)
        incident = acknowledge_incident(
            organization=org,
            actor=request.user,
            incident_id=incident_id,
            note=serializer.validated_data.get("note", ""),
            correlation_id=_get_correlation_id(request),
        )
        return Response({"incident": IncidentSerializer(incident).data}, status=status.HTTP_200_OK)


class IncidentInvestigateView(APIView):
    """Start active investigation on an OPEN or ACKNOWLEDGED Incident."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(tags=["Incidents"], summary="Start incident investigation", request=IncidentNoteActionSerializer)
    def post(self, request: Request, slug: str, incident_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        serializer = IncidentNoteActionSerializer(data=request.data or {})
        serializer.is_valid(raise_exception=True)
        incident = start_investigation(
            organization=org,
            actor=request.user,
            incident_id=incident_id,
            note=serializer.validated_data.get("note", ""),
            correlation_id=_get_correlation_id(request),
        )
        return Response({"incident": IncidentSerializer(incident).data}, status=status.HTTP_200_OK)


class IncidentAssignView(APIView):
    """Assign or unassign an active Incident to a verified member with scope access."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(tags=["Incidents"], summary="Assign incident", request=IncidentAssignSerializer)
    def post(self, request: Request, slug: str, incident_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        serializer = IncidentAssignSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        incident = assign_incident(
            organization=org,
            actor=request.user,
            incident_id=incident_id,
            assigned_membership_id=serializer.validated_data["assigned_membership_id"],
            correlation_id=_get_correlation_id(request),
        )
        return Response({"incident": IncidentSerializer(incident).data}, status=status.HTTP_200_OK)


class IncidentSeverityView(APIView):
    """Update severity of an active Incident."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(tags=["Incidents"], summary="Change incident severity", request=IncidentSeveritySerializer)
    def post(self, request: Request, slug: str, incident_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        serializer = IncidentSeveritySerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        incident = update_incident_severity(
            organization=org,
            actor=request.user,
            incident_id=incident_id,
            severity=serializer.validated_data["severity"],
            reason=serializer.validated_data.get("reason", ""),
            correlation_id=_get_correlation_id(request),
        )
        return Response({"incident": IncidentSerializer(incident).data}, status=status.HTTP_200_OK)


class IncidentNotesCreateView(APIView):
    """Append an operational investigation note to an unclosed Incident."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(tags=["Incidents"], summary="Add incident timeline note", request=IncidentTimelineNoteCreateSerializer)
    def post(self, request: Request, slug: str, incident_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        serializer = IncidentTimelineNoteCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        event = add_incident_note(
            organization=org,
            actor=request.user,
            incident_id=incident_id,
            note=serializer.validated_data["note"],
            correlation_id=_get_correlation_id(request),
        )
        return Response(
            {"timeline_event": IncidentTimelineEventSerializer(event).data},
            status=status.HTTP_201_CREATED,
        )


class IncidentResolveView(APIView):
    """Resolve an active Incident with an explicit resolution summary."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(tags=["Incidents"], summary="Resolve incident", request=IncidentResolveSerializer)
    def post(self, request: Request, slug: str, incident_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        serializer = IncidentResolveSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        incident = resolve_incident(
            organization=org,
            actor=request.user,
            incident_id=incident_id,
            resolution_summary=serializer.validated_data["resolution_summary"],
            correlation_id=_get_correlation_id(request),
        )
        return Response({"incident": IncidentSerializer(incident).data}, status=status.HTTP_200_OK)


class IncidentCloseView(APIView):
    """Close a RESOLVED Incident permanently."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(tags=["Incidents"], summary="Close resolved incident", request=IncidentNoteActionSerializer)
    def post(self, request: Request, slug: str, incident_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        serializer = IncidentNoteActionSerializer(data=request.data or {})
        serializer.is_valid(raise_exception=True)
        incident = close_incident(
            organization=org,
            actor=request.user,
            incident_id=incident_id,
            note=serializer.validated_data.get("note", ""),
            correlation_id=_get_correlation_id(request),
        )
        return Response({"incident": IncidentSerializer(incident).data}, status=status.HTTP_200_OK)
