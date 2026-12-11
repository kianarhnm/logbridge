"""Domain services for platform governance, expert moderation, and consented support sessions."""

from __future__ import annotations

import time
import uuid
from datetime import timedelta
from typing import Any

from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import DatabaseError, connections, transaction
from django.db.migrations.recorder import MigrationRecorder
from django.db.models import Count, Q
from django.http import Http404
from django.utils import timezone
from rest_framework.exceptions import NotAuthenticated, PermissionDenied, ValidationError

from apps.accounts.models import User
from apps.alerts.models import Alert
from apps.collaboration.models import (
    CollaborationAccessGrant,
    CollaborationProposal,
    CollaborationRequest,
    ExpertProfile,
    ExpertSkillQualification,
    Skill,
    _normalize_skill_slug,
)
from apps.core.observability import observability_collector
from apps.incidents.models import Incident
from apps.integrations.models import ServiceIntegration
from apps.organizations.models import Organization, OrganizationMembership
from apps.platform_admin.models import SupportAccessSession
from apps.rbac.engine import resolve_organization_permission
from apps.rbac.models import AuthorizationAuditLog, Permission
from apps.rbac.services import (
    _raise_drf_validation,
    _record_denied_if_active_member,
    record_authorization_audit,
)
from apps.services.models import Environment, Service
from apps.telemetry.models import RawTelemetryRecord
from apps.telemetry.services import RETRYABLE_FAILURE_REASON_CODES


def _require_platform_admin(actor: User, *, permission_code: str) -> User:
    """Enforce verified superuser identity and catalog active/implemented state."""
    if actor is None or not getattr(actor, "is_authenticated", False):
        raise NotAuthenticated("Authentication required.")
    if not getattr(actor, "can_authenticate", False):
        raise PermissionDenied(
            detail="Account is disabled or locked.",
            code="account_not_eligible",
        )
    if not getattr(actor, "is_email_verified", False):
        raise PermissionDenied(
            detail="Email verification required before platform governance access.",
            code="email_verification_required",
        )
    if not getattr(actor, "is_superuser", False):
        raise PermissionDenied(
            detail="Platform administrator privileges are required for this endpoint.",
            code="platform_admin_required",
        )

    perm = Permission.objects.filter(code=permission_code).first()
    if perm is not None and (not perm.is_active or not perm.is_implemented):
        raise PermissionDenied(
            detail=f"Platform permission '{permission_code}' is currently disabled.",
            code="platform_permission_disabled",
        )
    return actor


def get_platform_overview(*, actor: User) -> dict[str, int]:
    """Return aggregate cross-tenant operational counts for platform governance."""
    _require_platform_admin(actor, permission_code="platform.organizations.manage")
    now = timezone.now()
    return {
        "total_organizations": Organization.objects.count(),
        "active_organizations": Organization.objects.filter(
            status__in=[Organization.Status.ACTIVE, Organization.Status.ONBOARDING]
        ).count(),
        "suspended_organizations": Organization.objects.filter(
            status=Organization.Status.SUSPENDED
        ).count(),
        "total_experts": ExpertProfile.objects.count(),
        "verified_experts": ExpertProfile.objects.filter(
            is_active=True,
            is_collaboration_permitted=True,
        ).count(),
        "open_incidents": Incident.objects.exclude(
            status__in=[Incident.Status.RESOLVED, Incident.Status.CLOSED]
        ).count(),
        "active_support_sessions": SupportAccessSession.objects.filter(
            status=SupportAccessSession.Status.ACTIVE,
            revoked_at__isnull=True,
        )
        .filter(Q(expires_at__isnull=True) | Q(expires_at__gt=now))
        .count(),
        "requested_support_sessions": SupportAccessSession.objects.filter(
            status=SupportAccessSession.Status.REQUESTED
        ).count(),
    }


