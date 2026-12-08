"""Phase 5.7 OpenTelemetry integration registry, credentials, and health checks.

Design invariants:
- `IntegrationDefinition` models supported platform integrations (Phase 5.7:
  `opentelemetry_otlp` locked to `CanonicalModule.SOFTWARE` over `otlp_http`).
- `ServiceIntegration` binds an integration strictly to `(Organization, Service,
  Environment)` without auto-activating modules or overriding RBAC.
- `IntegrationCredential` stores only `key_id` + salted PBKDF2-SHA256
  `secret_hash`, verified in constant time via Django password hashers,
  supporting revocation, rotation, and optional expiration. Plaintext secrets
  are returned once on create/rotate.
- `IntegrationCheckRun` records real diagnostic self-check runs and health outcomes
  without ever leaking credentials or raw telemetry payloads.
- Hard deletion is blocked on all integration models.
"""

from __future__ import annotations

import secrets
from typing import Any

from django.conf import settings
from django.contrib.auth.hashers import check_password, make_password
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q
from django.utils import timezone

from apps.core.models import UUIDTimestampedModel
from apps.integrations.validators import (
    OPENTELEMETRY_DEFINITION_CODE,
    validate_otel_integration_config,
)
from apps.rbac.catalog import CanonicalModule


def generate_integration_key_id() -> str:
    """Return a non-secret, globally unique OpenTelemetry credential key_id."""
    return f"lbotel_{secrets.token_hex(12)}"


def generate_integration_secret() -> str:
    """Return a high-entropy random secret for one-time integration credential issuance."""
    return secrets.token_urlsafe(32)


def hash_integration_secret(raw_secret: str) -> str:
    """Hash a raw credential secret using Django's salted PBKDF2-SHA256 hasher."""
    return make_password(raw_secret, hasher="pbkdf2_sha256")


def verify_integration_secret(raw_secret: str, stored_hash: str) -> bool:
    """Compare raw_secret against stored salted PBKDF2-SHA256 hash in constant time."""
    if not raw_secret or not stored_hash or not stored_hash.startswith("pbkdf2_sha256$"):
        return False
    return check_password(raw_secret, stored_hash)


class IntegrationDefinition(UUIDTimestampedModel):
    """Catalog definition of a supported LogBridge monitoring integration."""

    class Protocol(models.TextChoices):
        OTLP_HTTP = "otlp_http", "OpenTelemetry OTLP/HTTP"

    code = models.SlugField(max_length=64, unique=True)
    name = models.CharField(max_length=120)
    monitoring_module = models.CharField(
        max_length=32,
        choices=CanonicalModule.choices,
        default=CanonicalModule.SOFTWARE,
        db_index=True,
    )
    protocol = models.CharField(
        max_length=32,
        choices=Protocol.choices,
        default=Protocol.OTLP_HTTP,
    )
    supported_signals = models.JSONField(default=list)
    is_active = models.BooleanField(default=True, db_index=True)
    description = models.TextField(blank=True, default="")

    class Meta:
        db_table = "integrations_definition"
        ordering = ["code"]
        verbose_name = "Integration Definition"
        verbose_name_plural = "Integration Definitions"
        constraints = [
            models.CheckConstraint(
                condition=Q(monitoring_module=CanonicalModule.SOFTWARE),
                name="chk_int_def_software_only",
            ),
            models.CheckConstraint(
                condition=Q(protocol="otlp_http"),
                name="chk_int_def_valid_protocol",
            ),
        ]

    def clean(self) -> None:
        super().clean()
        self.code = (self.code or "").strip().lower()
        self.name = (self.name or "").strip()
        if not self.code:
            raise ValidationError({"code": "Integration definition code cannot be blank."})
        if self.code != OPENTELEMETRY_DEFINITION_CODE:
            raise ValidationError(
                {"code": f"Only '{OPENTELEMETRY_DEFINITION_CODE}' is supported in this phase."}
            )
        if not self.name:
            raise ValidationError({"name": "Integration definition name cannot be blank."})
        if self.monitoring_module != CanonicalModule.SOFTWARE:
            raise ValidationError(
                {"monitoring_module": "Only 'software' monitoring integrations are supported."}
            )
        if not isinstance(self.supported_signals, list) or not self.supported_signals:
            raise ValidationError(
                {"supported_signals": "supported_signals must be a non-empty list."}
            )

    def save(self, *args: Any, **kwargs: Any) -> None:
        self.clean()
        super().save(*args, **kwargs)

    def delete(self, *args: Any, **kwargs: Any) -> tuple[int, dict[str, int]]:
        raise ValidationError("Integration definitions cannot be hard-deleted.")

    def __str__(self) -> str:
        return f"{self.code} ({self.monitoring_module})"


