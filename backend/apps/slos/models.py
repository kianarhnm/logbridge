"""Service Level Objective (SLO) and Evaluation Snapshot models.

Design invariants:
- Strictly organization- and service-scoped (with optional environment scope).
- Reuses alerts.AlertRule (RuleType.SLO_BURN_RATE) and incidents.Incident rather
  than introducing a parallel alerting or incident tracking hierarchy.
- Hard deletion is blocked to preserve historical compliance and audit trails.
- Zero-denominator or insufficient telemetry conditions are stored explicitly via
  SLOEvaluationSnapshot.DataStatus (`no_data`, `insufficient_telemetry`, etc.).
"""

from __future__ import annotations

from typing import Any

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q
from django.utils import timezone

from apps.core.models import UUIDTimestampedModel
from apps.monitoring.models import normalize_canonical_module_code
from apps.rbac.catalog import CanonicalModule
from apps.slos.validators import (
    validate_slo_evaluation_config,
    validate_slo_target_pct,
    validate_slo_window_days,
)


class ServiceLevelObjective(UUIDTimestampedModel):
    """Organization- and Service-scoped Service Level Objective definition."""

    class SLIType(models.TextChoices):
        AVAILABILITY = "availability", "Availability"
        ERROR_RATE = "error_rate", "Error Rate"
        LATENCY = "latency", "Latency"

    class Status(models.TextChoices):
        ACTIVE = "active", "Active"
        ARCHIVED = "archived", "Archived"

    organization = models.ForeignKey(
        "organizations.Organization",
        on_delete=models.PROTECT,
        related_name="slos",
    )
    service = models.ForeignKey(
        "services.Service",
        on_delete=models.PROTECT,
        related_name="slos",
    )
    environment = models.ForeignKey(
        "services.Environment",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="slos",
    )
    monitoring_module = models.CharField(
        max_length=32,
        choices=CanonicalModule.choices,
        default=CanonicalModule.SOFTWARE,
        db_index=True,
    )
    name = models.CharField(max_length=160)
    description = models.TextField(blank=True, default="")
    sli_type = models.CharField(
        max_length=24,
        choices=SLIType.choices,
        db_index=True,
    )
    target_pct = models.FloatField()
    window_days = models.PositiveIntegerField(default=30)
    evaluation_config = models.JSONField(default=dict, blank=True)
    status = models.CharField(
        max_length=16,
        choices=Status.choices,
        default=Status.ACTIVE,
        db_index=True,
    )
    alert_rule = models.OneToOneField(
        "alerts.AlertRule",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="slo",
    )
    last_evaluated_at = models.DateTimeField(null=True, blank=True, db_index=True)

    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="created_slos",
    )
    created_by_membership = models.ForeignKey(
        "organizations.OrganizationMembership",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="created_slos",
    )
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="updated_slos",
    )
    updated_by_membership = models.ForeignKey(
        "organizations.OrganizationMembership",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="updated_slos",
    )
    archived_at = models.DateTimeField(null=True, blank=True)
    archived_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="archived_slos",
    )
    archived_by_membership = models.ForeignKey(
        "organizations.OrganizationMembership",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="archived_slos",
    )

    class Meta:
        db_table = "slos_slo"
        ordering = ["name", "-created_at"]
        verbose_name = "Service Level Objective"
        verbose_name_plural = "Service Level Objectives"
        constraints = [
            models.UniqueConstraint(
                fields=["organization", "service", "name"],
                condition=Q(status="active"),
                name="uniq_active_slo_org_svc_name",
            ),
            models.CheckConstraint(
                condition=Q(sli_type__in=["availability", "error_rate", "latency"]),
                name="chk_slo_valid_sli_type",
            ),
            models.CheckConstraint(
                condition=Q(status__in=["active", "archived"]),
                name="chk_slo_valid_status",
            ),
            models.CheckConstraint(
                condition=Q(target_pct__gt=0.0) & Q(target_pct__lt=100.0),
                name="chk_slo_target_pct_bounds",
            ),
            models.CheckConstraint(
                condition=Q(window_days__in=[7, 30, 90]),
                name="chk_slo_valid_window_days",
            ),
            models.CheckConstraint(
                condition=Q(monitoring_module__in=CanonicalModule.values),
                name="chk_slo_canonical_mod",
            ),
        ]
        indexes = [
            models.Index(
                fields=["organization", "service", "status"],
                name="idx_slo_org_svc_status",
            ),
            models.Index(
                fields=["organization", "status", "-created_at"],
                name="idx_slo_org_status_ts",
            ),
        ]

    @property
    def is_archived(self) -> bool:
        return self.status == self.Status.ARCHIVED

    @property
    def allowed_error_budget_pct(self) -> float:
        if self.sli_type == self.SLIType.ERROR_RATE:
            return round(float(self.target_pct), 6)
        return round(100.0 - float(self.target_pct), 6)

    def _validate_membership_field(
        self,
        *,
        membership: Any,
        user_id: Any,
        field_name: str,
    ) -> None:
        if membership is None:
            return
        if self.organization_id is not None and membership.organization_id != self.organization_id:
            raise ValidationError(
                {field_name: "Membership must belong to the same organization."}
            )
        if user_id is not None and membership.user_id != user_id:
            raise ValidationError(
                {field_name: "Membership must belong to the corresponding actor user."}
            )

    def clean(self) -> None:
        super().clean()
        self.name = (self.name or "").strip()
        if not self.name:
            raise ValidationError({"name": "SLO name cannot be blank."})

        self.monitoring_module = normalize_canonical_module_code(self.monitoring_module)
        if self.sli_type not in self.SLIType.values:
            raise ValidationError({"sli_type": f"Unsupported sli_type '{self.sli_type}'."})
        if self.status not in self.Status.values:
            raise ValidationError({"status": f"Unsupported status '{self.status}'."})

        self.target_pct = validate_slo_target_pct(self.target_pct, sli_type=self.sli_type)
        self.window_days = validate_slo_window_days(self.window_days)
        self.evaluation_config = validate_slo_evaluation_config(
            self.sli_type, self.evaluation_config
        )

        if self.service_id is not None and self.organization_id is not None:
            if self.service.organization_id != self.organization_id:
                raise ValidationError(
                    {"service": "SLO service must belong to the same organization."}
                )

        if self.environment_id is not None and self.service_id is not None:
            if self.environment.service_id != self.service_id:
                raise ValidationError(
                    {"environment": "SLO environment must belong to the target service."}
                )

        if self.alert_rule_id is not None:
            if self.organization_id is not None and self.alert_rule.organization_id != self.organization_id:
                raise ValidationError(
                    {"alert_rule": "Linked AlertRule must belong to the same organization."}
                )
            if self.service_id is not None and self.alert_rule.service_id != self.service_id:
                raise ValidationError(
                    {"alert_rule": "Linked AlertRule must belong to the same service."}
                )

        self._validate_membership_field(
            membership=self.created_by_membership,
            user_id=self.created_by_id,
            field_name="created_by_membership",
        )
        self._validate_membership_field(
            membership=self.updated_by_membership,
            user_id=self.updated_by_id,
            field_name="updated_by_membership",
        )
        self._validate_membership_field(
            membership=self.archived_by_membership,
            user_id=self.archived_by_id,
            field_name="archived_by_membership",
        )

        if self.status == self.Status.ARCHIVED:
            if self.archived_at is None:
                self.archived_at = timezone.now()
        elif self.archived_at is not None:
            raise ValidationError(
                {"archived_at": "Active SLOs cannot have archived_at set."}
            )

    def save(self, *args: Any, **kwargs: Any) -> None:
        self.clean()
        super().save(*args, **kwargs)

    def delete(self, *args: Any, **kwargs: Any) -> tuple[int, dict[str, int]]:
        raise ValidationError("SLOs cannot be hard-deleted; archive the SLO instead.")

    def __str__(self) -> str:
        env_part = f"/{self.environment.slug}" if self.environment_id else "/*"
        return f"{self.organization.slug}:{self.service.slug}{env_part} [{self.sli_type}] {self.name}"


