"""Change Impact Analysis models.

Design invariants:
- Strictly organization-scoped; every related service, environment, membership,
  and incident must belong to the same organization.
- ChangeEvent and ChangeImpactAnalysis block hard deletion (instance and bulk
  queryset) to preserve operational investigation and audit history.
- ChangeImpactAnalysis stores deterministic, evidence-based snapshots using
  explicit non-causal association labels (`strongly_associated`,
  `potentially_related`, `temporally_correlated`, `insufficient_evidence`).
- ChangeIncidentLink records explicit operator-curated associations between a
  change event and an incident; disassociation is logged to both the immutable
  IncidentTimelineEvent stream and AuthorizationAuditLog.
"""

from __future__ import annotations

import math
import secrets
from typing import Any

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import F, Q

from apps.changes.ingestion_core import (
    ChangeIngestionValidationError,
    normalize_provider,
    validate_deployment_url,
)
from apps.core.models import UUIDTimestampedModel
from apps.services.models import Environment

MIN_ANALYSIS_WINDOW_MINUTES = 5
MAX_ANALYSIS_WINDOW_MINUTES = 10080  # 7 days
DEFAULT_ANALYSIS_WINDOW_MINUTES = 60
MAX_CHANGE_METADATA_KEYS = 32


class AssociationLevel(models.TextChoices):
    """Explicit non-causal evidence labels for change impact associations."""

    STRONGLY_ASSOCIATED = "strongly_associated", "Strongly Associated"
    POTENTIALLY_RELATED = "potentially_related", "Potentially Related"
    TEMPORALLY_CORRELATED = "temporally_correlated", "Temporally Correlated"
    INSUFFICIENT_EVIDENCE = "insufficient_evidence", "Insufficient Evidence"


def _validate_membership_matches_org_and_user(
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
            {field_name: "Membership must belong to the corresponding actor user."}
        )


def _validate_change_metadata(value: Any) -> dict[str, Any]:
    from apps.telemetry.services import _sanitize_attributes

    if value is None:
        return {}
    if not isinstance(value, dict):
        raise ValidationError({"metadata": "Metadata must be a JSON object."})
    if len(value) > MAX_CHANGE_METADATA_KEYS:
        raise ValidationError(
            {
                "metadata": (
                    f"Metadata cannot contain more than {MAX_CHANGE_METADATA_KEYS} top-level keys."
                )
            }
        )
    return _sanitize_attributes(value)


def generate_change_credential_key_id() -> str:
    """Return a non-secret, globally unique change-webhook key identifier."""
    return f"lbc_{secrets.token_hex(12)}"


def generate_change_credential_salt() -> str:
    """Return a random 32-byte hex salt for per-credential secret derivation."""
    return secrets.token_hex(32)


class ChangeIngestionCredentialQuerySet(models.QuerySet["ChangeIngestionCredential"]):
    """Prevent hard-deletion of change ingestion credentials via bulk .delete()."""

    def delete(self) -> tuple[int, dict[str, int]]:
        raise ValidationError(
            "Change ingestion credentials cannot be hard-deleted; revoke or rotate them instead."
        )


