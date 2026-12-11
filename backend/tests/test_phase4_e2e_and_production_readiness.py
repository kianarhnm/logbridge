"""Phase 4 End-to-End Cross-Phase Integration & Production-Readiness Backend Tests.

Covers all 8 required end-to-end scenarios plus Phase 4 security, reliability, and observability invariants:
1. Normal incident resolved internally without external collaboration (Monitoring -> Alert -> Incident -> Close).
2. End-to-end external expert collaboration lifecycle (RCA -> Request -> Matching -> Evidence Share -> Accept -> Resolve -> Complete -> KB).
3. Incident with zero qualified experts returning honest empty explanation + zero auto-grants.
4. Expert rejecting invitation + organization re-selecting a replacement expert.
5. Restricted environment isolation + evidence sanitization + missing/unverified skill governance.
6. Closing an incident automatically terminating active collaborations & revoking grants (and reopen NOT resurrecting grants), plus sweep_expired_access CLI command.
7. Repeated / correlated alerts converging onto one active incident + post-close regression opening a new incident.
8. Service dependency 3-tier cascade RCA + RequestObservabilityMiddleware headers + PlatformObservabilityView RBAC & metrics.
"""

from __future__ import annotations

import json
import uuid
from datetime import timedelta

import pytest
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.models import User as AccountUser
from apps.accounts.tokens import issue_token_pair_for_user
from apps.alerts.models import AlertRule
from apps.alerts.services import create_alert_rule
from apps.collaboration.models import (
    CollaborationAccessGrant,
    CollaborationMessage,
    CollaborationRequest,
    ExpertProfile,
    KnowledgeArticle,
)
from apps.core.observability import observability_collector
from apps.incidents.models import Incident, IncidentTimelineEvent
from apps.incidents.services import create_incident, reopen_incident
from apps.monitoring.services import activate_organization_module, assign_service_monitoring_module
from apps.organizations.models import Organization, OrganizationMembership
from apps.platform_admin.models import SupportAccessSession
from apps.rbac.catalog import CanonicalModule, ScopeType
from apps.rbac.models import AuthorizationAuditLog
from apps.rbac.resource_grant_services import grant_environment_access, grant_service_access
from apps.rbac.services import (
    assign_role_to_membership,
    create_custom_role,
    sync_permission_catalog,
)
from apps.services.models import Environment, ServiceDependency
from apps.services.services import create_environment, create_service, create_service_dependency
from apps.telemetry.models import LogEvent
from apps.telemetry.services import create_ingestion_credential

User = get_user_model()


def _verified_user(*, email: str, is_superuser: bool = False) -> AccountUser:
    return User.objects.create_user(
        email=email,
        password="StrongPhase4Pass!2026",
        account_status=AccountUser.AccountStatus.ACTIVE,
        is_email_verified=True,
        email_verified_at=timezone.now(),
        is_superuser=is_superuser,
        is_staff=is_superuser,
    )


def _auth_client(user: AccountUser) -> APIClient:
    access, _, _ = issue_token_pair_for_user(user)
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {access}")
    return client


def _format_unexpected_response(resp) -> str:
    headers = getattr(resp, "headers", None)
    content_type = headers.get("Content-Type", "") if headers is not None else resp.get("Content-Type", "")
    if hasattr(resp, "data"):
        body = repr(resp.data)
    else:
        raw_content = getattr(resp, "content", b"")
        if isinstance(raw_content, bytes):
            body = raw_content.decode("utf-8", errors="replace")[:500]
        else:
            body = str(raw_content)[:500]
    return f"status={resp.status_code}, content_type={content_type!r}, body={body}"


def _ingest_webhook_event(
    *,
    key_id: str,
    raw_secret: str,
    event_type: str,
    severity: str,
    message: str,
    occurred_at_iso: str,
    attributes: dict | None = None,
) -> dict:
    client = APIClient()
    resp = client.post(
        "/api/v1/telemetry/webhooks/generic/",
        {
            "event_type": event_type,
            "severity": severity,
            "message": message,
            "occurred_at": occurred_at_iso,
            "attributes": attributes or {},
        },
        format="json",
        HTTP_AUTHORIZATION=f"Bearer {key_id}.{raw_secret}",
    )
    assert resp.status_code in (200, 201, 202), _format_unexpected_response(resp)
    return resp.data if hasattr(resp, "data") else resp.json()


