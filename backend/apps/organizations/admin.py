"""Django technical admin registration for organization models."""

from django.contrib import admin

from apps.organizations.models import (
    Department,
    Organization,
    OrganizationInvitation,
    OrganizationMembership,
    Team,
    TeamMembership,
)


@admin.register(Organization)
class OrganizationAdmin(admin.ModelAdmin):
    list_display = ("name", "slug", "status", "created_by", "created_at")
    list_filter = ("status",)
    search_fields = ("name", "slug", "legal_name")
    readonly_fields = ("id", "created_by", "created_at", "updated_at")


@admin.register(OrganizationMembership)
class OrganizationMembershipAdmin(admin.ModelAdmin):
    list_display = ("organization", "user", "status", "is_owner", "joined_at", "created_at")
    list_filter = ("status", "is_owner")
    search_fields = ("organization__slug", "user__email")
    readonly_fields = ("id", "created_at", "updated_at")


@admin.register(OrganizationInvitation)
class OrganizationInvitationAdmin(admin.ModelAdmin):
    list_display = ("organization", "invited_email", "status", "expires_at", "accepted_at")
    list_filter = ("status",)
    search_fields = ("organization__slug", "invited_email")
    readonly_fields = (
        "id",
        "token_hash",
        "invited_by",
        "accepted_at",
        "accepted_by",
        "revoked_at",
        "created_at",
        "updated_at",
    )


@admin.register(Department)
class DepartmentAdmin(admin.ModelAdmin):
    list_display = ("name", "slug", "organization", "created_at")
    search_fields = ("name", "slug", "organization__slug")
    readonly_fields = ("id", "created_at", "updated_at")


@admin.register(Team)
class TeamAdmin(admin.ModelAdmin):
    list_display = ("name", "slug", "organization", "department", "created_at")
    search_fields = ("name", "slug", "organization__slug")
    readonly_fields = ("id", "created_at", "updated_at")


@admin.register(TeamMembership)
class TeamMembershipAdmin(admin.ModelAdmin):
    list_display = ("organization", "team", "organization_membership", "created_at")
    search_fields = ("organization__slug", "team__name", "organization_membership__user__email")
    readonly_fields = ("id", "created_at", "updated_at")