class ChangeIngestionCredential(UUIDTimestampedModel):
    """Scoped, revocable, rotatable HMAC webhook credential for CI/CD change ingestion.

    No plaintext signing secret is persisted. Each credential stores a unique random
    ``secret_salt`` (for domain-separated HKDF-SHA256 derivation) and ``secret_hash``
    (SHA-256 digest of the issued signing secret for fail-closed verification).
    """

    class Status(models.TextChoices):
        ACTIVE = "active", "Active"
        REVOKED = "revoked", "Revoked"
        ROTATED = "rotated", "Rotated"

    organization = models.ForeignKey(
        "organizations.Organization",
        on_delete=models.PROTECT,
        related_name="change_ingestion_credentials",
    )
    service = models.ForeignKey(
        "services.Service",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="change_ingestion_credentials",
    )
    environment = models.ForeignKey(
        "services.Environment",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="change_ingestion_credentials",
    )
    name = models.CharField(max_length=120)
    provider = models.CharField(max_length=64, blank=True, default="", db_index=True)
    key_id = models.CharField(
        max_length=64,
        unique=True,
        default=generate_change_credential_key_id,
    )
    secret_salt = models.CharField(max_length=64)
    secret_hash = models.CharField(max_length=128)
    status = models.CharField(
        max_length=16,
        choices=Status.choices,
        default=Status.ACTIVE,
        db_index=True,
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="created_change_ingestion_credentials",
    )
    created_by_membership = models.ForeignKey(
        "organizations.OrganizationMembership",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="created_change_ingestion_credentials",
    )
    revoked_at = models.DateTimeField(null=True, blank=True)
    revoked_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="revoked_change_ingestion_credentials",
    )
    revoked_by_membership = models.ForeignKey(
        "organizations.OrganizationMembership",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="revoked_change_ingestion_credentials",
    )
    rotated_from = models.ForeignKey(
        "self",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="rotated_to_credentials",
    )
    last_used_at = models.DateTimeField(null=True, blank=True)

    objects = ChangeIngestionCredentialQuerySet.as_manager()

    class Meta:
        db_table = "changes_ingestion_credential"
        ordering = ["-created_at"]
        verbose_name = "Change Ingestion Credential"
        verbose_name_plural = "Change Ingestion Credentials"
        constraints = [
            models.CheckConstraint(
                condition=Q(status__in=["active", "revoked", "rotated"]),
                name="chk_chg_cred_valid_status",
            ),
            models.CheckConstraint(
                condition=Q(environment__isnull=True) | Q(service__isnull=False),
                name="chk_chg_cred_env_req_svc",
            ),
            models.UniqueConstraint(
                fields=("organization", "name"),
                condition=Q(status="active"),
                name="uniq_active_chg_cred_org_name",
            ),
        ]
        indexes = [
            models.Index(
                fields=["organization", "status", "-created_at"],
                name="idx_chg_cred_org_status",
            ),
        ]

    @property
    def is_active(self) -> bool:
        """Return True when credential status is ACTIVE and unrevoked."""
        return self.status == self.Status.ACTIVE and self.revoked_at is None

    def clean(self) -> None:
        super().clean()
        self.name = (self.name or "").strip()
        if not self.name:
            raise ValidationError({"name": "Credential name cannot be blank."})

        self.provider = (self.provider or "").strip()
        if self.provider:
            try:
                self.provider = normalize_provider(self.provider, field="provider")
            except ChangeIngestionValidationError as exc:
                raise ValidationError({"provider": exc.message}) from exc

        if self.status not in self.Status.values:
            raise ValidationError({"status": f"Unsupported status '{self.status}'."})

        if self.environment_id is not None and self.service_id is None:
            raise ValidationError(
                {"environment": "An environment-pinned credential must also specify a service."}
            )
        if self.service_id is not None and self.organization_id is not None:
            if self.service.organization_id != self.organization_id:
                raise ValidationError(
                    {"service": "Credential service must belong to the same organization."}
                )
        if self.environment_id is not None and self.service_id is not None:
            if self.environment.service_id != self.service_id:
                raise ValidationError(
                    {"environment": "Credential environment must belong to the specified service."}
                )
        if self.rotated_from_id is not None:
            if self.rotated_from_id == self.pk:
                raise ValidationError({"rotated_from": "Credential cannot rotate from itself."})
            if self.organization_id is not None and self.rotated_from.organization_id != self.organization_id:
                raise ValidationError(
                    {"rotated_from": "Previous credential must belong to the same organization."}
                )

        _validate_membership_matches_org_and_user(
            organization_id=self.organization_id,
            membership=self.created_by_membership,
            user_id=self.created_by_id,
            field_name="created_by_membership",
        )
        _validate_membership_matches_org_and_user(
            organization_id=self.organization_id,
            membership=self.revoked_by_membership,
            user_id=self.revoked_by_id,
            field_name="revoked_by_membership",
        )

    def save(self, *args: Any, **kwargs: Any) -> None:
        self.clean()
        super().save(*args, **kwargs)

    def delete(self, *args: Any, **kwargs: Any) -> tuple[int, dict[str, int]]:
        raise ValidationError(
            "Change ingestion credentials cannot be hard-deleted; revoke or rotate them instead."
        )

    def __str__(self) -> str:
        return f"{self.organization_id} [{self.key_id}] {self.name} ({self.status})"


class ChangeEventQuerySet(models.QuerySet["ChangeEvent"]):
    """Prevent hard-deletion of change events via bulk queryset .delete()."""

    def delete(self) -> tuple[int, dict[str, int]]:
        raise ValidationError(
            "Change events cannot be hard-deleted; mark them cancelled or rolled back instead."
        )


