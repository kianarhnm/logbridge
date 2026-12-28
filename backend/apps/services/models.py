"""Service Registry models: Service, Environment, and ServiceDependency.

Design invariants:
- Every Service belongs to exactly one Organization.
- owner_team is organizational metadata only and NEVER grants RBAC or resource permissions.
- Every Environment belongs to exactly one Service and derives its Organization via service.organization.
- ServiceDependency models a directed dependency edge (source_service depends on target_service)
  constrained to a single Organization, with no self-dependencies, duplicates, or cycles.
- Services and Environments use archival lifecycle states rather than hard deletion.
"""

from __future__ import annotations

import uuid
from collections import deque
from typing import Any

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import F, Q

from apps.core.models import UUIDTimestampedModel
from apps.organizations.models import Organization, normalize_organization_slug


class Service(UUIDTimestampedModel):
    """Technical service or operational component registered within an Organization."""

    class ServiceType(models.TextChoices):
        APPLICATION = "application", "Application"
        API = "api", "API"
        DATABASE = "database", "Database"
        INFRASTRUCTURE = "infrastructure", "Infrastructure"
        NETWORK = "network", "Network"
        SECURITY = "security", "Security"
        STORAGE = "storage", "Storage"
        PLATFORM_COMPONENT = "platform_component", "Platform Component"
        OTHER = "other", "Other"

    class Criticality(models.TextChoices):
        TIER_1_CRITICAL = "tier_1_critical", "Tier 1 — Critical"
        TIER_2_CORE = "tier_2_core", "Tier 2 — Core"
        TIER_3_SUPPORTING = "tier_3_supporting", "Tier 3 — Supporting"

    class LifecycleStatus(models.TextChoices):
        ACTIVE = "active", "Active"
        DEGRADED = "degraded", "Degraded"
        MAINTENANCE = "maintenance", "Maintenance"
        ARCHIVED = "archived", "Archived"

    organization = models.ForeignKey(
        "organizations.Organization",
        on_delete=models.PROTECT,
        related_name="services",
    )
    name = models.CharField(max_length=160)
    slug = models.SlugField(max_length=120)
    description = models.TextField(blank=True, default="")
    service_type = models.CharField(
        max_length=32,
        choices=ServiceType.choices,
        default=ServiceType.APPLICATION,
        db_index=True,
    )
    criticality = models.CharField(
        max_length=32,
        choices=Criticality.choices,
        default=Criticality.TIER_2_CORE,
        db_index=True,
    )
    lifecycle_status = models.CharField(
        max_length=24,
        choices=LifecycleStatus.choices,
        default=LifecycleStatus.ACTIVE,
        db_index=True,
    )
    owner_team = models.ForeignKey(
        "organizations.Team",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="owned_services",
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="created_services",
    )

    class Meta:
        db_table = "services_service"
        ordering = ["name", "-created_at"]
        verbose_name = "Service"
        verbose_name_plural = "Services"
        constraints = [
            models.UniqueConstraint(
                fields=["organization", "slug"],
                name="uniq_service_org_slug",
            ),
            models.UniqueConstraint(
                fields=["organization", "name"],
                name="uniq_service_org_name",
            ),
        ]

    @property
    def is_archived(self) -> bool:
        """Return True when the service is archived and immutable to new mutations."""
        return self.lifecycle_status == self.LifecycleStatus.ARCHIVED

    def clean(self) -> None:
        super().clean()
        self.name = (self.name or "").strip()
        if not self.name:
            raise ValidationError({"name": "Service name cannot be blank."})

        self.slug = normalize_organization_slug(self.slug or self.name)
        if not self.slug:
            raise ValidationError({"slug": "Service slug cannot be blank."})

        if (
            self.owner_team_id is not None
            and self.organization_id is not None
            and self.owner_team.organization_id != self.organization_id
        ):
            raise ValidationError(
                {"owner_team": "Owner team must belong to the same organization."}
            )

    def save(self, *args: Any, **kwargs: Any) -> None:
        self.clean()
        super().save(*args, **kwargs)

    def delete(self, *args: Any, **kwargs: Any) -> tuple[int, dict[str, int]]:
        raise ValidationError(
            "Services cannot be hard-deleted; archive the service instead."
        )

    def __str__(self) -> str:
        return f"{self.organization.slug}:{self.slug}"


