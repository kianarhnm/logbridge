"""RBAC models: Permission, Role, RolePermission, MembershipRole, and AuthorizationAuditLog."""

from __future__ import annotations

from typing import Any

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q
from django.utils import timezone

from apps.core.models import UUIDTimestampedModel
from apps.organizations.models import OrganizationMembership, normalize_organization_slug
from apps.rbac.catalog import (
    MODULE_BOOTSTRAP_PERMISSION_CODES,
    ROLE_SCOPE_COMPATIBLE_PERMISSION_SCOPES,
    CanonicalModule,
    ScopeType,
)


class Permission(UUIDTimestampedModel):
    """Central LogBridge permission synchronized from apps.rbac.catalog."""

    code = models.CharField(max_length=100, unique=True, db_index=True)
    name = models.CharField(max_length=160)
    description = models.TextField(blank=True, default="")
    category = models.CharField(max_length=64, db_index=True)
    scope_type = models.CharField(
        max_length=24,
        choices=ScopeType.choices,
        default=ScopeType.ORGANIZATION,
        db_index=True,
    )
    module_code = models.CharField(  # noqa: DJ001
        max_length=32,
        choices=CanonicalModule.choices,
        null=True,
        blank=True,
        db_index=True,
    )
    is_implemented = models.BooleanField(default=False)
    is_active = models.BooleanField(default=True, db_index=True)

    class Meta:
        db_table = "rbac_permission"
        ordering = ["category", "code"]
        verbose_name = "Permission"
        verbose_name_plural = "Permissions"

    def clean(self) -> None:
        super().clean()
        self.code = (self.code or "").strip().lower()
        if not self.code:
            raise ValidationError({"code": "Permission code cannot be blank."})
        if self.code in MODULE_BOOTSTRAP_PERMISSION_CODES and self.module_code is not None:
            raise ValidationError(
                {
                    "module_code": (
                        f"Bootstrap permission '{self.code}' cannot require an active "
                        "monitoring module (circular authorization prevention)."
                    )
                }
            )
        if self.pk:
            existing = Permission.objects.filter(pk=self.pk).values_list("code", flat=True).first()
            if existing is not None and existing != self.code:
                raise ValidationError(
                    {"code": "Permission code is immutable once created."}
                )

    def save(self, *args: Any, **kwargs: Any) -> None:
        self.clean()
        super().save(*args, **kwargs)

    def __str__(self) -> str:
        return self.code


class Role(UUIDTimestampedModel):
    """Scoped collection of permissions assignable to active memberships."""

    name = models.CharField(max_length=120)
    slug = models.SlugField(max_length=120)
    description = models.TextField(blank=True, default="")
    scope_type = models.CharField(
        max_length=24,
        choices=ScopeType.choices,
        default=ScopeType.ORGANIZATION,
        db_index=True,
    )
    organization = models.ForeignKey(
        "organizations.Organization",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="roles",
    )
    is_system = models.BooleanField(default=False, db_index=True)
    is_assignable = models.BooleanField(default=True)
    is_active = models.BooleanField(default=True, db_index=True)

    class Meta:
        db_table = "rbac_role"
        ordering = ["-is_system", "name"]
        verbose_name = "Role"
        verbose_name_plural = "Roles"
        constraints = [
            models.CheckConstraint(
                condition=(
                    Q(scope_type="platform", organization__isnull=True)
                    | (~Q(scope_type="platform") & Q(organization__isnull=False))
                ),
                name="rbac_role_scope_organization_match",
            ),
            models.UniqueConstraint(
                fields=["slug"],
                condition=Q(scope_type="platform"),
                name="uniq_platform_role_slug",
            ),
            models.UniqueConstraint(
                fields=["name"],
                condition=Q(scope_type="platform"),
                name="uniq_platform_role_name",
            ),
            models.UniqueConstraint(
                fields=["organization", "scope_type", "slug"],
                condition=~Q(scope_type="platform"),
                name="uniq_org_scoped_role_slug",
            ),
            models.UniqueConstraint(
                fields=["organization", "scope_type", "name"],
                condition=~Q(scope_type="platform"),
                name="uniq_org_scoped_role_name",
            ),
        ]

    def clean(self) -> None:
        super().clean()
        self.name = (self.name or "").strip()
        if not self.name:
            raise ValidationError({"name": "Role name cannot be blank."})
        self.slug = normalize_organization_slug(self.slug or self.name)
        if not self.slug:
            raise ValidationError({"slug": "Role slug cannot be blank."})
        if self.scope_type == ScopeType.PLATFORM and self.organization_id is not None:
            raise ValidationError(
                {"organization": "Platform roles must not belong to an organization."}
            )
        if self.scope_type != ScopeType.PLATFORM and self.organization_id is None:
            raise ValidationError(
                {"organization": f"'{self.scope_type}' roles must belong to an organization."}
            )

    def save(self, *args: Any, **kwargs: Any) -> None:
        self.clean()
        super().save(*args, **kwargs)

    def __str__(self) -> str:
        prefix = self.organization.slug if self.organization_id else "platform"
        return f"{prefix}:{self.slug} [{self.scope_type}]"


