"""Phase 3 tests for Organization, Membership, Invitations, Structure, and Tenant Isolation."""

from __future__ import annotations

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
from apps.organizations.models import (
    Department,
    Organization,
    OrganizationInvitation,
    OrganizationMembership,
    Team,
    TeamMembership,
)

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
