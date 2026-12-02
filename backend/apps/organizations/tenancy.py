"""Reusable tenant-isolation queryset and access-resolution utilities.

Security invariants:
- Never trust client-supplied organization_id as proof of tenant access.
- Always derive organization scope from validated URL context + authenticated active membership.
- Return 404 when a tenant does not exist OR when the user lacks active membership
  to prevent cross-tenant existence enumeration / IDOR.
"""

from __future__ import annotations

from typing import Any, TypeVar

from django.db.models import Model, QuerySet
from django.http import Http404
from rest_framework.exceptions import PermissionDenied, ValidationError

from apps.accounts.models import User
from apps.organizations.models import (
    Organization,
    OrganizationMembership,
    normalize_organization_slug,
)

ModelT = TypeVar("ModelT", bound=Model)


def scope_queryset_to_organization(
    queryset: QuerySet[ModelT],
    organization: Organization,
) -> QuerySet[ModelT]:
    """Constrain any tenant-owned model queryset strictly to organization."""
    return queryset.filter(organization=organization)


def ensure_same_organization(*, organization: Organization, **entities: Any) -> None:
    """Verify every provided model instance belongs to the resolved organization."""
    for field_name, entity in entities.items():
        if entity is None:
            continue
        entity_org_id = getattr(entity, "organization_id", None)
        if entity_org_id != organization.id:
            raise ValidationError(
                {field_name: f"{field_name} does not belong to this organization."},
                code="cross_tenant_reference",
            )


def resolve_organization_for_user(
    *,
    user: User,
    slug: str,
    require_owner: bool = False,
    require_operational: bool = False,
) -> tuple[Organization, OrganizationMembership]:
    """Resolve an organization and verify the caller holds an active membership.

    Raises Http404 if the organization does not exist OR the caller is not an active
    member (preventing tenant slug enumeration and IDOR).
    Raises PermissionDenied (403) if an active member lacks required ownership
    or if the organization is suspended/closed for operational mutations.
    """
    normalized_slug = normalize_organization_slug(slug)
    organization = Organization.objects.filter(slug=normalized_slug).first()
    if organization is None:
        raise Http404("Organization not found.")

    membership = OrganizationMembership.objects.filter(
        organization=organization,
        user=user,
        status=OrganizationMembership.Status.ACTIVE,
    ).first()
    if membership is None:
        raise Http404("Organization not found.")

    if require_owner and not membership.is_owner:
        raise PermissionDenied(
            detail="Organization ownership is required for this action.",
            code="organization_owner_required",
        )

    if require_operational and not organization.is_operational:
        raise PermissionDenied(
            detail=(
                f"Organization is currently {organization.status} and cannot perform "
                "operational actions."
            ),
            code="organization_not_operational",
        )

    return organization, membership
