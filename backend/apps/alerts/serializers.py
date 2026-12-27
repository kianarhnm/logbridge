"""DRF serializers for Alert Rules, Alerts, Grouping, Suppressions, and Evaluations (never exposing raw payloads)."""

from __future__ import annotations

from django.utils import timezone
from rest_framework import serializers

from apps.alerts.models import (
    Alert,
    AlertDuplicateLink,
    AlertGroupMembership,
    AlertRule,
    AlertRuleEvaluation,
    AlertSuppressionRule,
)
from apps.alerts.validators import (
    MAX_COOLDOWN_SECONDS,
    MAX_EVALUATION_WINDOW_SECONDS,
    MIN_EVALUATION_WINDOW_SECONDS,
)
from apps.rbac.catalog import CanonicalModule
from apps.rbac.engine import has_permission
from apps.telemetry.models import LogEvent


class AlertRuleSerializer(serializers.ModelSerializer):
    """Read serializer for AlertRule metadata, routing, grouping, and condition config."""

    service_slug = serializers.CharField(source="service.slug", read_only=True)
    environment_slug = serializers.CharField(
        source="environment.slug",
        read_only=True,
        allow_null=True,
    )
    owner_team_name = serializers.SerializerMethodField()
    assigned_membership_email = serializers.SerializerMethodField()

    class Meta:
        model = AlertRule
        fields = [
            "id",
            "organization",
            "service",
            "service_slug",
            "environment",
            "environment_slug",
            "monitoring_module",
            "name",
            "description",
            "rule_type",
            "condition_config",
            "severity",
            "is_enabled",
            "evaluation_window_seconds",
            "cooldown_seconds",
            "reopen_on_recurrence",
            "owner_team",
            "owner_team_name",
            "assigned_membership",
            "assigned_membership_email",
            "routing_config",
            "grouping_config",
            "is_archived",
            "archived_at",
            "archived_by",
            "archived_by_membership",
            "created_by",
            "created_by_membership",
            "updated_by",
            "updated_by_membership",
            "created_at",
            "updated_at",
        ]
        read_only_fields = fields

    def get_owner_team_name(self, obj: AlertRule) -> str | None:
        return obj.owner_team.name if obj.owner_team_id is not None else None

    def get_assigned_membership_email(self, obj: AlertRule) -> str | None:
        return (
            obj.assigned_membership.user.email
            if obj.assigned_membership_id is not None
            else None
        )


class AlertRuleCreateSerializer(serializers.Serializer):
    """Validated request body for creating an AlertRule."""

    service_id = serializers.UUIDField()
    environment_id = serializers.UUIDField(required=False, allow_null=True, default=None)
    monitoring_module = serializers.ChoiceField(
        choices=CanonicalModule.choices,
        default=CanonicalModule.SOFTWARE,
        required=False,
    )
    name = serializers.CharField(max_length=160)
    description = serializers.CharField(required=False, allow_blank=True, default="")
    rule_type = serializers.ChoiceField(choices=AlertRule.RuleType.choices)
    condition_config = serializers.DictField()
    severity = serializers.ChoiceField(
        choices=LogEvent.Severity.choices,
        default=LogEvent.Severity.ERROR,
        required=False,
    )
    is_enabled = serializers.BooleanField(default=True, required=False)
    evaluation_window_seconds = serializers.IntegerField(
        min_value=MIN_EVALUATION_WINDOW_SECONDS,
        max_value=MAX_EVALUATION_WINDOW_SECONDS,
        default=300,
        required=False,
    )
    cooldown_seconds = serializers.IntegerField(
        min_value=0,
        max_value=MAX_COOLDOWN_SECONDS,
        default=300,
        required=False,
    )
    reopen_on_recurrence = serializers.BooleanField(default=False, required=False)
    owner_team_id = serializers.UUIDField(required=False, allow_null=True, default=None)
    assigned_membership_id = serializers.UUIDField(required=False, allow_null=True, default=None)
    routing_config = serializers.DictField(required=False, default=dict)
    grouping_config = serializers.DictField(required=False, default=dict)


