"""Django Admin registrations for Secure Expert Collaboration & Knowledge models."""

from __future__ import annotations

from django.contrib import admin

from apps.collaboration.models import (
    CollaborationAccessGrant,
    CollaborationMessage,
    CollaborationRequest,
    EvidenceShare,
    ExpertProfile,
    ExpertSkillQualification,
    KnowledgeArticle,
    Skill,
)


@admin.register(Skill)
class SkillAdmin(admin.ModelAdmin):
    list_display = ("name", "slug", "created_at")
    search_fields = ("name", "slug")


@admin.register(ExpertProfile)
class ExpertProfileAdmin(admin.ModelAdmin):
    list_display = (
        "user",
        "headline",
        "years_of_experience",
        "availability_status",
        "is_active",
        "is_collaboration_permitted",
        "created_at",
    )
    list_filter = ("availability_status", "is_active", "is_collaboration_permitted")
    search_fields = ("user__email", "headline")


@admin.register(ExpertSkillQualification)
class ExpertSkillQualificationAdmin(admin.ModelAdmin):
    list_display = (
        "expert",
        "skill",
        "is_verified",
        "proficiency_level",
        "years_experience",
        "verified_at",
    )
    list_filter = ("is_verified", "proficiency_level")
    search_fields = ("expert__user__email", "skill__slug", "skill__name")



@admin.register(CollaborationRequest)
class CollaborationRequestAdmin(admin.ModelAdmin):
    list_display = (
        "title",
        "organization",
        "incident",
        "selected_expert",
        "status",
        "resolution_status",
        "created_at",
    )
    list_filter = ("status", "resolution_status")
    search_fields = ("title", "organization__slug", "incident__title")


@admin.register(CollaborationAccessGrant)
class CollaborationAccessGrantAdmin(admin.ModelAdmin):
    list_display = (
        "collaboration_request",
        "expert",
        "incident",
        "status",
        "starts_at",
        "expires_at",
        "revoked_at",
    )
    list_filter = ("status",)


@admin.register(EvidenceShare)
class EvidenceShareAdmin(admin.ModelAdmin):
    list_display = (
        "collaboration_request",
        "version",
        "is_active",
        "approved_by",
        "approved_at",
    )
    list_filter = ("is_active",)


@admin.register(CollaborationMessage)
class CollaborationMessageAdmin(admin.ModelAdmin):
    list_display = (
        "collaboration_request",
        "sender_role",
        "message_type",
        "sender",
        "created_at",
    )
    list_filter = ("sender_role", "message_type")


@admin.register(KnowledgeArticle)
class KnowledgeArticleAdmin(admin.ModelAdmin):
    list_display = (
        "title",
        "organization",
        "visibility",
        "status",
        "published_at",
        "created_at",
    )
    list_filter = ("visibility", "status")
    search_fields = ("title", "organization__slug")
