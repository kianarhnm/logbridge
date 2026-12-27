"""Organization-scoped DRF views for Alert Rules, Alerts, Grouping, Suppressions, and Evaluations."""

from __future__ import annotations

import uuid

from drf_spectacular.utils import OpenApiParameter, OpenApiResponse, extend_schema
from rest_framework import status
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.permissions import IsEligibleAccount, IsVerifiedAccount
from apps.alerts.intelligence import (
    create_incident_from_alert,
    create_or_update_alert_group,
    decide_alert_group_membership,
    get_alert_history_timeline,
    get_alert_intelligence_dashboard,
    get_incident_alert_context,
    get_persisted_alert_group,
    link_alert_to_incident,
    list_alert_correlation_candidates,
    list_persisted_alert_groups,
    record_duplicate_or_fp_decision,
)
from apps.alerts.serializers import (
    AlertAssignSerializer,
    AlertCreateIncidentSerializer,
    AlertDuplicateDecisionSerializer,
    AlertEscalateSerializer,
    AlertEvaluateRulesSerializer,
    AlertGroupMemberDecideSerializer,
    AlertGroupSerializer,
    AlertLinkIncidentSerializer,
    AlertPersistedGroupCreateSerializer,
    AlertRuleCreateSerializer,
    AlertRuleEvaluationSerializer,
    AlertRuleSerializer,
    AlertRuleUpdateSerializer,
    AlertSerializer,
    AlertSnoozeSerializer,
    AlertSuppressionRuleCreateSerializer,
    AlertSuppressionRuleSerializer,
)
from apps.alerts.services import (
    acknowledge_alert,
    archive_alert_rule,
    assert_can_manage_alert_rule,
    assert_can_modify_alert_rule,
    assign_alert,
    create_alert_rule,
    create_suppression_rule,
    escalate_alert,
    evaluate_organization_alert_rules,
    get_alert,
    get_alert_rule,
    list_alert_evaluations,
    list_alert_groups,
    list_alert_rules,
    list_alerts,
    list_suppression_rules,
    reopen_alert,
    resolve_alert,
    revoke_suppression_rule,
    set_alert_rule_enabled,
    snooze_alert,
    unsnooze_alert,
    update_alert_rule,
)
from apps.core.pagination import StandardResultsSetPagination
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


def _parse_optional_bool_query_param(raw_value: str | None, param_name: str) -> bool | None:
    if raw_value is None or not raw_value.strip():
        return None
    lowered = raw_value.strip().lower()
    if lowered in {"1", "true", "yes"}:
        return True
    if lowered in {"0", "false", "no"}:
        return False
    raise ValidationError({param_name: [f"Query parameter '{param_name}' must be a boolean."]})


