"""DRF serializers for Phase 4 RBAC catalog, roles, assignments, ownership, and audit logs."""

from __future__ import annotations

from rest_framework import serializers

from apps.organizations.serializers import OrganizationMembershipSummarySerializer
from apps.rbac.catalog import ScopeType
from apps.rbac.models import (
    AuthorizationAuditLog,
    EnvironmentAccessGrant,
    MembershipRole,
    Permission,
    ResourceMembershipRole,
    Role,
    ServiceAccessGrant,
)


class PermissionSerializer(serializers.ModelSerializer):
    """Read serializer for central Permission catalog records."""

    class Meta:
        model = Permission
        fields = [
            "id",
            "code",
            "name",
            "description",
            "category",
            "scope_type",
            "module_code",
            "is_implemented",
            "is_active",
        ]
        read_only_fields = fields


class RoleSerializer(serializers.ModelSerializer):
    """Read serializer for scoped Role records with active permission codes."""

    permission_codes = serializers.SerializerMethodField()

    class Meta:
        model = Role
        fields = [
            "id",
            "name",
            "slug",
            "description",
            "scope_type",
            "organization",
            "is_system",
            "is_assignable",
            "is_active",
            "permission_codes",
            "created_at",
            "updated_at",
        ]
        read_only_fields = fields

    def get_permission_codes(self, obj: Role) -> list[str]:
        return sorted(
            rp.permission.code
            for rp in obj.role_permissions.all()
            if rp.permission.is_active and rp.permission.is_implemented
        )


class RoleSummarySerializer(serializers.ModelSerializer):
    """Compact Role summary for membership assignments."""

    class Meta:
        model = Role
        fields = [
            "id",
            "name",
            "slug",
            "scope_type",
            "is_system",
            "is_active",
        ]
        read_only_fields = fields


class RoleCreateSerializer(serializers.Serializer):
    """Validated payload for creating a custom organization role."""

    name = serializers.CharField(max_length=120)
    slug = serializers.SlugField(max_length=120, required=False, allow_blank=True, default="")
    description = serializers.CharField(required=False, allow_blank=True, default="")
    scope_type = serializers.CharField(required=False, default=ScopeType.ORGANIZATION)
    permission_codes = serializers.ListField(
        child=serializers.CharField(max_length=100),
        required=False,
        default=list,
    )


class RoleUpdateSerializer(serializers.Serializer):
    """Validated partial payload for updating a custom organization role."""

    name = serializers.CharField(max_length=120, required=False)
    description = serializers.CharField(required=False, allow_blank=True)
    is_assignable = serializers.BooleanField(required=False)
    is_active = serializers.BooleanField(required=False)
    permission_codes = serializers.ListField(
        child=serializers.CharField(max_length=100),
        required=False,
    )


class MembershipRoleSerializer(serializers.ModelSerializer):
    """Read serializer for MembershipRole assignments."""

    role = RoleSummarySerializer(read_only=True)

    class Meta:
        model = MembershipRole
        fields = [
            "id",
            "organization_membership",
            "role",
            "assigned_by",
            "assigned_at",
            "created_at",
        ]
        read_only_fields = fields


class MembershipRoleAssignSerializer(serializers.Serializer):
    """Validated payload for assigning a role to an organization membership."""

    role_id = serializers.UUIDField()


class ResourceMembershipRoleSerializer(serializers.ModelSerializer):
    """Read serializer for ResourceMembershipRole assignments on service or environment grants."""

    role = RoleSummarySerializer(read_only=True)

    class Meta:
        model = ResourceMembershipRole
        fields = [
            "id",
            "service_access_grant",
            "environment_access_grant",
            "role",
            "assigned_by",
            "assigned_at",
            "created_at",
        ]
        read_only_fields = fields


