"""Phase 5.5 Alert Engine models: AlertRule, Alert, and AlertRuleEvaluation.

Design invariants:
- LogEvent (normalized signal), AlertRule (policy), and Alert (detected
  actionable signal) are distinct models. Incident management is out of scope.
- Every AlertRule belongs strictly to one Organization and one Service (with
  optional Environment scope), and targets a CanonicalModule.
- Active Alerts enforce database-level uniqueness per (organization, service,
  fingerprint) so concurrent evaluations cannot create duplicate active alerts.
- AlertRuleEvaluation enforces idempotency per (rule, log_event) and preserves
  matching event evidence even during cooldown suppression.
- Hard deletion is blocked on AlertRule, Alert, and AlertRuleEvaluation.
"""

from __future__ import annotations

import re
from typing import Any

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q
from django.utils import timezone

from apps.alerts.validators import (
    MAX_COOLDOWN_SECONDS,
    MAX_EVALUATION_WINDOW_SECONDS,
    MIN_EVALUATION_WINDOW_SECONDS,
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
    """Actionable correlated alert record produced from LogEvent rule evaluation."""

    class Status(models.TextChoices):
        OPEN = "open", "Open"
        ACKNOWLEDGED = "acknowledged", "Acknowledged"
        RESOLVED = "resolved", "Resolved"
        REOPENED = "reopened", "Reopened"

    ACTIVE_STATUSES: tuple[str, ...] = (
        Status.OPEN,
        Status.ACKNOWLEDGED,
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
                condition=Q(status__in=["open", "acknowledged", "reopened"]),
                name="uniq_active_alert_correlation_fp",
            ),
            models.CheckConstraint(
                condition=Q(status__in=["open", "acknowledged", "resolved", "reopened"]),
                name="chk_alert_valid_status",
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
        ]

    @property
    def is_active(self) -> bool:
        """Return True when alert is in OPEN, ACKNOWLEDGED, or REOPENED state."""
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


class AlertRuleEvaluation(UUIDTimestampedModel):
    """Idempotent evaluation and evidence record linking (AlertRule, LogEvent, Alert)."""

    class Outcome(models.TextChoices):
        NOT_MATCHED = "not_matched", "Not Matched"
        CREATED_ALERT = "created_alert", "Created Alert"
        UPDATED_ALERT = "updated_alert", "Updated Alert"
        COOLDOWN_SUPPRESSED = "cooldown_suppressed", "Cooldown Suppressed"
        REOPENED_ALERT = "reopened_alert", "Reopened Alert"
        RESOLVED_RETAINED = "resolved_retained", "Resolved Retained"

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
                        "reopened_alert",
                        "resolved_retained",
                    ]
                ),
                name="chk_alert_eval_valid_outcome",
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
        if self.log_event_id is None and self.metric_point_id is None:
            raise ValidationError(
                {"log_event": "Evaluation requires either a LogEvent or a MetricPoint."}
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

    def save(self, *args: Any, **kwargs: Any) -> None:
        self.clean()
        super().save(*args, **kwargs)

    def delete(self, *args: Any, **kwargs: Any) -> tuple[int, dict[str, int]]:
        raise ValidationError(
            "Alert rule evaluation records cannot be hard-deleted."
        )

    def __str__(self) -> str:
        return f"eval({self.rule_id}, {self.log_event_id}) -> {self.outcome}"
