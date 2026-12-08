"""Backend tests for Phase 3.2 Platform Governance, Consented Support Access, and Phase 3.3 integration.delete."""

from __future__ import annotations

import json
from datetime import timedelta

import pytest
from django.core.exceptions import ValidationError as DjangoValidationError
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.models import User
from apps.collaboration.models import ExpertProfile, Skill
from apps.integrations.models import IntegrationCredential, ServiceIntegration
from apps.integrations.services import create_opentelemetry_integration
from apps.monitoring.models import OrganizationModule, ServiceMonitoringModule
from apps.organizations.models import Organization, OrganizationMembership
from apps.platform_admin.models import SupportAccessSession
from apps.rbac.catalog import CanonicalModule
from apps.rbac.models import AuthorizationAuditLog, MembershipRole, Role, RolePermission
from apps.rbac.services import sync_permission_catalog
from apps.services.models import Environment, Service


def _create_verified_user(
    *,
    email: str,
    is_superuser: bool = False,
) -> User:
    return User.objects.create_user(
        email=email,
        password="StrongPassword!123",
        account_status=User.AccountStatus.ACTIVE,
        is_email_verified=True,
        email_verified_at=timezone.now(),
        is_superuser=is_superuser,
        is_staff=is_superuser,
    )


def _auth_client(user: User) -> APIClient:
    client = APIClient()
    client.force_authenticate(user=user)
    return client


def _create_org_via_api(client: APIClient, *, name: str, slug: str) -> Organization:
    resp = client.post(
        "/api/v1/organizations/",
        {"name": name, "slug": slug, "industry": "Cloud Infrastructure"},
        format="json",
    )
    assert resp.status_code == 201, resp.json()
    return Organization.objects.get(slug=slug)


def _setup_service_with_software_module(
    *,
    org: Organization,
    owner: User,
    svc_slug: str = "billing-api",
) -> tuple[Service, Environment]:
    svc = Service.objects.create(
        organization=org,
        name=svc_slug,
        slug=svc_slug,
        created_by=owner,
    )
    env = Environment.objects.create(
        service=svc,
        name="Production",
        slug="production",
        environment_type=Environment.EnvironmentType.PRODUCTION,
    )
    org_mod = OrganizationModule.objects.create(
        organization=org,
        module_code=CanonicalModule.SOFTWARE,
        is_active=True,
        activated_by=owner,
    )
    ServiceMonitoringModule.objects.create(
        service=svc,
        organization_module=org_mod,
        module_code=CanonicalModule.SOFTWARE,
        is_active=True,
        assigned_by=owner,
    )
    return svc, env