class ServiceIntegration(UUIDTimestampedModel):
    """Tenant-, Service-, and Environment-scoped OpenTelemetry integration configuration."""

    class Status(models.TextChoices):
        ACTIVE = "active", "Active"
        DISABLED = "disabled", "Disabled"
        ERROR = "error", "Error"
        ARCHIVED = "archived", "Archived"

    organization = models.ForeignKey(
        "organizations.Organization",
        on_delete=models.PROTECT,
        related_name="service_integrations",
    )
    service = models.ForeignKey(
        "services.Service",
        on_delete=models.PROTECT,
        related_name="integrations",
    )
    environment = models.ForeignKey(
        "services.Environment",
        on_delete=models.PROTECT,
        related_name="integrations",
    )
    definition = models.ForeignKey(
        IntegrationDefinition,
        on_delete=models.PROTECT,
        related_name="service_integrations",
    )
    monitoring_module = models.CharField(
        max_length=32,
        choices=CanonicalModule.choices,
        default=CanonicalModule.SOFTWARE,
        db_index=True,
    )
    name = models.CharField(max_length=120)
    status = models.CharField(
        max_length=24,
        choices=Status.choices,
        default=Status.ACTIVE,
        db_index=True,
    )
    config = models.JSONField(default=dict, blank=True)
    config_version = models.PositiveIntegerField(default=1)
    last_success_at = models.DateTimeField(null=True, blank=True)
    last_failure_at = models.DateTimeField(null=True, blank=True)
    last_error_code = models.CharField(max_length=64, blank=True, default="")
    last_error_summary = models.CharField(max_length=255, blank=True, default="")

    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="created_service_integrations",
    )
    created_by_membership = models.ForeignKey(
        "organizations.OrganizationMembership",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="created_service_integrations",
    )
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="updated_service_integrations",
    )
    updated_by_membership = models.ForeignKey(
        "organizations.OrganizationMembership",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="updated_service_integrations",
    )

    class Meta:
        db_table = "integrations_service_integration"
        ordering = ["-created_at"]
        verbose_name = "Service Integration"
        verbose_name_plural = "Service Integrations"
        constraints = [
            models.UniqueConstraint(
                fields=["organization", "service", "environment", "definition"],
                condition=~Q(status="archived"),
                name="uniq_service_env_integration_def",
            ),
            models.CheckConstraint(
                condition=Q(monitoring_module=CanonicalModule.SOFTWARE),
                name="chk_svc_int_software_only",
            ),
            models.CheckConstraint(
                condition=Q(status__in=["active", "disabled", "error", "archived"]),
                name="chk_svc_int_valid_status",
            ),
        ]
        indexes = [
            models.Index(
                fields=["organization", "service", "environment", "status"],
                name="idx_svc_int_scope_status",
            ),
        ]

    def clean(self) -> None:
        super().clean()
        self.name = (self.name or "").strip()
        if not self.name:
            raise ValidationError({"name": "Integration name cannot be blank."})
        if self.monitoring_module != CanonicalModule.SOFTWARE:
            raise ValidationError(
                {"monitoring_module": "Only 'software' OpenTelemetry integrations are supported."}
            )
        if self.status not in self.Status.values:
            raise ValidationError({"status": f"Unsupported status '{self.status}'."})
        self.config = validate_otel_integration_config(self.config)

        if self.definition_id is not None and self.definition.monitoring_module != self.monitoring_module:
            raise ValidationError(
                {"definition": "Integration definition module does not match integration module."}
            )
        if self.service_id is not None and self.organization_id is not None:
            if self.service.organization_id != self.organization_id:
                raise ValidationError(
                    {"service": "Integration service must belong to the same organization."}
                )
        if self.environment_id is not None and self.service_id is not None:
            if self.environment.service_id != self.service_id:
                raise ValidationError(
                    {"environment": "Integration environment must belong to the target service."}
                )

        for field_name, membership, actor_id in (
            ("created_by_membership", self.created_by_membership, self.created_by_id),
            ("updated_by_membership", self.updated_by_membership, self.updated_by_id),
        ):
            if membership is not None:
                if self.organization_id is not None and membership.organization_id != self.organization_id:
                    raise ValidationError(
                        {field_name: "Actor membership must belong to the same organization."}
                    )
                if actor_id is not None and membership.user_id != actor_id:
                    raise ValidationError(
                        {field_name: "Actor membership must belong to the actor user."}
                    )

    def save(self, *args: Any, **kwargs: Any) -> None:
        self.clean()
        super().save(*args, **kwargs)

    def delete(self, *args: Any, **kwargs: Any) -> tuple[int, dict[str, int]]:
        raise ValidationError("Service integrations cannot be hard-deleted; disable them instead.")

    def get_health_state(self) -> str:
        """Compute honest operational health state from persisted status & telemetry timestamps."""
        if self.status == self.Status.ARCHIVED:
            return "archived"
        if self.status == self.Status.DISABLED:
            return "disabled"
        if self.status == self.Status.ERROR:
            return "failing"
        if self.last_failure_at is not None and (
            self.last_success_at is None or self.last_failure_at >= self.last_success_at
        ):
            return "failing"
        if self.last_success_at is not None:
            return "healthy"
        return "configured_no_telemetry"

    def __str__(self) -> str:
        return (
            f"{self.organization.slug}:{self.service.slug}/{self.environment.slug} "
            f"[{self.definition.code}] ({self.status})"
        )


