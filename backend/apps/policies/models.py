"""L8 Operational Policy Engine models.

Design invariants:
- Strictly organization-scoped with optional (Service, Environment) scope.
- Bounded to the 7 approved operational policy categories and the 7 approved
  controlled response actions (no arbitrary code, SQL, or shell execution).
- Does NOT duplicate slos.ReliabilityPolicy (advisory SLO budget guidance) or
  alerts.AlertSuppressionRule (maintenance/suppression windows) or
  alerts.AlertRule (telemetry rule alerting).
- PolicyRevision and PolicyEvaluation are immutable append-only records;
  updates create new revisions and never rewrite historical versions.
- PolicyEvaluation distinguishes `matched`, `not_matched`, `insufficient_data`,
  `unsupported`, and `evaluation_error`, leaving `condition_result=None` when
  data is insufficient, unsupported, or errored.
- PolicyExecution strictly separates recommendation, human approval, and actual
  execution; recommendations are never recorded as executed actions.
- Hard deletion is blocked across all Policy Engine models.
- Source references and metadata reject secret/raw-payload keys.
"""

from __future__ import annotations

from typing import Any

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q
from django.utils import timezone

from apps.core.models import UUIDTimestampedModel
from apps.incidents.models import _validate_timeline_metadata_safe
from apps.telemetry.models import LogEvent


class PolicyCategory(models.TextChoices):
    """Exact 7 bounded categories supported by the Operational Policy Engine."""

    AVAILABILITY = "availability", "Availability"
    ERROR_RATE = "error_rate", "Error Rate"
    LATENCY = "latency", "Latency"
    RESOURCE_UTILIZATION = "resource_utilization", "Resource Utilization"
    ALERT_MANAGEMENT = "alert_management", "Alert Management"
    INCIDENT_RESPONSE = "incident_response", "Incident Response"
    RELIABILITY_SLO = "reliability_slo", "Reliability / SLO"


class PolicyActionType(models.TextChoices):
    """Exact 7 controlled, non-destructive response actions."""

    CREATE_ALERT = "create_alert", "Create Alert"
    CREATE_INCIDENT_FROM_ALERT = "create_incident_from_alert", "Create Incident from Alert"
    LINK_EXISTING_INCIDENT = "link_existing_incident", "Link Existing Incident"
    RECOMMEND_ACTION_ITEM = "recommend_action_item", "Recommend Action Item"
    CREATE_ACTION_ITEM = "create_action_item", "Create Action Item"
    REQUIRE_HUMAN_REVIEW = "require_human_review", "Require Human Review"
    RECORD_OPERATIONAL_RECOMMENDATION = (
        "record_operational_recommendation",
        "Record Operational Recommendation",
    )


class NoHardDeleteQuerySet(models.QuerySet):
    """Prevent hard-deletion of historical policy records via bulk queryset delete."""

    def delete(self) -> tuple[int, dict[str, int]]:
        raise ValidationError(
            "Policy Engine records cannot be hard-deleted; disable or archive policies instead."
        )


class ImmutablePolicyQuerySet(models.QuerySet):
    """Enforce append-only immutability for revisions and evaluations."""

    def update(self, **kwargs: Any) -> int:
        raise ValidationError(
            "This Policy Engine record is immutable and cannot be modified."
        )

    def delete(self) -> tuple[int, dict[str, int]]:
        raise ValidationError(
            "This Policy Engine record is immutable and cannot be deleted."
        )


def _validate_membership_pair(
    *,
    organization_id: Any,
    membership: Any,
    user_id: Any,
    field_name: str,
) -> None:
    if membership is None:
        return
    if organization_id is not None and membership.organization_id != organization_id:
        raise ValidationError(
            {field_name: "Membership must belong to the same organization."}
        )
    if user_id is not None and membership.user_id != user_id:
        raise ValidationError(
            {field_name: "Membership must match the corresponding user."}
        )


def _validate_safe_json_obj(value: Any, *, field_name: str) -> dict[str, Any]:
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise ValidationError({field_name: f"{field_name} must be a JSON object."})
    _validate_timeline_metadata_safe(value, path=field_name)
    return value


