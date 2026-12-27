"""DRF serializers for the L8 Operational Policy Engine."""

from __future__ import annotations

from rest_framework import serializers

from apps.policies.models import (
    OperationalPolicy,
    PolicyCategory,
    PolicyEvaluation,
    PolicyExecution,
    PolicyRevision,
)
from apps.telemetry.models import LogEvent


class OperationalPolicySerializer(serializers.ModelSerializer):
    service_slug = serializers.CharField(source="service.slug", read_only=True, default=None)
    service_name = serializers.CharField(source="service.name", read_only=True, default=None)
    environment_slug = serializers.CharField(source="environment.slug", read_only=True, default=None)
    created_by_email = serializers.EmailField(source="created_by.email", read_only=True, default=None)
    updated_by_email = serializers.EmailField(source="updated_by.email", read_only=True, default=None)
    is_enabled = serializers.BooleanField(read_only=True)
    is_archived = serializers.BooleanField(read_only=True)

    class Meta:
        model = OperationalPolicy
        fields = [
            "id",
            "organization",
            "service",
            "service_slug",
            "service_name",
            "environment",
            "environment_slug",
            "name",
            "description",
            "category",
            "status",
            "is_enabled",
            "is_archived",
            "severity",
            "condition_config",
            "evaluation_config",
            "response_config",
            "current_version",
            "last_evaluated_at",
            "archived_at",
            "created_by",
            "created_by_email",
            "updated_by",
            "updated_by_email",
            "created_at",
            "updated_at",
        ]
        read_only_fields = fields


class OperationalPolicyCreateSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=160)
    description = serializers.CharField(required=False, allow_blank=True, default="")
    category = serializers.ChoiceField(choices=PolicyCategory.choices)
    severity = serializers.ChoiceField(choices=LogEvent.Severity.choices, default=LogEvent.Severity.WARNING)
    service_id = serializers.UUIDField(required=False, allow_null=True, default=None)
    environment_id = serializers.UUIDField(required=False, allow_null=True, default=None)
    condition_config = serializers.DictField()
    evaluation_config = serializers.DictField(required=False, allow_null=True, default=None)
    response_config = serializers.DictField(required=False, allow_null=True, default=None)
    enabled = serializers.BooleanField(required=False, default=True)
    change_summary = serializers.CharField(required=False, allow_blank=True, max_length=500, default="")


class OperationalPolicyUpdateSerializer(serializers.Serializer):
    name = serializers.CharField(required=False, max_length=160)
    description = serializers.CharField(required=False, allow_blank=True)
    category = serializers.ChoiceField(required=False, choices=PolicyCategory.choices)
    severity = serializers.ChoiceField(required=False, choices=LogEvent.Severity.choices)
    condition_config = serializers.DictField(required=False)
    evaluation_config = serializers.DictField(required=False)
    response_config = serializers.DictField(required=False)
    change_summary = serializers.CharField(required=False, allow_blank=True, max_length=500, default="")


class PolicyRevisionSerializer(serializers.ModelSerializer):
    created_by_email = serializers.EmailField(source="created_by.email", read_only=True, default=None)

    class Meta:
        model = PolicyRevision
        fields = [
            "id",
            "policy",
            "version",
            "name",
            "description",
            "category",
            "status",
            "severity",
            "condition_config",
            "evaluation_config",
            "response_config",
            "change_summary",
            "created_by",
            "created_by_email",
            "created_at",
        ]
        read_only_fields = fields


class PolicyEvaluationSerializer(serializers.ModelSerializer):
    policy_name = serializers.CharField(source="policy.name", read_only=True)
    policy_category = serializers.CharField(source="policy.category", read_only=True)
    policy_version = serializers.IntegerField(source="policy_revision.version", read_only=True)
    service_slug = serializers.CharField(source="service.slug", read_only=True, default=None)
    environment_slug = serializers.CharField(source="environment.slug", read_only=True, default=None)
    triggered_by_email = serializers.EmailField(source="triggered_by.email", read_only=True, default=None)

    class Meta:
        model = PolicyEvaluation
        fields = [
            "id",
            "policy",
            "policy_name",
            "policy_category",
            "policy_revision",
            "policy_version",
            "service",
            "service_slug",
            "environment",
            "environment_slug",
            "condition_result",
            "evaluation_status",
            "evaluated_at",
            "execution_mode",
            "source_references",
            "data_completeness",
            "explanation",
            "triggered_by",
            "triggered_by_email",
            "created_at",
        ]
        read_only_fields = fields


class PolicyExecutionSerializer(serializers.ModelSerializer):
    policy_name = serializers.CharField(source="policy.name", read_only=True)
    policy_version = serializers.IntegerField(source="policy_revision.version", read_only=True)
    evaluation_status = serializers.CharField(source="evaluation.evaluation_status", read_only=True)
    decided_by_email = serializers.EmailField(source="decided_by.email", read_only=True, default=None)
    executed_by_email = serializers.EmailField(source="executed_by.email", read_only=True, default=None)
    can_retry = serializers.BooleanField(read_only=True)

    class Meta:
        model = PolicyExecution
        fields = [
            "id",
            "policy",
            "policy_name",
            "policy_revision",
            "policy_version",
            "evaluation",
            "evaluation_status",
            "action_type",
            "action_config",
            "status",
            "requires_approval",
            "target_type",
            "target_id",
            "result_summary",
            "error_message",
            "attempt_count",
            "max_attempts",
            "can_retry",
            "decided_by",
            "decided_by_email",
            "decided_at",
            "decision_note",
            "executed_at",
            "executed_by",
            "executed_by_email",
            "created_at",
            "updated_at",
        ]
        read_only_fields = fields


class PolicyEvaluateRequestSerializer(serializers.Serializer):
    idempotency_key = serializers.CharField(required=False, allow_blank=True, max_length=160, default="")


class PolicyBatchEvaluateRequestSerializer(serializers.Serializer):
    category = serializers.ChoiceField(required=False, allow_null=True, choices=PolicyCategory.choices)
    service_id = serializers.UUIDField(required=False, allow_null=True, default=None)


class PolicyExecutionDecisionSerializer(serializers.Serializer):
    decision = serializers.ChoiceField(choices=["approve", "reject"])
    decision_note = serializers.CharField(min_length=5, max_length=500)


class PolicyStatusChangeSerializer(serializers.Serializer):
    change_summary = serializers.CharField(required=False, allow_blank=True, max_length=500, default="")