class ChangeEvent(UUIDTimestampedModel):
    """Operational change event tracked for deterministic impact analysis."""

    class ChangeType(models.TextChoices):
        DEPLOYMENT = "deployment", "Deployment"
        RELEASE = "release", "Release"
        CONFIGURATION = "configuration", "Configuration"
        INFRASTRUCTURE = "infrastructure", "Infrastructure"
        DATABASE_MIGRATION = "database_migration", "Database Migration"
        NETWORK = "network", "Network"
        SECURITY_POLICY = "security_policy", "Security Policy"
        MAINTENANCE = "maintenance", "Maintenance"

    class Status(models.TextChoices):
        PLANNED = "planned", "Planned"
        IN_PROGRESS = "in_progress", "In Progress"
        COMPLETED = "completed", "Completed"
        ROLLED_BACK = "rolled_back", "Rolled Back"
        FAILED = "failed", "Failed"
        CANCELLED = "cancelled", "Cancelled"

    class IngestionSource(models.TextChoices):
        MANUAL = "manual", "Manual"
        WEBHOOK = "webhook", "CI/CD Webhook"

    organization = models.ForeignKey(
        "organizations.Organization",
        on_delete=models.PROTECT,
        related_name="change_events",
    )
    title = models.CharField(max_length=200)
    description = models.TextField(blank=True, default="")
    change_type = models.CharField(
        max_length=32,
        choices=ChangeType.choices,
        db_index=True,
    )
    status = models.CharField(
        max_length=24,
        choices=Status.choices,
        default=Status.COMPLETED,
        db_index=True,
    )
    environment_type = models.CharField(
        max_length=24,
        choices=Environment.EnvironmentType.choices,
        blank=True,
        default="",
        db_index=True,
    )
    started_at = models.DateTimeField(db_index=True)
    completed_at = models.DateTimeField(null=True, blank=True, db_index=True)

    initiator = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="initiated_change_events",
    )
    initiator_membership = models.ForeignKey(
        "organizations.OrganizationMembership",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="initiated_change_events",
    )
    initiator_label = models.CharField(max_length=160, blank=True, default="")

    release_identifier = models.CharField(
        max_length=128,
        blank=True,
        default="",
        db_index=True,
    )
    rollback_plan = models.TextField(blank=True, default="")
    rollback_reference = models.CharField(max_length=160, blank=True, default="")
    rolled_back_at = models.DateTimeField(null=True, blank=True)
    metadata = models.JSONField(default=dict, blank=True)

    ingestion_source = models.CharField(
        max_length=16,
        choices=IngestionSource.choices,
        default=IngestionSource.MANUAL,
        db_index=True,
    )
    provider = models.CharField(max_length=64, blank=True, default="", db_index=True)
    external_event_id = models.CharField(max_length=160, blank=True, default="")
    commit_sha = models.CharField(max_length=64, blank=True, default="")
    deployment_url = models.CharField(max_length=500, blank=True, default="")
    event_timestamp = models.DateTimeField(null=True, blank=True, db_index=True)
    ingested_at = models.DateTimeField(null=True, blank=True, db_index=True)
    ingestion_credential = models.ForeignKey(
        ChangeIngestionCredential,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="ingested_change_events",
    )

    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="created_change_events",
    )
    created_by_membership = models.ForeignKey(
        "organizations.OrganizationMembership",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="created_change_events",
    )
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="updated_change_events",
    )
    updated_by_membership = models.ForeignKey(
        "organizations.OrganizationMembership",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="updated_change_events",
    )

    objects = ChangeEventQuerySet.as_manager()

    class Meta:
        db_table = "changes_change_event"
        ordering = ["-started_at", "-created_at"]
        verbose_name = "Change Event"
        verbose_name_plural = "Change Events"
        constraints = [
            models.CheckConstraint(
                condition=Q(
                    change_type__in=[
                        "deployment",
                        "release",
                        "configuration",
                        "infrastructure",
                        "database_migration",
                        "network",
                        "security_policy",
                        "maintenance",
                    ]
                ),
                name="chk_chg_event_valid_type",
            ),
            models.CheckConstraint(
                condition=Q(
                    status__in=[
                        "planned",
                        "in_progress",
                        "completed",
                        "rolled_back",
                        "failed",
                        "cancelled",
                    ]
                ),
                name="chk_chg_event_valid_status",
            ),
            models.CheckConstraint(
                condition=Q(
                    environment_type__in=[
                        "",
                        "development",
                        "staging",
                        "production",
                        "custom",
                    ]
                ),
                name="chk_chg_event_valid_env_type",
            ),
            models.CheckConstraint(
                condition=Q(completed_at__isnull=True) | Q(completed_at__gte=F("started_at")),
                name="chk_chg_event_completed_after_start",
            ),
            models.CheckConstraint(
                condition=Q(rolled_back_at__isnull=True) | Q(rolled_back_at__gte=F("started_at")),
                name="chk_chg_event_rollback_after_start",
            ),
            models.CheckConstraint(
                condition=Q(ingestion_source__in=["manual", "webhook"]),
                name="chk_chg_event_valid_ing_src",
            ),
            models.CheckConstraint(
                condition=Q(ingestion_source="manual") | (~Q(provider="") & ~Q(external_event_id="")),
                name="chk_chg_event_webhook_ids",
            ),
            models.UniqueConstraint(
                fields=("organization", "provider", "external_event_id"),
                condition=Q(ingestion_source="webhook") & ~Q(external_event_id=""),
                name="uniq_chg_event_webhook_ext_id",
            ),
        ]
        indexes = [
            models.Index(
                fields=["organization", "-started_at", "-created_at"],
                name="idx_chg_event_org_start",
            ),
            models.Index(
                fields=["organization", "change_type", "status"],
                name="idx_chg_event_org_type_st",
            ),
            models.Index(
                fields=["organization", "release_identifier"],
                name="idx_chg_event_org_rel",
            ),
            models.Index(
                fields=["organization", "ingestion_source", "-started_at"],
                name="idx_chg_event_org_ing_src",
            ),
        ]

    def clean(self) -> None:
        super().clean()
        self.title = (self.title or "").strip()
        if not self.title:
            raise ValidationError({"title": "Change title cannot be blank."})

        if self.change_type not in self.ChangeType.values:
            raise ValidationError(
                {"change_type": f"Unsupported change_type '{self.change_type}'."}
            )
        if self.status not in self.Status.values:
            raise ValidationError({"status": f"Unsupported status '{self.status}'."})

        self.environment_type = (self.environment_type or "").strip().lower()
        if self.environment_type and self.environment_type not in Environment.EnvironmentType.values:
            raise ValidationError(
                {"environment_type": f"Unsupported environment_type '{self.environment_type}'."}
            )

        self.initiator_label = (self.initiator_label or "").strip()
        self.release_identifier = (self.release_identifier or "").strip()
        self.rollback_reference = (self.rollback_reference or "").strip()
        self.description = (self.description or "").strip()
        self.rollback_plan = (self.rollback_plan or "").strip()
        self.ingestion_source = (self.ingestion_source or self.IngestionSource.MANUAL).strip().lower()
        if self.ingestion_source not in self.IngestionSource.values:
            raise ValidationError(
                {"ingestion_source": f"Unsupported ingestion_source '{self.ingestion_source}'."}
            )
        self.provider = (self.provider or "").strip()
        if self.provider:
            try:
                self.provider = normalize_provider(self.provider, field="provider")
            except ChangeIngestionValidationError as exc:
                raise ValidationError({"provider": exc.message}) from exc
        self.external_event_id = (self.external_event_id or "").strip()
        self.commit_sha = (self.commit_sha or "").strip()
        try:
            self.deployment_url = validate_deployment_url(
                self.deployment_url,
                field="deployment_url",
            )
        except ChangeIngestionValidationError as exc:
            raise ValidationError({"deployment_url": exc.message}) from exc
        if self.ingestion_source == self.IngestionSource.WEBHOOK:
            if not self.provider:
                raise ValidationError({"provider": "Webhook change events require a provider."})
            if not self.external_event_id:
                raise ValidationError(
                    {"external_event_id": "Webhook change events require an external_event_id."}
                )
        if self.ingestion_credential_id is not None and self.organization_id is not None:
            if self.ingestion_credential.organization_id != self.organization_id:
                raise ValidationError(
                    {"ingestion_credential": "Ingestion credential must belong to the same organization."}
                )

        if self.started_at is not None and self.completed_at is not None:
            if self.completed_at < self.started_at:
                raise ValidationError(
                    {"completed_at": "completed_at must be greater than or equal to started_at."}
                )

        if self.started_at is not None and self.rolled_back_at is not None:
            if self.rolled_back_at < self.started_at:
                raise ValidationError(
                    {"rolled_back_at": "rolled_back_at must be greater than or equal to started_at."}
                )

        _validate_membership_matches_org_and_user(
            organization_id=self.organization_id,
            membership=self.initiator_membership,
            user_id=self.initiator_id,
            field_name="initiator_membership",
        )
        _validate_membership_matches_org_and_user(
            organization_id=self.organization_id,
            membership=self.created_by_membership,
            user_id=self.created_by_id,
            field_name="created_by_membership",
        )
        _validate_membership_matches_org_and_user(
            organization_id=self.organization_id,
            membership=self.updated_by_membership,
            user_id=self.updated_by_id,
            field_name="updated_by_membership",
        )
        self.metadata = _validate_change_metadata(self.metadata)

    def save(self, *args: Any, **kwargs: Any) -> None:
        self.clean()
        super().save(*args, **kwargs)

    def delete(self, *args: Any, **kwargs: Any) -> tuple[int, dict[str, int]]:
        raise ValidationError(
            "Change events cannot be hard-deleted; mark them cancelled or rolled back instead."
        )

    def __str__(self) -> str:
        return f"{self.organization_id} [{self.change_type}] {self.title}"