class PolicyDomain(models.TextChoices):
    """Four governance domains for OperationalPolicy."""

    OPERATIONAL = "operational", "Operational"
    SECURITY = "security", "Security"
    REGULATORY = "regulatory", "Regulatory"
    EMERGENCY = "emergency", "Emergency"


class PolicyEnforcementMode(models.TextChoices):
    ADVISORY = "advisory", "Advisory"
    REQUIRE_APPROVAL = "require_approval", "Require Approval"
    ENFORCE_BLOCK = "enforce_block", "Enforce Block"
    AUTO_REMEDIATE = "auto_remediate", "Auto Remediate"


class OperationalPolicy(UUIDTimestampedModel):
    """Organization-scoped operational policy with versioned conditions and controlled actions."""

    class Status(models.TextChoices):
        ENABLED = "enabled", "Enabled"
        DISABLED = "disabled", "Disabled"
        ARCHIVED = "archived", "Archived"

    organization = models.ForeignKey(
        "organizations.Organization",
        on_delete=models.PROTECT,
        related_name="operational_policies",
    )
    service = models.ForeignKey(
        "services.Service",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="operational_policies",
    )
    environment = models.ForeignKey(
        "services.Environment",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="operational_policies",
    )
    name = models.CharField(max_length=160)
    description = models.TextField(blank=True, default="")
    category = models.CharField(
        max_length=32,
        choices=PolicyCategory.choices,
        db_index=True,
    )
    status = models.CharField(
        max_length=16,
        choices=Status.choices,
        default=Status.ENABLED,
        db_index=True,
    )
    severity = models.CharField(
        max_length=16,
        choices=LogEvent.Severity.choices,
        default=LogEvent.Severity.WARNING,
        db_index=True,
    )
    condition_config = models.JSONField(default=dict, blank=True)
    evaluation_config = models.JSONField(default=dict, blank=True)
    response_config = models.JSONField(default=dict, blank=True)
    current_version = models.PositiveIntegerField(default=1)

    # --- P1 Policy Governance Extensions (additive, backward-compatible) ---
    domain = models.CharField(
        max_length=24,
        choices=PolicyDomain.choices,
        default=PolicyDomain.OPERATIONAL,
        db_index=True,
    )
    is_mandatory = models.BooleanField(default=False, db_index=True)
    enforcement_mode = models.CharField(
        max_length=24,
        choices=PolicyEnforcementMode.choices,
        default=PolicyEnforcementMode.REQUIRE_APPROVAL,
    )
    source_reference = models.CharField(max_length=255, blank=True, default="")
    source_verified = models.BooleanField(
        default=False,
        help_text="Unverified regulatory sources MUST NOT activate as mandatory legal rules.",
    )
    effective_from = models.DateTimeField(null=True, blank=True, db_index=True)
    expires_at = models.DateTimeField(null=True, blank=True, db_index=True)
    default_action_tier = models.PositiveSmallIntegerField(default=1)

    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="created_operational_policies",
    )
    created_by_membership = models.ForeignKey(
        "organizations.OrganizationMembership",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="created_operational_policies",
    )
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="updated_operational_policies",
    )
    updated_by_membership = models.ForeignKey(
        "organizations.OrganizationMembership",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="updated_operational_policies",
    )
    archived_at = models.DateTimeField(null=True, blank=True)
    archived_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="archived_operational_policies",
    )
    archived_by_membership = models.ForeignKey(
        "organizations.OrganizationMembership",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="archived_operational_policies",
    )
    last_evaluated_at = models.DateTimeField(null=True, blank=True, db_index=True)

    objects = NoHardDeleteQuerySet.as_manager()

    class Meta:
        db_table = "policies_operational_policy"
        ordering = ["-updated_at", "-created_at"]
        verbose_name = "Operational Policy"
        verbose_name_plural = "Operational Policies"
        constraints = [
            models.UniqueConstraint(
                fields=["organization", "name"],
                condition=Q(status__in=["enabled", "disabled"]),
                name="uniq_active_op_policy_org_name",
            ),
            models.CheckConstraint(
                condition=Q(category__in=PolicyCategory.values),
                name="chk_op_policy_valid_category",
            ),
            models.CheckConstraint(
                condition=Q(status__in=["enabled", "disabled", "archived"]),
                name="chk_op_policy_valid_status",
            ),
            models.CheckConstraint(
                condition=Q(severity__in=["debug", "info", "warning", "error", "critical"]),
                name="chk_op_policy_valid_severity",
            ),
            models.CheckConstraint(
                condition=Q(current_version__gte=1),
                name="chk_op_policy_version_pos",
            ),
            models.CheckConstraint(
                condition=Q(domain__in=PolicyDomain.values),
                name="chk_op_policy_valid_domain",
            ),
            models.CheckConstraint(
                condition=Q(enforcement_mode__in=PolicyEnforcementMode.values),
                name="chk_op_policy_valid_enf",
            ),
            models.CheckConstraint(
                condition=Q(default_action_tier__gte=1, default_action_tier__lte=5),
                name="chk_op_policy_tier_1_5",
            ),
        ]
        indexes = [
            models.Index(
                fields=["organization", "status", "category"],
                name="idx_op_pol_org_st_cat",
            ),
            models.Index(
                fields=["organization", "service", "status"],
                name="idx_op_pol_org_svc_st",
            ),
            models.Index(
                fields=["organization", "domain", "status"],
                name="idx_op_pol_org_dom_st",
            ),
        ]

    @property
    def is_enabled(self) -> bool:
        return self.status == self.Status.ENABLED

    @property
    def is_archived(self) -> bool:
        return self.status == self.Status.ARCHIVED

    def clean(self) -> None:
        super().clean()
        self.name = (self.name or "").strip()
        if not self.name:
            raise ValidationError({"name": "Policy name cannot be blank."})
        if self.category not in PolicyCategory.values:
            raise ValidationError({"category": f"Unsupported policy category '{self.category}'."})
        if self.status not in self.Status.values:
            raise ValidationError({"status": f"Unsupported policy status '{self.status}'."})
        if self.severity not in LogEvent.Severity.values:
            raise ValidationError({"severity": f"Unsupported policy severity '{self.severity}'."})
        if self.domain not in PolicyDomain.values:
            raise ValidationError({"domain": f"Unsupported policy domain '{self.domain}'."})
        if self.enforcement_mode not in PolicyEnforcementMode.values:
            raise ValidationError(
                {"enforcement_mode": f"Unsupported enforcement_mode '{self.enforcement_mode}'."}
            )
        if self.default_action_tier is None or not (1 <= int(self.default_action_tier) <= 5):
            raise ValidationError({"default_action_tier": "default_action_tier must be between 1 and 5."})
        if (
            self.domain == PolicyDomain.REGULATORY
            and self.is_mandatory
            and self.status == self.Status.ENABLED
            and not self.source_verified
        ):
            raise ValidationError(
                {
                    "source_verified": (
                        "Unverified mandatory regulatory policies cannot be activated; verify the official source first."
                    )
                }
            )
        if (
            self.effective_from is not None
            and self.expires_at is not None
            and self.expires_at <= self.effective_from
        ):
            raise ValidationError({"expires_at": "expires_at must be later than effective_from."})
        if self.current_version is None or self.current_version < 1:
            raise ValidationError({"current_version": "current_version must be >= 1."})

        self.condition_config = _validate_safe_json_obj(
            self.condition_config, field_name="condition_config"
        )
        self.evaluation_config = _validate_safe_json_obj(
            self.evaluation_config, field_name="evaluation_config"
        )
        self.response_config = _validate_safe_json_obj(
            self.response_config, field_name="response_config"
        )

        if self.service_id is not None and self.organization_id is not None:
            if self.service.organization_id != self.organization_id:
                raise ValidationError(
                    {"service": "Policy service must belong to the same organization."}
                )
        if self.environment_id is not None:
            if self.service_id is None:
                raise ValidationError(
                    {"environment": "Environment scope requires a target service."}
                )
            if self.environment.service_id != self.service_id:
                raise ValidationError(
                    {"environment": "Policy environment must belong to the target service."}
                )

        _validate_membership_pair(
            organization_id=self.organization_id,
            membership=self.created_by_membership,
            user_id=self.created_by_id,
            field_name="created_by_membership",
        )
        _validate_membership_pair(
            organization_id=self.organization_id,
            membership=self.updated_by_membership,
            user_id=self.updated_by_id,
            field_name="updated_by_membership",
        )
        _validate_membership_pair(
            organization_id=self.organization_id,
            membership=self.archived_by_membership,
            user_id=self.archived_by_id,
            field_name="archived_by_membership",
        )

        if self.status == self.Status.ARCHIVED:
            if self.archived_at is None:
                self.archived_at = timezone.now()
        elif self.archived_at is not None:
            raise ValidationError(
                {"archived_at": "Non-archived policies cannot have archived_at set."}
            )

    def save(self, *args: Any, **kwargs: Any) -> None:
        self.clean()
        super().save(*args, **kwargs)

    def delete(self, *args: Any, **kwargs: Any) -> tuple[int, dict[str, int]]:
        raise ValidationError(
            "Operational policies cannot be hard-deleted; archive the policy instead."
        )

    def __str__(self) -> str:
        return f"policy({self.organization.slug}:{self.name} v{self.current_version})"


