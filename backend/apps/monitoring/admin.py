"""Django technical admin registration for Phase 5.3 monitoring module models."""

from django.contrib import admin

from apps.monitoring.models import OrganizationModule, ServiceMonitoringModule


@admin.register(OrganizationModule)
class OrganizationModuleAdmin(admin.ModelAdmin):
    list_display = (
        "organization",
        "module_code",
        "is_active",
        "activated_at",
        "deactivated_at",
        "activated_by",
    )
    list_filter = ("module_code", "is_active")
    search_fields = ("organization__slug", "module_code", "activated_by__email")
    readonly_fields = ("id", "created_at", "updated_at")

    def has_delete_permission(self, request, obj=None) -> bool:
        return False


@admin.register(ServiceMonitoringModule)
class ServiceMonitoringModuleAdmin(admin.ModelAdmin):
    list_display = (
        "service",
        "module_code",
        "is_active",
        "organization_module",
        "assigned_at",
        "deactivated_at",
        "assigned_by",
    )
    list_filter = ("module_code", "is_active")
    search_fields = (
        "service__slug",
        "service__organization__slug",
        "module_code",
        "assigned_by__email",
    )
    readonly_fields = ("id", "created_at", "updated_at")

    def has_delete_permission(self, request, obj=None) -> bool:
        return False