class RolePermission(UUIDTimestampedModel):
    """Links a Role to an active, scope-compatible Permission from the central catalog."""

    role = models.ForeignKey(
        Role,
        on_delete=models.CASCADE,
        related_name="role_permissions",
    )
    permission = models.ForeignKey(
        Permission,
        on_delete=models.PROTECT,
        related_name="role_permissions",
    )

    class Meta:
        db_table = "rbac_role_permission"
        ordering = ["permission__code"]
        verbose_name = "Role Permission"
        verbose_name_plural = "Role Permissions"
        constraints = [
            models.UniqueConstraint(
                fields=["role", "permission"],
                name="uniq_rbac_role_permission",
            ),
        ]

    def clean(self) -> None:
        super().clean()
        if not self.role_id or not self.permission_id:
            return
        if not self.permission.is_active:
            raise ValidationError(
                {"permission": f"Inactive permission '{self.permission.code}' cannot be assigned."}
            )
        if not self.permission.is_implemented:
            raise ValidationError(
                {
                    "permission": (
                        f"Unimplemented permission '{self.permission.code}' cannot be assigned."
                    )
                }
            )
        allowed_scopes = ROLE_SCOPE_COMPATIBLE_PERMISSION_SCOPES.get(
            self.role.scope_type,
            frozenset(),
        )
        if self.permission.scope_type not in allowed_scopes:
            raise ValidationError(
                {
                    "permission": (
                        f"Permission '{self.permission.code}' ({self.permission.scope_type}) "
                        f"cannot be assigned to a '{self.role.scope_type}' role."
                    )
                }
            )

    def save(self, *args: Any, **kwargs: Any) -> None:
        self.clean()
        super().save(*args, **kwargs)

    def __str__(self) -> str:
        return f"{self.role_id} -> {self.permission.code}"


class MembershipRole(UUIDTimestampedModel):
    """Assigns an organization-scoped Role to an active OrganizationMembership."""

    organization_membership = models.ForeignKey(
        OrganizationMembership,
        on_delete=models.CASCADE,
        related_name="membership_roles",
    )
    role = models.ForeignKey(
        Role,
        on_delete=models.PROTECT,
        related_name="membership_roles",
    )
    assigned_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="assigned_membership_roles",
    )
    assigned_at = models.DateTimeField(default=timezone.now)

    class Meta:
        db_table = "rbac_membership_role"
        ordering = ["created_at"]
        verbose_name = "Membership Role"
        verbose_name_plural = "Membership Roles"
        constraints = [
            models.UniqueConstraint(
                fields=["organization_membership", "role"],
                name="uniq_rbac_membership_role",
            ),
        ]

    def clean(self) -> None:
        super().clean()
        if not self.organization_membership_id or not self.role_id:
            return
        if self.organization_membership.status != OrganizationMembership.Status.ACTIVE:
            raise ValidationError(
                {
                    "organization_membership": (
                        "Roles can only be assigned to active organization memberships."
                    )
                }
            )
        if self.role.scope_type != ScopeType.ORGANIZATION:
            raise ValidationError(
                {"role": "Only organization-scoped roles can be assigned via MembershipRole."}
            )
        if self.role.organization_id != self.organization_membership.organization_id:
            raise ValidationError(
                {"role": "Role must belong to the same organization as the membership."}
            )
        if not self.role.is_active or not self.role.is_assignable:
            raise ValidationError(
                {"role": "Inactive or non-assignable roles cannot be assigned."}
            )

    def save(self, *args: Any, **kwargs: Any) -> None:
        self.clean()
        super().save(*args, **kwargs)

    def __str__(self) -> str:
        return f"{self.organization_membership_id} <- {self.role.slug}"