class PolicyRevision(UUIDTimestampedModel):
    """Immutable version snapshot created whenever an OperationalPolicy is created or changed."""

    organization = models.ForeignKey(
        "organizations.Organization",
        on_delete=models.PROTECT,
        related_name="operational_policy_revisions",
    )
    policy = models.ForeignKey(
        OperationalPolicy,
        on_delete=models.PROTECT,
        related_name="revisions",
    )
    version = models.PositiveIntegerField()
    name = models.CharField(max_length=160)
    description = models.TextField(blank=True, default="")
    category = models.CharField(max_length=32, choices=PolicyCategory.choices)
    status = models.CharField(max_length=16, choices=OperationalPolicy.Status.choices)
    severity = models.CharField(max_length=16, choices=LogEvent.Severity.choices)
    condition_config = models.JSONField(default=dict, blank=True)
    evaluation_config = models.JSONField(default=dict, blank=True)
    response_config = models.JSONField(default=dict, blank=True)
    change_summary = models.CharField(max_length=500, blank=True, default="")
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="created_policy_revisions",
    )
    created_by_membership = models.ForeignKey(
        "organizations.OrganizationMembership",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="created_policy_revisions",
    )

    objects = ImmutablePolicyQuerySet.as_manager()

    class Meta:
        db_table = "policies_policy_revision"
        ordering = ["-version", "-created_at"]
        verbose_name = "Policy Revision"
        verbose_name_plural = "Policy Revisions"
        constraints = [
            models.UniqueConstraint(
                fields=["policy", "version"],
                name="uniq_op_policy_revision_version",
            ),
            models.CheckConstraint(
                condition=Q(version__gte=1),
                name="chk_op_pol_rev_version_pos",
            ),
            models.CheckConstraint(
                condition=Q(category__in=PolicyCategory.values),
                name="chk_op_pol_rev_valid_cat",
            ),
            models.CheckConstraint(
                condition=Q(status__in=["enabled", "disabled", "archived"]),
                name="chk_op_pol_rev_valid_status",
            ),
        ]
        indexes = [
            models.Index(
                fields=["organization", "policy", "-version"],
                name="idx_op_pol_rev_org_pol_ver",
            ),
        ]

    def clean(self) -> None:
        super().clean()
        if not self._state.adding:
            raise ValidationError("Policy revisions are immutable and cannot be modified.")
        if self.version is None or self.version < 1:
            raise ValidationError({"version": "Revision version must be >= 1."})
        if self.policy_id is not None and self.organization_id is not None:
            if self.policy.organization_id != self.organization_id:
                raise ValidationError(
                    {"policy": "Policy revision must belong to the same organization."}
                )
        self.condition_config = _validate_safe_json_obj(
            self.condition_config, field_name="condition_config"
        )
        self.evaluation_config = _validate_safe_json_obj(
            self.evaluation_config, field_name="evaluation_config"
        )
        self.response_config = _validate_safe_json_obj(
            self.response_config, field_name="response_config"
        )
        _validate_membership_pair(
            organization_id=self.organization_id,
            membership=self.created_by_membership,
            user_id=self.created_by_id,
            field_name="created_by_membership",
        )

    def save(self, *args: Any, **kwargs: Any) -> None:
        self.clean()
        super().save(*args, **kwargs)

    def delete(self, *args: Any, **kwargs: Any) -> tuple[int, dict[str, int]]:
        raise ValidationError("Policy revisions are immutable and cannot be deleted.")

    def __str__(self) -> str:
        return f"policy_rev({self.policy_id} v{self.version})"


