"""Transactional domain services for Service Registry, Environments, and Dependencies."""

from __future__ import annotations

import uuid
from typing import Any

from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import IntegrityError, transaction
from django.http import Http404
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied, ValidationError

from apps.accounts.models import User
from apps.incidents.models import Incident
from apps.organizations.models import Organization, Team, normalize_organization_slug
from apps.rbac.engine import has_permission, require_permission
from apps.rbac.resource_access import ResourceAccessPolicy
from apps.rbac.services import record_authorization_audit
from apps.services.dependency_engine import (
    analyze_service_impact,
    compute_services_health_map,
    scan_observed_dependencies,
)
from apps.services.models import (
    Environment,
    Service,
    ServiceDependency,
    ServiceDependencyHistory,
    dependency_path_exists,
)


def _raise_drf_validation(exc: DjangoValidationError) -> None:
    detail = exc.message_dict if hasattr(exc, "message_dict") else exc.messages
    raise ValidationError(detail) from exc


def list_services(
    *,
    organization: Organization,
    actor: User,
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> list[Service]:
    """Return services in organization that actor is authorized to view."""
    services = list(
        Service.objects.select_related("owner_team")
        .filter(organization=organization)
        .order_by("name", "-created_at")
    )
    has_org_view = has_permission(
        actor,
        "service.view",
        organization,
        resource_access_policy=resource_access_policy,
    )
    visible = [
        svc
        for svc in services
        if has_permission(
            actor,
            "service.view",
            organization,
            resource=svc,
            resource_access_policy=resource_access_policy,
        )
    ]
    if not has_org_view and not visible:
        require_permission(
            actor,
            "service.view",
            organization,
            resource_access_policy=resource_access_policy,
        )
    return visible


def create_service(
    *,
    organization: Organization,
    actor: User,
    name: str,
    slug: str = "",
    description: str = "",
    service_type: str = Service.ServiceType.APPLICATION,
    criticality: str = Service.Criticality.TIER_2_CORE,
    lifecycle_status: str = Service.LifecycleStatus.ACTIVE,
    owner_team_id: uuid.UUID | None = None,
    correlation_id: str = "",
) -> Service:
    """Register a new Service inside organization with tenant and team validation."""
    require_permission(
        actor,
        "service.create",
        organization,
        require_operational=True,
    )

    if lifecycle_status == Service.LifecycleStatus.ARCHIVED:
        raise ValidationError(
            {"lifecycle_status": ["Services cannot be created directly in archived state."]}
        )

    owner_team: Team | None = None
    if owner_team_id is not None:
        owner_team = Team.objects.filter(
            organization=organization,
            pk=owner_team_id,
        ).first()
        if owner_team is None:
            raise ValidationError(
                {"owner_team_id": ["Team does not exist in this organization."]},
                code="cross_tenant_reference",
            )

    resolved_slug = normalize_organization_slug(slug or name)
    service = Service(
        organization=organization,
        name=name,
        slug=resolved_slug,
        description=description,
        service_type=service_type,
        criticality=criticality,
        lifecycle_status=lifecycle_status,
        owner_team=owner_team,
        created_by=actor,
    )
    try:
        with transaction.atomic():
            try:
                service.save()
            except DjangoValidationError as exc:
                _raise_drf_validation(exc)

            record_authorization_audit(
                organization=organization,
                actor=actor,
                action="service.created",
                target_type="service",
                target_id=service.id,
                correlation_id=correlation_id,
                metadata={
                    "slug": service.slug,
                    "service_type": service.service_type,
                    "criticality": service.criticality,
                    "owner_team_id": str(owner_team.id) if owner_team else None,
                },
            )
    except IntegrityError as exc:
        raise ValidationError(
            {"name": ["A service with this name or slug already exists in this organization."]}
        ) from exc

    return service


def get_service(
    *,
    organization: Organization,
    actor: User,
    service_id: uuid.UUID,
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> Service:
    """Retrieve a single Service scoped to organization after centralized RBAC check."""
    service = (
        Service.objects.select_related("owner_team")
        .filter(organization=organization, pk=service_id)
        .first()
    )
    if service is None:
        raise Http404("Service not found.")

    require_permission(
        actor,
        "service.view",
        organization,
        resource=service,
        resource_access_policy=resource_access_policy,
    )
    return service


def update_service(
    *,
    organization: Organization,
    actor: User,
    service_id: uuid.UUID,
    data: dict[str, Any],
    correlation_id: str = "",
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> Service:
    """Update a non-archived Service scoped strictly to organization."""
    with transaction.atomic():
        service = (
            Service.objects.select_for_update(of=("self",))
            .select_related("owner_team")
            .filter(organization=organization, pk=service_id)
            .first()
        )
        if service is None:
            raise Http404("Service not found.")

        require_permission(
            actor,
            "service.update",
            organization,
            resource=service,
            require_operational=True,
            resource_access_policy=resource_access_policy,
        )

        if service.is_archived:
            raise ValidationError(
                {"lifecycle_status": ["Archived services cannot be modified."]}
            )
        if data.get("lifecycle_status") == Service.LifecycleStatus.ARCHIVED:
            raise ValidationError(
                {"lifecycle_status": ["Use the archive endpoint to archive a service."]}
            )

        if "owner_team_id" in data:
            team_id = data["owner_team_id"]
            if team_id is None:
                service.owner_team = None
            else:
                team = Team.objects.filter(organization=organization, pk=team_id).first()
                if team is None:
                    raise ValidationError(
                        {"owner_team_id": ["Team does not exist in this organization."]},
                        code="cross_tenant_reference",
                    )
                service.owner_team = team

        for field in ("name", "description", "service_type", "criticality", "lifecycle_status"):
            if field in data:
                setattr(service, field, data[field])

        try:
            service.save()
        except DjangoValidationError as exc:
            _raise_drf_validation(exc)
        except IntegrityError as exc:
            raise ValidationError(
                {"name": ["A service with this name or slug already exists in this organization."]}
            ) from exc

        record_authorization_audit(
            organization=organization,
            actor=actor,
            action="service.updated",
            target_type="service",
            target_id=service.id,
            correlation_id=correlation_id,
            metadata={
                "slug": service.slug,
                "lifecycle_status": service.lifecycle_status,
            },
        )
    return service


def archive_service(
    *,
    organization: Organization,
    actor: User,
    service_id: uuid.UUID,
    correlation_id: str = "",
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> Service:
    """Archive a Service without deleting historical records."""
    with transaction.atomic():
        service = (
            Service.objects.select_for_update()
            .filter(organization=organization, pk=service_id)
            .first()
        )
        if service is None:
            raise Http404("Service not found.")

        require_permission(
            actor,
            "service.delete",
            organization,
            resource=service,
            require_operational=True,
            resource_access_policy=resource_access_policy,
        )

        if service.is_archived:
            raise ValidationError(
                {"lifecycle_status": ["Service is already archived."]}
            )

        previous_status = service.lifecycle_status
        service.lifecycle_status = Service.LifecycleStatus.ARCHIVED
        service.save(update_fields=["lifecycle_status", "updated_at"])

        record_authorization_audit(
            organization=organization,
            actor=actor,
            action="service.archived",
            target_type="service",
            target_id=service.id,
            correlation_id=correlation_id,
            metadata={
                "slug": service.slug,
                "previous_status": previous_status,
            },
        )
    return service


def list_environments(
    *,
    organization: Organization,
    actor: User,
    service_id: uuid.UUID,
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> list[Environment]:
    """List environments for a Service that actor is authorized to view."""
    service = Service.objects.filter(organization=organization, pk=service_id).first()
    if service is None:
        raise Http404("Service not found.")

    environments = list(
        Environment.objects.select_related("service")
        .filter(service=service)
        .order_by("name", "-created_at")
    )
    has_svc_env_view = has_permission(
        actor,
        "environment.view",
        organization,
        resource=service,
        resource_access_policy=resource_access_policy,
    )
    visible = [
        env
        for env in environments
        if has_permission(
            actor,
            "environment.view",
            organization,
            resource=service,
            environment=env,
            resource_access_policy=resource_access_policy,
        )
    ]
    if not has_svc_env_view and not visible:
        require_permission(
            actor,
            "environment.view",
            organization,
            resource=service,
            resource_access_policy=resource_access_policy,
        )
    return visible


def create_environment(
    *,
    organization: Organization,
    actor: User,
    service_id: uuid.UUID,
    name: str,
    slug: str = "",
    environment_type: str = Environment.EnvironmentType.DEVELOPMENT,
    description: str = "",
    is_restricted: bool | None = None,
    lifecycle_status: str = Environment.LifecycleStatus.ACTIVE,
    correlation_id: str = "",
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> Environment:
    """Create a new Environment under a non-archived Service."""
    with transaction.atomic():
        service = (
            Service.objects.select_for_update()
            .filter(organization=organization, pk=service_id)
            .first()
        )
        if service is None:
            raise Http404("Service not found.")

        require_permission(
            actor,
            "environment.create",
            organization,
            resource=service,
            require_operational=True,
            resource_access_policy=resource_access_policy,
        )

        if service.is_archived:
            raise ValidationError(
                {"service": ["Cannot create an environment under an archived service."]}
            )
        if lifecycle_status == Environment.LifecycleStatus.ARCHIVED:
            raise ValidationError(
                {"lifecycle_status": ["Environments cannot be created directly in archived state."]}
            )

        resolved_restricted = (
            Environment.DEFAULT_RESTRICTIONS.get(environment_type, False)
            if is_restricted is None
            else bool(is_restricted)
        )
        resolved_slug = normalize_organization_slug(slug or name)
        environment = Environment(
            service=service,
            name=name,
            slug=resolved_slug,
            environment_type=environment_type,
            description=description,
            is_restricted=resolved_restricted,
            lifecycle_status=lifecycle_status,
        )
        try:
            environment.save()
        except DjangoValidationError as exc:
            _raise_drf_validation(exc)
        except IntegrityError as exc:
            raise ValidationError(
                {"name": ["An environment with this name or slug already exists for this service."]}
            ) from exc

        record_authorization_audit(
            organization=organization,
            actor=actor,
            action="environment.created",
            target_type="environment",
            target_id=environment.id,
            correlation_id=correlation_id,
            metadata={
                "service_id": str(service.id),
                "slug": environment.slug,
                "environment_type": environment.environment_type,
                "is_restricted": environment.is_restricted,
            },
        )
    return environment


def get_environment(
    *,
    organization: Organization,
    actor: User,
    service_id: uuid.UUID,
    environment_id: uuid.UUID,
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> Environment:
    """Retrieve a single Environment scoped to Service and Organization."""
    service = Service.objects.filter(organization=organization, pk=service_id).first()
    if service is None:
        raise Http404("Service not found.")

    environment = (
        Environment.objects.select_related("service")
        .filter(service=service, pk=environment_id)
        .first()
    )
    if environment is None:
        raise Http404("Environment not found.")

    require_permission(
        actor,
        "environment.view",
        organization,
        resource=service,
        environment=environment,
        resource_access_policy=resource_access_policy,
    )
    return environment


def update_environment(
    *,
    organization: Organization,
    actor: User,
    service_id: uuid.UUID,
    environment_id: uuid.UUID,
    data: dict[str, Any],
    correlation_id: str = "",
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> Environment:
    """Update a non-archived Environment under a non-archived Service."""
    with transaction.atomic():
        service = (
            Service.objects.select_for_update()
            .filter(organization=organization, pk=service_id)
            .first()
        )
        if service is None:
            raise Http404("Service not found.")

        environment = (
            Environment.objects.select_for_update()
            .select_related("service")
            .filter(service=service, pk=environment_id)
            .first()
        )
        if environment is None:
            raise Http404("Environment not found.")

        require_permission(
            actor,
            "environment.update",
            organization,
            resource=service,
            environment=environment,
            require_operational=True,
            resource_access_policy=resource_access_policy,
        )

        if service.is_archived:
            raise ValidationError(
                {"service": ["Cannot modify environments under an archived service."]}
            )
        if environment.is_archived:
            raise ValidationError(
                {"lifecycle_status": ["Archived environments cannot be modified."]}
            )
        if data.get("lifecycle_status") == Environment.LifecycleStatus.ARCHIVED:
            raise ValidationError(
                {"lifecycle_status": ["Use the archive endpoint to archive an environment."]}
            )

        for field in ("name", "description", "environment_type", "is_restricted", "lifecycle_status"):
            if field in data:
                setattr(environment, field, data[field])

        try:
            environment.save()
        except DjangoValidationError as exc:
            _raise_drf_validation(exc)
        except IntegrityError as exc:
            raise ValidationError(
                {"name": ["An environment with this name or slug already exists for this service."]}
            ) from exc

        record_authorization_audit(
            organization=organization,
            actor=actor,
            action="environment.updated",
            target_type="environment",
            target_id=environment.id,
            correlation_id=correlation_id,
            metadata={
                "service_id": str(service.id),
                "slug": environment.slug,
                "is_restricted": environment.is_restricted,
                "lifecycle_status": environment.lifecycle_status,
            },
        )
    return environment


def archive_environment(
    *,
    organization: Organization,
    actor: User,
    service_id: uuid.UUID,
    environment_id: uuid.UUID,
    correlation_id: str = "",
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> Environment:
    """Archive an Environment without deleting historical records."""
    with transaction.atomic():
        service = Service.objects.filter(organization=organization, pk=service_id).first()
        if service is None:
            raise Http404("Service not found.")

        environment = (
            Environment.objects.select_for_update()
            .select_related("service")
            .filter(service=service, pk=environment_id)
            .first()
        )
        if environment is None:
            raise Http404("Environment not found.")

        require_permission(
            actor,
            "environment.delete",
            organization,
            resource=service,
            environment=environment,
            require_operational=True,
            resource_access_policy=resource_access_policy,
        )

        if environment.is_archived:
            raise ValidationError(
                {"lifecycle_status": ["Environment is already archived."]}
            )

        previous_status = environment.lifecycle_status
        environment.lifecycle_status = Environment.LifecycleStatus.ARCHIVED
        environment.save(update_fields=["lifecycle_status", "updated_at"])

        record_authorization_audit(
            organization=organization,
            actor=actor,
            action="environment.archived",
            target_type="environment",
            target_id=environment.id,
            correlation_id=correlation_id,
            metadata={
                "service_id": str(service.id),
                "slug": environment.slug,
                "previous_status": previous_status,
            },
        )
    return environment


def _snapshot_dependency_state(dep: ServiceDependency) -> dict[str, Any]:
    return {
        "dependency_type": dep.dependency_type,
        "protocol": dep.protocol,
        "status": dep.status,
        "source_mode": dep.source_mode,
        "description": dep.description,
        "metadata": dep.metadata or {},
        "observed_confidence": dep.observed_confidence,
        "last_observed_at": dep.last_observed_at.isoformat() if dep.last_observed_at else None,
        "archived_at": dep.archived_at.isoformat() if dep.archived_at else None,
    }


def _record_dependency_history(
    *,
    organization: Organization,
    dependency: ServiceDependency | None,
    dependency_uuid: uuid.UUID,
    source_service: Service,
    target_service: Service,
    action: str,
    actor: User | None,
    summary: str,
    previous_state: dict[str, Any] | None = None,
    new_state: dict[str, Any] | None = None,
) -> ServiceDependencyHistory:
    return ServiceDependencyHistory.objects.create(
        organization=organization,
        dependency=dependency,
        dependency_uuid=dependency_uuid,
        source_service=source_service,
        target_service=target_service,
        action=action,
        actor=actor,
        summary=summary,
        previous_state=previous_state or {},
        new_state=new_state or {},
    )


def _has_any_permission(
    actor: User,
    permission_codes: tuple[str, ...],
    organization: Organization,
    *,
    resource: Service | None = None,
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> bool:
    return any(
        has_permission(
            actor,
            code,
            organization,
            resource=resource,
            resource_access_policy=resource_access_policy,
        )
        for code in permission_codes
    )


def _require_any_permission(
    actor: User,
    permission_codes: tuple[str, ...],
    organization: Organization,
    *,
    resource: Service | None = None,
    require_operational: bool = False,
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> None:
    for code in permission_codes:
        if has_permission(
            actor,
            code,
            organization,
            resource=resource,
            resource_access_policy=resource_access_policy,
        ):
            if require_operational and not organization.is_operational:
                raise PermissionDenied(
                    detail=(
                        f"Organization is currently {organization.status} and cannot perform "
                        "operational actions."
                    ),
                    code="organization_not_operational",
                )
            return
    require_permission(
        actor,
        permission_codes[0],
        organization,
        resource=resource,
        require_operational=require_operational,
        resource_access_policy=resource_access_policy,
    )


def list_service_dependencies(
    *,
    organization: Organization,
    actor: User,
    service_id: uuid.UUID,
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> list[ServiceDependency]:
    """List outgoing non-archived dependencies for a Service."""
    service = Service.objects.filter(organization=organization, pk=service_id).first()
    if service is None:
        raise Http404("Service not found.")

    _require_any_permission(
        actor,
        ("service.view", "dependency.view"),
        organization,
        resource=service,
        resource_access_policy=resource_access_policy,
    )

    dependencies = (
        ServiceDependency.objects.select_related("source_service", "target_service")
        .filter(
            source_service=service,
            target_service__organization=organization,
            status__in=[ServiceDependency.Status.ACTIVE, ServiceDependency.Status.INACTIVE],
        )
        .order_by("created_at")
    )
    return [
        dep
        for dep in dependencies
        if _has_any_permission(
            actor,
            ("service.view", "dependency.view"),
            organization,
            resource=dep.target_service,
            resource_access_policy=resource_access_policy,
        )
    ]


def create_service_dependency(
    *,
    organization: Organization,
    actor: User,
    source_service_id: uuid.UUID,
    target_service_id: uuid.UUID,
    dependency_type: str = ServiceDependency.DependencyType.HARD,
    protocol: str = ServiceDependency.Protocol.UNSPECIFIED,
    status_value: str = ServiceDependency.Status.ACTIVE,
    description: str = "",
    metadata: dict[str, Any] | None = None,
    correlation_id: str = "",
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> ServiceDependency:
    """Create a directed manual ServiceDependency (source -> target) with lock and cycle guard."""
    if status_value == ServiceDependency.Status.ARCHIVED:
        raise ValidationError(
            {"status": ["Dependencies cannot be created directly in archived state."]}
        )

    with transaction.atomic():
        Organization.objects.select_for_update().get(pk=organization.pk)

        source_service = Service.objects.filter(
            organization=organization,
            pk=source_service_id,
        ).first()
        if source_service is None:
            raise Http404("Service not found.")

        _require_any_permission(
            actor,
            ("service.update", "dependency.create"),
            organization,
            resource=source_service,
            require_operational=True,
            resource_access_policy=resource_access_policy,
        )

        if source_service_id == target_service_id:
            raise ValidationError(
                {"target_service_id": ["A service cannot depend on itself."]}
            )

        target_service = Service.objects.filter(
            organization=organization,
            pk=target_service_id,
        ).first()
        if target_service is None:
            raise ValidationError(
                {"target_service_id": ["Target service does not exist in this organization."]},
                code="cross_tenant_reference",
            )

        _require_any_permission(
            actor,
            ("service.view", "dependency.view"),
            organization,
            resource=target_service,
            resource_access_policy=resource_access_policy,
        )

        locked = {
            svc.id: svc
            for svc in Service.objects.select_for_update()
            .filter(organization=organization, pk__in=[source_service.id, target_service.id])
            .order_by("pk")
        }
        source_service = locked[source_service.id]
        target_service = locked[target_service.id]

        if source_service.is_archived or target_service.is_archived:
            raise ValidationError(
                {"target_service_id": ["Archived services cannot be used in new dependencies."]}
            )

        if ServiceDependency.objects.filter(
            source_service=source_service,
            target_service=target_service,
            status__in=[ServiceDependency.Status.ACTIVE, ServiceDependency.Status.INACTIVE],
        ).exists():
            raise ValidationError(
                {"target_service_id": ["This dependency relationship already exists."]}
            )

        if dependency_path_exists(
            organization_id=organization.id,
            start_service_id=target_service.id,
            target_service_id=source_service.id,
        ):
            raise ValidationError(
                {"target_service_id": ["This dependency would create a circular dependency cycle."]},
                code="dependency_cycle",
            )

        dependency = ServiceDependency(
            source_service=source_service,
            target_service=target_service,
            dependency_type=dependency_type,
            protocol=protocol,
            status=status_value,
            source_mode=ServiceDependency.SourceMode.MANUAL,
            description=description,
            metadata=metadata or {},
            created_by=actor,
        )
        try:
            dependency.save()
        except DjangoValidationError as exc:
            _raise_drf_validation(exc)
        except IntegrityError as exc:
            raise ValidationError(
                {"target_service_id": ["This dependency relationship already exists."]}
            ) from exc

        _record_dependency_history(
            organization=organization,
            dependency=dependency,
            dependency_uuid=dependency.id,
            source_service=source_service,
            target_service=target_service,
            action=ServiceDependencyHistory.Action.CREATED,
            actor=actor,
            summary=f"Created manual {dependency.dependency_type} dependency ({source_service.slug} -> {target_service.slug}).",
            new_state=_snapshot_dependency_state(dependency),
        )

        record_authorization_audit(
            organization=organization,
            actor=actor,
            action="service_dependency.created",
            target_type="service_dependency",
            target_id=dependency.id,
            correlation_id=correlation_id,
            metadata={
                "source_service_id": str(source_service.id),
                "target_service_id": str(target_service.id),
                "dependency_type": dependency.dependency_type,
                "protocol": dependency.protocol,
                "source_mode": dependency.source_mode,
            },
        )
    return dependency


def delete_service_dependency(
    *,
    organization: Organization,
    actor: User,
    service_id: uuid.UUID,
    dependency_id: uuid.UUID,
    correlation_id: str = "",
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> None:
    """Delete a directed ServiceDependency scoped strictly to source service and organization."""
    with transaction.atomic():
        service = (
            Service.objects.select_for_update()
            .filter(organization=organization, pk=service_id)
            .first()
        )
        if service is None:
            raise Http404("Service not found.")

        _require_any_permission(
            actor,
            ("service.update", "dependency.archive"),
            organization,
            resource=service,
            require_operational=True,
            resource_access_policy=resource_access_policy,
        )

        if service.is_archived:
            raise ValidationError(
                {"service": ["Cannot modify dependencies of an archived service."]}
            )

        dependency = (
            ServiceDependency.objects.select_for_update()
            .filter(
                source_service=service,
                source_service__organization=organization,
                target_service__organization=organization,
                pk=dependency_id,
            )
            .first()
        )
        if dependency is None:
            raise Http404("Service dependency not found.")

        target_service = Service.objects.filter(
            organization=organization,
            pk=dependency.target_service_id,
        ).first()
        if target_service is None:
            raise Http404("Service dependency not found.")

        _require_any_permission(
            actor,
            ("service.view", "dependency.view"),
            organization,
            resource=target_service,
            resource_access_policy=resource_access_policy,
        )

        prev_state = _snapshot_dependency_state(dependency)
        dep_uuid = dependency.id
        dep_id_str = str(dep_uuid)
        target_id_str = str(dependency.target_service_id)

        _record_dependency_history(
            organization=organization,
            dependency=None,
            dependency_uuid=dep_uuid,
            source_service=service,
            target_service=target_service,
            action=ServiceDependencyHistory.Action.DELETED,
            actor=actor,
            summary=f"Deleted dependency ({service.slug} -> {target_service.slug}).",
            previous_state=prev_state,
        )
        dependency.delete()

        record_authorization_audit(
            organization=organization,
            actor=actor,
            action="service_dependency.deleted",
            target_type="service_dependency",
            target_id=dep_id_str,
            correlation_id=correlation_id,
            metadata={
                "source_service_id": str(service.id),
                "target_service_id": target_id_str,
            },
        )


def _visible_dependency_services(
    *,
    organization: Organization,
    actor: User,
    permission_code: str = "dependency.view",
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> tuple[list[Service], bool]:
    services = list(
        Service.objects.select_related("owner_team")
        .filter(organization=organization)
        .order_by("name", "-created_at")
    )
    has_org_perm = has_permission(
        actor,
        permission_code,
        organization,
        resource_access_policy=resource_access_policy,
    )
    visible = [
        svc
        for svc in services
        if has_permission(
            actor,
            permission_code,
            organization,
            resource=svc,
            resource_access_policy=resource_access_policy,
        )
    ]
    return visible, has_org_perm


def list_org_dependencies(
    *,
    organization: Organization,
    actor: User,
    service_id: uuid.UUID | None = None,
    direction: str = "all",
    status_filter: str | None = None,
    dependency_type: str | None = None,
    protocol: str | None = None,
    source_mode: str | None = None,
    include_archived: bool = False,
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> list[ServiceDependency]:
    """List organization-wide service dependencies authorized for both endpoints."""
    visible_services, has_org_view = _visible_dependency_services(
        organization=organization,
        actor=actor,
        permission_code="dependency.view",
        resource_access_policy=resource_access_policy,
    )
    if not has_org_view and not visible_services:
        require_permission(
            actor,
            "dependency.view",
            organization,
            resource_access_policy=resource_access_policy,
        )

    visible_map = {svc.id: svc for svc in visible_services}
    if service_id is not None:
        target_svc = Service.objects.filter(organization=organization, pk=service_id).first()
        if target_svc is None:
            raise Http404("Service not found.")
        require_permission(
            actor,
            "dependency.view",
            organization,
            resource=target_svc,
            resource_access_policy=resource_access_policy,
        )

    qs = ServiceDependency.objects.select_related(
        "source_service",
        "target_service",
        "created_by",
        "updated_by",
        "archived_by",
    ).filter(
        source_service__organization=organization,
        target_service__organization=organization,
    )

    if service_id is not None:
        if direction == "outgoing":
            qs = qs.filter(source_service_id=service_id)
        elif direction == "incoming":
            qs = qs.filter(target_service_id=service_id)
        else:
            qs = qs.filter(source_service_id=service_id) | qs.filter(target_service_id=service_id)

    if status_filter:
        qs = qs.filter(status=status_filter)
    elif not include_archived:
        qs = qs.filter(status__in=[ServiceDependency.Status.ACTIVE, ServiceDependency.Status.INACTIVE])

    if dependency_type:
        qs = qs.filter(dependency_type=dependency_type)
    if protocol:
        qs = qs.filter(protocol=protocol)
    if source_mode:
        qs = qs.filter(source_mode=source_mode)

    qs = qs.order_by("source_service__name", "target_service__name", "-created_at")
    return [
        dep
        for dep in qs
        if dep.source_service_id in visible_map and dep.target_service_id in visible_map
    ]


def get_org_dependency_detail(
    *,
    organization: Organization,
    actor: User,
    dependency_id: uuid.UUID,
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> ServiceDependency:
    dep = (
        ServiceDependency.objects.select_related(
            "source_service",
            "target_service",
            "created_by",
            "updated_by",
            "archived_by",
        )
        .filter(
            source_service__organization=organization,
            target_service__organization=organization,
            pk=dependency_id,
        )
        .first()
    )
    if dep is None:
        raise Http404("Service dependency not found.")

    require_permission(
        actor,
        "dependency.view",
        organization,
        resource=dep.source_service,
        resource_access_policy=resource_access_policy,
    )
    require_permission(
        actor,
        "dependency.view",
        organization,
        resource=dep.target_service,
        resource_access_policy=resource_access_policy,
    )
    return dep


def list_dependency_history(
    *,
    organization: Organization,
    actor: User,
    dependency_id: uuid.UUID,
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> list[ServiceDependencyHistory]:
    dep = (
        ServiceDependency.objects.select_related("source_service", "target_service")
        .filter(
            source_service__organization=organization,
            target_service__organization=organization,
            pk=dependency_id,
        )
        .first()
    )
    if dep is not None:
        require_permission(
            actor,
            "dependency.view",
            organization,
            resource=dep.source_service,
            resource_access_policy=resource_access_policy,
        )
        require_permission(
            actor,
            "dependency.view",
            organization,
            resource=dep.target_service,
            resource_access_policy=resource_access_policy,
        )
        return list(
            ServiceDependencyHistory.objects.select_related(
                "actor", "source_service", "target_service"
            )
            .filter(organization=organization, dependency_uuid=dependency_id)
            .order_by("-created_at")
        )

    entries = list(
        ServiceDependencyHistory.objects.select_related(
            "actor", "source_service", "target_service"
        )
        .filter(organization=organization, dependency_uuid=dependency_id)
        .order_by("-created_at")
    )
    if not entries:
        raise Http404("Service dependency not found.")
    latest = entries[0]
    require_permission(
        actor,
        "dependency.view",
        organization,
        resource=latest.source_service,
        resource_access_policy=resource_access_policy,
    )
    require_permission(
        actor,
        "dependency.view",
        organization,
        resource=latest.target_service,
        resource_access_policy=resource_access_policy,
    )
    return entries


def create_org_dependency(
    *,
    organization: Organization,
    actor: User,
    source_service_id: uuid.UUID,
    target_service_id: uuid.UUID,
    dependency_type: str = ServiceDependency.DependencyType.HARD,
    protocol: str = ServiceDependency.Protocol.UNSPECIFIED,
    status_value: str = ServiceDependency.Status.ACTIVE,
    description: str = "",
    metadata: dict[str, Any] | None = None,
    correlation_id: str = "",
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> ServiceDependency:
    """Create a manual org-level dependency strictly enforcing dependency.create & dependency.view."""
    if status_value == ServiceDependency.Status.ARCHIVED:
        raise ValidationError(
            {"status": ["Dependencies cannot be created directly in archived state."]}
        )

    with transaction.atomic():
        Organization.objects.select_for_update().get(pk=organization.pk)

        source_service = Service.objects.filter(
            organization=organization, pk=source_service_id
        ).first()
        if source_service is None:
            raise Http404("Source service not found.")

        require_permission(
            actor,
            "dependency.create",
            organization,
            resource=source_service,
            require_operational=True,
            resource_access_policy=resource_access_policy,
        )

        if source_service_id == target_service_id:
            raise ValidationError(
                {"target_service_id": ["A service cannot depend on itself."]}
            )

        target_service = Service.objects.filter(
            organization=organization, pk=target_service_id
        ).first()
        if target_service is None:
            raise ValidationError(
                {"target_service_id": ["Target service does not exist in this organization."]},
                code="cross_tenant_reference",
            )

        require_permission(
            actor,
            "dependency.view",
            organization,
            resource=target_service,
            resource_access_policy=resource_access_policy,
        )

        locked = {
            svc.id: svc
            for svc in Service.objects.select_for_update()
            .filter(organization=organization, pk__in=[source_service.id, target_service.id])
            .order_by("pk")
        }
        source_service = locked[source_service.id]
        target_service = locked[target_service.id]

        if source_service.is_archived or target_service.is_archived:
            raise ValidationError(
                {"target_service_id": ["Archived services cannot be used in new dependencies."]}
            )

        if ServiceDependency.objects.filter(
            source_service=source_service,
            target_service=target_service,
            status__in=[ServiceDependency.Status.ACTIVE, ServiceDependency.Status.INACTIVE],
        ).exists():
            raise ValidationError(
                {"target_service_id": ["This dependency relationship already exists."]}
            )

        if dependency_path_exists(
            organization_id=organization.id,
            start_service_id=target_service.id,
            target_service_id=source_service.id,
        ):
            raise ValidationError(
                {"target_service_id": ["This dependency would create a circular dependency cycle."]},
                code="dependency_cycle",
            )

        dep = ServiceDependency(
            source_service=source_service,
            target_service=target_service,
            dependency_type=dependency_type,
            protocol=protocol,
            status=status_value,
            source_mode=ServiceDependency.SourceMode.MANUAL,
            description=description,
            metadata=metadata or {},
            created_by=actor,
        )
        try:
            dep.save()
        except DjangoValidationError as exc:
            _raise_drf_validation(exc)
        except IntegrityError as exc:
            raise ValidationError(
                {"target_service_id": ["This dependency relationship already exists."]}
            ) from exc

        _record_dependency_history(
            organization=organization,
            dependency=dep,
            dependency_uuid=dep.id,
            source_service=source_service,
            target_service=target_service,
            action=ServiceDependencyHistory.Action.CREATED,
            actor=actor,
            summary=(
                f"Created {dep.dependency_type} dependency ({source_service.slug} -> {target_service.slug}) "
                f"via {dep.protocol}."
            ),
            new_state=_snapshot_dependency_state(dep),
        )
        record_authorization_audit(
            organization=organization,
            actor=actor,
            action="dependency.created",
            target_type="service_dependency",
            target_id=dep.id,
            correlation_id=correlation_id,
            metadata={
                "source_service_id": str(source_service.id),
                "target_service_id": str(target_service.id),
                "dependency_type": dep.dependency_type,
                "protocol": dep.protocol,
                "status": dep.status,
            },
        )
        return dep


def update_org_dependency(
    *,
    organization: Organization,
    actor: User,
    dependency_id: uuid.UUID,
    data: dict[str, Any],
    correlation_id: str = "",
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> ServiceDependency:
    """Update properties or active/inactive state of a non-archived ServiceDependency."""
    if data.get("status") == ServiceDependency.Status.ARCHIVED:
        raise ValidationError(
            {"status": ["Use the archive endpoint to archive a dependency."]}
        )

    with transaction.atomic():
        Organization.objects.select_for_update().get(pk=organization.pk)
        dep = (
            ServiceDependency.objects.select_for_update(of=("self",))
            .select_related("source_service", "target_service")
            .filter(
                source_service__organization=organization,
                target_service__organization=organization,
                pk=dependency_id,
            )
            .first()
        )
        if dep is None:
            raise Http404("Service dependency not found.")

        require_permission(
            actor,
            "dependency.update",
            organization,
            resource=dep.source_service,
            require_operational=True,
            resource_access_policy=resource_access_policy,
        )
        require_permission(
            actor,
            "dependency.view",
            organization,
            resource=dep.target_service,
            resource_access_policy=resource_access_policy,
        )

        if dep.is_archived:
            raise ValidationError(
                {"status": ["Archived dependencies cannot be modified."]}
            )

        prev_state = _snapshot_dependency_state(dep)
        prev_status = dep.status

        for field in ("dependency_type", "protocol", "description", "metadata", "status"):
            if field in data:
                setattr(dep, field, data[field])

        dep.updated_by = actor
        try:
            dep.save()
        except DjangoValidationError as exc:
            _raise_drf_validation(exc)

        if prev_status != dep.status:
            action = (
                ServiceDependencyHistory.Action.ACTIVATED
                if dep.status == ServiceDependency.Status.ACTIVE
                else ServiceDependencyHistory.Action.DEACTIVATED
            )
            summary = f"Changed dependency status from {prev_status} to {dep.status}."
        else:
            action = ServiceDependencyHistory.Action.UPDATED
            summary = f"Updated dependency configuration ({dep.dependency_type}/{dep.protocol})."

        _record_dependency_history(
            organization=organization,
            dependency=dep,
            dependency_uuid=dep.id,
            source_service=dep.source_service,
            target_service=dep.target_service,
            action=action,
            actor=actor,
            summary=summary,
            previous_state=prev_state,
            new_state=_snapshot_dependency_state(dep),
        )
        record_authorization_audit(
            organization=organization,
            actor=actor,
            action="dependency.updated",
            target_type="service_dependency",
            target_id=dep.id,
            correlation_id=correlation_id,
            metadata={
                "status": dep.status,
                "dependency_type": dep.dependency_type,
                "protocol": dep.protocol,
            },
        )
        return dep


def archive_org_dependency(
    *,
    organization: Organization,
    actor: User,
    dependency_id: uuid.UUID,
    correlation_id: str = "",
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> ServiceDependency:
    """Archive a ServiceDependency while preserving append-only history."""
    with transaction.atomic():
        Organization.objects.select_for_update().get(pk=organization.pk)
        dep = (
            ServiceDependency.objects.select_for_update(of=("self",))
            .select_related("source_service", "target_service")
            .filter(
                source_service__organization=organization,
                target_service__organization=organization,
                pk=dependency_id,
            )
            .first()
        )
        if dep is None:
            raise Http404("Service dependency not found.")

        require_permission(
            actor,
            "dependency.archive",
            organization,
            resource=dep.source_service,
            require_operational=True,
            resource_access_policy=resource_access_policy,
        )
        require_permission(
            actor,
            "dependency.view",
            organization,
            resource=dep.target_service,
            resource_access_policy=resource_access_policy,
        )

        if dep.is_archived:
            raise ValidationError(
                {"status": ["Dependency is already archived."]}
            )

        prev_state = _snapshot_dependency_state(dep)
        dep.status = ServiceDependency.Status.ARCHIVED
        dep.archived_at = timezone.now()
        dep.archived_by = actor
        dep.updated_by = actor
        dep.save()

        _record_dependency_history(
            organization=organization,
            dependency=dep,
            dependency_uuid=dep.id,
            source_service=dep.source_service,
            target_service=dep.target_service,
            action=ServiceDependencyHistory.Action.ARCHIVED,
            actor=actor,
            summary=f"Archived dependency ({dep.source_service.slug} -> {dep.target_service.slug}).",
            previous_state=prev_state,
            new_state=_snapshot_dependency_state(dep),
        )
        record_authorization_audit(
            organization=organization,
            actor=actor,
            action="dependency.archived",
            target_type="service_dependency",
            target_id=dep.id,
            correlation_id=correlation_id,
            metadata={
                "source_service_id": str(dep.source_service_id),
                "target_service_id": str(dep.target_service_id),
            },
        )
        return dep


def get_dependency_topology(
    *,
    organization: Organization,
    actor: User,
    include_archived: bool = False,
    service_id: uuid.UUID | None = None,
    search: str = "",
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> dict[str, Any]:
    """Return RBAC-filtered dependency topology nodes, edges, and honest health metadata."""
    visible_services, has_org_view = _visible_dependency_services(
        organization=organization,
        actor=actor,
        permission_code="dependency.view",
        resource_access_policy=resource_access_policy,
    )
    if not has_org_view and not visible_services:
        require_permission(
            actor,
            "dependency.view",
            organization,
            resource_access_policy=resource_access_policy,
        )

    if not include_archived:
        visible_services = [svc for svc in visible_services if not svc.is_archived]

    if service_id is not None:
        focus = Service.objects.filter(organization=organization, pk=service_id).first()
        if focus is None:
            raise Http404("Service not found.")
        require_permission(
            actor,
            "dependency.view",
            organization,
            resource=focus,
            resource_access_policy=resource_access_policy,
        )

    visible_map = {svc.id: svc for svc in visible_services}
    status_filter = (
        [ServiceDependency.Status.ACTIVE, ServiceDependency.Status.INACTIVE, ServiceDependency.Status.ARCHIVED]
        if include_archived
        else [ServiceDependency.Status.ACTIVE, ServiceDependency.Status.INACTIVE]
    )
    edges = [
        dep
        for dep in ServiceDependency.objects.select_related("source_service", "target_service")
        .filter(
            source_service__organization=organization,
            target_service__organization=organization,
            status__in=status_filter,
        )
        .order_by("source_service__name", "target_service__name")
        if dep.source_service_id in visible_map and dep.target_service_id in visible_map
    ]

    if search.strip():
        needle = search.strip().lower()
        matching_ids = {
            svc.id
            for svc in visible_services
            if needle in svc.name.lower() or needle in svc.slug.lower()
        }
        connected_ids = set(matching_ids)
        for edge in edges:
            if edge.source_service_id in matching_ids or edge.target_service_id in matching_ids:
                connected_ids.add(edge.source_service_id)
                connected_ids.add(edge.target_service_id)
        visible_services = [svc for svc in visible_services if svc.id in connected_ids]
        filtered_ids = {svc.id for svc in visible_services}
        edges = [
            edge
            for edge in edges
            if edge.source_service_id in filtered_ids and edge.target_service_id in filtered_ids
        ]

    health_map = compute_services_health_map(
        organization=organization,
        services=visible_services,
        actor=actor,
        resource_access_policy=resource_access_policy,
    )

    upstream_counts: dict[uuid.UUID, int] = {}
    downstream_counts: dict[uuid.UUID, int] = {}
    for edge in edges:
        if edge.status == ServiceDependency.Status.ACTIVE:
            upstream_counts[edge.source_service_id] = upstream_counts.get(edge.source_service_id, 0) + 1
            downstream_counts[edge.target_service_id] = downstream_counts.get(edge.target_service_id, 0) + 1

    nodes = []
    for svc in visible_services:
        h = health_map[svc.id]
        nodes.append(
            {
                "service_id": str(svc.id),
                "name": svc.name,
                "slug": svc.slug,
                "service_type": svc.service_type,
                "criticality": svc.criticality,
                "lifecycle_status": svc.lifecycle_status,
                "owner_team_name": svc.owner_team.name if svc.owner_team_id else None,
                "health_status": h.health_status,
                "has_monitoring_data": h.has_monitoring_data,
                "health_reasons": h.health_reasons,
                "active_incidents_count": h.active_incidents_count,
                "active_alerts_count": h.active_alerts_count,
                "slo_count": h.slo_count,
                "breaching_slo_count": h.breaching_slo_count,
                "upstream_count": upstream_counts.get(svc.id, 0),
                "downstream_count": downstream_counts.get(svc.id, 0),
            }
        )

    serialized_edges = [
        {
            "id": str(edge.id),
            "source_service_id": str(edge.source_service_id),
            "source_service_name": edge.source_service.name,
            "source_service_slug": edge.source_service.slug,
            "target_service_id": str(edge.target_service_id),
            "target_service_name": edge.target_service.name,
            "target_service_slug": edge.target_service.slug,
            "dependency_type": edge.dependency_type,
            "protocol": edge.protocol,
            "status": edge.status,
            "source_mode": edge.source_mode,
            "description": edge.description,
            "observed_confidence": edge.observed_confidence,
            "last_observed_at": edge.last_observed_at.isoformat() if edge.last_observed_at else None,
        }
        for edge in edges
    ]

    return {
        "focus_service_id": str(service_id) if service_id else None,
        "nodes": nodes,
        "edges": serialized_edges,
        "summary": {
            "total_services": len(nodes),
            "total_edges": len(serialized_edges),
            "active_edges": sum(1 for e in edges if e.status == ServiceDependency.Status.ACTIVE),
            "inactive_edges": sum(1 for e in edges if e.status == ServiceDependency.Status.INACTIVE),
            "manual_edges": sum(1 for e in edges if e.source_mode == ServiceDependency.SourceMode.MANUAL),
            "observed_edges": sum(1 for e in edges if e.source_mode == ServiceDependency.SourceMode.OBSERVED),
            "degraded_services": sum(1 for n in nodes if n["health_status"] == "degraded"),
            "unknown_health_services": sum(1 for n in nodes if n["health_status"] == "unknown"),
        },
    }


def inspect_observed_dependencies(
    *,
    organization: Organization,
    actor: User,
    lookback_days: int = 7,
    min_evidence_count: int = 3,
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> dict[str, Any]:
    """Scan existing ingested telemetry for evidence-backed dependency candidates."""
    visible_services, has_org_view = _visible_dependency_services(
        organization=organization,
        actor=actor,
        permission_code="dependency.view",
        resource_access_policy=resource_access_policy,
    )
    if not has_org_view and not visible_services:
        require_permission(
            actor,
            "dependency.view",
            organization,
            resource_access_policy=resource_access_policy,
        )

    return scan_observed_dependencies(
        organization=organization,
        visible_services=visible_services,
        lookback_days=lookback_days,
        min_evidence_count=min_evidence_count,
    )


def sync_observed_dependencies(
    *,
    organization: Organization,
    actor: User,
    lookback_days: int = 7,
    min_evidence_count: int = 3,
    pairs: list[dict[str, uuid.UUID]] | None = None,
    correlation_id: str = "",
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> dict[str, Any]:
    """Promote telemetry-verified candidates into ServiceDependency records without fabricating edges."""
    if not organization.is_operational:
        raise PermissionDenied(
            detail="Organization is not operational.",
            code="organization_not_operational",
        )

    visible_services, has_org_view = _visible_dependency_services(
        organization=organization,
        actor=actor,
        permission_code="dependency.view",
        resource_access_policy=resource_access_policy,
    )
    if not has_org_view and not visible_services:
        require_permission(
            actor,
            "dependency.create",
            organization,
            require_operational=True,
            resource_access_policy=resource_access_policy,
        )

    with transaction.atomic():
        Organization.objects.select_for_update().get(pk=organization.pk)
        scan_result = scan_observed_dependencies(
            organization=organization,
            visible_services=visible_services,
            lookback_days=lookback_days,
            min_evidence_count=min_evidence_count,
        )
        candidates = scan_result["candidates"]
        cand_by_pair: dict[tuple[str, str], dict[str, Any]] = {
            (c["source_service_id"], c["target_service_id"]): c for c in candidates
        }

        requested_pair_keys: set[tuple[str, str]] | None = None
        if pairs is not None:
            requested_pair_keys = {
                (str(p["source_service_id"]), str(p["target_service_id"])) for p in pairs
            }
            for src_str, tgt_str in requested_pair_keys:
                if (src_str, tgt_str) not in cand_by_pair:
                    raise ValidationError(
                        {
                            "pairs": [
                                f"Pair {src_str} -> {tgt_str} lacks sufficient verified telemetry evidence."
                            ]
                        }
                    )

        target_candidates = (
            [cand_by_pair[k] for k in sorted(requested_pair_keys)]
            if requested_pair_keys is not None
            else candidates
        )

        if not target_candidates and not has_permission(
            actor,
            "dependency.create",
            organization,
            resource_access_policy=resource_access_policy,
        ):
            # Enforce create permission when actor has no create access even if 0 candidates.
            has_any_create = any(
                has_permission(
                    actor,
                    "dependency.create",
                    organization,
                    resource=svc,
                    resource_access_policy=resource_access_policy,
                )
                for svc in visible_services
            )
            if not has_any_create:
                require_permission(
                    actor,
                    "dependency.create",
                    organization,
                    require_operational=True,
                    resource_access_policy=resource_access_policy,
                )

        svc_map = {str(svc.id): svc for svc in visible_services}
        created_deps: list[ServiceDependency] = []
        refreshed_deps: list[ServiceDependency] = []
        skipped_manual: list[dict[str, str]] = []
        skipped_cycle: list[dict[str, str]] = []

        for cand in target_candidates:
            src_svc = svc_map.get(cand["source_service_id"])
            tgt_svc = svc_map.get(cand["target_service_id"])
            if src_svc is None or tgt_svc is None:
                continue

            if requested_pair_keys is not None:
                require_permission(
                    actor,
                    "dependency.create",
                    organization,
                    resource=src_svc,
                    require_operational=True,
                    resource_access_policy=resource_access_policy,
                )
                require_permission(
                    actor,
                    "dependency.view",
                    organization,
                    resource=tgt_svc,
                    resource_access_policy=resource_access_policy,
                )
            elif not has_permission(
                actor,
                "dependency.create",
                organization,
                resource=src_svc,
                resource_access_policy=resource_access_policy,
            ):
                continue

            existing = ServiceDependency.objects.select_for_update().filter(
                source_service=src_svc,
                target_service=tgt_svc,
                status__in=[ServiceDependency.Status.ACTIVE, ServiceDependency.Status.INACTIVE],
            ).first()

            evidence_payload = {
                "sample_count": cand["sample_count"],
                "matched_attribute_keys": cand["matched_attribute_keys"],
                "sample_event_ids": cand["sample_event_ids"],
                "first_seen_at": cand["first_seen_at"],
                "last_seen_at": cand["last_seen_at"],
            }
            observed_at = timezone.now()

            if existing is not None:
                if existing.source_mode == ServiceDependency.SourceMode.MANUAL:
                    skipped_manual.append(
                        {
                            "source_service_id": str(src_svc.id),
                            "target_service_id": str(tgt_svc.id),
                            "reason": "Manual configuration preserved",
                        }
                    )
                    continue

                prev_state = _snapshot_dependency_state(existing)
                existing.observed_confidence = cand["confidence"]
                existing.last_observed_at = observed_at
                existing.evidence_summary = evidence_payload
                if (
                    existing.protocol == ServiceDependency.Protocol.UNSPECIFIED
                    and cand["inferred_protocol"] != ServiceDependency.Protocol.UNSPECIFIED
                ):
                    existing.protocol = cand["inferred_protocol"]
                existing.updated_by = actor
                existing.save()

                _record_dependency_history(
                    organization=organization,
                    dependency=existing,
                    dependency_uuid=existing.id,
                    source_service=src_svc,
                    target_service=tgt_svc,
                    action=ServiceDependencyHistory.Action.OBSERVED_REFRESHED,
                    actor=actor,
                    summary=f"Refreshed observed telemetry evidence ({cand['sample_count']} events).",
                    previous_state=prev_state,
                    new_state=_snapshot_dependency_state(existing),
                )
                refreshed_deps.append(existing)
                continue

            if dependency_path_exists(
                organization_id=organization.id,
                start_service_id=tgt_svc.id,
                target_service_id=src_svc.id,
            ):
                skipped_cycle.append(
                    {
                        "source_service_id": str(src_svc.id),
                        "target_service_id": str(tgt_svc.id),
                        "reason": "Skipped because edge would create a cycle",
                    }
                )
                continue

            dep = ServiceDependency(
                source_service=src_svc,
                target_service=tgt_svc,
                dependency_type=ServiceDependency.DependencyType.HARD,
                protocol=cand["inferred_protocol"],
                status=ServiceDependency.Status.ACTIVE,
                source_mode=ServiceDependency.SourceMode.OBSERVED,
                description="Observed from ingested telemetry attributes.",
                evidence_summary=evidence_payload,
                observed_confidence=cand["confidence"],
                last_observed_at=observed_at,
                created_by=actor,
            )
            dep.save()
            _record_dependency_history(
                organization=organization,
                dependency=dep,
                dependency_uuid=dep.id,
                source_service=src_svc,
                target_service=tgt_svc,
                action=ServiceDependencyHistory.Action.CREATED,
                actor=actor,
                summary=(
                    f"Promoted observed dependency ({src_svc.slug} -> {tgt_svc.slug}) "
                    f"from {cand['sample_count']} telemetry events."
                ),
                new_state=_snapshot_dependency_state(dep),
            )
            created_deps.append(dep)

        if created_deps or refreshed_deps:
            record_authorization_audit(
                organization=organization,
                actor=actor,
                action="dependency.observed_synced",
                target_type="organization",
                target_id=organization.id,
                correlation_id=correlation_id,
                metadata={
                    "created_count": len(created_deps),
                    "refreshed_count": len(refreshed_deps),
                },
            )

        return {
            "telemetry_events_scanned": scan_result["telemetry_events_scanned"],
            "created": created_deps,
            "refreshed": refreshed_deps,
            "skipped_manual": skipped_manual,
            "skipped_cycle": skipped_cycle,
        }


def run_dependency_impact_analysis(
    *,
    organization: Organization,
    actor: User,
    service_id: uuid.UUID | None = None,
    incident_id: uuid.UUID | None = None,
    max_depth: int = 8,
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> dict[str, Any]:
    """Perform multi-hop upstream/downstream impact analysis scoped to authorized resources."""
    incident: Incident | None = None
    if incident_id is not None:
        incident = (
            Incident.objects.select_related("service", "environment")
            .filter(organization=organization, pk=incident_id)
            .first()
        )
        if incident is None:
            raise Http404("Incident not found.")
        require_permission(
            actor,
            "incident.view",
            organization,
            resource=incident.service,
            environment=incident.environment,
            resource_access_policy=resource_access_policy,
        )
        if service_id is not None and service_id != incident.service_id:
            raise ValidationError(
                {"service_id": ["service_id does not match the specified incident's service."]}
            )
        target_service = incident.service
    else:
        if service_id is None:
            raise ValidationError(
                {"service_id": ["Provide service_id or incident_id to run impact analysis."]}
            )
        target_service = (
            Service.objects.select_related("owner_team")
            .filter(organization=organization, pk=service_id)
            .first()
        )
        if target_service is None:
            raise Http404("Service not found.")

    require_permission(
        actor,
        "dependency.analyze",
        organization,
        resource=target_service,
        resource_access_policy=resource_access_policy,
    )

    all_org_services = list(
        Service.objects.select_related("owner_team")
        .filter(organization=organization)
        .order_by("name", "-created_at")
    )
    visible_services = [
        svc
        for svc in all_org_services
        if svc.id == target_service.id
        or has_permission(
            actor,
            "dependency.view",
            organization,
            resource=svc,
            resource_access_policy=resource_access_policy,
        )
        or has_permission(
            actor,
            "dependency.analyze",
            organization,
            resource=svc,
            resource_access_policy=resource_access_policy,
        )
    ]
    visible_ids = {svc.id for svc in visible_services}
    svc_by_id = {svc.id: svc for svc in visible_services}

    active_edges = list(
        ServiceDependency.objects.select_related("source_service", "target_service")
        .filter(
            source_service__organization=organization,
            target_service__organization=organization,
            status=ServiceDependency.Status.ACTIVE,
            source_service_id__in=visible_ids,
            target_service_id__in=visible_ids,
        )
        .order_by("source_service__name", "target_service__name")
    )

    permitted_env_ids_by_svc: dict[uuid.UUID, list[uuid.UUID]] = {sid: [] for sid in visible_ids}
    for env in Environment.objects.filter(service_id__in=visible_ids).select_related("service"):
        svc = svc_by_id.get(env.service_id)
        if svc is not None and has_permission(
            actor,
            "incident.view",
            organization,
            resource=svc,
            environment=env,
            resource_access_policy=resource_access_policy,
        ):
            permitted_env_ids_by_svc[svc.id].append(env.id)

    health_map = compute_services_health_map(
        organization=organization,
        services=visible_services,
        actor=actor,
        resource_access_policy=resource_access_policy,
    )
    return analyze_service_impact(
        organization=organization,
        target_service=target_service,
        visible_services=visible_services,
        visible_active_edges=active_edges,
        health_map=health_map,
        permitted_env_ids_by_svc=permitted_env_ids_by_svc,
        incident=incident,
        max_depth=max_depth,
        actor=actor,
        resource_access_policy=resource_access_policy,
    )

