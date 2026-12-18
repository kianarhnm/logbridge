"""Organization-scoped DRF views for Change Impact Analysis."""

from __future__ import annotations

import uuid
from datetime import datetime

from django.utils.dateparse import parse_datetime
from drf_spectacular.utils import OpenApiParameter, OpenApiResponse, extend_schema
from rest_framework import status
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.permissions import IsEligibleAccount, IsVerifiedAccount
from apps.changes.engine import filter_analysis_for_actor
from apps.changes.serializers import (
    ChangeEventCreateSerializer,
    ChangeEventUpdateSerializer,
    ChangeImpactAnalyzeRequestSerializer,
    ChangeIncidentLinkCreateSerializer,
    serialize_change_detail,
    serialize_change_summary,
    serialize_incident_link,
    serialize_incident_related_change,
)
from apps.changes.services import (
    DEFAULT_INCIDENT_CHANGE_WINDOW_HOURS,
    create_change_event,
    get_change_analysis,
    get_change_event,
    link_incident_to_change,
    list_change_analyses,
    list_change_events,
    list_change_incidents,
    list_incident_related_changes,
    run_change_impact_analysis,
    unlink_incident_from_change,
    update_change_event,
)
from apps.core.pagination import StandardResultsSetPagination
from apps.organizations.tenancy import resolve_organization_for_user


def _get_correlation_id(request: Request) -> str:
    return (
        request.headers.get("X-Correlation-ID")
        or request.headers.get("X-Request-ID")
        or ""
    ).strip()[:128]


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


def _parse_optional_bool(raw_value: str | None, param_name: str, default: bool = False) -> bool:
    if raw_value is None or not raw_value.strip():
        return default
    cleaned = raw_value.strip().lower()
    if cleaned in {"1", "true", "yes"}:
        return True
    if cleaned in {"0", "false", "no"}:
        return False
    raise ValidationError(
        {param_name: [f"Query parameter '{param_name}' must be a boolean ('true' or 'false')."]}
    )


def _parse_optional_int(raw_value: str | None, param_name: str, default: int) -> int:
    if raw_value is None or not raw_value.strip():
        return default
    cleaned = raw_value.strip()
    try:
        return int(cleaned)
    except ValueError as exc:
        raise ValidationError(
            {param_name: [f"Query parameter '{param_name}' must be a valid integer."]}
        ) from exc


