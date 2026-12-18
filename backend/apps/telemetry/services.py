"""Transactional domain services for Phase 5.4 Telemetry Ingestion Foundation.

Architectural invariants:
- Human management of IngestionCredentials obeys Phase 4–5.3.1 RBAC, tenancy,
  and ResourceAccessPolicy rules (`telemetry.credentials.view` /
  `telemetry.credentials.manage` scoped to `(Service, Environment)`).
- Machine telemetry ingestion uses an explicit `MachineIngestionPolicy` distinct
  from human `OrganizationMembership` RBAC.
- Tenant, Service, and Environment are resolved strictly from the authenticated
  `IngestionCredential`, never from untrusted request payload fields.
- Raw telemetry records are persisted before downstream policy/normalization so
  failures preserve diagnostic state without leaking partial LogEvents.
- LogEvent deduplication is enforced deterministically in Python and at the
  database level (`uniq_log_event_dedup_fingerprint`) using inner savepoints.
"""

from __future__ import annotations

import hashlib
import json
import math
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.http import Http404
from django.utils import timezone
from rest_framework import status as drf_status
from rest_framework.exceptions import (
    APIException,
    AuthenticationFailed,
    PermissionDenied,
    ValidationError,
)

from apps.accounts.models import User
from apps.monitoring.models import OrganizationModule, ServiceMonitoringModule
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
    MAX_LOG_MESSAGE_LENGTH,
    MAX_TELEMETRY_JSON_DEPTH,
    MAX_TELEMETRY_OBJECT_KEYS,
    MAX_TELEMETRY_PAYLOAD_BYTES,
    MAX_TIMESTAMP_FUTURE_SKEW_SECONDS,
    MAX_TIMESTAMP_PAST_AGE_DAYS,
    RESERVED_ATTRIBUTE_KEYS,
    SENSITIVE_ATTRIBUTE_SUBSTRINGS,
    IngestionCredential,
    LogEvent,
    MetricPoint,
    MetricSeries,
    RawTelemetryRecord,
    generate_credential_key_id,
    generate_credential_secret,
    hash_credential_secret,
)

CANONICAL_ENVELOPE_KEYS: frozenset[str] = frozenset(
    {
        "event_id",
        "id",
        "event_type",
        "type",
        "severity",
        "level",
        "message",
        "msg",
        "occurred_at",
        "timestamp",
        "attributes",
    }
)

SEVERITY_ALIASES: dict[str, str] = {
    "debug": LogEvent.Severity.DEBUG,
    "trace": LogEvent.Severity.DEBUG,
    "info": LogEvent.Severity.INFO,
    "informational": LogEvent.Severity.INFO,
    "warn": LogEvent.Severity.WARNING,
    "warning": LogEvent.Severity.WARNING,
    "err": LogEvent.Severity.ERROR,
    "error": LogEvent.Severity.ERROR,
    "crit": LogEvent.Severity.CRITICAL,
    "critical": LogEvent.Severity.CRITICAL,
    "fatal": LogEvent.Severity.CRITICAL,
}

RETRYABLE_FAILURE_REASON_CODES: frozenset[str] = frozenset(
    {
        "module_inactive",
        "service_module_inactive",
        "organization_not_operational",
    }
)


class PayloadTooLargeError(APIException):
    """413 Payload Too Large error wrapped by logbridge_exception_handler."""

    status_code = drf_status.HTTP_413_REQUEST_ENTITY_TOO_LARGE
    default_detail = f"Telemetry payload exceeds maximum allowed size of {MAX_TELEMETRY_PAYLOAD_BYTES} bytes."
    default_code = "payload_too_large"


class UnsupportedMediaTypeError(APIException):
    """415 Unsupported Media Type error wrapped by logbridge_exception_handler."""

    status_code = drf_status.HTTP_415_UNSUPPORTED_MEDIA_TYPE
    default_detail = "Unsupported Content-Type; 'application/json' is required."
    default_code = "unsupported_media_type"