def list_platform_organizations(
    *,
    actor: User,
    status_filter: str | None = None,
    search: str | None = None,
) -> list[Organization]:
    """List tenant organizations with sanitized operational counts (never raw logs/secrets)."""
    _require_platform_admin(actor, permission_code="platform.organizations.manage")
    qs = Organization.objects.annotate(
        member_count=Count(
            "memberships",
            filter=Q(memberships__status=OrganizationMembership.Status.ACTIVE),
            distinct=True,
        ),
        service_count=Count(
            "services",
            filter=~Q(services__lifecycle_status=Service.LifecycleStatus.ARCHIVED),
            distinct=True,
        ),
        open_incident_count=Count(
            "incidents",
            filter=~Q(
                incidents__status__in=[
                    Incident.Status.RESOLVED,
                    Incident.Status.CLOSED,
                ]
            ),
            distinct=True,
        ),
        collaboration_count=Count(
            "collaboration_requests",
            filter=Q(
                collaboration_requests__status__in=[
                    CollaborationRequest.Status.REQUESTED,
                    CollaborationRequest.Status.ACCEPTED,
                    CollaborationRequest.Status.ACTIVE,
                ]
            ),
            distinct=True,
        ),
    ).order_by("-created_at")

    if status_filter:
        normalized = status_filter.strip().lower()
        if normalized not in Organization.Status.values:
            raise ValidationError({"status": [f"Unsupported organization status '{status_filter}'."]})
        qs = qs.filter(status=normalized)

    if search and search.strip():
        q = search.strip()
        qs = qs.filter(Q(name__icontains=q) | Q(slug__icontains=q) | Q(industry__icontains=q))

    return list(qs)


def update_platform_organization_status(
    *,
    actor: User,
    org_id: uuid.UUID,
    target_status: str,
    reason: str,
    correlation_id: str = "",
) -> Organization:
    """Suspend or reactivate a tenant organization with mandatory reason and immutable audit trail."""
    _require_platform_admin(actor, permission_code="platform.organizations.manage")
    clean_reason = (reason or "").strip()
    if len(clean_reason) < 3:
        raise ValidationError({"reason": ["A reason of at least 3 characters is required."]})

    with transaction.atomic():
        org = Organization.objects.select_for_update().filter(pk=org_id).first()
        if org is None:
            raise Http404("Organization not found.")
        if org.status == Organization.Status.CLOSED:
            raise ValidationError(
                {"status": ["Closed organizations cannot be suspended or reactivated via platform controls."]}
            )

        previous_status = org.status
        org.status = target_status
        org.save(update_fields=["status", "updated_at"])

        action = (
            "platform.organization_suspended"
            if target_status == Organization.Status.SUSPENDED
            else "platform.organization_reactivated"
        )
        record_authorization_audit(
            organization=org,
            actor=actor,
            action=action,
            target_type="organization",
            target_id=org.id,
            correlation_id=correlation_id,
            metadata={
                "previous_status": previous_status,
                "new_status": target_status,
                "reason": clean_reason[:500],
            },
        )
        return org


def list_platform_experts(
    *,
    actor: User,
    search: str | None = None,
    permitted_only: bool | None = None,
) -> list[ExpertProfile]:
    """List external technical experts registered on the platform for verification moderation."""
    _require_platform_admin(actor, permission_code="platform.organizations.manage")
    qs = (
        ExpertProfile.objects.select_related("user")
        .prefetch_related("skills", "skill_qualifications__skill")
        .order_by("-created_at")
    )
    if permitted_only is not None:
        qs = qs.filter(is_collaboration_permitted=permitted_only)
    if search and search.strip():
        q = search.strip()
        qs = qs.filter(
            Q(headline__icontains=q)
            | Q(professional_summary__icontains=q)
            | Q(user__email__icontains=q)
            | Q(skills__name__icontains=q)
        ).distinct()
    return list(qs)


def moderate_platform_expert(
    *,
    actor: User,
    expert_id: uuid.UUID,
    is_collaboration_permitted: bool,
    reason: str = "",
    correlation_id: str = "",
) -> ExpertProfile:
    """Verify (enable collaboration eligibility) or suspend an external ExpertProfile."""
    _require_platform_admin(actor, permission_code="platform.organizations.manage")
    with transaction.atomic():
        expert = (
            ExpertProfile.objects.select_for_update()
            .select_related("user")
            .prefetch_related("skills", "skill_qualifications__skill")
            .filter(pk=expert_id)
            .first()
        )
        if expert is None:
            raise Http404("Expert profile not found.")

        previous_permitted = expert.is_collaboration_permitted
        expert.is_collaboration_permitted = is_collaboration_permitted
        if is_collaboration_permitted:
            expert.is_active = True
        expert.save(update_fields=["is_collaboration_permitted", "is_active", "updated_at"])

        action = (
            "platform.expert_verified"
            if is_collaboration_permitted
            else "platform.expert_suspended"
        )
        record_authorization_audit(
            organization=None,
            actor=actor,
            action=action,
            target_type="expert_profile",
            target_id=expert.id,
            correlation_id=correlation_id,
            metadata={
                "user_id": str(expert.user_id),
                "user_email": expert.user.email,
                "previous_permitted": previous_permitted,
                "is_collaboration_permitted": is_collaboration_permitted,
                "reason": (reason or "").strip()[:500],
            },
        )
        return expert


