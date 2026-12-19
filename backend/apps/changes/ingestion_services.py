"""Transactional services for CI/CD change event ingestion and webhook credentials.

Enforces:
- HMAC-SHA256 request verification with constant-time comparison and replay window.
- Zero plaintext signing secrets persisted in PostgreSQL (domain-separated HKDF-SHA256
  derivation with per-credential random 32-byte salt and fail-closed SHA-256 hash check).
- Strict tenant authority derived solely from the authenticated credential.
- Optional credential pinning by provider, service, and environment.
- Atomic, concurrency-safe idempotency via partial unique constraint
  ``uniq_chg_event_webhook_ext_id`` on ``(organization, provider, external_event_id)``.
- Strict RBAC (``change.create`` + ``integration.secret.manage`` for mutations;
  ``change.view`` + ``integration.view``/``integration.secret.manage`` for listing)
  and immutable authorization audit logging without ever logging secret material.
"""

from __future__ import annotations

import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import IntegrityError, transaction
from django.http import Http404
from django.utils import timezone
from rest_framework import status as drf_status
from rest_framework.exceptions import (
    APIException,
    AuthenticationFailed,
    NotFound,
    PermissionDenied,
    ValidationError,
)

from apps.accounts.models import User
from apps.changes.engine import (
    DEFAULT_MAX_DEPENDENCY_DEPTH,
    compute_change_impact_payload,
)
from apps.changes.ingestion_core import (
    DEFAULT_CHANGE_WEBHOOK_MAX_SKEW_SECONDS,
    FORBIDDEN_QUERY_CREDENTIAL_KEYS,
    MAX_CHANGE_WEBHOOK_PAYLOAD_BYTES,
    ChangeIngestionValidationError,
    NormalizedServiceTarget,
    derive_webhook_signing_secret,
    hash_signing_secret,
    normalize_provider,
    normalize_webhook_payload,
    verify_signing_secret_hash,
    verify_webhook_signature,
)
from apps.changes.models import (
    DEFAULT_ANALYSIS_WINDOW_MINUTES,
    ChangeEvent,
    ChangeEventService,
    ChangeImpactAnalysis,
    ChangeIngestionCredential,
    generate_change_credential_key_id,
    generate_change_credential_salt,
)
from apps.organizations.models import Organization, OrganizationMembership
from apps.rbac.engine import has_permission, require_permission
from apps.rbac.models import AuthorizationAuditLog
from apps.rbac.resource_access import ResourceAccessPolicy
from apps.rbac.services import (
    _raise_drf_validation,
    _record_denied_if_active_member,
    record_authorization_audit,
)
from apps.services.models import Environment, Service


class ChangeWebhookPayloadTooLargeError(APIException):
    """413 Payload Too Large response for oversized change webhook deliveries."""

    status_code = drf_status.HTTP_413_REQUEST_ENTITY_TOO_LARGE
    default_detail = (
        f"Webhook payload exceeds maximum allowed size of {MAX_CHANGE_WEBHOOK_PAYLOAD_BYTES} bytes."
    )
    default_code = "payload_too_large"


class ChangeWebhookUnsupportedMediaTypeError(APIException):
    """415 Unsupported Media Type response for non-JSON change webhook deliveries."""

    status_code = drf_status.HTTP_415_UNSUPPORTED_MEDIA_TYPE
    default_detail = "Unsupported Content-Type; 'application/json' is required."
    default_code = "unsupported_media_type"


class ChangeWebhookConflictError(APIException):
    """409 Conflict response when an external_event_id is reused with conflicting attributes."""

    status_code = drf_status.HTTP_409_CONFLICT
    default_detail = (
        "An ingested change event with this provider and external_event_id already exists "
        "with different targets or attributes."
    )
    default_code = "idempotency_conflict"


@dataclass(frozen=True)
class ChangeWebhookIngestionResult:
    """Result envelope returned by ``ingest_change_webhook``."""

    status: str
    idempotent_replay: bool
    change_event: ChangeEvent
    organization: Organization
    affected_services: list[dict[str, str | None]]
    analysis_id: uuid.UUID | None


def _get_webhook_master_key() -> str:
    configured = (getattr(settings, "CHANGE_WEBHOOK_SIGNING_KEY", "") or "").strip()
    if configured:
        return configured
    secret_key = (getattr(settings, "SECRET_KEY", "") or "").strip()
    if not secret_key:
        raise ImproperlyConfigured(
            "Either CHANGE_WEBHOOK_SIGNING_KEY or DJANGO_SECRET_KEY must be configured."
        )
    return secret_key