class PolicyEvaluation(UUIDTimestampedModel):
    """Immutable on-demand evaluation record for one PolicyRevision."""

    class EvaluationStatus(models.TextChoices):
        MATCHED = "matched", "Matched"
        NOT_MATCHED = "not_matched", "Not Matched"
        INSUFFICIENT_DATA = "insufficient_data", "Insufficient Data"
        UNSUPPORTED = "unsupported", "Unsupported"
        EVALUATION_ERROR = "evaluation_error", "Evaluation Error"

    organization = models.ForeignKey(
        "organizations.Organization",
        on_delete=models.PROTECT,
        related_name="operational_policy_evaluations",
    )
    policy = models.ForeignKey(
        OperationalPolicy,
        on_delete=models.PROTECT,
        related_name="evaluations",
    )
    policy_revision = models.ForeignKey(
        PolicyRevision,
        on_delete=models.PROTECT,
        related_name="evaluations",
    )
    service = models.ForeignKey(
        "services.Service",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="operational_policy_evaluations",
    )
    environment = models.ForeignKey(
        "services.Environment",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="operational_policy_evaluations",
    )
    idempotency_key = models.CharField(max_length=160, blank=True, default="", db_index=True)
    condition_result = models.BooleanField(null=True, blank=True)
    evaluation_status = models.CharField(
        max_length=24,
        choices=EvaluationStatus.choices,
        db_index=True,
    )
    evaluated_at = models.DateTimeField(default=timezone.now, db_index=True)
    execution_mode = models.CharField(max_length=24, default="on_demand")
    source_references = models.JSONField(default=dict, blank=True)
    data_completeness = models.JSONField(default=dict, blank=True)
    explanation = models.TextField(blank=True, default="")
    triggered_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="triggered_policy_evaluations",
    )
    triggered_by_membership = models.ForeignKey(
        "organizations.OrganizationMembership",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="triggered_policy_evaluations",
    )

    objects = ImmutablePolicyQuerySet.as_manager()

    class Meta:
        db_table = "policies_policy_evaluation"
        ordering = ["-evaluated_at", "-created_at"]
        verbose_name = "Policy Evaluation"
        verbose_name_plural = "Policy Evaluations"
        constraints = [
            models.UniqueConstraint(
                fields=["policy", "idempotency_key"],
                condition=~Q(idempotency_key=""),
                name="uniq_op_pol_eval_idempotency",
            ),
            models.CheckConstraint(
                condition=Q(
                    evaluation_status__in=[
                        "matched",
                        "not_matched",
                        "insufficient_data",
                        "unsupported",
                        "evaluation_error",
                    ]
                ),
                name="chk_op_pol_eval_valid_status",
            ),
            models.CheckConstraint(
                condition=Q(execution_mode="on_demand"),
                name="chk_op_pol_eval_on_demand_only",
            ),
        ]
        indexes = [
            models.Index(
                fields=["organization", "policy", "-evaluated_at"],
                name="idx_op_pol_eval_pol_ts",
            ),
            models.Index(
                fields=["organization", "evaluation_status", "-evaluated_at"],
                name="idx_op_pol_eval_st_ts",
            ),
        ]

    def clean(self) -> None:
        super().clean()
        if not self._state.adding:
            raise ValidationError("Policy evaluations are immutable and cannot be modified.")
        if self.evaluation_status not in self.EvaluationStatus.values:
            raise ValidationError(
                {"evaluation_status": f"Unsupported evaluation_status '{self.evaluation_status}'."}
            )
        if self.evaluation_status == self.EvaluationStatus.MATCHED and self.condition_result is not True:
            raise ValidationError(
                {"condition_result": "matched evaluation must have condition_result=True."}
            )
        if self.evaluation_status == self.EvaluationStatus.NOT_MATCHED and self.condition_result is not False:
            raise ValidationError(
                {"condition_result": "not_matched evaluation must have condition_result=False."}
            )
        if (
            self.evaluation_status
            in {
                self.EvaluationStatus.INSUFFICIENT_DATA,
                self.EvaluationStatus.UNSUPPORTED,
                self.EvaluationStatus.EVALUATION_ERROR,
            }
            and self.condition_result is not None
        ):
            raise ValidationError(
                {"condition_result": "Non-conclusive evaluation must leave condition_result=None."}
            )
        if self.execution_mode != "on_demand":
            raise ValidationError(
                {"execution_mode": "Only on_demand evaluation mode is supported in this deployment."}
            )
        if self.policy_id is not None and self.organization_id is not None:
            if self.policy.organization_id != self.organization_id:
                raise ValidationError(
                    {"policy": "Evaluation policy must belong to the same organization."}
                )
        if self.policy_revision_id is not None and self.policy_id is not None:
            if self.policy_revision.policy_id != self.policy_id:
                raise ValidationError(
                    {"policy_revision": "Evaluation revision must belong to the evaluated policy."}
                )
        self.idempotency_key = (self.idempotency_key or "").strip()[:160]
        self.source_references = _validate_safe_json_obj(
            self.source_references, field_name="source_references"
        )
        self.data_completeness = _validate_safe_json_obj(
            self.data_completeness, field_name="data_completeness"
        )
        _validate_membership_pair(
            organization_id=self.organization_id,
            membership=self.triggered_by_membership,
            user_id=self.triggered_by_id,
            field_name="triggered_by_membership",
        )

    def save(self, *args: Any, **kwargs: Any) -> None:
        self.clean()
        super().save(*args, **kwargs)

    def delete(self, *args: Any, **kwargs: Any) -> tuple[int, dict[str, int]]:
        raise ValidationError("Policy evaluations are immutable and cannot be deleted.")

    def __str__(self) -> str:
        return f"policy_eval({self.policy_id} [{self.evaluation_status}])"


