"""Resource access and module-activation extension contracts (Phase 4).

Design invariants:
- Role answers: "What can this membership do?"
- ResourceAccessGrant answers: "On which technical resources can this membership perform that action?"
- Service and Environment tables do NOT exist yet; do not create fake tables or
  GenericForeignKey workarounds. This module defines typed contracts and policy
  interfaces for Phase 5+ implementation.
- TeamMembership NEVER grants Service, Environment, or Incident access.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Protocol

from apps.organizations.models import Organization, OrganizationMembership


@dataclass(frozen=True, slots=True)
class ServiceAccessGrantContract:
    """Target schema contract for future Phase 5+ ServiceAccessGrant model."""

    organization_membership_id: uuid.UUID
    service_id: uuid.UUID
    granted_by_user_id: uuid.UUID
    granted_at: datetime
    expires_at: datetime | None = None
    revoked_at: datetime | None = None
    revoked_by_user_id: uuid.UUID | None = None


@dataclass(frozen=True, slots=True)
class EnvironmentAccessGrantContract:
    """Target schema contract for future Phase 5+ EnvironmentAccessGrant model."""

    organization_membership_id: uuid.UUID
    environment_id: uuid.UUID
    granted_by_user_id: uuid.UUID
    granted_at: datetime
    is_restricted: bool = False
    expires_at: datetime | None = None
    revoked_at: datetime | None = None
    revoked_by_user_id: uuid.UUID | None = None


class ResourceAccessPolicy(Protocol):
    """Policy extension point for evaluating Service/Environment access inheritance.

    Inheritance rules:
    1. Service access may be inherited by its environments by default.
    2. An explicit environment restriction may narrow access.
    3. An environment grant must NEVER widen access beyond the parent Service policy.
    4. TeamMembership alone never grants access to any Service or Environment.
    """

    def has_resource_access(
        self,
        *,
        membership: OrganizationMembership,
        permission_code: str,
        resource: Any | None = None,
        environment: Any | None = None,
    ) -> bool:
        """Return True if the membership has valid access to resource/environment."""
        ...


class DefaultResourceAccessPolicy:
    """Fail-closed policy for unrecognized resources or non-DB tests."""

    def has_resource_access(
        self,
        *,
        membership: OrganizationMembership,
        permission_code: str,
        resource: Any | None = None,
        environment: Any | None = None,
    ) -> bool:
        if resource is None and environment is None:
            return True
        return False


def get_active_service_access_grant(
    *,
    membership: OrganizationMembership,
    service: Any,
    at: datetime | None = None,
) -> Any | None:
    """Return active, unexpired ServiceAccessGrant for membership and service, or None."""
    from django.db.models import Q
    from django.utils import timezone

    from apps.rbac.models import ServiceAccessGrant

    if membership.status != OrganizationMembership.Status.ACTIVE:
        return None
    if getattr(service, "organization_id", None) != membership.organization_id:
        return None

    now = at or timezone.now()
    return (
        ServiceAccessGrant.objects.filter(
            organization_membership=membership,
            service=service,
            revoked_at__isnull=True,
        )
        .filter(Q(expires_at__isnull=True) | Q(expires_at__gt=now))
        .first()
    )


def get_active_environment_access_grant(
    *,
    membership: OrganizationMembership,
    environment: Any,
    at: datetime | None = None,
) -> Any | None:
    """Return active, unexpired EnvironmentAccessGrant for membership and environment, or None."""
    from django.db.models import Q
    from django.utils import timezone

    from apps.rbac.models import EnvironmentAccessGrant

    if membership.status != OrganizationMembership.Status.ACTIVE:
        return None
    if getattr(getattr(environment, "service", None), "organization_id", None) != membership.organization_id:
        return None

    now = at or timezone.now()
    return (
        EnvironmentAccessGrant.objects.filter(
            organization_membership=membership,
            environment=environment,
            revoked_at__isnull=True,
        )
        .filter(Q(expires_at__isnull=True) | Q(expires_at__gt=now))
        .first()
    )


class DatabaseResourceAccessPolicy:
    """Phase 5.2 database-backed resource access policy enforcing Service & Environment grants."""

    def has_resource_access(
        self,
        *,
        membership: OrganizationMembership,
        permission_code: str,
        resource: Any | None = None,
        environment: Any | None = None,
    ) -> bool:
        if resource is None and environment is None:
            return True
        if membership.status != OrganizationMembership.Status.ACTIVE:
            return False

        from django.utils import timezone

        from apps.services.models import Environment, Service

        now = timezone.now()

        if environment is not None:
            if not isinstance(environment, Environment):
                return False
            parent_service = environment.service
            if parent_service.organization_id != membership.organization_id:
                return False
            if resource is not None:
                if not isinstance(resource, Service) or environment.service_id != resource.id:
                    return False

            svc_grant = get_active_service_access_grant(
                membership=membership,
                service=parent_service,
                at=now,
            )
            if svc_grant is None:
                return False

            if environment.is_restricted:
                env_grant = get_active_environment_access_grant(
                    membership=membership,
                    environment=environment,
                    at=now,
                )
                return evaluate_inheritance_rule(
                    has_service_grant=True,
                    has_environment_grant=env_grant is not None,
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
            return (
                get_active_service_access_grant(
                    membership=membership,
                    service=resource,
                    at=now,
                )
                is not None
            )

        return False


def evaluate_inheritance_rule(
    *,
    has_service_grant: bool,
    has_environment_grant: bool | None,
    environment_restricted: bool,
) -> bool:
    """Canonical Service -> Environment access inheritance decision helper.

    - If parent service access is False, environment access is ALWAYS False
      (environment grants can never widen access beyond the parent service).
    - If parent service access is True and environment is unrestricted, access is inherited.
    - If environment is restricted, explicit non-revoked environment grant is required.
    """
    if not has_service_grant:
        return False
    if environment_restricted:
        return bool(has_environment_grant)
    return True


ModuleActiveChecker = Callable[[Organization, str], bool]


def default_module_active_checker(organization: Organization, module_code: str) -> bool:
    """Check whether canonical module_code is active for organization in PostgreSQL/DB.

    Fails closed (returns False) for unknown/non-canonical codes or when no active
    OrganizationModule record exists.
    """
    from apps.rbac.catalog import CanonicalModule

    normalized_code = (module_code or "").strip().lower()
    if not normalized_code or normalized_code not in CanonicalModule.values:
        return False

    from apps.monitoring.models import OrganizationModule

    return OrganizationModule.objects.filter(
        organization=organization,
        module_code=normalized_code,
        is_active=True,
    ).exists()


def default_service_module_active_checker(service: Any, module_code: str) -> bool:
    """Check whether canonical module_code is active for both organization and service."""
    from apps.rbac.catalog import CanonicalModule
    from apps.services.models import Service

    if not isinstance(service, Service) or service.is_archived:
        return False

    normalized_code = (module_code or "").strip().lower()
    if not normalized_code or normalized_code not in CanonicalModule.values:
        return False

    from apps.monitoring.models import ServiceMonitoringModule

    return ServiceMonitoringModule.objects.filter(
        service=service,
        module_code=normalized_code,
        is_active=True,
        organization_module__organization_id=service.organization_id,
        organization_module__module_code=normalized_code,
        organization_module__is_active=True,
    ).exists()

