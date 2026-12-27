"""Phase 4.5 / 5.5 Alert Engine models: AlertRule, Alert, AlertSuppressionRule, AlertRuleEvaluation.

Design invariants:
- LogEvent / MetricPoint (normalized signal), AlertRule (policy), AlertSuppressionRule
  (maintenance window), and Alert (detected actionable signal) are distinct models.
- Every AlertRule belongs strictly to one Organization and one Service (with
  optional Environment scope), and targets a CanonicalModule.
- Active Alerts (open, acknowledged, snoozed, reopened) enforce database-level
  uniqueness per (organization, service, fingerprint) so concurrent evaluations or
  snoozed recurrence cannot create duplicate active alerts.
- AlertRuleEvaluation enforces idempotency per (rule, log_event) and (rule, metric_point)
  while preserving audit/evidence records for cooldown, snooze, maintenance suppression,
  and insufficient-telemetry evaluations.
- Hard deletion is blocked on AlertRule, Alert, AlertSuppressionRule, and AlertRuleEvaluation.
"""

from __future__ import annotations

import re
from typing import Any

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import F, Q
from django.utils import timezone

from apps.alerts.validators import (
    MAX_COOLDOWN_SECONDS,
    MAX_ESCALATION_LEVEL,
    MAX_EVALUATION_WINDOW_SECONDS,
    MIN_EVALUATION_WINDOW_SECONDS,
    validate_grouping_config,
    validate_routing_config,
    validate_rule_condition_config,
)
from apps.core.models import UUIDTimestampedModel
from apps.monitoring.models import normalize_canonical_module_code
from apps.rbac.catalog import CanonicalModule
from apps.telemetry.models import LogEvent

_SHA256_HEX_RE = re.compile(r"^[0-9a-f]{64}$")


