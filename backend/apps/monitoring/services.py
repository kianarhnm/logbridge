"""Transactional domain services for Phase 5.3 monitoring module activation and service mapping.

Canonical lock hierarchy across Phase 5.1 / 5.2 / 5.3:
Organization -> OrganizationModule -> Service -> ServiceMonitoringModule -> Environment
"""

from __future__ import annotations

import uuid
from typing import Any

from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import IntegrityError, transaction
from django.db.models import Count, Q
from django.http import Http404
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied, ValidationError

from apps.accounts.models import User
from apps.monitoring.models import (
    CANONICAL_MONITORING_MODULES,
    CANONICAL_MONITORING_MODULES_BY_CODE,
    OrganizationModule,
    ServiceMonitoringModule,
    normalize_canonical_module_code,
)
from apps.organizations.models import Organization
from apps.rbac.engine import require_permission
from apps.rbac.resource_access import ResourceAccessPolicy
from apps.rbac.services import (
    _raise_drf_validation,
    _record_denied_if_active_member,
    record_authorization_audit,
)
from apps.services.models import Service


def _normalize_or_raise_module_code(raw_code: str | None) -> str:
    try:
        return normalize_canonical_module_code(raw_code)
    except DjangoValidationError as exc:
        _raise_drf_validation(exc)
        raise


def list_organization_monitoring_modules(
    *,
    organization: Organization,
    actor: User,
) -> list[dict[str, Any]]:
    """List all 6 canonical monitoring modules and their activation state in organization."""
    require_permission(
        actor,
        "monitoring.modules.view",
        organization,
    )

    records_by_code = {
        rec.module_code: rec
        for rec in OrganizationModule.objects.filter(organization=organization).annotate(
            active_service_count=Count(
                "service_mappings",
                filter=Q(service_mappings__is_active=True),
            ),
            total_service_mapping_count=Count("service_mappings"),
        )
    }

    results: list[dict[str, Any]] = []
    for spec in CANONICAL_MONITORING_MODULES:
        rec = records_by_code.get(spec.code)
        results.append(
            {
                "module_code": spec.code,
                "display_name": spec.display_name,
                "description": spec.description,
                "is_active": bool(rec.is_active) if rec is not None else False,
                "has_history": rec is not None,
                "organization_module_id": rec.id if rec is not None else None,
                "activated_at": rec.activated_at if rec is not None else None,
                "deactivated_at": rec.deactivated_at if rec is not None else None,
                "activated_by": rec.activated_by_id if rec is not None else None,
                "activated_by_membership": rec.activated_by_membership_id if rec is not None else None,
                "deactivated_by": rec.deactivated_by_id if rec is not None else None,
                "deactivated_by_membership": rec.deactivated_by_membership_id if rec is not None else None,
                "active_service_count": rec.active_service_count if rec is not None else 0,
                "total_service_mapping_count": rec.total_service_mapping_count if rec is not None else 0,
            }
        )
    return results


