"""Domain services for LogBridge organization lifecycle, invitations, and tenant structure."""

from __future__ import annotations

import logging
import uuid
from datetime import timedelta
from typing import Any

from django.conf import settings
from django.core.exceptions import ValidationError as DjangoValidationError
from django.core.mail import send_mail
from django.db import IntegrityError, transaction
from django.http import Http404
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied, ValidationError

from apps.accounts.managers import UserManager
from apps.accounts.models import User
from apps.accounts.tokens import generate_raw_security_token, hash_security_token
from apps.organizations.models import (
    Department,
    Organization,
    OrganizationInvitation,
    OrganizationMembership,
    Team,
    TeamMembership,
    normalize_organization_slug,
)
from apps.organizations.tenancy import ensure_same_organization
from apps.rbac.services import ensure_default_organization_roles

logger = logging.getLogger(__name__)


def _raise_drf_validation_error(exc: DjangoValidationError) -> None:
    detail = exc.message_dict if hasattr(exc, "message_dict") else exc.messages
    raise ValidationError(detail) from exc


def create_organization(
    *,
    user: User,
    name: str,
    slug: str | None = None,
    legal_name: str = "",
    industry: str = "",
    website: str = "",
    primary_contact_email: str = "",
    country_code: str = "",
    timezone_name: str = "UTC",
) -> tuple[Organization, OrganizationMembership]:
    """Atomically create an organization and make its creator the initial active owner."""
    resolved_slug = normalize_organization_slug(slug or name)
    if Organization.objects.filter(slug=resolved_slug).exists():
        raise ValidationError({"slug": ["An organization with this slug already exists."]})

    now = timezone.now()
    try:
        with transaction.atomic():
            org = Organization(
                name=name,
                slug=resolved_slug,
                legal_name=legal_name,
                status=Organization.Status.ONBOARDING,
                industry=industry,
                website=website,
                primary_contact_email=primary_contact_email,
                country_code=country_code,
                timezone_name=timezone_name or "UTC",
                created_by=user,
            )
            try:
                org.save()
            except DjangoValidationError as exc:
                _raise_drf_validation_error(exc)

            membership = OrganizationMembership.objects.create(
                organization=org,
                user=user,
                status=OrganizationMembership.Status.ACTIVE,
                is_owner=True,
                joined_at=now,
            )
            ensure_default_organization_roles(org)
    except IntegrityError as exc:
        raise ValidationError({"slug": ["An organization with this slug already exists."]}) from exc

    logger.info("Created organization org_id=%s created_by=%s", org.id, user.id)
    return org, membership


def update_organization_profile(
    *,
    organization: Organization,
    data: dict[str, Any],
) -> Organization:
    """Update permitted organization profile fields on an operational organization."""
    allowed_fields = {
        "name",
        "legal_name",
        "industry",
        "website",
        "primary_contact_email",
        "country_code",
        "timezone_name",
        "status",
    }
    if "status" in data:
        target_status = data["status"]
        valid_owner_targets = {
            Organization.Status.ONBOARDING,
            Organization.Status.ACTIVE,
            Organization.Status.SUSPENDED,
            Organization.Status.CLOSED,
        }
        if target_status not in valid_owner_targets:
            raise ValidationError({"status": ["Invalid organization status."]})

    for field, value in data.items():
        if field in allowed_fields:
            setattr(organization, field, value)

    try:
        organization.save()
    except DjangoValidationError as exc:
        _raise_drf_validation_error(exc)

    logger.info("Updated organization org_id=%s", organization.id)
    return organization


