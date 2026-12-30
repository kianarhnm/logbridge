"""Domain models for organizational compliance governance, ISMS readiness, and conditional breach register.

Important:
- LogBridge does NOT claim ISO 27001 certification or regulatory compliance.
- AFTA requirements remain explicitly 'unverified' until official source documents are
  imported, checksummed, and independently verified.
- GDPR Art. 33(5) internal recordkeeping is modeled separately from Art. 33 supervisory
  notification and Art. 34 data-subject communication decisions.
"""

from __future__ import annotations

from typing import Any

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q
from django.utils import timezone

from apps.compliance.governance import (
    can_activate_regulatory_control,
    compute_conditional_gdpr_art33_deadline,
)
from apps.core.models import UUIDTimestampedModel


class ComplianceFramework(UUIDTimestampedModel):
    """Framework definition (e.g., ISO/IEC 27001:2022, ISO/IEC 27035-1/2:2023, NIST SP 800-61 Rev. 3)."""

    code = models.CharField(max_length=64, unique=True)
    name = models.CharField(max_length=200)
    version = models.CharField(max_length=64)
    category = models.CharField(
        max_length=32,
        choices=[
            ("isms", "Organizational ISMS"),
            ("guidance", "Operational Guidance"),
            ("regulation", "Legal Regulation"),
            ("national_directive", "National Directive"),
        ],
        default="isms",
    )
    description = models.TextField(blank=True, default="")
    is_active = models.BooleanField(default=True)

    class Meta:
        db_table = "compliance_framework"
        ordering = ["code"]

    def __str__(self) -> str:
        return f"{self.name} ({self.version})"


class RegulatorySource(UUIDTimestampedModel):
    """Versioned official regulatory source registry (prevents inventing AFTA or legal clauses)."""

    class VerificationStatus(models.TextChoices):
        UNVERIFIED = "unverified", "Unverified"
        UNDER_REVIEW = "under_review", "Under Review"
        VERIFIED = "verified", "Verified"
        SUPERSEDED = "superseded", "Superseded"
        REJECTED = "rejected", "Rejected"

    class MandateType(models.TextChoices):
        MANDATORY = "mandatory", "Mandatory"
        ADVISORY = "advisory", "Advisory"
        CONDITIONAL = "conditional", "Conditional"

    organization = models.ForeignKey(
        "organizations.Organization",
        on_delete=models.PROTECT,
        related_name="regulatory_sources",
    )
    framework = models.ForeignKey(
        ComplianceFramework,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="sources",
    )
    document_title = models.CharField(max_length=255)
    issuing_authority = models.CharField(max_length=200)
    document_identifier = models.CharField(max_length=128, blank=True, default="")
    version = models.CharField(max_length=64, blank=True, default="")
    publication_date = models.DateField(null=True, blank=True)
    effective_date = models.DateField(null=True, blank=True)
    jurisdiction = models.CharField(max_length=64, blank=True, default="")
    applicable_sectors = models.JSONField(default=list, blank=True)
    exact_clause = models.CharField(max_length=128, blank=True, default="")
    requirement_text = models.TextField(blank=True, default="")
    source_reference = models.CharField(max_length=500, blank=True, default="")
    document_checksum_sha256 = models.CharField(max_length=64, blank=True, default="")
    mandate_type = models.CharField(
        max_length=24,
        choices=MandateType.choices,
        default=MandateType.CONDITIONAL,
    )
    verification_status = models.CharField(
        max_length=24,
        choices=VerificationStatus.choices,
        default=VerificationStatus.UNVERIFIED,
        db_index=True,
    )
    verified_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="verified_regulatory_sources",
    )
    verified_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "compliance_regulatory_source"
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["organization", "verification_status"], name="idx_reg_src_org_st"),
        ]

    def clean(self) -> None:
        super().clean()
        if self.verification_status == self.VerificationStatus.VERIFIED:
            ok, msg = can_activate_regulatory_control(
                verification_status=self.verification_status,
                document_checksum=self.document_checksum_sha256,
                verified_by_id=self.verified_by_id,
            )
            if not ok:
                raise ValidationError({"verification_status": msg})

    def save(self, *args: Any, **kwargs: Any) -> None:
        self.clean()
        super().save(*args, **kwargs)

    def delete(self, *args: Any, **kwargs: Any) -> tuple[int, dict[str, int]]:
        raise ValidationError("Regulatory sources cannot be hard-deleted; mark as superseded or rejected.")


