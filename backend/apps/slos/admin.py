"""Django admin registration for Service Level Objectives."""

from django.contrib import admin

from apps.slos.models import ServiceLevelObjective, SLOEvaluationSnapshot


@admin.register(ServiceLevelObjective)
class ServiceLevelObjectiveAdmin(admin.ModelAdmin):
    list_display = (
        "organization",
        "service",
        "environment",
        "name",
        "sli_type",
        "target_pct",
        "window_days",
        "status",
        "last_evaluated_at",
    )
    list_filter = ("sli_type", "window_days", "status")
    search_fields = ("organization__slug", "service__slug", "name")
    readonly_fields = ("id", "created_at", "updated_at", "last_evaluated_at")

    def has_delete_permission(self, request, obj=None) -> bool:
        return False


@admin.register(SLOEvaluationSnapshot)
class SLOEvaluationSnapshotAdmin(admin.ModelAdmin):
    list_display = (
        "organization",
        "slo",
        "data_status",
        "sli_value",
        "target_pct",
        "burn_rate",
        "total_events",
        "evaluated_at",
    )
    list_filter = ("data_status", "is_exhausted", "breaching_burn_rate")
    search_fields = ("organization__slug", "slo__name")
    readonly_fields = ("id", "created_at", "updated_at", "evaluated_at")

    def has_delete_permission(self, request, obj=None) -> bool:
        return False