class AlertRule(UUIDTimestampedModel):
    """Organization- and Service-scoped alert evaluation policy."""

    class RuleType(models.TextChoices):
        EVENT_MATCH = "event_match", "Event Match"
        EVENT_THRESHOLD = "event_threshold", "Event Threshold"
        ERROR_RATE = "error_rate", "Error Rate"
        METRIC_THRESHOLD = "metric_threshold", "Metric Threshold"
        SLO_BURN_RATE = "slo_burn_rate", "SLO Burn Rate"
        SLO_COMPLIANCE = "slo_compliance", "SLO Compliance"
        SERVICE_HEALTH = "service_health", "Service Health"

    organization = models.ForeignKey(
        "organizations.Organization",
        on_delete=models.PROTECT,
        related_name="alert_rules",
    )
    service = models.ForeignKey(
        "services.Service",
        on_delete=models.PROTECT,
        related_name="alert_rules",
    )
    environment = models.ForeignKey(
        "services.Environment",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="alert_rules",
    )
    monitoring_module = models.CharField(
        max_length=32,
        choices=CanonicalModule.choices,
        default=CanonicalModule.SOFTWARE,
        db_index=True,
    )
    name = models.CharField(max_length=160)
    description = models.TextField(blank=True, default="")
    rule_type = models.CharField(
        max_length=32,
        choices=RuleType.choices,
        db_index=True,
    )
    condition_config = models.JSONField(default=dict)
    severity = models.CharField(
        max_length=16,
        choices=LogEvent.Severity.choices,
        default=LogEvent.Severity.ERROR,
        db_index=True,
    )
    is_enabled = models.BooleanField(default=True, db_index=True)
    evaluation_window_seconds = models.PositiveIntegerField(default=300)
    cooldown_seconds = models.PositiveIntegerField(default=300)
    reopen_on_recurrence = models.BooleanField(default=False)

    owner_team = models.ForeignKey(
        "organizations.Team",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="alert_rules",
    )
    assigned_membership = models.ForeignKey(
        "organizations.OrganizationMembership",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="assigned_alert_rules",
    )
    routing_config = models.JSONField(default=dict, blank=True)
    grouping_config = models.JSONField(default=dict, blank=True)

    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="created_alert_rules",
    )
    created_by_membership = models.ForeignKey(
        "organizations.OrganizationMembership",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="created_alert_rules",
    )
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="updated_alert_rules",
    )
    updated_by_membership = models.ForeignKey(
        "organizations.OrganizationMembership",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="updated_alert_rules",
    )
    is_archived = models.BooleanField(default=False, db_index=True)
    archived_at = models.DateTimeField(null=True, blank=True)
    archived_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="archived_alert_rules",
    )
    archived_by_membership = models.ForeignKey(
        "organizations.OrganizationMembership",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="archived_alert_rules",
    )

    class Meta:
        db_table = "alerts_rule"
        ordering = ["name", "-created_at"]
        verbose_name = "Alert Rule"
        verbose_name_plural = "Alert Rules"
        constraints = [
            models.UniqueConstraint(
                fields=["organization", "service", "name"],
                condition=Q(is_archived=False),
                name="uniq_active_alert_rule_svc_name",
            ),
            models.CheckConstraint(
                condition=Q(
                    rule_type__in=[
                        "event_match",
                        "event_threshold",
                        "error_rate",
                        "metric_threshold",
                        "slo_burn_rate",
                        "slo_compliance",
                        "service_health",
                    ]
                ),
                name="chk_alert_rule_valid_type",
            ),
            models.CheckConstraint(
                condition=Q(monitoring_module__in=CanonicalModule.values),
                name="chk_alert_rule_canonical_mod",
            ),
            models.CheckConstraint(
                condition=Q(severity__in=["debug", "info", "warning", "error", "critical"]),
                name="chk_alert_rule_valid_severity",
            ),
            models.CheckConstraint(
                condition=(
                    Q(evaluation_window_seconds__gte=MIN_EVALUATION_WINDOW_SECONDS)
                    & Q(evaluation_window_seconds__lte=MAX_EVALUATION_WINDOW_SECONDS)
                ),
                name="chk_alert_rule_eval_window",
            ),
            models.CheckConstraint(
                condition=Q(cooldown_seconds__lte=MAX_COOLDOWN_SECONDS),
                name="chk_alert_rule_cooldown",
            ),
        ]
        indexes = [
            models.Index(
                fields=["organization", "service", "is_enabled", "is_archived"],
                name="idx_alert_rule_eval_scope",
            ),
            models.Index(
                fields=["organization", "monitoring_module", "is_enabled", "is_archived"],
                name="idx_alert_rule_mod_scope",
            ),
        ]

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
            raise ValidationError({"name": "Alert rule name cannot be blank."})

        self.monitoring_module = normalize_canonical_module_code(self.monitoring_module)

        if self.rule_type not in self.RuleType.values:
            raise ValidationError({"rule_type": f"Unsupported rule_type '{self.rule_type}'."})

        if self.severity not in LogEvent.Severity.values:
            raise ValidationError({"severity": f"Unsupported severity '{self.severity}'."})

        if (
            isinstance(self.evaluation_window_seconds, bool)
            or not isinstance(self.evaluation_window_seconds, int)
            or self.evaluation_window_seconds < MIN_EVALUATION_WINDOW_SECONDS
            or self.evaluation_window_seconds > MAX_EVALUATION_WINDOW_SECONDS
        ):
            raise ValidationError(
                {
                    "evaluation_window_seconds": (
                        f"evaluation_window_seconds must be between {MIN_EVALUATION_WINDOW_SECONDS} "
                        f"and {MAX_EVALUATION_WINDOW_SECONDS}."
                    )
                }
            )

        if (
            isinstance(self.cooldown_seconds, bool)
            or not isinstance(self.cooldown_seconds, int)
            or self.cooldown_seconds < 0
            or self.cooldown_seconds > MAX_COOLDOWN_SECONDS
        ):
            raise ValidationError(
                {
                    "cooldown_seconds": (
                        f"cooldown_seconds must be between 0 and {MAX_COOLDOWN_SECONDS}."
                    )
                }
            )

        self.condition_config = validate_rule_condition_config(
            self.rule_type,
            self.condition_config,
        )
        self.routing_config = validate_routing_config(self.routing_config)
        self.grouping_config = validate_grouping_config(self.grouping_config)

        if self.service_id is not None and self.organization_id is not None:
            if self.service.organization_id != self.organization_id:
                raise ValidationError(
                    {"service": "Alert rule service must belong to the same organization."}
                )

        if self.environment_id is not None and self.service_id is not None:
            if self.environment.service_id != self.service_id:
                raise ValidationError(
                    {"environment": "Alert rule environment must belong to the target service."}
                )

        if self.owner_team_id is not None and self.organization_id is not None:
            if self.owner_team.organization_id != self.organization_id:
                raise ValidationError(
                    {"owner_team": "Alert rule owner_team must belong to the same organization."}
                )

        if self.assigned_membership_id is not None:
            if self.organization_id is not None and self.assigned_membership.organization_id != self.organization_id:
                raise ValidationError(
                    {"assigned_membership": "Assigned membership must belong to the same organization."}
                )
            if not self.assigned_membership.is_active_member:
                raise ValidationError(
                    {"assigned_membership": "Assigned membership must be active."}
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

        if self.is_archived:
            if self.is_enabled:
                raise ValidationError(
                    {"is_enabled": "Archived alert rules cannot be enabled."}
                )
            if self.archived_at is None:
                self.archived_at = timezone.now()
        elif self.archived_at is not None:
            raise ValidationError(
                {"archived_at": "Non-archived alert rules cannot have archived_at set."}
            )

    def save(self, *args: Any, **kwargs: Any) -> None:
        self.clean()
        super().save(*args, **kwargs)

    def delete(self, *args: Any, **kwargs: Any) -> tuple[int, dict[str, int]]:
        raise ValidationError(
            "Alert rules cannot be hard-deleted; archive the rule instead."
        )

    def __str__(self) -> str:
        env_part = f"/{self.environment.slug}" if self.environment_id else "/*"
        return f"{self.organization.slug}:{self.service.slug}{env_part} [{self.rule_type}] {self.name}"


class Alert(UUIDTimestampedModel):
    """Actionable correlated alert record produced from rule evaluation."""

    class Status(models.TextChoices):
        OPEN = "open", "Open"
        ACKNOWLEDGED = "acknowledged", "Acknowledged"
        SNOOZED = "snoozed", "Snoozed"
        RESOLVED = "resolved", "Resolved"
        REOPENED = "reopened", "Reopened"

    ACTIVE_STATUSES: tuple[str, ...] = (
        Status.OPEN,
        Status.ACKNOWLEDGED,
        Status.SNOOZED,
        Status.REOPENED,
    )

    organization = models.ForeignKey(
        "organizations.Organization",
        on_delete=models.PROTECT,
        related_name="alerts",
    )
    service = models.ForeignKey(
        "services.Service",
        on_delete=models.PROTECT,
        related_name="alerts",
    )
    environment = models.ForeignKey(
        "services.Environment",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="alerts",
    )
    rule = models.ForeignKey(
        AlertRule,
        on_delete=models.PROTECT,
        related_name="alerts",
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
        max_length=16,
        choices=Status.choices,
        default=Status.OPEN,
        db_index=True,
    )
    first_detected_at = models.DateTimeField(db_index=True)
    last_detected_at = models.DateTimeField(db_index=True)
    last_notified_at = models.DateTimeField(null=True, blank=True)
    occurrence_count = models.PositiveIntegerField(default=1)
    fingerprint = models.CharField(max_length=64, db_index=True)
    group_key = models.CharField(max_length=128, blank=True, default="", db_index=True)

    assigned_team = models.ForeignKey(
        "organizations.Team",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="assigned_alerts",
    )
    assigned_membership = models.ForeignKey(
        "organizations.OrganizationMembership",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="assigned_alerts",
    )
    escalation_level = models.PositiveSmallIntegerField(default=0)
    last_escalated_at = models.DateTimeField(null=True, blank=True)

    snoozed_until = models.DateTimeField(null=True, blank=True, db_index=True)
    snoozed_at = models.DateTimeField(null=True, blank=True)
    snoozed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="snoozed_alerts",
    )
    snoozed_by_membership = models.ForeignKey(
        "organizations.OrganizationMembership",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="snoozed_alerts",
    )
    snooze_reason = models.TextField(blank=True, default="")

    acknowledged_at = models.DateTimeField(null=True, blank=True)
    acknowledged_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="acknowledged_alerts",
    )
    acknowledged_by_membership = models.ForeignKey(
        "organizations.OrganizationMembership",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="acknowledged_alerts",
    )
    resolved_at = models.DateTimeField(null=True, blank=True)
    resolved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="resolved_alerts",
    )
    resolved_by_membership = models.ForeignKey(
        "organizations.OrganizationMembership",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="resolved_alerts",
    )
    reopened_at = models.DateTimeField(null=True, blank=True)
    reopened_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="reopened_alerts",
    )
    reopened_by_membership = models.ForeignKey(
        "organizations.OrganizationMembership",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="reopened_alerts",
    )
    last_log_event = models.ForeignKey(
        "telemetry.LogEvent",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="latest_for_alerts",
    )
    last_metric_point = models.ForeignKey(
        "telemetry.MetricPoint",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="latest_for_alerts",
    )

    class Meta:
        db_table = "alerts_alert"
        ordering = ["-last_detected_at", "-created_at"]
        verbose_name = "Alert"
        verbose_name_plural = "Alerts"
        constraints = [
            models.UniqueConstraint(
                fields=["organization", "service", "fingerprint"],
                condition=Q(status__in=["open", "acknowledged", "snoozed", "reopened"]),
                name="uniq_active_alert_correlation_fp",
            ),
            models.CheckConstraint(
                condition=Q(
                    status__in=["open", "acknowledged", "snoozed", "resolved", "reopened"]
                ),
                name="chk_alert_valid_status",
            ),
            models.CheckConstraint(
                condition=~Q(status="snoozed") | Q(snoozed_until__isnull=False),
                name="chk_alert_snoozed_requires_until",
            ),
            models.CheckConstraint(
                condition=Q(escalation_level__gte=0) & Q(escalation_level__lte=MAX_ESCALATION_LEVEL),
                name="chk_alert_escalation_level_bounds",
            ),
            models.CheckConstraint(
                condition=Q(occurrence_count__gte=1),
                name="chk_alert_occurrence_gte_1",
            ),
            models.CheckConstraint(
                condition=Q(monitoring_module__in=CanonicalModule.values),
                name="chk_alert_canonical_mod",
            ),
            models.CheckConstraint(
                condition=Q(severity__in=["debug", "info", "warning", "error", "critical"]),
                name="chk_alert_valid_severity",
            ),
        ]
        indexes = [
            models.Index(
                fields=["organization", "status", "-last_detected_at"],
                name="idx_alert_org_status_det",
            ),
            models.Index(
                fields=["organization", "service", "environment", "status", "-last_detected_at"],
                name="idx_alert_scope_status_det",
            ),
            models.Index(
                fields=["organization", "group_key", "status"],
                name="idx_alert_org_group_st",
            ),
            models.Index(
                fields=["organization", "assigned_team", "status"],
                name="idx_alert_org_asgn_st",
            ),
        ]

    @property
    def is_active(self) -> bool:
        """Return True when alert is in OPEN, ACKNOWLEDGED, SNOOZED, or REOPENED state."""
        return self.status in self.ACTIVE_STATUSES

    def clean(self) -> None:
        super().clean()
        self.title = (self.title or "").strip()
        if not self.title:
            raise ValidationError({"title": "Alert title cannot be blank."})

        self.monitoring_module = normalize_canonical_module_code(self.monitoring_module)

        if self.severity not in LogEvent.Severity.values:
            raise ValidationError({"severity": f"Unsupported severity '{self.severity}'."})
        if self.status not in self.Status.values:
            raise ValidationError({"status": f"Unsupported alert status '{self.status}'."})
        fp = self.fingerprint.strip().lower() if isinstance(self.fingerprint, str) else ""
        if not _SHA256_HEX_RE.fullmatch(fp):
            raise ValidationError(
                {"fingerprint": "Alert fingerprint must be a 64-character SHA-256 hex digest."}
            )
        self.fingerprint = fp
        if self.occurrence_count < 1:
            raise ValidationError(
                {"occurrence_count": "Alert occurrence_count must be >= 1."}
            )
        if self.escalation_level < 0 or self.escalation_level > MAX_ESCALATION_LEVEL:
            raise ValidationError(
                {"escalation_level": f"escalation_level must be between 0 and {MAX_ESCALATION_LEVEL}."}
            )
        if self.status == self.Status.SNOOZED and self.snoozed_until is None:
            raise ValidationError(
                {"snoozed_until": "Snoozed alerts must specify snoozed_until."}
            )

        if self.service_id is not None and self.organization_id is not None:
            if self.service.organization_id != self.organization_id:
                raise ValidationError(
                    {"service": "Alert service must belong to the same organization."}
                )

        if self.environment_id is not None and self.service_id is not None:
            if self.environment.service_id != self.service_id:
                raise ValidationError(
                    {"environment": "Alert environment must belong to the target service."}
                )

        if self.assigned_team_id is not None and self.organization_id is not None:
            if self.assigned_team.organization_id != self.organization_id:
                raise ValidationError(
                    {"assigned_team": "Assigned team must belong to the same organization."}
                )

        if self.assigned_membership_id is not None and self.organization_id is not None:
            if self.assigned_membership.organization_id != self.organization_id:
                raise ValidationError(
                    {"assigned_membership": "Assigned membership must belong to the same organization."}
                )
            if not self.assigned_membership.is_active_member:
                raise ValidationError(
                    {"assigned_membership": "Assigned membership must be active."}
                )

        if self.rule_id is not None:
            if self.organization_id is not None and self.rule.organization_id != self.organization_id:
                raise ValidationError(
                    {"rule": "Alert rule must belong to the same organization."}
                )
            if self.service_id is not None and self.rule.service_id != self.service_id:
                raise ValidationError(
                    {"rule": "Alert rule must belong to the same service."}
                )
            if (
                self._state.adding
                and self.rule.environment_id is not None
                and self.environment_id != self.rule.environment_id
            ):
                raise ValidationError(
                    {"environment": "Alert environment must match the scoped rule environment."}
                )

        if self.last_log_event_id is not None:
            if (
                self.organization_id is not None
                and self.last_log_event.organization_id != self.organization_id
            ):
                raise ValidationError(
                    {"last_log_event": "Linked LogEvent must belong to the same organization."}
                )
            if self.service_id is not None and self.last_log_event.service_id != self.service_id:
                raise ValidationError(
                    {"last_log_event": "Linked LogEvent must belong to the same service."}
                )
            if (
                self.environment_id is not None
                and self.last_log_event.environment_id != self.environment_id
            ):
                raise ValidationError(
                    {"last_log_event": "Linked LogEvent must match alert environment."}
                )

        if self.last_metric_point_id is not None:
            if (
                self.organization_id is not None
                and self.last_metric_point.organization_id != self.organization_id
            ):
                raise ValidationError(
                    {"last_metric_point": "Linked MetricPoint must belong to same organization."}
                )
            if self.service_id is not None and self.last_metric_point.service_id != self.service_id:
                raise ValidationError(
                    {"last_metric_point": "Linked MetricPoint must belong to same service."}
                )
            if (
                self.environment_id is not None
                and self.last_metric_point.environment_id != self.environment_id
            ):
                raise ValidationError(
                    {"last_metric_point": "Linked MetricPoint must match alert environment."}
                )

        for field_name, membership, actor_id in (
            ("acknowledged_by_membership", self.acknowledged_by_membership, self.acknowledged_by_id),
            ("snoozed_by_membership", self.snoozed_by_membership, self.snoozed_by_id),
            ("resolved_by_membership", self.resolved_by_membership, self.resolved_by_id),
            ("reopened_by_membership", self.reopened_by_membership, self.reopened_by_id),
        ):
            if membership is not None:
                if self.organization_id is not None and membership.organization_id != self.organization_id:
                    raise ValidationError(
                        {field_name: "Actor membership must belong to the same organization."}
                    )
                if actor_id is not None and membership.user_id != actor_id:
                    raise ValidationError(
                        {field_name: "Actor membership must match the corresponding actor user."}
                    )

    def save(self, *args: Any, **kwargs: Any) -> None:
        self.clean()
        super().save(*args, **kwargs)

    def delete(self, *args: Any, **kwargs: Any) -> tuple[int, dict[str, int]]:
        raise ValidationError("Alerts cannot be hard-deleted; preserve historical alerts.")

    def __str__(self) -> str:
        return f"{self.organization.slug}:{self.service.slug} [{self.status}] {self.title}"


