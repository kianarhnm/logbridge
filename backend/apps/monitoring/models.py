"""Phase 5.3 monitoring module activation and service mapping models.

Design invariants:
- Exactly six canonical monitoring modules exist (CanonicalModule):
  software, infrastructure (includes hardware), database, network, security,
  and storage_backup.
- OrganizationModule represents whether a canonical module is active for an
  Organization. Registering an Organization or a Service never auto-activates
  any OrganizationModule.
- ServiceMonitoringModule explicitly maps an active OrganizationModule onto an
  individual Service without granting Service/Environment RBAC access.
- Deactivating an OrganizationModule or ServiceMonitoringModule preserves
  historical records; hard deletion is blocked at the model layer.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Any

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q
from django.utils import timezone

from apps.core.models import UUIDTimestampedModel
from apps.organizations.models import Organization
from apps.rbac.catalog import CanonicalModule


@dataclass(frozen=True, slots=True)
class CanonicalModuleSpec:
    """Authoritative metadata for each of the six canonical monitoring modules."""

    code: str
    display_name: str
    description: str


CANONICAL_MONITORING_MODULES: tuple[CanonicalModuleSpec, ...] = (
    CanonicalModuleSpec(
        code=CanonicalModule.SOFTWARE,
        display_name="Software",
        description="Application runtimes, APIs, services, dependencies, and software telemetry.",
    ),
    CanonicalModuleSpec(
        code=CanonicalModule.INFRASTRUCTURE,
        display_name="Infrastructure",
        description=(
            "Compute, hosts, containers, clusters, and underlying hardware resources "
            "(hardware monitoring belongs under Infrastructure)."
        ),
    ),
    CanonicalModuleSpec(
        code=CanonicalModule.DATABASE,
        display_name="Database",
        description="Relational and distributed database engines, query performance, and replication.",
    ),
    CanonicalModuleSpec(
        code=CanonicalModule.NETWORK,
        display_name="Network",
        description="Ingress, load balancers, DNS, routing, latency, and network connectivity.",
    ),
    CanonicalModuleSpec(
        code=CanonicalModule.SECURITY,
        display_name="Security",
        description="Authentication telemetry, vulnerability posture, access anomalies, and security events.",
    ),
    CanonicalModuleSpec(
        code=CanonicalModule.STORAGE_BACKUP,
        display_name="Storage & Backup",
        description="Block/object storage capacity, I/O health, snapshots, and backup verification.",
    ),
)

CANONICAL_MONITORING_MODULES_BY_CODE: dict[str, CanonicalModuleSpec] = {
    spec.code: spec for spec in CANONICAL_MONITORING_MODULES
}


def normalize_canonical_module_code(raw_code: str | None) -> str:
    """Normalize and validate raw_code against the 6 canonical monitoring modules."""
    normalized = (raw_code or "").strip().lower()
    if normalized == "hardware":
        raise ValidationError(
            {
                "module_code": (
                    "Separate 'hardware' module is not supported; hardware monitoring "
                    "belongs under 'infrastructure'."
                )
            }
        )
    if not normalized or normalized not in CanonicalModule.values:
        valid = ", ".join(CanonicalModule.values)
        raise ValidationError(
            {
                "module_code": (
                    f"Unsupported monitoring module '{raw_code}'. "
                    f"Valid canonical modules are: {valid}."
                )
            }
        )
    return normalized


class OrganizationModule(UUIDTimestampedModel):
    """Activation state and lifecycle history for a canonical monitoring module in an Organization."""

    organization = models.ForeignKey(
        "organizations.Organization",
        on_delete=models.PROTECT,
        related_name="monitoring_modules",
    )
    module_code = models.CharField(
        max_length=32,
        choices=CanonicalModule.choices,
        db_index=True,
    )
    is_active = models.BooleanField(default=True, db_index=True)
    activated_at = models.DateTimeField(null=True, blank=True)
    deactivated_at = models.DateTimeField(null=True, blank=True)
    activated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="activated_organization_modules",
    )
    activated_by_membership = models.ForeignKey(
        "organizations.OrganizationMembership",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="activated_organization_modules",
    )
    deactivated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="deactivated_organization_modules",
    )
    deactivated_by_membership = models.ForeignKey(
        "organizations.OrganizationMembership",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="deactivated_organization_modules",
    )

    class Meta:
        db_table = "monitoring_organization_module"
        ordering = ["module_code", "-created_at"]
        verbose_name = "Organization Monitoring Module"
        verbose_name_plural = "Organization Monitoring Modules"
        constraints = [
            models.UniqueConstraint(
                fields=["organization", "module_code"],
                name="uniq_org_monitoring_module",
            ),
            models.CheckConstraint(
                condition=Q(module_code__in=CanonicalModule.values),
                name="chk_org_module_canonical_code",
            ),
        ]

    @property
    def display_name(self) -> str:
        spec = CANONICAL_MONITORING_MODULES_BY_CODE.get(self.module_code)
        return spec.display_name if spec else self.module_code

    def clean(self) -> None:
        super().clean()
        self.module_code = normalize_canonical_module_code(self.module_code)

        if self.activated_by_membership_id is not None:
            if (
                self.organization_id is not None
                and self.activated_by_membership.organization_id != self.organization_id
            ):
                raise ValidationError(
                    {
                        "activated_by_membership": (
                            "Activated-by membership must belong to the same organization."
                        )
                    }
                )
            if (
                self.activated_by_id is not None
                and self.activated_by_membership.user_id != self.activated_by_id
            ):
                raise ValidationError(
                    {
                        "activated_by_membership": (
                            "Activated-by membership must belong to the activated_by user."
                        )
                    }
                )

        if self.deactivated_by_membership_id is not None:
            if (
                self.organization_id is not None
                and self.deactivated_by_membership.organization_id != self.organization_id
            ):
                raise ValidationError(
                    {
                        "deactivated_by_membership": (
                            "Deactivated-by membership must belong to the same organization."
                        )
                    }
                )
            if (
                self.deactivated_by_id is not None
                and self.deactivated_by_membership.user_id != self.deactivated_by_id
            ):
                raise ValidationError(
                    {
                        "deactivated_by_membership": (
                            "Deactivated-by membership must belong to the deactivated_by user."
                        )
                    }
                )

        if self.is_active:
            if self.activated_at is None:
                self.activated_at = timezone.now()
            if self.deactivated_at is not None:
                raise ValidationError(
                    {
                        "deactivated_at": (
                            "Active organization monitoring modules cannot have deactivated_at set."
                        )
                    }
                )
        else:
            if self.deactivated_at is None:
                self.deactivated_at = timezone.now()

    def save(self, *args: Any, **kwargs: Any) -> None:
        self.clean()
        super().save(*args, **kwargs)

    def delete(self, *args: Any, **kwargs: Any) -> tuple[int, dict[str, int]]:
        raise ValidationError(
            "Organization monitoring modules cannot be hard-deleted; deactivate the module instead."
        )

    def __str__(self) -> str:
        state = "active" if self.is_active else "inactive"
        return f"{self.organization.slug}:{self.module_code} ({state})"


class ServiceMonitoringModule(UUIDTimestampedModel):
    """Explicit assignment of an active OrganizationModule to a registered Service."""

    service = models.ForeignKey(
        "services.Service",
        on_delete=models.PROTECT,
        related_name="monitoring_modules",
    )
    organization_module = models.ForeignKey(
        OrganizationModule,
        on_delete=models.PROTECT,
        related_name="service_mappings",
    )
    module_code = models.CharField(
        max_length=32,
        choices=CanonicalModule.choices,
        db_index=True,
    )
    is_active = models.BooleanField(default=True, db_index=True)
    assigned_at = models.DateTimeField(null=True, blank=True)
    deactivated_at = models.DateTimeField(null=True, blank=True)
    assigned_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="assigned_service_monitoring_modules",
    )
    assigned_by_membership = models.ForeignKey(
        "organizations.OrganizationMembership",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="assigned_service_monitoring_modules",
    )
    deactivated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="deactivated_service_monitoring_modules",
    )
    deactivated_by_membership = models.ForeignKey(
        "organizations.OrganizationMembership",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="deactivated_service_monitoring_modules",
    )

    class Meta:
        db_table = "monitoring_service_module"
        ordering = ["module_code", "-created_at"]
        verbose_name = "Service Monitoring Module"
        verbose_name_plural = "Service Monitoring Modules"
        constraints = [
            models.UniqueConstraint(
                fields=["service", "module_code"],
                name="uniq_service_monitoring_module",
            ),
            models.CheckConstraint(
                condition=Q(module_code__in=CanonicalModule.values),
                name="chk_svc_module_canonical_code",
            ),
        ]

    @property
    def organization(self) -> Organization:
        """Return owning Organization via the parent Service."""
        return self.service.organization

    @property
    def organization_id(self) -> uuid.UUID:
        """Return owning Organization ID via the parent Service."""
        return self.service.organization_id

    @property
    def is_effective(self) -> bool:
        """True only when mapping, parent organization module, and service are all active."""
        return bool(
            self.is_active
            and self.organization_module.is_active
            and not self.service.is_archived
        )

    @property
    def effective_reason(self) -> str:
        """Human- and machine-readable reason explaining current effective capability state."""
        if self.service.is_archived:
            return "service_archived"
        if not self.organization_module.is_active:
            return "organization_module_inactive"
        if not self.is_active:
            return "service_mapping_deactivated"
        return "active"

    def clean(self) -> None:
        super().clean()
        self.module_code = normalize_canonical_module_code(self.module_code)

        if self.service_id is not None and self.organization_module_id is not None:
            if self.organization_module.organization_id != self.service.organization_id:
                raise ValidationError(
                    {
                        "organization_module": (
                            "Organization module must belong to the same organization as the service."
                        )
                    }
                )
            if self.organization_module.module_code != self.module_code:
                raise ValidationError(
                    {
                        "module_code": (
                            "Service monitoring module code must match the linked organization module."
                        )
                    }
                )

        if self.assigned_by_membership_id is not None and self.service_id is not None:
            if self.assigned_by_membership.organization_id != self.service.organization_id:
                raise ValidationError(
                    {
                        "assigned_by_membership": (
                            "Assigned-by membership must belong to the same organization."
                        )
                    }
                )
            if (
                self.assigned_by_id is not None
                and self.assigned_by_membership.user_id != self.assigned_by_id
            ):
                raise ValidationError(
                    {
                        "assigned_by_membership": (
                            "Assigned-by membership must belong to the assigned_by user."
                        )
                    }
                )

        if self.deactivated_by_membership_id is not None and self.service_id is not None:
            if self.deactivated_by_membership.organization_id != self.service.organization_id:
                raise ValidationError(
                    {
                        "deactivated_by_membership": (
                            "Deactivated-by membership must belong to the same organization."
                        )
                    }
                )
            if (
                self.deactivated_by_id is not None
                and self.deactivated_by_membership.user_id != self.deactivated_by_id
            ):
                raise ValidationError(
                    {
                        "deactivated_by_membership": (
                            "Deactivated-by membership must belong to the deactivated_by user."
                        )
                    }
                )

        if self.is_active:
            if self.service_id is not None and self.service.is_archived:
                raise ValidationError(
                    {"service": "Cannot activate a monitoring module on an archived service."}
                )
            if self.organization_module_id is not None and not self.organization_module.is_active:
                raise ValidationError(
                    {
                        "organization_module": (
                            "Cannot activate a service monitoring module when the organization "
                            "module is inactive."
                        )
                    }
                )
            if self.assigned_at is None:
                self.assigned_at = timezone.now()
            if self.deactivated_at is not None:
                raise ValidationError(
                    {
                        "deactivated_at": (
                            "Active service monitoring mappings cannot have deactivated_at set."
                        )
                    }
                )
        else:
            if self.deactivated_at is None:
                self.deactivated_at = timezone.now()

    def save(self, *args: Any, **kwargs: Any) -> None:
        self.clean()
        super().save(*args, **kwargs)

    def delete(self, *args: Any, **kwargs: Any) -> tuple[int, dict[str, int]]:
        raise ValidationError(
            "Service monitoring module mappings cannot be hard-deleted; deactivate the mapping instead."
        )

    def __str__(self) -> str:
        state = "effective" if self.is_effective else self.effective_reason
        return f"{self.service.slug}:{self.module_code} ({state})"
