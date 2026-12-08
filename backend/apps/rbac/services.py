"""Services for catalog sync, default roles, custom roles, assignments, ownership transfer, and auditing."""

from __future__ import annotations

import logging
import uuid
from typing import Any

from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import IntegrityError, transaction
from django.http import Http404
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied, ValidationError

from apps.accounts.models import User
from apps.organizations.models import (
    Organization,
    OrganizationMembership,
    normalize_organization_slug,
)
from apps.rbac.catalog import (
    DEFAULT_ORGANIZATION_ROLES,
    OWNER_ONLY_PERMISSION_CODES,
    PERMISSION_CATALOG,
    PERMISSION_CATALOG_BY_CODE,
    ScopeType,
)
from apps.rbac.engine import get_effective_permissions, require_permission
from apps.rbac.models import (
    AuthorizationAuditLog,
    MembershipRole,
    Permission,
    ResourceMembershipRole,
    Role,
    RolePermission,
)

logger = logging.getLogger(__name__)

_SENSITIVE_METADATA_SUBSTRINGS = (
    "password",
    "token",
    "secret",
    "credential",
    "authorization",
    "cookie",
    "private_key",
)


def _raise_drf_validation(exc: DjangoValidationError) -> None:
    detail = exc.message_dict if hasattr(exc, "message_dict") else exc.messages
    raise ValidationError(detail) from exc


def _sanitize_audit_metadata(metadata: dict[str, Any] | None) -> dict[str, Any]:
    """Strip any sensitive secret-bearing keys recursively before persisting audit metadata."""
    if not metadata:
        return {}
    sanitized: dict[str, Any] = {}
    for key, value in metadata.items():
        lowered = str(key).lower()
        if any(marker in lowered for marker in _SENSITIVE_METADATA_SUBSTRINGS):
            continue
        if isinstance(value, dict):
            sanitized[key] = _sanitize_audit_metadata(value)
        else:
            sanitized[key] = value
    return sanitized


def record_authorization_audit(
    *,
    organization: Organization | None,
    actor: User | None,
    action: str,
    target_type: str,
    target_id: Any,
    outcome: str = AuthorizationAuditLog.Outcome.SUCCESS,
    correlation_id: str = "",
    metadata: dict[str, Any] | None = None,
) -> AuthorizationAuditLog:
    """Persist an immutable authorization audit log entry without sensitive secrets."""
    return AuthorizationAuditLog.objects.create(
        organization=organization,
        actor=actor,
        action=action,
        target_type=target_type,
        target_id=str(target_id),
        outcome=outcome,
        correlation_id=(correlation_id or "")[:128],
        metadata=_sanitize_audit_metadata(metadata),
    )


def _record_denied_if_active_member(
    *,
    organization: Organization,
    actor: User | None,
    action: str,
    target_type: str,
    target_id: Any,
    exc: PermissionDenied,
    correlation_id: str = "",
    extra_metadata: dict[str, Any] | None = None,
) -> None:
    """Record a DENIED audit entry outside rolled-back transactions when actor is an active member."""
    if actor is None or not getattr(actor, "is_authenticated", False):
        return
    is_member = OrganizationMembership.objects.filter(
        organization=organization,
        user=actor,
        status=OrganizationMembership.Status.ACTIVE,
    ).exists()
    if not is_member:
        return

    codes = exc.get_codes()
    metadata: dict[str, Any] = {
        "reason_code": codes if isinstance(codes, str) else str(codes),
    }
    if extra_metadata:
        metadata.update(extra_metadata)
    record_authorization_audit(
        organization=organization,
        actor=actor,
        action=action,
        target_type=target_type,
        target_id=target_id,
        outcome=AuthorizationAuditLog.Outcome.DENIED,
        correlation_id=correlation_id,
        metadata=metadata,
    )