class IntegrationCredential(UUIDTimestampedModel):
    """Scoped, revocable, rotatable, expirable credential for a ServiceIntegration."""

    class Status(models.TextChoices):
        ACTIVE = "active", "Active"
        REVOKED = "revoked", "Revoked"
        ROTATED = "rotated", "Rotated"

    organization = models.ForeignKey(
        "organizations.Organization",
        on_delete=models.PROTECT,
        related_name="integration_credentials",
    )
    integration = models.ForeignKey(
        ServiceIntegration,
        on_delete=models.PROTECT,
        related_name="credentials",
    )
    service = models.ForeignKey(
        "services.Service",
        on_delete=models.PROTECT,
        related_name="integration_credentials",
    )
    environment = models.ForeignKey(
        "services.Environment",
        on_delete=models.PROTECT,
        related_name="integration_credentials",
    )
    name = models.CharField(max_length=120)
    key_id = models.CharField(
        max_length=64,
        unique=True,
        default=generate_integration_key_id,
    )
    secret_hash = models.CharField(max_length=255)
    status = models.CharField(
        max_length=16,
        choices=Status.choices,
        default=Status.ACTIVE,
        db_index=True,
    )
    expires_at = models.DateTimeField(null=True, blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="created_integration_credentials",
    )
    created_by_membership = models.ForeignKey(
        "organizations.OrganizationMembership",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="created_integration_credentials",
    )
    revoked_at = models.DateTimeField(null=True, blank=True)
    revoked_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="revoked_integration_credentials",
    )
    revoked_by_membership = models.ForeignKey(
        "organizations.OrganizationMembership",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="revoked_integration_credentials",
    )
    rotated_from = models.ForeignKey(
        "self",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="rotations",
    )
    last_used_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "integrations_credential"
        ordering = ["-created_at"]
        verbose_name = "Integration Credential"
        verbose_name_plural = "Integration Credentials"
        constraints = [
            models.UniqueConstraint(
                fields=["integration", "name"],
                condition=Q(status="active"),
                name="uniq_active_int_cred_name",
            ),
            models.CheckConstraint(
                condition=Q(status__in=["active", "revoked", "rotated"]),
                name="chk_int_cred_valid_status",
            ),
        ]

    @property
    def is_expired(self) -> bool:
        return bool(self.expires_at is not None and self.expires_at <= timezone.now())

    @property
    def is_active(self) -> bool:
        """Return True when credential is active, unrevoked, and unexpired."""
        return (
            self.status == self.Status.ACTIVE
            and self.revoked_at is None
            and not self.is_expired
        )

    def verify_secret(self, raw_secret: str) -> bool:
        """Constant-time verification of a candidate credential secret."""
        return verify_integration_secret(raw_secret, self.secret_hash)

    def clean(self) -> None:
        super().clean()
        self.name = (self.name or "").strip()
        if not self.name:
            raise ValidationError({"name": "Credential name cannot be blank."})
        self.key_id = (self.key_id or "").strip()
        if not self.key_id:
            raise ValidationError({"key_id": "Credential key_id cannot be blank."})
        if (
            not self.secret_hash
            or not self.secret_hash.startswith("pbkdf2_sha256$")
            or len(self.secret_hash) < 40
        ):
            raise ValidationError(
                {"secret_hash": "Credential secret_hash must be a valid salted PBKDF2-SHA256 hash."}
            )
        if self.integration_id is not None:
            if self.organization_id is not None and self.integration.organization_id != self.organization_id:
                raise ValidationError(
                    {"integration": "Credential organization must match integration organization."}
                )
            if self.service_id is not None and self.integration.service_id != self.service_id:
                raise ValidationError(
                    {"integration": "Credential service must match integration service."}
                )
            if self.environment_id is not None and self.integration.environment_id != self.environment_id:
                raise ValidationError(
                    {"integration": "Credential environment must match integration environment."}
                )
        if self.service_id is not None and self.organization_id is not None:
            if self.service.organization_id != self.organization_id:
                raise ValidationError(
                    {"service": "Credential service must belong to the same organization."}
                )
        if self.environment_id is not None and self.service_id is not None:
            if self.environment.service_id != self.service_id:
                raise ValidationError(
                    {"environment": "Credential environment must belong to the target service."}
                )
        if self.rotated_from_id is not None:
            if self.rotated_from_id == self.id:
                raise ValidationError({"rotated_from": "Credential cannot rotate from itself."})
            if self.integration_id is not None and self.rotated_from.integration_id != self.integration_id:
                raise ValidationError(
                    {"rotated_from": "Rotated credential must belong to the same integration."}
                )
        if self.status == self.Status.ACTIVE:
            if self.revoked_at is not None:
                raise ValidationError(
                    {"revoked_at": "Active credentials cannot have revoked_at set."}
                )
        elif self.revoked_at is None:
            self.revoked_at = timezone.now()

    def save(self, *args: Any, **kwargs: Any) -> None:
        self.clean()
        super().save(*args, **kwargs)

    def delete(self, *args: Any, **kwargs: Any) -> tuple[int, dict[str, int]]:
        raise ValidationError(
            "Integration credentials cannot be hard-deleted; revoke or rotate instead."
        )

    def __str__(self) -> str:
        return f"{self.integration} [{self.key_id}] ({self.status})"