class ChangeEventListCreateView(APIView):
    """List or register operational change events within an organization."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Changes"],
        summary="List change events in organization",
        parameters=[
            OpenApiParameter(name="search", type=str, required=False),
            OpenApiParameter(name="change_type", type=str, required=False),
            OpenApiParameter(name="status", type=str, required=False),
            OpenApiParameter(name="service_id", type=str, required=False),
            OpenApiParameter(name="environment_id", type=str, required=False),
            OpenApiParameter(name="environment_type", type=str, required=False),
            OpenApiParameter(name="range", type=str, required=False),
            OpenApiParameter(name="since", type=str, required=False),
            OpenApiParameter(name="until", type=str, required=False),
        ],
        responses={200: OpenApiResponse(description="Paginated list of change events")},
    )
    def get(self, request: Request, slug: str) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        changes = list_change_events(
            organization=org,
            actor=request.user,
            search=request.query_params.get("search"),
            change_type=request.query_params.get("change_type"),
            status_filter=request.query_params.get("status"),
            service_id=_parse_optional_uuid(request.query_params.get("service_id"), "service_id"),
            environment_id=_parse_optional_uuid(
                request.query_params.get("environment_id"),
                "environment_id",
            ),
            environment_type=request.query_params.get("environment_type"),
            range_key=request.query_params.get("range"),
            since=_parse_optional_datetime(request.query_params.get("since"), "since"),
            until=_parse_optional_datetime(request.query_params.get("until"), "until"),
        )
        paginator = StandardResultsSetPagination()
        page = paginator.paginate_queryset(changes, request, view=self)
        serialized = [
            serialize_change_summary(change=item, organization=org, actor=request.user)
            for item in (page if page is not None else changes)
        ]
        if page is not None:
            return paginator.get_paginated_response(serialized)
        return Response({"results": serialized}, status=status.HTTP_200_OK)

    @extend_schema(
        tags=["Changes"],
        summary="Register a new change event",
        request=ChangeEventCreateSerializer,
        responses={201: OpenApiResponse(description="Created change event detail")},
    )
    def post(self, request: Request, slug: str) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        serializer = ChangeEventCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        change = create_change_event(
            organization=org,
            actor=request.user,
            title=data["title"],
            description=data.get("description", ""),
            change_type=data["change_type"],
            status_value=data.get("status", "completed"),
            environment_type=data.get("environment_type", ""),
            started_at=data["started_at"],
            completed_at=data.get("completed_at"),
            initiator_membership_id=data.get("initiator_membership_id"),
            initiator_label=data.get("initiator_label", ""),
            release_identifier=data.get("release_identifier", ""),
            rollback_plan=data.get("rollback_plan", ""),
            rollback_reference=data.get("rollback_reference", ""),
            rolled_back_at=data.get("rolled_back_at"),
            metadata=data.get("metadata") or {},
            affected_services=data["affected_services"],
            auto_analyze=data.get("auto_analyze", True),
            baseline_window_minutes=data.get("baseline_window_minutes", 60),
            post_window_minutes=data.get("post_window_minutes", 60),
            correlation_id=_get_correlation_id(request),
        )
        return Response(
            serialize_change_detail(change=change, organization=org, actor=request.user),
            status=status.HTTP_201_CREATED,
        )


class ChangeEventDetailView(APIView):
    """Retrieve or update an individual change event."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Changes"],
        summary="Get change event detail",
        responses={200: OpenApiResponse(description="Change event detail")},
    )
    def get(self, request: Request, slug: str, change_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        change = get_change_event(
            organization=org,
            actor=request.user,
            change_id=change_id,
            correlation_id=_get_correlation_id(request),
        )
        return Response(
            serialize_change_detail(change=change, organization=org, actor=request.user),
            status=status.HTTP_200_OK,
        )

    @extend_schema(
        tags=["Changes"],
        summary="Update change event",
        request=ChangeEventUpdateSerializer,
        responses={200: OpenApiResponse(description="Updated change event detail")},
    )
    def patch(self, request: Request, slug: str, change_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        serializer = ChangeEventUpdateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        change = update_change_event(
            organization=org,
            actor=request.user,
            change_id=change_id,
            data=serializer.validated_data,
            correlation_id=_get_correlation_id(request),
        )
        return Response(
            serialize_change_detail(change=change, organization=org, actor=request.user),
            status=status.HTTP_200_OK,
        )


class ChangeImpactAnalyzeView(APIView):
    """Run and persist a new deterministic impact analysis snapshot for a change event."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Changes"],
        summary="Run change impact analysis",
        request=ChangeImpactAnalyzeRequestSerializer,
        responses={201: OpenApiResponse(description="Persisted impact analysis snapshot")},
    )
    def post(self, request: Request, slug: str, change_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        serializer = ChangeImpactAnalyzeRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        result = run_change_impact_analysis(
            organization=org,
            actor=request.user,
            change_id=change_id,
            baseline_window_minutes=data.get("baseline_window_minutes", 60),
            post_window_minutes=data.get("post_window_minutes", 60),
            max_depth=data.get("max_depth", 3),
            correlation_id=_get_correlation_id(request),
        )
        return Response(result, status=status.HTTP_201_CREATED)


class ChangeImpactAnalysisListView(APIView):
    """List retained historical impact analysis snapshots for a change event."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Changes"],
        summary="List historical impact analyses for a change event",
        responses={200: OpenApiResponse(description="Paginated impact analysis history")},
    )
    def get(self, request: Request, slug: str, change_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        analyses = list_change_analyses(
            organization=org,
            actor=request.user,
            change_id=change_id,
            correlation_id=_get_correlation_id(request),
        )
        paginator = StandardResultsSetPagination()
        page = paginator.paginate_queryset(analyses, request, view=self)
        serialized = [
            filter_analysis_for_actor(analysis=item, organization=org, actor=request.user)
            for item in (page if page is not None else analyses)
        ]
        if page is not None:
            return paginator.get_paginated_response(serialized)
        return Response({"results": serialized}, status=status.HTTP_200_OK)


class ChangeImpactAnalysisDetailView(APIView):
    """Retrieve a single retained impact analysis snapshot scoped to the caller."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Changes"],
        summary="Get historical impact analysis detail",
        responses={200: OpenApiResponse(description="Impact analysis snapshot")},
    )
    def get(
        self,
        request: Request,
        slug: str,
        change_id: uuid.UUID,
        analysis_id: uuid.UUID,
    ) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        result = get_change_analysis(
            organization=org,
            actor=request.user,
            change_id=change_id,
            analysis_id=analysis_id,
            correlation_id=_get_correlation_id(request),
        )
        return Response(result, status=status.HTTP_200_OK)


class ChangeIncidentLinkListCreateView(APIView):
    """List or link incidents explicitly associated with a change event."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Changes"],
        summary="List incidents linked to a change event",
        responses={200: OpenApiResponse(description="List of linked incidents")},
    )
    def get(self, request: Request, slug: str, change_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        links = list_change_incidents(
            organization=org,
            actor=request.user,
            change_id=change_id,
            correlation_id=_get_correlation_id(request),
        )
        return Response(
            {"results": [serialize_incident_link(link) for link in links]},
            status=status.HTTP_200_OK,
        )

    @extend_schema(
        tags=["Changes"],
        summary="Link an incident to a change event",
        request=ChangeIncidentLinkCreateSerializer,
        responses={201: OpenApiResponse(description="Created change-incident link")},
    )
    def post(self, request: Request, slug: str, change_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        serializer = ChangeIncidentLinkCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        link = link_incident_to_change(
            organization=org,
            actor=request.user,
            change_id=change_id,
            incident_id=data["incident_id"],
            relationship_label=data.get("relationship_label", "potentially_related"),
            rationale=data.get("rationale", ""),
            correlation_id=_get_correlation_id(request),
        )
        return Response(serialize_incident_link(link), status=status.HTTP_201_CREATED)


class ChangeIncidentLinkDeleteView(APIView):
    """Disassociate an incident from a change event."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Changes"],
        summary="Unlink an incident from a change event",
        responses={204: OpenApiResponse(description="Incident unlinked")},
    )
    def delete(
        self,
        request: Request,
        slug: str,
        change_id: uuid.UUID,
        incident_id: uuid.UUID,
    ) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        unlink_incident_from_change(
            organization=org,
            actor=request.user,
            change_id=change_id,
            incident_id=incident_id,
            correlation_id=_get_correlation_id(request),
        )
        return Response(status=status.HTTP_204_NO_CONTENT)


class IncidentRelatedChangesListView(APIView):
    """List changes associated with an Incident (reverse view for Incident Details & PIR)."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Changes", "Incidents"],
        summary="List changes related to an incident",
        parameters=[
            OpenApiParameter(name="include_candidates", type=bool, required=False),
            OpenApiParameter(name="include_analysis", type=bool, required=False),
            OpenApiParameter(name="window_hours", type=int, required=False),
        ],
        responses={
            200: OpenApiResponse(
                description="Paginated linked changes, optional window-detected candidates, and capabilities"
            )
        },
    )
    def get(self, request: Request, slug: str, incident_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        include_candidates = _parse_optional_bool(
            request.query_params.get("include_candidates"),
            "include_candidates",
            default=False,
        )
        include_analysis = _parse_optional_bool(
            request.query_params.get("include_analysis"),
            "include_analysis",
            default=False,
        )
        window_hours = _parse_optional_int(
            request.query_params.get("window_hours"),
            "window_hours",
            default=DEFAULT_INCIDENT_CHANGE_WINDOW_HOURS,
        )

        bundle = list_incident_related_changes(
            organization=org,
            actor=request.user,
            incident_id=incident_id,
            include_candidates=include_candidates,
            window_hours=window_hours,
            correlation_id=_get_correlation_id(request),
        )

        incident = bundle["incident"]
        detected_at = bundle["incident_detected_at"]
        ended_at = bundle["incident_ended_at"]
        can_view_target = bundle["can_view_target"]
        linked_entries = bundle["linked_entries"]

        paginator = StandardResultsSetPagination()
        page = paginator.paginate_queryset(linked_entries, request, view=self)
        page_items = page if page is not None else linked_entries

        serialized_linked = [
            serialize_incident_related_change(
                change=entry["change"],
                organization=org,
                actor=request.user,
                incident_detected_at=detected_at,
                incident_ended_at=ended_at,
                association_source="explicit_link",
                link=entry["link"],
                can_link=False,
                can_unlink=entry["can_unlink"],
                include_analysis=include_analysis,
                can_view_target=can_view_target,
            )
            for entry in page_items
        ]
        serialized_candidates = [
            serialize_incident_related_change(
                change=entry["change"],
                organization=org,
                actor=request.user,
                incident_detected_at=detected_at,
                incident_ended_at=ended_at,
                association_source="temporal_window",
                link=None,
                can_link=entry["can_link"],
                can_unlink=False,
                include_analysis=include_analysis,
                can_view_target=can_view_target,
            )
            for entry in bundle["candidate_entries"]
        ]

        envelope_extra = {
            "incident_id": str(incident.id),
            "incident_detected_at": detected_at.isoformat(),
            "incident_ended_at": ended_at.isoformat() if ended_at is not None else None,
            "window_hours": bundle["window_hours"],
            "window_start": (
                bundle["window_start"].isoformat() if bundle["window_start"] is not None else None
            ),
            "window_end": (
                bundle["window_end"].isoformat() if bundle["window_end"] is not None else None
            ),
            "candidate_changes": serialized_candidates,
            "capabilities": bundle["capabilities"],
            "non_causal_notice": (
                "Temporal proximity or explicit linking does not prove causation. "
                "Verify independently with telemetry, deployment diffs, traces, or rollback checks."
            ),
        }

        if page is not None:
            response = paginator.get_paginated_response(serialized_linked)
            response.data.update(envelope_extra)
            return response

        return Response(
            {
                "count": len(serialized_linked),
                "next": None,
                "previous": None,
                "results": serialized_linked,
                **envelope_extra,
            },
            status=status.HTTP_200_OK,
        )
