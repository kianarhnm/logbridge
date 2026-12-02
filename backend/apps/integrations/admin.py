"""Django technical admin registration for Phase 5.7 OpenTelemetry integration models."""

from django.contrib import admin

from apps.integrations.models import (
    IntegrationCheckRun,
    IntegrationCredential,
    IntegrationDefinition,
    ServiceIntegration,
)


@admin.register(IntegrationDefinition)
class IntegrationDefinitionAdmin(admin.ModelAdmin):
    list_display = ("code", "name", "monitoring_module", "protocol", "is_active", "created_at")
    list_filter = ("monitoring_module", "protocol", "is_active")
    search_fields = ("code", "name")
    readonly_fields = ("id", "created_at", "updated_at")

    def has_delete_permission(self, request, obj=None) -> bool:
        return False


@admin.register(ServiceIntegration)
class ServiceIntegrationAdmin(admin.ModelAdmin):
    list_display = (
        "organization",
        "service",
        "environment",
        "definition",
        "monitoring_module",
        "name",
        "status",
        "last_success_at",
        "last_failure_at",
    )
    list_filter = ("status", "monitoring_module", "definition")
    search_fields = ("organization__slug", "service__slug", "environment__slug", "name")
    readonly_fields = (
        "id",
        "last_success_at",
        "last_failure_at",
        "last_error_code",
        "last_error_summary",
        "created_at",
        "updated_at",
    )

    def has_delete_permission(self, request, obj=None) -> bool:
        return False


@admin.register(IntegrationCredential)
class IntegrationCredentialAdmin(admin.ModelAdmin):
    list_display = (
        "integration",
        "name",
        "key_id",
        "status",
        "expires_at",
        "last_used_at",
        "created_at",
    )
    list_filter = ("status",)
    search_fields = ("organization__slug", "service__slug", "environment__slug", "name", "key_id")
    exclude = ("secret_hash",)
    readonly_fields = ("id", "key_id", "last_used_at", "created_at", "updated_at")

    def has_delete_permission(self, request, obj=None) -> bool:
        return False


@admin.register(IntegrationCheckRun)
class IntegrationCheckRunAdmin(admin.ModelAdmin):
    list_display = (
        "integration",
        "check_type",
        "status",
        "failure_code",
        "started_at",
        "completed_at",
    )
    list_filter = ("check_type", "status")
    search_fields = ("organization__slug", "integration__name", "failure_code")
    readonly_fields = (
        "id",
        "organization",
        "integration",
        "started_at",
        "completed_at",
        "status",
        "failure_code",
        "diagnostic_summary",
        "details",
        "created_at",
    )

    def has_delete_permission(self, request, obj=None) -> bool:
        return False