@pytest.mark.django_db
def test_platform_governance_enforces_superuser_and_audits_org_and_expert_actions() -> None:
    sync_permission_catalog()
    org_owner = _create_verified_user(email="org.owner@logbridge.dev")
    platform_admin = _create_verified_user(
        email="platform.root@logbridge.dev",
        is_superuser=True,
    )
    expert_user = _create_verified_user(email="expert.moderation@logbridge.dev")
    skill = Skill.objects.create(name="PostgreSQL", slug="postgresql")
    expert = ExpertProfile.objects.create(
        user=expert_user,
        headline="Database Reliability Specialist",
        is_collaboration_permitted=False,
    )
    expert.skills.add(skill)

    owner_client = _auth_client(org_owner)
    org = _create_org_via_api(owner_client, name="Gov Tenant", slug="gov-tenant")

    # Org owner must receive 403 across all platform governance endpoints
    assert owner_client.get("/api/v1/platform/overview/").status_code == 403
    assert owner_client.get("/api/v1/platform/organizations/").status_code == 403
    assert owner_client.get("/api/v1/platform/experts/").status_code == 403
    assert owner_client.get("/api/v1/platform/audit-logs/").status_code == 403
    assert (
        owner_client.post(
            f"/api/v1/platform/organizations/{org.id}/suspend/",
            {"reason": "Unauthorized test"},
            format="json",
        ).status_code
        == 403
    )

    admin_client = _auth_client(platform_admin)

    overview_resp = admin_client.get("/api/v1/platform/overview/")
    assert overview_resp.status_code == 200
    assert overview_resp.json()["overview"]["total_organizations"] >= 1

    orgs_resp = admin_client.get("/api/v1/platform/organizations/")
    assert orgs_resp.status_code == 200
    org_row = next(o for o in orgs_resp.json()["results"] if o["id"] == str(org.id))
    assert org_row["member_count"] == 1
    assert "telemetry" not in org_row
    assert "secret" not in org_row

    suspend_resp = admin_client.post(
        f"/api/v1/platform/organizations/{org.id}/suspend/",
        {"reason": "Billing hold review"},
        format="json",
    )
    assert suspend_resp.status_code == 200
    assert suspend_resp.json()["organization"]["status"] == "suspended"

    reactivate_resp = admin_client.post(
        f"/api/v1/platform/organizations/{org.id}/reactivate/",
        {"reason": "Billing cleared"},
        format="json",
    )
    assert reactivate_resp.status_code == 200
    assert reactivate_resp.json()["organization"]["status"] == "active"

    # Expert listing & search + verification & suspension with nullable organization audit logs
    search_resp = admin_client.get("/api/v1/platform/experts/?search=Database")
    assert search_resp.status_code == 200
    assert any(row["id"] == str(expert.id) for row in search_resp.json()["results"])

    skill_search_resp = admin_client.get("/api/v1/platform/experts/?search=PostgreSQL")
    assert skill_search_resp.status_code == 200
    assert any(row["id"] == str(expert.id) for row in skill_search_resp.json()["results"])

    verify_resp = admin_client.post(
        f"/api/v1/platform/experts/{expert.id}/verify/",
        {"reason": "Identity and credentials verified"},
        format="json",
    )
    assert verify_resp.status_code == 200
    assert verify_resp.json()["expert"]["is_collaboration_permitted"] is True
    assert verify_resp.json()["expert"]["is_eligible_for_collaboration"] is True

    suspend_expert_resp = admin_client.post(
        f"/api/v1/platform/experts/{expert.id}/suspend/",
        {"reason": "Policy breach investigation"},
        format="json",
    )
    assert suspend_expert_resp.status_code == 200
    assert suspend_expert_resp.json()["expert"]["is_collaboration_permitted"] is False
    assert suspend_expert_resp.json()["expert"]["is_eligible_for_collaboration"] is False

    audit_resp = admin_client.get("/api/v1/platform/audit-logs/")
    assert audit_resp.status_code == 200
    actions = {row["action"] for row in audit_resp.json()["results"]}
    assert "platform.organization_suspended" in actions
    assert "platform.organization_reactivated" in actions
    assert "platform.expert_verified" in actions
    assert "platform.expert_suspended" in actions
    assert AuthorizationAuditLog.objects.filter(
        organization__isnull=True,
        action="platform.expert_verified",
    ).exists()


