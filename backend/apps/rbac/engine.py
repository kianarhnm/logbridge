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
    require_operational: bool = False,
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

    if not organization.is_operational and (
        require_operational or permission.code not in NON_OPERATIONAL_READ_PERMISSION_CODES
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
    require_operational: bool = False,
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
        require_operational=require_operational,
        module_active_checker=module_active_checker,
        resource_access_policy=resource_access_policy,
    ).allowed


class ScopedPermissionEvaluator:
    """Request-scoped, non-global permission evaluator strictly bound to one (user, organization).

    Enforces the exact same authorization layers and fail-closed invariants as
    evaluate_permission(), while caching read-only lookup results within a single
    request/service call to eliminate repeated SQL queries across environments and signals.
    Never share an instance across users, organizations, or HTTP requests.
    """

    def __init__(
        self,
        *,
        user: Any,
        organization: Organization,
        module_active_checker: ModuleActiveChecker | None = None,
        resource_access_policy: ResourceAccessPolicy | None = None,
    ) -> None:
        self.user = user
        self.organization = organization
        self.module_active_checker = module_active_checker
        self.resource_access_policy = resource_access_policy
        self._now = timezone.now()
        self._account_state: tuple[bool, str, str] | None = None
        self._membership_loaded = False
        self._membership: OrganizationMembership | None = None
        self._permissions: dict[str, Permission | None] = {}
        self._org_modules: dict[str, bool] = {}
        self._svc_modules: dict[tuple[Any, str], bool] = {}
        self._svc_grants: dict[Any, Any | None] = {}
        self._env_grants: dict[Any, Any | None] = {}
        self._svc_role_ids: dict[Any, frozenset[Any]] = {}
        self._env_role_ids: dict[Any, frozenset[Any]] = {}
        self._org_role_perm_cache: dict[Any, bool] = {}
        self._resource_role_perm_cache: dict[tuple[Any, frozenset[Any]], bool] = {}
        self._decisions: dict[tuple[Any, ...], AuthorizationDecision] = {}

    def _get_account_state(self) -> tuple[bool, str, str]:
        if self._account_state is None:
            self._account_state = _check_account_security_state(self.user)
        return self._account_state

    def get_active_membership(self) -> OrganizationMembership | None:
        if not self._membership_loaded:
            account_ok, _, _ = self._get_account_state()
            if account_ok:
                self._membership = OrganizationMembership.objects.filter(
                    organization=self.organization,
                    user=self.user,
                    status=OrganizationMembership.Status.ACTIVE,
                ).first()
            self._membership_loaded = True
        return self._membership

    def prefetch_permissions(self, codes: Any) -> None:
        """Load multiple Permission catalog rows in a single SQL query."""
        normalized = sorted(
            {
                (code or "").strip().lower()
                for code in codes
                if (code or "").strip().lower() not in self._permissions
            }
        )
        if not normalized:
            return
        found = {
            perm.code: perm
            for perm in Permission.objects.filter(code__in=normalized)
        }
        for code in normalized:
            self._permissions[code] = found.get(code)

    def prefetch_resource_grants(
        self,
        *,
        services: Any = (),
        environments: Any = (),
    ) -> None:
        """Batch-load org/service modules, active grants, and resource role IDs in O(1) SQL queries."""
        from django.db.models import Q

        from apps.monitoring.models import OrganizationModule, ServiceMonitoringModule
        from apps.rbac.catalog import CanonicalModule
        from apps.rbac.models import EnvironmentAccessGrant, ServiceAccessGrant

        membership = self.get_active_membership()
        if membership is None:
            return

        service_list = [svc for svc in services if getattr(svc, "pk", None) is not None]
        env_list = [env for env in environments if getattr(env, "pk", None) is not None]
        same_org_svc_ids = {
            svc.pk for svc in service_list if getattr(svc, "organization_id", None) == self.organization.id
        }
        same_org_env_ids = {
            env.pk
            for env in env_list
            if getattr(getattr(env, "service", None), "organization_id", None) == self.organization.id
        }
        for env in env_list:
            svc_obj = getattr(env, "service", None)
            if svc_obj is not None and getattr(svc_obj, "organization_id", None) == self.organization.id:
                same_org_svc_ids.add(svc_obj.pk)

        if self.module_active_checker is None:
            missing_org_mods = [m for m in CanonicalModule.values if m not in self._org_modules]
            if missing_org_mods:
                active_org_mods = set(
                    OrganizationModule.objects.filter(
                        organization=self.organization,
                        is_active=True,
                    ).values_list("module_code", flat=True)
                )
                for mod in missing_org_mods:
                    self._org_modules[mod] = mod in active_org_mods

            if same_org_svc_ids:
                missing_svc_ids = [
                    sid
                    for sid in same_org_svc_ids
                    if any((sid, mod) not in self._svc_modules for mod in CanonicalModule.values)
                ]
                if missing_svc_ids:
                    active_svc_mods = set(
                        ServiceMonitoringModule.objects.filter(
                            service_id__in=missing_svc_ids,
                            is_active=True,
                            organization_module__organization_id=self.organization.id,
                            organization_module__is_active=True,
                        ).values_list("service_id", "module_code")
                    )
                    for sid in missing_svc_ids:
                        for mod in CanonicalModule.values:
                            self._svc_modules[(sid, mod)] = (sid, mod) in active_svc_mods

        if membership.is_owner:
            return

        missing_grant_svc_ids = [sid for sid in same_org_svc_ids if sid not in self._svc_grants]
        loaded_svc_grant_ids: list[Any] = []
        if missing_grant_svc_ids:
            for sid in missing_grant_svc_ids:
                self._svc_grants[sid] = None
            for grant in (
                ServiceAccessGrant.objects.filter(
                    organization_membership=membership,
                    service_id__in=missing_grant_svc_ids,
                    revoked_at__isnull=True,
                )
                .filter(Q(expires_at__isnull=True) | Q(expires_at__gt=self._now))
            ):
                self._svc_grants[grant.service_id] = grant
                loaded_svc_grant_ids.append(grant.pk)

        missing_grant_env_ids = [eid for eid in same_org_env_ids if eid not in self._env_grants]
        loaded_env_grant_ids: list[Any] = []
        if missing_grant_env_ids:
            for eid in missing_grant_env_ids:
                self._env_grants[eid] = None
            for grant in (
                EnvironmentAccessGrant.objects.filter(
                    organization_membership=membership,
                    environment_id__in=missing_grant_env_ids,
                    revoked_at__isnull=True,
                )
                .filter(Q(expires_at__isnull=True) | Q(expires_at__gt=self._now))
            ):
                self._env_grants[grant.environment_id] = grant
                loaded_env_grant_ids.append(grant.pk)

        pending_svc_gids = [gid for gid in loaded_svc_grant_ids if gid not in self._svc_role_ids]
        pending_env_gids = [gid for gid in loaded_env_grant_ids if gid not in self._env_role_ids]
        if pending_svc_gids or pending_env_gids:
            role_q = Q()
            if pending_svc_gids:
                role_q |= Q(
                    service_access_grant_id__in=pending_svc_gids,
                    role__scope_type=ScopeType.SERVICE,
                )
            if pending_env_gids:
                role_q |= Q(
                    environment_access_grant_id__in=pending_env_gids,
                    role__scope_type=ScopeType.ENVIRONMENT,
                )
            svc_roles_map: dict[Any, set[Any]] = {gid: set() for gid in pending_svc_gids}
            env_roles_map: dict[Any, set[Any]] = {gid: set() for gid in pending_env_gids}
            for sg_id, eg_id, role_id in (
                ResourceMembershipRole.objects.filter(
                    role__organization=self.organization,
                    role__is_active=True,
                )
                .filter(role_q)
                .values_list("service_access_grant_id", "environment_access_grant_id", "role_id")
            ):
                if sg_id in svc_roles_map:
                    svc_roles_map[sg_id].add(role_id)
                if eg_id in env_roles_map:
                    env_roles_map[eg_id].add(role_id)
            for gid, rids in svc_roles_map.items():
                self._svc_role_ids[gid] = frozenset(rids)
            for gid, rids in env_roles_map.items():
                self._env_role_ids[gid] = frozenset(rids)

    def _get_permission(self, normalized_code: str) -> Permission | None:
        if normalized_code not in self._permissions:
            self._permissions[normalized_code] = Permission.objects.filter(
                code=normalized_code
            ).first()
        return self._permissions[normalized_code]

    def _is_org_module_active(self, module_code: str) -> bool:
        if module_code not in self._org_modules:
            checker = self.module_active_checker or default_module_active_checker
            self._org_modules[module_code] = bool(checker(self.organization, module_code))
        return self._org_modules[module_code]

    def _is_service_module_active(self, service: Any, module_code: str) -> bool:
        key = (getattr(service, "pk", None), module_code)
        if key not in self._svc_modules:
            self._svc_modules[key] = bool(
                default_service_module_active_checker(service, module_code)
            )
        return self._svc_modules[key]

    def _get_svc_grant(self, membership: OrganizationMembership, service: Any) -> Any | None:
        svc_id = getattr(service, "pk", None)
        if svc_id not in self._svc_grants:
            self._svc_grants[svc_id] = get_active_service_access_grant(
                membership=membership,
                service=service,
                at=self._now,
            )
        return self._svc_grants[svc_id]

    def _get_env_grant(self, membership: OrganizationMembership, environment: Any) -> Any | None:
        env_id = getattr(environment, "pk", None)
        if env_id not in self._env_grants:
            self._env_grants[env_id] = get_active_environment_access_grant(
                membership=membership,
                environment=environment,
                at=self._now,
            )
        return self._env_grants[env_id]

    def _has_db_resource_access(
        self,
        *,
        membership: OrganizationMembership,
        permission_code: str,
        resource: Any | None,
        environment: Any | None,
    ) -> bool:
        if self.resource_access_policy is not None and not isinstance(
            self.resource_access_policy, DatabaseResourceAccessPolicy
        ):
            return self.resource_access_policy.has_resource_access(
                membership=membership,
                permission_code=permission_code,
                resource=resource,
                environment=environment,
            )

        from apps.rbac.resource_access import evaluate_inheritance_rule
        from apps.services.models import Environment, Service

        if environment is not None:
            if not isinstance(environment, Environment):
                return False
            parent_service = environment.service
            if parent_service.organization_id != membership.organization_id:
                return False
            if resource is not None and (
                not isinstance(resource, Service) or environment.service_id != resource.id
            ):
                return False
            if self._get_svc_grant(membership, parent_service) is None:
                return False
            if environment.is_restricted:
                return evaluate_inheritance_rule(
                    has_service_grant=True,
                    has_environment_grant=self._get_env_grant(membership, environment) is not None,
                    environment_restricted=True,
                )
            return evaluate_inheritance_rule(
                has_service_grant=True,
                has_environment_grant=None,
                environment_restricted=False,
            )

        if isinstance(resource, Service):
            if resource.organization_id != membership.organization_id:
                return False
            return self._get_svc_grant(membership, resource) is not None

        return False

    def _get_applicable_role_ids(
        self,
        *,
        membership: OrganizationMembership,
        resource: Any | None,
        environment: Any | None,
    ) -> frozenset[Any]:
        from apps.services.models import Environment, Service

        if environment is not None:
            if not isinstance(environment, Environment):
                return frozenset()
            if environment.service.organization_id != self.organization.id:
                return frozenset()
            if resource is not None and (
                not isinstance(resource, Service) or environment.service_id != resource.id
            ):
                return frozenset()
            svc_grant = self._get_svc_grant(membership, environment.service)
            if svc_grant is None:
                return frozenset()
            env_grant = self._get_env_grant(membership, environment)
            if environment.is_restricted:
                if env_grant is None:
                    return frozenset()
                if env_grant.pk not in self._env_role_ids:
                    self._env_role_ids[env_grant.pk] = frozenset(
                        ResourceMembershipRole.objects.filter(
                            environment_access_grant=env_grant,
                            role__organization=self.organization,
                            role__scope_type=ScopeType.ENVIRONMENT,
                            role__is_active=True,
                        ).values_list("role_id", flat=True)
                    )
                return self._env_role_ids[env_grant.pk]

            if svc_grant.pk not in self._svc_role_ids:
                self._svc_role_ids[svc_grant.pk] = frozenset(
                    ResourceMembershipRole.objects.filter(
                        service_access_grant=svc_grant,
                        role__organization=self.organization,
                        role__scope_type=ScopeType.SERVICE,
                        role__is_active=True,
                    ).values_list("role_id", flat=True)
                )
            role_ids = set(self._svc_role_ids[svc_grant.pk])
            if env_grant is not None:
                if env_grant.pk not in self._env_role_ids:
                    self._env_role_ids[env_grant.pk] = frozenset(
                        ResourceMembershipRole.objects.filter(
                            environment_access_grant=env_grant,
                            role__organization=self.organization,
                            role__scope_type=ScopeType.ENVIRONMENT,
                            role__is_active=True,
                        ).values_list("role_id", flat=True)
                    )
                role_ids.update(self._env_role_ids[env_grant.pk])
            return frozenset(role_ids)

        if isinstance(resource, Service):
            if resource.organization_id != self.organization.id:
                return frozenset()
            svc_grant = self._get_svc_grant(membership, resource)
            if svc_grant is None:
                return frozenset()
            if svc_grant.pk not in self._svc_role_ids:
                self._svc_role_ids[svc_grant.pk] = frozenset(
                    ResourceMembershipRole.objects.filter(
                        service_access_grant=svc_grant,
                        role__organization=self.organization,
                        role__scope_type=ScopeType.SERVICE,
                        role__is_active=True,
                    ).values_list("role_id", flat=True)
                )
            return self._svc_role_ids[svc_grant.pk]

        return frozenset()

    def evaluate(
        self,
        permission_code: str,
        *,
        resource: Any | None = None,
        environment: Any | None = None,
        require_operational: bool = False,
    ) -> AuthorizationDecision:
        normalized_code = (permission_code or "").strip().lower()
        cache_key = (
            normalized_code,
            type(resource).__name__ if resource is not None else None,
            getattr(resource, "pk", None),
            getattr(resource, "organization_id", None),
            type(environment).__name__ if environment is not None else None,
            getattr(environment, "pk", None),
            getattr(environment, "service_id", None),
            bool(getattr(environment, "is_restricted", False)) if environment is not None else False,
            require_operational,
        )
        cached = self._decisions.get(cache_key)
        if cached is not None:
            return cached

        account_ok, err_code, err_reason = self._get_account_state()
        if not account_ok:
            decision = AuthorizationDecision(False, err_code, err_reason)
            self._decisions[cache_key] = decision
            return decision

        membership = self.get_active_membership()
        if membership is None:
            decision = AuthorizationDecision(
                False,
                "not_active_member",
                "User is not an active member of this organization.",
            )
            self._decisions[cache_key] = decision
            return decision

        permission = self._get_permission(normalized_code)
        if permission is None or not permission.is_active:
            decision = AuthorizationDecision(
                False,
                "inactive_or_unknown_permission",
                "Permission is inactive or does not exist in catalog.",
                membership=membership,
            )
            self._decisions[cache_key] = decision
            return decision

        if not permission.is_implemented:
            decision = AuthorizationDecision(
                False,
                "permission_unimplemented",
                f"Permission '{permission.code}' is not implemented yet.",
                membership=membership,
            )
            self._decisions[cache_key] = decision
            return decision

        if permission.scope_type == ScopeType.PLATFORM:
            decision = AuthorizationDecision(
                False,
                "platform_scope_forbidden",
                "Platform permissions cannot be granted within an organization context.",
                membership=membership,
            )
            self._decisions[cache_key] = decision
            return decision

        if not self.organization.is_operational and (
            require_operational or permission.code not in NON_OPERATIONAL_READ_PERMISSION_CODES
        ):
            decision = AuthorizationDecision(
                False,
                "organization_not_operational",
                (
                    f"Organization is currently {self.organization.status} and cannot perform "
                    "operational actions."
                ),
                membership=membership,
            )
            self._decisions[cache_key] = decision
            return decision

        if permission.module_code is not None:
            if not self._is_org_module_active(permission.module_code):
                decision = AuthorizationDecision(
                    False,
                    "module_inactive",
                    f"Module '{permission.module_code}' is not active for this organization.",
                    membership=membership,
                )
                self._decisions[cache_key] = decision
                return decision
            if self.module_active_checker is None:
                target_service = _resolve_target_service(resource, environment)
                if target_service is not None and not self._is_service_module_active(
                    target_service,
                    permission.module_code,
                ):
                    decision = AuthorizationDecision(
                        False,
                        "service_module_inactive",
                        f"Module '{permission.module_code}' is not assigned and active for this service.",
                        membership=membership,
                    )
                    self._decisions[cache_key] = decision
                    return decision

        if resource is not None or environment is not None:
            owner_implicit = _has_owner_implicit_service_env_access(
                membership=membership,
                organization=self.organization,
                resource=resource,
                environment=environment,
            )
            if not owner_implicit and not self._has_db_resource_access(
                membership=membership,
                permission_code=permission.code,
                resource=resource,
                environment=environment,
            ):
                decision = AuthorizationDecision(
                    False,
                    "resource_access_denied",
                    "Membership does not have access grant for this resource.",
                    membership=membership,
                )
                self._decisions[cache_key] = decision
                return decision

        if membership.is_owner:
            decision = AuthorizationDecision(
                True,
                "owner_authorized",
                "Authorized via active organization ownership.",
                membership=membership,
            )
            self._decisions[cache_key] = decision
            return decision

        if resource is None and environment is None:
            if permission.pk not in self._org_role_perm_cache:
                self._org_role_perm_cache[permission.pk] = RolePermission.objects.filter(
                    permission=permission,
                    role__organization=self.organization,
                    role__scope_type=ScopeType.ORGANIZATION,
                    role__is_active=True,
                    role__membership_roles__organization_membership=membership,
                ).exists()
            has_role_perm = self._org_role_perm_cache[permission.pk]
        else:
            role_ids = self._get_applicable_role_ids(
                membership=membership,
                resource=resource,
                environment=environment,
            )
            allowed_scopes = (
                ROLE_SCOPE_COMPATIBLE_PERMISSION_SCOPES.get(ScopeType.ENVIRONMENT, frozenset())
                if environment is not None
                else ROLE_SCOPE_COMPATIBLE_PERMISSION_SCOPES.get(ScopeType.SERVICE, frozenset())
            )
            if not role_ids or permission.scope_type not in allowed_scopes:
                has_role_perm = False
            else:
                rp_key = (permission.pk, role_ids)
                if rp_key not in self._resource_role_perm_cache:
                    self._resource_role_perm_cache[rp_key] = RolePermission.objects.filter(
                        permission=permission,
                        role_id__in=role_ids,
                        role__organization=self.organization,
                        role__is_active=True,
                    ).exists()
                has_role_perm = self._resource_role_perm_cache[rp_key]

        if not has_role_perm:
            decision = AuthorizationDecision(
                False,
                "permission_denied",
                f"Missing required permission '{permission.code}'.",
                membership=membership,
            )
        else:
            decision = AuthorizationDecision(
                True,
                "role_authorized",
                "Authorized via assigned active role.",
                membership=membership,
            )
        self._decisions[cache_key] = decision
        return decision

    def has_permission(
        self,
        permission_code: str,
        *,
        resource: Any | None = None,
        environment: Any | None = None,
        require_operational: bool = False,
    ) -> bool:
        return self.evaluate(
            permission_code,
            resource=resource,
            environment=environment,
            require_operational=require_operational,
        ).allowed

    def require_permission(
        self,
        permission_code: str,
        *,
        resource: Any | None = None,
        environment: Any | None = None,
        require_operational: bool = False,
    ) -> OrganizationMembership:
        decision = self.evaluate(
            permission_code,
            resource=resource,
            environment=environment,
            require_operational=require_operational,
        )
        if decision.code == "not_authenticated":
            raise NotAuthenticated(detail=decision.reason)
        if decision.code == "account_ineligible":
            raise AuthenticationFailed(detail=decision.reason)
        if decision.code == "not_active_member":
            raise Http404("Organization not found.")
        if not decision.allowed:
            raise PermissionDenied(detail=decision.reason, code=decision.code)
        assert decision.membership is not None
        return decision.membership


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
        require_operational=require_operational,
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