def create_organization_invitation(
    *,
    organization: Organization,
    invited_by_membership: OrganizationMembership,
    invited_email: str,
) -> OrganizationInvitation:
    """Create a single-use hashed invitation and dispatch email without exposing token."""
    ensure_same_organization(organization=organization, invited_by=invited_by_membership)
    normalized_email = UserManager.normalize_email_address(invited_email)
    if not normalized_email:
        raise ValidationError({"invited_email": ["A valid email address is required."]})

    if OrganizationMembership.objects.filter(
        organization=organization,
        user__email=normalized_email,
        status=OrganizationMembership.Status.ACTIVE,
    ).exists():
        raise ValidationError(
            {"invited_email": ["This user is already an active member of the organization."]}
        )

    now = timezone.now()
    ttl = settings.ORGANIZATION_INVITATION_TTL_SECONDS
    raw_token = generate_raw_security_token()
    token_hash = hash_security_token(raw_token)

    try:
        with transaction.atomic():
            OrganizationInvitation.objects.filter(
                organization=organization,
                invited_email=normalized_email,
                status=OrganizationInvitation.Status.PENDING,
                expires_at__lte=now,
            ).update(status=OrganizationInvitation.Status.EXPIRED, updated_at=now)

            if OrganizationInvitation.objects.filter(
                organization=organization,
                invited_email=normalized_email,
                status=OrganizationInvitation.Status.PENDING,
            ).exists():
                raise ValidationError(
                    {"invited_email": ["A pending invitation already exists for this email."]}
                )

            invitation = OrganizationInvitation.objects.create(
                organization=organization,
                invited_email=normalized_email,
                invited_by=invited_by_membership,
                token_hash=token_hash,
                status=OrganizationInvitation.Status.PENDING,
                expires_at=now + timedelta(seconds=ttl),
            )
    except IntegrityError as exc:
        raise ValidationError(
            {"invited_email": ["A pending invitation already exists for this email."]}
        ) from exc

    accept_url = f"{settings.FRONTEND_APP_URL}/invitations/accept?token={raw_token}"
    send_mail(
        subject=f"Invitation to join {organization.name} on LogBridge",
        message=(
            f"You have been invited to join {organization.name} on LogBridge.\n\n"
            "Accept your invitation using the link below:\n"
            f"{accept_url}\n\n"
            "If you were not expecting this invitation, you can ignore this email."
        ),
        from_email=settings.DEFAULT_FROM_EMAIL,
        recipient_list=[normalized_email],
        fail_silently=False,
    )
    logger.info(
        "Created organization invitation invitation_id=%s org_id=%s",
        invitation.id,
        organization.id,
    )
    return invitation


def accept_organization_invitation(
    *,
    user: User,
    raw_token: str,
) -> tuple[OrganizationInvitation, OrganizationMembership]:
    """Atomically accept a single-use invitation for a verified, email-matched user."""
    token_hash = hash_security_token(raw_token.strip())
    now = timezone.now()

    with transaction.atomic():
        invitation = (
            OrganizationInvitation.objects.select_for_update()
            .select_related("organization")
            .filter(token_hash=token_hash)
            .first()
        )
        if invitation is None or not invitation.is_acceptable:
            raise ValidationError(
                {"token": ["Invitation token is invalid or has expired."]},
                code="invalid_or_expired_token",
            )

        organization = invitation.organization
        if not organization.is_operational:
            raise PermissionDenied(
                detail="This organization is not currently accepting invitations.",
                code="organization_not_operational",
            )

        if UserManager.normalize_email_address(user.email) != invitation.invited_email:
            raise PermissionDenied(
                detail="This invitation was issued to a different email address.",
                code="invitation_email_mismatch",
            )

        existing = (
            OrganizationMembership.objects.select_for_update()
            .filter(organization=organization, user=user)
            .first()
        )
        if existing is not None:
            if existing.status == OrganizationMembership.Status.ACTIVE:
                raise ValidationError(
                    {"token": ["You are already an active member of this organization."]}
                )
            if existing.status == OrganizationMembership.Status.SUSPENDED:
                raise PermissionDenied(
                    detail="Suspended memberships cannot accept invitations.",
                    code="membership_suspended",
                )
            existing.status = OrganizationMembership.Status.ACTIVE
            existing.joined_at = now
            existing.is_owner = False
            existing.save(update_fields=["status", "joined_at", "is_owner", "updated_at"])
            membership = existing
        else:
            membership = OrganizationMembership.objects.create(
                organization=organization,
                user=user,
                status=OrganizationMembership.Status.ACTIVE,
                is_owner=False,
                joined_at=now,
            )

        invitation.status = OrganizationInvitation.Status.ACCEPTED
        invitation.accepted_at = now
        invitation.accepted_by = user
        invitation.save(
            update_fields=["status", "accepted_at", "accepted_by", "updated_at"]
        )

    logger.info(
        "Accepted invitation invitation_id=%s org_id=%s user_id=%s",
        invitation.id,
        organization.id,
        user.id,
    )
    return invitation, membership