class SLOEvaluationSnapshot(UUIDTimestampedModel):
    """Persisted deterministic evaluation snapshot for an SLO compliance window."""

    class DataStatus(models.TextChoices):
        HEALTHY = "healthy", "Healthy"
        WARNING = "warning", "Warning"
        BREACHING = "breaching", "Breaching"
        EXHAUSTED = "exhausted", "Exhausted"
        NO_DATA = "no_data", "No Data"
        INSUFFICIENT_TELEMETRY = "insufficient_telemetry", "Insufficient Telemetry"
        UNSUPPORTED_TELEMETRY = "unsupported_telemetry", "Unsupported Telemetry"

    organization = models.ForeignKey(
        "organizations.Organization",
        on_delete=models.PROTECT,
        related_name="slo_evaluations",
    )
    slo = models.ForeignKey(
        ServiceLevelObjective,
        on_delete=models.PROTECT,
        related_name="evaluations",
    )
    window_start = models.DateTimeField(db_index=True)
    window_end = models.DateTimeField(db_index=True)
    evaluated_at = models.DateTimeField(default=timezone.now, db_index=True)
    evaluated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="slo_evaluations",
    )
    evaluated_by_membership = models.ForeignKey(
        "organizations.OrganizationMembership",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="slo_evaluations",
    )

    data_status = models.CharField(
        max_length=32,
        choices=DataStatus.choices,
        db_index=True,
    )
    status_reason = models.TextField(blank=True, default="")
    telemetry_source_used = models.CharField(max_length=32, blank=True, default="none")

    good_events = models.PositiveBigIntegerField(default=0)
    bad_events = models.PositiveBigIntegerField(default=0)
    total_events = models.PositiveBigIntegerField(default=0)

    sli_value = models.FloatField(null=True, blank=True)
    target_pct = models.FloatField()
    allowed_error_budget_pct = models.FloatField()
    consumed_error_budget_pct = models.FloatField(null=True, blank=True)
    remaining_error_budget_pct = models.FloatField(null=True, blank=True)
    remaining_budget_share_pct = models.FloatField(null=True, blank=True)
    burn_rate = models.FloatField(null=True, blank=True)
    short_window_burn_rate = models.FloatField(null=True, blank=True)

    window_coverage_pct = models.FloatField(default=0.0)
    is_incomplete_window = models.BooleanField(default=True)
    is_meeting_target = models.BooleanField(null=True, blank=True)
    is_exhausted = models.BooleanField(default=False)
    breaching_burn_rate = models.BooleanField(default=False)

    alert = models.ForeignKey(
        "alerts.Alert",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="slo_snapshots",
    )
    incident = models.ForeignKey(
        "incidents.Incident",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="slo_snapshots",
    )
    daily_series = models.JSONField(default=list, blank=True)
    evaluation_metadata = models.JSONField(default=dict, blank=True)

    class Meta:
        db_table = "slos_evaluation_snapshot"
        ordering = ["-evaluated_at", "-created_at"]
        verbose_name = "SLO Evaluation Snapshot"
        verbose_name_plural = "SLO Evaluation Snapshots"
        constraints = [
            models.CheckConstraint(
                condition=Q(
                    data_status__in=[
                        "healthy",
                        "warning",
                        "breaching",
                        "exhausted",
                        "no_data",
                        "insufficient_telemetry",
                        "unsupported_telemetry",
                    ]
                ),
                name="chk_slo_snap_data_status",
            ),
            models.CheckConstraint(
                condition=Q(good_events__gte=0) & Q(bad_events__gte=0) & Q(total_events__gte=0),
                name="chk_slo_snap_counts_non_neg",
            ),
        ]
        indexes = [
            models.Index(
                fields=["organization", "slo", "-evaluated_at"],
                name="idx_slo_snap_slo_eval_ts",
            ),
            models.Index(
                fields=["organization", "data_status", "-evaluated_at"],
                name="idx_slo_snap_status_ts",
            ),
        ]

    def clean(self) -> None:
        super().clean()
        if self.data_status not in self.DataStatus.values:
            raise ValidationError({"data_status": f"Unsupported data_status '{self.data_status}'."})
        if self.slo_id is not None and self.organization_id is not None:
            if self.slo.organization_id != self.organization_id:
                raise ValidationError(
                    {"slo": "SLO evaluation snapshot must belong to the same organization."}
                )
        if self.alert_id is not None and self.organization_id is not None:
            if self.alert.organization_id != self.organization_id:
                raise ValidationError(
                    {"alert": "Linked alert must belong to the same organization."}
                )
        if self.incident_id is not None and self.organization_id is not None:
            if self.incident.organization_id != self.organization_id:
                raise ValidationError(
                    {"incident": "Linked incident must belong to the same organization."}
                )
        if self.evaluated_by_membership_id is not None and self.organization_id is not None:
            if self.evaluated_by_membership.organization_id != self.organization_id:
                raise ValidationError(
                    {"evaluated_by_membership": "Evaluator membership must belong to the same organization."}
                )
            if (
                self.evaluated_by_id is not None
                and self.evaluated_by_membership.user_id != self.evaluated_by_id
            ):
                raise ValidationError(
                    {"evaluated_by_membership": "Evaluator membership must match evaluated_by user."}
                )

    def save(self, *args: Any, **kwargs: Any) -> None:
        self.clean()
        super().save(*args, **kwargs)

    def delete(self, *args: Any, **kwargs: Any) -> tuple[int, dict[str, int]]:
        raise ValidationError("SLO evaluation snapshots cannot be hard-deleted.")

    def __str__(self) -> str:
        return f"slo_eval({self.slo_id}, {self.data_status}) @ {self.evaluated_at.isoformat()}"