def activate_organization_module(
    *,
    organization: Organization,
    actor: User,
    module_code: str,
    correlation_id: str = "",
) -> tuple[OrganizationModule, bool]:
    """Activate (or reactivate) one canonical monitoring module for organization."""
    try:
        with transaction.atomic():
            Organization.objects.select_for_update().get(pk=organization.pk)
            actor_membership = require_permission(
                actor,
                "monitoring.modules.manage",
                organization,
                require_operational=True,
            )
            normalized_code = _normalize_or_raise_module_code(module_code)
            now = timezone.now()

            org_module = (
                OrganizationModule.objects.select_for_update()
                .filter(organization=organization, module_code=normalized_code)
                .first()
            )
            if org_module is not None:
                if org_module.is_active:
                    raise ValidationError(
                        {
                            "module_code": [
                                f"Monitoring module '{normalized_code}' is already active for this organization."
                            ]
                        }
                    )
                org_module.is_active = True
                org_module.activated_at = now
                org_module.deactivated_at = None
                org_module.activated_by = actor
                org_module.activated_by_membership = actor_membership
                org_module.deactivated_by = None
                org_module.deactivated_by_membership = None
                try:
                    org_module.full_clean()
                except DjangoValidationError as exc:
                    _raise_drf_validation(exc)
                org_module.save(
                    update_fields=[
                        "is_active",
                        "activated_at",
                        "deactivated_at",
                        "activated_by",
                        "activated_by_membership",
                        "deactivated_by",
                        "deactivated_by_membership",
                        "updated_at",
                    ]
                )
                created = False
            else:
                org_module = OrganizationModule(
                    organization=organization,
                    module_code=normalized_code,
                    is_active=True,
                    activated_at=now,
                    deactivated_at=None,
                    activated_by=actor,
                    activated_by_membership=actor_membership,
                )
                try:
                    org_module.full_clean()
                except DjangoValidationError as exc:
                    _raise_drf_validation(exc)
                try:
                    with transaction.atomic():
                        org_module.save()
                except IntegrityError as exc:
                    raise ValidationError(
                        {
                            "module_code": [
                                f"Monitoring module '{normalized_code}' is already configured for this organization."
                            ]
                        }
                    ) from exc
                created = True

            preserved_mappings = ServiceMonitoringModule.objects.filter(
                organization_module=org_module,
                is_active=True,
            ).count()

            record_authorization_audit(
                organization=organization,
                actor=actor,
                action="monitoring_module.activated",
                target_type="organization_module",
                target_id=org_module.id,
                correlation_id=correlation_id,
                metadata={
                    "module_code": org_module.module_code,
                    "reactivated": not created,
                    "actor_membership_id": str(actor_membership.id),
                    "preserved_active_service_mappings": preserved_mappings,
                },
            )
            return org_module, created
    except PermissionDenied as exc:
        attempted = ((module_code or "").strip().lower() or "unknown")[:64]
        _record_denied_if_active_member(
            organization=organization,
            actor=actor,
            action="monitoring_module.activate_denied",
            target_type="organization_module",
            target_id=attempted,
            correlation_id=correlation_id,
            exc=exc,
            extra_metadata={"module_code": attempted},
        )
        raise


def deactivate_organization_module(
    *,
    organization: Organization,
    actor: User,
    module_code: str,
    correlation_id: str = "",
) -> OrganizationModule:
    """Deactivate a canonical organization monitoring module while preserving history and mappings."""
    try:
        with transaction.atomic():
            Organization.objects.select_for_update().get(pk=organization.pk)
            actor_membership = require_permission(
                actor,
                "monitoring.modules.manage",
                organization,
                require_operational=True,
            )
            normalized_code = _normalize_or_raise_module_code(module_code)
            now = timezone.now()

            org_module = (
                OrganizationModule.objects.select_for_update()
                .filter(organization=organization, module_code=normalized_code)
                .first()
            )
            if org_module is None or not org_module.is_active:
                raise ValidationError(
                    {
                        "module_code": [
                            f"Monitoring module '{normalized_code}' is not active for this organization."
                        ]
                    }
                )

            org_module.is_active = False
            org_module.deactivated_at = now
            org_module.deactivated_by = actor
            org_module.deactivated_by_membership = actor_membership
            try:
                org_module.full_clean()
            except DjangoValidationError as exc:
                _raise_drf_validation(exc)
            org_module.save(
                update_fields=[
                    "is_active",
                    "deactivated_at",
                    "deactivated_by",
                    "deactivated_by_membership",
                    "updated_at",
                ]
            )

            preserved_mappings = ServiceMonitoringModule.objects.filter(
                organization_module=org_module,
            ).count()

            record_authorization_audit(
                organization=organization,
                actor=actor,
                action="monitoring_module.deactivated",
                target_type="organization_module",
                target_id=org_module.id,
                correlation_id=correlation_id,
                metadata={
                    "module_code": org_module.module_code,
                    "actor_membership_id": str(actor_membership.id),
                    "preserved_service_mapping_count": preserved_mappings,
                },
            )
            return org_module
    except PermissionDenied as exc:
        attempted = ((module_code or "").strip().lower() or "unknown")[:64]
        _record_denied_if_active_member(
            organization=organization,
            actor=actor,
            action="monitoring_module.deactivate_denied",
            target_type="organization_module",
            target_id=attempted,
            correlation_id=correlation_id,
            exc=exc,
            extra_metadata={"module_code": attempted},
        )
        raise


