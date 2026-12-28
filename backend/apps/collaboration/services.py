"""Transactional domain services for Secure Expert Collaboration & Controlled Knowledge Base.

Security & concurrency invariants:
- Incident-scoped organization actions ALWAYS check `incident.view` on `(incident.service, incident.environment)`
  via the centralized RBAC engine first, plus the specific collaboration/evidence/knowledge permission.
- External experts authenticate as standard `accounts.User` + `ExpertProfile` (zero org RBAC roles) and are
  authorized ONLY via an active, unrevoked, unexpired `CollaborationAccessGrant` scoped strictly to
  one `CollaborationRequest` and its single `Incident`.
- Evidence snapshots (`EvidenceShare`) are built from safe normalized models, sanitized deterministically,
  verified free of secret/raw-telemetry markers, and frozen at approval time.
- Lock ordering: Organization -> Service -> Environment -> Incident -> CollaborationRequest -> Child records.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.http import Http404
from django.utils import timezone
from rest_framework import status as http_status
from rest_framework.exceptions import APIException, PermissionDenied, ValidationError

from apps.accounts.models import User
from apps.accounts.tokens import is_account_eligible_for_auth
from apps.alerts.models import Alert
from apps.collaboration.matching import match_experts_for_incident_or_collaboration
from apps.collaboration.models import (
    CollaborationAccessGrant,
    CollaborationMessage,
    CollaborationProposal,
    CollaborationRequest,
    EvidenceShare,
    ExpertProfile,
    ExpertSkillQualification,
    KnowledgeArticle,
    Skill,
    _normalize_skill_slug,
)
from apps.collaboration.sanitization import (
    compute_payload_digest,
    sanitize_structured_value,
    validate_sanitized_payload_safe,
)
from apps.incidents.models import Incident, IncidentTimelineEvent
from apps.incidents.services import get_incident_evidence_and_health_context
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

ALLOWED_EVIDENCE_CATEGORIES: tuple[str, ...] = (
    "incident_summary",
    "timeline_events",
    "alerts",
    "log_events",
    "metric_series",
    "service_health",
)
DEFAULT_EVIDENCE_CATEGORIES: list[str] = [
    "incident_summary",
    "alerts",
    "log_events",
    "metric_series",
    "service_health",
]
DEFAULT_INVITATION_EXPIRES_HOURS = 48
MAX_INVITATION_EXPIRES_HOURS = 168
DEFAULT_GRANT_DURATION_HOURS = 48
MAX_GRANT_DURATION_HOURS = 168


class ConflictError(APIException):
    """HTTP 409 Conflict for concurrent state or lifecycle transitions."""

    status_code = http_status.HTTP_409_CONFLICT
    default_detail = "Operation conflicts with current collaboration state."
    default_code = "collaboration_conflict"


def _normalize_skill_slugs(raw_skills: list[str] | None) -> list[str]:
    slugs: list[str] = []
    for raw in raw_skills or []:
        normalized = _normalize_skill_slug(str(raw))
        if normalized and normalized not in slugs:
            slugs.append(normalized)
    return slugs


def _resolve_skills_for_assignment(skill_items: list[dict[str, Any]] | list[str] | None) -> list[Skill]:
    """Ensure requested normalized Skill records exist and return them."""
    resolved: list[Skill] = []
    seen_slugs: set[str] = set()
    for item in skill_items or []:
        if isinstance(item, dict):
            raw_name = str(item.get("name") or item.get("slug") or "").strip()
            raw_slug = str(item.get("slug") or raw_name).strip()
            desc = str(item.get("description") or "").strip()[:240]
        else:
            raw_name = str(item).strip()
            raw_slug = raw_name
            desc = ""
        normalized_slug = _normalize_skill_slug(raw_slug)
        if not normalized_slug or normalized_slug in seen_slugs:
            continue
        seen_slugs.add(normalized_slug)
        display_name = raw_name[:80] if raw_name else normalized_slug.replace("-", " ").title()
        skill, _ = Skill.objects.get_or_create(
            slug=normalized_slug,
            defaults={"name": display_name, "description": desc},
        )
        resolved.append(skill)
    return resolved


def _normalize_shared_scope(shared_scope: dict[str, Any] | None) -> dict[str, Any]:
    if shared_scope is None:
        raw_categories: Any = DEFAULT_EVIDENCE_CATEGORIES
    elif not isinstance(shared_scope, dict):
        raise ValidationError(
            {"shared_scope": ["shared_scope must be a JSON object."]},
            code="invalid_shared_scope",
        )
    else:
        unexpected_keys = set(shared_scope.keys()) - {"categories"}
        if unexpected_keys:
            raise ValidationError(
                {
                    "shared_scope": [
                        f"Unsupported shared_scope key(s): {', '.join(sorted(unexpected_keys))}."
                    ]
                },
                code="invalid_shared_scope",
            )
        if "categories" in shared_scope:
            raw_categories = shared_scope["categories"]
        else:
            raw_categories = DEFAULT_EVIDENCE_CATEGORIES

    if not isinstance(raw_categories, list) or not raw_categories:
        raise ValidationError(
            {"shared_scope": ["Select at least one evidence category to share."]},
            code="invalid_shared_scope",
        )
    normalized_categories: list[str] = []
    for cat in raw_categories:
        if not isinstance(cat, str) or not cat.strip():
            raise ValidationError(
                {"shared_scope": [f"Unsupported evidence category '{cat}'."]},
                code="unsupported_evidence_category",
            )
        code = cat.strip().lower()
        if code not in ALLOWED_EVIDENCE_CATEGORIES:
            raise ValidationError(
                {"shared_scope": [f"Unsupported evidence category '{cat}'."]},
                code="unsupported_evidence_category",
            )
        if code not in normalized_categories:
            normalized_categories.append(code)
    return {"categories": normalized_categories}


def _record_incident_collaboration_timeline(
    *,
    organization: Organization,
    incident: Incident,
    actor: User | None,
    actor_membership: OrganizationMembership | None,
    summary: str,
    metadata: dict[str, Any] | None = None,
) -> None:
    sanitized_meta = sanitize_structured_value(metadata or {})
    event = IncidentTimelineEvent(
        organization=organization,
        incident=incident,
        actor=actor,
        actor_membership=actor_membership,
        event_type=IncidentTimelineEvent.EventType.NOTE_ADDED,
        summary=summary[:500],
        metadata=sanitized_meta if isinstance(sanitized_meta, dict) else {},
        occurred_at=timezone.now(),
    )
    event.full_clean()
    event.save()


def _lock_collab_in_canonical_order(
    *,
    collab_id: uuid.UUID,
    expected_organization: Organization | None = None,
) -> tuple[Organization, Incident, CollaborationRequest]:
    """Lock Organization -> Service -> Environment -> Incident -> CollaborationRequest safely."""
    meta = (
        CollaborationRequest.objects.select_related("incident")
        .filter(pk=collab_id)
        .values("id", "organization_id", "incident_id", "incident__service_id", "incident__environment_id")
        .first()
    )
    if meta is None:
        raise Http404("Collaboration request not found.")
    if expected_organization is not None and meta["organization_id"] != expected_organization.id:
        raise Http404("Collaboration request not found.")

    locked_org = Organization.objects.select_for_update(no_key=True).get(pk=meta["organization_id"])
    Service.objects.select_for_update(no_key=True).get(pk=meta["incident__service_id"])
    if meta["incident__environment_id"] is not None:
        Environment.objects.select_for_update(no_key=True).get(pk=meta["incident__environment_id"])
    locked_inc = (
        Incident.objects.select_for_update(of=("self",), no_key=True)
        .select_related("service", "environment")
        .get(pk=meta["incident_id"])
    )
    locked_collab = (
        CollaborationRequest.objects.select_for_update(of=("self",), no_key=True)
        .select_related(
            "organization",
            "incident",
            "incident__service",
            "incident__environment",
            "selected_expert",
            "selected_expert__user",
            "requested_by",
        )
        .get(pk=meta["id"])
    )
    return locked_org, locked_inc, locked_collab


def _assert_incident_collaboration_permission(
    *,
    actor: User,
    organization: Organization,
    incident: Incident,
    permission_code: str,
    denied_action: str,
    require_operational: bool = False,
    correlation_id: str = "",
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> OrganizationMembership:
    """Enforce BOTH (Service, Environment) incident.view AND the requested permission."""
    try:
        require_permission(
            actor,
            "incident.view",
            organization,
            resource=incident.service,
            environment=incident.environment,
            require_operational=require_operational,
            resource_access_policy=resource_access_policy,
        )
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
            action=denied_action,
            target_type="incident",
            target_id=incident.id,
            correlation_id=correlation_id,
            exc=exc,
            extra_metadata={
                "service_id": str(incident.service_id),
                "environment_id": str(incident.environment_id) if incident.environment_id else None,
            },
        )
        raise


def _assert_incident_evidence_permission(
    *,
    actor: User,
    organization: Organization,
    incident: Incident,
    permission_code: str,
    denied_action: str,
    require_operational: bool = False,
    correlation_id: str = "",
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> OrganizationMembership:
    """Enforce incident.view + environment-scoped evidence.* permission on incident scope."""
    try:
        require_permission(
            actor,
            "incident.view",
            organization,
            resource=incident.service,
            environment=incident.environment,
            require_operational=require_operational,
            resource_access_policy=resource_access_policy,
        )
        return require_permission(
            actor,
            permission_code,
            organization,
            resource=incident.service,
            environment=incident.environment,
            require_operational=require_operational,
            resource_access_policy=resource_access_policy,
        )
    except PermissionDenied as exc:
        _record_denied_if_active_member(
            organization=organization,
            actor=actor,
            action=denied_action,
            target_type="incident",
            target_id=incident.id,
            correlation_id=correlation_id,
            exc=exc,
            extra_metadata={
                "service_id": str(incident.service_id),
                "environment_id": str(incident.environment_id) if incident.environment_id else None,
            },
        )
        raise


# ---------------------------------------------------------------------------
# Expert Profile & Skill Catalog Services (External Expert Workspace)
# ---------------------------------------------------------------------------


def list_skill_catalog(*, search: str | None = None) -> list[Skill]:
    qs = Skill.objects.all().order_by("name")
    if search and search.strip():
        q = search.strip()
        qs = qs.filter(Q(name__icontains=q) | Q(slug__icontains=q))
    return list(qs[:100])


def get_expert_profile_for_user(*, user: User) -> ExpertProfile:
    if not is_account_eligible_for_auth(user) or not user.is_email_verified:
        raise PermissionDenied(
            detail="Verified active account required for expert workspace.",
            code="expert_account_ineligible",
        )
    profile = (
        ExpertProfile.objects.select_related("user")
        .prefetch_related("skills", "skill_qualifications__skill")
        .filter(user=user)
        .first()
    )
    if profile is None:
        raise Http404("Expert profile not found.")
    return profile


def _sync_expert_skill_qualifications(
    *,
    profile: ExpertProfile,
    skill_slugs: list[str] | None,
    skill_qualifications: list[dict[str, Any]] | None,
) -> None:
    """Sync ExpertProfile.skills and ExpertSkillQualification without allowing self-verification."""
    if skill_qualifications is None and skill_slugs is None:
        return

    item_meta_by_slug: dict[str, dict[str, Any]] = {}
    raw_items: list[Any] = []
    if skill_qualifications is not None:
        for entry in skill_qualifications:
            raw_slug = str(entry.get("slug") or entry.get("name") or "").strip()
            norm = _normalize_skill_slug(raw_slug)
            if not norm:
                continue
            item_meta_by_slug[norm] = {
                "years_experience": entry.get("years_experience"),
                "proficiency_level": entry.get("proficiency_level"),
            }
            raw_items.append(entry)
    elif skill_slugs is not None:
        raw_items = list(skill_slugs)

    resolved_skills = _resolve_skills_for_assignment(raw_items)
    profile.skills.set(resolved_skills)

    keep_skill_ids = [s.id for s in resolved_skills]
    ExpertSkillQualification.objects.filter(expert=profile).exclude(
        skill_id__in=keep_skill_ids
    ).delete()

    existing_map = {
        q.skill_id: q
        for q in ExpertSkillQualification.objects.filter(
            expert=profile, skill_id__in=keep_skill_ids
        )
    }

    for skill in resolved_skills:
        meta = item_meta_by_slug.get(skill.slug, {})
        qual = existing_map.get(skill.id)
        if qual is None:
            qual = ExpertSkillQualification(
                expert=profile,
                skill=skill,
                is_verified=False,  # Self-declared skills are NEVER auto-verified.
                years_experience=(
                    int(meta["years_experience"])
                    if meta.get("years_experience") is not None
                    else 0
                ),
                proficiency_level=(
                    str(meta["proficiency_level"]).strip().lower()
                    if meta.get("proficiency_level")
                    else ExpertSkillQualification.ProficiencyLevel.PROFICIENT
                ),
            )
            try:
                qual.full_clean()
                qual.save()
            except DjangoValidationError as exc:
                _raise_drf_validation(exc)
        elif skill_qualifications is not None:
            changed = False
            if meta.get("years_experience") is not None:
                qual.years_experience = int(meta["years_experience"])
                changed = True
            if meta.get("proficiency_level"):
                qual.proficiency_level = str(meta["proficiency_level"]).strip().lower()
                changed = True
            if changed:
                try:
                    qual.full_clean()
                    qual.save(update_fields=["years_experience", "proficiency_level", "updated_at"])
                except DjangoValidationError as exc:
                    _raise_drf_validation(exc)


def register_or_update_expert_profile(
    *,
    user: User,
    headline: str | None = None,
    professional_summary: str | None = None,
    availability_status: str | None = None,
    years_of_experience: int | None = None,
    specialty_modules: list[str] | None = None,
    service_domains: list[str] | None = None,
    skill_slugs: list[str] | None = None,
    skill_qualifications: list[dict[str, Any]] | None = None,
    correlation_id: str = "",
) -> tuple[ExpertProfile, bool]:
    """Create or update authenticated verified user's ExpertProfile (grants ZERO org RBAC roles)."""
    if not is_account_eligible_for_auth(user) or not user.is_email_verified:
        raise PermissionDenied(
            detail="Only active, email-verified accounts can manage an expert profile.",
            code="expert_account_ineligible",
        )
    with transaction.atomic():
        existing = (
            ExpertProfile.objects.select_for_update(of=("self",), no_key=True)
            .filter(user=user)
            .first()
        )
        created = existing is None
        if existing is None:
            if not headline or not headline.strip():
                raise ValidationError({"headline": ["Expert headline is required."]})
            profile = ExpertProfile(
                user=user,
                headline=headline,
                professional_summary=professional_summary or "",
                availability_status=availability_status or ExpertProfile.AvailabilityStatus.AVAILABLE,
                years_of_experience=years_of_experience if years_of_experience is not None else 0,
                specialty_modules=specialty_modules or [],
                service_domains=service_domains or [],
            )
        else:
            profile = existing
            if headline is not None:
                profile.headline = headline
            if professional_summary is not None:
                profile.professional_summary = professional_summary
            if availability_status is not None:
                profile.availability_status = availability_status
            if years_of_experience is not None:
                profile.years_of_experience = years_of_experience
            if specialty_modules is not None:
                profile.specialty_modules = specialty_modules
            if service_domains is not None:
                profile.service_domains = service_domains

        try:
            profile.full_clean()
            profile.save()
        except DjangoValidationError as exc:
            _raise_drf_validation(exc)

        _sync_expert_skill_qualifications(
            profile=profile,
            skill_slugs=skill_slugs,
            skill_qualifications=skill_qualifications,
        )

        return (
            ExpertProfile.objects.select_related("user")
            .prefetch_related("skills", "skill_qualifications__skill")
            .get(pk=profile.pk),
            created,
        )


