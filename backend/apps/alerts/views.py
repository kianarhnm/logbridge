"""Organization-scoped DRF views for Alert Rules and Alerts."""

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
from apps.alerts.serializers import (
    AlertRuleCreateSerializer,
    AlertRuleSerializer,
    AlertRuleUpdateSerializer,
    AlertSerializer,
)
from apps.alerts.services import (
    acknowledge_alert,
    archive_alert_rule,
    assert_can_manage_alert_rule,
    assert_can_modify_alert_rule,
    create_alert_rule,
    get_alert,
    get_alert_rule,
    list_alert_rules,
    list_alerts,
    reopen_alert,
    resolve_alert,
    set_alert_rule_enabled,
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


class AlertAcknowledgeView(APIView):
    """Acknowledge an OPEN or REOPENED Alert."""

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
    """Resolve an OPEN, REOPENED, or ACKNOWLEDGED Alert."""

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
    """Explicitly reopen a RESOLVED Alert."""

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
