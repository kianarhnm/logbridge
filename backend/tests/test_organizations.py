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
from apps.collaboration.models import (
    CollaborationAccessGrant,
    CollaborationRequest,
    ExpertProfile,
)
from apps.incidents.services import create_incident
from apps.monitoring.services import activate_organization_module, assign_service_monitoring_module
from apps.organizations.models import (
    Department,
    Organization,
    OrganizationInvitation,
    OrganizationMembership,
    Team,
    TeamMembership,
)
from apps.rbac.catalog import CanonicalModule
from apps.rbac.models import AuthorizationAuditLog
from apps.rbac.services import (
    assign_role_to_membership,
    record_authorization_audit,
    sync_permission_catalog,
)
from apps.services.models import Environment
from apps.services.services import create_environment, create_service
from apps.telemetry.models import LogEvent, RawTelemetryRecord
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
