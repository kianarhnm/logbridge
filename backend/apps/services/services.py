"""Transactional domain services for Service Registry, Environments, and Dependencies."""

from __future__ import annotations

import uuid
from typing import Any

from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import IntegrityError, transaction
from django.http import Http404
from rest_framework.exceptions import ValidationError

from apps.accounts.models import User
from apps.organizations.models import Organization, Team, normalize_organization_slug
from apps.rbac.engine import has_permission, require_permission
from apps.rbac.resource_access import ResourceAccessPolicy
from apps.rbac.services import record_authorization_audit
from apps.services.models import (
    Environment,
    Service,
    ServiceDependency,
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


def list_service_dependencies(
    *,
    organization: Organization,
    actor: User,
    service_id: uuid.UUID,
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> list[ServiceDependency]:
    """List outgoing dependencies (source_service depends on target_service) for a Service."""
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

    dependencies = (
        ServiceDependency.objects.select_related("source_service", "target_service")
        .filter(source_service=service, target_service__organization=organization)
        .order_by("created_at")
    )
    return [
        dep
        for dep in dependencies
        if has_permission(
            actor,
            "service.view",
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
    description: str = "",
    correlation_id: str = "",
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> ServiceDependency:
    """Create a directed ServiceDependency (source -> target) with tenant row lock and cycle prevention."""
    with transaction.atomic():
        # Serialize dependency graph mutations within the tenant organization.
        Organization.objects.select_for_update().get(pk=organization.pk)

        source_service = Service.objects.filter(
            organization=organization,
            pk=source_service_id,
        ).first()
        if source_service is None:
            raise Http404("Service not found.")

        require_permission(
            actor,
            "service.update",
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

        require_permission(
            actor,
            "service.view",
            organization,
            resource=target_service,
            resource_access_policy=resource_access_policy,
        )

        # Deterministic lock order prevents deadlocks across concurrent calls.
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
            description=description,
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

        require_permission(
            actor,
            "service.view",
            organization,
            resource=target_service,
            resource_access_policy=resource_access_policy,
        )

        dep_id_str = str(dependency.id)
        target_id_str = str(dependency.target_service_id)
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