class PolicyExecution(UUIDTimestampedModel):
    """Controlled response execution/recommendation linked to a PolicyEvaluation.

    Strictly separates recommendation, approval, and actual execution:
    - `recommended`: advisory only; NEVER reported as executed.
    - `pending_approval`: waiting for explicit human approval + rationale.
    - `approved`: human approved and ready / transitioning to execution.
    - `rejected`: human rejected; will not execute.
    - `executed`: idempotently performed a real domain action.
    - `failed`: attempted execution failed safely; eligible for retry if attempts < max_attempts.
    - `skipped`: skipped safely (e.g. policy disabled, condition not matched, duplicate target).
    """

    class Status(models.TextChoices):
        RECOMMENDED = "recommended", "Recommended"
        PENDING_APPROVAL = "pending_approval", "Pending Approval"
        APPROVED = "approved", "Approved"
        REJECTED = "rejected", "Rejected"
        EXECUTED = "executed", "Executed"
        FAILED = "failed", "Failed"
        SKIPPED = "skipped", "Skipped"

    organization = models.ForeignKey(
        "organizations.Organization",
        on_delete=models.PROTECT,
        related_name="operational_policy_executions",
    )
    policy = models.ForeignKey(
        OperationalPolicy,
        on_delete=models.PROTECT,
        related_name="executions",
    )
    policy_revision = models.ForeignKey(
        PolicyRevision,
        on_delete=models.PROTECT,
        related_name="executions",
    )
    evaluation = models.ForeignKey(
        PolicyEvaluation,
        on_delete=models.PROTECT,
        related_name="executions",
    )
    action_type = models.CharField(
        max_length=48,
        choices=PolicyActionType.choices,
        db_index=True,
    )
    action_config = models.JSONField(default=dict, blank=True)
    status = models.CharField(
        max_length=24,
        choices=Status.choices,
        default=Status.RECOMMENDED,
        db_index=True,
    )
    requires_approval = models.BooleanField(default=True)
    idempotency_key = models.CharField(max_length=180, db_index=True)
    target_type = models.CharField(max_length=48, blank=True, default="")
    target_id = models.CharField(max_length=64, blank=True, default="")
    result_summary = models.TextField(blank=True, default="")
    error_message = models.TextField(blank=True, default="")
    attempt_count = models.PositiveIntegerField(default=0)
    max_attempts = models.PositiveIntegerField(default=3)

    decided_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="decided_policy_executions",
    )
    decided_by_membership = models.ForeignKey(
        "organizations.OrganizationMembership",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="decided_policy_executions",
    )
    decided_at = models.DateTimeField(null=True, blank=True)
    decision_note = models.CharField(max_length=500, blank=True, default="")
    executed_at = models.DateTimeField(null=True, blank=True)
    executed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="executed_policy_executions",
    )

    objects = NoHardDeleteQuerySet.as_manager()

    class Meta:
        db_table = "policies_policy_execution"
        ordering = ["-created_at"]
        verbose_name = "Policy Execution"
        verbose_name_plural = "Policy Executions"
        constraints = [
            models.UniqueConstraint(
                fields=["organization", "idempotency_key"],
                name="uniq_op_pol_exec_org_idemp",
            ),
            models.CheckConstraint(
                condition=Q(action_type__in=PolicyActionType.values),
                name="chk_op_pol_exec_valid_action",
            ),
            models.CheckConstraint(
                condition=Q(
                    status__in=[
                        "recommended",
                        "pending_approval",
                        "approved",
                        "rejected",
                        "executed",
                        "failed",
                        "skipped",
                    ]
                ),
                name="chk_op_pol_exec_valid_status",
            ),
            models.CheckConstraint(
                condition=Q(max_attempts__gte=1) & Q(max_attempts__lte=10),
                name="chk_op_pol_exec_max_att",
            ),
        ]
        indexes = [
            models.Index(
                fields=["organization", "status", "-created_at"],
                name="idx_op_pol_exec_org_st_ts",
            ),
            models.Index(
                fields=["organization", "policy", "-created_at"],
                name="idx_op_pol_exec_pol_ts",
            ),
        ]

    @property
    def can_retry(self) -> bool:
        return (
            self.status == self.Status.FAILED
            and self.attempt_count < self.max_attempts
            and self.action_type
            not in {
                PolicyActionType.RECOMMEND_ACTION_ITEM,
                PolicyActionType.RECORD_OPERATIONAL_RECOMMENDATION,
                PolicyActionType.REQUIRE_HUMAN_REVIEW,
            }
        )

    def clean(self) -> None:
        super().clean()
        if self.action_type not in PolicyActionType.values:
            raise ValidationError(
                {"action_type": f"Unsupported policy action '{self.action_type}'."}
            )
        if self.status not in self.Status.values:
            raise ValidationError(
                {"status": f"Unsupported execution status '{self.status}'."}
            )
        self.idempotency_key = (self.idempotency_key or "").strip()[:180]
        if not self.idempotency_key:
            raise ValidationError({"idempotency_key": "Execution idempotency_key is required."})
        if self.max_attempts < 1 or self.max_attempts > 10:
            raise ValidationError({"max_attempts": "max_attempts must be between 1 and 10."})
        if self.policy_id is not None and self.organization_id is not None:
            if self.policy.organization_id != self.organization_id:
                raise ValidationError(
                    {"policy": "Execution policy must belong to the same organization."}
                )
        if self.evaluation_id is not None and self.policy_id is not None:
            if self.evaluation.policy_id != self.policy_id:
                raise ValidationError(
                    {"evaluation": "Execution evaluation must belong to the same policy."}
                )
        self.action_config = _validate_safe_json_obj(
            self.action_config, field_name="action_config"
        )
        _validate_membership_pair(
            organization_id=self.organization_id,
            membership=self.decided_by_membership,
            user_id=self.decided_by_id,
            field_name="decided_by_membership",
        )

    def save(self, *args: Any, **kwargs: Any) -> None:
        self.clean()
        super().save(*args, **kwargs)

    def delete(self, *args: Any, **kwargs: Any) -> tuple[int, dict[str, int]]:
        raise ValidationError(
            "Policy execution records cannot be hard-deleted."
        )

    def __str__(self) -> str:
        return f"policy_exec({self.action_type} [{self.status}])"


