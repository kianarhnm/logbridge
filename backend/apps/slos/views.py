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
from apps.slos.governance import (
    create_reliability_policy,
    decide_policy_review_item,
    evaluate_reliability_policies,
    get_service_reliability_detail,
    get_slo_governance_dashboard,
    list_policy_review_items,
    list_reliability_policies,
    list_slo_revisions,
    pause_slo,
    resume_slo,
    update_reliability_policy,
)
from apps.slos.serializers import (
    ReliabilityPolicyCreateSerializer,
    ReliabilityPolicyEvaluateRequestSerializer,
    ReliabilityPolicyReviewDecisionSerializer,
    ReliabilityPolicyReviewItemSerializer,
    ReliabilityPolicySerializer,
    ReliabilityPolicyUpdateSerializer,
    SLOBulkEvaluateRequestSerializer,
    SLOCreateRequestSerializer,
    SLOPauseResumeRequestSerializer,
    SLOPolicyRevisionSerializer,
    SLOUpdateRequestSerializer,
    ServiceLevelObjectiveSerializer,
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


class SLOPauseView(APIView):
    """Pause an active SLO without deleting historical snapshots."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["SLOs"],
        summary="Pause an active SLO and disable its backing alert rule",
        request=SLOPauseResumeRequestSerializer,
        responses={200: ServiceLevelObjectiveSerializer},
    )
    def post(self, request: Request, slug: str, slo_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        serializer = SLOPauseResumeRequestSerializer(data=request.data or {})
        serializer.is_valid(raise_exception=True)
        slo = pause_slo(
            organization=org,
            actor=request.user,
            slo_id=slo_id,
            reason=serializer.validated_data.get("reason", ""),
            correlation_id=(request.headers.get("X-Correlation-ID") or "").strip()[:128],
        )
        return Response(ServiceLevelObjectiveSerializer(slo).data, status=status.HTTP_200_OK)


class SLOResumeView(APIView):
    """Resume a paused SLO and restore alerting if configured."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["SLOs"],
        summary="Resume a paused SLO",
        request=SLOPauseResumeRequestSerializer,
        responses={200: ServiceLevelObjectiveSerializer},
    )
    def post(self, request: Request, slug: str, slo_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        serializer = SLOPauseResumeRequestSerializer(data=request.data or {})
        serializer.is_valid(raise_exception=True)
        slo = resume_slo(
            organization=org,
            actor=request.user,
            slo_id=slo_id,
            reason=serializer.validated_data.get("reason", ""),
            correlation_id=(request.headers.get("X-Correlation-ID") or "").strip()[:128],
        )
        return Response(ServiceLevelObjectiveSerializer(slo).data, status=status.HTTP_200_OK)


class SLORevisionsView(APIView):
    """List immutable historical policy revisions for an SLO."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["SLOs"],
        summary="List historical definition revisions for an SLO",
        parameters=[
            OpenApiParameter(name="limit", type=int, required=False),
            OpenApiParameter(name="offset", type=int, required=False),
        ],
    )
    def get(self, request: Request, slug: str, slo_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        data = list_slo_revisions(
            organization=org,
            actor=request.user,
            slo_id=slo_id,
            limit=request.query_params.get("limit"),
            offset=request.query_params.get("offset"),
        )
        return Response(
            {
                "slo_id": data["slo_id"],
                "current_version": data["current_version"],
                "total": data["total"],
                "limit": data["limit"],
                "offset": data["offset"],
                "results": SLOPolicyRevisionSerializer(data["results"], many=True).data,
            },
            status=status.HTTP_200_OK,
        )


class SLOGovernanceDashboardView(APIView):
    """Bounded organization-level SLO & Error Budget governance dashboard."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["SLOs"],
        summary="Get L6 SLO governance dashboard with compliance counts and data completeness warnings",
        parameters=[
            OpenApiParameter(name="service_id", type=str, required=False),
            OpenApiParameter(name="environment_id", type=str, required=False),
            OpenApiParameter(name="status", type=str, required=False),
            OpenApiParameter(name="data_status", type=str, required=False),
            OpenApiParameter(name="limit", type=int, required=False),
            OpenApiParameter(name="offset", type=int, required=False),
        ],
    )
    def get(self, request: Request, slug: str) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        payload = get_slo_governance_dashboard(
            organization=org,
            actor=request.user,
            service_id=_parse_optional_uuid(request.query_params.get("service_id"), "service_id"),
            environment_id=_parse_optional_uuid(
                request.query_params.get("environment_id"), "environment_id"
            ),
            status_filter=request.query_params.get("status"),
            data_status=request.query_params.get("data_status"),
            limit=request.query_params.get("limit"),
            offset=request.query_params.get("offset"),
        )
        return Response(payload, status=status.HTTP_200_OK)


