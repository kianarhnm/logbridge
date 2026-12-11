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


class OrganizationUsageHeaderSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    slug = serializers.CharField()
    name = serializers.CharField()
    status = serializers.CharField()
    is_operational = serializers.BooleanField()


class OrganizationUsageWorkspaceSerializer(serializers.Serializer):
    active_members = serializers.IntegerField()
    suspended_members = serializers.IntegerField()
    pending_invitations = serializers.IntegerField()
    departments = serializers.IntegerField()
    teams = serializers.IntegerField()
    custom_roles = serializers.IntegerField()


class OrganizationUsageInfrastructureSerializer(serializers.Serializer):
    active_services = serializers.IntegerField()
    archived_services = serializers.IntegerField()
    total_environments = serializers.IntegerField()
    restricted_environments = serializers.IntegerField()
    active_monitoring_modules = serializers.IntegerField()
    active_service_dependencies = serializers.IntegerField()
    active_integrations = serializers.IntegerField()
    failing_integrations = serializers.IntegerField()
    active_ingestion_credentials = serializers.IntegerField()


class OrganizationUsageTelemetryVolumeSerializer(serializers.Serializer):
    raw_records_24h = serializers.IntegerField()
    raw_records_window = serializers.IntegerField()
    processed_records_window = serializers.IntegerField()
    duplicate_records_window = serializers.IntegerField()
    failed_records_window = serializers.IntegerField()
    payload_bytes_24h = serializers.IntegerField()
    payload_bytes_window = serializers.IntegerField()
    log_events_window = serializers.IntegerField()
    metric_series_total = serializers.IntegerField()
    metric_points_window = serializers.IntegerField()


class OrganizationUsageOperationsSerializer(serializers.Serializer):
    active_alert_rules = serializers.IntegerField()
    alerts_window = serializers.IntegerField()
    open_alerts = serializers.IntegerField()
    open_incidents = serializers.IntegerField()
    resolved_or_closed_incidents_window = serializers.IntegerField()
    active_slos = serializers.IntegerField()


class OrganizationUsageCollaborationSerializer(serializers.Serializer):
    active_collaborations = serializers.IntegerField()
    completed_collaborations_window = serializers.IntegerField()
    active_expert_grants = serializers.IntegerField()
    overdue_expert_grants = serializers.IntegerField()
    approved_evidence_shares_window = serializers.IntegerField()
    published_knowledge_articles = serializers.IntegerField()
    public_knowledge_articles = serializers.IntegerField()


class OrganizationUsageRecentDeniedActionSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    action = serializers.CharField()
    target_type = serializers.CharField()
    outcome = serializers.CharField()
    correlation_id = serializers.CharField()
    created_at = serializers.DateTimeField()


class OrganizationUsageGovernanceAuditSerializer(serializers.Serializer):
    active_service_access_grants = serializers.IntegerField()
    active_environment_access_grants = serializers.IntegerField()
    active_support_sessions = serializers.IntegerField()
    audit_access_granted = serializers.BooleanField()
    audit_events_24h = serializers.IntegerField(allow_null=True)
    denied_events_24h = serializers.IntegerField(allow_null=True)
    denied_events_window = serializers.IntegerField(allow_null=True)
    recent_denied_actions = OrganizationUsageRecentDeniedActionSerializer(many=True)


class OrganizationUsageSummarySerializer(serializers.Serializer):
    generated_at = serializers.DateTimeField()
    window_days = serializers.IntegerField()
    organization = OrganizationUsageHeaderSerializer()
    workspace = OrganizationUsageWorkspaceSerializer()
    infrastructure = OrganizationUsageInfrastructureSerializer()
    telemetry_volume = OrganizationUsageTelemetryVolumeSerializer()
    operations = OrganizationUsageOperationsSerializer()
    collaboration_and_knowledge = OrganizationUsageCollaborationSerializer()
    governance_and_audit = OrganizationUsageGovernanceAuditSerializer()