class PolicyException(UUIDTimestampedModel):
    """Time-bounded waiver for non-mandatory policies with compensating controls and SoD.

    INVARIANT: Mandatory regulatory/legal policies (domain='regulatory' and is_mandatory=True)
    can NEVER receive an active bypass exception.
    """

    class Status(models.TextChoices):
        REQUESTED = "requested", "Requested"
        APPROVED = "approved", "Approved"
        REJECTED = "rejected", "Rejected"
        EXPIRED = "expired", "Expired"
        REVOKED = "revoked", "Revoked"

    organization = models.ForeignKey(
        "organizations.Organization",
        on_delete=models.PROTECT,
        related_name="policy_exceptions",
    )
    policy = models.ForeignKey(
        OperationalPolicy,
        on_delete=models.PROTECT,
        related_name="exceptions",
    )
    reason = models.TextField()
    compensating_controls = models.TextField()
    status = models.CharField(
        max_length=24,
        choices=Status.choices,
        default=Status.REQUESTED,
        db_index=True,
    )
    requested_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="requested_policy_exceptions",
    )
    approved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="approved_policy_exceptions",
    )
    approved_at = models.DateTimeField(null=True, blank=True)
    expires_at = models.DateTimeField(db_index=True)

    class Meta:
        db_table = "policies_exception"
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["organization", "status", "expires_at"], name="idx_pol_exc_org_st_exp"),
        ]

    def clean(self) -> None:
        super().clean()
        if self.status not in self.Status.values:
            raise ValidationError({"status": f"Unsupported exception status '{self.status}'."})
        if self.policy_id is not None:
            if self.organization_id is not None and self.policy.organization_id != self.organization_id:
                raise ValidationError({"policy": "Exception policy must belong to the same organization."})
            if self.policy.domain == PolicyDomain.REGULATORY and self.policy.is_mandatory:
                raise ValidationError(
                    {
                        "policy": (
                            "Mandatory legal/regulatory policies cannot be bypassed by policy exceptions."
                        )
                    }
                )
        if not (self.reason or "").strip():
            raise ValidationError({"reason": "Exception reason is required."})
        if not (self.compensating_controls or "").strip():
            raise ValidationError({"compensating_controls": "Compensating controls are required."})
        if self.expires_at is None:
            raise ValidationError({"expires_at": "Policy exceptions must specify an expiration timestamp."})
        if self._state.adding and self.expires_at <= timezone.now():
            raise ValidationError({"expires_at": "Policy exception expiration must be in the future."})
        if self.approved_by_id is not None and self.approved_by_id == self.requested_by_id:
            raise ValidationError(
                {"approved_by": "Separation of duties required: requester cannot approve their own exception."}
            )

    def save(self, *args: Any, **kwargs: Any) -> None:
        self.clean()
        super().save(*args, **kwargs)

    def delete(self, *args: Any, **kwargs: Any) -> tuple[int, dict[str, int]]:
        raise ValidationError("Policy exceptions cannot be hard-deleted.")

