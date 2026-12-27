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
    IncidentActionItemAssignSerializer,
    IncidentActionItemCompleteSerializer,
    IncidentActionItemCreateSerializer,
    IncidentActionItemReopenSerializer,
    IncidentActionItemStatusSerializer,
    IncidentActionItemUpdateSerializer,
    IncidentActionItemVerifySerializer,
    IncidentAffectedServiceAddSerializer,
    IncidentAffectedServiceSerializer,
    IncidentAlertLinkSerializer,
    IncidentAssignSerializer,
    IncidentCorrelationDecisionSerializer,
    IncidentCorrelationReevaluateSerializer,
    IncidentCreateSerializer,
    IncidentEvidenceAttachSerializer,
    IncidentEvidenceRemoveSerializer,
    IncidentNoteActionSerializer,
    IncidentPrioritySerializer,
    IncidentRecurrenceDecisionSerializer,
    IncidentReopenSerializer,
    IncidentResolveSerializer,
    IncidentSerializer,
    IncidentSeveritySerializer,
    IncidentTimelineEventSerializer,
    IncidentTimelineNoteCreateSerializer,
    IncidentUpdateSerializer,
    PostIncidentReviewSerializer,
    PostIncidentReviewUpsertSerializer,
)
from apps.incidents.reliability_engine import (
    get_incident_recurrence_detail,
    get_org_reliability_overview,
    get_reliability_review,
    list_action_effectiveness,
    record_recurrence_decision,
)
from apps.incidents.services import (
    acknowledge_incident,
    add_incident_affected_service,
    add_incident_note,
    assert_can_create_incident,
    assert_can_update_incident_metadata,
    assign_action_item,
    assign_incident,
    attach_incident_evidence,
    close_incident,
    complete_action_item,
    create_action_item,
    create_incident,
    get_action_item,
    get_incident,
    get_incident_correlation_and_rca,
    get_incident_evidence_and_health_context,
    get_incident_investigation_context,
    get_org_action_items_summary,
    get_organization_correlation_overview,
    get_post_incident_review,
    link_alert_to_incident,
    list_incident_action_items,
    list_incident_alerts,
    list_incident_audit_logs,
    list_incident_evidence_items,
    list_incident_timeline_page,
    list_incidents,
    list_org_action_items,
    publish_post_incident_review,
    record_incident_correlation_decision,
    reevaluate_incident_correlation,
    remove_incident_affected_service,
    remove_incident_evidence,
    reopen_action_item,
    reopen_incident,
    resolve_incident,
    start_investigation,
    transition_action_item_status,
    update_action_item,
    update_incident_metadata,
    update_incident_priority,
    update_incident_severity,
    upsert_post_incident_review,
    verify_action_item,
)
from apps.organizations.tenancy import resolve_organization_for_user
from apps.rbac.serializers import AuthorizationAuditLogSerializer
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
            OpenApiParameter(name="priority", type=str, required=False),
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
            priority=request.query_params.get("priority"),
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
        serializer = IncidentSerializer(
            page if page is not None else incidents,
            many=True,
            context={"actor": request.user},
        )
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
            {"incident": IncidentSerializer(incident, context={"actor": request.user}).data},
            status=status.HTTP_201_CREATED,
        )


