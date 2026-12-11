"""Serializers for platform governance, expert verification, audit logs, and support access."""

from __future__ import annotations

from rest_framework import serializers

from apps.collaboration.models import CollaborationRequest, ExpertProfile
from apps.collaboration.serializers import _serialize_expert_qualifications
from apps.organizations.models import Organization
from apps.platform_admin.models import SupportAccessSession
from apps.rbac.models import AuthorizationAuditLog


class PlatformOrganizationSummarySerializer(serializers.ModelSerializer):
    """Sanitized organization summary with operational counts (zero telemetry/secrets)."""

    member_count = serializers.IntegerField(read_only=True)
    service_count = serializers.IntegerField(read_only=True)
    open_incident_count = serializers.IntegerField(read_only=True)
    collaboration_count = serializers.IntegerField(read_only=True)

    class Meta:
        model = Organization
        fields = [
            "id",
            "name",
            "slug",
            "status",
            "industry",
            "country_code",
            "timezone_name",
            "member_count",
            "service_count",
            "open_incident_count",
            "collaboration_count",
            "created_at",
            "updated_at",
        ]
        read_only_fields = fields


class PlatformOrganizationActionSerializer(serializers.Serializer):
    """Validated payload for suspending or reactivating an organization."""

    reason = serializers.CharField(max_length=500, min_length=3)


class PlatformExpertSerializer(serializers.ModelSerializer):
    """Platform-facing summary of an external expert profile."""

    user_id = serializers.UUIDField(source="user.id", read_only=True)
    user_email = serializers.EmailField(source="user.email", read_only=True)
    full_name = serializers.SerializerMethodField()
    skill_names = serializers.SerializerMethodField()
    skill_qualifications = serializers.SerializerMethodField()
    is_eligible_for_collaboration = serializers.BooleanField(read_only=True)

    class Meta:
        model = ExpertProfile
        fields = [
            "id",
            "user_id",
            "user_email",
            "full_name",
            "headline",
            "professional_summary",
            "availability_status",
            "years_of_experience",
            "specialty_modules",
            "service_domains",
            "is_active",
            "is_collaboration_permitted",
            "is_eligible_for_collaboration",
            "skill_names",
            "skill_qualifications",
            "created_at",
            "updated_at",
        ]
        read_only_fields = fields

    def get_full_name(self, obj: ExpertProfile) -> str:
        first_name = (getattr(obj.user, "first_name", "") or "").strip()
        last_name = (getattr(obj.user, "last_name", "") or "").strip()
        full = f"{first_name} {last_name}".strip()
        return full or obj.user.email

    def get_skill_names(self, obj: ExpertProfile) -> list[str]:
        return [skill.name for skill in obj.skills.all()]

    def get_skill_qualifications(self, obj: ExpertProfile) -> list[dict]:
        return _serialize_expert_qualifications(obj)


class PlatformExpertModerationSerializer(serializers.Serializer):
    """Validated payload for verifying or suspending an external expert."""

    reason = serializers.CharField(max_length=500, required=False, allow_blank=True, default="")


class PlatformExpertVerifySkillsSerializer(serializers.Serializer):
    """Validated payload for Platform Admin per-skill verification."""

    verified_skill_slugs = serializers.ListField(
        child=serializers.CharField(max_length=80),
        required=False,
        default=list,
    )
    unverify_skill_slugs = serializers.ListField(
        child=serializers.CharField(max_length=80),
        required=False,
        default=list,
    )
    verification_note = serializers.CharField(
        max_length=240,
        required=False,
        allow_blank=True,
        default="",
    )


class PlatformAuditLogSerializer(serializers.ModelSerializer):
    """Cross-tenant and platform-scoped immutable audit log serializer."""

    organization_slug = serializers.SerializerMethodField()
    organization_name = serializers.SerializerMethodField()
    actor_email = serializers.SerializerMethodField()

    class Meta:
        model = AuthorizationAuditLog
        fields = [
            "id",
            "organization",
            "organization_slug",
            "organization_name",
            "actor",
            "actor_email",
            "action",
            "target_type",
            "target_id",
            "outcome",
            "correlation_id",
            "metadata",
            "created_at",
        ]
        read_only_fields = fields

    def get_organization_slug(self, obj: AuthorizationAuditLog) -> str | None:
        return obj.organization.slug if obj.organization_id else None

    def get_organization_name(self, obj: AuthorizationAuditLog) -> str | None:
        return obj.organization.name if obj.organization_id else "Platform"

    def get_actor_email(self, obj: AuthorizationAuditLog) -> str | None:
        return obj.actor.email if obj.actor_id else None


