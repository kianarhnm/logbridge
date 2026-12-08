"""Phase 2.3 comprehensive tests for Operational Intelligence & Incident Analytics."""

from __future__ import annotations

import csv
import io
from datetime import timedelta

import pytest
from django.contrib.auth import get_user_model
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.models import User as AccountUser
from apps.accounts.tokens import issue_token_pair_for_user
from apps.alerts.models import Alert, AlertRule
from apps.alerts.services import create_alert_rule
from apps.collaboration.models import CollaborationRequest, KnowledgeArticle
from apps.incidents.models import Incident, compute_incident_correlation_key
from apps.monitoring.services import (
    activate_organization_module,
    assign_service_monitoring_module,
)
from apps.organizations.models import Organization, OrganizationMembership
from apps.rbac.catalog import CanonicalModule
from apps.rbac.models import AuthorizationAuditLog
from apps.rbac.services import assign_role_to_membership, create_custom_role
from apps.services.models import Environment, Service
from apps.services.services import create_environment, create_service
from apps.telemetry.models import LogEvent

User = get_user_model()


def _create_verified_user(*, email: str, password: str = "AnalyticsPass!2026") -> AccountUser:
    return User.objects.create_user(
        email=email,
        password=password,
        account_status=AccountUser.AccountStatus.ACTIVE,
        is_email_verified=True,
        email_verified_at=timezone.now(),
    )


def _auth_client(user: AccountUser) -> APIClient:
    access_token, _, _ = issue_token_pair_for_user(user)
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {access_token}")
    return client


def _create_org(client: APIClient, *, name: str, slug: str) -> Organization:
    resp = client.post("/api/v1/organizations/", {"name": name, "slug": slug}, format="json")
    assert resp.status_code == 201
    return Organization.objects.get(slug=slug)


def _add_member(org: Organization, user: AccountUser) -> OrganizationMembership:
    return OrganizationMembership.objects.create(
        organization=org,
        user=user,
        status=OrganizationMembership.Status.ACTIVE,
        is_owner=False,
        joined_at=timezone.now(),
    )


@pytest.mark.django_db
def test_analytics_rbac_isolation_and_suspended_read_only() -> None:
    """Enforce analytics.view/analytics.export permissions, anti-enumeration 404, and suspended read-only."""
    owner = _create_verified_user(email="an.owner@example.com")
    analyst = _create_verified_user(email="an.analyst@example.com")
    incident_only = _create_verified_user(email="an.incviewer@example.com")
    outsider = _create_verified_user(email="an.outsider@example.com")

    owner_client = _auth_client(owner)
    org = _create_org(owner_client, name="Analytics Corp", slug="analytics-corp")
    analyst_mem = _add_member(org, analyst)
    inc_mem = _add_member(org, incident_only)

    # incident.view MUST NOT act as a substitute for analytics.view.
    inc_role = create_custom_role(
        organization=org,
        actor=owner,
        name="Incident Reader Only",
        permission_codes=["incident.view"],
    )
    assign_role_to_membership(
        organization=org,
        actor=owner,
        membership_id=inc_mem.id,
        role_id=inc_role.id,
    )

    analytics_role = create_custom_role(
        organization=org,
        actor=owner,
        name="Analytics Reader Only",
        permission_codes=["analytics.view"],
    )
    assign_role_to_membership(
        organization=org,
        actor=owner,
        membership_id=analyst_mem.id,
        role_id=analytics_role.id,
    )

    inc_client = _auth_client(incident_only)
    analyst_client = _auth_client(analyst)
    outsider_client = _auth_client(outsider)

    assert (
        inc_client.get("/api/v1/organizations/analytics-corp/analytics/overview/").status_code
        == 403
    )
    assert (
        outsider_client.get("/api/v1/organizations/analytics-corp/analytics/overview/").status_code
        == 404
    )

    # Custom role with analytics.view only -> 200 overview, 403 export.
    overview_resp = analyst_client.get("/api/v1/organizations/analytics-corp/analytics/overview/")
    assert overview_resp.status_code == 200
    assert overview_resp.json()["summary"]["total_incidents"] == 0
    assert overview_resp.json()["summary"]["mtta_seconds"] is None
    assert overview_resp.json()["summary"]["mttr_seconds"] is None

    assert (
        analyst_client.get("/api/v1/organizations/analytics-corp/analytics/export/").status_code
        == 403
    )

    # Suspended organization allows analytics.view for owner, blocks analytics.export.
    org.status = Organization.Status.SUSPENDED
    org.save(update_fields=["status", "updated_at"])
    assert (
        owner_client.get("/api/v1/organizations/analytics-corp/analytics/overview/").status_code
        == 200
    )
    assert (
        owner_client.get("/api/v1/organizations/analytics-corp/analytics/export/").status_code
        == 403
    )