@pytest.mark.django_db
def test_consented_support_session_requires_org_approval_and_supports_revocation() -> None:
    sync_permission_catalog()
    org_owner = _create_verified_user(email="consent.owner@logbridge.dev")
    member_user = _create_verified_user(email="consent.viewer@logbridge.dev")
    platform_admin = _create_verified_user(
        email="support.admin@logbridge.dev",
        is_superuser=True,
    )

    owner_client = _auth_client(org_owner)
    org = _create_org_via_api(owner_client, name="Consent Org", slug="consent-org")

    viewer_membership = OrganizationMembership.objects.create(
        organization=org,
        user=member_user,
        status=OrganizationMembership.Status.ACTIVE,
        joined_at=timezone.now(),
    )
    viewer_role = Role.objects.get(organization=org, slug="viewer")
    MembershipRole.objects.create(
        organization_membership=viewer_membership,
        role=viewer_role,
        assigned_by=org_owner,
    )

    admin_client = _auth_client(platform_admin)
    req_resp = admin_client.post(
        "/api/v1/platform/support-sessions/",
        {
            "organization_id": str(org.id),
            "reason": "Inspect stuck OTLP exporter configuration",
            "scope_summary": "read_only_operational_metadata",
            "duration_hours": 6,
        },
        format="json",
    )
    assert req_resp.status_code == 201
    session_data = req_resp.json()["support_session"]
    session_id = session_data["id"]
    assert session_data["status"] == SupportAccessSession.Status.REQUESTED
    assert session_data["is_currently_effective"] is False
    assert session_data["expires_at"] is None

    # Viewer lacks organization.settings.manage -> 403
    viewer_client = _auth_client(member_user)
    assert (
        viewer_client.post(
            f"/api/v1/organizations/consent-org/support-sessions/{session_id}/approve/",
            {},
            format="json",
        ).status_code
        == 403
    )

    # Organization owner approves with bounded 4h window
    approve_resp = owner_client.post(
        f"/api/v1/organizations/consent-org/support-sessions/{session_id}/approve/",
        {"duration_hours": 4},
        format="json",
    )
    assert approve_resp.status_code == 200
    approved = approve_resp.json()["support_session"]
    assert approved["status"] == SupportAccessSession.Status.ACTIVE
    assert approved["is_currently_effective"] is True
    assert approved["approved_by_email"] == org_owner.email
    assert approved["expires_at"] is not None

    # Organization owner can revoke immediately
    revoke_resp = owner_client.post(
        f"/api/v1/organizations/consent-org/support-sessions/{session_id}/revoke/",
        {},
        format="json",
    )
    assert revoke_resp.status_code == 200
    revoked = revoke_resp.json()["support_session"]
    assert revoked["status"] == SupportAccessSession.Status.REVOKED
    assert revoked["is_currently_effective"] is False

    # Denied session cannot be approved
    req2 = admin_client.post(
        "/api/v1/platform/support-sessions/",
        {"organization_id": str(org.id), "reason": "Second check", "duration_hours": 2},
        format="json",
    )
    sid2 = req2.json()["support_session"]["id"]
    deny_resp = owner_client.post(
        f"/api/v1/organizations/consent-org/support-sessions/{sid2}/deny/",
        {"denial_reason": "Window not approved"},
        format="json",
    )
    assert deny_resp.status_code == 200
    assert deny_resp.json()["support_session"]["status"] == SupportAccessSession.Status.DENIED
    assert (
        owner_client.post(
            f"/api/v1/organizations/consent-org/support-sessions/{sid2}/approve/",
            {},
            format="json",
        ).status_code
        == 400
    )


