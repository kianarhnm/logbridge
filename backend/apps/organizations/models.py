"""Organization, membership, invitation, and structural hierarchy models.

Design invariants:
- No global Organization Role or Expert Role lives on accounts.User.
- A User may hold memberships across multiple Organizations.
- Ownership (is_owner) is kept distinct from ordinary membership so Phase 4 RBAC
  can cleanly layer Org Admin and resource roles without schema churn.
- Department, Team, and TeamMembership model organizational structure only;
  Services, Environments, and technical infrastructure stay strictly separate.
- Historical records are preserved on suspension and closure (PROTECT FKs).
"""

from __future__ import annotations

import re
from typing import Any

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q
from django.utils import timezone
from django.utils.text import slugify

from apps.accounts.managers import UserManager
from apps.core.models import UUIDTimestampedModel

RESERVED_ORGANIZATION_SLUGS = frozenset(
    {
        "admin",
        "api",
        "auth",
        "create",
        "invitations",
        "me",
        "new",
        "organizations",
        "system",
    }
)
_SLUG_PATTERN = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")


def normalize_organization_slug(raw_slug: str) -> str:
    """Normalize an organization slug to lowercase hyphenated form."""
    return slugify((raw_slug or "").strip().lower())


class Organization(UUIDTimestampedModel):
    """B2B Tenant entity representing an operational organization."""

    class Status(models.TextChoices):
        ONBOARDING = "onboarding", "Onboarding"
        ACTIVE = "active", "Active"
        SUSPENDED = "suspended", "Suspended"
        CLOSED = "closed", "Closed"

    name = models.CharField(max_length=160)
    slug = models.SlugField(max_length=100, unique=True, db_index=True)
    legal_name = models.CharField(max_length=255, blank=True, default="")
    status = models.CharField(
        max_length=24,
        choices=Status.choices,
        default=Status.ONBOARDING,
        db_index=True,
    )
    industry = models.CharField(max_length=120, blank=True, default="")
    website = models.URLField(max_length=255, blank=True, default="")
    primary_contact_email = models.EmailField(max_length=255, blank=True, default="")
    country_code = models.CharField(max_length=2, blank=True, default="")
    timezone_name = models.CharField(max_length=64, blank=True, default="UTC")
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="created_organizations",
    )

    class Meta:
        db_table = "organizations_organization"
        ordering = ["name", "-created_at"]
        verbose_name = "Organization"
        verbose_name_plural = "Organizations"

    @property
    def is_operational(self) -> bool:
        """Return True when organization allows normal operational actions."""
        return self.status in {self.Status.ONBOARDING, self.Status.ACTIVE}

    def clean(self) -> None:
        super().clean()
        self.name = (self.name or "").strip()
        if not self.name:
            raise ValidationError({"name": "Organization name cannot be blank."})

        self.slug = normalize_organization_slug(self.slug)
        if len(self.slug) < 2 or not _SLUG_PATTERN.match(self.slug):
            raise ValidationError(
                {"slug": "Slug must contain at least 2 lowercase alphanumeric characters."}
            )
        if self.slug in RESERVED_ORGANIZATION_SLUGS:
            raise ValidationError({"slug": f"'{self.slug}' is a reserved slug."})

        self.legal_name = (self.legal_name or "").strip()
        self.industry = (self.industry or "").strip()
        self.website = (self.website or "").strip()
        if self.primary_contact_email:
            self.primary_contact_email = UserManager.normalize_email_address(
                self.primary_contact_email
            )
        self.country_code = (self.country_code or "").strip().upper()
        if self.country_code and (len(self.country_code) != 2 or not self.country_code.isalpha()):
            raise ValidationError({"country_code": "Country code must be a 2-letter ISO code."})
        self.timezone_name = (self.timezone_name or "UTC").strip() or "UTC"

    def save(self, *args: Any, **kwargs: Any) -> None:
        self.clean()
        super().save(*args, **kwargs)

    def __str__(self) -> str:
        return f"{self.name} ({self.slug})"