class Environment(UUIDTimestampedModel):
    """Deployment environment scoped strictly to one Service."""

    class EnvironmentType(models.TextChoices):
        DEVELOPMENT = "development", "Development"
        STAGING = "staging", "Staging"
        PRODUCTION = "production", "Production"
        CUSTOM = "custom", "Custom"

    class LifecycleStatus(models.TextChoices):
        ACTIVE = "active", "Active"
        FROZEN = "frozen", "Frozen"
        ARCHIVED = "archived", "Archived"

    DEFAULT_RESTRICTIONS: dict[str, bool] = {
        EnvironmentType.DEVELOPMENT: False,
        EnvironmentType.STAGING: False,
        EnvironmentType.PRODUCTION: True,
        EnvironmentType.CUSTOM: False,
    }

    service = models.ForeignKey(
        Service,
        on_delete=models.PROTECT,
        related_name="environments",
    )
    name = models.CharField(max_length=120)
    slug = models.SlugField(max_length=120)
    environment_type = models.CharField(
        max_length=24,
        choices=EnvironmentType.choices,
        default=EnvironmentType.DEVELOPMENT,
        db_index=True,
    )
    description = models.TextField(blank=True, default="")
    is_restricted = models.BooleanField(default=False)
    lifecycle_status = models.CharField(
        max_length=24,
        choices=LifecycleStatus.choices,
        default=LifecycleStatus.ACTIVE,
        db_index=True,
    )

    class Meta:
        db_table = "services_environment"
        ordering = ["name", "-created_at"]
        verbose_name = "Environment"
        verbose_name_plural = "Environments"
        constraints = [
            models.UniqueConstraint(
                fields=["service", "slug"],
                name="uniq_environment_service_slug",
            ),
            models.UniqueConstraint(
                fields=["service", "name"],
                name="uniq_environment_service_name",
            ),
        ]

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        explicit_restricted = "is_restricted" in kwargs
        super().__init__(*args, **kwargs)
        if not explicit_restricted and self._state.adding:
            self.is_restricted = self.DEFAULT_RESTRICTIONS.get(
                self.environment_type,
                False,
            )

    @property
    def organization(self) -> Organization:
        """Derive owning Organization through the parent Service."""
        return self.service.organization

    @property
    def organization_id(self) -> uuid.UUID:
        """Derive owning Organization ID through the parent Service."""
        return self.service.organization_id

    @property
    def is_archived(self) -> bool:
        """Return True when the environment is archived."""
        return self.lifecycle_status == self.LifecycleStatus.ARCHIVED

    def clean(self) -> None:
        super().clean()
        self.name = (self.name or "").strip()
        if not self.name:
            raise ValidationError({"name": "Environment name cannot be blank."})

        self.slug = normalize_organization_slug(self.slug or self.name)
        if not self.slug:
            raise ValidationError({"slug": "Environment slug cannot be blank."})

        if self._state.adding and self.service_id is not None and self.service.is_archived:
            raise ValidationError(
                {"service": "Cannot create an environment under an archived service."}
            )

    def save(self, *args: Any, **kwargs: Any) -> None:
        self.clean()
        super().save(*args, **kwargs)

    def delete(self, *args: Any, **kwargs: Any) -> tuple[int, dict[str, int]]:
        raise ValidationError(
            "Environments cannot be hard-deleted; archive the environment instead."
        )

    def __str__(self) -> str:
        return f"{self.service.slug}:{self.slug} [{self.environment_type}]"


def _validate_dependency_json_object(
    value: Any,
    *,
    field_name: str,
    max_keys: int = 32,
) -> dict[str, Any]:
    """Validate bounded non-secret JSON metadata/evidence dicts on ServiceDependency."""
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise ValidationError({field_name: f"{field_name} must be a JSON object."})
    if len(value) > max_keys:
        raise ValidationError(
            {field_name: f"{field_name} cannot contain more than {max_keys} top-level keys."}
        )
    forbidden_markers = (
        "password",
        "secret",
        "token",
        "credential",
        "authorization",
        "cookie",
        "private_key",
        "api_key",
    )
    cleaned: dict[str, Any] = {}
    for raw_key, item_val in value.items():
        key = str(raw_key).strip()
        if not key:
            raise ValidationError({field_name: "JSON object keys cannot be blank."})
        lowered = key.lower()
        if any(marker in lowered for marker in forbidden_markers):
            raise ValidationError(
                {field_name: f"Sensitive key '{key}' is not allowed in dependency metadata."}
            )
        if isinstance(item_val, dict):
            cleaned[key] = _validate_dependency_json_object(
                item_val, field_name=f"{field_name}.{key}", max_keys=max_keys
            )
        else:
            cleaned[key] = item_val
    return cleaned