class AlertRuleListCreateView(APIView):
    """List authorized AlertRules or create a new AlertRule inside {slug}."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Alerts"],
        summary="List alert rules in organization",
        parameters=[
            OpenApiParameter(name="service_id", type=str, required=False),
            OpenApiParameter(name="environment_id", type=str, required=False),
            OpenApiParameter(name="monitoring_module", type=str, required=False),
            OpenApiParameter(name="rule_type", type=str, required=False),
            OpenApiParameter(name="is_enabled", type=bool, required=False),
            OpenApiParameter(name="include_archived", type=bool, required=False),
        ],
        responses={200: AlertRuleSerializer(many=True)},
    )
    def get(self, request: Request, slug: str) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        rules = list_alert_rules(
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
            rule_type=request.query_params.get("rule_type"),
            is_enabled=_parse_optional_bool_query_param(
                request.query_params.get("is_enabled"),
                "is_enabled",
            ),
            include_archived=bool(
                _parse_optional_bool_query_param(
                    request.query_params.get("include_archived"),
                    "include_archived",
                )
            ),
        )
        paginator = StandardResultsSetPagination()
        page = paginator.paginate_queryset(rules, request, view=self)
        serializer = AlertRuleSerializer(page if page is not None else rules, many=True)
        if page is not None:
            return paginator.get_paginated_response(serializer.data)
        return Response({"results": serializer.data}, status=status.HTTP_200_OK)

    @extend_schema(
        tags=["Alerts"],
        summary="Create an alert rule",
        request=AlertRuleCreateSerializer,
        responses={
            201: AlertRuleSerializer(),
            400: OpenApiResponse(description="Validation error or inactive monitoring module."),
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
                    assert_can_manage_alert_rule(
                        organization=org,
                        actor=request.user,
                        service_id=parsed_service_id,
                        environment_id=parsed_env_id,
                        correlation_id=correlation_id,
                    )

        serializer = AlertRuleCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        rule = create_alert_rule(
            organization=org,
            actor=request.user,
            correlation_id=correlation_id,
            **serializer.validated_data,
        )
        return Response(
            {"alert_rule": AlertRuleSerializer(rule).data},
            status=status.HTTP_201_CREATED,
        )


class AlertRuleDetailView(APIView):
    """Retrieve or update a single AlertRule inside {slug}."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Alerts"],
        summary="Retrieve alert rule detail",
        responses={200: AlertRuleSerializer()},
    )
    def get(self, request: Request, slug: str, rule_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        rule = get_alert_rule(
            organization=org,
            actor=request.user,
            rule_id=rule_id,
        )
        return Response({"alert_rule": AlertRuleSerializer(rule).data}, status=status.HTTP_200_OK)

    @extend_schema(
        tags=["Alerts"],
        summary="Update an alert rule",
        request=AlertRuleUpdateSerializer,
        responses={200: AlertRuleSerializer()},
    )
    def patch(self, request: Request, slug: str, rule_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        correlation_id = _get_correlation_id(request)
        assert_can_modify_alert_rule(
            organization=org,
            actor=request.user,
            rule_id=rule_id,
            correlation_id=correlation_id,
        )
        serializer = AlertRuleUpdateSerializer(data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        rule = update_alert_rule(
            organization=org,
            actor=request.user,
            rule_id=rule_id,
            data=serializer.validated_data,
            correlation_id=correlation_id,
        )
        return Response({"alert_rule": AlertRuleSerializer(rule).data}, status=status.HTTP_200_OK)


class AlertRuleEnableView(APIView):
    """Enable an AlertRule inside {slug}."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Alerts"],
        summary="Enable an alert rule",
        request=None,
        responses={200: AlertRuleSerializer()},
    )
    def post(self, request: Request, slug: str, rule_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        rule = set_alert_rule_enabled(
            organization=org,
            actor=request.user,
            rule_id=rule_id,
            enabled=True,
            correlation_id=_get_correlation_id(request),
        )
        return Response({"alert_rule": AlertRuleSerializer(rule).data}, status=status.HTTP_200_OK)


class AlertRuleDisableView(APIView):
    """Disable an AlertRule inside {slug}."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Alerts"],
        summary="Disable an alert rule",
        request=None,
        responses={200: AlertRuleSerializer()},
    )
    def post(self, request: Request, slug: str, rule_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        rule = set_alert_rule_enabled(
            organization=org,
            actor=request.user,
            rule_id=rule_id,
            enabled=False,
            correlation_id=_get_correlation_id(request),
        )
        return Response({"alert_rule": AlertRuleSerializer(rule).data}, status=status.HTTP_200_OK)


class AlertRuleArchiveView(APIView):
    """Archive an AlertRule without hard-deleting historical rules or alerts."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Alerts"],
        summary="Archive an alert rule",
        request=None,
        responses={200: AlertRuleSerializer()},
    )
    def post(self, request: Request, slug: str, rule_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        rule = archive_alert_rule(
            organization=org,
            actor=request.user,
            rule_id=rule_id,
            correlation_id=_get_correlation_id(request),
        )
        return Response({"alert_rule": AlertRuleSerializer(rule).data}, status=status.HTTP_200_OK)


class AlertRuleEvaluateView(APIView):
    """Synchronously evaluate active SLO/health rules and advance overdue escalations."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Alerts"],
        summary="Evaluate organization alert rules and overdue escalations",
        request=AlertEvaluateRulesSerializer,
        responses={200: OpenApiResponse(description="Evaluation summary.")},
    )
    def post(self, request: Request, slug: str) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        serializer = AlertEvaluateRulesSerializer(data=request.data or {})
        serializer.is_valid(raise_exception=True)
        summary = evaluate_organization_alert_rules(
            organization=org,
            actor=request.user,
            rule_id=serializer.validated_data.get("rule_id"),
            service_id=serializer.validated_data.get("service_id"),
            correlation_id=_get_correlation_id(request),
        )
        return Response(summary, status=status.HTTP_200_OK)


