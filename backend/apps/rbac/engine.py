"""Centralized reusable RBAC authorization engine."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from django.db.models import QuerySet
from django.http import Http404
from django.utils import timezone
from rest_framework.exceptions import AuthenticationFailed, NotAuthenticated, PermissionDenied

from apps.accounts.tokens import is_account_eligible_for_auth
from apps.organizations.models import (
    Organization,
    OrganizationMembership,
    normalize_organization_slug,
)
from apps.rbac.catalog import (
    NON_OPERATIONAL_READ_PERMISSION_CODES,
    ROLE_SCOPE_COMPATIBLE_PERMISSION_SCOPES,
    ScopeType,
)
from apps.rbac.models import (
    MembershipRole,
    Permission,
    ResourceMembershipRole,
    Role,
    RolePermission,
)
from apps.rbac.resource_access import (
    DatabaseResourceAccessPolicy,
    ModuleActiveChecker,
    ResourceAccessPolicy,
    default_module_active_checker,
    default_service_module_active_checker,
    get_active_environment_access_grant,
    get_active_service_access_grant,
)


@dataclass(frozen=True, slots=True)
class AuthorizationDecision:
    """Structured result of an authorization evaluation."""

    allowed: bool
    code: str
    reason: str
    membership: OrganizationMembership | None = None


def _check_account_security_state(user: Any) -> tuple[bool, str, str]:
    """Validate authentication, account status, and email verification consistently."""
    if user is None or not getattr(user, "is_authenticated", False):
        return False, "not_authenticated", "Authentication required."

    if not is_account_eligible_for_auth(user):
        return False, "account_ineligible", "Account is disabled."

    if not getattr(user, "is_email_verified", False) or getattr(user, "email_verified_at", None) is None:
        return False, "email_verification_required", "Email verification is required."

    return True, "ok", ""


def _resolve_target_service(resource: Any | None, environment: Any | None) -> Any | None:
    """Return the Service instance for resource/environment if present."""
    from apps.services.models import Environment, Service

    if isinstance(environment, Environment):
        return environment.service
    if isinstance(resource, Service):
        return resource
    return None


def _has_owner_implicit_service_env_access(
    *,
    membership: OrganizationMembership,
    organization: Organization,
    resource: Any | None,
    environment: Any | None,
) -> bool:
    """Narrow centralized Owner exception for same-organization Service/Environment resources.

    Active Organization Owners have implicit access to all Service and Environment
    resources (including restricted Production environments) belonging to their own
    organization. Unrecognized resource types and cross-tenant or mismatched
    service/environment pairs always fail closed.
    """
    if (
        not membership.is_owner
        or membership.status != OrganizationMembership.Status.ACTIVE
        or membership.organization_id != organization.id
    ):
        return False
    if resource is None and environment is None:
        return False

    from apps.services.models import Environment, Service

    if resource is not None:
        if not isinstance(resource, Service):
            return False
        if resource.organization_id != organization.id:
            return False

    if environment is not None:
        if not isinstance(environment, Environment):
            return False
        if environment.service.organization_id != organization.id:
            return False
        if isinstance(resource, Service) and environment.service_id != resource.id:
            return False

    return True


def _evaluate_resource_access(
    *,
    membership: OrganizationMembership,
    organization: Organization,
    permission_code: str,
    resource: Any | None,
    environment: Any | None,
    policy: ResourceAccessPolicy,
) -> bool:
    """Evaluate resource access policy with the centralized same-org Owner exception."""
    if _has_owner_implicit_service_env_access(
        membership=membership,
        organization=organization,
        resource=resource,
        environment=environment,
    ):
        return True
    return policy.has_resource_access(
        membership=membership,
        permission_code=permission_code,
        resource=resource,
        environment=environment,
    )


def _get_applicable_resource_role_ids(
    *,
    membership: OrganizationMembership,
    organization: Organization,
    resource: Any | None,
    environment: Any | None,
) -> set[Any]:
    """Return active Role IDs from valid ResourceMembershipRole assignments for resource/environment."""
    from apps.services.models import Environment, Service

    now = timezone.now()

    if environment is not None:
        if not isinstance(environment, Environment):
            return set()
        if environment.service.organization_id != organization.id:
            return set()
        if resource is not None and (
            not isinstance(resource, Service) or environment.service_id != resource.id
        ):
            return set()

        svc_grant = get_active_service_access_grant(
            membership=membership,
            service=environment.service,
            at=now,
        )
        if svc_grant is None:
            return set()

        env_grant = get_active_environment_access_grant(
            membership=membership,
            environment=environment,
            at=now,
        )
        if environment.is_restricted:
            if env_grant is None:
                return set()
            return set(
                ResourceMembershipRole.objects.filter(
                    environment_access_grant=env_grant,
                    role__organization=organization,
                    role__scope_type=ScopeType.ENVIRONMENT,
                    role__is_active=True,
                ).values_list("role_id", flat=True)
            )

        role_ids = set(
            ResourceMembershipRole.objects.filter(
                service_access_grant=svc_grant,
                role__organization=organization,
                role__scope_type=ScopeType.SERVICE,
                role__is_active=True,
            ).values_list("role_id", flat=True)
        )
        if env_grant is not None:
            role_ids.update(
                ResourceMembershipRole.objects.filter(
                    environment_access_grant=env_grant,
                    role__organization=organization,
                    role__scope_type=ScopeType.ENVIRONMENT,
                    role__is_active=True,
                ).values_list("role_id", flat=True)
            )
        return role_ids

    if isinstance(resource, Service):
        if resource.organization_id != organization.id:
            return set()
        svc_grant = get_active_service_access_grant(
            membership=membership,
            service=resource,
            at=now,
        )
        if svc_grant is None:
            return set()
        return set(
            ResourceMembershipRole.objects.filter(
                service_access_grant=svc_grant,
                role__organization=organization,
                role__scope_type=ScopeType.SERVICE,
                role__is_active=True,
            ).values_list("role_id", flat=True)
        )

    return set()


def get_user_organization_roles(
    *,
    user: Any,
    organization: Organization,
) -> QuerySet[Role]:
    """Return active organization-scoped Role records assigned to user in organization."""
    ok, _, _ = _check_account_security_state(user)
    if not ok:
        return Role.objects.none()

    membership = OrganizationMembership.objects.filter(
        organization=organization,
        user=user,
        status=OrganizationMembership.Status.ACTIVE,
    ).first()
    if membership is None:
        return Role.objects.none()

    return (
        Role.objects.filter(
            membership_roles__organization_membership=membership,
            organization=organization,
            scope_type=ScopeType.ORGANIZATION,
            is_active=True,
        )
        .distinct()
        .order_by("-is_system", "name")
    )


def evaluate_permission(
    user: Any,
    permission_code: str,
    organization: Organization,
    *,
    resource: Any | None = None,
    environment: Any | None = None,
    module_active_checker: ModuleActiveChecker | None = None,
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> AuthorizationDecision:
    """Evaluate all security layers for (user, permission_code, organization)."""
    account_ok, err_code, err_reason = _check_account_security_state(user)
    if not account_ok:
        return AuthorizationDecision(False, err_code, err_reason)

    membership = OrganizationMembership.objects.filter(
        organization=organization,
        user=user,
        status=OrganizationMembership.Status.ACTIVE,
    ).first()
    if membership is None:
        return AuthorizationDecision(
            False,
            "not_active_member",
            "User is not an active member of this organization.",
        )

    normalized_code = (permission_code or "").strip().lower()
    permission = Permission.objects.filter(code=normalized_code).first()
    if permission is None or not permission.is_active:
        return AuthorizationDecision(
            False,
            "inactive_or_unknown_permission",
            "Permission is inactive or does not exist in catalog.",
            membership=membership,
        )

    if not permission.is_implemented:
        return AuthorizationDecision(
            False,
            "permission_unimplemented",
            f"Permission '{permission.code}' is not implemented yet.",
            membership=membership,
        )

    if permission.scope_type == ScopeType.PLATFORM:
        return AuthorizationDecision(
            False,
            "platform_scope_forbidden",
            "Platform permissions cannot be granted within an organization context.",
            membership=membership,
        )

    if (
        not organization.is_operational
        and permission.code not in NON_OPERATIONAL_READ_PERMISSION_CODES
    ):
        return AuthorizationDecision(
            False,
            "organization_not_operational",
            (
                f"Organization is currently {organization.status} and cannot perform "
                "operational actions."
            ),
            membership=membership,
        )

    if permission.module_code is not None:
        checker = module_active_checker or default_module_active_checker
        if not checker(organization, permission.module_code):
            return AuthorizationDecision(
                False,
                "module_inactive",
                f"Module '{permission.module_code}' is not active for this organization.",
                membership=membership,
            )
        if module_active_checker is None:
            target_service = _resolve_target_service(resource, environment)
            if target_service is not None and not default_service_module_active_checker(
                target_service,
                permission.module_code,
            ):
                return AuthorizationDecision(
                    False,
                    "service_module_inactive",
                    f"Module '{permission.module_code}' is not assigned and active for this service.",
                    membership=membership,
                )

    policy = resource_access_policy or DatabaseResourceAccessPolicy()
    if (resource is not None or environment is not None) and not _evaluate_resource_access(
        membership=membership,
        organization=organization,
        permission_code=permission.code,
        resource=resource,
        environment=environment,
        policy=policy,
    ):
        return AuthorizationDecision(
            False,
            "resource_access_denied",
            "Membership does not have access grant for this resource.",
            membership=membership,
        )

    if membership.is_owner:
        return AuthorizationDecision(
            True,
            "owner_authorized",
            "Authorized via active organization ownership.",
            membership=membership,
        )

    if resource is None and environment is None:
        has_role_perm = RolePermission.objects.filter(
            permission=permission,
            role__organization=organization,
            role__scope_type=ScopeType.ORGANIZATION,
            role__is_active=True,
            role__membership_roles__organization_membership=membership,
        ).exists()
    else:
        role_ids = _get_applicable_resource_role_ids(
            membership=membership,
            organization=organization,
            resource=resource,
            environment=environment,
        )
        allowed_scopes = (
            ROLE_SCOPE_COMPATIBLE_PERMISSION_SCOPES.get(ScopeType.ENVIRONMENT, frozenset())
            if environment is not None
            else ROLE_SCOPE_COMPATIBLE_PERMISSION_SCOPES.get(ScopeType.SERVICE, frozenset())
        )
        has_role_perm = bool(
            role_ids
            and permission.scope_type in allowed_scopes
            and RolePermission.objects.filter(
                permission=permission,
                role_id__in=role_ids,
                role__organization=organization,
                role__is_active=True,
            ).exists()
        )

    if not has_role_perm:
        return AuthorizationDecision(
            False,
            "permission_denied",
            f"Missing required permission '{permission.code}'.",
            membership=membership,
        )

    return AuthorizationDecision(
        True,
        "role_authorized",
        "Authorized via assigned active role.",
        membership=membership,
    )


def has_permission(
    user: Any,
    permission_code: str,
    organization: Organization,
    *,
    resource: Any | None = None,
    environment: Any | None = None,
    module_active_checker: ModuleActiveChecker | None = None,
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> bool:
    """Boolean wrapper around evaluate_permission."""
    return evaluate_permission(
        user,
        permission_code,
        organization,
        resource=resource,
        environment=environment,
        module_active_checker=module_active_checker,
        resource_access_policy=resource_access_policy,
    ).allowed


def get_effective_permissions(
    user: Any,
    organization: Organization,
    *,
    resource: Any | None = None,
    environment: Any | None = None,
    module_active_checker: ModuleActiveChecker | None = None,
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> list[str]:
    """Compute sorted unique active & implemented permission codes effective for user in org.

    Guaranteed to enforce the exact same security rules as evaluate_permission().
    """
    account_ok, _, _ = _check_account_security_state(user)
    if not account_ok:
        return []

    membership = OrganizationMembership.objects.filter(
        organization=organization,
        user=user,
        status=OrganizationMembership.Status.ACTIVE,
    ).first()
    if membership is None:
        return []

    checker = module_active_checker or default_module_active_checker
    policy = resource_access_policy or DatabaseResourceAccessPolicy()

    if membership.is_owner:
        perms = Permission.objects.filter(
            is_active=True,
            is_implemented=True,
        ).exclude(scope_type=ScopeType.PLATFORM)
    elif resource is None and environment is None:
        role_ids = MembershipRole.objects.filter(
            organization_membership=membership,
            role__organization=organization,
            role__scope_type=ScopeType.ORGANIZATION,
            role__is_active=True,
        ).values_list("role_id", flat=True)
        perms = Permission.objects.filter(
            is_active=True,
            is_implemented=True,
            role_permissions__role_id__in=role_ids,
        ).exclude(scope_type=ScopeType.PLATFORM).distinct()
    else:
        role_ids = _get_applicable_resource_role_ids(
            membership=membership,
            organization=organization,
            resource=resource,
            environment=environment,
        )
        allowed_scopes = (
            ROLE_SCOPE_COMPATIBLE_PERMISSION_SCOPES.get(ScopeType.ENVIRONMENT, frozenset())
            if environment is not None
            else ROLE_SCOPE_COMPATIBLE_PERMISSION_SCOPES.get(ScopeType.SERVICE, frozenset())
        )
        perms = (
            Permission.objects.filter(
                is_active=True,
                is_implemented=True,
                scope_type__in=allowed_scopes,
                role_permissions__role_id__in=role_ids,
            )
            .exclude(scope_type=ScopeType.PLATFORM)
            .distinct()
        )

    target_service = (
        _resolve_target_service(resource, environment)
        if module_active_checker is None
        else None
    )
    effective: list[str] = []
    for perm in perms.order_by("code"):
        if (
            not organization.is_operational
            and perm.code not in NON_OPERATIONAL_READ_PERMISSION_CODES
        ):
            continue
        if perm.module_code is not None:
            if not checker(organization, perm.module_code):
                continue
            if target_service is not None and not default_service_module_active_checker(
                target_service,
                perm.module_code,
            ):
                continue
        if (resource is not None or environment is not None) and not _evaluate_resource_access(
            membership=membership,
            organization=organization,
            permission_code=perm.code,
            resource=resource,
            environment=environment,
            policy=policy,
        ):
            continue
        effective.append(perm.code)
    return effective


def require_permission(
    user: Any,
    permission_code: str,
    organization: Organization,
    *,
    resource: Any | None = None,
    environment: Any | None = None,
    require_operational: bool = False,
    module_active_checker: ModuleActiveChecker | None = None,
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> OrganizationMembership:
    """Enforce authorization and raise 401/403/404 consistently."""
    decision = evaluate_permission(
        user,
        permission_code,
        organization,
        resource=resource,
        environment=environment,
        module_active_checker=module_active_checker,
        resource_access_policy=resource_access_policy,
    )
    if decision.code == "not_authenticated":
        raise NotAuthenticated(detail=decision.reason)
    if decision.code == "account_ineligible":
        raise AuthenticationFailed(detail=decision.reason)
    if decision.code == "not_active_member":
        # Conceal tenant existence from non-members / suspended / removed memberships.
        raise Http404("Organization not found.")
    if not decision.allowed:
        raise PermissionDenied(detail=decision.reason, code=decision.code)

    assert decision.membership is not None
    if require_operational and not organization.is_operational:
        raise PermissionDenied(
            detail=(
                f"Organization is currently {organization.status} and cannot perform "
                "operational actions."
            ),
            code="organization_not_operational",
        )
    return decision.membership


def resolve_organization_permission(
    *,
    user: Any,
    slug: str,
    permission_code: str,
    require_operational: bool = False,
) -> tuple[Organization, OrganizationMembership]:
    """Resolve organization by slug and enforce authorization via centralized engine."""
    normalized_slug = normalize_organization_slug(slug)
    organization = Organization.objects.filter(slug=normalized_slug).first()
    if organization is None:
        raise Http404("Organization not found.")

    membership = require_permission(
        user,
        permission_code,
        organization,
        require_operational=require_operational,
    )
    return organization, membership