def list_service_monitoring_modules(
    *,
    organization: Organization,
    actor: User,
    service_id: uuid.UUID,
    include_inactive: bool = False,
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> list[ServiceMonitoringModule]:
    """List ServiceMonitoringModule mappings for a Service in organization."""
    service = Service.objects.filter(organization=organization, pk=service_id).first()
    if service is None:
        raise Http404("Service not found.")

    require_permission(
        actor,
        "service.view",
        organization,
        resource=service,
        resource_access_policy=resource_access_policy,
    )

    qs = (
        ServiceMonitoringModule.objects.select_related("service", "organization_module")
        .filter(service=service, service__organization=organization)
        .order_by("module_code", "-created_at")
    )
    if not include_inactive:
        qs = qs.filter(is_active=True)
    return list(qs)


def assert_can_manage_service_monitoring(
    *,
    organization: Organization,
    actor: User,
    service_id: uuid.UUID,
    correlation_id: str = "",
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> Service:
    """Resolve service within organization and verify service.monitoring.manage access."""
    service = Service.objects.filter(organization=organization, pk=service_id).first()
    if service is None:
        raise Http404("Service not found.")

    try:
        require_permission(
            actor,
            "service.monitoring.manage",
            organization,
            resource=service,
            require_operational=True,
            resource_access_policy=resource_access_policy,
        )
    except PermissionDenied as exc:
        _record_denied_if_active_member(
            organization=organization,
            actor=actor,
            action="service_monitoring_module.assign_denied",
            target_type="service",
            target_id=service_id,
            correlation_id=correlation_id,
            exc=exc,
        )
        raise
    return service


def assign_service_monitoring_module(
    *,
    organization: Organization,
    actor: User,
    service_id: uuid.UUID,
    module_code: str,
    correlation_id: str = "",
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> tuple[ServiceMonitoringModule, bool]:
    """Explicitly assign (or reactivate) an active OrganizationModule on a Service."""
    try:
        with transaction.atomic():
            Organization.objects.select_for_update().get(pk=organization.pk)
            service = Service.objects.filter(organization=organization, pk=service_id).first()
            if service is None:
                raise Http404("Service not found.")

            actor_membership = require_permission(
                actor,
                "service.monitoring.manage",
                organization,
                resource=service,
                require_operational=True,
                resource_access_policy=resource_access_policy,
            )

            normalized_code = _normalize_or_raise_module_code(module_code)
            now = timezone.now()

            # Lock OrganizationModule before Service to uphold canonical lock order.
            org_module = (
                OrganizationModule.objects.select_for_update()
                .filter(organization=organization, module_code=normalized_code)
                .first()
            )
            service = (
                Service.objects.select_for_update()
                .filter(organization=organization, pk=service_id)
                .first()
            )
            if service is None:
                raise Http404("Service not found.")

            if service.is_archived:
                raise ValidationError(
                    {"service": ["Archived services cannot have monitoring modules assigned."]}
                )
            if org_module is None or not org_module.is_active:
                raise ValidationError(
                    {
                        "module_code": [
                            (
                                f"Organization monitoring module '{normalized_code}' must be "
                                "active before assigning it to a service."
                            )
                        ]
                    },
                    code="module_inactive",
                )

            svc_module = (
                ServiceMonitoringModule.objects.select_for_update()
                .select_related("service", "organization_module")
                .filter(service=service, module_code=normalized_code)
                .first()
            )
            if svc_module is not None:
                if svc_module.is_active:
                    raise ValidationError(
                        {
                            "module_code": [
                                f"Monitoring module '{normalized_code}' is already assigned to this service."
                            ]
                        }
                    )
                svc_module.organization_module = org_module
                svc_module.is_active = True
                svc_module.assigned_at = now
                svc_module.deactivated_at = None
                svc_module.assigned_by = actor
                svc_module.assigned_by_membership = actor_membership
                svc_module.deactivated_by = None
                svc_module.deactivated_by_membership = None
                try:
                    svc_module.full_clean()
                except DjangoValidationError as exc:
                    _raise_drf_validation(exc)
                svc_module.save(
                    update_fields=[
                        "organization_module",
                        "is_active",
                        "assigned_at",
                        "deactivated_at",
                        "assigned_by",
                        "assigned_by_membership",
                        "deactivated_by",
                        "deactivated_by_membership",
                        "updated_at",
                    ]
                )
                created = False
            else:
                svc_module = ServiceMonitoringModule(
                    service=service,
                    organization_module=org_module,
                    module_code=normalized_code,
                    is_active=True,
                    assigned_at=now,
                    deactivated_at=None,
                    assigned_by=actor,
                    assigned_by_membership=actor_membership,
                )
                try:
                    svc_module.full_clean()
                except DjangoValidationError as exc:
                    _raise_drf_validation(exc)
                try:
                    with transaction.atomic():
                        svc_module.save()
                except IntegrityError as exc:
                    raise ValidationError(
                        {
                            "module_code": [
                                f"Monitoring module '{normalized_code}' is already mapped to this service."
                            ]
                        }
                    ) from exc
                created = True

            record_authorization_audit(
                organization=organization,
                actor=actor,
                action="service_monitoring_module.assigned",
                target_type="service_monitoring_module",
                target_id=svc_module.id,
                correlation_id=correlation_id,
                metadata={
                    "service_id": str(service.id),
                    "organization_module_id": str(org_module.id),
                    "module_code": svc_module.module_code,
                    "reactivated": not created,
                    "actor_membership_id": str(actor_membership.id),
                },
            )
            return svc_module, created
    except PermissionDenied as exc:
        attempted = ((module_code or "").strip().lower())[:64]
        _record_denied_if_active_member(
            organization=organization,
            actor=actor,
            action="service_monitoring_module.assign_denied",
            target_type="service",
            target_id=service_id,
            correlation_id=correlation_id,
            exc=exc,
            extra_metadata={"module_code": attempted},
        )
        raise


def deactivate_service_monitoring_module(
    *,
    organization: Organization,
    actor: User,
    service_id: uuid.UUID,
    module_code: str,
    correlation_id: str = "",
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> ServiceMonitoringModule:
    """Deactivate a ServiceMonitoringModule mapping while preserving historical record."""
    try:
        with transaction.atomic():
            Organization.objects.select_for_update().get(pk=organization.pk)
            service = Service.objects.filter(organization=organization, pk=service_id).first()
            if service is None:
                raise Http404("Service not found.")

            actor_membership = require_permission(
                actor,
                "service.monitoring.manage",
                organization,
                resource=service,
                require_operational=True,
                resource_access_policy=resource_access_policy,
            )

            normalized_code = _normalize_or_raise_module_code(module_code)
            now = timezone.now()

            # Canonical lock order: Organization -> OrganizationModule -> Service -> ServiceMonitoringModule.
            OrganizationModule.objects.select_for_update().filter(
                organization=organization,
                module_code=normalized_code,
            ).first()
            service = (
                Service.objects.select_for_update()
                .filter(organization=organization, pk=service_id)
                .first()
            )
            if service is None:
                raise Http404("Service not found.")

            if service.is_archived:
                raise ValidationError(
                    {"service": ["Archived services cannot modify monitoring module mappings."]}
                )

            svc_module = (
                ServiceMonitoringModule.objects.select_for_update()
                .select_related("service", "organization_module")
                .filter(service=service, module_code=normalized_code)
                .first()
            )
            if svc_module is None or not svc_module.is_active:
                raise ValidationError(
                    {
                        "module_code": [
                            f"Monitoring module '{normalized_code}' is not actively assigned to this service."
                        ]
                    }
                )

            svc_module.is_active = False
            svc_module.deactivated_at = now
            svc_module.deactivated_by = actor
            svc_module.deactivated_by_membership = actor_membership
            try:
                svc_module.full_clean()
            except DjangoValidationError as exc:
                _raise_drf_validation(exc)
            svc_module.save(
                update_fields=[
                    "is_active",
                    "deactivated_at",
                    "deactivated_by",
                    "deactivated_by_membership",
                    "updated_at",
                ]
            )

            record_authorization_audit(
                organization=organization,
                actor=actor,
                action="service_monitoring_module.deactivated",
                target_type="service_monitoring_module",
                target_id=svc_module.id,
                correlation_id=correlation_id,
                metadata={
                    "service_id": str(service.id),
                    "organization_module_id": str(svc_module.organization_module_id),
                    "module_code": svc_module.module_code,
                    "actor_membership_id": str(actor_membership.id),
                },
            )
            return svc_module
    except PermissionDenied as exc:
        attempted = ((module_code or "").strip().lower())[:64]
        _record_denied_if_active_member(
            organization=organization,
            actor=actor,
            action="service_monitoring_module.deactivate_denied",
            target_type="service",
            target_id=service_id,
            correlation_id=correlation_id,
            exc=exc,
            extra_metadata={"module_code": attempted},
        )
        raise


def get_service_monitoring_capabilities(
    *,
    organization: Organization,
    actor: User,
    service_id: uuid.UUID,
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> dict[str, Any]:
    """Inspect effective monitoring capabilities for a Service after centralized RBAC checks."""
    service = Service.objects.filter(organization=organization, pk=service_id).first()
    if service is None:
        raise Http404("Service not found.")

    require_permission(
        actor,
        "service.view",
        organization,
        resource=service,
        resource_access_policy=resource_access_policy,
    )

    org_modules = {
        rec.module_code: rec
        for rec in OrganizationModule.objects.filter(organization=organization)
    }
    svc_mappings = {
        rec.module_code: rec
        for rec in ServiceMonitoringModule.objects.select_related("organization_module").filter(
            service=service,
            service__organization=organization,
        )
    }

    effective_modules: list[str] = []
    module_entries: list[dict[str, Any]] = []
    for spec in CANONICAL_MONITORING_MODULES:
        org_mod = org_modules.get(spec.code)
        svc_map = svc_mappings.get(spec.code)
        org_active = bool(org_mod is not None and org_mod.is_active)
        svc_assigned = svc_map is not None
        svc_active = bool(svc_map is not None and svc_map.is_active)

        if service.is_archived:
            reason = "service_archived"
            effective = False
        elif not org_active:
            reason = "organization_module_inactive"
            effective = False
        elif svc_map is None:
            reason = "service_mapping_unassigned"
            effective = False
        elif not svc_map.is_active:
            reason = "service_mapping_deactivated"
            effective = False
        else:
            reason = "active"
            effective = True

        if effective:
            effective_modules.append(spec.code)

        module_entries.append(
            {
                "module_code": spec.code,
                "display_name": spec.display_name,
                "description": spec.description,
                "organization_module_active": org_active,
                "service_mapping_assigned": svc_assigned,
                "service_mapping_active": svc_active,
                "is_effective": effective,
                "effective_reason": reason,
                "organization_module_id": org_mod.id if org_mod is not None else None,
                "service_monitoring_module_id": svc_map.id if svc_map is not None else None,
                "assigned_at": svc_map.assigned_at if svc_map is not None else None,
                "deactivated_at": svc_map.deactivated_at if svc_map is not None else None,
            }
        )

    return {
        "service_id": service.id,
        "service_slug": service.slug,
        "service_name": service.name,
        "service_lifecycle_status": service.lifecycle_status,
        "service_is_archived": service.is_archived,
        "effective_modules": effective_modules,
        "modules": module_entries,
    }


def require_effective_service_module(
    *,
    service: Service,
    module_code: str,
) -> ServiceMonitoringModule:
    """Ensure a canonical monitoring module is currently active at both org and service levels."""
    normalized_code = _normalize_or_raise_module_code(module_code)
    if service.is_archived:
        raise ValidationError(
            {"service": ["Archived services cannot perform module-specific operations."]},
            code="service_archived",
        )

    org_module = OrganizationModule.objects.filter(
        organization_id=service.organization_id,
        module_code=normalized_code,
        is_active=True,
    ).first()
    if org_module is None:
        raise ValidationError(
            {
                "module_code": [
                    f"Organization monitoring module '{normalized_code}' is not active."
                ]
            },
            code="module_inactive",
        )

    svc_module = (
        ServiceMonitoringModule.objects.select_related("organization_module", "service")
        .filter(
            service=service,
            organization_module=org_module,
            module_code=normalized_code,
            is_active=True,
        )
        .first()
    )
    if svc_module is None or not svc_module.is_effective:
        spec = CANONICAL_MONITORING_MODULES_BY_CODE[normalized_code]
        raise ValidationError(
            {
                "module_code": [
                    f"Monitoring module '{spec.code}' is not actively assigned to service '{service.slug}'."
                ]
            },
            code="service_module_inactive",
        )
    return svc_module