class ImmutableAuditQuerySet(models.QuerySet["AuthorizationAuditLog"]):
    """Prevent bulk update/delete mutations on append-only audit logs."""

    def update(self, **kwargs: Any) -> int:
        raise ValidationError("AuthorizationAuditLog entries are append-only and cannot be updated.")

    def delete(self) -> tuple[int, dict[str, int]]:
        raise ValidationError("AuthorizationAuditLog entries are append-only and cannot be deleted.")


class AuthorizationAuditLog(UUIDTimestampedModel):
    """Immutable append-only authorization and ownership audit log scoped per organization."""

    class Outcome(models.TextChoices):
        SUCCESS = "success", "Success"
        DENIED = "denied", "Denied"

    organization = models.ForeignKey(
        "organizations.Organization",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="authorization_audit_logs",
    )
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="authorization_audit_events",
    )
    action = models.CharField(max_length=64, db_index=True)
    target_type = models.CharField(max_length=64)
    target_id = models.CharField(max_length=64)
    outcome = models.CharField(
        max_length=24,
        choices=Outcome.choices,
        default=Outcome.SUCCESS,
        db_index=True,
    )
    correlation_id = models.CharField(max_length=128, blank=True, default="")
    metadata = models.JSONField(default=dict, blank=True)

    objects = ImmutableAuditQuerySet.as_manager()

    class Meta:
        db_table = "rbac_authorization_audit_log"
        ordering = ["-created_at"]
        verbose_name = "Authorization Audit Log"
        verbose_name_plural = "Authorization Audit Logs"

    def save(self, *args: Any, **kwargs: Any) -> None:
        if not self._state.adding:
            raise ValidationError(
                "AuthorizationAuditLog entries are append-only and cannot be modified."
            )
        super().save(*args, **kwargs)

    def delete(self, *args: Any, **kwargs: Any) -> tuple[int, dict[str, int]]:
        raise ValidationError(
            "AuthorizationAuditLog entries are append-only and cannot be deleted."
        )

    def __str__(self) -> str:
        scope = self.organization_id or "platform"
        return f"{scope}:{self.action} ({self.outcome})"


class ServiceAccessGrant(UUIDTimestampedModel):
    """Database-backed resource grant authorizing an OrganizationMembership on a Service."""

    organization_membership = models.ForeignKey(
        OrganizationMembership,
        on_delete=models.PROTECT,
        related_name="service_access_grants",
    )
    service = models.ForeignKey(
        "services.Service",
        on_delete=models.PROTECT,
        related_name="access_grants",
    )
    granted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="granted_service_access_grants",
    )
    expires_at = models.DateTimeField(null=True, blank=True, db_index=True)
    revoked_at = models.DateTimeField(null=True, blank=True, db_index=True)
    revoked_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="revoked_service_access_grants",
    )

    class Meta:
        db_table = "rbac_service_access_grant"
        ordering = ["-created_at"]
        verbose_name = "Service Access Grant"
        verbose_name_plural = "Service Access Grants"
        indexes = [
            models.Index(
                fields=["service", "revoked_at", "expires_at"],
                name="idx_svc_grant_lookup",
            ),
            models.Index(
                fields=["organization_membership", "revoked_at", "expires_at"],
                name="idx_svc_grant_member_lookup",
            ),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=["organization_membership", "service"],
                condition=Q(revoked_at__isnull=True),
                name="uniq_active_service_access_grant",
            ),
            models.CheckConstraint(
                condition=Q(revoked_at__isnull=False) | Q(revoked_by__isnull=True),
                name="chk_svc_grant_revoked_by",
            ),
        ]

    @property
    def is_revoked(self) -> bool:
        return self.revoked_at is not None

    def is_expired_at(self, at: Any = None) -> bool:
        if self.expires_at is None:
            return False
        now = at or timezone.now()
        return self.expires_at <= now

    def is_effective_at(self, at: Any = None) -> bool:
        now = at or timezone.now()
        return (
            not self.is_revoked
            and not self.is_expired_at(at=now)
            and self.organization_membership.status == OrganizationMembership.Status.ACTIVE
            and self.organization_membership.organization_id == self.service.organization_id
        )

    def clean(self) -> None:
        super().clean()
        if self.revoked_at is None and self.revoked_by_id is not None:
            raise ValidationError(
                {"revoked_by": "revoked_by cannot be set without revoked_at."}
            )
        if not self.organization_membership_id or not self.service_id:
            return
        if self.organization_membership.organization_id != self.service.organization_id:
            raise ValidationError(
                {
                    "organization_membership": (
                        "Membership and service must belong to the same organization."
                    )
                }
            )
        if self._state.adding:
            if self.organization_membership.status != OrganizationMembership.Status.ACTIVE:
                raise ValidationError(
                    {
                        "organization_membership": (
                            "Access grants can only be issued to active organization memberships."
                        )
                    }
                )
            if self.service.is_archived:
                raise ValidationError(
                    {"service": "Cannot grant access to an archived service."}
                )

    def save(self, *args: Any, **kwargs: Any) -> None:
        self.clean()
        super().save(*args, **kwargs)

    def delete(self, *args: Any, **kwargs: Any) -> tuple[int, dict[str, int]]:
        raise ValidationError(
            "ServiceAccessGrant records cannot be hard-deleted; revoke the grant instead."
        )

    def __str__(self) -> str:
        return f"ServiceGrant({self.organization_membership_id} -> {self.service_id})"