class AlertListView(APIView):
    """List authorized detected Alerts in {slug} with filtering and pagination."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Alerts"],
        summary="List alerts in organization",
        parameters=[
            OpenApiParameter(name="service_id", type=str, required=False),
            OpenApiParameter(name="environment_id", type=str, required=False),
            OpenApiParameter(name="rule_id", type=str, required=False),
            OpenApiParameter(name="assigned_team_id", type=str, required=False),
            OpenApiParameter(name="group_key", type=str, required=False),
            OpenApiParameter(name="monitoring_module", type=str, required=False),
            OpenApiParameter(name="status", type=str, required=False),
            OpenApiParameter(name="severity", type=str, required=False),
        ],
        responses={200: AlertSerializer(many=True)},
    )
    def get(self, request: Request, slug: str) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        alerts = list_alerts(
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
            rule_id=_parse_optional_uuid_query_param(
                request.query_params.get("rule_id"),
                "rule_id",
            ),
            assigned_team_id=_parse_optional_uuid_query_param(
                request.query_params.get("assigned_team_id"),
                "assigned_team_id",
            ),
            group_key=request.query_params.get("group_key"),
            monitoring_module=request.query_params.get("monitoring_module"),
            status_filter=request.query_params.get("status"),
            severity=request.query_params.get("severity"),
        )
        paginator = StandardResultsSetPagination()
        page = paginator.paginate_queryset(alerts, request, view=self)
        serializer = AlertSerializer(
            page if page is not None else alerts,
            many=True,
            context={"actor": request.user},
        )
        if page is not None:
            return paginator.get_paginated_response(serializer.data)
        return Response({"results": serializer.data}, status=status.HTTP_200_OK)


class AlertGroupListView(APIView):
    """Group RBAC-authorized alerts by service, dependency cluster, incident, rule, or group key."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Alerts"],
        summary="List grouped alert clusters in organization",
        parameters=[
            OpenApiParameter(name="group_by", type=str, required=False),
            OpenApiParameter(name="service_id", type=str, required=False),
            OpenApiParameter(name="environment_id", type=str, required=False),
            OpenApiParameter(name="rule_id", type=str, required=False),
            OpenApiParameter(name="monitoring_module", type=str, required=False),
            OpenApiParameter(name="status", type=str, required=False),
            OpenApiParameter(name="severity", type=str, required=False),
        ],
        responses={200: AlertGroupSerializer(many=True)},
    )
    def get(self, request: Request, slug: str) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        group_by = (request.query_params.get("group_by") or "service").strip().lower()
        groups = list_alert_groups(
            organization=org,
            actor=request.user,
            group_by=group_by,
            service_id=_parse_optional_uuid_query_param(
                request.query_params.get("service_id"),
                "service_id",
            ),
            environment_id=_parse_optional_uuid_query_param(
                request.query_params.get("environment_id"),
                "environment_id",
            ),
            rule_id=_parse_optional_uuid_query_param(
                request.query_params.get("rule_id"),
                "rule_id",
            ),
            monitoring_module=request.query_params.get("monitoring_module"),
            status_filter=request.query_params.get("status"),
            severity=request.query_params.get("severity"),
        )
        serializer = AlertGroupSerializer(
            groups,
            many=True,
            context={"actor": request.user},
        )
        return Response(
            {"group_by": group_by, "results": serializer.data},
            status=status.HTTP_200_OK,
        )