class ServiceAccessGrantSerializer(serializers.ModelSerializer):
    """Read serializer for ServiceAccessGrant records with computed validity status."""

    user_id = serializers.UUIDField(source="organization_membership.user_id", read_only=True)
    user_email = serializers.EmailField(source="organization_membership.user.email", read_only=True)
    role_assignments = ResourceMembershipRoleSerializer(many=True, read_only=True)
    is_revoked = serializers.BooleanField(read_only=True)
    is_expired = serializers.SerializerMethodField()
    is_effective = serializers.SerializerMethodField()

    class Meta:
        model = ServiceAccessGrant
        fields = [
            "id",
            "organization_membership",
            "user_id",
            "user_email",
            "service",
            "granted_by",
            "expires_at",
            "revoked_at",
            "revoked_by",
            "is_revoked",
            "is_expired",
            "is_effective",
            "role_assignments",
            "created_at",
            "updated_at",
        ]
        read_only_fields = fields

    def get_is_expired(self, obj: ServiceAccessGrant) -> bool:
        return obj.is_expired_at()

    def get_is_effective(self, obj: ServiceAccessGrant) -> bool:
        return obj.is_effective_at()


class ServiceAccessGrantCreateSerializer(serializers.Serializer):
    """Validated payload for granting ServiceAccessGrant with optional initial roles."""

    organization_membership_id = serializers.UUIDField()
    expires_at = serializers.DateTimeField(required=False, allow_null=True, default=None)
    role_ids = serializers.ListField(
        child=serializers.UUIDField(),
        required=False,
        default=list,
    )


class EnvironmentAccessGrantSerializer(serializers.ModelSerializer):
    """Read serializer for EnvironmentAccessGrant records with computed validity status."""

    user_id = serializers.UUIDField(source="organization_membership.user_id", read_only=True)
    user_email = serializers.EmailField(source="organization_membership.user.email", read_only=True)
    service_id = serializers.UUIDField(source="environment.service_id", read_only=True)
    role_assignments = ResourceMembershipRoleSerializer(many=True, read_only=True)
    is_revoked = serializers.BooleanField(read_only=True)
    is_expired = serializers.SerializerMethodField()
    has_valid_parent_service_grant = serializers.SerializerMethodField()
    is_effective = serializers.SerializerMethodField()

    class Meta:
        model = EnvironmentAccessGrant
        fields = [
            "id",
            "organization_membership",
            "user_id",
            "user_email",
            "service_id",
            "environment",
            "granted_by",
            "expires_at",
            "revoked_at",
            "revoked_by",
            "is_revoked",
            "is_expired",
            "has_valid_parent_service_grant",
            "is_effective",
            "role_assignments",
            "created_at",
            "updated_at",
        ]
        read_only_fields = fields

    def get_is_expired(self, obj: EnvironmentAccessGrant) -> bool:
        return obj.is_expired_at()

    def get_has_valid_parent_service_grant(self, obj: EnvironmentAccessGrant) -> bool:
        return obj.has_valid_parent_service_grant()

    def get_is_effective(self, obj: EnvironmentAccessGrant) -> bool:
        return obj.is_effective_at()


class EnvironmentAccessGrantCreateSerializer(serializers.Serializer):
    """Validated payload for granting EnvironmentAccessGrant with optional initial roles."""

    organization_membership_id = serializers.UUIDField()
    expires_at = serializers.DateTimeField(required=False, allow_null=True, default=None)
    role_ids = serializers.ListField(
        child=serializers.UUIDField(),
        required=False,
        default=list,
    )


class ResourceRoleAssignSerializer(serializers.Serializer):
    """Validated payload for assigning a scoped role to a service or environment access grant."""

    role_id = serializers.UUIDField()


class OwnershipTransferSerializer(serializers.Serializer):
    """Validated payload for transferring organization ownership."""

    target_membership_id = serializers.UUIDField()


class AuthorizationAuditLogSerializer(serializers.ModelSerializer):
    """Read serializer for organization-scoped authorization audit records."""

    actor_email = serializers.SerializerMethodField()

    class Meta:
        model = AuthorizationAuditLog
        fields = [
            "id",
            "organization",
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

    def get_actor_email(self, obj: AuthorizationAuditLog) -> str | None:
        return obj.actor.email if obj.actor_id else None


class EffectivePermissionsResponseSerializer(serializers.Serializer):
    """Schema helper for membership effective-permissions responses."""

    membership = OrganizationMembershipSummarySerializer(read_only=True)
    is_owner = serializers.BooleanField(read_only=True)
    roles = RoleSerializer(many=True, read_only=True)
    effective_permissions = serializers.ListField(
        child=serializers.CharField(),
        read_only=True,
    )