class Control(UUIDTimestampedModel):
    """Individual requirement or Annex A control mapped to a framework or verified source."""

    framework = models.ForeignKey(
        ComplianceFramework,
        on_delete=models.PROTECT,
        related_name="controls",
    )
    regulatory_source = models.ForeignKey(
        RegulatorySource,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="controls",
    )
    control_code = models.CharField(max_length=64)
    title = models.CharField(max_length=255)
    description = models.TextField(blank=True, default="")
    is_active = models.BooleanField(default=True)

    class Meta:
        db_table = "compliance_control"
        constraints = [
            models.UniqueConstraint(
                fields=["framework", "control_code"],
                name="uq_compliance_fw_control",
            ),
        ]

    def clean(self) -> None:
        super().clean()
        if (
            self.is_active
            and self.regulatory_source_id is not None
            and self.regulatory_source.verification_status != RegulatorySource.VerificationStatus.VERIFIED
        ):
            raise ValidationError(
                {
                    "is_active": (
                        "Cannot activate a control linked to an unverified regulatory source."
                    )
                }
            )

    def save(self, *args: Any, **kwargs: Any) -> None:
        self.clean()
        super().save(*args, **kwargs)


class OrganizationControlApplicability(UUIDTimestampedModel):
    """Statement of Applicability (SoA) entry per organization and control."""

    class ImplementationStatus(models.TextChoices):
        NOT_STARTED = "not_started", "Not Started"
        PLANNED = "planned", "Planned"
        IN_PROGRESS = "in_progress", "In Progress"
        IMPLEMENTED = "implemented", "Implemented"
        PARTIAL = "partial", "Partially Implemented"
        NOT_APPLICABLE = "not_applicable", "Not Applicable"

    organization = models.ForeignKey(
        "organizations.Organization",
        on_delete=models.PROTECT,
        related_name="soa_entries",
    )
    control = models.ForeignKey(
        Control,
        on_delete=models.PROTECT,
        related_name="soa_entries",
    )
    is_applicable = models.BooleanField(default=True)
    justification = models.TextField(blank=True, default="")
    implementation_status = models.CharField(
        max_length=24,
        choices=ImplementationStatus.choices,
        default=ImplementationStatus.NOT_STARTED,
    )
    control_owner = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="owned_soa_controls",
    )
    next_review_at = models.DateField(null=True, blank=True)

    class Meta:
        db_table = "compliance_soa_entry"
        constraints = [
            models.UniqueConstraint(
                fields=["organization", "control"],
                name="uq_soa_org_control",
            ),
        ]

    def clean(self) -> None:
        super().clean()
        if not self.is_applicable and len((self.justification or "").strip()) < 10:
            raise ValidationError(
                {
                    "justification": (
                        "Non-applicable SoA controls require a written justification (at least 10 characters)."
                    )
                }
            )

    def save(self, *args: Any, **kwargs: Any) -> None:
        self.clean()
        super().save(*args, **kwargs)


