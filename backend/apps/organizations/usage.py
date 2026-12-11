"""Tenant-scoped Organization Usage Visibility & Governance telemetry aggregation services."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from django.db.models import Q, Sum
from django.db.models.functions import Coalesce
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from apps.accounts.models import User
from apps.alerts.models import Alert, AlertRule
from apps.collaboration.models import (
    CollaborationAccessGrant,
    CollaborationRequest,
    EvidenceShare,
    KnowledgeArticle,
)
from apps.incidents.models import Incident
from apps.integrations.models import IntegrationCredential, ServiceIntegration
from apps.monitoring.models import OrganizationModule
from apps.organizations.models import (
    Department,
    Organization,
    OrganizationInvitation,
    OrganizationMembership,
    Team,
)
from apps.platform_admin.models import SupportAccessSession
from apps.rbac.engine import has_permission
from apps.rbac.models import (
    AuthorizationAuditLog,
    EnvironmentAccessGrant,
    Role,
    ServiceAccessGrant,
)
from apps.services.models import Environment, Service, ServiceDependency
from apps.slos.models import ServiceLevelObjective
from apps.telemetry.models import (
    IngestionCredential,
    LogEvent,
    MetricPoint,
    MetricSeries,
    RawTelemetryRecord,
)

ALLOWED_USAGE_WINDOW_DAYS: tuple[int, ...] = (7, 30, 90)
DEFAULT_USAGE_WINDOW_DAYS = 30


def parse_usage_window_days(raw_value: str | None) -> int:
    """Validate optional ?window_days query parameter strictly against supported presets."""
    if raw_value is None or not raw_value.strip():
        return DEFAULT_USAGE_WINDOW_DAYS
    cleaned = raw_value.strip()
    try:
        parsed = int(cleaned)
    except ValueError as exc:
        raise ValidationError(
            {"window_days": ["window_days must be one of: 7, 30, 90."]}
        ) from exc
    if parsed not in ALLOWED_USAGE_WINDOW_DAYS:
        raise ValidationError(
            {"window_days": ["window_days must be one of: 7, 30, 90."]}
        )
    return parsed


def get_organization_usage_summary(
    *,
    organization: Organization,
    actor: User,
    window_days: int = DEFAULT_USAGE_WINDOW_DAYS,
) -> dict[str, Any]:
    """Aggregate real tenant-scoped usage, telemetry, operations, and governance metrics.

    Security invariants:
    - All counts and byte totals are strictly scoped to `organization`.
    - Never returns raw telemetry payloads, secrets, tokens, or private user emails.
    - Authorization audit summary and recent denied actions are only populated when
      the caller holds `audit.view` inside `organization`.
    """
    now = timezone.now()
    last_24h = now - timedelta(hours=24)
    window_start = now - timedelta(days=window_days)

    active_members = OrganizationMembership.objects.filter(
        organization=organization,
        status=OrganizationMembership.Status.ACTIVE,
    ).count()
    suspended_members = OrganizationMembership.objects.filter(
        organization=organization,
        status=OrganizationMembership.Status.SUSPENDED,
    ).count()
    pending_invitations = OrganizationInvitation.objects.filter(
        organization=organization,
        status=OrganizationInvitation.Status.PENDING,
        expires_at__gt=now,
    ).count()
    departments = Department.objects.filter(organization=organization).count()
    teams = Team.objects.filter(organization=organization).count()
    custom_roles = Role.objects.filter(organization=organization, is_system=False).count()

    active_services = (
        Service.objects.filter(organization=organization)
        .exclude(lifecycle_status=Service.LifecycleStatus.ARCHIVED)
        .count()
    )
    archived_services = Service.objects.filter(
        organization=organization,
        lifecycle_status=Service.LifecycleStatus.ARCHIVED,
    ).count()
    total_environments = Environment.objects.filter(service__organization=organization).count()
    restricted_environments = Environment.objects.filter(
        service__organization=organization,
        is_restricted=True,
    ).count()
    active_monitoring_modules = OrganizationModule.objects.filter(
        organization=organization,
        is_active=True,
    ).count()
    active_service_dependencies = ServiceDependency.objects.filter(
        source_service__organization=organization,
        status=ServiceDependency.Status.ACTIVE,
    ).count()
    active_integrations = ServiceIntegration.objects.filter(
        organization=organization,
        status=ServiceIntegration.Status.ACTIVE,
    ).count()
    failing_integrations = ServiceIntegration.objects.filter(
        organization=organization,
        status=ServiceIntegration.Status.ERROR,
    ).count()
    active_webhook_creds = IngestionCredential.objects.filter(
        organization=organization,
        status=IngestionCredential.Status.ACTIVE,
        revoked_at__isnull=True,
    ).count()
    active_otlp_creds = (
        IntegrationCredential.objects.filter(
            organization=organization,
            status=IntegrationCredential.Status.ACTIVE,
            revoked_at__isnull=True,
        )
        .filter(Q(expires_at__isnull=True) | Q(expires_at__gt=now))
        .count()
    )

    raw_24h_stats = RawTelemetryRecord.objects.filter(
        organization=organization,
        received_at__gte=last_24h,
    ).aggregate(
        total=Coalesce(Sum("payload_bytes"), 0),
    )
    raw_window_stats = RawTelemetryRecord.objects.filter(
        organization=organization,
        received_at__gte=window_start,
    ).aggregate(
        payload_bytes=Coalesce(Sum("payload_bytes"), 0),
    )
    raw_records_24h = RawTelemetryRecord.objects.filter(
        organization=organization,
        received_at__gte=last_24h,
    ).count()
    raw_window_qs = RawTelemetryRecord.objects.filter(
        organization=organization,
        received_at__gte=window_start,
    )
    raw_records_window = raw_window_qs.count()
    processed_records_window = raw_window_qs.filter(
        processing_status=RawTelemetryRecord.ProcessingStatus.PROCESSED
    ).count()
    duplicate_records_window = raw_window_qs.filter(
        processing_status=RawTelemetryRecord.ProcessingStatus.DUPLICATE
    ).count()
    failed_records_window = raw_window_qs.filter(
        processing_status=RawTelemetryRecord.ProcessingStatus.FAILED
    ).count()

    log_events_window = LogEvent.objects.filter(
        organization=organization,
        received_at__gte=window_start,
    ).count()
    metric_series_total = MetricSeries.objects.filter(organization=organization).count()
    metric_points_window = MetricPoint.objects.filter(
        organization=organization,
        timestamp__gte=window_start,
    ).count()

    active_alert_rules = AlertRule.objects.filter(
        organization=organization,
        is_archived=False,
        is_enabled=True,
    ).count()
    alerts_window = Alert.objects.filter(
        organization=organization,
        last_detected_at__gte=window_start,
    ).count()
    open_alerts = Alert.objects.filter(
        organization=organization,
        status__in=Alert.ACTIVE_STATUSES,
    ).count()
    open_incidents = Incident.objects.filter(
        organization=organization,
        status__in=Incident.ACTIVE_STATUSES,
    ).count()
    resolved_or_closed_incidents_window = Incident.objects.filter(
        organization=organization,
        status__in=[Incident.Status.RESOLVED, Incident.Status.CLOSED],
        updated_at__gte=window_start,
    ).count()
    active_slos = ServiceLevelObjective.objects.filter(
        organization=organization,
        status=ServiceLevelObjective.Status.ACTIVE,
    ).count()

    active_collaborations = CollaborationRequest.objects.filter(
        organization=organization,
        status__in=[
            CollaborationRequest.Status.REQUESTED,
            CollaborationRequest.Status.ACCEPTED,
            CollaborationRequest.Status.ACTIVE,
        ],
    ).count()
    completed_collaborations_window = CollaborationRequest.objects.filter(
        organization=organization,
        status=CollaborationRequest.Status.COMPLETED,
        completed_at__gte=window_start,
    ).count()
    active_expert_grants = CollaborationAccessGrant.objects.filter(
        organization=organization,
        status=CollaborationAccessGrant.Status.ACTIVE,
        revoked_at__isnull=True,
        expires_at__gt=now,
    ).count()
    overdue_expert_grants = CollaborationAccessGrant.objects.filter(
        organization=organization,
        status=CollaborationAccessGrant.Status.ACTIVE,
        expires_at__lte=now,
    ).count()
    approved_evidence_shares_window = EvidenceShare.objects.filter(
        organization=organization,
        approved_at__gte=window_start,
    ).count()
    published_knowledge_articles = KnowledgeArticle.objects.filter(
        organization=organization,
        status=KnowledgeArticle.Status.PUBLISHED,
    ).count()
    public_knowledge_articles = KnowledgeArticle.objects.filter(
        organization=organization,
        status=KnowledgeArticle.Status.PUBLISHED,
        visibility=KnowledgeArticle.Visibility.PUBLIC,
    ).count()

    active_service_access_grants = (
        ServiceAccessGrant.objects.filter(
            service__organization=organization,
            revoked_at__isnull=True,
        )
        .filter(Q(expires_at__isnull=True) | Q(expires_at__gt=now))
        .count()
    )
    active_environment_access_grants = (
        EnvironmentAccessGrant.objects.filter(
            environment__service__organization=organization,
            revoked_at__isnull=True,
        )
        .filter(Q(expires_at__isnull=True) | Q(expires_at__gt=now))
        .count()
    )
    active_support_sessions = (
        SupportAccessSession.objects.filter(
            organization=organization,
            status=SupportAccessSession.Status.ACTIVE,
            revoked_at__isnull=True,
        )
        .filter(Q(expires_at__isnull=True) | Q(expires_at__gt=now))
        .count()
    )

    can_view_audit = has_permission(actor, "audit.view", organization)
    audit_events_24h: int | None = None
    denied_events_24h: int | None = None
    denied_events_window: int | None = None
    recent_denied_actions: list[dict[str, Any]] = []

    if can_view_audit:
        org_audit_qs = AuthorizationAuditLog.objects.filter(organization=organization)
        audit_events_24h = org_audit_qs.filter(created_at__gte=last_24h).count()
        denied_events_24h = org_audit_qs.filter(
            outcome=AuthorizationAuditLog.Outcome.DENIED,
            created_at__gte=last_24h,
        ).count()
        denied_events_window = org_audit_qs.filter(
            outcome=AuthorizationAuditLog.Outcome.DENIED,
            created_at__gte=window_start,
        ).count()
        recent_denied_actions = [
            {
                "id": str(row.id),
                "action": row.action,
                "target_type": row.target_type,
                "outcome": row.outcome,
                "correlation_id": row.correlation_id,
                "created_at": row.created_at.isoformat(),
            }
            for row in org_audit_qs.filter(
                outcome=AuthorizationAuditLog.Outcome.DENIED
            ).order_by("-created_at")[:10]
        ]

    return {
        "generated_at": now.isoformat(),
        "window_days": window_days,
        "organization": {
            "id": str(organization.id),
            "slug": organization.slug,
            "name": organization.name,
            "status": organization.status,
            "is_operational": organization.is_operational,
        },
        "workspace": {
            "active_members": active_members,
            "suspended_members": suspended_members,
            "pending_invitations": pending_invitations,
            "departments": departments,
            "teams": teams,
            "custom_roles": custom_roles,
        },
        "infrastructure": {
            "active_services": active_services,
            "archived_services": archived_services,
            "total_environments": total_environments,
            "restricted_environments": restricted_environments,
            "active_monitoring_modules": active_monitoring_modules,
            "active_service_dependencies": active_service_dependencies,
            "active_integrations": active_integrations,
            "failing_integrations": failing_integrations,
            "active_ingestion_credentials": active_webhook_creds + active_otlp_creds,
        },
        "telemetry_volume": {
            "raw_records_24h": raw_records_24h,
            "raw_records_window": raw_records_window,
            "processed_records_window": processed_records_window,
            "duplicate_records_window": duplicate_records_window,
            "failed_records_window": failed_records_window,
            "payload_bytes_24h": int(raw_24h_stats["total"] or 0),
            "payload_bytes_window": int(raw_window_stats["payload_bytes"] or 0),
            "log_events_window": log_events_window,
            "metric_series_total": metric_series_total,
            "metric_points_window": metric_points_window,
        },
        "operations": {
            "active_alert_rules": active_alert_rules,
            "alerts_window": alerts_window,
            "open_alerts": open_alerts,
            "open_incidents": open_incidents,
            "resolved_or_closed_incidents_window": resolved_or_closed_incidents_window,
            "active_slos": active_slos,
        },
        "collaboration_and_knowledge": {
            "active_collaborations": active_collaborations,
            "completed_collaborations_window": completed_collaborations_window,
            "active_expert_grants": active_expert_grants,
            "overdue_expert_grants": overdue_expert_grants,
            "approved_evidence_shares_window": approved_evidence_shares_window,
            "published_knowledge_articles": published_knowledge_articles,
            "public_knowledge_articles": public_knowledge_articles,
        },
        "governance_and_audit": {
            "active_service_access_grants": active_service_access_grants,
            "active_environment_access_grants": active_environment_access_grants,
            "active_support_sessions": active_support_sessions,
            "audit_access_granted": can_view_audit,
            "audit_events_24h": audit_events_24h,
            "denied_events_24h": denied_events_24h,
            "denied_events_window": denied_events_window,
            "recent_denied_actions": recent_denied_actions,
        },
    }
