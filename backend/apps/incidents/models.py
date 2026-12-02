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
        if self.status not in self.Status.values:
            raise ValidationError({"status": f"Unsupported incident status '{self.status}'."})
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
        ASSIGNMENT_CHANGED = "assignment_changed", "Assignment Changed"
        ALERT_CORRELATED = "alert_correlated", "Alert Correlated"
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
        ordering = ["occurred_at", "created_at"]
        verbose_name = "Incident Timeline Event"
        verbose_name_plural = "Incident Timeline Events"
        constraints = [
            models.CheckConstraint(
                condition=Q(
                    event_type__in=[
                        "incident_created",
                        "status_changed",
                        "severity_changed",
                        "assignment_changed",
                        "alert_correlated",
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