class IncidentDetailView(APIView):
    """Retrieve or safely update metadata (title/description/priority) of a single Incident."""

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
        return Response(
            {"incident": IncidentSerializer(incident, context={"actor": request.user}).data},
            status=status.HTTP_200_OK,
        )

    @extend_schema(
        tags=["Incidents"],
        summary="Update incident metadata",
        request=IncidentUpdateSerializer,
        responses={200: IncidentSerializer()},
    )
    def patch(self, request: Request, slug: str, incident_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        correlation_id = _get_correlation_id(request)
        assert_can_update_incident_metadata(
            organization=org,
            actor=request.user,
            incident_id=incident_id,
            correlation_id=correlation_id,
        )
        serializer = IncidentUpdateSerializer(data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        incident = update_incident_metadata(
            organization=org,
            actor=request.user,
            incident_id=incident_id,
            data=serializer.validated_data,
            correlation_id=correlation_id,
        )
        return Response(
            {"incident": IncidentSerializer(incident, context={"actor": request.user}).data},
            status=status.HTTP_200_OK,
        )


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
        raw_limit = request.query_params.get("limit")
        raw_offset = request.query_params.get("offset")
        try:
            limit = int(raw_limit) if raw_limit is not None and raw_limit.strip() else 50
            offset = int(raw_offset) if raw_offset is not None and raw_offset.strip() else 0
        except ValueError as exc:
            raise ValidationError({"pagination": ["limit and offset must be integers."]}) from exc

        page = list_incident_timeline_page(
            organization=org,
            actor=request.user,
            incident_id=incident_id,
            limit=limit,
            offset=offset,
            event_type=request.query_params.get("event_type"),
            event_group=request.query_params.get("event_group"),
            actor_kind=request.query_params.get("actor_kind"),
        )
        return Response(
            {
                "results": IncidentTimelineEventSerializer(page["results"], many=True).data,
                "total": page["total"],
                "limit": page["limit"],
                "offset": page["offset"],
                "has_more": page["has_more"],
            },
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
            {"results": AlertSerializer(alerts, many=True, context={"actor": request.user}).data},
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
                "confirmed_evidence": context["confirmed_evidence"],
                "candidate_classifications": context["candidate_classifications"],
                "service_health": context["service_health"],
            },
            status=status.HTTP_200_OK,
        )


class IncidentEvidenceItemsView(APIView):
    """List or attach explicitly confirmed evidence items for an Incident."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(tags=["Incidents"], summary="List confirmed incident evidence items")
    def get(self, request: Request, slug: str, incident_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        items = list_incident_evidence_items(
            organization=org,
            actor=request.user,
            incident_id=incident_id,
        )
        return Response({"results": items}, status=status.HTTP_200_OK)

    @extend_schema(
        tags=["Incidents"],
        summary="Attach confirmed evidence item to incident",
        request=IncidentEvidenceAttachSerializer,
    )
    def post(self, request: Request, slug: str, incident_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        serializer = IncidentEvidenceAttachSerializer(data=request.data or {})
        serializer.is_valid(raise_exception=True)
        item, created = attach_incident_evidence(
            organization=org,
            actor=request.user,
            incident_id=incident_id,
            source_type=serializer.validated_data["source_type"],
            source_identifier=serializer.validated_data["source_identifier"],
            evidence_note=serializer.validated_data.get("evidence_note", ""),
            correlation_id=_get_correlation_id(request),
        )
        return Response(
            {"evidence_item": item, "created": created},
            status=status.HTTP_201_CREATED if created else status.HTTP_200_OK,
        )


class IncidentEvidenceItemDetailView(APIView):
    """Soft-remove a confirmed evidence item while preserving audit trail."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Incidents"],
        summary="Soft-remove confirmed evidence item from incident",
        request=IncidentEvidenceRemoveSerializer,
    )
    def delete(
        self,
        request: Request,
        slug: str,
        incident_id: uuid.UUID,
        evidence_id: uuid.UUID,
    ) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        serializer = IncidentEvidenceRemoveSerializer(data=request.data or {})
        serializer.is_valid(raise_exception=True)
        result = remove_incident_evidence(
            organization=org,
            actor=request.user,
            incident_id=incident_id,
            evidence_id=evidence_id,
            reason=serializer.validated_data.get("reason", ""),
            correlation_id=_get_correlation_id(request),
        )
        return Response(result, status=status.HTTP_200_OK)


