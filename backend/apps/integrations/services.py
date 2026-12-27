"""Transactional domain services for Phase 5.7 OpenTelemetry Integration & Ingestion.

Design invariants:
- Human management (list, create, update, credentials create/rotate/revoke,
  connection checks) enforces Phase 4–5.3 RBAC (`integration.view`,
  `integration.create`, `integration.update`, `integration.secret.manage`)
  scoped strictly to `(Organization, Service, Environment)`, plus active
  `CanonicalModule.SOFTWARE` module gates.
- Registering an integration never auto-activates monitoring modules.
- Machine OTLP/HTTP ingestion (`/api/v1/otlp/v1/logs` and `/metrics`) uses an
  explicit machine policy distinct from human RBAC, authenticates strictly via
  `Authorization: Bearer <key_id>.<secret>`, and binds telemetry strictly to the
  credential's `(Organization, Service, Environment)`.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from datetime import UTC, datetime
from typing import Any

from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import IntegrityError, transaction
from django.http import Http404
from django.utils import timezone
from rest_framework import status as drf_status
from rest_framework.exceptions import AuthenticationFailed, PermissionDenied, ValidationError

from apps.accounts.models import User
from apps.alerts.services import (
    evaluate_alerts_for_log_event,
    evaluate_alerts_for_metric_series,
)
from apps.collaboration.sanitization import redact_sensitive_text
from apps.integrations.models import (
    IntegrationCheckRun,
    IntegrationCredential,
    IntegrationDefinition,
    ServiceIntegration,
    generate_integration_key_id,
    generate_integration_secret,
    hash_integration_secret,
)
from apps.integrations.otlp import (
    NormalizedOtlpMetricPoint,
    NormalizedOtlpTraceSpan,
    decode_otlp_logs_request,
    decode_otlp_metrics_request,
    decode_otlp_traces_request,
    serialize_otlp_logs_response,
    serialize_otlp_metrics_response,
    serialize_otlp_traces_response,
)
from apps.integrations.validators import (
    DEFAULT_OTEL_ATTRIBUTE_LIMIT,
    OPENTELEMETRY_DEFINITION_CODE,
)
from apps.monitoring.models import OrganizationModule, ServiceMonitoringModule
from apps.monitoring.services import require_effective_service_module
from apps.organizations.models import Organization, OrganizationMembership
from apps.rbac.catalog import CanonicalModule
from apps.rbac.engine import has_permission, require_permission
from apps.rbac.resource_access import ResourceAccessPolicy
from apps.rbac.services import (
    _raise_drf_validation,
    _record_denied_if_active_member,
    record_authorization_audit,
)
from apps.services.models import Environment, Service
from apps.telemetry.models import (
    MAX_METRIC_SERIES_PER_ENVIRONMENT,
    LogEvent,
    MetricPoint,
    MetricSeries,
    RawTelemetryRecord,
    TraceSpan,
)
from apps.telemetry.services import (
    MachineIngestionDecision,
    compute_event_fingerprint,
)

FORBIDDEN_OTLP_QUERY_PARAMS: frozenset[str] = frozenset(
    {
        "key_id",
        "secret",
        "token",
        "api_key",
        "access_token",
        "credential",
        "authorization",
    }
)


def ensure_opentelemetry_definition() -> IntegrationDefinition:
    """Return (creating if absent) the canonical OpenTelemetry OTLP/HTTP definition."""
    definition = IntegrationDefinition.objects.filter(
        code=OPENTELEMETRY_DEFINITION_CODE
    ).first()
    if definition is not None:
        if isinstance(definition.supported_signals, list) and "traces" not in definition.supported_signals:
            definition.supported_signals = list(definition.supported_signals) + ["traces"]
            definition.save(update_fields=["supported_signals", "updated_at"])
        return definition
    try:
        with transaction.atomic():
            return IntegrationDefinition.objects.create(
                code=OPENTELEMETRY_DEFINITION_CODE,
                name="OpenTelemetry (OTLP/HTTP)",
                monitoring_module=CanonicalModule.SOFTWARE,
                protocol=IntegrationDefinition.Protocol.OTLP_HTTP,
                supported_signals=["logs", "metrics", "traces"],
                is_active=True,
                description=(
                    "Standard OpenTelemetry Collector / SDK ingestion over OTLP/HTTP "
                    "(application logs, metrics, and traces) scoped per Service and Environment."
                ),
            )
    except IntegrityError:
        return IntegrationDefinition.objects.get(code=OPENTELEMETRY_DEFINITION_CODE)


# ---------------------------------------------------------------------------
# Human RBAC Integration Management Services
# ---------------------------------------------------------------------------


def _resolve_scope(
    *,
    organization: Organization,
    service_id: uuid.UUID,
    environment_id: uuid.UUID,
) -> tuple[Service, Environment]:
    service = Service.objects.filter(organization=organization, pk=service_id).first()
    if service is None:
        raise Http404("Service not found.")
    environment = (
        Environment.objects.select_related("service")
        .filter(pk=environment_id, service__organization=organization)
        .first()
    )
    if environment is None:
        raise Http404("Environment not found.")
    if environment.service_id != service.id:
        raise ValidationError(
            {"environment_id": ["Environment does not belong to the specified service."]},
            code="environment_service_mismatch",
        )
    return service, environment


def _assert_any_integration_view_permission(
    *,
    actor: User,
    organization: Organization,
    filter_service: Service | None,
    filter_env: Environment | None,
    resource_access_policy: ResourceAccessPolicy | None,
) -> None:
    if filter_env is not None:
        require_permission(
            actor,
            "integration.view",
            organization,
            resource=filter_env.service,
            environment=filter_env,
            resource_access_policy=resource_access_policy,
        )
        return

    if filter_service is not None:
        service_envs = list(Environment.objects.filter(service=filter_service))
        allowed_any = has_permission(
            actor,
            "integration.view",
            organization,
            resource=filter_service,
            resource_access_policy=resource_access_policy,
        ) or any(
            has_permission(
                actor,
                "integration.view",
                organization,
                resource=filter_service,
                environment=env,
                resource_access_policy=resource_access_policy,
            )
            for env in service_envs
        )
        if not allowed_any:
            raise PermissionDenied(
                detail="Missing required permission 'integration.view'.",
                code="permission_denied",
            )
        return

    allowed_any = has_permission(
        actor,
        "integration.view",
        organization,
        resource_access_policy=resource_access_policy,
    ) or any(
        has_permission(
            actor,
            "integration.view",
            organization,
            resource=env.service,
            environment=env,
            resource_access_policy=resource_access_policy,
        )
        for env in Environment.objects.select_related("service").filter(
            service__organization=organization
        )
    )
    if not allowed_any:
        raise PermissionDenied(
            detail="Missing required permission 'integration.view'.",
            code="permission_denied",
        )


def list_service_integrations(
    *,
    organization: Organization,
    actor: User,
    service_id: uuid.UUID | None = None,
    environment_id: uuid.UUID | None = None,
    status_filter: str | None = None,
    definition_code: str | None = None,
    include_archived: bool = False,
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> list[ServiceIntegration]:
    """List ServiceIntegration configurations authorized for actor inside organization."""
    membership = OrganizationMembership.objects.filter(
        organization=organization,
        user=actor,
        status=OrganizationMembership.Status.ACTIVE,
    ).first()
    if membership is None:
        raise Http404("Organization not found.")

    filter_service: Service | None = None
    filter_env: Environment | None = None
    if service_id is not None:
        filter_service = Service.objects.filter(organization=organization, pk=service_id).first()
        if filter_service is None:
            raise Http404("Service not found.")

    if environment_id is not None:
        filter_env = (
            Environment.objects.select_related("service")
            .filter(pk=environment_id, service__organization=organization)
            .first()
        )
        if filter_env is None:
            raise Http404("Environment not found.")
        if filter_service is not None and filter_env.service_id != filter_service.id:
            raise ValidationError(
                {"environment_id": ["Environment does not belong to the specified service."]},
                code="environment_service_mismatch",
            )
        if filter_service is None:
            filter_service = filter_env.service

    qs = (
        ServiceIntegration.objects.select_related("service", "environment", "definition")
        .filter(organization=organization)
        .order_by("-created_at")
    )
    if filter_service is not None:
        qs = qs.filter(service=filter_service)
    if filter_env is not None:
        qs = qs.filter(environment=filter_env)
    if status_filter:
        norm_status = status_filter.strip().lower()
        if norm_status not in ServiceIntegration.Status.values:
            raise ValidationError({"status": [f"Unsupported integration status '{status_filter}'."]})
        qs = qs.filter(status=norm_status)
    elif not include_archived:
        qs = qs.exclude(status=ServiceIntegration.Status.ARCHIVED)
    if definition_code:
        qs = qs.filter(definition__code=definition_code.strip().lower())

    integrations = list(qs)
    visible = [
        item
        for item in integrations
        if has_permission(
            actor,
            "integration.view",
            organization,
            resource=item.service,
            environment=item.environment,
            resource_access_policy=resource_access_policy,
        )
    ]

    if not visible:
        _assert_any_integration_view_permission(
            actor=actor,
            organization=organization,
            filter_service=filter_service,
            filter_env=filter_env,
            resource_access_policy=resource_access_policy,
        )

    return visible


def assert_can_create_opentelemetry_integration(
    *,
    organization: Organization,
    actor: User,
    service_id: uuid.UUID,
    environment_id: uuid.UUID,
    create_credential: bool = False,
    correlation_id: str = "",
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> tuple[Service, Environment]:
    """Enforce tenant resolution and RBAC prior to full payload validation."""
    service, environment = _resolve_scope(
        organization=organization,
        service_id=service_id,
        environment_id=environment_id,
    )
    try:
        require_permission(
            actor,
            "integration.create",
            organization,
            resource=service,
            environment=environment,
            require_operational=True,
            resource_access_policy=resource_access_policy,
        )
        if create_credential:
            require_permission(
                actor,
                "integration.secret.manage",
                organization,
                resource=service,
                environment=environment,
                require_operational=True,
                resource_access_policy=resource_access_policy,
            )
    except PermissionDenied as exc:
        _record_denied_if_active_member(
            organization=organization,
            actor=actor,
            action="integration.create_denied",
            target_type="environment",
            target_id=environment.id,
            correlation_id=correlation_id,
            exc=exc,
            extra_metadata={"service_id": str(service.id)},
        )
        raise
    return service, environment


def create_opentelemetry_integration(
    *,
    organization: Organization,
    actor: User,
    service_id: uuid.UUID,
    environment_id: uuid.UUID,
    name: str = "OpenTelemetry OTLP/HTTP",
    config: dict[str, Any] | None = None,
    create_credential: bool = False,
    credential_name: str = "default-otlp-key",
    expires_at: datetime | None = None,
    correlation_id: str = "",
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> tuple[ServiceIntegration, IntegrationCredential | None, str | None]:
    """Register an OpenTelemetry integration for `(Service, Environment)` after SOFTWARE module gate."""
    try:
        with transaction.atomic():
            # Canonical lock order: Organization -> Service -> Environment
            Organization.objects.select_for_update().get(pk=organization.pk)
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
                .filter(pk=environment_id, service__organization=organization)
                .first()
            )
            if environment is None:
                raise Http404("Environment not found.")
            if environment.service_id != service.id:
                raise ValidationError(
                    {"environment_id": ["Environment does not belong to the specified service."]},
                    code="environment_service_mismatch",
                )

            actor_membership = require_permission(
                actor,
                "integration.create",
                organization,
                resource=service,
                environment=environment,
                require_operational=True,
                resource_access_policy=resource_access_policy,
            )
            if create_credential:
                require_permission(
                    actor,
                    "integration.secret.manage",
                    organization,
                    resource=service,
                    environment=environment,
                    require_operational=True,
                    resource_access_policy=resource_access_policy,
                )

            if service.is_archived:
                raise ValidationError(
                    {"service_id": ["Cannot configure integrations on an archived service."]},
                    code="service_archived",
                )
            if environment.is_archived:
                raise ValidationError(
                    {"environment_id": ["Cannot configure integrations on an archived environment."]},
                    code="environment_archived",
                )

            # Requires active OrganizationModule(software) + active ServiceMonitoringModule(software)
            require_effective_service_module(
                service=service,
                module_code=CanonicalModule.SOFTWARE,
            )

            definition = ensure_opentelemetry_definition()
            if not definition.is_active:
                raise ValidationError(
                    {"definition": ["OpenTelemetry integration definition is currently inactive."]},
                    code="integration_definition_inactive",
                )

            integration = ServiceIntegration(
                organization=organization,
                service=service,
                environment=environment,
                definition=definition,
                monitoring_module=CanonicalModule.SOFTWARE,
                name=name,
                status=ServiceIntegration.Status.ACTIVE,
                config=config if config is not None else {},
                config_version=1,
                created_by=actor,
                created_by_membership=actor_membership,
                updated_by=actor,
                updated_by_membership=actor_membership,
            )
            try:
                integration.full_clean()
            except DjangoValidationError as exc:
                _raise_drf_validation(exc)

            try:
                with transaction.atomic():
                    integration.save()
            except IntegrityError as exc:
                raise ValidationError(
                    {
                        "environment_id": [
                            "An OpenTelemetry integration already exists for this service and environment."
                        ]
                    },
                    code="duplicate_integration",
                ) from exc

            created_cred: IntegrationCredential | None = None
            raw_secret: str | None = None
            if create_credential:
                if expires_at is not None and expires_at <= timezone.now():
                    raise ValidationError(
                        {"expires_at": ["Credential expiration must be in the future."]}
                    )
                raw_secret = generate_integration_secret()
                created_cred = IntegrationCredential(
                    organization=organization,
                    integration=integration,
                    service=service,
                    environment=environment,
                    name=credential_name,
                    key_id=generate_integration_key_id(),
                    secret_hash=hash_integration_secret(raw_secret),
                    status=IntegrationCredential.Status.ACTIVE,
                    expires_at=expires_at,
                    created_by=actor,
                    created_by_membership=actor_membership,
                )
                try:
                    created_cred.full_clean()
                except DjangoValidationError as exc:
                    _raise_drf_validation(exc)
                created_cred.save()

            record_authorization_audit(
                organization=organization,
                actor=actor,
                action="integration.created",
                target_type="service_integration",
                target_id=integration.id,
                correlation_id=correlation_id,
                metadata={
                    "definition_code": definition.code,
                    "service_id": str(service.id),
                    "environment_id": str(environment.id),
                    "credential_created": bool(created_cred),
                    "credential_id": str(created_cred.id) if created_cred else None,
                },
            )
            return integration, created_cred, raw_secret
    except PermissionDenied as exc:
        _record_denied_if_active_member(
            organization=organization,
            actor=actor,
            action="integration.create_denied",
            target_type="environment",
            target_id=environment_id,
            correlation_id=correlation_id,
            exc=exc,
            extra_metadata={"service_id": str(service_id)},
        )
        raise


def get_service_integration(
    *,
    organization: Organization,
    actor: User,
    integration_id: uuid.UUID,
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> ServiceIntegration:
    """Retrieve a single ServiceIntegration inside organization after integration.view check."""
    integration = (
        ServiceIntegration.objects.select_related("service", "environment", "definition")
        .filter(organization=organization, pk=integration_id)
        .first()
    )
    if integration is None:
        raise Http404("Integration not found.")

    require_permission(
        actor,
        "integration.view",
        organization,
        resource=integration.service,
        environment=integration.environment,
        resource_access_policy=resource_access_policy,
    )
    return integration


def assert_can_update_service_integration(
    *,
    organization: Organization,
    actor: User,
    integration_id: uuid.UUID,
    correlation_id: str = "",
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> ServiceIntegration:
    """Enforce integration.update before validating PATCH payload."""
    integration = (
        ServiceIntegration.objects.select_related("service", "environment", "definition")
        .filter(organization=organization, pk=integration_id)
        .first()
    )
    if integration is None:
        raise Http404("Integration not found.")
    try:
        require_permission(
            actor,
            "integration.update",
            organization,
            resource=integration.service,
            environment=integration.environment,
            require_operational=True,
            resource_access_policy=resource_access_policy,
        )
    except PermissionDenied as exc:
        _record_denied_if_active_member(
            organization=organization,
            actor=actor,
            action="integration.update_denied",
            target_type="service_integration",
            target_id=integration.id,
            correlation_id=correlation_id,
            exc=exc,
        )
        raise
    return integration


def update_service_integration(
    *,
    organization: Organization,
    actor: User,
    integration_id: uuid.UUID,
    data: dict[str, Any],
    correlation_id: str = "",
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> ServiceIntegration:
    """Update a ServiceIntegration name, status (active/disabled), or config cleanly."""
    try:
        with transaction.atomic():
            Organization.objects.select_for_update().get(pk=organization.pk)
            integration = (
                ServiceIntegration.objects.select_for_update()
                .select_related("service", "environment", "definition")
                .filter(organization=organization, pk=integration_id)
                .first()
            )
            if integration is None:
                raise Http404("Integration not found.")

            Service.objects.select_for_update().get(pk=integration.service_id)
            Environment.objects.select_for_update().get(pk=integration.environment_id)

            actor_membership = require_permission(
                actor,
                "integration.update",
                organization,
                resource=integration.service,
                environment=integration.environment,
                require_operational=True,
                resource_access_policy=resource_access_policy,
            )

            if integration.status == ServiceIntegration.Status.ARCHIVED:
                raise ValidationError(
                    {"status": ["Archived integrations cannot be modified."]},
                    code="integration_archived",
                )
            if integration.service.is_archived:
                raise ValidationError(
                    {"service": ["Integrations on an archived service cannot be modified."]},
                    code="service_archived",
                )
            if integration.environment.is_archived:
                raise ValidationError(
                    {"environment": ["Integrations on an archived environment cannot be modified."]},
                    code="environment_archived",
                )

            if "name" in data:
                integration.name = data["name"]
            if "status" in data:
                requested_status = (data["status"] or "").strip().lower()
                if requested_status not in {
                    ServiceIntegration.Status.ACTIVE,
                    ServiceIntegration.Status.DISABLED,
                }:
                    raise ValidationError(
                        {"status": ["Integration status can only be set to 'active' or 'disabled'."]}
                    )
                if requested_status == ServiceIntegration.Status.ACTIVE:
                    require_effective_service_module(
                        service=integration.service,
                        module_code=CanonicalModule.SOFTWARE,
                    )
                integration.status = requested_status
            if "config" in data:
                merged = dict(integration.config or {})
                merged.update(data["config"] or {})
                integration.config = merged
                integration.config_version += 1

            integration.updated_by = actor
            integration.updated_by_membership = actor_membership
            try:
                integration.full_clean()
            except DjangoValidationError as exc:
                _raise_drf_validation(exc)
            integration.save()

            record_authorization_audit(
                organization=organization,
                actor=actor,
                action="integration.updated",
                target_type="service_integration",
                target_id=integration.id,
                correlation_id=correlation_id,
                metadata={
                    "status": integration.status,
                    "config_version": integration.config_version,
                    "service_id": str(integration.service_id),
                    "environment_id": str(integration.environment_id),
                },
            )
            return integration
    except PermissionDenied as exc:
        _record_denied_if_active_member(
            organization=organization,
            actor=actor,
            action="integration.update_denied",
            target_type="service_integration",
            target_id=integration_id,
            correlation_id=correlation_id,
            exc=exc,
        )
        raise


def list_integration_credentials(
    *,
    organization: Organization,
    actor: User,
    integration_id: uuid.UUID,
    include_inactive: bool = False,
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> list[IntegrationCredential]:
    """List credential metadata (never secrets) for an integration."""
    integration = get_service_integration(
        organization=organization,
        actor=actor,
        integration_id=integration_id,
        resource_access_policy=resource_access_policy,
    )
    qs = IntegrationCredential.objects.filter(
        organization=organization,
        integration=integration,
    ).order_by("-created_at")
    if not include_inactive:
        qs = qs.filter(status=IntegrationCredential.Status.ACTIVE, revoked_at__isnull=True)
    return list(qs)


def create_integration_credential(
    *,
    organization: Organization,
    actor: User,
    integration_id: uuid.UUID,
    name: str,
    expires_at: datetime | None = None,
    correlation_id: str = "",
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> tuple[IntegrationCredential, str]:
    """Issue a new OTLP credential for an integration, returning `(credential, raw_secret)`."""
    try:
        with transaction.atomic():
            Organization.objects.select_for_update().get(pk=organization.pk)
            integration = (
                ServiceIntegration.objects.select_for_update()
                .select_related("service", "environment")
                .filter(organization=organization, pk=integration_id)
                .first()
            )
            if integration is None:
                raise Http404("Integration not found.")

            Service.objects.select_for_update().get(pk=integration.service_id)
            Environment.objects.select_for_update().get(pk=integration.environment_id)

            actor_membership = require_permission(
                actor,
                "integration.secret.manage",
                organization,
                resource=integration.service,
                environment=integration.environment,
                require_operational=True,
                resource_access_policy=resource_access_policy,
            )

            if integration.status == ServiceIntegration.Status.ARCHIVED:
                raise ValidationError(
                    {"status": ["Cannot issue credentials for an archived integration."]},
                    code="integration_archived",
                )
            if integration.service.is_archived:
                raise ValidationError(
                    {"service": ["Cannot issue credentials for an archived service."]},
                    code="service_archived",
                )
            if integration.environment.is_archived:
                raise ValidationError(
                    {"environment": ["Cannot issue credentials for an archived environment."]},
                    code="environment_archived",
                )
            require_effective_service_module(
                service=integration.service,
                module_code=CanonicalModule.SOFTWARE,
            )
            if expires_at is not None and expires_at <= timezone.now():
                raise ValidationError(
                    {"expires_at": ["Credential expiration must be in the future."]}
                )

            raw_secret = generate_integration_secret()
            credential = IntegrationCredential(
                organization=organization,
                integration=integration,
                service=integration.service,
                environment=integration.environment,
                name=name,
                key_id=generate_integration_key_id(),
                secret_hash=hash_integration_secret(raw_secret),
                status=IntegrationCredential.Status.ACTIVE,
                expires_at=expires_at,
                created_by=actor,
                created_by_membership=actor_membership,
            )
            try:
                credential.full_clean()
            except DjangoValidationError as exc:
                _raise_drf_validation(exc)

            try:
                with transaction.atomic():
                    credential.save()
            except IntegrityError as exc:
                raise ValidationError(
                    {"name": ["An active credential with this name already exists on this integration."]}
                ) from exc

            record_authorization_audit(
                organization=organization,
                actor=actor,
                action="integration_credential.created",
                target_type="integration_credential",
                target_id=credential.id,
                correlation_id=correlation_id,
                metadata={
                    "integration_id": str(integration.id),
                    "key_id": credential.key_id,
                    "service_id": str(integration.service_id),
                    "environment_id": str(integration.environment_id),
                },
            )
            return credential, raw_secret
    except PermissionDenied as exc:
        _record_denied_if_active_member(
            organization=organization,
            actor=actor,
            action="integration_credential.create_denied",
            target_type="service_integration",
            target_id=integration_id,
            correlation_id=correlation_id,
            exc=exc,
        )
        raise


def rotate_integration_credential(
    *,
    organization: Organization,
    actor: User,
    integration_id: uuid.UUID,
    credential_id: uuid.UUID,
    expires_at: datetime | None = None,
    correlation_id: str = "",
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> tuple[IntegrationCredential, str]:
    """Atomically rotate an active IntegrationCredential and issue a one-time secret."""
    try:
        with transaction.atomic():
            Organization.objects.select_for_update().get(pk=organization.pk)
            integration = (
                ServiceIntegration.objects.select_for_update()
                .select_related("service", "environment")
                .filter(organization=organization, pk=integration_id)
                .first()
            )
            if integration is None:
                raise Http404("Integration not found.")

            existing = (
                IntegrationCredential.objects.select_for_update()
                .filter(organization=organization, integration=integration, pk=credential_id)
                .first()
            )
            if existing is None:
                raise Http404("Integration credential not found.")

            Service.objects.select_for_update().get(pk=integration.service_id)
            Environment.objects.select_for_update().get(pk=integration.environment_id)

            actor_membership = require_permission(
                actor,
                "integration.secret.manage",
                organization,
                resource=integration.service,
                environment=integration.environment,
                require_operational=True,
                resource_access_policy=resource_access_policy,
            )

            if existing.status != IntegrationCredential.Status.ACTIVE or existing.revoked_at is not None:
                raise ValidationError(
                    {"status": [f"Only unrevoked active credentials can be rotated (current: '{existing.status}')."]}
                )
            if integration.status == ServiceIntegration.Status.ARCHIVED:
                raise ValidationError(
                    {"status": ["Cannot rotate credentials for an archived integration."]},
                    code="integration_archived",
                )
            if integration.service.is_archived:
                raise ValidationError(
                    {"service": ["Cannot rotate credentials for an archived service."]},
                    code="service_archived",
                )
            if integration.environment.is_archived:
                raise ValidationError(
                    {"environment": ["Cannot rotate credentials for an archived environment."]},
                    code="environment_archived",
                )
            if expires_at is not None and expires_at <= timezone.now():
                raise ValidationError(
                    {"expires_at": ["Credential expiration must be in the future."]}
                )

            now = timezone.now()
            existing.status = IntegrationCredential.Status.ROTATED
            existing.revoked_at = now
            existing.revoked_by = actor
            existing.revoked_by_membership = actor_membership
            try:
                existing.full_clean()
            except DjangoValidationError as exc:
                _raise_drf_validation(exc)
            existing.save(
                update_fields=[
                    "status",
                    "revoked_at",
                    "revoked_by",
                    "revoked_by_membership",
                    "updated_at",
                ]
            )

            raw_secret = generate_integration_secret()
            rotated = IntegrationCredential(
                organization=organization,
                integration=integration,
                service=integration.service,
                environment=integration.environment,
                name=existing.name,
                key_id=generate_integration_key_id(),
                secret_hash=hash_integration_secret(raw_secret),
                status=IntegrationCredential.Status.ACTIVE,
                expires_at=expires_at if expires_at is not None else existing.expires_at,
                created_by=actor,
                created_by_membership=actor_membership,
                rotated_from=existing,
            )
            try:
                rotated.full_clean()
            except DjangoValidationError as exc:
                _raise_drf_validation(exc)
            rotated.save()

            record_authorization_audit(
                organization=organization,
                actor=actor,
                action="integration_credential.rotated",
                target_type="integration_credential",
                target_id=rotated.id,
                correlation_id=correlation_id,
                metadata={
                    "integration_id": str(integration.id),
                    "previous_credential_id": str(existing.id),
                    "previous_key_id": existing.key_id,
                    "new_key_id": rotated.key_id,
                },
            )
            return rotated, raw_secret
    except PermissionDenied as exc:
        _record_denied_if_active_member(
            organization=organization,
            actor=actor,
            action="integration_credential.rotate_denied",
            target_type="integration_credential",
            target_id=credential_id,
            correlation_id=correlation_id,
            exc=exc,
        )
        raise


def revoke_integration_credential(
    *,
    organization: Organization,
    actor: User,
    integration_id: uuid.UUID,
    credential_id: uuid.UUID,
    correlation_id: str = "",
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> IntegrationCredential:
    """Revoke an IntegrationCredential immediately while preserving historical records."""
    try:
        with transaction.atomic():
            Organization.objects.select_for_update().get(pk=organization.pk)
            integration = (
                ServiceIntegration.objects.select_for_update()
                .select_related("service", "environment")
                .filter(organization=organization, pk=integration_id)
                .first()
            )
            if integration is None:
                raise Http404("Integration not found.")

            credential = (
                IntegrationCredential.objects.select_for_update()
                .filter(organization=organization, integration=integration, pk=credential_id)
                .first()
            )
            if credential is None:
                raise Http404("Integration credential not found.")

            actor_membership = require_permission(
                actor,
                "integration.secret.manage",
                organization,
                resource=integration.service,
                environment=integration.environment,
                require_operational=True,
                resource_access_policy=resource_access_policy,
            )

            if credential.status != IntegrationCredential.Status.ACTIVE or credential.revoked_at is not None:
                raise ValidationError(
                    {"status": [f"Integration credential is already '{credential.status}'."]}
                )

            credential.status = IntegrationCredential.Status.REVOKED
            credential.revoked_at = timezone.now()
            credential.revoked_by = actor
            credential.revoked_by_membership = actor_membership
            try:
                credential.full_clean()
            except DjangoValidationError as exc:
                _raise_drf_validation(exc)
            credential.save(
                update_fields=[
                    "status",
                    "revoked_at",
                    "revoked_by",
                    "revoked_by_membership",
                    "updated_at",
                ]
            )

            record_authorization_audit(
                organization=organization,
                actor=actor,
                action="integration_credential.revoked",
                target_type="integration_credential",
                target_id=credential.id,
                correlation_id=correlation_id,
                metadata={
                    "integration_id": str(integration.id),
                    "key_id": credential.key_id,
                },
            )
            return credential
    except PermissionDenied as exc:
        _record_denied_if_active_member(
            organization=organization,
            actor=actor,
            action="integration_credential.revoke_denied",
            target_type="integration_credential",
            target_id=credential_id,
            correlation_id=correlation_id,
            exc=exc,
        )
        raise


def delete_service_integration(
    *,
    organization: Organization,
    actor: User,
    integration_id: uuid.UUID,
    correlation_id: str = "",
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> ServiceIntegration:
    """Soft-archive a ServiceIntegration and revoke all active OTLP credentials atomically."""
    try:
        with transaction.atomic():
            Organization.objects.select_for_update().get(pk=organization.pk)
            integration = (
                ServiceIntegration.objects.select_for_update()
                .select_related("service", "environment", "definition")
                .filter(organization=organization, pk=integration_id)
                .first()
            )
            if integration is None:
                raise Http404("Integration not found.")

            Service.objects.select_for_update().get(pk=integration.service_id)
            Environment.objects.select_for_update().get(pk=integration.environment_id)

            actor_membership = require_permission(
                actor,
                "integration.delete",
                organization,
                resource=integration.service,
                environment=integration.environment,
                require_operational=True,
                resource_access_policy=resource_access_policy,
            )

            if integration.status == ServiceIntegration.Status.ARCHIVED:
                raise ValidationError(
                    {"status": ["Integration is already archived."]},
                    code="integration_already_archived",
                )

            now = timezone.now()
            active_credentials = list(
                IntegrationCredential.objects.select_for_update().filter(
                    organization=organization,
                    integration=integration,
                    status=IntegrationCredential.Status.ACTIVE,
                    revoked_at__isnull=True,
                )
            )
            for cred in active_credentials:
                cred.status = IntegrationCredential.Status.REVOKED
                cred.revoked_at = now
                cred.revoked_by = actor
                cred.revoked_by_membership = actor_membership
                cred.save(
                    update_fields=[
                        "status",
                        "revoked_at",
                        "revoked_by",
                        "revoked_by_membership",
                        "updated_at",
                    ]
                )

            integration.status = ServiceIntegration.Status.ARCHIVED
            integration.updated_by = actor
            integration.updated_by_membership = actor_membership
            integration.save(
                update_fields=[
                    "status",
                    "updated_by",
                    "updated_by_membership",
                    "updated_at",
                ]
            )

            record_authorization_audit(
                organization=organization,
                actor=actor,
                action="integration.deleted",
                target_type="service_integration",
                target_id=integration.id,
                correlation_id=correlation_id,
                metadata={
                    "definition_code": integration.definition.code,
                    "service_id": str(integration.service_id),
                    "environment_id": str(integration.environment_id),
                    "revoked_credential_count": len(active_credentials),
                },
            )
            return integration
    except PermissionDenied as exc:
        _record_denied_if_active_member(
            organization=organization,
            actor=actor,
            action="integration.delete_denied",
            target_type="service_integration",
            target_id=integration_id,
            correlation_id=correlation_id,
            exc=exc,
        )
        raise


def restore_service_integration(
    *,
    organization: Organization,
    actor: User,
    integration_id: uuid.UUID,
    target_status: str = ServiceIntegration.Status.DISABLED,
    correlation_id: str = "",
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> ServiceIntegration:
    """Restore an archived ServiceIntegration if no active duplicate occupies its scope.

    Previously revoked credentials remain revoked; operators must issue new credentials
    explicitly before telemetry ingestion resumes.
    """
    try:
        with transaction.atomic():
            Organization.objects.select_for_update().get(pk=organization.pk)
            integration = (
                ServiceIntegration.objects.select_for_update()
                .select_related("service", "environment", "definition")
                .filter(organization=organization, pk=integration_id)
                .first()
            )
            if integration is None:
                raise Http404("Integration not found.")

            Service.objects.select_for_update().get(pk=integration.service_id)
            Environment.objects.select_for_update().get(pk=integration.environment_id)

            actor_membership = require_permission(
                actor,
                "integration.update",
                organization,
                resource=integration.service,
                environment=integration.environment,
                require_operational=True,
                resource_access_policy=resource_access_policy,
            )

            if integration.status != ServiceIntegration.Status.ARCHIVED:
                raise ValidationError(
                    {"status": ["Only archived integrations can be restored."]},
                    code="integration_not_archived",
                )

            normalized_target = (target_status or ServiceIntegration.Status.DISABLED).strip().lower()
            if normalized_target not in {
                ServiceIntegration.Status.DISABLED,
                ServiceIntegration.Status.ACTIVE,
            }:
                raise ValidationError(
                    {"status": ["Restored integration status must be 'disabled' or 'active'."]}
                )

            if integration.service.is_archived:
                raise ValidationError(
                    {"service": ["Cannot restore an integration on an archived service."]},
                    code="service_archived",
                )
            if integration.environment.is_archived:
                raise ValidationError(
                    {"environment": ["Cannot restore an integration on an archived environment."]},
                    code="environment_archived",
                )
            if not integration.definition.is_active:
                raise ValidationError(
                    {"definition": ["Integration definition is currently inactive."]},
                    code="integration_definition_inactive",
                )

            require_effective_service_module(
                service=integration.service,
                module_code=CanonicalModule.SOFTWARE,
            )

            conflict_exists = (
                ServiceIntegration.objects.filter(
                    organization=organization,
                    service=integration.service,
                    environment=integration.environment,
                    definition=integration.definition,
                )
                .exclude(pk=integration.pk)
                .exclude(status=ServiceIntegration.Status.ARCHIVED)
                .exists()
            )
            if conflict_exists:
                raise ValidationError(
                    {
                        "environment_id": [
                            "A non-archived integration already exists for this service and environment."
                        ]
                    },
                    code="duplicate_integration",
                )

            integration.status = normalized_target
            integration.updated_by = actor
            integration.updated_by_membership = actor_membership
            try:
                integration.full_clean()
            except DjangoValidationError as exc:
                _raise_drf_validation(exc)

            try:
                with transaction.atomic():
                    integration.save(
                        update_fields=[
                            "status",
                            "updated_by",
                            "updated_by_membership",
                            "updated_at",
                        ]
                    )
            except IntegrityError as exc:
                raise ValidationError(
                    {
                        "environment_id": [
                            "A non-archived integration already exists for this service and environment."
                        ]
                    },
                    code="duplicate_integration",
                ) from exc

            record_authorization_audit(
                organization=organization,
                actor=actor,
                action="integration.restored",
                target_type="service_integration",
                target_id=integration.id,
                correlation_id=correlation_id,
                metadata={
                    "definition_code": integration.definition.code,
                    "restored_status": integration.status,
                    "service_id": str(integration.service_id),
                    "environment_id": str(integration.environment_id),
                },
            )
            return integration
    except PermissionDenied as exc:
        _record_denied_if_active_member(
            organization=organization,
            actor=actor,
            action="integration.restore_denied",
            target_type="service_integration",
            target_id=integration_id,
            correlation_id=correlation_id,
            exc=exc,
        )
        raise



def list_integration_checks(
    *,
    organization: Organization,
    actor: User,
    integration_id: uuid.UUID,
    limit: int = 50,
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> list[IntegrationCheckRun]:
    """List health/connection check runs for an authorized ServiceIntegration."""
    integration = get_service_integration(
        organization=organization,
        actor=actor,
        integration_id=integration_id,
        resource_access_policy=resource_access_policy,
    )
    bounded = max(1, min(int(limit), 200))
    return list(
        IntegrationCheckRun.objects.filter(
            organization=organization,
            integration=integration,
        ).order_by("-started_at", "-created_at")[:bounded]
    )


def run_integration_connection_check(
    *,
    organization: Organization,
    actor: User,
    integration_id: uuid.UUID,
    correlation_id: str = "",
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> IntegrationCheckRun:
    """Execute a genuine readiness & health diagnostic check and record IntegrationCheckRun."""
    try:
        with transaction.atomic():
            Organization.objects.select_for_update().get(pk=organization.pk)
            integration = (
                ServiceIntegration.objects.select_for_update()
                .select_related("service", "environment", "definition")
                .filter(organization=organization, pk=integration_id)
                .first()
            )
            if integration is None:
                raise Http404("Integration not found.")

            actor_membership = require_permission(
                actor,
                "integration.update",
                organization,
                resource=integration.service,
                environment=integration.environment,
                require_operational=True,
                resource_access_policy=resource_access_policy,
            )

            if integration.status == ServiceIntegration.Status.ARCHIVED:
                raise ValidationError(
                    {"status": ["Cannot run connection checks on an archived integration."]},
                    code="integration_archived",
                )

            started_at = timezone.now()
            checks: dict[str, bool] = {}
            failure_code = ""
            failure_summary = ""

            checks["definition_active"] = bool(integration.definition.is_active)
            checks["integration_active"] = integration.status == ServiceIntegration.Status.ACTIVE
            checks["service_active"] = not integration.service.is_archived
            checks["environment_active"] = not integration.environment.is_archived

            org_mod = OrganizationModule.objects.filter(
                organization=organization,
                module_code=CanonicalModule.SOFTWARE,
                is_active=True,
            ).first()
            checks["organization_software_module"] = org_mod is not None

            svc_mod = (
                ServiceMonitoringModule.objects.filter(
                    service=integration.service,
                    organization_module=org_mod,
                    module_code=CanonicalModule.SOFTWARE,
                    is_active=True,
                ).first()
                if org_mod is not None
                else None
            )
            checks["service_software_module"] = svc_mod is not None

            active_creds = [
                c
                for c in IntegrationCredential.objects.filter(
                    organization=organization,
                    integration=integration,
                    status=IntegrationCredential.Status.ACTIVE,
                    revoked_at__isnull=True,
                )
                if c.is_active
            ]
            checks["active_credential_present"] = len(active_creds) > 0

            if not checks["definition_active"]:
                failure_code = "definition_inactive"
                failure_summary = "Integration definition is disabled."
            elif not checks["integration_active"]:
                failure_code = "integration_disabled"
                failure_summary = f"Integration status is '{integration.status}'."
            elif not checks["service_active"]:
                failure_code = "service_archived"
                failure_summary = "Target service is archived."
            elif not checks["environment_active"]:
                failure_code = "environment_archived"
                failure_summary = "Target environment is archived."
            elif not checks["organization_software_module"]:
                failure_code = "module_inactive"
                failure_summary = "Organization SOFTWARE monitoring module is not active."
            elif not checks["service_software_module"]:
                failure_code = "service_module_inactive"
                failure_summary = "Service SOFTWARE monitoring module is not assigned and active."
            elif not checks["active_credential_present"]:
                failure_code = "no_active_credential"
                failure_summary = "No active, non-expired OTLP integration credential is configured."

            completed_at = timezone.now()
            last_log = (
                LogEvent.objects.filter(
                    organization=organization,
                    service=integration.service,
                    environment=integration.environment,
                    integration=integration,
                )
                .order_by("-received_at")
                .values_list("received_at", flat=True)
                .first()
            )
            last_point = (
                MetricPoint.objects.filter(
                    organization=organization,
                    service=integration.service,
                    environment=integration.environment,
                    series__integration=integration,
                )
                .order_by("-created_at")
                .values_list("created_at", flat=True)
                .first()
            )
            has_received_telemetry = bool(
                last_log or last_point or integration.last_success_at is not None
            )

            readiness_error_codes = {
                "definition_inactive",
                "integration_disabled",
                "service_archived",
                "environment_archived",
                "module_inactive",
                "service_module_inactive",
                "no_active_credential",
                "credential_inactive",
            }
            latest_failure_is_newer = bool(
                integration.last_failure_at is not None
                and (
                    integration.last_success_at is None
                    or integration.last_failure_at >= integration.last_success_at
                )
            )
            unresolved_ingestion_failure = bool(
                not failure_code
                and latest_failure_is_newer
                and (integration.last_error_code or "") not in readiness_error_codes
            )
            if unresolved_ingestion_failure:
                failure_code = integration.last_error_code or "recent_ingestion_failure"
                failure_summary = (
                    integration.last_error_summary
                    or "Latest OTLP ingestion attempt failed after last successful delivery."
                )
            checks["no_recent_ingestion_failure"] = not unresolved_ingestion_failure

            passed = not failure_code
            check_status = (
                IntegrationCheckRun.Status.SUCCESS
                if passed
                else IntegrationCheckRun.Status.FAILURE
            )
            if not passed:
                health_state = (
                    "disabled"
                    if integration.status == ServiceIntegration.Status.DISABLED
                    else "failing"
                )
                summary_msg = failure_summary
            elif has_received_telemetry:
                health_state = "healthy"
                summary_msg = (
                    "All OpenTelemetry OTLP/HTTP readiness checks passed and telemetry has been ingested."
                )
            else:
                health_state = "configured_no_telemetry"
                summary_msg = (
                    "OTLP configuration is ready, but no telemetry has been received yet."
                )

            check_run = IntegrationCheckRun.objects.create(
                organization=organization,
                integration=integration,
                triggered_by=actor,
                triggered_by_membership=actor_membership,
                check_type=IntegrationCheckRun.CheckType.SELF_CHECK,
                started_at=started_at,
                completed_at=completed_at,
                status=check_status,
                failure_code=failure_code,
                diagnostic_summary=summary_msg[:500],
                details={
                    "checks": checks,
                    "health_state": health_state,
                    "telemetry_received": has_received_telemetry,
                    "active_credential_count": len(active_creds),
                    "config": integration.config,
                    "last_log_received_at": last_log.isoformat() if last_log else None,
                    "last_metric_received_at": last_point.isoformat() if last_point else None,
                },
            )

            if passed:
                # Only clear previously resolved readiness errors; preserve partial rejection
                # warnings or untouched ingestion error history.
                if (
                    integration.last_error_code in readiness_error_codes
                    or (integration.last_error_code and integration.last_error_code != "otlp_partial_rejection")
                ):
                    integration.last_error_code = ""
                    integration.last_error_summary = ""
                    update_fields = ["last_error_code", "last_error_summary", "updated_at"]
                    if integration.last_failure_at is not None and (
                        integration.last_success_at is None
                        or integration.last_failure_at >= integration.last_success_at
                    ):
                        integration.last_failure_at = None
                        update_fields.append("last_failure_at")
                    integration.save(update_fields=update_fields)
            elif not unresolved_ingestion_failure:
                integration.last_failure_at = completed_at
                integration.last_error_code = failure_code[:64]
                integration.last_error_summary = _sanitize_error_summary(
                    failure_summary, fallback=""
                )
                integration.save(
                    update_fields=[
                        "last_failure_at",
                        "last_error_code",
                        "last_error_summary",
                        "updated_at",
                    ]
                )

            record_authorization_audit(
                organization=organization,
                actor=actor,
                action="integration.connection_checked",
                target_type="integration_check_run",
                target_id=check_run.id,
                correlation_id=correlation_id,
                metadata={
                    "integration_id": str(integration.id),
                    "status": check_run.status,
                    "failure_code": failure_code or None,
                },
            )
            return check_run
    except PermissionDenied as exc:
        _record_denied_if_active_member(
            organization=organization,
            actor=actor,
            action="integration.check_denied",
            target_type="service_integration",
            target_id=integration_id,
            correlation_id=correlation_id,
            exc=exc,
        )
        raise


# ---------------------------------------------------------------------------
# Machine OTLP/HTTP Authentication, Policy & Ingestion Pipeline
# ---------------------------------------------------------------------------


def _extract_otlp_bearer_credential(
    *,
    headers: Any,
    query_params: Any | None = None,
) -> tuple[str, str]:
    if query_params:
        for param_key in query_params:
            if str(param_key).strip().lower() in FORBIDDEN_OTLP_QUERY_PARAMS:
                raise AuthenticationFailed(
                    detail="OTLP credentials must be transmitted in the Authorization Bearer header, not query parameters.",
                    code="query_credentials_forbidden",
                )

    auth_header = (headers.get("Authorization") or headers.get("HTTP_AUTHORIZATION") or "").strip()
    if not auth_header:
        raise AuthenticationFailed(
            detail="Missing Authorization Bearer header for OTLP ingestion.",
            code="missing_otlp_credentials",
        )

    parts = auth_header.split(None, 1)
    if len(parts) != 2 or parts[0].lower() != "bearer":
        raise AuthenticationFailed(
            detail="Invalid Authorization header; expected 'Bearer <key_id>.<secret>'.",
            code="invalid_otlp_auth_header",
        )

    bearer_token = parts[1].strip()
    if "." not in bearer_token:
        raise AuthenticationFailed(
            detail="Malformed OTLP Bearer token; expected '<key_id>.<secret>'.",
            code="invalid_otlp_auth_header",
        )

    key_id, raw_secret = bearer_token.split(".", 1)
    key_id = key_id.strip()
    raw_secret = raw_secret.strip()
    if not key_id or not raw_secret:
        raise AuthenticationFailed(
            detail="Malformed OTLP Bearer token; expected non-empty key_id and secret.",
            code="invalid_otlp_auth_header",
        )
    return key_id, raw_secret


def authenticate_otlp_credential(
    *,
    headers: Any,
    query_params: Any | None = None,
) -> IntegrationCredential:
    """Authenticate machine OTLP/HTTP delivery strictly via IntegrationCredential."""
    key_id, raw_secret = _extract_otlp_bearer_credential(
        headers=headers,
        query_params=query_params,
    )
    credential = (
        IntegrationCredential.objects.select_related(
            "organization",
            "integration",
            "integration__definition",
            "service",
            "environment",
        )
        .filter(key_id=key_id)
        .first()
    )
    if credential is None or not credential.verify_secret(raw_secret):
        raise AuthenticationFailed(
            detail="Invalid OpenTelemetry OTLP credentials.",
            code="invalid_otlp_credentials",
        )
    if not credential.is_active:
        reason = "expired" if credential.is_expired else credential.status
        raise AuthenticationFailed(
            detail=f"OpenTelemetry OTLP credential is {reason} and cannot ingest telemetry.",
            code="credential_inactive",
        )
    return credential


def evaluate_otlp_machine_policy(
    credential: IntegrationCredential,
) -> MachineIngestionDecision:
    """Explicit machine policy verifying integration status, scope, and SOFTWARE module gates."""
    if not credential.is_active:
        return MachineIngestionDecision(
            False,
            "credential_inactive",
            "OpenTelemetry credential is inactive or expired.",
            drf_status.HTTP_401_UNAUTHORIZED,
        )

    integration = credential.integration
    if (
        integration.definition.code != OPENTELEMETRY_DEFINITION_CODE
        or not integration.definition.is_active
    ):
        return MachineIngestionDecision(
            False,
            "definition_inactive",
            "OpenTelemetry integration definition is inactive.",
            drf_status.HTTP_403_FORBIDDEN,
        )

    if integration.monitoring_module != CanonicalModule.SOFTWARE:
        return MachineIngestionDecision(
            False,
            "unsupported_monitoring_module",
            "Only software OpenTelemetry integrations are supported.",
            drf_status.HTTP_403_FORBIDDEN,
        )

    if integration.status != ServiceIntegration.Status.ACTIVE:
        return MachineIngestionDecision(
            False,
            "integration_disabled",
            f"Service integration is '{integration.status}' and cannot ingest telemetry.",
            drf_status.HTTP_403_FORBIDDEN,
        )

    organization = credential.organization
    if not organization.is_operational:
        return MachineIngestionDecision(
            False,
            "organization_not_operational",
            f"Organization is {organization.status} and cannot ingest telemetry.",
            drf_status.HTTP_403_FORBIDDEN,
        )

    service = credential.service
    environment = credential.environment
    if (
        integration.organization_id != organization.id
        or integration.service_id != service.id
        or integration.environment_id != environment.id
        or service.organization_id != organization.id
        or environment.service_id != service.id
    ):
        return MachineIngestionDecision(
            False,
            "scope_mismatch",
            "Integration credential scope does not match integration target.",
            drf_status.HTTP_403_FORBIDDEN,
        )

    if service.is_archived:
        return MachineIngestionDecision(
            False,
            "service_archived",
            f"Service '{service.slug}' is archived.",
            drf_status.HTTP_403_FORBIDDEN,
        )

    if environment.is_archived:
        return MachineIngestionDecision(
            False,
            "environment_archived",
            f"Environment '{environment.slug}' is archived.",
            drf_status.HTTP_403_FORBIDDEN,
        )

    org_module = OrganizationModule.objects.filter(
        organization=organization,
        module_code=CanonicalModule.SOFTWARE,
        is_active=True,
    ).first()
    if org_module is None:
        return MachineIngestionDecision(
            False,
            "module_inactive",
            "Organization monitoring module 'software' is not active.",
            drf_status.HTTP_403_FORBIDDEN,
        )

    svc_module = ServiceMonitoringModule.objects.filter(
        service=service,
        organization_module=org_module,
        module_code=CanonicalModule.SOFTWARE,
        is_active=True,
    ).first()
    if svc_module is None:
        return MachineIngestionDecision(
            False,
            "service_module_inactive",
            f"Monitoring module 'software' is not active on service '{service.slug}'.",
            drf_status.HTTP_403_FORBIDDEN,
        )

    return MachineIngestionDecision(
        True,
        "otlp_authorized",
        "Authorized for OpenTelemetry OTLP/HTTP software ingestion.",
        drf_status.HTTP_200_OK,
    )


def _extract_exception_code(exc: Exception, default: str = "invalid_otlp_payload") -> str:
    """Extract leaf DRF error code string even when get_codes() returns nested dict/list."""
    def _first_code(node: Any) -> str | None:
        if isinstance(node, str) and node:
            return node
        if isinstance(node, dict):
            for val in node.values():
                found = _first_code(val)
                if found:
                    return found
        elif isinstance(node, list | tuple):
            for item in node:
                found = _first_code(item)
                if found:
                    return found
        return None

    if hasattr(exc, "get_codes"):
        found = _first_code(exc.get_codes())
        if found:
            return found
    return str(getattr(exc, "default_code", default) or default)


def _sanitize_error_summary(summary: str, *, fallback: str) -> str:
    """Redact secrets and sensitive patterns before persisting integration error summaries."""
    cleaned, _ = redact_sensitive_text(summary or fallback)
    return cleaned[:255]


def _record_integration_failure(
    *,
    integration: ServiceIntegration,
    credential: IntegrationCredential,
    code: str,
    summary: str,
    occurred_at: datetime,
) -> None:
    ServiceIntegration.objects.filter(pk=integration.pk).update(
        last_failure_at=occurred_at,
        last_error_code=(code or "otlp_ingestion_error")[:64],
        last_error_summary=_sanitize_error_summary(
            summary, fallback="OTLP ingestion failed."
        ),
        updated_at=timezone.now(),
    )
    IntegrationCredential.objects.filter(pk=credential.pk).update(
        last_used_at=occurred_at,
        updated_at=timezone.now(),
    )


def _record_integration_success(
    *,
    integration: ServiceIntegration,
    credential: IntegrationCredential,
    occurred_at: datetime,
) -> None:
    ServiceIntegration.objects.filter(pk=integration.pk).update(
        last_success_at=occurred_at,
        last_error_code="",
        last_error_summary="",
        updated_at=timezone.now(),
    )
    IntegrationCredential.objects.filter(pk=credential.pk).update(
        last_used_at=occurred_at,
        updated_at=timezone.now(),
    )


def _record_integration_partial_success(
    *,
    integration: ServiceIntegration,
    credential: IntegrationCredential,
    summary: str,
    occurred_at: datetime,
) -> None:
    ServiceIntegration.objects.filter(pk=integration.pk).update(
        last_success_at=occurred_at,
        last_error_code="otlp_partial_rejection",
        last_error_summary=_sanitize_error_summary(
            summary, fallback="Partial OTLP batch rejection."
        ),
        updated_at=timezone.now(),
    )
    IntegrationCredential.objects.filter(pk=credential.pk).update(
        last_used_at=occurred_at,
        updated_at=timezone.now(),
    )


def _record_integration_noop(
    *,
    credential: IntegrationCredential,
    occurred_at: datetime,
) -> None:
    """Empty OTLP batches confirm auth liveness only and must not fabricate telemetry success."""
    IntegrationCredential.objects.filter(pk=credential.pk).update(
        last_used_at=occurred_at,
        updated_at=timezone.now(),
    )


def _matches_strict_resource(
    config: dict[str, Any],
    res_attrs: dict[str, Any],
) -> tuple[bool, str]:
    if not config.get("strict_resource_match"):
        return True, ""
    expected_svc = (config.get("expected_service_name") or "").strip()
    if expected_svc:
        actual_svc = str(res_attrs.get("service.name") or "").strip()
        if actual_svc != expected_svc:
            return (
                False,
                f"OTLP resource 'service.name' ({actual_svc or '<missing>'}) does not match expected '{expected_svc}'.",
            )
    expected_env = (config.get("expected_deployment_environment") or "").strip()
    if expected_env:
        actual_env = str(
            res_attrs.get("deployment.environment.name")
            or res_attrs.get("deployment.environment")
            or ""
        ).strip()
        if actual_env != expected_env:
            return (
                False,
                f"OTLP resource deployment environment ({actual_env or '<missing>'}) does not match expected '{expected_env}'.",
            )
    return True, ""


def compute_metric_series_fingerprint(
    *,
    organization_id: uuid.UUID,
    service_id: uuid.UUID,
    environment_id: uuid.UUID,
    point: NormalizedOtlpMetricPoint,
) -> str:
    """Compute deterministic Series fingerprint scoped strictly to (Org, Service, Env, Resource, Scope, Attrs)."""
    basis = {
        "v": 2,
        "org": str(organization_id),
        "svc": str(service_id),
        "env": str(environment_id),
        "name": point.metric_name,
        "type": point.metric_type,
        "temporality": point.temporality,
        "is_monotonic": point.is_monotonic,
        "unit": point.unit,
        "scope": point.scope_info,
        "resource_attributes": point.resource_attributes,
        "attributes": point.attributes,
    }
    canonical = json.dumps(basis, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def compute_metric_point_fingerprint(
    *,
    series_id: uuid.UUID,
    point: NormalizedOtlpMetricPoint,
) -> str:
    """Compute deterministic MetricPoint deduplication digest."""
    basis = {
        "v": 1,
        "series": str(series_id),
        "ts": point.timestamp.astimezone(UTC).isoformat(),
        "start_ts": (
            point.start_timestamp.astimezone(UTC).isoformat()
            if point.start_timestamp is not None
            else ""
        ),
        "value": point.value,
        "value_type": point.value_type,
    }
    canonical = json.dumps(basis, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def ingest_otlp_logs(
    *,
    headers: Any,
    content_type: str,
    raw_body: bytes,
    content_encoding: str = "",
    query_params: Any | None = None,
) -> tuple[bytes, str, int]:
    """End-to-end OTLP/HTTP Logs ingestion into RawTelemetryRecord, LogEvent, and Alert Engine."""
    now = timezone.now()
    credential = authenticate_otlp_credential(headers=headers, query_params=query_params)
    integration = credential.integration

    decision = evaluate_otlp_machine_policy(credential)
    if not decision.allowed:
        _record_integration_failure(
            integration=integration,
            credential=credential,
            code=decision.code,
            summary=decision.reason,
            occurred_at=now,
        )
        if decision.http_status == drf_status.HTTP_401_UNAUTHORIZED:
            raise AuthenticationFailed(detail=decision.reason, code=decision.code)
        raise PermissionDenied(detail=decision.reason, code=decision.code)

    config = integration.config or {}
    if not config.get("enable_logs", True):
        msg = "OTLP logs signal is disabled in integration configuration."
        _record_integration_failure(
            integration=integration,
            credential=credential,
            code="signal_disabled",
            summary=msg,
            occurred_at=now,
        )
        raise PermissionDenied(detail=msg, code="signal_disabled")

    max_attrs = int(config.get("max_attribute_count", DEFAULT_OTEL_ATTRIBUTE_LIMIT))
    try:
        batch = decode_otlp_logs_request(
            content_type=content_type,
            raw_body=raw_body,
            content_encoding=content_encoding,
            now=now,
            max_attributes=max_attrs,
        )
    except Exception as exc:
        err_code = _extract_exception_code(exc, default="invalid_otlp_payload")
        _record_integration_failure(
            integration=integration,
            credential=credential,
            code=str(err_code),
            summary=str(exc),
            occurred_at=now,
        )
        raise

    raw_record = RawTelemetryRecord(
        organization=integration.organization,
        credential=None,
        integration=integration,
        integration_credential=credential,
        monitoring_module=CanonicalModule.SOFTWARE,
        service=integration.service,
        environment=integration.environment,
        source_identifier=OPENTELEMETRY_DEFINITION_CODE,
        received_at=now,
        content_type=batch.content_type,
        payload_bytes=batch.payload_bytes,
        payload=batch.summary_payload,
        payload_hash=batch.payload_hash,
        processing_status=RawTelemetryRecord.ProcessingStatus.RECEIVED,
        attempt_count=1,
    )
    raw_record.save()

    rejected_count = batch.rejected_count
    rejection_reasons = list(batch.rejection_reasons)
    accepted_new: list[LogEvent] = []
    deduplicated_count = 0

    with transaction.atomic():
        for rec in batch.records:
            res_ok, res_reason = _matches_strict_resource(config, rec.resource_attributes)
            if not res_ok:
                rejected_count += 1
                if len(rejection_reasons) < 5:
                    rejection_reasons.append(res_reason)
                continue

            normalized = {
                "source_event_id": rec.source_event_id,
                "event_type": rec.event_type,
                "severity": rec.severity,
                "message": rec.message,
                "occurred_at": rec.occurred_at,
                "attributes": rec.attributes,
            }
            fingerprint = compute_event_fingerprint(
                organization_id=integration.organization_id,
                service_id=integration.service_id,
                environment_id=integration.environment_id,
                source=OPENTELEMETRY_DEFINITION_CODE,
                normalized=normalized,
            )

            existing = LogEvent.objects.filter(
                organization_id=integration.organization_id,
                service_id=integration.service_id,
                environment_id=integration.environment_id,
                fingerprint=fingerprint,
            ).first()
            if existing is not None:
                deduplicated_count += 1
                continue

            event = LogEvent(
                organization=integration.organization,
                service=integration.service,
                environment=integration.environment,
                raw_record=raw_record,
                integration=integration,
                monitoring_module=CanonicalModule.SOFTWARE,
                source=OPENTELEMETRY_DEFINITION_CODE,
                source_event_id=rec.source_event_id,
                event_type=rec.event_type,
                severity=rec.severity,
                message=rec.message,
                occurred_at=rec.occurred_at,
                received_at=now,
                attributes=rec.attributes,
                fingerprint=fingerprint,
            )
            try:
                event.full_clean()
                with transaction.atomic():
                    event.save()
                accepted_new.append(event)
            except IntegrityError:
                deduplicated_count += 1
            except DjangoValidationError as exc:
                rejected_count += 1
                if len(rejection_reasons) < 5:
                    rejection_reasons.append(str(exc))

        processed_at = timezone.now()
        if not accepted_new and deduplicated_count == 0 and rejected_count > 0:
            raw_record.processing_status = RawTelemetryRecord.ProcessingStatus.FAILED
            raw_record.failure_reason_code = "otlp_records_rejected"
            raw_record.failure_detail = "; ".join(rejection_reasons)[:2000]
        elif not accepted_new and deduplicated_count > 0 and rejected_count == 0:
            raw_record.processing_status = RawTelemetryRecord.ProcessingStatus.DUPLICATE
        else:
            raw_record.processing_status = RawTelemetryRecord.ProcessingStatus.PROCESSED
        raw_record.processed_at = processed_at
        raw_record.save(
            update_fields=[
                "processing_status",
                "failure_reason_code",
                "failure_detail",
                "processed_at",
                "updated_at",
            ]
        )

    if (accepted_new or deduplicated_count > 0) and rejected_count == 0:
        _record_integration_success(
            integration=integration,
            credential=credential,
            occurred_at=now,
        )
    elif (accepted_new or deduplicated_count > 0) and rejected_count > 0:
        _record_integration_partial_success(
            integration=integration,
            credential=credential,
            summary="; ".join(rejection_reasons) or "Some log records were rejected.",
            occurred_at=now,
        )
    elif rejected_count > 0:
        _record_integration_failure(
            integration=integration,
            credential=credential,
            code="otlp_records_rejected",
            summary="; ".join(rejection_reasons)[:255] or "All log records rejected.",
            occurred_at=now,
        )
    else:
        _record_integration_noop(
            credential=credential,
            occurred_at=now,
        )

    for event in accepted_new:
        evaluate_alerts_for_log_event(event)

    error_msg = "; ".join(rejection_reasons)
    resp_bytes, resp_ct = serialize_otlp_logs_response(
        content_type=batch.content_type,
        rejected_log_records=rejected_count,
        error_message=error_msg,
    )
    return resp_bytes, resp_ct, drf_status.HTTP_200_OK


def ingest_otlp_metrics(
    *,
    headers: Any,
    content_type: str,
    raw_body: bytes,
    content_encoding: str = "",
    query_params: Any | None = None,
) -> tuple[bytes, str, int]:
    """End-to-end OTLP/HTTP Metrics ingestion into MetricSeries, MetricPoint, and Alert Engine."""
    now = timezone.now()
    credential = authenticate_otlp_credential(headers=headers, query_params=query_params)
    integration = credential.integration

    decision = evaluate_otlp_machine_policy(credential)
    if not decision.allowed:
        _record_integration_failure(
            integration=integration,
            credential=credential,
            code=decision.code,
            summary=decision.reason,
            occurred_at=now,
        )
        if decision.http_status == drf_status.HTTP_401_UNAUTHORIZED:
            raise AuthenticationFailed(detail=decision.reason, code=decision.code)
        raise PermissionDenied(detail=decision.reason, code=decision.code)

    config = integration.config or {}
    if not config.get("enable_metrics", True):
        msg = "OTLP metrics signal is disabled in integration configuration."
        _record_integration_failure(
            integration=integration,
            credential=credential,
            code="signal_disabled",
            summary=msg,
            occurred_at=now,
        )
        raise PermissionDenied(detail=msg, code="signal_disabled")

    max_attrs = int(config.get("max_attribute_count", DEFAULT_OTEL_ATTRIBUTE_LIMIT))
    try:
        batch = decode_otlp_metrics_request(
            content_type=content_type,
            raw_body=raw_body,
            content_encoding=content_encoding,
            now=now,
            max_attributes=max_attrs,
        )
    except Exception as exc:
        err_code = _extract_exception_code(exc, default="invalid_otlp_payload")
        _record_integration_failure(
            integration=integration,
            credential=credential,
            code=str(err_code),
            summary=str(exc),
            occurred_at=now,
        )
        raise

    raw_record = RawTelemetryRecord(
        organization=integration.organization,
        credential=None,
        integration=integration,
        integration_credential=credential,
        monitoring_module=CanonicalModule.SOFTWARE,
        service=integration.service,
        environment=integration.environment,
        source_identifier=OPENTELEMETRY_DEFINITION_CODE,
        received_at=now,
        content_type=batch.content_type,
        payload_bytes=batch.payload_bytes,
        payload=batch.summary_payload,
        payload_hash=batch.payload_hash,
        processing_status=RawTelemetryRecord.ProcessingStatus.RECEIVED,
        attempt_count=1,
    )
    raw_record.save()

    rejected_count = batch.rejected_count
    rejection_reasons = list(batch.rejection_reasons)
    accepted_points: list[tuple[MetricSeries, MetricPoint]] = []
    deduplicated_count = 0

    with transaction.atomic():
        # Serialize concurrent series cardinality checks & last_point_at updates per Environment
        Environment.objects.select_for_update(no_key=True).get(pk=integration.environment_id)
        current_series_count = MetricSeries.objects.filter(
            organization_id=integration.organization_id,
            service_id=integration.service_id,
            environment_id=integration.environment_id,
        ).count()
        series_cache: dict[str, MetricSeries] = {}

        for pt in batch.points:
            res_ok, res_reason = _matches_strict_resource(config, pt.resource_attributes)
            if not res_ok:
                rejected_count += 1
                if len(rejection_reasons) < 5:
                    rejection_reasons.append(res_reason)
                continue

            series_fp = compute_metric_series_fingerprint(
                organization_id=integration.organization_id,
                service_id=integration.service_id,
                environment_id=integration.environment_id,
                point=pt,
            )
            series = series_cache.get(series_fp)
            if series is None:
                series = (
                    MetricSeries.objects.select_for_update(of=("self",), no_key=True)
                    .filter(
                        organization_id=integration.organization_id,
                        service_id=integration.service_id,
                        environment_id=integration.environment_id,
                        series_fingerprint=series_fp,
                    )
                    .first()
                )

            if series is None:
                if current_series_count >= MAX_METRIC_SERIES_PER_ENVIRONMENT:
                    rejected_count += 1
                    msg = f"Metric series cardinality limit ({MAX_METRIC_SERIES_PER_ENVIRONMENT}) reached for environment."
                    if msg not in rejection_reasons and len(rejection_reasons) < 5:
                        rejection_reasons.append(msg)
                    continue

                series = MetricSeries(
                    organization=integration.organization,
                    service=integration.service,
                    environment=integration.environment,
                    integration=integration,
                    monitoring_module=CanonicalModule.SOFTWARE,
                    source=OPENTELEMETRY_DEFINITION_CODE,
                    name=pt.metric_name,
                    description=pt.description,
                    unit=pt.unit,
                    metric_type=pt.metric_type,
                    temporality=pt.temporality,
                    is_monotonic=pt.is_monotonic,
                    instrumentation_scope=pt.scope_info,
                    resource_attributes=pt.resource_attributes,
                    attributes=pt.attributes,
                    series_fingerprint=series_fp,
                    last_point_at=pt.timestamp,
                    last_value=pt.value,
                )
                try:
                    series.full_clean()
                    with transaction.atomic():
                        series.save()
                    current_series_count += 1
                except IntegrityError:
                    series = MetricSeries.objects.select_for_update(of=("self",), no_key=True).get(
                        organization_id=integration.organization_id,
                        service_id=integration.service_id,
                        environment_id=integration.environment_id,
                        series_fingerprint=series_fp,
                    )
                except DjangoValidationError as exc:
                    rejected_count += 1
                    if len(rejection_reasons) < 5:
                        rejection_reasons.append(str(exc))
                    continue
            else:
                if series.last_point_at is None or pt.timestamp >= series.last_point_at:
                    series.last_point_at = pt.timestamp
                    series.last_value = pt.value
                    series.save(update_fields=["last_point_at", "last_value", "updated_at"])

            series_cache[series_fp] = series

            pt_fp = compute_metric_point_fingerprint(series_id=series.id, point=pt)
            if MetricPoint.objects.filter(series=series, point_fingerprint=pt_fp).exists():
                deduplicated_count += 1
                continue

            metric_point = MetricPoint(
                organization=integration.organization,
                service=integration.service,
                environment=integration.environment,
                series=series,
                raw_record=raw_record,
                timestamp=pt.timestamp,
                start_timestamp=pt.start_timestamp,
                value=pt.value,
                value_type=pt.value_type,
                point_fingerprint=pt_fp,
            )
            try:
                metric_point.full_clean()
                with transaction.atomic():
                    metric_point.save()
                accepted_points.append((series, metric_point))
            except IntegrityError:
                deduplicated_count += 1
            except DjangoValidationError as exc:
                rejected_count += 1
                if len(rejection_reasons) < 5:
                    rejection_reasons.append(str(exc))

        processed_at = timezone.now()
        if not accepted_points and deduplicated_count == 0 and rejected_count > 0:
            raw_record.processing_status = RawTelemetryRecord.ProcessingStatus.FAILED
            raw_record.failure_reason_code = "otlp_metrics_rejected"
            raw_record.failure_detail = "; ".join(rejection_reasons)[:2000]
        elif not accepted_points and deduplicated_count > 0 and rejected_count == 0:
            raw_record.processing_status = RawTelemetryRecord.ProcessingStatus.DUPLICATE
        else:
            raw_record.processing_status = RawTelemetryRecord.ProcessingStatus.PROCESSED
        raw_record.processed_at = processed_at
        raw_record.save(
            update_fields=[
                "processing_status",
                "failure_reason_code",
                "failure_detail",
                "processed_at",
                "updated_at",
            ]
        )

    if (accepted_points or deduplicated_count > 0) and rejected_count == 0:
        _record_integration_success(
            integration=integration,
            credential=credential,
            occurred_at=now,
        )
    elif (accepted_points or deduplicated_count > 0) and rejected_count > 0:
        _record_integration_partial_success(
            integration=integration,
            credential=credential,
            summary="; ".join(rejection_reasons) or "Some metric data points were rejected.",
            occurred_at=now,
        )
    elif rejected_count > 0:
        _record_integration_failure(
            integration=integration,
            credential=credential,
            code="otlp_metrics_rejected",
            summary="; ".join(rejection_reasons)[:255] or "All metric data points rejected.",
            occurred_at=now,
        )
    else:
        _record_integration_noop(
            credential=credential,
            occurred_at=now,
        )

    for series, metric_point in accepted_points:
        evaluate_alerts_for_metric_series(
            organization=integration.organization,
            service=integration.service,
            environment=integration.environment,
            series=series,
            latest_point=metric_point,
        )

    error_msg = "; ".join(rejection_reasons)
    resp_bytes, resp_ct = serialize_otlp_metrics_response(
        content_type=batch.content_type,
        rejected_data_points=rejected_count,
        error_message=error_msg,
    )
    return resp_bytes, resp_ct, drf_status.HTTP_200_OK


def compute_trace_span_fingerprint(
    *,
    organization_id: uuid.UUID,
    service_id: uuid.UUID,
    environment_id: uuid.UUID,
    span: NormalizedOtlpTraceSpan,
) -> str:
    """Deterministic span identity fingerprint for retry-safe trace deduplication."""
    basis = {
        "v": 1,
        "org": str(organization_id),
        "svc": str(service_id),
        "env": str(environment_id),
        "trace_id": span.trace_id,
        "span_id": span.span_id,
        "started_at": span.started_at.astimezone(UTC).isoformat(),
    }
    canonical = json.dumps(basis, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def ingest_otlp_traces(
    *,
    headers: Any,
    content_type: str,
    raw_body: bytes,
    content_encoding: str = "",
    query_params: Any | None = None,
) -> tuple[bytes, str, int]:
    """End-to-end OTLP/HTTP Traces ingestion into TraceSpan with retry deduplication."""
    now = timezone.now()
    credential = authenticate_otlp_credential(headers=headers, query_params=query_params)
    integration = credential.integration

    decision = evaluate_otlp_machine_policy(credential)
    if not decision.allowed:
        _record_integration_failure(
            integration=integration,
            credential=credential,
            code=decision.code,
            summary=decision.reason,
            occurred_at=now,
        )
        if decision.http_status == drf_status.HTTP_401_UNAUTHORIZED:
            raise AuthenticationFailed(detail=decision.reason, code=decision.code)
        raise PermissionDenied(detail=decision.reason, code=decision.code)

    config = integration.config or {}
    if not config.get("enable_traces", True):
        msg = "OTLP traces signal is disabled in integration configuration."
        _record_integration_failure(
            integration=integration,
            credential=credential,
            code="signal_disabled",
            summary=msg,
            occurred_at=now,
        )
        raise PermissionDenied(detail=msg, code="signal_disabled")

    max_attrs = int(config.get("max_attribute_count", DEFAULT_OTEL_ATTRIBUTE_LIMIT))
    try:
        batch = decode_otlp_traces_request(
            content_type=content_type,
            raw_body=raw_body,
            content_encoding=content_encoding,
            now=now,
            max_attributes=max_attrs,
        )
    except Exception as exc:
        err_code = _extract_exception_code(exc, default="invalid_otlp_payload")
        _record_integration_failure(
            integration=integration,
            credential=credential,
            code=str(err_code),
            summary=str(exc),
            occurred_at=now,
        )
        raise

    raw_record = RawTelemetryRecord(
        organization=integration.organization,
        credential=None,
        integration=integration,
        integration_credential=credential,
        monitoring_module=CanonicalModule.SOFTWARE,
        service=integration.service,
        environment=integration.environment,
        source_identifier=OPENTELEMETRY_DEFINITION_CODE,
        received_at=now,
        content_type=batch.content_type,
        payload_bytes=batch.payload_bytes,
        payload=batch.summary_payload,
        payload_hash=batch.payload_hash,
        processing_status=RawTelemetryRecord.ProcessingStatus.RECEIVED,
        attempt_count=1,
    )
    raw_record.save()

    rejected_count = batch.rejected_count
    rejection_reasons = list(batch.rejection_reasons)
    accepted_spans: list[TraceSpan] = []
    deduplicated_count = 0

    with transaction.atomic():
        for sp in batch.spans:
            res_ok, res_reason = _matches_strict_resource(config, sp.resource_attributes)
            if not res_ok:
                rejected_count += 1
                if len(rejection_reasons) < 5:
                    rejection_reasons.append(res_reason)
                continue

            fp = compute_trace_span_fingerprint(
                organization_id=integration.organization_id,
                service_id=integration.service_id,
                environment_id=integration.environment_id,
                span=sp,
            )
            if TraceSpan.objects.filter(
                organization_id=integration.organization_id,
                service_id=integration.service_id,
                environment_id=integration.environment_id,
                fingerprint=fp,
            ).exists():
                deduplicated_count += 1
                continue

            span_obj = TraceSpan(
                organization=integration.organization,
                service=integration.service,
                environment=integration.environment,
                raw_record=raw_record,
                integration=integration,
                monitoring_module=CanonicalModule.SOFTWARE,
                source=OPENTELEMETRY_DEFINITION_CODE,
                trace_id=sp.trace_id,
                span_id=sp.span_id,
                parent_span_id=sp.parent_span_id,
                name=sp.name,
                kind=sp.kind,
                status_code=sp.status_code,
                status_message=sp.status_message,
                started_at=sp.started_at,
                ended_at=sp.ended_at,
                duration_ms=sp.duration_ms,
                instrumentation_scope=sp.scope_info,
                resource_attributes=sp.resource_attributes,
                attributes=sp.attributes,
                fingerprint=fp,
            )
            try:
                span_obj.full_clean()
                with transaction.atomic():
                    span_obj.save()
                accepted_spans.append(span_obj)
            except IntegrityError:
                deduplicated_count += 1
            except DjangoValidationError as exc:
                rejected_count += 1
                if len(rejection_reasons) < 5:
                    rejection_reasons.append(str(exc))

        processed_at = timezone.now()
        if not accepted_spans and deduplicated_count == 0 and rejected_count > 0:
            raw_record.processing_status = RawTelemetryRecord.ProcessingStatus.FAILED
            raw_record.failure_reason_code = "otlp_spans_rejected"
            raw_record.failure_detail = "; ".join(rejection_reasons)[:2000]
        elif not accepted_spans and deduplicated_count > 0 and rejected_count == 0:
            raw_record.processing_status = RawTelemetryRecord.ProcessingStatus.DUPLICATE
        else:
            raw_record.processing_status = RawTelemetryRecord.ProcessingStatus.PROCESSED
        raw_record.processed_at = processed_at
        raw_record.save(
            update_fields=[
                "processing_status",
                "failure_reason_code",
                "failure_detail",
                "processed_at",
                "updated_at",
            ]
        )

    if (accepted_spans or deduplicated_count > 0) and rejected_count == 0:
        _record_integration_success(
            integration=integration,
            credential=credential,
            occurred_at=now,
        )
    elif (accepted_spans or deduplicated_count > 0) and rejected_count > 0:
        _record_integration_partial_success(
            integration=integration,
            credential=credential,
            summary="; ".join(rejection_reasons) or "Some trace spans were rejected.",
            occurred_at=now,
        )
    elif rejected_count > 0:
        _record_integration_failure(
            integration=integration,
            credential=credential,
            code="otlp_spans_rejected",
            summary="; ".join(rejection_reasons)[:255] or "All trace spans rejected.",
            occurred_at=now,
        )
    else:
        _record_integration_noop(
            credential=credential,
            occurred_at=now,
        )

    error_msg = "; ".join(rejection_reasons)
    resp_bytes, resp_ct = serialize_otlp_traces_response(
        content_type=batch.content_type,
        rejected_spans=rejected_count,
        error_message=error_msg,
    )
    return resp_bytes, resp_ct, drf_status.HTTP_200_OK