class AlertSuppressionRule(UUIDTimestampedModel):
    """Scheduled maintenance or suppression rule scoped strictly to Organization/Service/Env."""

    organization = models.ForeignKey(
        "organizations.Organization",
        on_delete=models.PROTECT,
        related_name="alert_suppression_rules",
    )
    name = models.CharField(max_length=160)
    description = models.TextField(blank=True, default="")
    service = models.ForeignKey(
        "services.Service",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="alert_suppression_rules",
    )
    environment = models.ForeignKey(
        "services.Environment",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="alert_suppression_rules",
    )
    rule = models.ForeignKey(
        AlertRule,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="suppression_rules",
    )
    monitoring_module = models.CharField(
        max_length=32,
        blank=True,
        default="",
        db_index=True,
    )
    max_severity = models.CharField(
        max_length=16,
        choices=LogEvent.Severity.choices,
        default=LogEvent.Severity.ERROR,
    )
    allow_critical_suppression = models.BooleanField(default=False)
    starts_at = models.DateTimeField(db_index=True)
    ends_at = models.DateTimeField(db_index=True)
    reason = models.TextField(blank=True, default="")

    is_revoked = models.BooleanField(default=False, db_index=True)
    revoked_at = models.DateTimeField(null=True, blank=True)
    revoked_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="revoked_alert_suppression_rules",
    )
    revoked_by_membership = models.ForeignKey(
        "organizations.OrganizationMembership",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="revoked_alert_suppression_rules",
    )

    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="created_alert_suppression_rules",
    )
    created_by_membership = models.ForeignKey(
        "organizations.OrganizationMembership",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="created_alert_suppression_rules",
    )

    class Meta:
        db_table = "alerts_suppression_rule"
        ordering = ["-starts_at", "-created_at"]
        verbose_name = "Alert Suppression Rule"
        verbose_name_plural = "Alert Suppression Rules"
        constraints = [
            models.CheckConstraint(
                condition=Q(ends_at__gt=F("starts_at")),
                name="chk_alert_supp_window",
            ),
            models.CheckConstraint(
                condition=Q(max_severity__in=["debug", "info", "warning", "error", "critical"]),
                name="chk_alert_supp_max_sev",
            ),
            models.CheckConstraint(
                condition=Q(allow_critical_suppression=True) | ~Q(max_severity="critical"),
                name="chk_alert_supp_crit_guard",
            ),
            models.CheckConstraint(
                condition=Q(monitoring_module="") | Q(monitoring_module__in=CanonicalModule.values),
                name="chk_alert_supp_mod_valid",
            ),
        ]
        indexes = [
            models.Index(
                fields=["organization", "is_revoked", "starts_at", "ends_at"],
                name="idx_alert_supp_org_win",
            ),
            models.Index(
                fields=["organization", "service", "is_revoked", "ends_at"],
                name="idx_alert_supp_svc_win",
            ),
        ]

    def is_currently_active(self, now: Any = None) -> bool:
        ref = now or timezone.now()
        return (not self.is_revoked) and (self.starts_at <= ref < self.ends_at)

    def clean(self) -> None:
        super().clean()
        self.name = (self.name or "").strip()
        if not self.name:
            raise ValidationError({"name": "Suppression rule name cannot be blank."})

        if self.monitoring_module:
            self.monitoring_module = normalize_canonical_module_code(self.monitoring_module)

        if self.max_severity not in LogEvent.Severity.values:
            raise ValidationError({"max_severity": f"Unsupported max_severity '{self.max_severity}'."})

        if self.starts_at is None or self.ends_at is None:
            raise ValidationError({"ends_at": "Both starts_at and ends_at are required."})
        if self.ends_at <= self.starts_at:
            raise ValidationError({"ends_at": "Suppression ends_at must be strictly after starts_at."})

        if self.max_severity == LogEvent.Severity.CRITICAL and not self.allow_critical_suppression:
            raise ValidationError(
                {
                    "max_severity": (
                        "Critical alerts cannot be suppressed unless allow_critical_suppression=True "
                        "is explicitly enabled."
                    )
                }
            )
        if self.allow_critical_suppression and len((self.reason or "").strip()) < 8:
            raise ValidationError(
                {
                    "reason": (
                        "Suppressing critical alerts requires an explicit operational reason "
                        "(minimum 8 characters)."
                    )
                }
            )

        if self.service_id is not None and self.organization_id is not None:
            if self.service.organization_id != self.organization_id:
                raise ValidationError(
                    {"service": "Suppression service must belong to the same organization."}
                )

        if self.environment_id is not None:
            if self.organization_id is not None and self.environment.service.organization_id != self.organization_id:
                raise ValidationError(
                    {"environment": "Suppression environment must belong to the same organization."}
                )
            if self.service_id is not None and self.environment.service_id != self.service_id:
                raise ValidationError(
                    {"environment": "Suppression environment must belong to the selected service."}
                )
            if self.service_id is None:
                self.service = self.environment.service

        if self.rule_id is not None:
            if self.organization_id is not None and self.rule.organization_id != self.organization_id:
                raise ValidationError(
                    {"rule": "Suppression target rule must belong to the same organization."}
                )
            if self.service_id is not None and self.rule.service_id != self.service_id:
                raise ValidationError(
                    {"rule": "Suppression target rule must belong to the selected service."}
                )
            if self.service_id is None:
                self.service = self.rule.service

        for field_name, membership, actor_id in (
            ("created_by_membership", self.created_by_membership, self.created_by_id),
            ("revoked_by_membership", self.revoked_by_membership, self.revoked_by_id),
        ):
            if membership is not None:
                if self.organization_id is not None and membership.organization_id != self.organization_id:
                    raise ValidationError(
                        {field_name: "Membership must belong to the same organization."}
                    )
                if actor_id is not None and membership.user_id != actor_id:
                    raise ValidationError(
                        {field_name: "Membership must match the corresponding actor user."}
                    )

        if self.is_revoked and self.revoked_at is None:
            self.revoked_at = timezone.now()

    def save(self, *args: Any, **kwargs: Any) -> None:
        self.clean()
        super().save(*args, **kwargs)

    def delete(self, *args: Any, **kwargs: Any) -> tuple[int, dict[str, int]]:
        raise ValidationError(
            "Suppression rules cannot be hard-deleted; revoke the window instead."
        )

    def __str__(self) -> str:
        return f"{self.organization.slug}:suppression[{self.name}]"