def verify_platform_expert_skills(
    *,
    actor: User,
    expert_id: uuid.UUID,
    verified_skill_slugs: list[str] | None = None,
    unverify_skill_slugs: list[str] | None = None,
    verification_note: str = "",
    correlation_id: str = "",
) -> ExpertProfile:
    """Platform-admin verification or revocation of specific skills on an ExpertProfile."""
    _require_platform_admin(actor, permission_code="platform.organizations.manage")
    norm_verify = [
        s for s in (_normalize_skill_slug(str(x)) for x in (verified_skill_slugs or [])) if s
    ]
    norm_unverify = [
        s for s in (_normalize_skill_slug(str(x)) for x in (unverify_skill_slugs or [])) if s
    ]
    if not norm_verify and not norm_unverify:
        raise ValidationError(
            {"verified_skill_slugs": ["Provide at least one skill slug to verify or unverify."]}
        )

    clean_note = (verification_note or "").strip()[:240]
    with transaction.atomic():
        expert = (
            ExpertProfile.objects.select_for_update()
            .select_related("user")
            .prefetch_related("skills", "skill_qualifications__skill")
            .filter(pk=expert_id)
            .first()
        )
        if expert is None:
            raise Http404("Expert profile not found.")

        now = timezone.now()
        skills_by_slug = {
            s.slug: s
            for s in Skill.objects.filter(slug__in=list(set(norm_verify + norm_unverify)))
        }

        missing = [slug for slug in norm_verify + norm_unverify if slug not in skills_by_slug]
        if missing:
            raise ValidationError(
                {"verified_skill_slugs": [f"Unknown skill slug(s): {', '.join(missing)}."]}
            )

        for slug in norm_verify:
            skill = skills_by_slug[slug]
            expert.skills.add(skill)
            qual, _ = ExpertSkillQualification.objects.get_or_create(
                expert=expert,
                skill=skill,
                defaults={"is_verified": True},
            )
            qual.is_verified = True
            qual.verified_by = actor
            qual.verified_at = now
            if clean_note:
                qual.verification_note = clean_note
            qual.full_clean()
            qual.save()

        for slug in norm_unverify:
            if slug in norm_verify:
                continue
            skill = skills_by_slug[slug]
            qual = ExpertSkillQualification.objects.filter(expert=expert, skill=skill).first()
            if qual is not None:
                qual.is_verified = False
                qual.verified_by = None
                qual.verified_at = None
                qual.verification_note = clean_note
                qual.full_clean()
                qual.save()

        record_authorization_audit(
            organization=None,
            actor=actor,
            action="platform.expert_skills_verified",
            target_type="expert_profile",
            target_id=expert.id,
            correlation_id=correlation_id,
            metadata={
                "user_email": expert.user.email,
                "verified_skill_slugs": norm_verify,
                "unverify_skill_slugs": norm_unverify,
                "verification_note": clean_note,
            },
        )
        return (
            ExpertProfile.objects.select_related("user")
            .prefetch_related("skills", "skill_qualifications__skill")
            .get(pk=expert.pk)
        )


def list_platform_audit_logs(
    *,
    actor: User,
    organization_id: uuid.UUID | None = None,
    outcome: str | None = None,
    action: str | None = None,
    search: str | None = None,
    limit: int = 100,
) -> list[AuthorizationAuditLog]:
    """List immutable authorization and platform governance audit events."""
    _require_platform_admin(actor, permission_code="platform.audit.view")
    qs = AuthorizationAuditLog.objects.select_related("organization", "actor").order_by(
        "-created_at"
    )
    if organization_id is not None:
        qs = qs.filter(organization_id=organization_id)
    if outcome:
        norm_outcome = outcome.strip().lower()
        if norm_outcome not in AuthorizationAuditLog.Outcome.values:
            raise ValidationError({"outcome": [f"Unsupported audit outcome '{outcome}'."]})
        qs = qs.filter(outcome=norm_outcome)
    if action and action.strip():
        qs = qs.filter(action__icontains=action.strip())
    if search and search.strip():
        q = search.strip()
        qs = qs.filter(
            Q(action__icontains=q)
            | Q(target_type__icontains=q)
            | Q(target_id__icontains=q)
            | Q(actor__email__icontains=q)
            | Q(organization__slug__icontains=q)
        )
    bounded = max(1, min(int(limit), 200))
    return list(qs[:bounded])