@pytest.mark.django_db
def test_integration_delete_enforces_rbac_soft_archives_and_revokes_credentials() -> None:
    sync_permission_catalog()
    owner = _create_verified_user(email="int.owner@logbridge.dev")
    limited_user = _create_verified_user(email="int.limited@logbridge.dev")
    owner_client = _auth_client(owner)
    org = _create_org_via_api(owner_client, name="Int Delete Org", slug="int-delete-org")
    svc, env = _setup_service_with_software_module(org=org, owner=owner)

    limited_membership = OrganizationMembership.objects.create(
        organization=org,
        user=limited_user,
        status=OrganizationMembership.Status.ACTIVE,
        joined_at=timezone.now(),
    )
    operator_role = Role.objects.get(organization=org, slug="operator")
    MembershipRole.objects.create(
        organization_membership=limited_membership,
        role=operator_role,
        assigned_by=owner,
    )
    assert not RolePermission.objects.filter(
        role=operator_role,
        permission__code="integration.delete",
    ).exists()

    integration, cred, secret = create_opentelemetry_integration(
        organization=org,
        actor=owner,
        service_id=svc.id,
        environment_id=env.id,
        name="Primary OTLP",
        create_credential=True,
    )
    assert cred is not None and secret is not None

    # Member without integration.delete gets 403
    limited_client = _auth_client(limited_user)
    deny_resp = limited_client.delete(
        f"/api/v1/organizations/int-delete-org/integrations/{integration.id}/"
    )
    assert deny_resp.status_code == 403

    # Owner soft-archives via DELETE endpoint
    del_resp = owner_client.delete(
        f"/api/v1/organizations/int-delete-org/integrations/{integration.id}/"
    )
    assert del_resp.status_code == 200
    assert del_resp.json()["integration"]["status"] == ServiceIntegration.Status.ARCHIVED

    integration.refresh_from_db()
    cred.refresh_from_db()
    assert integration.status == ServiceIntegration.Status.ARCHIVED
    assert cred.status == IntegrationCredential.Status.REVOKED
    assert cred.revoked_at is not None

    # Default listing excludes archived integrations
    list_resp = owner_client.get("/api/v1/organizations/int-delete-org/integrations/")
    assert list_resp.status_code == 200
    assert list_resp.json()["results"] == []

    # Revoked credential is immediately rejected on OTLP ingestion
    machine = APIClient()
    otlp_resp = machine.post(
        "/api/v1/otlp/v1/logs",
        data=json.dumps({"resourceLogs": []}),
        content_type="application/json",
        HTTP_AUTHORIZATION=f"Bearer {cred.key_id}.{secret}",
    )
    assert otlp_resp.status_code == 401

    # Re-connecting the same service + environment succeeds because archived row doesn't block uniqueness
    new_integration, _, _ = create_opentelemetry_integration(
        organization=org,
        actor=owner,
        service_id=svc.id,
        environment_id=env.id,
        name="Reconnected OTLP",
        create_credential=False,
    )
    assert new_integration.id != integration.id
    assert new_integration.status == ServiceIntegration.Status.ACTIVE

    # ORM-level hard deletion remains strictly blocked
    with pytest.raises(DjangoValidationError):
        integration.delete()

    assert AuthorizationAuditLog.objects.filter(
        organization=org,
        action="integration.deleted",
        target_id=str(integration.id),
    ).exists()


@pytest.mark.django_db
def test_support_session_read_only_inspection_and_marketplace_ops() -> None:
    """Consented support inspection succeeds only while active/unrevoked/unexpired and audits reads."""
    sync_permission_catalog()
    org_owner = _create_verified_user(email="inspect.owner@logbridge.dev")
    platform_admin = _create_verified_user(
        email="inspect.admin@logbridge.dev",
        is_superuser=True,
    )
    owner_client = _auth_client(org_owner)
    admin_client = _auth_client(platform_admin)

    org = _create_org_via_api(owner_client, name="Inspect Org", slug="inspect-org")
    svc, _ = _setup_service_with_software_module(org=org, owner=org_owner, svc_slug="payments-api")

    # Non-superuser cannot access marketplace ops or support inspection
    assert owner_client.get("/api/v1/platform/marketplace/").status_code == 403

    mp_resp = admin_client.get("/api/v1/platform/marketplace/")
    assert mp_resp.status_code == 200
    assert isinstance(mp_resp.json()["results"], list)

    req_resp = admin_client.post(
        "/api/v1/platform/support-sessions/",
        {
            "organization_id": str(org.id),
            "reason": "Inspect service health after webhook timeout",
            "duration_hours": 2,
        },
        format="json",
    )
    assert req_resp.status_code == 201
    sid = req_resp.json()["support_session"]["id"]

    # Before approval: inspection is strictly blocked 403 and audited
    pre_resp = admin_client.get(f"/api/v1/platform/support-sessions/{sid}/inspect/")
    assert pre_resp.status_code == 403
    assert AuthorizationAuditLog.objects.filter(
        organization=org,
        action="support_session.inspection_denied",
        outcome=AuthorizationAuditLog.Outcome.DENIED,
    ).exists()

    # Org owner approves -> inspection succeeds and returns sanitized metadata only
    assert (
        owner_client.post(
            f"/api/v1/organizations/inspect-org/support-sessions/{sid}/approve/",
            {"duration_hours": 2},
            format="json",
        ).status_code
        == 200
    )
    ok_resp = admin_client.get(f"/api/v1/platform/support-sessions/{sid}/inspect/")
    assert ok_resp.status_code == 200
    payload = ok_resp.json()
    assert payload["organization"]["slug"] == "inspect-org"
    assert payload["counts"]["services_total"] >= 1
    assert any(row["slug"] == svc.slug for row in payload["services"])
    assert "raw_payload" not in json.dumps(payload)
    assert AuthorizationAuditLog.objects.filter(
        organization=org,
        action="support_session.org_inspected",
        outcome=AuthorizationAuditLog.Outcome.SUCCESS,
    ).exists()

    # After org revocation -> inspection immediately fails 403
    assert (
        owner_client.post(
            f"/api/v1/organizations/inspect-org/support-sessions/{sid}/revoke/",
            {},
            format="json",
        ).status_code
        == 200
    )
    post_resp = admin_client.get(f"/api/v1/platform/support-sessions/{sid}/inspect/")
    assert post_resp.status_code == 403