class AlertRuleEvaluation(UUIDTimestampedModel):
    """Idempotent evaluation and evidence record linking (AlertRule, signal, Alert)."""

    class Outcome(models.TextChoices):
        NOT_MATCHED = "not_matched", "Not Matched"
        CREATED_ALERT = "created_alert", "Created Alert"
        UPDATED_ALERT = "updated_alert", "Updated Alert"
        COOLDOWN_SUPPRESSED = "cooldown_suppressed", "Cooldown Suppressed"
        MAINTENANCE_SUPPRESSED = "maintenance_suppressed", "Maintenance Suppressed"
        SNOOZE_SUPPRESSED = "snooze_suppressed", "Snooze Suppressed"
        INSUFFICIENT_TELEMETRY = "insufficient_telemetry", "Insufficient Telemetry"
        REOPENED_ALERT = "reopened_alert", "Reopened Alert"
        RESOLVED_RETAINED = "resolved_retained", "Resolved Retained"
        AUTO_RESOLVED = "auto_resolved", "Auto Resolved"

    class EvaluationSource(models.TextChoices):
        TELEMETRY = "telemetry", "Telemetry"
        SLO_EVALUATION = "slo_evaluation", "SLO Evaluation"
        SERVICE_HEALTH = "service_health", "Service Health"
        MANUAL_EVALUATION = "manual_evaluation", "Manual Evaluation"

    organization = models.ForeignKey(
        "organizations.Organization",
        on_delete=models.PROTECT,
        related_name="alert_rule_evaluations",
    )
    rule = models.ForeignKey(
        AlertRule,
        on_delete=models.PROTECT,
        related_name="evaluations",
    )
    log_event = models.ForeignKey(
        "telemetry.LogEvent",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="alert_evaluations",
    )
    metric_point = models.ForeignKey(
        "telemetry.MetricPoint",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="alert_evaluations",
    )
    alert = models.ForeignKey(
        Alert,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="event_links",
    )
    suppression_rule = models.ForeignKey(
        AlertSuppressionRule,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="suppressed_evaluations",
    )
    evaluation_source = models.CharField(
        max_length=32,
        choices=EvaluationSource.choices,
        default=EvaluationSource.TELEMETRY,
        db_index=True,
    )
    matched = models.BooleanField(default=False, db_index=True)
    outcome = models.CharField(
        max_length=32,
        choices=Outcome.choices,
        db_index=True,
    )
    metric_snapshot = models.JSONField(default=dict, blank=True)

    class Meta:
        db_table = "alerts_rule_evaluation"
        ordering = ["-created_at"]
        verbose_name = "Alert Rule Evaluation"
        verbose_name_plural = "Alert Rule Evaluations"
        constraints = [
            models.UniqueConstraint(
                fields=["rule", "log_event"],
                condition=Q(log_event__isnull=False),
                name="uniq_alert_eval_rule_event",
            ),
            models.UniqueConstraint(
                fields=["rule", "metric_point"],
                condition=Q(metric_point__isnull=False),
                name="uniq_alert_eval_rule_metric_pt",
            ),
            models.CheckConstraint(
                condition=Q(
                    outcome__in=[
                        "not_matched",
                        "created_alert",
                        "updated_alert",
                        "cooldown_suppressed",
                        "maintenance_suppressed",
                        "snooze_suppressed",
                        "insufficient_telemetry",
                        "reopened_alert",
                        "resolved_retained",
                        "auto_resolved",
                    ]
                ),
                name="chk_alert_eval_valid_outcome",
            ),
            models.CheckConstraint(
                condition=Q(
                    evaluation_source__in=[
                        "telemetry",
                        "slo_evaluation",
                        "service_health",
                        "manual_evaluation",
                    ]
                ),
                name="chk_alert_eval_valid_source",
            ),
        ]
        indexes = [
            models.Index(
                fields=["organization", "rule", "-created_at"],
                name="idx_alert_eval_rule_ts",
            ),
            models.Index(
                fields=["alert", "-created_at"],
                name="idx_alert_eval_alert_ts",
            ),
        ]

    def clean(self) -> None:
        super().clean()
        if self.rule_id is not None and self.organization_id is not None:
            if self.rule.organization_id != self.organization_id:
                raise ValidationError(
                    {"rule": "Evaluation rule must belong to the same organization."}
                )
        if self.evaluation_source not in self.EvaluationSource.values:
            raise ValidationError(
                {"evaluation_source": f"Unsupported evaluation_source '{self.evaluation_source}'."}
            )
        if (
            self.evaluation_source == self.EvaluationSource.TELEMETRY
            and self.log_event_id is None
            and self.metric_point_id is None
        ):
            raise ValidationError(
                {"log_event": "Telemetry evaluation requires either a LogEvent or a MetricPoint."}
            )
        if self.log_event_id is not None:
            if self.organization_id is not None and self.log_event.organization_id != self.organization_id:
                raise ValidationError(
                    {"log_event": "Evaluation LogEvent must belong to the same organization."}
                )
            if self.rule_id is not None and self.log_event.service_id != self.rule.service_id:
                raise ValidationError(
                    {"log_event": "Evaluation LogEvent must belong to the rule's service."}
                )
        if self.metric_point_id is not None:
            if self.organization_id is not None and self.metric_point.organization_id != self.organization_id:
                raise ValidationError(
                    {"metric_point": "Evaluation MetricPoint must belong to the same organization."}
                )
            if self.rule_id is not None and self.metric_point.service_id != self.rule.service_id:
                raise ValidationError(
                    {"metric_point": "Evaluation MetricPoint must belong to the rule's service."}
                )
        if self.alert_id is not None and self.organization_id is not None:
            if self.alert.organization_id != self.organization_id:
                raise ValidationError(
                    {"alert": "Evaluation alert must belong to the same organization."}
                )
        if self.suppression_rule_id is not None and self.organization_id is not None:
            if self.suppression_rule.organization_id != self.organization_id:
                raise ValidationError(
                    {"suppression_rule": "Suppression rule must belong to the same organization."}
                )

    def save(self, *args: Any, **kwargs: Any) -> None:
        self.clean()
        super().save(*args, **kwargs)

    def delete(self, *args: Any, **kwargs: Any) -> tuple[int, dict[str, int]]:
        raise ValidationError(
            "Alert rule evaluation records cannot be hard-deleted."
        )

    def __str__(self) -> str:
        return f"eval({self.rule_id}, {self.evaluation_source}) -> {self.outcome}"