class EnvironmentAccessGrant(UUIDTimestampedModel):
    """Database-backed grant authorizing an OrganizationMembership on a specific Environment."""

    organization_membership = models.ForeignKey(
        OrganizationMembership,
        on_delete=models.PROTECT,
        related_name="environment_access_grants",
    )
    environment = models.ForeignKey(
        "services.Environment",
        on_delete=models.PROTECT,
        related_name="access_grants",
    )
    granted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="granted_environment_access_grants",
    )
    expires_at = models.DateTimeField(null=True, blank=True, db_index=True)
    revoked_at = models.DateTimeField(null=True, blank=True, db_index=True)
    revoked_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="revoked_environment_access_grants",
    )

    class Meta:
        db_table = "rbac_environment_access_grant"
        ordering = ["-created_at"]
        verbose_name = "Environment Access Grant"
        verbose_name_plural = "Environment Access Grants"
        indexes = [
            models.Index(
                fields=["environment", "revoked_at", "expires_at"],
                name="idx_env_grant_lookup",
            ),
            models.Index(
                fields=["organization_membership", "revoked_at", "expires_at"],
                name="idx_env_grant_member_lookup",
            ),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=["organization_membership", "environment"],
                condition=Q(revoked_at__isnull=True),
                name="uniq_active_environment_access_grant",
            ),
            models.CheckConstraint(
                condition=Q(revoked_at__isnull=False) | Q(revoked_by__isnull=True),
                name="chk_env_grant_revoked_by",
            ),
        ]

    @property
    def is_revoked(self) -> bool:
        return self.revoked_at is not None

    def is_expired_at(self, at: Any = None) -> bool:
        if self.expires_at is None:
            return False
        now = at or timezone.now()
        return self.expires_at <= now

    def has_valid_parent_service_grant(self, at: Any = None) -> bool:
        now = at or timezone.now()
        return (
            ServiceAccessGrant.objects.filter(
                organization_membership_id=self.organization_membership_id,
                service_id=self.environment.service_id,
                revoked_at__isnull=True,
            )
            .filter(Q(expires_at__isnull=True) | Q(expires_at__gt=now))
            .exists()
        )

    def is_effective_at(self, at: Any = None) -> bool:
        now = at or timezone.now()
        return (
            not self.is_revoked
            and not self.is_expired_at(at=now)
            and self.organization_membership.status == OrganizationMembership.Status.ACTIVE
            and self.organization_membership.organization_id == self.environment.service.organization_id
            and self.has_valid_parent_service_grant(at=now)
        )

    def clean(self) -> None:
        super().clean()
        if self.revoked_at is None and self.revoked_by_id is not None:
            raise ValidationError(
                {"revoked_by": "revoked_by cannot be set without revoked_at."}
            )
        if not self.organization_membership_id or not self.environment_id:
            return
        if (
            self.organization_membership.organization_id
            != self.environment.service.organization_id
        ):
            raise ValidationError(
                {
                    "organization_membership": (
                        "Membership and environment's parent service must belong to the same organization."
                    )
                }
            )
        if self._state.adding:
            if self.organization_membership.status != OrganizationMembership.Status.ACTIVE:
                raise ValidationError(
                    {
                        "organization_membership": (
                            "Access grants can only be issued to active organization memberships."
                        )
                    }
                )
            if self.environment.is_archived or self.environment.service.is_archived:
                raise ValidationError(
                    {
                        "environment": (
                            "Cannot grant access to an archived environment or service."
                        )
                    }
                )
            if not self.has_valid_parent_service_grant():
                raise ValidationError(
                    {
                        "organization_membership": (
                            "An active, unexpired parent ServiceAccessGrant is required before granting environment access."
                        )
                    }
                )

    def save(self, *args: Any, **kwargs: Any) -> None:
        self.clean()
        super().save(*args, **kwargs)

    def delete(self, *args: Any, **kwargs: Any) -> tuple[int, dict[str, int]]:
        raise ValidationError(
            "EnvironmentAccessGrant records cannot be hard-deleted; revoke the grant instead."
        )

    def __str__(self) -> str:
        return f"EnvGrant({self.organization_membership_id} -> {self.environment_id})"