class ServiceReliabilityDetailView(APIView):
    """Service-Level Reliability View joining SLOs, Incidents, L5 recurrence & L4 action items."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["SLOs"],
        summary="Get service-level reliability view connecting SLOs, incidents, recurrence, and action items",
        parameters=[
            OpenApiParameter(name="environment_id", type=str, required=False),
            OpenApiParameter(name="window_days", type=int, required=False),
        ],
    )
    def get(self, request: Request, slug: str, service_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        raw_window = request.query_params.get("window_days")
        window_days = 30
        if raw_window is not None and raw_window.strip():
            try:
                window_days = int(raw_window.strip())
            except ValueError as exc:
                raise ValidationError({"window_days": ["window_days must be an integer."]}) from exc
        payload = get_service_reliability_detail(
            organization=org,
            actor=request.user,
            service_id=service_id,
            environment_id=_parse_optional_uuid(
                request.query_params.get("environment_id"), "environment_id"
            ),
            window_days=window_days,
        )
        return Response(payload, status=status.HTTP_200_OK)


class ReliabilityPolicyListCreateView(APIView):
    """List or create advisory organization/service reliability policies."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(tags=["SLOs"], summary="List reliability policies")
    def get(self, request: Request, slug: str) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        data = list_reliability_policies(
            organization=org,
            actor=request.user,
            service_id=_parse_optional_uuid(request.query_params.get("service_id"), "service_id"),
            include_disabled=request.query_params.get("include_disabled", "true").lower()
            not in {"0", "false", "no"},
            limit=request.query_params.get("limit"),
            offset=request.query_params.get("offset"),
        )
        return Response(
            {
                "total": data["total"],
                "limit": data["limit"],
                "offset": data["offset"],
                "results": ReliabilityPolicySerializer(data["results"], many=True).data,
            },
            status=status.HTTP_200_OK,
        )

    @extend_schema(
        tags=["SLOs"],
        summary="Create an advisory reliability policy",
        request=ReliabilityPolicyCreateSerializer,
    )
    def post(self, request: Request, slug: str) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        serializer = ReliabilityPolicyCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        d = serializer.validated_data
        policy = create_reliability_policy(
            organization=org,
            actor=request.user,
            name=d["name"],
            description=d.get("description", ""),
            service_id=d.get("service_id"),
            environment_id=d.get("environment_id"),
            is_enabled=d.get("is_enabled", True),
            warning_budget_consumed_pct=d.get("warning_budget_consumed_pct", 75.0),
            elevated_burn_rate_threshold=d.get("elevated_burn_rate_threshold", 1.5),
            rapid_burn_rate_threshold=d.get("rapid_burn_rate_threshold", 4.0),
            critical_burn_rate_threshold=d.get("critical_burn_rate_threshold", 6.0),
            min_window_coverage_pct=d.get("min_window_coverage_pct", 90.0),
            warning_severity=d.get("warning_severity", "warning"),
            critical_severity=d.get("critical_severity", "critical"),
            trigger_actions_guidance=d.get("trigger_actions_guidance"),
            correlation_id=(request.headers.get("X-Correlation-ID") or "").strip()[:128],
        )
        return Response(ReliabilityPolicySerializer(policy).data, status=status.HTTP_201_CREATED)


class ReliabilityPolicyDetailView(APIView):
    """Update, toggle, or archive a reliability policy."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["SLOs"],
        summary="Update or archive a reliability policy",
        request=ReliabilityPolicyUpdateSerializer,
    )
    def patch(self, request: Request, slug: str, policy_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        serializer = ReliabilityPolicyUpdateSerializer(data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        policy = update_reliability_policy(
            organization=org,
            actor=request.user,
            policy_id=policy_id,
            updates=serializer.validated_data,
            correlation_id=(request.headers.get("X-Correlation-ID") or "").strip()[:128],
        )
        return Response(ReliabilityPolicySerializer(policy).data, status=status.HTTP_200_OK)


class ReliabilityPolicyEvaluateView(APIView):
    """Evaluate enabled reliability policies on demand (advisory-only)."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["SLOs"],
        summary="Evaluate enabled reliability policies without destructive side effects",
        request=ReliabilityPolicyEvaluateRequestSerializer,
    )
    def post(self, request: Request, slug: str) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        serializer = ReliabilityPolicyEvaluateRequestSerializer(data=request.data or {})
        serializer.is_valid(raise_exception=True)
        d = serializer.validated_data
        result = evaluate_reliability_policies(
            organization=org,
            actor=request.user,
            service_id=d.get("service_id"),
            persist_review_items=bool(d.get("persist_review_items", False)),
            correlation_id=(request.headers.get("X-Correlation-ID") or "").strip()[:128],
        )
        return Response(result, status=status.HTTP_200_OK)


class ReliabilityPolicyReviewListView(APIView):
    """List auditable human review items triggered by reliability policies."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(tags=["SLOs"], summary="List reliability policy review items")
    def get(self, request: Request, slug: str) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        data = list_policy_review_items(
            organization=org,
            actor=request.user,
            status_filter=request.query_params.get("status"),
            condition_code=request.query_params.get("condition_code"),
            service_id=_parse_optional_uuid(request.query_params.get("service_id"), "service_id"),
            limit=request.query_params.get("limit"),
            offset=request.query_params.get("offset"),
        )
        return Response(
            {
                "total": data["total"],
                "limit": data["limit"],
                "offset": data["offset"],
                "results": ReliabilityPolicyReviewItemSerializer(data["results"], many=True).data,
            },
            status=status.HTTP_200_OK,
        )


class ReliabilityPolicyReviewDecisionView(APIView):
    """Record explicit operator decision on a reliability policy review item."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["SLOs"],
        summary="Acknowledge, dismiss, or resolve a reliability policy review item",
        request=ReliabilityPolicyReviewDecisionSerializer,
    )
    def post(self, request: Request, slug: str, item_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        serializer = ReliabilityPolicyReviewDecisionSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        item = decide_policy_review_item(
            organization=org,
            actor=request.user,
            item_id=item_id,
            decision=serializer.validated_data["decision"],
            note=serializer.validated_data.get("note", ""),
            correlation_id=(request.headers.get("X-Correlation-ID") or "").strip()[:128],
        )
        return Response(
            ReliabilityPolicyReviewItemSerializer(item).data,
            status=status.HTTP_200_OK,
        )