# ---------------------------------------------------------------------------
# L7 Alert Intelligence, Transition History, Persisted Groups & Deduplication
# ---------------------------------------------------------------------------


class AlertStateTransitionQuerySet(models.QuerySet["AlertStateTransition"]):
    """Enforce append-only immutability on queryset mutations."""

    def update(self, **kwargs: Any) -> int:
        raise ValidationError(
            "AlertStateTransition records are append-only and cannot be modified."
        )

    def delete(self) -> tuple[int, dict[str, int]]:
        raise ValidationError(
            "AlertStateTransition records are append-only and cannot be deleted."
        )


class AlertStateTransition(UUIDTimestampedModel):
    """Immutable lifecycle, assignment, escalation, and incident-link transition audit log."""

    class Action(models.TextChoices):
        CREATED = "created", "Alert Created"
        ACKNOWLEDGED = "acknowledged", "Acknowledged"
        RESOLVED = "resolved", "Resolved"
        AUTO_RESOLVED = "auto_resolved", "Auto Resolved"
        REOPENED = "reopened", "Reopened"
        SNOOZED = "snoozed", "Snoozed"
        UNSNOOZED = "unsnoozed", "Unsnoozed"
        ASSIGNED = "assigned", "Assigned"
        ESCALATED = "escalated", "Escalated"
        INCIDENT_CREATED = "incident_created", "Incident Created"
        INCIDENT_LINKED = "incident_linked", "Incident Linked"
        GROUP_UPDATED = "group_updated", "Group Updated"
        DUPLICATE_DECIDED = "duplicate_decided", "Duplicate Decision Recorded"
        FALSE_POSITIVE_DECIDED = "false_positive_decided", "False Positive Decision Recorded"

    organization = models.ForeignKey(
        "organizations.Organization",
        on_delete=models.PROTECT,
        related_name="alert_state_transitions",
    )
    alert = models.ForeignKey(
        Alert,
        on_delete=models.PROTECT,
        related_name="state_transitions",
    )
    from_status = models.CharField(max_length=24, blank=True, default="")
    to_status = models.CharField(max_length=24, blank=True, default="")
    action = models.CharField(
        max_length=32,
        choices=Action.choices,
        db_index=True,
    )
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="alert_state_transitions",
    )
    actor_membership = models.ForeignKey(
        "organizations.OrganizationMembership",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="alert_state_transitions",
    )
    reason = models.TextField(blank=True, default="")
    metadata = models.JSONField(default=dict, blank=True)
    occurred_at = models.DateTimeField(default=timezone.now, db_index=True)

    objects = AlertStateTransitionQuerySet.as_manager()

    class Meta:
        db_table = "alerts_state_transition"
        ordering = ["-occurred_at", "-created_at"]
        verbose_name = "Alert State Transition"
        verbose_name_plural = "Alert State Transitions"
        constraints = [
            models.CheckConstraint(
                condition=Q(
                    action__in=[
                        "created",
                        "acknowledged",
                        "resolved",
                        "auto_resolved",
                        "reopened",
                        "snoozed",
                        "unsnoozed",
                        "assigned",
                        "escalated",
                        "incident_created",
                        "incident_linked",
                        "group_updated",
                        "duplicate_decided",
                        "false_positive_decided",
                    ]
                ),
                name="chk_alert_transition_action",
            ),
        ]
        indexes = [
            models.Index(
                fields=["organization", "alert", "-occurred_at"],
                name="idx_alert_trans_alert_ts",
            ),
            models.Index(
                fields=["organization", "action", "-occurred_at"],
                name="idx_alert_trans_action_ts",
            ),
        ]

    def clean(self) -> None:
        super().clean()
        if self.alert_id is not None and self.organization_id is not None:
            if self.alert.organization_id != self.organization_id:
                raise ValidationError(
                    {"alert": "Transition alert must belong to the same organization."}
                )
        if self.action not in self.Action.values:
            raise ValidationError({"action": f"Unsupported transition action '{self.action}'."})
        if self.actor_membership is not None:
            if self.organization_id is not None and self.actor_membership.organization_id != self.organization_id:
                raise ValidationError(
                    {"actor_membership": "Actor membership must belong to the same organization."}
                )
            if self.actor_id is not None and self.actor_membership.user_id != self.actor_id:
                raise ValidationError(
                    {"actor_membership": "Actor membership must match actor user."}
                )

    def save(self, *args: Any, **kwargs: Any) -> None:
        if not self._state.adding:
            raise ValidationError(
                "AlertStateTransition records are append-only and cannot be modified."
            )
        self.clean()
        super().save(*args, **kwargs)

    def delete(self, *args: Any, **kwargs: Any) -> tuple[int, dict[str, int]]:
        raise ValidationError(
            "AlertStateTransition records are append-only and cannot be deleted."
        )

    def __str__(self) -> str:
        return f"alert({self.alert_id}): {self.action} ({self.from_status}->{self.to_status})"