class AlertDetailView(APIView):
    """Retrieve a single detected Alert scoped to {slug}."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Alerts"],
        summary="Retrieve alert detail",
        responses={200: AlertSerializer()},
    )
    def get(self, request: Request, slug: str, alert_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        alert = get_alert(
            organization=org,
            actor=request.user,
            alert_id=alert_id,
        )
        return Response(
            {"alert": AlertSerializer(alert, context={"actor": request.user}).data},
            status=status.HTTP_200_OK,
        )


class AlertEvaluationListView(APIView):
    """Retrieve recent rule evaluation snapshots for a single authorized Alert."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Alerts"],
        summary="List recent evaluation snapshots for an alert",
        responses={200: AlertRuleEvaluationSerializer(many=True)},
    )
    def get(self, request: Request, slug: str, alert_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        raw_limit = request.query_params.get("limit")
        limit = 50
        if raw_limit is not None and raw_limit.strip():
            try:
                limit = int(raw_limit.strip())
            except ValueError as exc:
                raise ValidationError({"limit": ["Query parameter 'limit' must be an integer."]}) from exc
        evaluations = list_alert_evaluations(
            organization=org,
            actor=request.user,
            alert_id=alert_id,
            limit=limit,
        )
        return Response(
            {"results": AlertRuleEvaluationSerializer(evaluations, many=True).data},
            status=status.HTTP_200_OK,
        )


class AlertAcknowledgeView(APIView):
    """Acknowledge an OPEN, SNOOZED, or REOPENED Alert."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Alerts"],
        summary="Acknowledge alert",
        request=None,
        responses={200: AlertSerializer()},
    )
    def post(self, request: Request, slug: str, alert_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        alert = acknowledge_alert(
            organization=org,
            actor=request.user,
            alert_id=alert_id,
            correlation_id=_get_correlation_id(request),
        )
        return Response(
            {"alert": AlertSerializer(alert, context={"actor": request.user}).data},
            status=status.HTTP_200_OK,
        )


class AlertResolveView(APIView):
    """Resolve an OPEN, REOPENED, ACKNOWLEDGED, or SNOOZED Alert."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Alerts"],
        summary="Resolve alert",
        request=None,
        responses={200: AlertSerializer()},
    )
    def post(self, request: Request, slug: str, alert_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        alert = resolve_alert(
            organization=org,
            actor=request.user,
            alert_id=alert_id,
            correlation_id=_get_correlation_id(request),
        )
        return Response(
            {"alert": AlertSerializer(alert, context={"actor": request.user}).data},
            status=status.HTTP_200_OK,
        )


class AlertReopenView(APIView):
    """Explicitly reopen a RESOLVED or SNOOZED Alert."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Alerts"],
        summary="Reopen resolved alert",
        request=None,
        responses={200: AlertSerializer()},
    )
    def post(self, request: Request, slug: str, alert_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        alert = reopen_alert(
            organization=org,
            actor=request.user,
            alert_id=alert_id,
            correlation_id=_get_correlation_id(request),
        )
        return Response(
            {"alert": AlertSerializer(alert, context={"actor": request.user}).data},
            status=status.HTTP_200_OK,
        )


class AlertSnoozeView(APIView):
    """Temporarily snooze an active Alert."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Alerts"],
        summary="Snooze alert",
        request=AlertSnoozeSerializer,
        responses={200: AlertSerializer()},
    )
    def post(self, request: Request, slug: str, alert_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        serializer = AlertSnoozeSerializer(data=request.data or {})
        serializer.is_valid(raise_exception=True)
        alert = snooze_alert(
            organization=org,
            actor=request.user,
            alert_id=alert_id,
            duration_minutes=serializer.validated_data.get("duration_minutes", 60),
            snoozed_until=serializer.validated_data.get("snoozed_until"),
            reason=serializer.validated_data.get("reason", ""),
            correlation_id=_get_correlation_id(request),
        )
        return Response(
            {"alert": AlertSerializer(alert, context={"actor": request.user}).data},
            status=status.HTTP_200_OK,
        )


class AlertUnsnoozeView(APIView):
    """Manually unsnooze a SNOOZED Alert."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Alerts"],
        summary="Unsnooze alert",
        request=None,
        responses={200: AlertSerializer()},
    )
    def post(self, request: Request, slug: str, alert_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        alert = unsnooze_alert(
            organization=org,
            actor=request.user,
            alert_id=alert_id,
            correlation_id=_get_correlation_id(request),
        )
        return Response(
            {"alert": AlertSerializer(alert, context={"actor": request.user}).data},
            status=status.HTTP_200_OK,
        )


class AlertAssignView(APIView):
    """Assign an Alert to a validated Team and/or active verified Member."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Alerts"],
        summary="Assign alert to team or member",
        request=AlertAssignSerializer,
        responses={200: AlertSerializer()},
    )
    def post(self, request: Request, slug: str, alert_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        serializer = AlertAssignSerializer(data=request.data or {})
        serializer.is_valid(raise_exception=True)
        validated = serializer.validated_data
        clear_team = "team_id" in validated and validated["team_id"] is None
        clear_membership = "membership_id" in validated and validated["membership_id"] is None
        alert = assign_alert(
            organization=org,
            actor=request.user,
            alert_id=alert_id,
            team_id=validated.get("team_id"),
            membership_id=validated.get("membership_id"),
            clear_team=clear_team,
            clear_membership=clear_membership,
            correlation_id=_get_correlation_id(request),
        )
        return Response(
            {"alert": AlertSerializer(alert, context={"actor": request.user}).data},
            status=status.HTTP_200_OK,
        )


class AlertEscalateView(APIView):
    """Manually escalate an active Alert to the next escalation tier."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Alerts"],
        summary="Escalate active alert",
        request=AlertEscalateSerializer,
        responses={200: AlertSerializer()},
    )
    def post(self, request: Request, slug: str, alert_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        serializer = AlertEscalateSerializer(data=request.data or {})
        serializer.is_valid(raise_exception=True)
        alert = escalate_alert(
            organization=org,
            actor=request.user,
            alert_id=alert_id,
            reason=serializer.validated_data.get("reason", ""),
            correlation_id=_get_correlation_id(request),
        )
        return Response(
            {"alert": AlertSerializer(alert, context={"actor": request.user}).data},
            status=status.HTTP_200_OK,
        )


class AlertSuppressionListCreateView(APIView):
    """List or create AlertSuppressionRule maintenance windows in {slug}."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Alerts"],
        summary="List alert suppression rules in organization",
        parameters=[
            OpenApiParameter(name="service_id", type=str, required=False),
            OpenApiParameter(name="environment_id", type=str, required=False),
            OpenApiParameter(name="include_expired", type=bool, required=False),
            OpenApiParameter(name="include_revoked", type=bool, required=False),
        ],
        responses={200: AlertSuppressionRuleSerializer(many=True)},
    )
    def get(self, request: Request, slug: str) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        include_expired_param = _parse_optional_bool_query_param(
            request.query_params.get("include_expired"),
            "include_expired",
        )
        include_revoked_param = _parse_optional_bool_query_param(
            request.query_params.get("include_revoked"),
            "include_revoked",
        )
        rules = list_suppression_rules(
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
            include_expired=True if include_expired_param is None else include_expired_param,
            include_revoked=bool(include_revoked_param),
        )
        paginator = StandardResultsSetPagination()
        page = paginator.paginate_queryset(rules, request, view=self)
        serializer = AlertSuppressionRuleSerializer(
            page if page is not None else rules,
            many=True,
        )
        if page is not None:
            return paginator.get_paginated_response(serializer.data)
        return Response({"results": serializer.data}, status=status.HTTP_200_OK)

    @extend_schema(
        tags=["Alerts"],
        summary="Create a maintenance suppression window",
        request=AlertSuppressionRuleCreateSerializer,
        responses={201: AlertSuppressionRuleSerializer()},
    )
    def post(self, request: Request, slug: str) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        serializer = AlertSuppressionRuleCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        supp = create_suppression_rule(
            organization=org,
            actor=request.user,
            correlation_id=_get_correlation_id(request),
            **serializer.validated_data,
        )
        return Response(
            {"alert_suppression": AlertSuppressionRuleSerializer(supp).data},
            status=status.HTTP_201_CREATED,
        )


