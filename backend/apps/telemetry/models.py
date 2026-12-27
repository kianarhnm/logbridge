"""Phase 5.4 foundational telemetry ingestion models.

Design invariants:
- IngestionCredential binds an external generic webhook source strictly to one
  (Organization, Service, Environment) tuple within the CanonicalModule.SOFTWARE
  monitoring domain.
- Plaintext credential secrets are never stored or retrievable after creation or
  rotation; only SHA-256 digests (`secret_hash`) and a non-secret `key_id` are
  persisted, verified in constant time via `hmac.compare_digest`.
- RawTelemetryRecord preserves validated incoming payloads privately with strict
  size/JSON bounds and processing status history (never storing auth headers).
- LogEvent stores normalized, tenant-isolated structured log events with a
  database-enforced unique fingerprint per (organization, service, environment)
  to prevent duplicate ingestion under retries and concurrent webhook delivery.
- Historical records (credentials, raw records, log events) block hard deletion.
"""

from __future__ import annotations

import hashlib
import hmac
import math
import re
import secrets
from datetime import datetime
from typing import Any

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q
from django.utils import timezone

from apps.core.models import UUIDTimestampedModel
from apps.rbac.catalog import CanonicalModule

_SHA256_HEX_RE = re.compile(r"^[0-9a-f]{64}$")
_OTEL_TRACE_ID_RE = re.compile(r"^[0-9a-f]{1,64}$")
_OTEL_SPAN_ID_RE = re.compile(r"^[0-9a-f]{1,32}$")


def _validate_otel_hex_id(
    value: Any,
    *,
    field_name: str,
    pattern: re.Pattern[str],
    allow_blank: bool = False,
) -> str:
    """Normalize and validate an OpenTelemetry hex trace/span identifier (rejecting all-zero IDs)."""
    if value is None:
        if allow_blank:
            return ""
        raise ValidationError({field_name: f"{field_name} cannot be blank."})
    if not isinstance(value, str):
        raise ValidationError({field_name: f"{field_name} must be a hexadecimal string."})
    normalized = value.strip().lower()
    if not normalized:
        if allow_blank:
            return ""
        raise ValidationError({field_name: f"{field_name} cannot be blank."})
    if not pattern.fullmatch(normalized) or set(normalized) <= {"0"}:
        raise ValidationError(
            {field_name: f"{field_name} must be a non-zero lowercase hexadecimal identifier."}
        )
    return normalized


def _validate_sha256_hex(value: Any, *, field_name: str, error_message: str) -> str:
    """Normalize and validate that a digest/fingerprint is a 64-character lowercase SHA-256 hex string."""
    if not isinstance(value, str):
        raise ValidationError({field_name: error_message})
    normalized = value.strip().lower()
    if not _SHA256_HEX_RE.fullmatch(normalized):
        raise ValidationError({field_name: error_message})
    return normalized

MAX_TELEMETRY_PAYLOAD_BYTES = 65536
MAX_OTLP_PAYLOAD_BYTES = 1_048_576
MAX_TELEMETRY_JSON_DEPTH = 16
MAX_TELEMETRY_OBJECT_KEYS = 256
MAX_OTLP_JSON_KEYS = 8192
MAX_TIMESTAMP_FUTURE_SKEW_SECONDS = 300
MAX_TIMESTAMP_PAST_AGE_DAYS = 30
MAX_LOG_MESSAGE_LENGTH = 8192
MAX_METRIC_NAME_LENGTH = 255
MAX_METRIC_UNIT_LENGTH = 64
MAX_METRIC_ATTRIBUTES = 16
MAX_METRIC_SERIES_PER_ENVIRONMENT = 500

RESERVED_ATTRIBUTE_KEYS: frozenset[str] = frozenset(
    {
        "organization_id",
        "organization_slug",
        "service_id",
        "service_slug",
        "environment_id",
        "environment_slug",
        "tenant_id",
        "credential_id",
        "raw_record_id",
        "fingerprint",
        "secret",
        "secret_hash",
        "key_secret",
        "token",
        "password",
        "authorization",
        "api_key",
        "private_key",
        "cookie",
    }
)

SENSITIVE_ATTRIBUTE_SUBSTRINGS: tuple[str, ...] = (
    "password",
    "secret",
    "token",
    "credential",
    "authorization",
    "cookie",
    "set-cookie",
    "private_key",
    "api_key",
    "api-key",
    "auth-token",
    "client-secret",
)


def generate_credential_key_id() -> str:
    """Return a non-secret, globally unique webhook key identifier."""
    return f"lbi_{secrets.token_hex(12)}"


def generate_credential_secret() -> str:
    """Return a high-entropy random credential secret for one-time issuance."""
    return secrets.token_urlsafe(32)


def hash_credential_secret(raw_secret: str) -> str:
    """Hash a raw credential secret using SHA-256 hex digest."""
    return hashlib.sha256(raw_secret.encode("utf-8")).hexdigest()


def verify_credential_secret(raw_secret: str, stored_hash: str) -> bool:
    """Compare raw_secret against stored SHA-256 digest in constant time."""
    if not raw_secret or not stored_hash:
        return False
    candidate = hash_credential_secret(raw_secret)
    return hmac.compare_digest(candidate, stored_hash)