def dependency_path_exists(
    *,
    organization_id: uuid.UUID,
    start_service_id: uuid.UUID,
    target_service_id: uuid.UUID,
) -> bool:
    """Return True if target_service_id is reachable via non-archived dependencies."""
    if start_service_id == target_service_id:
        return True

    adjacency: dict[uuid.UUID, list[uuid.UUID]] = {}
    for src_id, dst_id in ServiceDependency.objects.filter(
        source_service__organization_id=organization_id,
        status__in=[ServiceDependency.Status.ACTIVE, ServiceDependency.Status.INACTIVE],
    ).values_list("source_service_id", "target_service_id"):
        adjacency.setdefault(src_id, []).append(dst_id)

    visited: set[uuid.UUID] = {start_service_id}
    queue: deque[uuid.UUID] = deque([start_service_id])
    while queue:
        current = queue.popleft()
        for neighbor in adjacency.get(current, ()):
            if neighbor == target_service_id:
                return True
            if neighbor not in visited:
                visited.add(neighbor)
                queue.append(neighbor)
    return False


class ServiceDependency(UUIDTimestampedModel):
    """Directed dependency edge: source_service depends on target_service."""

    class DependencyType(models.TextChoices):
        HARD = "hard", "Hard"
        SOFT = "soft", "Soft"
        ASYNC = "async", "Async"

    class Protocol(models.TextChoices):
        UNSPECIFIED = "unspecified", "Unspecified"
        HTTP = "http", "HTTP"
        HTTPS = "https", "HTTPS"
        GRPC = "grpc", "gRPC"
        SQL = "sql", "SQL / Database"
        REDIS = "redis", "Redis / Cache"
        KAFKA = "kafka", "Kafka"
        AMQP = "amqp", "AMQP / Queue"
        DNS = "dns", "DNS"
        WEBHOOK = "webhook", "Webhook"
        OTHER = "other", "Other"

    class Status(models.TextChoices):
        ACTIVE = "active", "Active"
        INACTIVE = "inactive", "Inactive"
        ARCHIVED = "archived", "Archived"

    class SourceMode(models.TextChoices):
        MANUAL = "manual", "Manual"
        OBSERVED = "observed", "Observed Telemetry"

    source_service = models.ForeignKey(
        Service,
        on_delete=models.PROTECT,
        related_name="outgoing_dependencies",
    )
    target_service = models.ForeignKey(
        Service,
        on_delete=models.PROTECT,
        related_name="incoming_dependencies",
    )
    dependency_type = models.CharField(
        max_length=24,
        choices=DependencyType.choices,
        default=DependencyType.HARD,
        db_index=True,
    )
    protocol = models.CharField(
        max_length=24,
        choices=Protocol.choices,
        default=Protocol.UNSPECIFIED,
        db_index=True,
    )
    status = models.CharField(
        max_length=16,
        choices=Status.choices,
        default=Status.ACTIVE,
        db_index=True,
    )
    source_mode = models.CharField(
        max_length=16,
        choices=SourceMode.choices,
        default=SourceMode.MANUAL,
        db_index=True,
    )
    description = models.TextField(blank=True, default="")
    metadata = models.JSONField(default=dict, blank=True)
    evidence_summary = models.JSONField(default=dict, blank=True)
    observed_confidence = models.FloatField(null=True, blank=True)
    last_observed_at = models.DateTimeField(null=True, blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="created_service_dependencies",
    )
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="updated_service_dependencies",
    )
    archived_at = models.DateTimeField(null=True, blank=True)
    archived_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="archived_service_dependencies",
    )

    class Meta:
        db_table = "services_service_dependency"
        ordering = ["created_at"]
        verbose_name = "Service Dependency"
        verbose_name_plural = "Service Dependencies"
        constraints = [
            models.CheckConstraint(
                condition=~Q(source_service=F("target_service")),
                name="chk_service_dependency_no_self",
            ),
            models.UniqueConstraint(
                fields=["source_service", "target_service"],
                condition=Q(status__in=["active", "inactive"]),
                name="uniq_active_service_dep_pair",
            ),
            models.CheckConstraint(
                condition=Q(dependency_type__in=["hard", "soft", "async"]),
                name="chk_service_dep_valid_type",
            ),
            models.CheckConstraint(
                condition=Q(
                    protocol__in=[
                        "unspecified",
                        "http",
                        "https",
                        "grpc",
                        "sql",
                        "redis",
                        "kafka",
                        "amqp",
                        "dns",
                        "webhook",
                        "other",
                    ]
                ),
                name="chk_service_dep_valid_protocol",
            ),
            models.CheckConstraint(
                condition=Q(status__in=["active", "inactive", "archived"]),
                name="chk_service_dep_valid_status",
            ),
            models.CheckConstraint(
                condition=Q(source_mode__in=["manual", "observed"]),
                name="chk_service_dep_valid_source",
            ),
        ]
        indexes = [
            models.Index(
                fields=["source_service", "status"],
                name="idx_svc_dep_src_status",
            ),
            models.Index(
                fields=["target_service", "status"],
                name="idx_svc_dep_tgt_status",
            ),
        ]

    @property
    def organization_id(self) -> uuid.UUID:
        """Derive owning Organization ID from source_service."""
        return self.source_service.organization_id

    @property
    def is_archived(self) -> bool:
        return self.status == self.Status.ARCHIVED

    def clean(self) -> None:
        super().clean()
        if self.dependency_type not in self.DependencyType.values:
            raise ValidationError(
                {"dependency_type": f"Unsupported dependency_type '{self.dependency_type}'."}
            )
        if self.protocol not in self.Protocol.values:
            raise ValidationError({"protocol": f"Unsupported protocol '{self.protocol}'."})
        if self.status not in self.Status.values:
            raise ValidationError({"status": f"Unsupported status '{self.status}'."})
        if self.source_mode not in self.SourceMode.values:
            raise ValidationError({"source_mode": f"Unsupported source_mode '{self.source_mode}'."})

        self.metadata = _validate_dependency_json_object(self.metadata, field_name="metadata")
        self.evidence_summary = _validate_dependency_json_object(
            self.evidence_summary, field_name="evidence_summary"
        )
        if self.source_mode == self.SourceMode.MANUAL:
            if self.evidence_summary or self.observed_confidence is not None:
                raise ValidationError(
                    {
                        "source_mode": (
                            "Manual dependencies must not carry observed telemetry confidence or evidence."
                        )
                    }
                )
        else:
            if self.observed_confidence is not None and not (0.0 <= self.observed_confidence <= 1.0):
                raise ValidationError(
                    {"observed_confidence": "Observed confidence must be between 0.0 and 1.0."}
                )

        if self.status == self.Status.ARCHIVED:
            if self.archived_at is None:
                from django.utils import timezone

                self.archived_at = timezone.now()
        elif self.archived_at is not None:
            raise ValidationError(
                {"archived_at": "Non-archived dependencies cannot have archived_at set."}
            )

        if not self.source_service_id or not self.target_service_id:
            return
        if self.source_service_id == self.target_service_id:
            raise ValidationError({"target_service": "A service cannot depend on itself."})
        if self.source_service.organization_id != self.target_service.organization_id:
            raise ValidationError(
                {"target_service": "Both services must belong to the same organization."}
            )
        if self._state.adding and (
            self.source_service.is_archived or self.target_service.is_archived
        ):
            raise ValidationError(
                "Cannot create a dependency involving an archived service."
            )
        if (
            self._state.adding
            and self.status != self.Status.ARCHIVED
            and dependency_path_exists(
                organization_id=self.source_service.organization_id,
                start_service_id=self.target_service_id,
                target_service_id=self.source_service_id,
            )
        ):
            raise ValidationError(
                {"target_service": "This dependency would create a circular dependency cycle."}
            )

    def save(self, *args: Any, **kwargs: Any) -> None:
        self.clean()
        super().save(*args, **kwargs)

    def __str__(self) -> str:
        return (
            f"{self.source_service.slug} -> {self.target_service.slug} "
            f"({self.dependency_type}/{self.protocol}, {self.status})"
        )