def _sync_expired_support_sessions(
    *,
    organization_id: uuid.UUID | None = None,
    session_id: uuid.UUID | None = None,
) -> int:
    """Persist EXPIRED status for any active/approved support sessions past expires_at."""
    now = timezone.now()
    qs = SupportAccessSession.objects.filter(
        status__in=[
            SupportAccessSession.Status.APPROVED,
            SupportAccessSession.Status.ACTIVE,
        ],
        expires_at__isnull=False,
        expires_at__lte=now,
    )
    if organization_id is not None:
        qs = qs.filter(organization_id=organization_id)
    if session_id is not None:
        qs = qs.filter(pk=session_id)
    return qs.update(status=SupportAccessSession.Status.EXPIRED, updated_at=now)


def expire_stale_support_sessions(
    *,
    now: Any = None,
    dry_run: bool = False,
) -> int:
    """Expire overdue active/approved SupportAccessSession rows idempotently."""
    cutoff = now or timezone.now()
    qs = SupportAccessSession.objects.filter(
        status__in=[
            SupportAccessSession.Status.APPROVED,
            SupportAccessSession.Status.ACTIVE,
        ],
        expires_at__isnull=False,
        expires_at__lte=cutoff,
    )
    if dry_run:
        return qs.count()
    return qs.update(status=SupportAccessSession.Status.EXPIRED, updated_at=cutoff)


def list_platform_support_sessions(
    *,
    actor: User,
    organization_id: uuid.UUID | None = None,
    status_filter: str | None = None,
) -> list[SupportAccessSession]:
    """List platform support access requests and active sessions."""
    _require_platform_admin(actor, permission_code="platform.organizations.manage")
    _sync_expired_support_sessions(organization_id=organization_id)
    qs = SupportAccessSession.objects.select_related(
        "organization",
        "requested_by",
        "approved_by",
        "revoked_by",
    ).order_by("-created_at")
    if organization_id is not None:
        qs = qs.filter(organization_id=organization_id)
    if status_filter:
        norm = status_filter.strip().lower()
        if norm not in SupportAccessSession.Status.values:
            raise ValidationError({"status": [f"Unsupported support session status '{status_filter}'."]})
        qs = qs.filter(status=norm)
    return list(qs)


def request_support_access_session(
    *,
    actor: User,
    organization_id: uuid.UUID,
    reason: str,
    scope_summary: str = "read_only_operational_metadata",
    duration_hours: int = 4,
    correlation_id: str = "",
) -> SupportAccessSession:
    """Create a REQUESTED support session; remains inactive until organization admin approves."""
    _require_platform_admin(actor, permission_code="platform.organizations.manage")
    with transaction.atomic():
        org = Organization.objects.select_for_update().filter(pk=organization_id).first()
        if org is None:
            raise Http404("Organization not found.")

        session = SupportAccessSession(
            organization=org,
            requested_by=actor,
            reason=reason,
            scope_summary=scope_summary,
            requested_duration_hours=duration_hours,
            status=SupportAccessSession.Status.REQUESTED,
        )
        try:
            session.full_clean()
        except DjangoValidationError as exc:
            _raise_drf_validation(exc)
        session.save()

        record_authorization_audit(
            organization=org,
            actor=actor,
            action="support_session.requested",
            target_type="support_access_session",
            target_id=session.id,
            correlation_id=correlation_id,
            metadata={
                "scope_summary": session.scope_summary,
                "requested_duration_hours": session.requested_duration_hours,
            },
        )
        return session


def revoke_platform_support_session(
    *,
    actor: User,
    session_id: uuid.UUID,
    correlation_id: str = "",
) -> SupportAccessSession:
    """Allow platform admin to cancel or terminate a requested/active support session."""
    _require_platform_admin(actor, permission_code="platform.organizations.manage")
    _sync_expired_support_sessions(session_id=session_id)
    with transaction.atomic():
        session = (
            SupportAccessSession.objects.select_for_update(of=("self",), no_key=True)
            .select_related("organization", "requested_by", "approved_by", "revoked_by")
            .filter(pk=session_id)
            .first()
        )
        if session is None:
            raise Http404("Support access session not found.")
        if session.status not in {
            SupportAccessSession.Status.REQUESTED,
            SupportAccessSession.Status.APPROVED,
            SupportAccessSession.Status.ACTIVE,
        }:
            raise ValidationError(
                {"status": [f"Cannot revoke a session in '{session.status}' status."]}
            )

        session.status = SupportAccessSession.Status.REVOKED
        session.revoked_at = timezone.now()
        session.revoked_by = actor
        session.save(update_fields=["status", "revoked_at", "revoked_by", "updated_at"])

        record_authorization_audit(
            organization=session.organization,
            actor=actor,
            action="support_session.revoked_by_platform",
            target_type="support_access_session",
            target_id=session.id,
            correlation_id=correlation_id,
            metadata={"revoked_at": session.revoked_at.isoformat()},
        )
        return session


