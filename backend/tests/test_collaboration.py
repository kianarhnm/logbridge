"""Phase 2.2 comprehensive PostgreSQL tests for Secure Expert Collaboration & Knowledge Base.

Covers:
1. Full vertical slice: Northstar Commerce -> order-api -> Staging incident -> Expert discovery ->
   Sanitized Evidence preview & approval -> Expert accept & CollaborationAccessGrant ->
   Immutable snapshot isolation vs newly ingested telemetry -> Sanitized messaging & resolution ->
   Review, completion, revocation -> Controlled private/public KnowledgeArticle lifecycle.
2. Evidence & message security: deterministic redaction, RawTelemetryRecord exclusion, restricted
   Production exclusion, secret injection blocked in messages/resolutions/KB, immutability.
3. RBAC & authorization isolation: zero org roles for experts, Org Admin restricted-env exclusion,
   evidence.approve & knowledge.publish gating, anti-enumeration (404/403), grant expiry/revocation.
4. PostgreSQL concurrency safety (Barrier + ThreadPoolExecutor):
   - Concurrent expert invitation acceptance race on same incident
   - Concurrent cancel vs accept race (never leaves dangling active grant)
   - Concurrent evidence snapshot approval versioning race
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from threading import Barrier
from zoneinfo import ZoneInfo

import pytest
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import IntegrityError, close_old_connections, transaction
from django.utils import timezone
from rest_framework.exceptions import ValidationError as DRFValidationError
from rest_framework.test import APIClient

from apps.accounts.models import User as AccountUser
from apps.accounts.tokens import issue_token_pair_for_user
from apps.alerts.models import Alert, AlertRule
from apps.collaboration.models import (
    CollaborationAccessGrant,
    CollaborationMessage,
    CollaborationProposal,
    CollaborationRequest,
    EvidenceShare,
)
from apps.collaboration.sanitization import (
    find_unsafe_patterns,
    redact_sensitive_text,
    sanitize_structured_value,
    validate_sanitized_payload_safe,
)
from apps.collaboration.services import (
    accept_collaboration_proposal,
    expire_stale_collaborations_and_grants,
)
from apps.incidents.models import IncidentAlert
from apps.incidents.services import create_incident
from apps.monitoring.services import activate_organization_module, assign_service_monitoring_module
from apps.organizations.models import Organization, OrganizationMembership
from apps.rbac.catalog import CanonicalModule, ScopeType
from apps.rbac.models import AuthorizationAuditLog
from apps.rbac.services import (
    assign_role_to_membership,
    create_custom_role,
    sync_permission_catalog,
)
from apps.services.models import Environment
from apps.services.services import create_environment, create_service
from apps.telemetry.models import LogEvent, MetricPoint, MetricSeries, RawTelemetryRecord
from apps.telemetry.services import create_ingestion_credential

User = get_user_model()


def _create_verified_user(*, email: str, password: str = "StrongCollabPass!2026") -> AccountUser:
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


def _create_org_via_api(client: APIClient, *, name: str, slug: str) -> Organization:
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


def _setup_northstar_stack(*, prefix: str = "ns"):
    sync_permission_catalog()
    owner = _create_verified_user(email=f"{prefix}.owner@northstar.dev")
    owner_client = _auth_client(owner)
    org = _create_org_via_api(
        owner_client,
        name="Northstar Commerce",
        slug=f"{prefix}-northstar-commerce",
    )
    activate_organization_module(
        organization=org,
        actor=owner,
        module_code=CanonicalModule.SOFTWARE,
    )
    svc = create_service(
        organization=org,
        actor=owner,
        name="Order API",
        slug="order-api",
    )
    assign_service_monitoring_module(
        organization=org,
        service_id=svc.id,
        actor=owner,
        module_code=CanonicalModule.SOFTWARE,
    )
    staging = create_environment(
        organization=org,
        actor=owner,
        service_id=svc.id,
        name="Staging",
        slug="staging",
        environment_type=Environment.EnvironmentType.STAGING,
    )
    prod = create_environment(
        organization=org,
        actor=owner,
        service_id=svc.id,
        name="Production",
        slug="production",
        environment_type=Environment.EnvironmentType.PRODUCTION,
        is_restricted=True,
    )
    cred, _ = create_ingestion_credential(
        organization=org,
        actor=owner,
        service_id=svc.id,
        environment_id=staging.id,
        name=f"{prefix}-ingestor",
    )
    prod_cred, _ = create_ingestion_credential(
        organization=org,
        actor=owner,
        service_id=svc.id,
        environment_id=prod.id,
        name=f"{prefix}-prod-ingestor",
    )
    now = timezone.now()
    import hashlib

    raw_rec = RawTelemetryRecord.objects.create(
        organization=org,
        service=svc,
        environment=staging,
        credential=cred,
        monitoring_module=CanonicalModule.SOFTWARE,
        payload={"raw_secret": "RAW_TELEMETRY_SECRET_DO_NOT_EXPOSE"},
        payload_bytes=64,
        payload_hash="d" * 64,
        received_at=now,
    )
    raw_prod_rec = RawTelemetryRecord.objects.create(
        organization=org,
        service=svc,
        environment=prod,
        credential=prod_cred,
        monitoring_module=CanonicalModule.SOFTWARE,
        payload={"raw_prod": "PROD_RAW_DO_NOT_EXPOSE"},
        payload_bytes=64,
        payload_hash="e" * 64,
        received_at=now,
    )
    staging_log = LogEvent.objects.create(
        organization=org,
        service=svc,
        environment=staging,
        raw_record=raw_rec,
        monitoring_module=CanonicalModule.SOFTWARE,
        event_type="ORDER_PROCESSING_FAILURE",
        occurred_at=now - timedelta(minutes=2),
        received_at=now - timedelta(minutes=2),
        severity=LogEvent.Severity.ERROR,
        message=(
            "ORDER_PROCESSING_FAILURE calling postgres://svc:SuperSecret123@db.internal:5432/orders "
            "from 10.24.8.15 with Bearer abc123secrettoken owner admin@northstar.internal"
        ),
        attributes={
            "error_code": "ORDER_PROCESSING_FAILURE",
            "api_key": "sk_live_should_never_leak_9999",
            "payload": {"secret_blob": "MUST_BE_STRIPPED"},
            "upstream": "payments.northstar.internal",
        },
        fingerprint=hashlib.sha256(f"{prefix}-fp-stg-1".encode()).hexdigest(),
    )
    # Restricted production log that must NEVER bleed into staging collaboration shares
    prod_log = LogEvent.objects.create(
        organization=org,
        service=svc,
        environment=prod,
        raw_record=raw_prod_rec,
        monitoring_module=CanonicalModule.SOFTWARE,
        event_type="PROD_ONLY_CONFIDENTIAL_EVENT",
        occurred_at=now - timedelta(minutes=1),
        received_at=now - timedelta(minutes=1),
        severity=LogEvent.Severity.CRITICAL,
        message="PROD_ONLY_CONFIDENTIAL_EVENT vault-prod-token-98765",
        fingerprint=hashlib.sha256(f"{prefix}-fp-prod-1".encode()).hexdigest(),
    )
    series = MetricSeries.objects.create(
        organization=org,
        service=svc,
        environment=staging,
        monitoring_module=CanonicalModule.SOFTWARE,
        name="order_failure_rate",
        metric_type=MetricSeries.MetricType.GAUGE,
        unit="ratio",
        series_fingerprint=hashlib.sha256(f"{prefix}-series-1".encode()).hexdigest(),
        last_point_at=now,
        last_value=0.42,
    )
    MetricPoint.objects.create(
        organization=org,
        service=svc,
        environment=staging,
        series=series,
        raw_record=raw_rec,
        timestamp=now - timedelta(minutes=1),
        value=0.42,
        point_fingerprint=hashlib.sha256(f"{prefix}-pt-1".encode()).hexdigest(),
    )
    staging_incident = create_incident(
        organization=org,
        actor=owner,
        service_id=svc.id,
        environment_id=staging.id,
        title="ORDER_PROCESSING_FAILURE on order-api staging",
        description="Spike in order checkout HTTP 500 responses after connection pool exhaustion.",
        severity=LogEvent.Severity.CRITICAL,
    )
    prod_incident = create_incident(
        organization=org,
        actor=owner,
        service_id=svc.id,
        environment_id=prod.id,
        title="PROD_ORDER_DB_TIMEOUT on order-api production",
        description="Production restricted outage.",
        severity=LogEvent.Severity.CRITICAL,
    )
    return {
        "owner": owner,
        "owner_client": owner_client,
        "org": org,
        "service": svc,
        "staging": staging,
        "prod": prod,
        "staging_log": staging_log,
        "prod_log": prod_log,
        "raw_rec": raw_rec,
        "series": series,
        "staging_incident": staging_incident,
        "prod_incident": prod_incident,
    }


@pytest.mark.django_db
def test_end_to_end_collaboration_sanitization_and_knowledge_lifecycle() -> None:
    """Verify full incident-to-collaboration-to-KB workflow and snapshot immutability."""
    ctx = _setup_northstar_stack(prefix="e2e")
    org = ctx["org"]
    owner_client = ctx["owner_client"]
    staging_inc = ctx["staging_incident"]

    # Register verified external expert via /api/v1/expert/profile/
    expert_user = _create_verified_user(email="e2e.expert@external-consult.dev")
    expert_client = _auth_client(expert_user)
    prof_resp = expert_client.post(
        "/api/v1/expert/profile/",
        {
            "headline": "Principal PostgreSQL & Distributed Systems SRE",
            "professional_summary": "12 years debugging checkout lock contention and JVM/Python connection pools.",
            "availability_status": "available",
            "skill_slugs": ["postgresql", "opentelemetry", "python-asyncio"],
        },
        format="json",
    )
    assert prof_resp.status_code == 201
    expert_id = prof_resp.data["expert_profile"]["id"]

    # Expert has ZERO org permissions
    assert expert_client.get(f"/api/v1/organizations/{org.slug}/").status_code == 404
    assert expert_client.get(f"/api/v1/organizations/{org.slug}/incidents/").status_code == 404

    # Org discovers eligible expert by normalized skill
    disc_resp = owner_client.get(
        f"/api/v1/organizations/{org.slug}/experts/?skill=postgresql&incident_id={staging_inc.id}"
    )
    assert disc_resp.status_code == 200
    assert len(disc_resp.data["results"]) == 1
    found_expert = disc_resp.data["results"][0]
    assert found_expert["id"] == expert_id
    # Personal email must never be leaked on discovery
    assert "email" not in found_expert

    # Create CollaborationRequest (draft) -> invite -> preview sanitized evidence -> approve share v1
    create_resp = owner_client.post(
        f"/api/v1/organizations/{org.slug}/collaborations/",
        {
            "incident_id": str(staging_inc.id),
            "title": "Investigate order-api DB pool deadlock in staging",
            "problem_description": "Checkout failure rate jumped to 42% on order-api staging.",
            "required_skill_slugs": ["postgresql"],
            "selected_expert_id": expert_id,
            "send_invite": False,
        },
        format="json",
    )
    assert create_resp.status_code == 201
    collab_id = create_resp.data["collaboration"]["id"]
    assert create_resp.data["collaboration"]["status"] == "draft"

    invite_resp = owner_client.post(
        f"/api/v1/organizations/{org.slug}/collaborations/{collab_id}/invite/",
        {"selected_expert_id": expert_id, "invitation_expires_hours": 24},
        format="json",
    )
    assert invite_resp.status_code == 200
    assert invite_resp.data["collaboration"]["status"] == "requested"

    # Expert sees invitation, CANNOT access evidence/messages BEFORE acceptance
    inv_list = expert_client.get("/api/v1/expert/invitations/")
    assert inv_list.status_code == 200
    assert [row["id"] for row in inv_list.data["results"]] == [collab_id]
    assert expert_client.get(f"/api/v1/expert/collaborations/{collab_id}/evidence/").status_code == 403
    assert expert_client.get(f"/api/v1/expert/collaborations/{collab_id}/messages/").status_code == 403

    # Org previews evidence & approves immutable snapshot v1
    preview_resp = owner_client.post(
        f"/api/v1/organizations/{org.slug}/collaborations/{collab_id}/evidence-preview/",
        {"shared_scope": {"categories": ["incident_summary", "log_events", "metric_series", "service_health"]}},
        format="json",
    )
    assert preview_resp.status_code == 200
    preview_str = str(preview_resp.data["preview"])
    assert "SuperSecret123" not in preview_str
    assert "sk_live_should_never_leak_9999" not in preview_str
    assert "abc123secrettoken" not in preview_str
    assert "RAW_TELEMETRY_SECRET_DO_NOT_EXPOSE" not in preview_str
    assert "PROD_ONLY_CONFIDENTIAL_EVENT" not in preview_str
    assert "db.internal" not in preview_str
    assert "10.24.8.15" not in preview_str
    assert "[REDACTED" in preview_str

    approve_resp = owner_client.post(
        f"/api/v1/organizations/{org.slug}/collaborations/{collab_id}/evidence-shares/",
        {"shared_scope": {"categories": ["incident_summary", "log_events", "metric_series", "service_health"]}},
        format="json",
    )
    assert approve_resp.status_code == 201
    share_v1 = approve_resp.data["evidence_share"]
    assert share_v1["version"] == 1
    assert share_v1["is_active"] is True

    # Expert accepts invitation -> grant created & active
    accept_resp = expert_client.post(f"/api/v1/expert/collaborations/{collab_id}/accept/", {}, format="json")
    assert accept_resp.status_code == 200
    assert accept_resp.data["collaboration"]["status"] == "active"
    assert accept_resp.data["grant"]["status"] == "active"

    # Expert reads ONLY approved EvidenceShare v1
    ev_resp = expert_client.get(f"/api/v1/expert/collaborations/{collab_id}/evidence/")
    assert ev_resp.status_code == 200
    assert ev_resp.data["evidence_share"]["version"] == 1
    assert len(ev_resp.data["evidence_share"]["shared_payload"]["log_events"]) == 1

    # New log arriving AFTER approval must NEVER silently expand the expert's frozen snapshot
    import hashlib

    LogEvent.objects.create(
        organization=org,
        service=ctx["service"],
        environment=ctx["staging"],
        raw_record=ctx["raw_rec"],
        monitoring_module=CanonicalModule.SOFTWARE,
        event_type="POST_APPROVAL_EVENT",
        occurred_at=timezone.now(),
        received_at=timezone.now(),
        severity=LogEvent.Severity.ERROR,
        message="NEW_UNAPPROVED_LOG_POST_SHARE",
        fingerprint=hashlib.sha256(b"e2e-fp-after-share").hexdigest(),
    )
    ev_after = expert_client.get(f"/api/v1/expert/collaborations/{collab_id}/evidence/")
    assert ev_after.status_code == 200
    assert "NEW_UNAPPROVED_LOG_POST_SHARE" not in str(ev_after.data)
    assert ev_after.data["evidence_share"]["content_digest"] == share_v1["content_digest"]

    # Room messaging (append-only, secret patterns rejected)
    bad_msg = expert_client.post(
        f"/api/v1/expert/collaborations/{collab_id}/messages/",
        {"content": "Try token sk_live_secretvalue99999", "message_type": "finding"},
        format="json",
    )
    assert bad_msg.status_code == 400

    expert_msg = expert_client.post(
        f"/api/v1/expert/collaborations/{collab_id}/messages/",
        {"content": "Detected PgBouncer max_client_conn saturation at 50 connections.", "message_type": "finding"},
        format="json",
    )
    assert expert_msg.status_code == 201

    org_msg = owner_client.post(
        f"/api/v1/organizations/{org.slug}/collaborations/{collab_id}/messages/",
        {"content": "Confirmed staging PgBouncer pool limit is set to 50.", "message_type": "note"},
        format="json",
    )
    assert org_msg.status_code == 201

    # Expert submits resolution proposal -> Org approves & completes -> Grant terminated
    res_resp = expert_client.post(
        f"/api/v1/expert/collaborations/{collab_id}/submit-resolution/",
        {
            "proposed_resolution_summary": "Increase PgBouncer pool size and enforce statement_timeout.",
            "proposed_root_cause": "Unindexed checkout query exhausted staging worker connections.",
            "proposed_remediation_steps": "1. Add composite index on orders(status, created_at).\n2. Cap idle transaction timeout.",
        },
        format="json",
    )
    assert res_resp.status_code == 200
    assert res_resp.data["collaboration"]["resolution_status"] == "submitted"

    review_resp = owner_client.post(
        f"/api/v1/organizations/{org.slug}/collaborations/{collab_id}/review-resolution/",
        {
            "decision": "approve",
            "comment": "Fix verified on staging.",
            "complete_collaboration": True,
        },
        format="json",
    )
    assert review_resp.status_code == 200
    assert review_resp.data["collaboration"]["status"] == "completed"
    assert review_resp.data["collaboration"]["resolution_status"] == "approved"

    # Once completed/revoked, expert access is IMMEDIATELY blocked (403)
    assert expert_client.get(f"/api/v1/expert/collaborations/{collab_id}/evidence/").status_code == 403
    assert (
        expert_client.post(
            f"/api/v1/expert/collaborations/{collab_id}/messages/",
            {"content": "Post-completion attempt"},
            format="json",
        ).status_code
        == 403
    )

    # Knowledge Article workflow: draft -> approve -> publish private -> publish public
    kb_create = owner_client.post(
        f"/api/v1/organizations/{org.slug}/knowledge-articles/",
        {
            "title": "Resolving Checkout Connection Pool Exhaustion",
            "problem_summary": "Checkout service latency spikes when transaction pool saturates.",
            "symptoms": "HTTP 500 error bursts and slow query lock waits.",
            "root_cause": "Missing composite index caused full table scans under load.",
            "resolution_steps": "Add index and enforce idle_in_transaction_session_timeout.",
            "source_incident_id": str(staging_inc.id),
            "source_collaboration_id": collab_id,
        },
        format="json",
    )
    assert kb_create.status_code == 201
    kb_id = kb_create.data["article"]["id"]

    # Draft cannot be published before approval
    assert (
        owner_client.post(
            f"/api/v1/organizations/{org.slug}/knowledge-articles/{kb_id}/publish/",
            {"visibility": "private_organization"},
            format="json",
        ).status_code
        == 409
    )

    assert (
        owner_client.post(
            f"/api/v1/organizations/{org.slug}/knowledge-articles/{kb_id}/approve/",
            {},
            format="json",
        ).status_code
        == 200
    )

    pub_priv = owner_client.post(
        f"/api/v1/organizations/{org.slug}/knowledge-articles/{kb_id}/publish/",
        {"visibility": "private_organization"},
        format="json",
    )
    assert pub_priv.status_code == 200
    assert pub_priv.data["article"]["status"] == "published"
    # Private article is NOT readable on public KB endpoint
    assert expert_client.get(f"/api/v1/knowledge/public/{kb_id}/").status_code == 404

    pub_public = owner_client.post(
        f"/api/v1/organizations/{org.slug}/knowledge-articles/{kb_id}/publish/",
        {"visibility": "public"},
        format="json",
    )
    assert pub_public.status_code == 200
    assert pub_public.data["article"]["visibility"] == "public"

    public_view = expert_client.get(f"/api/v1/knowledge/public/{kb_id}/")
    assert public_view.status_code == 200
    assert "organization_id" not in public_view.data["article"]
    assert "source_incident_id" not in public_view.data["article"]
    assert "Northstar" not in str(public_view.data["article"])


@pytest.mark.django_db
def test_authorization_boundaries_revocation_expiry_and_immutability() -> None:
    """Verify RBAC boundaries, restricted Production denial, immediate revocation, expiry & immutability."""
    ctx = _setup_northstar_stack(prefix="sec")
    org = ctx["org"]
    owner = ctx["owner"]
    owner_client = ctx["owner_client"]
    staging_inc = ctx["staging_incident"]
    prod_inc = ctx["prod_incident"]

    # 1. Org Admin WITHOUT restricted Production grant cannot manage collaborations or preview Production incident
    org_admin = _create_verified_user(email="sec.admin@northstar.dev")
    admin_membership = _add_member(org, org_admin)
    org_admin_role = org.roles.get(slug="organization-admin")
    assign_role_to_membership(
        organization=org,
        membership_id=admin_membership.id,
        role_id=org_admin_role.id,
        actor=owner,
    )
    admin_client = _auth_client(org_admin)

    assert (
        admin_client.post(
            f"/api/v1/organizations/{org.slug}/collaborations/",
            {
                "incident_id": str(prod_inc.id),
                "title": "Unauthorized prod collab",
                "problem_description": "Should fail restricted env check.",
            },
            format="json",
        ).status_code
        == 403
    )

    # 2. Restricted member WITHOUT knowledge.publish cannot publish PUBLIC KB article
    kb_editor = _create_verified_user(email="sec.editor@northstar.dev")
    editor_membership = _add_member(org, kb_editor)
    kb_editor_role = create_custom_role(
        organization=org,
        name="KB Editor Without Publish",
        scope_type=ScopeType.ORGANIZATION,
        permission_codes=["knowledge.view", "knowledge.manage"],
        actor=owner,
    )
    assign_role_to_membership(
        organization=org,
        membership_id=editor_membership.id,
        role_id=kb_editor_role.id,
        actor=owner,
    )
    editor_client = _auth_client(kb_editor)
    draft_resp = editor_client.post(
        f"/api/v1/organizations/{org.slug}/knowledge-articles/",
        {
            "title": "Public leak check for Northstar Commerce",
            "problem_summary": "Summary with no secrets yet",
            "root_cause": "Root cause",
            "resolution_steps": "Fix steps",
        },
        format="json",
    )
    assert draft_resp.status_code == 201
    art_id = draft_resp.data["article"]["id"]
    assert (
        editor_client.post(
            f"/api/v1/organizations/{org.slug}/knowledge-articles/{art_id}/approve/",
            {},
            format="json",
        ).status_code
        == 200
    )
    assert (
        editor_client.post(
            f"/api/v1/organizations/{org.slug}/knowledge-articles/{art_id}/publish/",
            {"visibility": "public"},
            format="json",
        ).status_code
        == 403
    )

    # Owner WITH knowledge.publish is STILL blocked if tenant identifier ("Northstar Commerce") appears in PUBLIC fields
    leak_block = owner_client.post(
        f"/api/v1/organizations/{org.slug}/knowledge-articles/{art_id}/publish/",
        {"visibility": "public"},
        format="json",
    )
    assert leak_block.status_code == 400

    # 3. Anti-enumeration + Immediate Revoke + Grant Expiry checks
    expert_a = _create_verified_user(email="sec.expa@external.dev")
    expert_b = _create_verified_user(email="sec.expb@external.dev")
    exp_a_client = _auth_client(expert_a)
    exp_b_client = _auth_client(expert_b)
    prof_a = exp_a_client.post(
        "/api/v1/expert/profile/",
        {"headline": "Expert A", "skill_slugs": ["kubernetes"]},
        format="json",
    ).data["expert_profile"]["id"]
    exp_b_client.post(
        "/api/v1/expert/profile/",
        {"headline": "Expert B", "skill_slugs": ["kubernetes"]},
        format="json",
    )

    collab_resp = owner_client.post(
        f"/api/v1/organizations/{org.slug}/collaborations/",
        {
            "incident_id": str(staging_inc.id),
            "title": "Staging pod crashloop",
            "problem_description": "Pods restart every 90s.",
            "required_skill_slugs": ["kubernetes"],
            "selected_expert_id": prof_a,
            "send_invite": True,
        },
        format="json",
    )
    assert collab_resp.status_code == 201
    collab_id = collab_resp.data["collaboration"]["id"]

    # Uninvited Expert B gets 404 (anti-enumeration)
    assert exp_b_client.get(f"/api/v1/expert/collaborations/{collab_id}/").status_code == 404
    assert exp_b_client.post(f"/api/v1/expert/collaborations/{collab_id}/accept/", {}, format="json").status_code == 404

    assert exp_a_client.post(f"/api/v1/expert/collaborations/{collab_id}/accept/", {}, format="json").status_code == 200
    assert exp_a_client.post(
        f"/api/v1/expert/collaborations/{collab_id}/messages/",
        {"content": "Initial greeting"},
        format="json",
    ).status_code == 201

    # Immediate revoke by Org
    revoke_resp = owner_client.post(
        f"/api/v1/organizations/{org.slug}/collaborations/{collab_id}/revoke-access/",
        {"reason": "Scope changed"},
        format="json",
    )
    assert revoke_resp.status_code == 200
    assert exp_a_client.get(f"/api/v1/expert/collaborations/{collab_id}/").status_code == 403
    assert exp_a_client.get(f"/api/v1/expert/collaborations/{collab_id}/evidence/").status_code == 403
    assert AuthorizationAuditLog.objects.filter(
        organization=org,
        action="collaboration.access_denied",
    ).exists()

    # Grant expiry simulation
    grant = CollaborationAccessGrant.objects.get(collaboration_request_id=collab_id)
    now_ts = timezone.now()
    CollaborationAccessGrant.objects.filter(pk=grant.pk).update(
        status=CollaborationAccessGrant.Status.ACTIVE,
        revoked_at=None,
        starts_at=now_ts - timedelta(hours=2),
        expires_at=now_ts - timedelta(minutes=5),
    )
    assert exp_a_client.get(f"/api/v1/expert/collaborations/{collab_id}/evidence/").status_code == 403
    grant.refresh_from_db()
    assert grant.status == CollaborationAccessGrant.Status.EXPIRED

    # Append-only & snapshot immutability checks
    msg = CollaborationMessage.objects.filter(collaboration_request_id=collab_id).first()
    assert msg is not None
    with pytest.raises(DjangoValidationError):
        msg.content = "Tampered content"
        msg.save()
    with pytest.raises(DjangoValidationError):
        CollaborationMessage.objects.filter(pk=msg.pk).delete()

    share_resp = owner_client.post(
        f"/api/v1/organizations/{org.slug}/collaborations/{collab_id}/evidence-shares/",
        {"shared_scope": {"categories": ["incident_summary"]}},
        format="json",
    )
    assert share_resp.status_code == 201
    share = EvidenceShare.objects.get(pk=share_resp.data["evidence_share"]["id"])
    with pytest.raises(DjangoValidationError):
        share.shared_payload = {"tampered": True}
        share.save()
    with pytest.raises(DjangoValidationError):
        share.delete()

    # Cross-tenant isolation: Org 2 owner cannot access Org 1 collaboration or link Org 1 incident
    org2_owner = _create_verified_user(email="sec.org2owner@other.dev")
    org2_client = _auth_client(org2_owner)
    org2 = _create_org_via_api(org2_client, name="Other Corp", slug="sec-other-corp")
    assert (
        org2_client.get(f"/api/v1/organizations/{org.slug}/collaborations/{collab_id}/").status_code
        == 404
    )
    assert (
        org2_client.post(
            f"/api/v1/organizations/{org2.slug}/collaborations/",
            {
                "incident_id": str(staging_inc.id),
                "title": "Cross tenant hijack",
                "problem_description": "Should fail 404.",
            },
            format="json",
        ).status_code
        == 404
    )

    # Member without evidence.approve cannot approve evidence share
    assert (
        editor_client.post(
            f"/api/v1/organizations/{org.slug}/collaborations/{collab_id}/evidence-shares/",
            {"shared_scope": {"categories": ["incident_summary"]}},
            format="json",
        ).status_code
        == 403
    )

    # Unauthenticated & suspended users blocked from expert endpoints
    anon_client = APIClient()
    assert anon_client.get("/api/v1/expert/invitations/").status_code == 401
    assert anon_client.get("/api/v1/knowledge/public/").status_code == 401

    unverified = User.objects.create_user(
        email="sec.unverified@external.dev",
        password="StrongCollabPass!2026",
        account_status=AccountUser.AccountStatus.PENDING_VERIFICATION,
        is_email_verified=False,
    )
    assert (
        _auth_client(unverified)
        .post(
            "/api/v1/expert/profile/",
            {"headline": "Unverified expert"},
            format="json",
        )
        .status_code
        == 403
    )

    # Model-level check: KnowledgeArticle cannot silently delete CollaborationRequest
    with pytest.raises(DjangoValidationError):
        CollaborationRequest.objects.filter(pk=collab_id).delete()


@pytest.mark.django_db(transaction=True)
def test_concurrency_races_accept_cancel_and_evidence_versioning() -> None:
    """Verify PostgreSQL transaction locking & unique constraints under real concurrent threads."""
    ctx = _setup_northstar_stack(prefix="conc")
    org = ctx["org"]
    owner_client = ctx["owner_client"]
    staging_inc = ctx["staging_incident"]

    exp1 = _create_verified_user(email="conc.exp1@external.dev")
    exp2 = _create_verified_user(email="conc.exp2@external.dev")
    c1 = _auth_client(exp1)
    c2 = _auth_client(exp2)
    p1 = c1.post(
        "/api/v1/expert/profile/",
        {"headline": "Conc Expert 1", "skill_slugs": ["postgres"]},
        format="json",
    ).data["expert_profile"]["id"]
    p2 = c2.post(
        "/api/v1/expert/profile/",
        {"headline": "Conc Expert 2", "skill_slugs": ["postgres"]},
        format="json",
    ).data["expert_profile"]["id"]

    # Create TWO separate invitations on the SAME staging incident
    r1 = owner_client.post(
        f"/api/v1/organizations/{org.slug}/collaborations/",
        {
            "incident_id": str(staging_inc.id),
            "title": "Race Invite 1",
            "problem_description": "Race check",
            "selected_expert_id": p1,
            "send_invite": True,
        },
        format="json",
    ).data["collaboration"]["id"]
    r2 = owner_client.post(
        f"/api/v1/organizations/{org.slug}/collaborations/",
        {
            "incident_id": str(staging_inc.id),
            "title": "Race Invite 2",
            "problem_description": "Race check",
            "selected_expert_id": p2,
            "send_invite": True,
        },
        format="json",
    ).data["collaboration"]["id"]

    # Race 1: Concurrent acceptance on same incident -> strictly 1 succeeds, 1 conflicts
    barrier1 = Barrier(2)

    def _accept_worker(user: AccountUser, collab_uuid: str) -> int:
        close_old_connections()
        try:
            client = _auth_client(user)
            barrier1.wait()
            resp = client.post(f"/api/v1/expert/collaborations/{collab_uuid}/accept/", {}, format="json")
            return resp.status_code
        finally:
            close_old_connections()

    with ThreadPoolExecutor(max_workers=2) as pool:
        f1 = pool.submit(_accept_worker, exp1, r1)
        f2 = pool.submit(_accept_worker, exp2, r2)
        codes = sorted([f1.result(), f2.result()])

    assert codes == [200, 409]
    active_collabs = CollaborationRequest.objects.filter(
        incident=staging_inc,
        status__in=[CollaborationRequest.Status.ACCEPTED, CollaborationRequest.Status.ACTIVE],
    )
    assert active_collabs.count() == 1
    winner_id = str(active_collabs.first().id)

    # Race 3: Concurrent evidence approvals on winner -> monotonic v1, v2 and strictly 1 active share
    barrier_ev = Barrier(2)

    def _approve_ev_worker(user: AccountUser) -> int:
        close_old_connections()
        try:
            client = _auth_client(user)
            barrier_ev.wait()
            resp = client.post(
                f"/api/v1/organizations/{org.slug}/collaborations/{winner_id}/evidence-shares/",
                {"shared_scope": {"categories": ["incident_summary", "alerts"]}},
                format="json",
            )
            return resp.status_code
        finally:
            close_old_connections()

    with ThreadPoolExecutor(max_workers=2) as pool:
        ef1 = pool.submit(_approve_ev_worker, ctx["owner"])
        ef2 = pool.submit(_approve_ev_worker, ctx["owner"])
        assert [ef1.result(), ef2.result()] == [201, 201]

    shares = list(
        EvidenceShare.objects.filter(collaboration_request_id=winner_id).order_by("version")
    )
    assert [s.version for s in shares] == [1, 2]
    assert [s.is_active for s in shares] == [False, True]

    # Cancel active winner first so we can test Race 2 on a fresh pending invitation
    assert (
        owner_client.post(
            f"/api/v1/organizations/{org.slug}/collaborations/{winner_id}/cancel/",
            {"reason": "Reset for cancel/accept race"},
            format="json",
        ).status_code
        == 200
    )

    exp3 = _create_verified_user(email="conc.exp3@external.dev")
    c3 = _auth_client(exp3)
    p3 = c3.post(
        "/api/v1/expert/profile/",
        {"headline": "Conc Expert 3", "skill_slugs": ["postgres"]},
        format="json",
    ).data["expert_profile"]["id"]
    r3 = owner_client.post(
        f"/api/v1/organizations/{org.slug}/collaborations/",
        {
            "incident_id": str(staging_inc.id),
            "title": "Cancel vs Accept Race",
            "problem_description": "Verify no dangling active grant.",
            "selected_expert_id": p3,
            "send_invite": True,
        },
        format="json",
    ).data["collaboration"]["id"]

    # Race 2: Concurrent Org cancel vs Expert accept
    barrier2 = Barrier(2)

    def _cancel_worker() -> int:
        close_old_connections()
        try:
            client = _auth_client(ctx["owner"])
            barrier2.wait()
            return client.post(
                f"/api/v1/organizations/{org.slug}/collaborations/{r3}/cancel/",
                {"reason": "Concurrent cancel"},
                format="json",
            ).status_code
        finally:
            close_old_connections()

    def _accept_r3_worker() -> int:
        close_old_connections()
        try:
            client = _auth_client(exp3)
            barrier2.wait()
            return client.post(
                f"/api/v1/expert/collaborations/{r3}/accept/",
                {},
                format="json",
            ).status_code
        finally:
            close_old_connections()

    with ThreadPoolExecutor(max_workers=2) as pool:
        cf = pool.submit(_cancel_worker)
        af = pool.submit(_accept_r3_worker)
        cancel_code = cf.result()
        accept_code = af.result()

    # Cancel MUST always succeed (either before accept or right after accept), never leaving an active grant
    assert cancel_code == 200
    assert accept_code in {200, 409}
    req3 = CollaborationRequest.objects.get(pk=r3)
    assert req3.status == CollaborationRequest.Status.CANCELLED
    assert not CollaborationAccessGrant.objects.filter(
        collaboration_request=req3,
        status=CollaborationAccessGrant.Status.ACTIVE,
    ).exists()


@pytest.mark.django_db
def test_evidence_sharing_validation_sanitization_and_access_controls() -> None:
    """Regression suite covering evidence sharing contracts, sanitization, RBAC, tenancy, and grants."""
    import hashlib

    ctx = _setup_northstar_stack(prefix="evcov")
    org = ctx["org"]
    owner = ctx["owner"]
    owner_client = ctx["owner_client"]
    svc = ctx["service"]
    staging = ctx["staging"]
    staging_inc = ctx["staging_incident"]
    prod_inc = ctx["prod_incident"]

    # Add LogEvent + correlated Alert containing Authorization: Bearer, secret assignments, and internal host/IP
    now = timezone.now()
    bearer_log = LogEvent.objects.create(
        organization=org,
        service=svc,
        environment=staging,
        raw_record=ctx["raw_rec"],
        monitoring_module=CanonicalModule.SOFTWARE,
        event_type="AUTH_HEADER_LEAK_FAILURE",
        occurred_at=now,
        received_at=now,
        severity=LogEvent.Severity.CRITICAL,
        message=(
            "Upstream timeout with Authorization: Bearer secret_prod_jwt_abc123 "
            "and password=PlaintextSecretPass42 token=sk_live_abc1234567890"
        ),
        attributes={
            "db_password": "SuperSecretDbPassword!",
            "internal_ip": "10.24.8.15",
            "host": "db.internal",
        },
        fingerprint=hashlib.sha256(b"evcov-bearer-log-fp").hexdigest(),
    )
    rule = AlertRule.objects.create(
        organization=org,
        service=svc,
        environment=staging,
        name="Auth Header Failure Rule",
        monitoring_module=CanonicalModule.SOFTWARE,
        rule_type=AlertRule.RuleType.EVENT_MATCH,
        condition_config={"event_type": "AUTH_HEADER_LEAK_FAILURE"},
        severity=LogEvent.Severity.CRITICAL,
        created_by=owner,
    )
    alert = Alert.objects.create(
        organization=org,
        service=svc,
        environment=staging,
        rule=rule,
        monitoring_module=CanonicalModule.SOFTWARE,
        title="Auth Header Failure Alert",
        description="Failed calling upstream Authorization: Bearer api_secret_tok_999",
        severity=LogEvent.Severity.CRITICAL,
        first_detected_at=now,
        last_detected_at=now,
        fingerprint=hashlib.sha256(b"evcov-alert-fp").hexdigest(),
        last_log_event=bearer_log,
    )
    IncidentAlert.objects.create(
        organization=org,
        incident=staging_inc,
        alert=alert,
        is_primary=True,
    )

    expert_user = _create_verified_user(email="evcov.expert@external.dev")
    expert_client = _auth_client(expert_user)
    expert_id = expert_client.post(
        "/api/v1/expert/profile/",
        {"headline": "Evidence Security Specialist", "skill_slugs": ["postgresql"]},
        format="json",
    ).data["expert_profile"]["id"]

    collab_resp = owner_client.post(
        f"/api/v1/organizations/{org.slug}/collaborations/",
        {
            "incident_id": str(staging_inc.id),
            "title": "Sanitization and scope validation check",
            "problem_description": "Verify sanitized evidence redaction and scope checks.",
            "required_skill_slugs": ["postgresql"],
            "selected_expert_id": expert_id,
            "send_invite": True,
        },
        format="json",
    )
    assert collab_resp.status_code == 201
    collab_id = collab_resp.data["collaboration"]["id"]
    assert expert_client.post(
        f"/api/v1/expert/collaborations/{collab_id}/accept/",
        {},
        format="json",
    ).status_code == 200

    # 1. Valid evidence sharing with Authorization: Bearer + alerts + log_events + service_health (and default scope)
    preview_resp = owner_client.post(
        f"/api/v1/organizations/{org.slug}/collaborations/{collab_id}/evidence-preview/",
        {"shared_scope": {"categories": ["incident_summary", "alerts", "log_events", "service_health"]}},
        format="json",
    )
    assert preview_resp.status_code == 200

    share_resp = owner_client.post(
        f"/api/v1/organizations/{org.slug}/collaborations/{collab_id}/evidence-shares/",
        {"shared_scope": {"categories": ["incident_summary", "alerts", "log_events", "service_health"]}},
        format="json",
    )
    assert share_resp.status_code == 201
    share_payload_text = str(share_resp.data["evidence_share"]["shared_payload"])

    default_share_resp = owner_client.post(
        f"/api/v1/organizations/{org.slug}/collaborations/{collab_id}/evidence-shares/",
        {},
        format="json",
    )
    assert default_share_resp.status_code == 201
    assert default_share_resp.data["evidence_share"]["version"] == 2

    # 2 & 3. Unsupported categories and missing/malformed shared_scope -> HTTP 400
    invalid_scope_payloads = [
        {"shared_scope": {"categories": ["raw_telemetry"]}},
        {"shared_scope": {"categories": ["unknown_category"]}},
        {"shared_scope": {"categories": [123]}},
        {"shared_scope": {"categories": [""]}},
        {"shared_scope": {"categories": []}},
        {"shared_scope": {"categories": None}},
        {"shared_scope": {"categories": "log_events"}},
        {"shared_scope": {"unexpected_key": ["alerts"]}},
        {"shared_scope": "not-an-object"},
        {"shared_scope": None},
    ]
    for bad_body in invalid_scope_payloads:
        assert (
            owner_client.post(
                f"/api/v1/organizations/{org.slug}/collaborations/{collab_id}/evidence-preview/",
                bad_body,
                format="json",
            ).status_code
            == 400
        )
        assert (
            owner_client.post(
                f"/api/v1/organizations/{org.slug}/collaborations/{collab_id}/evidence-shares/",
                bad_body,
                format="json",
            ).status_code
            == 400
        )

    # 7. Evidence sanitization and restricted-data exclusion
    for leaked_secret in (
        "secret_prod_jwt_abc123",
        "api_secret_tok_999",
        "PlaintextSecretPass42",
        "sk_live_abc1234567890",
        "SuperSecretDbPassword!",
        "RAW_TELEMETRY_SECRET_DO_NOT_EXPOSE",
        "PROD_ONLY_CONFIDENTIAL_EVENT",
        "db.internal",
        "10.24.8.15",
    ):
        assert leaked_secret not in share_payload_text

    # Redaction must be idempotent while unredacted bypass strings remain rejected
    cleaned_auth, _ = redact_sensitive_text("Authorization: Bearer secret_prod_jwt_abc123")
    assert find_unsafe_patterns(cleaned_auth) == []
    validate_sanitized_payload_safe({"message": cleaned_auth}, path="shared_payload")
    assert find_unsafe_patterns("password=[REDACTED]real_secret") == ["secret_assignment"]
    assert find_unsafe_patterns("Authorization: Bearer [REDACTED_TOKEN]leak") == [
        "secret_assignment"
    ]
    with pytest.raises(DjangoValidationError):
        validate_sanitized_payload_safe(
            {"message": "password=[REDACTED]real_secret"},
            path="shared_payload",
        )

    # Hyphenated secret headers, cookies, session IDs, and connection strings
    for sensitive_sample, leaked_fragment in (
        ("X-API-Key: supersecret_header_value_1", "supersecret_header_value_1"),
        ("api-key=hyphenated_key_2", "hyphenated_key_2"),
        ("client-secret: cs_secret_3", "cs_secret_3"),
        ("Set-Cookie: sessionid=raw_cookie_4; HttpOnly", "raw_cookie_4"),
        ("auth_token=tok_val_5", "tok_val_5"),
        ("id_token=jwt_id_6", "jwt_id_6"),
        ("session_id=sid_7", "sid_7"),
        ("access_key=ak_val_8", "ak_val_8"),
        ("connection_string=postgres://app:dbpass9@db.example/logbridge", "dbpass9"),
    ):
        redacted, _ = redact_sensitive_text(sensitive_sample)
        assert leaked_fragment not in redacted
        assert find_unsafe_patterns(redacted) == []
        # Redaction must be idempotent
        redacted_again, rules_again = redact_sensitive_text(redacted)
        assert redacted_again == redacted
        assert rules_again == []

    # Non-sensitive observability diagnostic messages remain intact
    benign_msg = "Service slug does not match expected 'order-api' (HTTP 500 timeout)"
    assert redact_sensitive_text(benign_msg) == (benign_msg, [])

    stripped = sanitize_structured_value(
        {
            "ok": "kept",
            "X-API-Key": "leak1",
            "Set-Cookie": "leak2",
            "nested": [{"auth-token": "leak3", "client-secret": "leak4", "status": 500}],
        }
    )
    assert stripped == {"ok": "kept", "nested": [{"status": 500}]}

    # 5. Unauthorized org access (403 for missing evidence permissions & missing restricted env access)
    limited_member_user = _create_verified_user(email="evcov.viewer@northstar.dev")
    limited_membership = _add_member(org, limited_member_user)
    viewer_role = create_custom_role(
        organization=org,
        name="Collab Viewer Only",
        scope_type=ScopeType.ORGANIZATION,
        permission_codes=["organization.view", "incident.view", "expert_request.view"],
        actor=owner,
    )
    assign_role_to_membership(
        organization=org,
        membership_id=limited_membership.id,
        role_id=viewer_role.id,
        actor=owner,
    )
    limited_client = _auth_client(limited_member_user)
    assert (
        limited_client.post(
            f"/api/v1/organizations/{org.slug}/collaborations/{collab_id}/evidence-preview/",
            {"shared_scope": {"categories": ["incident_summary"]}},
            format="json",
        ).status_code
        == 403
    )
    assert (
        limited_client.post(
            f"/api/v1/organizations/{org.slug}/collaborations/{collab_id}/evidence-shares/",
            {"shared_scope": {"categories": ["incident_summary"]}},
            format="json",
        ).status_code
        == 403
    )

    org_admin = _create_verified_user(email="evcov.admin@northstar.dev")
    admin_membership = _add_member(org, org_admin)
    admin_role = org.roles.get(slug="organization-admin")
    assign_role_to_membership(
        organization=org,
        membership_id=admin_membership.id,
        role_id=admin_role.id,
        actor=owner,
    )
    admin_client = _auth_client(org_admin)
    prod_collab = owner_client.post(
        f"/api/v1/organizations/{org.slug}/collaborations/",
        {
            "incident_id": str(prod_inc.id),
            "title": "Restricted Production Collab",
            "problem_description": "Restricted environment evidence check.",
        },
        format="json",
    )
    assert prod_collab.status_code == 201
    prod_collab_id = prod_collab.data["collaboration"]["id"]
    assert (
        admin_client.post(
            f"/api/v1/organizations/{org.slug}/collaborations/{prod_collab_id}/evidence-shares/",
            {"shared_scope": {"categories": ["incident_summary"]}},
            format="json",
        ).status_code
        == 403
    )

    # 6. Cross-tenant isolation (404 anti-enumeration)
    other_owner = _create_verified_user(email="evcov.other@southstar.dev")
    other_client = _auth_client(other_owner)
    _create_org_via_api(other_client, name="Southstar Corp", slug="evcov-southstar")
    for method, url in (
        ("get", f"/api/v1/organizations/{org.slug}/collaborations/{collab_id}/evidence-shares/"),
        ("post", f"/api/v1/organizations/{org.slug}/collaborations/{collab_id}/evidence-shares/"),
        ("post", f"/api/v1/organizations/{org.slug}/collaborations/{collab_id}/evidence-preview/"),
    ):
        resp = getattr(other_client, method)(
            url,
            {"shared_scope": {"categories": ["incident_summary"]}},
            format="json",
        )
        assert resp.status_code == 404

    # 4. Active grant revocation (200) and expired grant protection both immediately block expert access (403)
    revoke_resp = owner_client.post(
        f"/api/v1/organizations/{org.slug}/collaborations/{collab_id}/revoke-access/",
        {"reason": "Evidence check revocation"},
        format="json",
    )
    assert revoke_resp.status_code == 200
    assert (
        expert_client.get(f"/api/v1/expert/collaborations/{collab_id}/evidence/").status_code
        == 403
    )
    # Repeating revoke on an already-revoked grant fails closed with 409 Conflict
    assert (
        owner_client.post(
            f"/api/v1/organizations/{org.slug}/collaborations/{collab_id}/revoke-access/",
            {"reason": "Repeat revocation"},
            format="json",
        ).status_code
        == 409
    )

    # Separate collaboration on a second incident verifies expired grant behavior independently
    exp_inc = create_incident(
        organization=org,
        actor=ctx["owner"],
        service_id=ctx["service"].id,
        environment_id=ctx["staging"].id,
        monitoring_module=CanonicalModule.SOFTWARE,
        title="Secondary staging incident for expiry check",
        description="Verify expired grant blocks expert evidence access and cannot be revoked twice.",
        severity=LogEvent.Severity.ERROR,
    )
    exp_collab_resp = owner_client.post(
        f"/api/v1/organizations/{org.slug}/collaborations/",
        {
            "incident_id": str(exp_inc.id),
            "title": "Expiry access check",
            "problem_description": "Verify expired access grant blocks expert evidence.",
            "required_skill_slugs": ["postgresql"],
            "selected_expert_id": expert_id,
            "send_invite": True,
        },
        format="json",
    )
    assert exp_collab_resp.status_code == 201
    exp_collab_id = exp_collab_resp.data["collaboration"]["id"]
    assert (
        expert_client.post(
            f"/api/v1/expert/collaborations/{exp_collab_id}/accept/",
            {},
            format="json",
        ).status_code
        == 200
    )
    exp_grant = CollaborationAccessGrant.objects.get(collaboration_request_id=exp_collab_id)
    expired_ref = timezone.now()
    CollaborationAccessGrant.objects.filter(pk=exp_grant.pk).update(
        starts_at=expired_ref - timedelta(hours=2),
        expires_at=expired_ref - timedelta(minutes=5),
    )
    assert (
        expert_client.get(f"/api/v1/expert/collaborations/{exp_collab_id}/evidence/").status_code
        == 403
    )
    assert (
        owner_client.post(
            f"/api/v1/organizations/{org.slug}/collaborations/{exp_collab_id}/revoke-access/",
            {"reason": "Revoke after expiry"},
            format="json",
        ).status_code
        == 409
    )


@pytest.mark.django_db(transaction=True)
def test_collaboration_access_grant_lifecycle_constraints_and_boundaries() -> None:
    """Verify grant creation, chk_collab_grant_exp_after_start, timezone awareness, and expiry boundaries."""
    ctx = _setup_northstar_stack(prefix="grlife")
    org = ctx["org"]
    owner = ctx["owner"]
    owner_membership = OrganizationMembership.objects.get(organization=org, user=owner)
    owner_client = ctx["owner_client"]
    staging_inc = ctx["staging_incident"]

    expert_user = _create_verified_user(email="grlife.expert@external.dev")
    expert_client = _auth_client(expert_user)
    expert_id = expert_client.post(
        "/api/v1/expert/profile/",
        {"headline": "Lifecycle Specialist", "skill_slugs": ["postgresql"]},
        format="json",
    ).data["expert_profile"]["id"]

    collab_resp = owner_client.post(
        f"/api/v1/organizations/{org.slug}/collaborations/",
        {
            "incident_id": str(staging_inc.id),
            "title": "Grant lifecycle boundary verification",
            "problem_description": "Verify access grant timestamps and boundary rules.",
            "required_skill_slugs": ["postgresql"],
            "selected_expert_id": expert_id,
            "send_invite": True,
        },
        format="json",
    )
    assert collab_resp.status_code == 201
    collab_id = collab_resp.data["collaboration"]["id"]
    accept_resp = expert_client.post(
        f"/api/v1/expert/collaborations/{collab_id}/accept/",
        {},
        format="json",
    )
    assert accept_resp.status_code == 200

    grant = CollaborationAccessGrant.objects.get(pk=accept_resp.data["grant"]["id"])
    collab = CollaborationRequest.objects.get(pk=collab_id)
    assert timezone.is_aware(grant.starts_at)
    assert timezone.is_aware(grant.expires_at)
    assert grant.expires_at > grant.starts_at

    # Exact half-open interval [starts_at, expires_at) with timezone-offset aware datetimes
    tehran_tz = ZoneInfo("Asia/Tehran")
    assert grant.is_currently_valid(at=grant.starts_at.astimezone(tehran_tz)) is True
    assert grant.is_currently_valid(at=grant.starts_at - timedelta(seconds=1)) is False
    assert grant.is_currently_valid(at=grant.expires_at - timedelta(seconds=1)) is True
    assert grant.is_currently_valid(at=grant.expires_at) is False

    # Model clean() rejects naive datetimes and expires_at <= starts_at
    with pytest.raises(DjangoValidationError):
        CollaborationAccessGrant(
            organization=org,
            collaboration_request=collab,
            expert=grant.expert,
            incident=staging_inc,
            approved_by=owner,
            starts_at=datetime(2026, 12, 1, 10, 0, 0),
            expires_at=datetime(2026, 12, 2, 10, 0, 0),
            status=CollaborationAccessGrant.Status.EXPIRED,
        ).clean()

    same_ts = datetime(2026, 12, 1, 10, 0, 0, tzinfo=UTC)
    with pytest.raises(DjangoValidationError):
        CollaborationAccessGrant(
            organization=org,
            collaboration_request=collab,
            expert=grant.expert,
            incident=staging_inc,
            approved_by=owner,
            starts_at=same_ts,
            expires_at=same_ts,
            status=CollaborationAccessGrant.Status.EXPIRED,
        ).clean()

    # PostgreSQL DB check constraint chk_collab_grant_exp_after_start enforces expires_at > starts_at directly
    with pytest.raises(IntegrityError), transaction.atomic():
        CollaborationAccessGrant.objects.filter(pk=grant.pk).update(
            expires_at=grant.starts_at
        )

    # Sweep does not expire before exact boundary, expires at exact expires_at, and stays idempotent
    before_expiry = expire_stale_collaborations_and_grants(
        now=grant.expires_at - timedelta(seconds=1)
    )
    assert before_expiry["expired_grants"] == 0
    grant.refresh_from_db()
    assert grant.status == CollaborationAccessGrant.Status.ACTIVE

    at_expiry = expire_stale_collaborations_and_grants(now=grant.expires_at)
    assert at_expiry["expired_grants"] == 1
    grant.refresh_from_db()
    assert grant.status == CollaborationAccessGrant.Status.EXPIRED
    assert grant.is_currently_valid(at=grant.expires_at - timedelta(seconds=1)) is False

    second_sweep = expire_stale_collaborations_and_grants(now=grant.expires_at)
    assert second_sweep["expired_grants"] == 0

    # Concurrent sweep idempotency & revoked-grant protection
    conc_inc = create_incident(
        organization=org,
        actor=owner,
        service_id=ctx["service"].id,
        environment_id=ctx["staging"].id,
        monitoring_module=CanonicalModule.SOFTWARE,
        title="Concurrent grant sweep incident",
        description="Verify concurrent expiry sweep and revocation behavior.",
        severity=LogEvent.Severity.ERROR,
    )
    conc_collab = CollaborationRequest.objects.create(
        organization=org,
        incident=conc_inc,
        title="Concurrent grant expiry check",
        problem_description="Test concurrent grant sweep.",
        requested_by=owner,
        requested_by_membership=owner_membership,
        selected_expert=grant.expert,
        is_open_marketplace=False,
        status=CollaborationRequest.Status.ACTIVE,
    )
    past_ref = timezone.now()
    conc_grant = CollaborationAccessGrant.objects.create(
        organization=org,
        collaboration_request=conc_collab,
        expert=grant.expert,
        incident=conc_inc,
        approved_by=owner,
        approved_by_membership=owner_membership,
        starts_at=past_ref - timedelta(hours=3),
        expires_at=past_ref - timedelta(minutes=1),
        status=CollaborationAccessGrant.Status.ACTIVE,
    )
    sweep_barrier = Barrier(2)

    def _sweep_worker() -> int:
        close_old_connections()
        try:
            sweep_barrier.wait()
            res = expire_stale_collaborations_and_grants(now=past_ref)
            return res["expired_grants"]
        finally:
            close_old_connections()

    with ThreadPoolExecutor(max_workers=2) as pool:
        s1 = pool.submit(_sweep_worker)
        s2 = pool.submit(_sweep_worker)
        assert s1.result() + s2.result() == 1

    conc_grant.refresh_from_db()
    assert conc_grant.status == CollaborationAccessGrant.Status.EXPIRED

    # Revoked grant (even if expired) must never be transitioned to EXPIRED by sweep
    rev_inc = create_incident(
        organization=org,
        actor=owner,
        service_id=ctx["service"].id,
        environment_id=ctx["staging"].id,
        monitoring_module=CanonicalModule.SOFTWARE,
        title="Revoked grant protection incident",
        description="Verify revoked grants stay revoked after expiry cutoff.",
        severity=LogEvent.Severity.ERROR,
    )
    rev_collab = CollaborationRequest.objects.create(
        organization=org,
        incident=rev_inc,
        title="Revoked grant protection check",
        problem_description="Test revoked grant immutability across sweeps.",
        requested_by=owner,
        requested_by_membership=owner_membership,
        selected_expert=grant.expert,
        is_open_marketplace=False,
        status=CollaborationRequest.Status.ACTIVE,
    )
    rev_grant = CollaborationAccessGrant.objects.create(
        organization=org,
        collaboration_request=rev_collab,
        expert=grant.expert,
        incident=rev_inc,
        approved_by=owner,
        approved_by_membership=owner_membership,
        starts_at=past_ref - timedelta(hours=4),
        expires_at=past_ref - timedelta(minutes=5),
        revoked_at=past_ref - timedelta(hours=1),
        revoked_by=owner,
        revoked_by_membership=owner_membership,
        revocation_reason="Revoked before expiry",
        status=CollaborationAccessGrant.Status.REVOKED,
    )
    rev_sweep = expire_stale_collaborations_and_grants(now=past_ref)
    assert rev_sweep["expired_grants"] == 0
    rev_grant.refresh_from_db()
    assert rev_grant.status == CollaborationAccessGrant.Status.REVOKED

    # accept_collaboration_proposal rejects invalid grant_duration_hours (bool, <= 0, > max)
    prop_inc = create_incident(
        organization=org,
        actor=owner,
        service_id=ctx["service"].id,
        environment_id=ctx["staging"].id,
        monitoring_module=CanonicalModule.SOFTWARE,
        title="Proposal duration validation incident",
        description="Verify grant duration boundary checks.",
        severity=LogEvent.Severity.ERROR,
    )
    prop_collab = CollaborationRequest.objects.create(
        organization=org,
        incident=prop_inc,
        title="Proposal duration validation",
        problem_description="Validate grant_duration_hours bounds.",
        requested_by=owner,
        requested_by_membership=owner_membership,
        is_open_marketplace=True,
        status=CollaborationRequest.Status.REQUESTED,
    )
    proposal = CollaborationProposal.objects.create(
        organization=org,
        collaboration_request=prop_collab,
        expert=grant.expert,
        cover_note="Investigate DB pool saturation.",
        proposed_approach="Inspect connection pool saturation metrics and statement timeouts.",
        status=CollaborationProposal.Status.SUBMITTED,
    )
    for bad_hours in (True, 0, -4, 9999):
        with pytest.raises(DRFValidationError):
            accept_collaboration_proposal(
                organization=org,
                actor=owner,
                collab_id=prop_collab.id,
                proposal_id=proposal.id,
                grant_duration_hours=bad_hours,  # type: ignore[arg-type]
            )


@pytest.mark.django_db
def test_collaboration_request_sanitization_and_redacted_placeholders() -> None:
    """Reject genuine secrets/bypass patterns on CollaborationRequest create while accepting redacted placeholders."""
    ctx = _setup_northstar_stack(prefix="crsan")
    org = ctx["org"]
    owner_client = ctx["owner_client"]
    staging_inc = ctx["staging_incident"]

    initial_count = CollaborationRequest.objects.filter(organization=org).count()

    # Genuine unredacted credentials and placeholder bypass suffixes must be rejected with HTTP 400
    secret_payloads = [
        {
            "title": "Upstream auth failure",
            "problem_description": "Observed Authorization: Bearer super_secret_prod_jwt_12345 on gateway.",
        },
        {
            "title": "Database pool leak",
            "problem_description": "DSN leaked postgres://admin:supersecret@db.internal:5432/prod in trace.",
        },
        {
            "title": "Config leak",
            "problem_description": "Captured password=PlaintextSecretPass42 during retry.",
        },
        {
            "title": "Authorization: Bearer leak_in_title_999",
            "problem_description": "Clean description text.",
        },
        {
            "title": "Bypass check 1",
            "problem_description": "Attempted Authorization: Bearer [REDACTED_TOKEN]extra suffix.",
        },
        {
            "title": "Bypass check 2",
            "problem_description": "Attempted password=[REDACTED]leaked_suffix in body.",
        },
    ]
    for bad_fields in secret_payloads:
        resp = owner_client.post(
            f"/api/v1/organizations/{org.slug}/collaborations/",
            {
                "incident_id": str(staging_inc.id),
                "required_skill_slugs": ["postgresql"],
                **bad_fields,
            },
            format="json",
        )
        assert resp.status_code == 400

    assert CollaborationRequest.objects.filter(organization=org).count() == initial_count

    # Properly redacted placeholders must be accepted cleanly with HTTP 201
    safe_resp = owner_client.post(
        f"/api/v1/organizations/{org.slug}/collaborations/",
        {
            "incident_id": str(staging_inc.id),
            "title": "Investigate redacted upstream token failure",
            "problem_description": (
                "Observed Authorization: Bearer [REDACTED_TOKEN] and [REDACTED_CONNECTION_URI] "
                "with password=[REDACTED] during incident triage."
            ),
            "required_skill_slugs": ["postgresql"],
        },
        format="json",
    )
    assert safe_resp.status_code == 201
    assert CollaborationRequest.objects.filter(organization=org).count() == initial_count + 1
