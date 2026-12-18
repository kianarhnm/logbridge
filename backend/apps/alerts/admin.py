"""Django technical admin registration for Alert Engine models."""

from django.contrib import admin

from apps.alerts.models import Alert, AlertRule, AlertRuleEvaluation, AlertSuppressionRule


@admin.register(AlertRule)
class AlertRuleAdmin(admin.ModelAdmin):
    list_display = (
        "organization",
        "service",
        "environment",
        "name",
        "rule_type",
        "monitoring_module",
        "severity",
        "owner_team",
        "is_enabled",
        "is_archived",
        "created_at",
    )
    list_filter = ("rule_type", "monitoring_module", "severity", "is_enabled", "is_archived")
    search_fields = ("organization__slug", "service__slug", "environment__slug", "name")
    readonly_fields = ("id", "created_at", "updated_at")

    def has_delete_permission(self, request, obj=None) -> bool:
        return False


@admin.register(Alert)
class AlertAdmin(admin.ModelAdmin):
    list_display = (
        "organization",
        "service",
        "environment",
        "title",
        "severity",
        "status",
        "assigned_team",
        "escalation_level",
        "occurrence_count",
        "first_detected_at",
        "last_detected_at",
    )
    list_filter = ("monitoring_module", "severity", "status", "escalation_level")
    search_fields = (
        "organization__slug",
        "service__slug",
        "environment__slug",
        "title",
        "fingerprint",
        "group_key",
    )
    readonly_fields = (
        "id",
        "organization",
        "service",
        "environment",
        "rule",
        "fingerprint",
        "first_detected_at",
        "last_detected_at",
        "last_notified_at",
        "occurrence_count",
        "created_at",
        "updated_at",
    )

    def has_delete_permission(self, request, obj=None) -> bool:
        return False


@admin.register(AlertSuppressionRule)
class AlertSuppressionRuleAdmin(admin.ModelAdmin):
    list_display = (
        "organization",
        "name",
        "service",
        "environment",
        "monitoring_module",
        "max_severity",
        "allow_critical_suppression",
        "starts_at",
        "ends_at",
        "is_revoked",
    )
    list_filter = ("monitoring_module", "max_severity", "allow_critical_suppression", "is_revoked")
    search_fields = ("organization__slug", "service__slug", "name", "reason")
    readonly_fields = ("id", "created_at", "updated_at", "revoked_at")

    def has_delete_permission(self, request, obj=None) -> bool:
        return False


@admin.register(AlertRuleEvaluation)
class AlertRuleEvaluationAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "organization",
        "rule",
        "evaluation_source",
        "log_event",
        "metric_point",
        "alert",
        "matched",
        "outcome",
        "created_at",
    )
    list_filter = ("evaluation_source", "matched", "outcome")
    search_fields = ("organization__slug", "rule__name")
    readonly_fields = (
        "id",
        "organization",
        "rule",
        "evaluation_source",
        "log_event",
        "metric_point",
        "alert",
        "suppression_rule",
        "matched",
        "outcome",
        "metric_snapshot",
        "created_at",
        "updated_at",
    )

    def has_delete_permission(self, request, obj=None) -> bool:
        return False