def sync_permission_catalog(*, reactivate_catalog_entries: bool = False) -> dict[str, int]:
    """Idempotently synchronize PERMISSION_CATALOG into database Permission records.

    Never duplicates permissions and never silently deletes RolePermission records
    even when a permission becomes inactive or unimplemented.
    """
    created = 0
    updated = 0
    deactivated = 0

    with transaction.atomic():
        for spec in PERMISSION_CATALOG:
            existing = Permission.objects.filter(code=spec.code).first()
            if existing is None:
                Permission.objects.create(
                    code=spec.code,
                    name=spec.name,
                    description=spec.description,
                    category=spec.category,
                    scope_type=spec.scope_type,
                    module_code=spec.module_code,
                    is_implemented=spec.is_implemented,
                    is_active=True,
                )
                created += 1
            else:
                changed_fields: list[str] = []
                for attr, val in (
                    ("name", spec.name),
                    ("description", spec.description),
                    ("category", spec.category),
                    ("scope_type", spec.scope_type),
                    ("module_code", spec.module_code),
                    ("is_implemented", spec.is_implemented),
                ):
                    if getattr(existing, attr) != val:
                        setattr(existing, attr, val)
                        changed_fields.append(attr)
                if reactivate_catalog_entries and not existing.is_active:
                    existing.is_active = True
                    changed_fields.append("is_active")
                if changed_fields:
                    existing.save(update_fields=[*changed_fields, "updated_at"])
                    updated += 1

        stale_qs = Permission.objects.exclude(code__in=PERMISSION_CATALOG_BY_CODE.keys()).filter(
            is_active=True
        )
        deactivated = stale_qs.update(is_active=False, updated_at=timezone.now())

    return {"created": created, "updated": updated, "deactivated": deactivated}


def ensure_default_organization_roles(organization: Organization) -> list[Role]:
    """Idempotently provision default system organization roles for an organization.

    Only seeds active, implemented catalog permissions without wiping or overwriting
    existing organization role customizations, and never assigns roles automatically
    to memberships.
    """
    missing_codes = set(PERMISSION_CATALOG_BY_CODE.keys()) - set(
        Permission.objects.values_list("code", flat=True)
    )
    if missing_codes:
        sync_permission_catalog(reactivate_catalog_entries=False)

    provisioned: list[Role] = []
    with transaction.atomic():
        perms_by_code = {
            p.code: p
            for p in Permission.objects.filter(is_active=True, is_implemented=True)
        }
        for role_spec in DEFAULT_ORGANIZATION_ROLES:
            role, created = Role.objects.get_or_create(
                organization=organization,
                scope_type=ScopeType.ORGANIZATION,
                slug=role_spec.slug,
                defaults={
                    "name": role_spec.name,
                    "description": role_spec.description,
                    "is_system": True,
                    "is_assignable": True,
                    "is_active": True,
                },
            )
            if created:
                role_perms = [
                    RolePermission(role=role, permission=perms_by_code[code])
                    for code in role_spec.permission_codes
                    if code in perms_by_code
                ]
                RolePermission.objects.bulk_create(role_perms, ignore_conflicts=True)
            provisioned.append(role)
    return provisioned


def _validate_delegable_permissions(
    *,
    actor: User,
    organization: Organization,
    actor_membership: OrganizationMembership,
    permission_codes: list[str],
) -> list[Permission]:
    """Validate requested permission codes against catalog, implementation, scope, and actor authority."""
    normalized_codes = [c.strip().lower() for c in permission_codes if c and c.strip()]
    unique_codes = list(dict.fromkeys(normalized_codes))
    if not unique_codes:
        return []

    found_perms = {p.code: p for p in Permission.objects.filter(code__in=unique_codes)}
    missing = [code for code in unique_codes if code not in found_perms]
    if missing:
        raise ValidationError(
            {"permission_codes": [f"Unknown permission code(s): {', '.join(missing)}."]}
        )

    actor_effective = set(get_effective_permissions(actor, organization))
    validated: list[Permission] = []

    for code in unique_codes:
        perm = found_perms[code]
        if perm.scope_type == ScopeType.PLATFORM:
            raise PermissionDenied(
                detail=f"Platform permission '{code}' cannot be added to organization roles.",
                code="platform_permission_forbidden",
            )
        if not perm.is_active:
            raise ValidationError(
                {"permission_codes": [f"Inactive permission '{code}' cannot be assigned."]}
            )
        if not perm.is_implemented:
            raise ValidationError(
                {"permission_codes": [f"Unimplemented permission '{code}' cannot be assigned."]}
            )
        if code in OWNER_ONLY_PERMISSION_CODES and not actor_membership.is_owner:
            raise PermissionDenied(
                detail=f"Permission '{code}' is restricted to organization owners.",
                code="privilege_escalation_denied",
            )
        if not actor_membership.is_owner and code not in actor_effective:
            raise PermissionDenied(
                detail=f"Cannot grant permission '{code}' beyond your own authority.",
                code="privilege_escalation_denied",
            )
        validated.append(perm)

    return validated