class RiskAssessment(UUIDTimestampedModel):
    """ISO 27001 organizational risk assessment linked optionally to assets/incidents."""

    organization = models.ForeignKey(
        "organizations.Organization",
        on_delete=models.PROTECT,
        related_name="risk_assessments",
    )
    title = models.CharField(max_length=200)
    description = models.TextField(blank=True, default="")
    asset = models.ForeignKey(
        "services.Asset",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="risk_assessments",
    )
    likelihood = models.PositiveSmallIntegerField(default=3)
    impact = models.PositiveSmallIntegerField(default=3)
    inherent_risk_score = models.PositiveSmallIntegerField(default=9)
    residual_risk_score = models.PositiveSmallIntegerField(null=True, blank=True)
    risk_owner = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="owned_risks",
    )
    status = models.CharField(
        max_length=24,
        choices=[
            ("identified", "Identified"),
            ("analyzing", "Analyzing"),
            ("treating", "Treating"),
            ("accepted", "Accepted"),
            ("closed", "Closed"),
        ],
        default="identified",
    )

    class Meta:
        db_table = "compliance_risk_assessment"
        constraints = [
            models.CheckConstraint(
                condition=Q(likelihood__gte=1, likelihood__lte=5),
                name="chk_risk_likelihood_1_5",
            ),
            models.CheckConstraint(
                condition=Q(impact__gte=1, impact__lte=5),
                name="chk_risk_impact_1_5",
            ),
        ]

    def clean(self) -> None:
        super().clean()
        if not (1 <= int(self.likelihood) <= 5):
            raise ValidationError({"likelihood": "Likelihood must be between 1 and 5."})
        if not (1 <= int(self.impact) <= 5):
            raise ValidationError({"impact": "Impact must be between 1 and 5."})
        if self.asset_id is not None and self.organization_id is not None:
            if self.asset.organization_id != self.organization_id:
                raise ValidationError({"asset": "Asset must belong to the same organization."})

    def save(self, *args: Any, **kwargs: Any) -> None:
        self.clean()
        self.inherent_risk_score = int(self.likelihood) * int(self.impact)
        super().save(*args, **kwargs)


class RiskTreatmentPlan(UUIDTimestampedModel):
    """ISO 27001 Risk Treatment Plan (RTP)."""

    organization = models.ForeignKey(
        "organizations.Organization",
        on_delete=models.PROTECT,
        related_name="risk_treatment_plans",
    )
    risk = models.ForeignKey(
        RiskAssessment,
        on_delete=models.PROTECT,
        related_name="treatment_plans",
    )
    strategy = models.CharField(
        max_length=24,
        choices=[
            ("mitigate", "Mitigate"),
            ("avoid", "Avoid"),
            ("transfer", "Transfer"),
            ("accept", "Accept"),
        ],
        default="mitigate",
    )
    treatment_actions = models.TextField()
    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="owned_rtps",
    )
    target_date = models.DateField(null=True, blank=True)
    status = models.CharField(
        max_length=24,
        choices=[
            ("draft", "Draft"),
            ("approved", "Approved"),
            ("in_progress", "In Progress"),
            ("completed", "Completed"),
        ],
        default="draft",
    )
    linked_controls = models.ManyToManyField(Control, related_name="rtps", blank=True)

    class Meta:
        db_table = "compliance_risk_treatment_plan"

    def clean(self) -> None:
        super().clean()
        if self.risk_id is not None and self.organization_id is not None:
            if self.risk.organization_id != self.organization_id:
                raise ValidationError({"risk": "Risk assessment must belong to the same organization."})

    def save(self, *args: Any, **kwargs: Any) -> None:
        self.clean()
        super().save(*args, **kwargs)


class ControlEvidenceLink(UUIDTimestampedModel):
    """Links concrete evidence artifacts (with expiry) to SoA controls."""

    organization = models.ForeignKey(
        "organizations.Organization",
        on_delete=models.PROTECT,
        related_name="control_evidence_links",
    )
    soa_entry = models.ForeignKey(
        OrganizationControlApplicability,
        on_delete=models.PROTECT,
        related_name="evidence_links",
    )
    evidence_type = models.CharField(max_length=64)
    evidence_ref_id = models.CharField(max_length=128)
    evidence_sha256 = models.CharField(max_length=64, blank=True, default="")
    summary = models.CharField(max_length=500, blank=True, default="")
    collected_at = models.DateTimeField(default=timezone.now)
    expires_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "compliance_control_evidence_link"

    def clean(self) -> None:
        super().clean()
        if self.soa_entry_id is not None and self.organization_id is not None:
            if self.soa_entry.organization_id != self.organization_id:
                raise ValidationError({"soa_entry": "SoA entry must belong to the same organization."})

    def save(self, *args: Any, **kwargs: Any) -> None:
        self.clean()
        super().save(*args, **kwargs)

    @property
    def is_expired(self) -> bool:
        return self.expires_at is not None and timezone.now() >= self.expires_at


