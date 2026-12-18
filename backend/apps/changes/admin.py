"""Django admin registration for Change Impact Analysis models."""

from django.contrib import admin

from apps.changes.models import (
    ChangeEvent,
    ChangeEventService,
    ChangeImpactAnalysis,
    ChangeIncidentLink,
)


@admin.register(ChangeEvent)
class ChangeEventAdmin(admin.ModelAdmin):
    list_display = ("title", "organization", "change_type", "status", "environment_type", "started_at")
    list_filter = ("change_type", "status", "environment_type")
    search_fields = ("title", "release_identifier", "initiator_label")
    readonly_fields = ("id", "created_at", "updated_at")

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(ChangeEventService)
class ChangeEventServiceAdmin(admin.ModelAdmin):
    list_display = ("change_event", "service", "environment", "organization")
    readonly_fields = ("id", "created_at", "updated_at")


@admin.register(ChangeIncidentLink)
class ChangeIncidentLinkAdmin(admin.ModelAdmin):
    list_display = ("change_event", "incident", "relationship_label", "created_at")
    list_filter = ("relationship_label",)
    readonly_fields = ("id", "created_at", "updated_at")


@admin.register(ChangeImpactAnalysis)
class ChangeImpactAnalysisAdmin(admin.ModelAdmin):
    list_display = (
        "change_event",
        "association_level",
        "confidence_score",
        "baseline_window_minutes",
        "post_window_minutes",
        "created_at",
    )
    list_filter = ("association_level", "has_sufficient_telemetry")
    readonly_fields = ("id", "created_at", "updated_at")

    def has_delete_permission(self, request, obj=None):
        return False
