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


def dependency_path_exists(
    *,
    organization_id: uuid.UUID,
    start_service_id: uuid.UUID,
    target_service_id: uuid.UUID,
) -> bool:
    """Return True if target_service_id is reachable from start_service_id via existing dependencies."""
    if start_service_id == target_service_id:
        return True

    adjacency: dict[uuid.UUID, list[uuid.UUID]] = {}
    for src_id, dst_id in ServiceDependency.objects.filter(
        source_service__organization_id=organization_id,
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
    description = models.TextField(blank=True, default="")
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="created_service_dependencies",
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
                name="uniq_service_dependency_pair",
            ),
        ]

    @property
    def organization_id(self) -> uuid.UUID:
        """Derive owning Organization ID from source_service."""
        return self.source_service.organization_id

    def clean(self) -> None:
        super().clean()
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
        if self._state.adding and dependency_path_exists(
            organization_id=self.source_service.organization_id,
            start_service_id=self.target_service_id,
            target_service_id=self.source_service_id,
        ):
            raise ValidationError(
                {"target_service": "This dependency would create a circular dependency cycle."}
            )

    def save(self, *args: Any, **kwargs: Any) -> None:
        self.clean()
        super().save(*args, **kwargs)

    def __str__(self) -> str:
        return f"{self.source_service.slug} -> {self.target_service.slug} ({self.dependency_type})"