class ServiceDependencyHistoryQuerySet(models.QuerySet["ServiceDependencyHistory"]):
    """Prevent hard-deletion of append-only dependency history."""

    def delete(self) -> tuple[int, dict[str, int]]:
        raise ValidationError("Service dependency history records cannot be hard-deleted.")


class ServiceDependencyHistory(UUIDTimestampedModel):
    """Append-only history log of dependency creation, edits, status changes, and archival."""

    class Action(models.TextChoices):
        CREATED = "created", "Created"
        UPDATED = "updated", "Updated"
        ACTIVATED = "activated", "Activated"
        DEACTIVATED = "deactivated", "Deactivated"
        ARCHIVED = "archived", "Archived"
        OBSERVED_REFRESHED = "observed_refreshed", "Observed Refreshed"
        DELETED = "deleted", "Deleted"

    organization = models.ForeignKey(
        "organizations.Organization",
        on_delete=models.PROTECT,
        related_name="service_dependency_history",
    )
    dependency = models.ForeignKey(
        ServiceDependency,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="history_entries",
    )
    dependency_uuid = models.UUIDField(db_index=True)
    source_service = models.ForeignKey(
        Service,
        on_delete=models.PROTECT,
        related_name="outgoing_dependency_history",
    )
    target_service = models.ForeignKey(
        Service,
        on_delete=models.PROTECT,
        related_name="incoming_dependency_history",
    )
    action = models.CharField(
        max_length=24,
        choices=Action.choices,
        db_index=True,
    )
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="service_dependency_history_events",
    )
    summary = models.TextField(blank=True, default="")
    previous_state = models.JSONField(default=dict, blank=True)
    new_state = models.JSONField(default=dict, blank=True)

    objects = ServiceDependencyHistoryQuerySet.as_manager()

    class Meta:
        db_table = "services_dependency_history"
        ordering = ["-created_at"]
        verbose_name = "Service Dependency History"
        verbose_name_plural = "Service Dependency History"
        constraints = [
            models.CheckConstraint(
                condition=Q(
                    action__in=[
                        "created",
                        "updated",
                        "activated",
                        "deactivated",
                        "archived",
                        "observed_refreshed",
                        "deleted",
                    ]
                ),
                name="chk_svc_dep_hist_valid_action",
            ),
        ]
        indexes = [
            models.Index(
                fields=["dependency_uuid", "-created_at"],
                name="idx_svc_dep_hist_dep_ts",
            ),
            models.Index(
                fields=["organization", "-created_at"],
                name="idx_svc_dep_hist_org_ts",
            ),
        ]

    def clean(self) -> None:
        super().clean()
        if not self._state.adding:
            raise ValidationError("Service dependency history records are append-only.")
        if self.action not in self.Action.values:
            raise ValidationError({"action": f"Unsupported action '{self.action}'."})

    def save(self, *args: Any, **kwargs: Any) -> None:
        self.clean()
        super().save(*args, **kwargs)

    def delete(self, *args: Any, **kwargs: Any) -> tuple[int, dict[str, int]]:
        raise ValidationError("Service dependency history records cannot be hard-deleted.")

    def __str__(self) -> str:
        return f"{self.source_service.slug}->{self.target_service.slug} [{self.action}]"


