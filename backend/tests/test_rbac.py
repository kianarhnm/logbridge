"""Phase 4 & 4.1 comprehensive RBAC security, consistency, ownership, and IDOR tests."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError as DjangoValidationError
from django.core.management import call_command
from django.db import IntegrityError, close_old_connections, connection, transaction
from django.http import Http404
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied
from rest_framework.test import APIClient

from apps.accounts.models import User as AccountUser
from apps.accounts.tokens import issue_token_pair_for_user
from apps.organizations.models import Organization, OrganizationMembership, Team, TeamMembership
from apps.rbac.catalog import (
    DEFAULT_OPERATOR_PERMISSIONS,
    DEFAULT_ORG_ADMIN_PERMISSIONS,
    DEFAULT_VIEWER_PERMISSIONS,
    NON_OPERATIONAL_READ_PERMISSION_CODES,
    PERMISSION_CATALOG,
    PERMISSION_CATALOG_BY_CODE,
    ScopeType,
)
from apps.rbac.engine import (
    evaluate_permission,
    get_effective_permissions,
    get_user_organization_roles,
    has_permission,
    require_permission,
)
from apps.rbac.models import AuthorizationAuditLog, MembershipRole, Permission, Role, RolePermission
from apps.rbac.resource_access import evaluate_inheritance_rule
from apps.rbac.services import (
    assign_role_to_membership,
    create_custom_role,
    delete_custom_role,
    ensure_default_organization_roles,
    record_authorization_audit,
    revoke_role_from_membership,
    sync_permission_catalog,
    transfer_organization_ownership,
    update_custom_role,
)

User = get_user_model()


def _create_verified_user(*, email: str, password: str = "StrongRbacPass!2026") -> AccountUser:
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
    resp = client.post(
        "/api/v1/organizations/",
        {"name": name, "slug": slug},
        format="json",
    )
    assert resp.status_code == 201
    return Organization.objects.get(slug=slug)


def _add_active_member(org: Organization, user: AccountUser) -> OrganizationMembership:
    return OrganizationMembership.objects.create(
        organization=org,
        user=user,
        status=OrganizationMembership.Status.ACTIVE,
        is_owner=False,
        joined_at=timezone.now(),
    )


@pytest.mark.django_db
def test_permission_active_vs_implemented_consistency_and_history_preservation() -> None:
    """Both is_active and is_implemented gate engine, effective_permissions, me, and catalog API while keeping RolePermission history."""
    catalog_codes = [spec.code for spec in PERMISSION_CATALOG]
    assert len(catalog_codes) == len(set(catalog_codes))
    assert "platform.organizations.manage" in PERMISSION_CATALOG_BY_CODE
    assert "organization.close" in PERMISSION_CATALOG_BY_CODE

    first = sync_permission_catalog()
    second = sync_permission_catalog()
    assert first["created"] == len(PERMISSION_CATALOG)
    assert second == {"created": 0, "updated": 0, "deactivated": 0}

    call_command("sync_rbac_catalog")
    assert Permission.objects.count() == len(PERMISSION_CATALOG)

    owner = _create_verified_user(email="cat.owner@example.com")
    member = _create_verified_user(email="cat.member@example.com")
    owner_client = _auth_client(owner)
    org = _create_org_via_api(owner_client, name="Catalog Org", slug="catalog-org")
    member_rel = _add_active_member(org, member)

    # Unimplemented permission exists in DB (is_active=True, is_implemented=False),
    # MUST NOT be listed in /permissions/, MUST NOT be assignable, and MUST NOT grant access.
    perms_list_resp = owner_client.get("/api/v1/organizations/catalog-org/permissions/")
    assert perms_list_resp.status_code == 200
    exposed_codes = {p["code"] for p in perms_list_resp.json()["results"]}
    assert "monitoring.view" not in exposed_codes
    assert "analytics.export" in exposed_codes
    assert "analytics.view" in exposed_codes
    assert "platform.organizations.manage" not in exposed_codes
    assert "organization.teams.view" in exposed_codes

    assert (
        owner_client.post(
            "/api/v1/organizations/catalog-org/roles/",
            {"name": "Future Role", "permission_codes": ["monitoring.view"]},
            format="json",
        ).status_code
        == 400
    )
    assert has_permission(owner, "monitoring.view", org) is False
    assert evaluate_permission(owner, "monitoring.view", org).code == "permission_unimplemented"
    assert "monitoring.view" not in get_effective_permissions(owner, org)

    # Unknown permission code rejected cleanly (400); platform permission rejected (403).
    assert (
        owner_client.post(
            "/api/v1/organizations/catalog-org/roles/",
            {"name": "Ghost Role", "permission_codes": ["nonexistent.permission"]},
            format="json",
        ).status_code
        == 400
    )
    assert (
        owner_client.post(
            "/api/v1/organizations/catalog-org/roles/",
            {"name": "Illegal Platform Role", "permission_codes": ["platform.organizations.manage"]},
            format="json",
        ).status_code
        == 403
    )

    # Create valid role, assign it, then flip is_active=False and is_implemented=False independently.
    good_resp = owner_client.post(
        "/api/v1/organizations/catalog-org/roles/",
        {"name": "Team Viewer", "permission_codes": ["organization.teams.view"]},
        format="json",
    )
    assert good_resp.status_code == 201
    role_id = good_resp.json()["role"]["id"]

    assert (
        owner_client.post(
            f"/api/v1/organizations/catalog-org/members/{member_rel.id}/roles/",
            {"role_id": role_id},
            format="json",
        ).status_code
        == 201
    )
    assert has_permission(member, "organization.teams.view", org) is True

    perm = Permission.objects.get(code="organization.teams.view")

    # 1) Inactive (is_active=False, is_implemented=True): RolePermission preserved, all evaluators deny.
    perm.is_active = False
    perm.save(update_fields=["is_active", "updated_at"])
    assert RolePermission.objects.filter(role_id=role_id, permission=perm).exists()
    assert evaluate_permission(member, "organization.teams.view", org).allowed is False
    assert has_permission(member, "organization.teams.view", org) is False
    assert "organization.teams.view" not in get_effective_permissions(member, org)
    with pytest.raises(PermissionDenied):
        require_permission(member, "organization.teams.view", org)
    member_client = _auth_client(member)
    me_inactive = member_client.get("/api/v1/organizations/catalog-org/authorization/me/")
    assert me_inactive.status_code == 200
    assert "organization.teams.view" not in me_inactive.json()["effective_permissions"]

    # 2) Active but unimplemented (is_active=True, is_implemented=False): RolePermission preserved, all evaluators deny.
    perm.is_active = True
    perm.is_implemented = False
    perm.save(update_fields=["is_active", "is_implemented", "updated_at"])
    assert RolePermission.objects.filter(role_id=role_id, permission=perm).exists()
    assert evaluate_permission(member, "organization.teams.view", org).code == "permission_unimplemented"
    assert evaluate_permission(owner, "organization.teams.view", org).code == "permission_unimplemented"
    assert "organization.teams.view" not in get_effective_permissions(member, org)
    assert "organization.teams.view" not in get_effective_permissions(owner, org)
    me_unimpl = member_client.get("/api/v1/organizations/catalog-org/authorization/me/")
    assert "organization.teams.view" not in me_unimpl.json()["effective_permissions"]
    with pytest.raises(PermissionDenied):
        require_permission(member, "organization.teams.view", org)

    # Restore via catalog sync and verify restoration.
    sync_permission_catalog(reactivate_catalog_entries=True)
    assert has_permission(member, "organization.teams.view", org) is True
    assert "organization.teams.view" in get_effective_permissions(owner, org)


@pytest.mark.django_db
def test_owner_authorization_consistency_and_security_boundaries() -> None:
    """Owner authority needs no Org Admin role, matches effective_permissions 1:1, and respects module/resource/lifecycle gates."""
    owner = _create_verified_user(email="pure.owner@example.com")
    owner_client = _auth_client(owner)
    org = _create_org_via_api(owner_client, name="Owner Policy Org", slug="owner-policy-org")

    # Owner has zero MembershipRole assignments yet holds all implemented non-platform, non-module org permissions.
    assert list(get_user_organization_roles(user=owner, organization=org)) == []
    owner_effective = set(get_effective_permissions(owner, org))
    implemented_org_codes = set(
        Permission.objects.filter(
            is_active=True,
            is_implemented=True,
            module_code__isnull=True,
        )
        .exclude(scope_type=ScopeType.PLATFORM)
        .values_list("code", flat=True)
    )
    assert owner_effective == implemented_org_codes
    assert "organization.close" in owner_effective
    assert "platform.organizations.manage" not in owner_effective
    assert "analytics.export" in owner_effective
    assert "analytics.view" in owner_effective

    me_resp = owner_client.get("/api/v1/organizations/owner-policy-org/authorization/me/")
    assert me_resp.status_code == 200
    assert me_resp.json()["is_owner"] is True
    assert set(me_resp.json()["effective_permissions"]) == owner_effective

    # Every catalog permission must give identical answer between evaluate_permission() and get_effective_permissions().
    for perm in Permission.objects.all():
        assert has_permission(owner, perm.code, org) == (perm.code in owner_effective)

    # Owner MUST NOT bypass module activation gate.
    mod_perm = Permission.objects.get(code="audit.view")
    mod_perm.module_code = "security"
    mod_perm.save(update_fields=["module_code", "updated_at"])
    assert evaluate_permission(owner, "audit.view", org).code == "module_inactive"
    assert "audit.view" not in get_effective_permissions(owner, org)
    assert (
        has_permission(
            owner,
            "audit.view",
            org,
            module_active_checker=lambda _org, code: code == "security",
        )
        is True
    )
    sync_permission_catalog()

    # Owner MUST NOT bypass fail-closed resource policy.
    assert (
        evaluate_permission(owner, "organization.view", org, resource={"id": "svc-1"}).code
        == "resource_access_denied"
    )

    # Owner MUST NOT bypass organization lifecycle (SUSPENDED/CLOSED blocks operational mutations).
    org.status = Organization.Status.SUSPENDED
    org.save(update_fields=["status", "updated_at"])
    assert evaluate_permission(owner, "organization.update", org).code == "organization_not_operational"
    assert evaluate_permission(owner, "organization.view", org).allowed is True
    assert evaluate_permission(owner, "analytics.view", org).allowed is True
    assert evaluate_permission(owner, "analytics.export", org).code == "organization_not_operational"
    suspended_effective = set(get_effective_permissions(owner, org))
    assert suspended_effective == set(NON_OPERATIONAL_READ_PERMISSION_CODES)

    # Owner MUST NOT bypass account disablement / unverified email.
    owner.is_email_verified = False
    owner.email_verified_at = None
    owner.save(update_fields=["is_email_verified", "email_verified_at"])
    assert evaluate_permission(owner, "organization.view", org).code == "email_verification_required"
    assert get_effective_permissions(owner, org) == []


@pytest.mark.django_db
def test_default_roles_integrity_idempotency_and_system_protection() -> None:
    """Default roles are provisioned idempotently, contain only implemented capabilities, do not overwrite customs, and are immutable."""
    owner = _create_verified_user(email="sys.owner@example.com")
    owner_client = _auth_client(owner)
    org = _create_org_via_api(owner_client, name="System Roles Org", slug="sys-roles-org")

    roles_resp = owner_client.get("/api/v1/organizations/sys-roles-org/roles/")
    assert roles_resp.status_code == 200
    roles_by_slug = {r["slug"]: r for r in roles_resp.json()["results"]}
    assert set(roles_by_slug.keys()) == {"organization-admin", "operator", "viewer"}

    assert set(roles_by_slug["organization-admin"]["permission_codes"]) == set(DEFAULT_ORG_ADMIN_PERMISSIONS)
    assert set(roles_by_slug["operator"]["permission_codes"]) == set(DEFAULT_OPERATOR_PERMISSIONS)
    assert set(roles_by_slug["viewer"]["permission_codes"]) == set(DEFAULT_VIEWER_PERMISSIONS)
    assert "organization.close" not in roles_by_slug["organization-admin"]["permission_codes"]

    # Create a custom role, then re-run ensure_default_organization_roles(): no duplicates and custom role intact.
    custom = create_custom_role(
        organization=org,
        actor=owner,
        name="Custom Ops",
        permission_codes=["organization.teams.view"],
    )
    ensure_default_organization_roles(org)
    assert Role.objects.filter(organization=org, is_system=True).count() == 3
    assert Role.objects.filter(organization=org, pk=custom.id).exists()

    # Neither owner nor org admin can modify or delete system roles.
    admin_role_id = roles_by_slug["organization-admin"]["id"]
    assert (
        owner_client.patch(
            f"/api/v1/organizations/sys-roles-org/roles/{admin_role_id}/",
            {"name": "Mutated System Role"},
            format="json",
        ).status_code
        == 403
    )
    assert (
        owner_client.delete(
            f"/api/v1/organizations/sys-roles-org/roles/{admin_role_id}/"
        ).status_code
        == 403
    )


@pytest.mark.django_db
def test_delegation_boundaries_and_indirect_privilege_escalation_blocked() -> None:
    """Actor cannot exceed delegation authority across create, update, perm add/remove, delete, assign, revoke, or self-assign."""
    owner = _create_verified_user(email="del.owner@example.com")
    role_mgr = _create_verified_user(email="del.rolemgr@example.com")
    sub_admin = _create_verified_user(email="del.subadmin@example.com")
    target_user = _create_verified_user(email="del.target@example.com")

    owner_client = _auth_client(owner)
    org = _create_org_via_api(owner_client, name="Delegation Org", slug="delegation-org")

    mgr_rel = _add_active_member(org, role_mgr)
    sub_rel = _add_active_member(org, sub_admin)
    target_rel = _add_active_member(org, target_user)

    # Role Manager can manage/assign roles, but does NOT hold audit.view or organization.members.suspend.
    mgr_role = create_custom_role(
        organization=org,
        actor=owner,
        name="Role Manager",
        permission_codes=[
            "organization.roles.view",
            "organization.roles.create",
            "organization.roles.update",
            "organization.roles.delete",
            "organization.roles.assign",
            "organization.teams.view",
        ],
    )
    assign_role_to_membership(
        organization=org,
        actor=owner,
        membership_id=mgr_rel.id,
        role_id=mgr_role.id,
    )

    # Owner creates a higher-privileged custom role containing audit.view & members.suspend.
    sec_role = create_custom_role(
        organization=org,
        actor=owner,
        name="Security Auditor",
        permission_codes=["audit.view", "organization.members.suspend", "organization.teams.view"],
    )
    assign_role_to_membership(
        organization=org,
        actor=owner,
        membership_id=sub_rel.id,
        role_id=sec_role.id,
    )

    mgr_client = _auth_client(role_mgr)

    # 1) Role creation escalation blocked (audit.view, organization.close, platform.*).
    assert (
        mgr_client.post(
            "/api/v1/organizations/delegation-org/roles/",
            {"name": "Escalated Audit", "permission_codes": ["audit.view"]},
            format="json",
        ).status_code
        == 403
    )
    assert (
        mgr_client.post(
            "/api/v1/organizations/delegation-org/roles/",
            {"name": "Escalated Close", "permission_codes": ["organization.close"]},
            format="json",
        ).status_code
        == 403
    )
    assert (
        mgr_client.post(
            "/api/v1/organizations/delegation-org/roles/",
            {"name": "Platform Role", "scope_type": ScopeType.PLATFORM},
            format="json",
        ).status_code
        == 403
    )

    # 2) Indirect escalation via role update / permission addition blocked.
    harmless = create_custom_role(
        organization=org,
        actor=role_mgr,
        name="Harmless Viewer",
        permission_codes=["organization.teams.view"],
    )
    assert (
        mgr_client.patch(
            f"/api/v1/organizations/delegation-org/roles/{harmless.id}/",
            {"permission_codes": ["organization.teams.view", "audit.view"]},
            format="json",
        ).status_code
        == 403
    )

    # 3) Modifying / stripping permissions from / disabling / deleting a higher-privileged role blocked.
    assert (
        mgr_client.patch(
            f"/api/v1/organizations/delegation-org/roles/{sec_role.id}/",
            {"permission_codes": ["organization.teams.view"]},
            format="json",
        ).status_code
        == 403
    )
    assert (
        mgr_client.patch(
            f"/api/v1/organizations/delegation-org/roles/{sec_role.id}/",
            {"is_active": False},
            format="json",
        ).status_code
        == 403
    )
    assert (
        mgr_client.delete(
            f"/api/v1/organizations/delegation-org/roles/{sec_role.id}/",
        ).status_code
        == 403
    )

    # 4) Assigning higher-privileged role or Organization Admin blocked; revoking higher-privileged role blocked.
    assert (
        mgr_client.post(
            f"/api/v1/organizations/delegation-org/members/{target_rel.id}/roles/",
            {"role_id": str(sec_role.id)},
            format="json",
        ).status_code
        == 403
    )
    assert (
        mgr_client.delete(
            f"/api/v1/organizations/delegation-org/members/{sub_rel.id}/roles/{sec_role.id}/",
        ).status_code
        == 403
    )

    # 5) Self-assignment and self-revocation by non-owner blocked even for held permissions.
    assert (
        mgr_client.post(
            f"/api/v1/organizations/delegation-org/members/{mgr_rel.id}/roles/",
            {"role_id": str(harmless.id)},
            format="json",
        ).status_code
        == 403
    )
    assert (
        mgr_client.delete(
            f"/api/v1/organizations/delegation-org/members/{mgr_rel.id}/roles/{mgr_role.id}/",
        ).status_code
        == 403
    )

    # 6) Direct service-layer enforcement also rejects unprivileged actor even outside HTTP views.
    with pytest.raises(PermissionDenied):
        update_custom_role(
            organization=org,
            actor=role_mgr,
            role_id=sec_role.id,
            data={"name": "Bypass Attempt"},
        )
    with pytest.raises(PermissionDenied):
        delete_custom_role(organization=org, actor=role_mgr, role_id=sec_role.id)
    with pytest.raises(PermissionDenied):
        revoke_role_from_membership(
            organization=org,
            actor=role_mgr,
            membership_id=sub_rel.id,
            role_id=sec_role.id,
        )


@pytest.mark.django_db
def test_ownership_invariants_atomic_transfer_and_rollback(monkeypatch: pytest.MonkeyPatch) -> None:
    """Single active owner invariant, non-active owner prevention, owner deletion block, and transfer rollback safety."""
    owner = _create_verified_user(email="inv.owner@example.com")
    admin_user = _create_verified_user(email="inv.admin@example.com")
    unverified = User.objects.create_user(
        email="inv.unverified@example.com",
        password="ValidPassword!2026",
        account_status=AccountUser.AccountStatus.PENDING_VERIFICATION,
        is_email_verified=False,
        email_verified_at=None,
    )

    owner_client = _auth_client(owner)
    org = _create_org_via_api(owner_client, name="Invariant Org", slug="invariant-org")
    owner_rel = OrganizationMembership.objects.get(organization=org, user=owner)
    admin_rel = _add_active_member(org, admin_user)
    unverified_rel = _add_active_member(org, unverified)

    admin_role = Role.objects.get(organization=org, slug="organization-admin")
    assign_role_to_membership(
        organization=org,
        actor=owner,
        membership_id=admin_rel.id,
        role_id=admin_role.id,
    )
    admin_client = _auth_client(admin_user)

    # Database constraint enforces <= 1 active owner per organization.
    with pytest.raises(IntegrityError), transaction.atomic():
        OrganizationMembership.objects.create(
            organization=org,
            user=_create_verified_user(email="extra.owner@example.com"),
            status=OrganizationMembership.Status.ACTIVE,
            is_owner=True,
            joined_at=timezone.now(),
        )

    # Suspended, removed, or invited memberships CANNOT be is_owner=True.
    for bad_status in (
        OrganizationMembership.Status.INVITED,
        OrganizationMembership.Status.SUSPENDED,
        OrganizationMembership.Status.REMOVED,
    ):
        with pytest.raises(DjangoValidationError):
            OrganizationMembership.objects.create(
                organization=org,
                user=_create_verified_user(email=f"{bad_status}@example.com"),
                status=bad_status,
                is_owner=True,
                joined_at=timezone.now() if bad_status != OrganizationMembership.Status.INVITED else None,
            )

    # Owner membership cannot be deleted directly.
    with pytest.raises(DjangoValidationError):
        owner_rel.delete()

    # Org Admin cannot suspend or close the organization, transfer ownership, or suspend owner.
    assert (
        admin_client.patch(
            "/api/v1/organizations/invariant-org/",
            {"status": Organization.Status.CLOSED},
            format="json",
        ).status_code
        == 403
    )
    assert (
        admin_client.patch(
            "/api/v1/organizations/invariant-org/",
            {"status": Organization.Status.SUSPENDED},
            format="json",
        ).status_code
        == 403
    )
    assert (
        admin_client.post(
            "/api/v1/organizations/invariant-org/ownership/transfer/",
            {"target_membership_id": str(admin_rel.id)},
            format="json",
        ).status_code
        == 403
    )
    assert (
        admin_client.post(
            f"/api/v1/organizations/invariant-org/members/{owner_rel.id}/suspend/",
            {},
            format="json",
        ).status_code
        == 403
    )

    # Unverified target rejected (400).
    assert (
        owner_client.post(
            "/api/v1/organizations/invariant-org/ownership/transfer/",
            {"target_membership_id": str(unverified_rel.id)},
            format="json",
        ).status_code
        == 400
    )

    # Simulate unexpected failure mid-transfer -> atomic rollback keeps original active owner and zero success logs.
    def _boom(**kwargs):
        raise RuntimeError("Simulated database failure during audit step")

    monkeypatch.setattr("apps.rbac.services.record_authorization_audit", _boom)
    with pytest.raises(RuntimeError):
        transfer_organization_ownership(
            organization=org,
            actor=owner,
            target_membership_id=admin_rel.id,
        )
    monkeypatch.undo()

    owner_rel.refresh_from_db()
    admin_rel.refresh_from_db()
    assert owner_rel.is_owner is True
    assert admin_rel.is_owner is False
    assert (
        OrganizationMembership.objects.filter(
            organization=org,
            status=OrganizationMembership.Status.ACTIVE,
            is_owner=True,
        ).count()
        == 1
    )
    assert not AuthorizationAuditLog.objects.filter(
        organization=org,
        action="ownership.transferred",
        outcome=AuthorizationAuditLog.Outcome.SUCCESS,
    ).exists()

    # Real transfer succeeds atomically.
    ok_resp = owner_client.post(
        "/api/v1/organizations/invariant-org/ownership/transfer/",
        {"target_membership_id": str(admin_rel.id)},
        format="json",
        HTTP_X_CORRELATION_ID="corr-xfer-41",
    )
    assert ok_resp.status_code == 200
    owner_rel.refresh_from_db()
    admin_rel.refresh_from_db()
    assert owner_rel.is_owner is False
    assert admin_rel.is_owner is True
    assert (
        OrganizationMembership.objects.filter(
            organization=org,
            status=OrganizationMembership.Status.ACTIVE,
            is_owner=True,
        ).count()
        == 1
    )


@pytest.mark.django_db
def test_audit_log_immutability_secret_scrubbing_denied_events_and_tenant_isolation() -> None:
    """Audit logs are append-only, scrub sensitive keys, record DENIED privileged actions, and isolate across tenants."""
    owner_a = _create_verified_user(email="audit.a@example.com")
    admin_a = _create_verified_user(email="audit.admin.a@example.com")
    owner_b = _create_verified_user(email="audit.b@example.com")

    client_a = _auth_client(owner_a)
    client_b = _auth_client(owner_b)

    org_a = _create_org_via_api(client_a, name="Audit Alpha", slug="audit-alpha")
    _create_org_via_api(client_b, name="Audit Beta", slug="audit-beta")

    admin_rel = _add_active_member(org_a, admin_a)
    admin_role = Role.objects.get(organization=org_a, slug="organization-admin")
    assign_role_to_membership(
        organization=org_a,
        actor=owner_a,
        membership_id=admin_rel.id,
        role_id=admin_role.id,
    )
    admin_client = _auth_client(admin_a)

    # Denied privileged actions persist DENIED audit logs.
    assert (
        admin_client.patch(
            "/api/v1/organizations/audit-alpha/",
            {"status": Organization.Status.CLOSED},
            format="json",
            HTTP_X_CORRELATION_ID="corr-deny-close",
        ).status_code
        == 403
    )
    assert (
        admin_client.post(
            "/api/v1/organizations/audit-alpha/ownership/transfer/",
            {"target_membership_id": str(admin_rel.id)},
            format="json",
            HTTP_X_CORRELATION_ID="corr-deny-xfer",
        ).status_code
        == 403
    )

    denied_logs = AuthorizationAuditLog.objects.filter(
        organization=org_a,
        outcome=AuthorizationAuditLog.Outcome.DENIED,
    )
    assert set(denied_logs.values_list("action", flat=True)) >= {
        "organization.close_denied",
        "ownership.transfer_denied",
    }

    # Secret scrubbing strips token/password/secret keys from metadata.
    entry = record_authorization_audit(
        organization=org_a,
        actor=owner_a,
        action="test.scrub",
        target_type="organization",
        target_id=org_a.id,
        metadata={
            "safe_key": "ok",
            "password": "leak",
            "invite_token": "secret-tok",
            "nested": {"client_secret": "leak", "keep": 1},
        },
    )
    assert entry.metadata == {"safe_key": "ok", "nested": {"keep": 1}}

    # Append-only immutability: update/delete via instance and queryset must fail.
    with pytest.raises(DjangoValidationError):
        entry.action = "tampered"
        entry.save()
    with pytest.raises(DjangoValidationError):
        entry.delete()
    with pytest.raises(DjangoValidationError):
        AuthorizationAuditLog.objects.filter(pk=entry.pk).update(action="tampered")
    with pytest.raises(DjangoValidationError):
        AuthorizationAuditLog.objects.filter(pk=entry.pk).delete()

    # Cross-tenant audit isolation (Org B owner gets 404 on Org A audit-logs).
    assert client_b.get("/api/v1/organizations/audit-alpha/audit-logs/").status_code == 404
    base_list = client_a.get("/api/v1/organizations/audit-alpha/audit-logs/?page_size=2")
    assert base_list.status_code == 200
    base_payload = base_list.json()
    assert base_payload["count"] >= 3
    assert len(base_payload["results"]) == 2
    assert "actor_email" in base_payload["results"][0]

    denied_only = client_a.get("/api/v1/organizations/audit-alpha/audit-logs/?outcome=denied")
    assert denied_only.status_code == 200
    assert len(denied_only.json()["results"]) >= 2
    assert all(row["outcome"] == "denied" for row in denied_only.json()["results"])

    # Filter by actor email, target_type, target_id, search, date range, and ordering
    by_actor = client_a.get(
        f"/api/v1/organizations/audit-alpha/audit-logs/?actor={admin_a.email}"
    )
    assert by_actor.status_code == 200
    assert all(row["actor_email"] == admin_a.email for row in by_actor.json()["results"])

    by_target = client_a.get(
        f"/api/v1/organizations/audit-alpha/audit-logs/?target_type=organization&target_id={org_a.id}"
    )
    assert by_target.status_code == 200
    assert any(row["action"] == "test.scrub" for row in by_target.json()["results"])

    by_search = client_a.get(
        "/api/v1/organizations/audit-alpha/audit-logs/?search=corr-deny-close&ordering=created_at"
    )
    assert by_search.status_code == 200
    assert any(row["correlation_id"] == "corr-deny-close" for row in by_search.json()["results"])

    today_str = timezone.now().date().isoformat()
    by_dates = client_a.get(
        f"/api/v1/organizations/audit-alpha/audit-logs/?start_date={today_str}&end_date={today_str}"
    )
    assert by_dates.status_code == 200
    assert by_dates.json()["count"] >= 1

    # Validation checks: invalid outcome, invalid ordering, invalid date, start > end
    assert client_a.get("/api/v1/organizations/audit-alpha/audit-logs/?outcome=bogus").status_code == 400
    assert client_a.get("/api/v1/organizations/audit-alpha/audit-logs/?ordering=password").status_code == 400
    assert client_a.get("/api/v1/organizations/audit-alpha/audit-logs/?start_date=not-a-date").status_code == 400
    assert (
        client_a.get(
            "/api/v1/organizations/audit-alpha/audit-logs/?start_date=2026-12-10&end_date=2026-12-01"
        ).status_code
        == 400
    )

    # Active member without audit.view receives 403 Forbidden
    plain_user = _create_verified_user(email="audit.plain@example.com")
    _add_active_member(org_a, plain_user)
    plain_client = _auth_client(plain_user)
    assert plain_client.get("/api/v1/organizations/audit-alpha/audit-logs/").status_code == 403


@pytest.mark.django_db
def test_audit_log_export_csv_json_and_rbac() -> None:
    """Audit log export enforces RBAC/404 isolation, filter parity, formula safety, and records audit.exported."""
    owner_a = _create_verified_user(email="auditexp.a@example.com")
    member_a = _create_verified_user(email="auditexp.mem@example.com")
    outsider = _create_verified_user(email="auditexp.b@example.com")

    client_a = _auth_client(owner_a)
    client_outsider = _auth_client(outsider)
    org_a = _create_org_via_api(client_a, name="Export Alpha", slug="export-alpha")
    _create_org_via_api(client_outsider, name="Export Beta", slug="export-beta")
    _add_active_member(org_a, member_a)
    member_client = _auth_client(member_a)

    # Cross-tenant outsider gets 404; member without audit.view gets 403.
    assert client_outsider.get("/api/v1/organizations/export-alpha/audit-logs/export/").status_code == 404
    assert member_client.get("/api/v1/organizations/export-alpha/audit-logs/export/").status_code == 403
    assert (
        client_a.get("/api/v1/organizations/export-alpha/audit-logs/export/?export_format=xml").status_code
        == 400
    )

    # Seed events including spreadsheet formula characters to verify CSV injection neutralization.
    record_authorization_audit(
        organization=org_a,
        actor=owner_a,
        action="=CMD('calc')",
        target_type="incident",
        target_id="inc-exp-42",
        outcome=AuthorizationAuditLog.Outcome.DENIED,
        correlation_id="+1+1",
        metadata={"note": "@SUM(A1:A2)"},
    )

    csv_res = client_a.get(
        "/api/v1/organizations/export-alpha/audit-logs/export/?outcome=denied&target_id=inc-exp-42"
    )
    assert csv_res.status_code == 200
    assert "text/csv" in csv_res["Content-Type"]
    assert 'attachment; filename="export-alpha-audit-logs.csv"' in csv_res["Content-Disposition"]
    csv_body = csv_res.content.decode("utf-8")
    assert "'=CMD('calc')" in csv_body
    assert "'+1+1" in csv_body
    assert "inc-exp-42" in csv_body

    json_res = client_a.get(
        "/api/v1/organizations/export-alpha/audit-logs/export/?export_format=json&outcome=denied&target_id=inc-exp-42"
    )
    assert json_res.status_code == 200
    json_payload = json_res.json()
    assert json_payload["organization_slug"] == "export-alpha"
    assert json_payload["count"] == 1
    assert json_payload["filters"]["outcome"] == "denied"
    assert json_payload["filters"]["target_id"] == "inc-exp-42"
    assert json_payload["results"][0]["action"] == "=CMD('calc')"

    exported_events = AuthorizationAuditLog.objects.filter(
        organization=org_a,
        action="audit.exported",
    )
    assert exported_events.count() == 2


@pytest.mark.django_db
def test_scope_cross_tenant_idor_team_non_grant_and_resource_fail_closed() -> None:
    """Service/Environment roles cannot be assigned; TeamMembership grants zero perms; cross-org IDOR returns 404."""
    owner_a = _create_verified_user(email="sec.a@example.com")
    member_a = _create_verified_user(email="sec.mem.a@example.com")
    owner_b = _create_verified_user(email="sec.b@example.com")

    client_a = _auth_client(owner_a)
    client_b = _auth_client(owner_b)

    org_a = _create_org_via_api(client_a, name="Scope Alpha", slug="scope-alpha")
    org_b = _create_org_via_api(client_b, name="Scope Beta", slug="scope-beta")
    mem_a = _add_active_member(org_a, member_a)

    # TeamMembership confers zero permissions.
    team = Team.objects.create(organization=org_a, name="Infra Ops")
    TeamMembership.objects.create(
        organization=org_a,
        team=team,
        organization_membership=mem_a,
    )
    assert get_effective_permissions(member_a, org_a) == []
    assert has_permission(member_a, "organization.teams.view", org_a) is False

    # Service and Environment scoped roles cannot be assigned without resource models.
    svc_role = create_custom_role(
        organization=org_a,
        actor=owner_a,
        name="Svc Scoped",
        scope_type=ScopeType.SERVICE,
    )
    env_role = create_custom_role(
        organization=org_a,
        actor=owner_a,
        name="Env Scoped",
        scope_type=ScopeType.ENVIRONMENT,
    )
    for scoped_role in (svc_role, env_role):
        assert (
            client_a.post(
                f"/api/v1/organizations/scope-alpha/members/{mem_a.id}/roles/",
                {"role_id": str(scoped_role.id)},
                format="json",
            ).status_code
            == 400
        )
        with pytest.raises(DjangoValidationError):
            MembershipRole.objects.create(
                organization_membership=mem_a,
                role=scoped_role,
            )

    # Resource-scoped evaluations fail closed until Phase 5 Service/Environment models exist.
    assert has_permission(owner_a, "organization.view", org_a, resource={"id": "any"}) is False
    assert has_permission(owner_a, "organization.view", org_a, environment={"id": "any"}) is False

    # Inheritance contract consistency.
    assert evaluate_inheritance_rule(
        has_service_grant=False,
        has_environment_grant=True,
        environment_restricted=True,
    ) is False
    assert evaluate_inheritance_rule(
        has_service_grant=True,
        has_environment_grant=None,
        environment_restricted=False,
    ) is True
    assert evaluate_inheritance_rule(
        has_service_grant=True,
        has_environment_grant=False,
        environment_restricted=True,
    ) is False

    # Cross-tenant IDOR: Org B owner cannot touch Org A roles, members, permissions, or org_id override.
    role_b = create_custom_role(
        organization=org_b,
        actor=owner_b,
        name="Beta Only",
        permission_codes=["organization.teams.view"],
    )
    assert client_b.get("/api/v1/organizations/scope-alpha/roles/").status_code == 404
    assert client_b.get("/api/v1/organizations/scope-alpha/permissions/").status_code == 404
    assert (
        client_b.get(
            f"/api/v1/organizations/scope-alpha/members/{mem_a.id}/effective-permissions/"
        ).status_code
        == 404
    )
    assert (
        client_a.post(
            f"/api/v1/organizations/scope-alpha/members/{mem_a.id}/roles/",
            {"role_id": str(role_b.id), "organization_id": str(org_b.id)},
            format="json",
        ).status_code
        == 400
    )

    # Suspending/removing member immediately clears effective permissions and hides tenant (404).
    assert (
        client_a.post(
            f"/api/v1/organizations/scope-alpha/members/{mem_a.id}/suspend/",
            {},
            format="json",
        ).status_code
        == 200
    )
    assert get_effective_permissions(member_a, org_a) == []
    assert _auth_client(member_a).get("/api/v1/organizations/scope-alpha/authorization/me/").status_code == 404
    with pytest.raises(Http404):
        require_permission(member_a, "organization.teams.view", org_a)


@pytest.mark.django_db(transaction=True)
def test_concurrent_ownership_transfer_preserves_single_owner() -> None:
    """Concurrent ownership transfer attempts must result in strictly one active owner."""
    owner = _create_verified_user(email="conc.owner@example.com")
    target_one = _create_verified_user(email="conc.one@example.com")
    target_two = _create_verified_user(email="conc.two@example.com")

    owner_client = _auth_client(owner)
    org = _create_org_via_api(owner_client, name="Concurrent Org", slug="concurrent-org")
    t1_rel = _add_active_member(org, target_one)
    t2_rel = _add_active_member(org, target_two)

    if connection.vendor == "postgresql":
        barrier = Barrier(2)

        def _attempt(target_id):
            close_old_connections()
            barrier.wait(timeout=5)
            try:
                transfer_organization_ownership(
                    organization=org,
                    actor=owner,
                    target_membership_id=target_id,
                )
                return "ok"
            except PermissionDenied:
                return "denied"
            finally:
                close_old_connections()

        with ThreadPoolExecutor(max_workers=2) as pool:
            outcomes = list(pool.map(_attempt, [t1_rel.id, t2_rel.id]))

        assert outcomes.count("ok") == 1
        assert outcomes.count("denied") == 1
    else:
        # In-memory SQLite serializes writes on a single connection; verify first transfer succeeds
        # and stale-actor second attempt is immediately rejected with PermissionDenied.
        transfer_organization_ownership(
            organization=org,
            actor=owner,
            target_membership_id=t1_rel.id,
        )
        with pytest.raises(PermissionDenied):
            transfer_organization_ownership(
                organization=org,
                actor=owner,
                target_membership_id=t2_rel.id,
            )

    active_owners = list(
        OrganizationMembership.objects.filter(
            organization=org,
            status=OrganizationMembership.Status.ACTIVE,
            is_owner=True,
        ).values_list("id", flat=True)
    )
    assert len(active_owners) == 1
    assert active_owners[0] in {t1_rel.id, t2_rel.id}


@pytest.mark.django_db
def test_has_permission_and_evaluate_permission_enforce_require_operational() -> None:
    """require_operational blocks even read-exempt permissions on suspended orgs while preserving non-member 404."""
    sync_permission_catalog()
    owner = _create_verified_user(email="reqop.owner@example.com")
    outsider = _create_verified_user(email="reqop.outsider@example.com")
    owner_client = _auth_client(owner)
    resp = owner_client.post(
        "/api/v1/organizations/",
        {"name": "ReqOp Org", "slug": "reqop-org"},
        format="json",
    )
    assert resp.status_code == 201
    org = Organization.objects.get(slug="reqop-org")

    assert has_permission(owner, "organization.view", org, require_operational=True) is True
    assert has_permission(owner, "organization.roles.create", org, require_operational=True) is True
    # Unknown permission code must always fail closed.
    unknown_decision = evaluate_permission(owner, "role.manage", org, require_operational=True)
    assert unknown_decision.allowed is False
    assert unknown_decision.code == "inactive_or_unknown_permission"

    org.status = Organization.Status.SUSPENDED
    org.save(update_fields=["status"])

    # Read-exempt permission stays allowed when require_operational=False, denied when True.
    assert "organization.view" in NON_OPERATIONAL_READ_PERMISSION_CODES
    assert has_permission(owner, "organization.view", org, require_operational=False) is True
    assert has_permission(owner, "organization.view", org, require_operational=True) is False
    decision = evaluate_permission(owner, "organization.view", org, require_operational=True)
    assert decision.allowed is False
    assert decision.code == "organization_not_operational"

    # Non-exempt write permission is denied on suspended orgs regardless of flag.
    assert has_permission(owner, "organization.roles.create", org, require_operational=False) is False
    assert has_permission(owner, "organization.roles.create", org, require_operational=True) is False
    assert has_permission(owner, "organization.roles.assign", org, require_operational=False) is False
    assert has_permission(owner, "organization.roles.assign", org, require_operational=True) is False

    # Non-member check runs before operational status check (404 concealment preserved).
    with pytest.raises(Http404):
        require_permission(outsider, "organization.view", org, require_operational=True)