def _assert_actor_delegation_over_role_codes(
    *,
    actor: User,
    organization: Organization,
    actor_membership: OrganizationMembership,
    role_perm_codes: set[str],
    action_label: str,
) -> None:
    """Prevent a non-owner from modifying, deleting, assigning, or revoking a higher-privileged role."""
    if actor_membership.is_owner:
        return
    if role_perm_codes & OWNER_ONLY_PERMISSION_CODES:
        raise PermissionDenied(
            detail=f"Cannot {action_label} a role containing owner-only permissions.",
            code="privilege_escalation_denied",
        )
    actor_effective = set(get_effective_permissions(actor, organization))
    unheld = sorted(role_perm_codes - actor_effective)
    if unheld:
        raise PermissionDenied(
            detail=(
                f"Cannot {action_label} role containing permissions beyond your authority: "
                f"{', '.join(unheld)}."
            ),
            code="privilege_escalation_denied",
        )


def create_custom_role(
    *,
    organization: Organization,
    actor: User,
    actor_membership: OrganizationMembership | None = None,
    name: str,
    slug: str | None = None,
    description: str = "",
    scope_type: str = ScopeType.ORGANIZATION,
    permission_codes: list[str] | None = None,
    correlation_id: str = "",
) -> Role:
    """Create a custom organization-scoped role with transactional service-layer enforcement."""
    resolved_membership = require_permission(
        actor,
        "organization.roles.create",
        organization,
        require_operational=True,
    )
    resolved_slug = normalize_organization_slug(slug or name)

    try:
        if scope_type == ScopeType.PLATFORM:
            raise PermissionDenied(
                detail="Organization actors cannot create platform-scoped roles.",
                code="platform_role_forbidden",
            )
        if scope_type not in {ScopeType.ORGANIZATION, ScopeType.SERVICE, ScopeType.ENVIRONMENT}:
            raise ValidationError({"scope_type": ["Invalid role scope type."]})

        with transaction.atomic():
            permissions = _validate_delegable_permissions(
                actor=actor,
                organization=organization,
                actor_membership=resolved_membership,
                permission_codes=permission_codes or [],
            )
            role = Role(
                organization=organization,
                name=name,
                slug=resolved_slug,
                description=description,
                scope_type=scope_type,
                is_system=False,
                is_assignable=True,
                is_active=True,
            )
            try:
                role.save()
            except DjangoValidationError as exc:
                _raise_drf_validation(exc)

            for perm in permissions:
                rp = RolePermission(role=role, permission=perm)
                try:
                    rp.save()
                except DjangoValidationError as exc:
                    _raise_drf_validation(exc)

            record_authorization_audit(
                organization=organization,
                actor=actor,
                action="role.created",
                target_type="role",
                target_id=role.id,
                correlation_id=correlation_id,
                metadata={
                    "slug": role.slug,
                    "scope_type": role.scope_type,
                    "permission_codes": [p.code for p in permissions],
                },
            )
    except PermissionDenied as exc:
        _record_denied_if_active_member(
            organization=organization,
            actor=actor,
            action="role.delegation_denied",
            target_type="role",
            target_id=resolved_slug or "custom-role",
            exc=exc,
            correlation_id=correlation_id,
            extra_metadata={"operation": "create"},
        )
        raise
    except IntegrityError as exc:
        raise ValidationError(
            {"name": ["A role with this name or slug already exists in this scope."]}
        ) from exc

    return role