class ChangeEventService(UUIDTimestampedModel):
    """Links a ChangeEvent to a directly affected Service and optional Environment."""

    organization = models.ForeignKey(
        "organizations.Organization",
        on_delete=models.PROTECT,
        related_name="change_event_services",
    )
    change_event = models.ForeignKey(
        ChangeEvent,
        on_delete=models.PROTECT,
        related_name="affected_service_links",
    )
    service = models.ForeignKey(
        "services.Service",
        on_delete=models.PROTECT,
        related_name="change_event_links",
    )
    environment = models.ForeignKey(
        "services.Environment",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="change_event_links",
    )

    class Meta:
        db_table = "changes_change_event_service"
        ordering = ["created_at"]
        verbose_name = "Change Event Service"
        verbose_name_plural = "Change Event Services"
        constraints = [
            models.UniqueConstraint(
                fields=["change_event", "service", "environment"],
                condition=Q(environment__isnull=False),
                name="uniq_chg_svc_with_env",
            ),
            models.UniqueConstraint(
                fields=["change_event", "service"],
                condition=Q(environment__isnull=True),
                name="uniq_chg_svc_no_env",
            ),
        ]
        indexes = [
            models.Index(
                fields=["organization", "service"],
                name="idx_chg_svc_org_svc",
            ),
            models.Index(
                fields=["organization", "environment"],
                name="idx_chg_svc_org_env",
            ),
        ]

    def clean(self) -> None:
        super().clean()
        if self.change_event_id is not None and self.organization_id is not None:
            if self.change_event.organization_id != self.organization_id:
                raise ValidationError(
                    {"change_event": "Change event must belong to the same organization."}
                )
        if self.service_id is not None and self.organization_id is not None:
            if self.service.organization_id != self.organization_id:
                raise ValidationError(
                    {"service": "Affected service must belong to the same organization."}
                )
        if self.environment_id is not None and self.service_id is not None:
            if self.environment.service_id != self.service_id:
                raise ValidationError(
                    {"environment": "Affected environment must belong to the specified service."}
                )

    def save(self, *args: Any, **kwargs: Any) -> None:
        self.clean()
        super().save(*args, **kwargs)

    def __str__(self) -> str:
        env_part = str(self.environment_id) if self.environment_id else "*"
        return f"change({self.change_event_id}) -> service({self.service_id})/{env_part}"


