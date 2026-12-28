"""Models for Tier-governed remediation actions and safe dry-run/adapter executions.

Invariants:
- Real firewall/EDR/IAM/VPN/SIEM/network connectors remain disabled by default.
- Simulated/dry-run executions are explicitly labeled as 'dry_run_completed' and
  NEVER reported as real infrastructure enforcement.
- Action Authorization Tiers (1-5) are strictly enforced in backend services,
  independent of SOC tier (L1/L2/L3).
"""

from __future__ import annotations

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q

from apps.core.models import UUIDTimestampedModel


class RemediationActionDefinition(UUIDTimestampedModel):
    """Registered bounded remediation action definition with explicit authorization tier."""

    organization = models.ForeignKey(
        "organizations.Organization",
        on_delete=models.PROTECT,
        related_name="remediation_action_definitions",
    )
    code = models.CharField(max_length=64)
    name = models.CharField(max_length=160)
    description = models.TextField(blank=True, default="")
    action_tier = models.PositiveSmallIntegerField(default=1, db_index=True)
    target_scope_type = models.CharField(max_length=32, default="asset")
    rollback_procedure = models.TextField(blank=True, default="")
    preconditions = models.JSONField(default=dict, blank=True)
    adapter_name = models.CharField(max_length=64, default="dry_run_simulator")
    live_connector_enabled = models.BooleanField(
        default=False,
        help_text="Must remain False until real connector is independently tested and approved.",
    )
    is_destructive = models.BooleanField(default=False)
    is_enabled = models.BooleanField(default=False)

    class Meta:
        db_table = "remediation_action_definition"
        constraints = [
            models.UniqueConstraint(
                fields=["organization", "code"],
                name="uq_remediation_org_code",
            ),
            models.CheckConstraint(
                condition=Q(action_tier__gte=1, action_tier__lte=5),
                name="chk_remediation_tier_1_5",
            ),
        ]

    def clean(self) -> None:
        super().clean()
        if not (1 <= int(self.action_tier) <= 5):
            raise ValidationError({"action_tier": "action_tier must be between 1 and 5."})
        if int(self.action_tier) == 5 and self.is_enabled:
            raise ValidationError({"is_enabled": "Tier 5 (Prohibited) actions cannot be enabled."})
        if self.live_connector_enabled and self.adapter_name == "dry_run_simulator":
            raise ValidationError(
                {"live_connector_enabled": "dry_run_simulator cannot run as a live connector."}
            )

    def save(self, *args: object, **kwargs: object) -> None:
        self.clean()
        super().save(*args, **kwargs)


class RemediationExecution(UUIDTimestampedModel):
    """Immutable, idempotent remediation execution attempt with SoD and audit linkage."""

    class Status(models.TextChoices):
        PROPOSED = "proposed", "Proposed (Tier 1)"
        PENDING_APPROVAL = "pending_approval", "Pending Approval"
        APPROVED = "approved", "Approved"
        BLOCKED = "blocked", "Blocked by Policy/Tier"
        DRY_RUN_COMPLETED = "dry_run_completed", "Dry-Run Completed (Simulated)"
        EXECUTED_LIVE = "executed_live", "Executed (Live Connector)"
        FAILED = "failed", "Failed"
        ROLLED_BACK = "rolled_back", "Rolled Back"
        REJECTED = "rejected", "Rejected"

    organization = models.ForeignKey(
        "organizations.Organization",
        on_delete=models.PROTECT,
        related_name="remediation_executions",
    )
    incident = models.ForeignKey(
        "incidents.Incident",
        on_delete=models.PROTECT,
        related_name="remediation_executions",
    )
    action_definition = models.ForeignKey(
        RemediationActionDefinition,
        on_delete=models.PROTECT,
        related_name="executions",
    )
    target_asset = models.ForeignKey(
        "services.Asset",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="remediation_executions",
    )
    policy_evaluation = models.ForeignKey(
        "policies.PolicyEvaluation",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="remediation_executions",
    )
    idempotency_key = models.CharField(max_length=180)
    action_tier_snapshot = models.PositiveSmallIntegerField()
    actor_soc_tier_snapshot = models.CharField(max_length=16, blank=True, default="")
    is_dry_run = models.BooleanField(default=True)
    status = models.CharField(
        max_length=32,
        choices=Status.choices,
        default=Status.PROPOSED,
        db_index=True,
    )
    requested_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="requested_remediations",
    )
    approved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="approved_remediations",
    )
    approval_rationale = models.TextField(blank=True, default="")
    approved_at = models.DateTimeField(null=True, blank=True)
    executed_at = models.DateTimeField(null=True, blank=True)
    expires_at = models.DateTimeField(null=True, blank=True)
    authorization_reason_code = models.CharField(max_length=64, blank=True, default="")
    outcome_summary = models.TextField(blank=True, default="")

    class Meta:
        db_table = "remediation_execution"
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["organization", "idempotency_key"],
                name="uq_remediation_exec_idemp",
            ),
        ]

    def clean(self) -> None:
        super().clean()
        if self.organization_id is not None:
            if self.incident_id is not None and self.incident.organization_id != self.organization_id:
                raise ValidationError({"incident": "Incident must belong to the same organization."})
            if (
                self.action_definition_id is not None
                and self.action_definition.organization_id != self.organization_id
            ):
                raise ValidationError(
                    {"action_definition": "Action definition must belong to the same organization."}
                )
            if self.target_asset_id is not None and self.target_asset.organization_id != self.organization_id:
                raise ValidationError({"target_asset": "Target asset must belong to the same organization."})
            if (
                self.policy_evaluation_id is not None
                and self.policy_evaluation.organization_id != self.organization_id
            ):
                raise ValidationError(
                    {"policy_evaluation": "Policy evaluation must belong to the same organization."}
                )
        if self.approved_by_id is not None and self.approved_by_id == self.requested_by_id:
            raise ValidationError(
                {"approved_by": "Separation of duties required: requester cannot approve their own remediation."}
            )
        if self.status == self.Status.EXECUTED_LIVE and self.is_dry_run:
            raise ValidationError(
                {"status": "Simulated dry-run executions MUST NOT be recorded as 'executed_live'."}
            )

    def save(self, *args: object, **kwargs: object) -> None:
        self.clean()
        super().save(*args, **kwargs)

    def delete(self, *args: object, **kwargs: object) -> tuple[int, dict[str, int]]:
        raise ValidationError("Remediation execution audit records cannot be hard-deleted.")
