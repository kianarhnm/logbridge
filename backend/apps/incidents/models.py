"""Incident Management models: Incident, IncidentAlert, and IncidentTimelineEvent.

Design invariants:
- Incidents are distinct from Alert and LogEvent records and preserve full tenant
  and (Service, Environment) isolation.
- Active Incidents enforce database-level partial uniqueness on
  (organization, service, correlation_key) across OPEN, ACKNOWLEDGED, and
  INVESTIGATING states so concurrent alert correlations never duplicate active
  incidents and RESOLVED/CLOSED incidents are never silently reopened.
- IncidentTimelineEvent records are append-only and disallow secrets or raw
  telemetry payload keys.
- Hard deletion is blocked across Incident, IncidentAlert, and
  IncidentTimelineEvent.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from typing import Any

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q
from django.utils import timezone

from apps.core.models import UUIDTimestampedModel
from apps.monitoring.models import normalize_canonical_module_code
from apps.rbac.catalog import CanonicalModule
from apps.telemetry.models import LogEvent

_FORBIDDEN_TIMELINE_KEY_MARKERS = (
    "password",
    "secret",
    "token",
    "credential",
    "authorization",
    "cookie",
    "private_key",
    "raw_payload",
    "raw_record",
)


def compute_incident_correlation_key(
    *,
    organization_id: uuid.UUID,
    service_id: uuid.UUID,
    environment_id: uuid.UUID | None,
    rule_id: uuid.UUID | None,
    monitoring_module: str,
    alert_fingerprint: str,
) -> str:
    """Compute deterministic 64-char SHA-256 correlation key scoped to org/service/env/rule."""
    basis = {
        "v": 1,
        "org": str(organization_id),
        "svc": str(service_id),
        "env": str(environment_id) if environment_id is not None else "*",
        "rule": str(rule_id) if rule_id is not None else "",
        "module": monitoring_module,
        "alert_fp": alert_fingerprint,
    }
    canonical = json.dumps(basis, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _validate_timeline_metadata_safe(value: Any, path: str = "metadata") -> None:
    """Reject non-dict metadata or keys bearing secrets/raw telemetry payloads."""
    if not isinstance(value, dict):
        raise ValidationError({path: "Timeline metadata must be a JSON object."})
    for key, nested in value.items():
        lowered = str(key).strip().lower()
        if any(marker in lowered for marker in _FORBIDDEN_TIMELINE_KEY_MARKERS):
            raise ValidationError(
                {path: f"Forbidden sensitive metadata key '{key}' is not permitted."}
            )
        if lowered == "payload":
            raise ValidationError(
                {path: "Forbidden raw telemetry key 'payload' is not permitted in timeline metadata."}
            )
        if isinstance(nested, dict):
            _validate_timeline_metadata_safe(nested, path=f"{path}.{key}")


class IncidentQuerySet(models.QuerySet["Incident"]):
    """Prevent hard-deletion via bulk queryset .delete()."""

    def delete(self) -> tuple[int, dict[str, int]]:
        raise ValidationError(
            "Incidents cannot be hard-deleted; close the incident instead."
        )


class IncidentAlertQuerySet(models.QuerySet["IncidentAlert"]):
    """Prevent hard-deletion of alert correlation links via bulk queryset .delete()."""

    def delete(self) -> tuple[int, dict[str, int]]:
        raise ValidationError(
            "Incident alert links cannot be hard-deleted."
        )


class Incident(UUIDTimestampedModel):
    """Operational Incident scoped to one Organization, Service, and optional Environment."""

    class Status(models.TextChoices):
        OPEN = "open", "Open"
        ACKNOWLEDGED = "acknowledged", "Acknowledged"
        INVESTIGATING = "investigating", "Investigating"
        RESOLVED = "resolved", "Resolved"
        CLOSED = "closed", "Closed"

    class Priority(models.TextChoices):
        P1 = "P1", "P1 - Critical"
        P2 = "P2", "P2 - High"
        P3 = "P3", "P3 - Medium"
        P4 = "P4", "P4 - Low"

    class Category(models.TextChoices):
        OPERATIONAL = "operational", "Operational"
        SECURITY = "security", "Security"
        PRIVACY = "privacy", "Privacy"
        POLICY_VIOLATION = "policy_violation", "Policy Violation"
        COMPLIANCE = "compliance", "Compliance"
        HYBRID = "hybrid", "Hybrid"

    class SOCTier(models.TextChoices):
        UNASSIGNED = "unassigned", "Unassigned"
        L1 = "l1", "SOC L1"
        L2 = "l2", "SOC L2"
        L3 = "l3", "SOC L3"

    class ImpactLevel(models.TextChoices):
        NONE = "none", "None"
        LOW = "low", "Low"
        MEDIUM = "medium", "Medium"
        HIGH = "high", "High"
        CRITICAL = "critical", "Critical"

    class BreachAssessmentStatus(models.TextChoices):
        NOT_APPLICABLE = "not_applicable", "Not Applicable"
        PENDING_ASSESSMENT = "pending_assessment", "Pending Assessment"
        NOTIFIABLE = "notifiable", "Notifiable"
        NON_NOTIFIABLE = "non_notifiable", "Non-Notifiable"

    ACTIVE_STATUSES: tuple[str, ...] = (
        Status.OPEN,
        Status.ACKNOWLEDGED,
        Status.INVESTIGATING,
    )

    organization = models.ForeignKey(
        "organizations.Organization",
        on_delete=models.PROTECT,
        related_name="incidents",
    )
    service = models.ForeignKey(
        "services.Service",
        on_delete=models.PROTECT,
        related_name="incidents",
    )
    environment = models.ForeignKey(
        "services.Environment",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="incidents",
    )
    monitoring_module = models.CharField(
        max_length=32,
        choices=CanonicalModule.choices,
        default=CanonicalModule.SOFTWARE,
        db_index=True,
    )
    title = models.CharField(max_length=200)
    description = models.TextField(blank=True, default="")
    severity = models.CharField(
        max_length=16,
        choices=LogEvent.Severity.choices,
        default=LogEvent.Severity.ERROR,
        db_index=True,
    )
    priority = models.CharField(
        max_length=8,
        choices=Priority.choices,
        default=Priority.P2,
        db_index=True,
    )
    status = models.CharField(
        max_length=24,
        choices=Status.choices,
        default=Status.OPEN,
        db_index=True,
    )
    source_alert = models.ForeignKey(
        "alerts.Alert",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="sourced_incidents",
    )
    source_rule = models.ForeignKey(
        "alerts.AlertRule",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="incidents",
    )
    correlation_key = models.CharField(
        max_length=64,
        blank=True,
        default="",
        db_index=True,
    )
    occurrence_count = models.PositiveIntegerField(default=1)
    first_detected_at = models.DateTimeField(default=timezone.now, db_index=True)
    last_alert_at = models.DateTimeField(null=True, blank=True, db_index=True)

    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="created_incidents",
    )
    created_by_membership = models.ForeignKey(
        "organizations.OrganizationMembership",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="created_incidents",
    )
    assigned_to = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="assigned_incidents",
    )
    assigned_membership = models.ForeignKey(
        "organizations.OrganizationMembership",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="assigned_incidents",
    )

    acknowledged_at = models.DateTimeField(null=True, blank=True)
    acknowledged_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="acknowledged_incidents",
    )
    acknowledged_by_membership = models.ForeignKey(
        "organizations.OrganizationMembership",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="acknowledged_incidents",
    )

    investigating_started_at = models.DateTimeField(null=True, blank=True)
    investigating_started_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="investigated_incidents",
    )
    investigating_started_by_membership = models.ForeignKey(
        "organizations.OrganizationMembership",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="investigated_incidents",
    )

    resolved_at = models.DateTimeField(null=True, blank=True)
    resolved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="resolved_incidents",
    )
    resolved_by_membership = models.ForeignKey(
        "organizations.OrganizationMembership",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="resolved_incidents",
    )
    resolution_summary = models.TextField(blank=True, default="")

    closed_at = models.DateTimeField(null=True, blank=True)
    closed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="closed_incidents",
    )
    closed_by_membership = models.ForeignKey(
        "organizations.OrganizationMembership",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="closed_incidents",
    )

    # --- P1 SOC & Enterprise Incident Governance (all additive & backward-compatible) ---
    incident_category = models.CharField(
        max_length=32,
        choices=Category.choices,
        default=Category.OPERATIONAL,
        db_index=True,
    )
    secondary_categories = models.JSONField(default=list, blank=True)
    soc_tier = models.CharField(
        max_length=16,
        choices=SOCTier.choices,
        default=SOCTier.UNASSIGNED,
        db_index=True,
    )
    assigned_team_name = models.CharField(max_length=120, blank=True, default="")
    # CIA & business impact (optional so pure operational incidents are not forced)
    confidentiality_impact = models.CharField(max_length=16, choices=ImpactLevel.choices, blank=True, default="")
    integrity_impact = models.CharField(max_length=16, choices=ImpactLevel.choices, blank=True, default="")
    availability_impact = models.CharField(max_length=16, choices=ImpactLevel.choices, blank=True, default="")
    business_impact_summary = models.TextField(blank=True, default="")
    affected_stakeholders = models.CharField(max_length=500, blank=True, default="")
    financial_impact_band = models.CharField(max_length=64, blank=True, default="")
    regulatory_scope_flags = models.JSONField(default=list, blank=True)
    # Threat & risk assessment (optional)
    threat_category = models.CharField(max_length=120, blank=True, default="")
    attack_vector = models.CharField(max_length=120, blank=True, default="")
    ioc_summary = models.TextField(blank=True, default="")
    likelihood_score = models.PositiveSmallIntegerField(null=True, blank=True)
    risk_score = models.PositiveSmallIntegerField(null=True, blank=True)
    # Independent closure verification for critical / security / privacy / compliance incidents
    closure_verified_at = models.DateTimeField(null=True, blank=True)
    closure_verified_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="closure_verified_incidents",
    )
    closure_verification_rationale = models.TextField(blank=True, default="")
    # Conditional regulatory breach notification workflow (GDPR Art. 33 clock is NEVER universal)
    breach_assessment_status = models.CharField(
        max_length=24,
        choices=BreachAssessmentStatus.choices,
        default=BreachAssessmentStatus.NOT_APPLICABLE,
        db_index=True,
    )
    applicable_regulatory_regime = models.CharField(max_length=64, blank=True, default="")
    breach_awareness_at = models.DateTimeField(null=True, blank=True)
    statutory_deadline_at = models.DateTimeField(null=True, blank=True)

    objects = IncidentQuerySet.as_manager()

    class Meta:
        db_table = "incidents_incident"
        ordering = ["-created_at"]
        verbose_name = "Incident"
        verbose_name_plural = "Incidents"
        constraints = [
            models.UniqueConstraint(
                fields=["organization", "service", "correlation_key"],
                condition=Q(status__in=["open", "acknowledged", "investigating"])
                & ~Q(correlation_key=""),
                name="uniq_active_incident_correlation_key",
            ),
            models.CheckConstraint(
                condition=Q(
                    status__in=[
                        "open",
                        "acknowledged",
                        "investigating",
                        "resolved",
                        "closed",
                    ]
                ),
                name="chk_incident_valid_status",
            ),
            models.CheckConstraint(
                condition=Q(severity__in=["debug", "info", "warning", "error", "critical"]),
                name="chk_incident_valid_severity",
            ),
            models.CheckConstraint(
                condition=Q(priority__in=["P1", "P2", "P3", "P4"]),
                name="chk_incident_valid_priority",
            ),
            models.CheckConstraint(
                condition=Q(monitoring_module__in=CanonicalModule.values),
                name="chk_incident_canonical_mod",
            ),
            models.CheckConstraint(
                condition=Q(occurrence_count__gte=1),
                name="chk_incident_occurrence_gte_1",
            ),
            models.CheckConstraint(
                condition=~Q(status="resolved", resolved_at__isnull=True),
                name="chk_incident_resolved_ts",
            ),
            models.CheckConstraint(
                condition=~Q(status="closed", closed_at__isnull=True),
                name="chk_incident_closed_ts",
            ),
            models.CheckConstraint(
                condition=~Q(assigned_to__isnull=False, assigned_membership__isnull=True),
                name="chk_incident_assignee_pair",
            ),
        ]
        indexes = [
            models.Index(
                fields=["organization", "status", "-created_at"],
                name="idx_incident_org_status_ts",
            ),
            models.Index(
                fields=["organization", "service", "-created_at"],
                name="idx_incident_org_svc_ts",
            ),
            models.Index(
                fields=["organization", "severity", "status"],
                name="idx_incident_org_sev_st",
            ),
            models.Index(
                fields=["organization", "priority", "status"],
                name="idx_incident_org_pri_st",
            ),
            models.Index(
                fields=["organization", "assigned_to", "status"],
                name="idx_incident_org_asgn_st",
            ),
        ]

    @property
    def is_active(self) -> bool:
        """Return True when incident is OPEN, ACKNOWLEDGED, or INVESTIGATING."""
        return self.status in self.ACTIVE_STATUSES

    def _validate_membership_pair(
        self,
        *,
        field_name: str,
        membership: Any,
        user_id: Any,
    ) -> None:
        if membership is None:
            return
        if self.organization_id is not None and membership.organization_id != self.organization_id:
            raise ValidationError(
                {field_name: "Membership must belong to the same organization."}
            )
        if user_id is not None and membership.user_id != user_id:
            raise ValidationError(
                {field_name: "Membership must belong to the corresponding user."}
            )

    def clean(self) -> None:
        super().clean()
        self.title = (self.title or "").strip()
        if not self.title:
            raise ValidationError({"title": "Incident title cannot be blank."})

        self.monitoring_module = normalize_canonical_module_code(self.monitoring_module)

        if self.severity not in LogEvent.Severity.values:
            raise ValidationError({"severity": f"Unsupported severity '{self.severity}'."})
        if self.priority not in self.Priority.values:
            raise ValidationError({"priority": f"Unsupported priority '{self.priority}'."})
        if self.status not in self.Status.values:
            raise ValidationError({"status": f"Unsupported incident status '{self.status}'."})
        if self.incident_category not in self.Category.values:
            raise ValidationError(
                {"incident_category": f"Unsupported incident_category '{self.incident_category}'."}
            )
        if self.soc_tier not in self.SOCTier.values:
            raise ValidationError({"soc_tier": f"Unsupported soc_tier '{self.soc_tier}'."})
        if self.breach_assessment_status not in self.BreachAssessmentStatus.values:
            raise ValidationError(
                {"breach_assessment_status": f"Unsupported breach_assessment_status '{self.breach_assessment_status}'."}
            )
        if self.likelihood_score is not None and not (1 <= int(self.likelihood_score) <= 5):
            raise ValidationError({"likelihood_score": "likelihood_score must be between 1 and 5."})
        if self.risk_score is not None and not (1 <= int(self.risk_score) <= 25):
            raise ValidationError({"risk_score": "risk_score must be between 1 and 25."})
        if (
            self.closure_verified_by_id is not None
            and self.resolved_by_id is not None
            and self.closure_verified_by_id == self.resolved_by_id
            and (
                self.priority == self.Priority.P1
                or self.incident_category
                in {
                    self.Category.SECURITY,
                    self.Category.PRIVACY,
                    self.Category.COMPLIANCE,
                    self.Category.HYBRID,
                }
            )
        ):
            raise ValidationError(
                {
                    "closure_verified_by": (
                        "Independent closure verification required: resolver cannot verify their own closure."
                    )
                }
            )
        if self.occurrence_count < 1:
            raise ValidationError(
                {"occurrence_count": "Incident occurrence_count must be >= 1."}
            )
        if self.correlation_key and len(self.correlation_key) != 64:
            raise ValidationError(
                {"correlation_key": "Correlation key must be empty or a 64-character SHA-256 hex digest."}
            )

        if self.service_id is not None and self.organization_id is not None:
            if self.service.organization_id != self.organization_id:
                raise ValidationError(
                    {"service": "Incident service must belong to the same organization."}
                )

        if self.environment_id is not None and self.service_id is not None:
            if self.environment.service_id != self.service_id:
                raise ValidationError(
                    {"environment": "Incident environment must belong to the target service."}
                )

        if self.source_alert_id is not None:
            if self.organization_id is not None and self.source_alert.organization_id != self.organization_id:
                raise ValidationError(
                    {"source_alert": "Source alert must belong to the same organization."}
                )
            if self.service_id is not None and self.source_alert.service_id != self.service_id:
                raise ValidationError(
                    {"source_alert": "Source alert must belong to the same service."}
                )
            if (
                self.environment_id is not None
                and self.source_alert.environment_id is not None
                and self.source_alert.environment_id != self.environment_id
            ):
                raise ValidationError(
                    {"source_alert": "Source alert environment must match incident environment."}
                )

        if self.source_rule_id is not None:
            if self.organization_id is not None and self.source_rule.organization_id != self.organization_id:
                raise ValidationError(
                    {"source_rule": "Source rule must belong to the same organization."}
                )
            if self.service_id is not None and self.source_rule.service_id != self.service_id:
                raise ValidationError(
                    {"source_rule": "Source rule must belong to the same service."}
                )

        if (self.assigned_to_id is None) != (self.assigned_membership_id is None):
            raise ValidationError(
                {"assigned_membership": "assigned_to and assigned_membership must both be set or both null."}
            )

        for field_name, membership, user_id in (
            ("created_by_membership", self.created_by_membership, self.created_by_id),
            ("assigned_membership", self.assigned_membership, self.assigned_to_id),
            ("acknowledged_by_membership", self.acknowledged_by_membership, self.acknowledged_by_id),
            (
                "investigating_started_by_membership",
                self.investigating_started_by_membership,
                self.investigating_started_by_id,
            ),
            ("resolved_by_membership", self.resolved_by_membership, self.resolved_by_id),
            ("closed_by_membership", self.closed_by_membership, self.closed_by_id),
        ):
            self._validate_membership_pair(
                field_name=field_name,
                membership=membership,
                user_id=user_id,
            )

        self.resolution_summary = (self.resolution_summary or "").strip()
        if self.status == self.Status.RESOLVED:
            if self.resolved_at is None:
                raise ValidationError({"resolved_at": "Resolved incidents require resolved_at."})
            if not self.resolution_summary:
                raise ValidationError(
                    {"resolution_summary": "Resolving an incident requires a resolution_summary."}
                )
        if self.status == self.Status.CLOSED:
            if self.closed_at is None:
                raise ValidationError({"closed_at": "Closed incidents require closed_at."})
            if self.resolved_at is None:
                raise ValidationError(
                    {"resolved_at": "Closed incidents must have been resolved first."}
                )
            if not self.resolution_summary:
                raise ValidationError(
                    {"resolution_summary": "Closed incidents require a resolution_summary."}
                )

    def save(self, *args: Any, **kwargs: Any) -> None:
        self.clean()
        super().save(*args, **kwargs)

    def delete(self, *args: Any, **kwargs: Any) -> tuple[int, dict[str, int]]:
        raise ValidationError(
            "Incidents cannot be hard-deleted; close the incident instead."
        )

    def __str__(self) -> str:
        return f"{self.organization.slug}:{self.service.slug} [{self.status}] {self.title}"


class IncidentAlert(UUIDTimestampedModel):
    """Explicit correlation link connecting an Incident and a detected Alert."""

    organization = models.ForeignKey(
        "organizations.Organization",
        on_delete=models.PROTECT,
        related_name="incident_alert_links",
    )
    incident = models.ForeignKey(
        Incident,
        on_delete=models.PROTECT,
        related_name="alert_links",
    )
    alert = models.ForeignKey(
        "alerts.Alert",
        on_delete=models.PROTECT,
        related_name="incident_links",
    )
    correlated_at = models.DateTimeField(default=timezone.now, db_index=True)
    is_primary = models.BooleanField(default=False)
    last_correlated_occurrence_count = models.PositiveIntegerField(default=1)

    objects = IncidentAlertQuerySet.as_manager()

    class Meta:
        db_table = "incidents_incident_alert"
        ordering = ["-correlated_at", "-created_at"]
        verbose_name = "Incident Alert Link"
        verbose_name_plural = "Incident Alert Links"
        constraints = [
            models.UniqueConstraint(
                fields=["incident", "alert"],
                name="uniq_incident_alert_link",
            ),
            models.CheckConstraint(
                condition=Q(last_correlated_occurrence_count__gte=1),
                name="chk_inc_alert_occ_gte_1",
            ),
        ]
        indexes = [
            models.Index(
                fields=["organization", "incident", "-correlated_at"],
                name="idx_inc_alert_inc_ts",
            ),
            models.Index(
                fields=["organization", "alert", "-correlated_at"],
                name="idx_inc_alert_alert_ts",
            ),
        ]

    def clean(self) -> None:
        super().clean()
        if self.last_correlated_occurrence_count < 1:
            raise ValidationError(
                {"last_correlated_occurrence_count": "Occurrence count must be >= 1."}
            )
        if self.incident_id is not None and self.organization_id is not None:
            if self.incident.organization_id != self.organization_id:
                raise ValidationError(
                    {"incident": "Incident must belong to the same organization."}
                )
        if self.alert_id is not None and self.organization_id is not None:
            if self.alert.organization_id != self.organization_id:
                raise ValidationError(
                    {"alert": "Alert must belong to the same organization."}
                )
        if self.incident_id is not None and self.alert_id is not None:
            if self.incident.service_id != self.alert.service_id:
                raise ValidationError(
                    {"alert": "Alert and Incident must belong to the same service."}
                )
            if (
                self.incident.environment_id is not None
                and self.alert.environment_id is not None
                and self.incident.environment_id != self.alert.environment_id
            ):
                raise ValidationError(
                    {"alert": "Alert and Incident environments must match."}
                )

    def save(self, *args: Any, **kwargs: Any) -> None:
        self.clean()
        super().save(*args, **kwargs)

    def delete(self, *args: Any, **kwargs: Any) -> tuple[int, dict[str, int]]:
        raise ValidationError(
            "Incident alert links cannot be hard-deleted."
        )

    def __str__(self) -> str:
        return f"incident({self.incident_id}) <-> alert({self.alert_id})"


class IncidentTimelineEventQuerySet(models.QuerySet["IncidentTimelineEvent"]):
    """Enforce append-only immutability on queryset mutations."""

    def update(self, **kwargs: Any) -> int:
        raise ValidationError(
            "IncidentTimelineEvent records are append-only and cannot be modified."
        )

    def delete(self) -> tuple[int, dict[str, int]]:
        raise ValidationError(
            "IncidentTimelineEvent records are append-only and cannot be deleted."
        )


class IncidentTimelineEvent(UUIDTimestampedModel):
    """Persistent chronological append-only audit timeline for an Incident."""

    class EventType(models.TextChoices):
        INCIDENT_CREATED = "incident_created", "Incident Created"
        STATUS_CHANGED = "status_changed", "Status Changed"
        SEVERITY_CHANGED = "severity_changed", "Severity Changed"
        PRIORITY_CHANGED = "priority_changed", "Priority Changed"
        ASSIGNMENT_CHANGED = "assignment_changed", "Assignment Changed"
        ALERT_CORRELATED = "alert_correlated", "Alert Correlated"
        CORRELATION_UPDATED = "correlation_updated", "Correlation Updated"
        ROOT_CAUSE_DECISION = "root_cause_decision", "Root Cause Decision"
        AFFECTED_SERVICE_UPDATED = "affected_service_updated", "Affected Service Updated"
        POSTMORTEM_UPDATED = "postmortem_updated", "Post-Incident Review Updated"
        EVIDENCE_ATTACHED = "evidence_attached", "Evidence Attached"
        EVIDENCE_REMOVED = "evidence_removed", "Evidence Removed"
        ACTION_ITEM_CREATED = "action_item_created", "Action Item Created"
        ACTION_ITEM_UPDATED = "action_item_updated", "Action Item Updated"
        ACTION_ITEM_ASSIGNED = "action_item_assigned", "Action Item Assigned"
        ACTION_ITEM_STATUS_CHANGED = "action_item_status_changed", "Action Item Status Changed"
        ACTION_ITEM_COMPLETED = "action_item_completed", "Action Item Completed"
        ACTION_ITEM_VERIFIED = "action_item_verified", "Action Item Verified"
        ACTION_ITEM_VERIFICATION_FAILED = (
            "action_item_verification_failed",
            "Action Item Verification Failed",
        )
        ACTION_ITEM_REOPENED = "action_item_reopened", "Action Item Reopened"
        ACTION_ITEM_CANCELLED = "action_item_cancelled", "Action Item Cancelled"
        NOTE_ADDED = "note_added", "Note Added"
        RESOLUTION_RECORDED = "resolution_recorded", "Resolution Recorded"
        INCIDENT_CLOSED = "incident_closed", "Incident Closed"

    organization = models.ForeignKey(
        "organizations.Organization",
        on_delete=models.PROTECT,
        related_name="incident_timeline_events",
    )
    incident = models.ForeignKey(
        Incident,
        on_delete=models.PROTECT,
        related_name="timeline_events",
    )
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="incident_timeline_events",
    )
    actor_membership = models.ForeignKey(
        "organizations.OrganizationMembership",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="incident_timeline_events",
    )
    event_type = models.CharField(
        max_length=32,
        choices=EventType.choices,
        db_index=True,
    )
    summary = models.CharField(max_length=500)
    metadata = models.JSONField(default=dict, blank=True)
    occurred_at = models.DateTimeField(default=timezone.now, db_index=True)

    objects = IncidentTimelineEventQuerySet.as_manager()

    class Meta:
        db_table = "incidents_timeline_event"
        ordering = ["occurred_at", "created_at", "id"]
        verbose_name = "Incident Timeline Event"
        verbose_name_plural = "Incident Timeline Events"
        constraints = [
            models.CheckConstraint(
                condition=Q(
                    event_type__in=[
                        "incident_created",
                        "status_changed",
                        "severity_changed",
                        "priority_changed",
                        "assignment_changed",
                        "alert_correlated",
                        "correlation_updated",
                        "root_cause_decision",
                        "affected_service_updated",
                        "postmortem_updated",
                        "evidence_attached",
                        "evidence_removed",
                        "action_item_created",
                        "action_item_updated",
                        "action_item_assigned",
                        "action_item_status_changed",
                        "action_item_completed",
                        "action_item_verified",
                        "action_item_verification_failed",
                        "action_item_reopened",
                        "action_item_cancelled",
                        "note_added",
                        "resolution_recorded",
                        "incident_closed",
                    ]
                ),
                name="chk_inc_timeline_valid_type",
            ),
        ]
        indexes = [
            models.Index(
                fields=["incident", "occurred_at", "created_at"],
                name="idx_inc_timeline_inc_ts",
            ),
        ]

    def clean(self) -> None:
        super().clean()
        self.summary = (self.summary or "").strip()
        if not self.summary:
            raise ValidationError({"summary": "Timeline event summary cannot be blank."})
        if self.event_type not in self.EventType.values:
            raise ValidationError({"event_type": f"Unsupported timeline event type '{self.event_type}'."})
        if self.metadata is None:
            self.metadata = {}
        _validate_timeline_metadata_safe(self.metadata)

        if self.incident_id is not None and self.organization_id is not None:
            if self.incident.organization_id != self.organization_id:
                raise ValidationError(
                    {"incident": "Timeline event organization must match incident organization."}
                )
        if self.actor_membership_id is not None:
            if (
                self.organization_id is not None
                and self.actor_membership.organization_id != self.organization_id
            ):
                raise ValidationError(
                    {"actor_membership": "Actor membership must belong to the same organization."}
                )
            if self.actor_id is not None and self.actor_membership.user_id != self.actor_id:
                raise ValidationError(
                    {"actor_membership": "Actor membership must match the actor user."}
                )

    def save(self, *args: Any, **kwargs: Any) -> None:
        if not self._state.adding:
            raise ValidationError(
                "IncidentTimelineEvent records are append-only and cannot be modified."
            )
        self.clean()
        super().save(*args, **kwargs)

    def delete(self, *args: Any, **kwargs: Any) -> tuple[int, dict[str, int]]:
        raise ValidationError(
            "IncidentTimelineEvent records are append-only and cannot be deleted."
        )

    def __str__(self) -> str:
        return f"{self.incident_id} [{self.event_type}] {self.summary}"


class IncidentCorrelationLinkQuerySet(models.QuerySet["IncidentCorrelationLink"]):
    """Prevent hard-deletion of correlation links via bulk queryset .delete()."""

    def delete(self) -> tuple[int, dict[str, int]]:
        raise ValidationError(
            "Incident correlation links cannot be hard-deleted; mark superseded or rejected instead."
        )


class IncidentCorrelationLink(UUIDTimestampedModel):
    """Evidence-backed correlation edge between an Incident and a related Alert or Incident."""

    class LinkCategory(models.TextChoices):
        TOPOLOGY_CASCADE = "topology_cascade", "Topology Cascade"
        DUPLICATE_CANDIDATE = "duplicate_candidate", "Duplicate Incident Candidate"
        SHARED_ROOT_CAUSE = "shared_root_cause", "Shared Root Cause"
        SAME_SERVICE_SIGNAL = "same_service_signal", "Same Service Signal"
        MANUAL_LINK = "manual_link", "Manual Correlation Link"

    class RelationshipDirection(models.TextChoices):
        UPSTREAM = "upstream", "Upstream"
        DOWNSTREAM = "downstream", "Downstream"
        PEER = "peer", "Peer"
        DUPLICATE = "duplicate", "Duplicate"
        SAME_SERVICE = "same_service", "Same Service"

    class ConfidenceLevel(models.TextChoices):
        HIGH = "high", "High"
        MEDIUM = "medium", "Medium"
        LOW = "low", "Low"

    class EvidenceClassification(models.TextChoices):
        OBSERVED_FACT = "observed_fact", "Observed Fact"
        INFERRED_RELATIONSHIP = "inferred_relationship", "Inferred Relationship"
        OPERATOR_CONFIRMED = "operator_confirmed", "Operator Confirmed"

    class Status(models.TextChoices):
        ACTIVE = "active", "Active"
        ACCEPTED = "accepted", "Accepted"
        REJECTED = "rejected", "Rejected"
        SUPERSEDED = "superseded", "Superseded"

    organization = models.ForeignKey(
        "organizations.Organization",
        on_delete=models.PROTECT,
        related_name="incident_correlation_links",
    )
    incident = models.ForeignKey(
        Incident,
        on_delete=models.PROTECT,
        related_name="correlation_links",
    )
    related_alert = models.ForeignKey(
        "alerts.Alert",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="incident_correlation_links",
    )
    related_incident = models.ForeignKey(
        Incident,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="inbound_correlation_links",
    )
    link_category = models.CharField(
        max_length=32,
        choices=LinkCategory.choices,
        db_index=True,
    )
    relationship_direction = models.CharField(
        max_length=24,
        choices=RelationshipDirection.choices,
        db_index=True,
    )
    correlation_rule_key = models.CharField(max_length=64, db_index=True)
    correlation_score = models.FloatField(default=0.5)
    confidence_level = models.CharField(
        max_length=16,
        choices=ConfidenceLevel.choices,
        default=ConfidenceLevel.MEDIUM,
        db_index=True,
    )
    evidence_classification = models.CharField(
        max_length=24,
        choices=EvidenceClassification.choices,
        default=EvidenceClassification.INFERRED_RELATIONSHIP,
    )
    status = models.CharField(
        max_length=16,
        choices=Status.choices,
        default=Status.ACTIVE,
        db_index=True,
    )
    evidence_summary = models.JSONField(default=dict, blank=True)
    detected_at = models.DateTimeField(default=timezone.now, db_index=True)
    last_evaluated_at = models.DateTimeField(default=timezone.now, db_index=True)
    evaluation_version = models.PositiveIntegerField(default=1)

    objects = IncidentCorrelationLinkQuerySet.as_manager()

    class Meta:
        db_table = "incidents_correlation_link"
        ordering = ["-correlation_score", "-detected_at"]
        verbose_name = "Incident Correlation Link"
        verbose_name_plural = "Incident Correlation Links"
        constraints = [
            models.UniqueConstraint(
                fields=["incident", "related_alert"],
                condition=Q(related_alert__isnull=False),
                name="uniq_inc_corr_inc_alert",
            ),
            models.UniqueConstraint(
                fields=["incident", "related_incident"],
                condition=Q(related_incident__isnull=False),
                name="uniq_inc_corr_inc_rel_inc",
            ),
            models.CheckConstraint(
                condition=Q(related_alert__isnull=False) | Q(related_incident__isnull=False),
                name="chk_inc_corr_target_present",
            ),
            models.CheckConstraint(
                condition=Q(related_incident__isnull=True)
                | ~Q(incident=models.F("related_incident")),
                name="chk_inc_corr_no_self_inc",
            ),
            models.CheckConstraint(
                condition=Q(correlation_score__gte=0.0) & Q(correlation_score__lte=1.0),
                name="chk_inc_corr_score_bounds",
            ),
            models.CheckConstraint(
                condition=Q(evaluation_version__gte=1),
                name="chk_inc_corr_eval_ver_gte_1",
            ),
            models.CheckConstraint(
                condition=Q(
                    link_category__in=[
                        "topology_cascade",
                        "duplicate_candidate",
                        "shared_root_cause",
                        "same_service_signal",
                        "manual_link",
                    ]
                ),
                name="chk_inc_corr_valid_category",
            ),
            models.CheckConstraint(
                condition=Q(
                    relationship_direction__in=[
                        "upstream",
                        "downstream",
                        "peer",
                        "duplicate",
                        "same_service",
                    ]
                ),
                name="chk_inc_corr_valid_dir",
            ),
            models.CheckConstraint(
                condition=Q(confidence_level__in=["high", "medium", "low"]),
                name="chk_inc_corr_valid_conf",
            ),
            models.CheckConstraint(
                condition=Q(
                    evidence_classification__in=[
                        "observed_fact",
                        "inferred_relationship",
                        "operator_confirmed",
                    ]
                ),
                name="chk_inc_corr_valid_cls",
            ),
            models.CheckConstraint(
                condition=Q(status__in=["active", "accepted", "rejected", "superseded"]),
                name="chk_inc_corr_valid_status",
            ),
        ]
        indexes = [
            models.Index(
                fields=["incident", "status", "-correlation_score"],
                name="idx_inc_corr_inc_st_score",
            ),
            models.Index(
                fields=["organization", "-detected_at"],
                name="idx_inc_corr_org_det",
            ),
        ]

    def clean(self) -> None:
        super().clean()
        self.correlation_rule_key = (self.correlation_rule_key or "").strip()
        if not self.correlation_rule_key:
            raise ValidationError({"correlation_rule_key": "Correlation rule key cannot be blank."})
        if self.related_alert_id is None and self.related_incident_id is None:
            raise ValidationError(
                {"related_alert": "Correlation link requires a related_alert or related_incident."}
            )
        if self.related_incident_id is not None and self.related_incident_id == self.incident_id:
            raise ValidationError(
                {"related_incident": "An incident cannot be correlated with itself."}
            )
        if self.correlation_score < 0.0 or self.correlation_score > 1.0:
            raise ValidationError(
                {"correlation_score": "correlation_score must be between 0.0 and 1.0."}
            )
        if self.evaluation_version < 1:
            raise ValidationError({"evaluation_version": "evaluation_version must be >= 1."})
        if self.incident_id is not None and self.organization_id is not None:
            if self.incident.organization_id != self.organization_id:
                raise ValidationError({"incident": "Incident must belong to the same organization."})
        if self.related_alert_id is not None and self.organization_id is not None:
            if self.related_alert.organization_id != self.organization_id:
                raise ValidationError({"related_alert": "Related alert must belong to the same organization."})
        if self.related_incident_id is not None and self.organization_id is not None:
            if self.related_incident.organization_id != self.organization_id:
                raise ValidationError({"related_incident": "Related incident must belong to the same organization."})
        if self.evidence_summary is None:
            self.evidence_summary = {}
        _validate_timeline_metadata_safe(self.evidence_summary, path="evidence_summary")

    def save(self, *args: Any, **kwargs: Any) -> None:
        self.clean()
        super().save(*args, **kwargs)

    def delete(self, *args: Any, **kwargs: Any) -> tuple[int, dict[str, int]]:
        raise ValidationError(
            "Incident correlation links cannot be hard-deleted."
        )

    def __str__(self) -> str:
        return f"corr({self.incident_id} -> alert={self.related_alert_id} inc={self.related_incident_id})"


class IncidentRootCauseAssessmentQuerySet(models.QuerySet["IncidentRootCauseAssessment"]):
    """Prevent hard-deletion of root cause assessment history."""

    def delete(self) -> tuple[int, dict[str, int]]:
        raise ValidationError(
            "Root cause assessments cannot be hard-deleted; preserve assessment history."
        )


class IncidentRootCauseAssessment(UUIDTimestampedModel):
    """Versioned deterministic Root Cause Analysis snapshot for an Incident."""

    class ConfidenceLevel(models.TextChoices):
        HIGH = "high", "High"
        MEDIUM = "medium", "Medium"
        LOW = "low", "Low"
        INSUFFICIENT = "insufficient", "Insufficient Telemetry"

    organization = models.ForeignKey(
        "organizations.Organization",
        on_delete=models.PROTECT,
        related_name="incident_rca_assessments",
    )
    incident = models.ForeignKey(
        Incident,
        on_delete=models.PROTECT,
        related_name="rca_assessments",
    )
    assessment_version = models.PositiveIntegerField(default=1)
    trigger_reason = models.CharField(max_length=64, default="manual_evaluation")
    window_minutes = models.PositiveIntegerField(default=30)
    top_candidate_service = models.ForeignKey(
        "services.Service",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="top_rca_assessments",
    )
    top_confidence_score = models.FloatField(null=True, blank=True)
    top_confidence_level = models.CharField(
        max_length=16,
        choices=ConfidenceLevel.choices,
        default=ConfidenceLevel.INSUFFICIENT,
        db_index=True,
    )
    is_latest = models.BooleanField(default=True, db_index=True)
    assessment_payload = models.JSONField(default=dict, blank=True)
    evaluated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="evaluated_rca_assessments",
    )
    evaluated_at = models.DateTimeField(default=timezone.now, db_index=True)

    objects = IncidentRootCauseAssessmentQuerySet.as_manager()

    class Meta:
        db_table = "incidents_rca_assessment"
        ordering = ["-assessment_version", "-evaluated_at"]
        verbose_name = "Incident Root Cause Assessment"
        verbose_name_plural = "Incident Root Cause Assessments"
        constraints = [
            models.UniqueConstraint(
                fields=["incident", "assessment_version"],
                name="uniq_inc_rca_inc_ver",
            ),
            models.UniqueConstraint(
                fields=["incident"],
                condition=Q(is_latest=True),
                name="uniq_inc_rca_latest",
            ),
            models.CheckConstraint(
                condition=Q(assessment_version__gte=1),
                name="chk_inc_rca_ver_gte_1",
            ),
            models.CheckConstraint(
                condition=Q(window_minutes__gte=5) & Q(window_minutes__lte=240),
                name="chk_inc_rca_window_bounds",
            ),
            models.CheckConstraint(
                condition=Q(top_confidence_score__isnull=True)
                | (Q(top_confidence_score__gte=0.0) & Q(top_confidence_score__lte=1.0)),
                name="chk_inc_rca_conf_bounds",
            ),
            models.CheckConstraint(
                condition=Q(
                    top_confidence_level__in=["high", "medium", "low", "insufficient"]
                ),
                name="chk_inc_rca_valid_conf_lvl",
            ),
        ]
        indexes = [
            models.Index(
                fields=["incident", "-evaluated_at"],
                name="idx_inc_rca_inc_eval",
            ),
            models.Index(
                fields=["organization", "-evaluated_at"],
                name="idx_inc_rca_org_eval",
            ),
        ]

    def clean(self) -> None:
        super().clean()
        self.trigger_reason = (self.trigger_reason or "").strip() or "manual_evaluation"
        if self.assessment_version < 1:
            raise ValidationError({"assessment_version": "assessment_version must be >= 1."})
        if self.window_minutes < 5 or self.window_minutes > 240:
            raise ValidationError({"window_minutes": "window_minutes must be between 5 and 240."})
        if self.top_confidence_score is not None and (
            self.top_confidence_score < 0.0 or self.top_confidence_score > 1.0
        ):
            raise ValidationError(
                {"top_confidence_score": "top_confidence_score must be between 0.0 and 1.0."}
            )
        if self.incident_id is not None and self.organization_id is not None:
            if self.incident.organization_id != self.organization_id:
                raise ValidationError({"incident": "Assessment incident must belong to the same organization."})
        if self.top_candidate_service_id is not None and self.organization_id is not None:
            if self.top_candidate_service.organization_id != self.organization_id:
                raise ValidationError({"top_candidate_service": "Candidate service must belong to the same organization."})
        if self.assessment_payload is None:
            self.assessment_payload = {}
        _validate_timeline_metadata_safe(self.assessment_payload, path="assessment_payload")

    def save(self, *args: Any, **kwargs: Any) -> None:
        self.clean()
        super().save(*args, **kwargs)

    def delete(self, *args: Any, **kwargs: Any) -> tuple[int, dict[str, int]]:
        raise ValidationError("Root cause assessments cannot be hard-deleted.")

    def __str__(self) -> str:
        return f"rca({self.incident_id} v{self.assessment_version} [{self.top_confidence_level}])"


class IncidentCorrelationDecisionQuerySet(models.QuerySet["IncidentCorrelationDecision"]):
    """Enforce append-only immutability for operator correlation & RCA decisions."""

    def update(self, **kwargs: Any) -> int:
        raise ValidationError(
            "IncidentCorrelationDecision records are append-only and cannot be modified."
        )

    def delete(self) -> tuple[int, dict[str, int]]:
        raise ValidationError(
            "IncidentCorrelationDecision records are append-only and cannot be deleted."
        )


class IncidentCorrelationDecision(UUIDTimestampedModel):
    """Append-only auditable operator decision on RCA candidates, correlation links, or duplicates."""

    class TargetType(models.TextChoices):
        ROOT_CAUSE_CANDIDATE = "root_cause_candidate", "Root Cause Candidate"
        CORRELATION_LINK = "correlation_link", "Correlation Link"
        DUPLICATE_INCIDENT = "duplicate_incident", "Duplicate Incident"

    class DecisionType(models.TextChoices):
        CONFIRMED = "confirmed", "Confirmed"
        REJECTED = "rejected", "Rejected"
        ACCEPTED = "accepted", "Accepted"
        DISMISSED = "dismissed", "Dismissed"

    organization = models.ForeignKey(
        "organizations.Organization",
        on_delete=models.PROTECT,
        related_name="incident_correlation_decisions",
    )
    incident = models.ForeignKey(
        Incident,
        on_delete=models.PROTECT,
        related_name="correlation_decisions",
    )
    target_type = models.CharField(
        max_length=32,
        choices=TargetType.choices,
        db_index=True,
    )
    candidate_service = models.ForeignKey(
        "services.Service",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="incident_rca_decisions",
    )
    correlation_link = models.ForeignKey(
        IncidentCorrelationLink,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="operator_decisions",
    )
    related_incident = models.ForeignKey(
        Incident,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="duplicate_operator_decisions",
    )
    decision = models.CharField(
        max_length=24,
        choices=DecisionType.choices,
        db_index=True,
    )
    reason = models.TextField(blank=True, default="")
    evidence_snapshot = models.JSONField(default=dict, blank=True)
    decided_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="incident_correlation_decisions",
    )
    decided_by_membership = models.ForeignKey(
        "organizations.OrganizationMembership",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="incident_correlation_decisions",
    )
    decided_at = models.DateTimeField(default=timezone.now, db_index=True)

    objects = IncidentCorrelationDecisionQuerySet.as_manager()

    class Meta:
        db_table = "incidents_correlation_decision"
        ordering = ["-decided_at", "-created_at"]
        verbose_name = "Incident Correlation Decision"
        verbose_name_plural = "Incident Correlation Decisions"
        constraints = [
            models.CheckConstraint(
                condition=Q(
                    target_type__in=[
                        "root_cause_candidate",
                        "correlation_link",
                        "duplicate_incident",
                    ]
                ),
                name="chk_inc_dec_valid_target",
            ),
            models.CheckConstraint(
                condition=Q(decision__in=["confirmed", "rejected", "accepted", "dismissed"]),
                name="chk_inc_dec_valid_type",
            ),
            models.CheckConstraint(
                condition=Q(candidate_service__isnull=False)
                | Q(correlation_link__isnull=False)
                | Q(related_incident__isnull=False),
                name="chk_inc_dec_has_target",
            ),
        ]
        indexes = [
            models.Index(
                fields=["incident", "-decided_at", "-created_at"],
                name="idx_inc_dec_inc_ts",
            ),
            models.Index(
                fields=["organization", "-decided_at"],
                name="idx_inc_dec_org_ts",
            ),
        ]

    def clean(self) -> None:
        super().clean()
        self.reason = (self.reason or "").strip()
        if self.target_type not in self.TargetType.values:
            raise ValidationError({"target_type": f"Unsupported target_type '{self.target_type}'."})
        if self.decision not in self.DecisionType.values:
            raise ValidationError({"decision": f"Unsupported decision '{self.decision}'."})
        if (
            self.candidate_service_id is None
            and self.correlation_link_id is None
            and self.related_incident_id is None
        ):
            raise ValidationError({"target_type": "A decision target reference is required."})
        if self.incident_id is not None and self.organization_id is not None:
            if self.incident.organization_id != self.organization_id:
                raise ValidationError({"incident": "Decision incident must belong to the same organization."})
        if self.candidate_service_id is not None and self.organization_id is not None:
            if self.candidate_service.organization_id != self.organization_id:
                raise ValidationError({"candidate_service": "Candidate service must belong to the same organization."})
        if self.correlation_link_id is not None and self.incident_id is not None:
            if self.correlation_link.incident_id != self.incident_id:
                raise ValidationError({"correlation_link": "Correlation link must belong to this incident."})
        if self.related_incident_id is not None:
            if self.related_incident_id == self.incident_id:
                raise ValidationError({"related_incident": "Related incident cannot be the focal incident itself."})
            if self.organization_id is not None and self.related_incident.organization_id != self.organization_id:
                raise ValidationError({"related_incident": "Related incident must belong to the same organization."})
        if self.decided_by_membership_id is not None:
            if self.organization_id is not None and self.decided_by_membership.organization_id != self.organization_id:
                raise ValidationError({"decided_by_membership": "Actor membership must belong to the same organization."})
            if self.decided_by_id is not None and self.decided_by_membership.user_id != self.decided_by_id:
                raise ValidationError({"decided_by_membership": "Actor membership must match decided_by user."})
        if self.evidence_snapshot is None:
            self.evidence_snapshot = {}
        _validate_timeline_metadata_safe(self.evidence_snapshot, path="evidence_snapshot")

    def save(self, *args: Any, **kwargs: Any) -> None:
        if not self._state.adding:
            raise ValidationError(
                "IncidentCorrelationDecision records are append-only and cannot be modified."
            )
        self.clean()
        super().save(*args, **kwargs)

    def delete(self, *args: Any, **kwargs: Any) -> tuple[int, dict[str, int]]:
        raise ValidationError(
            "IncidentCorrelationDecision records are append-only and cannot be deleted."
        )

    def __str__(self) -> str:
        return f"decision({self.incident_id} {self.target_type}:{self.decision})"


class IncidentAffectedService(UUIDTimestampedModel):
    """Explicit secondary/cascade service impact record attached to an Incident."""

    class ImpactRole(models.TextChoices):
        PRIMARY = "primary", "Primary"
        UPSTREAM = "upstream", "Upstream"
        DOWNSTREAM = "downstream", "Downstream"
        IMPACTED = "impacted", "Impacted"

    organization = models.ForeignKey(
        "organizations.Organization",
        on_delete=models.PROTECT,
        related_name="incident_affected_services",
    )
    incident = models.ForeignKey(
        Incident,
        on_delete=models.PROTECT,
        related_name="affected_services",
    )
    service = models.ForeignKey(
        "services.Service",
        on_delete=models.PROTECT,
        related_name="incident_affections",
    )
    impact_role = models.CharField(
        max_length=24,
        choices=ImpactRole.choices,
        default=ImpactRole.IMPACTED,
        db_index=True,
    )
    notes = models.CharField(max_length=300, blank=True, default="")
    added_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="added_incident_affected_services",
    )
    added_by_membership = models.ForeignKey(
        "organizations.OrganizationMembership",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="added_incident_affected_services",
    )

    class Meta:
        db_table = "incidents_affected_service"
        ordering = ["impact_role", "created_at"]
        verbose_name = "Incident Affected Service"
        verbose_name_plural = "Incident Affected Services"
        constraints = [
            models.UniqueConstraint(
                fields=["incident", "service"],
                name="uniq_inc_affected_service",
            ),
            models.CheckConstraint(
                condition=Q(impact_role__in=["primary", "upstream", "downstream", "impacted"]),
                name="chk_inc_aff_svc_valid_role",
            ),
        ]
        indexes = [
            models.Index(
                fields=["organization", "service", "incident"],
                name="idx_inc_aff_svc_org_svc",
            ),
        ]

    def clean(self) -> None:
        super().clean()
        self.notes = (self.notes or "").strip()[:300]
        if self.impact_role not in self.ImpactRole.values:
            raise ValidationError({"impact_role": f"Unsupported impact_role '{self.impact_role}'."})
        if self.incident_id is not None and self.organization_id is not None:
            if self.incident.organization_id != self.organization_id:
                raise ValidationError({"incident": "Affected service incident must belong to the same organization."})
        if self.service_id is not None and self.organization_id is not None:
            if self.service.organization_id != self.organization_id:
                raise ValidationError({"service": "Affected service must belong to the same organization."})
        if self.added_by_membership_id is not None:
            if self.organization_id is not None and self.added_by_membership.organization_id != self.organization_id:
                raise ValidationError({"added_by_membership": "Actor membership must belong to the same organization."})
            if self.added_by_id is not None and self.added_by_membership.user_id != self.added_by_id:
                raise ValidationError({"added_by_membership": "Actor membership must match added_by user."})

    def save(self, *args: Any, **kwargs: Any) -> None:
        self.clean()
        super().save(*args, **kwargs)

    def __str__(self) -> str:
        return f"affected({self.incident_id} -> {self.service_id} [{self.impact_role}])"


class PostIncidentReviewQuerySet(models.QuerySet["PostIncidentReview"]):
    """Prevent hard-deletion of post-incident review audit records."""

    def delete(self) -> tuple[int, dict[str, int]]:
        raise ValidationError(
            "Post-incident reviews cannot be hard-deleted."
        )


class PostIncidentReview(UUIDTimestampedModel):
    """Structured Post-Incident Review (Postmortem) attached to an Incident."""

    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        IN_REVIEW = "in_review", "In Review"
        PUBLISHED = "published", "Published"

    organization = models.ForeignKey(
        "organizations.Organization",
        on_delete=models.PROTECT,
        related_name="post_incident_reviews",
    )
    incident = models.OneToOneField(
        Incident,
        on_delete=models.PROTECT,
        related_name="post_incident_review",
    )
    status = models.CharField(
        max_length=24,
        choices=Status.choices,
        default=Status.DRAFT,
        db_index=True,
    )
    summary = models.TextField(blank=True, default="")
    root_cause = models.TextField(blank=True, default="")
    contributing_factors = models.JSONField(default=list, blank=True)
    customer_and_service_impact = models.TextField(blank=True, default="")
    detection_and_response_timeline = models.JSONField(default=list, blank=True)
    resolution_actions = models.TextField(blank=True, default="")
    lessons_learned = models.TextField(blank=True, default="")
    follow_up_tasks = models.JSONField(default=list, blank=True)
    affected_services = models.ManyToManyField(
        "services.Service",
        blank=True,
        related_name="post_incident_reviews",
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="created_post_incident_reviews",
    )
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="updated_post_incident_reviews",
    )
    published_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="published_post_incident_reviews",
    )
    published_at = models.DateTimeField(null=True, blank=True)

    objects = PostIncidentReviewQuerySet.as_manager()

    class Meta:
        db_table = "incidents_post_incident_review"
        ordering = ["-updated_at", "-created_at"]
        verbose_name = "Post-Incident Review"
        verbose_name_plural = "Post-Incident Reviews"
        constraints = [
            models.CheckConstraint(
                condition=Q(status__in=["draft", "in_review", "published"]),
                name="chk_pir_valid_status",
            ),
            models.CheckConstraint(
                condition=~Q(status="published", published_at__isnull=True),
                name="chk_pir_published_ts",
            ),
        ]
        indexes = [
            models.Index(
                fields=["organization", "status", "-updated_at"],
                name="idx_pir_org_status_ts",
            ),
        ]

    def clean(self) -> None:
        super().clean()
        self.summary = (self.summary or "").strip()
        self.root_cause = (self.root_cause or "").strip()
        self.customer_and_service_impact = (self.customer_and_service_impact or "").strip()
        self.resolution_actions = (self.resolution_actions or "").strip()
        self.lessons_learned = (self.lessons_learned or "").strip()

        if self.status not in self.Status.values:
            raise ValidationError({"status": f"Unsupported review status '{self.status}'."})
        if self.incident_id is not None and self.organization_id is not None:
            if self.incident.organization_id != self.organization_id:
                raise ValidationError({"incident": "Post-incident review incident must belong to the same organization."})

        if self.contributing_factors is None:
            self.contributing_factors = []
        if not isinstance(self.contributing_factors, list):
            raise ValidationError({"contributing_factors": "contributing_factors must be a JSON list."})
        cleaned_factors: list[str] = []
        for idx, item in enumerate(self.contributing_factors):
            if not isinstance(item, str):
                raise ValidationError({"contributing_factors": f"Contributing factor at index {idx} must be a string."})
            text = item.strip()
            if text:
                cleaned_factors.append(text[:500])
        self.contributing_factors = cleaned_factors

        if self.detection_and_response_timeline is None:
            self.detection_and_response_timeline = []
        if not isinstance(self.detection_and_response_timeline, list):
            raise ValidationError(
                {"detection_and_response_timeline": "detection_and_response_timeline must be a JSON list."}
            )
        for idx, entry in enumerate(self.detection_and_response_timeline):
            if not isinstance(entry, dict):
                raise ValidationError(
                    {"detection_and_response_timeline": f"Timeline entry at index {idx} must be a JSON object."}
                )
            _validate_timeline_metadata_safe(entry, path=f"detection_and_response_timeline[{idx}]")

        if self.follow_up_tasks is None:
            self.follow_up_tasks = []
        if not isinstance(self.follow_up_tasks, list):
            raise ValidationError({"follow_up_tasks": "follow_up_tasks must be a JSON list."})
        for idx, task in enumerate(self.follow_up_tasks):
            if not isinstance(task, dict):
                raise ValidationError({"follow_up_tasks": f"Follow-up task at index {idx} must be a JSON object."})
            _validate_timeline_metadata_safe(task, path=f"follow_up_tasks[{idx}]")

        if self.status == self.Status.PUBLISHED:
            if self.published_at is None:
                raise ValidationError({"published_at": "Published post-incident reviews require published_at."})
            if not self.summary:
                raise ValidationError({"summary": "Published post-incident reviews require a summary."})
            if not self.root_cause:
                raise ValidationError({"root_cause": "Published post-incident reviews require root_cause findings."})

    def save(self, *args: Any, **kwargs: Any) -> None:
        self.clean()
        super().save(*args, **kwargs)

    def delete(self, *args: Any, **kwargs: Any) -> tuple[int, dict[str, int]]:
        raise ValidationError("Post-incident reviews cannot be hard-deleted.")

    def __str__(self) -> str:
        return f"postmortem({self.incident_id} [{self.status}])"


class IncidentEvidenceItemQuerySet(models.QuerySet["IncidentEvidenceItem"]):
    """Prevent hard-deletion of incident evidence links; use soft removal instead."""

    def delete(self) -> tuple[int, dict[str, int]]:
        raise ValidationError(
            "Incident evidence items cannot be hard-deleted; soft-remove them with a reason instead."
        )


class IncidentEvidenceItem(UUIDTimestampedModel):
    """Explicitly confirmed evidence item attached by an authorized operator to an Incident.

    Distinct from dynamically discovered correlation candidates returned by the
    evidence context endpoint. Supports soft removal to preserve audit history.
    """

    class SourceType(models.TextChoices):
        LOG_EVENT = "log_event", "Log Event"
        TRACE = "trace", "Distributed Trace"
        TRACE_SPAN = "trace_span", "Trace Span"
        ALERT = "alert", "Alert"
        METRIC_SERIES = "metric_series", "Metric Series"

    class ConfidenceClass(models.TextChoices):
        EXPLICIT_CONFIRMED = "explicit_confirmed", "Explicitly Confirmed"

    organization = models.ForeignKey(
        "organizations.Organization",
        on_delete=models.PROTECT,
        related_name="incident_evidence_items",
    )
    incident = models.ForeignKey(
        Incident,
        on_delete=models.PROTECT,
        related_name="evidence_items",
    )
    source_type = models.CharField(
        max_length=24,
        choices=SourceType.choices,
        db_index=True,
    )
    source_identifier = models.CharField(max_length=128, db_index=True)
    source_label = models.CharField(max_length=255, blank=True, default="")
    confidence_class = models.CharField(
        max_length=24,
        choices=ConfidenceClass.choices,
        default=ConfidenceClass.EXPLICIT_CONFIRMED,
    )
    source_service = models.ForeignKey(
        "services.Service",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="incident_evidence_items",
    )
    source_environment = models.ForeignKey(
        "services.Environment",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="incident_evidence_items",
    )
    evidence_note = models.CharField(max_length=500, blank=True, default="")
    snapshot_summary = models.JSONField(default=dict, blank=True)
    attached_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="attached_incident_evidence_items",
    )
    attached_by_membership = models.ForeignKey(
        "organizations.OrganizationMembership",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="attached_incident_evidence_items",
    )
    removed_at = models.DateTimeField(null=True, blank=True, db_index=True)
    removed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="removed_incident_evidence_items",
    )
    removed_reason = models.CharField(max_length=300, blank=True, default="")

    objects = IncidentEvidenceItemQuerySet.as_manager()

    class Meta:
        db_table = "incidents_evidence_item"
        ordering = ["-created_at", "-id"]
        verbose_name = "Incident Evidence Item"
        verbose_name_plural = "Incident Evidence Items"
        constraints = [
            models.UniqueConstraint(
                fields=["incident", "source_type", "source_identifier"],
                condition=Q(removed_at__isnull=True),
                name="uniq_active_incident_evidence_ref",
            ),
            models.CheckConstraint(
                condition=Q(
                    source_type__in=[
                        "log_event",
                        "trace",
                        "trace_span",
                        "alert",
                        "metric_series",
                    ]
                ),
                name="chk_inc_evidence_valid_type",
            ),
            models.CheckConstraint(
                condition=Q(confidence_class__in=["explicit_confirmed"]),
                name="chk_inc_evidence_valid_conf",
            ),
        ]
        indexes = [
            models.Index(
                fields=["incident", "removed_at", "-created_at"],
                name="idx_inc_evid_inc_rm_ts",
            ),
            models.Index(
                fields=["organization", "source_type", "source_identifier"],
                name="idx_inc_evid_org_ref",
            ),
        ]

    def clean(self) -> None:
        super().clean()
        self.source_identifier = (self.source_identifier or "").strip()
        self.source_label = (self.source_label or "").strip()[:255]
        self.evidence_note = (self.evidence_note or "").strip()[:500]
        self.removed_reason = (self.removed_reason or "").strip()[:300]

        if not self.source_identifier:
            raise ValidationError({"source_identifier": "Evidence source_identifier cannot be blank."})
        if self.source_type not in self.SourceType.values:
            raise ValidationError({"source_type": f"Unsupported evidence source_type '{self.source_type}'."})
        if self.confidence_class not in self.ConfidenceClass.values:
            raise ValidationError({"confidence_class": f"Unsupported confidence_class '{self.confidence_class}'."})

        if self.snapshot_summary is None:
            self.snapshot_summary = {}
        _validate_timeline_metadata_safe(self.snapshot_summary, path="snapshot_summary")

        if self.incident_id is not None and self.organization_id is not None:
            if self.incident.organization_id != self.organization_id:
                raise ValidationError(
                    {"incident": "Evidence item organization must match incident organization."}
                )
        if self.source_service_id is not None and self.organization_id is not None:
            if self.source_service.organization_id != self.organization_id:
                raise ValidationError(
                    {"source_service": "Evidence source_service must belong to the same organization."}
                )
        if self.source_environment_id is not None:
            if self.source_service_id is None:
                raise ValidationError(
                    {"source_environment": "source_environment requires source_service."}
                )
            if self.source_environment.service_id != self.source_service_id:
                raise ValidationError(
                    {"source_environment": "source_environment must belong to source_service."}
                )
        if self.attached_by_membership_id is not None:
            if (
                self.organization_id is not None
                and self.attached_by_membership.organization_id != self.organization_id
            ):
                raise ValidationError(
                    {"attached_by_membership": "Attached membership must belong to the same organization."}
                )
            if self.attached_by_id is not None and self.attached_by_membership.user_id != self.attached_by_id:
                raise ValidationError(
                    {"attached_by_membership": "Attached membership must match attached_by user."}
                )

    def save(self, *args: Any, **kwargs: Any) -> None:
        self.clean()
        super().save(*args, **kwargs)

    def delete(self, *args: Any, **kwargs: Any) -> tuple[int, dict[str, int]]:
        raise ValidationError(
            "Incident evidence items cannot be hard-deleted; soft-remove them with a reason instead."
        )

    def __str__(self) -> str:
        return f"evidence({self.incident_id} {self.source_type}:{self.source_identifier})"


class IncidentActionItemQuerySet(models.QuerySet["IncidentActionItem"]):
    """Prevent hard-deletion of corrective action items; cancel them for audit preservation."""

    def delete(self) -> tuple[int, dict[str, int]]:
        raise ValidationError(
            "Incident action items cannot be hard-deleted; cancel them instead."
        )


class IncidentActionItem(UUIDTimestampedModel):
    """Structured corrective action item attached to an Incident and optionally its PIR."""

    class Status(models.TextChoices):
        OPEN = "open", "Open"
        IN_PROGRESS = "in_progress", "In Progress"
        BLOCKED = "blocked", "Blocked"
        COMPLETED = "completed", "Completed"
        CANCELLED = "cancelled", "Cancelled"

    class Priority(models.TextChoices):
        LOW = "low", "Low"
        MEDIUM = "medium", "Medium"
        HIGH = "high", "High"
        CRITICAL = "critical", "Critical"

    class Category(models.TextChoices):
        RELIABILITY = "reliability", "Reliability"
        PERFORMANCE = "performance", "Performance"
        SECURITY = "security", "Security"
        INFRASTRUCTURE = "infrastructure", "Infrastructure"
        OBSERVABILITY = "observability", "Observability"
        PROCESS_IMPROVEMENT = "process_improvement", "Process Improvement"

    class VerificationStatus(models.TextChoices):
        NOT_REQUIRED = "not_required", "Not Required"
        PENDING = "pending", "Pending Verification"
        VERIFIED = "verified", "Verified"
        FAILED = "failed", "Verification Failed"
        REOPENED = "reopened", "Reopened"

    ACTIVE_STATUSES = frozenset(
        {Status.OPEN, Status.IN_PROGRESS, Status.BLOCKED}
    )

    organization = models.ForeignKey(
        "organizations.Organization",
        on_delete=models.PROTECT,
        related_name="incident_action_items",
    )
    incident = models.ForeignKey(
        Incident,
        on_delete=models.PROTECT,
        related_name="action_items",
    )
    post_incident_review = models.ForeignKey(
        PostIncidentReview,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="structured_action_items",
    )
    legacy_task_id = models.CharField(
        max_length=128,
        blank=True,
        default="",
        db_index=True,
    )
    title = models.CharField(max_length=240)
    description = models.TextField(blank=True, default="")
    status = models.CharField(
        max_length=24,
        choices=Status.choices,
        default=Status.OPEN,
        db_index=True,
    )
    priority = models.CharField(
        max_length=16,
        choices=Priority.choices,
        default=Priority.MEDIUM,
        db_index=True,
    )
    category = models.CharField(
        max_length=32,
        choices=Category.choices,
        default=Category.RELIABILITY,
        db_index=True,
    )
    assignee = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="assigned_incident_action_items",
    )
    assignee_membership = models.ForeignKey(
        "organizations.OrganizationMembership",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="assigned_incident_action_items",
    )
    due_at = models.DateTimeField(null=True, blank=True, db_index=True)
    started_at = models.DateTimeField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True, db_index=True)
    completed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="completed_incident_action_items",
    )
    completion_summary = models.TextField(blank=True, default="")
    cancelled_at = models.DateTimeField(null=True, blank=True)
    cancelled_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="cancelled_incident_action_items",
    )
    cancellation_reason = models.CharField(max_length=500, blank=True, default="")
    requires_verification = models.BooleanField(default=True)
    verification_status = models.CharField(
        max_length=24,
        choices=VerificationStatus.choices,
        default=VerificationStatus.PENDING,
        db_index=True,
    )
    verified_at = models.DateTimeField(null=True, blank=True)
    verified_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="verified_incident_action_items",
    )
    verification_notes = models.TextField(blank=True, default="")
    reopened_at = models.DateTimeField(null=True, blank=True)
    reopen_reason = models.CharField(max_length=500, blank=True, default="")
    last_completion_snapshot = models.JSONField(default=dict, blank=True)
    linked_evidence = models.ManyToManyField(
        IncidentEvidenceItem,
        blank=True,
        related_name="action_items",
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="created_incident_action_items",
    )
    created_by_membership = models.ForeignKey(
        "organizations.OrganizationMembership",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="created_incident_action_items",
    )

    objects = IncidentActionItemQuerySet.as_manager()

    class Meta:
        db_table = "incidents_action_item"
        ordering = ["-created_at", "-id"]
        verbose_name = "Incident Action Item"
        verbose_name_plural = "Incident Action Items"
        constraints = [
            models.UniqueConstraint(
                fields=["incident", "legacy_task_id"],
                condition=~Q(legacy_task_id=""),
                name="uniq_incident_action_legacy_task",
            ),
            models.CheckConstraint(
                condition=Q(
                    status__in=[
                        "open",
                        "in_progress",
                        "blocked",
                        "completed",
                        "cancelled",
                    ]
                ),
                name="chk_inc_act_valid_status",
            ),
            models.CheckConstraint(
                condition=Q(priority__in=["low", "medium", "high", "critical"]),
                name="chk_inc_act_valid_priority",
            ),
            models.CheckConstraint(
                condition=Q(
                    category__in=[
                        "reliability",
                        "performance",
                        "security",
                        "infrastructure",
                        "observability",
                        "process_improvement",
                    ]
                ),
                name="chk_inc_act_valid_category",
            ),
            models.CheckConstraint(
                condition=Q(
                    verification_status__in=[
                        "not_required",
                        "pending",
                        "verified",
                        "failed",
                        "reopened",
                    ]
                ),
                name="chk_inc_act_valid_verif_status",
            ),
        ]
        indexes = [
            models.Index(
                fields=["organization", "status", "due_at"],
                name="idx_inc_act_org_status_due",
            ),
            models.Index(
                fields=["incident", "status", "-created_at"],
                name="idx_inc_act_inc_status_ts",
            ),
            models.Index(
                fields=["organization", "assignee_membership", "status"],
                name="idx_inc_act_org_assignee",
            ),
            models.Index(
                fields=["organization", "verification_status", "status"],
                name="idx_inc_act_org_verif",
            ),
        ]

    def clean(self) -> None:
        super().clean()
        self.title = (self.title or "").strip()[:240]
        self.description = (self.description or "").strip()[:4000]
        self.legacy_task_id = (self.legacy_task_id or "").strip()[:128]
        self.completion_summary = (self.completion_summary or "").strip()[:2000]
        self.cancellation_reason = (self.cancellation_reason or "").strip()[:500]
        self.verification_notes = (self.verification_notes or "").strip()[:2000]
        self.reopen_reason = (self.reopen_reason or "").strip()[:500]

        if not self.title:
            raise ValidationError({"title": "Action item title cannot be blank."})
        if self.status not in self.Status.values:
            raise ValidationError({"status": f"Unsupported action item status '{self.status}'."})
        if self.priority not in self.Priority.values:
            raise ValidationError({"priority": f"Unsupported action item priority '{self.priority}'."})
        if self.category not in self.Category.values:
            raise ValidationError({"category": f"Unsupported action item category '{self.category}'."})
        if self.verification_status not in self.VerificationStatus.values:
            raise ValidationError(
                {
                    "verification_status": (
                        f"Unsupported verification_status '{self.verification_status}'."
                    )
                }
            )
        if self.status == self.Status.COMPLETED and not self.completion_summary:
            raise ValidationError(
                {"completion_summary": "Completed action items require a completion summary."}
            )
        if self.last_completion_snapshot is None:
            self.last_completion_snapshot = {}
        _validate_timeline_metadata_safe(
            self.last_completion_snapshot,
            path="last_completion_snapshot",
        )
        if self.incident_id is not None and self.organization_id is not None:
            if self.incident.organization_id != self.organization_id:
                raise ValidationError(
                    {"incident": "Action item incident must belong to the same organization."}
                )
        if self.post_incident_review_id is not None:
            if (
                self.organization_id is not None
                and self.post_incident_review.organization_id != self.organization_id
            ):
                raise ValidationError(
                    {
                        "post_incident_review": (
                            "Post-incident review must belong to the same organization."
                        )
                    }
                )
            if (
                self.incident_id is not None
                and self.post_incident_review.incident_id != self.incident_id
            ):
                raise ValidationError(
                    {
                        "post_incident_review": (
                            "Post-incident review must belong to the same incident."
                        )
                    }
                )
        if self.assignee_membership_id is not None:
            if (
                self.organization_id is not None
                and self.assignee_membership.organization_id != self.organization_id
            ):
                raise ValidationError(
                    {"assignee_membership": "Assignee membership must belong to the same organization."}
                )
            if self.assignee_id is not None and self.assignee_membership.user_id != self.assignee_id:
                raise ValidationError(
                    {"assignee_membership": "Assignee membership must match assignee user."}
                )
        if self.created_by_membership_id is not None:
            if (
                self.organization_id is not None
                and self.created_by_membership.organization_id != self.organization_id
            ):
                raise ValidationError(
                    {
                        "created_by_membership": (
                            "Creator membership must belong to the same organization."
                        )
                    }
                )
            if (
                self.created_by_id is not None
                and self.created_by_membership.user_id != self.created_by_id
            ):
                raise ValidationError(
                    {"created_by_membership": "Creator membership must match created_by user."}
                )

    def save(self, *args: Any, **kwargs: Any) -> None:
        self.clean()
        super().save(*args, **kwargs)

    def delete(self, *args: Any, **kwargs: Any) -> tuple[int, dict[str, int]]:
        raise ValidationError(
            "Incident action items cannot be hard-deleted; cancel them instead."
        )

    def __str__(self) -> str:
        return f"action_item({self.incident_id} [{self.status}] {self.title[:48]})"


class IncidentRecurrenceLinkQuerySet(models.QuerySet["IncidentRecurrenceLink"]):
    """Prevent hard-deletion of operator-reviewed recurrence relationship records."""

    def delete(self) -> tuple[int, dict[str, int]]:
        raise ValidationError(
            "Incident recurrence links cannot be hard-deleted; record an updated classification instead."
        )


class IncidentRecurrenceLink(UUIDTimestampedModel):
    """Explicit operator-reviewed recurrence relationship between two same-org Incidents.

    Deterministic system candidates are computed on-demand without writing rows
    here, ensuring potential matches are never silently promoted to confirmed
    relationships.
    """

    class Classification(models.TextChoices):
        CONFIRMED_RELATIONSHIP = "confirmed_relationship", "Confirmed Relationship"
        POTENTIAL_MATCH = "potential_match", "Potential Match"
        UNCONFIRMED = "unconfirmed", "Unconfirmed"
        INSUFFICIENT_DATA = "insufficient_data", "Insufficient Data"

    class Origin(models.TextChoices):
        OPERATOR_CONFIRMED = "operator_confirmed", "Operator Confirmed"
        OPERATOR_REJECTED = "operator_rejected", "Operator Rejected"

    organization = models.ForeignKey(
        "organizations.Organization",
        on_delete=models.PROTECT,
        related_name="incident_recurrence_links",
    )
    incident = models.ForeignKey(
        Incident,
        on_delete=models.PROTECT,
        related_name="recurrence_links",
    )
    related_incident = models.ForeignKey(
        Incident,
        on_delete=models.PROTECT,
        related_name="subsequent_recurrence_links",
    )
    classification = models.CharField(
        max_length=32,
        choices=Classification.choices,
        db_index=True,
    )
    origin = models.CharField(
        max_length=32,
        choices=Origin.choices,
        default=Origin.OPERATOR_CONFIRMED,
    )
    rationale = models.CharField(max_length=500, blank=True, default="")
    evidence_summary = models.JSONField(default=dict, blank=True)
    decided_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="incident_recurrence_decisions",
    )
    decided_by_membership = models.ForeignKey(
        "organizations.OrganizationMembership",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="incident_recurrence_decisions",
    )
    decided_at = models.DateTimeField(default=timezone.now, db_index=True)

    objects = IncidentRecurrenceLinkQuerySet.as_manager()

    class Meta:
        db_table = "incidents_recurrence_link"
        ordering = ["-decided_at", "-created_at"]
        verbose_name = "Incident Recurrence Link"
        verbose_name_plural = "Incident Recurrence Links"
        constraints = [
            models.UniqueConstraint(
                fields=["incident", "related_incident"],
                name="uniq_inc_recurrence_pair",
            ),
            models.CheckConstraint(
                condition=~Q(incident=models.F("related_incident")),
                name="chk_inc_rec_not_self",
            ),
            models.CheckConstraint(
                condition=Q(
                    classification__in=[
                        "confirmed_relationship",
                        "potential_match",
                        "unconfirmed",
                        "insufficient_data",
                    ]
                ),
                name="chk_inc_rec_valid_class",
            ),
            models.CheckConstraint(
                condition=Q(
                    origin__in=[
                        "operator_confirmed",
                        "operator_rejected",
                    ]
                ),
                name="chk_inc_rec_valid_origin",
            ),
        ]
        indexes = [
            models.Index(
                fields=["organization", "classification", "-decided_at"],
                name="idx_inc_rec_org_class_ts",
            ),
            models.Index(
                fields=["incident", "classification"],
                name="idx_inc_rec_inc_class",
            ),
            models.Index(
                fields=["related_incident", "classification"],
                name="idx_inc_rec_rel_class",
            ),
        ]

    def clean(self) -> None:
        super().clean()
        self.rationale = (self.rationale or "").strip()[:500]
        if self.classification not in self.Classification.values:
            raise ValidationError(
                {"classification": f"Unsupported classification '{self.classification}'."}
            )
        if self.origin not in self.Origin.values:
            raise ValidationError({"origin": f"Unsupported origin '{self.origin}'."})
        if self.incident_id is not None and self.related_incident_id is not None:
            if self.incident_id == self.related_incident_id:
                raise ValidationError(
                    {"related_incident": "An incident cannot be linked as a recurrence of itself."}
                )
        if self.organization_id is not None:
            if self.incident_id is not None and self.incident.organization_id != self.organization_id:
                raise ValidationError(
                    {"incident": "Incident must belong to the same organization."}
                )
            if (
                self.related_incident_id is not None
                and self.related_incident.organization_id != self.organization_id
            ):
                raise ValidationError(
                    {"related_incident": "Related incident must belong to the same organization."}
                )
        if self.decided_by_membership_id is not None:
            if (
                self.organization_id is not None
                and self.decided_by_membership.organization_id != self.organization_id
            ):
                raise ValidationError(
                    {"decided_by_membership": "Actor membership must belong to the same organization."}
                )
            if (
                self.decided_by_id is not None
                and self.decided_by_membership.user_id != self.decided_by_id
            ):
                raise ValidationError(
                    {"decided_by_membership": "Actor membership must match decided_by user."}
                )
        if self.evidence_summary is None:
            self.evidence_summary = {}
        _validate_timeline_metadata_safe(self.evidence_summary, path="evidence_summary")

    def save(self, *args: Any, **kwargs: Any) -> None:
        self.clean()
        super().save(*args, **kwargs)

    def delete(self, *args: Any, **kwargs: Any) -> tuple[int, dict[str, int]]:
        raise ValidationError(
            "Incident recurrence links cannot be hard-deleted; record an updated classification instead."
        )

    def __str__(self) -> str:
        return f"recurrence({self.related_incident_id} -> {self.incident_id} [{self.classification}])"


class IncidentEscalationHistoryQuerySet(models.QuerySet["IncidentEscalationHistory"]):
    """Enforce append-only immutability on bulk queryset mutations."""

    def update(self, **kwargs: Any) -> int:
        raise ValidationError(
            "Escalation history records are append-only and cannot be modified."
        )

    def delete(self) -> tuple[int, dict[str, int]]:
        raise ValidationError(
            "Escalation history records are append-only and cannot be deleted."
        )


class IncidentEscalationHistory(UUIDTimestampedModel):
    """Immutable append-only SOC tier escalation record for an Incident."""

    organization = models.ForeignKey(
        "organizations.Organization",
        on_delete=models.PROTECT,
        related_name="incident_escalation_history",
    )
    incident = models.ForeignKey(
        Incident,
        on_delete=models.PROTECT,
        related_name="escalation_history",
    )
    from_soc_tier = models.CharField(max_length=16, choices=Incident.SOCTier.choices)
    to_soc_tier = models.CharField(max_length=16, choices=Incident.SOCTier.choices)
    reason = models.TextField()
    escalated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="incident_escalations_performed",
    )
    escalated_at = models.DateTimeField(default=timezone.now, db_index=True)

    objects = IncidentEscalationHistoryQuerySet.as_manager()

    class Meta:
        db_table = "incidents_escalation_history"
        ordering = ["-escalated_at"]
        indexes = [
            models.Index(fields=["organization", "incident", "-escalated_at"], name="idx_inc_esc_org_inc_ts"),
        ]

    def clean(self) -> None:
        super().clean()
        if not self._state.adding:
            raise ValidationError("Escalation history records are append-only.")
        self.reason = (self.reason or "").strip()
        if len(self.reason) < 3:
            raise ValidationError({"reason": "Escalation reason must be at least 3 characters."})
        if self.incident_id is not None and self.incident.organization_id != self.organization_id:
            raise ValidationError({"incident": "Incident must belong to the same organization."})

    def save(self, *args: Any, **kwargs: Any) -> None:
        self.clean()
        super().save(*args, **kwargs)

    def delete(self, *args: Any, **kwargs: Any) -> tuple[int, dict[str, int]]:
        raise ValidationError("Escalation history records cannot be hard-deleted.")


class IncidentAssetLink(UUIDTimestampedModel):
    """Associates an Incident with an affected org-scoped Asset."""

    organization = models.ForeignKey(
        "organizations.Organization",
        on_delete=models.PROTECT,
        related_name="incident_asset_links",
    )
    incident = models.ForeignKey(
        Incident,
        on_delete=models.PROTECT,
        related_name="asset_links",
    )
    asset = models.ForeignKey(
        "services.Asset",
        on_delete=models.PROTECT,
        related_name="incident_links",
    )
    impact_role = models.CharField(max_length=32, default="affected")
    notes = models.CharField(max_length=300, blank=True, default="")

    class Meta:
        db_table = "incidents_asset_link"
        constraints = [
            models.UniqueConstraint(
                fields=["organization", "incident", "asset"],
                name="uq_inc_asset_unique",
            ),
        ]

    def clean(self) -> None:
        super().clean()
        if self.incident_id is not None and self.incident.organization_id != self.organization_id:
            raise ValidationError({"incident": "Incident must belong to the same organization."})
        if self.asset_id is not None and self.asset.organization_id != self.organization_id:
            raise ValidationError({"asset": "Asset must belong to the same organization."})

    def save(self, *args: Any, **kwargs: Any) -> None:
        self.clean()
        super().save(*args, **kwargs)


