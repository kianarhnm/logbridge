"""Domain models for Secure Expert Collaboration & Controlled Knowledge Base.

Design invariants:
- Reuses existing accounts.User, organizations.Organization, organizations.OrganizationMembership,
  and incidents.Incident (no separate ExpertUser or parallel permission engine).
- CollaborationRequest & CollaborationAccessGrant strictly enforce time-bounded,
  revocable, incident-scoped external access without granting org-wide or raw telemetry access.
- EvidenceShare stores an explicit, immutable, versioned sanitized snapshot approved by
  an authorized organization member; arriving telemetry never silently expands an approved share.
- CollaborationMessage is strictly append-only.
- KnowledgeArticle enforces strict sanitization & permission gating before PUBLIC publication.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import F, Q
from django.utils import timezone
from django.utils.text import slugify

from apps.collaboration.sanitization import (
    compute_payload_digest,
    find_unsafe_patterns,
    validate_public_knowledge_fields,
    validate_sanitized_payload_safe,
)
from apps.core.models import UUIDTimestampedModel
from apps.rbac.catalog import CanonicalModule


def _normalize_skill_slug(raw: str) -> str:
    return slugify((raw or "").strip().replace("_", "-"))[:64]


def _normalize_token_list(
    raw_values: Any,
    *,
    field_name: str,
    max_items: int = 25,
    slug_normalize: bool = True,
    allowed_values: set[str] | None = None,
) -> list[str]:
    if raw_values in (None, ""):
        return []
    if not isinstance(raw_values, list):
        raise ValidationError({field_name: f"{field_name} must be a list of strings."})
    normalized: list[str] = []
    seen: set[str] = set()
    for item in raw_values:
        if not isinstance(item, str):
            raise ValidationError({field_name: f"{field_name} entries must be strings."})
        val = item.strip()
        if not val:
            continue
        if slug_normalize:
            val = _normalize_skill_slug(val)
        else:
            val = val.lower()[:64]
        if not val:
            continue
        if allowed_values is not None and val not in allowed_values:
            raise ValidationError({field_name: f"Unsupported value '{val}' in {field_name}."})
        hits = [
            h
            for h in find_unsafe_patterns(val)
            if h in {"private_key_block", "connection_uri", "bearer_token", "known_api_token", "secret_assignment"}
        ]
        if hits:
            raise ValidationError({field_name: f"Sensitive credential/secret pattern detected ({', '.join(hits)})."})
        if val not in seen:
            seen.add(val)
            normalized.append(val)
        if len(normalized) > max_items:
            raise ValidationError({field_name: f"{field_name} cannot exceed {max_items} entries."})
    return normalized



class Skill(UUIDTimestampedModel):
    """Minimal normalized technical skill tag for expert discovery and request matching."""

    name = models.CharField(max_length=80)
    slug = models.SlugField(max_length=64, unique=True)
    description = models.CharField(max_length=240, blank=True, default="")

    class Meta:
        db_table = "collaboration_skill"
        ordering = ["name"]
        verbose_name = "Skill"
        verbose_name_plural = "Skills"

    def clean(self) -> None:
        super().clean()
        self.name = (self.name or "").strip()
        if not self.name:
            raise ValidationError({"name": "Skill name cannot be blank."})
        normalized = _normalize_skill_slug(self.slug or self.name)
        if not normalized:
            raise ValidationError({"slug": "Skill slug must contain alphanumeric characters."})
        self.slug = normalized
        self.description = (self.description or "").strip()

    def save(self, *args: Any, **kwargs: Any) -> None:
        self.clean()
        super().save(*args, **kwargs)

    def __str__(self) -> str:
        return f"{self.name} ({self.slug})"


class ExpertProfile(UUIDTimestampedModel):
    """Minimal external technical expert profile attached 1:1 to accounts.User.

    Conferring an ExpertProfile grants ZERO organization, service, environment, or
    incident permissions. Incident collaboration requires an active, unrevoked,
    unexpired CollaborationAccessGrant.
    """

    class AvailabilityStatus(models.TextChoices):
        AVAILABLE = "available", "Available"
        BUSY = "busy", "Busy"
        UNAVAILABLE = "unavailable", "Unavailable"

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="collaboration_expert_profile",
    )
    headline = models.CharField(max_length=160)
    professional_summary = models.TextField(blank=True, default="")
    skills = models.ManyToManyField(
        Skill,
        related_name="expert_profiles",
        blank=True,
    )
    availability_status = models.CharField(
        max_length=24,
        choices=AvailabilityStatus.choices,
        default=AvailabilityStatus.AVAILABLE,
        db_index=True,
    )
    years_of_experience = models.PositiveSmallIntegerField(default=0)
    specialty_modules = models.JSONField(default=list, blank=True)
    service_domains = models.JSONField(default=list, blank=True)
    is_active = models.BooleanField(default=True, db_index=True)
    is_collaboration_permitted = models.BooleanField(default=True, db_index=True)

    class Meta:
        db_table = "collaboration_expert_profile"
        ordering = ["-created_at"]
        verbose_name = "Expert Profile"
        verbose_name_plural = "Expert Profiles"
        constraints = [
            models.CheckConstraint(
                condition=Q(availability_status__in=["available", "busy", "unavailable"]),
                name="chk_expert_valid_availability",
            ),
            models.CheckConstraint(
                condition=Q(years_of_experience__lte=60),
                name="chk_expert_years_exp_bounds",
            ),
        ]

    @property
    def is_eligible_for_collaboration(self) -> bool:
        """Return True only when profile is active/permitted and User account is active & verified."""
        return bool(
            self.is_active
            and self.is_collaboration_permitted
            and self.user.can_authenticate
            and self.user.is_email_verified
        )

    def clean(self) -> None:
        super().clean()
        self.headline = (self.headline or "").strip()
        if not self.headline:
            raise ValidationError({"headline": "Expert headline cannot be blank."})
        self.professional_summary = (self.professional_summary or "").strip()
        if self.availability_status not in self.AvailabilityStatus.values:
            raise ValidationError(
                {"availability_status": f"Unsupported availability '{self.availability_status}'."}
            )
        if self.years_of_experience is None:
            self.years_of_experience = 0
        if self.years_of_experience > 60:
            raise ValidationError({"years_of_experience": "Years of experience cannot exceed 60."})
        self.specialty_modules = _normalize_token_list(
            self.specialty_modules,
            field_name="specialty_modules",
            slug_normalize=False,
            allowed_values=set(CanonicalModule.values),
        )
        self.service_domains = _normalize_token_list(
            self.service_domains,
            field_name="service_domains",
            slug_normalize=True,
        )

    def save(self, *args: Any, **kwargs: Any) -> None:
        self.clean()
        super().save(*args, **kwargs)

    def __str__(self) -> str:
        return f"Expert({self.user.email}) [{self.availability_status}]"


class ExpertSkillQualification(UUIDTimestampedModel):
    """Per-skill qualification and platform-controlled verification status for an ExpertProfile."""

    class ProficiencyLevel(models.TextChoices):
        FOUNDATIONAL = "foundational", "Foundational"
        PROFICIENT = "proficient", "Proficient"
        SPECIALIST = "specialist", "Specialist"
        PRINCIPAL = "principal", "Principal"

    expert = models.ForeignKey(
        ExpertProfile,
        on_delete=models.CASCADE,
        related_name="skill_qualifications",
    )
    skill = models.ForeignKey(
        Skill,
        on_delete=models.PROTECT,
        related_name="expert_qualifications",
    )
    is_verified = models.BooleanField(default=False, db_index=True)
    verified_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="verified_expert_skills",
    )
    verified_at = models.DateTimeField(null=True, blank=True)
    verification_note = models.CharField(max_length=240, blank=True, default="")
    years_experience = models.PositiveSmallIntegerField(default=0)
    proficiency_level = models.CharField(
        max_length=24,
        choices=ProficiencyLevel.choices,
        default=ProficiencyLevel.PROFICIENT,
    )

    class Meta:
        db_table = "collaboration_expert_skill"
        ordering = ["-is_verified", "-years_experience", "skill__name"]
        verbose_name = "Expert Skill Qualification"
        verbose_name_plural = "Expert Skill Qualifications"
        constraints = [
            models.UniqueConstraint(
                fields=["expert", "skill"],
                name="uniq_expert_skill_qualification",
            ),
            models.CheckConstraint(
                condition=Q(
                    proficiency_level__in=[
                        "foundational",
                        "proficient",
                        "specialist",
                        "principal",
                    ]
                ),
                name="chk_expert_skill_proficiency",
            ),
            models.CheckConstraint(
                condition=Q(years_experience__lte=60),
                name="chk_expert_skill_years_bounds",
            ),
        ]
        indexes = [
            models.Index(
                fields=["expert", "is_verified"],
                name="idx_expert_skill_ver",
            ),
        ]

    def clean(self) -> None:
        super().clean()
        if self.years_experience is None:
            self.years_experience = 0
        if self.years_experience > 60:
            raise ValidationError({"years_experience": "Skill years of experience cannot exceed 60."})
        if self.proficiency_level not in self.ProficiencyLevel.values:
            raise ValidationError(
                {"proficiency_level": f"Unsupported proficiency level '{self.proficiency_level}'."}
            )
        self.verification_note = (self.verification_note or "").strip()

    def save(self, *args: Any, **kwargs: Any) -> None:
        self.clean()
        super().save(*args, **kwargs)

    def __str__(self) -> str:
        tag = "verified" if self.is_verified else "unverified"
        return f"ExpertSkill({self.expert_id}:{self.skill_id} [{tag}])"



class CollaborationRequestQuerySet(models.QuerySet["CollaborationRequest"]):
    """Block hard-deletion of CollaborationRequest audit records."""

    def delete(self) -> tuple[int, dict[str, int]]:
        raise ValidationError("Collaboration requests cannot be hard-deleted.")


class CollaborationRequest(UUIDTimestampedModel):
    """Incident-scoped invitation and collaboration room lifecycle between an Org and an Expert."""

    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        REQUESTED = "requested", "Requested"
        ACCEPTED = "accepted", "Accepted"
        ACTIVE = "active", "Active"
        COMPLETED = "completed", "Completed"
        REJECTED = "rejected", "Rejected"
        CANCELLED = "cancelled", "Cancelled"
        EXPIRED = "expired", "Expired"

    class ResolutionStatus(models.TextChoices):
        NONE = "none", "None"
        SUBMITTED = "submitted", "Submitted"
        APPROVED = "approved", "Approved"
        CHANGES_REQUESTED = "changes_requested", "Changes Requested"

    NON_TERMINAL_STATUSES: tuple[str, ...] = (
        Status.DRAFT,
        Status.REQUESTED,
        Status.ACCEPTED,
        Status.ACTIVE,
    )
    TERMINAL_STATUSES: tuple[str, ...] = (
        Status.COMPLETED,
        Status.REJECTED,
        Status.CANCELLED,
        Status.EXPIRED,
    )

    organization = models.ForeignKey(
        "organizations.Organization",
        on_delete=models.PROTECT,
        related_name="collaboration_requests",
    )
    incident = models.ForeignKey(
        "incidents.Incident",
        on_delete=models.PROTECT,
        related_name="collaboration_requests",
    )
    technical_case = models.ForeignKey(
        "collaboration.TechnicalCase",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="collaboration_requests",
    )
    requested_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="created_collaboration_requests",
    )
    requested_by_membership = models.ForeignKey(
        "organizations.OrganizationMembership",
        on_delete=models.PROTECT,
        related_name="created_collaboration_requests",
    )
    selected_expert = models.ForeignKey(
        ExpertProfile,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="collaboration_requests",
    )
    required_skills = models.ManyToManyField(
        Skill,
        related_name="collaboration_requests",
        blank=True,
    )
    title = models.CharField(max_length=200)
    problem_description = models.TextField()
    is_open_marketplace = models.BooleanField(default=False, db_index=True)
    published_to_marketplace_at = models.DateTimeField(null=True, blank=True)
    budget_summary = models.CharField(max_length=120, blank=True, default="")
    minimum_experience_years = models.PositiveSmallIntegerField(default=0)
    require_verified_skills = models.BooleanField(default=False)
    required_technologies = models.JSONField(default=list, blank=True)
    status = models.CharField(
        max_length=24,
        choices=Status.choices,
        default=Status.DRAFT,
        db_index=True,
    )
    invitation_expires_at = models.DateTimeField(null=True, blank=True, db_index=True)
    invited_at = models.DateTimeField(null=True, blank=True)
    accepted_at = models.DateTimeField(null=True, blank=True)
    activated_at = models.DateTimeField(null=True, blank=True)
    rejected_at = models.DateTimeField(null=True, blank=True)
    rejection_reason = models.CharField(max_length=500, blank=True, default="")
    cancelled_at = models.DateTimeField(null=True, blank=True)
    cancelled_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="cancelled_collaboration_requests",
    )
    cancelled_by_membership = models.ForeignKey(
        "organizations.OrganizationMembership",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="cancelled_collaboration_requests",
    )
    completed_at = models.DateTimeField(null=True, blank=True)
    completed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="completed_collaboration_requests",
    )
    completed_by_membership = models.ForeignKey(
        "organizations.OrganizationMembership",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="completed_collaboration_requests",
    )

    resolution_status = models.CharField(
        max_length=24,
        choices=ResolutionStatus.choices,
        default=ResolutionStatus.NONE,
        db_index=True,
    )
    proposed_resolution_summary = models.TextField(blank=True, default="")
    proposed_root_cause = models.TextField(blank=True, default="")
    proposed_remediation_steps = models.TextField(blank=True, default="")
    resolution_submitted_at = models.DateTimeField(null=True, blank=True)
    resolution_reviewed_at = models.DateTimeField(null=True, blank=True)
    resolution_reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="reviewed_collaboration_resolutions",
    )
    resolution_reviewed_by_membership = models.ForeignKey(
        "organizations.OrganizationMembership",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="reviewed_collaboration_resolutions",
    )
    resolution_review_comment = models.CharField(max_length=500, blank=True, default="")

    objects = CollaborationRequestQuerySet.as_manager()

    class Meta:
        db_table = "collaboration_request"
        ordering = ["-created_at"]
        verbose_name = "Collaboration Request"
        verbose_name_plural = "Collaboration Requests"
        constraints = [
            models.CheckConstraint(
                condition=Q(
                    status__in=[
                        "draft",
                        "requested",
                        "accepted",
                        "active",
                        "completed",
                        "rejected",
                        "cancelled",
                        "expired",
                    ]
                ),
                name="chk_collab_req_valid_status",
            ),
            models.CheckConstraint(
                condition=Q(
                    resolution_status__in=[
                        "none",
                        "submitted",
                        "approved",
                        "changes_requested",
                    ]
                ),
                name="chk_collab_req_valid_res_status",
            ),
            models.UniqueConstraint(
                fields=["incident"],
                condition=Q(status__in=["accepted", "active"]),
                name="uniq_active_collab_per_incident",
            ),
            models.CheckConstraint(
                condition=Q(minimum_experience_years__lte=60),
                name="chk_collab_req_min_exp_bounds",
            ),
        ]
        indexes = [
            models.Index(
                fields=["organization", "status", "-created_at"],
                name="idx_collab_req_org_st_ts",
            ),
            models.Index(
                fields=["selected_expert", "status", "-created_at"],
                name="idx_collab_req_exp_st_ts",
            ),
            models.Index(
                fields=["incident", "-created_at"],
                name="idx_collab_req_inc_ts",
            ),
        ]

    def _validate_membership(self, field_name: str, membership: Any, user_id: Any) -> None:
        if membership is None:
            return
        if self.organization_id is not None and membership.organization_id != self.organization_id:
            raise ValidationError(
                {field_name: "Membership must belong to the same organization."}
            )
        if user_id is not None and membership.user_id != user_id:
            raise ValidationError({field_name: "Membership must belong to the corresponding user."})

    def clean(self) -> None:
        super().clean()
        self.title = (self.title or "").strip()
        self.problem_description = (self.problem_description or "").strip()
        if not self.title:
            raise ValidationError({"title": "Collaboration title cannot be blank."})
        if not self.problem_description:
            raise ValidationError({"problem_description": "Problem description cannot be blank."})

        if self.status not in self.Status.values:
            raise ValidationError({"status": f"Unsupported collaboration status '{self.status}'."})
        if self.resolution_status not in self.ResolutionStatus.values:
            raise ValidationError(
                {"resolution_status": f"Unsupported resolution status '{self.resolution_status}'."}
            )

        if self.incident_id is not None and self.organization_id is not None:
            if self.incident.organization_id != self.organization_id:
                raise ValidationError(
                    {"incident": "Incident must belong to the same organization."}
                )

        if (
            self.status in {self.Status.ACCEPTED, self.Status.ACTIVE}
            and self.selected_expert_id is None
        ):
            raise ValidationError(
                {"selected_expert": "An expert must be selected before accepting or activating a collaboration."}
            )
        if (
            self.status == self.Status.REQUESTED
            and not self.is_open_marketplace
            and self.selected_expert_id is None
        ):
            raise ValidationError(
                {"selected_expert": "An expert must be selected before sending a collaboration invitation."}
            )
        self.budget_summary = (self.budget_summary or "").strip()
        if self.minimum_experience_years is None:
            self.minimum_experience_years = 0
        if self.minimum_experience_years > 60:
            raise ValidationError(
                {"minimum_experience_years": "Minimum experience years cannot exceed 60."}
            )
        self.required_technologies = _normalize_token_list(
            self.required_technologies,
            field_name="required_technologies",
            slug_normalize=True,
        )

        for field_name, membership, user_id in (
            ("requested_by_membership", self.requested_by_membership, self.requested_by_id),
            ("cancelled_by_membership", self.cancelled_by_membership, self.cancelled_by_id),
            ("completed_by_membership", self.completed_by_membership, self.completed_by_id),
            (
                "resolution_reviewed_by_membership",
                self.resolution_reviewed_by_membership,
                self.resolution_reviewed_by_id,
            ),
        ):
            self._validate_membership(field_name, membership, user_id)

        for text_field, val in (
            ("title", self.title),
            ("problem_description", self.problem_description),
            ("budget_summary", self.budget_summary),
            ("proposed_resolution_summary", self.proposed_resolution_summary),
            ("proposed_root_cause", self.proposed_root_cause),
            ("proposed_remediation_steps", self.proposed_remediation_steps),
        ):
            hits = [
                h
                for h in find_unsafe_patterns(val or "")
                if h in {"private_key_block", "connection_uri", "bearer_token", "known_api_token", "secret_assignment"}
            ]
            if hits:
                raise ValidationError(
                    {text_field: f"Sensitive credential/secret pattern detected ({', '.join(hits)})."}
                )

    def save(self, *args: Any, **kwargs: Any) -> None:
        self.clean()
        super().save(*args, **kwargs)

    def delete(self, *args: Any, **kwargs: Any) -> tuple[int, dict[str, int]]:
        raise ValidationError("Collaboration requests cannot be hard-deleted.")

    def __str__(self) -> str:
        return f"Collab({self.organization.slug}:{self.incident_id} [{self.status}])"


class CollaborationAccessGrant(UUIDTimestampedModel):
    """Time-bounded, revocable, incident-scoped external access grant for one ExpertProfile."""

    class Status(models.TextChoices):
        ACTIVE = "active", "Active"
        REVOKED = "revoked", "Revoked"
        EXPIRED = "expired", "Expired"

    organization = models.ForeignKey(
        "organizations.Organization",
        on_delete=models.PROTECT,
        related_name="collaboration_access_grants",
    )
    collaboration_request = models.ForeignKey(
        CollaborationRequest,
        on_delete=models.PROTECT,
        related_name="access_grants",
    )
    expert = models.ForeignKey(
        ExpertProfile,
        on_delete=models.PROTECT,
        related_name="access_grants",
    )
    incident = models.ForeignKey(
        "incidents.Incident",
        on_delete=models.PROTECT,
        related_name="collaboration_grants",
    )
    approved_scope = models.JSONField(default=dict)
    approved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="approved_collaboration_grants",
    )
    approved_by_membership = models.ForeignKey(
        "organizations.OrganizationMembership",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="approved_collaboration_grants",
    )
    starts_at = models.DateTimeField(default=timezone.now)
    expires_at = models.DateTimeField(db_index=True)
    revoked_at = models.DateTimeField(null=True, blank=True)
    revoked_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="revoked_collaboration_grants",
    )
    revoked_by_membership = models.ForeignKey(
        "organizations.OrganizationMembership",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="revoked_collaboration_grants",
    )
    revocation_reason = models.CharField(max_length=300, blank=True, default="")
    status = models.CharField(
        max_length=24,
        choices=Status.choices,
        default=Status.ACTIVE,
        db_index=True,
    )

    class Meta:
        db_table = "collaboration_access_grant"
        ordering = ["-created_at"]
        verbose_name = "Collaboration Access Grant"
        verbose_name_plural = "Collaboration Access Grants"
        constraints = [
            models.CheckConstraint(
                condition=Q(status__in=["active", "revoked", "expired"]),
                name="chk_collab_grant_valid_status",
            ),
            models.CheckConstraint(
                condition=Q(expires_at__gt=F("starts_at")),
                name="chk_collab_grant_exp_after_start",
            ),
            models.UniqueConstraint(
                fields=["collaboration_request"],
                condition=Q(status="active"),
                name="uniq_active_collab_grant_per_req",
            ),
        ]
        indexes = [
            models.Index(
                fields=["expert", "status", "expires_at"],
                name="idx_collab_grant_exp_st",
            ),
            models.Index(
                fields=["organization", "incident", "status"],
                name="idx_collab_grant_org_inc",
            ),
        ]

    @staticmethod
    def _ensure_aware_utc(value: datetime) -> datetime:
        if timezone.is_naive(value):
            return timezone.make_aware(value, UTC)
        return value.astimezone(UTC)

    def is_currently_valid(self, at: datetime | None = None) -> bool:
        """Return True iff grant is active, unrevoked, and within [starts_at, expires_at)."""
        now = self._ensure_aware_utc(at) if at is not None else timezone.now()
        starts_at = self._ensure_aware_utc(self.starts_at)
        expires_at = self._ensure_aware_utc(self.expires_at)
        return bool(
            self.status == self.Status.ACTIVE
            and self.revoked_at is None
            and starts_at <= now < expires_at
        )

    def clean(self) -> None:
        super().clean()
        if self.status not in self.Status.values:
            raise ValidationError({"status": f"Unsupported grant status '{self.status}'."})
        for field_name in ("starts_at", "expires_at", "revoked_at"):
            dt_val = getattr(self, field_name)
            if dt_val is not None and timezone.is_naive(dt_val):
                raise ValidationError(
                    {field_name: f"{field_name} must be a timezone-aware datetime."}
                )
        if self.starts_at is not None and self.expires_at is not None and self.expires_at <= self.starts_at:
            raise ValidationError({"expires_at": "Grant expiration must be strictly after starts_at."})
        if self.collaboration_request_id is not None:
            if self.organization_id != self.collaboration_request.organization_id:
                raise ValidationError(
                    {"collaboration_request": "Grant organization must match collaboration request."}
                )
            if self.incident_id != self.collaboration_request.incident_id:
                raise ValidationError(
                    {"incident": "Grant incident must match collaboration request incident."}
                )
            if (
                self.collaboration_request.selected_expert_id is not None
                and self.expert_id != self.collaboration_request.selected_expert_id
            ):
                raise ValidationError(
                    {"expert": "Grant expert must match collaboration request selected_expert."}
                )
        if not isinstance(self.approved_scope, dict):
            raise ValidationError({"approved_scope": "approved_scope must be a JSON object."})

    def save(self, *args: Any, **kwargs: Any) -> None:
        self.clean()
        super().save(*args, **kwargs)

    def __str__(self) -> str:
        return f"CollabGrant({self.collaboration_request_id} -> {self.expert_id} [{self.status}])"


class EvidenceShareQuerySet(models.QuerySet["EvidenceShare"]):
    """Prevent hard-deletion of approved EvidenceShare records."""

    def delete(self) -> tuple[int, dict[str, int]]:
        raise ValidationError("Approved evidence share snapshots cannot be deleted.")


class EvidenceShare(UUIDTimestampedModel):
    """Immutable, versioned, explicitly approved sanitized evidence snapshot for a CollaborationRequest.

    Because EvidenceShare freezes the sanitized payload at approval time, new telemetry arriving
    later on the Incident NEVER silently expands what the external expert can see.
    """

    organization = models.ForeignKey(
        "organizations.Organization",
        on_delete=models.PROTECT,
        related_name="evidence_shares",
    )
    collaboration_request = models.ForeignKey(
        CollaborationRequest,
        on_delete=models.PROTECT,
        related_name="evidence_shares",
    )
    incident = models.ForeignKey(
        "incidents.Incident",
        on_delete=models.PROTECT,
        related_name="evidence_shares",
    )
    version = models.PositiveIntegerField(default=1)
    shared_scope = models.JSONField(default=dict)
    shared_payload = models.JSONField(default=dict)
    content_digest = models.CharField(max_length=64, blank=True, default="")
    redaction_summary = models.JSONField(default=dict, blank=True)
    approved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="approved_evidence_shares",
    )
    approved_by_membership = models.ForeignKey(
        "organizations.OrganizationMembership",
        on_delete=models.PROTECT,
        related_name="approved_evidence_shares",
    )
    approved_at = models.DateTimeField(default=timezone.now)
    is_active = models.BooleanField(default=True, db_index=True)

    objects = EvidenceShareQuerySet.as_manager()

    class Meta:
        db_table = "collaboration_evidence_share"
        ordering = ["-version", "-created_at"]
        verbose_name = "Evidence Share"
        verbose_name_plural = "Evidence Shares"
        constraints = [
            models.UniqueConstraint(
                fields=["collaboration_request", "version"],
                name="uniq_evidence_share_req_ver",
            ),
            models.UniqueConstraint(
                fields=["collaboration_request"],
                condition=Q(is_active=True),
                name="uniq_active_evidence_share_per_req",
            ),
            models.CheckConstraint(
                condition=Q(version__gte=1),
                name="chk_evidence_share_ver_gte_1",
            ),
        ]
        indexes = [
            models.Index(
                fields=["collaboration_request", "is_active", "-version"],
                name="idx_ev_share_req_act_ver",
            ),
        ]

    def clean(self) -> None:
        super().clean()
        if self.version < 1:
            raise ValidationError({"version": "Evidence share version must be >= 1."})
        if self.collaboration_request_id is not None:
            if self.organization_id != self.collaboration_request.organization_id:
                raise ValidationError(
                    {"collaboration_request": "Evidence share organization must match collaboration request."}
                )
            if self.incident_id != self.collaboration_request.incident_id:
                raise ValidationError(
                    {"incident": "Evidence share incident must match collaboration request incident."}
                )
        if self.approved_by_membership_id is not None:
            if self.approved_by_membership.organization_id != self.organization_id:
                raise ValidationError(
                    {"approved_by_membership": "Approver membership must belong to the same organization."}
                )
            if self.approved_by_id != self.approved_by_membership.user_id:
                raise ValidationError(
                    {"approved_by_membership": "Approver membership must match approved_by user."}
                )
        if not isinstance(self.shared_scope, dict):
            raise ValidationError({"shared_scope": "shared_scope must be a JSON object."})
        if not isinstance(self.shared_payload, dict):
            raise ValidationError({"shared_payload": "shared_payload must be a JSON object."})

        validate_sanitized_payload_safe(self.shared_payload, path="shared_payload")
        self.content_digest = compute_payload_digest(self.shared_payload)

    def save(self, *args: Any, **kwargs: Any) -> None:
        if not self._state.adding:
            update_fields = kwargs.get("update_fields")
            if update_fields is None or set(update_fields) - {"is_active", "updated_at"}:
                raise ValidationError(
                    "Approved EvidenceShare snapshots are immutable; create a new version instead."
                )
        else:
            self.clean()
        super().save(*args, **kwargs)

    def delete(self, *args: Any, **kwargs: Any) -> tuple[int, dict[str, int]]:
        raise ValidationError("Approved evidence share snapshots cannot be deleted.")

    def __str__(self) -> str:
        return f"EvidenceShare({self.collaboration_request_id} v{self.version} active={self.is_active})"


class CollaborationMessageQuerySet(models.QuerySet["CollaborationMessage"]):
    """Enforce append-only immutability for CollaborationMessage records."""

    def update(self, **kwargs: Any) -> int:
        raise ValidationError("Collaboration messages are append-only and cannot be modified.")

    def delete(self) -> tuple[int, dict[str, int]]:
        raise ValidationError("Collaboration messages are append-only and cannot be deleted.")


class CollaborationMessage(UUIDTimestampedModel):
    """Sanitized append-only communication entry inside a CollaborationRequest room."""

    class SenderRole(models.TextChoices):
        ORGANIZATION_MEMBER = "organization_member", "Organization Member"
        EXPERT = "expert", "Expert"
        SYSTEM = "system", "System"

    class MessageType(models.TextChoices):
        NOTE = "note", "Note"
        FINDING = "finding", "Finding"
        QUESTION = "question", "Question"
        RESOLUTION_PROPOSAL = "resolution_proposal", "Resolution Proposal"
        SYSTEM = "system", "System"

    organization = models.ForeignKey(
        "organizations.Organization",
        on_delete=models.PROTECT,
        related_name="collaboration_messages",
    )
    collaboration_request = models.ForeignKey(
        CollaborationRequest,
        on_delete=models.PROTECT,
        related_name="messages",
    )
    sender = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="collaboration_messages",
    )
    sender_role = models.CharField(
        max_length=24,
        choices=SenderRole.choices,
        db_index=True,
    )
    message_type = models.CharField(
        max_length=24,
        choices=MessageType.choices,
        default=MessageType.NOTE,
        db_index=True,
    )
    content = models.TextField()

    objects = CollaborationMessageQuerySet.as_manager()

    class Meta:
        db_table = "collaboration_message"
        ordering = ["created_at"]
        verbose_name = "Collaboration Message"
        verbose_name_plural = "Collaboration Messages"
        constraints = [
            models.CheckConstraint(
                condition=Q(sender_role__in=["organization_member", "expert", "system"]),
                name="chk_collab_msg_valid_role",
            ),
            models.CheckConstraint(
                condition=Q(
                    message_type__in=["note", "finding", "question", "resolution_proposal", "system"]
                ),
                name="chk_collab_msg_valid_type",
            ),
        ]
        indexes = [
            models.Index(
                fields=["collaboration_request", "created_at"],
                name="idx_collab_msg_req_ts",
            ),
        ]

    def clean(self) -> None:
        super().clean()
        self.content = (self.content or "").strip()
        if not self.content:
            raise ValidationError({"content": "Collaboration message content cannot be blank."})
        if len(self.content) > 4000:
            raise ValidationError({"content": "Collaboration message exceeds 4000 characters."})
        if self.sender_role not in self.SenderRole.values:
            raise ValidationError({"sender_role": f"Unsupported sender role '{self.sender_role}'."})
        if self.message_type not in self.MessageType.values:
            raise ValidationError({"message_type": f"Unsupported message type '{self.message_type}'."})
        if (
            self.collaboration_request_id is not None
            and self.organization_id != self.collaboration_request.organization_id
        ):
            raise ValidationError(
                {"collaboration_request": "Message organization must match collaboration request."}
            )
        hits = [
            h
            for h in find_unsafe_patterns(self.content)
            if h in {"private_key_block", "connection_uri", "bearer_token", "known_api_token", "secret_assignment"}
        ]
        if hits:
            raise ValidationError(
                {"content": f"Sensitive secret or credential pattern is not permitted in messages ({', '.join(hits)})."}
            )

    def save(self, *args: Any, **kwargs: Any) -> None:
        if not self._state.adding:
            raise ValidationError("Collaboration messages are append-only and cannot be modified.")
        self.clean()
        super().save(*args, **kwargs)

    def delete(self, *args: Any, **kwargs: Any) -> tuple[int, dict[str, int]]:
        raise ValidationError("Collaboration messages are append-only and cannot be deleted.")

    def __str__(self) -> str:
        return f"CollabMsg({self.collaboration_request_id} [{self.sender_role}/{self.message_type}])"


class KnowledgeArticle(UUIDTimestampedModel):
    """Controlled knowledge article extracted from incident/collaboration resolutions."""

    class Visibility(models.TextChoices):
        PRIVATE_ORGANIZATION = "private_organization", "Private Organization"
        PUBLIC = "public", "Public"

    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        APPROVED = "approved", "Approved"
        PUBLISHED = "published", "Published"
        ARCHIVED = "archived", "Archived"

    organization = models.ForeignKey(
        "organizations.Organization",
        on_delete=models.PROTECT,
        related_name="knowledge_articles",
    )
    title = models.CharField(max_length=200)
    problem_summary = models.TextField()
    symptoms = models.TextField(blank=True, default="")
    root_cause = models.TextField()
    resolution_steps = models.TextField()
    applicable_modules = models.JSONField(default=list, blank=True)
    source_incident = models.ForeignKey(
        "incidents.Incident",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="knowledge_articles",
    )
    source_collaboration = models.ForeignKey(
        CollaborationRequest,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="knowledge_articles",
    )
    visibility = models.CharField(
        max_length=32,
        choices=Visibility.choices,
        default=Visibility.PRIVATE_ORGANIZATION,
        db_index=True,
    )
    status = models.CharField(
        max_length=24,
        choices=Status.choices,
        default=Status.DRAFT,
        db_index=True,
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="created_knowledge_articles",
    )
    created_by_membership = models.ForeignKey(
        "organizations.OrganizationMembership",
        on_delete=models.PROTECT,
        related_name="created_knowledge_articles",
    )
    approved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="approved_knowledge_articles",
    )
    approved_by_membership = models.ForeignKey(
        "organizations.OrganizationMembership",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="approved_knowledge_articles",
    )
    approved_at = models.DateTimeField(null=True, blank=True)
    published_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="published_knowledge_articles",
    )
    published_by_membership = models.ForeignKey(
        "organizations.OrganizationMembership",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="published_knowledge_articles",
    )
    published_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "collaboration_knowledge_article"
        ordering = ["-created_at"]
        verbose_name = "Knowledge Article"
        verbose_name_plural = "Knowledge Articles"
        constraints = [
            models.CheckConstraint(
                condition=Q(visibility__in=["private_organization", "public"]),
                name="chk_kb_valid_visibility",
            ),
            models.CheckConstraint(
                condition=Q(status__in=["draft", "approved", "published", "archived"]),
                name="chk_kb_valid_status",
            ),
        ]
        indexes = [
            models.Index(
                fields=["organization", "status", "-created_at"],
                name="idx_kb_org_st_ts",
            ),
            models.Index(
                fields=["visibility", "status", "-published_at"],
                name="idx_kb_vis_st_ts",
            ),
        ]

    def clean(self) -> None:
        super().clean()
        self.title = (self.title or "").strip()
        self.problem_summary = (self.problem_summary or "").strip()
        self.symptoms = (self.symptoms or "").strip()
        self.root_cause = (self.root_cause or "").strip()
        self.resolution_steps = (self.resolution_steps or "").strip()

        if not self.title:
            raise ValidationError({"title": "Knowledge article title cannot be blank."})
        if not self.problem_summary:
            raise ValidationError({"problem_summary": "Problem summary cannot be blank."})
        if not self.root_cause:
            raise ValidationError({"root_cause": "Root cause cannot be blank."})
        if not self.resolution_steps:
            raise ValidationError({"resolution_steps": "Resolution steps cannot be blank."})

        if self.visibility not in self.Visibility.values:
            raise ValidationError({"visibility": f"Unsupported visibility '{self.visibility}'."})
        if self.status not in self.Status.values:
            raise ValidationError({"status": f"Unsupported status '{self.status}'."})

        if not isinstance(self.applicable_modules, list):
            raise ValidationError({"applicable_modules": "applicable_modules must be a list."})
        normalized_modules: list[str] = []
        for mod in self.applicable_modules:
            code = str(mod).strip().lower()
            if code not in CanonicalModule.values:
                raise ValidationError(
                    {"applicable_modules": f"Unsupported canonical module '{mod}'."}
                )
            if code not in normalized_modules:
                normalized_modules.append(code)
        self.applicable_modules = normalized_modules

        if self.source_incident_id is not None and self.organization_id is not None:
            if self.source_incident.organization_id != self.organization_id:
                raise ValidationError(
                    {"source_incident": "Source incident must belong to the same organization."}
                )
        if self.source_collaboration_id is not None and self.organization_id is not None:
            if self.source_collaboration.organization_id != self.organization_id:
                raise ValidationError(
                    {
                        "source_collaboration": (
                            "Source collaboration must belong to the same organization."
                        )
                    }
                )
            if (
                self.source_incident_id is not None
                and self.source_collaboration.incident_id != self.source_incident_id
            ):
                raise ValidationError(
                    {
                        "source_collaboration": (
                            "Source collaboration does not match source_incident."
                        )
                    }
                )

        if self.status == self.Status.PUBLISHED and self.published_at is None:
            self.published_at = timezone.now()

        # Public visibility requires strict secret + internal + tenant leak sanitization.
        if self.visibility == self.Visibility.PUBLIC:
            org_name = self.organization.name if self.organization_id else ""
            org_slug = self.organization.slug if self.organization_id else ""
            validate_public_knowledge_fields(
                title=self.title,
                problem_summary=self.problem_summary,
                symptoms=self.symptoms,
                root_cause=self.root_cause,
                resolution_steps=self.resolution_steps,
                organization_name=org_name,
                organization_slug=org_slug,
            )

    def save(self, *args: Any, **kwargs: Any) -> None:
        self.clean()
        super().save(*args, **kwargs)

    def __str__(self) -> str:
        return f"KB({self.title} [{self.visibility}/{self.status}])"


class CollaborationProposal(UUIDTimestampedModel):
    """Expert proposal submitted against an open-marketplace CollaborationRequest."""

    class Status(models.TextChoices):
        SUBMITTED = "submitted", "Submitted"
        ACCEPTED = "accepted", "Accepted"
        DECLINED = "declined", "Declined"
        WITHDRAWN = "withdrawn", "Withdrawn"

    organization = models.ForeignKey(
        "organizations.Organization",
        on_delete=models.PROTECT,
        related_name="collaboration_proposals",
    )
    collaboration_request = models.ForeignKey(
        CollaborationRequest,
        on_delete=models.PROTECT,
        related_name="proposals",
    )
    expert = models.ForeignKey(
        ExpertProfile,
        on_delete=models.PROTECT,
        related_name="proposals",
    )
    proposed_rate = models.CharField(max_length=80, blank=True, default="")
    estimated_hours = models.CharField(max_length=60, blank=True, default="")
    cover_note = models.TextField()
    proposed_approach = models.TextField()
    status = models.CharField(
        max_length=24,
        choices=Status.choices,
        default=Status.SUBMITTED,
        db_index=True,
    )
    reviewed_at = models.DateTimeField(null=True, blank=True)
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="reviewed_collaboration_proposals",
    )
    reviewed_by_membership = models.ForeignKey(
        "organizations.OrganizationMembership",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="reviewed_collaboration_proposals",
    )
    review_comment = models.CharField(max_length=500, blank=True, default="")

    class Meta:
        db_table = "collaboration_proposal"
        ordering = ["-created_at"]
        verbose_name = "Collaboration Proposal"
        verbose_name_plural = "Collaboration Proposals"
        constraints = [
            models.CheckConstraint(
                condition=Q(status__in=["submitted", "accepted", "declined", "withdrawn"]),
                name="chk_collab_prop_valid_status",
            ),
            models.UniqueConstraint(
                fields=["collaboration_request", "expert"],
                condition=Q(status="submitted"),
                name="uniq_active_collab_proposal_req_exp",
            ),
        ]
        indexes = [
            models.Index(
                fields=["collaboration_request", "status", "-created_at"],
                name="idx_collab_prop_req_st_ts",
            ),
            models.Index(
                fields=["expert", "status", "-created_at"],
                name="idx_collab_prop_exp_st_ts",
            ),
        ]

    def clean(self) -> None:
        super().clean()
        self.proposed_rate = (self.proposed_rate or "").strip()
        self.estimated_hours = (self.estimated_hours or "").strip()
        self.cover_note = (self.cover_note or "").strip()
        self.proposed_approach = (self.proposed_approach or "").strip()
        self.review_comment = (self.review_comment or "").strip()

        if not self.cover_note:
            raise ValidationError({"cover_note": "Cover note cannot be blank."})
        if not self.proposed_approach:
            raise ValidationError({"proposed_approach": "Proposed approach cannot be blank."})
        if self.status not in self.Status.values:
            raise ValidationError({"status": f"Unsupported proposal status '{self.status}'."})
        if (
            self.collaboration_request_id is not None
            and self.organization_id != self.collaboration_request.organization_id
        ):
            raise ValidationError(
                {"collaboration_request": "Proposal organization must match collaboration request."}
            )
        if self.reviewed_by_membership_id is not None:
            if self.reviewed_by_membership.organization_id != self.organization_id:
                raise ValidationError(
                    {"reviewed_by_membership": "Reviewer membership must belong to the same organization."}
                )
            if self.reviewed_by_id is not None and self.reviewed_by_membership.user_id != self.reviewed_by_id:
                raise ValidationError(
                    {"reviewed_by_membership": "Reviewer membership must belong to reviewed_by user."}
                )

        for text_field, val in (
            ("proposed_rate", self.proposed_rate),
            ("estimated_hours", self.estimated_hours),
            ("cover_note", self.cover_note),
            ("proposed_approach", self.proposed_approach),
            ("review_comment", self.review_comment),
        ):
            hits = [
                h
                for h in find_unsafe_patterns(val or "")
                if h in {"private_key_block", "connection_uri", "bearer_token", "known_api_token", "secret_assignment"}
            ]
            if hits:
                raise ValidationError(
                    {text_field: f"Sensitive credential/secret pattern detected ({', '.join(hits)})."}
                )

    def save(self, *args: Any, **kwargs: Any) -> None:
        self.clean()
        super().save(*args, **kwargs)

    def __str__(self) -> str:
        return f"CollabProposal({self.collaboration_request_id} <- {self.expert_id} [{self.status}])"


class TechnicalCase(UUIDTimestampedModel):
    """Org-owned sanitized technical framing bridging Incident and CollaborationRequest.

    Workflow: Incident -> TechnicalCase -> Data Sanitization -> Expert Matching
              -> CollaborationRequest -> Resolution (fed back to Incident timeline).

    Does NOT duplicate Incident operational/security status and does NOT mutate
    immutable EvidenceShare snapshots.
    """

    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        SANITIZING = "sanitizing", "Sanitizing"
        SANITIZATION_APPROVED = "sanitization_approved", "Sanitization Approved"
        READY_FOR_MATCHING = "ready_for_matching", "Ready for Matching"
        ACTIVE_COLLABORATION = "active_collaboration", "Active Collaboration"
        RESOLVED = "resolved", "Resolved"
        CLOSED = "closed", "Closed"

    organization = models.ForeignKey(
        "organizations.Organization",
        on_delete=models.PROTECT,
        related_name="technical_cases",
    )
    incident = models.ForeignKey(
        "incidents.Incident",
        on_delete=models.PROTECT,
        related_name="technical_cases",
    )
    title = models.CharField(max_length=200)
    diagnostic_summary = models.TextField(blank=True, default="")
    technical_scope = models.TextField(blank=True, default="")
    required_skills = models.ManyToManyField(
        Skill,
        related_name="technical_cases",
        blank=True,
    )
    status = models.CharField(
        max_length=32,
        choices=Status.choices,
        default=Status.DRAFT,
        db_index=True,
    )
    # Sanitization provenance metadata (never stores raw secrets)
    approved_evidence_share = models.ForeignKey(
        EvidenceShare,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="technical_cases",
    )
    sanitization_method_version = models.CharField(max_length=64, blank=True, default="v1")
    original_artifact_sha256 = models.CharField(max_length=64, blank=True, default="")
    sanitized_artifact_sha256 = models.CharField(max_length=64, blank=True, default="")
    sanitization_approved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="approved_sanitized_technical_cases",
    )
    sanitization_approved_at = models.DateTimeField(null=True, blank=True)
    nda_required = models.BooleanField(default=True)
    resolution_summary = models.TextField(blank=True, default="")
    resolved_at = models.DateTimeField(null=True, blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="created_technical_cases",
    )

    class Meta:
        db_table = "collaboration_technical_case"
        ordering = ["-created_at"]
        constraints = [
            models.CheckConstraint(
                condition=Q(
                    status__in=[
                        "draft",
                        "sanitizing",
                        "sanitization_approved",
                        "ready_for_matching",
                        "active_collaboration",
                        "resolved",
                        "closed",
                    ]
                ),
                name="chk_tech_case_valid_status",
            ),
        ]
        indexes = [
            models.Index(fields=["organization", "status", "-created_at"], name="idx_tech_case_org_st_ts"),
            models.Index(fields=["organization", "incident"], name="idx_tech_case_org_inc"),
        ]

    def clean(self) -> None:
        super().clean()
        self.title = (self.title or "").strip()
        if not self.title:
            raise ValidationError({"title": "Technical case title cannot be blank."})
        if self.incident_id is not None and self.incident.organization_id != self.organization_id:
            raise ValidationError({"incident": "Incident must belong to the same organization."})
        if (
            self.approved_evidence_share_id is not None
            and self.approved_evidence_share.organization_id != self.organization_id
        ):
            raise ValidationError(
                {"approved_evidence_share": "EvidenceShare must belong to the same organization."}
            )
        if self.sanitization_approved_by_id is not None and self.sanitization_approved_by_id == self.created_by_id:
            raise ValidationError(
                {
                    "sanitization_approved_by": (
                        "Independent sanitization review required: creator cannot approve sanitization."
                    )
                }
            )
        for text_field, val in (
            ("title", self.title),
            ("diagnostic_summary", self.diagnostic_summary),
            ("technical_scope", self.technical_scope),
            ("resolution_summary", self.resolution_summary),
        ):
            hits = [
                h
                for h in find_unsafe_patterns(val or "")
                if h in {"private_key_block", "connection_uri", "bearer_token", "known_api_token", "secret_assignment"}
            ]
            if hits:
                raise ValidationError(
                    {text_field: f"Sensitive credential/secret pattern detected ({', '.join(hits)})."}
                )

    def save(self, *args: Any, **kwargs: Any) -> None:
        self.clean()
        super().save(*args, **kwargs)

    def __str__(self) -> str:
        return f"TechnicalCase({self.title} [{self.status}])"


