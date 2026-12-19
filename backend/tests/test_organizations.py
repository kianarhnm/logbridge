"""Phase 3 tests for Organization, Membership, Invitations, Structure, and Tenant Isolation."""

from __future__ import annotations

import hashlib
import logging
import re
from datetime import timedelta
from urllib.parse import parse_qs, urlparse

import pytest
from django.contrib.auth import get_user_model
from django.core import mail
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import IntegrityError, transaction
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.models import User as AccountUser
from apps.accounts.tokens import hash_security_token, issue_token_pair_for_user
from apps.alerts.models import Alert, AlertRule
from apps.alerts.services import create_alert_rule
from apps.collaboration.models import (
    CollaborationAccessGrant,
    CollaborationRequest,
    ExpertProfile,
)
from apps.incidents.models import Incident
from apps.incidents.services import (
    acknowledge_incident,
    add_incident_affected_service,
    create_incident,
    publish_post_incident_review,
    resolve_incident,
    upsert_post_incident_review,
)
from apps.monitoring.services import activate_organization_module, assign_service_monitoring_module
from apps.organizations.models import (
    Department,
    Organization,
    OrganizationInvitation,
    OrganizationMembership,
    Team,
    TeamMembership,
)
from apps.rbac.catalog import CanonicalModule, ScopeType
from apps.rbac.models import AuthorizationAuditLog
from apps.rbac.resource_grant_services import grant_service_access
from apps.rbac.services import (
    assign_role_to_membership,
    create_custom_role,
    record_authorization_audit,
    sync_permission_catalog,
)
from apps.services.models import Environment, Service, ServiceDependency
from apps.services.services import create_environment, create_service
from apps.slos.models import ServiceLevelObjective, SLOEvaluationSnapshot
from apps.telemetry.models import LogEvent, MetricPoint, MetricSeries, RawTelemetryRecord
from apps.telemetry.services import create_ingestion_credential

User = get_user_model()


def _create_verified_user(*, email: str, password: str = "StrongOrgPass!2026") -> AccountUser:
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


def _extract_invite_token(email_body: str) -> str:
    match = re.search(r"https?://\S+", email_body)
    assert match is not None
    parsed = urlparse(match.group(0))
    tokens = parse_qs(parsed.query).get("token", [])
    assert len(tokens) == 1
    return tokens[0]


@pytest.mark.django_db
def test_organization_creation_makes_creator_active_initial_owner() -> None:
    """Creating an organization sets onboarding status and creator's active owner membership."""
    creator = _create_verified_user(email="founder@acme.example")
    client = _auth_client(creator)

    resp = client.post(
        "/api/v1/organizations/",
        {
            "name": "Acme Cloud Ops",
            "slug": "  ACME-Cloud-Ops ",
            "legal_name": "Acme Cloud Operations Inc.",
            "country_code": "us",
        },
        format="json",
    )

    assert resp.status_code == 201
    data = resp.json()
    org_data = data["organization"]
    mem_data = data["membership"]
    assert org_data["name"] == "Acme Cloud Ops"
    assert org_data["slug"] == "acme-cloud-ops"
    assert org_data["status"] == Organization.Status.ONBOARDING
    assert org_data["country_code"] == "US"
    assert org_data["created_by"] == str(creator.id)

    assert mem_data["user_id"] == str(creator.id)
    assert mem_data["status"] == OrganizationMembership.Status.ACTIVE
    assert mem_data["is_owner"] is True
    assert mem_data["joined_at"] is not None

    # No global role leaked onto accounts.User.
    assert not hasattr(creator, "role")
    assert not hasattr(creator, "organization")


@pytest.mark.django_db
def test_multiple_organizations_per_user_multiple_users_per_org_and_duplicate_prevention() -> None:
    """A User can belong to multiple orgs, an Org can have multiple users, and duplicates fail."""
    alice = _create_verified_user(email="alice@example.com")
    bob = _create_verified_user(email="bob@example.com")

    alice_client = _auth_client(alice)
    org1_resp = alice_client.post(
        "/api/v1/organizations/",
        {"name": "Alpha Ops", "slug": "alpha-ops"},
        format="json",
    )
    org2_resp = alice_client.post(
        "/api/v1/organizations/",
        {"name": "Beta Ops", "slug": "beta-ops"},
        format="json",
    )
    assert org1_resp.status_code == 201
    assert org2_resp.status_code == 201

    org1 = Organization.objects.get(slug="alpha-ops")
    OrganizationMembership.objects.create(
        organization=org1,
        user=bob,
        status=OrganizationMembership.Status.ACTIVE,
        is_owner=False,
        joined_at=timezone.now(),
    )

    # Duplicate membership on same (organization, user) must be rejected by UniqueConstraint.
    with pytest.raises(IntegrityError), transaction.atomic():
        OrganizationMembership.objects.create(
            organization=org1,
            user=bob,
            status=OrganizationMembership.Status.ACTIVE,
            is_owner=False,
            joined_at=timezone.now(),
        )

    alice_list = alice_client.get("/api/v1/organizations/")
    assert alice_list.status_code == 200
    assert {r["organization"]["slug"] for r in alice_list.json()["results"]} == {
        "alpha-ops",
        "beta-ops",
    }

    bob_client = _auth_client(bob)
    bob_list = bob_client.get("/api/v1/organizations/")
    assert bob_list.status_code == 200
    assert [r["organization"]["slug"] for r in bob_list.json()["results"]] == ["alpha-ops"]


@pytest.mark.django_db
def test_cross_tenant_detail_and_update_isolation_idor_protection() -> None:
    """Non-members receive 404, non-owner members receive 403 on owner updates, client org_id ignored."""
    owner_a = _create_verified_user(email="owner.a@example.com")
    member_a = _create_verified_user(email="member.a@example.com")
    outsider_b = _create_verified_user(email="outsider.b@example.com")

    client_a = _auth_client(owner_a)
    assert (
        client_a.post(
            "/api/v1/organizations/",
            {"name": "Tenant Alpha", "slug": "tenant-alpha"},
            format="json",
        ).status_code
        == 201
    )
    org_a = Organization.objects.get(slug="tenant-alpha")
    OrganizationMembership.objects.create(
        organization=org_a,
        user=member_a,
        status=OrganizationMembership.Status.ACTIVE,
        is_owner=False,
        joined_at=timezone.now(),
    )

    # Outsider creates their own org B and tries IDOR against org A.
    client_b = _auth_client(outsider_b)
    assert (
        client_b.post(
            "/api/v1/organizations/",
            {"name": "Tenant Beta", "slug": "tenant-beta"},
            format="json",
        ).status_code
        == 201
    )
    assert client_b.get("/api/v1/organizations/tenant-alpha/").status_code == 404
    assert (
        client_b.patch(
            "/api/v1/organizations/tenant-alpha/",
            {"name": "Hacked"},
            format="json",
        ).status_code
        == 404
    )
    assert client_b.get("/api/v1/organizations/tenant-alpha/members/").status_code == 404

    # Even if outsider passes org A's ID inside body when hitting org B, org B stays isolated.
    dept_b_resp = client_b.post(
        "/api/v1/organizations/tenant-beta/departments/",
        {"name": "Platform", "organization_id": str(org_a.id)},
        format="json",
    )
    assert dept_b_resp.status_code == 201
    assert dept_b_resp.json()["department"]["organization"] != str(org_a.id)

    # Ordinary active member can read org detail, but cannot mutate profile (403).
    member_client = _auth_client(member_a)
    assert member_client.get("/api/v1/organizations/tenant-alpha/").status_code == 200
    assert (
        member_client.patch(
            "/api/v1/organizations/tenant-alpha/",
            {"name": "Member Edit"},
            format="json",
        ).status_code
        == 403
    )