@pytest.mark.django_db
def test_analytics_deterministic_metrics_breakdowns_patterns_and_export() -> None:
    """Verify MTTA/MTTR math, severity/status/6-module splits, top services, recurring patterns, and CSV export."""
    owner = _create_verified_user(email="metrics.owner@example.com")
    expert_user = _create_verified_user(email="metrics.expert@example.com")
    owner_client = _auth_client(owner)
    org = _create_org(owner_client, name="Metrics Org", slug="metrics-org")
    owner_mem = OrganizationMembership.objects.get(organization=org, user=owner)

    other_org = _create_org(_auth_client(expert_user), name="Other Org", slug="other-org")
    other_svc = create_service(
        organization=other_org,
        actor=expert_user,
        name="Other Service",
        slug="other-service",
    )

    svc_api = create_service(
        organization=org,
        actor=owner,
        name="Payments API",
        slug="payments-api",
        criticality=Service.Criticality.TIER_1_CRITICAL,
    )
    activate_organization_module(
        organization=org,
        actor=owner,
        module_code=CanonicalModule.SOFTWARE,
    )
    assign_service_monitoring_module(
        organization=org,
        service_id=svc_api.id,
        actor=owner,
        module_code=CanonicalModule.SOFTWARE,
    )
    svc_db = create_service(
        organization=org,
        actor=owner,
        name="Ledger DB",
        slug="ledger-db",
        criticality=Service.Criticality.TIER_1_CRITICAL,
    )
    env_prod = create_environment(
        organization=org,
        actor=owner,
        service_id=svc_api.id,
        name="Production",
        slug="production",
        environment_type=Environment.EnvironmentType.PRODUCTION,
    )

    now = timezone.now()
    rule = create_alert_rule(
        organization=org,
        actor=owner,
        service_id=svc_api.id,
        environment_id=env_prod.id,
        monitoring_module=CanonicalModule.SOFTWARE,
        name="Payments 5xx Spike",
        rule_type=AlertRule.RuleType.EVENT_MATCH,
        condition_config={"severity_in": ["critical"]},
        severity=LogEvent.Severity.CRITICAL,
    )
    alert = Alert.objects.create(
        organization=org,
        service=svc_api,
        environment=env_prod,
        rule=rule,
        monitoring_module=CanonicalModule.SOFTWARE,
        title="Payments 5xx alert",
        severity=LogEvent.Severity.CRITICAL,
        status=Alert.Status.OPEN,
        fingerprint="a" * 64,
        first_detected_at=now,
        last_detected_at=now,
        occurrence_count=3,
    )

    corr_key = compute_incident_correlation_key(
        organization_id=org.id,
        service_id=svc_api.id,
        environment_id=env_prod.id,
        rule_id=rule.id,
        monitoring_module=CanonicalModule.SOFTWARE,
        alert_fingerprint="a" * 64,
    )

    # 1) Resolved incident: MTTA = 300s (5m), MTTR = 1800s (30m)
    t0 = now - timedelta(days=2)
    inc1 = Incident.objects.create(
        organization=org,
        service=svc_api,
        environment=env_prod,
        monitoring_module=CanonicalModule.SOFTWARE,
        title="=Payments API 502 spike",
        severity=LogEvent.Severity.CRITICAL,
        status=Incident.Status.RESOLVED,
        source_alert=alert,
        source_rule=rule,
        correlation_key=corr_key,
        occurrence_count=3,
        first_detected_at=t0,
        last_alert_at=t0 + timedelta(minutes=5),
        acknowledged_at=t0 + timedelta(seconds=300),
        acknowledged_by=owner,
        acknowledged_by_membership=owner_mem,
        resolved_at=t0 + timedelta(seconds=1800),
        resolved_by=owner,
        resolved_by_membership=owner_mem,
        resolution_summary="Rolled back bad upstream timeout change.",
        created_by=owner,
        created_by_membership=owner_mem,
    )
    Incident.objects.filter(pk=inc1.pk).update(created_at=t0)

    # 2) Closed DB incident: MTTA = 600s, MTTR = 3600s -> avg MTTA=450s, avg MTTR=2700s
    t1 = now - timedelta(days=1)
    inc2 = Incident.objects.create(
        organization=org,
        service=svc_db,
        monitoring_module=CanonicalModule.DATABASE,
        title="Connection pool exhaustion",
        severity=LogEvent.Severity.ERROR,
        status=Incident.Status.CLOSED,
        occurrence_count=1,
        first_detected_at=t1,
        acknowledged_at=t1 + timedelta(seconds=600),
        acknowledged_by=owner,
        acknowledged_by_membership=owner_mem,
        resolved_at=t1 + timedelta(seconds=3600),
        resolved_by=owner,
        resolved_by_membership=owner_mem,
        resolution_summary="Increased pool max connections.",
        closed_at=t1 + timedelta(seconds=4200),
        closed_by=owner,
        closed_by_membership=owner_mem,
        created_by=owner,
        created_by_membership=owner_mem,
    )
    Incident.objects.filter(pk=inc2.pk).update(created_at=t1)

    # 3) Active critical incident on same correlation key (simulating recurrence after resolution)
    t2 = now - timedelta(hours=3)
    inc3 = Incident.objects.create(
        organization=org,
        service=svc_api,
        environment=env_prod,
        monitoring_module=CanonicalModule.SOFTWARE,
        title="=Payments API 502 spike",
        severity=LogEvent.Severity.CRITICAL,
        status=Incident.Status.OPEN,
        correlation_key=corr_key,
        occurrence_count=2,
        first_detected_at=t2,
        last_alert_at=t2 + timedelta(minutes=10),
        created_by=owner,
        created_by_membership=owner_mem,
    )
    Incident.objects.filter(pk=inc3.pk).update(created_at=t2)

    # Knowledge article linked to inc1 (1 of 2 resolved/closed incidents => 50% reuse)
    KnowledgeArticle.objects.create(
        organization=org,
        title="Resolve Upstream 502 Timeouts",
        problem_summary="Payments API returned 502 after timeout regression.",
        root_cause="Tightened upstream read timeout.",
        resolution_steps="Restore 10s read timeout and drain workers.",
        applicable_modules=[CanonicalModule.SOFTWARE],
        source_incident=inc1,
        visibility=KnowledgeArticle.Visibility.PRIVATE_ORGANIZATION,
        status=KnowledgeArticle.Status.APPROVED,
        created_by=owner,
        created_by_membership=owner_mem,
    )

    # Draft collaboration escalation
    CollaborationRequest.objects.create(
        organization=org,
        incident=inc3,
        requested_by=owner,
        requested_by_membership=owner_mem,
        title="Investigate recurring 502 bursts",
        problem_description="Need external proxy tuning specialist.",
        status=CollaborationRequest.Status.DRAFT,
    )

    resp = owner_client.get("/api/v1/organizations/metrics-org/analytics/overview/?range=30d")
    assert resp.status_code == 200
    data = resp.json()

    summary = data["summary"]
    assert summary["total_incidents"] == 3
    assert summary["active_incidents"] == 1
    assert summary["open_incidents"] == 1
    assert summary["resolved_incidents"] == 1
    assert summary["closed_incidents"] == 1
    assert summary["resolution_rate_pct"] == 66.7
    assert summary["mtta_seconds"] == 450.0
    assert summary["mttr_seconds"] == 2700.0
    assert summary["total_alert_occurrences"] == 6
    assert summary["active_alerts_count"] == 1
    assert summary["escalated_collaborations_count"] == 1
    assert summary["knowledge_articles_count"] == 1
    assert summary["knowledge_reuse_rate_pct"] == 50.0

    # All 6 canonical modules always present cleanly
    assert [m["module"] for m in data["by_module"]] == list(CanonicalModule.values)
    sw_mod = next(m for m in data["by_module"] if m["module"] == CanonicalModule.SOFTWARE)
    assert sw_mod["incident_count"] == 2
    assert sw_mod["active_count"] == 1
    assert sw_mod["resolved_count"] == 1
    assert sw_mod["avg_mttr_seconds"] == 1800.0

    assert data["top_services"][0]["service_slug"] == "payments-api"
    assert data["top_services"][0]["incident_count"] == 2
    assert data["recurring_patterns"][0]["incident_count"] == 2
    assert data["recurring_patterns"][0]["total_occurrences"] == 5
    assert any(i["code"] == "recurring_incident_pattern" for i in data["insights"])
    assert data["trend"]["bucket"] == "day"

    # Module filter narrows results cleanly
    db_resp = owner_client.get(
        "/api/v1/organizations/metrics-org/analytics/overview/?range=30d&monitoring_module=database"
    )
    assert db_resp.status_code == 200
    assert db_resp.json()["summary"]["total_incidents"] == 1
    assert db_resp.json()["summary"]["mttr_seconds"] == 3600.0

    # Cross-tenant service_id returns 404
    assert (
        owner_client.get(
            f"/api/v1/organizations/metrics-org/analytics/overview/?service_id={other_svc.id}"
        ).status_code
        == 404
    )

    # Validation: reversed or oversized range fails 400
    bad_since = (now - timedelta(days=400)).isoformat()
    bad_until = now.isoformat()
    assert (
        owner_client.get(
            f"/api/v1/organizations/metrics-org/analytics/overview/?since={bad_since}&until={bad_until}"
        ).status_code
        == 400
    )
    assert (
        owner_client.get(
            f"/api/v1/organizations/metrics-org/analytics/overview/?since={now.isoformat()}&until={(now - timedelta(days=2)).isoformat()}"
        ).status_code
        == 400
    )

    # Export CSV neutralizes leading '=' against formula injection and records audit log
    csv_resp = owner_client.get("/api/v1/organizations/metrics-org/analytics/export/?range=30d")
    assert csv_resp.status_code == 200
    assert "text/csv" in csv_resp["Content-Type"]
    parsed_rows = list(csv.reader(io.StringIO(csv_resp.content.decode("utf-8"))))
    trend_rows = [r for r in parsed_rows if r and r[0] == "trend"]
    assert len(trend_rows) == len(data["trend"]["series"])
    assert sum(int(r[3]) for r in trend_rows) == summary["total_incidents"]
    pattern_rows = [r for r in parsed_rows if r and r[0] == "recurring_patterns"]
    assert pattern_rows[0][1].startswith("'=")
    assert AuthorizationAuditLog.objects.filter(
        organization=org, action="analytics.exported"
    ).exists()

