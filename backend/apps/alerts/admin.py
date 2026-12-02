"""Django technical admin registration for Phase 5.5 Alert Engine models."""

from django.contrib import admin

from apps.alerts.models import Alert, AlertRule, AlertRuleEvaluation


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
        "occurrence_count",
        "first_detected_at",
        "last_detected_at",
    )
    list_filter = ("monitoring_module", "severity", "status")
    search_fields = (
        "organization__slug",
        "service__slug",
        "environment__slug",
        "title",
        "fingerprint",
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


@admin.register(AlertRuleEvaluation)
class AlertRuleEvaluationAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "organization",
        "rule",
        "log_event",
        "alert",
        "matched",
        "outcome",
        "created_at",
    )
    list_filter = ("matched", "outcome")
    search_fields = ("organization__slug", "rule__name")
    readonly_fields = (
        "id",
        "organization",
        "rule",
        "log_event",
        "alert",
        "matched",
        "outcome",
        "metric_snapshot",
        "created_at",
        "updated_at",
    )

    def has_delete_permission(self, request, obj=None) -> bool:
        return False
