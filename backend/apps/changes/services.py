"""Transactional domain services for Change Impact Analysis.

Enforces:
- Strict tenant isolation (404 on unknown/cross-tenant records).
- Fine-grained RBAC across (Organization, Service, Environment) scopes with
  DENIED audit entries persisted outside rolled-back transactions.
- Automatic or explicit persisted impact analysis snapshots.
- Bidirectional operational traceability via IncidentTimelineEvent
  (CORRELATION_UPDATED) and AuthorizationAuditLog when linking/unlinking incidents.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta
from typing import Any

from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import IntegrityError, transaction
from django.db.models import Prefetch, Q
from django.http import Http404
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied, ValidationError

from apps.accounts.models import User
from apps.changes.engine import (
    DEFAULT_MAX_DEPENDENCY_DEPTH,
    MAX_DEPENDENCY_DEPTH,
    compute_change_impact_payload,
    filter_analysis_for_actor,
)
from apps.changes.ingestion_core import ChangeIngestionValidationError, normalize_provider
from apps.changes.models import (
    DEFAULT_ANALYSIS_WINDOW_MINUTES,
    MAX_ANALYSIS_WINDOW_MINUTES,
    MIN_ANALYSIS_WINDOW_MINUTES,
    AssociationLevel,
    ChangeEvent,
    ChangeEventService,
    ChangeImpactAnalysis,
    ChangeIncidentLink,
)
from apps.incidents.models import Incident, IncidentAffectedService, IncidentTimelineEvent
from apps.organizations.models import Organization, OrganizationMembership
from apps.rbac.engine import has_permission, require_permission
from apps.rbac.resource_access import ResourceAccessPolicy
from apps.rbac.services import (
    _raise_drf_validation,
    _record_denied_if_active_member,
    record_authorization_audit,
)
from apps.services.models import Environment, Service
from apps.slos.engine import ensure_utc_aware

CHANGE_RANGE_DELTAS: dict[str, timedelta] = {
    "1h": timedelta(hours=1),
    "6h": timedelta(hours=6),
    "24h": timedelta(hours=24),
    "7d": timedelta(days=7),
    "30d": timedelta(days=30),
    "90d": timedelta(days=90),
}

DEFAULT_INCIDENT_CHANGE_WINDOW_HOURS = 24
MIN_INCIDENT_CHANGE_WINDOW_HOURS = 1
MAX_INCIDENT_CHANGE_WINDOW_HOURS = 168
MAX_INCIDENT_CANDIDATE_CHANGES = 15


def _change_base_queryset(organization: Organization):
    return (
        ChangeEvent.objects.select_related(
            "initiator",
            "created_by",
            "updated_by",
        )
        .prefetch_related(
            Prefetch(
                "affected_service_links",
                queryset=ChangeEventService.objects.select_related("service", "environment").order_by(
                    "service__slug", "created_at"
                ),
            ),
            Prefetch(
                "incident_links",
                queryset=ChangeIncidentLink.objects.select_related(
                    "incident__service",
                    "incident__environment",
                    "linked_by",
                ).order_by("-created_at"),
            ),
            Prefetch(
                "impact_analyses",
                queryset=ChangeImpactAnalysis.objects.select_related("analyzed_by").order_by(
                    "-created_at"
                ),
            ),
        )
        .filter(organization=organization)
    )


def _require_active_membership(organization: Organization, actor: User) -> OrganizationMembership:
    membership = OrganizationMembership.objects.filter(
        organization=organization,
        user=actor,
        status=OrganizationMembership.Status.ACTIVE,
    ).first()
    if membership is None:
        raise Http404("Organization not found.")
    return membership


def _resolve_affected_service_targets(
    *,
    organization: Organization,
    raw_targets: list[dict[str, Any]],
) -> list[tuple[Service, Environment | None]]:
    """Validate and deduplicate affected `(Service, Environment | None)` targets."""
    if not raw_targets:
        raise ValidationError(
            {"affected_services": ["At least one affected service must be specified."]}
        )
    if len(raw_targets) > 50:
        raise ValidationError(
            {"affected_services": ["At most 50 affected service targets can be attached to a single change."]}
        )

    service_ids = {item["service_id"] for item in raw_targets}
    services_by_id = {
        svc.id: svc
        for svc in Service.objects.filter(organization=organization, pk__in=service_ids)
    }
    env_ids = {item["environment_id"] for item in raw_targets if item.get("environment_id") is not None}
    envs_by_id = (
        {
            env.id: env
            for env in Environment.objects.select_related("service").filter(
                service__organization=organization,
                pk__in=env_ids,
            )
        }
        if env_ids
        else {}
    )

    resolved: list[tuple[Service, Environment | None]] = []
    seen_pairs: set[tuple[uuid.UUID, uuid.UUID | None]] = set()
    for idx, item in enumerate(raw_targets):
        svc_id = item["service_id"]
        env_id = item.get("environment_id")
        svc = services_by_id.get(svc_id)
        if svc is None:
            raise ValidationError(
                {"affected_services": [f"Item {idx}: service '{svc_id}' was not found in this organization."]}
            )
        if svc.is_archived:
            raise ValidationError(
                {"affected_services": [f"Item {idx}: archived service '{svc.slug}' cannot be targeted by a new change."]}
            )
        env: Environment | None = None
        if env_id is not None:
            env = envs_by_id.get(env_id)
            if env is None or env.service_id != svc.id:
                raise ValidationError(
                    {
                        "affected_services": [
                            f"Item {idx}: environment '{env_id}' does not belong to service '{svc.slug}'."
                        ]
                    }
                )
        pair = (svc.id, env.id if env else None)
        if pair not in seen_pairs:
            seen_pairs.add(pair)
            resolved.append((svc, env))

    return resolved


def _infer_environment_type(
    explicit_env_type: str | None,
    targets: list[tuple[Service, Environment | None]],
) -> str:
    cleaned = (explicit_env_type or "").strip().lower()
    if cleaned:
        return cleaned
    env_types = {env.environment_type for _, env in targets if env is not None}
    if len(env_types) == 1:
        return next(iter(env_types))
    return ""


def _assert_can_access_all_targets(
    *,
    organization: Organization,
    actor: User,
    permission_code: str,
    targets: list[tuple[Service, Environment | None]],
    require_operational: bool,
    audit_action: str,
    target_id: Any,
    correlation_id: str,
    resource_access_policy: ResourceAccessPolicy | None,
) -> OrganizationMembership:
    if not targets:
        try:
            return require_permission(
                actor,
                permission_code,
                organization,
                require_operational=require_operational,
                resource_access_policy=resource_access_policy,
            )
        except PermissionDenied as exc:
            _record_denied_if_active_member(
                organization=organization,
                actor=actor,
                action=audit_action,
                target_type="change_event",
                target_id=target_id,
                exc=exc,
                correlation_id=correlation_id,
            )
            raise

    last_membership: OrganizationMembership | None = None
    for svc, env in targets:
        try:
            last_membership = require_permission(
                actor,
                permission_code,
                organization,
                resource=svc,
                environment=env,
                require_operational=require_operational,
                resource_access_policy=resource_access_policy,
            )
        except PermissionDenied as exc:
            _record_denied_if_active_member(
                organization=organization,
                actor=actor,
                action=audit_action,
                target_type="change_event",
                target_id=target_id,
                exc=exc,
                correlation_id=correlation_id,
                extra_metadata={
                    "service_id": str(svc.id),
                    "environment_id": str(env.id) if env else None,
                    "permission": permission_code,
                },
            )
            raise
    assert last_membership is not None
    return last_membership


def _resolve_initiator(
    *,
    organization: Organization,
    initiator_membership_id: uuid.UUID | None,
) -> tuple[User | None, OrganizationMembership | None]:
    if initiator_membership_id is None:
        return None, None
    membership = (
        OrganizationMembership.objects.select_related("user")
        .filter(
            organization=organization,
            pk=initiator_membership_id,
            status=OrganizationMembership.Status.ACTIVE,
        )
        .first()
    )
    if membership is None:
        raise ValidationError(
            {"initiator_membership_id": ["Active organization membership not found."]}
        )
    return membership.user, membership


def _can_view_change_link(
    *,
    actor: User,
    organization: Organization,
    link: ChangeEventService,
    resource_access_policy: ResourceAccessPolicy | None,
) -> bool:
    return has_permission(
        actor,
        "change.view",
        organization,
        resource=link.service,
        environment=link.environment,
        resource_access_policy=resource_access_policy,
    )


def _validate_window_params(
    *,
    baseline_window_minutes: int,
    post_window_minutes: int,
    max_depth: int,
) -> None:
    if (
        isinstance(baseline_window_minutes, bool)
        or baseline_window_minutes < MIN_ANALYSIS_WINDOW_MINUTES
        or baseline_window_minutes > MAX_ANALYSIS_WINDOW_MINUTES
    ):
        raise ValidationError(
            {
                "baseline_window_minutes": [
                    f"Must be between {MIN_ANALYSIS_WINDOW_MINUTES} and {MAX_ANALYSIS_WINDOW_MINUTES} minutes."
                ]
            }
        )
    if (
        isinstance(post_window_minutes, bool)
        or post_window_minutes < MIN_ANALYSIS_WINDOW_MINUTES
        or post_window_minutes > MAX_ANALYSIS_WINDOW_MINUTES
    ):
        raise ValidationError(
            {
                "post_window_minutes": [
                    f"Must be between {MIN_ANALYSIS_WINDOW_MINUTES} and {MAX_ANALYSIS_WINDOW_MINUTES} minutes."
                ]
            }
        )
    if isinstance(max_depth, bool) or max_depth < 1 or max_depth > MAX_DEPENDENCY_DEPTH:
        raise ValidationError(
            {"max_depth": [f"Must be between 1 and {MAX_DEPENDENCY_DEPTH}."]}
        )


def list_change_events(
    *,
    organization: Organization,
    actor: User,
    search: str | None = None,
    change_type: str | None = None,
    status_filter: str | None = None,
    service_id: uuid.UUID | None = None,
    environment_id: uuid.UUID | None = None,
    environment_type: str | None = None,
    ingestion_source: str | None = None,
    provider: str | None = None,
    range_key: str | None = None,
    since: datetime | None = None,
    until: datetime | None = None,
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> list[ChangeEvent]:
    """List change events visible to actor within organization."""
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

    if change_type:
        cleaned_type = change_type.strip().lower()
        if cleaned_type not in ChangeEvent.ChangeType.values:
            raise ValidationError({"change_type": [f"Unsupported change_type '{change_type}'."]})
        change_type = cleaned_type
    if status_filter:
        cleaned_status = status_filter.strip().lower()
        if cleaned_status not in ChangeEvent.Status.values:
            raise ValidationError({"status": [f"Unsupported status '{status_filter}'."]})
        status_filter = cleaned_status
    if environment_type:
        cleaned_env_type = environment_type.strip().lower()
        if cleaned_env_type not in Environment.EnvironmentType.values:
            raise ValidationError(
                {"environment_type": [f"Unsupported environment_type '{environment_type}'."]}
            )
        environment_type = cleaned_env_type
    if ingestion_source:
        cleaned_source = ingestion_source.strip().lower()
        if cleaned_source not in ChangeEvent.IngestionSource.values:
            raise ValidationError(
                {"ingestion_source": [f"Unsupported ingestion_source '{ingestion_source}'."]}
            )
        ingestion_source = cleaned_source
    if provider and provider.strip():
        try:
            provider = normalize_provider(provider, field="provider")
        except ChangeIngestionValidationError as exc:
            raise ValidationError({"provider": [exc.message]}) from exc
    else:
        provider = None

    resolved_since = ensure_utc_aware(since) if since is not None else None
    resolved_until = ensure_utc_aware(until) if until is not None else None
    if range_key:
        cleaned_range = range_key.strip().lower()
        if cleaned_range not in CHANGE_RANGE_DELTAS:
            raise ValidationError(
                {"range": [f"range must be one of: {', '.join(CHANGE_RANGE_DELTAS.keys())}."]}
            )
        if resolved_since is None:
            resolved_since = timezone.now() - CHANGE_RANGE_DELTAS[cleaned_range]
    if resolved_since is not None and resolved_until is not None and resolved_since > resolved_until:
        raise ValidationError({"since": ["'since' must be earlier than or equal to 'until'."]})

    qs = _change_base_queryset(organization)
    if change_type:
        qs = qs.filter(change_type=change_type)
    if status_filter:
        qs = qs.filter(status=status_filter)
    if filter_service is not None:
        qs = qs.filter(affected_service_links__service=filter_service)
    if filter_env is not None:
        qs = qs.filter(affected_service_links__environment=filter_env)
    if environment_type:
        qs = qs.filter(
            Q(environment_type=environment_type)
            | Q(affected_service_links__environment__environment_type=environment_type)
        )
    if ingestion_source:
        qs = qs.filter(ingestion_source=ingestion_source)
    if provider:
        qs = qs.filter(provider=provider)
    if resolved_since is not None:
        qs = qs.filter(started_at__gte=resolved_since)
    if resolved_until is not None:
        qs = qs.filter(started_at__lte=resolved_until)
    if search and search.strip():
        term = search.strip()[:120]
        qs = qs.filter(
            Q(title__icontains=term)
            | Q(description__icontains=term)
            | Q(release_identifier__icontains=term)
            | Q(external_event_id__icontains=term)
            | Q(commit_sha__icontains=term)
            | Q(provider__icontains=term)
            | Q(initiator_label__icontains=term)
            | Q(affected_service_links__service__name__icontains=term)
            | Q(affected_service_links__service__slug__icontains=term)
        )
    qs = qs.distinct().order_by("-started_at", "-created_at")

    visible: list[ChangeEvent] = []
    for change in qs:
        links = list(change.affected_service_links.all())
        if any(
            _can_view_change_link(
                actor=actor,
                organization=organization,
                link=link,
                resource_access_policy=resource_access_policy,
            )
            for link in links
        ):
            visible.append(change)

    if not visible:
        if filter_env is not None:
            require_permission(
                actor,
                "change.view",
                organization,
                resource=filter_env.service,
                environment=filter_env,
                resource_access_policy=resource_access_policy,
            )
        elif filter_service is not None:
            allowed_svc = has_permission(
                actor,
                "change.view",
                organization,
                resource=filter_service,
                resource_access_policy=resource_access_policy,
            ) or any(
                has_permission(
                    actor,
                    "change.view",
                    organization,
                    resource=filter_service,
                    environment=env,
                    resource_access_policy=resource_access_policy,
                )
                for env in Environment.objects.filter(service=filter_service)
            )
            if not allowed_svc:
                raise PermissionDenied(
                    detail="Missing required permission 'change.view'.",
                    code="permission_denied",
                )
        else:
            allowed_any = (
                has_permission(
                    actor,
                    "change.view",
                    organization,
                    resource_access_policy=resource_access_policy,
                )
                or any(
                    has_permission(
                        actor,
                        "change.view",
                        organization,
                        resource=svc,
                        resource_access_policy=resource_access_policy,
                    )
                    for svc in Service.objects.filter(organization=organization)
                )
                or any(
                    has_permission(
                        actor,
                        "change.view",
                        organization,
                        resource=env.service,
                        environment=env,
                        resource_access_policy=resource_access_policy,
                    )
                    for env in Environment.objects.select_related("service").filter(
                        service__organization=organization
                    )
                )
            )
            if not allowed_any:
                raise PermissionDenied(
                    detail="Missing required permission 'change.view'.",
                    code="permission_denied",
                )

    return visible


def get_change_event(
    *,
    organization: Organization,
    actor: User,
    change_id: uuid.UUID,
    correlation_id: str = "",
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> ChangeEvent:
    """Fetch a single ChangeEvent after verifying org isolation and RBAC visibility."""
    _require_active_membership(organization, actor)
    change = _change_base_queryset(organization).filter(pk=change_id).first()
    if change is None:
        raise Http404("Change event not found.")
    links = list(change.affected_service_links.all())
    allowed = any(
        _can_view_change_link(
            actor=actor,
            organization=organization,
            link=link,
            resource_access_policy=resource_access_policy,
        )
        for link in links
    )
    if not allowed:
        exc = PermissionDenied(
            detail="Missing required permission 'change.view' for this change's services/environments.",
            code="permission_denied",
        )
        _record_denied_if_active_member(
            organization=organization,
            actor=actor,
            action="change.view_denied",
            target_type="change_event",
            target_id=change.id,
            exc=exc,
            correlation_id=correlation_id,
        )
        raise exc
    return change


def create_change_event(
    *,
    organization: Organization,
    actor: User,
    title: str,
    change_type: str,
    started_at: datetime,
    affected_services: list[dict[str, Any]],
    description: str = "",
    status_value: str = ChangeEvent.Status.COMPLETED,
    environment_type: str = "",
    completed_at: datetime | None = None,
    initiator_membership_id: uuid.UUID | None = None,
    initiator_label: str = "",
    release_identifier: str = "",
    rollback_plan: str = "",
    rollback_reference: str = "",
    rolled_back_at: datetime | None = None,
    metadata: dict[str, Any] | None = None,
    auto_analyze: bool = True,
    baseline_window_minutes: int = DEFAULT_ANALYSIS_WINDOW_MINUTES,
    post_window_minutes: int = DEFAULT_ANALYSIS_WINDOW_MINUTES,
    correlation_id: str = "",
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> ChangeEvent:
    """Register a new ChangeEvent, its affected service links, and optional initial analysis."""
    _require_active_membership(organization, actor)
    targets = _resolve_affected_service_targets(
        organization=organization,
        raw_targets=affected_services,
    )
    actor_membership = _assert_can_access_all_targets(
        organization=organization,
        actor=actor,
        permission_code="change.create",
        targets=targets,
        require_operational=True,
        audit_action="change.create_denied",
        target_id=organization.id,
        correlation_id=correlation_id,
        resource_access_policy=resource_access_policy,
    )
    if auto_analyze:
        _validate_window_params(
            baseline_window_minutes=baseline_window_minutes,
            post_window_minutes=post_window_minutes,
            max_depth=DEFAULT_MAX_DEPENDENCY_DEPTH,
        )

    initiator_user, initiator_membership = _resolve_initiator(
        organization=organization,
        initiator_membership_id=initiator_membership_id,
    )
    resolved_env_type = _infer_environment_type(environment_type, targets)
    resolved_started_at = ensure_utc_aware(started_at)
    resolved_completed_at = ensure_utc_aware(completed_at) if completed_at is not None else None
    resolved_rolled_back_at = ensure_utc_aware(rolled_back_at) if rolled_back_at is not None else None

    try:
        with transaction.atomic():
            change = ChangeEvent(
                organization=organization,
                title=title,
                description=description,
                change_type=change_type,
                status=status_value,
                environment_type=resolved_env_type,
                started_at=resolved_started_at,
                completed_at=resolved_completed_at,
                initiator=initiator_user,
                initiator_membership=initiator_membership,
                initiator_label=initiator_label or (initiator_user.email if initiator_user else ""),
                release_identifier=release_identifier,
                rollback_plan=rollback_plan,
                rollback_reference=rollback_reference,
                rolled_back_at=resolved_rolled_back_at,
                metadata=metadata if metadata is not None else {},
                created_by=actor,
                created_by_membership=actor_membership,
            )
            change.save()

            for svc, env in targets:
                link = ChangeEventService(
                    organization=organization,
                    change_event=change,
                    service=svc,
                    environment=env,
                )
                link.save()

            record_authorization_audit(
                organization=organization,
                actor=actor,
                action="change.created",
                target_type="change_event",
                target_id=change.id,
                correlation_id=correlation_id,
                metadata={
                    "change_type": change.change_type,
                    "status": change.status,
                    "service_ids": [str(svc.id) for svc, _ in targets],
                },
            )

            if auto_analyze:
                can_analyze = all(
                    has_permission(
                        actor,
                        "change.analyze",
                        organization,
                        resource=svc,
                        environment=env,
                        resource_access_policy=resource_access_policy,
                    )
                    for svc, env in targets
                )
                if can_analyze:
                    computed = compute_change_impact_payload(
                        organization=organization,
                        actor=actor,
                        change_event=change,
                        baseline_window_minutes=baseline_window_minutes,
                        post_window_minutes=post_window_minutes,
                        max_depth=DEFAULT_MAX_DEPENDENCY_DEPTH,
                        resource_access_policy=resource_access_policy,
                    )
                    ChangeImpactAnalysis.objects.create(
                        organization=organization,
                        change_event=change,
                        analyzed_by=actor,
                        analyzed_by_membership=actor_membership,
                        **computed,
                    )
    except DjangoValidationError as exc:
        _raise_drf_validation(exc)
    except IntegrityError as exc:
        raise ValidationError({"non_field_errors": ["Duplicate or invalid change event data."]}) from exc

    return _change_base_queryset(organization).get(pk=change.pk)


def update_change_event(
    *,
    organization: Organization,
    actor: User,
    change_id: uuid.UUID,
    data: dict[str, Any],
    correlation_id: str = "",
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> ChangeEvent:
    """Update an existing ChangeEvent and optionally replace its affected service links."""
    _require_active_membership(organization, actor)
    change = _change_base_queryset(organization).filter(pk=change_id).first()
    if change is None:
        raise Http404("Change event not found.")

    existing_targets = [
        (link.service, link.environment) for link in change.affected_service_links.all()
    ]
    actor_membership = _assert_can_access_all_targets(
        organization=organization,
        actor=actor,
        permission_code="change.update",
        targets=existing_targets,
        require_operational=True,
        audit_action="change.update_denied",
        target_id=change.id,
        correlation_id=correlation_id,
        resource_access_policy=resource_access_policy,
    )

    new_targets: list[tuple[Service, Environment | None]] | None = None
    if "affected_services" in data:
        new_targets = _resolve_affected_service_targets(
            organization=organization,
            raw_targets=data["affected_services"],
        )
        _assert_can_access_all_targets(
            organization=organization,
            actor=actor,
            permission_code="change.update",
            targets=new_targets,
            require_operational=True,
            audit_action="change.update_denied",
            target_id=change.id,
            correlation_id=correlation_id,
            resource_access_policy=resource_access_policy,
        )

    try:
        with transaction.atomic():
            simple_fields = (
                "title",
                "description",
                "change_type",
                "status",
                "environment_type",
                "initiator_label",
                "release_identifier",
                "rollback_plan",
                "rollback_reference",
                "metadata",
            )
            for field in simple_fields:
                if field in data:
                    setattr(change, field, data[field])

            if "started_at" in data:
                change.started_at = ensure_utc_aware(data["started_at"])
            if "completed_at" in data:
                change.completed_at = (
                    ensure_utc_aware(data["completed_at"]) if data["completed_at"] is not None else None
                )
            if "rolled_back_at" in data:
                change.rolled_back_at = (
                    ensure_utc_aware(data["rolled_back_at"])
                    if data["rolled_back_at"] is not None
                    else None
                )
            if "initiator_membership_id" in data:
                init_user, init_mem = _resolve_initiator(
                    organization=organization,
                    initiator_membership_id=data["initiator_membership_id"],
                )
                change.initiator = init_user
                change.initiator_membership = init_mem
                if "initiator_label" not in data and init_user is not None:
                    change.initiator_label = init_user.email

            if new_targets is not None and "environment_type" not in data and not change.environment_type:
                change.environment_type = _infer_environment_type("", new_targets)

            change.updated_by = actor
            change.updated_by_membership = actor_membership
            change.save()

            if new_targets is not None:
                ChangeEventService.objects.filter(
                    organization=organization,
                    change_event=change,
                ).delete()
                for svc, env in new_targets:
                    ChangeEventService(
                        organization=organization,
                        change_event=change,
                        service=svc,
                        environment=env,
                    ).save()

            record_authorization_audit(
                organization=organization,
                actor=actor,
                action="change.updated",
                target_type="change_event",
                target_id=change.id,
                correlation_id=correlation_id,
                metadata={"updated_fields": sorted(data.keys())},
            )
    except DjangoValidationError as exc:
        _raise_drf_validation(exc)
    except IntegrityError as exc:
        raise ValidationError({"non_field_errors": ["Duplicate or invalid change update."]}) from exc

    return _change_base_queryset(organization).get(pk=change.pk)


def run_change_impact_analysis(
    *,
    organization: Organization,
    actor: User,
    change_id: uuid.UUID,
    baseline_window_minutes: int = DEFAULT_ANALYSIS_WINDOW_MINUTES,
    post_window_minutes: int = DEFAULT_ANALYSIS_WINDOW_MINUTES,
    max_depth: int = DEFAULT_MAX_DEPENDENCY_DEPTH,
    correlation_id: str = "",
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> dict[str, Any]:
    """Run and persist a new deterministic ChangeImpactAnalysis snapshot."""
    _require_active_membership(organization, actor)
    _validate_window_params(
        baseline_window_minutes=baseline_window_minutes,
        post_window_minutes=post_window_minutes,
        max_depth=max_depth,
    )
    change = _change_base_queryset(organization).filter(pk=change_id).first()
    if change is None:
        raise Http404("Change event not found.")

    targets = [(link.service, link.environment) for link in change.affected_service_links.all()]
    actor_membership = _assert_can_access_all_targets(
        organization=organization,
        actor=actor,
        permission_code="change.analyze",
        targets=targets,
        require_operational=True,
        audit_action="change.analyze_denied",
        target_id=change.id,
        correlation_id=correlation_id,
        resource_access_policy=resource_access_policy,
    )

    computed = compute_change_impact_payload(
        organization=organization,
        actor=actor,
        change_event=change,
        baseline_window_minutes=baseline_window_minutes,
        post_window_minutes=post_window_minutes,
        max_depth=max_depth,
        resource_access_policy=resource_access_policy,
    )
    with transaction.atomic():
        analysis = ChangeImpactAnalysis.objects.create(
            organization=organization,
            change_event=change,
            analyzed_by=actor,
            analyzed_by_membership=actor_membership,
            **computed,
        )
        record_authorization_audit(
            organization=organization,
            actor=actor,
            action="change.analyzed",
            target_type="change_impact_analysis",
            target_id=analysis.id,
            correlation_id=correlation_id,
            metadata={
                "change_event_id": str(change.id),
                "association_level": analysis.association_level,
                "baseline_window_minutes": baseline_window_minutes,
                "post_window_minutes": post_window_minutes,
            },
        )

    return filter_analysis_for_actor(
        analysis=analysis,
        organization=organization,
        actor=actor,
        resource_access_policy=resource_access_policy,
    )


def list_change_analyses(
    *,
    organization: Organization,
    actor: User,
    change_id: uuid.UUID,
    correlation_id: str = "",
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> list[ChangeImpactAnalysis]:
    """List retained historical impact analysis snapshots for a visible change."""
    change = get_change_event(
        organization=organization,
        actor=actor,
        change_id=change_id,
        correlation_id=correlation_id,
        resource_access_policy=resource_access_policy,
    )
    return list(
        ChangeImpactAnalysis.objects.select_related("analyzed_by")
        .filter(organization=organization, change_event=change)
        .order_by("-created_at")
    )


def get_change_analysis(
    *,
    organization: Organization,
    actor: User,
    change_id: uuid.UUID,
    analysis_id: uuid.UUID,
    correlation_id: str = "",
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> dict[str, Any]:
    """Inspect a specific retained historical impact analysis snapshot."""
    change = get_change_event(
        organization=organization,
        actor=actor,
        change_id=change_id,
        correlation_id=correlation_id,
        resource_access_policy=resource_access_policy,
    )
    analysis = (
        ChangeImpactAnalysis.objects.select_related("analyzed_by")
        .filter(organization=organization, change_event=change, pk=analysis_id)
        .first()
    )
    if analysis is None:
        raise Http404("Change impact analysis not found.")
    return filter_analysis_for_actor(
        analysis=analysis,
        organization=organization,
        actor=actor,
        resource_access_policy=resource_access_policy,
    )


def list_change_incidents(
    *,
    organization: Organization,
    actor: User,
    change_id: uuid.UUID,
    correlation_id: str = "",
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> list[ChangeIncidentLink]:
    """List explicitly linked incidents visible to the actor."""
    change = get_change_event(
        organization=organization,
        actor=actor,
        change_id=change_id,
        correlation_id=correlation_id,
        resource_access_policy=resource_access_policy,
    )
    links = list(change.incident_links.all())
    return [
        link
        for link in links
        if has_permission(
            actor,
            "incident.view",
            organization,
            resource=link.incident.service,
            environment=link.incident.environment,
            resource_access_policy=resource_access_policy,
        )
    ]


def _assert_can_link_incident(
    *,
    organization: Organization,
    actor: User,
    change: ChangeEvent,
    incident: Incident,
    audit_action: str,
    correlation_id: str,
    resource_access_policy: ResourceAccessPolicy | None,
) -> OrganizationMembership:
    targets = [(link.service, link.environment) for link in change.affected_service_links.all()]
    actor_membership = _assert_can_access_all_targets(
        organization=organization,
        actor=actor,
        permission_code="change.link_incident",
        targets=targets,
        require_operational=True,
        audit_action=audit_action,
        target_id=change.id,
        correlation_id=correlation_id,
        resource_access_policy=resource_access_policy,
    )
    can_view_inc = has_permission(
        actor,
        "incident.view",
        organization,
        resource=incident.service,
        environment=incident.environment,
        resource_access_policy=resource_access_policy,
    )
    can_edit_inc = has_permission(
        actor,
        "incident.update",
        organization,
        resource=incident.service,
        environment=incident.environment,
        resource_access_policy=resource_access_policy,
    ) or has_permission(
        actor,
        "incident.investigate",
        organization,
        resource=incident.service,
        environment=incident.environment,
        resource_access_policy=resource_access_policy,
    )
    if not (can_view_inc and can_edit_inc):
        exc = PermissionDenied(
            detail="Linking incidents requires 'incident.view' and 'incident.update' or 'incident.investigate' on the incident scope.",
            code="permission_denied",
        )
        _record_denied_if_active_member(
            organization=organization,
            actor=actor,
            action=audit_action,
            target_type="change_event",
            target_id=change.id,
            exc=exc,
            correlation_id=correlation_id,
            extra_metadata={"incident_id": str(incident.id)},
        )
        raise exc
    return actor_membership


def link_incident_to_change(
    *,
    organization: Organization,
    actor: User,
    change_id: uuid.UUID,
    incident_id: uuid.UUID,
    relationship_label: str = AssociationLevel.POTENTIALLY_RELATED,
    rationale: str = "",
    correlation_id: str = "",
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> ChangeIncidentLink:
    """Explicitly associate an Incident with a ChangeEvent."""
    _require_active_membership(organization, actor)
    change = _change_base_queryset(organization).filter(pk=change_id).first()
    if change is None:
        raise Http404("Change event not found.")
    incident = (
        Incident.objects.select_related("service", "environment")
        .filter(organization=organization, pk=incident_id)
        .first()
    )
    if incident is None:
        raise Http404("Incident not found.")

    actor_membership = _assert_can_link_incident(
        organization=organization,
        actor=actor,
        change=change,
        incident=incident,
        audit_action="change.link_incident_denied",
        correlation_id=correlation_id,
        resource_access_policy=resource_access_policy,
    )

    try:
        with transaction.atomic():
            existing = ChangeIncidentLink.objects.filter(
                organization=organization,
                change_event=change,
                incident=incident,
            ).first()
            if existing is not None:
                raise ValidationError(
                    {"incident_id": ["This incident is already linked to the change event."]}
                )
            link = ChangeIncidentLink(
                organization=organization,
                change_event=change,
                incident=incident,
                relationship_label=relationship_label,
                rationale=rationale,
                linked_by=actor,
                linked_by_membership=actor_membership,
            )
            link.save()
            IncidentTimelineEvent.objects.create(
                organization=organization,
                incident=incident,
                actor=actor,
                actor_membership=actor_membership,
                event_type=IncidentTimelineEvent.EventType.CORRELATION_UPDATED,
                summary=f"Linked change event '{change.title[:160]}' ({link.relationship_label}).",
                metadata={
                    "change_event_id": str(change.id),
                    "change_type": change.change_type,
                    "relationship_label": link.relationship_label,
                    "action": "linked",
                },
            )
            record_authorization_audit(
                organization=organization,
                actor=actor,
                action="change.incident_linked",
                target_type="change_event",
                target_id=change.id,
                correlation_id=correlation_id,
                metadata={
                    "incident_id": str(incident.id),
                    "relationship_label": link.relationship_label,
                },
            )
    except DjangoValidationError as exc:
        _raise_drf_validation(exc)
    except IntegrityError as exc:
        raise ValidationError(
            {"incident_id": ["This incident is already linked to the change event."]}
        ) from exc

    return ChangeIncidentLink.objects.select_related(
        "incident__service",
        "incident__environment",
        "linked_by",
    ).get(pk=link.pk)


def unlink_incident_from_change(
    *,
    organization: Organization,
    actor: User,
    change_id: uuid.UUID,
    incident_id: uuid.UUID,
    correlation_id: str = "",
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> None:
    """Disassociate an Incident from a ChangeEvent while preserving audit & timeline history."""
    _require_active_membership(organization, actor)
    change = _change_base_queryset(organization).filter(pk=change_id).first()
    if change is None:
        raise Http404("Change event not found.")
    link = (
        ChangeIncidentLink.objects.select_related("incident__service", "incident__environment")
        .filter(organization=organization, change_event=change, incident_id=incident_id)
        .first()
    )
    if link is None:
        raise Http404("Change-incident link not found.")

    incident = link.incident
    actor_membership = _assert_can_link_incident(
        organization=organization,
        actor=actor,
        change=change,
        incident=incident,
        audit_action="change.unlink_incident_denied",
        correlation_id=correlation_id,
        resource_access_policy=resource_access_policy,
    )

    with transaction.atomic():
        previous_label = link.relationship_label
        link.delete()
        IncidentTimelineEvent.objects.create(
            organization=organization,
            incident=incident,
            actor=actor,
            actor_membership=actor_membership,
            event_type=IncidentTimelineEvent.EventType.CORRELATION_UPDATED,
            summary=f"Unlinked change event '{change.title[:160]}'.",
            metadata={
                "change_event_id": str(change.id),
                "previous_relationship_label": previous_label,
                "action": "unlinked",
            },
        )
        record_authorization_audit(
            organization=organization,
            actor=actor,
            action="change.incident_unlinked",
            target_type="change_event",
            target_id=change.id,
            correlation_id=correlation_id,
            metadata={
                "incident_id": str(incident.id),
                "previous_relationship_label": previous_label,
            },
        )


def list_incident_related_changes(
    *,
    organization: Organization,
    actor: User,
    incident_id: uuid.UUID,
    include_candidates: bool = False,
    window_hours: int = DEFAULT_INCIDENT_CHANGE_WINDOW_HOURS,
    correlation_id: str = "",
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> dict[str, Any]:
    """Return explicitly linked (and optional window-detected) changes for an Incident.

    Enforces:
    - Active organization membership and strict same-org incident lookup (404).
    - ``incident.view`` on the incident's ``(service, environment)`` (403 + audit).
    - ``change.view`` per ``(service, environment)`` on every returned change so
      restricted-environment changes are completely omitted.
    - Fail-closed 403 + audit when the caller holds no visible related changes and
      lacks ``change.view`` for the incident scope.
    - Operational-organization and dual-RBAC capability calculation for linking/unlinking.
    """
    _require_active_membership(organization, actor)

    if (
        isinstance(window_hours, bool)
        or not isinstance(window_hours, int)
        or window_hours < MIN_INCIDENT_CHANGE_WINDOW_HOURS
        or window_hours > MAX_INCIDENT_CHANGE_WINDOW_HOURS
    ):
        raise ValidationError(
            {
                "window_hours": [
                    f"window_hours must be an integer between {MIN_INCIDENT_CHANGE_WINDOW_HOURS} "
                    f"and {MAX_INCIDENT_CHANGE_WINDOW_HOURS}."
                ]
            }
        )

    incident = (
        Incident.objects.select_related("service", "environment")
        .prefetch_related(
            Prefetch(
                "affected_services",
                queryset=IncidentAffectedService.objects.select_related("service"),
            )
        )
        .filter(organization=organization, pk=incident_id)
        .first()
    )
    if incident is None:
        raise Http404("Incident not found.")

    try:
        require_permission(
            actor,
            "incident.view",
            organization,
            resource=incident.service,
            environment=incident.environment,
            resource_access_policy=resource_access_policy,
        )
    except PermissionDenied as exc:
        _record_denied_if_active_member(
            organization=organization,
            actor=actor,
            action="incident.view_denied",
            target_type="incident",
            target_id=incident.id,
            exc=exc,
            correlation_id=correlation_id,
        )
        raise

    # Memoize RBAC lookups per (permission_code, service_id, environment_id) for this call.
    perm_cache: dict[tuple[str, uuid.UUID | None, uuid.UUID | None], bool] = {}

    def _perm(
        code: str,
        service: Service | None = None,
        environment: Environment | None = None,
    ) -> bool:
        key = (code, service.id if service is not None else None, environment.id if environment is not None else None)
        cached = perm_cache.get(key)
        if cached is not None:
            return cached
        decision = has_permission(
            actor,
            code,
            organization,
            resource=service,
            environment=environment,
            resource_access_policy=resource_access_policy,
        )
        perm_cache[key] = decision
        return decision

    def _can_view_change_target(service: Service, environment: Environment | None) -> bool:
        return _perm("change.view", service, environment)

    def _can_view_change(change: ChangeEvent) -> bool:
        return any(
            _can_view_change_target(link.service, link.environment)
            for link in change.affected_service_links.all()
        )

    incident_detected_at = ensure_utc_aware(incident.first_detected_at)
    raw_ended = incident.resolved_at or incident.closed_at
    incident_ended_at = ensure_utc_aware(raw_ended) if raw_ended is not None else None

    org_is_operational = bool(organization.is_operational)
    can_edit_incident = org_is_operational and (
        _perm("incident.update", incident.service, incident.environment)
        or _perm("incident.investigate", incident.service, incident.environment)
    )

    def _can_mutate_link(change: ChangeEvent) -> bool:
        if not can_edit_incident:
            return False
        targets = list(change.affected_service_links.all())
        return bool(targets) and all(
            _perm("change.link_incident", target.service, target.environment)
            for target in targets
        )

    # 1. Explicitly linked changes (batched prefetch to avoid N+1 queries)
    raw_links = list(
        ChangeIncidentLink.objects.select_related("linked_by")
        .filter(organization=organization, incident=incident)
        .order_by("-created_at")
    )
    all_linked_change_ids = [link.change_event_id for link in raw_links]
    changes_by_id = (
        {
            chg.id: chg
            for chg in _change_base_queryset(organization).filter(pk__in=all_linked_change_ids)
        }
        if all_linked_change_ids
        else {}
    )

    visible_linked_entries: list[dict[str, Any]] = []
    for link in raw_links:
        change = changes_by_id.get(link.change_event_id)
        if change is None or not _can_view_change(change):
            continue
        visible_linked_entries.append(
            {
                "change": change,
                "link": link,
                "can_unlink": _can_mutate_link(change),
            }
        )
    visible_linked_entries.sort(
        key=lambda item: (
            ensure_utc_aware(item["change"].started_at),
            ensure_utc_aware(item["link"].created_at),
        ),
        reverse=True,
    )

    # 2. Optional bounded window-detected candidate changes (non-causal)
    secondary_services = [
        asvc.service
        for asvc in incident.affected_services.all()
        if asvc.service_id != incident.service_id
    ]
    secondary_service_ids = [svc.id for svc in secondary_services]
    window_delta = timedelta(hours=window_hours)
    window_start = incident_detected_at - window_delta
    window_end = (incident_ended_at or incident_detected_at) + window_delta

    visible_candidate_entries: list[dict[str, Any]] = []
    if include_candidates:
        if incident.environment_id is not None and incident.environment is not None:
            scope_q = Q(
                affected_service_links__service_id=incident.service_id,
            ) & (
                Q(affected_service_links__environment_id=incident.environment_id)
                | Q(affected_service_links__environment_id__isnull=True)
            )
            if secondary_service_ids:
                scope_q |= Q(
                    affected_service_links__service_id__in=secondary_service_ids,
                ) & (
                    Q(
                        affected_service_links__environment__environment_type=(
                            incident.environment.environment_type
                        )
                    )
                    | Q(affected_service_links__environment_id__isnull=True)
                )
        else:
            all_svc_ids = [incident.service_id, *secondary_service_ids]
            scope_q = Q(affected_service_links__service_id__in=all_svc_ids)

        overlap_q = Q(started_at__lte=window_end) & (
            Q(started_at__gte=window_start)
            | Q(completed_at__isnull=False, completed_at__gte=window_start)
        )
        candidate_qs = (
            _change_base_queryset(organization)
            .exclude(status=ChangeEvent.Status.CANCELLED)
            .filter(scope_q & overlap_q)
        )
        if all_linked_change_ids:
            candidate_qs = candidate_qs.exclude(pk__in=all_linked_change_ids)
        candidate_qs = candidate_qs.distinct().order_by("-started_at", "-created_at")[:50]

        for change in candidate_qs:
            if not _can_view_change(change):
                continue
            visible_candidate_entries.append(
                {
                    "change": change,
                    "can_link": _can_mutate_link(change),
                }
            )
            if len(visible_candidate_entries) >= MAX_INCIDENT_CANDIDATE_CHANGES:
                break

    # 3. Fail closed with 403 when nothing is visible and actor lacks change.view on incident scope
    def _has_perm_on_incident_scope(code: str) -> bool:
        if incident.environment is not None:
            if _perm(code, incident.service, incident.environment):
                return True
        else:
            if _perm(code, incident.service):
                return True
            if any(
                _perm(code, incident.service, env)
                for env in Environment.objects.filter(service=incident.service)
            ):
                return True
        for sec_svc in secondary_services:
            if _perm(code, sec_svc):
                return True
            if incident.environment is not None:
                if any(
                    _perm(code, sec_svc, env)
                    for env in Environment.objects.filter(
                        service=sec_svc,
                        environment_type=incident.environment.environment_type,
                    )
                ):
                    return True
        return False

    if not visible_linked_entries and not visible_candidate_entries:
        if not _has_perm_on_incident_scope("change.view"):
            exc = PermissionDenied(
                detail="Missing required permission 'change.view' for this incident's scope.",
                code="permission_denied",
            )
            _record_denied_if_active_member(
                organization=organization,
                actor=actor,
                action="change.view_denied",
                target_type="incident",
                target_id=incident.id,
                exc=exc,
                correlation_id=correlation_id,
                extra_metadata={
                    "service_id": str(incident.service_id),
                    "environment_id": str(incident.environment_id) if incident.environment_id else None,
                },
            )
            raise exc

    # 4. Determine whether actor can link at least one change to this incident
    can_link_any_change = False
    if can_edit_incident:
        can_link_any_change = (
            _has_perm_on_incident_scope("change.link_incident")
            or any(item["can_link"] for item in visible_candidate_entries)
            or any(item["can_unlink"] for item in visible_linked_entries)
            or any(
                _perm("change.link_incident", svc)
                for svc in Service.objects.filter(organization=organization)
            )
            or any(
                _perm("change.link_incident", env.service, env)
                for env in Environment.objects.select_related("service").filter(
                    service__organization=organization
                )
            )
        )

    return {
        "incident": incident,
        "incident_detected_at": incident_detected_at,
        "incident_ended_at": incident_ended_at,
        "window_hours": window_hours,
        "window_start": window_start if include_candidates else None,
        "window_end": window_end if include_candidates else None,
        "linked_entries": visible_linked_entries,
        "candidate_entries": visible_candidate_entries,
        "can_view_target": _can_view_change_target,
        "capabilities": {
            "can_link_any_change": can_link_any_change,
            "can_edit_incident": can_edit_incident,
            "org_is_operational": org_is_operational,
            "org_status": organization.status,
        },
    }