# ---------------------------------------------------------------------------
# Organization-Side Discovery & Collaboration Lifecycle Services
# ---------------------------------------------------------------------------


def discover_experts_by_skill(
    *,
    organization: Organization,
    actor: User,
    skill_slugs: list[str] | None = None,
    availability_status: str | None = None,
    incident_id: uuid.UUID | None = None,
    search: str | None = None,
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> list[ExpertProfile]:
    """Discover eligible external experts by normalized skill tags."""
    require_permission(
        actor,
        "expert_request.view",
        organization,
        resource_access_policy=resource_access_policy,
    )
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

    qs = (
        ExpertProfile.objects.select_related("user")
        .prefetch_related("skills", "skill_qualifications__skill")
        .filter(
            is_active=True,
            is_collaboration_permitted=True,
            user__is_active=True,
            user__account_status=User.AccountStatus.ACTIVE,
            user__is_email_verified=True,
        )
        .distinct()
        .order_by("availability_status", "-created_at")
    )

    if availability_status:
        norm_avail = availability_status.strip().lower()
        if norm_avail not in ExpertProfile.AvailabilityStatus.values:
            raise ValidationError(
                {"availability_status": [f"Unsupported availability '{availability_status}'."]}
            )
        qs = qs.filter(availability_status=norm_avail)

    normalized_slugs = _normalize_skill_slugs(skill_slugs)
    if normalized_slugs:
        qs = qs.filter(skills__slug__in=normalized_slugs).distinct()

    if search and search.strip():
        q = search.strip()
        qs = qs.filter(
            Q(headline__icontains=q)
            | Q(professional_summary__icontains=q)
            | Q(skills__name__icontains=q)
            | Q(skills__slug__icontains=q)
        ).distinct()

    return list(qs[:50])


def recommend_experts_for_incident(
    *,
    organization: Organization,
    actor: User,
    incident_id: uuid.UUID,
    required_skill_slugs: list[str] | None = None,
    required_technologies: list[str] | None = None,
    minimum_experience_years: int | None = None,
    require_verified_skills: bool | None = None,
    availability_status: str | None = None,
    include_unavailable: bool = False,
    include_weak: bool = False,
    limit: int = 25,
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> dict[str, Any]:
    """Recommend & explain external experts for a specific incident (read-only, zero auto-grant)."""
    return match_experts_for_incident_or_collaboration(
        organization=organization,
        actor=actor,
        incident_id=incident_id,
        required_skill_slugs=required_skill_slugs,
        required_technologies=required_technologies,
        minimum_experience_years=minimum_experience_years,
        require_verified_skills=require_verified_skills,
        availability_status=availability_status,
        include_unavailable=include_unavailable,
        include_weak=include_weak,
        limit=limit,
        resource_access_policy=resource_access_policy,
    )


def recommend_experts_for_collaboration(
    *,
    organization: Organization,
    actor: User,
    collab_id: uuid.UUID,
    required_skill_slugs: list[str] | None = None,
    required_technologies: list[str] | None = None,
    minimum_experience_years: int | None = None,
    require_verified_skills: bool | None = None,
    availability_status: str | None = None,
    include_unavailable: bool = False,
    include_weak: bool = False,
    limit: int = 25,
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> dict[str, Any]:
    """Recommend & explain external experts for an existing collaboration request (zero auto-grant)."""
    return match_experts_for_incident_or_collaboration(
        organization=organization,
        actor=actor,
        collab_id=collab_id,
        required_skill_slugs=required_skill_slugs,
        required_technologies=required_technologies,
        minimum_experience_years=minimum_experience_years,
        require_verified_skills=require_verified_skills,
        availability_status=availability_status,
        include_unavailable=include_unavailable,
        include_weak=include_weak,
        limit=limit,
        resource_access_policy=resource_access_policy,
    )


def list_collaboration_requests(
    *,
    organization: Organization,
    actor: User,
    incident_id: uuid.UUID | None = None,
    status_filter: str | None = None,
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> list[CollaborationRequest]:
    membership = OrganizationMembership.objects.filter(
        organization=organization,
        user=actor,
        status=OrganizationMembership.Status.ACTIVE,
    ).first()
    if membership is None:
        raise Http404("Organization not found.")

    require_permission(
        actor,
        "expert_request.view",
        organization,
        resource_access_policy=resource_access_policy,
    )

    qs = (
        CollaborationRequest.objects.select_related(
            "organization",
            "incident",
            "incident__service",
            "incident__environment",
            "selected_expert",
            "selected_expert__user",
            "requested_by",
        )
        .prefetch_related(
            "required_skills",
            "selected_expert__skills",
            "selected_expert__skill_qualifications__skill",
            "access_grants",
            "evidence_shares",
            "proposals",
        )
        .filter(organization=organization)
        .order_by("-created_at")
    )
    if incident_id is not None:
        inc = (
            Incident.objects.select_related("service", "environment")
            .filter(organization=organization, pk=incident_id)
            .first()
        )
        if inc is None:
            raise Http404("Incident not found.")
        require_permission(
            actor,
            "incident.view",
            organization,
            resource=inc.service,
            environment=inc.environment,
            resource_access_policy=resource_access_policy,
        )
        qs = qs.filter(incident=inc)
    if status_filter:
        norm_status = status_filter.strip().lower()
        if norm_status not in CollaborationRequest.Status.values:
            raise ValidationError({"status": [f"Unsupported status '{status_filter}'."]})
        qs = qs.filter(status=norm_status)

    perm_cache: dict[tuple[uuid.UUID | None, uuid.UUID | None], bool] = {}

    def _can_view_collab(req: CollaborationRequest) -> bool:
        key = (req.incident.service_id, req.incident.environment_id)
        allowed = perm_cache.get(key)
        if allowed is None:
            allowed = has_permission(
                actor,
                "incident.view",
                organization,
                resource=req.incident.service,
                environment=req.incident.environment,
                resource_access_policy=resource_access_policy,
            )
            perm_cache[key] = allowed
        return allowed

    return [req for req in qs if _can_view_collab(req)]


def get_collaboration_request_for_org(
    *,
    organization: Organization,
    actor: User,
    collab_id: uuid.UUID,
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> CollaborationRequest:
    collab = (
        CollaborationRequest.objects.select_related(
            "organization",
            "incident",
            "incident__service",
            "incident__environment",
            "selected_expert",
            "selected_expert__user",
            "requested_by",
        )
        .prefetch_related(
            "required_skills",
            "selected_expert__skills",
            "selected_expert__skill_qualifications__skill",
            "access_grants",
            "evidence_shares",
            "proposals",
        )
        .filter(organization=organization, pk=collab_id)
        .first()
    )
    if collab is None:
        raise Http404("Collaboration request not found.")
    _assert_incident_collaboration_permission(
        actor=actor,
        organization=organization,
        incident=collab.incident,
        permission_code="expert_request.view",
        denied_action="collaboration.view_denied",
        resource_access_policy=resource_access_policy,
    )
    return collab


def create_collaboration_request(
    *,
    organization: Organization,
    actor: User,
    incident_id: uuid.UUID,
    title: str,
    problem_description: str,
    required_skill_slugs: list[str] | None = None,
    required_technologies: list[str] | None = None,
    minimum_experience_years: int = 0,
    require_verified_skills: bool = False,
    selected_expert_id: uuid.UUID | None = None,
    send_invite: bool = False,
    invitation_expires_hours: int = DEFAULT_INVITATION_EXPIRES_HOURS,
    correlation_id: str = "",
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> CollaborationRequest:
    """Create an incident-scoped CollaborationRequest (draft or immediately invited)."""
    if invitation_expires_hours < 1 or invitation_expires_hours > MAX_INVITATION_EXPIRES_HOURS:
        raise ValidationError(
            {
                "invitation_expires_hours": [
                    f"Invitation TTL must be between 1 and {MAX_INVITATION_EXPIRES_HOURS} hours."
                ]
            }
        )
    if send_invite and selected_expert_id is None:
        raise ValidationError(
            {"selected_expert_id": ["An eligible expert must be selected to send an invitation."]}
        )

    with transaction.atomic():
        locked_org = Organization.objects.select_for_update(no_key=True).get(pk=organization.pk)
        target = (
            Incident.objects.select_related("service", "environment")
            .filter(organization=locked_org, pk=incident_id)
            .first()
        )
        if target is None:
            raise Http404("Incident not found.")

        Service.objects.select_for_update(no_key=True).get(pk=target.service_id)
        if target.environment_id is not None:
            Environment.objects.select_for_update(no_key=True).get(pk=target.environment_id)
        locked_inc = (
            Incident.objects.select_for_update(of=("self",), no_key=True)
            .select_related("service", "environment")
            .get(pk=target.pk)
        )

        actor_membership = _assert_incident_collaboration_permission(
            actor=actor,
            organization=locked_org,
            incident=locked_inc,
            permission_code="expert_request.create",
            denied_action="collaboration.create_denied",
            require_operational=True,
            correlation_id=correlation_id,
            resource_access_policy=resource_access_policy,
        )
        if send_invite:
            require_permission(
                actor,
                "expert_request.manage",
                locked_org,
                require_operational=True,
                resource_access_policy=resource_access_policy,
            )

        if locked_inc.status == Incident.Status.CLOSED:
            raise ConflictError(
                detail="Cannot create expert collaboration for a closed incident.",
                code="incident_closed",
            )
        if CollaborationRequest.objects.filter(
            incident=locked_inc,
            status__in=[CollaborationRequest.Status.ACCEPTED, CollaborationRequest.Status.ACTIVE],
        ).exists():
            raise ConflictError(
                detail="This incident already has an active collaboration session.",
                code="active_collaboration_exists",
            )

        expert: ExpertProfile | None = None
        if selected_expert_id is not None:
            expert = (
                ExpertProfile.objects.select_related("user")
                .filter(pk=selected_expert_id)
                .first()
            )
            if expert is None or not expert.is_eligible_for_collaboration:
                raise ValidationError(
                    {"selected_expert_id": ["Selected expert profile is unavailable or ineligible."]},
                    code="expert_ineligible",
                )

        now = timezone.now()
        initial_status = (
            CollaborationRequest.Status.REQUESTED
            if send_invite
            else CollaborationRequest.Status.DRAFT
        )
        collab = CollaborationRequest(
            organization=locked_org,
            incident=locked_inc,
            requested_by=actor,
            requested_by_membership=actor_membership,
            selected_expert=expert,
            title=title,
            problem_description=problem_description,
            minimum_experience_years=minimum_experience_years,
            require_verified_skills=require_verified_skills,
            required_technologies=required_technologies or [],
            status=initial_status,
            invited_at=now if send_invite else None,
            invitation_expires_at=(
                now + timedelta(hours=invitation_expires_hours) if send_invite else None
            ),
        )
        try:
            collab.full_clean()
            collab.save()
        except DjangoValidationError as exc:
            _raise_drf_validation(exc)

        if required_skill_slugs:
            collab.required_skills.set(_resolve_skills_for_assignment(required_skill_slugs))

        _record_incident_collaboration_timeline(
            organization=locked_org,
            incident=locked_inc,
            actor=actor,
            actor_membership=actor_membership,
            summary=(
                f"Expert collaboration '{collab.title}' requested by {actor.email}."
                if send_invite
                else f"Expert collaboration draft '{collab.title}' created by {actor.email}."
            ),
            metadata={
                "collaboration_request_id": str(collab.id),
                "status": collab.status,
                "selected_expert_id": str(expert.id) if expert else None,
            },
        )
        record_authorization_audit(
            organization=locked_org,
            actor=actor,
            action="collaboration.invited" if send_invite else "collaboration.requested",
            target_type="collaboration_request",
            target_id=collab.id,
            correlation_id=correlation_id,
            metadata={
                "incident_id": str(locked_inc.id),
                "selected_expert_id": str(expert.id) if expert else None,
                "status": collab.status,
            },
        )
        return get_collaboration_request_for_org(
            organization=locked_org,
            actor=actor,
            collab_id=collab.id,
            resource_access_policy=resource_access_policy,
        )


def invite_expert_to_collaboration(
    *,
    organization: Organization,
    actor: User,
    collab_id: uuid.UUID,
    selected_expert_id: uuid.UUID,
    invitation_expires_hours: int = DEFAULT_INVITATION_EXPIRES_HOURS,
    correlation_id: str = "",
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> CollaborationRequest:
    if invitation_expires_hours < 1 or invitation_expires_hours > MAX_INVITATION_EXPIRES_HOURS:
        raise ValidationError(
            {
                "invitation_expires_hours": [
                    f"Invitation TTL must be between 1 and {MAX_INVITATION_EXPIRES_HOURS} hours."
                ]
            }
        )

    with transaction.atomic():
        locked_org, locked_inc, locked_collab = _lock_collab_in_canonical_order(
            collab_id=collab_id,
            expected_organization=organization,
        )
        actor_membership = _assert_incident_collaboration_permission(
            actor=actor,
            organization=locked_org,
            incident=locked_inc,
            permission_code="expert_request.manage",
            denied_action="collaboration.invite_denied",
            require_operational=True,
            correlation_id=correlation_id,
            resource_access_policy=resource_access_policy,
        )

        if locked_collab.status not in {
            CollaborationRequest.Status.DRAFT,
            CollaborationRequest.Status.REQUESTED,
            CollaborationRequest.Status.REJECTED,
            CollaborationRequest.Status.EXPIRED,
        }:
            raise ConflictError(
                detail=f"Cannot invite an expert when collaboration status is '{locked_collab.status}'.",
                code="invalid_collaboration_transition",
            )
        if CollaborationRequest.objects.filter(
            incident=locked_inc,
            status__in=[CollaborationRequest.Status.ACCEPTED, CollaborationRequest.Status.ACTIVE],
        ).exists():
            raise ConflictError(
                detail="This incident already has an active collaboration session.",
                code="active_collaboration_exists",
            )

        expert = (
            ExpertProfile.objects.select_related("user")
            .filter(pk=selected_expert_id)
            .first()
        )
        if expert is None or not expert.is_eligible_for_collaboration:
            raise ValidationError(
                {"selected_expert_id": ["Selected expert profile is unavailable or ineligible."]},
                code="expert_ineligible",
            )

        previous_status = locked_collab.status
        previous_expert_id = locked_collab.selected_expert_id
        now = timezone.now()
        locked_collab.selected_expert = expert
        locked_collab.status = CollaborationRequest.Status.REQUESTED
        locked_collab.invited_at = now
        locked_collab.invitation_expires_at = now + timedelta(hours=invitation_expires_hours)
        locked_collab.rejected_at = None
        locked_collab.rejection_reason = ""
        try:
            locked_collab.full_clean()
            locked_collab.save()
        except DjangoValidationError as exc:
            _raise_drf_validation(exc)

        _record_incident_collaboration_timeline(
            organization=locked_org,
            incident=locked_inc,
            actor=actor,
            actor_membership=actor_membership,
            summary=f"Invited external expert '{expert.headline}' to collaboration '{locked_collab.title}'.",
            metadata={
                "collaboration_request_id": str(locked_collab.id),
                "selected_expert_id": str(expert.id),
                "previous_status": previous_status,
                "previous_expert_id": str(previous_expert_id) if previous_expert_id else None,
                "invitation_expires_at": locked_collab.invitation_expires_at.isoformat(),
            },
        )
        record_authorization_audit(
            organization=locked_org,
            actor=actor,
            action="collaboration.invited",
            target_type="collaboration_request",
            target_id=locked_collab.id,
            correlation_id=correlation_id,
            metadata={
                "incident_id": str(locked_inc.id),
                "selected_expert_id": str(expert.id),
                "previous_status": previous_status,
            },
        )
        return get_collaboration_request_for_org(
            organization=locked_org,
            actor=actor,
            collab_id=locked_collab.id,
            resource_access_policy=resource_access_policy,
        )


def _build_sanitized_evidence_snapshot(
    *,
    organization: Organization,
    actor: User,
    collab: CollaborationRequest,
    shared_scope: dict[str, Any],
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Build deterministic, redacted evidence payload strictly from safe normalized models."""
    context = get_incident_evidence_and_health_context(
        organization=organization,
        actor=actor,
        incident_id=collab.incident_id,
        resource_access_policy=resource_access_policy,
    )
    incident: Incident = context["incident"]
    categories: list[str] = list(shared_scope["categories"])

    raw_snapshot: dict[str, Any] = {
        "collaboration_request_id": str(collab.id),
        "incident_id": str(incident.id),
        "generated_at": timezone.now().isoformat(),
        "included_categories": categories,
    }

    if "incident_summary" in categories:
        raw_snapshot["incident_summary"] = {
            "title": incident.title,
            "description": incident.description,
            "severity": incident.severity,
            "status": incident.status,
            "monitoring_module": incident.monitoring_module,
            "occurrence_count": incident.occurrence_count,
            "first_detected_at": (
                incident.first_detected_at.isoformat() if incident.first_detected_at else None
            ),
            "last_alert_at": (
                incident.last_alert_at.isoformat() if incident.last_alert_at else None
            ),
            "service_name": incident.service.name,
            "service_slug": incident.service.slug,
            "environment_name": incident.environment.name if incident.environment_id else None,
            "environment_slug": incident.environment.slug if incident.environment_id else None,
            "environment_type": (
                incident.environment.environment_type if incident.environment_id else None
            ),
            "problem_statement": collab.problem_description,
        }

    if "timeline_events" in categories:
        events = list(
            IncidentTimelineEvent.objects.filter(organization=organization, incident=incident)
            .order_by("occurred_at", "created_at")[:25]
        )
        raw_snapshot["timeline_events"] = [
            {
                "id": str(ev.id),
                "event_type": ev.event_type,
                "summary": ev.summary,
                "occurred_at": ev.occurred_at.isoformat(),
                "metadata": ev.metadata or {},
            }
            for ev in events
        ]

    if "alerts" in categories:
        alert_links = list(
            Alert.objects.filter(
                organization=organization,
                incident_links__incident=incident,
            )
            .select_related("service", "environment", "rule")
            .order_by("-last_detected_at")[:20]
        )
        raw_snapshot["alerts"] = [
            {
                "id": str(al.id),
                "title": al.title,
                "description": al.description,
                "severity": al.severity,
                "status": al.status,
                "monitoring_module": al.monitoring_module,
                "occurrence_count": al.occurrence_count,
                "first_detected_at": al.first_detected_at.isoformat(),
                "last_detected_at": al.last_detected_at.isoformat(),
                "environment_slug": al.environment.slug if al.environment_id else None,
                "rule_name": al.rule.name if al.rule_id else None,
            }
            for al in alert_links
        ]

    if "log_events" in categories:
        raw_snapshot["log_events"] = [
            {
                "id": str(ev.id),
                "occurred_at": ev.occurred_at.isoformat(),
                "severity": ev.severity,
                "event_type": ev.event_type,
                "message": ev.message,
                "environment_slug": ev.environment.slug if ev.environment_id else None,
                "attributes": ev.attributes or {},
            }
            for ev in context["log_events"]
        ]

    if "metric_series" in categories:
        raw_snapshot["metric_series"] = [
            {
                "id": str(entry["series"].id),
                "name": entry["series"].name,
                "metric_type": entry["series"].metric_type,
                "unit": entry["series"].unit,
                "environment_slug": (
                    entry["series"].environment.slug if entry["series"].environment_id else None
                ),
                "attributes": entry["series"].attributes or {},
                "recent_points": [
                    {
                        "timestamp": pt.timestamp.isoformat(),
                        "value": float(pt.value),
                    }
                    for pt in entry["recent_points"]
                ],
            }
            for entry in context["metric_series"]
        ]

    if "service_health" in categories:
        health = dict(context["service_health"])
        if health.get("environment") and health["environment"].get("id"):
            health["environment"] = {
                **health["environment"],
                "id": str(health["environment"]["id"]),
            }
        health["service_id"] = str(health["service_id"])
        health["integrations"] = [
            {
                "id": str(it["id"]),
                "name": it["name"],
                "definition_code": it["definition_code"],
                "environment_slug": it["environment_slug"],
                "status": it["status"],
                "health_state": it["health_state"],
                "last_error_code": it["last_error_code"],
                "last_error_summary": it["last_error_summary"],
            }
            for it in health.get("integrations", [])
        ]
        deps = health.get("dependencies", {})
        health["dependencies"] = {
            "depends_on": [
                {**d, "service_id": str(d["service_id"])} for d in deps.get("depends_on", [])
            ],
            "depended_on_by": [
                {**d, "service_id": str(d["service_id"])} for d in deps.get("depended_on_by", [])
            ],
        }
        raw_snapshot["service_health"] = health

    triggered_rules: set[str] = set()
    redacted_keys: set[str] = set()
    sanitized_payload = sanitize_structured_value(
        raw_snapshot,
        triggered_rules=triggered_rules,
        redacted_keys=redacted_keys,
    )
    validate_sanitized_payload_safe(sanitized_payload, path="shared_payload")
    redaction_summary = {
        "redacted_key_count": len(redacted_keys),
        "redacted_keys": sorted(redacted_keys),
        "triggered_rules": sorted(triggered_rules),
        "categories": categories,
    }
    return sanitized_payload, redaction_summary


def preview_evidence_for_collaboration(
    *,
    organization: Organization,
    actor: User,
    collab_id: uuid.UUID,
    shared_scope: dict[str, Any] | None = None,
    correlation_id: str = "",
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> dict[str, Any]:
    """Generate a sanitized preview of evidence proposed for external sharing."""
    collab = (
        CollaborationRequest.objects.select_related(
            "organization",
            "incident",
            "incident__service",
            "incident__environment",
        )
        .filter(organization=organization, pk=collab_id)
        .first()
    )
    if collab is None:
        raise Http404("Collaboration request not found.")

    _assert_incident_evidence_permission(
        actor=actor,
        organization=organization,
        incident=collab.incident,
        permission_code="evidence.sanitize",
        denied_action="evidence.preview_denied",
        correlation_id=correlation_id,
        resource_access_policy=resource_access_policy,
    )
    normalized_scope = _normalize_shared_scope(shared_scope)
    sanitized_payload, redaction_summary = _build_sanitized_evidence_snapshot(
        organization=organization,
        actor=actor,
        collab=collab,
        shared_scope=normalized_scope,
        resource_access_policy=resource_access_policy,
    )
    return {
        "collaboration_request_id": str(collab.id),
        "incident_id": str(collab.incident_id),
        "shared_scope": normalized_scope,
        "shared_payload": sanitized_payload,
        "redaction_summary": redaction_summary,
        "content_digest": compute_payload_digest(sanitized_payload),
    }


def approve_evidence_share(
    *,
    organization: Organization,
    actor: User,
    collab_id: uuid.UUID,
    shared_scope: dict[str, Any] | None = None,
    correlation_id: str = "",
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> EvidenceShare:
    """Explicitly approve and freeze an immutable, versioned sanitized EvidenceShare snapshot."""
    normalized_scope = _normalize_shared_scope(shared_scope)

    with transaction.atomic():
        locked_org, locked_inc, locked_collab = _lock_collab_in_canonical_order(
            collab_id=collab_id,
            expected_organization=organization,
        )
        approver_membership = _assert_incident_evidence_permission(
            actor=actor,
            organization=locked_org,
            incident=locked_inc,
            permission_code="evidence.approve",
            denied_action="evidence.approve_denied",
            require_operational=True,
            correlation_id=correlation_id,
            resource_access_policy=resource_access_policy,
        )

        if locked_collab.status in CollaborationRequest.TERMINAL_STATUSES:
            raise ConflictError(
                detail=f"Cannot approve evidence share when collaboration is '{locked_collab.status}'.",
                code="invalid_collaboration_state",
            )

        sanitized_payload, redaction_summary = _build_sanitized_evidence_snapshot(
            organization=locked_org,
            actor=actor,
            collab=locked_collab,
            shared_scope=normalized_scope,
            resource_access_policy=resource_access_policy,
        )

        existing_shares = list(
            EvidenceShare.objects.select_for_update(of=("self",), no_key=True)
            .filter(collaboration_request=locked_collab)
            .order_by("-version")
        )
        max_version = max((share.version for share in existing_shares), default=0)
        now = timezone.now()
        for existing in existing_shares:
            if existing.is_active:
                existing.is_active = False
                existing.save(update_fields=["is_active", "updated_at"])

        share = EvidenceShare(
            organization=locked_org,
            collaboration_request=locked_collab,
            incident=locked_inc,
            version=max_version + 1,
            shared_scope=normalized_scope,
            shared_payload=sanitized_payload,
            redaction_summary=redaction_summary,
            approved_by=actor,
            approved_by_membership=approver_membership,
            approved_at=now,
            is_active=True,
        )
        try:
            share.full_clean()
            share.save()
        except DjangoValidationError as exc:
            _raise_drf_validation(exc)

        _record_incident_collaboration_timeline(
            organization=locked_org,
            incident=locked_inc,
            actor=actor,
            actor_membership=approver_membership,
            summary=(
                f"Sanitized evidence snapshot v{share.version} approved for collaboration "
                f"'{locked_collab.title}'."
            ),
            metadata={
                "collaboration_request_id": str(locked_collab.id),
                "evidence_share_id": str(share.id),
                "version": share.version,
                "categories": normalized_scope["categories"],
            },
        )
        record_authorization_audit(
            organization=locked_org,
            actor=actor,
            action="collaboration.evidence_approved",
            target_type="evidence_share",
            target_id=share.id,
            correlation_id=correlation_id,
            metadata={
                "collaboration_request_id": str(locked_collab.id),
                "incident_id": str(locked_inc.id),
                "version": share.version,
                "content_digest": share.content_digest,
                "categories": normalized_scope["categories"],
            },
        )
        return share


def list_evidence_shares_for_org(
    *,
    organization: Organization,
    actor: User,
    collab_id: uuid.UUID,
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> list[EvidenceShare]:
    collab = get_collaboration_request_for_org(
        organization=organization,
        actor=actor,
        collab_id=collab_id,
        resource_access_policy=resource_access_policy,
    )
    _assert_incident_evidence_permission(
        actor=actor,
        organization=organization,
        incident=collab.incident,
        permission_code="evidence.view",
        denied_action="evidence.view_denied",
        resource_access_policy=resource_access_policy,
    )
    return list(
        EvidenceShare.objects.select_related("approved_by")
        .filter(organization=organization, collaboration_request=collab)
        .order_by("-version")
    )


# ---------------------------------------------------------------------------
# Expert Portal Access Control, Invitations & Collaboration Actions
# ---------------------------------------------------------------------------


def _require_eligible_expert_profile(user: User) -> ExpertProfile:
    if not is_account_eligible_for_auth(user) or not user.is_email_verified:
        raise PermissionDenied(
            detail="Active verified account required for expert collaboration.",
            code="expert_account_ineligible",
        )
    profile = (
        ExpertProfile.objects.select_related("user")
        .filter(user=user)
        .first()
    )
    if profile is None or not profile.is_eligible_for_collaboration:
        raise PermissionDenied(
            detail="An active, permitted expert profile is required.",
            code="expert_profile_ineligible",
        )
    return profile


def list_expert_invitations(*, user: User) -> list[CollaborationRequest]:
    expert = _require_eligible_expert_profile(user)
    now = timezone.now()
    return list(
        CollaborationRequest.objects.select_related(
            "organization",
            "incident",
            "incident__service",
            "incident__environment",
            "selected_expert",
        )
        .prefetch_related("required_skills", "evidence_shares", "access_grants")
        .filter(
            selected_expert=expert,
            status=CollaborationRequest.Status.REQUESTED,
            organization__status__in=[
                Organization.Status.ONBOARDING,
                Organization.Status.ACTIVE,
            ],
        )
        .exclude(incident__status=Incident.Status.CLOSED)
        .exclude(incident__service__lifecycle_status=Service.LifecycleStatus.ARCHIVED)
        .filter(Q(invitation_expires_at__isnull=True) | Q(invitation_expires_at__gt=now))
        .order_by("-invited_at", "-created_at")
    )


def list_expert_collaborations(*, user: User) -> list[CollaborationRequest]:
    """List collaborations explicitly granted to caller's ExpertProfile."""
    expert = _require_eligible_expert_profile(user)
    return list(
        CollaborationRequest.objects.select_related(
            "organization",
            "incident",
            "incident__service",
            "incident__environment",
            "selected_expert",
        )
        .prefetch_related("required_skills", "evidence_shares", "access_grants")
        .filter(
            selected_expert=expert,
            access_grants__expert=expert,
        )
        .distinct()
        .order_by("-created_at")
    )


def _require_active_expert_grant(
    *,
    user: User,
    collab_id: uuid.UUID,
    required_action: str = "view_evidence",
    correlation_id: str = "",
) -> tuple[ExpertProfile, CollaborationRequest, CollaborationAccessGrant]:
    """Centralized authorization gate for ALL external expert room/evidence/message actions.

    Fail closed semantics:
    - 404 if collaboration does not exist or belongs to another expert (anti-enumeration).
    - 403 if expert's grant is missing, revoked, expired, collaboration is inactive, or org/incident inactive.
    """
    expert = _require_eligible_expert_profile(user)
    collab = (
        CollaborationRequest.objects.select_related(
            "organization",
            "incident",
            "incident__service",
            "incident__environment",
            "selected_expert",
        )
        .prefetch_related("required_skills", "evidence_shares", "access_grants")
        .filter(pk=collab_id, selected_expert=expert)
        .first()
    )
    if collab is None:
        raise Http404("Collaboration not found.")

    grant = (
        CollaborationAccessGrant.objects.filter(
            collaboration_request=collab,
            expert=expert,
        )
        .order_by("-created_at")
        .first()
    )
    if grant is None:
        record_authorization_audit(
            organization=collab.organization,
            actor=user,
            action="collaboration.access_denied",
            target_type="collaboration_request",
            target_id=collab.id,
            outcome=AuthorizationAuditLog.Outcome.DENIED,
            correlation_id=correlation_id,
            metadata={"reason": "no_grant", "required_action": required_action},
        )
        raise PermissionDenied(
            detail="Active collaboration access grant is required.",
            code="collaboration_grant_missing",
        )

    now = timezone.now()
    if grant.status == CollaborationAccessGrant.Status.REVOKED or grant.revoked_at is not None:
        record_authorization_audit(
            organization=collab.organization,
            actor=user,
            action="collaboration.access_denied",
            target_type="collaboration_access_grant",
            target_id=grant.id,
            outcome=AuthorizationAuditLog.Outcome.DENIED,
            correlation_id=correlation_id,
            metadata={"reason": "revoked", "required_action": required_action},
        )
        raise PermissionDenied(
            detail="Your collaboration access grant has been revoked.",
            code="collaboration_grant_revoked",
        )

    if grant.status == CollaborationAccessGrant.Status.EXPIRED or now >= grant.expires_at:
        if grant.status == CollaborationAccessGrant.Status.ACTIVE:
            CollaborationAccessGrant.objects.filter(
                pk=grant.pk,
                status=CollaborationAccessGrant.Status.ACTIVE,
                revoked_at__isnull=True,
            ).update(status=CollaborationAccessGrant.Status.EXPIRED, updated_at=now)
        record_authorization_audit(
            organization=collab.organization,
            actor=user,
            action="collaboration.access_denied",
            target_type="collaboration_access_grant",
            target_id=grant.id,
            outcome=AuthorizationAuditLog.Outcome.DENIED,
            correlation_id=correlation_id,
            metadata={"reason": "expired", "required_action": required_action},
        )
        raise PermissionDenied(
            detail="Your collaboration access grant has expired.",
            code="collaboration_grant_expired",
        )

    if collab.incident.status == Incident.Status.CLOSED:
        record_authorization_audit(
            organization=collab.organization,
            actor=user,
            action="collaboration.access_denied",
            target_type="collaboration_request",
            target_id=collab.id,
            outcome=AuthorizationAuditLog.Outcome.DENIED,
            correlation_id=correlation_id,
            metadata={"reason": "incident_closed", "required_action": required_action},
        )
        raise PermissionDenied(
            detail="Incident has been closed; external collaboration access is terminated.",
            code="incident_closed",
        )

    if collab.status not in {CollaborationRequest.Status.ACCEPTED, CollaborationRequest.Status.ACTIVE}:
        raise PermissionDenied(
            detail="This collaboration session is no longer active.",
            code="collaboration_not_active",
        )

    if not collab.organization.is_operational or collab.incident.service.is_archived:
        raise PermissionDenied(
            detail="Target organization or service is not operational.",
            code="collaboration_scope_unavailable",
        )

    if not grant.is_currently_valid(at=now):
        raise PermissionDenied(
            detail="Collaboration access grant is not currently valid.",
            code="collaboration_grant_inactive",
        )

    allowed_actions = grant.approved_scope.get("actions", [])
    if required_action not in allowed_actions:
        raise PermissionDenied(
            detail=f"Collaboration grant does not permit '{required_action}'.",
            code="collaboration_scope_action_denied",
        )

    return expert, collab, grant


def accept_collaboration_invitation(
    *,
    user: User,
    collab_id: uuid.UUID,
    correlation_id: str = "",
) -> tuple[CollaborationRequest, CollaborationAccessGrant]:
    """Atomically accept a pending invitation and issue a time-bounded CollaborationAccessGrant."""
    expert = _require_eligible_expert_profile(user)

    meta = (
        CollaborationRequest.objects.filter(pk=collab_id, selected_expert=expert)
        .values("id")
        .first()
    )
    if meta is None:
        raise Http404("Collaboration invitation not found.")

    with transaction.atomic():
        locked_org, locked_inc, locked_collab = _lock_collab_in_canonical_order(collab_id=collab_id)
        if locked_collab.selected_expert_id != expert.id:
            raise Http404("Collaboration invitation not found.")

        if not locked_org.is_operational:
            raise PermissionDenied(
                detail="Organization is not operational.",
                code="organization_not_operational",
            )
        if locked_inc.service.is_archived:
            raise PermissionDenied(
                detail="Target service has been archived.",
                code="service_archived",
            )
        if locked_inc.status == Incident.Status.CLOSED:
            raise ConflictError(
                detail="Incident is already closed.",
                code="incident_closed",
            )

        now = timezone.now()
        if locked_collab.status != CollaborationRequest.Status.REQUESTED:
            raise ConflictError(
                detail=f"Invitation cannot be accepted in status '{locked_collab.status}'.",
                code="invitation_not_acceptable",
            )
        if locked_collab.invitation_expires_at is not None and now >= locked_collab.invitation_expires_at:
            locked_collab.status = CollaborationRequest.Status.EXPIRED
            locked_collab.save()
            raise ConflictError(
                detail="This collaboration invitation has expired.",
                code="invitation_expired",
            )

        if CollaborationRequest.objects.filter(
            incident=locked_inc,
            status__in=[CollaborationRequest.Status.ACCEPTED, CollaborationRequest.Status.ACTIVE],
        ).exclude(pk=locked_collab.pk).exists():
            raise ConflictError(
                detail="Another expert collaboration is already active on this incident.",
                code="active_collaboration_exists",
            )

        locked_collab.status = CollaborationRequest.Status.ACTIVE
        locked_collab.accepted_at = now
        locked_collab.activated_at = now
        try:
            with transaction.atomic():
                locked_collab.full_clean()
                locked_collab.save()
        except IntegrityError as exc:
            raise ConflictError(
                detail="Another active collaboration already exists for this incident.",
                code="active_collaboration_conflict",
            ) from exc
        except DjangoValidationError as exc:
            _raise_drf_validation(exc)

        grant = CollaborationAccessGrant(
            organization=locked_org,
            collaboration_request=locked_collab,
            expert=expert,
            incident=locked_inc,
            approved_scope={
                "incident_id": str(locked_inc.id),
                "service_id": str(locked_inc.service_id),
                "environment_id": str(locked_inc.environment_id) if locked_inc.environment_id else None,
                "actions": ["view_evidence", "send_message", "submit_resolution"],
            },
            approved_by=locked_collab.requested_by,
            approved_by_membership=locked_collab.requested_by_membership,
            starts_at=now,
            expires_at=now + timedelta(hours=DEFAULT_GRANT_DURATION_HOURS),
            status=CollaborationAccessGrant.Status.ACTIVE,
        )
        try:
            grant.full_clean()
            grant.save()
        except IntegrityError as exc:
            raise ConflictError(
                detail="An active grant already exists for this collaboration.",
                code="active_grant_conflict",
            ) from exc

        CollaborationMessage.objects.create(
            organization=locked_org,
            collaboration_request=locked_collab,
            sender=user,
            sender_role=CollaborationMessage.SenderRole.SYSTEM,
            message_type=CollaborationMessage.MessageType.SYSTEM,
            content=(
                f"Expert '{expert.headline}' accepted the collaboration invitation. "
                "Time-bounded incident collaboration grant activated."
            ),
        )
        _record_incident_collaboration_timeline(
            organization=locked_org,
            incident=locked_inc,
            actor=None,
            actor_membership=None,
            summary=f"External expert '{expert.headline}' joined collaboration '{locked_collab.title}'.",
            metadata={
                "collaboration_request_id": str(locked_collab.id),
                "grant_id": str(grant.id),
                "expert_profile_id": str(expert.id),
                "grant_expires_at": grant.expires_at.isoformat(),
            },
        )
        record_authorization_audit(
            organization=locked_org,
            actor=user,
            action="collaboration.accepted",
            target_type="collaboration_access_grant",
            target_id=grant.id,
            correlation_id=correlation_id,
            metadata={
                "collaboration_request_id": str(locked_collab.id),
                "incident_id": str(locked_inc.id),
                "expert_profile_id": str(expert.id),
                "expires_at": grant.expires_at.isoformat(),
            },
        )
        refreshed = (
            CollaborationRequest.objects.select_related(
                "organization",
                "incident",
                "incident__service",
                "incident__environment",
                "selected_expert",
            )
            .prefetch_related("required_skills", "evidence_shares", "access_grants")
            .get(pk=locked_collab.pk)
        )
        return refreshed, grant


def reject_collaboration_invitation(
    *,
    user: User,
    collab_id: uuid.UUID,
    reason: str = "",
    correlation_id: str = "",
) -> CollaborationRequest:
    expert = _require_eligible_expert_profile(user)
    meta = (
        CollaborationRequest.objects.filter(pk=collab_id, selected_expert=expert)
        .values("id")
        .first()
    )
    if meta is None:
        raise Http404("Collaboration invitation not found.")

    with transaction.atomic():
        locked_org, locked_inc, locked_collab = _lock_collab_in_canonical_order(collab_id=collab_id)
        if locked_collab.selected_expert_id != expert.id:
            raise Http404("Collaboration invitation not found.")
        if locked_collab.status != CollaborationRequest.Status.REQUESTED:
            raise ConflictError(
                detail=f"Invitation cannot be rejected in status '{locked_collab.status}'.",
                code="invitation_not_rejectable",
            )

        now = timezone.now()
        locked_collab.status = CollaborationRequest.Status.REJECTED
        locked_collab.rejected_at = now
        locked_collab.rejection_reason = (reason or "").strip()[:500]
        locked_collab.full_clean()
        locked_collab.save()

        _record_incident_collaboration_timeline(
            organization=locked_org,
            incident=locked_inc,
            actor=None,
            actor_membership=None,
            summary=f"External expert declined collaboration invitation '{locked_collab.title}'.",
            metadata={
                "collaboration_request_id": str(locked_collab.id),
                "expert_profile_id": str(expert.id),
            },
        )
        record_authorization_audit(
            organization=locked_org,
            actor=user,
            action="collaboration.rejected",
            target_type="collaboration_request",
            target_id=locked_collab.id,
            correlation_id=correlation_id,
            metadata={
                "incident_id": str(locked_inc.id),
                "expert_profile_id": str(expert.id),
            },
        )
        return (
            CollaborationRequest.objects.select_related(
                "organization",
                "incident",
                "incident__service",
                "incident__environment",
                "selected_expert",
            )
            .prefetch_related("required_skills", "evidence_shares", "access_grants")
            .get(pk=locked_collab.pk)
        )


def get_expert_collaboration_detail(
    *,
    user: User,
    collab_id: uuid.UUID,
    correlation_id: str = "",
) -> tuple[CollaborationRequest, CollaborationAccessGrant | None]:
    """Retrieve collaboration detail for expert: active grant required once grant/room exists."""
    expert = _require_eligible_expert_profile(user)
    collab = (
        CollaborationRequest.objects.select_related(
            "organization",
            "incident",
            "incident__service",
            "incident__environment",
            "selected_expert",
        )
        .prefetch_related("required_skills", "evidence_shares", "access_grants")
        .filter(pk=collab_id, selected_expert=expert)
        .first()
    )
    if collab is None:
        raise Http404("Collaboration not found.")

    if collab.status == CollaborationRequest.Status.REQUESTED:
        if collab.incident.status == Incident.Status.CLOSED:
            raise PermissionDenied(
                detail="Incident has been closed.",
                code="incident_closed",
            )
        if not collab.organization.is_operational or collab.incident.service.is_archived:
            raise PermissionDenied(
                detail="Target organization or service is not operational.",
                code="collaboration_scope_unavailable",
            )
        if (
            collab.invitation_expires_at is not None
            and timezone.now() >= collab.invitation_expires_at
        ):
            raise PermissionDenied(
                detail="This collaboration invitation has expired.",
                code="invitation_expired",
            )
        return collab, None

    _, verified_collab, grant = _require_active_expert_grant(
        user=user,
        collab_id=collab_id,
        required_action="view_evidence",
        correlation_id=correlation_id,
    )
    return verified_collab, grant


def get_expert_approved_evidence_share(
    *,
    user: User,
    collab_id: uuid.UUID,
    correlation_id: str = "",
) -> EvidenceShare | None:
    """Return ONLY the currently active explicitly approved EvidenceShare snapshot for the expert."""
    _, collab, grant = _require_active_expert_grant(
        user=user,
        collab_id=collab_id,
        required_action="view_evidence",
        correlation_id=correlation_id,
    )
    share = (
        EvidenceShare.objects.filter(
            collaboration_request=collab,
            is_active=True,
        )
        .order_by("-version")
        .first()
    )
    if share is not None:
        record_authorization_audit(
            organization=collab.organization,
            actor=user,
            action="collaboration.evidence_share_read",
            target_type="evidence_share",
            target_id=share.id,
            outcome=AuthorizationAuditLog.Outcome.SUCCESS,
            correlation_id=correlation_id,
            metadata={
                "collaboration_request_id": str(collab.id),
                "incident_id": str(collab.incident_id),
                "technical_case_id": str(collab.technical_case_id) if getattr(collab, "technical_case_id", None) else None,
                "access_grant_id": str(grant.id),
                "share_version": share.version,
                "access_scope": "approved_sanitized_evidence",
            },
        )
    return share


# ---------------------------------------------------------------------------
# Sanitized Collaboration Room Messages & Resolution Proposal Lifecycle
# ---------------------------------------------------------------------------


def list_collaboration_messages_for_org(
    *,
    organization: Organization,
    actor: User,
    collab_id: uuid.UUID,
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> list[CollaborationMessage]:
    collab = get_collaboration_request_for_org(
        organization=organization,
        actor=actor,
        collab_id=collab_id,
        resource_access_policy=resource_access_policy,
    )
    return list(
        CollaborationMessage.objects.select_related("sender")
        .filter(organization=organization, collaboration_request=collab)
        .order_by("created_at")
    )


def post_collaboration_message_for_org(
    *,
    organization: Organization,
    actor: User,
    collab_id: uuid.UUID,
    content: str,
    message_type: str = CollaborationMessage.MessageType.NOTE,
    correlation_id: str = "",
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> CollaborationMessage:
    if message_type not in {
        CollaborationMessage.MessageType.NOTE,
        CollaborationMessage.MessageType.QUESTION,
        CollaborationMessage.MessageType.FINDING,
    }:
        raise ValidationError({"message_type": ["Invalid message type for organization participant."]})

    with transaction.atomic():
        locked_org, locked_inc, locked_collab = _lock_collab_in_canonical_order(
            collab_id=collab_id,
            expected_organization=organization,
        )
        _assert_incident_collaboration_permission(
            actor=actor,
            organization=locked_org,
            incident=locked_inc,
            permission_code="collaboration.manage",
            denied_action="collaboration.message_denied",
            require_operational=True,
            correlation_id=correlation_id,
            resource_access_policy=resource_access_policy,
        )
        if locked_collab.status not in {
            CollaborationRequest.Status.REQUESTED,
            CollaborationRequest.Status.ACCEPTED,
            CollaborationRequest.Status.ACTIVE,
        }:
            raise ConflictError(
                detail=f"Cannot post messages when collaboration status is '{locked_collab.status}'.",
                code="collaboration_closed",
            )
        msg = CollaborationMessage(
            organization=locked_org,
            collaboration_request=locked_collab,
            sender=actor,
            sender_role=CollaborationMessage.SenderRole.ORGANIZATION_MEMBER,
            message_type=message_type,
            content=content,
        )
        try:
            msg.full_clean()
            msg.save()
        except DjangoValidationError as exc:
            _raise_drf_validation(exc)
        return msg


def list_collaboration_messages_for_expert(
    *,
    user: User,
    collab_id: uuid.UUID,
    correlation_id: str = "",
) -> list[CollaborationMessage]:
    _, collab, _ = _require_active_expert_grant(
        user=user,
        collab_id=collab_id,
        required_action="view_evidence",
        correlation_id=correlation_id,
    )
    return list(
        CollaborationMessage.objects.select_related("sender")
        .filter(collaboration_request=collab)
        .order_by("created_at")
    )


def post_collaboration_message_for_expert(
    *,
    user: User,
    collab_id: uuid.UUID,
    content: str,
    message_type: str = CollaborationMessage.MessageType.NOTE,
    correlation_id: str = "",
) -> CollaborationMessage:
    if message_type not in {
        CollaborationMessage.MessageType.NOTE,
        CollaborationMessage.MessageType.QUESTION,
        CollaborationMessage.MessageType.FINDING,
    }:
        raise ValidationError({"message_type": ["Invalid message type for expert participant."]})

    with transaction.atomic():
        expert, collab, grant = _require_active_expert_grant(
            user=user,
            collab_id=collab_id,
            required_action="send_message",
            correlation_id=correlation_id,
        )
        _lock_collab_in_canonical_order(collab_id=collab.id)
        grant.refresh_from_db()
        if not grant.is_currently_valid():
            raise PermissionDenied(
                detail="Your collaboration access grant is no longer active.",
                code="collaboration_grant_revoked",
            )
        msg = CollaborationMessage(
            organization=collab.organization,
            collaboration_request=collab,
            sender=user,
            sender_role=CollaborationMessage.SenderRole.EXPERT,
            message_type=message_type,
            content=content,
        )
        try:
            msg.full_clean()
            msg.save()
        except DjangoValidationError as exc:
            _raise_drf_validation(exc)
        record_authorization_audit(
            organization=collab.organization,
            actor=user,
            action="collaboration.expert_message_posted",
            target_type="collaboration_message",
            target_id=msg.id,
            correlation_id=correlation_id,
            metadata={
                "collaboration_request_id": str(collab.id),
                "expert_profile_id": str(expert.id),
                "message_type": message_type,
            },
        )
        return msg


def submit_expert_resolution(
    *,
    user: User,
    collab_id: uuid.UUID,
    proposed_resolution_summary: str,
    proposed_root_cause: str,
    proposed_remediation_steps: str,
    correlation_id: str = "",
) -> CollaborationRequest:
    if not (proposed_resolution_summary or "").strip():
        raise ValidationError({"proposed_resolution_summary": ["Resolution summary is required."]})
    if not (proposed_root_cause or "").strip():
        raise ValidationError({"proposed_root_cause": ["Root cause is required."]})
    if not (proposed_remediation_steps or "").strip():
        raise ValidationError({"proposed_remediation_steps": ["Remediation steps are required."]})

    with transaction.atomic():
        expert, collab, grant = _require_active_expert_grant(
            user=user,
            collab_id=collab_id,
            required_action="submit_resolution",
            correlation_id=correlation_id,
        )
        locked_org, locked_inc, locked_collab = _lock_collab_in_canonical_order(collab_id=collab.id)
        grant.refresh_from_db()
        if not grant.is_currently_valid():
            raise PermissionDenied(
                detail="Your collaboration access grant is no longer active.",
                code="collaboration_grant_revoked",
            )

        now = timezone.now()
        locked_collab.resolution_status = CollaborationRequest.ResolutionStatus.SUBMITTED
        locked_collab.proposed_resolution_summary = proposed_resolution_summary
        locked_collab.proposed_root_cause = proposed_root_cause
        locked_collab.proposed_remediation_steps = proposed_remediation_steps
        locked_collab.resolution_submitted_at = now
        try:
            locked_collab.full_clean()
            locked_collab.save()
        except DjangoValidationError as exc:
            _raise_drf_validation(exc)

        CollaborationMessage.objects.create(
            organization=locked_org,
            collaboration_request=locked_collab,
            sender=user,
            sender_role=CollaborationMessage.SenderRole.EXPERT,
            message_type=CollaborationMessage.MessageType.RESOLUTION_PROPOSAL,
            content=(
                f"Resolution Proposal:\nSummary: {locked_collab.proposed_resolution_summary}\n"
                f"Root Cause: {locked_collab.proposed_root_cause}\n"
                f"Remediation: {locked_collab.proposed_remediation_steps}"
            )[:4000],
        )
        _record_incident_collaboration_timeline(
            organization=locked_org,
            incident=locked_inc,
            actor=None,
            actor_membership=None,
            summary=f"External expert submitted resolution proposal for '{locked_collab.title}'.",
            metadata={
                "collaboration_request_id": str(locked_collab.id),
                "expert_profile_id": str(expert.id),
            },
        )
        record_authorization_audit(
            organization=locked_org,
            actor=user,
            action="collaboration.resolution_submitted",
            target_type="collaboration_request",
            target_id=locked_collab.id,
            correlation_id=correlation_id,
            metadata={"incident_id": str(locked_inc.id), "expert_profile_id": str(expert.id)},
        )
        return (
            CollaborationRequest.objects.select_related(
                "organization",
                "incident",
                "incident__service",
                "incident__environment",
                "selected_expert",
            )
            .prefetch_related("required_skills", "evidence_shares", "access_grants")
            .get(pk=locked_collab.pk)
        )


def review_expert_resolution(
    *,
    organization: Organization,
    actor: User,
    collab_id: uuid.UUID,
    decision: str,
    comment: str = "",
    complete_collaboration: bool = False,
    correlation_id: str = "",
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> CollaborationRequest:
    normalized_decision = (decision or "").strip().lower()
    if normalized_decision not in {"approve", "request_changes"}:
        raise ValidationError({"decision": ["Decision must be 'approve' or 'request_changes'."]})

    with transaction.atomic():
        locked_org, locked_inc, locked_collab = _lock_collab_in_canonical_order(
            collab_id=collab_id,
            expected_organization=organization,
        )
        reviewer_membership = _assert_incident_collaboration_permission(
            actor=actor,
            organization=locked_org,
            incident=locked_inc,
            permission_code="resolution_report.review",
            denied_action="collaboration.resolution_review_denied",
            require_operational=True,
            correlation_id=correlation_id,
            resource_access_policy=resource_access_policy,
        )

        if locked_collab.resolution_status not in {
            CollaborationRequest.ResolutionStatus.SUBMITTED,
            CollaborationRequest.ResolutionStatus.CHANGES_REQUESTED,
        }:
            raise ConflictError(
                detail="No submitted expert resolution is pending review.",
                code="no_resolution_to_review",
            )

        now = timezone.now()
        locked_collab.resolution_status = (
            CollaborationRequest.ResolutionStatus.APPROVED
            if normalized_decision == "approve"
            else CollaborationRequest.ResolutionStatus.CHANGES_REQUESTED
        )
        locked_collab.resolution_reviewed_at = now
        locked_collab.resolution_reviewed_by = actor
        locked_collab.resolution_reviewed_by_membership = reviewer_membership
        locked_collab.resolution_review_comment = (comment or "").strip()[:500]

        if normalized_decision == "approve" and complete_collaboration:
            if locked_collab.status in {
                CollaborationRequest.Status.ACCEPTED,
                CollaborationRequest.Status.ACTIVE,
            }:
                locked_collab.status = CollaborationRequest.Status.COMPLETED
                locked_collab.completed_at = now
                locked_collab.completed_by = actor
                locked_collab.completed_by_membership = reviewer_membership
                CollaborationAccessGrant.objects.filter(
                    collaboration_request=locked_collab,
                    status=CollaborationAccessGrant.Status.ACTIVE,
                ).update(
                    status=CollaborationAccessGrant.Status.REVOKED,
                    revoked_at=now,
                    revoked_by=actor,
                    revoked_by_membership=reviewer_membership,
                    revocation_reason="Collaboration completed after resolution approval.",
                    updated_at=now,
                )

        locked_collab.full_clean()
        locked_collab.save()

        CollaborationMessage.objects.create(
            organization=locked_org,
            collaboration_request=locked_collab,
            sender=actor,
            sender_role=CollaborationMessage.SenderRole.SYSTEM,
            message_type=CollaborationMessage.MessageType.SYSTEM,
            content=(
                f"Resolution {locked_collab.resolution_status.replace('_', ' ')} by {actor.email}."
                + (f" Note: {locked_collab.resolution_review_comment}" if locked_collab.resolution_review_comment else "")
            )[:4000],
        )
        _record_incident_collaboration_timeline(
            organization=locked_org,
            incident=locked_inc,
            actor=actor,
            actor_membership=reviewer_membership,
            summary=(
                f"Expert resolution proposal {locked_collab.resolution_status} by {actor.email}."
            ),
            metadata={
                "collaboration_request_id": str(locked_collab.id),
                "resolution_status": locked_collab.resolution_status,
                "completed": locked_collab.status == CollaborationRequest.Status.COMPLETED,
            },
        )
        record_authorization_audit(
            organization=locked_org,
            actor=actor,
            action="collaboration.resolution_reviewed",
            target_type="collaboration_request",
            target_id=locked_collab.id,
            correlation_id=correlation_id,
            metadata={
                "incident_id": str(locked_inc.id),
                "decision": normalized_decision,
                "completed": locked_collab.status == CollaborationRequest.Status.COMPLETED,
            },
        )
        return get_collaboration_request_for_org(
            organization=locked_org,
            actor=actor,
            collab_id=locked_collab.id,
            resource_access_policy=resource_access_policy,
        )


def revoke_collaboration_access(
    *,
    organization: Organization,
    actor: User,
    collab_id: uuid.UUID,
    reason: str = "",
    correlation_id: str = "",
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> CollaborationRequest:
    """Immediately revoke active CollaborationAccessGrant(s) for a CollaborationRequest."""
    with transaction.atomic():
        locked_org, locked_inc, locked_collab = _lock_collab_in_canonical_order(
            collab_id=collab_id,
            expected_organization=organization,
        )
        actor_membership = _assert_incident_collaboration_permission(
            actor=actor,
            organization=locked_org,
            incident=locked_inc,
            permission_code="collaboration.manage",
            denied_action="collaboration.revoke_denied",
            require_operational=True,
            correlation_id=correlation_id,
            resource_access_policy=resource_access_policy,
        )

        now = timezone.now()
        active_grants = list(
            CollaborationAccessGrant.objects.select_for_update(of=("self",), no_key=True).filter(
                collaboration_request=locked_collab,
                status=CollaborationAccessGrant.Status.ACTIVE,
            )
        )
        still_active_grants: list[CollaborationAccessGrant] = []
        expired_active_grants: list[CollaborationAccessGrant] = []
        for grant in active_grants:
            if now >= grant.expires_at:
                grant.status = CollaborationAccessGrant.Status.EXPIRED
                grant.updated_at = now
                grant.save(update_fields=["status", "updated_at"])
                expired_active_grants.append(grant)
            else:
                still_active_grants.append(grant)

        if not still_active_grants:
            latest_grant = (
                CollaborationAccessGrant.objects.filter(collaboration_request=locked_collab)
                .order_by("-created_at")
                .first()
            )
            if latest_grant and latest_grant.status == CollaborationAccessGrant.Status.REVOKED:
                raise ConflictError(
                    detail="Collaboration access grant has already been revoked.",
                    code="grant_already_revoked",
                )
            if expired_active_grants or (
                latest_grant and latest_grant.status == CollaborationAccessGrant.Status.EXPIRED
            ):
                raise ConflictError(
                    detail="Collaboration access grant has already expired.",
                    code="grant_already_expired",
                )
            raise ConflictError(
                detail="No active collaboration access grant exists to revoke.",
                code="no_active_grant",
            )

        clean_reason = (reason or "Access revoked by organization administrator.").strip()[:300]
        for grant in still_active_grants:
            grant.status = CollaborationAccessGrant.Status.REVOKED
            grant.revoked_at = now
            grant.revoked_by = actor
            grant.revoked_by_membership = actor_membership
            grant.revocation_reason = clean_reason
            grant.full_clean()
            grant.save()

        CollaborationMessage.objects.create(
            organization=locked_org,
            collaboration_request=locked_collab,
            sender=actor,
            sender_role=CollaborationMessage.SenderRole.SYSTEM,
            message_type=CollaborationMessage.MessageType.SYSTEM,
            content=f"External expert access revoked by {actor.email}. Reason: {clean_reason}",
        )
        _record_incident_collaboration_timeline(
            organization=locked_org,
            incident=locked_inc,
            actor=actor,
            actor_membership=actor_membership,
            summary=f"External expert access revoked for '{locked_collab.title}'.",
            metadata={"collaboration_request_id": str(locked_collab.id), "reason": clean_reason},
        )
        record_authorization_audit(
            organization=locked_org,
            actor=actor,
            action="collaboration.access_revoked",
            target_type="collaboration_request",
            target_id=locked_collab.id,
            correlation_id=correlation_id,
            metadata={"incident_id": str(locked_inc.id), "reason": clean_reason},
        )
        return get_collaboration_request_for_org(
            organization=locked_org,
            actor=actor,
            collab_id=locked_collab.id,
            resource_access_policy=resource_access_policy,
        )


def cancel_collaboration_request(
    *,
    organization: Organization,
    actor: User,
    collab_id: uuid.UUID,
    reason: str = "",
    correlation_id: str = "",
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> CollaborationRequest:
    """Cancel a non-terminal CollaborationRequest atomically and revoke any active grant."""
    with transaction.atomic():
        locked_org, locked_inc, locked_collab = _lock_collab_in_canonical_order(
            collab_id=collab_id,
            expected_organization=organization,
        )
        actor_membership = _assert_incident_collaboration_permission(
            actor=actor,
            organization=locked_org,
            incident=locked_inc,
            permission_code="expert_request.manage",
            denied_action="collaboration.cancel_denied",
            require_operational=True,
            correlation_id=correlation_id,
            resource_access_policy=resource_access_policy,
        )

        if locked_collab.status in CollaborationRequest.TERMINAL_STATUSES:
            raise ConflictError(
                detail=f"Collaboration request is already in terminal state '{locked_collab.status}'.",
                code="collaboration_already_terminal",
            )

        now = timezone.now()
        clean_reason = (reason or "Collaboration request cancelled by organization.").strip()[:300]
        locked_collab.status = CollaborationRequest.Status.CANCELLED
        locked_collab.cancelled_at = now
        locked_collab.cancelled_by = actor
        locked_collab.cancelled_by_membership = actor_membership
        locked_collab.full_clean()
        locked_collab.save()

        CollaborationAccessGrant.objects.filter(
            collaboration_request=locked_collab,
            status=CollaborationAccessGrant.Status.ACTIVE,
        ).update(
            status=CollaborationAccessGrant.Status.REVOKED,
            revoked_at=now,
            revoked_by=actor,
            revoked_by_membership=actor_membership,
            revocation_reason=clean_reason,
            updated_at=now,
        )

        _record_incident_collaboration_timeline(
            organization=locked_org,
            incident=locked_inc,
            actor=actor,
            actor_membership=actor_membership,
            summary=f"Expert collaboration '{locked_collab.title}' cancelled by {actor.email}.",
            metadata={"collaboration_request_id": str(locked_collab.id), "reason": clean_reason},
        )
        record_authorization_audit(
            organization=locked_org,
            actor=actor,
            action="collaboration.cancelled",
            target_type="collaboration_request",
            target_id=locked_collab.id,
            correlation_id=correlation_id,
            metadata={"incident_id": str(locked_inc.id), "reason": clean_reason},
        )
        return get_collaboration_request_for_org(
            organization=locked_org,
            actor=actor,
            collab_id=locked_collab.id,
            resource_access_policy=resource_access_policy,
        )


def complete_collaboration_request(
    *,
    organization: Organization,
    actor: User,
    collab_id: uuid.UUID,
    note: str = "",
    correlation_id: str = "",
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> CollaborationRequest:
    """Complete an accepted/active CollaborationRequest and terminate active external grants."""
    with transaction.atomic():
        locked_org, locked_inc, locked_collab = _lock_collab_in_canonical_order(
            collab_id=collab_id,
            expected_organization=organization,
        )
        actor_membership = _assert_incident_collaboration_permission(
            actor=actor,
            organization=locked_org,
            incident=locked_inc,
            permission_code="collaboration.manage",
            denied_action="collaboration.complete_denied",
            require_operational=True,
            correlation_id=correlation_id,
            resource_access_policy=resource_access_policy,
        )

        if locked_collab.status not in {
            CollaborationRequest.Status.ACCEPTED,
            CollaborationRequest.Status.ACTIVE,
        }:
            raise ConflictError(
                detail=f"Cannot complete collaboration when status is '{locked_collab.status}'.",
                code="collaboration_not_completable",
            )

        now = timezone.now()
        locked_collab.status = CollaborationRequest.Status.COMPLETED
        locked_collab.completed_at = now
        locked_collab.completed_by = actor
        locked_collab.completed_by_membership = actor_membership
        locked_collab.full_clean()
        locked_collab.save()

        CollaborationAccessGrant.objects.filter(
            collaboration_request=locked_collab,
            status=CollaborationAccessGrant.Status.ACTIVE,
        ).update(
            status=CollaborationAccessGrant.Status.REVOKED,
            revoked_at=now,
            revoked_by=actor,
            revoked_by_membership=actor_membership,
            revocation_reason=(note or "Collaboration completed.").strip()[:300],
            updated_at=now,
        )

        CollaborationMessage.objects.create(
            organization=locked_org,
            collaboration_request=locked_collab,
            sender=actor,
            sender_role=CollaborationMessage.SenderRole.SYSTEM,
            message_type=CollaborationMessage.MessageType.SYSTEM,
            content=f"Collaboration completed by {actor.email}. External access grant terminated.",
        )
        _record_incident_collaboration_timeline(
            organization=locked_org,
            incident=locked_inc,
            actor=actor,
            actor_membership=actor_membership,
            summary=f"Expert collaboration '{locked_collab.title}' completed by {actor.email}.",
            metadata={"collaboration_request_id": str(locked_collab.id)},
        )
        record_authorization_audit(
            organization=locked_org,
            actor=actor,
            action="collaboration.completed",
            target_type="collaboration_request",
            target_id=locked_collab.id,
            correlation_id=correlation_id,
            metadata={"incident_id": str(locked_inc.id)},
        )
        return get_collaboration_request_for_org(
            organization=locked_org,
            actor=actor,
            collab_id=locked_collab.id,
            resource_access_policy=resource_access_policy,
        )


# ---------------------------------------------------------------------------
# Controlled Knowledge Base Services (Organization + Public Read-Only)
# ---------------------------------------------------------------------------


def list_org_knowledge_articles(
    *,
    organization: Organization,
    actor: User,
    status_filter: str | None = None,
    visibility_filter: str | None = None,
    source_incident_id: uuid.UUID | None = None,
    search: str | None = None,
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> list[KnowledgeArticle]:
    require_permission(
        actor,
        "knowledge.view",
        organization,
        resource_access_policy=resource_access_policy,
    )
    qs = (
        KnowledgeArticle.objects.select_related(
            "organization",
            "source_incident",
            "source_incident__service",
            "source_incident__environment",
            "created_by",
            "approved_by",
            "published_by",
        )
        .filter(organization=organization)
        .order_by("-created_at")
    )
    if status_filter:
        norm = status_filter.strip().lower()
        if norm not in KnowledgeArticle.Status.values:
            raise ValidationError({"status": [f"Unsupported status '{status_filter}'."]})
        qs = qs.filter(status=norm)
    if visibility_filter:
        norm_v = visibility_filter.strip().lower()
        if norm_v not in KnowledgeArticle.Visibility.values:
            raise ValidationError({"visibility": [f"Unsupported visibility '{visibility_filter}'."]})
        qs = qs.filter(visibility=norm_v)
    if source_incident_id is not None:
        qs = qs.filter(source_incident_id=source_incident_id)
    if search and search.strip():
        q = search.strip()
        qs = qs.filter(
            Q(title__icontains=q)
            | Q(problem_summary__icontains=q)
            | Q(root_cause__icontains=q)
        )

    articles: list[KnowledgeArticle] = []
    perm_cache: dict[tuple[uuid.UUID | None, uuid.UUID | None], bool] = {}
    for article in qs:
        if article.source_incident_id is not None:
            key = (
                article.source_incident.service_id,
                article.source_incident.environment_id,
            )
            allowed = perm_cache.get(key)
            if allowed is None:
                allowed = has_permission(
                    actor,
                    "incident.view",
                    organization,
                    resource=article.source_incident.service,
                    environment=article.source_incident.environment,
                    resource_access_policy=resource_access_policy,
                )
                perm_cache[key] = allowed
            if not allowed:
                continue
        articles.append(article)
    return articles


def create_knowledge_article(
    *,
    organization: Organization,
    actor: User,
    title: str,
    problem_summary: str,
    symptoms: str = "",
    root_cause: str = "",
    resolution_steps: str = "",
    applicable_modules: list[str] | None = None,
    source_incident_id: uuid.UUID | None = None,
    source_collaboration_id: uuid.UUID | None = None,
    correlation_id: str = "",
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> KnowledgeArticle:
    with transaction.atomic():
        locked_org = Organization.objects.select_for_update(no_key=True).get(pk=organization.pk)
        actor_membership = require_permission(
            actor,
            "knowledge.manage",
            locked_org,
            require_operational=True,
            resource_access_policy=resource_access_policy,
        )

        source_incident: Incident | None = None
        if source_incident_id is not None:
            source_incident = (
                Incident.objects.select_related("service", "environment")
                .filter(organization=locked_org, pk=source_incident_id)
                .first()
            )
            if source_incident is None:
                raise Http404("Source incident not found.")
            require_permission(
                actor,
                "incident.view",
                locked_org,
                resource=source_incident.service,
                environment=source_incident.environment,
                resource_access_policy=resource_access_policy,
            )

        source_collab: CollaborationRequest | None = None
        if source_collaboration_id is not None:
            source_collab = (
                CollaborationRequest.objects.select_related(
                    "incident",
                    "incident__service",
                    "incident__environment",
                )
                .filter(organization=locked_org, pk=source_collaboration_id)
                .first()
            )
            if source_collab is None:
                raise Http404("Source collaboration not found.")
            require_permission(
                actor,
                "incident.view",
                locked_org,
                resource=source_collab.incident.service,
                environment=source_collab.incident.environment,
                resource_access_policy=resource_access_policy,
            )
            if source_incident is None:
                source_incident = source_collab.incident

        if applicable_modules is None and source_incident is not None:
            applicable_modules = [source_incident.monitoring_module]

        article = KnowledgeArticle(
            organization=locked_org,
            title=title,
            problem_summary=problem_summary,
            symptoms=symptoms,
            root_cause=root_cause,
            resolution_steps=resolution_steps,
            applicable_modules=applicable_modules or [],
            source_incident=source_incident,
            source_collaboration=source_collab,
            visibility=KnowledgeArticle.Visibility.PRIVATE_ORGANIZATION,
            status=KnowledgeArticle.Status.DRAFT,
            created_by=actor,
            created_by_membership=actor_membership,
        )
        try:
            article.full_clean()
            article.save()
        except DjangoValidationError as exc:
            _raise_drf_validation(exc)

        if source_incident is not None:
            _record_incident_collaboration_timeline(
                organization=locked_org,
                incident=source_incident,
                actor=actor,
                actor_membership=actor_membership,
                summary=f"Captured knowledge draft '{article.title}' from incident"
                + (f" and collaboration '{source_collab.title}'." if source_collab else "."),
                metadata={
                    "knowledge_article_id": str(article.id),
                    "source_collaboration_id": str(source_collab.id) if source_collab else None,
                },
            )

        record_authorization_audit(
            organization=locked_org,
            actor=actor,
            action="knowledge.article_created",
            target_type="knowledge_article",
            target_id=article.id,
            correlation_id=correlation_id,
            metadata={
                "source_incident_id": str(source_incident.id) if source_incident else None,
                "source_collaboration_id": str(source_collab.id) if source_collab else None,
            },
        )
        return article


def get_org_knowledge_article(
    *,
    organization: Organization,
    actor: User,
    article_id: uuid.UUID,
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> KnowledgeArticle:
    require_permission(
        actor,
        "knowledge.view",
        organization,
        resource_access_policy=resource_access_policy,
    )
    article = (
        KnowledgeArticle.objects.select_related(
            "organization",
            "source_incident",
            "source_incident__service",
            "source_incident__environment",
            "created_by",
            "approved_by",
            "published_by",
        )
        .filter(organization=organization, pk=article_id)
        .first()
    )
    if article is None:
        raise Http404("Knowledge article not found.")
    if article.source_incident_id is not None:
        require_permission(
            actor,
            "incident.view",
            organization,
            resource=article.source_incident.service,
            environment=article.source_incident.environment,
            resource_access_policy=resource_access_policy,
        )
    return article


def approve_knowledge_article(
    *,
    organization: Organization,
    actor: User,
    article_id: uuid.UUID,
    correlation_id: str = "",
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> KnowledgeArticle:
    with transaction.atomic():
        locked_org = Organization.objects.select_for_update(no_key=True).get(pk=organization.pk)
        actor_membership = require_permission(
            actor,
            "knowledge.manage",
            locked_org,
            require_operational=True,
            resource_access_policy=resource_access_policy,
        )
        article = (
            KnowledgeArticle.objects.select_for_update(of=("self",), no_key=True)
            .select_related("source_incident", "source_incident__service", "source_incident__environment")
            .filter(organization=locked_org, pk=article_id)
            .first()
        )
        if article is None:
            raise Http404("Knowledge article not found.")
        if article.source_incident_id is not None:
            require_permission(
                actor,
                "incident.view",
                locked_org,
                resource=article.source_incident.service,
                environment=article.source_incident.environment,
                resource_access_policy=resource_access_policy,
            )
        if article.status not in {KnowledgeArticle.Status.DRAFT, KnowledgeArticle.Status.APPROVED}:
            raise ConflictError(
                detail=f"Cannot approve knowledge article in status '{article.status}'.",
                code="invalid_knowledge_state",
            )
        article.status = KnowledgeArticle.Status.APPROVED
        article.approved_by = actor
        article.approved_by_membership = actor_membership
        article.approved_at = timezone.now()
        try:
            article.full_clean()
            article.save()
        except DjangoValidationError as exc:
            _raise_drf_validation(exc)

        record_authorization_audit(
            organization=locked_org,
            actor=actor,
            action="knowledge.article_approved",
            target_type="knowledge_article",
            target_id=article.id,
            correlation_id=correlation_id,
            metadata={"status": article.status},
        )
        return article


def publish_knowledge_article(
    *,
    organization: Organization,
    actor: User,
    article_id: uuid.UUID,
    visibility: str = KnowledgeArticle.Visibility.PRIVATE_ORGANIZATION,
    correlation_id: str = "",
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> KnowledgeArticle:
    """Publish an approved KnowledgeArticle; PUBLIC visibility requires knowledge.publish + strict sanitization."""
    normalized_vis = (visibility or "").strip().lower()
    if normalized_vis not in KnowledgeArticle.Visibility.values:
        raise ValidationError({"visibility": [f"Unsupported visibility '{visibility}'."]})

    with transaction.atomic():
        locked_org = Organization.objects.select_for_update(no_key=True).get(pk=organization.pk)
        required_perm = (
            "knowledge.publish"
            if normalized_vis == KnowledgeArticle.Visibility.PUBLIC
            else "knowledge.manage"
        )
        try:
            actor_membership = require_permission(
                actor,
                required_perm,
                locked_org,
                require_operational=True,
                resource_access_policy=resource_access_policy,
            )
        except PermissionDenied as exc:
            _record_denied_if_active_member(
                organization=locked_org,
                actor=actor,
                action="knowledge.publish_denied",
                target_type="knowledge_article",
                target_id=article_id,
                correlation_id=correlation_id,
                exc=exc,
                extra_metadata={"requested_visibility": normalized_vis},
            )
            raise

        article = (
            KnowledgeArticle.objects.select_for_update(of=("self",), no_key=True)
            .select_related(
                "organization",
                "source_incident",
                "source_incident__service",
                "source_incident__environment",
            )
            .filter(organization=locked_org, pk=article_id)
            .first()
        )
        if article is None:
            raise Http404("Knowledge article not found.")
        if article.source_incident_id is not None:
            require_permission(
                actor,
                "incident.view",
                locked_org,
                resource=article.source_incident.service,
                environment=article.source_incident.environment,
                resource_access_policy=resource_access_policy,
            )
        if article.status not in {
            KnowledgeArticle.Status.APPROVED,
            KnowledgeArticle.Status.PUBLISHED,
        }:
            raise ConflictError(
                detail="Knowledge article must be approved before publishing.",
                code="knowledge_requires_approval",
            )

        now = timezone.now()
        article.visibility = normalized_vis
        article.status = KnowledgeArticle.Status.PUBLISHED
        article.published_by = actor
        article.published_by_membership = actor_membership
        article.published_at = now
        try:
            article.full_clean()
            article.save()
        except DjangoValidationError as exc:
            _raise_drf_validation(exc)

        record_authorization_audit(
            organization=locked_org,
            actor=actor,
            action="knowledge.article_published",
            target_type="knowledge_article",
            target_id=article.id,
            correlation_id=correlation_id,
            metadata={"visibility": article.visibility},
        )
        return article


def list_public_knowledge_articles(*, search: str | None = None, module: str | None = None) -> list[KnowledgeArticle]:
    """Return ONLY published PUBLIC KnowledgeArticles (never private org articles or tenant data)."""
    qs = KnowledgeArticle.objects.filter(
        visibility=KnowledgeArticle.Visibility.PUBLIC,
        status=KnowledgeArticle.Status.PUBLISHED,
    ).order_by("-published_at", "-created_at")
    if module and module.strip():
        qs = qs.filter(applicable_modules__contains=[module.strip().lower()])
    if search and search.strip():
        q = search.strip()
        qs = qs.filter(
            Q(title__icontains=q)
            | Q(problem_summary__icontains=q)
            | Q(root_cause__icontains=q)
        )
    return list(qs[:50])


def get_public_knowledge_article(*, article_id: uuid.UUID) -> KnowledgeArticle:
    article = KnowledgeArticle.objects.filter(
        pk=article_id,
        visibility=KnowledgeArticle.Visibility.PUBLIC,
        status=KnowledgeArticle.Status.PUBLISHED,
    ).first()
    if article is None:
        raise Http404("Public knowledge article not found.")
    return article


# ---------------------------------------------------------------------------
# Phase 3.1 — Open Expert Marketplace, Proposals & Winner Selection Services
# ---------------------------------------------------------------------------


def publish_collaboration_to_marketplace(
    *,
    organization: Organization,
    actor: User,
    collab_id: uuid.UUID,
    budget_summary: str = "",
    invitation_expires_hours: int = DEFAULT_INVITATION_EXPIRES_HOURS,
    correlation_id: str = "",
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> CollaborationRequest:
    """Publish a sanitized collaboration request to verified marketplace experts."""
    if invitation_expires_hours < 1 or invitation_expires_hours > MAX_INVITATION_EXPIRES_HOURS:
        raise ValidationError(
            {
                "invitation_expires_hours": [
                    f"Marketplace listing TTL must be between 1 and {MAX_INVITATION_EXPIRES_HOURS} hours."
                ]
            }
        )

    with transaction.atomic():
        locked_org, locked_inc, locked_collab = _lock_collab_in_canonical_order(
            collab_id=collab_id,
            expected_organization=organization,
        )
        actor_membership = _assert_incident_collaboration_permission(
            actor=actor,
            organization=locked_org,
            incident=locked_inc,
            permission_code="expert_request.manage",
            denied_action="collaboration.marketplace_publish_denied",
            require_operational=True,
            correlation_id=correlation_id,
            resource_access_policy=resource_access_policy,
        )

        if locked_inc.status == Incident.Status.CLOSED:
            raise ConflictError(
                detail="Cannot publish marketplace request for a closed incident.",
                code="incident_closed",
            )
        if locked_collab.status not in {
            CollaborationRequest.Status.DRAFT,
            CollaborationRequest.Status.REQUESTED,
        } or locked_collab.selected_expert_id is not None:
            raise ConflictError(
                detail="Only unassigned draft or open requests can be published to the marketplace.",
                code="invalid_marketplace_publish_state",
            )
        if CollaborationRequest.objects.filter(
            incident=locked_inc,
            status__in=[CollaborationRequest.Status.ACCEPTED, CollaborationRequest.Status.ACTIVE],
        ).exists():
            raise ConflictError(
                detail="This incident already has an active collaboration session.",
                code="active_collaboration_exists",
            )
        if not EvidenceShare.objects.filter(
            collaboration_request=locked_collab,
            is_active=True,
        ).exists():
            raise ConflictError(
                detail="Sanitized evidence snapshot must be approved before publishing to the expert marketplace.",
                code="evidence_approval_required",
            )

        now = timezone.now()
        locked_collab.is_open_marketplace = True
        locked_collab.published_to_marketplace_at = locked_collab.published_to_marketplace_at or now
        locked_collab.status = CollaborationRequest.Status.REQUESTED
        locked_collab.invited_at = locked_collab.invited_at or now
        locked_collab.invitation_expires_at = now + timedelta(hours=invitation_expires_hours)
        if budget_summary is not None and budget_summary.strip():
            locked_collab.budget_summary = budget_summary.strip()[:120]

        try:
            locked_collab.full_clean()
            locked_collab.save()
        except DjangoValidationError as exc:
            _raise_drf_validation(exc)

        _record_incident_collaboration_timeline(
            organization=locked_org,
            incident=locked_inc,
            actor=actor,
            actor_membership=actor_membership,
            summary=f"Published collaboration '{locked_collab.title}' to verified expert marketplace.",
            metadata={
                "collaboration_request_id": str(locked_collab.id),
                "invitation_expires_at": locked_collab.invitation_expires_at.isoformat(),
            },
        )
        record_authorization_audit(
            organization=locked_org,
            actor=actor,
            action="collaboration.marketplace_published",
            target_type="collaboration_request",
            target_id=locked_collab.id,
            correlation_id=correlation_id,
            metadata={
                "incident_id": str(locked_inc.id),
                "expires_at": locked_collab.invitation_expires_at.isoformat(),
            },
        )
        return get_collaboration_request_for_org(
            organization=locked_org,
            actor=actor,
            collab_id=locked_collab.id,
            resource_access_policy=resource_access_policy,
        )


def list_marketplace_opportunities_for_expert(
    *,
    user: User,
    module: str | None = None,
    skill_slug: str | None = None,
    search: str | None = None,
) -> list[CollaborationRequest]:
    """Return open marketplace requests that have an active approved sanitized EvidenceShare."""
    _require_eligible_expert_profile(user)
    now = timezone.now()
    qs = (
        CollaborationRequest.objects.select_related(
            "organization",
            "incident",
            "incident__service",
            "incident__environment",
        )
        .prefetch_related("required_skills", "evidence_shares", "proposals")
        .filter(
            is_open_marketplace=True,
            status=CollaborationRequest.Status.REQUESTED,
            selected_expert__isnull=True,
            organization__status__in=[
                Organization.Status.ONBOARDING,
                Organization.Status.ACTIVE,
            ],
            evidence_shares__is_active=True,
        )
        .exclude(incident__service__lifecycle_status=Service.LifecycleStatus.ARCHIVED)
        .exclude(incident__status=Incident.Status.CLOSED)
        .filter(Q(invitation_expires_at__isnull=True) | Q(invitation_expires_at__gt=now))
        .distinct()
        .order_by("-published_to_marketplace_at", "-created_at")
    )

    if module and module.strip():
        qs = qs.filter(incident__monitoring_module=module.strip().lower())
    if skill_slug and skill_slug.strip():
        normalized = _normalize_skill_slug(skill_slug)
        if normalized:
            qs = qs.filter(required_skills__slug=normalized)
    if search and search.strip():
        q = search.strip()
        qs = qs.filter(
            Q(title__icontains=q)
            | Q(problem_description__icontains=q)
            | Q(required_skills__name__icontains=q)
        )

    return list(qs.distinct()[:50])


def get_marketplace_opportunity_detail_for_expert(
    *,
    user: User,
    collab_id: uuid.UUID,
) -> tuple[CollaborationRequest, EvidenceShare, CollaborationProposal | None]:
    """Retrieve sanitized open marketplace opportunity + approved EvidenceShare snapshot."""
    expert = _require_eligible_expert_profile(user)
    now = timezone.now()
    collab = (
        CollaborationRequest.objects.select_related(
            "organization",
            "incident",
            "incident__service",
            "incident__environment",
        )
        .prefetch_related("required_skills", "evidence_shares", "proposals")
        .filter(
            pk=collab_id,
            is_open_marketplace=True,
            status=CollaborationRequest.Status.REQUESTED,
            selected_expert__isnull=True,
            organization__status__in=[
                Organization.Status.ONBOARDING,
                Organization.Status.ACTIVE,
            ],
            evidence_shares__is_active=True,
        )
        .exclude(incident__service__lifecycle_status=Service.LifecycleStatus.ARCHIVED)
        .exclude(incident__status=Incident.Status.CLOSED)
        .filter(Q(invitation_expires_at__isnull=True) | Q(invitation_expires_at__gt=now))
        .distinct()
        .first()
    )
    if collab is None:
        raise Http404("Marketplace opportunity not found.")

    active_share = (
        EvidenceShare.objects.filter(collaboration_request=collab, is_active=True)
        .order_by("-version")
        .first()
    )
    if active_share is None:
        raise Http404("Marketplace opportunity not found.")

    own_proposal = (
        CollaborationProposal.objects.select_related(
            "organization",
            "collaboration_request",
            "collaboration_request__incident",
            "collaboration_request__incident__service",
            "collaboration_request__incident__environment",
            "expert",
            "expert__user",
        )
        .prefetch_related("expert__skills")
        .filter(collaboration_request=collab, expert=expert)
        .order_by("-created_at")
        .first()
    )
    return collab, active_share, own_proposal


def submit_expert_proposal(
    *,
    user: User,
    collab_id: uuid.UUID,
    cover_note: str,
    proposed_approach: str,
    proposed_rate: str = "",
    estimated_hours: str = "",
    correlation_id: str = "",
) -> CollaborationProposal:
    """Submit an expert proposal against an approved open-marketplace CollaborationRequest."""
    expert = _require_eligible_expert_profile(user)
    exists = CollaborationRequest.objects.filter(pk=collab_id, is_open_marketplace=True).exists()
    if not exists:
        raise Http404("Marketplace opportunity not found.")

    with transaction.atomic():
        locked_org, locked_inc, locked_collab = _lock_collab_in_canonical_order(collab_id=collab_id)
        if not locked_collab.is_open_marketplace:
            raise Http404("Marketplace opportunity not found.")
        if not locked_org.is_operational or locked_inc.service.is_archived:
            raise PermissionDenied(
                detail="Organization or service is not operational.",
                code="marketplace_scope_unavailable",
            )
        if locked_inc.status == Incident.Status.CLOSED:
            raise ConflictError(
                detail="Cannot submit a proposal for a closed incident.",
                code="incident_closed",
            )
        now = timezone.now()
        if (
            locked_collab.status != CollaborationRequest.Status.REQUESTED
            or locked_collab.selected_expert_id is not None
        ):
            raise ConflictError(
                detail="This opportunity is no longer accepting proposals.",
                code="opportunity_closed",
            )
        if locked_collab.invitation_expires_at is not None and now >= locked_collab.invitation_expires_at:
            raise ConflictError(
                detail="This marketplace opportunity has expired.",
                code="opportunity_expired",
            )
        if not EvidenceShare.objects.filter(collaboration_request=locked_collab, is_active=True).exists():
            raise ConflictError(
                detail="Sanitized evidence approval is required before submitting proposals.",
                code="evidence_approval_required",
            )
        if CollaborationProposal.objects.filter(
            collaboration_request=locked_collab,
            expert=expert,
            status=CollaborationProposal.Status.SUBMITTED,
        ).exists():
            raise ConflictError(
                detail="You already have an active submitted proposal for this opportunity.",
                code="proposal_already_submitted",
            )

        proposal = CollaborationProposal(
            organization=locked_org,
            collaboration_request=locked_collab,
            expert=expert,
            proposed_rate=proposed_rate,
            estimated_hours=estimated_hours,
            cover_note=cover_note,
            proposed_approach=proposed_approach,
            status=CollaborationProposal.Status.SUBMITTED,
        )
        try:
            with transaction.atomic():
                proposal.full_clean()
                proposal.save()
        except IntegrityError as exc:
            raise ConflictError(
                detail="You already have an active submitted proposal for this opportunity.",
                code="proposal_already_submitted",
            ) from exc
        except DjangoValidationError as exc:
            _raise_drf_validation(exc)

        record_authorization_audit(
            organization=locked_org,
            actor=user,
            action="collaboration.proposal_submitted",
            target_type="collaboration_proposal",
            target_id=proposal.id,
            correlation_id=correlation_id,
            metadata={
                "collaboration_request_id": str(locked_collab.id),
                "incident_id": str(locked_inc.id),
                "expert_profile_id": str(expert.id),
            },
        )
        return (
            CollaborationProposal.objects.select_related(
                "organization",
                "collaboration_request",
                "collaboration_request__incident",
                "collaboration_request__incident__service",
                "collaboration_request__incident__environment",
                "expert",
                "expert__user",
            )
            .prefetch_related("expert__skills")
            .get(pk=proposal.pk)
        )


def list_own_expert_proposals(*, user: User) -> list[CollaborationProposal]:
    expert = _require_eligible_expert_profile(user)
    return list(
        CollaborationProposal.objects.select_related(
            "organization",
            "collaboration_request",
            "collaboration_request__incident",
            "collaboration_request__incident__service",
            "collaboration_request__incident__environment",
            "expert",
            "expert__user",
        )
        .prefetch_related("expert__skills")
        .filter(expert=expert)
        .order_by("-created_at")
    )


def withdraw_expert_proposal(
    *,
    user: User,
    proposal_id: uuid.UUID,
    correlation_id: str = "",
) -> CollaborationProposal:
    expert = _require_eligible_expert_profile(user)
    meta = (
        CollaborationProposal.objects.filter(pk=proposal_id, expert=expert)
        .values("id", "collaboration_request_id")
        .first()
    )
    if meta is None:
        raise Http404("Proposal not found.")

    with transaction.atomic():
        locked_org, _, locked_collab = _lock_collab_in_canonical_order(
            collab_id=meta["collaboration_request_id"]
        )
        proposal = (
            CollaborationProposal.objects.select_for_update(of=("self",), no_key=True)
            .filter(pk=proposal_id, expert=expert, collaboration_request=locked_collab)
            .first()
        )
        if proposal is None:
            raise Http404("Proposal not found.")
        if proposal.status != CollaborationProposal.Status.SUBMITTED:
            raise ConflictError(
                detail=f"Cannot withdraw proposal in status '{proposal.status}'.",
                code="proposal_not_withdrawable",
            )
        proposal.status = CollaborationProposal.Status.WITHDRAWN
        proposal.reviewed_at = timezone.now()
        proposal.full_clean()
        proposal.save()

        record_authorization_audit(
            organization=locked_org,
            actor=user,
            action="collaboration.proposal_withdrawn",
            target_type="collaboration_proposal",
            target_id=proposal.id,
            correlation_id=correlation_id,
            metadata={"collaboration_request_id": str(locked_collab.id)},
        )
        return (
            CollaborationProposal.objects.select_related(
                "organization",
                "collaboration_request",
                "collaboration_request__incident",
                "collaboration_request__incident__service",
                "collaboration_request__incident__environment",
                "expert",
                "expert__user",
            )
            .prefetch_related("expert__skills")
            .get(pk=proposal.pk)
        )


def list_collaboration_proposals_for_org(
    *,
    organization: Organization,
    actor: User,
    collab_id: uuid.UUID,
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> list[CollaborationProposal]:
    collab = get_collaboration_request_for_org(
        organization=organization,
        actor=actor,
        collab_id=collab_id,
        resource_access_policy=resource_access_policy,
    )
    _assert_incident_collaboration_permission(
        actor=actor,
        organization=organization,
        incident=collab.incident,
        permission_code="expert_proposal.review",
        denied_action="collaboration.proposals_view_denied",
        resource_access_policy=resource_access_policy,
    )
    return list(
        CollaborationProposal.objects.select_related(
            "organization",
            "collaboration_request",
            "expert",
            "expert__user",
            "reviewed_by",
        )
        .prefetch_related("expert__skills")
        .filter(organization=organization, collaboration_request=collab)
        .order_by("-created_at")
    )


def accept_collaboration_proposal(
    *,
    organization: Organization,
    actor: User,
    collab_id: uuid.UUID,
    proposal_id: uuid.UUID,
    comment: str = "",
    grant_duration_hours: int = DEFAULT_GRANT_DURATION_HOURS,
    correlation_id: str = "",
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> tuple[CollaborationRequest, CollaborationProposal, CollaborationAccessGrant]:
    """Atomically select one winning proposal, decline competitors, and issue CollaborationAccessGrant."""
    if (
        isinstance(grant_duration_hours, bool)
        or not isinstance(grant_duration_hours, int)
        or grant_duration_hours < 1
        or grant_duration_hours > MAX_GRANT_DURATION_HOURS
    ):
        raise ValidationError(
            {
                "grant_duration_hours": [
                    f"Grant duration must be between 1 and {MAX_GRANT_DURATION_HOURS} hours."
                ]
            }
        )

    with transaction.atomic():
        locked_org, locked_inc, locked_collab = _lock_collab_in_canonical_order(
            collab_id=collab_id,
            expected_organization=organization,
        )
        reviewer_membership = _assert_incident_collaboration_permission(
            actor=actor,
            organization=locked_org,
            incident=locked_inc,
            permission_code="expert_proposal.review",
            denied_action="collaboration.proposal_accept_denied",
            require_operational=True,
            correlation_id=correlation_id,
            resource_access_policy=resource_access_policy,
        )

        proposal = (
            CollaborationProposal.objects.select_for_update(of=("self",), no_key=True)
            .select_related("expert", "expert__user")
            .filter(
                pk=proposal_id,
                collaboration_request=locked_collab,
                organization=locked_org,
            )
            .first()
        )
        if proposal is None:
            raise Http404("Proposal not found.")
        if locked_inc.service.is_archived:
            raise PermissionDenied(
                detail="Target service has been archived.",
                code="service_archived",
            )
        if locked_inc.status == Incident.Status.CLOSED:
            raise ConflictError(
                detail="Cannot accept a proposal for a closed incident.",
                code="incident_closed",
            )
        if proposal.status != CollaborationProposal.Status.SUBMITTED:
            raise ConflictError(
                detail=f"Proposal cannot be accepted in status '{proposal.status}'.",
                code="proposal_not_acceptable",
            )
        if locked_collab.status != CollaborationRequest.Status.REQUESTED:
            raise ConflictError(
                detail=f"Collaboration cannot accept proposals in status '{locked_collab.status}'.",
                code="collaboration_not_accepting_proposals",
            )
        if not EvidenceShare.objects.filter(
            collaboration_request=locked_collab,
            is_active=True,
        ).exists():
            raise ConflictError(
                detail="Sanitized evidence snapshot must be approved before activating external access.",
                code="evidence_approval_required",
            )
        if not proposal.expert.is_eligible_for_collaboration:
            raise ValidationError(
                {"proposal": ["Selected expert profile is no longer eligible for collaboration."]},
                code="expert_ineligible",
            )
        if CollaborationRequest.objects.filter(
            incident=locked_inc,
            status__in=[CollaborationRequest.Status.ACCEPTED, CollaborationRequest.Status.ACTIVE],
        ).exclude(pk=locked_collab.pk).exists():
            raise ConflictError(
                detail="Another active collaboration already exists for this incident.",
                code="active_collaboration_exists",
            )

        now = timezone.now()
        locked_collab.selected_expert = proposal.expert
        locked_collab.status = CollaborationRequest.Status.ACTIVE
        locked_collab.accepted_at = now
        locked_collab.activated_at = now
        try:
            with transaction.atomic():
                locked_collab.full_clean()
                locked_collab.save()
        except IntegrityError as exc:
            raise ConflictError(
                detail="Another active collaboration already exists for this incident.",
                code="active_collaboration_conflict",
            ) from exc
        except DjangoValidationError as exc:
            _raise_drf_validation(exc)

        grant = CollaborationAccessGrant(
            organization=locked_org,
            collaboration_request=locked_collab,
            expert=proposal.expert,
            incident=locked_inc,
            approved_scope={
                "incident_id": str(locked_inc.id),
                "service_id": str(locked_inc.service_id),
                "environment_id": str(locked_inc.environment_id) if locked_inc.environment_id else None,
                "actions": ["view_evidence", "send_message", "submit_resolution"],
            },
            approved_by=actor,
            approved_by_membership=reviewer_membership,
            starts_at=now,
            expires_at=now + timedelta(hours=grant_duration_hours),
            status=CollaborationAccessGrant.Status.ACTIVE,
        )
        try:
            grant.full_clean()
            grant.save()
        except IntegrityError as exc:
            raise ConflictError(
                detail="An active grant already exists for this collaboration.",
                code="active_grant_conflict",
            ) from exc

        proposal.status = CollaborationProposal.Status.ACCEPTED
        proposal.reviewed_at = now
        proposal.reviewed_by = actor
        proposal.reviewed_by_membership = reviewer_membership
        proposal.review_comment = (comment or "").strip()[:500]
        proposal.full_clean()
        proposal.save()

        competing_proposals = list(
            CollaborationProposal.objects.select_for_update(of=("self",), no_key=True)
            .filter(
                collaboration_request=locked_collab,
                status=CollaborationProposal.Status.SUBMITTED,
            )
            .exclude(pk=proposal.pk)
        )
        declined_count = 0
        for competitor in competing_proposals:
            competitor.status = CollaborationProposal.Status.DECLINED
            competitor.reviewed_at = now
            competitor.reviewed_by = actor
            competitor.reviewed_by_membership = reviewer_membership
            competitor.review_comment = "Another expert proposal was selected by the organization."
            competitor.full_clean()
            competitor.save()
            declined_count += 1

        CollaborationMessage.objects.create(
            organization=locked_org,
            collaboration_request=locked_collab,
            sender=actor,
            sender_role=CollaborationMessage.SenderRole.SYSTEM,
            message_type=CollaborationMessage.MessageType.SYSTEM,
            content=(
                f"Proposal from '{proposal.expert.headline}' accepted by {actor.email}. "
                "Time-bounded incident collaboration grant activated."
            ),
        )
        _record_incident_collaboration_timeline(
            organization=locked_org,
            incident=locked_inc,
            actor=actor,
            actor_membership=reviewer_membership,
            summary=f"Accepted expert proposal from '{proposal.expert.headline}' for '{locked_collab.title}'.",
            metadata={
                "collaboration_request_id": str(locked_collab.id),
                "proposal_id": str(proposal.id),
                "grant_id": str(grant.id),
                "declined_competing_proposals": declined_count,
            },
        )
        record_authorization_audit(
            organization=locked_org,
            actor=actor,
            action="collaboration.proposal_accepted",
            target_type="collaboration_proposal",
            target_id=proposal.id,
            correlation_id=correlation_id,
            metadata={
                "collaboration_request_id": str(locked_collab.id),
                "incident_id": str(locked_inc.id),
                "expert_profile_id": str(proposal.expert_id),
                "declined_competing_proposals": declined_count,
            },
        )
        refreshed_collab = get_collaboration_request_for_org(
            organization=locked_org,
            actor=actor,
            collab_id=locked_collab.id,
            resource_access_policy=resource_access_policy,
        )
        refreshed_proposal = (
            CollaborationProposal.objects.select_related(
                "organization",
                "collaboration_request",
                "expert",
                "expert__user",
                "reviewed_by",
            )
            .prefetch_related("expert__skills")
            .get(pk=proposal.pk)
        )
        return refreshed_collab, refreshed_proposal, grant


def decline_collaboration_proposal(
    *,
    organization: Organization,
    actor: User,
    collab_id: uuid.UUID,
    proposal_id: uuid.UUID,
    comment: str = "",
    correlation_id: str = "",
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> CollaborationProposal:
    with transaction.atomic():
        locked_org, locked_inc, locked_collab = _lock_collab_in_canonical_order(
            collab_id=collab_id,
            expected_organization=organization,
        )
        reviewer_membership = _assert_incident_collaboration_permission(
            actor=actor,
            organization=locked_org,
            incident=locked_inc,
            permission_code="expert_proposal.review",
            denied_action="collaboration.proposal_decline_denied",
            require_operational=True,
            correlation_id=correlation_id,
            resource_access_policy=resource_access_policy,
        )
        proposal = (
            CollaborationProposal.objects.select_for_update(of=("self",), no_key=True)
            .filter(
                pk=proposal_id,
                collaboration_request=locked_collab,
                organization=locked_org,
            )
            .first()
        )
        if proposal is None:
            raise Http404("Proposal not found.")
        if proposal.status != CollaborationProposal.Status.SUBMITTED:
            raise ConflictError(
                detail=f"Proposal cannot be declined in status '{proposal.status}'.",
                code="proposal_not_declinable",
            )

        proposal.status = CollaborationProposal.Status.DECLINED
        proposal.reviewed_at = timezone.now()
        proposal.reviewed_by = actor
        proposal.reviewed_by_membership = reviewer_membership
        proposal.review_comment = (comment or "").strip()[:500]
        proposal.full_clean()
        proposal.save()

        record_authorization_audit(
            organization=locked_org,
            actor=actor,
            action="collaboration.proposal_declined",
            target_type="collaboration_proposal",
            target_id=proposal.id,
            correlation_id=correlation_id,
            metadata={"collaboration_request_id": str(locked_collab.id)},
        )
        return (
            CollaborationProposal.objects.select_related(
                "organization",
                "collaboration_request",
                "expert",
                "expert__user",
                "reviewed_by",
            )
            .prefetch_related("expert__skills")
            .get(pk=proposal.pk)
        )


def expire_stale_collaborations_and_grants(
    *,
    now: datetime | None = None,
    batch_limit: int = 500,
    dry_run: bool = False,
) -> dict[str, int]:
    """Expire overdue CollaborationAccessGrants and REQUESTED CollaborationRequests idempotently.

    Intended for scheduled operational sweeps; preserves full audit history and never resurrects
    revoked/completed records.
    """
    cutoff = (
        timezone.make_aware(now, UTC)
        if now is not None and timezone.is_naive(now)
        else (now.astimezone(UTC) if now is not None else timezone.now())
    )
    bounded_limit = max(1, min(int(batch_limit), 5000))

    with transaction.atomic():
        grant_qs = CollaborationAccessGrant.objects.filter(
            status=CollaborationAccessGrant.Status.ACTIVE,
            revoked_at__isnull=True,
            expires_at__lte=cutoff,
        ).order_by("expires_at", "id")
        invite_qs = CollaborationRequest.objects.filter(
            status=CollaborationRequest.Status.REQUESTED,
            invitation_expires_at__isnull=False,
            invitation_expires_at__lte=cutoff,
        ).order_by("invitation_expires_at", "id")
        if not dry_run:
            grant_qs = grant_qs.select_for_update(skip_locked=True)
            invite_qs = invite_qs.select_for_update(skip_locked=True)

        overdue_grant_ids = list(grant_qs.values_list("id", flat=True)[:bounded_limit])
        overdue_invitation_ids = list(invite_qs.values_list("id", flat=True)[:bounded_limit])

        if dry_run:
            return {
                "expired_grants": len(overdue_grant_ids),
                "expired_invitations": len(overdue_invitation_ids),
            }

        expired_grants = 0
        if overdue_grant_ids:
            expired_grants = CollaborationAccessGrant.objects.filter(
                id__in=overdue_grant_ids,
                status=CollaborationAccessGrant.Status.ACTIVE,
                revoked_at__isnull=True,
            ).update(
                status=CollaborationAccessGrant.Status.EXPIRED,
                updated_at=cutoff,
            )

        expired_invitations = 0
        if overdue_invitation_ids:
            expired_invitations = CollaborationRequest.objects.filter(
                id__in=overdue_invitation_ids,
                status=CollaborationRequest.Status.REQUESTED,
            ).update(
                status=CollaborationRequest.Status.EXPIRED,
                updated_at=cutoff,
            )

    return {
        "expired_grants": expired_grants,
        "expired_invitations": expired_invitations,
    }