class AlertRuleUpdateSerializer(serializers.Serializer):
    """Validated partial update payload for AlertRule."""

    environment_id = serializers.UUIDField(required=False, allow_null=True)
    monitoring_module = serializers.ChoiceField(
        choices=CanonicalModule.choices,
        required=False,
    )
    name = serializers.CharField(max_length=160, required=False)
    description = serializers.CharField(required=False, allow_blank=True)
    rule_type = serializers.ChoiceField(choices=AlertRule.RuleType.choices, required=False)
    condition_config = serializers.DictField(required=False)
    severity = serializers.ChoiceField(choices=LogEvent.Severity.choices, required=False)
    is_enabled = serializers.BooleanField(required=False)
    evaluation_window_seconds = serializers.IntegerField(
        min_value=MIN_EVALUATION_WINDOW_SECONDS,
        max_value=MAX_EVALUATION_WINDOW_SECONDS,
        required=False,
    )
    cooldown_seconds = serializers.IntegerField(
        min_value=0,
        max_value=MAX_COOLDOWN_SECONDS,
        required=False,
    )
    reopen_on_recurrence = serializers.BooleanField(required=False)
    owner_team_id = serializers.UUIDField(required=False, allow_null=True)
    assigned_membership_id = serializers.UUIDField(required=False, allow_null=True)
    routing_config = serializers.DictField(required=False)
    grouping_config = serializers.DictField(required=False)


class AlertLastEventSummarySerializer(serializers.Serializer):
    """Restricted summary of the latest triggering LogEvent (no raw telemetry payload)."""

    id = serializers.UUIDField()
    source = serializers.CharField()
    source_event_id = serializers.CharField()
    event_type = serializers.CharField()
    severity = serializers.CharField()
    occurred_at = serializers.DateTimeField()
    received_at = serializers.DateTimeField()
    fingerprint = serializers.CharField()


class AlertLastMetricPointSummarySerializer(serializers.Serializer):
    """Restricted summary of the latest triggering MetricPoint."""

    id = serializers.UUIDField()
    series_id = serializers.UUIDField()
    metric_name = serializers.CharField()
    metric_type = serializers.CharField()
    unit = serializers.CharField()
    value = serializers.FloatField()
    timestamp = serializers.DateTimeField()


class AlertSerializer(serializers.ModelSerializer):
    """Read serializer for correlated Alerts without exposing raw telemetry payloads."""

    service_slug = serializers.CharField(source="service.slug", read_only=True)
    environment_slug = serializers.CharField(
        source="environment.slug",
        read_only=True,
        allow_null=True,
    )
    rule_name = serializers.CharField(source="rule.name", read_only=True)
    rule_type = serializers.CharField(source="rule.rule_type", read_only=True)
    assigned_team_name = serializers.SerializerMethodField()
    assigned_membership_email = serializers.SerializerMethodField()
    last_log_event_summary = serializers.SerializerMethodField()
    last_metric_point_summary = serializers.SerializerMethodField()
    correlated_incidents = serializers.SerializerMethodField()

    class Meta:
        model = Alert
        fields = [
            "id",
            "organization",
            "service",
            "service_slug",
            "environment",
            "environment_slug",
            "rule",
            "rule_name",
            "rule_type",
            "monitoring_module",
            "title",
            "description",
            "severity",
            "status",
            "first_detected_at",
            "last_detected_at",
            "last_notified_at",
            "occurrence_count",
            "fingerprint",
            "group_key",
            "assigned_team",
            "assigned_team_name",
            "assigned_membership",
            "assigned_membership_email",
            "escalation_level",
            "last_escalated_at",
            "snoozed_until",
            "snoozed_at",
            "snoozed_by",
            "snoozed_by_membership",
            "snooze_reason",
            "acknowledged_at",
            "acknowledged_by",
            "acknowledged_by_membership",
            "resolved_at",
            "resolved_by",
            "resolved_by_membership",
            "reopened_at",
            "reopened_by",
            "reopened_by_membership",
            "last_log_event",
            "last_log_event_summary",
            "last_metric_point",
            "last_metric_point_summary",
            "correlated_incidents",
            "created_at",
            "updated_at",
        ]
        read_only_fields = fields

    def get_assigned_team_name(self, obj: Alert) -> str | None:
        return obj.assigned_team.name if obj.assigned_team_id is not None else None

    def get_assigned_membership_email(self, obj: Alert) -> str | None:
        return (
            obj.assigned_membership.user.email
            if obj.assigned_membership_id is not None
            else None
        )

    def get_last_log_event_summary(self, obj: Alert) -> dict[str, object] | None:
        if obj.last_log_event_id is None:
            return None
        ev = obj.last_log_event
        return AlertLastEventSummarySerializer(
            {
                "id": ev.id,
                "source": ev.source,
                "source_event_id": ev.source_event_id,
                "event_type": ev.event_type,
                "severity": ev.severity,
                "occurred_at": ev.occurred_at,
                "received_at": ev.received_at,
                "fingerprint": ev.fingerprint,
            }
        ).data

    def get_last_metric_point_summary(self, obj: Alert) -> dict[str, object] | None:
        if obj.last_metric_point_id is None:
            return None
        pt = obj.last_metric_point
        return AlertLastMetricPointSummarySerializer(
            {
                "id": pt.id,
                "series_id": pt.series_id,
                "metric_name": pt.series.name,
                "metric_type": pt.series.metric_type,
                "unit": pt.series.unit,
                "value": pt.value,
                "timestamp": pt.timestamp,
            }
        ).data

    def get_correlated_incidents(self, obj: Alert) -> list[dict[str, object]]:
        actor = self.context.get("actor")
        if actor is None:
            return []
        perm_cache: dict[tuple[object, object], bool] = self.context.setdefault(
            "_incident_view_perm_cache",
            {},
        )
        items: list[dict[str, object]] = []
        links = sorted(
            obj.incident_links.all(),
            key=lambda link: (not link.is_primary, link.correlated_at),
        )
        for link in links:
            inc = link.incident
            if inc.organization_id != obj.organization_id:
                continue
            cache_key = (inc.service_id, inc.environment_id)
            allowed = perm_cache.get(cache_key)
            if allowed is None:
                allowed = has_permission(
                    actor,
                    "incident.view",
                    obj.organization,
                    resource=inc.service,
                    environment=inc.environment,
                )
                perm_cache[cache_key] = allowed
            if not allowed:
                continue
            items.append(
                {
                    "id": str(inc.id),
                    "link_id": str(link.id),
                    "title": inc.title,
                    "status": inc.status,
                    "severity": inc.severity,
                    "priority": inc.priority,
                    "service_id": str(inc.service_id),
                    "is_primary": link.is_primary,
                }
            )
        return items


