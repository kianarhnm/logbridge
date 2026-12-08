"""Django admin registration for Incident Management models."""

from django.contrib import admin

from apps.incidents.models import (
    Incident,
    IncidentAlert,
    IncidentCorrelationDecision,
    IncidentCorrelationLink,
    IncidentRootCauseAssessment,
    IncidentTimelineEvent,
)


@admin.register(Incident)
class IncidentAdmin(admin.ModelAdmin):
    list_display = (
        "organization",
        "service",
        "environment",
        "title",
        "severity",
        "status",
        "occurrence_count",
        "assigned_to",
        "created_at",
    )
    list_filter = ("monitoring_module", "severity", "status")
    search_fields = ("organization__slug", "service__slug", "environment__slug", "title")
    readonly_fields = ("id", "correlation_key", "occurrence_count", "created_at", "updated_at")

    def has_delete_permission(self, request, obj=None) -> bool:
        return False


@admin.register(IncidentAlert)
class IncidentAlertAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "organization",
        "incident",
        "alert",
        "is_primary",
        "last_correlated_occurrence_count",
        "correlated_at",
    )
    list_filter = ("is_primary",)
    search_fields = ("organization__slug", "incident__title", "alert__title")
    readonly_fields = ("id", "created_at", "updated_at")

    def has_delete_permission(self, request, obj=None) -> bool:
        return False


@admin.register(IncidentTimelineEvent)
class IncidentTimelineEventAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "organization",
        "incident",
        "event_type",
        "actor",
        "occurred_at",
    )
    list_filter = ("event_type",)
    search_fields = ("organization__slug", "incident__title", "summary")
    readonly_fields = ("id", "occurred_at", "created_at", "updated_at")

    def has_delete_permission(self, request, obj=None) -> bool:
        return False


@admin.register(IncidentCorrelationLink)
class IncidentCorrelationLinkAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "organization",
        "incident",
        "link_category",
        "relationship_direction",
        "correlation_score",
        "confidence_level",
        "status",
        "detected_at",
    )
    list_filter = ("link_category", "relationship_direction", "confidence_level", "status")
    search_fields = ("organization__slug", "incident__title", "correlation_rule_key")
    readonly_fields = ("id", "created_at", "updated_at")

    def has_delete_permission(self, request, obj=None) -> bool:
        return False


@admin.register(IncidentRootCauseAssessment)
class IncidentRootCauseAssessmentAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "organization",
        "incident",
        "assessment_version",
        "trigger_reason",
        "top_candidate_service",
        "top_confidence_level",
        "is_latest",
        "evaluated_at",
    )
    list_filter = ("top_confidence_level", "is_latest", "trigger_reason")
    search_fields = ("organization__slug", "incident__title", "top_candidate_service__name")
    readonly_fields = ("id", "created_at", "updated_at")

    def has_delete_permission(self, request, obj=None) -> bool:
        return False


@admin.register(IncidentCorrelationDecision)
class IncidentCorrelationDecisionAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "organization",
        "incident",
        "target_type",
        "decision",
        "decided_by",
        "decided_at",
    )
    list_filter = ("target_type", "decision")
    search_fields = ("organization__slug", "incident__title", "decided_by__email", "reason")
    readonly_fields = ("id", "decided_at", "created_at", "updated_at")

    def has_delete_permission(self, request, obj=None) -> bool:
        return False
