"""Django technical admin registration for RBAC models."""

from django.contrib import admin

from apps.rbac.models import (
    AuthorizationAuditLog,
    EnvironmentAccessGrant,
    MembershipRole,
    Permission,
    ResourceMembershipRole,
    Role,
    RolePermission,
    ServiceAccessGrant,
)


@admin.register(Permission)
class PermissionAdmin(admin.ModelAdmin):
    list_display = ("code", "category", "scope_type", "module_code", "is_implemented", "is_active")
    list_filter = ("category", "scope_type", "module_code", "is_implemented", "is_active")
    search_fields = ("code", "name")
    readonly_fields = ("id", "code", "created_at", "updated_at")


@admin.register(Role)
class RoleAdmin(admin.ModelAdmin):
    list_display = ("name", "slug", "scope_type", "organization", "is_system", "is_active")
    list_filter = ("scope_type", "is_system", "is_assignable", "is_active")
    search_fields = ("name", "slug", "organization__slug")
    readonly_fields = ("id", "created_at", "updated_at")


@admin.register(RolePermission)
class RolePermissionAdmin(admin.ModelAdmin):
    list_display = ("role", "permission", "created_at")
    search_fields = ("role__slug", "permission__code")
    readonly_fields = ("id", "created_at", "updated_at")


@admin.register(MembershipRole)
class MembershipRoleAdmin(admin.ModelAdmin):
    list_display = ("organization_membership", "role", "assigned_by", "assigned_at")
    search_fields = ("organization_membership__user__email", "role__slug")
    readonly_fields = ("id", "created_at", "updated_at")


@admin.register(ServiceAccessGrant)
class ServiceAccessGrantAdmin(admin.ModelAdmin):
    list_display = (
        "organization_membership",
        "service",
        "granted_by",
        "expires_at",
        "revoked_at",
        "created_at",
    )
    list_filter = ("revoked_at", "expires_at")
    search_fields = (
        "organization_membership__user__email",
        "service__slug",
        "service__organization__slug",
    )
    readonly_fields = ("id", "created_at", "updated_at")

    def has_delete_permission(self, request, obj=None) -> bool:
        return False


@admin.register(EnvironmentAccessGrant)
class EnvironmentAccessGrantAdmin(admin.ModelAdmin):
    list_display = (
        "organization_membership",
        "environment",
        "granted_by",
        "expires_at",
        "revoked_at",
        "created_at",
    )
    list_filter = ("revoked_at", "expires_at")
    search_fields = (
        "organization_membership__user__email",
        "environment__slug",
        "environment__service__slug",
    )
    readonly_fields = ("id", "created_at", "updated_at")

    def has_delete_permission(self, request, obj=None) -> bool:
        return False


@admin.register(ResourceMembershipRole)
class ResourceMembershipRoleAdmin(admin.ModelAdmin):
    list_display = (
        "service_access_grant",
        "environment_access_grant",
        "role",
        "assigned_by",
        "assigned_at",
    )
    search_fields = (
        "role__slug",
        "service_access_grant__service__slug",
        "environment_access_grant__environment__slug",
    )
    readonly_fields = ("id", "created_at", "updated_at")


@admin.register(AuthorizationAuditLog)
class AuthorizationAuditLogAdmin(admin.ModelAdmin):
    list_display = ("organization", "actor", "action", "target_type", "outcome", "created_at")
    list_filter = ("action", "outcome")
    search_fields = ("organization__slug", "actor__email", "target_id", "correlation_id")
    readonly_fields = (
        "id",
        "organization",
        "actor",
        "action",
        "target_type",
        "target_id",
        "outcome",
        "correlation_id",
        "metadata",
        "created_at",
        "updated_at",
    )

    def has_add_permission(self, request) -> bool:
        return False

    def has_change_permission(self, request, obj=None) -> bool:
        return False

    def has_delete_permission(self, request, obj=None) -> bool:
        return False