class AlertGroup(UUIDTimestampedModel):
    """Persisted Alert Group referencing original Alerts without deleting or merging history."""

    class Status(models.TextChoices):
        OPEN = "open", "Open"
        ACKNOWLEDGED = "acknowledged", "Acknowledged"
        RESOLVED = "resolved", "Resolved"

    organization = models.ForeignKey(
        "organizations.Organization",
        on_delete=models.PROTECT,
        related_name="alert_groups",
    )
    service = models.ForeignKey(
        "services.Service",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="alert_groups",
    )
    environment = models.ForeignKey(
        "services.Environment",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="alert_groups",
    )
    group_key = models.CharField(max_length=255, db_index=True)
    title = models.CharField(max_length=240)
    status = models.CharField(
        max_length=24,
        choices=Status.choices,
        default=Status.OPEN,
        db_index=True,
    )
    correlation_basis = models.CharField(max_length=64, default="structured_signals")
    highest_severity = models.CharField(
        max_length=16,
        choices=LogEvent.Severity.choices,
        default=LogEvent.Severity.WARNING,
        db_index=True,
    )
    incident = models.ForeignKey(
        "incidents.Incident",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="linked_alert_groups",
    )
    owner_team = models.ForeignKey(
        "organizations.Team",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="owned_alert_groups",
    )
    assigned_membership = models.ForeignKey(
        "organizations.OrganizationMembership",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="assigned_alert_groups",
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="created_alert_groups",
    )
    created_by_membership = models.ForeignKey(
        "organizations.OrganizationMembership",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="created_alert_groups",
    )
    summary_notes = models.TextField(blank=True, default="")

    class Meta:
        db_table = "alerts_group"
        ordering = ["-updated_at", "-created_at"]
        verbose_name = "Alert Group"
        verbose_name_plural = "Alert Groups"
        constraints = [
            models.UniqueConstraint(
                fields=["organization", "group_key"],
                name="uniq_alert_group_org_key",
            ),
            models.CheckConstraint(
                condition=Q(status__in=["open", "acknowledged", "resolved"]),
                name="chk_alert_group_valid_status",
            ),
            models.CheckConstraint(
                condition=Q(highest_severity__in=["debug", "info", "warning", "error", "critical"]),
                name="chk_alert_group_valid_severity",
            ),
        ]
        indexes = [
            models.Index(
                fields=["organization", "status", "-updated_at"],
                name="idx_alert_group_org_status",
            ),
            models.Index(
                fields=["organization", "incident"],
                name="idx_alert_group_org_inc",
            ),
        ]

    def clean(self) -> None:
        super().clean()
        self.group_key = (self.group_key or "").strip()
        self.title = (self.title or "").strip()
        if not self.group_key:
            raise ValidationError({"group_key": "group_key is required."})
        if not self.title:
            raise ValidationError({"title": "title is required."})
        if self.service is not None and self.organization_id is not None:
            if self.service.organization_id != self.organization_id:
                raise ValidationError({"service": "Service must belong to the same organization."})
        if self.environment is not None:
            if self.service_id is not None and self.environment.service_id != self.service_id:
                raise ValidationError({"environment": "Environment must belong to the group service."})
            if self.organization_id is not None and self.environment.service.organization_id != self.organization_id:
                raise ValidationError({"environment": "Environment must belong to the same organization."})
        if self.incident is not None and self.organization_id is not None:
            if self.incident.organization_id != self.organization_id:
                raise ValidationError({"incident": "Incident must belong to the same organization."})
        if self.owner_team is not None and self.organization_id is not None:
            if self.owner_team.organization_id != self.organization_id:
                raise ValidationError({"owner_team": "Team must belong to the same organization."})
        for field_name, membership, actor_id in (
            ("assigned_membership", self.assigned_membership, None),
            ("created_by_membership", self.created_by_membership, self.created_by_id),
        ):
            if membership is not None:
                if self.organization_id is not None and membership.organization_id != self.organization_id:
                    raise ValidationError({field_name: "Membership must belong to the same organization."})
                if actor_id is not None and membership.user_id != actor_id:
                    raise ValidationError({field_name: "Membership must match actor user."})

    def save(self, *args: Any, **kwargs: Any) -> None:
        self.clean()
        super().save(*args, **kwargs)

    def delete(self, *args: Any, **kwargs: Any) -> tuple[int, dict[str, int]]:
        raise ValidationError(
            "AlertGroup records cannot be hard-deleted; preserve group history."
        )

    def __str__(self) -> str:
        return f"{self.organization.slug}:group[{self.group_key}]"