class AlertSnoozeSerializer(serializers.Serializer):
    """Validated payload for snoozing an active alert."""

    duration_minutes = serializers.IntegerField(
        min_value=1,
        max_value=43200,
        required=False,
        default=60,
    )
    snoozed_until = serializers.DateTimeField(required=False, allow_null=True, default=None)
    reason = serializers.CharField(max_length=500, required=False, allow_blank=True, default="")


class AlertAssignSerializer(serializers.Serializer):
    """Validated payload for assigning/unassigning an alert team or responder."""

    team_id = serializers.UUIDField(required=False, allow_null=True)
    membership_id = serializers.UUIDField(required=False, allow_null=True)


class AlertEscalateSerializer(serializers.Serializer):
    """Validated payload for manual alert escalation."""

    reason = serializers.CharField(max_length=300, required=False, allow_blank=True, default="")


class AlertEvaluateRulesSerializer(serializers.Serializer):
    """Optional scope filters when triggering synchronous rule evaluation."""

    rule_id = serializers.UUIDField(required=False, allow_null=True, default=None)
    service_id = serializers.UUIDField(required=False, allow_null=True, default=None)


class AlertRuleEvaluationSerializer(serializers.ModelSerializer):
    """Read serializer for AlertRuleEvaluation history records (never exposing raw payloads)."""

    rule_name = serializers.CharField(source="rule.name", read_only=True)
    rule_type = serializers.CharField(source="rule.rule_type", read_only=True)
    suppression_rule_name = serializers.SerializerMethodField()

    class Meta:
        model = AlertRuleEvaluation
        fields = [
            "id",
            "organization",
            "rule",
            "rule_name",
            "rule_type",
            "evaluation_source",
            "alert",
            "suppression_rule",
            "suppression_rule_name",
            "log_event",
            "metric_point",
            "matched",
            "outcome",
            "metric_snapshot",
            "created_at",
        ]
        read_only_fields = fields

    def get_suppression_rule_name(self, obj: AlertRuleEvaluation) -> str | None:
        return obj.suppression_rule.name if obj.suppression_rule_id is not None else None


class AlertSuppressionRuleSerializer(serializers.ModelSerializer):
    """Read serializer for AlertSuppressionRule maintenance/suppression windows."""

    service_slug = serializers.SerializerMethodField()
    environment_slug = serializers.SerializerMethodField()
    rule_name = serializers.SerializerMethodField()
    is_active_now = serializers.SerializerMethodField()

    class Meta:
        model = AlertSuppressionRule
        fields = [
            "id",
            "organization",
            "name",
            "description",
            "service",
            "service_slug",
            "environment",
            "environment_slug",
            "rule",
            "rule_name",
            "monitoring_module",
            "max_severity",
            "allow_critical_suppression",
            "starts_at",
            "ends_at",
            "reason",
            "is_revoked",
            "revoked_at",
            "revoked_by",
            "revoked_by_membership",
            "created_by",
            "created_by_membership",
            "is_active_now",
            "created_at",
            "updated_at",
        ]
        read_only_fields = fields

    def get_service_slug(self, obj: AlertSuppressionRule) -> str | None:
        return obj.service.slug if obj.service_id is not None else None

    def get_environment_slug(self, obj: AlertSuppressionRule) -> str | None:
        return obj.environment.slug if obj.environment_id is not None else None

    def get_rule_name(self, obj: AlertSuppressionRule) -> str | None:
        return obj.rule.name if obj.rule_id is not None else None

    def get_is_active_now(self, obj: AlertSuppressionRule) -> bool:
        now = timezone.now()
        return (not obj.is_revoked) and (obj.starts_at <= now < obj.ends_at)