class AlertSuppressionRevokeView(APIView):
    """Revoke an active AlertSuppressionRule immediately."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Alerts"],
        summary="Revoke a maintenance suppression window",
        request=None,
        responses={200: AlertSuppressionRuleSerializer()},
    )
    def post(self, request: Request, slug: str, suppression_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        supp = revoke_suppression_rule(
            organization=org,
            actor=request.user,
            suppression_id=suppression_id,
            correlation_id=_get_correlation_id(request),
        )
        return Response(
            {"alert_suppression": AlertSuppressionRuleSerializer(supp).data},
            status=status.HTTP_200_OK,
        )


# ---------------------------------------------------------------------------
# L7 Alert Intelligence, Persisted Groups, Dedup & Incident Coordination Views
# ---------------------------------------------------------------------------


def _parse_optional_int_query_param(raw_value: str | None, param_name: str, default: int) -> int:
    if raw_value is None or not raw_value.strip():
        return default
    try:
        return int(raw_value.strip())
    except ValueError as exc:
        raise ValidationError({param_name: [f"Query parameter '{param_name}' must be an integer."]}) from exc


class AlertIntelligenceDashboardView(APIView):
    """Org-level bounded Alert Intelligence & Noise Reduction analytics dashboard."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Alerts"],
        summary="Alert Intelligence & noise analytics dashboard",
        parameters=[
            OpenApiParameter(name="service_id", type=str, required=False),
            OpenApiParameter(name="window_days", type=int, required=False),
            OpenApiParameter(name="limit", type=int, required=False),
        ],
        responses={200: OpenApiResponse(description="Alert intelligence dashboard metrics.")},
    )
    def get(self, request: Request, slug: str) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        payload = get_alert_intelligence_dashboard(
            organization=org,
            actor=request.user,
            service_id=_parse_optional_uuid_query_param(
                request.query_params.get("service_id"),
                "service_id",
            ),
            window_days=_parse_optional_int_query_param(
                request.query_params.get("window_days"),
                "window_days",
                30,
            ),
            limit=_parse_optional_int_query_param(
                request.query_params.get("limit"),
                "limit",
                20,
            ),
        )
        return Response(payload, status=status.HTTP_200_OK)