def _setup_three_tier_org(*, prefix: str):
    sync_permission_catalog()
    admin = _verified_user(email=f"{prefix}.admin@logbridge.dev", is_superuser=True)
    admin_client = _auth_client(admin)

    owner = _verified_user(email=f"{prefix}.owner@meridian.dev")
    owner_client = _auth_client(owner)
    org_resp = owner_client.post(
        "/api/v1/organizations/",
        {"name": f"Meridian Systems {prefix}", "slug": f"{prefix}-meridian"},
        format="json",
    )
    assert org_resp.status_code == 201
    org = Organization.objects.get(slug=f"{prefix}-meridian")

    activate_organization_module(organization=org, actor=owner, module_code=CanonicalModule.SOFTWARE)
    activate_organization_module(organization=org, actor=owner, module_code=CanonicalModule.DATABASE)

    edge_svc = create_service(
        organization=org,
        actor=owner,
        name="Edge Gateway",
        slug="edge-gateway",
        service_type="api",
    )
    api_svc = create_service(
        organization=org,
        actor=owner,
        name="Billing API",
        slug="billing-api",
        service_type="application",
    )
    db_svc = create_service(
        organization=org,
        actor=owner,
        name="Ledger PostgreSQL",
        slug="ledger-postgres",
        service_type="database",
    )
    for svc in (edge_svc, api_svc, db_svc):
        assign_service_monitoring_module(
            organization=org,
            service_id=svc.id,
            actor=owner,
            module_code=CanonicalModule.SOFTWARE,
        )
    assign_service_monitoring_module(
        organization=org,
        service_id=db_svc.id,
        actor=owner,
        module_code=CanonicalModule.DATABASE,
    )

    create_service_dependency(
        organization=org,
        actor=owner,
        source_service_id=edge_svc.id,
        target_service_id=api_svc.id,
        dependency_type=ServiceDependency.DependencyType.HARD,
        protocol=ServiceDependency.Protocol.HTTP,
    )
    create_service_dependency(
        organization=org,
        actor=owner,
        source_service_id=api_svc.id,
        target_service_id=db_svc.id,
        dependency_type=ServiceDependency.DependencyType.HARD,
        protocol=ServiceDependency.Protocol.SQL,
    )

    edge_staging = create_environment(
        organization=org,
        actor=owner,
        service_id=edge_svc.id,
        name="Staging",
        slug="staging",
        environment_type=Environment.EnvironmentType.STAGING,
    )
    api_staging = create_environment(
        organization=org,
        actor=owner,
        service_id=api_svc.id,
        name="Staging",
        slug="staging",
        environment_type=Environment.EnvironmentType.STAGING,
    )
    api_prod = create_environment(
        organization=org,
        actor=owner,
        service_id=api_svc.id,
        name="Production",
        slug="production",
        environment_type=Environment.EnvironmentType.PRODUCTION,
        is_restricted=True,
    )
    db_staging = create_environment(
        organization=org,
        actor=owner,
        service_id=db_svc.id,
        name="Staging",
        slug="staging",
        environment_type=Environment.EnvironmentType.STAGING,
    )

    return {
        "admin": admin,
        "admin_client": admin_client,
        "owner": owner,
        "owner_client": owner_client,
        "org": org,
        "edge_svc": edge_svc,
        "api_svc": api_svc,
        "db_svc": db_svc,
        "edge_staging": edge_staging,
        "api_staging": api_staging,
        "api_prod": api_prod,
        "db_staging": db_staging,
    }