def update_custom_role(
    *,
    organization: Organization,
    actor: User,
    actor_membership: OrganizationMembership | None = None,
    role_id: uuid.UUID,
    data: dict[str, Any],
    correlation_id: str = "",
) -> Role:
    """Update a non-system custom role with full delegation authority enforcement."""
    resolved_membership = require_permission(
        actor,
        "organization.roles.update",
        organization,
        require_operational=True,
    )

    try:
        with transaction.atomic():
            role = (
                Role.objects.select_for_update()
                .filter(organization=organization, pk=role_id)
                .first()
            )
            if role is None or role.scope_type == ScopeType.PLATFORM:
                raise Http404("Role not found.")
            if role.is_system:
                raise PermissionDenied(
                    detail="System roles cannot be modified by organization users.",
                    code="system_role_immutable",
                )

            existing_codes = set(
                RolePermission.objects.filter(role=role).values_list(
                    "permission__code", flat=True
                )
            )
            _assert_actor_delegation_over_role_codes(
                actor=actor,
                organization=organization,
                actor_membership=resolved_membership,
                role_perm_codes=existing_codes,
                action_label="modify",
            )

            for field in ("name", "description", "is_assignable", "is_active"):
                if field in data:
                    setattr(role, field, data[field])

            try:
                role.save()
            except DjangoValidationError as exc:
                _raise_drf_validation(exc)
            except IntegrityError as exc:
                raise ValidationError(
                    {"name": ["A role with this name already exists in this scope."]}
                ) from exc

            if "permission_codes" in data:
                new_perms = _validate_delegable_permissions(
                    actor=actor,
                    organization=organization,
                    actor_membership=resolved_membership,
                    permission_codes=data["permission_codes"],
                )
                new_codes = {p.code for p in new_perms}

                removed_codes = sorted(existing_codes - new_codes)
                added_codes = sorted(new_codes - existing_codes)

                if removed_codes:
                    RolePermission.objects.filter(
                        role=role,
                        permission__code__in=removed_codes,
                    ).delete()
                    for code in removed_codes:
                        record_authorization_audit(
                            organization=organization,
                            actor=actor,
                            action="role.permission_removed",
                            target_type="role",
                            target_id=role.id,
                            correlation_id=correlation_id,
                            metadata={"permission_code": code},
                        )

                for perm in new_perms:
                    if perm.code in added_codes:
                        rp = RolePermission(role=role, permission=perm)
                        try:
                            rp.save()
                        except DjangoValidationError as exc:
                            _raise_drf_validation(exc)
                        record_authorization_audit(
                            organization=organization,
                            actor=actor,
                            action="role.permission_added",
                            target_type="role",
                            target_id=role.id,
                            correlation_id=correlation_id,
                            metadata={"permission_code": perm.code},
                        )

            record_authorization_audit(
                organization=organization,
                actor=actor,
                action="role.updated",
                target_type="role",
                target_id=role.id,
                correlation_id=correlation_id,
                metadata={"slug": role.slug},
            )
    except PermissionDenied as exc:
        _record_denied_if_active_member(
            organization=organization,
            actor=actor,
            action="role.modification_denied",
            target_type="role",
            target_id=role_id,
            exc=exc,
            correlation_id=correlation_id,
        )
        raise
    return role