class AlertHistoryView(APIView):
    """Immutable transition, evaluation, and decision audit timeline for an Alert."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Alerts"],
        summary="Retrieve alert audit & transition timeline",
        responses={200: OpenApiResponse(description="Alert history timeline and escalation state.")},
    )
    def get(self, request: Request, slug: str, alert_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        payload = get_alert_history_timeline(
            organization=org,
            actor=request.user,
            alert_id=alert_id,
            limit=_parse_optional_int_query_param(
                request.query_params.get("limit"),
                "limit",
                100,
            ),
        )
        return Response(payload, status=status.HTTP_200_OK)


class AlertCorrelationsView(APIView):
    """On-demand explainable correlation & duplicate candidates for an Alert."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Alerts"],
        summary="List structured correlation and duplicate candidates for an alert",
        responses={200: OpenApiResponse(description="Correlation candidates and escalation state.")},
    )
    def get(self, request: Request, slug: str, alert_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        payload = list_alert_correlation_candidates(
            organization=org,
            actor=request.user,
            alert_id=alert_id,
            limit=_parse_optional_int_query_param(
                request.query_params.get("limit"),
                "limit",
                20,
            ),
        )
        return Response(payload, status=status.HTTP_200_OK)


class AlertDuplicateDecisionView(APIView):
    """Record explicit operator duplicate or false-positive decision for two alerts."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Alerts"],
        summary="Record duplicate or false-positive decision",
        request=AlertDuplicateDecisionSerializer,
        responses={200: OpenApiResponse(description="Recorded duplicate link.")},
    )
    def post(self, request: Request, slug: str, alert_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        serializer = AlertDuplicateDecisionSerializer(data=request.data or {})
        serializer.is_valid(raise_exception=True)
        link = record_duplicate_or_fp_decision(
            organization=org,
            actor=request.user,
            source_alert_id=alert_id,
            target_alert_id=serializer.validated_data["target_alert_id"],
            classification=serializer.validated_data["classification"],
            is_false_positive_confirmed=serializer.validated_data.get(
                "is_false_positive_confirmed", False
            ),
            operator_note=serializer.validated_data.get("operator_note", ""),
            correlation_id=_get_correlation_id(request),
        )
        return Response(
            {
                "duplicate_link": {
                    "id": str(link.id),
                    "source_alert_id": str(link.source_alert_id),
                    "target_alert_id": str(link.target_alert_id),
                    "classification": link.classification,
                    "origin": link.origin,
                    "is_false_positive_confirmed": link.is_false_positive_confirmed,
                    "operator_note": link.operator_note,
                    "supporting_signals": link.supporting_signals,
                    "missing_information": link.missing_information,
                    "explanation": link.explanation,
                    "decided_at": link.decided_at.isoformat() if link.decided_at else None,
                }
            },
            status=status.HTTP_200_OK,
        )


class AlertCreateIncidentView(APIView):
    """Idempotently create an Incident from an Alert without duplicating active incidents."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Alerts"],
        summary="Create incident from alert (idempotent)",
        request=AlertCreateIncidentSerializer,
        responses={200: OpenApiResponse(description="Existing active incident."), 201: OpenApiResponse(description="Created incident.")},
    )
    def post(self, request: Request, slug: str, alert_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        serializer = AlertCreateIncidentSerializer(data=request.data or {})
        serializer.is_valid(raise_exception=True)
        incident, created = create_incident_from_alert(
            organization=org,
            actor=request.user,
            alert_id=alert_id,
            title=serializer.validated_data.get("title", ""),
            description=serializer.validated_data.get("description", ""),
            priority=serializer.validated_data.get("priority"),
            correlation_id=_get_correlation_id(request),
        )
        return Response(
            {
                "created": created,
                "incident": {
                    "id": str(incident.id),
                    "title": incident.title,
                    "status": incident.status,
                    "severity": incident.severity,
                    "priority": incident.priority,
                },
            },
            status=status.HTTP_201_CREATED if created else status.HTTP_200_OK,
        )


class AlertLinkIncidentView(APIView):
    """Idempotently link an Alert to an existing Incident."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Alerts"],
        summary="Link alert to existing incident",
        request=AlertLinkIncidentSerializer,
        responses={200: OpenApiResponse(description="Linked incident alert record.")},
    )
    def post(self, request: Request, slug: str, alert_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        serializer = AlertLinkIncidentSerializer(data=request.data or {})
        serializer.is_valid(raise_exception=True)
        link, created = link_alert_to_incident(
            organization=org,
            actor=request.user,
            alert_id=alert_id,
            incident_id=serializer.validated_data["incident_id"],
            reason=serializer.validated_data.get("reason", ""),
            correlation_id=_get_correlation_id(request),
        )
        return Response(
            {
                "created": created,
                "incident_alert": {
                    "id": str(link.id),
                    "incident_id": str(link.incident_id),
                    "alert_id": str(link.alert_id),
                    "is_primary": link.is_primary,
                },
            },
            status=status.HTTP_201_CREATED if created else status.HTTP_200_OK,
        )


class AlertPersistedGroupListCreateView(APIView):
    """List or create/update persisted explainable AlertGroup records."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Alerts"],
        summary="List persisted alert groups",
        responses={200: OpenApiResponse(description="Persisted alert groups.")},
    )
    def get(self, request: Request, slug: str) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        groups = list_persisted_alert_groups(
            organization=org,
            actor=request.user,
            status_filter=request.query_params.get("status"),
            limit=_parse_optional_int_query_param(
                request.query_params.get("limit"),
                "limit",
                50,
            ),
        )
        return Response({"results": groups}, status=status.HTTP_200_OK)

    @extend_schema(
        tags=["Alerts"],
        summary="Create or update a persisted alert group",
        request=AlertPersistedGroupCreateSerializer,
        responses={201: OpenApiResponse(description="Persisted alert group.")},
    )
    def post(self, request: Request, slug: str) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        serializer = AlertPersistedGroupCreateSerializer(data=request.data or {})
        serializer.is_valid(raise_exception=True)
        group = create_or_update_alert_group(
            organization=org,
            actor=request.user,
            correlation_id=_get_correlation_id(request),
            **serializer.validated_data,
        )
        payload = get_persisted_alert_group(
            organization=org,
            actor=request.user,
            group_id=group.id,
        )
        return Response({"alert_group": payload}, status=status.HTTP_201_CREATED)


