"""DRF serializers for Service Level Objectives & Error Budget Management."""

from __future__ import annotations

from typing import Any

from rest_framework import serializers

from apps.alerts.models import Alert
from apps.incidents.models import Incident
from apps.slos.models import (
    ReliabilityPolicy,
    ReliabilityPolicyReviewItem,
    ServiceLevelObjective,
    SLOEvaluationSnapshot,
    SLOPolicyRevision,
)


class SLOEvaluationSnapshotSerializer(serializers.ModelSerializer):
    alert_id = serializers.UUIDField(read_only=True)
    incident_id = serializers.UUIDField(read_only=True)

    class Meta:
        model = SLOEvaluationSnapshot
        fields = [
            "id",
            "slo_id",
            "window_start",
            "window_end",
            "evaluated_at",
            "data_status",
            "status_reason",
            "telemetry_source_used",
            "good_events",
            "bad_events",
            "total_events",
            "sli_value",
            "target_pct",
            "allowed_error_budget_pct",
            "consumed_error_budget_pct",
            "remaining_error_budget_pct",
            "remaining_budget_share_pct",
            "burn_rate",
            "short_window_burn_rate",
            "window_coverage_pct",
            "is_incomplete_window",
            "is_meeting_target",
            "is_exhausted",
            "breaching_burn_rate",
            "alert_id",
            "incident_id",
            "daily_series",
            "evaluation_metadata",
        ]


class SLOLinkedAlertSummarySerializer(serializers.ModelSerializer):
    class Meta:
        model = Alert
        fields = [
            "id",
            "title",
            "status",
            "severity",
            "occurrence_count",
            "first_detected_at",
            "last_detected_at",
        ]


class SLOLinkedIncidentSummarySerializer(serializers.ModelSerializer):
    class Meta:
        model = Incident
        fields = [
            "id",
            "title",
            "status",
            "severity",
            "occurrence_count",
            "created_at",
        ]


class ServiceLevelObjectiveSerializer(serializers.ModelSerializer):
    service_id = serializers.UUIDField(read_only=True)
    service_slug = serializers.CharField(source="service.slug", read_only=True)
    service_name = serializers.CharField(source="service.name", read_only=True)
    environment_id = serializers.UUIDField(read_only=True, allow_null=True)
    environment_slug = serializers.CharField(
        source="environment.slug", read_only=True, allow_null=True, default=None
    )
    environment_name = serializers.CharField(
        source="environment.name", read_only=True, allow_null=True, default=None
    )
    alert_rule_id = serializers.UUIDField(read_only=True, allow_null=True)
    allowed_error_budget_pct = serializers.FloatField(read_only=True)

    class Meta:
        model = ServiceLevelObjective
        fields = [
            "id",
            "organization_id",
            "service_id",
            "service_slug",
            "service_name",
            "environment_id",
            "environment_slug",
            "environment_name",
            "monitoring_module",
            "name",
            "description",
            "sli_type",
            "target_pct",
            "allowed_error_budget_pct",
            "window_days",
            "evaluation_config",
            "status",
            "current_version",
            "effective_start_at",
            "effective_end_at",
            "paused_at",
            "alert_rule_id",
            "last_evaluated_at",
            "archived_at",
            "created_at",
            "updated_at",
        ]


def serialize_slo_bundle(bundle: dict[str, Any]) -> dict[str, Any]:
    slo_data = ServiceLevelObjectiveSerializer(bundle["slo"]).data
    latest = bundle.get("latest_evaluation")
    active_alert = bundle.get("active_alert")
    active_incident = bundle.get("active_incident")
    payload: dict[str, Any] = {
        "slo": slo_data,
        "latest_evaluation": (
            SLOEvaluationSnapshotSerializer(latest).data if latest is not None else None
        ),
        "active_alert": (
            SLOLinkedAlertSummarySerializer(active_alert).data
            if active_alert is not None
            else None
        ),
        "active_incident": (
            SLOLinkedIncidentSummarySerializer(active_incident).data
            if active_incident is not None
            else None
        ),
    }
    if "recent_evaluations" in bundle:
        payload["recent_evaluations"] = SLOEvaluationSnapshotSerializer(
            bundle["recent_evaluations"], many=True
        ).data
    if "dependency_context" in bundle:
        payload["dependency_context"] = bundle["dependency_context"]
    if "intelligence" in bundle:
        payload["intelligence"] = bundle["intelligence"]
    return payload