class AlertGroupMembership(UUIDTimestampedModel):
    """Explainable link between an AlertGroup and an original Alert with explicit classification."""

    class RelationshipClassification(models.TextChoices):
        CONFIRMED_RELATIONSHIP = "confirmed_relationship", "Confirmed Relationship"
        POTENTIAL_RELATIONSHIP = "potential_relationship", "Potential Relationship"
        UNCONFIRMED = "unconfirmed", "Unconfirmed"
        INSUFFICIENT_DATA = "insufficient_data", "Insufficient Data"

    class Origin(models.TextChoices):
        SYSTEM_PROPOSED = "system_proposed", "System Proposed"
        OPERATOR_CONFIRMED = "operator_confirmed", "Operator Confirmed"
        OPERATOR_REJECTED = "operator_rejected", "Operator Rejected"

    organization = models.ForeignKey(
        "organizations.Organization",
        on_delete=models.PROTECT,
        related_name="alert_group_memberships",
    )
    group = models.ForeignKey(
        AlertGroup,
        on_delete=models.PROTECT,
        related_name="memberships",
    )
    alert = models.ForeignKey(
        Alert,
        on_delete=models.PROTECT,
        related_name="group_memberships",
    )
    relationship_classification = models.CharField(
        max_length=32,
        choices=RelationshipClassification.choices,
        default=RelationshipClassification.POTENTIAL_RELATIONSHIP,
        db_index=True,
    )
    origin = models.CharField(
        max_length=24,
        choices=Origin.choices,
        default=Origin.SYSTEM_PROPOSED,
        db_index=True,
    )
    supporting_signals = models.JSONField(default=list, blank=True)
    missing_information = models.JSONField(default=list, blank=True)
    explanation = models.TextField(blank=True, default="")
    decided_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="alert_group_decisions",
    )
    decided_by_membership = models.ForeignKey(
        "organizations.OrganizationMembership",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="alert_group_decisions",
    )
    decided_at = models.DateTimeField(null=True, blank=True)
    operator_note = models.TextField(blank=True, default="")

    class Meta:
        db_table = "alerts_group_membership"
        ordering = ["-created_at"]
        verbose_name = "Alert Group Membership"
        verbose_name_plural = "Alert Group Memberships"
        constraints = [
            models.UniqueConstraint(
                fields=["group", "alert"],
                name="uniq_alert_group_membership",
            ),
            models.CheckConstraint(
                condition=Q(
                    relationship_classification__in=[
                        "confirmed_relationship",
                        "potential_relationship",
                        "unconfirmed",
                        "insufficient_data",
                    ]
                ),
                name="chk_alert_grp_mem_cls",
            ),
            models.CheckConstraint(
                condition=Q(
                    origin__in=[
                        "system_proposed",
                        "operator_confirmed",
                        "operator_rejected",
                    ]
                ),
                name="chk_alert_grp_mem_origin",
            ),
        ]
        indexes = [
            models.Index(
                fields=["organization", "group", "relationship_classification"],
                name="idx_alert_grp_mem_cls",
            ),
            models.Index(
                fields=["organization", "alert"],
                name="idx_alert_grp_mem_alert",
            ),
        ]

    def clean(self) -> None:
        super().clean()
        if self.group_id is not None and self.organization_id is not None:
            if self.group.organization_id != self.organization_id:
                raise ValidationError({"group": "Group must belong to the same organization."})
        if self.alert_id is not None and self.organization_id is not None:
            if self.alert.organization_id != self.organization_id:
                raise ValidationError({"alert": "Alert must belong to the same organization."})
        if not isinstance(self.supporting_signals, list):
            raise ValidationError({"supporting_signals": "supporting_signals must be a list."})
        if not isinstance(self.missing_information, list):
            raise ValidationError({"missing_information": "missing_information must be a list."})
        if self.decided_by_membership is not None:
            if self.organization_id is not None and self.decided_by_membership.organization_id != self.organization_id:
                raise ValidationError(
                    {"decided_by_membership": "Membership must belong to the same organization."}
                )
            if self.decided_by_id is not None and self.decided_by_membership.user_id != self.decided_by_id:
                raise ValidationError(
                    {"decided_by_membership": "Membership must match deciding user."}
                )

    def save(self, *args: Any, **kwargs: Any) -> None:
        self.clean()
        super().save(*args, **kwargs)

    def delete(self, *args: Any, **kwargs: Any) -> tuple[int, dict[str, int]]:
        raise ValidationError(
            "AlertGroupMembership records cannot be hard-deleted; mark rejected instead."
        )

    def __str__(self) -> str:
        return f"group({self.group_id}) <-> alert({self.alert_id}) [{self.relationship_classification}]"


