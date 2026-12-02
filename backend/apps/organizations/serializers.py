"""Serializers for LogBridge organization, membership, invitation, and structure APIs."""

from __future__ import annotations

from rest_framework import serializers

from apps.accounts.managers import UserManager
from apps.organizations.models import (
    Department,
    Organization,
    OrganizationInvitation,
    OrganizationMembership,
    Team,
    TeamMembership,
)


class OrganizationMembershipSummarySerializer(serializers.ModelSerializer):
    """Caller's membership context embedded on organization representations."""

    user_id = serializers.UUIDField(source="user.id", read_only=True)
    email = serializers.EmailField(source="user.email", read_only=True)

    class Meta:
        model = OrganizationMembership
        fields = (
            "id",
            "user_id",
            "email",
            "status",
            "is_owner",
            "joined_at",
            "created_at",
        )
        read_only_fields = fields


class OrganizationSerializer(serializers.ModelSerializer):
    """Public/tenant-scoped organization serializer (never exposes internal secrets)."""

    class Meta:
        model = Organization
        fields = (
            "id",
            "name",
            "slug",
            "legal_name",
            "status",
            "industry",
            "website",
            "primary_contact_email",
            "country_code",
            "timezone_name",
            "created_by",
            "created_at",
            "updated_at",
        )
        read_only_fields = ("id", "slug", "created_by", "created_at", "updated_at")


class OrganizationCreateSerializer(serializers.Serializer):
    """Input serializer for creating a new organization."""

    name = serializers.CharField(max_length=160)
    slug = serializers.CharField(max_length=100, required=False, allow_blank=True)
    legal_name = serializers.CharField(max_length=255, required=False, allow_blank=True, default="")
    industry = serializers.CharField(max_length=120, required=False, allow_blank=True, default="")
    website = serializers.URLField(max_length=255, required=False, allow_blank=True, default="")
    primary_contact_email = serializers.EmailField(
        max_length=255, required=False, allow_blank=True, default=""
    )
    country_code = serializers.CharField(max_length=2, required=False, allow_blank=True, default="")
    timezone_name = serializers.CharField(
        max_length=64, required=False, allow_blank=True, default="UTC"
    )


class OrganizationUpdateSerializer(serializers.Serializer):
    """Permitted organization profile fields for PATCH /{slug}/."""

    name = serializers.CharField(max_length=160, required=False)
    legal_name = serializers.CharField(max_length=255, required=False, allow_blank=True)
    industry = serializers.CharField(max_length=120, required=False, allow_blank=True)
    website = serializers.URLField(max_length=255, required=False, allow_blank=True)
    primary_contact_email = serializers.EmailField(
        max_length=255, required=False, allow_blank=True
    )
    country_code = serializers.CharField(max_length=2, required=False, allow_blank=True)
    timezone_name = serializers.CharField(max_length=64, required=False)
    status = serializers.ChoiceField(choices=Organization.Status.choices, required=False)


class OrganizationInvitationSerializer(serializers.ModelSerializer):
    """Safe invitation projection excluding token_hash."""

    invited_by_email = serializers.EmailField(
        source="invited_by.user.email", read_only=True
    )

    class Meta:
        model = OrganizationInvitation
        fields = (
            "id",
            "organization",
            "invited_email",
            "invited_by",
            "invited_by_email",
            "status",
            "expires_at",
            "accepted_at",
            "revoked_at",
            "created_at",
            "updated_at",
        )
        read_only_fields = fields


class OrganizationInvitationCreateSerializer(serializers.Serializer):
    """Input serializer for creating an organization invitation."""

    invited_email = serializers.EmailField(max_length=255)

    def validate_invited_email(self, value: str) -> str:
        normalized = UserManager.normalize_email_address(value)
        if not normalized:
            raise serializers.ValidationError("Enter a valid email address.")
        return normalized


class OrganizationInvitationAcceptSerializer(serializers.Serializer):
    """Input serializer for accepting an invitation with raw token."""

    token = serializers.CharField(write_only=True, trim_whitespace=True, min_length=1)


class DepartmentSerializer(serializers.ModelSerializer):
    """Serializer for organization-scoped Department."""

    class Meta:
        model = Department
        fields = ("id", "organization", "name", "slug", "description", "created_at", "updated_at")
        read_only_fields = fields


class DepartmentCreateSerializer(serializers.Serializer):
    """Input serializer for creating a Department."""

    name = serializers.CharField(max_length=120)
    slug = serializers.CharField(max_length=120, required=False, allow_blank=True)
    description = serializers.CharField(required=False, allow_blank=True, default="")


class TeamSerializer(serializers.ModelSerializer):
    """Serializer for organization-scoped Team."""

    class Meta:
        model = Team
        fields = (
            "id",
            "organization",
            "department",
            "name",
            "slug",
            "description",
            "created_at",
            "updated_at",
        )
        read_only_fields = fields


class TeamCreateSerializer(serializers.Serializer):
    """Input serializer for creating a Team (optional department_id validated per org)."""

    name = serializers.CharField(max_length=120)
    slug = serializers.CharField(max_length=120, required=False, allow_blank=True)
    department_id = serializers.UUIDField(required=False, allow_null=True, default=None)
    description = serializers.CharField(required=False, allow_blank=True, default="")


class TeamMembershipSerializer(serializers.ModelSerializer):
    """Serializer for TeamMembership within an Organization."""

    user_id = serializers.UUIDField(source="organization_membership.user_id", read_only=True)
    email = serializers.EmailField(source="organization_membership.user.email", read_only=True)

    class Meta:
        model = TeamMembership
        fields = (
            "id",
            "organization",
            "team",
            "organization_membership",
            "user_id",
            "email",
            "created_at",
        )
        read_only_fields = fields


class TeamMembershipAddSerializer(serializers.Serializer):
    """Input serializer for assigning an OrganizationMembership to a Team."""

    membership_id = serializers.UUIDField()