class ChangeIncidentLink(UUIDTimestampedModel):
    """Explicit association between a ChangeEvent and an Incident within one organization."""

    organization = models.ForeignKey(
        "organizations.Organization",
        on_delete=models.PROTECT,
        related_name="change_incident_links",
    )
    change_event = models.ForeignKey(
        ChangeEvent,
        on_delete=models.PROTECT,
        related_name="incident_links",
    )
    incident = models.ForeignKey(
        "incidents.Incident",
        on_delete=models.PROTECT,
        related_name="change_links",
    )
    relationship_label = models.CharField(
        max_length=32,
        choices=AssociationLevel.choices,
        default=AssociationLevel.POTENTIALLY_RELATED,
    )
    rationale = models.TextField(blank=True, default="")
    linked_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="linked_change_incidents",
    )
    linked_by_membership = models.ForeignKey(
        "organizations.OrganizationMembership",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="linked_change_incidents",
    )

    class Meta:
        db_table = "changes_change_incident_link"
        ordering = ["-created_at"]
        verbose_name = "Change Incident Link"
        verbose_name_plural = "Change Incident Links"
        constraints = [
            models.UniqueConstraint(
                fields=["change_event", "incident"],
                name="uniq_chg_inc_link",
            ),
            models.CheckConstraint(
                condition=Q(
                    relationship_label__in=[
                        "temporally_correlated",
                        "potentially_related",
                        "strongly_associated",
                        "insufficient_evidence",
                    ]
                ),
                name="chk_chg_inc_valid_label",
            ),
        ]
        indexes = [
            models.Index(
                fields=["organization", "incident"],
                name="idx_chg_inc_org_inc",
            ),
        ]

    def clean(self) -> None:
        super().clean()
        if self.relationship_label not in AssociationLevel.values:
            raise ValidationError(
                {"relationship_label": f"Unsupported relationship_label '{self.relationship_label}'."}
            )
        self.rationale = (self.rationale or "").strip()
        if self.change_event_id is not None and self.organization_id is not None:
            if self.change_event.organization_id != self.organization_id:
                raise ValidationError(
                    {"change_event": "Change event must belong to the same organization."}
                )
        if self.incident_id is not None and self.organization_id is not None:
            if self.incident.organization_id != self.organization_id:
                raise ValidationError(
                    {"incident": "Incident must belong to the same organization."}
                )
        _validate_membership_matches_org_and_user(
            organization_id=self.organization_id,
            membership=self.linked_by_membership,
            user_id=self.linked_by_id,
            field_name="linked_by_membership",
        )

    def save(self, *args: Any, **kwargs: Any) -> None:
        self.clean()
        super().save(*args, **kwargs)

    def __str__(self) -> str:
        return f"change({self.change_event_id}) <-> incident({self.incident_id})"