def inspect_org_via_support_session(
    *,
    actor: User,
    session_id: uuid.UUID,
    correlation_id: str = "",
) -> dict[str, Any]:
    """Read strictly sanitized organization metadata using an active consented SupportAccessSession.

    Fail-closed: returns 403 and logs denied audit event whenever session is not active,
    has been revoked, or has expired. Never exposes raw telemetry payloads or secrets.
    """
    _require_platform_admin(actor, permission_code="platform.organizations.manage")
    _sync_expired_support_sessions(session_id=session_id)
    session = (
        SupportAccessSession.objects.select_related(
            "organization",
            "requested_by",
            "approved_by",
            "revoked_by",
        )
        .filter(pk=session_id)
        .first()
    )
    if session is None:
        raise Http404("Support access session not found.")

    org = session.organization
    if not session.is_currently_effective:
        record_authorization_audit(
            organization=org,
            actor=actor,
            action="support_session.inspection_denied",
            target_type="support_access_session",
            target_id=session.id,
            outcome=AuthorizationAuditLog.Outcome.DENIED,
            correlation_id=correlation_id,
            metadata={
                "session_status": session.status,
                "revoked_at": session.revoked_at.isoformat() if session.revoked_at else None,
                "expires_at": session.expires_at.isoformat() if session.expires_at else None,
            },
        )
        raise PermissionDenied(
            detail="Consented support session is inactive, expired, or has been revoked.",
            code="support_session_inactive",
        )

    services_qs = (
        Service.objects.filter(organization=org)
        .exclude(lifecycle_status=Service.LifecycleStatus.ARCHIVED)
        .annotate(
            environment_count=Count(
                "environments",
                filter=~Q(environments__lifecycle_status=Environment.LifecycleStatus.ARCHIVED),
                distinct=True,
            ),
            active_integration_count=Count(
                "integrations",
                filter=Q(integrations__status="active"),
                distinct=True,
            ),
        )
        .order_by("name")
    )
    alerts_qs = (
        Alert.objects.select_related("service", "environment")
        .filter(organization=org, status__in=list(Alert.ACTIVE_STATUSES))
        .order_by("-last_detected_at")
    )
    incidents_qs = (
        Incident.objects.select_related("service", "environment")
        .filter(organization=org)
        .order_by("-created_at")
    )
    open_incidents_count = incidents_qs.exclude(
        status__in=[Incident.Status.RESOLVED, Incident.Status.CLOSED]
    ).count()

    active_collaborations_count = CollaborationRequest.objects.filter(
        organization=org,
        status__in=[
            CollaborationRequest.Status.REQUESTED,
            CollaborationRequest.Status.ACCEPTED,
            CollaborationRequest.Status.ACTIVE,
        ],
    ).count()

    active_members_count = OrganizationMembership.objects.filter(
        organization=org,
        status=OrganizationMembership.Status.ACTIVE,
    ).count()

    record_authorization_audit(
        organization=org,
        actor=actor,
        action="support_session.org_inspected",
        target_type="support_access_session",
        target_id=session.id,
        correlation_id=correlation_id,
        metadata={
            "scope_summary": session.scope_summary,
            "expires_at": session.expires_at.isoformat() if session.expires_at else None,
        },
    )

    return {
        "session": session,
        "organization": {
            "id": str(org.id),
            "name": org.name,
            "slug": org.slug,
            "status": org.status,
            "industry": org.industry,
            "country_code": org.country_code,
            "timezone_name": org.timezone_name,
        },
        "counts": {
            "active_members": active_members_count,
            "services_total": services_qs.count(),
            "active_alerts": alerts_qs.count(),
            "open_incidents": open_incidents_count,
            "active_collaborations": active_collaborations_count,
        },
        "services": [
            {
                "id": str(svc.id),
                "name": svc.name,
                "slug": svc.slug,
                "service_type": svc.service_type,
                "criticality": svc.criticality,
                "lifecycle_status": svc.lifecycle_status,
                "environment_count": int(svc.environment_count or 0),
                "active_integration_count": int(svc.active_integration_count or 0),
            }
            for svc in services_qs[:25]
        ],
        "active_alerts": [
            {
                "id": str(al.id),
                "title": al.title,
                "severity": al.severity,
                "status": al.status,
                "monitoring_module": al.monitoring_module,
                "service_slug": al.service.slug,
                "environment_slug": al.environment.slug if al.environment_id else None,
                "occurrence_count": al.occurrence_count,
                "last_detected_at": al.last_detected_at.isoformat(),
            }
            for al in alerts_qs[:15]
        ],
        "recent_incidents": [
            {
                "id": str(inc.id),
                "title": inc.title,
                "severity": inc.severity,
                "status": inc.status,
                "monitoring_module": inc.monitoring_module,
                "service_slug": inc.service.slug,
                "environment_slug": inc.environment.slug if inc.environment_id else None,
                "occurrence_count": inc.occurrence_count,
                "first_detected_at": inc.first_detected_at.isoformat(),
                "created_at": inc.created_at.isoformat(),
            }
            for inc in incidents_qs[:15]
        ],
    }