class OrganizationMembership(UUIDTimestampedModel):
    """Per-organization membership linking a central User to an Organization."""

    class Status(models.TextChoices):
        INVITED = "invited", "Invited"
        ACTIVE = "active", "Active"
        SUSPENDED = "suspended", "Suspended"
        REMOVED = "removed", "Removed"

    organization = models.ForeignKey(
        Organization,
        on_delete=models.PROTECT,
        related_name="memberships",
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="organization_memberships",
    )
    status = models.CharField(
        max_length=24,
        choices=Status.choices,
        default=Status.ACTIVE,
        db_index=True,
    )
    is_owner = models.BooleanField(
        default=False,
        db_index=True,
        help_text="Distinct organization ownership flag extensible by Phase 4 RBAC.",
    )
    joined_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "organizations_membership"
        ordering = ["-is_owner", "created_at"]
        verbose_name = "Organization Membership"
        verbose_name_plural = "Organization Memberships"
        constraints = [
            models.UniqueConstraint(
                fields=["organization", "user"],
                name="uniq_org_membership_org_user",
            ),
            models.UniqueConstraint(
                fields=["organization"],
                condition=Q(is_owner=True, status="active"),
                name="uniq_active_owner_per_organization",
            ),
            models.CheckConstraint(
                condition=Q(status="active", joined_at__isnull=False) | ~Q(status="active"),
                name="org_membership_active_requires_joined_at",
            ),
            models.CheckConstraint(
                condition=Q(is_owner=False) | Q(status="active"),
                name="org_membership_owner_requires_active",
            ),
        ]

    @property
    def is_active_member(self) -> bool:
        """Return True strictly for active memberships."""
        return self.status == self.Status.ACTIVE

    def clean(self) -> None:
        super().clean()
        if self.status == self.Status.ACTIVE and self.joined_at is None:
            raise ValidationError(
                {"joined_at": "Active memberships must have joined_at set."}
            )
        if self.is_owner and self.status != self.Status.ACTIVE:
            raise ValidationError(
                {"is_owner": "Only active memberships can hold organization ownership."}
            )
        if self.status == self.Status.INVITED and self.joined_at is not None:
            raise ValidationError(
                {"joined_at": "Invited memberships cannot have joined_at set."}
            )

    def save(self, *args: Any, **kwargs: Any) -> None:
        self.clean()
        super().save(*args, **kwargs)

    def delete(self, *args: Any, **kwargs: Any) -> tuple[int, dict[str, int]]:
        if self.is_owner:
            raise ValidationError(
                "Cannot delete an organization owner membership; transfer ownership first."
            )
        return super().delete(*args, **kwargs)

    def __str__(self) -> str:
        return f"{self.user_id}@{self.organization.slug} [{self.status}]"


class OrganizationInvitation(UUIDTimestampedModel):
    """Single-use expiring invitation storing only a SHA-256 hash of the token."""

    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        ACCEPTED = "accepted", "Accepted"
        REVOKED = "revoked", "Revoked"
        EXPIRED = "expired", "Expired"

    organization = models.ForeignKey(
        Organization,
        on_delete=models.PROTECT,
        related_name="invitations",
    )
    invited_email = models.EmailField(max_length=255, db_index=True)
    invited_by = models.ForeignKey(
        OrganizationMembership,
        on_delete=models.PROTECT,
        related_name="sent_invitations",
    )
    token_hash = models.CharField(max_length=64, unique=True, db_index=True)
    status = models.CharField(
        max_length=24,
        choices=Status.choices,
        default=Status.PENDING,
        db_index=True,
    )
    expires_at = models.DateTimeField(db_index=True)
    accepted_at = models.DateTimeField(null=True, blank=True)
    accepted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="accepted_invitations",
    )
    revoked_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "organizations_invitation"
        ordering = ["-created_at"]
        verbose_name = "Organization Invitation"
        verbose_name_plural = "Organization Invitations"
        constraints = [
            models.UniqueConstraint(
                fields=["organization", "invited_email"],
                condition=Q(status="pending"),
                name="uniq_pending_org_invitation_email",
            ),
        ]

    @property
    def is_acceptable(self) -> bool:
        """Return True when invitation is pending and not past expiration."""
        return self.status == self.Status.PENDING and self.expires_at > timezone.now()

    def clean(self) -> None:
        super().clean()
        self.invited_email = UserManager.normalize_email_address(self.invited_email)
        if not self.invited_email:
            raise ValidationError({"invited_email": "Invited email is required."})
        if self.invited_by_id and self.invited_by.organization_id != self.organization_id:
            raise ValidationError(
                {"invited_by": "Inviting membership must belong to the same organization."}
            )

    def save(self, *args: Any, **kwargs: Any) -> None:
        self.clean()
        super().save(*args, **kwargs)

    def __str__(self) -> str:
        return f"Invite({self.invited_email} -> {self.organization.slug}, {self.status})"