@pytest.mark.django_db
def test_invitation_lifecycle_single_use_expiry_revocation_and_email_checks(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Invitations hash tokens, block duplicate pending invites, reject mismatches/unverified/expired/revoked."""
    caplog.set_level(logging.INFO)
    owner = _create_verified_user(email="org.owner@example.com")
    invitee = _create_verified_user(email="invitee@example.com")
    wrong_user = _create_verified_user(email="wrong.user@example.com")
    unverified_user = User.objects.create_user(
        email="unverified@example.com",
        password="ValidPassword!2026",
        account_status=AccountUser.AccountStatus.PENDING_VERIFICATION,
        is_email_verified=False,
        email_verified_at=None,
    )

    owner_client = _auth_client(owner)
    assert (
        owner_client.post(
            "/api/v1/organizations/",
            {"name": "Invite Corp", "slug": "invite-corp"},
            format="json",
        ).status_code
        == 201
    )

    invite_resp = owner_client.post(
        "/api/v1/organizations/invite-corp/invitations/",
        {"invited_email": "  INVITEE@Example.COM "},
        format="json",
    )
    assert invite_resp.status_code == 201
    invite_payload = invite_resp.json()["invitation"]
    assert "token_hash" not in invite_payload
    assert "token" not in invite_payload
    assert invite_payload["invited_email"] == "invitee@example.com"
    assert invite_payload["status"] == OrganizationInvitation.Status.PENDING

    raw_token = _extract_invite_token(mail.outbox[0].body)
    assert raw_token not in invite_resp.content.decode("utf-8")
    assert raw_token not in caplog.text

    inv_row = OrganizationInvitation.objects.get(id=invite_payload["id"])
    assert inv_row.token_hash == hash_security_token(raw_token)

    # Duplicate pending invitation for same org & email rejected.
    dup_resp = owner_client.post(
        "/api/v1/organizations/invite-corp/invitations/",
        {"invited_email": "invitee@example.com"},
        format="json",
    )
    assert dup_resp.status_code == 400

    # Unverified account cannot accept invitations (403).
    assert (
        _auth_client(unverified_user)
        .post("/api/v1/organizations/invitations/accept/", {"token": raw_token}, format="json")
        .status_code
        == 403
    )

    # Email mismatch rejected (403) without consuming invitation.
    assert (
        _auth_client(wrong_user)
        .post("/api/v1/organizations/invitations/accept/", {"token": raw_token}, format="json")
        .status_code
        == 403
    )

    # Expired invitation rejected (400).
    inv_row.expires_at = timezone.now() - timedelta(minutes=5)
    inv_row.save(update_fields=["expires_at"])
    assert (
        _auth_client(invitee)
        .post("/api/v1/organizations/invitations/accept/", {"token": raw_token}, format="json")
        .status_code
        == 400
    )

    # Restore expiry and accept cleanly -> single-use replay rejected.
    inv_row.expires_at = timezone.now() + timedelta(days=1)
    inv_row.save(update_fields=["expires_at"])
    accept_resp = _auth_client(invitee).post(
        "/api/v1/organizations/invitations/accept/",
        {"token": raw_token},
        format="json",
    )
    assert accept_resp.status_code == 200
    assert accept_resp.json()["membership"]["status"] == OrganizationMembership.Status.ACTIVE
    assert accept_resp.json()["membership"]["is_owner"] is False

    replay_resp = _auth_client(invitee).post(
        "/api/v1/organizations/invitations/accept/",
        {"token": raw_token},
        format="json",
    )
    assert replay_resp.status_code == 400

    # Revocation prevents subsequent acceptance.
    second_resp = owner_client.post(
        "/api/v1/organizations/invite-corp/invitations/",
        {"invited_email": "wrong.user@example.com"},
        format="json",
    )
    assert second_resp.status_code == 201
    second_id = second_resp.json()["invitation"]["id"]
    second_token = _extract_invite_token(mail.outbox[1].body)

    revoke_resp = owner_client.post(
        f"/api/v1/organizations/invite-corp/invitations/{second_id}/revoke/",
        {},
        format="json",
    )
    assert revoke_resp.status_code == 200
    assert revoke_resp.json()["invitation"]["status"] == OrganizationInvitation.Status.REVOKED

    assert (
        _auth_client(wrong_user)
        .post("/api/v1/organizations/invitations/accept/", {"token": second_token}, format="json")
        .status_code
        == 400
    )


@pytest.mark.django_db
def test_department_team_and_team_membership_cross_tenant_prevention() -> None:
    """Teams can exist without Departments and cannot link cross-organization Departments or Members."""
    owner_a = _create_verified_user(email="struct.a@example.com")
    owner_b = _create_verified_user(email="struct.b@example.com")

    client_a = _auth_client(owner_a)
    client_b = _auth_client(owner_b)

    client_a.post("/api/v1/organizations/", {"name": "Struct A", "slug": "struct-a"}, format="json")
    client_b.post("/api/v1/organizations/", {"name": "Struct B", "slug": "struct-b"}, format="json")

    org_a = Organization.objects.get(slug="struct-a")
    org_b = Organization.objects.get(slug="struct-b")
    mem_a = OrganizationMembership.objects.get(organization=org_a, user=owner_a)
    mem_b = OrganizationMembership.objects.get(organization=org_b, user=owner_b)

    dept_b_resp = client_b.post(
        "/api/v1/organizations/struct-b/departments/",
        {"name": "Security B"},
        format="json",
    )
    dept_b_id = dept_b_resp.json()["department"]["id"]

    # Team without department succeeds inside Org A.
    team_a_resp = client_a.post(
        "/api/v1/organizations/struct-a/teams/",
        {"name": "Core SRE"},
        format="json",
    )
    assert team_a_resp.status_code == 201
    team_a_id = team_a_resp.json()["team"]["id"]

    # Creating a team in Org A referencing Org B's department must fail.
    cross_dept = client_a.post(
        "/api/v1/organizations/struct-a/teams/",
        {"name": "Illegal Team", "department_id": dept_b_id},
        format="json",
    )
    assert cross_dept.status_code == 400

    # Adding Org B's membership to Org A's team must fail.
    cross_mem = client_a.post(
        f"/api/v1/organizations/struct-a/teams/{team_a_id}/members/",
        {"membership_id": str(mem_b.id)},
        format="json",
    )
    assert cross_mem.status_code == 400

    # Adding Org A's own active membership succeeds.
    ok_tm = client_a.post(
        f"/api/v1/organizations/struct-a/teams/{team_a_id}/members/",
        {"membership_id": str(mem_a.id)},
        format="json",
    )
    assert ok_tm.status_code == 201

    # Model-level cross-tenant validation also rejects mixed-org objects.
    dept_b = Department.objects.get(id=dept_b_id)
    team_a = Team.objects.get(id=team_a_id)
    with pytest.raises(DjangoValidationError):
        Team.objects.create(organization=org_a, department=dept_b, name="Bad Team")
    with pytest.raises(DjangoValidationError):
        TeamMembership.objects.create(
            organization=org_a,
            team=team_a,
            organization_membership=mem_b,
        )


@pytest.mark.django_db
def test_suspended_removed_memberships_and_suspended_closed_organizations() -> None:
    """Suspended/removed memberships lose access; suspended/closed orgs block mutations and keep history."""
    owner = _create_verified_user(email="lifecycle.owner@example.com")
    member = _create_verified_user(email="lifecycle.member@example.com")

    owner_client = _auth_client(owner)
    owner_client.post(
        "/api/v1/organizations/",
        {"name": "Lifecycle Org", "slug": "lifecycle-org"},
        format="json",
    )
    org = Organization.objects.get(slug="lifecycle-org")
    member_rel = OrganizationMembership.objects.create(
        organization=org,
        user=member,
        status=OrganizationMembership.Status.ACTIVE,
        is_owner=False,
        joined_at=timezone.now(),
    )

    member_client = _auth_client(member)
    assert member_client.get("/api/v1/organizations/lifecycle-org/").status_code == 200

    for bad_status in (
        OrganizationMembership.Status.SUSPENDED,
        OrganizationMembership.Status.REMOVED,
    ):
        member_rel.status = bad_status
        member_rel.save(update_fields=["status", "updated_at"])
        assert member_client.get("/api/v1/organizations/lifecycle-org/").status_code == 404
        assert member_client.get("/api/v1/organizations/").json()["results"] == []

    # Suspending organization blocks operational mutations.
    owner_client.patch(
        "/api/v1/organizations/lifecycle-org/",
        {"status": Organization.Status.SUSPENDED},
        format="json",
    )
    assert (
        owner_client.post(
            "/api/v1/organizations/lifecycle-org/departments/",
            {"name": "Blocked Dept"},
            format="json",
        ).status_code
        == 403
    )

    # Closing organization preserves historical records while blocking mutations.
    org.status = Organization.Status.CLOSED
    org.save(update_fields=["status", "updated_at"])
    detail_resp = owner_client.get("/api/v1/organizations/lifecycle-org/")
    assert detail_resp.status_code == 200
    assert detail_resp.json()["organization"]["status"] == Organization.Status.CLOSED
    assert OrganizationMembership.objects.filter(organization=org).count() == 2
    assert (
        owner_client.patch(
            "/api/v1/organizations/lifecycle-org/",
            {"name": "Cannot Rename Closed"},
            format="json",
        ).status_code
        == 403
    )


@pytest.mark.django_db
def test_organization_usage_visibility_and_audit_permissions() -> None:
    """Usage endpoint aggregates tenant-scoped counts/volumes accurately and gates audit visibility."""
    import hashlib

    sync_permission_catalog()
    owner_a = _create_verified_user(email="usage.owner.a@example.com")
    viewer_a = _create_verified_user(email="usage.viewer.a@example.com")
    plain_member_a = _create_verified_user(email="usage.plain.a@example.com")
    owner_b = _create_verified_user(email="usage.owner.b@example.com")

    client_a = _auth_client(owner_a)
    viewer_client_a = _auth_client(viewer_a)
    plain_client_a = _auth_client(plain_member_a)
    client_b = _auth_client(owner_b)

    assert (
        client_a.post(
            "/api/v1/organizations/",
            {"name": "Usage Alpha", "slug": "usage-alpha"},
            format="json",
        ).status_code
        == 201
    )
    assert (
        client_b.post(
            "/api/v1/organizations/",
            {"name": "Usage Beta", "slug": "usage-beta"},
            format="json",
        ).status_code
        == 201
    )

    org_a = Organization.objects.get(slug="usage-alpha")
    org_b = Organization.objects.get(slug="usage-beta")

    viewer_mem = OrganizationMembership.objects.create(
        organization=org_a,
        user=viewer_a,
        status=OrganizationMembership.Status.ACTIVE,
        is_owner=False,
        joined_at=timezone.now(),
    )
    viewer_role = org_a.roles.get(slug="viewer")
    assign_role_to_membership(
        organization=org_a,
        actor=owner_a,
        membership_id=viewer_mem.id,
        role_id=viewer_role.id,
    )

    # Active member with zero roles lacks organization.view -> 403
    OrganizationMembership.objects.create(
        organization=org_a,
        user=plain_member_a,
        status=OrganizationMembership.Status.ACTIVE,
        is_owner=False,
        joined_at=timezone.now(),
    )

    activate_organization_module(
        organization=org_a,
        actor=owner_a,
        module_code=CanonicalModule.SOFTWARE,
    )
    svc_a = create_service(
        organization=org_a,
        actor=owner_a,
        name="Checkout Service",
        slug="checkout-svc",
    )
    assign_service_monitoring_module(
        organization=org_a,
        service_id=svc_a.id,
        actor=owner_a,
        module_code=CanonicalModule.SOFTWARE,
    )
    prod_env = create_environment(
        organization=org_a,
        actor=owner_a,
        service_id=svc_a.id,
        name="Production",
        slug="production",
        environment_type=Environment.EnvironmentType.PRODUCTION,
        is_restricted=True,
    )
    cred_a, _ = create_ingestion_credential(
        organization=org_a,
        actor=owner_a,
        service_id=svc_a.id,
        environment_id=prod_env.id,
        name="usage-prod-ingestor",
    )
    now = timezone.now()
    raw_rec = RawTelemetryRecord.objects.create(
        organization=org_a,
        service=svc_a,
        environment=prod_env,
        credential=cred_a,
        monitoring_module=CanonicalModule.SOFTWARE,
        payload={"raw_secret": "SHOULD_NEVER_LEAK_IN_USAGE_API"},
        payload_bytes=512,
        payload_hash=hashlib.sha256(b"usage-raw-1").hexdigest(),
        processing_status=RawTelemetryRecord.ProcessingStatus.PROCESSED,
        received_at=now,
    )
    LogEvent.objects.create(
        organization=org_a,
        service=svc_a,
        environment=prod_env,
        raw_record=raw_rec,
        monitoring_module=CanonicalModule.SOFTWARE,
        event_type="ORDER_ERROR",
        severity=LogEvent.Severity.ERROR,
        message="Database timeout",
        occurred_at=now,
        received_at=now,
        fingerprint=hashlib.sha256(b"usage-log-1").hexdigest(),
    )
    create_incident(
        organization=org_a,
        actor=owner_a,
        service_id=svc_a.id,
        environment_id=prod_env.id,
        monitoring_module=CanonicalModule.SOFTWARE,
        title="Checkout latency spike",
        description="Elevated tail latency",
        severity=LogEvent.Severity.ERROR,
    )
    record_authorization_audit(
        organization=org_a,
        actor=viewer_a,
        action="incident.view_denied",
        target_type="incident",
        target_id="00000000-0000-0000-0000-000000000001",
        outcome=AuthorizationAuditLog.Outcome.DENIED,
        metadata={"secret_token": "never-expose"},
    )

    # Create service in Org B to prove strict tenant isolation
    svc_b = create_service(
        organization=org_b,
        actor=owner_b,
        name="Beta Service",
        slug="beta-svc",
    )
    assert svc_b.id is not None

    # Owner receives full usage breakdown + audit summary
    owner_resp = client_a.get("/api/v1/organizations/usage-alpha/usage/?window_days=7")
    assert owner_resp.status_code == 200
    usage = owner_resp.json()["usage"]
    assert usage["window_days"] == 7
    assert usage["organization"]["slug"] == "usage-alpha"
    assert usage["workspace"]["active_members"] == 3
    assert usage["infrastructure"]["active_services"] == 1
    assert usage["infrastructure"]["restricted_environments"] == 1
    assert usage["infrastructure"]["active_ingestion_credentials"] == 1
    assert usage["telemetry_volume"]["raw_records_24h"] == 1
    assert usage["telemetry_volume"]["processed_records_window"] == 1
    assert usage["telemetry_volume"]["payload_bytes_24h"] == 512
    assert usage["telemetry_volume"]["log_events_window"] == 1
    assert usage["operations"]["open_incidents"] == 1
    assert usage["governance_and_audit"]["audit_access_granted"] is True
    assert usage["governance_and_audit"]["denied_events_24h"] >= 1
    assert any(
        item["action"] == "incident.view_denied"
        for item in usage["governance_and_audit"]["recent_denied_actions"]
    )
    assert "SHOULD_NEVER_LEAK_IN_USAGE_API" not in owner_resp.content.decode("utf-8")

    # Viewer has organization.view but lacks audit.view -> receives usage counts, audit fields redacted/null
    viewer_resp = viewer_client_a.get("/api/v1/organizations/usage-alpha/usage/")
    assert viewer_resp.status_code == 200
    viewer_usage = viewer_resp.json()["usage"]
    assert viewer_usage["infrastructure"]["active_services"] == 1
    assert viewer_usage["governance_and_audit"]["audit_access_granted"] is False
    assert viewer_usage["governance_and_audit"]["audit_events_24h"] is None
    assert viewer_usage["governance_and_audit"]["recent_denied_actions"] == []

    # Invalid window_days -> 400; missing organization.view -> 403; cross-tenant -> 404
    assert client_a.get("/api/v1/organizations/usage-alpha/usage/?window_days=14").status_code == 400
    assert plain_client_a.get("/api/v1/organizations/usage-alpha/usage/").status_code == 403
    assert client_b.get("/api/v1/organizations/usage-alpha/usage/").status_code == 404

    # Empty dataset org returns zero counts cleanly without errors
    empty_resp = client_b.get("/api/v1/organizations/usage-beta/usage/")
    assert empty_resp.status_code == 200
    empty_usage = empty_resp.json()["usage"]
    assert empty_usage["telemetry_volume"]["raw_records_window"] == 0
    assert empty_usage["collaboration_and_knowledge"]["active_expert_grants"] == 0
    assert empty_usage["collaboration_and_knowledge"]["overdue_expert_grants"] == 0

    # Cross-tenant audit-logs -> 404; viewer lacking audit.view -> 403
    assert client_b.get("/api/v1/organizations/usage-alpha/audit-logs/").status_code == 404
    assert viewer_client_a.get("/api/v1/organizations/usage-alpha/audit-logs/").status_code == 403


@pytest.mark.django_db
def test_organization_usage_grant_lifecycle_metrics_and_windows() -> None:
    """Verify active vs future vs overdue vs revoked grant counts and 7/30/90-day windows."""
    sync_permission_catalog()
    owner = _create_verified_user(email="ugrant.owner@example.com")
    expert_user = _create_verified_user(email="ugrant.expert@external.dev")
    client = _auth_client(owner)

    assert (
        client.post(
            "/api/v1/organizations/",
            {"name": "Usage Grant Org", "slug": "usage-grant-org"},
            format="json",
        ).status_code
        == 201
    )
    org = Organization.objects.get(slug="usage-grant-org")
    owner_mem = OrganizationMembership.objects.get(organization=org, user=owner)
    activate_organization_module(
        organization=org,
        actor=owner,
        module_code=CanonicalModule.SOFTWARE,
    )
    svc = create_service(
        organization=org,
        actor=owner,
        name="Ledger API",
        slug="ledger-api",
    )
    assign_service_monitoring_module(
        organization=org,
        service_id=svc.id,
        actor=owner,
        module_code=CanonicalModule.SOFTWARE,
    )
    env = create_environment(
        organization=org,
        actor=owner,
        service_id=svc.id,
        name="Production",
        slug="production",
        environment_type=Environment.EnvironmentType.PRODUCTION,
    )
    cred, _ = create_ingestion_credential(
        organization=org,
        actor=owner,
        service_id=svc.id,
        environment_id=env.id,
        name="ugrant-ingestor",
    )
    expert = ExpertProfile.objects.create(
        user=expert_user,
        headline="Distributed Ledger Specialist",
        availability_status=ExpertProfile.AvailabilityStatus.AVAILABLE,
    )

    now = timezone.now()

    def _make_collab_for_incident(title: str) -> tuple[object, CollaborationRequest]:
        inc = create_incident(
            organization=org,
            actor=owner,
            service_id=svc.id,
            environment_id=env.id,
            monitoring_module=CanonicalModule.SOFTWARE,
            title=title,
            description=title,
            severity=LogEvent.Severity.ERROR,
        )
        req = CollaborationRequest.objects.create(
            organization=org,
            incident=inc,
            title=title,
            problem_description="Grant usage metric test.",
            requested_by=owner,
            requested_by_membership=owner_mem,
            selected_expert=expert,
            is_open_marketplace=False,
            status=CollaborationRequest.Status.ACTIVE,
        )
        return inc, req

    # 1. Active and currently valid grant (started in past, expires in future) -> active=1, overdue=0
    inc_active, req_active = _make_collab_for_incident("Active grant incident")
    CollaborationAccessGrant.objects.create(
        organization=org,
        collaboration_request=req_active,
        expert=expert,
        incident=inc_active,
        approved_by=owner,
        approved_by_membership=owner_mem,
        starts_at=now - timedelta(hours=1),
        expires_at=now + timedelta(hours=12),
        status=CollaborationAccessGrant.Status.ACTIVE,
    )

    # 2. Future-starting grant -> NOT counted in active_expert_grants or overdue_expert_grants
    inc_future, req_future = _make_collab_for_incident("Future grant incident")
    CollaborationAccessGrant.objects.create(
        organization=org,
        collaboration_request=req_future,
        expert=expert,
        incident=inc_future,
        approved_by=owner,
        approved_by_membership=owner_mem,
        starts_at=now + timedelta(hours=2),
        expires_at=now + timedelta(hours=10),
        status=CollaborationAccessGrant.Status.ACTIVE,
    )

    # 3. Expired but not revoked grant (boundary expires_at <= now) -> overdue=1, NOT active
    inc_overdue, req_overdue = _make_collab_for_incident("Overdue grant incident")
    CollaborationAccessGrant.objects.create(
        organization=org,
        collaboration_request=req_overdue,
        expert=expert,
        incident=inc_overdue,
        approved_by=owner,
        approved_by_membership=owner_mem,
        starts_at=now - timedelta(hours=4),
        expires_at=now - timedelta(seconds=1),
        status=CollaborationAccessGrant.Status.ACTIVE,
    )

    # 4. Revoked and expired grant -> NEVER counted in active or overdue
    inc_revoked, req_revoked = _make_collab_for_incident("Revoked expired grant incident")
    CollaborationAccessGrant.objects.create(
        organization=org,
        collaboration_request=req_revoked,
        expert=expert,
        incident=inc_revoked,
        approved_by=owner,
        approved_by_membership=owner_mem,
        starts_at=now - timedelta(hours=6),
        expires_at=now - timedelta(hours=1),
        revoked_at=now - timedelta(hours=2),
        revoked_by=owner,
        revoked_by_membership=owner_mem,
        revocation_reason="Revoked prior to expiry",
        status=CollaborationAccessGrant.Status.REVOKED,
    )

    # 5. Edge case: row with revoked_at set and expired even if status remained ACTIVE -> NEVER overdue
    inc_anom, req_anom = _make_collab_for_incident("Revoked timestamp guard incident")
    anom_grant = CollaborationAccessGrant.objects.create(
        organization=org,
        collaboration_request=req_anom,
        expert=expert,
        incident=inc_anom,
        approved_by=owner,
        approved_by_membership=owner_mem,
        starts_at=now - timedelta(hours=6),
        expires_at=now - timedelta(hours=1),
        status=CollaborationAccessGrant.Status.ACTIVE,
    )
    CollaborationAccessGrant.objects.filter(pk=anom_grant.pk).update(
        revoked_at=now - timedelta(hours=2),
    )

    # Telemetry records at 2d, 15d, and 45d ago to test 7/30/90d rolling window boundaries
    for tag, age_days in (("2d", 2), ("15d", 15), ("45d", 45)):
        RawTelemetryRecord.objects.create(
            organization=org,
            service=svc,
            environment=env,
            credential=cred,
            monitoring_module=CanonicalModule.SOFTWARE,
            payload={"tag": tag},
            payload_bytes=100,
            payload_hash=hashlib.sha256(f"win-{tag}".encode()).hexdigest(),
            processing_status=RawTelemetryRecord.ProcessingStatus.PROCESSED,
            received_at=now - timedelta(days=age_days),
        )

    resp_7 = client.get("/api/v1/organizations/usage-grant-org/usage/?window_days=7")
    assert resp_7.status_code == 200
    data_7 = resp_7.json()["usage"]
    assert data_7["collaboration_and_knowledge"]["active_expert_grants"] == 1
    assert data_7["collaboration_and_knowledge"]["overdue_expert_grants"] == 1
    assert data_7["telemetry_volume"]["raw_records_window"] == 1
    assert data_7["telemetry_volume"]["payload_bytes_window"] == 100

    resp_30 = client.get("/api/v1/organizations/usage-grant-org/usage/?window_days=30")
    assert resp_30.status_code == 200
    data_30 = resp_30.json()["usage"]
    assert data_30["telemetry_volume"]["raw_records_window"] == 2
    assert data_30["telemetry_volume"]["payload_bytes_window"] == 200

    resp_90 = client.get("/api/v1/organizations/usage-grant-org/usage/?window_days=90")
    assert resp_90.status_code == 200
    data_90 = resp_90.json()["usage"]
    assert data_90["telemetry_volume"]["raw_records_window"] == 3
    assert data_90["telemetry_volume"]["payload_bytes_window"] == 300


@pytest.mark.django_db
def test_unified_operations_overview_metrics_ranges_and_rbac_isolation() -> None:
    """Verify Unified Operations Overview aggregation, time ranges, honest nulls, and tenant/RBAC boundaries."""
    sync_permission_catalog()
    owner = _create_verified_user(email="ops.owner@example.com")
    viewer = _create_verified_user(email="ops.viewer@example.com")
    plain_member = _create_verified_user(email="ops.plain@example.com")
    outsider = _create_verified_user(email="ops.outsider@example.com")

    owner_client = _auth_client(owner)
    outsider_client = _auth_client(outsider)
    assert (
        owner_client.post(
            "/api/v1/organizations/",
            {"name": "Ops Alpha", "slug": "ops-alpha"},
            format="json",
        ).status_code
        == 201
    )
    assert (
        outsider_client.post(
            "/api/v1/organizations/",
            {"name": "Ops Beta", "slug": "ops-beta"},
            format="json",
        ).status_code
        == 201
    )
    org = Organization.objects.get(slug="ops-alpha")

    # Empty org: honest zero counts and None for error_rate/latency/availability
    empty_res = owner_client.get("/api/v1/organizations/ops-alpha/operations/overview/")
    assert empty_res.status_code == 200
    empty_ov = empty_res.json()["overview"]
    assert empty_ov["range"] == "24h"
    assert empty_ov["overall_health"]["status"] == "no_data"
    assert empty_ov["overall_health"]["total_services"] == 0
    assert empty_ov["telemetry"]["error_rate_pct"] is None
    assert empty_ov["telemetry"]["latency_avg_ms"] is None
    assert empty_ov["telemetry"]["latency_p95_ms"] is None
    assert empty_ov["telemetry"]["latency_source"] == "none"
    assert empty_ov["slos"]["availability_pct"] is None
    assert empty_ov["slos"]["availability_source"] == "none"

    # Invalid range returns 400
    assert (
        owner_client.get("/api/v1/organizations/ops-alpha/operations/overview/?range=99d").status_code
        == 400
    )

    # Cross-tenant returns 404; member without organization.view returns 403
    assert outsider_client.get("/api/v1/organizations/ops-alpha/operations/overview/").status_code == 404
    OrganizationMembership.objects.create(
        organization=org,
        user=plain_member,
        status=OrganizationMembership.Status.ACTIVE,
        is_owner=False,
        joined_at=timezone.now(),
    )
    assert _auth_client(plain_member).get("/api/v1/organizations/ops-alpha/operations/overview/").status_code == 403

    # Seed services, monitoring module, dependencies, telemetry, alerts, incidents, SLOs
    activate_organization_module(
        organization=org,
        actor=owner,
        module_code=CanonicalModule.SOFTWARE,
    )
    svc_api = create_service(
        organization=org,
        actor=owner,
        name="Checkout API",
        slug="checkout-api",
        criticality=Service.Criticality.TIER_1_CRITICAL,
    )
    svc_db = create_service(
        organization=org,
        actor=owner,
        name="Orders DB",
        slug="orders-db",
        criticality=Service.Criticality.TIER_1_CRITICAL,
    )
    for svc in (svc_api, svc_db):
        assign_service_monitoring_module(
            organization=org,
            service_id=svc.id,
            actor=owner,
            module_code=CanonicalModule.SOFTWARE,
        )

    env_api_prod = create_environment(
        organization=org,
        actor=owner,
        service_id=svc_api.id,
        name="Production",
        slug="production",
        environment_type=Environment.EnvironmentType.PRODUCTION,
    )
    env_db_prod = create_environment(
        organization=org,
        actor=owner,
        service_id=svc_db.id,
        name="Production",
        slug="production",
        environment_type=Environment.EnvironmentType.PRODUCTION,
    )
    cred_api, _ = create_ingestion_credential(
        organization=org,
        actor=owner,
        service_id=svc_api.id,
        environment_id=env_api_prod.id,
        name="checkout-prod-key",
    )
    ServiceDependency.objects.create(
        source_service=svc_api,
        target_service=svc_db,
        dependency_type=ServiceDependency.DependencyType.HARD,
        protocol=ServiceDependency.Protocol.SQL,
        status=ServiceDependency.Status.ACTIVE,
        created_by=owner,
    )

    now = timezone.now()
    raw_rec = RawTelemetryRecord.objects.create(
        organization=org,
        service=svc_api,
        environment=env_api_prod,
        credential=cred_api,
        monitoring_module=CanonicalModule.SOFTWARE,
        payload={"batch": "ops-overview"},
        payload_bytes=256,
        payload_hash=hashlib.sha256(b"ops-overview-batch").hexdigest(),
        processing_status=RawTelemetryRecord.ProcessingStatus.PROCESSED,
        received_at=now,
    )
    # 2 recent logs (1 error, 1 info -> 50% in 1h) + 1 older log 3d ago (info -> 33.33% in 7d)
    for idx, (sev, occ) in enumerate(
        (
            (LogEvent.Severity.CRITICAL, now - timedelta(minutes=10)),
            (LogEvent.Severity.INFO, now - timedelta(minutes=5)),
            (LogEvent.Severity.INFO, now - timedelta(days=3)),
        )
    ):
        LogEvent.objects.create(
            organization=org,
            service=svc_api,
            environment=env_api_prod,
            raw_record=raw_rec,
            monitoring_module=CanonicalModule.SOFTWARE,
            event_type="http.request",
            severity=sev,
            message=f"log-{idx}",
            occurred_at=occ,
            received_at=occ,
            attributes={"duration_ms": 100 + idx * 50},
            fingerprint=hashlib.sha256(f"ops-log-{idx}".encode()).hexdigest(),
        )

    series = MetricSeries.objects.create(
        organization=org,
        service=svc_api,
        environment=env_api_prod,
        name="http.server.request.duration",
        unit="ms",
        metric_type=MetricSeries.MetricType.GAUGE,
        series_fingerprint=hashlib.sha256(b"latency-series").hexdigest(),
        last_point_at=now - timedelta(minutes=5),
        last_value=200.0,
    )
    for idx, (val, ts) in enumerate(
        (
            (100.0, now - timedelta(minutes=15)),
            (200.0, now - timedelta(minutes=5)),
        )
    ):
        MetricPoint.objects.create(
            organization=org,
            service=svc_api,
            environment=env_api_prod,
            series=series,
            raw_record=raw_rec,
            timestamp=ts,
            value=val,
            point_fingerprint=hashlib.sha256(f"latency-pt-{idx}".encode()).hexdigest(),
        )

    # Also ingest telemetry for svc_db so svc_db is classified as healthy
    cred_db, _ = create_ingestion_credential(
        organization=org,
        actor=owner,
        service_id=svc_db.id,
        environment_id=env_db_prod.id,
        name="orders-db-key",
    )
    raw_db = RawTelemetryRecord.objects.create(
        organization=org,
        service=svc_db,
        environment=env_db_prod,
        credential=cred_db,
        monitoring_module=CanonicalModule.SOFTWARE,
        payload={"ok": True},
        payload_bytes=64,
        payload_hash=hashlib.sha256(b"ops-db-raw").hexdigest(),
        processing_status=RawTelemetryRecord.ProcessingStatus.PROCESSED,
        received_at=now,
    )
    LogEvent.objects.create(
        organization=org,
        service=svc_db,
        environment=env_db_prod,
        raw_record=raw_db,
        monitoring_module=CanonicalModule.SOFTWARE,
        event_type="db.health",
        severity=LogEvent.Severity.INFO,
        message="db healthy",
        occurred_at=now - timedelta(minutes=2),
        received_at=now - timedelta(minutes=2),
        fingerprint=hashlib.sha256(b"ops-db-log").hexdigest(),
    )

    rule = create_alert_rule(
        organization=org,
        actor=owner,
        service_id=svc_api.id,
        environment_id=env_api_prod.id,
        monitoring_module=CanonicalModule.SOFTWARE,
        name="Checkout Critical Rule",
        rule_type=AlertRule.RuleType.EVENT_MATCH,
        condition_config={"severity_in": ["critical"]},
        severity=LogEvent.Severity.CRITICAL,
    )
    Alert.objects.create(
        organization=org,
        service=svc_api,
        environment=env_api_prod,
        rule=rule,
        monitoring_module=CanonicalModule.SOFTWARE,
        title="Checkout 5xx Critical",
        severity=LogEvent.Severity.CRITICAL,
        status=Alert.Status.OPEN,
        first_detected_at=now - timedelta(minutes=12),
        last_detected_at=now - timedelta(minutes=3),
        fingerprint=hashlib.sha256(b"ops-alert-open").hexdigest(),
    )
    Alert.objects.create(
        organization=org,
        service=svc_api,
        environment=env_api_prod,
        rule=rule,
        monitoring_module=CanonicalModule.SOFTWARE,
        title="Checkout Slow Queries",
        severity=LogEvent.Severity.WARNING,
        status=Alert.Status.ACKNOWLEDGED,
        first_detected_at=now - timedelta(minutes=20),
        last_detected_at=now - timedelta(minutes=8),
        acknowledged_at=now - timedelta(minutes=6),
        acknowledged_by=owner,
        fingerprint=hashlib.sha256(b"ops-alert-ack").hexdigest(),
    )

    create_incident(
        organization=org,
        actor=owner,
        service_id=svc_api.id,
        environment_id=env_api_prod.id,
        monitoring_module=CanonicalModule.SOFTWARE,
        title="Checkout Production Outage",
        description="5xx burst detected on checkout",
        severity=LogEvent.Severity.CRITICAL,
    )

    slo = ServiceLevelObjective.objects.create(
        organization=org,
        service=svc_api,
        environment=env_api_prod,
        monitoring_module=CanonicalModule.SOFTWARE,
        name="Checkout Availability",
        sli_type=ServiceLevelObjective.SLIType.AVAILABILITY,
        target_pct=99.9,
        window_days=30,
        created_by=owner,
    )
    SLOEvaluationSnapshot.objects.create(
        organization=org,
        slo=slo,
        window_start=now - timedelta(days=30),
        window_end=now,
        evaluated_at=now - timedelta(minutes=1),
        data_status=SLOEvaluationSnapshot.DataStatus.BREACHING,
        sli_value=99.4,
        target_pct=99.9,
        allowed_error_budget_pct=0.1,
        is_meeting_target=False,
    )

    ov_1h_resp = owner_client.get("/api/v1/organizations/ops-alpha/operations/overview/?range=1h")
    assert ov_1h_resp.status_code == 200
    ov_1h = ov_1h_resp.json()["overview"]
    assert ov_1h["range"] == "1h"
    assert ov_1h["overall_health"]["status"] == "critical"
    assert ov_1h["overall_health"]["total_services"] == 2
    assert ov_1h["overall_health"]["degraded_services"] == 1
    assert ov_1h["overall_health"]["healthy_services"] == 1
    assert ov_1h["overall_health"]["critical_services_total"] == 2
    assert ov_1h["overall_health"]["critical_services_degraded"] == 1
    assert ov_1h["alerts"]["total_active"] == 2
    assert ov_1h["alerts"]["active_unacknowledged"] == 1
    assert ov_1h["alerts"]["acknowledged"] == 1
    assert ov_1h["alerts"]["critical_active"] == 1
    assert ov_1h["incidents"]["total_active"] == 1
    assert ov_1h["incidents"]["critical_open"] == 1
    assert ov_1h["telemetry"]["log_events_count"] == 3  # 2 svc_api + 1 svc_db in 1h
    assert ov_1h["telemetry"]["error_log_events_count"] == 1
    assert ov_1h["telemetry"]["error_rate_pct"] == 33.33
    assert ov_1h["telemetry"]["latency_source"] == "metrics"
    assert ov_1h["telemetry"]["latency_avg_ms"] == 150.0
    assert ov_1h["telemetry"]["latency_p95_ms"] == 195.0
    assert ov_1h["slos"]["availability_pct"] == 99.4
    assert ov_1h["slos"]["breaching"] == 1
    assert ov_1h["dependencies"]["total_active"] == 1
    assert ov_1h["dependencies"]["impacted_edges"] == 1
    assert len(ov_1h["recent_events"]) >= 2

    # 7d range includes the 3d-old log event as well
    ov_7d_resp = owner_client.get("/api/v1/organizations/ops-alpha/operations/overview/?range=7d")
    assert ov_7d_resp.status_code == 200
    ov_7d = ov_7d_resp.json()["overview"]
    assert ov_7d["telemetry"]["log_events_count"] == 4
    assert ov_7d["telemetry"]["error_rate_pct"] == 25.0

    # Active member with organization.view only (no service/incident/alert/telemetry permissions)
    viewer_mem = OrganizationMembership.objects.create(
        organization=org,
        user=viewer,
        status=OrganizationMembership.Status.ACTIVE,
        is_owner=False,
        joined_at=timezone.now(),
    )
    org_view_role = create_custom_role(
        organization=org,
        actor=owner,
        name="Org Shell Viewer",
        permission_codes=["organization.view"],
    )
    assign_role_to_membership(
        organization=org,
        actor=owner,
        membership_id=viewer_mem.id,
        role_id=org_view_role.id,
    )
    masked_resp = _auth_client(viewer).get("/api/v1/organizations/ops-alpha/operations/overview/")
    assert masked_resp.status_code == 200
    masked = masked_resp.json()["overview"]
    assert masked["permissions"]["services_visible"] is False
    assert masked["permissions"]["alerts_visible"] is False
    assert masked["permissions"]["incidents_visible"] is False
    assert masked["permissions"]["telemetry_logs_visible"] is False
    assert masked["services"] == []
    assert masked["alerts"]["total_active"] == 0
    assert masked["incidents"]["total_active"] == 0
    assert masked["telemetry"]["error_rate_pct"] is None
    assert masked["telemetry"]["latency_avg_ms"] is None
    assert masked["recent_events"] == []

    # Member with organization.view + service.view ONLY (no incident/alert/slo/telemetry permissions)
    # sees service rows but health_status stays 'unknown' with zero cross-domain incident/SLO leaks.
    svc_only_user = _create_verified_user(email="ops.svconly@example.com")
    svc_only_mem = OrganizationMembership.objects.create(
        organization=org,
        user=svc_only_user,
        status=OrganizationMembership.Status.ACTIVE,
        is_owner=False,
        joined_at=timezone.now(),
    )
    svc_only_role = create_custom_role(
        organization=org,
        actor=owner,
        name="Ops Service Shell Viewer",
        permission_codes=["organization.view", "service.view"],
    )
    assign_role_to_membership(
        organization=org,
        actor=owner,
        membership_id=svc_only_mem.id,
        role_id=svc_only_role.id,
    )
    svc_shell_role = create_custom_role(
        organization=org,
        actor=owner,
        name="Service Shell Resource Viewer",
        scope_type=ScopeType.SERVICE,
        permission_codes=["service.view"],
    )
    for target_svc in (svc_api, svc_db):
        grant_service_access(
            organization=org,
            actor=owner,
            service_id=target_svc.id,
            organization_membership_id=svc_only_mem.id,
            role_ids=[svc_shell_role.id],
        )
    svc_masked = _auth_client(svc_only_user).get(
        "/api/v1/organizations/ops-alpha/operations/overview/"
    ).json()["overview"]
    assert svc_masked["permissions"]["services_visible"] is True
    assert svc_masked["permissions"]["incidents_visible"] is False
    assert svc_masked["permissions"]["slos_visible"] is False
    assert len(svc_masked["services"]) == 2
    assert all(s["health_status"] == "unknown" for s in svc_masked["services"])
    assert all(s["health_reasons"] == [] for s in svc_masked["services"])
    assert all(s["active_incidents_count"] == 0 for s in svc_masked["services"])
    assert all(s["active_alerts_count"] == 0 for s in svc_masked["services"])
    assert all(s["slo_count"] == 0 for s in svc_masked["services"])
    assert all(s["breaching_slo_count"] == 0 for s in svc_masked["services"])
    assert svc_masked["overall_health"]["degraded_services"] == 0


@pytest.mark.django_db
def test_operations_overview_phase43_mtta_mttr_trends_affected_services_and_linked_alerts() -> None:
    """Phase 4.3 overview exposes accurate MTTA/MTTR (null without samples), trends, affected services, and postmortems."""
    sync_permission_catalog()
    owner = _create_verified_user(email="ops43.owner@logbridge.dev")
    owner_client = _auth_client(owner)

    create_resp = owner_client.post(
        "/api/v1/organizations/",
        {"name": "Ops43 Org", "slug": "ops-43"},
        format="json",
    )
    assert create_resp.status_code == 201
    org = Organization.objects.get(slug="ops-43")
    activate_organization_module(
        organization=org,
        actor=owner,
        module_code=CanonicalModule.SOFTWARE,
    )

    svc_primary = create_service(organization=org, actor=owner, name="Payments API", slug="payments-api")
    svc_secondary = create_service(organization=org, actor=owner, name="Ledger Worker", slug="ledger-worker")
    assign_service_monitoring_module(
        organization=org,
        service_id=svc_primary.id,
        actor=owner,
        module_code=CanonicalModule.SOFTWARE,
    )
    assign_service_monitoring_module(
        organization=org,
        service_id=svc_secondary.id,
        actor=owner,
        module_code=CanonicalModule.SOFTWARE,
    )

    # Before any acked/resolved incidents, MTTA/MTTR must be honestly None (never fabricated 0)
    empty_ov = owner_client.get("/api/v1/organizations/ops-43/operations/overview/?range=24h").json()["overview"]
    assert empty_ov["incidents"]["mtta_minutes"] is None
    assert empty_ov["incidents"]["mtta_sample_count"] == 0
    assert empty_ov["incidents"]["mttr_minutes"] is None
    assert empty_ov["incidents"]["mttr_sample_count"] == 0

    rule = create_alert_rule(
        organization=org,
        actor=owner,
        service_id=svc_primary.id,
        monitoring_module=CanonicalModule.SOFTWARE,
        name="Payments 503 Rule",
        rule_type=AlertRule.RuleType.EVENT_MATCH,
        condition_config={"severity_in": ["critical"]},
        severity=LogEvent.Severity.CRITICAL,
    )
    alert_now = timezone.now()
    alert = Alert.objects.create(
        organization=org,
        service=svc_primary,
        rule=rule,
        monitoring_module=CanonicalModule.SOFTWARE,
        title="Payments 503 Burst",
        severity=LogEvent.Severity.CRITICAL,
        status=Alert.Status.OPEN,
        first_detected_at=alert_now,
        last_detected_at=alert_now,
        fingerprint=hashlib.sha256(b"ops43-alert").hexdigest(),
    )

    # Create active incident linked to alert + secondary affected service
    active_inc = create_incident(
        organization=org,
        actor=owner,
        service_id=svc_primary.id,
        monitoring_module=CanonicalModule.SOFTWARE,
        title="Payments Outage",
        severity=LogEvent.Severity.CRITICAL,
        source_alert_id=alert.id,
    )
    add_incident_affected_service(
        organization=org,
        actor=owner,
        incident_id=active_inc.id,
        service_id=svc_secondary.id,
        impact_role="downstream",
    )

    # Create second incident, ack at +10m and resolve at +30m cleanly via timestamps
    now = timezone.now()
    resolved_inc = create_incident(
        organization=org,
        actor=owner,
        service_id=svc_primary.id,
        monitoring_module=CanonicalModule.SOFTWARE,
        title="Payments Timeout Resolved",
        severity=LogEvent.Severity.ERROR,
    )
    resolved_inc = acknowledge_incident(organization=org, actor=owner, incident_id=resolved_inc.id)
    resolved_inc = resolve_incident(
        organization=org,
        actor=owner,
        incident_id=resolved_inc.id,
        resolution_summary="Scaled workers.",
    )
    Incident.objects.filter(pk=resolved_inc.pk).update(
        first_detected_at=now - timedelta(minutes=40),
        acknowledged_at=now - timedelta(minutes=30),
        resolved_at=now - timedelta(minutes=10),
    )

    upsert_post_incident_review(
        organization=org,
        actor=owner,
        incident_id=resolved_inc.id,
        data={"summary": "Workers saturated.", "root_cause": "Queue depth limit."},
    )
    publish_post_incident_review(organization=org, actor=owner, incident_id=resolved_inc.id)

    ov_resp = owner_client.get("/api/v1/organizations/ops-43/operations/overview/?range=24h")
    assert ov_resp.status_code == 200
    inc_data = ov_resp.json()["overview"]["incidents"]
    alerts_data = ov_resp.json()["overview"]["alerts"]

    assert inc_data["mtta_sample_count"] == 1
    assert inc_data["mtta_minutes"] == 10.0
    assert inc_data["mttr_sample_count"] == 1
    assert inc_data["mttr_minutes"] == 30.0
    assert inc_data["resolved_or_closed_in_window"] == 1
    assert inc_data["unacknowledged_incidents"] == 1
    assert inc_data["severity_distribution"]["critical"] == 1
    assert inc_data["postmortem_summary"]["published"] == 1
    assert len(inc_data["trends"]) == 12
    assert sum(b["created_count"] for b in inc_data["trends"]) >= 1
    assert sum(b["resolved_count"] for b in inc_data["trends"]) == 1

    aff_slugs = {item["service_slug"]: item for item in inc_data["affected_services_summary"]}
    assert "payments-api" in aff_slugs
    assert aff_slugs["payments-api"]["active_incidents_count"] == 1
    assert aff_slugs["payments-api"]["impacted_incidents_count"] == 0
    assert aff_slugs["payments-api"]["critical_incidents_count"] == 1
    assert "ledger-worker" in aff_slugs
    assert aff_slugs["ledger-worker"]["active_incidents_count"] == 0
    assert aff_slugs["ledger-worker"]["impacted_incidents_count"] == 1
    assert aff_slugs["ledger-worker"]["critical_incidents_count"] == 1

    # Alert recent_active exposes linked_incident_id
    alert_item = next(a for a in alerts_data["recent_active"] if a["id"] == str(alert.id))
    assert alert_item["linked_incident_id"] == str(active_inc.id)
    assert alert_item["linked_incident_title"] == "Payments Outage"


@pytest.mark.django_db
def test_operations_overview_affected_services_multiple_duplicates_rbac_and_isolation() -> None:
    """affected_services_summary separates focal vs impacted counts, deduplicates updates, and enforces RBAC/tenant isolation."""
    sync_permission_catalog()
    owner_a = _create_verified_user(email="aff.owner.a@logbridge.dev")
    scoped_user = _create_verified_user(email="aff.scoped@logbridge.dev")
    owner_b = _create_verified_user(email="aff.owner.b@logbridge.dev")

    client_a = _auth_client(owner_a)
    client_b = _auth_client(owner_b)
    assert (
        client_a.post(
            "/api/v1/organizations/",
            {"name": "Aff Org A", "slug": "aff-org-a"},
            format="json",
        ).status_code
        == 201
    )
    assert (
        client_b.post(
            "/api/v1/organizations/",
            {"name": "Aff Org B", "slug": "aff-org-b"},
            format="json",
        ).status_code
        == 201
    )
    org_a = Organization.objects.get(slug="aff-org-a")
    activate_organization_module(
        organization=org_a,
        actor=owner_a,
        module_code=CanonicalModule.SOFTWARE,
    )

    svc_focal = create_service(organization=org_a, actor=owner_a, name="Gateway", slug="gateway")
    svc_down = create_service(organization=org_a, actor=owner_a, name="Ledger Worker", slug="ledger-worker")
    for s in (svc_focal, svc_down):
        assign_service_monitoring_module(
            organization=org_a,
            service_id=s.id,
            actor=owner_a,
            module_code=CanonicalModule.SOFTWARE,
        )

    inc1 = create_incident(
        organization=org_a,
        actor=owner_a,
        service_id=svc_focal.id,
        monitoring_module=CanonicalModule.SOFTWARE,
        title="Gateway Timeout 1",
        severity=LogEvent.Severity.CRITICAL,
    )
    inc2 = create_incident(
        organization=org_a,
        actor=owner_a,
        service_id=svc_focal.id,
        monitoring_module=CanonicalModule.SOFTWARE,
        title="Gateway Error 2",
        severity=LogEvent.Severity.ERROR,
    )
    # Attach ledger-worker twice on inc1 (idempotent upsert) and once on inc2
    add_incident_affected_service(
        organization=org_a,
        actor=owner_a,
        incident_id=inc1.id,
        service_id=svc_down.id,
        impact_role="downstream",
    )
    add_incident_affected_service(
        organization=org_a,
        actor=owner_a,
        incident_id=inc1.id,
        service_id=svc_down.id,
        impact_role="impacted",
        notes="updated role",
    )
    add_incident_affected_service(
        organization=org_a,
        actor=owner_a,
        incident_id=inc2.id,
        service_id=svc_down.id,
        impact_role="downstream",
    )

    owner_ov = client_a.get("/api/v1/organizations/aff-org-a/operations/overview/?range=24h")
    assert owner_ov.status_code == 200
    owner_aff = {item["service_slug"]: item for item in owner_ov.json()["overview"]["incidents"]["affected_services_summary"]}
    assert owner_aff["gateway"]["active_incidents_count"] == 2
    assert owner_aff["gateway"]["impacted_incidents_count"] == 0
    assert owner_aff["gateway"]["critical_incidents_count"] == 1
    assert owner_aff["ledger-worker"]["active_incidents_count"] == 0
    assert owner_aff["ledger-worker"]["impacted_incidents_count"] == 2
    assert owner_aff["ledger-worker"]["critical_incidents_count"] == 1

    # Scoped member viewing ONLY gateway must NOT see ledger-worker in affected_services_summary
    scoped_mem = OrganizationMembership.objects.create(
        organization=org_a,
        user=scoped_user,
        status=OrganizationMembership.Status.ACTIVE,
        is_owner=False,
        joined_at=timezone.now(),
    )
    org_view_role = create_custom_role(
        organization=org_a,
        actor=owner_a,
        name="Aff Org Viewer",
        permission_codes=["organization.view"],
    )
    assign_role_to_membership(
        organization=org_a,
        actor=owner_a,
        membership_id=scoped_mem.id,
        role_id=org_view_role.id,
    )
    svc_role = create_custom_role(
        organization=org_a,
        actor=owner_a,
        name="Aff Gateway Incident Viewer",
        scope_type=ScopeType.SERVICE,
        permission_codes=["service.view", "incident.view"],
    )
    grant_service_access(
        organization=org_a,
        actor=owner_a,
        service_id=svc_focal.id,
        organization_membership_id=scoped_mem.id,
        role_ids=[svc_role.id],
    )
    scoped_ov = _auth_client(scoped_user).get("/api/v1/organizations/aff-org-a/operations/overview/?range=24h")
    assert scoped_ov.status_code == 200
    scoped_aff = {item["service_slug"]: item for item in scoped_ov.json()["overview"]["incidents"]["affected_services_summary"]}
    assert "gateway" in scoped_aff
    assert scoped_aff["gateway"]["active_incidents_count"] == 2
    assert "ledger-worker" not in scoped_aff

    # Separate tenant sees zero cross-org affected services and gets 404 on org_a overview
    b_ov = client_b.get("/api/v1/organizations/aff-org-b/operations/overview/?range=24h")
    assert b_ov.status_code == 200
    assert b_ov.json()["overview"]["incidents"]["affected_services_summary"] == []
    assert client_b.get("/api/v1/organizations/aff-org-a/operations/overview/?range=24h").status_code == 404


@pytest.mark.django_db
def test_operations_overview_trend_buckets_all_ranges_and_boundaries() -> None:
    """Verify exact bucket count, interval spacing, and contiguous boundaries for 1h, 24h, 7d, 30d."""
    from datetime import datetime

    sync_permission_catalog()
    owner = _create_verified_user(email="buckets.owner@logbridge.dev")
    client = _auth_client(owner)
    assert (
        client.post(
            "/api/v1/organizations/",
            {"name": "Buckets Org", "slug": "buckets-org"},
            format="json",
        ).status_code
        == 201
    )

    expected = {
        "1h": (6, timedelta(minutes=10)),
        "24h": (12, timedelta(hours=2)),
        "7d": (7, timedelta(days=1)),
        "30d": (6, timedelta(days=5)),
    }
    for range_key, (expected_count, expected_step) in expected.items():
        resp = client.get(f"/api/v1/organizations/buckets-org/operations/overview/?range={range_key}")
        assert resp.status_code == 200
        overview = resp.json()["overview"]
        trends = overview["incidents"]["trends"]
        assert len(trends) == expected_count
        window_start = datetime.fromisoformat(overview["window_start"])
        window_end = datetime.fromisoformat(overview["window_end"])
        assert datetime.fromisoformat(trends[0]["bucket_start"]) == window_start
        assert datetime.fromisoformat(trends[-1]["bucket_end"]) == window_end
        for idx in range(expected_count - 1):
            cur_start = datetime.fromisoformat(trends[idx]["bucket_start"])
            cur_end = datetime.fromisoformat(trends[idx]["bucket_end"])
            next_start = datetime.fromisoformat(trends[idx + 1]["bucket_start"])
            assert cur_end == next_start
            assert (cur_end - cur_start) == expected_step