def delete_custom_role(
    *,
    organization: Organization,
    actor: User,
    actor_membership: OrganizationMembership | None = None,
    role_id: uuid.UUID,
    correlation_id: str = "",
) -> None:
    """Delete an unassigned custom role within actor's delegation authority."""
    resolved_membership = require_permission(
        actor,
        "organization.roles.delete",
        organization,
        require_operational=True,
    )

    try:
        with transaction.atomic():
            role = (
                Role.objects.select_for_update()
                .filter(organization=organization, pk=role_id)
                .first()
            )
            if role is None or role.scope_type == ScopeType.PLATFORM:
                raise Http404("Role not found.")
            if role.is_system:
                raise PermissionDenied(
                    detail="System roles cannot be deleted by organization users.",
                    code="system_role_immutable",
                )

            role_perm_codes = set(
                RolePermission.objects.filter(role=role).values_list(
                    "permission__code", flat=True
                )
            )
            _assert_actor_delegation_over_role_codes(
                actor=actor,
                organization=organization,
                actor_membership=resolved_membership,
                role_perm_codes=role_perm_codes,
                action_label="delete",
            )

            if (
                MembershipRole.objects.filter(role=role).exists()
                or ResourceMembershipRole.objects.filter(role=role).exists()
            ):
                raise ValidationError(
                    {"role": ["Revoke all member and resource assignments before deleting this role."]}
                )

            role_id_str = str(role.id)
            role_slug = role.slug
            role.delete()

            record_authorization_audit(
                organization=organization,
                actor=actor,
                action="role.deleted",
                target_type="role",
                target_id=role_id_str,
                correlation_id=correlation_id,
                metadata={"slug": role_slug},
            )
    except PermissionDenied as exc:
        _record_denied_if_active_member(
            organization=organization,
            actor=actor,
            action="role.deletion_denied",
            target_type="role",
            target_id=role_id,
            exc=exc,
            correlation_id=correlation_id,
        )
        raise


def assign_role_to_membership(
    *,
    organization: Organization,
    actor: User,
    actor_membership: OrganizationMembership | None = None,
    membership_id: uuid.UUID,
    role_id: uuid.UUID,
    correlation_id: str = "",
) -> MembershipRole:
    """Assign an organization-scoped Role to an active OrganizationMembership."""
    resolved_membership = require_permission(
        actor,
        "organization.roles.assign",
        organization,
        require_operational=True,
    )

    try:
        with transaction.atomic():
            target_membership = (
                OrganizationMembership.objects.select_for_update()
                .filter(organization=organization, pk=membership_id)
                .first()
            )
            if target_membership is None:
                raise Http404("Organization membership not found.")
            if target_membership.status != OrganizationMembership.Status.ACTIVE:
                raise ValidationError(
                    {"membership": ["Roles can only be assigned to active memberships."]}
                )
            if (
                not resolved_membership.is_owner
                and target_membership.id == resolved_membership.id
            ):
                raise PermissionDenied(
                    detail="Non-owners cannot modify their own role assignments.",
                    code="self_privilege_modification_denied",
                )

            role = Role.objects.filter(organization=organization, pk=role_id).first()
            if role is None:
                raise ValidationError(
                    {"role_id": ["Role does not exist in this organization."]},
                    code="cross_tenant_reference",
                )
            if role.scope_type != ScopeType.ORGANIZATION:
                raise ValidationError(
                    {"role_id": ["Only organization-scoped roles can be assigned to a membership."]}
                )
            if not role.is_active or not role.is_assignable:
                raise ValidationError({"role_id": ["Role is inactive or non-assignable."]})

            role_perm_codes = set(
                RolePermission.objects.filter(
                    role=role,
                    permission__is_active=True,
                ).values_list("permission__code", flat=True)
            )
            _assert_actor_delegation_over_role_codes(
                actor=actor,
                organization=organization,
                actor_membership=resolved_membership,
                role_perm_codes=role_perm_codes,
                action_label="assign",
            )

            if MembershipRole.objects.filter(
                organization_membership=target_membership,
                role=role,
            ).exists():
                raise ValidationError({"role_id": ["Membership already has this role assigned."]})

            assignment = MembershipRole(
                organization_membership=target_membership,
                role=role,
                assigned_by=actor,
            )
            try:
                assignment.save()
            except DjangoValidationError as exc:
                _raise_drf_validation(exc)
            except IntegrityError as exc:
                raise ValidationError(
                    {"role_id": ["Membership already has this role assigned."]}
                ) from exc

            record_authorization_audit(
                organization=organization,
                actor=actor,
                action="membership_role.assigned",
                target_type="membership_role",
                target_id=assignment.id,
                correlation_id=correlation_id,
                metadata={
                    "membership_id": str(target_membership.id),
                    "role_id": str(role.id),
                    "role_slug": role.slug,
                },
            )
    except PermissionDenied as exc:
        _record_denied_if_active_member(
            organization=organization,
            actor=actor,
            action="membership_role.assignment_denied",
            target_type="organization_membership",
            target_id=membership_id,
            exc=exc,
            correlation_id=correlation_id,
            extra_metadata={"role_id": str(role_id)},
        )
        raise
    return assignment