class Department(UUIDTimestampedModel):
    """Optional organizational department scoped strictly to one Organization."""

    organization = models.ForeignKey(
        Organization,
        on_delete=models.PROTECT,
        related_name="departments",
    )
    name = models.CharField(max_length=120)
    slug = models.SlugField(max_length=120)
    description = models.TextField(blank=True, default="")

    class Meta:
        db_table = "organizations_department"
        ordering = ["name"]
        verbose_name = "Department"
        verbose_name_plural = "Departments"
        constraints = [
            models.UniqueConstraint(
                fields=["organization", "name"],
                name="uniq_department_org_name",
            ),
            models.UniqueConstraint(
                fields=["organization", "slug"],
                name="uniq_department_org_slug",
            ),
        ]

    def clean(self) -> None:
        super().clean()
        self.name = (self.name or "").strip()
        if not self.name:
            raise ValidationError({"name": "Department name cannot be blank."})
        self.slug = normalize_organization_slug(self.slug or self.name)
        if not self.slug:
            raise ValidationError({"slug": "Department slug cannot be blank."})

    def save(self, *args: Any, **kwargs: Any) -> None:
        self.clean()
        super().save(*args, **kwargs)

    def __str__(self) -> str:
        return f"{self.organization.slug}:{self.name}"


class Team(UUIDTimestampedModel):
    """Operational team scoped strictly to one Organization, optionally under a Department."""

    organization = models.ForeignKey(
        Organization,
        on_delete=models.PROTECT,
        related_name="teams",
    )
    department = models.ForeignKey(
        Department,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="teams",
    )
    name = models.CharField(max_length=120)
    slug = models.SlugField(max_length=120)
    description = models.TextField(blank=True, default="")

    class Meta:
        db_table = "organizations_team"
        ordering = ["name"]
        verbose_name = "Team"
        verbose_name_plural = "Teams"
        constraints = [
            models.UniqueConstraint(
                fields=["organization", "name"],
                name="uniq_team_org_name",
            ),
            models.UniqueConstraint(
                fields=["organization", "slug"],
                name="uniq_team_org_slug",
            ),
        ]

    def clean(self) -> None:
        super().clean()
        self.name = (self.name or "").strip()
        if not self.name:
            raise ValidationError({"name": "Team name cannot be blank."})
        self.slug = normalize_organization_slug(self.slug or self.name)
        if not self.slug:
            raise ValidationError({"slug": "Team slug cannot be blank."})
        if self.department_id and self.department.organization_id != self.organization_id:
            raise ValidationError(
                {"department": "Department must belong to the same organization as the team."}
            )

    def save(self, *args: Any, **kwargs: Any) -> None:
        self.clean()
        super().save(*args, **kwargs)

    def __str__(self) -> str:
        return f"{self.organization.slug}:{self.name}"


class TeamMembership(UUIDTimestampedModel):
    """Links an OrganizationMembership to a Team within the exact same Organization."""

    organization = models.ForeignKey(
        Organization,
        on_delete=models.PROTECT,
        related_name="team_memberships",
    )
    team = models.ForeignKey(
        Team,
        on_delete=models.PROTECT,
        related_name="memberships",
    )
    organization_membership = models.ForeignKey(
        OrganizationMembership,
        on_delete=models.PROTECT,
        related_name="team_memberships",
    )

    class Meta:
        db_table = "organizations_team_membership"
        ordering = ["created_at"]
        verbose_name = "Team Membership"
        verbose_name_plural = "Team Memberships"
        constraints = [
            models.UniqueConstraint(
                fields=["team", "organization_membership"],
                name="uniq_team_membership_team_org_member",
            ),
        ]

    def clean(self) -> None:
        super().clean()
        if self.team_id and self.organization_id and self.team.organization_id != self.organization_id:
            raise ValidationError(
                {"team": "Team must belong to the same organization."}
            )
        if (
            self.organization_membership_id
            and self.organization_id
            and self.organization_membership.organization_id != self.organization_id
        ):
            raise ValidationError(
                {
                    "organization_membership": (
                        "Organization membership must belong to the same organization."
                    )
                }
            )
        if (
            self.organization_membership_id
            and self.organization_membership.status != OrganizationMembership.Status.ACTIVE
        ):
            raise ValidationError(
                {
                    "organization_membership": (
                        "Only active organization members may be assigned to a team."
                    )
                }
            )

    def save(self, *args: Any, **kwargs: Any) -> None:
        self.clean()
        super().save(*args, **kwargs)

    def __str__(self) -> str:
        return f"{self.organization_membership_id} -> {self.team_id}"