class NormalizationError(Exception):
    """Internal pipeline exception indicating non-retryable payload normalization failure."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass(frozen=True, slots=True)
class MachineIngestionDecision:
    """Explicit machine ingestion policy evaluation result (separate from human RBAC)."""

    allowed: bool
    code: str
    reason: str
    http_status: int


@dataclass(frozen=True, slots=True)
class ValidatedWebhookRequest:
    """Validated, decoded incoming webhook request metadata."""

    content_type: str
    payload_bytes: int
    payload_hash: str
    payload: dict[str, Any]
    received_at: datetime


@dataclass(frozen=True, slots=True)
class IngestionResult:
    """Structured outcome returned after telemetry webhook processing or replay."""

    status: str
    deduplicated: bool
    raw_record: RawTelemetryRecord
    log_event: LogEvent


# ---------------------------------------------------------------------------
# Credential Management Services (Human RBAC Protected)
# ---------------------------------------------------------------------------


def _resolve_service_and_environment(
    *,
    organization: Organization,
    service_id: uuid.UUID,
    environment_id: uuid.UUID,
) -> tuple[Service, Environment]:
    """Resolve same-tenant (Service, Environment) pair or fail closed with 404/400."""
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


def list_ingestion_credentials(
    *,
    organization: Organization,
    actor: User,
    service_id: uuid.UUID | None = None,
    environment_id: uuid.UUID | None = None,
    include_inactive: bool = False,
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> list[IngestionCredential]:
    """List IngestionCredential metadata (without secrets) authorized for actor."""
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
        IngestionCredential.objects.select_related("service", "environment")
        .filter(organization=organization)
        .order_by("-created_at")
    )
    if filter_service is not None:
        qs = qs.filter(service=filter_service)
    if filter_env is not None:
        qs = qs.filter(environment=filter_env)
    if not include_inactive:
        qs = qs.filter(status=IngestionCredential.Status.ACTIVE, revoked_at__isnull=True)

    credentials = list(qs)
    perm_cache: dict[tuple[uuid.UUID | None, uuid.UUID | None], bool] = {}

    def _can_view_cred(cred: IngestionCredential) -> bool:
        key = (cred.service_id, cred.environment_id)
        allowed = perm_cache.get(key)
        if allowed is None:
            allowed = has_permission(
                actor,
                "telemetry.credentials.view",
                organization,
                resource=cred.service,
                environment=cred.environment,
                resource_access_policy=resource_access_policy,
            )
            perm_cache[key] = allowed
        return allowed

    visible = [cred for cred in credentials if _can_view_cred(cred)]

    if not visible:
        if filter_env is not None:
            require_permission(
                actor,
                "telemetry.credentials.view",
                organization,
                resource=filter_env.service,
                environment=filter_env,
                resource_access_policy=resource_access_policy,
            )
        elif filter_service is not None:
            service_envs = list(Environment.objects.filter(service=filter_service))
            allowed_any = has_permission(
                actor,
                "telemetry.credentials.view",
                organization,
                resource=filter_service,
                resource_access_policy=resource_access_policy,
            ) or any(
                has_permission(
                    actor,
                    "telemetry.credentials.view",
                    organization,
                    resource=filter_service,
                    environment=env,
                    resource_access_policy=resource_access_policy,
                )
                for env in service_envs
            )
            if not allowed_any:
                raise PermissionDenied(
                    detail="Missing required permission 'telemetry.credentials.view'.",
                    code="permission_denied",
                )
        else:
            allowed_any = has_permission(
                actor,
                "telemetry.credentials.view",
                organization,
                resource_access_policy=resource_access_policy,
            ) or any(
                has_permission(
                    actor,
                    "telemetry.credentials.view",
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
                    detail="Missing required permission 'telemetry.credentials.view'.",
                    code="permission_denied",
                )

    return visible


def assert_can_manage_ingestion_credential(
    *,
    organization: Organization,
    actor: User,
    service_id: uuid.UUID,
    environment_id: uuid.UUID,
    correlation_id: str = "",
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> tuple[Service, Environment]:
    """Enforce tenant resolution and telemetry.credentials.manage before payload handling."""
    service, environment = _resolve_service_and_environment(
        organization=organization,
        service_id=service_id,
        environment_id=environment_id,
    )
    try:
        require_permission(
            actor,
            "telemetry.credentials.manage",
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
            action="telemetry_credential.manage_denied",
            target_type="environment",
            target_id=environment.id,
            correlation_id=correlation_id,
            exc=exc,
            extra_metadata={"service_id": str(service.id)},
        )
        raise
    return service, environment


def create_ingestion_credential(
    *,
    organization: Organization,
    actor: User,
    service_id: uuid.UUID,
    environment_id: uuid.UUID,
    name: str,
    source_type: str = IngestionCredential.SourceType.GENERIC_WEBHOOK,
    monitoring_module: str = CanonicalModule.SOFTWARE,
    correlation_id: str = "",
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> tuple[IngestionCredential, str]:
    """Create a scoped IngestionCredential and return `(credential, one_time_secret)`."""
    try:
        with transaction.atomic():
            # Canonical lock hierarchy: Organization -> Service -> Environment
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
                "telemetry.credentials.manage",
                organization,
                resource=service,
                environment=environment,
                require_operational=True,
                resource_access_policy=resource_access_policy,
            )

            if service.is_archived:
                raise ValidationError(
                    {"service_id": ["Cannot create ingestion credentials for an archived service."]},
                    code="service_archived",
                )
            if environment.is_archived:
                raise ValidationError(
                    {"environment_id": ["Cannot create ingestion credentials for an archived environment."]},
                    code="environment_archived",
                )
            if (source_type or "").strip().lower() != IngestionCredential.SourceType.GENERIC_WEBHOOK:
                raise ValidationError(
                    {"source_type": ["Only 'generic_webhook' ingestion credentials are supported."]}
                )
            if (monitoring_module or "").strip().lower() != CanonicalModule.SOFTWARE:
                raise ValidationError(
                    {"monitoring_module": ["Only 'software' monitoring module telemetry is supported."]}
                )

            raw_secret = generate_credential_secret()
            credential = IngestionCredential(
                organization=organization,
                service=service,
                environment=environment,
                name=name,
                key_id=generate_credential_key_id(),
                secret_hash=hash_credential_secret(raw_secret),
                source_type=IngestionCredential.SourceType.GENERIC_WEBHOOK,
                monitoring_module=CanonicalModule.SOFTWARE,
                status=IngestionCredential.Status.ACTIVE,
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
                    {"name": ["An active ingestion credential with this name already exists in this organization."]}
                ) from exc

            record_authorization_audit(
                organization=organization,
                actor=actor,
                action="telemetry_credential.created",
                target_type="ingestion_credential",
                target_id=credential.id,
                correlation_id=correlation_id,
                metadata={
                    "service_id": str(service.id),
                    "environment_id": str(environment.id),
                    "key_id": credential.key_id,
                    "source_type": credential.source_type,
                    "monitoring_module": credential.monitoring_module,
                },
            )
            return credential, raw_secret
    except PermissionDenied as exc:
        _record_denied_if_active_member(
            organization=organization,
            actor=actor,
            action="telemetry_credential.create_denied",
            target_type="environment",
            target_id=environment_id,
            correlation_id=correlation_id,
            exc=exc,
            extra_metadata={"service_id": str(service_id)},
        )
        raise


def revoke_ingestion_credential(
    *,
    organization: Organization,
    actor: User,
    credential_id: uuid.UUID,
    correlation_id: str = "",
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> IngestionCredential:
    """Revoke an active IngestionCredential immediately while preserving history."""
    try:
        with transaction.atomic():
            Organization.objects.select_for_update().get(pk=organization.pk)
            credential = (
                IngestionCredential.objects.select_for_update()
                .select_related("service", "environment")
                .filter(organization=organization, pk=credential_id)
                .first()
            )
            if credential is None:
                raise Http404("Ingestion credential not found.")

            actor_membership = require_permission(
                actor,
                "telemetry.credentials.manage",
                organization,
                resource=credential.service,
                environment=credential.environment,
                require_operational=True,
                resource_access_policy=resource_access_policy,
            )

            if not credential.is_active:
                raise ValidationError(
                    {"status": [f"Ingestion credential is already '{credential.status}'."]}
                )

            credential.status = IngestionCredential.Status.REVOKED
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
                action="telemetry_credential.revoked",
                target_type="ingestion_credential",
                target_id=credential.id,
                correlation_id=correlation_id,
                metadata={
                    "service_id": str(credential.service_id),
                    "environment_id": str(credential.environment_id),
                    "key_id": credential.key_id,
                },
            )
            return credential
    except PermissionDenied as exc:
        _record_denied_if_active_member(
            organization=organization,
            actor=actor,
            action="telemetry_credential.revoke_denied",
            target_type="ingestion_credential",
            target_id=credential_id,
            correlation_id=correlation_id,
            exc=exc,
        )
        raise


def rotate_ingestion_credential(
    *,
    organization: Organization,
    actor: User,
    credential_id: uuid.UUID,
    correlation_id: str = "",
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> tuple[IngestionCredential, str]:
    """Rotate an active IngestionCredential atomically, returning `(new_credential, new_secret)`."""
    try:
        with transaction.atomic():
            Organization.objects.select_for_update().get(pk=organization.pk)
            existing = (
                IngestionCredential.objects.select_for_update()
                .select_related("service", "environment")
                .filter(organization=organization, pk=credential_id)
                .first()
            )
            if existing is None:
                raise Http404("Ingestion credential not found.")

            Service.objects.select_for_update().get(pk=existing.service_id)
            Environment.objects.select_for_update().get(pk=existing.environment_id)

            actor_membership = require_permission(
                actor,
                "telemetry.credentials.manage",
                organization,
                resource=existing.service,
                environment=existing.environment,
                require_operational=True,
                resource_access_policy=resource_access_policy,
            )

            if not existing.is_active:
                raise ValidationError(
                    {"status": [f"Only active credentials can be rotated (current: '{existing.status}')."]}
                )
            if existing.service.is_archived:
                raise ValidationError(
                    {"service": ["Cannot rotate ingestion credentials for an archived service."]},
                    code="service_archived",
                )
            if existing.environment.is_archived:
                raise ValidationError(
                    {"environment": ["Cannot rotate ingestion credentials for an archived environment."]},
                    code="environment_archived",
                )

            now = timezone.now()
            existing.status = IngestionCredential.Status.ROTATED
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

            raw_secret = generate_credential_secret()
            rotated = IngestionCredential(
                organization=organization,
                service=existing.service,
                environment=existing.environment,
                name=existing.name,
                key_id=generate_credential_key_id(),
                secret_hash=hash_credential_secret(raw_secret),
                source_type=existing.source_type,
                monitoring_module=existing.monitoring_module,
                status=IngestionCredential.Status.ACTIVE,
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
                action="telemetry_credential.rotated",
                target_type="ingestion_credential",
                target_id=rotated.id,
                correlation_id=correlation_id,
                metadata={
                    "previous_credential_id": str(existing.id),
                    "previous_key_id": existing.key_id,
                    "new_key_id": rotated.key_id,
                    "service_id": str(rotated.service_id),
                    "environment_id": str(rotated.environment_id),
                },
            )
            return rotated, raw_secret
    except PermissionDenied as exc:
        _record_denied_if_active_member(
            organization=organization,
            actor=actor,
            action="telemetry_credential.rotate_denied",
            target_type="ingestion_credential",
            target_id=credential_id,
            correlation_id=correlation_id,
            exc=exc,
        )
        raise


# ---------------------------------------------------------------------------
# Machine Ingestion Policy & Ingestion Pipeline
# ---------------------------------------------------------------------------


def evaluate_machine_ingestion_policy(
    credential: IngestionCredential,
) -> MachineIngestionDecision:
    """Explicit machine ingestion policy (distinct from interactive human RBAC).

    Verifies credential state, source/module bounds, organization operational status,
    same-tenant non-archived Service and Environment, active OrganizationModule(software),
    and active ServiceMonitoringModule(software).
    """
    if not credential.is_active:
        return MachineIngestionDecision(
            False,
            "credential_inactive",
            f"Ingestion credential is '{credential.status}' and cannot ingest telemetry.",
            drf_status.HTTP_401_UNAUTHORIZED,
        )

    if credential.source_type != IngestionCredential.SourceType.GENERIC_WEBHOOK:
        return MachineIngestionDecision(
            False,
            "unsupported_source_type",
            "Ingestion credential source type is not enabled.",
            drf_status.HTTP_403_FORBIDDEN,
        )

    if credential.monitoring_module != CanonicalModule.SOFTWARE:
        return MachineIngestionDecision(
            False,
            "unsupported_monitoring_module",
            "Only software telemetry ingestion is supported in this phase.",
            drf_status.HTTP_403_FORBIDDEN,
        )

    organization = credential.organization
    if not organization.is_operational:
        return MachineIngestionDecision(
            False,
            "organization_not_operational",
            f"Organization is currently {organization.status} and cannot ingest telemetry.",
            drf_status.HTTP_403_FORBIDDEN,
        )

    service = credential.service
    environment = credential.environment
    if service.organization_id != organization.id or environment.service_id != service.id:
        return MachineIngestionDecision(
            False,
            "scope_mismatch",
            "Ingestion credential target scope is inconsistent.",
            drf_status.HTTP_403_FORBIDDEN,
        )

    if service.is_archived:
        return MachineIngestionDecision(
            False,
            "service_archived",
            f"Service '{service.slug}' is archived and cannot ingest telemetry.",
            drf_status.HTTP_403_FORBIDDEN,
        )

    if environment.is_archived:
        return MachineIngestionDecision(
            False,
            "environment_archived",
            f"Environment '{environment.slug}' is archived and cannot ingest telemetry.",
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
            f"Monitoring module 'software' is not assigned and active on service '{service.slug}'.",
            drf_status.HTTP_403_FORBIDDEN,
        )

    return MachineIngestionDecision(
        True,
        "machine_authorized",
        "Authorized for generic software telemetry ingestion.",
        drf_status.HTTP_200_OK,
    )


def _extract_webhook_credentials_from_headers(
    headers: Any,
    query_params: Any | None = None,
) -> tuple[str, str]:
    """Extract `(key_id, raw_secret)` strictly from request headers (never query params)."""
    if query_params:
        forbidden_query_keys = {"key_id", "secret", "token", "api_key", "access_token", "credential"}
        if any(k in query_params for k in forbidden_query_keys):
            raise AuthenticationFailed(
                detail="Webhook credentials must be sent in request headers, not query parameters.",
                code="query_credentials_forbidden",
            )

    auth_header = (headers.get("Authorization") or headers.get("HTTP_AUTHORIZATION") or "").strip()
    header_key_id = (headers.get("X-LogBridge-Key-Id") or headers.get("HTTP_X_LOGBRIDGE_KEY_ID") or "").strip()
    header_secret = (headers.get("X-LogBridge-Secret") or headers.get("HTTP_X_LOGBRIDGE_SECRET") or "").strip()

    if header_key_id and header_secret:
        return header_key_id, header_secret

    if auth_header:
        parts = auth_header.split(None, 1)
        if len(parts) != 2 or parts[0].lower() != "bearer":
            raise AuthenticationFailed(
                detail="Invalid Authorization header format; expected Bearer credential.",
                code="invalid_credential_header",
            )
        bearer_value = parts[1].strip()
        if header_key_id and bearer_value:
            return header_key_id, bearer_value
        if "." in bearer_value:
            key_id, raw_secret = bearer_value.split(".", 1)
            key_id = key_id.strip()
            raw_secret = raw_secret.strip()
            if key_id and raw_secret:
                return key_id, raw_secret

    raise AuthenticationFailed(
        detail="Missing webhook ingestion credentials.",
        code="missing_webhook_credentials",
    )


def authenticate_webhook_credential(
    *,
    headers: Any,
    query_params: Any | None = None,
) -> IngestionCredential:
    """Authenticate an external generic webhook request against IngestionCredential."""
    key_id, raw_secret = _extract_webhook_credentials_from_headers(
        headers=headers,
        query_params=query_params,
    )
    credential = (
        IngestionCredential.objects.select_related("organization", "service", "environment")
        .filter(key_id=key_id)
        .first()
    )
    if credential is None or not credential.verify_secret(raw_secret):
        raise AuthenticationFailed(
            detail="Invalid webhook ingestion credentials.",
            code="invalid_webhook_credentials",
        )
    if not credential.is_active:
        raise AuthenticationFailed(
            detail=f"Webhook ingestion credential has been {credential.status}.",
            code="credential_revoked",
        )
    return credential


def _parse_timestamp_value(raw_value: Any, *, field_name: str, now: datetime) -> datetime:
    """Parse ISO-8601 string or epoch seconds and validate bounded replay/skew window."""
    if isinstance(raw_value, bool) or raw_value is None:
        raise NormalizationError(
            "invalid_timestamp",
            f"Field '{field_name}' must be an ISO-8601 timestamp string or epoch seconds.",
        )

    parsed: datetime | None = None
    if isinstance(raw_value, int | float):
        if not math.isfinite(raw_value):
            raise NormalizationError(
                "invalid_timestamp",
                f"Field '{field_name}' must be a finite numeric epoch timestamp.",
            )
        # Heuristic: treat large numbers (> 1e12) as epoch milliseconds.
        epoch_seconds = raw_value / 1000.0 if abs(raw_value) > 1_000_000_000_000 else float(raw_value)
        try:
            parsed = datetime.fromtimestamp(epoch_seconds, tz=UTC)
        except (OverflowError, OSError, ValueError) as exc:
            raise NormalizationError(
                "invalid_timestamp",
                f"Field '{field_name}' epoch value is out of valid range.",
            ) from exc
    elif isinstance(raw_value, str):
        candidate = raw_value.strip()
        if not candidate:
            raise NormalizationError(
                "invalid_timestamp",
                f"Field '{field_name}' cannot be empty.",
            )
        if candidate.endswith("Z"):
            candidate = candidate[:-1] + "+00:00"
        try:
            parsed = datetime.fromisoformat(candidate)
        except ValueError as exc:
            raise NormalizationError(
                "invalid_timestamp",
                f"Field '{field_name}' must be valid ISO-8601 format.",
            ) from exc
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=UTC)
        else:
            parsed = parsed.astimezone(UTC)
    else:
        raise NormalizationError(
            "invalid_timestamp",
            f"Field '{field_name}' must be a string or number.",
        )

    min_allowed = now - timedelta(days=MAX_TIMESTAMP_PAST_AGE_DAYS)
    max_allowed = now + timedelta(seconds=MAX_TIMESTAMP_FUTURE_SKEW_SECONDS)
    if parsed < min_allowed or parsed > max_allowed:
        raise NormalizationError(
            "timestamp_out_of_bounds",
            (
                f"Timestamp '{field_name}' falls outside allowed ingestion window "
                f"(-{MAX_TIMESTAMP_PAST_AGE_DAYS}d to +{MAX_TIMESTAMP_FUTURE_SKEW_SECONDS}s)."
            ),
        )
    return parsed


def _validate_json_structure(value: Any, *, depth: int = 1, key_budget: list[int] | None = None) -> None:
    """Enforce bounded JSON depth and total key count against payload DoS."""
    if key_budget is None:
        key_budget = [MAX_TELEMETRY_OBJECT_KEYS]
    if depth > MAX_TELEMETRY_JSON_DEPTH:
        raise ValidationError(
            {"payload": [f"JSON nesting depth exceeds maximum of {MAX_TELEMETRY_JSON_DEPTH}."]}
        )
    if isinstance(value, dict):
        key_budget[0] -= len(value)
        if key_budget[0] < 0:
            raise ValidationError(
                {"payload": [f"JSON object key count exceeds maximum of {MAX_TELEMETRY_OBJECT_KEYS}."]}
            )
        for child in value.values():
            _validate_json_structure(child, depth=depth + 1, key_budget=key_budget)
    elif isinstance(value, list):
        for child in value:
            _validate_json_structure(child, depth=depth + 1, key_budget=key_budget)


def _reject_nonstandard_json_constant(token: str) -> Any:
    raise ValueError(f"Non-standard JSON constant '{token}' is not allowed.")


def validate_webhook_request(
    *,
    content_type: str,
    raw_body: bytes,
    headers: Any | None = None,
    now: datetime | None = None,
) -> ValidatedWebhookRequest:
    """Validate Content-Type, byte size limit, header timestamp (if present), and JSON structure."""
    resolved_now = (now or timezone.now()).astimezone(UTC)

    normalized_ct = (content_type or "").split(";", 1)[0].strip().lower()
    if normalized_ct != "application/json":
        raise UnsupportedMediaTypeError()

    if raw_body is None or len(raw_body) == 0:
        raise ValidationError({"payload": ["Telemetry webhook request body cannot be empty."]})

    payload_bytes = len(raw_body)
    if payload_bytes > MAX_TELEMETRY_PAYLOAD_BYTES:
        raise PayloadTooLargeError()

    if headers:
        header_ts = (headers.get("X-LogBridge-Timestamp") or headers.get("HTTP_X_LOGBRIDGE_TIMESTAMP") or "").strip()
        if header_ts:
            numeric_candidate: Any = header_ts
            try:
                numeric_candidate = float(header_ts)
            except ValueError:
                numeric_candidate = header_ts
            try:
                _parse_timestamp_value(
                    numeric_candidate,
                    field_name="X-LogBridge-Timestamp",
                    now=resolved_now,
                )
            except NormalizationError as exc:
                raise ValidationError({"timestamp": [exc.message]}, code=exc.code) from exc

    try:
        decoded_text = raw_body.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ValidationError({"payload": ["Webhook payload must be valid UTF-8 JSON."]}) from exc

    try:
        parsed = json.loads(decoded_text, parse_constant=_reject_nonstandard_json_constant)
    except ValueError as exc:
        raise ValidationError({"payload": [f"Malformed JSON payload: {exc}"]}) from exc

    if not isinstance(parsed, dict):
        raise ValidationError({"payload": ["Webhook JSON payload root must be a JSON object."]})

    _validate_json_structure(parsed)
    payload_hash = hashlib.sha256(raw_body).hexdigest()

    return ValidatedWebhookRequest(
        content_type=normalized_ct,
        payload_bytes=payload_bytes,
        payload_hash=payload_hash,
        payload=parsed,
        received_at=resolved_now,
    )


def _sanitize_attribute_value(value: Any) -> Any:
    """Recursively sanitize nested dicts and lists inside attribute values."""
    if isinstance(value, dict):
        return _sanitize_attributes(value)
    if isinstance(value, list):
        return [_sanitize_attribute_value(item) for item in value]
    return value


def _sanitize_attributes(raw_attrs: Any) -> dict[str, Any]:
    """Strip reserved platform routing keys and sensitive secret-like fields recursively."""
    if not isinstance(raw_attrs, dict):
        return {}
    sanitized: dict[str, Any] = {}
    for key, value in raw_attrs.items():
        key_str = str(key).strip()
        if not key_str:
            continue
        lowered = key_str.lower()
        if lowered in RESERVED_ATTRIBUTE_KEYS:
            continue
        if any(marker in lowered for marker in SENSITIVE_ATTRIBUTE_SUBSTRINGS):
            continue
        sanitized[key_str] = _sanitize_attribute_value(value)
    return sanitized


def normalize_generic_webhook_payload(
    *,
    payload: dict[str, Any],
    received_at: datetime,
) -> dict[str, Any]:
    """Normalize validated generic JSON webhook payload into canonical LogEvent fields."""
    if not isinstance(payload, dict):
        raise NormalizationError("malformed_payload", "Payload must be a JSON object.")

    raw_event_type = payload.get("event_type")
    if raw_event_type is None:
        raw_event_type = payload.get("type")
    if raw_event_type is None:
        event_type = "log"
    elif isinstance(raw_event_type, str) and raw_event_type.strip():
        event_type = raw_event_type.strip()
        if len(event_type) > 120:
            raise NormalizationError(
                "invalid_event_type",
                "Field 'event_type' exceeds maximum length of 120 characters.",
            )
    else:
        raise NormalizationError(
            "invalid_event_type",
            "Field 'event_type' must be a non-empty string.",
        )

    raw_severity = payload.get("severity")
    if raw_severity is None:
        raw_severity = payload.get("level")
    if raw_severity is None:
        severity = LogEvent.Severity.INFO
    elif isinstance(raw_severity, str) and raw_severity.strip().lower() in SEVERITY_ALIASES:
        severity = SEVERITY_ALIASES[raw_severity.strip().lower()]
    else:
        raise NormalizationError(
            "invalid_severity",
            "Field 'severity'/'level' must be one of: debug, info, warning, error, critical.",
        )

    raw_message = payload.get("message")
    if raw_message is None:
        raw_message = payload.get("msg")
    if not isinstance(raw_message, str) or not raw_message.strip():
        raise NormalizationError(
            "invalid_message",
            "Field 'message' must be a non-empty string.",
        )
    message = raw_message.strip()
    if len(message) > MAX_LOG_MESSAGE_LENGTH:
        raise NormalizationError(
            "invalid_message",
            f"Field 'message' exceeds maximum length of {MAX_LOG_MESSAGE_LENGTH} characters.",
        )

    raw_event_id = payload.get("event_id")
    if raw_event_id is None:
        raw_event_id = payload.get("id")
    if raw_event_id is None:
        source_event_id = ""
    elif isinstance(raw_event_id, str | int) and not isinstance(raw_event_id, bool):
        source_event_id = str(raw_event_id).strip()
        if len(source_event_id) > 255:
            raise NormalizationError(
                "invalid_event_id",
                "Field 'event_id' exceeds maximum length of 255 characters.",
            )
    else:
        raise NormalizationError(
            "invalid_event_id",
            "Field 'event_id' must be a string or integer.",
        )

    raw_occurred_at = payload.get("occurred_at")
    if raw_occurred_at is None:
        raw_occurred_at = payload.get("timestamp")
    if raw_occurred_at is None:
        occurred_at = received_at.astimezone(UTC)
    else:
        ts_field = "occurred_at" if "occurred_at" in payload else "timestamp"
        occurred_at = _parse_timestamp_value(raw_occurred_at, field_name=ts_field, now=received_at)

    explicit_attributes = payload.get("attributes")
    if explicit_attributes is not None and not isinstance(explicit_attributes, dict):
        raise NormalizationError(
            "invalid_attributes",
            "Field 'attributes' must be a JSON object when provided.",
        )

    merged_attributes: dict[str, Any] = {}
    if isinstance(explicit_attributes, dict):
        merged_attributes.update(explicit_attributes)
    for key, val in payload.items():
        if key not in CANONICAL_ENVELOPE_KEYS:
            merged_attributes.setdefault(key, val)

    sanitized_attributes = _sanitize_attributes(merged_attributes)

    return {
        "source_event_id": source_event_id,
        "event_type": event_type,
        "severity": severity,
        "message": message,
        "occurred_at": occurred_at,
        "attributes": sanitized_attributes,
    }


def compute_event_fingerprint(
    *,
    organization_id: uuid.UUID,
    service_id: uuid.UUID,
    environment_id: uuid.UUID,
    source: str,
    normalized: dict[str, Any],
) -> str:
    """Compute deterministic tenant/service/environment-pinned SHA-256 deduplication fingerprint."""
    source_event_id = normalized.get("source_event_id") or ""
    if source_event_id:
        basis: dict[str, Any] = {
            "v": 1,
            "kind": "source_event_id",
            "org": str(organization_id),
            "svc": str(service_id),
            "env": str(environment_id),
            "source": source,
            "source_event_id": source_event_id,
        }
    else:
        basis = {
            "v": 1,
            "kind": "content_digest",
            "org": str(organization_id),
            "svc": str(service_id),
            "env": str(environment_id),
            "source": source,
            "event_type": normalized["event_type"],
            "severity": normalized["severity"],
            "message": normalized["message"],
            "occurred_at": normalized["occurred_at"].astimezone(UTC).isoformat(),
            "attributes": normalized["attributes"],
        }
    canonical = json.dumps(basis, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def persist_raw_telemetry_record(
    *,
    credential: IngestionCredential,
    validated: ValidatedWebhookRequest,
) -> RawTelemetryRecord:
    """Persist validated raw telemetry payload in its own transaction before processing."""
    with transaction.atomic():
        raw_record = RawTelemetryRecord(
            organization=credential.organization,
            credential=credential,
            monitoring_module=credential.monitoring_module,
            service=credential.service,
            environment=credential.environment,
            source_identifier=credential.source_type,
            received_at=validated.received_at,
            content_type=validated.content_type,
            payload_bytes=validated.payload_bytes,
            payload=validated.payload,
            payload_hash=validated.payload_hash,
            processing_status=RawTelemetryRecord.ProcessingStatus.RECEIVED,
            attempt_count=1,
        )
        raw_record.full_clean()
        raw_record.save()

        IngestionCredential.objects.filter(pk=credential.pk).update(
            last_used_at=validated.received_at,
            updated_at=timezone.now(),
        )
        return raw_record


def _mark_raw_record_failed(
    *,
    raw_record_id: uuid.UUID,
    reason_code: str,
    detail: str,
) -> RawTelemetryRecord:
    """Transition a RawTelemetryRecord to FAILED with diagnostic reason without deleting it."""
    with transaction.atomic():
        locked = RawTelemetryRecord.objects.select_for_update(of=("self",), no_key=True).get(pk=raw_record_id)
        locked.processing_status = RawTelemetryRecord.ProcessingStatus.FAILED
        locked.failure_reason_code = (reason_code or "processing_failed")[:64]
        locked.failure_detail = detail[:2000]
        locked.processed_at = timezone.now()
        locked.save(
            update_fields=[
                "processing_status",
                "failure_reason_code",
                "failure_detail",
                "processed_at",
                "updated_at",
            ]
        )
        return locked


def process_raw_telemetry_record(raw_record: RawTelemetryRecord) -> IngestionResult:
    """Evaluate machine policy, normalize, deduplicate, and persist LogEvent for raw_record."""
    credential = (
        IngestionCredential.objects.select_related("organization", "service", "environment")
        .get(pk=raw_record.credential_id)
    )
    decision = evaluate_machine_ingestion_policy(credential)
    if not decision.allowed:
        _mark_raw_record_failed(
            raw_record_id=raw_record.id,
            reason_code=decision.code,
            detail=decision.reason,
        )
        if decision.http_status == drf_status.HTTP_401_UNAUTHORIZED:
            raise AuthenticationFailed(detail=decision.reason, code=decision.code)
        raise PermissionDenied(detail=decision.reason, code=decision.code)

    try:
        normalized = normalize_generic_webhook_payload(
            payload=raw_record.payload,
            received_at=raw_record.received_at,
        )
    except NormalizationError as exc:
        _mark_raw_record_failed(
            raw_record_id=raw_record.id,
            reason_code=exc.code,
            detail=exc.message,
        )
        raise ValidationError({"payload": [exc.message]}, code=exc.code) from exc

    fingerprint = compute_event_fingerprint(
        organization_id=raw_record.organization_id,
        service_id=raw_record.service_id,
        environment_id=raw_record.environment_id,
        source=raw_record.source_identifier,
        normalized=normalized,
    )

    with transaction.atomic():
        locked_raw = (
            RawTelemetryRecord.objects.select_for_update(of=("self",), no_key=True)
            .select_related("organization", "service", "environment")
            .get(pk=raw_record.id)
        )
        existing_event = LogEvent.objects.filter(
            organization_id=locked_raw.organization_id,
            service_id=locked_raw.service_id,
            environment_id=locked_raw.environment_id,
            fingerprint=fingerprint,
        ).first()
        if existing_event is not None:
            now = timezone.now()
            locked_raw.processing_status = RawTelemetryRecord.ProcessingStatus.DUPLICATE
            locked_raw.failure_reason_code = ""
            locked_raw.failure_detail = ""
            locked_raw.processed_at = now
            locked_raw.save(
                update_fields=[
                    "processing_status",
                    "failure_reason_code",
                    "failure_detail",
                    "processed_at",
                    "updated_at",
                ]
            )
            return IngestionResult(
                status="duplicate",
                deduplicated=True,
                raw_record=locked_raw,
                log_event=existing_event,
            )

        log_event = LogEvent(
            organization=locked_raw.organization,
            service=locked_raw.service,
            environment=locked_raw.environment,
            raw_record=locked_raw,
            integration=locked_raw.integration,
            monitoring_module=locked_raw.monitoring_module,
            source=locked_raw.source_identifier,
            source_event_id=normalized["source_event_id"],
            event_type=normalized["event_type"],
            severity=normalized["severity"],
            message=normalized["message"],
            occurred_at=normalized["occurred_at"],
            received_at=locked_raw.received_at,
            attributes=normalized["attributes"],
            fingerprint=fingerprint,
        )
        try:
            log_event.full_clean()
        except DjangoValidationError as exc:
            _mark_raw_record_failed(
                raw_record_id=locked_raw.id,
                reason_code="event_validation_failed",
                detail=str(exc),
            )
            _raise_drf_validation(exc)

        try:
            with transaction.atomic():
                log_event.save()
            deduplicated = False
        except IntegrityError:
            existing_event = LogEvent.objects.get(
                organization_id=locked_raw.organization_id,
                service_id=locked_raw.service_id,
                environment_id=locked_raw.environment_id,
                fingerprint=fingerprint,
            )
            log_event = existing_event
            deduplicated = True

        now = timezone.now()
        locked_raw.processing_status = (
            RawTelemetryRecord.ProcessingStatus.DUPLICATE
            if deduplicated
            else RawTelemetryRecord.ProcessingStatus.PROCESSED
        )
        locked_raw.failure_reason_code = ""
        locked_raw.failure_detail = ""
        locked_raw.processed_at = now
        locked_raw.save(
            update_fields=[
                "processing_status",
                "failure_reason_code",
                "failure_detail",
                "processed_at",
                "updated_at",
            ]
        )

    if not deduplicated:
        from apps.alerts.services import evaluate_alerts_for_log_event

        evaluate_alerts_for_log_event(log_event)

    return IngestionResult(
        status="duplicate" if deduplicated else "processed",
        deduplicated=deduplicated,
        raw_record=locked_raw,
        log_event=log_event,
    )


def ingest_generic_webhook(
    *,
    headers: Any,
    content_type: str,
    raw_body: bytes,
    query_params: Any | None = None,
) -> IngestionResult:
    """Execute the end-to-end synchronous Phase 5.4 generic software webhook pipeline."""
    credential = authenticate_webhook_credential(
        headers=headers,
        query_params=query_params,
    )
    validated = validate_webhook_request(
        content_type=content_type,
        raw_body=raw_body,
        headers=headers,
    )
    raw_record = persist_raw_telemetry_record(
        credential=credential,
        validated=validated,
    )
    return process_raw_telemetry_record(raw_record)


def reprocess_raw_telemetry_record(
    *,
    raw_record_id: uuid.UUID,
) -> IngestionResult:
    """Safely retry processing only for FAILED RawTelemetryRecord entries with retryable causes."""
    with transaction.atomic():
        raw_record = (
            RawTelemetryRecord.objects.select_for_update(of=("self",), no_key=True)
            .filter(pk=raw_record_id)
            .first()
        )
        if raw_record is None:
            raise Http404("Raw telemetry record not found.")

        if raw_record.processing_status != RawTelemetryRecord.ProcessingStatus.FAILED:
            raise ValidationError(
                {
                    "processing_status": [
                        f"Only failed telemetry records can be reprocessed (current: '{raw_record.processing_status}')."
                    ]
                },
                code="record_not_retryable",
            )

        if raw_record.failure_reason_code not in RETRYABLE_FAILURE_REASON_CODES:
            raise ValidationError(
                {
                    "failure_reason_code": [
                        f"Failure reason '{raw_record.failure_reason_code}' is non-retryable."
                    ]
                },
                code="non_retryable_failure",
            )

        raw_record.attempt_count += 1
        raw_record.save(update_fields=["attempt_count", "updated_at"])

    return process_raw_telemetry_record(raw_record)


# ---------------------------------------------------------------------------
# Organization-Facing Telemetry Query Services (Human RBAC Protected)
# ---------------------------------------------------------------------------


def _resolve_optional_telemetry_scope_filter(
    *,
    organization: Organization,
    actor: User,
    service_id: uuid.UUID | None,
    environment_id: uuid.UUID | None,
) -> tuple[Service | None, Environment | None]:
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
    return filter_service, filter_env


def _assert_telemetry_view_permission(
    *,
    actor: User,
    organization: Organization,
    permission_code: str,
    filter_service: Service | None,
    filter_env: Environment | None,
    resource_access_policy: ResourceAccessPolicy | None,
) -> None:
    if filter_env is not None:
        require_permission(
            actor,
            permission_code,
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
            permission_code,
            organization,
            resource=filter_service,
            resource_access_policy=resource_access_policy,
        ) or any(
            has_permission(
                actor,
                permission_code,
                organization,
                resource=filter_service,
                environment=env,
                resource_access_policy=resource_access_policy,
            )
            for env in service_envs
        )
        if not allowed_any:
            raise PermissionDenied(
                detail=f"Missing required permission '{permission_code}'.",
                code="permission_denied",
            )
        return

    allowed_any = has_permission(
        actor,
        permission_code,
        organization,
        resource_access_policy=resource_access_policy,
    ) or any(
        has_permission(
            actor,
            permission_code,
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
            detail=f"Missing required permission '{permission_code}'.",
            code="permission_denied",
        )


def _resolve_allowed_telemetry_environment_ids(
    *,
    actor: User,
    organization: Organization,
    permission_code: str,
    filter_service: Service | None,
    filter_env: Environment | None,
    resource_access_policy: ResourceAccessPolicy | None,
    permission_evaluator: Any | None = None,
) -> list[uuid.UUID]:
    """Resolve permitted Environment IDs for DB-level filtering before pagination/slicing."""
    use_eval = (
        permission_evaluator is not None
        and permission_evaluator.user == actor
        and permission_evaluator.organization.pk == organization.pk
    )

    def _has_perm(*, resource: Service | None = None, environment: Environment | None = None) -> bool:
        if use_eval:
            return bool(
                permission_evaluator.has_permission(
                    permission_code,
                    resource=resource,
                    environment=environment,
                )
            )
        return has_permission(
            actor,
            permission_code,
            organization,
            resource=resource,
            environment=environment,
            resource_access_policy=resource_access_policy,
        )

    if filter_env is not None:
        if use_eval:
            permission_evaluator.require_permission(
                permission_code,
                resource=filter_env.service,
                environment=filter_env,
            )
        else:
            require_permission(
                actor,
                permission_code,
                organization,
                resource=filter_env.service,
                environment=filter_env,
                resource_access_policy=resource_access_policy,
            )
        return [filter_env.id]

    if filter_service is not None:
        service_envs = list(Environment.objects.select_related("service").filter(service=filter_service))
        allowed_env_ids = [
            env.id
            for env in service_envs
            if _has_perm(resource=filter_service, environment=env)
        ]
        if not allowed_env_ids and not _has_perm(resource=filter_service):
            raise PermissionDenied(
                detail=f"Missing required permission '{permission_code}'.",
                code="permission_denied",
            )
        return allowed_env_ids

    org_envs = list(
        Environment.objects.select_related("service").filter(service__organization=organization)
    )
    allowed_env_ids = [
        env.id
        for env in org_envs
        if _has_perm(resource=env.service, environment=env)
    ]
    if not allowed_env_ids:
        if use_eval:
            permission_evaluator.require_permission(permission_code)
        else:
            _assert_telemetry_view_permission(
                actor=actor,
                organization=organization,
                permission_code=permission_code,
                filter_service=None,
                filter_env=None,
                resource_access_policy=resource_access_policy,
            )
    return allowed_env_ids


def list_log_events(
    *,
    organization: Organization,
    actor: User,
    service_id: uuid.UUID | None = None,
    environment_id: uuid.UUID | None = None,
    severity: str | None = None,
    event_type: str | None = None,
    source: str | None = None,
    trace_id: str | None = None,
    search: str | None = None,
    since: datetime | None = None,
    until: datetime | None = None,
    limit: int = 200,
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> list[LogEvent]:
    """List recent sanitized LogEvents authorized for actor without exposing RawTelemetryRecord."""
    filter_service, filter_env = _resolve_optional_telemetry_scope_filter(
        organization=organization,
        actor=actor,
        service_id=service_id,
        environment_id=environment_id,
    )
    if since is not None and until is not None and since > until:
        raise ValidationError({"since": ["'since' must be earlier than or equal to 'until'."]})

    allowed_env_ids = _resolve_allowed_telemetry_environment_ids(
        actor=actor,
        organization=organization,
        permission_code="telemetry.logs.view",
        filter_service=filter_service,
        filter_env=filter_env,
        resource_access_policy=resource_access_policy,
    )

    bounded_limit = max(1, min(int(limit), 500))
    now = timezone.now()
    effective_since = since if since is not None else now - timedelta(days=MAX_TIMESTAMP_PAST_AGE_DAYS)

    if not allowed_env_ids:
        return []

    qs = (
        LogEvent.objects.select_related("service", "environment")
        .filter(
            organization=organization,
            environment_id__in=allowed_env_ids,
            occurred_at__gte=effective_since,
        )
        .order_by("-occurred_at", "-created_at")
    )
    if until is not None:
        qs = qs.filter(occurred_at__lte=until)
    if filter_service is not None:
        qs = qs.filter(service=filter_service)
    if filter_env is not None:
        qs = qs.filter(environment=filter_env)
    if severity:
        norm_sev = severity.strip().lower()
        if norm_sev not in LogEvent.Severity.values:
            raise ValidationError({"severity": [f"Unsupported severity '{severity}'."]})
        qs = qs.filter(severity=norm_sev)
    if event_type:
        cleaned_et = event_type.strip()[:120]
        if cleaned_et:
            qs = qs.filter(event_type__iexact=cleaned_et)
    if source:
        qs = qs.filter(source=source.strip())
    if trace_id:
        cleaned_trace = trace_id.strip()[:128]
        if cleaned_trace:
            qs = qs.filter(
                Q(**{"attributes__otel.trace_id__iexact": cleaned_trace})
                | Q(attributes__trace_id__iexact=cleaned_trace)
                | Q(attributes__correlation_id__iexact=cleaned_trace)
            )
    if search:
        term = search.strip()[:120]
        if term:
            qs = qs.filter(
                Q(message__icontains=term)
                | Q(event_type__icontains=term)
                | Q(**{"attributes__otel.trace_id__icontains": term})
                | Q(attributes__trace_id__icontains=term)
            )

    return list(qs[:bounded_limit])


def list_metric_series(
    *,
    organization: Organization,
    actor: User,
    service_id: uuid.UUID | None = None,
    environment_id: uuid.UUID | None = None,
    name: str | None = None,
    metric_type: str | None = None,
    search: str | None = None,
    limit: int = 200,
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> list[MetricSeries]:
    """List normalized MetricSeries authorized for actor within organization."""
    filter_service, filter_env = _resolve_optional_telemetry_scope_filter(
        organization=organization,
        actor=actor,
        service_id=service_id,
        environment_id=environment_id,
    )
    allowed_env_ids = _resolve_allowed_telemetry_environment_ids(
        actor=actor,
        organization=organization,
        permission_code="telemetry.metrics.view",
        filter_service=filter_service,
        filter_env=filter_env,
        resource_access_policy=resource_access_policy,
    )
    bounded_limit = max(1, min(int(limit), 500))

    if not allowed_env_ids:
        return []

    qs = (
        MetricSeries.objects.select_related("service", "environment")
        .filter(organization=organization, environment_id__in=allowed_env_ids)
        .order_by("name", "-last_point_at", "-created_at")
    )
    if filter_service is not None:
        qs = qs.filter(service=filter_service)
    if filter_env is not None:
        qs = qs.filter(environment=filter_env)
    if name:
        qs = qs.filter(name=name.strip())
    if metric_type:
        norm_type = metric_type.strip().lower()
        if norm_type not in MetricSeries.MetricType.values:
            raise ValidationError({"metric_type": [f"Unsupported metric_type '{metric_type}'."]})
        qs = qs.filter(metric_type=norm_type)
    if search:
        term = search.strip()[:120]
        if term:
            qs = qs.filter(Q(name__icontains=term) | Q(description__icontains=term))

    return list(qs[:bounded_limit])


def list_metric_points(
    *,
    organization: Organization,
    actor: User,
    series_id: uuid.UUID,
    since: datetime | None = None,
    until: datetime | None = None,
    limit: int = 500,
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> tuple[MetricSeries, list[MetricPoint]]:
    """Retrieve bounded time-range MetricPoint samples for an authorized MetricSeries."""
    membership = OrganizationMembership.objects.filter(
        organization=organization,
        user=actor,
        status=OrganizationMembership.Status.ACTIVE,
    ).first()
    if membership is None:
        raise Http404("Organization not found.")

    series = (
        MetricSeries.objects.select_related("service", "environment")
        .filter(organization=organization, pk=series_id)
        .first()
    )
    if series is None:
        raise Http404("Metric series not found.")

    require_permission(
        actor,
        "telemetry.metrics.view",
        organization,
        resource=series.service,
        environment=series.environment,
        resource_access_policy=resource_access_policy,
    )

    if since is not None and until is not None and since > until:
        raise ValidationError({"since": ["'since' must be earlier than or equal to 'until'."]})

    bounded_limit = max(1, min(int(limit), 1000))
    now = timezone.now()
    effective_since = since if since is not None else now - timedelta(days=MAX_TIMESTAMP_PAST_AGE_DAYS)

    qs = MetricPoint.objects.filter(
        organization=organization,
        series=series,
        timestamp__gte=effective_since,
    ).order_by("-timestamp", "-created_at")
    if until is not None:
        qs = qs.filter(timestamp__lte=until)

    points = list(reversed(list(qs[:bounded_limit])))
    return series, points