def list_platform_marketplace_ops(
    *,
    actor: User,
    status_filter: str | None = None,
    marketplace_only: bool | None = None,
    search: str | None = None,
) -> list[CollaborationRequest]:
    """List cross-tenant sanitized collaboration & marketplace operational funnel records."""
    _require_platform_admin(actor, permission_code="platform.organizations.manage")
    qs = (
        CollaborationRequest.objects.select_related(
            "organization",
            "incident",
            "incident__service",
            "selected_expert",
            "selected_expert__user",
        )
        .annotate(
            proposal_count=Count("proposals", distinct=True),
            submitted_proposal_count=Count(
                "proposals",
                filter=Q(proposals__status=CollaborationProposal.Status.SUBMITTED),
                distinct=True,
            ),
            approved_share_count=Count(
                "evidence_shares",
                filter=Q(evidence_shares__is_active=True),
                distinct=True,
            ),
            active_grant_count=Count(
                "access_grants",
                filter=Q(access_grants__status=CollaborationAccessGrant.Status.ACTIVE),
                distinct=True,
            ),
        )
        .order_by("-created_at")
    )
    if status_filter:
        norm = status_filter.strip().lower()
        if norm not in CollaborationRequest.Status.values:
            raise ValidationError(
                {"status": [f"Unsupported collaboration status '{status_filter}'."]}
            )
        qs = qs.filter(status=norm)
    if marketplace_only is not None:
        qs = qs.filter(is_open_marketplace=marketplace_only)
    if search and search.strip():
        q = search.strip()
        qs = qs.filter(
            Q(title__icontains=q)
            | Q(organization__name__icontains=q)
            | Q(organization__slug__icontains=q)
            | Q(incident__title__icontains=q)
        )
    return list(qs[:100])


# ---------------------------------------------------------------------------
# Organization-Side Support Consent Services
# ---------------------------------------------------------------------------


def list_org_support_sessions(
    *,
    organization: Organization,
    actor: User,
) -> list[SupportAccessSession]:
    """List support access requests targeting an organization for authorized org admins."""
    resolve_organization_permission(
        user=actor,
        slug=organization.slug,
        permission_code="organization.settings.manage",
    )
    _sync_expired_support_sessions(organization_id=organization.id)
    return list(
        SupportAccessSession.objects.select_related(
            "organization",
            "requested_by",
            "approved_by",
            "revoked_by",
        )
        .filter(organization=organization)
        .order_by("-created_at")
    )