class ControlReviewRecord(UUIDTimestampedModel):
    """Periodic control assessment record."""

    organization = models.ForeignKey(
        "organizations.Organization",
        on_delete=models.PROTECT,
        related_name="control_reviews",
    )
    soa_entry = models.ForeignKey(
        OrganizationControlApplicability,
        on_delete=models.PROTECT,
        related_name="reviews",
    )
    reviewer = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="performed_control_reviews",
    )
    verdict = models.CharField(
        max_length=24,
        choices=[
            ("effective", "Effective"),
            ("partially_effective", "Partially Effective"),
            ("ineffective", "Ineffective"),
            ("insufficient_evidence", "Insufficient Evidence"),
        ],
    )
    notes = models.TextField()
    reviewed_at = models.DateTimeField(default=timezone.now)

    class Meta:
        db_table = "compliance_control_review"
        ordering = ["-reviewed_at"]

    def clean(self) -> None:
        super().clean()
        if self.soa_entry_id is not None and self.organization_id is not None:
            if self.soa_entry.organization_id != self.organization_id:
                raise ValidationError({"soa_entry": "SoA entry must belong to the same organization."})

    def save(self, *args: Any, **kwargs: Any) -> None:
        self.clean()
        super().save(*args, **kwargs)


class PersonalDataBreachRecord(UUIDTimestampedModel):
    """Conditional GDPR Art. 33(5) internal breach register + Art. 33/34 assessments.

    GDPR Art. 33 72-hour notification deadline is populated ONLY when personal-data
    breach, GDPR scope, and individual risk criteria are confirmed.
    """

    organization = models.ForeignKey(
        "organizations.Organization",
        on_delete=models.PROTECT,
        related_name="personal_data_breach_records",
    )
    incident = models.ForeignKey(
        "incidents.Incident",
        on_delete=models.PROTECT,
        related_name="breach_records",
    )
    # Nullable tri-state booleans: True=explicitly present, False=explicitly absent,
    # None=unassessed/unknown/insufficient evidence. Additive DDL preserves historical False rows.
    is_personal_data_breach = models.BooleanField(null=True, blank=True, default=None)
    gdpr_scope_applies = models.BooleanField(null=True, blank=True, default=None)
    risk_to_rights_and_freedoms = models.BooleanField(null=True, blank=True, default=None)
    high_risk_to_individuals = models.BooleanField(null=True, blank=True, default=None)
    awareness_at = models.DateTimeField(null=True, blank=True)
    art33_notification_deadline = models.DateTimeField(null=True, blank=True)
    art33_decision_rationale = models.TextField(blank=True, default="")
    supervisory_notice_status = models.CharField(
        max_length=24,
        choices=[
            ("not_required", "Not Required"),
            ("pending", "Pending Decision"),
            ("draft", "Draft"),
            ("submitted", "Submitted"),
        ],
        default="pending",
    )
    art34_data_subject_notice_status = models.CharField(
        max_length=24,
        choices=[
            ("not_required", "Not Required"),
            ("pending", "Pending Decision"),
            ("planned", "Planned"),
            ("sent", "Sent"),
        ],
        default="pending",
    )
    affected_data_summary = models.TextField(blank=True, default="")
    containment_and_remediation = models.TextField(blank=True, default="")
    assessed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="assessed_breach_records",
    )

    class Meta:
        db_table = "compliance_personal_data_breach"
        ordering = ["-created_at"]

    def clean(self) -> None:
        super().clean()
        if self.incident_id is not None and self.organization_id is not None:
            if self.incident.organization_id != self.organization_id:
                raise ValidationError({"incident": "Incident must belong to the same organization."})

    def save(self, *args: Any, **kwargs: Any) -> None:
        self.clean()
        deadline, _ = compute_conditional_gdpr_art33_deadline(
            is_personal_data_breach=self.is_personal_data_breach,
            gdpr_scope_applies=self.gdpr_scope_applies,
            risk_to_rights_and_freedoms=self.risk_to_rights_and_freedoms,
            awareness_at=self.awareness_at,
        )
        self.art33_notification_deadline = deadline
        super().save(*args, **kwargs)