class Asset(UUIDTimestampedModel):
    """Lightweight tenant-scoped ConfigurationItem complementing Service and Environment.

    Hardware assets remain mapped to CanonicalModule.INFRASTRUCTURE (never a 7th module).
    Security appliances/sensors remain mapped to CanonicalModule.SECURITY.
    """

    class AssetType(models.TextChoices):
        HARDWARE_SERVER = "hardware_server", "Hardware Server"
        VIRTUAL_MACHINE = "virtual_machine", "Virtual Machine"
        CONTAINER_HOST = "container_host", "Container Host"
        OS_INSTANCE = "os_instance", "Operating System Instance"
        NETWORK_DEVICE = "network_device", "Network Device"
        SECURITY_SYSTEM = "security_system", "Security System / Sensor"
        DATABASE_INSTANCE = "database_instance", "Database Instance"
        APPLICATION_COMPONENT = "application_component", "Application Component"
        STORAGE_VOLUME = "storage_volume", "Storage Volume"
        BACKUP_TARGET = "backup_target", "Backup Target"
        CLOUD_RESOURCE = "cloud_resource", "Cloud Resource"
        OTHER = "other", "Other"

    class DataClassification(models.TextChoices):
        PUBLIC = "public", "Public"
        INTERNAL = "internal", "Internal"
        CONFIDENTIAL = "confidential", "Confidential"
        RESTRICTED = "restricted", "Restricted"

    class LifecycleStatus(models.TextChoices):
        PLANNED = "planned", "Planned"
        ACTIVE = "active", "Active"
        MAINTENANCE = "maintenance", "Maintenance"
        DEPRECATED = "deprecated", "Deprecated"
        DECOMMISSIONED = "decommissioned", "Decommissioned"
        DISPOSED = "disposed", "Disposed"

    organization = models.ForeignKey(
        "organizations.Organization",
        on_delete=models.PROTECT,
        related_name="assets",
    )
    service = models.ForeignKey(
        Service,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="assets",
    )
    environment = models.ForeignKey(
        Environment,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="assets",
    )
    canonical_module = models.CharField(
        max_length=32,
        db_index=True,
        help_text="One of the 6 canonical modules (hardware belongs inside 'infrastructure').",
    )
    name = models.CharField(max_length=160)
    asset_type = models.CharField(
        max_length=32,
        choices=AssetType.choices,
        db_index=True,
    )
    hostname = models.CharField(max_length=255, blank=True, default="")
    primary_ip = models.GenericIPAddressField(null=True, blank=True)
    mac_address = models.CharField(max_length=32, blank=True, default="")
    asset_tag = models.CharField(max_length=64, blank=True, default="")
    serial_number = models.CharField(max_length=128, blank=True, default="")
    location_rack = models.CharField(max_length=128, blank=True, default="")
    operating_system = models.CharField(max_length=128, blank=True, default="")
    os_version = models.CharField(max_length=64, blank=True, default="")
    db_engine = models.CharField(max_length=64, blank=True, default="")
    db_version = models.CharField(max_length=64, blank=True, default="")
    vendor = models.CharField(max_length=128, blank=True, default="")
    criticality = models.CharField(
        max_length=32,
        choices=Service.Criticality.choices,
        default=Service.Criticality.TIER_2_CORE,
        db_index=True,
    )
    data_classification = models.CharField(
        max_length=24,
        choices=DataClassification.choices,
        default=DataClassification.INTERNAL,
        db_index=True,
    )
    contains_personal_data = models.BooleanField(default=False, db_index=True)
    business_owner = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="business_owned_assets",
    )
    technical_owner = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="technical_owned_assets",
    )
    lifecycle_status = models.CharField(
        max_length=24,
        choices=LifecycleStatus.choices,
        default=LifecycleStatus.ACTIVE,
        db_index=True,
    )
    warranty_expires_at = models.DateField(null=True, blank=True)
    eol_date = models.DateField(null=True, blank=True)
    attributes = models.JSONField(default=dict, blank=True)

    class Meta:
        db_table = "services_asset"
        ordering = ["name"]
        constraints = [
            models.CheckConstraint(
                condition=Q(
                    canonical_module__in=[
                        "software",
                        "infrastructure",
                        "database",
                        "network",
                        "security",
                        "storage_backup",
                    ]
                ),
                name="chk_asset_canonical_module",
            ),
            models.CheckConstraint(
                condition=Q(
                    data_classification__in=["public", "internal", "confidential", "restricted"]
                ),
                name="chk_asset_data_classification",
            ),
        ]
        indexes = [
            models.Index(fields=["organization", "asset_type", "lifecycle_status"], name="idx_asset_org_type_st"),
            models.Index(fields=["organization", "data_classification"], name="idx_asset_org_class"),
            models.Index(fields=["organization", "canonical_module"], name="idx_asset_org_mod"),
        ]

    def clean(self) -> None:
        super().clean()
        self.name = (self.name or "").strip()
        if not self.name:
            raise ValidationError({"name": "Asset name cannot be blank."})
        if self.canonical_module == "hardware":
            raise ValidationError(
                {"canonical_module": "Hardware is not a separate module; use 'infrastructure'."}
            )
        valid_modules = {
            "software",
            "infrastructure",
            "database",
            "network",
            "security",
            "storage_backup",
        }
        if self.canonical_module not in valid_modules:
            raise ValidationError(
                {"canonical_module": f"Unsupported canonical module '{self.canonical_module}'."}
            )
        if self.asset_type not in self.AssetType.values:
            raise ValidationError({"asset_type": f"Unsupported asset_type '{self.asset_type}'."})
        if self.criticality not in Service.Criticality.values:
            raise ValidationError({"criticality": f"Unsupported criticality '{self.criticality}'."})
        if self.data_classification not in self.DataClassification.values:
            raise ValidationError(
                {"data_classification": f"Unsupported data_classification '{self.data_classification}'."}
            )
        if self.lifecycle_status not in self.LifecycleStatus.values:
            raise ValidationError(
                {"lifecycle_status": f"Unsupported lifecycle_status '{self.lifecycle_status}'."}
            )
        if self.service_id is not None and self.organization_id is not None:
            if self.service.organization_id != self.organization_id:
                raise ValidationError({"service": "Asset service must belong to the same organization."})
        if self.environment_id is not None:
            if self.service_id is None:
                raise ValidationError({"environment": "Environment requires a linked service."})
            if self.environment.service_id != self.service_id:
                raise ValidationError({"environment": "Environment must belong to the selected service."})
        if not isinstance(self.attributes, dict):
            raise ValidationError({"attributes": "Asset attributes must be a JSON object."})

    def save(self, *args: Any, **kwargs: Any) -> None:
        self.clean()
        super().save(*args, **kwargs)

    def delete(self, *args: Any, **kwargs: Any) -> tuple[int, dict[str, int]]:
        raise ValidationError("Assets cannot be hard-deleted; transition to 'decommissioned' or 'disposed'.")

    def __str__(self) -> str:
        return f"{self.name} ({self.asset_type})"