class IncidentInvestigationContextView(APIView):
    """Validate shareable investigation URL parameters against tenant and RBAC rules."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(tags=["Incidents"], summary="Validate shareable investigation context")
    def get(self, request: Request, slug: str, incident_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        payload = get_incident_investigation_context(
            organization=org,
            actor=request.user,
            incident_id=incident_id,
            trace_id=request.query_params.get("traceId") or request.query_params.get("trace_id"),
            request_id=request.query_params.get("requestId") or request.query_params.get("request_id"),
            correlation_id=request.query_params.get("correlationId") or request.query_params.get("correlation_id"),
            service_id=request.query_params.get("serviceId") or request.query_params.get("service_id"),
            environment_id=request.query_params.get("environmentId") or request.query_params.get("environment_id"),
            evidence_id=request.query_params.get("evidenceId") or request.query_params.get("evidence_id"),
            time_range=request.query_params.get("range"),
        )
        return Response(payload, status=status.HTTP_200_OK)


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
        return Response(
            {"incident": IncidentSerializer(incident, context={"actor": request.user}).data},
            status=status.HTTP_200_OK,
        )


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
        return Response(
            {"incident": IncidentSerializer(incident, context={"actor": request.user}).data},
            status=status.HTTP_200_OK,
        )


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
        return Response(
            {"incident": IncidentSerializer(incident, context={"actor": request.user}).data},
            status=status.HTTP_200_OK,
        )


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
        return Response(
            {"incident": IncidentSerializer(incident, context={"actor": request.user}).data},
            status=status.HTTP_200_OK,
        )


class IncidentPriorityView(APIView):
    """Update operational priority (P1-P4) of an active Incident."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(tags=["Incidents"], summary="Change incident priority", request=IncidentPrioritySerializer)
    def post(self, request: Request, slug: str, incident_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        serializer = IncidentPrioritySerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        incident = update_incident_priority(
            organization=org,
            actor=request.user,
            incident_id=incident_id,
            priority=serializer.validated_data["priority"],
            reason=serializer.validated_data.get("reason", ""),
            correlation_id=_get_correlation_id(request),
        )
        return Response(
            {"incident": IncidentSerializer(incident, context={"actor": request.user}).data},
            status=status.HTTP_200_OK,
        )


class IncidentAffectedServicesView(APIView):
    """Add a secondary affected service to an unclosed Incident."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Incidents"],
        summary="Add affected service to incident",
        request=IncidentAffectedServiceAddSerializer,
        responses={201: IncidentAffectedServiceSerializer()},
    )
    def post(self, request: Request, slug: str, incident_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        serializer = IncidentAffectedServiceAddSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        link = add_incident_affected_service(
            organization=org,
            actor=request.user,
            incident_id=incident_id,
            correlation_id=_get_correlation_id(request),
            **serializer.validated_data,
        )
        return Response(
            {"affected_service": IncidentAffectedServiceSerializer(link).data},
            status=status.HTTP_201_CREATED,
        )


class IncidentAffectedServiceRemoveView(APIView):
    """Remove a secondary affected service link from an unclosed Incident."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(tags=["Incidents"], summary="Remove affected service from incident")
    def delete(
        self,
        request: Request,
        slug: str,
        incident_id: uuid.UUID,
        service_id: uuid.UUID,
    ) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        remove_incident_affected_service(
            organization=org,
            actor=request.user,
            incident_id=incident_id,
            service_id=service_id,
            correlation_id=_get_correlation_id(request),
        )
        return Response(status=status.HTTP_204_NO_CONTENT)


class IncidentAlertLinkView(APIView):
    """Manually link an existing same-tenant Alert into an unclosed Incident."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Incidents"],
        summary="Link alert to incident",
        request=IncidentAlertLinkSerializer,
        responses={201: IncidentSerializer()},
    )
    def post(self, request: Request, slug: str, incident_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        serializer = IncidentAlertLinkSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        incident, created = link_alert_to_incident(
            organization=org,
            actor=request.user,
            incident_id=incident_id,
            alert_id=serializer.validated_data["alert_id"],
            correlation_id=_get_correlation_id(request),
        )
        return Response(
            {
                "incident": IncidentSerializer(incident, context={"actor": request.user}).data,
                "linked": True,
                "created": created,
            },
            status=status.HTTP_201_CREATED if created else status.HTTP_200_OK,
        )


class IncidentAuditLogsView(APIView):
    """Retrieve RBAC-gated incident-scoped authorization and operational audit logs."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Incidents"],
        summary="List incident-scoped audit logs",
        responses={200: AuthorizationAuditLogSerializer(many=True)},
    )
    def get(self, request: Request, slug: str, incident_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        logs = list_incident_audit_logs(
            organization=org,
            actor=request.user,
            incident_id=incident_id,
        )
        return Response(
            {"results": AuthorizationAuditLogSerializer(logs, many=True).data},
            status=status.HTTP_200_OK,
        )


class IncidentPostmortemView(APIView):
    """Retrieve or create/update the structured Post-Incident Review for an Incident."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(tags=["Incidents"], summary="Retrieve post-incident review")
    def get(self, request: Request, slug: str, incident_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        payload = get_post_incident_review(
            organization=org,
            actor=request.user,
            incident_id=incident_id,
        )
        review = payload["review"]
        return Response(
            {
                "review": (
                    PostIncidentReviewSerializer(review, context={"actor": request.user}).data
                    if review is not None
                    else None
                ),
                "incident_facts": payload["incident_facts"],
                "confirmed_evidence": payload["confirmed_evidence"],
                "action_items": payload["action_items"],
                "investigation_url_path": payload["investigation_url_path"],
            },
            status=status.HTTP_200_OK,
        )

    @extend_schema(
        tags=["Incidents"],
        summary="Create or update post-incident review",
        request=PostIncidentReviewUpsertSerializer,
        responses={200: PostIncidentReviewSerializer()},
    )
    def put(self, request: Request, slug: str, incident_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        serializer = PostIncidentReviewUpsertSerializer(data=request.data or {})
        serializer.is_valid(raise_exception=True)
        review = upsert_post_incident_review(
            organization=org,
            actor=request.user,
            incident_id=incident_id,
            data=serializer.validated_data,
            correlation_id=_get_correlation_id(request),
        )
        return Response(
            {"review": PostIncidentReviewSerializer(review, context={"actor": request.user}).data},
            status=status.HTTP_200_OK,
        )

    @extend_schema(
        tags=["Incidents"],
        summary="Partially update post-incident review",
        request=PostIncidentReviewUpsertSerializer,
        responses={200: PostIncidentReviewSerializer()},
    )
    def patch(self, request: Request, slug: str, incident_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        serializer = PostIncidentReviewUpsertSerializer(data=request.data or {}, partial=True)
        serializer.is_valid(raise_exception=True)
        review = upsert_post_incident_review(
            organization=org,
            actor=request.user,
            incident_id=incident_id,
            data=serializer.validated_data,
            correlation_id=_get_correlation_id(request),
        )
        return Response(
            {"review": PostIncidentReviewSerializer(review, context={"actor": request.user}).data},
            status=status.HTTP_200_OK,
        )


class IncidentPostmortemPublishView(APIView):
    """Publish a validated Post-Incident Review after verifying summary and root cause."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Incidents"],
        summary="Publish post-incident review",
        request=None,
        responses={200: PostIncidentReviewSerializer()},
    )
    def post(self, request: Request, slug: str, incident_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        review = publish_post_incident_review(
            organization=org,
            actor=request.user,
            incident_id=incident_id,
            correlation_id=_get_correlation_id(request),
        )
        return Response(
            {"review": PostIncidentReviewSerializer(review, context={"actor": request.user}).data},
            status=status.HTTP_200_OK,
        )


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
        return Response(
            {"incident": IncidentSerializer(incident, context={"actor": request.user}).data},
            status=status.HTTP_200_OK,
        )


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
        return Response(
            {"incident": IncidentSerializer(incident, context={"actor": request.user}).data},
            status=status.HTTP_200_OK,
        )


class IncidentReopenView(APIView):
    """Reopen a RESOLVED or CLOSED Incident on verified regression."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(tags=["Incidents"], summary="Reopen resolved or closed incident", request=IncidentReopenSerializer)
    def post(self, request: Request, slug: str, incident_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        serializer = IncidentReopenSerializer(data=request.data or {})
        serializer.is_valid(raise_exception=True)
        incident = reopen_incident(
            organization=org,
            actor=request.user,
            incident_id=incident_id,
            reason=serializer.validated_data["reason"],
            target_status=serializer.validated_data["target_status"],
            correlation_id=_get_correlation_id(request),
        )
        return Response(
            {"incident": IncidentSerializer(incident, context={"actor": request.user}).data},
            status=status.HTTP_200_OK,
        )


def _parse_optional_window_minutes(raw_value: str | None) -> int | None:
    if raw_value is None or not raw_value.strip():
        return None
    try:
        parsed = int(raw_value.strip())
    except ValueError as exc:
        raise ValidationError(
            {"window_minutes": ["Query parameter 'window_minutes' must be an integer between 5 and 240."]}
        ) from exc
    if parsed < 5 or parsed > 240:
        raise ValidationError(
            {"window_minutes": ["Query parameter 'window_minutes' must be between 5 and 240."]}
        )
    return parsed


class IncidentCorrelationOverviewView(APIView):
    """Organization-wide RBAC-filtered correlation clusters, duplicate warnings, and suspected root causes."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Incidents"],
        summary="Organization incident correlation & root cause overview",
        parameters=[
            OpenApiParameter(name="window_minutes", type=int, required=False),
            OpenApiParameter(name="include_resolved", type=bool, required=False),
        ],
    )
    def get(self, request: Request, slug: str) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        window_minutes = _parse_optional_window_minutes(
            request.query_params.get("window_minutes")
        )
        include_resolved_raw = (request.query_params.get("include_resolved") or "").strip().lower()
        include_resolved = include_resolved_raw in {"1", "true", "yes"}
        overview = get_organization_correlation_overview(
            organization=org,
            actor=request.user,
            window_minutes=window_minutes or 30,
            include_resolved=include_resolved,
        )
        return Response(overview, status=status.HTTP_200_OK)