class AlertPersistedGroupDetailView(APIView):
    """Retrieve a single persisted AlertGroup strictly scoped to caller permissions."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Alerts"],
        summary="Retrieve persisted alert group detail",
        responses={200: OpenApiResponse(description="Persisted alert group detail.")},
    )
    def get(self, request: Request, slug: str, group_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        payload = get_persisted_alert_group(
            organization=org,
            actor=request.user,
            group_id=group_id,
        )
        return Response({"alert_group": payload}, status=status.HTTP_200_OK)


class AlertGroupMemberDecideView(APIView):
    """Record explicit operator confirm/reject decision for a group membership."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Alerts"],
        summary="Decide alert group membership relationship",
        request=AlertGroupMemberDecideSerializer,
        responses={200: OpenApiResponse(description="Updated persisted alert group.")},
    )
    def post(self, request: Request, slug: str, group_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        serializer = AlertGroupMemberDecideSerializer(data=request.data or {})
        serializer.is_valid(raise_exception=True)
        payload = decide_alert_group_membership(
            organization=org,
            actor=request.user,
            group_id=group_id,
            correlation_id=_get_correlation_id(request),
            **serializer.validated_data,
        )
        return Response({"alert_group": payload}, status=status.HTTP_200_OK)


class AlertIncidentContextView(APIView):
    """Return RBAC-filtered alerts and persisted alert groups linked to an Incident."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Alerts"],
        summary="Retrieve alerts and alert groups linked to an incident",
        responses={200: OpenApiResponse(description="Incident alert context.")},
    )
    def get(self, request: Request, slug: str, incident_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        payload = get_incident_alert_context(
            organization=org,
            actor=request.user,
            incident_id=incident_id,
        )
        return Response(payload, status=status.HTTP_200_OK)

