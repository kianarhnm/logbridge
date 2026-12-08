"""Django technical admin registration for Service Registry models."""

from django.contrib import admin

from apps.services.models import (
    Environment,
    Service,
    ServiceDependency,
    ServiceDependencyHistory,
)


@admin.register(Service)
class ServiceAdmin(admin.ModelAdmin):
    list_display = (
        "name",
        "slug",
        "organization",
        "service_type",
        "criticality",
        "lifecycle_status",
        "owner_team",
    )
    list_filter = ("service_type", "criticality", "lifecycle_status")
    search_fields = ("name", "slug", "organization__slug")
    readonly_fields = ("id", "created_at", "updated_at")


@admin.register(Environment)
class EnvironmentAdmin(admin.ModelAdmin):
    list_display = (
        "name",
        "slug",
        "service",
        "environment_type",
        "is_restricted",
        "lifecycle_status",
    )
    list_filter = ("environment_type", "is_restricted", "lifecycle_status")
    search_fields = ("name", "slug", "service__slug", "service__organization__slug")
    readonly_fields = ("id", "created_at", "updated_at")


@admin.register(ServiceDependency)
class ServiceDependencyAdmin(admin.ModelAdmin):
    list_display = (
        "source_service",
        "target_service",
        "dependency_type",
        "protocol",
        "status",
        "source_mode",
        "created_by",
        "created_at",
    )
    list_filter = ("dependency_type", "protocol", "status", "source_mode")
    search_fields = ("source_service__slug", "target_service__slug")
    readonly_fields = ("id", "created_at", "updated_at")


@admin.register(ServiceDependencyHistory)
class ServiceDependencyHistoryAdmin(admin.ModelAdmin):
    list_display = (
        "organization",
        "source_service",
        "target_service",
        "action",
        "actor",
        "created_at",
    )
    list_filter = ("action",)
    search_fields = ("source_service__slug", "target_service__slug", "summary")
    readonly_fields = ("id", "created_at", "updated_at")