def _get_max_skew_seconds() -> int:
    raw = getattr(
        settings,
        "CHANGE_WEBHOOK_MAX_SKEW_SECONDS",
        DEFAULT_CHANGE_WEBHOOK_MAX_SKEW_SECONDS,
    )
    try:
        return max(1, int(raw))
    except (TypeError, ValueError):
        return DEFAULT_CHANGE_WEBHOOK_MAX_SKEW_SECONDS


def _require_active_membership(organization: Organization, actor: User) -> OrganizationMembership:
    membership = OrganizationMembership.objects.filter(
        organization=organization,
        user=actor,
        status=OrganizationMembership.Status.ACTIVE,
    ).first()
    if membership is None:
        raise Http404("Organization not found.")
    return membership


def _can_view_credential(
    *,
    actor: User,
    organization: Organization,
    credential: ChangeIngestionCredential,
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> bool:
    can_view_changes = has_permission(
        actor,
        "change.view",
        organization,
        resource=credential.service,
        environment=credential.environment,
        resource_access_policy=resource_access_policy,
    )
    if not can_view_changes:
        return False
    return has_permission(
        actor,
        "integration.view",
        organization,
        resource=credential.service,
        environment=credential.environment,
        resource_access_policy=resource_access_policy,
    ) or has_permission(
        actor,
        "integration.secret.manage",
        organization,
        resource=credential.service,
        environment=credential.environment,
        resource_access_policy=resource_access_policy,
    )


def _require_manage_credential_permissions(
    *,
    actor: User,
    organization: Organization,
    service: Service | None,
    environment: Environment | None,
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> OrganizationMembership:
    membership = require_permission(
        actor,
        "change.create",
        organization,
        resource=service,
        environment=environment,
        require_operational=True,
        resource_access_policy=resource_access_policy,
    )
    require_permission(
        actor,
        "integration.secret.manage",
        organization,
        resource=service,
        environment=environment,
        require_operational=True,
        resource_access_policy=resource_access_policy,
    )
    return membership


def list_change_ingestion_credentials(
    *,
    organization: Organization,
    actor: User,
    status_filter: str | None = None,
    service_id: uuid.UUID | None = None,
    environment_id: uuid.UUID | None = None,
    provider: str | None = None,
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> list[ChangeIngestionCredential]:
    """List change webhook credentials visible to ``actor`` inside ``organization``."""
    _require_active_membership(organization, actor)

    filter_service: Service | None = None
    filter_env: Environment | None = None
    if service_id is not None:
        filter_service = Service.objects.filter(organization=organization, pk=service_id).first()
        if filter_service is None:
            raise Http404("Service not found.")
    if environment_id is not None:
        filter_env = (
            Environment.objects.select_related("service")
            .filter(service__organization=organization, pk=environment_id)
            .first()
        )
        if filter_env is None:
            raise Http404("Environment not found.")
        if filter_service is not None and filter_env.service_id != filter_service.id:
            raise ValidationError(
                {"environment_id": ["Environment does not belong to the specified service."]}
            )
        if filter_service is None:
            filter_service = filter_env.service

    cleaned_status = (status_filter or "").strip().lower()
    if cleaned_status and cleaned_status not in ChangeIngestionCredential.Status.values:
        raise ValidationError({"status": [f"Unsupported status '{status_filter}'."]})

    cleaned_provider = ""
    if provider and provider.strip():
        try:
            cleaned_provider = normalize_provider(provider, field="provider")
        except ChangeIngestionValidationError as exc:
            raise ValidationError({"provider": [exc.message]}) from exc

    qs = (
        ChangeIngestionCredential.objects.select_related(
            "service",
            "environment",
            "created_by",
            "revoked_by",
        )
        .filter(organization=organization)
        .order_by("-created_at")
    )
    if cleaned_status:
        qs = qs.filter(status=cleaned_status)
    if filter_service is not None:
        qs = qs.filter(service=filter_service)
    if filter_env is not None:
        qs = qs.filter(environment=filter_env)
    if cleaned_provider:
        qs = qs.filter(provider=cleaned_provider)

    visible = [
        cred
        for cred in qs
        if _can_view_credential(
            actor=actor,
            organization=organization,
            credential=cred,
            resource_access_policy=resource_access_policy,
        )
    ]

    if not visible:
        def _has_cred_view_on(*, resource: Service | None, environment: Environment | None) -> bool:
            return has_permission(
                actor,
                "change.view",
                organization,
                resource=resource,
                environment=environment,
                resource_access_policy=resource_access_policy,
            ) and (
                has_permission(
                    actor,
                    "integration.view",
                    organization,
                    resource=resource,
                    environment=environment,
                    resource_access_policy=resource_access_policy,
                )
                or has_permission(
                    actor,
                    "integration.secret.manage",
                    organization,
                    resource=resource,
                    environment=environment,
                    resource_access_policy=resource_access_policy,
                )
            )

        if filter_env is not None:
            allowed_empty = _has_cred_view_on(resource=filter_env.service, environment=filter_env)
        elif filter_service is not None:
            allowed_empty = _has_cred_view_on(resource=filter_service, environment=None) or any(
                _has_cred_view_on(resource=filter_service, environment=env)
                for env in Environment.objects.filter(service=filter_service)
            )
        else:
            allowed_empty = (
                _has_cred_view_on(resource=None, environment=None)
                or any(
                    _has_cred_view_on(resource=svc, environment=None)
                    for svc in Service.objects.filter(organization=organization)
                )
                or any(
                    _has_cred_view_on(resource=env.service, environment=env)
                    for env in Environment.objects.select_related("service").filter(
                        service__organization=organization
                    )
                )
            )
        if not allowed_empty:
            raise PermissionDenied(
                "Missing required permissions ('change.view' and 'integration.view') "
                "to inspect change ingestion credentials."
            )
    return visible


def create_change_ingestion_credential(
    *,
    organization: Organization,
    actor: User,
    name: str,
    provider: str = "",
    service_id: uuid.UUID | None = None,
    environment_id: uuid.UUID | None = None,
    correlation_id: str = "",
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> tuple[ChangeIngestionCredential, str]:
    """Create a scoped CI/CD change webhook credential and return ``(credential, secret)``."""
    target_type = "organization"
    target_id: Any = organization.id
    try:
        with transaction.atomic():
            Organization.objects.select_for_update().get(pk=organization.pk)
            service: Service | None = None
            environment: Environment | None = None

            if environment_id is not None and service_id is None:
                raise ValidationError(
                    {"service_id": ["service_id is required when environment_id is specified."]}
                )

            if service_id is not None:
                service = (
                    Service.objects.select_for_update()
                    .filter(organization=organization, pk=service_id)
                    .first()
                )
                if service is None:
                    raise Http404("Service not found.")
                target_type = "service"
                target_id = service.id

            if environment_id is not None:
                environment = (
                    Environment.objects.select_for_update()
                    .select_related("service")
                    .filter(pk=environment_id, service__organization=organization)
                    .first()
                )
                if environment is None:
                    raise Http404("Environment not found.")
                if service is not None and environment.service_id != service.id:
                    raise ValidationError(
                        {"environment_id": ["Environment does not belong to the specified service."]}
                    )
                target_type = "environment"
                target_id = environment.id

            actor_membership = _require_manage_credential_permissions(
                actor=actor,
                organization=organization,
                service=service,
                environment=environment,
                resource_access_policy=resource_access_policy,
            )

            if service is not None and service.is_archived:
                raise ValidationError(
                    {"service_id": ["Cannot create credentials for an archived service."]},
                    code="service_archived",
                )
            if environment is not None and environment.is_archived:
                raise ValidationError(
                    {"environment_id": ["Cannot create credentials for an archived environment."]},
                    code="environment_archived",
                )

            cleaned_provider = ""
            if provider and provider.strip():
                try:
                    cleaned_provider = normalize_provider(provider, field="provider")
                except ChangeIngestionValidationError as exc:
                    raise ValidationError({"provider": [exc.message]}) from exc

            key_id = generate_change_credential_key_id()
            secret_salt = generate_change_credential_salt()
            signing_secret = derive_webhook_signing_secret(
                master_key=_get_webhook_master_key(),
                organization_id=str(organization.id),
                key_id=key_id,
                secret_salt=secret_salt,
            )
            credential = ChangeIngestionCredential(
                organization=organization,
                service=service,
                environment=environment,
                name=(name or "").strip(),
                provider=cleaned_provider,
                key_id=key_id,
                secret_salt=secret_salt,
                secret_hash=hash_signing_secret(signing_secret),
                status=ChangeIngestionCredential.Status.ACTIVE,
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
                    {
                        "name": [
                            "An active change ingestion credential with this name already exists "
                            "in this organization."
                        ]
                    }
                ) from exc

            record_authorization_audit(
                organization=organization,
                actor=actor,
                action="change.ingestion_credential_created",
                target_type="change_ingestion_credential",
                target_id=credential.id,
                correlation_id=correlation_id,
                metadata={
                    "key_id": credential.key_id,
                    "provider": credential.provider,
                    "service_id": str(service.id) if service else None,
                    "environment_id": str(environment.id) if environment else None,
                },
            )
            return credential, signing_secret
    except PermissionDenied as exc:
        _record_denied_if_active_member(
            organization=organization,
            actor=actor,
            action="change.ingestion_credential_create_denied",
            target_type=target_type,
            target_id=target_id,
            correlation_id=correlation_id,
            exc=exc,
        )
        raise


def rotate_change_ingestion_credential(
    *,
    organization: Organization,
    actor: User,
    credential_id: uuid.UUID,
    correlation_id: str = "",
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> tuple[ChangeIngestionCredential, str]:
    """Atomically rotate an active change ingestion credential and return the new secret once."""
    try:
        with transaction.atomic():
            Organization.objects.select_for_update().get(pk=organization.pk)
            existing = (
                ChangeIngestionCredential.objects.select_for_update(of=("self",))
                .select_related("service", "environment")
                .filter(organization=organization, pk=credential_id)
                .first()
            )
            if existing is None:
                raise Http404("Change ingestion credential not found.")
            if existing.service_id is not None:
                Service.objects.select_for_update().get(pk=existing.service_id)
            if existing.environment_id is not None:
                Environment.objects.select_for_update().get(pk=existing.environment_id)

            actor_membership = _require_manage_credential_permissions(
                actor=actor,
                organization=organization,
                service=existing.service,
                environment=existing.environment,
                resource_access_policy=resource_access_policy,
            )

            if not existing.is_active:
                raise ValidationError(
                    {"status": [f"Only active credentials can be rotated (current: '{existing.status}')."]}
                )
            if existing.service is not None and existing.service.is_archived:
                raise ValidationError(
                    {"service": ["Cannot rotate credentials for an archived service."]},
                    code="service_archived",
                )
            if existing.environment is not None and existing.environment.is_archived:
                raise ValidationError(
                    {"environment": ["Cannot rotate credentials for an archived environment."]},
                    code="environment_archived",
                )

            now = timezone.now()
            existing.status = ChangeIngestionCredential.Status.ROTATED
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

            new_key_id = generate_change_credential_key_id()
            new_salt = generate_change_credential_salt()
            new_secret = derive_webhook_signing_secret(
                master_key=_get_webhook_master_key(),
                organization_id=str(organization.id),
                key_id=new_key_id,
                secret_salt=new_salt,
            )
            rotated = ChangeIngestionCredential(
                organization=organization,
                service=existing.service,
                environment=existing.environment,
                name=existing.name,
                provider=existing.provider,
                key_id=new_key_id,
                secret_salt=new_salt,
                secret_hash=hash_signing_secret(new_secret),
                status=ChangeIngestionCredential.Status.ACTIVE,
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
                action="change.ingestion_credential_rotated",
                target_type="change_ingestion_credential",
                target_id=rotated.id,
                correlation_id=correlation_id,
                metadata={
                    "previous_credential_id": str(existing.id),
                    "previous_key_id": existing.key_id,
                    "new_key_id": rotated.key_id,
                    "provider": rotated.provider,
                    "service_id": str(rotated.service_id) if rotated.service_id else None,
                    "environment_id": str(rotated.environment_id) if rotated.environment_id else None,
                },
            )
            return rotated, new_secret
    except PermissionDenied as exc:
        _record_denied_if_active_member(
            organization=organization,
            actor=actor,
            action="change.ingestion_credential_rotate_denied",
            target_type="change_ingestion_credential",
            target_id=credential_id,
            correlation_id=correlation_id,
            exc=exc,
        )
        raise


def revoke_change_ingestion_credential(
    *,
    organization: Organization,
    actor: User,
    credential_id: uuid.UUID,
    correlation_id: str = "",
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> ChangeIngestionCredential:
    """Immediately revoke an active change ingestion credential while retaining audit history."""
    try:
        with transaction.atomic():
            Organization.objects.select_for_update().get(pk=organization.pk)
            credential = (
                ChangeIngestionCredential.objects.select_for_update(of=("self",))
                .select_related("service", "environment", "created_by", "revoked_by")
                .filter(organization=organization, pk=credential_id)
                .first()
            )
            if credential is None:
                raise Http404("Change ingestion credential not found.")

            actor_membership = _require_manage_credential_permissions(
                actor=actor,
                organization=organization,
                service=credential.service,
                environment=credential.environment,
                resource_access_policy=resource_access_policy,
            )

            if not credential.is_active:
                raise ValidationError(
                    {"status": [f"Credential is already '{credential.status}'."]}
                )

            credential.status = ChangeIngestionCredential.Status.REVOKED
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
                action="change.ingestion_credential_revoked",
                target_type="change_ingestion_credential",
                target_id=credential.id,
                correlation_id=correlation_id,
                metadata={
                    "key_id": credential.key_id,
                    "provider": credential.provider,
                    "service_id": str(credential.service_id) if credential.service_id else None,
                    "environment_id": str(credential.environment_id) if credential.environment_id else None,
                },
            )
            return credential
    except PermissionDenied as exc:
        _record_denied_if_active_member(
            organization=organization,
            actor=actor,
            action="change.ingestion_credential_revoke_denied",
            target_type="change_ingestion_credential",
            target_id=credential_id,
            correlation_id=correlation_id,
            exc=exc,
        )
        raise


def _read_header(headers: Mapping[str, Any], name: str, meta_name: str) -> str:
    return str(headers.get(name) or headers.get(meta_name) or "").strip()


def _record_webhook_denied(
    *,
    credential: ChangeIngestionCredential,
    reason: str,
    correlation_id: str,
    extra: dict[str, Any] | None = None,
) -> None:
    meta: dict[str, Any] = {"key_id": credential.key_id, "reason": reason}
    if extra:
        meta.update(extra)
    record_authorization_audit(
        organization=credential.organization,
        actor=None,
        action="change.ingestion_denied",
        target_type="change_ingestion_credential",
        target_id=credential.id,
        outcome=AuthorizationAuditLog.Outcome.DENIED,
        correlation_id=correlation_id,
        metadata=meta,
    )


def _try_parse_uuid(value: str) -> uuid.UUID | None:
    try:
        return uuid.UUID(value)
    except ValueError:
        return None


def _resolve_webhook_targets(
    *,
    organization: Organization,
    credential: ChangeIngestionCredential,
    selectors: tuple[NormalizedServiceTarget, ...],
    correlation_id: str,
) -> list[tuple[Service, Environment | None]]:
    if not selectors:
        if credential.service is None:
            raise ValidationError(
                {
                    "service": [
                        "'service' (or 'affected_services') is required for organization-wide credentials."
                    ]
                }
            )
        if credential.service.is_archived:
            raise ValidationError(
                {"service": ["Target service is archived."]},
                code="service_archived",
            )
        if credential.environment is not None and credential.environment.is_archived:
            raise ValidationError(
                {"environment": ["Target environment is archived."]},
                code="environment_archived",
            )
        return [(credential.service, credential.environment)]

    resolved: list[tuple[Service, Environment | None]] = []
    seen_pairs: set[tuple[uuid.UUID, uuid.UUID | None]] = set()
    for selector in selectors:
        svc_uuid = _try_parse_uuid(selector.service)
        if svc_uuid is not None:
            service = Service.objects.filter(organization=organization, pk=svc_uuid).first()
        else:
            service = Service.objects.filter(
                organization=organization,
                slug=selector.service.lower(),
            ).first()
        if service is None:
            raise NotFound(detail="Target service not found in credential organization.")

        if credential.service_id is not None and service.id != credential.service_id:
            _record_webhook_denied(
                credential=credential,
                reason="credential_service_mismatch",
                correlation_id=correlation_id,
                extra={"requested_service_id": str(service.id)},
            )
            raise PermissionDenied(
                detail="Webhook credential is not authorized for the requested service.",
                code="credential_scope_mismatch",
            )
        if service.is_archived:
            raise ValidationError(
                {"service": ["Cannot ingest change events for an archived service."]},
                code="service_archived",
            )

        environment: Environment | None = None
        if selector.environment:
            env_uuid = _try_parse_uuid(selector.environment)
            if env_uuid is not None:
                environment = Environment.objects.filter(service=service, pk=env_uuid).first()
            else:
                environment = Environment.objects.filter(
                    service=service,
                    slug=selector.environment.lower(),
                ).first()
            if environment is None:
                raise NotFound(detail="Target environment not found for service.")
            if (
                credential.environment_id is not None
                and environment.id != credential.environment_id
            ):
                _record_webhook_denied(
                    credential=credential,
                    reason="credential_environment_mismatch",
                    correlation_id=correlation_id,
                    extra={"requested_environment_id": str(environment.id)},
                )
                raise PermissionDenied(
                    detail="Webhook credential is not authorized for the requested environment.",
                    code="credential_scope_mismatch",
                )
            if environment.is_archived:
                raise ValidationError(
                    {"environment": ["Cannot ingest change events for an archived environment."]},
                    code="environment_archived",
                )
        elif credential.environment is not None:
            environment = credential.environment
            if environment.is_archived:
                raise ValidationError(
                    {"environment": ["Target environment is archived."]},
                    code="environment_archived",
                )

        pair = (service.id, environment.id if environment is not None else None)
        if pair not in seen_pairs:
            seen_pairs.add(pair)
            resolved.append((service, environment))
    return resolved


def _serialize_affected_targets_from_change(change: ChangeEvent) -> list[dict[str, str | None]]:
    links = (
        ChangeEventService.objects.select_related("service", "environment")
        .filter(change_event=change)
        .order_by("service__slug", "created_at")
    )
    return [
        {
            "service_id": str(link.service_id),
            "service_slug": link.service.slug,
            "environment_id": str(link.environment_id) if link.environment_id else None,
            "environment_slug": link.environment.slug if link.environment else None,
        }
        for link in links
    ]


def _maybe_run_auto_analysis(
    *,
    organization: Organization,
    credential: ChangeIngestionCredential,
    change: ChangeEvent,
    targets: list[tuple[Service, Environment | None]],
) -> uuid.UUID | None:
    issuer = credential.created_by
    issuer_membership = OrganizationMembership.objects.filter(
        organization=organization,
        user=issuer,
        status=OrganizationMembership.Status.ACTIVE,
    ).first()
    if issuer_membership is None:
        return None
    if not all(
        has_permission(
            issuer,
            "change.analyze",
            organization,
            resource=svc,
            environment=env,
            require_operational=True,
        )
        for svc, env in targets
    ):
        return None

    computed = compute_change_impact_payload(
        organization=organization,
        actor=issuer,
        change_event=change,
        baseline_window_minutes=DEFAULT_ANALYSIS_WINDOW_MINUTES,
        post_window_minutes=DEFAULT_ANALYSIS_WINDOW_MINUTES,
        max_depth=DEFAULT_MAX_DEPENDENCY_DEPTH,
    )
    analysis = ChangeImpactAnalysis.objects.create(
        organization=organization,
        change_event=change,
        analyzed_by=issuer,
        analyzed_by_membership=issuer_membership,
        **computed,
    )
    return analysis.id


def ingest_change_webhook(
    *,
    headers: Mapping[str, Any],
    content_type: str,
    raw_body: bytes,
    query_params: Mapping[str, Any] | None = None,
    correlation_id: str = "",
) -> ChangeWebhookIngestionResult:
    """Authenticate, validate, normalize, and idempotently persist a CI/CD change webhook."""
    if query_params:
        lowered_keys = {str(k).strip().lower() for k in query_params}
        if lowered_keys & FORBIDDEN_QUERY_CREDENTIAL_KEYS:
            raise AuthenticationFailed(
                detail="Webhook credentials and signatures must be sent in headers, not query parameters.",
                code="query_credentials_forbidden",
            )

    key_id = _read_header(headers, "X-LogBridge-Key-Id", "HTTP_X_LOGBRIDGE_KEY_ID")[:64]
    timestamp_header = _read_header(
        headers,
        "X-LogBridge-Timestamp",
        "HTTP_X_LOGBRIDGE_TIMESTAMP",
    )[:64]
    signature_header = _read_header(
        headers,
        "X-LogBridge-Signature",
        "HTTP_X_LOGBRIDGE_SIGNATURE",
    )[:128]
    if not key_id or not timestamp_header or not signature_header:
        raise AuthenticationFailed(
            detail=(
                "Missing required webhook authentication headers "
                "('X-LogBridge-Key-Id', 'X-LogBridge-Timestamp', 'X-LogBridge-Signature')."
            ),
            code="missing_webhook_credentials",
        )

    credential = (
        ChangeIngestionCredential.objects.select_related(
            "organization",
            "service",
            "environment",
            "created_by",
        )
        .filter(key_id=key_id)
        .first()
    )
    if credential is None:
        raise AuthenticationFailed(
            detail="Invalid webhook ingestion credentials.",
            code="invalid_webhook_credentials",
        )
    if not credential.is_active:
        _record_webhook_denied(
            credential=credential,
            reason=f"credential_{credential.status}",
            correlation_id=correlation_id,
        )
        raise AuthenticationFailed(
            detail=f"Webhook ingestion credential has been {credential.status}.",
            code="credential_revoked",
        )

    now = timezone.now()
    derived_secret = derive_webhook_signing_secret(
        master_key=_get_webhook_master_key(),
        organization_id=str(credential.organization_id),
        key_id=credential.key_id,
        secret_salt=credential.secret_salt,
    )
    if not verify_signing_secret_hash(derived_secret, credential.secret_hash):
        _record_webhook_denied(
            credential=credential,
            reason="signing_key_mismatch",
            correlation_id=correlation_id,
        )
        raise AuthenticationFailed(
            detail="Invalid webhook ingestion credentials.",
            code="invalid_webhook_credentials",
        )

    sig_ok, sig_reason = verify_webhook_signature(
        signing_secret=derived_secret,
        timestamp_header=timestamp_header,
        signature_header=signature_header,
        raw_body=raw_body,
        now=now,
        max_skew_seconds=_get_max_skew_seconds(),
    )
    if not sig_ok:
        _record_webhook_denied(
            credential=credential,
            reason=sig_reason,
            correlation_id=correlation_id,
        )
        raise AuthenticationFailed(
            detail="Invalid or expired webhook signature.",
            code=sig_reason,
        )

    organization = credential.organization
    if not organization.is_operational:
        _record_webhook_denied(
            credential=credential,
            reason="organization_not_operational",
            correlation_id=correlation_id,
        )
        raise PermissionDenied(
            detail="Organization is not operational and cannot ingest change events.",
            code="organization_not_operational",
        )

    try:
        event = normalize_webhook_payload(
            raw_bytes=raw_body,
            content_type=content_type,
            now=now,
            max_bytes=MAX_CHANGE_WEBHOOK_PAYLOAD_BYTES,
        )
    except ChangeIngestionValidationError as exc:
        if exc.status_code == 413:
            raise ChangeWebhookPayloadTooLargeError(detail=exc.message, code=exc.code) from exc
        if exc.status_code == 415:
            raise ChangeWebhookUnsupportedMediaTypeError(detail=exc.message, code=exc.code) from exc
        raise ValidationError({exc.field: [exc.message]}, code=exc.code) from exc

    if credential.provider and event.provider != credential.provider:
        _record_webhook_denied(
            credential=credential,
            reason="credential_provider_mismatch",
            correlation_id=correlation_id,
            extra={"requested_provider": event.provider, "allowed_provider": credential.provider},
        )
        raise PermissionDenied(
            detail="Webhook credential is not authorized for the specified provider.",
            code="credential_scope_mismatch",
        )

    targets = _resolve_webhook_targets(
        organization=organization,
        credential=credential,
        selectors=event.affected_services,
        correlation_id=correlation_id,
    )

    def _build_duplicate_result(existing_change: ChangeEvent) -> ChangeWebhookIngestionResult:
        existing_targets = set(
            ChangeEventService.objects.filter(change_event=existing_change).values_list(
                "service_id",
                "environment_id",
            )
        )
        incoming_targets = {
            (svc.id, env.id if env is not None else None) for svc, env in targets
        }
        existing_identity = (
            existing_change.change_type,
            existing_change.status,
            existing_change.commit_sha,
            existing_change.release_identifier,
        )
        incoming_identity = (
            event.change_type,
            event.status,
            event.commit_sha,
            event.release_identifier,
        )
        if existing_targets != incoming_targets or existing_identity != incoming_identity:
            _record_webhook_denied(
                credential=credential,
                reason="idempotency_conflict",
                correlation_id=correlation_id,
                extra={
                    "existing_change_event_id": str(existing_change.id),
                    "provider": event.provider,
                    "external_event_id": event.external_event_id,
                },
            )
            raise ChangeWebhookConflictError()

        ChangeIngestionCredential.objects.filter(pk=credential.pk).update(last_used_at=now)
        latest_analysis = (
            ChangeImpactAnalysis.objects.filter(change_event=existing_change)
            .order_by("-created_at")
            .values_list("id", flat=True)
            .first()
        )
        record_authorization_audit(
            organization=organization,
            actor=None,
            action="change.ingestion_duplicate",
            target_type="change_event",
            target_id=existing_change.id,
            correlation_id=correlation_id,
            metadata={
                "key_id": credential.key_id,
                "provider": event.provider,
                "external_event_id": event.external_event_id,
            },
        )
        return ChangeWebhookIngestionResult(
            status="duplicate",
            idempotent_replay=True,
            change_event=existing_change,
            organization=organization,
            affected_services=_serialize_affected_targets_from_change(existing_change),
            analysis_id=latest_analysis,
        )

    existing = ChangeEvent.objects.filter(
        organization=organization,
        ingestion_source=ChangeEvent.IngestionSource.WEBHOOK,
        provider=event.provider,
        external_event_id=event.external_event_id,
    ).first()
    if existing is not None:
        return _build_duplicate_result(existing)

    env_types = {env.environment_type for _, env in targets if env is not None}
    inferred_env_type = next(iter(env_types)) if len(env_types) == 1 else ""
    issuer_membership = OrganizationMembership.objects.filter(
        organization=organization,
        user=credential.created_by,
        status=OrganizationMembership.Status.ACTIVE,
    ).first()

    raced_change: ChangeEvent | None = None
    analysis_id: uuid.UUID | None = None
    with transaction.atomic():
        change = ChangeEvent(
            organization=organization,
            title=event.title,
            description=event.description,
            change_type=event.change_type,
            status=event.status,
            environment_type=inferred_env_type,
            started_at=event.started_at,
            completed_at=event.completed_at,
            rolled_back_at=event.rolled_back_at,
            initiator=None,
            initiator_membership=None,
            initiator_label=event.initiator_label,
            release_identifier=event.release_identifier,
            rollback_reference=event.rollback_reference,
            metadata=event.metadata,
            ingestion_source=ChangeEvent.IngestionSource.WEBHOOK,
            provider=event.provider,
            external_event_id=event.external_event_id,
            commit_sha=event.commit_sha,
            deployment_url=event.deployment_url,
            event_timestamp=event.event_timestamp,
            ingested_at=now,
            ingestion_credential=credential,
            created_by=credential.created_by,
            created_by_membership=issuer_membership,
        )
        try:
            # All domain invariants are enforced in clean() and normalized upstream.
            # Skipping non-atomic uniqueness/constraint SELECTs prevents concurrent
            # deliveries from turning uniq_chg_event_webhook_ext_id races into HTTP 400
            # before hitting the savepoint IntegrityError handler below.
            change.full_clean(validate_unique=False, validate_constraints=False)
        except DjangoValidationError as exc:
            _raise_drf_validation(exc)

        try:
            with transaction.atomic():
                change.save()
        except IntegrityError:
            raced_change = ChangeEvent.objects.filter(
                organization=organization,
                ingestion_source=ChangeEvent.IngestionSource.WEBHOOK,
                provider=event.provider,
                external_event_id=event.external_event_id,
            ).first()
            if raced_change is None:
                raise
        else:
            for service, environment in targets:
                link = ChangeEventService(
                    organization=organization,
                    change_event=change,
                    service=service,
                    environment=environment,
                )
                link.save()

            ChangeIngestionCredential.objects.filter(pk=credential.pk).update(last_used_at=now)

            if event.auto_analyze:
                analysis_id = _maybe_run_auto_analysis(
                    organization=organization,
                    credential=credential,
                    change=change,
                    targets=targets,
                )

            record_authorization_audit(
                organization=organization,
                actor=None,
                action="change.ingested",
                target_type="change_event",
                target_id=change.id,
                correlation_id=correlation_id,
                metadata={
                    "key_id": credential.key_id,
                    "provider": event.provider,
                    "external_event_id": event.external_event_id,
                    "change_type": change.change_type,
                    "status": change.status,
                    "affected_services_count": len(targets),
                    "analysis_id": str(analysis_id) if analysis_id else None,
                },
            )

    if raced_change is not None:
        return _build_duplicate_result(raced_change)

    return ChangeWebhookIngestionResult(
        status="created",
        idempotent_replay=False,
        change_event=change,
        organization=organization,
        affected_services=[
            {
                "service_id": str(svc.id),
                "service_slug": svc.slug,
                "environment_id": str(env.id) if env is not None else None,
                "environment_slug": env.slug if env is not None else None,
            }
            for svc, env in targets
        ],
        analysis_id=analysis_id,
    )