class IngestionCredential(UUIDTimestampedModel):
    """Scoped, revocable, rotatable webhook credential for software telemetry ingestion."""

    class SourceType(models.TextChoices):
        GENERIC_WEBHOOK = "generic_webhook", "Generic Webhook"

    class Status(models.TextChoices):
        ACTIVE = "active", "Active"
        REVOKED = "revoked", "Revoked"
        ROTATED = "rotated", "Rotated"

    organization = models.ForeignKey(
        "organizations.Organization",
        on_delete=models.PROTECT,
        related_name="ingestion_credentials",
    )
    service = models.ForeignKey(
        "services.Service",
        on_delete=models.PROTECT,
        related_name="ingestion_credentials",
    )
    environment = models.ForeignKey(
        "services.Environment",
        on_delete=models.PROTECT,
        related_name="ingestion_credentials",
    )
    name = models.CharField(max_length=120)
    key_id = models.CharField(
        max_length=64,
        unique=True,
        default=generate_credential_key_id,
    )
    secret_hash = models.CharField(max_length=128)
    source_type = models.CharField(
        max_length=32,
        choices=SourceType.choices,
        default=SourceType.GENERIC_WEBHOOK,
        db_index=True,
    )
    monitoring_module = models.CharField(
        max_length=32,
        choices=CanonicalModule.choices,
        default=CanonicalModule.SOFTWARE,
        db_index=True,
    )
    status = models.CharField(
        max_length=16,
        choices=Status.choices,
        default=Status.ACTIVE,
        db_index=True,
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="created_ingestion_credentials",
    )
    created_by_membership = models.ForeignKey(
        "organizations.OrganizationMembership",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="created_ingestion_credentials",
    )
    revoked_at = models.DateTimeField(null=True, blank=True)
    revoked_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="revoked_ingestion_credentials",
    )
    revoked_by_membership = models.ForeignKey(
        "organizations.OrganizationMembership",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="revoked_ingestion_credentials",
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
        db_table = "telemetry_ingestion_credential"
        ordering = ["-created_at"]
        verbose_name = "Ingestion Credential"
        verbose_name_plural = "Ingestion Credentials"
        constraints = [
            models.UniqueConstraint(
                fields=["organization", "name"],
                condition=Q(status="active"),
                name="uniq_active_ingestion_cred_org_name",
            ),
            models.CheckConstraint(
                condition=Q(source_type="generic_webhook"),
                name="chk_ingestion_cred_source_type",
            ),
            models.CheckConstraint(
                condition=Q(monitoring_module=CanonicalModule.SOFTWARE),
                name="chk_ingestion_cred_software_only",
            ),
            models.CheckConstraint(
                condition=Q(status__in=["active", "revoked", "rotated"]),
                name="chk_ingestion_cred_valid_status",
            ),
        ]

    @property
    def is_active(self) -> bool:
        """Return True when credential status is ACTIVE and unrevoked."""
        return self.status == self.Status.ACTIVE and self.revoked_at is None

    def verify_secret(self, raw_secret: str) -> bool:
        """Constant-time verification of a candidate webhook secret."""
        return verify_credential_secret(raw_secret, self.secret_hash)

    def clean(self) -> None:
        super().clean()
        self.name = (self.name or "").strip()
        if not self.name:
            raise ValidationError({"name": "Credential name cannot be blank."})

        self.key_id = (self.key_id or "").strip()
        if not self.key_id:
            raise ValidationError({"key_id": "Credential key_id cannot be blank."})

        self.secret_hash = _validate_sha256_hex(
            self.secret_hash,
            field_name="secret_hash",
            error_message="Credential secret_hash must be a valid SHA-256 hex digest.",
        )

        if self.source_type != self.SourceType.GENERIC_WEBHOOK:
            raise ValidationError(
                {"source_type": "Only 'generic_webhook' is supported in this ingestion phase."}
            )

        if self.monitoring_module != CanonicalModule.SOFTWARE:
            raise ValidationError(
                {"monitoring_module": "Only 'software' monitoring telemetry is supported in this phase."}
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

        if self.created_by_membership_id is not None and self.organization_id is not None:
            if self.created_by_membership.organization_id != self.organization_id:
                raise ValidationError(
                    {"created_by_membership": "Creator membership must belong to the same organization."}
                )
            if (
                self.created_by_id is not None
                and self.created_by_membership.user_id != self.created_by_id
            ):
                raise ValidationError(
                    {"created_by_membership": "Creator membership must belong to created_by user."}
                )

        if self.revoked_by_membership_id is not None and self.organization_id is not None:
            if self.revoked_by_membership.organization_id != self.organization_id:
                raise ValidationError(
                    {"revoked_by_membership": "Revoker membership must belong to the same organization."}
                )
            if (
                self.revoked_by_id is not None
                and self.revoked_by_membership.user_id != self.revoked_by_id
            ):
                raise ValidationError(
                    {"revoked_by_membership": "Revoker membership must belong to revoked_by user."}
                )

        if self.rotated_from_id is not None:
            if self.rotated_from_id == self.id:
                raise ValidationError({"rotated_from": "Credential cannot rotate from itself."})
            if (
                self.organization_id is not None
                and self.rotated_from.organization_id != self.organization_id
            ):
                raise ValidationError(
                    {"rotated_from": "Rotated credential must belong to the same organization."}
                )
            if self.service_id is not None and self.rotated_from.service_id != self.service_id:
                raise ValidationError(
                    {"rotated_from": "Rotated credential must target the same service."}
                )
            if (
                self.environment_id is not None
                and self.rotated_from.environment_id != self.environment_id
            ):
                raise ValidationError(
                    {"rotated_from": "Rotated credential must target the same environment."}
                )

        if self.status == self.Status.ACTIVE:
            if self.revoked_at is not None:
                raise ValidationError(
                    {"revoked_at": "Active credentials cannot have revoked_at set."}
                )
        else:
            if self.revoked_at is None:
                self.revoked_at = timezone.now()

    def save(self, *args: Any, **kwargs: Any) -> None:
        self.clean()
        super().save(*args, **kwargs)

    def delete(self, *args: Any, **kwargs: Any) -> tuple[int, dict[str, int]]:
        raise ValidationError(
            "Ingestion credentials cannot be hard-deleted; revoke or rotate the credential instead."
        )

    def __str__(self) -> str:
        return f"{self.organization.slug}:{self.service.slug}/{self.environment.slug} [{self.key_id}] ({self.status})"


class RawTelemetryRecord(UUIDTimestampedModel):
    """Private audit/staging record of validated incoming webhook telemetry payloads."""

    class ProcessingStatus(models.TextChoices):
        RECEIVED = "received", "Received"
        PROCESSED = "processed", "Processed"
        DUPLICATE = "duplicate", "Duplicate"
        FAILED = "failed", "Failed"

    organization = models.ForeignKey(
        "organizations.Organization",
        on_delete=models.PROTECT,
        related_name="raw_telemetry_records",
    )
    credential = models.ForeignKey(
        IngestionCredential,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="raw_records",
    )
    integration = models.ForeignKey(
        "integrations.ServiceIntegration",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="raw_telemetry_records",
    )
    integration_credential = models.ForeignKey(
        "integrations.IntegrationCredential",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="raw_telemetry_records",
    )
    monitoring_module = models.CharField(
        max_length=32,
        choices=CanonicalModule.choices,
        default=CanonicalModule.SOFTWARE,
        db_index=True,
    )
    service = models.ForeignKey(
        "services.Service",
        on_delete=models.PROTECT,
        related_name="raw_telemetry_records",
    )
    environment = models.ForeignKey(
        "services.Environment",
        on_delete=models.PROTECT,
        related_name="raw_telemetry_records",
    )
    source_identifier = models.CharField(
        max_length=64,
        default=IngestionCredential.SourceType.GENERIC_WEBHOOK,
        db_index=True,
    )
    received_at = models.DateTimeField(default=timezone.now, db_index=True)
    content_type = models.CharField(max_length=128, default="application/json")
    payload_bytes = models.PositiveIntegerField()
    payload = models.JSONField()
    payload_hash = models.CharField(max_length=64, db_index=True)
    processing_status = models.CharField(
        max_length=16,
        choices=ProcessingStatus.choices,
        default=ProcessingStatus.RECEIVED,
        db_index=True,
    )
    failure_reason_code = models.CharField(max_length=64, blank=True, default="")
    failure_detail = models.TextField(blank=True, default="")
    attempt_count = models.PositiveIntegerField(default=1)
    processed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "telemetry_raw_record"
        ordering = ["-received_at", "-created_at"]
        verbose_name = "Raw Telemetry Record"
        verbose_name_plural = "Raw Telemetry Records"
        indexes = [
            models.Index(
                fields=["organization", "processing_status", "-received_at"],
                name="idx_raw_tel_org_status_recv",
            ),
            models.Index(
                fields=["organization", "service", "environment", "-received_at"],
                name="idx_raw_tel_scope_recv",
            ),
        ]

    def clean(self) -> None:
        super().clean()
        if self.monitoring_module != CanonicalModule.SOFTWARE:
            raise ValidationError(
                {"monitoring_module": "Only 'software' monitoring telemetry is supported."}
            )
        max_bytes = (
            MAX_OTLP_PAYLOAD_BYTES
            if self.integration_id is not None or self.integration_credential_id is not None
            else MAX_TELEMETRY_PAYLOAD_BYTES
        )
        if self.payload_bytes > max_bytes:
            raise ValidationError(
                {"payload_bytes": f"Payload exceeds {max_bytes} bytes."}
            )
        self.payload_hash = _validate_sha256_hex(
            self.payload_hash,
            field_name="payload_hash",
            error_message="Payload hash must be a 64-character SHA-256 hex digest.",
        )
        if self.credential_id is None and self.integration_credential_id is None:
            raise ValidationError(
                {"credential": "A scoped webhook credential or integration credential is required."}
            )
        if self.service_id is not None and self.organization_id is not None:
            if self.service.organization_id != self.organization_id:
                raise ValidationError(
                    {"service": "Raw record service must belong to the same organization."}
                )
        if self.environment_id is not None and self.service_id is not None:
            if self.environment.service_id != self.service_id:
                raise ValidationError(
                    {"environment": "Raw record environment must belong to the target service."}
                )
        if self.credential_id is not None:
            if (
                self.organization_id is not None
                and self.credential.organization_id != self.organization_id
            ):
                raise ValidationError(
                    {"credential": "Raw record credential must belong to the same organization."}
                )
            if self.service_id is not None and self.credential.service_id != self.service_id:
                raise ValidationError(
                    {"credential": "Raw record credential must match the target service."}
                )
            if (
                self.environment_id is not None
                and self.credential.environment_id != self.environment_id
            ):
                raise ValidationError(
                    {"credential": "Raw record credential must match the target environment."}
                )
        if self.integration_id is not None:
            if (
                self.organization_id is not None
                and self.integration.organization_id != self.organization_id
            ):
                raise ValidationError(
                    {"integration": "Raw record integration must belong to the same organization."}
                )
            if self.service_id is not None and self.integration.service_id != self.service_id:
                raise ValidationError(
                    {"integration": "Raw record integration must match the target service."}
                )
            if (
                self.environment_id is not None
                and self.integration.environment_id != self.environment_id
            ):
                raise ValidationError(
                    {"integration": "Raw record integration must match the target environment."}
                )
        if self.integration_credential_id is not None:
            if (
                self.organization_id is not None
                and self.integration_credential.organization_id != self.organization_id
            ):
                raise ValidationError(
                    {
                        "integration_credential": (
                            "Raw record integration credential must belong to the same organization."
                        )
                    }
                )
            if (
                self.service_id is not None
                and self.integration_credential.service_id != self.service_id
            ):
                raise ValidationError(
                    {
                        "integration_credential": (
                            "Raw record integration credential must match the target service."
                        )
                    }
                )
            if (
                self.environment_id is not None
                and self.integration_credential.environment_id != self.environment_id
            ):
                raise ValidationError(
                    {
                        "integration_credential": (
                            "Raw record integration credential must match the target environment."
                        )
                    }
                )
            if (
                self.integration_id is not None
                and self.integration_credential.integration_id != self.integration_id
            ):
                raise ValidationError(
                    {
                        "integration_credential": (
                            "Raw record integration credential must belong to target integration."
                        )
                    }
                )

    def save(self, *args: Any, **kwargs: Any) -> None:
        self.clean()
        super().save(*args, **kwargs)

    def delete(self, *args: Any, **kwargs: Any) -> tuple[int, dict[str, int]]:
        raise ValidationError("Raw telemetry records cannot be hard-deleted.")

    def __str__(self) -> str:
        return (
            f"{self.organization.slug}:{self.service.slug}/{self.environment.slug} "
            f"raw={self.id} ({self.processing_status})"
        )


class LogEvent(UUIDTimestampedModel):
    """Normalized, deduplicated, tenant-isolated structured software log event."""

    class Severity(models.TextChoices):
        DEBUG = "debug", "Debug"
        INFO = "info", "Info"
        WARNING = "warning", "Warning"
        ERROR = "error", "Error"
        CRITICAL = "critical", "Critical"

    organization = models.ForeignKey(
        "organizations.Organization",
        on_delete=models.PROTECT,
        related_name="log_events",
    )
    service = models.ForeignKey(
        "services.Service",
        on_delete=models.PROTECT,
        related_name="log_events",
    )
    environment = models.ForeignKey(
        "services.Environment",
        on_delete=models.PROTECT,
        related_name="log_events",
    )
    raw_record = models.ForeignKey(
        RawTelemetryRecord,
        on_delete=models.PROTECT,
        related_name="log_events",
    )
    integration = models.ForeignKey(
        "integrations.ServiceIntegration",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="log_events",
    )
    monitoring_module = models.CharField(
        max_length=32,
        choices=CanonicalModule.choices,
        default=CanonicalModule.SOFTWARE,
        db_index=True,
    )
    source = models.CharField(
        max_length=64,
        default=IngestionCredential.SourceType.GENERIC_WEBHOOK,
        db_index=True,
    )
    source_event_id = models.CharField(max_length=255, blank=True, default="", db_index=True)
    event_type = models.CharField(max_length=120, db_index=True)
    severity = models.CharField(
        max_length=16,
        choices=Severity.choices,
        default=Severity.INFO,
        db_index=True,
    )
    message = models.TextField()
    occurred_at = models.DateTimeField(db_index=True)
    received_at = models.DateTimeField(db_index=True)
    attributes = models.JSONField(default=dict, blank=True)
    fingerprint = models.CharField(max_length=64, db_index=True)

    class Meta:
        db_table = "telemetry_log_event"
        ordering = ["-occurred_at", "-created_at"]
        verbose_name = "Log Event"
        verbose_name_plural = "Log Events"
        constraints = [
            models.UniqueConstraint(
                fields=["organization", "service", "environment", "fingerprint"],
                name="uniq_log_event_dedup_fingerprint",
            ),
            models.CheckConstraint(
                condition=Q(severity__in=["debug", "info", "warning", "error", "critical"]),
                name="chk_log_event_valid_severity",
            ),
        ]
        indexes = [
            models.Index(
                fields=["organization", "service", "environment", "-occurred_at"],
                name="idx_log_event_scope_occ",
            ),
            models.Index(
                fields=["organization", "-occurred_at", "-id"],
                name="idx_log_event_org_occ_id",
            ),
            models.Index(
                fields=["organization", "created_at", "id"],
                name="idx_log_event_org_crt_id",
            ),
            models.Index(
                fields=["organization", "environment", "created_at", "id"],
                name="idx_log_event_scope_crt_id",
            ),
        ]

    def clean(self) -> None:
        super().clean()
        self.event_type = (self.event_type or "").strip()
        if not self.event_type:
            raise ValidationError({"event_type": "Event type cannot be blank."})

        self.message = (self.message or "").strip()
        if not self.message:
            raise ValidationError({"message": "Log event message cannot be blank."})
        if len(self.message) > MAX_LOG_MESSAGE_LENGTH:
            raise ValidationError(
                {"message": f"Log event message exceeds {MAX_LOG_MESSAGE_LENGTH} characters."}
            )

        if self.severity not in self.Severity.values:
            raise ValidationError({"severity": f"Unsupported severity '{self.severity}'."})

        self.fingerprint = _validate_sha256_hex(
            self.fingerprint,
            field_name="fingerprint",
            error_message="Event fingerprint must be a 64-character SHA-256 hex digest.",
        )

        if self.attributes is None:
            self.attributes = {}
        elif not isinstance(self.attributes, dict):
            raise ValidationError({"attributes": "Event attributes must be a JSON object."})

        if self.service_id is not None and self.organization_id is not None:
            if self.service.organization_id != self.organization_id:
                raise ValidationError(
                    {"service": "Log event service must belong to the same organization."}
                )

        if self.environment_id is not None and self.service_id is not None:
            if self.environment.service_id != self.service_id:
                raise ValidationError(
                    {"environment": "Log event environment must belong to the target service."}
                )

        if self.raw_record_id is not None:
            if (
                self.organization_id is not None
                and self.raw_record.organization_id != self.organization_id
            ):
                raise ValidationError(
                    {"raw_record": "Log event raw_record must belong to the same organization."}
                )
            if self.service_id is not None and self.raw_record.service_id != self.service_id:
                raise ValidationError(
                    {"raw_record": "Log event raw_record must match target service."}
                )
            if (
                self.environment_id is not None
                and self.raw_record.environment_id != self.environment_id
            ):
                raise ValidationError(
                    {"raw_record": "Log event raw_record must match target environment."}
                )

    def save(self, *args: Any, **kwargs: Any) -> None:
        self.clean()
        super().save(*args, **kwargs)

    def delete(self, *args: Any, **kwargs: Any) -> tuple[int, dict[str, int]]:
        raise ValidationError("Log events cannot be hard-deleted.")

    def __str__(self) -> str:
        return (
            f"{self.organization.slug}:{self.service.slug}/{self.environment.slug} "
            f"[{self.severity}] {self.event_type}"
        )


class MetricSeries(UUIDTimestampedModel):
    """Tenant-, Service-, and Environment-scoped OpenTelemetry application metric series."""

    class MetricType(models.TextChoices):
        GAUGE = "gauge", "Gauge"
        SUM = "sum", "Sum / Counter"

    class Temporality(models.TextChoices):
        UNSPECIFIED = "unspecified", "Unspecified"
        DELTA = "delta", "Delta"
        CUMULATIVE = "cumulative", "Cumulative"

    organization = models.ForeignKey(
        "organizations.Organization",
        on_delete=models.PROTECT,
        related_name="metric_series",
    )
    service = models.ForeignKey(
        "services.Service",
        on_delete=models.PROTECT,
        related_name="metric_series",
    )
    environment = models.ForeignKey(
        "services.Environment",
        on_delete=models.PROTECT,
        related_name="metric_series",
    )
    integration = models.ForeignKey(
        "integrations.ServiceIntegration",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="metric_series",
    )
    monitoring_module = models.CharField(
        max_length=32,
        choices=CanonicalModule.choices,
        default=CanonicalModule.SOFTWARE,
        db_index=True,
    )
    source = models.CharField(
        max_length=64,
        default="opentelemetry_otlp",
        db_index=True,
    )
    name = models.CharField(max_length=MAX_METRIC_NAME_LENGTH, db_index=True)
    description = models.TextField(blank=True, default="")
    unit = models.CharField(max_length=MAX_METRIC_UNIT_LENGTH, blank=True, default="")
    metric_type = models.CharField(
        max_length=16,
        choices=MetricType.choices,
        db_index=True,
    )
    temporality = models.CharField(
        max_length=24,
        choices=Temporality.choices,
        default=Temporality.UNSPECIFIED,
    )
    is_monotonic = models.BooleanField(default=False)
    instrumentation_scope = models.JSONField(default=dict, blank=True)
    resource_attributes = models.JSONField(default=dict, blank=True)
    attributes = models.JSONField(default=dict, blank=True)
    series_fingerprint = models.CharField(max_length=64, db_index=True)
    last_point_at = models.DateTimeField(null=True, blank=True, db_index=True)
    last_value = models.FloatField(null=True, blank=True)

    class Meta:
        db_table = "telemetry_metric_series"
        ordering = ["name", "-last_point_at", "-created_at"]
        verbose_name = "Metric Series"
        verbose_name_plural = "Metric Series"
        constraints = [
            models.UniqueConstraint(
                fields=["organization", "service", "environment", "series_fingerprint"],
                name="uniq_telemetry_metric_series_fp",
            ),
            models.CheckConstraint(
                condition=Q(metric_type__in=["gauge", "sum"]),
                name="chk_metric_series_valid_type",
            ),
            models.CheckConstraint(
                condition=Q(temporality__in=["unspecified", "delta", "cumulative"]),
                name="chk_metric_series_valid_temp",
            ),
            models.CheckConstraint(
                condition=Q(monitoring_module=CanonicalModule.SOFTWARE),
                name="chk_metric_series_software_only",
            ),
        ]
        indexes = [
            models.Index(
                fields=["organization", "service", "environment", "name"],
                name="idx_metric_series_scope_name",
            ),
        ]

    def clean(self) -> None:
        super().clean()
        self.name = (self.name or "").strip()
        if not self.name:
            raise ValidationError({"name": "Metric series name cannot be blank."})
        if len(self.name) > MAX_METRIC_NAME_LENGTH:
            raise ValidationError(
                {"name": f"Metric name exceeds {MAX_METRIC_NAME_LENGTH} characters."}
            )
        self.unit = (self.unit or "").strip()[:MAX_METRIC_UNIT_LENGTH]
        if self.monitoring_module != CanonicalModule.SOFTWARE:
            raise ValidationError(
                {"monitoring_module": "Only 'software' metric telemetry is supported."}
            )
        if self.metric_type not in self.MetricType.values:
            raise ValidationError({"metric_type": f"Unsupported metric_type '{self.metric_type}'."})
        if self.temporality not in self.Temporality.values:
            raise ValidationError({"temporality": f"Unsupported temporality '{self.temporality}'."})
        self.series_fingerprint = _validate_sha256_hex(
            self.series_fingerprint,
            field_name="series_fingerprint",
            error_message="Series fingerprint must be a 64-character SHA-256 hex digest.",
        )
        if self.attributes is None:
            self.attributes = {}
        elif not isinstance(self.attributes, dict):
            raise ValidationError({"attributes": "Series attributes must be a JSON object."})
        if len(self.attributes) > MAX_METRIC_ATTRIBUTES:
            raise ValidationError(
                {"attributes": f"Series attributes exceed limit of {MAX_METRIC_ATTRIBUTES}."}
            )
        if self.last_value is not None and not math.isfinite(self.last_value):
            raise ValidationError({"last_value": "Metric last_value must be finite."})
        if self.service_id is not None and self.organization_id is not None:
            if self.service.organization_id != self.organization_id:
                raise ValidationError(
                    {"service": "Metric series service must belong to the same organization."}
                )
        if self.environment_id is not None and self.service_id is not None:
            if self.environment.service_id != self.service_id:
                raise ValidationError(
                    {"environment": "Metric series environment must belong to the target service."}
                )
        if self.integration_id is not None:
            if (
                self.organization_id is not None
                and self.integration.organization_id != self.organization_id
            ):
                raise ValidationError(
                    {"integration": "Metric series integration must belong to same organization."}
                )
            if self.service_id is not None and self.integration.service_id != self.service_id:
                raise ValidationError(
                    {"integration": "Metric series integration must match target service."}
                )
            if (
                self.environment_id is not None
                and self.integration.environment_id != self.environment_id
            ):
                raise ValidationError(
                    {"integration": "Metric series integration must match target environment."}
                )

    def save(self, *args: Any, **kwargs: Any) -> None:
        self.clean()
        super().save(*args, **kwargs)

    def delete(self, *args: Any, **kwargs: Any) -> tuple[int, dict[str, int]]:
        raise ValidationError("Metric series records cannot be hard-deleted.")

    def __str__(self) -> str:
        return f"{self.organization.slug}:{self.service.slug}/{self.environment.slug} {self.name}"


class MetricPoint(UUIDTimestampedModel):
    """Deduplicated, tenant-isolated numeric data point belonging to one MetricSeries."""

    class ValueType(models.TextChoices):
        DOUBLE = "double", "Double"
        INT = "int", "Integer"

    organization = models.ForeignKey(
        "organizations.Organization",
        on_delete=models.PROTECT,
        related_name="metric_points",
    )
    service = models.ForeignKey(
        "services.Service",
        on_delete=models.PROTECT,
        related_name="metric_points",
    )
    environment = models.ForeignKey(
        "services.Environment",
        on_delete=models.PROTECT,
        related_name="metric_points",
    )
    series = models.ForeignKey(
        MetricSeries,
        on_delete=models.PROTECT,
        related_name="points",
    )
    raw_record = models.ForeignKey(
        RawTelemetryRecord,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="metric_points",
    )
    timestamp = models.DateTimeField(db_index=True)
    start_timestamp = models.DateTimeField(null=True, blank=True)
    value = models.FloatField()
    value_type = models.CharField(
        max_length=16,
        choices=ValueType.choices,
        default=ValueType.DOUBLE,
    )
    point_fingerprint = models.CharField(max_length=64, db_index=True)

    class Meta:
        db_table = "telemetry_metric_point"
        ordering = ["-timestamp", "-created_at"]
        verbose_name = "Metric Point"
        verbose_name_plural = "Metric Points"
        constraints = [
            models.UniqueConstraint(
                fields=["series", "point_fingerprint"],
                name="uniq_metric_point_series_fp",
            ),
            models.CheckConstraint(
                condition=Q(value_type__in=["double", "int"]),
                name="chk_metric_point_valid_val_type",
            ),
        ]
        indexes = [
            models.Index(
                fields=["series", "-timestamp"],
                name="idx_metric_point_series_ts",
            ),
            models.Index(
                fields=["organization", "service", "environment", "-timestamp"],
                name="idx_metric_point_scope_ts",
            ),
        ]

    def clean(self) -> None:
        super().clean()
        if isinstance(self.value, bool) or self.value is None or not math.isfinite(float(self.value)):
            raise ValidationError({"value": "Metric point value must be a finite number."})
        self.value = float(self.value)
        if self.value_type not in self.ValueType.values:
            raise ValidationError({"value_type": f"Unsupported value_type '{self.value_type}'."})
        self.point_fingerprint = _validate_sha256_hex(
            self.point_fingerprint,
            field_name="point_fingerprint",
            error_message="Point fingerprint must be a 64-character SHA-256 hex digest.",
        )
        if not isinstance(self.timestamp, datetime):
            raise ValidationError({"timestamp": "Metric point timestamp must be a valid datetime."})
        if self.series_id is not None:
            if self.organization_id is not None and self.series.organization_id != self.organization_id:
                raise ValidationError(
                    {"series": "Metric point organization must match series organization."}
                )
            if self.service_id is not None and self.series.service_id != self.service_id:
                raise ValidationError(
                    {"series": "Metric point service must match series service."}
                )
            if self.environment_id is not None and self.series.environment_id != self.environment_id:
                raise ValidationError(
                    {"series": "Metric point environment must match series environment."}
                )

    def save(self, *args: Any, **kwargs: Any) -> None:
        self.clean()
        super().save(*args, **kwargs)

    def delete(self, *args: Any, **kwargs: Any) -> tuple[int, dict[str, int]]:
        raise ValidationError("Metric points cannot be hard-deleted.")

    def __str__(self) -> str:
        return f"{self.series.name}={self.value} @ {self.timestamp.isoformat()}"


class TraceSpan(UUIDTimestampedModel):
    """Normalized, deduplicated, tenant-isolated distributed trace span (OTLP/HTTP Traces)."""

    class SpanKind(models.TextChoices):
        UNSPECIFIED = "unspecified", "Unspecified"
        INTERNAL = "internal", "Internal"
        SERVER = "server", "Server"
        CLIENT = "client", "Client"
        PRODUCER = "producer", "Producer"
        CONSUMER = "consumer", "Consumer"

    class StatusCode(models.TextChoices):
        UNSET = "unset", "Unset"
        OK = "ok", "OK"
        ERROR = "error", "Error"

    organization = models.ForeignKey(
        "organizations.Organization",
        on_delete=models.PROTECT,
        related_name="trace_spans",
    )
    service = models.ForeignKey(
        "services.Service",
        on_delete=models.PROTECT,
        related_name="trace_spans",
    )
    environment = models.ForeignKey(
        "services.Environment",
        on_delete=models.PROTECT,
        related_name="trace_spans",
    )
    raw_record = models.ForeignKey(
        RawTelemetryRecord,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="trace_spans",
    )
    integration = models.ForeignKey(
        "integrations.ServiceIntegration",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="trace_spans",
    )
    monitoring_module = models.CharField(
        max_length=32,
        choices=CanonicalModule.choices,
        default=CanonicalModule.SOFTWARE,
        db_index=True,
    )
    source = models.CharField(
        max_length=64,
        default="opentelemetry_otlp",
        db_index=True,
    )
    trace_id = models.CharField(max_length=64, db_index=True)
    span_id = models.CharField(max_length=32, db_index=True)
    parent_span_id = models.CharField(max_length=32, blank=True, default="", db_index=True)
    name = models.CharField(max_length=255, db_index=True)
    kind = models.CharField(
        max_length=16,
        choices=SpanKind.choices,
        default=SpanKind.UNSPECIFIED,
        db_index=True,
    )
    status_code = models.CharField(
        max_length=16,
        choices=StatusCode.choices,
        default=StatusCode.UNSET,
        db_index=True,
    )
    status_message = models.CharField(max_length=512, blank=True, default="")
    started_at = models.DateTimeField(db_index=True)
    ended_at = models.DateTimeField(db_index=True)
    duration_ms = models.FloatField()
    instrumentation_scope = models.JSONField(default=dict, blank=True)
    resource_attributes = models.JSONField(default=dict, blank=True)
    attributes = models.JSONField(default=dict, blank=True)
    fingerprint = models.CharField(max_length=64, db_index=True)

    class Meta:
        db_table = "telemetry_trace_span"
        ordering = ["-started_at", "-created_at"]
        verbose_name = "Trace Span"
        verbose_name_plural = "Trace Spans"
        constraints = [
            models.UniqueConstraint(
                fields=["organization", "service", "environment", "fingerprint"],
                name="uniq_telemetry_trace_span_fp",
            ),
            models.CheckConstraint(
                condition=Q(
                    kind__in=[
                        "unspecified",
                        "internal",
                        "server",
                        "client",
                        "producer",
                        "consumer",
                    ]
                ),
                name="chk_trace_span_valid_kind",
            ),
            models.CheckConstraint(
                condition=Q(status_code__in=["unset", "ok", "error"]),
                name="chk_trace_span_valid_status",
            ),
            models.CheckConstraint(
                condition=Q(monitoring_module=CanonicalModule.SOFTWARE),
                name="chk_trace_span_software_only",
            ),
            models.CheckConstraint(
                condition=Q(duration_ms__gte=0.0),
                name="chk_trace_span_non_neg_dur",
            ),
        ]
        indexes = [
            models.Index(
                fields=["organization", "trace_id", "started_at"],
                name="idx_trace_span_org_trace_ts",
            ),
            models.Index(
                fields=["organization", "service", "environment", "-started_at"],
                name="idx_trace_span_scope_ts",
            ),
        ]

    def clean(self) -> None:
        super().clean()
        self.trace_id = _validate_otel_hex_id(
            self.trace_id,
            field_name="trace_id",
            pattern=_OTEL_TRACE_ID_RE,
            allow_blank=False,
        )
        self.span_id = _validate_otel_hex_id(
            self.span_id,
            field_name="span_id",
            pattern=_OTEL_SPAN_ID_RE,
            allow_blank=False,
        )
        self.parent_span_id = _validate_otel_hex_id(
            self.parent_span_id,
            field_name="parent_span_id",
            pattern=_OTEL_SPAN_ID_RE,
            allow_blank=True,
        )
        self.name = (self.name or "").strip()
        if not self.name:
            raise ValidationError({"name": "Span name cannot be blank."})
        if self.monitoring_module != CanonicalModule.SOFTWARE:
            raise ValidationError(
                {"monitoring_module": "Only 'software' trace telemetry is supported."}
            )
        if self.kind not in self.SpanKind.values:
            raise ValidationError({"kind": f"Unsupported span kind '{self.kind}'."})
        if self.status_code not in self.StatusCode.values:
            raise ValidationError(
                {"status_code": f"Unsupported span status '{self.status_code}'."}
            )
        if (
            isinstance(self.duration_ms, bool)
            or self.duration_ms is None
            or not math.isfinite(float(self.duration_ms))
            or float(self.duration_ms) < 0.0
        ):
            raise ValidationError({"duration_ms": "Span duration_ms must be finite and >= 0."})
        self.duration_ms = float(self.duration_ms)
        if isinstance(self.started_at, datetime) and isinstance(self.ended_at, datetime):
            if self.ended_at < self.started_at:
                raise ValidationError({"ended_at": "Span ended_at cannot precede started_at."})
        self.fingerprint = _validate_sha256_hex(
            self.fingerprint,
            field_name="fingerprint",
            error_message="Span fingerprint must be a 64-character SHA-256 hex digest.",
        )
        for json_field in ("instrumentation_scope", "resource_attributes", "attributes"):
            val = getattr(self, json_field)
            if val is None:
                setattr(self, json_field, {})
            elif not isinstance(val, dict):
                raise ValidationError({json_field: f"Span {json_field} must be a JSON object."})
        if self.service_id is not None and self.organization_id is not None:
            if self.service.organization_id != self.organization_id:
                raise ValidationError(
                    {"service": "Trace span service must belong to the same organization."}
                )
        if self.environment_id is not None and self.service_id is not None:
            if self.environment.service_id != self.service_id:
                raise ValidationError(
                    {"environment": "Trace span environment must belong to the target service."}
                )
        if self.raw_record_id is not None:
            if (
                self.organization_id is not None
                and self.raw_record.organization_id != self.organization_id
            ):
                raise ValidationError(
                    {"raw_record": "Trace span raw_record must belong to the same organization."}
                )
            if self.service_id is not None and self.raw_record.service_id != self.service_id:
                raise ValidationError(
                    {"raw_record": "Trace span raw_record must match target service."}
                )
            if (
                self.environment_id is not None
                and self.raw_record.environment_id != self.environment_id
            ):
                raise ValidationError(
                    {"raw_record": "Trace span raw_record must match target environment."}
                )
        if self.integration_id is not None:
            if (
                self.organization_id is not None
                and self.integration.organization_id != self.organization_id
            ):
                raise ValidationError(
                    {"integration": "Trace span integration must belong to same organization."}
                )
            if self.service_id is not None and self.integration.service_id != self.service_id:
                raise ValidationError(
                    {"integration": "Trace span integration must match target service."}
                )
            if (
                self.environment_id is not None
                and self.integration.environment_id != self.environment_id
            ):
                raise ValidationError(
                    {"integration": "Trace span integration must match target environment."}
                )

    def save(self, *args: Any, **kwargs: Any) -> None:
        self.clean()
        super().save(*args, **kwargs)

    def delete(self, *args: Any, **kwargs: Any) -> tuple[int, dict[str, int]]:
        raise ValidationError("Trace spans cannot be hard-deleted.")

    def __str__(self) -> str:
        return (
            f"{self.organization.slug}:{self.service.slug}/{self.environment.slug} "
            f"{self.trace_id[:8]}:{self.span_id[:8]} ({self.name})"
        )