def revoke_role_from_membership(
    *,
    organization: Organization,
    actor: User,
    actor_membership: OrganizationMembership | None = None,
    membership_id: uuid.UUID,
    role_id: uuid.UUID,
    correlation_id: str = "",
) -> None:
    """Revoke a MembershipRole assignment within the resolved organization and actor authority."""
    resolved_membership = require_permission(
        actor,
        "organization.roles.assign",
        organization,
        require_operational=True,
    )

    try:
        with transaction.atomic():
            target_membership = (
                OrganizationMembership.objects.select_for_update()
                .filter(organization=organization, pk=membership_id)
                .first()
            )
            if target_membership is None:
                raise Http404("Organization membership not found.")

            assignment = (
                MembershipRole.objects.select_for_update()
                .select_related("role")
                .filter(organization_membership=target_membership, role_id=role_id)
                .first()
            )
            if assignment is None:
                raise Http404("Role assignment not found.")

            if not resolved_membership.is_owner:
                if target_membership.id == resolved_membership.id:
                    raise PermissionDenied(
                        detail="Non-owners cannot modify their own role assignments.",
                        code="self_privilege_modification_denied",
                    )
                if target_membership.is_owner:
                    raise PermissionDenied(
                        detail="Cannot revoke roles from the organization owner.",
                        code="owner_protected",
                    )
                role_perm_codes = set(
                    RolePermission.objects.filter(
                        role=assignment.role,
                        permission__is_active=True,
                    ).values_list("permission__code", flat=True)
                )
                _assert_actor_delegation_over_role_codes(
                    actor=actor,
                    organization=organization,
                    actor_membership=resolved_membership,
                    role_perm_codes=role_perm_codes,
                    action_label="revoke",
                )

            assignment_id_str = str(assignment.id)
            role_slug = assignment.role.slug
            assignment.delete()

            record_authorization_audit(
                organization=organization,
                actor=actor,
                action="membership_role.revoked",
                target_type="membership_role",
                target_id=assignment_id_str,
                correlation_id=correlation_id,
                metadata={
                    "membership_id": str(target_membership.id),
                    "role_id": str(role_id),
                    "role_slug": role_slug,
                },
            )
    except PermissionDenied as exc:
        _record_denied_if_active_member(
            organization=organization,
            actor=actor,
            action="membership_role.revocation_denied",
            target_type="organization_membership",
            target_id=membership_id,
            exc=exc,
            correlation_id=correlation_id,
            extra_metadata={"role_id": str(role_id)},
        )
        raise