class SLOCreateRequestSerializer(serializers.Serializer):
    service_id = serializers.UUIDField()
    environment_id = serializers.UUIDField(required=False, allow_null=True, default=None)
    name = serializers.CharField(max_length=160)
    description = serializers.CharField(required=False, allow_blank=True, default="")
    sli_type = serializers.ChoiceField(choices=ServiceLevelObjective.SLIType.choices)
    target_pct = serializers.FloatField()
    window_days = serializers.IntegerField(default=30)
    evaluation_config = serializers.JSONField(required=False, default=dict)


class SLOUpdateRequestSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=160, required=False)
    description = serializers.CharField(required=False, allow_blank=True)
    target_pct = serializers.FloatField(required=False)
    window_days = serializers.IntegerField(required=False)
    evaluation_config = serializers.JSONField(required=False)


class SLOBulkEvaluateRequestSerializer(serializers.Serializer):
    service_id = serializers.UUIDField(required=False, allow_null=True, default=None)
    environment_id = serializers.UUIDField(required=False, allow_null=True, default=None)
    stale_only = serializers.BooleanField(required=False, default=False)
    stale_minutes = serializers.IntegerField(required=False, min_value=5, max_value=1440, default=60)


class SLOPauseResumeRequestSerializer(serializers.Serializer):
    reason = serializers.CharField(required=False, allow_blank=True, max_length=500, default="")


class SLOPolicyRevisionSerializer(serializers.ModelSerializer):
    slo_id = serializers.UUIDField(read_only=True)
    changed_by_email = serializers.EmailField(
        source="changed_by.email", read_only=True, allow_null=True, default=None
    )

    class Meta:
        model = SLOPolicyRevision
        fields = [
            "id",
            "slo_id",
            "version",
            "sli_type",
            "target_pct",
            "window_days",
            "evaluation_config",
            "status",
            "effective_from",
            "effective_until",
            "change_reason",
            "changed_by_email",
            "created_at",
        ]


class ReliabilityPolicySerializer(serializers.ModelSerializer):
    service_id = serializers.UUIDField(read_only=True, allow_null=True)
    service_slug = serializers.CharField(
        source="service.slug", read_only=True, allow_null=True, default=None
    )
    service_name = serializers.CharField(
        source="service.name", read_only=True, allow_null=True, default=None
    )
    environment_id = serializers.UUIDField(read_only=True, allow_null=True)
    environment_slug = serializers.CharField(
        source="environment.slug", read_only=True, allow_null=True, default=None
    )

    class Meta:
        model = ReliabilityPolicy
        fields = [
            "id",
            "organization_id",
            "service_id",
            "service_slug",
            "service_name",
            "environment_id",
            "environment_slug",
            "name",
            "description",
            "is_enabled",
            "warning_budget_consumed_pct",
            "elevated_burn_rate_threshold",
            "rapid_burn_rate_threshold",
            "critical_burn_rate_threshold",
            "min_window_coverage_pct",
            "warning_severity",
            "critical_severity",
            "trigger_actions_guidance",
            "created_at",
            "updated_at",
        ]


class ReliabilityPolicyCreateSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=160)
    description = serializers.CharField(required=False, allow_blank=True, default="")
    service_id = serializers.UUIDField(required=False, allow_null=True, default=None)
    environment_id = serializers.UUIDField(required=False, allow_null=True, default=None)
    is_enabled = serializers.BooleanField(required=False, default=True)
    warning_budget_consumed_pct = serializers.FloatField(required=False, default=75.0)
    elevated_burn_rate_threshold = serializers.FloatField(required=False, default=1.5)
    rapid_burn_rate_threshold = serializers.FloatField(required=False, default=4.0)
    critical_burn_rate_threshold = serializers.FloatField(required=False, default=6.0)
    min_window_coverage_pct = serializers.FloatField(required=False, default=90.0)
    warning_severity = serializers.ChoiceField(
        choices=ReliabilityPolicy.Severity.choices,
        required=False,
        default=ReliabilityPolicy.Severity.WARNING,
    )
    critical_severity = serializers.ChoiceField(
        choices=ReliabilityPolicy.Severity.choices,
        required=False,
        default=ReliabilityPolicy.Severity.CRITICAL,
    )
    trigger_actions_guidance = serializers.JSONField(required=False, default=dict)


class ReliabilityPolicyUpdateSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=160, required=False)
    description = serializers.CharField(required=False, allow_blank=True)
    is_enabled = serializers.BooleanField(required=False)
    warning_budget_consumed_pct = serializers.FloatField(required=False)
    elevated_burn_rate_threshold = serializers.FloatField(required=False)
    rapid_burn_rate_threshold = serializers.FloatField(required=False)
    critical_burn_rate_threshold = serializers.FloatField(required=False)
    min_window_coverage_pct = serializers.FloatField(required=False)
    warning_severity = serializers.ChoiceField(
        choices=ReliabilityPolicy.Severity.choices, required=False
    )
    critical_severity = serializers.ChoiceField(
        choices=ReliabilityPolicy.Severity.choices, required=False
    )
    trigger_actions_guidance = serializers.JSONField(required=False)
    archive = serializers.BooleanField(required=False, default=False)


class ReliabilityPolicyEvaluateRequestSerializer(serializers.Serializer):
    service_id = serializers.UUIDField(required=False, allow_null=True, default=None)
    persist_review_items = serializers.BooleanField(required=False, default=False)


class ReliabilityPolicyReviewItemSerializer(serializers.ModelSerializer):
    policy_id = serializers.UUIDField(read_only=True)
    policy_name = serializers.CharField(source="policy.name", read_only=True)
    slo_id = serializers.UUIDField(read_only=True)
    slo_name = serializers.CharField(source="slo.name", read_only=True)
    service_id = serializers.UUIDField(read_only=True)
    service_slug = serializers.CharField(source="service.slug", read_only=True)
    service_name = serializers.CharField(source="service.name", read_only=True)
    environment_slug = serializers.CharField(
        source="environment.slug", read_only=True, allow_null=True, default=None
    )
    acknowledged_by_email = serializers.EmailField(
        source="acknowledged_by.email", read_only=True, allow_null=True, default=None
    )
    resolved_by_email = serializers.EmailField(
        source="resolved_by.email", read_only=True, allow_null=True, default=None
    )

    class Meta:
        model = ReliabilityPolicyReviewItem
        fields = [
            "id",
            "policy_id",
            "policy_name",
            "slo_id",
            "slo_name",
            "service_id",
            "service_slug",
            "service_name",
            "environment_slug",
            "condition_code",
            "severity",
            "title",
            "explanation",
            "recommended_action",
            "status",
            "is_system_recommendation",
            "metadata",
            "operator_note",
            "acknowledged_by_email",
            "acknowledged_at",
            "resolved_by_email",
            "resolved_at",
            "created_at",
            "updated_at",
        ]


class ReliabilityPolicyReviewDecisionSerializer(serializers.Serializer):
    decision = serializers.ChoiceField(choices=["acknowledged", "dismissed", "resolved"])
    note = serializers.CharField(required=False, allow_blank=True, max_length=1000, default="")