class IncidentCorrelationDetailView(APIView):
    """Retrieve deterministic correlation links, ranked RCA candidates, SLO impact & decision history."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Incidents"],
        summary="Retrieve incident correlation & root cause assessment",
        parameters=[OpenApiParameter(name="window_minutes", type=int, required=False)],
    )
    def get(self, request: Request, slug: str, incident_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        window_minutes = _parse_optional_window_minutes(
            request.query_params.get("window_minutes")
        )
        payload = get_incident_correlation_and_rca(
            organization=org,
            actor=request.user,
            incident_id=incident_id,
            window_minutes=window_minutes,
        )
        return Response(payload, status=status.HTTP_200_OK)


class IncidentCorrelationReevaluateView(APIView):
    """Trigger deterministic correlation & RCA re-evaluation for an unclosed Incident."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Incidents"],
        summary="Re-evaluate incident correlation & RCA",
        request=IncidentCorrelationReevaluateSerializer,
    )
    def post(self, request: Request, slug: str, incident_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        serializer = IncidentCorrelationReevaluateSerializer(data=request.data or {})
        serializer.is_valid(raise_exception=True)
        payload = reevaluate_incident_correlation(
            organization=org,
            actor=request.user,
            incident_id=incident_id,
            window_minutes=serializer.validated_data.get("window_minutes"),
            correlation_id=_get_correlation_id(request),
        )
        return Response(payload, status=status.HTTP_200_OK)


class IncidentCorrelationDecisionView(APIView):
    """Record an append-only operator decision on a root cause candidate, correlation link, or duplicate warning."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Incidents"],
        summary="Record operator decision on correlation or RCA candidate",
        request=IncidentCorrelationDecisionSerializer,
    )
    def post(self, request: Request, slug: str, incident_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        serializer = IncidentCorrelationDecisionSerializer(data=request.data or {})
        serializer.is_valid(raise_exception=True)
        payload = record_incident_correlation_decision(
            organization=org,
            actor=request.user,
            incident_id=incident_id,
            correlation_id=_get_correlation_id(request),
            **serializer.validated_data,
        )
        return Response(payload, status=status.HTTP_201_CREATED)


def _parse_optional_bool_param(raw_value: str | None) -> bool | None:
    if raw_value is None or not raw_value.strip():
        return None
    lowered = raw_value.strip().lower()
    if lowered in {"1", "true", "yes"}:
        return True
    if lowered in {"0", "false", "no"}:
        return False
    raise ValidationError({"overdue": ["Query parameter 'overdue' must be true or false."]})


def _parse_optional_datetime_param(raw_value: str | None, param_name: str):
    if raw_value is None or not raw_value.strip():
        return None
    parsed = parse_datetime(raw_value.strip())
    if parsed is None:
        raise ValidationError(
            {param_name: [f"Query parameter '{param_name}' must be a valid ISO-8601 datetime."]}
        )
    return parsed


def _parse_optional_int_param(raw_value: str | None, param_name: str, default: int) -> int:
    if raw_value is None or not raw_value.strip():
        return default
    try:
        return int(raw_value.strip())
    except ValueError as exc:
        raise ValidationError(
            {param_name: [f"Query parameter '{param_name}' must be an integer."]}
        ) from exc


class OrgActionItemsListView(APIView):
    """Organization-level RBAC-filtered Action Items listing with filters and bounded pagination."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Incidents"],
        summary="List organization corrective action items",
        parameters=[
            OpenApiParameter(name="status", type=str, required=False),
            OpenApiParameter(name="priority", type=str, required=False),
            OpenApiParameter(name="category", type=str, required=False),
            OpenApiParameter(name="verification_status", type=str, required=False),
            OpenApiParameter(name="assignee_membership_id", type=str, required=False),
            OpenApiParameter(name="incident_id", type=str, required=False),
            OpenApiParameter(name="overdue", type=bool, required=False),
            OpenApiParameter(name="due_before", type=str, required=False),
            OpenApiParameter(name="due_after", type=str, required=False),
            OpenApiParameter(name="search", type=str, required=False),
            OpenApiParameter(name="limit", type=int, required=False),
            OpenApiParameter(name="offset", type=int, required=False),
        ],
    )
    def get(self, request: Request, slug: str) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        payload = list_org_action_items(
            organization=org,
            actor=request.user,
            status=request.query_params.get("status"),
            priority=request.query_params.get("priority"),
            category=request.query_params.get("category"),
            verification_status=request.query_params.get("verification_status"),
            assignee_membership_id=_parse_optional_uuid_query_param(
                request.query_params.get("assignee_membership_id"),
                "assignee_membership_id",
            ),
            incident_id=_parse_optional_uuid_query_param(
                request.query_params.get("incident_id"),
                "incident_id",
            ),
            overdue=_parse_optional_bool_param(request.query_params.get("overdue")),
            due_before=_parse_optional_datetime_param(
                request.query_params.get("due_before"),
                "due_before",
            ),
            due_after=_parse_optional_datetime_param(
                request.query_params.get("due_after"),
                "due_after",
            ),
            search=request.query_params.get("search"),
            limit=_parse_optional_int_param(request.query_params.get("limit"), "limit", 25),
            offset=_parse_optional_int_param(request.query_params.get("offset"), "offset", 0),
        )
        return Response(payload, status=status.HTTP_200_OK)