@pytest.mark.django_db
class TestPhase4EndToEndAndProductionReadiness:
    def test_scenario_1_and_7_monitoring_alert_correlation_internal_resolution_and_reopen_safety(
        self,
    ):
        stack = _setup_three_tier_org(prefix="p4s1")
        org = stack["org"]
        owner = stack["owner"]
        owner_client = stack["owner_client"]
        api_svc = stack["api_svc"]
        api_staging = stack["api_staging"]

        cred, raw_secret = create_ingestion_credential(
            organization=org,
            actor=owner,
            service_id=api_svc.id,
            environment_id=api_staging.id,
            name="billing-staging-webhook",
        )
        create_alert_rule(
            organization=org,
            actor=owner,
            service_id=api_svc.id,
            environment_id=api_staging.id,
            name="Billing 5xx Spike",
            monitoring_module=CanonicalModule.SOFTWARE,
            rule_type=AlertRule.RuleType.EVENT_MATCH,
            condition_config={
                "event_type": "BILLING_TIMEOUT",
                "severity_in": [LogEvent.Severity.ERROR, LogEvent.Severity.CRITICAL],
            },
            severity=LogEvent.Severity.ERROR,
            cooldown_seconds=0,
        )

        now = timezone.now()
        _ingest_webhook_event(
            key_id=cred.key_id,
            raw_secret=raw_secret,
            event_type="BILLING_TIMEOUT",
            severity="error",
            message="Initial upstream SQL pool timeout",
            occurred_at_iso=(now - timedelta(seconds=20)).isoformat(),
            attributes={"trace_id": "trace-p4-1", "http_status": 504},
        )
        _ingest_webhook_event(
            key_id=cred.key_id,
            raw_secret=raw_secret,
            event_type="BILLING_TIMEOUT",
            severity="critical",
            message="Repeated upstream SQL pool timeout",
            occurred_at_iso=(now - timedelta(seconds=5)).isoformat(),
            attributes={"trace_id": "trace-p4-1", "http_status": 504},
        )

        incidents = list(Incident.objects.filter(organization=org, service=api_svc))
        assert len(incidents) == 1
        inc = incidents[0]
        assert inc.occurrence_count >= 2
        assert inc.severity == LogEvent.Severity.CRITICAL

        # Internal lifecycle without external collaboration
        assert (
            owner_client.post(
                f"/api/v1/organizations/{org.slug}/incidents/{inc.id}/acknowledge/",
                {},
                format="json",
            ).status_code
            == 200
        )
        assert (
            owner_client.post(
                f"/api/v1/organizations/{org.slug}/incidents/{inc.id}/investigate/",
                {},
                format="json",
            ).status_code
            == 200
        )
        assert (
            owner_client.post(
                f"/api/v1/organizations/{org.slug}/incidents/{inc.id}/resolve/",
                {"resolution_summary": "Increased timeout threshold and recycled connection pool."},
                format="json",
            ).status_code
            == 200
        )
        assert (
            owner_client.post(
                f"/api/v1/organizations/{org.slug}/incidents/{inc.id}/close/",
                {"note": "Confirmed healthy post-deploy."},
                format="json",
            ).status_code
            == 200
        )
        assert CollaborationRequest.objects.filter(incident=inc).count() == 0

        # New alert after closure opens a distinct second incident rather than mutating closed history
        _ingest_webhook_event(
            key_id=cred.key_id,
            raw_secret=raw_secret,
            event_type="BILLING_TIMEOUT",
            severity="error",
            message="Post-close regression event",
            occurred_at_iso=timezone.now().isoformat(),
            attributes={"trace_id": "trace-p4-2", "http_status": 504},
        )
        assert Incident.objects.filter(organization=org, service=api_svc).count() == 2

    def test_scenario_8_and_3_and_4_and_5_and_6_cascade_rca_matching_close_revocation_and_sweep(
        self,
    ):
        prefix = f"p4cascade-{uuid.uuid4().hex[:8]}"
        stack = _setup_three_tier_org(prefix=prefix)
        org = stack["org"]
        owner = stack["owner"]
        owner_client = stack["owner_client"]
        admin_client = stack["admin_client"]
        edge_svc = stack["edge_svc"]
        api_svc = stack["api_svc"]
        db_svc = stack["db_svc"]
        edge_staging = stack["edge_staging"]
        api_staging = stack["api_staging"]
        api_prod = stack["api_prod"]
        db_staging = stack["db_staging"]

        # Create upstream DB failure + downstream API & Edge failures
        now = timezone.now()
        db_cred, db_secret = create_ingestion_credential(
            organization=org,
            actor=owner,
            service_id=db_svc.id,
            environment_id=db_staging.id,
            name="db-staging-hook",
        )
        api_cred, api_secret = create_ingestion_credential(
            organization=org,
            actor=owner,
            service_id=api_svc.id,
            environment_id=api_staging.id,
            name="api-staging-hook",
        )
        create_alert_rule(
            organization=org,
            actor=owner,
            service_id=db_svc.id,
            environment_id=db_staging.id,
            name="DB Lock Contention",
            monitoring_module=CanonicalModule.SOFTWARE,
            rule_type=AlertRule.RuleType.EVENT_MATCH,
            condition_config={"event_type": "DB_LOCK_TIMEOUT"},
            severity=LogEvent.Severity.CRITICAL,
            cooldown_seconds=0,
        )
        create_alert_rule(
            organization=org,
            actor=owner,
            service_id=api_svc.id,
            environment_id=api_staging.id,
            name="API Upstream Error",
            monitoring_module=CanonicalModule.SOFTWARE,
            rule_type=AlertRule.RuleType.EVENT_MATCH,
            condition_config={"event_type": "API_UPSTREAM_FAIL"},
            severity=LogEvent.Severity.ERROR,
            cooldown_seconds=0,
        )

        # Trigger DB alert first (T - 90s), then Billing API alert (T - 30s)
        _ingest_webhook_event(
            key_id=db_cred.key_id,
            raw_secret=db_secret,
            event_type="DB_LOCK_TIMEOUT",
            severity="critical",
            message="Deadlock and lock timeout on ledger table Authorization: Bearer secret_db_tok_123",
            occurred_at_iso=(now - timedelta(seconds=90)).isoformat(),
            attributes={"db_password": "ShouldBeRedacted99", "trace_id": "cascade-tr-1"},
        )
        _ingest_webhook_event(
            key_id=api_cred.key_id,
            raw_secret=api_secret,
            event_type="API_UPSTREAM_FAIL",
            severity="error",
            message="Billing API failed waiting on ledger-postgres Authorization: Bearer api_secret_tok_999",
            occurred_at_iso=(now - timedelta(seconds=30)).isoformat(),
            attributes={"api_password": "RedactedApiPass77", "trace_id": "cascade-tr-1"},
        )

        api_incident = Incident.objects.get(organization=org, service=api_svc)
        rca_resp = owner_client.get(
            f"/api/v1/organizations/{org.slug}/incidents/{api_incident.id}/correlation/"
        )
        assert rca_resp.status_code == 200
        candidate_slugs = [c["service_slug"] for c in rca_resp.data["candidates"]]
        assert "ledger-postgres" in candidate_slugs
        assert edge_staging.id is not None

        impact_resp = owner_client.get(
            f"/api/v1/organizations/{org.slug}/dependencies/impact-analysis/?service_id={db_svc.id}"
        )
        assert impact_resp.status_code == 200
        downstream_slugs = {
            item["service_slug"] for item in impact_resp.data["inferred_potential_downstream"]
        }
        assert edge_svc.slug in downstream_slugs

        # Scenario 3: 0 matching experts for niche requirement -> honest empty state, 0 grants
        no_match = owner_client.post(
            f"/api/v1/organizations/{org.slug}/incidents/{api_incident.id}/match-experts/",
            {"required_skill_slugs": ["quantum-fpga"], "minimum_experience_years": 15},
            format="json",
        )
        assert no_match.status_code == 200
        assert no_match.data["has_matches"] is False
        assert no_match.data["results"] == []
        assert CollaborationAccessGrant.objects.count() == 0

        # Scenario 5: Restricted environment isolation
        prod_inc = create_incident(
            organization=org,
            actor=owner,
            service_id=api_svc.id,
            environment_id=api_prod.id,
            monitoring_module=CanonicalModule.SOFTWARE,
            title="Restricted Prod Billing Failure",
            description="Production restricted incident",
            severity="critical",
        )
        staging_user = _verified_user(email=f"{prefix}.staging@meridian.dev")
        staging_mem = OrganizationMembership.objects.create(
            organization=org,
            user=staging_user,
            status=OrganizationMembership.Status.ACTIVE,
            is_owner=False,
            joined_at=timezone.now(),
        )
        role = create_custom_role(
            organization=org,
            actor=owner,
            name="Staging Responder",
            slug="staging-responder",
            scope_type=ScopeType.ORGANIZATION,
            permission_codes=[
                "organization.view",
                "incident.view",
                "incident.resolve",
                "incident.close",
                "expert_request.view",
                "expert_request.create",
                "expert_request.manage",
                "knowledge.view",
            ],
        )
        assign_role_to_membership(
            organization=org,
            actor=owner,
            membership_id=staging_mem.id,
            role_id=role.id,
        )
        grant_service_access(
            organization=org,
            actor=owner,
            service_id=api_svc.id,
            organization_membership_id=staging_mem.id,
        )
        grant_environment_access(
            organization=org,
            actor=owner,
            environment_id=api_staging.id,
            organization_membership_id=staging_mem.id,
        )
        staging_client = _auth_client(staging_user)
        assert (
            staging_client.get(
                f"/api/v1/organizations/{org.slug}/incidents/{prod_inc.id}/correlation/"
            ).status_code
            == 403
        )

        # Register Expert 1 (self-verified ignored) and Expert 2 (admin verified)
        e1 = _verified_user(email=f"{prefix}.exp1@expert.dev")
        e1_client = _auth_client(e1)
        e1_reg = e1_client.post(
            "/api/v1/expert/profile/",
            {
                "headline": "Self-Declared Postgres Specialist",
                "availability_status": "available",
                "years_of_experience": 6,
                "specialty_modules": [CanonicalModule.DATABASE],
                "service_domains": ["billing-api", "ledger-postgres"],
                "skill_qualifications": [{"slug": "postgresql", "years_experience": 6, "is_verified": True}],
            },
            format="json",
        )
        assert e1_reg.status_code == 201
        assert e1_reg.data["expert_profile"]["skill_qualifications"][0]["is_verified"] is False
        exp1 = ExpertProfile.objects.get(user=e1)

        e2 = _verified_user(email=f"{prefix}.exp2@expert.dev")
        e2_client = _auth_client(e2)
        assert (
            e2_client.post(
                "/api/v1/expert/profile/",
                {
                    "headline": "Verified Postgres & Incident SRE",
                    "availability_status": "available",
                    "years_of_experience": 10,
                    "specialty_modules": [CanonicalModule.SOFTWARE, CanonicalModule.DATABASE],
                    "service_domains": ["billing-api", "ledger-postgres"],
                    "skill_qualifications": [{"slug": "postgresql", "years_experience": 10}],
                },
                format="json",
            ).status_code
            == 201
        )
        exp2 = ExpertProfile.objects.get(user=e2)
        assert (
            admin_client.post(
                f"/api/v1/platform/experts/{exp2.id}/verify-skills/",
                {"verified_skill_slugs": ["postgresql"]},
                format="json",
            ).status_code
            == 200
        )

        # Scenario 4 & 2: Invite Exp 1 -> Rejects -> Re-select Exp 2 -> Accepts -> Sanitized Evidence -> Close revokes grant
        c_resp = owner_client.post(
            f"/api/v1/organizations/{org.slug}/collaborations/",
            {
                "incident_id": str(api_incident.id),
                "title": "PostgreSQL Lock Cascade Investigation",
                "problem_description": "Analyze billing-api lock chain with sanitized snapshot.",
                "required_skill_slugs": ["postgresql"],
            },
            format="json",
        )
        assert c_resp.status_code == 201
        collab_id = c_resp.data["collaboration"]["id"]

        assert (
            owner_client.post(
                f"/api/v1/organizations/{org.slug}/collaborations/{collab_id}/invite/",
                {"selected_expert_id": str(exp1.id)},
                format="json",
            ).status_code
            == 200
        )
        assert (
            e1_client.post(
                f"/api/v1/expert/collaborations/{collab_id}/reject/",
                {"reason": "Schedule conflict"},
                format="json",
            ).status_code
            == 200
        )
        assert (
            owner_client.post(
                f"/api/v1/organizations/{org.slug}/collaborations/{collab_id}/invite/",
                {"selected_expert_id": str(exp2.id)},
                format="json",
            ).status_code
            == 200
        )

        accept_resp = e2_client.post(
            f"/api/v1/expert/collaborations/{collab_id}/accept/",
            {},
            format="json",
        )
        assert accept_resp.status_code == 200
        grant_id = accept_resp.data["grant"]["id"]

        assert (
            owner_client.post(
                f"/api/v1/organizations/{org.slug}/collaborations/{collab_id}/evidence-shares/",
                {"shared_scope": {"categories": ["incident_summary", "alerts", "log_events", "service_health"]}},
                format="json",
            ).status_code
            == 201
        )
        ev_resp = e2_client.get(f"/api/v1/expert/collaborations/{collab_id}/evidence/")
        assert ev_resp.status_code == 200
        ev_text = json.dumps(ev_resp.data["evidence_share"]["shared_payload"])
        assert "RedactedApiPass77" not in ev_text
        assert "api_secret_tok_999" not in ev_text
        assert "ShouldBeRedacted99" not in ev_text
        assert "secret_db_tok_123" not in ev_text

        assert (
            e2_client.post(
                f"/api/v1/expert/collaborations/{collab_id}/messages/",
                {"content": "Verified ledger lock chain causing billing-api pool saturation.", "message_type": "finding"},
                format="json",
            ).status_code
            == 201
        )
        assert CollaborationMessage.objects.filter(collaboration_request_id=collab_id).exists()

        assert (
            e2_client.post(
                f"/api/v1/expert/collaborations/{collab_id}/submit-resolution/",
                {
                    "proposed_resolution_summary": "Killed blocking lock session and tuned isolation.",
                    "proposed_root_cause": "Long-running lock on ledger-postgres exhausted billing-api connections.",
                    "proposed_remediation_steps": "1. Terminate blocking transaction.\n2. Cap statement timeout.",
                },
                format="json",
            ).status_code
            == 200
        )
        assert (
            owner_client.post(
                f"/api/v1/organizations/{org.slug}/collaborations/{collab_id}/review-resolution/",
                {"decision": "approve", "comment": "Validated mitigation in staging."},
                format="json",
            ).status_code
            == 200
        )

        # Resolve then CLOSE incident -> must atomically revoke grant and complete collaboration
        assert (
            owner_client.post(
                f"/api/v1/organizations/{org.slug}/incidents/{api_incident.id}/resolve/",
                {"resolution_summary": "Killed blocking lock session and tuned isolation."},
                format="json",
            ).status_code
            == 200
        )
        assert (
            owner_client.post(
                f"/api/v1/organizations/{org.slug}/incidents/{api_incident.id}/close/",
                {"note": "Verified stable."},
                format="json",
            ).status_code
            == 200
        )

        grant_obj = CollaborationAccessGrant.objects.get(pk=grant_id)
        collab_obj = CollaborationRequest.objects.get(pk=collab_id)
        assert grant_obj.status == CollaborationAccessGrant.Status.REVOKED
        assert grant_obj.revocation_reason == "Incident closed."
        assert collab_obj.status == CollaborationRequest.Status.COMPLETED
        assert AuthorizationAuditLog.objects.filter(
            organization=org,
            action="collaboration.access_revoked",
            target_id=api_incident.id,
        ).exists()
        assert IncidentTimelineEvent.objects.filter(
            incident=api_incident,
            event_type=IncidentTimelineEvent.EventType.INCIDENT_CLOSED,
        ).exists()
        assert (
            e2_client.get(f"/api/v1/expert/collaborations/{collab_id}/evidence/").status_code == 403
        )

        # Capture, approve, and publish sanitized Knowledge Base article
        kb_create = owner_client.post(
            f"/api/v1/organizations/{org.slug}/knowledge-articles/",
            {
                "title": "PostgreSQL Lock Saturation Runbook",
                "problem_summary": "API timeout cascade triggered by unindexed database lock contention.",
                "symptoms": "HTTP 504 timeouts across downstream API workers.",
                "root_cause": "Blocking ledger transaction held exclusive lock beyond pool timeout.",
                "resolution_steps": "Set lock_timeout and pool acquisition deadline.",
                "source_incident_id": str(api_incident.id),
                "source_collaboration_id": str(collab_id),
            },
            format="json",
        )
        assert kb_create.status_code == 201
        article_id = kb_create.data["article"]["id"]
        assert (
            owner_client.post(
                f"/api/v1/organizations/{org.slug}/knowledge-articles/{article_id}/approve/",
                {},
                format="json",
            ).status_code
            == 200
        )
        assert (
            owner_client.post(
                f"/api/v1/organizations/{org.slug}/knowledge-articles/{article_id}/publish/",
                {"visibility": KnowledgeArticle.Visibility.PUBLIC},
                format="json",
            ).status_code
            == 200
        )
        public_kb = e2_client.get("/api/v1/knowledge/public/?search=PostgreSQL")
        assert public_kb.status_code == 200
        assert any(item["id"] == article_id for item in public_kb.data["results"])

        paged_kb = e2_client.get("/api/v1/knowledge/public/?search=PostgreSQL&page=1&page_size=1")
        assert paged_kb.status_code == 200
        assert paged_kb.data["count"] >= 1
        assert len(paged_kb.data["results"]) == 1

        # Reopening incident MUST NOT resurrect revoked grants or closed collaboration rooms
        reopened = reopen_incident(
            organization=org,
            actor=owner,
            incident_id=api_incident.id,
            reason="Regression check",
        )
        assert reopened.status == Incident.Status.OPEN
        grant_obj.refresh_from_db()
        collab_obj.refresh_from_db()
        assert grant_obj.status == CollaborationAccessGrant.Status.REVOKED
        assert collab_obj.status == CollaborationRequest.Status.COMPLETED
        assert (
            e2_client.get(f"/api/v1/expert/collaborations/{collab_id}/evidence/").status_code == 403
        )

        # Scenario 6b: sweep_expired_access CLI command expires overdue grants, invitations, and support sessions
        expired_req = CollaborationRequest.objects.create(
            organization=org,
            incident=api_incident,
            requested_by=owner,
            requested_by_membership=OrganizationMembership.objects.get(organization=org, user=owner),
            selected_expert=exp2,
            title="Stale invitation sweep test",
            problem_description="Test periodic expiration sweep.",
            status=CollaborationRequest.Status.REQUESTED,
            invited_at=timezone.now() - timedelta(days=3),
            invitation_expires_at=timezone.now() - timedelta(hours=1),
        )
        past_support = SupportAccessSession.objects.create(
            organization=org,
            requested_by=stack["admin"],
            approved_by=owner,
            approved_by_membership=OrganizationMembership.objects.get(organization=org, user=owner),
            reason="Diagnostic check",
            status=SupportAccessSession.Status.ACTIVE,
            starts_at=timezone.now() - timedelta(hours=6),
            expires_at=timezone.now() - timedelta(hours=2),
        )
        call_command("sweep_expired_access", "--dry-run")
        expired_req.refresh_from_db()
        past_support.refresh_from_db()
        assert expired_req.status == CollaborationRequest.Status.REQUESTED
        assert past_support.status == SupportAccessSession.Status.ACTIVE

        call_command("sweep_expired_access")
        expired_req.refresh_from_db()
        past_support.refresh_from_db()
        assert expired_req.status == CollaborationRequest.Status.EXPIRED
        assert past_support.status == SupportAccessSession.Status.EXPIRED

    def test_observability_middleware_and_platform_observability_endpoint_rbac(self):
        observability_collector.reset_for_tests()
        stack = _setup_three_tier_org(prefix="p4obs")
        admin_client = stack["admin_client"]
        owner_client = stack["owner_client"]

        # Unauthenticated health probe returns correlation + timing headers
        anon = APIClient()
        health_resp = anon.get("/api/health/", HTTP_X_CORRELATION_ID="corr-health-check-01")
        assert health_resp.status_code == 200
        assert health_resp["X-Correlation-ID"] == "corr-health-check-01"
        assert float(health_resp["X-Response-Time-Ms"]) >= 0.0

        # Tenant org owner and anonymous users are blocked from /api/v1/platform/observability/
        assert anon.get("/api/v1/platform/observability/").status_code == 401
        assert owner_client.get("/api/v1/platform/observability/").status_code == 403

        # Verified PlatformAdmin receives real DB, runtime HTTP, telemetry, and sweep metrics
        obs_resp = admin_client.get("/api/v1/platform/observability/")
        assert obs_resp.status_code == 200
        payload = obs_resp.data["observability"]
        assert payload["database"]["status"] == "connected"
        assert payload["database"]["ping_latency_ms"] >= 0.0
        assert payload["http_runtime"]["total_requests"] >= 3
        assert "telemetry_pipeline_24h" in payload
        assert "integrations" in payload
        assert "access_governance" in payload