class ChangeImpactAnalysisQuerySet(models.QuerySet["ChangeImpactAnalysis"]):
    """Prevent hard-deletion of retained impact analysis snapshots via bulk .delete()."""

    def delete(self) -> tuple[int, dict[str, int]]:
        raise ValidationError(
            "Change impact analysis snapshots are retained for historical investigation and cannot be deleted."
        )


class ChangeImpactAnalysis(UUIDTimestampedModel):
    """Persisted deterministic, evidence-based impact analysis snapshot for a ChangeEvent."""

    organization = models.ForeignKey(
        "organizations.Organization",
        on_delete=models.PROTECT,
        related_name="change_impact_analyses",
    )
    change_event = models.ForeignKey(
        ChangeEvent,
        on_delete=models.PROTECT,
        related_name="impact_analyses",
    )
    analyzed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="run_change_impact_analyses",
    )
    analyzed_by_membership = models.ForeignKey(
        "organizations.OrganizationMembership",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="run_change_impact_analyses",
    )

    baseline_window_minutes = models.PositiveIntegerField(default=DEFAULT_ANALYSIS_WINDOW_MINUTES)
    post_window_minutes = models.PositiveIntegerField(default=DEFAULT_ANALYSIS_WINDOW_MINUTES)
    baseline_start = models.DateTimeField()
    baseline_end = models.DateTimeField()
    post_start = models.DateTimeField()
    post_end = models.DateTimeField()

    association_level = models.CharField(
        max_length=32,
        choices=AssociationLevel.choices,
        db_index=True,
    )
    confidence_score = models.FloatField(null=True, blank=True)
    summary = models.TextField(blank=True, default="")
    has_sufficient_telemetry = models.BooleanField(default=False)

    direct_services_count = models.PositiveIntegerField(default=0)
    dependent_services_count = models.PositiveIntegerField(default=0)
    alerts_count = models.PositiveIntegerField(default=0)
    incidents_count = models.PositiveIntegerField(default=0)
    slo_regressions_count = models.PositiveIntegerField(default=0)

    result_payload = models.JSONField(default=dict, blank=True)

    objects = ChangeImpactAnalysisQuerySet.as_manager()

    class Meta:
        db_table = "changes_impact_analysis"
        ordering = ["-created_at"]
        verbose_name = "Change Impact Analysis"
        verbose_name_plural = "Change Impact Analyses"
        constraints = [
            models.CheckConstraint(
                condition=Q(
                    association_level__in=[
                        "strongly_associated",
                        "potentially_related",
                        "temporally_correlated",
                        "insufficient_evidence",
                    ]
                ),
                name="chk_chg_ana_valid_level",
            ),
            models.CheckConstraint(
                condition=(
                    Q(baseline_window_minutes__gte=MIN_ANALYSIS_WINDOW_MINUTES)
                    & Q(baseline_window_minutes__lte=MAX_ANALYSIS_WINDOW_MINUTES)
                    & Q(post_window_minutes__gte=MIN_ANALYSIS_WINDOW_MINUTES)
                    & Q(post_window_minutes__lte=MAX_ANALYSIS_WINDOW_MINUTES)
                ),
                name="chk_chg_ana_window_bounds",
            ),
            models.CheckConstraint(
                condition=(
                    Q(baseline_start__lt=F("baseline_end"))
                    & Q(post_start__lt=F("post_end"))
                ),
                name="chk_chg_ana_window_order",
            ),
            models.CheckConstraint(
                condition=(
                    Q(confidence_score__isnull=True)
                    | (Q(confidence_score__gte=0.0) & Q(confidence_score__lte=1.0))
                ),
                name="chk_chg_ana_conf_bounds",
            ),
        ]
        indexes = [
            models.Index(
                fields=["change_event", "-created_at"],
                name="idx_chg_ana_chg_created",
            ),
            models.Index(
                fields=["organization", "association_level"],
                name="idx_chg_ana_org_level",
            ),
        ]

    def clean(self) -> None:
        super().clean()
        if self.association_level not in AssociationLevel.values:
            raise ValidationError(
                {"association_level": f"Unsupported association_level '{self.association_level}'."}
            )
        for field_name in ("baseline_window_minutes", "post_window_minutes"):
            val = getattr(self, field_name)
            if (
                isinstance(val, bool)
                or not isinstance(val, int)
                or val < MIN_ANALYSIS_WINDOW_MINUTES
                or val > MAX_ANALYSIS_WINDOW_MINUTES
            ):
                raise ValidationError(
                    {
                        field_name: (
                            f"{field_name} must be between {MIN_ANALYSIS_WINDOW_MINUTES} "
                            f"and {MAX_ANALYSIS_WINDOW_MINUTES} minutes."
                        )
                    }
                )
        if self.baseline_start is not None and self.baseline_end is not None:
            if self.baseline_start >= self.baseline_end:
                raise ValidationError(
                    {"baseline_end": "baseline_end must be strictly after baseline_start."}
                )
        if self.post_start is not None and self.post_end is not None:
            if self.post_start >= self.post_end:
                raise ValidationError(
                    {"post_end": "post_end must be strictly after post_start."}
                )
        if self.confidence_score is not None:
            if (
                isinstance(self.confidence_score, bool)
                or not isinstance(self.confidence_score, int | float)
                or not math.isfinite(float(self.confidence_score))
                or float(self.confidence_score) < 0.0
                or float(self.confidence_score) > 1.0
            ):
                raise ValidationError(
                    {"confidence_score": "confidence_score must be a finite number between 0.0 and 1.0."}
                )
            self.confidence_score = float(self.confidence_score)
        if not isinstance(self.result_payload, dict):
            raise ValidationError({"result_payload": "result_payload must be a JSON object."})
        if self.change_event_id is not None and self.organization_id is not None:
            if self.change_event.organization_id != self.organization_id:
                raise ValidationError(
                    {"change_event": "Change event must belong to the same organization."}
                )
        _validate_membership_matches_org_and_user(
            organization_id=self.organization_id,
            membership=self.analyzed_by_membership,
            user_id=self.analyzed_by_id,
            field_name="analyzed_by_membership",
        )

    def save(self, *args: Any, **kwargs: Any) -> None:
        self.clean()
        super().save(*args, **kwargs)

    def delete(self, *args: Any, **kwargs: Any) -> tuple[int, dict[str, int]]:
        raise ValidationError(
            "Change impact analysis snapshots are retained for historical investigation and cannot be deleted."
        )

    def __str__(self) -> str:
        return f"analysis({self.id}) change({self.change_event_id}) [{self.association_level}]"