def revoke_organization_invitation(
    *,
    organization: Organization,
    invitation_id: uuid.UUID,
) -> OrganizationInvitation:
    """Revoke a pending invitation scoped strictly to organization."""
    now = timezone.now()
    with transaction.atomic():
        invitation = (
            OrganizationInvitation.objects.select_for_update()
            .filter(organization=organization, pk=invitation_id)
            .first()
        )
        if invitation is None:
            raise Http404("Invitation not found.")
        if invitation.status != OrganizationInvitation.Status.PENDING:
            raise ValidationError(
                {"status": ["Only pending invitations can be revoked."]}
            )
        invitation.status = OrganizationInvitation.Status.REVOKED
        invitation.revoked_at = now
        invitation.save(update_fields=["status", "revoked_at", "updated_at"])

    logger.info(
        "Revoked invitation invitation_id=%s org_id=%s",
        invitation.id,
        organization.id,
    )
    return invitation


def create_department(
    *,
    organization: Organization,
    name: str,
    slug: str | None = None,
    description: str = "",
) -> Department:
    """Create a Department scoped strictly to organization."""
    resolved_slug = normalize_organization_slug(slug or name)
    dept = Department(
        organization=organization,
        name=name,
        slug=resolved_slug,
        description=description,
    )
    try:
        with transaction.atomic():
            dept.save()
    except DjangoValidationError as exc:
        _raise_drf_validation_error(exc)
    except IntegrityError as exc:
        raise ValidationError(
            {"name": ["A department with this name or slug already exists in this organization."]}
        ) from exc
    return dept


def create_team(
    *,
    organization: Organization,
    name: str,
    slug: str | None = None,
    department_id: uuid.UUID | None = None,
    description: str = "",
) -> Team:
    """Create a Team scoped to organization, verifying optional department belongs to same org."""
    department: Department | None = None
    if department_id is not None:
        department = Department.objects.filter(
            organization=organization,
            pk=department_id,
        ).first()
        if department is None:
            raise ValidationError(
                {"department_id": ["Department does not exist in this organization."]},
                code="cross_tenant_reference",
            )

    resolved_slug = normalize_organization_slug(slug or name)
    team = Team(
        organization=organization,
        department=department,
        name=name,
        slug=resolved_slug,
        description=description,
    )
    try:
        with transaction.atomic():
            team.save()
    except DjangoValidationError as exc:
        _raise_drf_validation_error(exc)
    except IntegrityError as exc:
        raise ValidationError(
            {"name": ["A team with this name or slug already exists in this organization."]}
        ) from exc
    return team


def add_team_member(
    *,
    organization: Organization,
    team_id: uuid.UUID,
    membership_id: uuid.UUID,
) -> TeamMembership:
    """Link an active OrganizationMembership to a Team within the same Organization."""
    team = Team.objects.filter(organization=organization, pk=team_id).first()
    if team is None:
        raise Http404("Team not found.")

    org_membership = OrganizationMembership.objects.filter(
        organization=organization,
        pk=membership_id,
    ).first()
    if org_membership is None:
        raise ValidationError(
            {"membership_id": ["Organization membership does not exist in this organization."]},
            code="cross_tenant_reference",
        )
    if org_membership.status != OrganizationMembership.Status.ACTIVE:
        raise ValidationError(
            {"membership_id": ["Only active organization members can be added to a team."]}
        )

    ensure_same_organization(
        organization=organization,
        team=team,
        organization_membership=org_membership,
    )

    team_membership = TeamMembership(
        organization=organization,
        team=team,
        organization_membership=org_membership,
    )
    try:
        with transaction.atomic():
            team_membership.save()
    except DjangoValidationError as exc:
        _raise_drf_validation_error(exc)
    except IntegrityError as exc:
        raise ValidationError(
            {"membership_id": ["This member is already assigned to the team."]}
        ) from exc
    return team_membership