class OrgActionItemsSummaryView(APIView):
    """Consistent server-authoritative summary counts for RBAC-visible action items."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(tags=["Incidents"], summary="Organization action items summary")
    def get(self, request: Request, slug: str) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        summary = get_org_action_items_summary(
            organization=org,
            actor=request.user,
            incident_id=_parse_optional_uuid_query_param(
                request.query_params.get("incident_id"),
                "incident_id",
            ),
            assignee_membership_id=_parse_optional_uuid_query_param(
                request.query_params.get("assignee_membership_id"),
                "assignee_membership_id",
            ),
            priority=request.query_params.get("priority"),
            category=request.query_params.get("category"),
            due_before=_parse_optional_datetime_param(
                request.query_params.get("due_before"),
                "due_before",
            ),
            due_after=_parse_optional_datetime_param(
                request.query_params.get("due_after"),
                "due_after",
            ),
            search=request.query_params.get("search"),
        )
        return Response({"summary": summary}, status=status.HTTP_200_OK)


class IncidentActionItemsView(APIView):
    """List and create structured corrective action items attached to an Incident."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(tags=["Incidents"], summary="List incident action items")
    def get(self, request: Request, slug: str, incident_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        items = list_incident_action_items(
            organization=org,
            actor=request.user,
            incident_id=incident_id,
        )
        return Response({"results": items, "count": len(items)}, status=status.HTTP_200_OK)

    @extend_schema(
        tags=["Incidents"],
        summary="Create incident action item",
        request=IncidentActionItemCreateSerializer,
    )
    def post(self, request: Request, slug: str, incident_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        serializer = IncidentActionItemCreateSerializer(data=request.data or {})
        serializer.is_valid(raise_exception=True)
        item, created = create_action_item(
            organization=org,
            actor=request.user,
            incident_id=incident_id,
            correlation_id=_get_correlation_id(request),
            **serializer.validated_data,
        )
        return Response(
            {"action_item": item, "created": created},
            status=status.HTTP_201_CREATED if created else status.HTTP_200_OK,
        )


class ActionItemDetailView(APIView):
    """Retrieve or partially update a single corrective action item."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(tags=["Incidents"], summary="Retrieve action item detail")
    def get(self, request: Request, slug: str, action_item_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        item = get_action_item(
            organization=org,
            actor=request.user,
            action_item_id=action_item_id,
        )
        return Response({"action_item": item}, status=status.HTTP_200_OK)

    @extend_schema(
        tags=["Incidents"],
        summary="Update action item metadata",
        request=IncidentActionItemUpdateSerializer,
    )
    def patch(self, request: Request, slug: str, action_item_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        serializer = IncidentActionItemUpdateSerializer(data=request.data or {}, partial=True)
        serializer.is_valid(raise_exception=True)
        item = update_action_item(
            organization=org,
            actor=request.user,
            action_item_id=action_item_id,
            data=serializer.validated_data,
            correlation_id=_get_correlation_id(request),
        )
        return Response({"action_item": item}, status=status.HTTP_200_OK)


class ActionItemAssignView(APIView):
    """Assign or unassign an action item to an active same-org member."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Incidents"],
        summary="Assign action item",
        request=IncidentActionItemAssignSerializer,
    )
    def post(self, request: Request, slug: str, action_item_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        serializer = IncidentActionItemAssignSerializer(data=request.data or {})
        serializer.is_valid(raise_exception=True)
        item = assign_action_item(
            organization=org,
            actor=request.user,
            action_item_id=action_item_id,
            assignee_membership_id=serializer.validated_data.get("assignee_membership_id"),
            correlation_id=_get_correlation_id(request),
        )
        return Response({"action_item": item}, status=status.HTTP_200_OK)


class ActionItemStatusView(APIView):
    """Transition an action item to in_progress, blocked, or cancelled."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Incidents"],
        summary="Transition action item status",
        request=IncidentActionItemStatusSerializer,
    )
    def post(self, request: Request, slug: str, action_item_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        serializer = IncidentActionItemStatusSerializer(data=request.data or {})
        serializer.is_valid(raise_exception=True)
        item = transition_action_item_status(
            organization=org,
            actor=request.user,
            action_item_id=action_item_id,
            target_status=serializer.validated_data["status"],
            reason=serializer.validated_data.get("reason", ""),
            correlation_id=_get_correlation_id(request),
        )
        return Response({"action_item": item}, status=status.HTTP_200_OK)


class ActionItemCompleteView(APIView):
    """Complete an in-progress action item without resolving the parent Incident."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Incidents"],
        summary="Complete action item",
        request=IncidentActionItemCompleteSerializer,
    )
    def post(self, request: Request, slug: str, action_item_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        serializer = IncidentActionItemCompleteSerializer(data=request.data or {})
        serializer.is_valid(raise_exception=True)
        item = complete_action_item(
            organization=org,
            actor=request.user,
            action_item_id=action_item_id,
            completion_summary=serializer.validated_data["completion_summary"],
            correlation_id=_get_correlation_id(request),
        )
        return Response({"action_item": item}, status=status.HTTP_200_OK)


class ActionItemVerifyView(APIView):
    """Independently verify or fail verification of a completed action item."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Incidents"],
        summary="Verify or fail action item follow-up",
        request=IncidentActionItemVerifySerializer,
    )
    def post(self, request: Request, slug: str, action_item_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        serializer = IncidentActionItemVerifySerializer(data=request.data or {})
        serializer.is_valid(raise_exception=True)
        item = verify_action_item(
            organization=org,
            actor=request.user,
            action_item_id=action_item_id,
            decision=serializer.validated_data["decision"],
            verification_notes=serializer.validated_data.get("verification_notes", ""),
            correlation_id=_get_correlation_id(request),
        )
        return Response({"action_item": item}, status=status.HTTP_200_OK)


class ActionItemReopenView(APIView):
    """Reopen a completed action item while preserving prior completion and verification history."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Incidents"],
        summary="Reopen completed action item",
        request=IncidentActionItemReopenSerializer,
    )
    def post(self, request: Request, slug: str, action_item_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        serializer = IncidentActionItemReopenSerializer(data=request.data or {})
        serializer.is_valid(raise_exception=True)
        item = reopen_action_item(
            organization=org,
            actor=request.user,
            action_item_id=action_item_id,
            reason=serializer.validated_data["reason"],
            correlation_id=_get_correlation_id(request),
        )
        return Response({"action_item": item}, status=status.HTTP_200_OK)


def _parse_optional_int_param(raw: str | None, name: str, *, min_value: int = 0) -> int | None:
    if raw is None or raw == "":
        return None
    try:
        value = int(raw)
    except (TypeError, ValueError):
        raise ValidationError({name: [f"'{name}' must be an integer."]}) from None
    if value < min_value:
        raise ValidationError({name: [f"'{name}' must be at least {min_value}."]})
    return value


def _parse_optional_uuid_param(raw: str | None, name: str) -> uuid.UUID | None:
    if raw is None or raw == "":
        return None
    try:
        return uuid.UUID(str(raw))
    except (TypeError, ValueError):
        raise ValidationError({name: [f"'{name}' must be a valid UUID."]}) from None


class OrgReliabilityOverviewView(APIView):
    """Organization- and service-scoped L5 Reliability Intelligence overview."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Reliability"],
        summary="Get organization reliability and recurrence overview",
        parameters=[
            OpenApiParameter(name="window_days", type=int, required=False),
            OpenApiParameter(name="observation_window_days", type=int, required=False),
            OpenApiParameter(name="service_id", type=str, required=False),
            OpenApiParameter(name="environment_id", type=str, required=False),
        ],
    )
    def get(self, request: Request, slug: str) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        window_days = _parse_optional_int_param(request.query_params.get("window_days"), "window_days", min_value=1)
        obs_days = _parse_optional_int_param(
            request.query_params.get("observation_window_days"),
            "observation_window_days",
            min_value=1,
        )
        service_id = _parse_optional_uuid_param(request.query_params.get("service_id"), "service_id")
        environment_id = _parse_optional_uuid_param(request.query_params.get("environment_id"), "environment_id")
        data = get_org_reliability_overview(
            organization=org,
            actor=request.user,
            window_days=window_days,
            observation_window_days=obs_days,
            service_id=service_id,
            environment_id=environment_id,
        )
        return Response(data, status=status.HTTP_200_OK)


class OrgReliabilityReviewView(APIView):
    """Evidence-based L5 Reliability Review answering the 7 operational questions."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Reliability"],
        summary="Get reliability review synthesis",
        parameters=[
            OpenApiParameter(name="window_days", type=int, required=False),
            OpenApiParameter(name="observation_window_days", type=int, required=False),
            OpenApiParameter(name="service_id", type=str, required=False),
        ],
    )
    def get(self, request: Request, slug: str) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        window_days = _parse_optional_int_param(request.query_params.get("window_days"), "window_days", min_value=1)
        obs_days = _parse_optional_int_param(
            request.query_params.get("observation_window_days"),
            "observation_window_days",
            min_value=1,
        )
        service_id = _parse_optional_uuid_param(request.query_params.get("service_id"), "service_id")
        data = get_reliability_review(
            organization=org,
            actor=request.user,
            window_days=window_days,
            observation_window_days=obs_days,
            service_id=service_id,
        )
        return Response(data, status=status.HTTP_200_OK)