class IntegrationCheckRun(UUIDTimestampedModel):
    """Diagnostic health-check execution record for a ServiceIntegration."""

    class CheckType(models.TextChoices):
        SELF_CHECK = "self_check", "Configuration & Readiness Check"
        INGESTION_PROBE = "ingestion_probe", "OTLP Ingestion Health Probe"

    class Status(models.TextChoices):
        SUCCESS = "success", "Success"
        FAILURE = "failure", "Failure"

    organization = models.ForeignKey(
        "organizations.Organization",
        on_delete=models.PROTECT,
        related_name="integration_check_runs",
    )
    integration = models.ForeignKey(
        ServiceIntegration,
        on_delete=models.PROTECT,
        related_name="check_runs",
    )
    triggered_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="triggered_integration_checks",
    )
    triggered_by_membership = models.ForeignKey(
        "organizations.OrganizationMembership",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="triggered_integration_checks",
    )
    check_type = models.CharField(
        max_length=32,
        choices=CheckType.choices,
        default=CheckType.SELF_CHECK,
    )
    started_at = models.DateTimeField(default=timezone.now)
    completed_at = models.DateTimeField(null=True, blank=True)
    status = models.CharField(
        max_length=16,
        choices=Status.choices,
        db_index=True,
    )
    failure_code = models.CharField(max_length=64, blank=True, default="")
    diagnostic_summary = models.CharField(max_length=500, blank=True, default="")
    details = models.JSONField(default=dict, blank=True)

    class Meta:
        db_table = "integrations_check_run"
        ordering = ["-started_at", "-created_at"]
        verbose_name = "Integration Check Run"
        verbose_name_plural = "Integration Check Runs"
        constraints = [
            models.CheckConstraint(
                condition=Q(status__in=["success", "failure"]),
                name="chk_int_check_valid_status",
            ),
        ]

    def clean(self) -> None:
        super().clean()
        if self.status not in self.Status.values:
            raise ValidationError({"status": f"Unsupported check status '{self.status}'."})
        if self.integration_id is not None and self.organization_id is not None:
            if self.integration.organization_id != self.organization_id:
                raise ValidationError(
                    {"integration": "Check run integration must belong to same organization."}
                )

    def save(self, *args: Any, **kwargs: Any) -> None:
        self.clean()
        super().save(*args, **kwargs)

    def delete(self, *args: Any, **kwargs: Any) -> tuple[int, dict[str, int]]:
        raise ValidationError("Integration check run records cannot be hard-deleted.")

    def __str__(self) -> str:
        return f"{self.integration} check={self.status}"