def transfer_organization_ownership(
    *,
    organization: Organization,
    actor: User,
    target_membership_id: uuid.UUID,
    correlation_id: str = "",
) -> tuple[OrganizationMembership, OrganizationMembership]:
    """Atomically transfer organization ownership from current owner to an active verified member."""
    try:
        if not organization.is_operational:
            raise PermissionDenied(
                detail=(
                    f"Organization is currently {organization.status} and cannot transfer ownership."
                ),
                code="organization_not_operational",
            )

        with transaction.atomic():
            Organization.objects.select_for_update().get(pk=organization.pk)
            current_owner = (
                OrganizationMembership.objects.select_for_update()
                .filter(
                    organization=organization,
                    user=actor,
                    status=OrganizationMembership.Status.ACTIVE,
                )
                .first()
            )
            if current_owner is None or not current_owner.is_owner:
                raise PermissionDenied(
                    detail="Only the current organization owner can transfer ownership.",
                    code="organization_owner_required",
                )

            target = (
                OrganizationMembership.objects.select_for_update()
                .select_related("user")
                .filter(organization=organization, pk=target_membership_id)
                .first()
            )
            if target is None:
                raise ValidationError(
                    {"target_membership_id": ["Target membership does not belong to this organization."]},
                    code="cross_tenant_reference",
                )
            if target.id == current_owner.id:
                raise ValidationError(
                    {"target_membership_id": ["Target membership is already the organization owner."]}
                )
            if target.status != OrganizationMembership.Status.ACTIVE:
                raise ValidationError(
                    {"target_membership_id": ["Target membership must be active to receive ownership."]}
                )
            if not target.user.can_authenticate or not target.user.is_email_verified:
                raise ValidationError(
                    {"target_membership_id": ["Target user account must be active and email-verified."]}
                )

            # Demote current owner first so uniq_active_owner_per_organization is never violated mid-tx.
            current_owner.is_owner = False
            current_owner.save(update_fields=["is_owner", "updated_at"])

            target.is_owner = True
            target.save(update_fields=["is_owner", "updated_at"])

            record_authorization_audit(
                organization=organization,
                actor=actor,
                action="ownership.transferred",
                target_type="organization_membership",
                target_id=target.id,
                correlation_id=correlation_id,
                metadata={
                    "previous_owner_membership_id": str(current_owner.id),
                    "new_owner_membership_id": str(target.id),
                    "previous_owner_user_id": str(current_owner.user_id),
                    "new_owner_user_id": str(target.user_id),
                },
            )
    except PermissionDenied as exc:
        _record_denied_if_active_member(
            organization=organization,
            actor=actor,
            action="ownership.transfer_denied",
            target_type="organization_membership",
            target_id=target_membership_id,
            exc=exc,
            correlation_id=correlation_id,
        )
        raise

    return current_owner, target


def update_membership_lifecycle_status(
    *,
    organization: Organization,
    actor: User,
    target_membership_id: uuid.UUID,
    new_status: str,
    correlation_id: str = "",
) -> OrganizationMembership:
    """Suspend or remove a non-owner organization membership and audit the change."""
    if new_status not in {
        OrganizationMembership.Status.SUSPENDED,
        OrganizationMembership.Status.REMOVED,
    }:
        raise ValidationError({"status": ["Invalid target membership status."]})

    required_perm = (
        "organization.members.suspend"
        if new_status == OrganizationMembership.Status.SUSPENDED
        else "organization.members.remove"
    )
    require_permission(
        actor,
        required_perm,
        organization,
        require_operational=True,
    )

    try:
        with transaction.atomic():
            target = (
                OrganizationMembership.objects.select_for_update()
                .filter(organization=organization, pk=target_membership_id)
                .first()
            )
            if target is None:
                raise Http404("Organization membership not found.")
            if target.is_owner:
                raise PermissionDenied(
                    detail=(
                        "Cannot suspend or remove the organization owner; "
                        "transfer ownership first."
                    ),
                    code="owner_protected",
                )
            if target.status == new_status:
                return target

            previous_status = target.status
            target.status = new_status
            target.save(update_fields=["status", "updated_at"])

            action = (
                "membership.suspended"
                if new_status == OrganizationMembership.Status.SUSPENDED
                else "membership.removed"
            )
            record_authorization_audit(
                organization=organization,
                actor=actor,
                action=action,
                target_type="organization_membership",
                target_id=target.id,
                correlation_id=correlation_id,
                metadata={
                    "previous_status": previous_status,
                    "new_status": new_status,
                    "target_user_id": str(target.user_id),
                },
            )
    except PermissionDenied as exc:
        _record_denied_if_active_member(
            organization=organization,
            actor=actor,
            action="membership.owner_protection_denied",
            target_type="organization_membership",
            target_id=target_membership_id,
            exc=exc,
            correlation_id=correlation_id,
            extra_metadata={"requested_status": new_status},
        )
        raise

    return target