def approve_org_support_session(
    *,
    organization: Organization,
    actor: User,
    session_id: uuid.UUID,
    duration_hours: int | None = None,
    correlation_id: str = "",
) -> SupportAccessSession:
    """Explicitly approve a requested support access session inside an operational org."""
    try:
        _, membership = resolve_organization_permission(
            user=actor,
            slug=organization.slug,
            permission_code="organization.settings.manage",
            require_operational=True,
        )
    except PermissionDenied as exc:
        _record_denied_if_active_member(
            organization=organization,
            actor=actor,
            action="support_session.approve_denied",
            target_type="support_access_session",
            target_id=session_id,
            exc=exc,
            correlation_id=correlation_id,
        )
        raise

    with transaction.atomic():
        Organization.objects.select_for_update().get(pk=organization.pk)
        session = (
            SupportAccessSession.objects.select_for_update(of=("self",), no_key=True)
            .select_related("organization", "requested_by", "approved_by", "revoked_by")
            .filter(organization=organization, pk=session_id)
            .first()
        )
        if session is None:
            raise Http404("Support access session not found.")
        if session.status != SupportAccessSession.Status.REQUESTED:
            raise ValidationError(
                {"status": [f"Only requested sessions can be approved (current: '{session.status}')."]}
            )

        effective_hours = duration_hours if duration_hours is not None else session.requested_duration_hours
        if effective_hours < 1 or effective_hours > 72:
            raise ValidationError({"duration_hours": ["Duration must be between 1 and 72 hours."]})

        now = timezone.now()
        session.status = SupportAccessSession.Status.ACTIVE
        session.approved_by = actor
        session.approved_by_membership = membership
        session.starts_at = now
        session.expires_at = now + timedelta(hours=effective_hours)
        session.save(
            update_fields=[
                "status",
                "approved_by",
                "approved_by_membership",
                "starts_at",
                "expires_at",
                "updated_at",
            ]
        )

        record_authorization_audit(
            organization=organization,
            actor=actor,
            action="support_session.approved",
            target_type="support_access_session",
            target_id=session.id,
            correlation_id=correlation_id,
            metadata={
                "requested_by": str(session.requested_by_id),
                "expires_at": session.expires_at.isoformat(),
                "duration_hours": effective_hours,
            },
        )
        return session


def deny_org_support_session(
    *,
    organization: Organization,
    actor: User,
    session_id: uuid.UUID,
    denial_reason: str = "",
    correlation_id: str = "",
) -> SupportAccessSession:
    """Deny a requested support access session inside an organization."""
    try:
        resolve_organization_permission(
            user=actor,
            slug=organization.slug,
            permission_code="organization.settings.manage",
            require_operational=True,
        )
    except PermissionDenied as exc:
        _record_denied_if_active_member(
            organization=organization,
            actor=actor,
            action="support_session.deny_denied",
            target_type="support_access_session",
            target_id=session_id,
            exc=exc,
            correlation_id=correlation_id,
        )
        raise

    with transaction.atomic():
        Organization.objects.select_for_update().get(pk=organization.pk)
        session = (
            SupportAccessSession.objects.select_for_update(of=("self",), no_key=True)
            .select_related("organization", "requested_by", "approved_by", "revoked_by")
            .filter(organization=organization, pk=session_id)
            .first()
        )
        if session is None:
            raise Http404("Support access session not found.")
        if session.status != SupportAccessSession.Status.REQUESTED:
            raise ValidationError(
                {"status": [f"Only requested sessions can be denied (current: '{session.status}')."]}
            )

        session.status = SupportAccessSession.Status.DENIED
        session.denial_reason = (denial_reason or "").strip()[:300]
        session.save(update_fields=["status", "denial_reason", "updated_at"])

        record_authorization_audit(
            organization=organization,
            actor=actor,
            action="support_session.denied",
            target_type="support_access_session",
            target_id=session.id,
            correlation_id=correlation_id,
            metadata={"denial_reason": session.denial_reason},
        )
        return session


def revoke_org_support_session(
    *,
    organization: Organization,
    actor: User,
    session_id: uuid.UUID,
    correlation_id: str = "",
) -> SupportAccessSession:
    """Allow organization admin to revoke an approved or active support session immediately."""
    try:
        resolve_organization_permission(
            user=actor,
            slug=organization.slug,
            permission_code="organization.settings.manage",
            require_operational=True,
        )
    except PermissionDenied as exc:
        _record_denied_if_active_member(
            organization=organization,
            actor=actor,
            action="support_session.revoke_denied",
            target_type="support_access_session",
            target_id=session_id,
            exc=exc,
            correlation_id=correlation_id,
        )
        raise

    _sync_expired_support_sessions(organization_id=organization.id, session_id=session_id)
    with transaction.atomic():
        Organization.objects.select_for_update().get(pk=organization.pk)
        session = (
            SupportAccessSession.objects.select_for_update(of=("self",), no_key=True)
            .select_related("organization", "requested_by", "approved_by", "revoked_by")
            .filter(organization=organization, pk=session_id)
            .first()
        )
        if session is None:
            raise Http404("Support access session not found.")
        if session.status not in {
            SupportAccessSession.Status.REQUESTED,
            SupportAccessSession.Status.APPROVED,
            SupportAccessSession.Status.ACTIVE,
        }:
            raise ValidationError(
                {"status": [f"Cannot revoke session in '{session.status}' status."]}
            )

        session.status = SupportAccessSession.Status.REVOKED
        session.revoked_at = timezone.now()
        session.revoked_by = actor
        session.save(update_fields=["status", "revoked_at", "revoked_by", "updated_at"])

        record_authorization_audit(
            organization=organization,
            actor=actor,
            action="support_session.revoked_by_organization",
            target_type="support_access_session",
            target_id=session.id,
            correlation_id=correlation_id,
            metadata={"revoked_at": session.revoked_at.isoformat()},
        )
        return session