@pytest.mark.django_db
def test_expired_support_session_synchronizes_status_and_blocks_inspection_and_revocation() -> None:
    sync_permission_catalog()
    org_owner = _create_verified_user(email="expiry.owner@logbridge.dev")
    platform_admin = _create_verified_user(
        email="expiry.admin@logbridge.dev",
        is_superuser=True,
    )
    owner_client = _auth_client(org_owner)
    admin_client = _auth_client(platform_admin)

    org = _create_org_via_api(owner_client, name="Expiry Org", slug="expiry-org")
    req_resp = admin_client.post(
        "/api/v1/platform/support-sessions/",
        {
            "organization_id": str(org.id),
            "reason": "Check alert escalation delay",
            "duration_hours": 1,
        },
        format="json",
    )
    assert req_resp.status_code == 201
    sid = req_resp.json()["support_session"]["id"]

    assert (
        owner_client.post(
            f"/api/v1/organizations/expiry-org/support-sessions/{sid}/approve/",
            {"duration_hours": 1},
            format="json",
        ).status_code
        == 200
    )

    past_start = timezone.now() - timedelta(hours=3)
    past_exp = timezone.now() - timedelta(hours=1)
    SupportAccessSession.objects.filter(pk=sid).update(starts_at=past_start, expires_at=past_exp)

    # Filtering by active must synchronize the expired row to EXPIRED and exclude it
    active_list = admin_client.get("/api/v1/platform/support-sessions/?status=active")
    assert active_list.status_code == 200
    assert not any(row["id"] == sid for row in active_list.json()["results"])

    expired_list = admin_client.get("/api/v1/platform/support-sessions/?status=expired")
    assert expired_list.status_code == 200
    assert any(row["id"] == sid for row in expired_list.json()["results"])

    # Org listing also reports synchronized EXPIRED status
    org_list = owner_client.get("/api/v1/organizations/expiry-org/support-sessions/")
    assert org_list.status_code == 200
    assert org_list.json()["results"][0]["status"] == SupportAccessSession.Status.EXPIRED

    # Inspection fails 403 and records denied audit log with expired status
    inspect_resp = admin_client.get(f"/api/v1/platform/support-sessions/{sid}/inspect/")
    assert inspect_resp.status_code == 403

    # Revoking an expired session returns 400 (already expired)
    assert (
        owner_client.post(
            f"/api/v1/organizations/expiry-org/support-sessions/{sid}/revoke/",
            {},
            format="json",
        ).status_code
        == 400
    )
    assert (
        admin_client.post(
            f"/api/v1/platform/support-sessions/{sid}/revoke/",
            {},
            format="json",
        ).status_code
        == 400
    )