class ResourceMembershipRole(UUIDTimestampedModel):
    """Links a ServiceAccessGrant or EnvironmentAccessGrant to a scope-compatible Role."""

    service_access_grant = models.ForeignKey(
        ServiceAccessGrant,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="role_assignments",
    )
    environment_access_grant = models.ForeignKey(
        EnvironmentAccessGrant,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="role_assignments",
    )
    role = models.ForeignKey(
        Role,
        on_delete=models.PROTECT,
        related_name="resource_membership_roles",
    )
    assigned_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="assigned_resource_membership_roles",
    )
    assigned_at = models.DateTimeField(default=timezone.now)

    class Meta:
        db_table = "rbac_resource_membership_role"
        ordering = ["created_at"]
        verbose_name = "Resource Membership Role"
        verbose_name_plural = "Resource Membership Roles"
        constraints = [
            models.CheckConstraint(
                condition=(
                    (
                        Q(service_access_grant__isnull=False)
                        & Q(environment_access_grant__isnull=True)
                    )
                    | (
                        Q(service_access_grant__isnull=True)
                        & Q(environment_access_grant__isnull=False)
                    )
                ),
                name="chk_resource_role_single_grant",
            ),
            models.UniqueConstraint(
                fields=["service_access_grant", "role"],
                condition=Q(service_access_grant__isnull=False),
                name="uniq_resource_role_service_grant",
            ),
            models.UniqueConstraint(
                fields=["environment_access_grant", "role"],
                condition=Q(environment_access_grant__isnull=False),
                name="uniq_resource_role_env_grant",
            ),
        ]

    def clean(self) -> None:
        super().clean()
        has_svc = self.service_access_grant_id is not None
        has_env = self.environment_access_grant_id is not None
        if has_svc == has_env:
            raise ValidationError(
                "ResourceMembershipRole must reference exactly one of service_access_grant or environment_access_grant."
            )
        if not self.role_id:
            return

        if has_svc:
            grant = self.service_access_grant
            expected_scope = ScopeType.SERVICE
            grant_org_id = grant.service.organization_id
        else:
            grant = self.environment_access_grant
            expected_scope = ScopeType.ENVIRONMENT
            grant_org_id = grant.environment.service.organization_id

        if self._state.adding and not grant.is_effective_at():
            raise ValidationError(
                "Cannot assign a role to a revoked, expired, or inactive resource access grant."
            )

        if self.role.scope_type == ScopeType.PLATFORM:
            raise ValidationError(
                {"role": "Platform roles cannot be assigned to resource grants."}
            )
        if self.role.scope_type != expected_scope:
            raise ValidationError(
                {
                    "role": (
                        f"Role scope '{self.role.scope_type}' is incompatible with '{expected_scope}' access grant."
                    )
                }
            )
        if self.role.organization_id != grant_org_id:
            raise ValidationError(
                {"role": "Role must belong to the same organization as the access grant."}
            )
        if not self.role.is_active or not self.role.is_assignable:
            raise ValidationError(
                {"role": "Inactive or non-assignable roles cannot be assigned."}
            )

        allowed_perm_scopes = ROLE_SCOPE_COMPATIBLE_PERMISSION_SCOPES.get(
            expected_scope,
            frozenset(),
        )
        incompatible = list(
            self.role.role_permissions.select_related("permission")
            .exclude(permission__scope_type__in=allowed_perm_scopes)
            .values_list("permission__code", flat=True)
        )
        if incompatible:
            raise ValidationError(
                {
                    "role": (
                        f"Role contains permissions incompatible with '{expected_scope}' grants: "
                        f"{', '.join(sorted(incompatible))}."
                    )
                }
            )

    def save(self, *args: Any, **kwargs: Any) -> None:
        self.clean()
        super().save(*args, **kwargs)

    def __str__(self) -> str:
        target = self.service_access_grant_id or self.environment_access_grant_id
        return f"ResourceRole({target} <- {self.role.slug})"

