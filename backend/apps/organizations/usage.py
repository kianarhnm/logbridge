"""Tenant-scoped Organization Usage Visibility & Governance telemetry aggregation services."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from django.db.models import Count, Q, Sum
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

    member_stats = OrganizationMembership.objects.filter(
        organization=organization
    ).aggregate(
        active_members=Count(
            "id", filter=Q(status=OrganizationMembership.Status.ACTIVE)
        ),
        suspended_members=Count(
            "id", filter=Q(status=OrganizationMembership.Status.SUSPENDED)
        ),
    )
    pending_invitations = OrganizationInvitation.objects.filter(
        organization=organization,
        status=OrganizationInvitation.Status.PENDING,
        expires_at__gt=now,
    ).count()
    departments = Department.objects.filter(organization=organization).count()
    teams = Team.objects.filter(organization=organization).count()
    custom_roles = Role.objects.filter(organization=organization, is_system=False).count()

    service_stats = Service.objects.filter(organization=organization).aggregate(
        active_services=Count(
            "id", filter=~Q(lifecycle_status=Service.LifecycleStatus.ARCHIVED)
        ),
        archived_services=Count(
            "id", filter=Q(lifecycle_status=Service.LifecycleStatus.ARCHIVED)
        ),
    )
    env_stats = Environment.objects.filter(
        service__organization=organization
    ).aggregate(
        total_environments=Count("id"),
        restricted_environments=Count("id", filter=Q(is_restricted=True)),
    )
    active_monitoring_modules = OrganizationModule.objects.filter(
        organization=organization,
        is_active=True,
    ).count()
    active_service_dependencies = ServiceDependency.objects.filter(
        source_service__organization=organization,
        target_service__organization=organization,
        status=ServiceDependency.Status.ACTIVE,
    ).count()
    integration_stats = ServiceIntegration.objects.filter(
        organization=organization
    ).aggregate(
        active_integrations=Count(
            "id", filter=Q(status=ServiceIntegration.Status.ACTIVE)
        ),
        failing_integrations=Count(
            "id", filter=Q(status=ServiceIntegration.Status.ERROR)
        ),
    )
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

    raw_stats = RawTelemetryRecord.objects.filter(
        organization=organization,
        received_at__gte=window_start,
    ).aggregate(
        raw_records_24h=Count("id", filter=Q(received_at__gte=last_24h)),
        raw_records_window=Count("id"),
        processed_records_window=Count(
            "id",
            filter=Q(processing_status=RawTelemetryRecord.ProcessingStatus.PROCESSED),
        ),
        duplicate_records_window=Count(
            "id",
            filter=Q(processing_status=RawTelemetryRecord.ProcessingStatus.DUPLICATE),
        ),
        failed_records_window=Count(
            "id",
            filter=Q(processing_status=RawTelemetryRecord.ProcessingStatus.FAILED),
        ),
        payload_bytes_24h=Coalesce(
            Sum("payload_bytes", filter=Q(received_at__gte=last_24h)), 0
        ),
        payload_bytes_window=Coalesce(Sum("payload_bytes"), 0),
    )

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
    alert_stats = Alert.objects.filter(organization=organization).aggregate(
        alerts_window=Count("id", filter=Q(last_detected_at__gte=window_start)),
        open_alerts=Count("id", filter=Q(status__in=Alert.ACTIVE_STATUSES)),
    )
    incident_stats = Incident.objects.filter(organization=organization).aggregate(
        open_incidents=Count("id", filter=Q(status__in=Incident.ACTIVE_STATUSES)),
        resolved_or_closed_incidents_window=Count(
            "id",
            filter=Q(
                status__in=[Incident.Status.RESOLVED, Incident.Status.CLOSED],
                updated_at__gte=window_start,
            ),
        ),
    )
    active_slos = ServiceLevelObjective.objects.filter(
        organization=organization,
        status=ServiceLevelObjective.Status.ACTIVE,
    ).count()

    collab_stats = CollaborationRequest.objects.filter(
        organization=organization
    ).aggregate(
        active_collaborations=Count(
            "id",
            filter=Q(
                status__in=[
                    CollaborationRequest.Status.REQUESTED,
                    CollaborationRequest.Status.ACCEPTED,
                    CollaborationRequest.Status.ACTIVE,
                ]
            ),
        ),
        completed_collaborations_window=Count(
            "id",
            filter=Q(
                status=CollaborationRequest.Status.COMPLETED,
                completed_at__gte=window_start,
            ),
        ),
    )
    grant_stats = CollaborationAccessGrant.objects.filter(
        organization=organization,
        status=CollaborationAccessGrant.Status.ACTIVE,
        revoked_at__isnull=True,
    ).aggregate(
        active_expert_grants=Count(
            "id",
            filter=Q(starts_at__lte=now, expires_at__gt=now),
        ),
        overdue_expert_grants=Count(
            "id",
            filter=Q(expires_at__lte=now),
        ),
    )
    approved_evidence_shares_window = EvidenceShare.objects.filter(
        organization=organization,
        approved_at__gte=window_start,
    ).count()
    kb_stats = KnowledgeArticle.objects.filter(
        organization=organization,
        status=KnowledgeArticle.Status.PUBLISHED,
    ).aggregate(
        published_knowledge_articles=Count("id"),
        public_knowledge_articles=Count(
            "id",
            filter=Q(visibility=KnowledgeArticle.Visibility.PUBLIC),
        ),
    )

    active_service_access_grants = (
        ServiceAccessGrant.objects.filter(
            service__organization=organization,
            organization_membership__organization=organization,
            revoked_at__isnull=True,
        )
        .filter(Q(expires_at__isnull=True) | Q(expires_at__gt=now))
        .count()
    )
    active_environment_access_grants = (
        EnvironmentAccessGrant.objects.filter(
            environment__service__organization=organization,
            organization_membership__organization=organization,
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
        audit_stats = org_audit_qs.filter(created_at__gte=window_start).aggregate(
            audit_events_24h=Count("id", filter=Q(created_at__gte=last_24h)),
            denied_events_24h=Count(
                "id",
                filter=Q(
                    outcome=AuthorizationAuditLog.Outcome.DENIED,
                    created_at__gte=last_24h,
                ),
            ),
            denied_events_window=Count(
                "id",
                filter=Q(outcome=AuthorizationAuditLog.Outcome.DENIED),
            ),
        )
        audit_events_24h = int(audit_stats["audit_events_24h"] or 0)
        denied_events_24h = int(audit_stats["denied_events_24h"] or 0)
        denied_events_window = int(audit_stats["denied_events_window"] or 0)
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
            )
            .only("id", "action", "target_type", "outcome", "correlation_id", "created_at")
            .order_by("-created_at")[:10]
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
            "active_members": int(member_stats["active_members"] or 0),
            "suspended_members": int(member_stats["suspended_members"] or 0),
            "pending_invitations": pending_invitations,
            "departments": departments,
            "teams": teams,
            "custom_roles": custom_roles,
        },
        "infrastructure": {
            "active_services": int(service_stats["active_services"] or 0),
            "archived_services": int(service_stats["archived_services"] or 0),
            "total_environments": int(env_stats["total_environments"] or 0),
            "restricted_environments": int(env_stats["restricted_environments"] or 0),
            "active_monitoring_modules": active_monitoring_modules,
            "active_service_dependencies": active_service_dependencies,
            "active_integrations": int(integration_stats["active_integrations"] or 0),
            "failing_integrations": int(integration_stats["failing_integrations"] or 0),
            "active_ingestion_credentials": active_webhook_creds + active_otlp_creds,
            "active_otlp_credentials": active_otlp_creds,
        },
        "telemetry_volume": {
            "raw_records_24h": int(raw_stats["raw_records_24h"] or 0),
            "raw_records_window": int(raw_stats["raw_records_window"] or 0),
            "processed_records_window": int(raw_stats["processed_records_window"] or 0),
            "duplicate_records_window": int(raw_stats["duplicate_records_window"] or 0),
            "failed_records_window": int(raw_stats["failed_records_window"] or 0),
            "payload_bytes_24h": int(raw_stats["payload_bytes_24h"] or 0),
            "payload_bytes_window": int(raw_stats["payload_bytes_window"] or 0),
            "log_events_window": log_events_window,
            "metric_series_total": metric_series_total,
            "metric_points_window": metric_points_window,
        },
        "operations": {
            "active_alert_rules": active_alert_rules,
            "alerts_window": int(alert_stats["alerts_window"] or 0),
            "open_alerts": int(alert_stats["open_alerts"] or 0),
            "open_incidents": int(incident_stats["open_incidents"] or 0),
            "resolved_or_closed_incidents_window": int(
                incident_stats["resolved_or_closed_incidents_window"] or 0
            ),
            "active_slos": active_slos,
        },
        "collaboration_and_knowledge": {
            "active_collaborations": int(collab_stats["active_collaborations"] or 0),
            "completed_collaborations_window": int(
                collab_stats["completed_collaborations_window"] or 0
            ),
            "active_expert_grants": int(grant_stats["active_expert_grants"] or 0),
            "overdue_expert_grants": int(grant_stats["overdue_expert_grants"] or 0),
            "approved_evidence_shares_window": approved_evidence_shares_window,
            "published_knowledge_articles": int(
                kb_stats["published_knowledge_articles"] or 0
            ),
            "public_knowledge_articles": int(
                kb_stats["public_knowledge_articles"] or 0
            ),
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