def get_platform_observability(*, actor: User) -> dict[str, Any]:
    """Return real tenant-safe platform health, DB probe, API telemetry, and pipeline backlog metrics.

    Restricted strictly to verified Platform Administrators; exposes only aggregate counts
    and HTTP route-group latencies without customer telemetry payloads or PII.
    """
    _require_platform_admin(actor, permission_code="platform.organizations.manage")
    now = timezone.now()
    window_24h = now - timedelta(hours=24)

    db_status = "connected"
    db_latency_ms = 0.0
    applied_migrations = 0
    try:
        t0 = time.perf_counter()
        with connections["default"].cursor() as cursor:
            cursor.execute("SELECT 1")
            cursor.fetchone()
        db_latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        applied_migrations = MigrationRecorder.Migration.objects.count()
    except DatabaseError:
        db_status = "unavailable"

    telemetry_24h = RawTelemetryRecord.objects.filter(received_at__gte=window_24h)
    telemetry_counts = telemetry_24h.aggregate(
        total=Count("id"),
        processed=Count("id", filter=Q(processing_status=RawTelemetryRecord.ProcessingStatus.PROCESSED)),
        duplicate=Count("id", filter=Q(processing_status=RawTelemetryRecord.ProcessingStatus.DUPLICATE)),
        failed=Count("id", filter=Q(processing_status=RawTelemetryRecord.ProcessingStatus.FAILED)),
        retryable_failed=Count(
            "id",
            filter=Q(
                processing_status=RawTelemetryRecord.ProcessingStatus.FAILED,
                failure_reason_code__in=list(RETRYABLE_FAILURE_REASON_CODES),
            ),
        ),
    )

    integration_counts = ServiceIntegration.objects.aggregate(
        total=Count("id"),
        active=Count("id", filter=Q(status=ServiceIntegration.Status.ACTIVE)),
        error=Count("id", filter=Q(status=ServiceIntegration.Status.ERROR)),
    )

    overdue_grants = CollaborationAccessGrant.objects.filter(
        status=CollaborationAccessGrant.Status.ACTIVE,
        expires_at__lte=now,
    ).count()
    active_valid_grants = CollaborationAccessGrant.objects.filter(
        status=CollaborationAccessGrant.Status.ACTIVE,
        revoked_at__isnull=True,
        expires_at__gt=now,
    ).count()
    overdue_invitations = CollaborationRequest.objects.filter(
        status=CollaborationRequest.Status.REQUESTED,
        invitation_expires_at__isnull=False,
        invitation_expires_at__lte=now,
    ).count()
    overdue_support_sessions = SupportAccessSession.objects.filter(
        status__in=[SupportAccessSession.Status.APPROVED, SupportAccessSession.Status.ACTIVE],
        expires_at__isnull=False,
        expires_at__lte=now,
    ).count()

    denied_audits_24h = AuthorizationAuditLog.objects.filter(
        created_at__gte=window_24h,
        outcome=AuthorizationAuditLog.Outcome.DENIED,
    ).count()

    return {
        "generated_at": now.isoformat(),
        "database": {
            "status": db_status,
            "ping_latency_ms": db_latency_ms,
            "applied_migrations": applied_migrations,
        },
        "http_runtime": observability_collector.snapshot(),
        "telemetry_pipeline_24h": {
            "total_records": int(telemetry_counts["total"] or 0),
            "processed_records": int(telemetry_counts["processed"] or 0),
            "duplicate_records": int(telemetry_counts["duplicate"] or 0),
            "failed_records": int(telemetry_counts["failed"] or 0),
            "retryable_failed_records": int(telemetry_counts["retryable_failed"] or 0),
        },
        "integrations": {
            "total": int(integration_counts["total"] or 0),
            "active": int(integration_counts["active"] or 0),
            "error": int(integration_counts["error"] or 0),
        },
        "access_governance": {
            "active_collaboration_grants": active_valid_grants,
            "overdue_grants_pending_sweep": overdue_grants,
            "overdue_invitations_pending_sweep": overdue_invitations,
            "overdue_support_sessions_pending_sweep": overdue_support_sessions,
            "denied_authorization_events_24h": denied_audits_24h,
        },
    }