class AssetRelationship(UUIDTimestampedModel):
    """Directed org-scoped relationship between two Assets."""

    class RelationType(models.TextChoices):
        DEPENDS_ON = "depends_on", "Depends On"
        RUNS_ON = "runs_on", "Runs On"
        PROTECTED_BY = "protected_by", "Protected By"
        BACKED_UP_TO = "backed_up_to", "Backed Up To"
        CONNECTED_TO = "connected_to", "Connected To"
        REPLICATES_TO = "replicates_to", "Replicates To"

    organization = models.ForeignKey(
        "organizations.Organization",
        on_delete=models.PROTECT,
        related_name="asset_relationships",
    )
    source_asset = models.ForeignKey(
        Asset,
        on_delete=models.PROTECT,
        related_name="outgoing_relationships",
    )
    target_asset = models.ForeignKey(
        Asset,
        on_delete=models.PROTECT,
        related_name="incoming_relationships",
    )
    relation_type = models.CharField(max_length=24, choices=RelationType.choices, db_index=True)
    notes = models.CharField(max_length=300, blank=True, default="")

    class Meta:
        db_table = "services_asset_relationship"
        constraints = [
            models.CheckConstraint(
                condition=~Q(source_asset=models.F("target_asset")),
                name="chk_asset_rel_no_self_loop",
            ),
            models.UniqueConstraint(
                fields=["organization", "source_asset", "target_asset", "relation_type"],
                name="uq_asset_rel_unique_edge",
            ),
        ]

    def clean(self) -> None:
        super().clean()
        if self.relation_type not in self.RelationType.values:
            raise ValidationError({"relation_type": f"Unsupported relation_type '{self.relation_type}'."})
        if self.source_asset_id is not None and self.target_asset_id is not None:
            if self.source_asset_id == self.target_asset_id:
                raise ValidationError("Asset cannot relate to itself.")
            if self.organization_id is not None and (
                self.source_asset.organization_id != self.organization_id
                or self.target_asset.organization_id != self.organization_id
            ):
                raise ValidationError("Both assets must belong to the same organization.")

    def save(self, *args: Any, **kwargs: Any) -> None:
        self.clean()
        super().save(*args, **kwargs)