class OrgActionEffectivenessListView(APIView):
    """Paginated L5 effectiveness observations for L4 corrective action items."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Reliability"],
        summary="List corrective action effectiveness observations",
        parameters=[
            OpenApiParameter(name="window_days", type=int, required=False),
            OpenApiParameter(name="observation_window_days", type=int, required=False),
            OpenApiParameter(name="service_id", type=str, required=False),
            OpenApiParameter(name="effectiveness_status", type=str, required=False),
            OpenApiParameter(name="limit", type=int, required=False),
            OpenApiParameter(name="offset", type=int, required=False),
        ],
    )
    def get(self, request: Request, slug: str) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        window_days = _parse_optional_int_param(request.query_params.get("window_days"), "window_days", min_value=1)
        obs_days = _parse_optional_int_param(
            request.query_params.get("observation_window_days"),
            "observation_window_days",
            min_value=1,
        )
        service_id = _parse_optional_uuid_param(request.query_params.get("service_id"), "service_id")
        limit = _parse_optional_int_param(request.query_params.get("limit"), "limit", min_value=1)
        offset = _parse_optional_int_param(request.query_params.get("offset"), "offset", min_value=0) or 0
        eff_status = request.query_params.get("effectiveness_status")
        data = list_action_effectiveness(
            organization=org,
            actor=request.user,
            window_days=window_days,
            observation_window_days=obs_days,
            service_id=service_id,
            effectiveness_status=eff_status,
            limit=limit,
            offset=offset,
        )
        return Response(data, status=status.HTTP_200_OK)


class IncidentRecurrenceDetailView(APIView):
    """Incident-scoped L5 recurrence history, candidate explanations, and action effectiveness."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Reliability"],
        summary="Get incident recurrence analysis",
        parameters=[
            OpenApiParameter(name="observation_window_days", type=int, required=False),
        ],
    )
    def get(self, request: Request, slug: str, incident_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        obs_days = _parse_optional_int_param(
            request.query_params.get("observation_window_days"),
            "observation_window_days",
            min_value=1,
        )
        data = get_incident_recurrence_detail(
            organization=org,
            actor=request.user,
            incident_id=incident_id,
            observation_window_days=obs_days,
        )
        return Response(data, status=status.HTTP_200_OK)


class IncidentRecurrenceDecisionView(APIView):
    """Record an explicit operator-reviewed recurrence relationship decision."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Reliability"],
        summary="Record operator recurrence decision",
        request=IncidentRecurrenceDecisionSerializer,
    )
    def post(self, request: Request, slug: str, incident_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        serializer = IncidentRecurrenceDecisionSerializer(data=request.data or {})
        serializer.is_valid(raise_exception=True)
        decision = record_recurrence_decision(
            organization=org,
            actor=request.user,
            incident_id=incident_id,
            related_incident_id=serializer.validated_data["related_incident_id"],
            classification=serializer.validated_data["classification"],
            rationale=serializer.validated_data["rationale"],
            correlation_id=_get_correlation_id(request),
        )
        return Response({"decision": decision}, status=status.HTTP_200_OK)


