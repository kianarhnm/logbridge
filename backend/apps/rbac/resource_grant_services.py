"""Transactional domain services for Phase 5.2 Resource Access Grants and Scoped Role Assignments."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.http import Http404
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied, ValidationError

from apps.accounts.models import User
from apps.organizations.models import Organization, OrganizationMembership
from apps.rbac.catalog import (
    OWNER_ONLY_PERMISSION_CODES,
    ROLE_SCOPE_COMPATIBLE_PERMISSION_SCOPES,
    ScopeType,
)
from apps.rbac.engine import get_effective_permissions, require_permission
from apps.rbac.models import (
    EnvironmentAccessGrant,
    ResourceMembershipRole,
    Role,
    RolePermission,
    ServiceAccessGrant,
)
from apps.rbac.services import (
    _raise_drf_validation,
    _record_denied_if_active_member,
    record_authorization_audit,
)
from apps.services.models import Environment, Service


def _validate_scoped_roles_for_grant(
    *,
    actor: User,
    actor_membership: OrganizationMembership,
    organization: Organization,
    expected_scope: str,
    role_ids: list[uuid.UUID],
    resource: Service,
    environment: Environment | None = None,
) -> list[Role]:
    """Validate scoped roles for a Service or Environment grant including delegation ceiling."""
    unique_ids = list(dict.fromkeys(role_ids))
    if not unique_ids:
        return []

    allowed_perm_scopes = ROLE_SCOPE_COMPATIBLE_PERMISSION_SCOPES.get(
        expected_scope,
        frozenset(),
    )
    actor_effective = (
        None
        if actor_membership.is_owner
        else set(
            get_effective_permissions(
                actor,
                organization,
                resource=resource,
                environment=environment,
            )
        )
    )

    roles: list[Role] = []
    for role_id in unique_ids:
        role = Role.objects.filter(organization=organization, pk=role_id).first()
        if role is None:
            raise ValidationError(
                {"role_id": ["Role does not exist in this organization."]},
                code="cross_tenant_reference",
            )
        if role.scope_type == ScopeType.PLATFORM:
            raise PermissionDenied(
                detail="Platform roles cannot be assigned to organization resource grants.",
                code="platform_role_forbidden",
            )
        if role.scope_type != expected_scope:
            raise ValidationError(
                {
                    "role_id": [
                        f"Only '{expected_scope}'-scoped roles can be assigned to this grant."
                    ]
                }
            )
        if not role.is_active or not role.is_assignable:
            raise ValidationError(
                {"role_id": ["Role is inactive or non-assignable."]}
            )

        role_rps = list(
            RolePermission.objects.select_related("permission").filter(role=role)
        )
        for rp in role_rps:
            perm = rp.permission
            if not perm.is_active or not perm.is_implemented:
                raise ValidationError(
                    {
                        "role_id": [
                            f"Role contains inactive or unimplemented permission '{perm.code}'."
                        ]
                    }
                )
            if perm.scope_type == ScopeType.PLATFORM:
                raise PermissionDenied(
                    detail=f"Role contains forbidden platform permission '{perm.code}'.",
                    code="platform_permission_forbidden",
                )
            if perm.scope_type not in allowed_perm_scopes:
                raise ValidationError(
                    {
                        "role_id": [
                            f"Permission '{perm.code}' ({perm.scope_type}) is incompatible with '{expected_scope}' grants."
                        ]
                    }
                )

        role_codes = {rp.permission.code for rp in role_rps if rp.permission.is_active}
        if not actor_membership.is_owner:
            if role_codes & OWNER_ONLY_PERMISSION_CODES:
                raise PermissionDenied(
                    detail="Cannot assign a role containing owner-only permissions.",
                    code="privilege_escalation_denied",
                )
            assert actor_effective is not None
            unheld = sorted(role_codes - actor_effective)
            if unheld:
                raise PermissionDenied(
                    detail=(
                        "Cannot assign role containing permissions beyond your resource authority: "
                        f"{', '.join(unheld)}."
                    ),
                    code="privilege_escalation_denied",
                )

        roles.append(role)
    return roles


def _assert_actor_can_modify_grant_roles(
    *,
    actor: User,
    actor_membership: OrganizationMembership,
    organization: Organization,
    grant: ServiceAccessGrant | EnvironmentAccessGrant,
    resource: Service,
    environment: Environment | None,
    action_label: str,
) -> None:
    """Enforce non-owner delegation ceiling when revoking a grant or removing a role from it."""
    if actor_membership.is_owner:
        return
    if grant.organization_membership_id == actor_membership.id:
        raise PermissionDenied(
            detail="Non-owners cannot modify their own resource access grants.",
            code="self_privilege_modification_denied",
        )

    assigned_role_ids = list(grant.role_assignments.values_list("role_id", flat=True))
    if not assigned_role_ids:
        return

    assigned_codes = set(
        RolePermission.objects.filter(
            role_id__in=assigned_role_ids,
            permission__is_active=True,
        ).values_list("permission__code", flat=True)
    )
    if assigned_codes & OWNER_ONLY_PERMISSION_CODES:
        raise PermissionDenied(
            detail=f"Cannot {action_label} grant holding owner-only permissions.",
            code="privilege_escalation_denied",
        )
    actor_effective = set(
        get_effective_permissions(
            actor,
            organization,
            resource=resource,
            environment=environment,
        )
    )
    unheld = sorted(assigned_codes - actor_effective)
    if unheld:
        raise PermissionDenied(
            detail=(
                f"Cannot {action_label} grant holding permissions beyond your resource authority: "
                f"{', '.join(unheld)}."
            ),
            code="privilege_escalation_denied",
        )


def check_resource_grant_validity(
    *,
    grant: ServiceAccessGrant | EnvironmentAccessGrant,
    at: datetime | None = None,
) -> dict[str, Any]:
    """Evaluate and return current validity metadata for a resource access grant."""
    now = at or timezone.now()
    if isinstance(grant, EnvironmentAccessGrant):
        has_parent = grant.has_valid_parent_service_grant(at=now)
        return {
            "is_effective": grant.is_effective_at(at=now),
            "is_revoked": grant.is_revoked,
            "is_expired": grant.is_expired_at(at=now),
            "has_valid_parent_service_grant": has_parent,
        }
    return {
        "is_effective": grant.is_effective_at(at=now),
        "is_revoked": grant.is_revoked,
        "is_expired": grant.is_expired_at(at=now),
        "has_valid_parent_service_grant": True,
    }


def list_service_access_grants(
    *,
    organization: Organization,
    actor: User,
    service_id: uuid.UUID,
    include_revoked: bool = False,
) -> list[ServiceAccessGrant]:
    """List ServiceAccessGrant records scoped strictly to service and organization."""
    service = Service.objects.filter(organization=organization, pk=service_id).first()
    if service is None:
        raise Http404("Service not found.")

    require_permission(actor, "service.access.manage", organization, resource=service)

    qs = (
        ServiceAccessGrant.objects.select_related("organization_membership__user", "service")
        .prefetch_related("role_assignments__role")
        .filter(service=service, service__organization=organization)
    )
    if not include_revoked:
        qs = qs.filter(revoked_at__isnull=True)
    return list(qs.order_by("-created_at"))


def get_service_access_grant(
    *,
    organization: Organization,
    actor: User,
    service_id: uuid.UUID,
    grant_id: uuid.UUID,
) -> ServiceAccessGrant:
    """Retrieve a single ServiceAccessGrant scoped to service and organization."""
    service = Service.objects.filter(organization=organization, pk=service_id).first()
    if service is None:
        raise Http404("Service not found.")

    require_permission(actor, "service.access.manage", organization, resource=service)

    grant = (
        ServiceAccessGrant.objects.select_related("organization_membership__user", "service")
        .prefetch_related("role_assignments__role")
        .filter(service=service, service__organization=organization, pk=grant_id)
        .first()
    )
    if grant is None:
        raise Http404("Service access grant not found.")
    return grant


def grant_service_access(
    *,
    organization: Organization,
    actor: User,
    service_id: uuid.UUID,
    organization_membership_id: uuid.UUID,
    expires_at: datetime | None = None,
    role_ids: list[uuid.UUID] | None = None,
    correlation_id: str = "",
) -> ServiceAccessGrant:
    """Create a ServiceAccessGrant and optional compatible SERVICE-scoped role assignments atomically."""
    try:
        with transaction.atomic():
            service = (
                Service.objects.select_for_update()
                .filter(organization=organization, pk=service_id)
                .first()
            )
            if service is None:
                raise Http404("Service not found.")

            actor_membership = require_permission(
                actor,
                "service.access.manage",
                organization,
                resource=service,
                require_operational=True,
            )

            if service.is_archived:
                raise ValidationError(
                    {"service": ["Cannot grant access to an archived service."]}
                )

            target_membership = (
                OrganizationMembership.objects.select_for_update()
                .filter(organization=organization, pk=organization_membership_id)
                .first()
            )
            if target_membership is None:
                raise ValidationError(
                    {
                        "organization_membership_id": [
                            "Membership does not exist in this organization."
                        ]
                    },
                    code="cross_tenant_reference",
                )
            if target_membership.status != OrganizationMembership.Status.ACTIVE:
                raise ValidationError(
                    {
                        "organization_membership_id": [
                            "Access grants can only be issued to active memberships."
                        ]
                    }
                )
            if (
                not actor_membership.is_owner
                and target_membership.id == actor_membership.id
            ):
                raise PermissionDenied(
                    detail="Non-owners cannot grant resource access to their own membership.",
                    code="self_privilege_modification_denied",
                )

            now = timezone.now()
            if expires_at is not None and expires_at <= now:
                raise ValidationError(
                    {"expires_at": ["Expiration timestamp must be in the future."]}
                )

            existing_unrevoked = list(
                ServiceAccessGrant.objects.select_for_update()
                .filter(
                    organization_membership=target_membership,
                    service=service,
                    revoked_at__isnull=True,
                )
                .order_by("pk")
            )
            for existing_grant in existing_unrevoked:
                if existing_grant.expires_at is None or existing_grant.expires_at > now:
                    raise ValidationError(
                        {
                            "organization_membership_id": [
                                "An active service access grant already exists for this membership."
                            ]
                        }
                    )

            validated_roles = _validate_scoped_roles_for_grant(
                actor=actor,
                actor_membership=actor_membership,
                organization=organization,
                expected_scope=ScopeType.SERVICE,
                role_ids=role_ids or [],
                resource=service,
            )

            for expired_grant in existing_unrevoked:
                expired_grant.revoked_at = now
                expired_grant.revoked_by = actor
                try:
                    expired_grant.full_clean()
                except DjangoValidationError as exc:
                    _raise_drf_validation(exc)
                expired_grant.save(update_fields=["revoked_at", "revoked_by", "updated_at"])
                record_authorization_audit(
                    organization=organization,
                    actor=actor,
                    action="service_access.revoked",
                    target_type="service_access_grant",
                    target_id=expired_grant.id,
                    correlation_id=correlation_id,
                    metadata={
                        "service_id": str(service.id),
                        "organization_membership_id": str(target_membership.id),
                        "reason": "expired_grant_replaced",
                        "expired_at": (
                            expired_grant.expires_at.isoformat()
                            if expired_grant.expires_at
                            else None
                        ),
                    },
                )

            grant = ServiceAccessGrant(
                organization_membership=target_membership,
                service=service,
                granted_by=actor,
                expires_at=expires_at,
            )
            try:
                grant.full_clean()
                with transaction.atomic():
                    grant.save()
            except DjangoValidationError as exc:
                _raise_drf_validation(exc)
            except IntegrityError as exc:
                raise ValidationError(
                    {
                        "organization_membership_id": [
                            "An active service access grant already exists for this membership."
                        ]
                    }
                ) from exc

            record_authorization_audit(
                organization=organization,
                actor=actor,
                action="service_access.granted",
                target_type="service_access_grant",
                target_id=grant.id,
                correlation_id=correlation_id,
                metadata={
                    "service_id": str(service.id),
                    "organization_membership_id": str(target_membership.id),
                    "expires_at": expires_at.isoformat() if expires_at else None,
                },
            )

            for role in validated_roles:
                assignment = ResourceMembershipRole(
                    service_access_grant=grant,
                    role=role,
                    assigned_by=actor,
                )
                try:
                    assignment.full_clean()
                    with transaction.atomic():
                        assignment.save()
                except DjangoValidationError as exc:
                    _raise_drf_validation(exc)
                except IntegrityError as exc:
                    raise ValidationError(
                        {"role_id": ["This role is already assigned to the service access grant."]}
                    ) from exc
                record_authorization_audit(
                    organization=organization,
                    actor=actor,
                    action="resource_role.assigned",
                    target_type="resource_membership_role",
                    target_id=assignment.id,
                    correlation_id=correlation_id,
                    metadata={
                        "grant_type": "service",
                        "grant_id": str(grant.id),
                        "service_id": str(service.id),
                        "role_id": str(role.id),
                        "role_slug": role.slug,
                    },
                )
    except PermissionDenied as exc:
        _record_denied_if_active_member(
            organization=organization,
            actor=actor,
            action="service_access.grant_denied",
            target_type="service",
            target_id=service_id,
            exc=exc,
            correlation_id=correlation_id,
            extra_metadata={"organization_membership_id": str(organization_membership_id)},
        )
        raise

    return grant


def revoke_service_access(
    *,
    organization: Organization,
    actor: User,
    service_id: uuid.UUID,
    grant_id: uuid.UUID,
    correlation_id: str = "",
) -> ServiceAccessGrant:
    """Revoke an active ServiceAccessGrant immediately without physical deletion."""
    try:
        with transaction.atomic():
            service = (
                Service.objects.select_for_update()
                .filter(organization=organization, pk=service_id)
                .first()
            )
            if service is None:
                raise Http404("Service not found.")

            actor_membership = require_permission(
                actor,
                "service.access.manage",
                organization,
                resource=service,
                require_operational=True,
            )

            grant = (
                ServiceAccessGrant.objects.select_for_update()
                .filter(service=service, service__organization=organization, pk=grant_id)
                .first()
            )
            if grant is None:
                raise Http404("Service access grant not found.")

            _assert_actor_can_modify_grant_roles(
                actor=actor,
                actor_membership=actor_membership,
                organization=organization,
                grant=grant,
                resource=service,
                environment=None,
                action_label="revoke",
            )

            if grant.is_revoked:
                raise ValidationError(
                    {"grant": ["Service access grant is already revoked."]}
                )

            grant.revoked_at = timezone.now()
            grant.revoked_by = actor
            try:
                grant.full_clean()
            except DjangoValidationError as exc:
                _raise_drf_validation(exc)
            grant.save(update_fields=["revoked_at", "revoked_by", "updated_at"])

            record_authorization_audit(
                organization=organization,
                actor=actor,
                action="service_access.revoked",
                target_type="service_access_grant",
                target_id=grant.id,
                correlation_id=correlation_id,
                metadata={
                    "service_id": str(service.id),
                    "organization_membership_id": str(grant.organization_membership_id),
                },
            )
    except PermissionDenied as exc:
        _record_denied_if_active_member(
            organization=organization,
            actor=actor,
            action="service_access.revocation_denied",
            target_type="service_access_grant",
            target_id=grant_id,
            exc=exc,
            correlation_id=correlation_id,
            extra_metadata={"service_id": str(service_id)},
        )
        raise

    return grant


def list_environment_access_grants(
    *,
    organization: Organization,
    actor: User,
    environment_id: uuid.UUID,
    include_revoked: bool = False,
) -> list[EnvironmentAccessGrant]:
    """List EnvironmentAccessGrant records scoped strictly to environment and organization."""
    environment = (
        Environment.objects.select_related("service")
        .filter(service__organization=organization, pk=environment_id)
        .first()
    )
    if environment is None:
        raise Http404("Environment not found.")

    require_permission(
        actor,
        "environment.access.manage",
        organization,
        resource=environment.service,
        environment=environment,
    )

    qs = (
        EnvironmentAccessGrant.objects.select_related(
            "organization_membership__user",
            "environment__service",
        )
        .prefetch_related("role_assignments__role")
        .filter(environment=environment, environment__service__organization=organization)
    )
    if not include_revoked:
        qs = qs.filter(revoked_at__isnull=True)
    return list(qs.order_by("-created_at"))


def get_environment_access_grant(
    *,
    organization: Organization,
    actor: User,
    environment_id: uuid.UUID,
    grant_id: uuid.UUID,
) -> EnvironmentAccessGrant:
    """Retrieve a single EnvironmentAccessGrant scoped strictly to environment and organization."""
    environment = (
        Environment.objects.select_related("service")
        .filter(service__organization=organization, pk=environment_id)
        .first()
    )
    if environment is None:
        raise Http404("Environment not found.")

    require_permission(
        actor,
        "environment.access.manage",
        organization,
        resource=environment.service,
        environment=environment,
    )

    grant = (
        EnvironmentAccessGrant.objects.select_related(
            "organization_membership__user",
            "environment__service",
        )
        .prefetch_related("role_assignments__role")
        .filter(
            environment=environment,
            environment__service__organization=organization,
            pk=grant_id,
        )
        .first()
    )
    if grant is None:
        raise Http404("Environment access grant not found.")
    return grant


def grant_environment_access(
    *,
    organization: Organization,
    actor: User,
    environment_id: uuid.UUID,
    organization_membership_id: uuid.UUID,
    expires_at: datetime | None = None,
    role_ids: list[uuid.UUID] | None = None,
    correlation_id: str = "",
) -> EnvironmentAccessGrant:
    """Create an EnvironmentAccessGrant requiring an active parent ServiceAccessGrant."""
    try:
        with transaction.atomic():
            service_id = (
                Environment.objects.filter(service__organization=organization, pk=environment_id)
                .values_list("service_id", flat=True)
                .first()
            )
            if service_id is None:
                raise Http404("Environment not found.")

            service = (
                Service.objects.select_for_update()
                .filter(organization=organization, pk=service_id)
                .first()
            )
            if service is None:
                raise Http404("Service not found.")

            environment = (
                Environment.objects.select_for_update()
                .select_related("service")
                .filter(service=service, pk=environment_id)
                .first()
            )
            if environment is None:
                raise Http404("Environment not found.")

            actor_membership = require_permission(
                actor,
                "environment.access.manage",
                organization,
                resource=service,
                environment=environment,
                require_operational=True,
            )

            if environment.is_archived or service.is_archived:
                raise ValidationError(
                    {"environment": ["Cannot grant access to an archived environment or service."]}
                )

            target_membership = (
                OrganizationMembership.objects.select_for_update()
                .filter(organization=organization, pk=organization_membership_id)
                .first()
            )
            if target_membership is None:
                raise ValidationError(
                    {
                        "organization_membership_id": [
                            "Membership does not exist in this organization."
                        ]
                    },
                    code="cross_tenant_reference",
                )
            if target_membership.status != OrganizationMembership.Status.ACTIVE:
                raise ValidationError(
                    {
                        "organization_membership_id": [
                            "Access grants can only be issued to active memberships."
                        ]
                    }
                )
            if (
                not actor_membership.is_owner
                and target_membership.id == actor_membership.id
            ):
                raise PermissionDenied(
                    detail="Non-owners cannot grant resource access to their own membership.",
                    code="self_privilege_modification_denied",
                )

            now = timezone.now()
            if expires_at is not None and expires_at <= now:
                raise ValidationError(
                    {"expires_at": ["Expiration timestamp must be in the future."]}
                )

            parent_grant = (
                ServiceAccessGrant.objects.select_for_update()
                .filter(
                    organization_membership=target_membership,
                    service=service,
                    revoked_at__isnull=True,
                )
                .filter(Q(expires_at__isnull=True) | Q(expires_at__gt=now))
                .order_by("pk")
                .first()
            )
            if parent_grant is None:
                raise ValidationError(
                    {
                        "organization_membership_id": [
                            "An active, unexpired parent service access grant is required before granting environment access."
                        ]
                    }
                )

            existing_unrevoked = list(
                EnvironmentAccessGrant.objects.select_for_update()
                .filter(
                    organization_membership=target_membership,
                    environment=environment,
                    revoked_at__isnull=True,
                )
                .order_by("pk")
            )
            for existing_grant in existing_unrevoked:
                if existing_grant.expires_at is None or existing_grant.expires_at > now:
                    raise ValidationError(
                        {
                            "organization_membership_id": [
                                "An active environment access grant already exists for this membership."
                            ]
                        }
                    )

            validated_roles = _validate_scoped_roles_for_grant(
                actor=actor,
                actor_membership=actor_membership,
                organization=organization,
                expected_scope=ScopeType.ENVIRONMENT,
                role_ids=role_ids or [],
                resource=service,
                environment=environment,
            )

            for expired_grant in existing_unrevoked:
                expired_grant.revoked_at = now
                expired_grant.revoked_by = actor
                try:
                    expired_grant.full_clean()
                except DjangoValidationError as exc:
                    _raise_drf_validation(exc)
                expired_grant.save(update_fields=["revoked_at", "revoked_by", "updated_at"])
                record_authorization_audit(
                    organization=organization,
                    actor=actor,
                    action="environment_access.revoked",
                    target_type="environment_access_grant",
                    target_id=expired_grant.id,
                    correlation_id=correlation_id,
                    metadata={
                        "service_id": str(service.id),
                        "environment_id": str(environment.id),
                        "organization_membership_id": str(target_membership.id),
                        "reason": "expired_grant_replaced",
                        "expired_at": (
                            expired_grant.expires_at.isoformat()
                            if expired_grant.expires_at
                            else None
                        ),
                    },
                )

            grant = EnvironmentAccessGrant(
                organization_membership=target_membership,
                environment=environment,
                granted_by=actor,
                expires_at=expires_at,
            )
            try:
                grant.full_clean()
                with transaction.atomic():
                    grant.save()
            except DjangoValidationError as exc:
                _raise_drf_validation(exc)
            except IntegrityError as exc:
                raise ValidationError(
                    {
                        "organization_membership_id": [
                            "An active environment access grant already exists for this membership."
                        ]
                    }
                ) from exc

            record_authorization_audit(
                organization=organization,
                actor=actor,
                action="environment_access.granted",
                target_type="environment_access_grant",
                target_id=grant.id,
                correlation_id=correlation_id,
                metadata={
                    "service_id": str(service.id),
                    "environment_id": str(environment.id),
                    "organization_membership_id": str(target_membership.id),
                    "expires_at": expires_at.isoformat() if expires_at else None,
                },
            )

            for role in validated_roles:
                assignment = ResourceMembershipRole(
                    environment_access_grant=grant,
                    role=role,
                    assigned_by=actor,
                )
                try:
                    assignment.full_clean()
                    with transaction.atomic():
                        assignment.save()
                except DjangoValidationError as exc:
                    _raise_drf_validation(exc)
                except IntegrityError as exc:
                    raise ValidationError(
                        {
                            "role_id": [
                                "This role is already assigned to the environment access grant."
                            ]
                        }
                    ) from exc
                record_authorization_audit(
                    organization=organization,
                    actor=actor,
                    action="resource_role.assigned",
                    target_type="resource_membership_role",
                    target_id=assignment.id,
                    correlation_id=correlation_id,
                    metadata={
                        "grant_type": "environment",
                        "grant_id": str(grant.id),
                        "environment_id": str(environment.id),
                        "role_id": str(role.id),
                        "role_slug": role.slug,
                    },
                )
    except PermissionDenied as exc:
        _record_denied_if_active_member(
            organization=organization,
            actor=actor,
            action="environment_access.grant_denied",
            target_type="environment",
            target_id=environment_id,
            exc=exc,
            correlation_id=correlation_id,
            extra_metadata={"organization_membership_id": str(organization_membership_id)},
        )
        raise

    return grant


def revoke_environment_access(
    *,
    organization: Organization,
    actor: User,
    environment_id: uuid.UUID,
    grant_id: uuid.UUID,
    correlation_id: str = "",
) -> EnvironmentAccessGrant:
    """Revoke an active EnvironmentAccessGrant immediately without physical deletion."""
    try:
        with transaction.atomic():
            service_id = (
                Environment.objects.filter(service__organization=organization, pk=environment_id)
                .values_list("service_id", flat=True)
                .first()
            )
            if service_id is None:
                raise Http404("Environment not found.")

            service = (
                Service.objects.select_for_update()
                .filter(organization=organization, pk=service_id)
                .first()
            )
            if service is None:
                raise Http404("Service not found.")

            environment = (
                Environment.objects.select_for_update()
                .select_related("service")
                .filter(service=service, pk=environment_id)
                .first()
            )
            if environment is None:
                raise Http404("Environment not found.")

            actor_membership = require_permission(
                actor,
                "environment.access.manage",
                organization,
                resource=service,
                environment=environment,
                require_operational=True,
            )

            grant = (
                EnvironmentAccessGrant.objects.select_for_update()
                .filter(
                    environment=environment,
                    environment__service__organization=organization,
                    pk=grant_id,
                )
                .first()
            )
            if grant is None:
                raise Http404("Environment access grant not found.")

            _assert_actor_can_modify_grant_roles(
                actor=actor,
                actor_membership=actor_membership,
                organization=organization,
                grant=grant,
                resource=service,
                environment=environment,
                action_label="revoke",
            )

            if grant.is_revoked:
                raise ValidationError(
                    {"grant": ["Environment access grant is already revoked."]}
                )

            grant.revoked_at = timezone.now()
            grant.revoked_by = actor
            try:
                grant.full_clean()
            except DjangoValidationError as exc:
                _raise_drf_validation(exc)
            grant.save(update_fields=["revoked_at", "revoked_by", "updated_at"])

            record_authorization_audit(
                organization=organization,
                actor=actor,
                action="environment_access.revoked",
                target_type="environment_access_grant",
                target_id=grant.id,
                correlation_id=correlation_id,
                metadata={
                    "service_id": str(environment.service_id),
                    "environment_id": str(environment.id),
                    "organization_membership_id": str(grant.organization_membership_id),
                },
            )
    except PermissionDenied as exc:
        _record_denied_if_active_member(
            organization=organization,
            actor=actor,
            action="environment_access.revocation_denied",
            target_type="environment_access_grant",
            target_id=grant_id,
            exc=exc,
            correlation_id=correlation_id,
            extra_metadata={"environment_id": str(environment_id)},
        )
        raise

    return grant


def assign_role_to_service_grant(
    *,
    organization: Organization,
    actor: User,
    service_id: uuid.UUID,
    grant_id: uuid.UUID,
    role_id: uuid.UUID,
    correlation_id: str = "",
) -> ResourceMembershipRole:
    """Assign a compatible SERVICE-scoped Role to an active ServiceAccessGrant."""
    try:
        with transaction.atomic():
            service = (
                Service.objects.select_for_update()
                .filter(organization=organization, pk=service_id)
                .first()
            )
            if service is None:
                raise Http404("Service not found.")

            actor_membership = require_permission(
                actor,
                "service.access.manage",
                organization,
                resource=service,
                require_operational=True,
            )

            grant = (
                ServiceAccessGrant.objects.select_for_update()
                .filter(service=service, service__organization=organization, pk=grant_id)
                .first()
            )
            if grant is None:
                raise Http404("Service access grant not found.")
            if not grant.is_effective_at(at=timezone.now()):
                raise ValidationError(
                    {"grant": ["Cannot assign roles to a revoked, expired, or inactive grant."]}
                )
            if (
                not actor_membership.is_owner
                and grant.organization_membership_id == actor_membership.id
            ):
                raise PermissionDenied(
                    detail="Non-owners cannot modify role assignments on their own grant.",
                    code="self_privilege_modification_denied",
                )

            role = _validate_scoped_roles_for_grant(
                actor=actor,
                actor_membership=actor_membership,
                organization=organization,
                expected_scope=ScopeType.SERVICE,
                role_ids=[role_id],
                resource=service,
            )[0]

            if ResourceMembershipRole.objects.filter(
                service_access_grant=grant,
                role=role,
            ).exists():
                raise ValidationError(
                    {"role_id": ["This role is already assigned to the service access grant."]}
                )

            assignment = ResourceMembershipRole(
                service_access_grant=grant,
                role=role,
                assigned_by=actor,
            )
            try:
                assignment.full_clean()
                with transaction.atomic():
                    assignment.save()
            except DjangoValidationError as exc:
                _raise_drf_validation(exc)
            except IntegrityError as exc:
                raise ValidationError(
                    {"role_id": ["This role is already assigned to the service access grant."]}
                ) from exc

            record_authorization_audit(
                organization=organization,
                actor=actor,
                action="resource_role.assigned",
                target_type="resource_membership_role",
                target_id=assignment.id,
                correlation_id=correlation_id,
                metadata={
                    "grant_type": "service",
                    "grant_id": str(grant.id),
                    "service_id": str(service.id),
                    "role_id": str(role.id),
                    "role_slug": role.slug,
                },
            )
    except PermissionDenied as exc:
        _record_denied_if_active_member(
            organization=organization,
            actor=actor,
            action="resource_role.assignment_denied",
            target_type="service_access_grant",
            target_id=grant_id,
            exc=exc,
            correlation_id=correlation_id,
            extra_metadata={"role_id": str(role_id)},
        )
        raise

    return assignment


def remove_role_from_service_grant(
    *,
    organization: Organization,
    actor: User,
    service_id: uuid.UUID,
    grant_id: uuid.UUID,
    role_id: uuid.UUID,
    correlation_id: str = "",
) -> None:
    """Remove a SERVICE-scoped Role assignment from a ServiceAccessGrant."""
    try:
        with transaction.atomic():
            service = (
                Service.objects.select_for_update()
                .filter(organization=organization, pk=service_id)
                .first()
            )
            if service is None:
                raise Http404("Service not found.")

            actor_membership = require_permission(
                actor,
                "service.access.manage",
                organization,
                resource=service,
                require_operational=True,
            )

            grant = (
                ServiceAccessGrant.objects.select_for_update()
                .filter(service=service, service__organization=organization, pk=grant_id)
                .first()
            )
            if grant is None:
                raise Http404("Service access grant not found.")
            if (
                not actor_membership.is_owner
                and grant.organization_membership_id == actor_membership.id
            ):
                raise PermissionDenied(
                    detail="Non-owners cannot modify role assignments on their own grant.",
                    code="self_privilege_modification_denied",
                )

            assignment = (
                ResourceMembershipRole.objects.select_for_update()
                .select_related("role")
                .filter(service_access_grant=grant, role_id=role_id)
                .first()
            )
            if assignment is None:
                raise Http404("Resource role assignment not found.")

            if not actor_membership.is_owner:
                role_codes = set(
                    RolePermission.objects.filter(
                        role=assignment.role,
                        permission__is_active=True,
                    ).values_list("permission__code", flat=True)
                )
                actor_effective = set(
                    get_effective_permissions(actor, organization, resource=service)
                )
                unheld = sorted(role_codes - actor_effective)
                if (role_codes & OWNER_ONLY_PERMISSION_CODES) or unheld:
                    raise PermissionDenied(
                        detail="Cannot remove a role containing permissions beyond your authority.",
                        code="privilege_escalation_denied",
                    )

            assignment_id_str = str(assignment.id)
            role_slug = assignment.role.slug
            assignment.delete()

            record_authorization_audit(
                organization=organization,
                actor=actor,
                action="resource_role.removed",
                target_type="resource_membership_role",
                target_id=assignment_id_str,
                correlation_id=correlation_id,
                metadata={
                    "grant_type": "service",
                    "grant_id": str(grant.id),
                    "service_id": str(service.id),
                    "role_id": str(role_id),
                    "role_slug": role_slug,
                },
            )
    except PermissionDenied as exc:
        _record_denied_if_active_member(
            organization=organization,
            actor=actor,
            action="resource_role.removal_denied",
            target_type="service_access_grant",
            target_id=grant_id,
            exc=exc,
            correlation_id=correlation_id,
            extra_metadata={"role_id": str(role_id)},
        )
        raise


def assign_role_to_environment_grant(
    *,
    organization: Organization,
    actor: User,
    environment_id: uuid.UUID,
    grant_id: uuid.UUID,
    role_id: uuid.UUID,
    correlation_id: str = "",
) -> ResourceMembershipRole:
    """Assign a compatible ENVIRONMENT-scoped Role to an active EnvironmentAccessGrant."""
    try:
        with transaction.atomic():
            service_id = (
                Environment.objects.filter(service__organization=organization, pk=environment_id)
                .values_list("service_id", flat=True)
                .first()
            )
            if service_id is None:
                raise Http404("Environment not found.")

            service = (
                Service.objects.select_for_update()
                .filter(organization=organization, pk=service_id)
                .first()
            )
            if service is None:
                raise Http404("Service not found.")

            environment = (
                Environment.objects.select_for_update()
                .select_related("service")
                .filter(service=service, pk=environment_id)
                .first()
            )
            if environment is None:
                raise Http404("Environment not found.")

            actor_membership = require_permission(
                actor,
                "environment.access.manage",
                organization,
                resource=service,
                environment=environment,
                require_operational=True,
            )

            grant_membership_id = (
                EnvironmentAccessGrant.objects.filter(
                    environment=environment,
                    environment__service__organization=organization,
                    pk=grant_id,
                )
                .values_list("organization_membership_id", flat=True)
                .first()
            )
            if grant_membership_id is None:
                raise Http404("Environment access grant not found.")

            # Lock active parent ServiceAccessGrant rows BEFORE EnvironmentAccessGrant in canonical lock order.
            list(
                ServiceAccessGrant.objects.select_for_update()
                .filter(
                    organization_membership_id=grant_membership_id,
                    service=service,
                    revoked_at__isnull=True,
                )
                .order_by("pk")
            )

            grant = (
                EnvironmentAccessGrant.objects.select_for_update()
                .filter(
                    environment=environment,
                    environment__service__organization=organization,
                    pk=grant_id,
                )
                .first()
            )
            if grant is None:
                raise Http404("Environment access grant not found.")
            if not grant.is_effective_at(at=timezone.now()):
                raise ValidationError(
                    {
                        "grant": [
                            "Cannot assign roles when the environment grant or parent service grant is inactive, revoked, or expired."
                        ]
                    }
                )
            if (
                not actor_membership.is_owner
                and grant.organization_membership_id == actor_membership.id
            ):
                raise PermissionDenied(
                    detail="Non-owners cannot modify role assignments on their own grant.",
                    code="self_privilege_modification_denied",
                )

            role = _validate_scoped_roles_for_grant(
                actor=actor,
                actor_membership=actor_membership,
                organization=organization,
                expected_scope=ScopeType.ENVIRONMENT,
                role_ids=[role_id],
                resource=service,
                environment=environment,
            )[0]

            if ResourceMembershipRole.objects.filter(
                environment_access_grant=grant,
                role=role,
            ).exists():
                raise ValidationError(
                    {
                        "role_id": [
                            "This role is already assigned to the environment access grant."
                        ]
                    }
                )

            assignment = ResourceMembershipRole(
                environment_access_grant=grant,
                role=role,
                assigned_by=actor,
            )
            try:
                assignment.full_clean()
                with transaction.atomic():
                    assignment.save()
            except DjangoValidationError as exc:
                _raise_drf_validation(exc)
            except IntegrityError as exc:
                raise ValidationError(
                    {
                        "role_id": [
                            "This role is already assigned to the environment access grant."
                        ]
                    }
                ) from exc

            record_authorization_audit(
                organization=organization,
                actor=actor,
                action="resource_role.assigned",
                target_type="resource_membership_role",
                target_id=assignment.id,
                correlation_id=correlation_id,
                metadata={
                    "grant_type": "environment",
                    "grant_id": str(grant.id),
                    "environment_id": str(environment.id),
                    "role_id": str(role.id),
                    "role_slug": role.slug,
                },
            )
    except PermissionDenied as exc:
        _record_denied_if_active_member(
            organization=organization,
            actor=actor,
            action="resource_role.assignment_denied",
            target_type="environment_access_grant",
            target_id=grant_id,
            exc=exc,
            correlation_id=correlation_id,
            extra_metadata={"role_id": str(role_id)},
        )
        raise

    return assignment


def remove_role_from_environment_grant(
    *,
    organization: Organization,
    actor: User,
    environment_id: uuid.UUID,
    grant_id: uuid.UUID,
    role_id: uuid.UUID,
    correlation_id: str = "",
) -> None:
    """Remove an ENVIRONMENT-scoped Role assignment from an EnvironmentAccessGrant."""
    try:
        with transaction.atomic():
            service_id = (
                Environment.objects.filter(service__organization=organization, pk=environment_id)
                .values_list("service_id", flat=True)
                .first()
            )
            if service_id is None:
                raise Http404("Environment not found.")

            service = (
                Service.objects.select_for_update()
                .filter(organization=organization, pk=service_id)
                .first()
            )
            if service is None:
                raise Http404("Service not found.")

            environment = (
                Environment.objects.select_for_update()
                .select_related("service")
                .filter(service=service, pk=environment_id)
                .first()
            )
            if environment is None:
                raise Http404("Environment not found.")

            actor_membership = require_permission(
                actor,
                "environment.access.manage",
                organization,
                resource=service,
                environment=environment,
                require_operational=True,
            )

            grant = (
                EnvironmentAccessGrant.objects.select_for_update()
                .filter(
                    environment=environment,
                    environment__service__organization=organization,
                    pk=grant_id,
                )
                .first()
            )
            if grant is None:
                raise Http404("Environment access grant not found.")
            if (
                not actor_membership.is_owner
                and grant.organization_membership_id == actor_membership.id
            ):
                raise PermissionDenied(
                    detail="Non-owners cannot modify role assignments on their own grant.",
                    code="self_privilege_modification_denied",
                )

            assignment = (
                ResourceMembershipRole.objects.select_for_update()
                .select_related("role")
                .filter(environment_access_grant=grant, role_id=role_id)
                .first()
            )
            if assignment is None:
                raise Http404("Resource role assignment not found.")

            if not actor_membership.is_owner:
                role_codes = set(
                    RolePermission.objects.filter(
                        role=assignment.role,
                        permission__is_active=True,
                    ).values_list("permission__code", flat=True)
                )
                actor_effective = set(
                    get_effective_permissions(
                        actor,
                        organization,
                        resource=service,
                        environment=environment,
                    )
                )
                unheld = sorted(role_codes - actor_effective)
                if (role_codes & OWNER_ONLY_PERMISSION_CODES) or unheld:
                    raise PermissionDenied(
                        detail="Cannot remove a role containing permissions beyond your authority.",
                        code="privilege_escalation_denied",
                    )

            assignment_id_str = str(assignment.id)
            role_slug = assignment.role.slug
            assignment.delete()

            record_authorization_audit(
                organization=organization,
                actor=actor,
                action="resource_role.removed",
                target_type="resource_membership_role",
                target_id=assignment_id_str,
                correlation_id=correlation_id,
                metadata={
                    "grant_type": "environment",
                    "grant_id": str(grant.id),
                    "environment_id": str(environment.id),
                    "role_id": str(role_id),
                    "role_slug": role_slug,
                },
            )
    except PermissionDenied as exc:
        _record_denied_if_active_member(
            organization=organization,
            actor=actor,
            action="resource_role.removal_denied",
            target_type="environment_access_grant",
            target_id=grant_id,
            exc=exc,
            correlation_id=correlation_id,
            extra_metadata={"role_id": str(role_id)},
        )
        raise