class SupportAccessSessionSerializer(serializers.ModelSerializer):
    """Read serializer for consented support access sessions."""

    organization_slug = serializers.CharField(source="organization.slug", read_only=True)
    organization_name = serializers.CharField(source="organization.name", read_only=True)
    requested_by_email = serializers.EmailField(source="requested_by.email", read_only=True)
    approved_by_email = serializers.SerializerMethodField()
    revoked_by_email = serializers.SerializerMethodField()
    is_currently_effective = serializers.BooleanField(read_only=True)

    class Meta:
        model = SupportAccessSession
        fields = [
            "id",
            "organization",
            "organization_slug",
            "organization_name",
            "requested_by",
            "requested_by_email",
            "approved_by",
            "approved_by_email",
            "revoked_by",
            "revoked_by_email",
            "reason",
            "scope_summary",
            "requested_duration_hours",
            "denial_reason",
            "starts_at",
            "expires_at",
            "revoked_at",
            "status",
            "is_currently_effective",
            "created_at",
            "updated_at",
        ]
        read_only_fields = fields

    def get_approved_by_email(self, obj: SupportAccessSession) -> str | None:
        return obj.approved_by.email if obj.approved_by_id else None

    def get_revoked_by_email(self, obj: SupportAccessSession) -> str | None:
        return obj.revoked_by.email if obj.revoked_by_id else None


class SupportAccessSessionCreateSerializer(serializers.Serializer):
    """Validated payload for requesting consented support access to an organization."""

    organization_id = serializers.UUIDField()
    reason = serializers.CharField(max_length=1000, min_length=5)
    scope_summary = serializers.CharField(
        max_length=240,
        required=False,
        default="read_only_operational_metadata",
    )
    duration_hours = serializers.IntegerField(
        min_value=1,
        max_value=72,
        required=False,
        default=4,
    )


class SupportAccessSessionApproveSerializer(serializers.Serializer):
    """Validated payload for an organization admin approving a requested support session."""

    duration_hours = serializers.IntegerField(
        min_value=1,
        max_value=72,
        required=False,
        allow_null=True,
        default=None,
    )


class SupportAccessSessionDenySerializer(serializers.Serializer):
    """Validated payload for an organization admin denying a support session request."""

    denial_reason = serializers.CharField(
        max_length=300,
        required=False,
        allow_blank=True,
        default="",
    )


class PlatformMarketplaceOpsSerializer(serializers.ModelSerializer):
    """Sanitized platform-wide collaboration & marketplace funnel summary."""

    organization_slug = serializers.CharField(source="organization.slug", read_only=True)
    organization_name = serializers.CharField(source="organization.name", read_only=True)
    incident_title = serializers.CharField(source="incident.title", read_only=True)
    incident_severity = serializers.CharField(source="incident.severity", read_only=True)
    service_slug = serializers.CharField(source="incident.service.slug", read_only=True)
    selected_expert_email = serializers.SerializerMethodField()
    proposal_count = serializers.IntegerField(read_only=True)
    submitted_proposal_count = serializers.IntegerField(read_only=True)
    approved_share_count = serializers.IntegerField(read_only=True)
    active_grant_count = serializers.IntegerField(read_only=True)

    class Meta:
        model = CollaborationRequest
        fields = [
            "id",
            "title",
            "organization",
            "organization_slug",
            "organization_name",
            "incident",
            "incident_title",
            "incident_severity",
            "service_slug",
            "status",
            "resolution_status",
            "is_open_marketplace",
            "budget_summary",
            "selected_expert",
            "selected_expert_email",
            "proposal_count",
            "submitted_proposal_count",
            "approved_share_count",
            "active_grant_count",
            "published_to_marketplace_at",
            "created_at",
            "updated_at",
        ]
        read_only_fields = fields

    def get_selected_expert_email(self, obj: CollaborationRequest) -> str | None:
        if obj.selected_expert_id and obj.selected_expert.user_id:
            return obj.selected_expert.user.email
        return None