class AlertDuplicateLink(UUIDTimestampedModel):
    """Non-destructive deduplication and false-positive review link between two Alert records."""

    class Classification(models.TextChoices):
        EXACT_DUPLICATE = "exact_duplicate", "Exact Duplicate"
        REPEATED_ALERT = "repeated_alert", "Repeated Alert"
        RELATED_DISTINCT = "related_distinct", "Related Distinct"
        POTENTIAL_DUPLICATE = "potential_duplicate", "Potential Duplicate"
        INSUFFICIENT_EVIDENCE = "insufficient_evidence", "Insufficient Evidence"

    class Origin(models.TextChoices):
        SYSTEM_PROPOSED = "system_proposed", "System Proposed"
        OPERATOR_CONFIRMED = "operator_confirmed", "Operator Confirmed"
        OPERATOR_REJECTED = "operator_rejected", "Operator Rejected"

    organization = models.ForeignKey(
        "organizations.Organization",
        on_delete=models.PROTECT,
        related_name="alert_duplicate_links",
    )
    source_alert = models.ForeignKey(
        Alert,
        on_delete=models.PROTECT,
        related_name="duplicate_links_as_source",
    )
    target_alert = models.ForeignKey(
        Alert,
        on_delete=models.PROTECT,
        related_name="duplicate_links_as_target",
    )
    classification = models.CharField(
        max_length=32,
        choices=Classification.choices,
        default=Classification.INSUFFICIENT_EVIDENCE,
        db_index=True,
    )
    origin = models.CharField(
        max_length=24,
        choices=Origin.choices,
        default=Origin.SYSTEM_PROPOSED,
        db_index=True,
    )
    is_false_positive_confirmed = models.BooleanField(default=False, db_index=True)
    supporting_signals = models.JSONField(default=list, blank=True)
    missing_information = models.JSONField(default=list, blank=True)
    explanation = models.TextField(blank=True, default="")
    decided_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="alert_duplicate_decisions",
    )
    decided_by_membership = models.ForeignKey(
        "organizations.OrganizationMembership",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="alert_duplicate_decisions",
    )
    decided_at = models.DateTimeField(null=True, blank=True)
    operator_note = models.TextField(blank=True, default="")

    class Meta:
        db_table = "alerts_duplicate_link"
        ordering = ["-updated_at", "-created_at"]
        verbose_name = "Alert Duplicate Link"
        verbose_name_plural = "Alert Duplicate Links"
        constraints = [
            models.UniqueConstraint(
                fields=["source_alert", "target_alert"],
                name="uniq_alert_dup_link_pair",
            ),
            models.CheckConstraint(
                condition=~Q(source_alert=F("target_alert")),
                name="chk_alert_dup_not_self",
            ),
            models.CheckConstraint(
                condition=Q(
                    classification__in=[
                        "exact_duplicate",
                        "repeated_alert",
                        "related_distinct",
                        "potential_duplicate",
                        "insufficient_evidence",
                    ]
                ),
                name="chk_alert_dup_valid_cls",
            ),
            models.CheckConstraint(
                condition=Q(
                    origin__in=[
                        "system_proposed",
                        "operator_confirmed",
                        "operator_rejected",
                    ]
                ),
                name="chk_alert_dup_valid_origin",
            ),
        ]
        indexes = [
            models.Index(
                fields=["organization", "classification"],
                name="idx_alert_dup_org_cls",
            ),
            models.Index(
                fields=["organization", "source_alert"],
                name="idx_alert_dup_org_src",
            ),
            models.Index(
                fields=["organization", "target_alert"],
                name="idx_alert_dup_org_tgt",
            ),
        ]

    def clean(self) -> None:
        super().clean()
        if self.source_alert_id is not None and self.target_alert_id is not None:
            if self.source_alert_id == self.target_alert_id:
                raise ValidationError({"target_alert": "An alert cannot be linked as a duplicate of itself."})
        for field_name, alert_obj in (
            ("source_alert", self.source_alert),
            ("target_alert", self.target_alert),
        ):
            if alert_obj is not None and self.organization_id is not None:
                if alert_obj.organization_id != self.organization_id:
                    raise ValidationError({field_name: "Alert must belong to the same organization."})
        if self.is_false_positive_confirmed and self.origin != self.Origin.OPERATOR_CONFIRMED:
            raise ValidationError(
                {
                    "is_false_positive_confirmed": (
                        "False positives can never be auto-confirmed; explicit operator confirmation is required."
                    )
                }
            )
        if self.is_false_positive_confirmed and len((self.operator_note or "").strip()) < 5:
            raise ValidationError(
                {"operator_note": "Confirming a false positive requires a rationale (at least 5 characters)."}
            )
        if not isinstance(self.supporting_signals, list):
            raise ValidationError({"supporting_signals": "supporting_signals must be a list."})
        if not isinstance(self.missing_information, list):
            raise ValidationError({"missing_information": "missing_information must be a list."})
        if self.decided_by_membership is not None:
            if self.organization_id is not None and self.decided_by_membership.organization_id != self.organization_id:
                raise ValidationError(
                    {"decided_by_membership": "Membership must belong to the same organization."}
                )
            if self.decided_by_id is not None and self.decided_by_membership.user_id != self.decided_by_id:
                raise ValidationError(
                    {"decided_by_membership": "Membership must match deciding user."}
                )

    def save(self, *args: Any, **kwargs: Any) -> None:
        self.clean()
        super().save(*args, **kwargs)

    def delete(self, *args: Any, **kwargs: Any) -> tuple[int, dict[str, int]]:
        raise ValidationError(
            "AlertDuplicateLink records cannot be hard-deleted; preserve deduplication history."
        )

    def __str__(self) -> str:
        return f"dup({self.source_alert_id}->{self.target_alert_id}) [{self.classification}]"