class AlertSuppressionRuleCreateSerializer(serializers.Serializer):
    """Validated request body for creating an AlertSuppressionRule."""

    name = serializers.CharField(max_length=160)
    description = serializers.CharField(required=False, allow_blank=True, default="")
    service_id = serializers.UUIDField(required=False, allow_null=True, default=None)
    environment_id = serializers.UUIDField(required=False, allow_null=True, default=None)
    rule_id = serializers.UUIDField(required=False, allow_null=True, default=None)
    monitoring_module = serializers.CharField(required=False, allow_blank=True, default="")
    max_severity = serializers.ChoiceField(
        choices=LogEvent.Severity.choices,
        default=LogEvent.Severity.ERROR,
        required=False,
    )
    allow_critical_suppression = serializers.BooleanField(default=False, required=False)
    starts_at = serializers.DateTimeField()
    ends_at = serializers.DateTimeField()
    reason = serializers.CharField(max_length=500, required=False, allow_blank=True, default="")


class AlertGroupSerializer(serializers.Serializer):
    """Serializer for RBAC-filtered correlated alert clusters."""

    group_key = serializers.CharField()
    group_by = serializers.CharField()
    title = serializers.CharField()
    service_slugs = serializers.ListField(child=serializers.CharField())
    total_alerts = serializers.IntegerField()
    open_count = serializers.IntegerField()
    acknowledged_count = serializers.IntegerField()
    snoozed_count = serializers.IntegerField()
    resolved_count = serializers.IntegerField()
    total_occurrences = serializers.IntegerField()
    highest_severity = serializers.CharField()
    latest_detected_at = serializers.DateTimeField()
    correlated_incidents = serializers.ListField(child=serializers.DictField())
    alerts = serializers.SerializerMethodField()

    def get_alerts(self, obj: dict[str, object]) -> list[dict[str, object]]:
        alerts = obj.get("alerts") or []
        return AlertSerializer(alerts, many=True, context=self.context).data


# ---------------------------------------------------------------------------
# L7 Alert Intelligence Request Serializers
# ---------------------------------------------------------------------------


class AlertDuplicateDecisionSerializer(serializers.Serializer):
    """Validated payload for explicit operator duplicate/false-positive decisions."""

    target_alert_id = serializers.UUIDField()
    classification = serializers.ChoiceField(choices=AlertDuplicateLink.Classification.choices)
    is_false_positive_confirmed = serializers.BooleanField(default=False, required=False)
    operator_note = serializers.CharField(max_length=1000, required=False, allow_blank=True, default="")


class AlertCreateIncidentSerializer(serializers.Serializer):
    """Validated payload for controlled incident creation from an Alert."""

    title = serializers.CharField(max_length=240, required=False, allow_blank=True, default="")
    description = serializers.CharField(max_length=4000, required=False, allow_blank=True, default="")
    priority = serializers.ChoiceField(
        choices=[("P1", "P1"), ("P2", "P2"), ("P3", "P3"), ("P4", "P4")],
        required=False,
        allow_null=True,
        default=None,
    )


class AlertLinkIncidentSerializer(serializers.Serializer):
    """Validated payload for linking an Alert to an existing Incident."""

    incident_id = serializers.UUIDField()
    reason = serializers.CharField(max_length=300, required=False, allow_blank=True, default="")


class AlertPersistedGroupCreateSerializer(serializers.Serializer):
    """Validated payload for creating or updating a persisted explainable AlertGroup."""

    group_key = serializers.CharField(max_length=255)
    title = serializers.CharField(max_length=240)
    alert_ids = serializers.ListField(
        child=serializers.UUIDField(),
        min_length=1,
        max_length=50,
    )
    correlation_basis = serializers.CharField(
        max_length=64,
        required=False,
        default="structured_signals",
    )
    summary_notes = serializers.CharField(max_length=1000, required=False, allow_blank=True, default="")


class AlertGroupMemberDecideSerializer(serializers.Serializer):
    """Validated payload for explicit operator confirm/reject on AlertGroupMembership."""

    alert_id = serializers.UUIDField()
    relationship_classification = serializers.ChoiceField(
        choices=AlertGroupMembership.RelationshipClassification.choices
    )
    decision = serializers.ChoiceField(choices=[("confirm", "Confirm"), ("reject", "Reject")])
    operator_note = serializers.CharField(max_length=1000)

