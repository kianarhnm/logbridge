"""Phase 5.2 comprehensive tests for Resource Access Grants and Scoped RBAC."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier

import pytest
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import IntegrityError, close_old_connections, connection, transaction
from django.utils import timezone
from rest_framework.exceptions import ValidationError as DRFValidationError
from rest_framework.test import APIClient

from apps.accounts.models import User as AccountUser
from apps.accounts.tokens import issue_token_pair_for_user
from apps.organizations.models import Organization, OrganizationMembership, Team, TeamMembership
from apps.rbac.catalog import ScopeType
from apps.rbac.engine import evaluate_permission, get_effective_permissions, has_permission
from apps.rbac.models import (
    AuthorizationAuditLog,
    EnvironmentAccessGrant,
    MembershipRole,
    ResourceMembershipRole,
    Role,
    ServiceAccessGrant,
)
from apps.rbac.resource_grant_services import (
    assign_role_to_environment_grant,
    assign_role_to_service_grant,
    grant_environment_access,
    grant_service_access,
    revoke_environment_access,
    revoke_service_access,
)
from apps.rbac.services import (
    assign_role_to_membership,
    create_custom_role,
    delete_custom_role,
    sync_permission_catalog,
)
from apps.services.models import Environment
from apps.services.services import create_environment, create_service

User = get_user_model()


def _create_verified_user(*, email: str, password: str = "StrongGrantPass!2026") -> AccountUser:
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
    resp = client.post(
        "/api/v1/organizations/",
        {"name": name, "slug": slug},
        format="json",
    )
    assert resp.status_code == 201
    return Organization.objects.get(slug=slug)


def _add_member(
    org: Organization,
    user: AccountUser,
    *,
    status: str = OrganizationMembership.Status.ACTIVE,
) -> OrganizationMembership:
    return OrganizationMembership.objects.create(
        organization=org,
        user=user,
        status=status,
        is_owner=False,
        joined_at=timezone.now() if status == OrganizationMembership.Status.ACTIVE else None,
    )


@pytest.mark.django_db
def test_service_access_grant_and_scoped_role_end_to_end() -> None:
    """ServiceAccessGrant + SERVICE-scoped Role authorizes ONLY the granted service cleanly."""
    sync_permission_catalog()
    owner = _create_verified_user(email="rg.owner1@example.com")
    member = _create_verified_user(email="rg.member1@example.com")
    owner_client = _auth_client(owner)
    member_client = _auth_client(member)

    org = _create_org(owner_client, name="Grant Org One", slug="grant-org-one")
    member_rel = _add_member(org, member)

    svc_granted = create_service(organization=org, actor=owner, name="Payments API")
    svc_other = create_service(organization=org, actor=owner, name="Internal Billing")

    # Member with zero grants receives 403 on services collection and detail endpoints.
    assert member_client.get("/api/v1/organizations/grant-org-one/services/").status_code == 403
    assert (
        member_client.get(
            f"/api/v1/organizations/grant-org-one/services/{svc_granted.id}/"
        ).status_code
        == 403
    )

    svc_operator = create_custom_role(
        organization=org,
        actor=owner,
        name="Service Operator",
        scope_type=ScopeType.SERVICE,
        permission_codes=["service.view", "service.update", "environment.create"],
    )

    # Owner creates ServiceAccessGrant + assigns SERVICE-scoped role via HTTP API.
    grant_resp = owner_client.post(
        f"/api/v1/organizations/grant-org-one/services/{svc_granted.id}/access-grants/",
        {
            "organization_membership_id": str(member_rel.id),
            "role_ids": [str(svc_operator.id)],
        },
        HTTP_X_CORRELATION_ID="corr-svc-grant-1",
        format="json",
    )
    assert grant_resp.status_code == 201
    grant_data = grant_resp.json()["access_grant"]
    assert grant_data["is_effective"] is True
    assert grant_data["is_revoked"] is False
    assert grant_data["is_expired"] is False
    assert [r["role"]["id"] for r in grant_data["role_assignments"]] == [str(svc_operator.id)]

    # Member lists services -> ONLY svc_granted is visible.
    list_resp = member_client.get("/api/v1/organizations/grant-org-one/services/")
    assert list_resp.status_code == 200
    assert [item["id"] for item in list_resp.json()["results"]] == [str(svc_granted.id)]

    # Member can retrieve & update svc_granted and create a staging environment.
    assert (
        member_client.get(
            f"/api/v1/organizations/grant-org-one/services/{svc_granted.id}/"
        ).status_code
        == 200
    )
    assert (
        member_client.patch(
            f"/api/v1/organizations/grant-org-one/services/{svc_granted.id}/",
            {"description": "Updated by granted operator"},
            format="json",
        ).status_code
        == 200
    )
    assert (
        member_client.post(
            f"/api/v1/organizations/grant-org-one/services/{svc_granted.id}/environments/",
            {"name": "Staging", "environment_type": Environment.EnvironmentType.STAGING},
            format="json",
        ).status_code
        == 201
    )

    # Unassigned permission (service.delete / archive) and ungranted service remain 403.
    assert (
        member_client.post(
            f"/api/v1/organizations/grant-org-one/services/{svc_granted.id}/archive/",
            format="json",
        ).status_code
        == 403
    )
    assert (
        member_client.get(
            f"/api/v1/organizations/grant-org-one/services/{svc_other.id}/"
        ).status_code
        == 403
    )

    # Grant detail and list APIs expose the grant cleanly to owner.
    grants_list_resp = owner_client.get(
        f"/api/v1/organizations/grant-org-one/services/{svc_granted.id}/access-grants/"
    )
    assert grants_list_resp.status_code == 200
    assert [g["id"] for g in grants_list_resp.json()["results"]] == [grant_data["id"]]
    assert (
        owner_client.get(
            f"/api/v1/organizations/grant-org-one/services/{svc_granted.id}/access-grants/{grant_data['id']}/"
        ).status_code
        == 200
    )


@pytest.mark.django_db
def test_team_membership_never_grants_resource_access() -> None:
    """TeamMembership on Service.owner_team continues to grant zero RBAC or resource permissions."""
    sync_permission_catalog()
    owner = _create_verified_user(email="team.own@example.com")
    teammate = _create_verified_user(email="team.mem@example.com")
    org = _create_org(_auth_client(owner), name="Team Boundary Org", slug="team-boundary-org")
    teammate_rel = _add_member(org, teammate)

    team = Team.objects.create(organization=org, name="SRE Core", slug="sre-core")
    TeamMembership.objects.create(
        organization=org,
        team=team,
        organization_membership=teammate_rel,
    )
    svc = create_service(organization=org, actor=owner, name="Core Router", owner_team_id=team.id)
    assert has_permission(teammate, "service.view", org, resource=svc) is False


@pytest.mark.django_db
def test_cross_org_grant_and_role_assignment_rejected() -> None:
    """Cross-organization memberships, services, environments, and roles are rejected."""
    sync_permission_catalog()
    owner_a = _create_verified_user(email="xorg.a@example.com")
    owner_b = _create_verified_user(email="xorg.b@example.com")
    user_b = _create_verified_user(email="xorg.mem@example.com")
    client_a = _auth_client(owner_a)
    client_b = _auth_client(owner_b)

    org_a = _create_org(client_a, name="Cross Grant A", slug="cross-grant-a")
    org_b = _create_org(client_b, name="Cross Grant B", slug="cross-grant-b")
    rel_b = _add_member(org_b, user_b)
    rel_a = _add_member(org_a, _create_verified_user(email="xorg.mema@example.com"))

    svc_a = create_service(organization=org_a, actor=owner_a, name="Service A")
    env_a = create_environment(
        organization=org_a,
        actor=owner_a,
        service_id=svc_a.id,
        name="Production",
        environment_type=Environment.EnvironmentType.PRODUCTION,
    )
    role_a = create_custom_role(
        organization=org_a,
        actor=owner_a,
        name="Svc Viewer A",
        scope_type=ScopeType.SERVICE,
        permission_codes=["service.view"],
    )
    role_b = create_custom_role(
        organization=org_b,
        actor=owner_b,
        name="Svc Viewer B",
        scope_type=ScopeType.SERVICE,
        permission_codes=["service.view"],
    )

    # Cross-org membership rejected via API and model.clean().
    bad_resp = client_a.post(
        f"/api/v1/organizations/cross-grant-a/services/{svc_a.id}/access-grants/",
        {"organization_membership_id": str(rel_b.id), "role_ids": [str(role_a.id)]},
        format="json",
    )
    assert bad_resp.status_code == 400
    with pytest.raises(DjangoValidationError):
        ServiceAccessGrant(
            organization_membership=rel_b,
            service=svc_a,
            granted_by=owner_a,
        ).full_clean()
    with pytest.raises(DjangoValidationError):
        EnvironmentAccessGrant(
            organization_membership=rel_b,
            environment=env_a,
            granted_by=owner_a,
        ).full_clean()

    # Cross-org role rejected via API and model.clean().
    cross_role_resp = client_a.post(
        f"/api/v1/organizations/cross-grant-a/services/{svc_a.id}/access-grants/",
        {"organization_membership_id": str(rel_a.id), "role_ids": [str(role_b.id)]},
        format="json",
    )
    assert cross_role_resp.status_code == 400

    valid_grant = grant_service_access(
        organization=org_a,
        actor=owner_a,
        service_id=svc_a.id,
        organization_membership_id=rel_a.id,
    )
    with pytest.raises(DjangoValidationError):
        ResourceMembershipRole(
            service_access_grant=valid_grant,
            role=role_b,
            assigned_by=owner_a,
        ).full_clean()

    # Duplicate active grant rejected (400).
    dup_resp = client_a.post(
        f"/api/v1/organizations/cross-grant-a/services/{svc_a.id}/access-grants/",
        {"organization_membership_id": str(rel_a.id)},
        format="json",
    )
    assert dup_resp.status_code == 400

    # Revoking and re-granting preserves revocation history and issues a fresh active grant.
    revoke_resp = client_a.post(
        f"/api/v1/organizations/cross-grant-a/services/{svc_a.id}/access-grants/{valid_grant.id}/revoke/",
        format="json",
    )
    assert revoke_resp.status_code == 200
    regrant_resp = client_a.post(
        f"/api/v1/organizations/cross-grant-a/services/{svc_a.id}/access-grants/",
        {"organization_membership_id": str(rel_a.id), "role_ids": [str(role_a.id)]},
        format="json",
    )
    assert regrant_resp.status_code == 201
    assert ServiceAccessGrant.objects.filter(organization_membership=rel_a, service=svc_a).count() == 2


@pytest.mark.django_db
def test_environment_grant_requires_valid_parent_service_grant() -> None:
    """EnvironmentAccessGrant fails without an active unexpired parent ServiceAccessGrant and deactivates if parent expires or revokes."""
    sync_permission_catalog()
    owner = _create_verified_user(email="parent.owner@example.com")
    member = _create_verified_user(email="parent.mem@example.com")
    owner_client = _auth_client(owner)
    member_client = _auth_client(member)

    org = _create_org(owner_client, name="Parent Grant Org", slug="parent-grant-org")
    member_rel = _add_member(org, member)
    svc = create_service(organization=org, actor=owner, name="Ledger Service")
    prod = create_environment(
        organization=org,
        actor=owner,
        service_id=svc.id,
        name="Production",
        environment_type=Environment.EnvironmentType.PRODUCTION,
    )
    env_role = create_custom_role(
        organization=org,
        actor=owner,
        name="Prod Viewer",
        scope_type=ScopeType.ENVIRONMENT,
        permission_codes=["environment.view"],
    )

    # Attempting to create EnvironmentAccessGrant before ServiceAccessGrant fails (400 & clean()).
    no_parent_resp = owner_client.post(
        f"/api/v1/organizations/parent-grant-org/environments/{prod.id}/access-grants/",
        {"organization_membership_id": str(member_rel.id), "role_ids": [str(env_role.id)]},
        format="json",
    )
    assert no_parent_resp.status_code == 400
    with pytest.raises(DjangoValidationError):
        EnvironmentAccessGrant(
            organization_membership=member_rel,
            environment=prod,
            granted_by=owner,
        ).full_clean()

    # Issue parent service grant, then environment grant -> access works.
    svc_grant = grant_service_access(
        organization=org,
        actor=owner,
        service_id=svc.id,
        organization_membership_id=member_rel.id,
    )
    env_grant = grant_environment_access(
        organization=org,
        actor=owner,
        environment_id=prod.id,
        organization_membership_id=member_rel.id,
        role_ids=[env_role.id],
    )
    assert has_permission(member, "environment.view", org, resource=svc, environment=prod) is True
    assert (
        member_client.get(
            f"/api/v1/organizations/parent-grant-org/services/{svc.id}/environments/{prod.id}/"
        ).status_code
        == 200
    )

    # Revoking parent ServiceAccessGrant immediately invalidates child EnvironmentAccessGrant runtime access!
    revoke_service_access(
        organization=org,
        actor=owner,
        service_id=svc.id,
        grant_id=svc_grant.id,
    )
    env_grant.refresh_from_db()
    assert env_grant.is_revoked is False
    assert env_grant.has_valid_parent_service_grant() is False
    assert env_grant.is_effective_at() is False
    assert has_permission(member, "environment.view", org, resource=svc, environment=prod) is False
    assert (
        member_client.get(
            f"/api/v1/organizations/parent-grant-org/services/{svc.id}/environments/{prod.id}/"
        ).status_code
        == 403
    )

    # Same if new parent grant expires: expired parent immediately blocks child env access.
    new_parent = grant_service_access(
        organization=org,
        actor=owner,
        service_id=svc.id,
        organization_membership_id=member_rel.id,
        expires_at=timezone.now() + timedelta(hours=1),
    )
    assert has_permission(member, "environment.view", org, resource=svc, environment=prod) is True
    ServiceAccessGrant.objects.filter(pk=new_parent.id).update(
        expires_at=timezone.now() - timedelta(seconds=1)
    )
    assert has_permission(member, "environment.view", org, resource=svc, environment=prod) is False


@pytest.mark.django_db
def test_unrestricted_environment_inheritance_vs_missing_permission() -> None:
    """Unrestricted Development/Staging inherit from SERVICE-scoped roles only when the role includes the permission."""
    sync_permission_catalog()
    owner = _create_verified_user(email="inh.owner@example.com")
    member_full = _create_verified_user(email="inh.full@example.com")
    member_min = _create_verified_user(email="inh.min@example.com")
    owner_client = _auth_client(owner)

    org = _create_org(owner_client, name="Inheritance Org", slug="inheritance-org")
    full_rel = _add_member(org, member_full)
    min_rel = _add_member(org, member_min)

    svc = create_service(organization=org, actor=owner, name="Search Engine")
    dev_env = create_environment(
        organization=org,
        actor=owner,
        service_id=svc.id,
        name="Development",
        environment_type=Environment.EnvironmentType.DEVELOPMENT,
    )
    assert dev_env.is_restricted is False

    svc_full_role = create_custom_role(
        organization=org,
        actor=owner,
        name="Service Dev Full",
        scope_type=ScopeType.SERVICE,
        permission_codes=["service.view", "environment.view", "environment.update"],
    )
    svc_read_only_role = create_custom_role(
        organization=org,
        actor=owner,
        name="Service Read Only",
        scope_type=ScopeType.SERVICE,
        permission_codes=["service.view"],
    )

    grant_service_access(
        organization=org,
        actor=owner,
        service_id=svc.id,
        organization_membership_id=full_rel.id,
        role_ids=[svc_full_role.id],
    )
    grant_service_access(
        organization=org,
        actor=owner,
        service_id=svc.id,
        organization_membership_id=min_rel.id,
        role_ids=[svc_read_only_role.id],
    )

    # Full service role inherits environment.view & environment.update on unrestricted Development without EnvironmentAccessGrant.
    full_client = _auth_client(member_full)
    assert (
        full_client.get(
            f"/api/v1/organizations/inheritance-org/services/{svc.id}/environments/"
        ).status_code
        == 200
    )
    assert (
        full_client.patch(
            f"/api/v1/organizations/inheritance-org/services/{svc.id}/environments/{dev_env.id}/",
            {"description": "Inherited update"},
            format="json",
        ).status_code
        == 200
    )

    # Minimal service role (only service.view) STILL lacks environment.view -> 403.
    min_client = _auth_client(member_min)
    assert has_permission(member_min, "service.view", org, resource=svc) is True
    assert has_permission(member_min, "environment.view", org, resource=svc, environment=dev_env) is False
    assert (
        min_client.get(
            f"/api/v1/organizations/inheritance-org/services/{svc.id}/environments/{dev_env.id}/"
        ).status_code
        == 403
    )


@pytest.mark.django_db
def test_restricted_production_requires_all_four_gates() -> None:
    """Restricted Production access requires ALL 4 conditions: parent ServiceAccessGrant, EnvironmentAccessGrant, ENVIRONMENT role, implemented perm."""
    sync_permission_catalog()
    owner = _create_verified_user(email="prod4.owner@example.com")
    member = _create_verified_user(email="prod4.member@example.com")
    owner_client = _auth_client(owner)
    member_client = _auth_client(member)

    org = _create_org(owner_client, name="Prod Gates Org", slug="prod-gates-org")
    member_rel = _add_member(org, member)
    svc = create_service(organization=org, actor=owner, name="Core Checkout")
    prod = create_environment(
        organization=org,
        actor=owner,
        service_id=svc.id,
        name="Production",
        environment_type=Environment.EnvironmentType.PRODUCTION,
    )
    assert prod.is_restricted is True

    svc_role = create_custom_role(
        organization=org,
        actor=owner,
        name="Svc Wide Env Role",
        scope_type=ScopeType.SERVICE,
        permission_codes=["service.view", "environment.view", "environment.update"],
    )
    env_view_only_role = create_custom_role(
        organization=org,
        actor=owner,
        name="Prod Read Role",
        scope_type=ScopeType.ENVIRONMENT,
        permission_codes=["environment.view"],
    )
    env_update_role = create_custom_role(
        organization=org,
        actor=owner,
        name="Prod Maintainer Role",
        scope_type=ScopeType.ENVIRONMENT,
        permission_codes=["environment.view", "environment.update"],
    )

    # Gate 1 + 2: ServiceAccessGrant with SERVICE role holding environment.view is NOT enough for restricted Production.
    grant_service_access(
        organization=org,
        actor=owner,
        service_id=svc.id,
        organization_membership_id=member_rel.id,
        role_ids=[svc_role.id],
    )
    assert evaluate_permission(member, "environment.view", org, resource=svc, environment=prod).code == "resource_access_denied"
    assert (
        member_client.get(
            f"/api/v1/organizations/prod-gates-org/services/{svc.id}/environments/"
        ).json()["results"]
        == []
    )

    # Gate 3: EnvironmentAccessGrant WITHOUT any Role still denies (permission_denied).
    env_grant = grant_environment_access(
        organization=org,
        actor=owner,
        environment_id=prod.id,
        organization_membership_id=member_rel.id,
    )
    assert evaluate_permission(member, "environment.view", org, resource=svc, environment=prod).code == "permission_denied"
    assert (
        member_client.get(
            f"/api/v1/organizations/prod-gates-org/services/{svc.id}/environments/{prod.id}/"
        ).status_code
        == 403
    )

    # Assign environment.view-only ENVIRONMENT role -> GET succeeds (200), PATCH denied (403).
    assign_resp = owner_client.post(
        f"/api/v1/organizations/prod-gates-org/environments/{prod.id}/access-grants/{env_grant.id}/roles/",
        {"role_id": str(env_view_only_role.id)},
        format="json",
    )
    assert assign_resp.status_code == 201
    assert (
        member_client.get(
            f"/api/v1/organizations/prod-gates-org/services/{svc.id}/environments/{prod.id}/"
        ).status_code
        == 200
    )
    assert (
        member_client.patch(
            f"/api/v1/organizations/prod-gates-org/services/{svc.id}/environments/{prod.id}/",
            {"description": "not yet permitted"},
            format="json",
        ).status_code
        == 403
    )

    # Gate 4: Unimplemented permission (monitoring.view) remains denied.
    assert (
        evaluate_permission(member, "monitoring.view", org, resource=svc, environment=prod).code
        == "permission_unimplemented"
    )

    # Add environment.update role -> both GET & PATCH return 200, and effective_permissions matches engine.
    assert (
        owner_client.post(
            f"/api/v1/organizations/prod-gates-org/environments/{prod.id}/access-grants/{env_grant.id}/roles/",
            {"role_id": str(env_update_role.id)},
            format="json",
        ).status_code
        == 201
    )
    assert set(get_effective_permissions(member, org, resource=svc, environment=prod)) == {
        "environment.update",
        "environment.view",
    }
    assert (
        member_client.patch(
            f"/api/v1/organizations/prod-gates-org/services/{svc.id}/environments/{prod.id}/",
            {"description": "authorized prod update"},
            format="json",
        ).status_code
        == 200
    )


@pytest.mark.django_db
def test_grant_deletion_blocked_and_resource_role_constraints() -> None:
    """Hard deletion of grants is blocked; ResourceMembershipRole enforces XOR grant check and blocks role deletion while referenced."""
    sync_permission_catalog()
    owner = _create_verified_user(email="delblk.own@example.com")
    member = _create_verified_user(email="delblk.mem@example.com")
    org = _create_org(_auth_client(owner), name="Grant Constraints Org", slug="grant-constraints-org")
    member_rel = _add_member(org, member)

    svc = create_service(organization=org, actor=owner, name="Queue Worker")
    env = create_environment(
        organization=org,
        actor=owner,
        service_id=svc.id,
        name="Production",
        environment_type=Environment.EnvironmentType.PRODUCTION,
    )
    svc_role = create_custom_role(
        organization=org,
        actor=owner,
        name="Queue Svc Role",
        scope_type=ScopeType.SERVICE,
        permission_codes=["service.view"],
    )
    env_role = create_custom_role(
        organization=org,
        actor=owner,
        name="Queue Env Role",
        scope_type=ScopeType.ENVIRONMENT,
        permission_codes=["environment.view"],
    )

    svc_grant = grant_service_access(
        organization=org,
        actor=owner,
        service_id=svc.id,
        organization_membership_id=member_rel.id,
        role_ids=[svc_role.id],
    )
    env_grant = grant_environment_access(
        organization=org,
        actor=owner,
        environment_id=env.id,
        organization_membership_id=member_rel.id,
        role_ids=[env_role.id],
    )

    # Hard delete blocked on both grants.
    with pytest.raises(DjangoValidationError):
        svc_grant.delete()
    with pytest.raises(DjangoValidationError):
        env_grant.delete()

    # XOR constraint: neither grant OR both grants rejected cleanly and via DB constraint.
    with pytest.raises(DjangoValidationError):
        ResourceMembershipRole(
            service_access_grant=svc_grant,
            environment_access_grant=env_grant,
            role=svc_role,
            assigned_by=owner,
        ).full_clean()
    with pytest.raises(IntegrityError), transaction.atomic():
        ResourceMembershipRole.objects.bulk_create(
            [
                ResourceMembershipRole(
                    service_access_grant=None,
                    environment_access_grant=None,
                    role=svc_role,
                    assigned_by=owner,
                )
            ]
        )

    # Custom role referenced by ResourceMembershipRole cannot be deleted until removed.
    with pytest.raises(DRFValidationError):
        delete_custom_role(organization=org, actor=owner, role_id=svc_role.id)

    # Assigning a role to a revoked grant fails validation.
    svc_grant = revoke_service_access(
        organization=org,
        actor=owner,
        service_id=svc.id,
        grant_id=svc_grant.id,
    )
    other_svc_role = create_custom_role(
        organization=org,
        actor=owner,
        name="Another Svc Role",
        scope_type=ScopeType.SERVICE,
        permission_codes=["service.update"],
    )
    with pytest.raises(DjangoValidationError):
        ResourceMembershipRole(
            service_access_grant=svc_grant,
            role=other_svc_role,
            assigned_by=owner,
        ).full_clean()


@pytest.mark.django_db
def test_multiple_resource_roles_union_and_duplicate_rejection() -> None:
    """Multiple compatible roles on one grant unite cleanly; duplicates on same grant return 400."""
    sync_permission_catalog()
    owner = _create_verified_user(email="union.own@example.com")
    member = _create_verified_user(email="union.mem@example.com")
    owner_client = _auth_client(owner)

    org = _create_org(owner_client, name="Union Org", slug="union-org")
    member_rel = _add_member(org, member)
    svc = create_service(organization=org, actor=owner, name="Webhook Service")

    role_read = create_custom_role(
        organization=org,
        actor=owner,
        name="Svc Reader",
        scope_type=ScopeType.SERVICE,
        permission_codes=["service.view"],
    )
    role_edit = create_custom_role(
        organization=org,
        actor=owner,
        name="Svc Editor",
        scope_type=ScopeType.SERVICE,
        permission_codes=["service.update"],
    )

    grant = grant_service_access(
        organization=org,
        actor=owner,
        service_id=svc.id,
        organization_membership_id=member_rel.id,
        role_ids=[role_read.id, role_edit.id],
    )
    assert set(get_effective_permissions(member, org, resource=svc)) == {
        "service.update",
        "service.view",
    }

    dup_resp = owner_client.post(
        f"/api/v1/organizations/union-org/services/{svc.id}/access-grants/{grant.id}/roles/",
        {"role_id": str(role_read.id)},
        format="json",
    )
    assert dup_resp.status_code == 400


@pytest.mark.django_db
def test_incompatible_role_scopes_rejected() -> None:
    """SERVICE/ENVIRONMENT/ORGANIZATION/PLATFORM role scopes are strictly validated across all grant paths."""
    sync_permission_catalog()
    owner = _create_verified_user(email="scope.own@example.com")
    member = _create_verified_user(email="scope.mem@example.com")
    owner_client = _auth_client(owner)

    org = _create_org(owner_client, name="Scope Boundary Org", slug="scope-boundary-org")
    member_rel = _add_member(org, member)
    svc = create_service(organization=org, actor=owner, name="Auth Core")
    env = create_environment(
        organization=org,
        actor=owner,
        service_id=svc.id,
        name="Production",
        environment_type=Environment.EnvironmentType.PRODUCTION,
    )

    org_role = Role.objects.get(organization=org, slug="operator", scope_type=ScopeType.ORGANIZATION)
    svc_role = create_custom_role(
        organization=org,
        actor=owner,
        name="Scoped Service Role",
        scope_type=ScopeType.SERVICE,
        permission_codes=["service.view"],
    )
    env_role = create_custom_role(
        organization=org,
        actor=owner,
        name="Scoped Env Role",
        scope_type=ScopeType.ENVIRONMENT,
        permission_codes=["environment.view"],
    )

    # Organization-level MembershipRole must reject SERVICE and ENVIRONMENT roles.
    with pytest.raises(DjangoValidationError):
        MembershipRole(
            organization_membership=member_rel,
            role=svc_role,
            assigned_by=owner,
        ).full_clean()
    with pytest.raises(DRFValidationError):
        assign_role_to_membership(
            organization=org,
            actor=owner,
            membership_id=member_rel.id,
            role_id=env_role.id,
        )

    svc_grant = grant_service_access(
        organization=org,
        actor=owner,
        service_id=svc.id,
        organization_membership_id=member_rel.id,
    )
    env_grant = grant_environment_access(
        organization=org,
        actor=owner,
        environment_id=env.id,
        organization_membership_id=member_rel.id,
    )

    # ServiceAccessGrant rejects ORGANIZATION and ENVIRONMENT roles.
    for wrong_role in (org_role, env_role):
        resp = owner_client.post(
            f"/api/v1/organizations/scope-boundary-org/services/{svc.id}/access-grants/{svc_grant.id}/roles/",
            {"role_id": str(wrong_role.id)},
            format="json",
        )
        assert resp.status_code == 400

    # EnvironmentAccessGrant rejects ORGANIZATION and SERVICE roles.
    for wrong_role in (org_role, svc_role):
        resp = owner_client.post(
            f"/api/v1/organizations/scope-boundary-org/environments/{env.id}/access-grants/{env_grant.id}/roles/",
            {"role_id": str(wrong_role.id)},
            format="json",
        )
        assert resp.status_code == 400


@pytest.mark.django_db
def test_immediate_revocation_of_grants_and_roles() -> None:
    """Revoking grants or removing resource roles drops effective access immediately and keeps history."""
    sync_permission_catalog()
    owner = _create_verified_user(email="rev.own@example.com")
    member = _create_verified_user(email="rev.mem@example.com")
    owner_client = _auth_client(owner)
    member_client = _auth_client(member)

    org = _create_org(owner_client, name="Revoke Org", slug="revoke-org")
    member_rel = _add_member(org, member)
    svc = create_service(organization=org, actor=owner, name="Search Index")
    prod = create_environment(
        organization=org,
        actor=owner,
        service_id=svc.id,
        name="Production",
        environment_type=Environment.EnvironmentType.PRODUCTION,
    )
    svc_role = create_custom_role(
        organization=org,
        actor=owner,
        name="Search Svc",
        scope_type=ScopeType.SERVICE,
        permission_codes=["service.view"],
    )
    env_role = create_custom_role(
        organization=org,
        actor=owner,
        name="Search Prod",
        scope_type=ScopeType.ENVIRONMENT,
        permission_codes=["environment.view"],
    )

    svc_grant = grant_service_access(
        organization=org,
        actor=owner,
        service_id=svc.id,
        organization_membership_id=member_rel.id,
        role_ids=[svc_role.id],
    )
    env_grant = grant_environment_access(
        organization=org,
        actor=owner,
        environment_id=prod.id,
        organization_membership_id=member_rel.id,
        role_ids=[env_role.id],
    )

    # Remove role from env grant -> immediately 403 on prod while service remains accessible.
    del_role_resp = owner_client.delete(
        f"/api/v1/organizations/revoke-org/environments/{prod.id}/access-grants/{env_grant.id}/roles/{env_role.id}/"
    )
    assert del_role_resp.status_code == 204
    assert (
        member_client.get(
            f"/api/v1/organizations/revoke-org/services/{svc.id}/environments/{prod.id}/"
        ).status_code
        == 403
    )
    assert member_client.get(f"/api/v1/organizations/revoke-org/services/{svc.id}/").status_code == 200

    # Re-assign env role, then revoke env grant -> immediately 403, history preserved when include_revoked=true.
    assert (
        owner_client.post(
            f"/api/v1/organizations/revoke-org/environments/{prod.id}/access-grants/{env_grant.id}/roles/",
            {"role_id": str(env_role.id)},
            format="json",
        ).status_code
        == 201
    )
    rev_env_resp = owner_client.post(
        f"/api/v1/organizations/revoke-org/environments/{prod.id}/access-grants/{env_grant.id}/revoke/",
        format="json",
    )
    assert rev_env_resp.status_code == 200
    assert rev_env_resp.json()["access_grant"]["is_revoked"] is True
    assert rev_env_resp.json()["access_grant"]["is_effective"] is False
    assert (
        member_client.get(
            f"/api/v1/organizations/revoke-org/services/{svc.id}/environments/{prod.id}/"
        ).status_code
        == 403
    )
    assert (
        owner_client.get(
            f"/api/v1/organizations/revoke-org/environments/{prod.id}/access-grants/"
        ).json()["results"]
        == []
    )
    assert (
        len(
            owner_client.get(
                f"/api/v1/organizations/revoke-org/environments/{prod.id}/access-grants/?include_revoked=true"
            ).json()["results"]
        )
        == 1
    )

    # Remove role from service grant & revoke service grant -> service immediately 403.
    assert (
        owner_client.delete(
            f"/api/v1/organizations/revoke-org/services/{svc.id}/access-grants/{svc_grant.id}/roles/{svc_role.id}/"
        ).status_code
        == 204
    )
    assert (
        member_client.get(
            f"/api/v1/organizations/revoke-org/services/{svc.id}/"
        ).status_code
        == 403
    )
    rev_svc_resp = owner_client.post(
        f"/api/v1/organizations/revoke-org/services/{svc.id}/access-grants/{svc_grant.id}/revoke/",
        format="json",
    )
    assert rev_svc_resp.status_code == 200
    assert rev_svc_resp.json()["access_grant"]["is_revoked"] is True


@pytest.mark.django_db
def test_immediate_expiration_drops_access_without_cron() -> None:
    """Expired grants drop access immediately on evaluation without needing any background job."""
    sync_permission_catalog()
    owner = _create_verified_user(email="exp.own@example.com")
    member = _create_verified_user(email="exp.mem@example.com")
    owner_client = _auth_client(owner)
    member_client = _auth_client(member)

    org = _create_org(owner_client, name="Expiry Org", slug="expiry-org")
    member_rel = _add_member(org, member)
    svc = create_service(organization=org, actor=owner, name="Scheduler Service")
    prod = create_environment(
        organization=org,
        actor=owner,
        service_id=svc.id,
        name="Production",
        environment_type=Environment.EnvironmentType.PRODUCTION,
    )
    svc_role = create_custom_role(
        organization=org,
        actor=owner,
        name="Exp Svc",
        scope_type=ScopeType.SERVICE,
        permission_codes=["service.view"],
    )
    env_role = create_custom_role(
        organization=org,
        actor=owner,
        name="Exp Env",
        scope_type=ScopeType.ENVIRONMENT,
        permission_codes=["environment.view"],
    )

    # Past expiration is rejected when issuing via API.
    past_resp = owner_client.post(
        f"/api/v1/organizations/expiry-org/services/{svc.id}/access-grants/",
        {
            "organization_membership_id": str(member_rel.id),
            "expires_at": (timezone.now() - timedelta(minutes=5)).isoformat(),
        },
        format="json",
    )
    assert past_resp.status_code == 400

    svc_grant = grant_service_access(
        organization=org,
        actor=owner,
        service_id=svc.id,
        organization_membership_id=member_rel.id,
        expires_at=timezone.now() + timedelta(hours=1),
        role_ids=[svc_role.id],
    )
    env_grant = grant_environment_access(
        organization=org,
        actor=owner,
        environment_id=prod.id,
        organization_membership_id=member_rel.id,
        expires_at=timezone.now() + timedelta(hours=1),
        role_ids=[env_role.id],
    )
    assert has_permission(member, "environment.view", org, resource=svc, environment=prod) is True

    # Expire EnvironmentAccessGrant -> prod access immediately 403 while service remains 200.
    EnvironmentAccessGrant.objects.filter(pk=env_grant.id).update(
        expires_at=timezone.now() - timedelta(seconds=1)
    )
    assert has_permission(member, "environment.view", org, resource=svc, environment=prod) is False
    assert (
        member_client.get(
            f"/api/v1/organizations/expiry-org/services/{svc.id}/environments/{prod.id}/"
        ).status_code
        == 403
    )
    assert member_client.get(f"/api/v1/organizations/expiry-org/services/{svc.id}/").status_code == 200

    # Serializer exposes is_expired=True, is_effective=False.
    detail_resp = owner_client.get(
        f"/api/v1/organizations/expiry-org/environments/{prod.id}/access-grants/{env_grant.id}/"
    )
    assert detail_resp.status_code == 200
    assert detail_resp.json()["access_grant"]["is_expired"] is True
    assert detail_resp.json()["access_grant"]["is_effective"] is False

    # Expire ServiceAccessGrant -> service access immediately 403 too.
    ServiceAccessGrant.objects.filter(pk=svc_grant.id).update(
        expires_at=timezone.now() - timedelta(seconds=1)
    )
    assert has_permission(member, "service.view", org, resource=svc) is False
    assert member_client.get(f"/api/v1/organizations/expiry-org/services/{svc.id}/").status_code == 403


@pytest.mark.django_db
def test_owner_implicit_access_and_org_admin_restricted_prod_exclusion() -> None:
    """Owner manages services, restricted prod, and grants without rows; Org Admin stays blocked from restricted prod until explicitly granted."""
    sync_permission_catalog()
    owner = _create_verified_user(email="o52.owner@example.com")
    org_admin = _create_verified_user(email="o52.admin@example.com")
    owner_client = _auth_client(owner)
    admin_client = _auth_client(org_admin)

    org = _create_org(owner_client, name="Owner Admin 52", slug="owner-admin-52")
    admin_rel = _add_member(org, org_admin)

    org_admin_role = Role.objects.get(
        organization=org,
        slug="organization-admin",
        is_system=True,
        scope_type=ScopeType.ORGANIZATION,
    )
    extra_org_role = create_custom_role(
        organization=org,
        actor=owner,
        name="Org Wide Svc Reader",
        scope_type=ScopeType.ORGANIZATION,
        permission_codes=["service.view", "environment.view", "environment.update"],
    )
    assign_role_to_membership(
        organization=org,
        actor=owner,
        membership_id=admin_rel.id,
        role_id=org_admin_role.id,
    )
    assign_role_to_membership(
        organization=org,
        actor=owner,
        membership_id=admin_rel.id,
        role_id=extra_org_role.id,
    )

    svc = create_service(organization=org, actor=owner, name="Settlement Engine")
    prod = create_environment(
        organization=org,
        actor=owner,
        service_id=svc.id,
        name="Production",
        environment_type=Environment.EnvironmentType.PRODUCTION,
    )

    # Owner holds zero grant rows yet has implicit same-org access to manage grants and restricted prod.
    assert ServiceAccessGrant.objects.filter(service=svc).count() == 0
    assert (
        owner_client.get(
            f"/api/v1/organizations/owner-admin-52/services/{svc.id}/access-grants/"
        ).status_code
        == 200
    )
    assert (
        owner_client.get(
            f"/api/v1/organizations/owner-admin-52/environments/{prod.id}/access-grants/"
        ).status_code
        == 200
    )
    assert (
        owner_client.get(
            f"/api/v1/organizations/owner-admin-52/services/{svc.id}/environments/{prod.id}/"
        ).status_code
        == 200
    )

    # Organization Admin remains strictly denied on restricted prod AND access-grant management until explicitly granted.
    assert (
        admin_client.get(
            f"/api/v1/organizations/owner-admin-52/services/{svc.id}/environments/{prod.id}/"
        ).status_code
        == 403
    )
    assert (
        admin_client.get(
            f"/api/v1/organizations/owner-admin-52/environments/{prod.id}/access-grants/"
        ).status_code
        == 403
    )


@pytest.mark.django_db
def test_non_owner_delegation_ceiling_and_self_modification_blocked() -> None:
    """Non-owners with *.access.manage cannot exceed their own resource authority or modify own grants."""
    sync_permission_catalog()
    owner = _create_verified_user(email="delg.owner@example.com")
    delegator = _create_verified_user(email="delg.mgr@example.com")
    target = _create_verified_user(email="delg.target@example.com")
    owner_client = _auth_client(owner)
    delegator_client = _auth_client(delegator)

    org = _create_org(owner_client, name="Delegation Org", slug="delegation-org")
    delegator_rel = _add_member(org, delegator)
    target_rel = _add_member(org, target)

    svc = create_service(organization=org, actor=owner, name="Identity Broker")
    prod = create_environment(
        organization=org,
        actor=owner,
        service_id=svc.id,
        name="Production",
        environment_type=Environment.EnvironmentType.PRODUCTION,
    )

    mgr_svc_role = create_custom_role(
        organization=org,
        actor=owner,
        name="Svc Access Manager Limited",
        scope_type=ScopeType.SERVICE,
        permission_codes=["service.access.manage", "service.view"],
    )
    subset_svc_role = create_custom_role(
        organization=org,
        actor=owner,
        name="Svc Viewer Subset",
        scope_type=ScopeType.SERVICE,
        permission_codes=["service.view"],
    )
    higher_svc_role = create_custom_role(
        organization=org,
        actor=owner,
        name="Svc Maintainer Higher",
        scope_type=ScopeType.SERVICE,
        permission_codes=["service.view", "service.update"],
    )

    delegator_svc_grant = grant_service_access(
        organization=org,
        actor=owner,
        service_id=svc.id,
        organization_membership_id=delegator_rel.id,
        role_ids=[mgr_svc_role.id],
    )

    # Delegator CANNOT modify their own ServiceAccessGrant.
    assert (
        delegator_client.post(
            f"/api/v1/organizations/delegation-org/services/{svc.id}/access-grants/{delegator_svc_grant.id}/revoke/",
            format="json",
        ).status_code
        == 403
    )
    assert (
        delegator_client.post(
            f"/api/v1/organizations/delegation-org/services/{svc.id}/access-grants/{delegator_svc_grant.id}/roles/",
            {"role_id": str(subset_svc_role.id)},
            format="json",
        ).status_code
        == 403
    )

    # Delegator CANNOT issue grant with unheld service.update permission (403).
    assert (
        delegator_client.post(
            f"/api/v1/organizations/delegation-org/services/{svc.id}/access-grants/",
            {
                "organization_membership_id": str(target_rel.id),
                "role_ids": [str(higher_svc_role.id)],
            },
            format="json",
        ).status_code
        == 403
    )

    # Delegator CAN issue grant with subset role (service.view).
    target_svc_resp = delegator_client.post(
        f"/api/v1/organizations/delegation-org/services/{svc.id}/access-grants/",
        {
            "organization_membership_id": str(target_rel.id),
            "role_ids": [str(subset_svc_role.id)],
        },
        format="json",
    )
    assert target_svc_resp.status_code == 201
    target_svc_grant_id = target_svc_resp.json()["access_grant"]["id"]

    # If owner assigns higher_svc_role to target, delegator cannot remove higher_svc_role or revoke that grant.
    assert (
        owner_client.post(
            f"/api/v1/organizations/delegation-org/services/{svc.id}/access-grants/{target_svc_grant_id}/roles/",
            {"role_id": str(higher_svc_role.id)},
            format="json",
        ).status_code
        == 201
    )
    assert (
        delegator_client.delete(
            f"/api/v1/organizations/delegation-org/services/{svc.id}/access-grants/{target_svc_grant_id}/roles/{higher_svc_role.id}/"
        ).status_code
        == 403
    )
    assert (
        delegator_client.post(
            f"/api/v1/organizations/delegation-org/services/{svc.id}/access-grants/{target_svc_grant_id}/revoke/",
            format="json",
        ).status_code
        == 403
    )

    # Same delegation ceiling applies on environment.access.manage.
    mgr_env_role = create_custom_role(
        organization=org,
        actor=owner,
        name="Env Access Manager",
        scope_type=ScopeType.ENVIRONMENT,
        permission_codes=["environment.access.manage", "environment.view"],
    )
    higher_env_role = create_custom_role(
        organization=org,
        actor=owner,
        name="Env Admin Higher",
        scope_type=ScopeType.ENVIRONMENT,
        permission_codes=["environment.view", "environment.update"],
    )
    grant_environment_access(
        organization=org,
        actor=owner,
        environment_id=prod.id,
        organization_membership_id=delegator_rel.id,
        role_ids=[mgr_env_role.id],
    )
    assert (
        delegator_client.post(
            f"/api/v1/organizations/delegation-org/environments/{prod.id}/access-grants/",
            {
                "organization_membership_id": str(target_rel.id),
                "role_ids": [str(higher_env_role.id)],
            },
            format="json",
        ).status_code
        == 403
    )


@pytest.mark.django_db
def test_cross_tenant_grant_api_isolation() -> None:
    """Non-members, suspended/removed members, and cross-org callers get 404 across all grant routes."""
    sync_permission_catalog()
    owner_a = _create_verified_user(email="iso.a@example.com")
    owner_b = _create_verified_user(email="iso.b@example.com")
    suspended = _create_verified_user(email="iso.susp@example.com")
    removed = _create_verified_user(email="iso.rem@example.com")

    client_a = _auth_client(owner_a)
    client_b = _auth_client(owner_b)
    susp_client = _auth_client(suspended)
    rem_client = _auth_client(removed)

    org_a = _create_org(client_a, name="Isolation Grant A", slug="isolation-grant-a")
    _create_org(client_b, name="Isolation Grant B", slug="isolation-grant-b")
    rel_a = _add_member(org_a, _create_verified_user(email="iso.mema@example.com"))
    _add_member(org_a, suspended, status=OrganizationMembership.Status.SUSPENDED)
    _add_member(org_a, removed, status=OrganizationMembership.Status.REMOVED)

    svc_a = create_service(organization=org_a, actor=owner_a, name="Isolated Svc")
    env_a = create_environment(
        organization=org_a,
        actor=owner_a,
        service_id=svc_a.id,
        name="Production",
        environment_type=Environment.EnvironmentType.PRODUCTION,
    )
    svc_grant = grant_service_access(
        organization=org_a,
        actor=owner_a,
        service_id=svc_a.id,
        organization_membership_id=rel_a.id,
    )
    env_grant = grant_environment_access(
        organization=org_a,
        actor=owner_a,
        environment_id=env_a.id,
        organization_membership_id=rel_a.id,
    )

    for caller in (client_b, susp_client, rem_client):
        assert (
            caller.get(
                f"/api/v1/organizations/isolation-grant-a/services/{svc_a.id}/access-grants/"
            ).status_code
            == 404
        )
        assert (
            caller.get(
                f"/api/v1/organizations/isolation-grant-a/services/{svc_a.id}/access-grants/{svc_grant.id}/"
            ).status_code
            == 404
        )
        assert (
            caller.get(
                f"/api/v1/organizations/isolation-grant-a/environments/{env_a.id}/access-grants/"
            ).status_code
            == 404
        )
        assert (
            caller.get(
                f"/api/v1/organizations/isolation-grant-a/environments/{env_a.id}/access-grants/{env_grant.id}/"
            ).status_code
            == 404
        )

    # Cross-org IDs on owner B's own org route resolve to 404.
    assert (
        client_b.get(
            f"/api/v1/organizations/isolation-grant-b/services/{svc_a.id}/access-grants/"
        ).status_code
        == 404
    )
    assert (
        client_b.get(
            f"/api/v1/organizations/isolation-grant-b/environments/{env_a.id}/access-grants/"
        ).status_code
        == 404
    )


@pytest.mark.django_db
def test_grant_audit_atomicity_and_append_only(monkeypatch: pytest.MonkeyPatch) -> None:
    """Grant/revoke/role audit events commit atomically and rolled-back failures emit zero SUCCESS logs."""
    sync_permission_catalog()
    owner = _create_verified_user(email="aud.own@example.com")
    member = _create_verified_user(email="aud.mem@example.com")
    owner_client = _auth_client(owner)

    org = _create_org(owner_client, name="Audit Grant Org", slug="audit-grant-org")
    member_rel = _add_member(org, member)
    svc = create_service(organization=org, actor=owner, name="Telemetry Gateway")
    env = create_environment(
        organization=org,
        actor=owner,
        service_id=svc.id,
        name="Production",
        environment_type=Environment.EnvironmentType.PRODUCTION,
    )
    svc_role = create_custom_role(
        organization=org,
        actor=owner,
        name="Audit Svc Role",
        scope_type=ScopeType.SERVICE,
        permission_codes=["service.view"],
    )
    env_role = create_custom_role(
        organization=org,
        actor=owner,
        name="Audit Env Role",
        scope_type=ScopeType.ENVIRONMENT,
        permission_codes=["environment.view"],
    )

    svc_grant = grant_service_access(
        organization=org,
        actor=owner,
        service_id=svc.id,
        organization_membership_id=member_rel.id,
        role_ids=[svc_role.id],
        correlation_id="corr-aud-1",
    )
    env_grant = grant_environment_access(
        organization=org,
        actor=owner,
        environment_id=env.id,
        organization_membership_id=member_rel.id,
        role_ids=[env_role.id],
        correlation_id="corr-aud-2",
    )
    owner_client.delete(
        f"/api/v1/organizations/audit-grant-org/environments/{env.id}/access-grants/{env_grant.id}/roles/{env_role.id}/"
    )
    owner_client.post(
        f"/api/v1/organizations/audit-grant-org/environments/{env.id}/access-grants/{env_grant.id}/revoke/",
        format="json",
    )
    owner_client.post(
        f"/api/v1/organizations/audit-grant-org/services/{svc.id}/access-grants/{svc_grant.id}/revoke/",
        format="json",
    )

    for action_name in (
        "service_access.granted",
        "environment_access.granted",
        "resource_role.assigned",
        "resource_role.removed",
        "environment_access.revoked",
        "service_access.revoked",
    ):
        assert AuthorizationAuditLog.objects.filter(
            organization=org,
            action=action_name,
            outcome=AuthorizationAuditLog.Outcome.SUCCESS,
        ).exists()

    # Simulate mid-transaction failure inside revoke_service_access after audit write.
    member2 = _create_verified_user(email="aud.mem2@example.com")
    member2_rel = _add_member(org, member2)
    svc_grant_2 = grant_service_access(
        organization=org,
        actor=owner,
        service_id=svc.id,
        organization_membership_id=member2_rel.id,
    )
    before_revoked_count = AuthorizationAuditLog.objects.filter(
        organization=org,
        action="service_access.revoked",
        outcome=AuthorizationAuditLog.Outcome.SUCCESS,
    ).count()

    def _boom_after_audit(**kwargs):
        AuthorizationAuditLog.objects.create(
            organization=kwargs["organization"],
            actor=kwargs["actor"],
            action=kwargs["action"],
            target_type=kwargs["target_type"],
            target_id=str(kwargs["target_id"]),
            outcome=AuthorizationAuditLog.Outcome.SUCCESS,
        )
        raise RuntimeError("Simulated mid-transaction failure")

    monkeypatch.setattr("apps.rbac.resource_grant_services.record_authorization_audit", _boom_after_audit)
    with pytest.raises(RuntimeError):
        revoke_service_access(
            organization=org,
            actor=owner,
            service_id=svc.id,
            grant_id=svc_grant_2.id,
        )

    svc_grant_2.refresh_from_db()
    assert svc_grant_2.revoked_at is None
    assert (
        AuthorizationAuditLog.objects.filter(
            organization=org,
            action="service_access.revoked",
            outcome=AuthorizationAuditLog.Outcome.SUCCESS,
        ).count()
        == before_revoked_count
    )

    # Audit records stay strictly append-only.
    sample_log = AuthorizationAuditLog.objects.filter(organization=org).first()
    assert sample_log is not None
    with pytest.raises(DjangoValidationError):
        sample_log.action = "tampered"
        sample_log.save()
    with pytest.raises(DjangoValidationError):
        sample_log.delete()


@pytest.mark.django_db(transaction=True)
def test_concurrent_grant_creation_and_parent_revocation() -> None:
    """Concurrent duplicate grant calls allow at most one active grant and serialize safely with parent revocation."""
    sync_permission_catalog()
    owner = _create_verified_user(email="conc.g.own@example.com")
    member = _create_verified_user(email="conc.g.mem@example.com")
    org = _create_org(_auth_client(owner), name="Concurrent Grant Org", slug="conc-grant-org")
    member_rel = _add_member(org, member)
    svc = create_service(organization=org, actor=owner, name="High-Volume Ingest")
    prod = create_environment(
        organization=org,
        actor=owner,
        service_id=svc.id,
        name="Production",
        environment_type=Environment.EnvironmentType.PRODUCTION,
    )
    env_role = create_custom_role(
        organization=org,
        actor=owner,
        name="Conc Prod Role",
        scope_type=ScopeType.ENVIRONMENT,
        permission_codes=["environment.view"],
    )

    if connection.vendor != "postgresql":
        # SQLite lacks multi-connection row locks; verify duplicate & sequential parent revocation cleanly.
        g = grant_service_access(
            organization=org,
            actor=owner,
            service_id=svc.id,
            organization_membership_id=member_rel.id,
        )
        with pytest.raises(DRFValidationError):
            grant_service_access(
                organization=org,
                actor=owner,
                service_id=svc.id,
                organization_membership_id=member_rel.id,
            )
        revoke_service_access(
            organization=org,
            actor=owner,
            service_id=svc.id,
            grant_id=g.id,
        )
        with pytest.raises(DRFValidationError):
            grant_environment_access(
                organization=org,
                actor=owner,
                environment_id=prod.id,
                organization_membership_id=member_rel.id,
                role_ids=[env_role.id],
            )
        return

    barrier = Barrier(2)

    def _create_dup_grant() -> bool:
        close_old_connections()
        barrier.wait()
        try:
            grant_service_access(
                organization=org,
                actor=owner,
                service_id=svc.id,
                organization_membership_id=member_rel.id,
            )
            return True
        except DRFValidationError:
            return False
        finally:
            close_old_connections()

    with ThreadPoolExecutor(max_workers=2) as pool:
        f1 = pool.submit(_create_dup_grant)
        f2 = pool.submit(_create_dup_grant)
        results = [f1.result(), f2.result()]

    assert results.count(True) == 1
    assert results.count(False) == 1
    assert (
        ServiceAccessGrant.objects.filter(
            organization_membership=member_rel,
            service=svc,
            revoked_at__isnull=True,
        ).count()
        == 1
    )

    # Concurrent parent ServiceAccessGrant revoke vs child EnvironmentAccessGrant creation:
    # regardless of lock winner, no orphaned effective EnvironmentAccessGrant exists.
    active_parent = ServiceAccessGrant.objects.get(
        organization_membership=member_rel,
        service=svc,
        revoked_at__isnull=True,
    )
    race_barrier = Barrier(2)

    def _revoke_parent() -> str:
        close_old_connections()
        race_barrier.wait()
        try:
            revoke_service_access(
                organization=org,
                actor=owner,
                service_id=svc.id,
                grant_id=active_parent.id,
            )
            return "revoked"
        finally:
            close_old_connections()

    def _grant_child() -> str:
        close_old_connections()
        race_barrier.wait()
        try:
            grant_environment_access(
                organization=org,
                actor=owner,
                environment_id=prod.id,
                organization_membership_id=member_rel.id,
                role_ids=[env_role.id],
            )
            return "granted"
        except DRFValidationError:
            return "rejected"
        finally:
            close_old_connections()

    with ThreadPoolExecutor(max_workers=2) as pool:
        r_rev = pool.submit(_revoke_parent)
        r_child = pool.submit(_grant_child)
        assert r_rev.result() == "revoked"
        assert r_child.result() in {"granted", "rejected"}

    assert has_permission(member, "environment.view", org, resource=svc, environment=prod) is False


@pytest.mark.django_db
def test_expired_service_and_environment_grant_replacement_preserves_history() -> None:
    """Expired grants can be replaced safely while preserving old grants/roles as revoked history."""
    sync_permission_catalog()
    owner = _create_verified_user(email="exp.ren.own@example.com")
    member = _create_verified_user(email="exp.ren.mem@example.com")
    owner_client = _auth_client(owner)
    member_client = _auth_client(member)

    org = _create_org(owner_client, name="Expired Renewal Org", slug="expired-renewal-org")
    member_rel = _add_member(org, member)
    svc = create_service(organization=org, actor=owner, name="Payments Ledger")
    prod = create_environment(
        organization=org,
        actor=owner,
        service_id=svc.id,
        name="Production",
        environment_type=Environment.EnvironmentType.PRODUCTION,
    )

    svc_view_role = create_custom_role(
        organization=org,
        actor=owner,
        name="Svc View Only",
        scope_type=ScopeType.SERVICE,
        permission_codes=["service.view"],
    )
    svc_edit_role = create_custom_role(
        organization=org,
        actor=owner,
        name="Svc Edit Only",
        scope_type=ScopeType.SERVICE,
        permission_codes=["service.update"],
    )
    env_view_role = create_custom_role(
        organization=org,
        actor=owner,
        name="Env View Only",
        scope_type=ScopeType.ENVIRONMENT,
        permission_codes=["environment.view"],
    )
    env_edit_role = create_custom_role(
        organization=org,
        actor=owner,
        name="Env Edit Only",
        scope_type=ScopeType.ENVIRONMENT,
        permission_codes=["environment.update"],
    )

    old_svc_grant = grant_service_access(
        organization=org,
        actor=owner,
        service_id=svc.id,
        organization_membership_id=member_rel.id,
        expires_at=timezone.now() + timedelta(hours=1),
        role_ids=[svc_view_role.id],
    )
    old_env_grant = grant_environment_access(
        organization=org,
        actor=owner,
        environment_id=prod.id,
        organization_membership_id=member_rel.id,
        expires_at=timezone.now() + timedelta(hours=1),
        role_ids=[env_view_role.id],
    )
    assert has_permission(member, "service.view", org, resource=svc) is True
    assert has_permission(member, "environment.view", org, resource=svc, environment=prod) is True

    # Expire both grants without setting revoked_at.
    expired_time = timezone.now() - timedelta(minutes=2)
    ServiceAccessGrant.objects.filter(pk=old_svc_grant.id).update(expires_at=expired_time)
    EnvironmentAccessGrant.objects.filter(pk=old_env_grant.id).update(expires_at=expired_time)

    # Authorization immediately denies access and blocks assigning roles onto expired grants.
    assert has_permission(member, "service.view", org, resource=svc) is False
    assert has_permission(member, "environment.view", org, resource=svc, environment=prod) is False
    assert (
        owner_client.post(
            f"/api/v1/organizations/expired-renewal-org/services/{svc.id}/access-grants/{old_svc_grant.id}/roles/",
            {"role_id": str(svc_edit_role.id)},
            format="json",
        ).status_code
        == 400
    )

    # Replacing expired ServiceAccessGrant succeeds cleanly via API, archival-revoking old_svc_grant.
    new_svc_resp = owner_client.post(
        f"/api/v1/organizations/expired-renewal-org/services/{svc.id}/access-grants/",
        {
            "organization_membership_id": str(member_rel.id),
            "role_ids": [str(svc_edit_role.id)],
        },
        format="json",
    )
    assert new_svc_resp.status_code == 201
    new_svc_id = new_svc_resp.json()["access_grant"]["id"]
    assert new_svc_id != str(old_svc_grant.id)

    old_svc_grant.refresh_from_db()
    assert old_svc_grant.revoked_at is not None
    assert old_svc_grant.revoked_by_id == owner.id
    assert (
        ServiceAccessGrant.objects.filter(
            organization_membership=member_rel,
            service=svc,
        ).count()
        == 2
    )
    assert (
        AuthorizationAuditLog.objects.filter(
            organization=org,
            action="service_access.revoked",
            target_id=str(old_svc_grant.id),
            outcome=AuthorizationAuditLog.Outcome.SUCCESS,
        ).exists()
    )

    # Old role (service.view) on old_svc_grant remains historical and NEVER leaks onto new_svc_grant.
    assert has_permission(member, "service.view", org, resource=svc) is False
    assert has_permission(member, "service.update", org, resource=svc) is True

    # Replacing expired EnvironmentAccessGrant succeeds cleanly, preserving old_env_grant & its role history.
    new_env_resp = owner_client.post(
        f"/api/v1/organizations/expired-renewal-org/environments/{prod.id}/access-grants/",
        {
            "organization_membership_id": str(member_rel.id),
            "role_ids": [str(env_edit_role.id)],
        },
        format="json",
    )
    assert new_env_resp.status_code == 201
    new_env_id = new_env_resp.json()["access_grant"]["id"]
    assert new_env_id != str(old_env_grant.id)

    old_env_grant.refresh_from_db()
    assert old_env_grant.revoked_at is not None
    assert old_env_grant.revoked_by_id == owner.id
    assert (
        EnvironmentAccessGrant.objects.filter(
            organization_membership=member_rel,
            environment=prod,
        ).count()
        == 2
    )
    assert has_permission(member, "environment.view", org, resource=svc, environment=prod) is False
    assert has_permission(member, "environment.update", org, resource=svc, environment=prod) is True
    assert (
        member_client.patch(
            f"/api/v1/organizations/expired-renewal-org/services/{svc.id}/environments/{prod.id}/",
            {"description": "Updated after env grant renewal"},
            format="json",
        ).status_code
        == 200
    )


@pytest.mark.django_db
def test_unrestricted_environment_never_exposes_service_scoped_permissions() -> None:
    """Evaluating an unrestricted Development environment never treats SERVICE-scoped permissions as ENVIRONMENT permissions."""
    sync_permission_catalog()
    owner = _create_verified_user(email="envscope.own@example.com")
    member = _create_verified_user(email="envscope.mem@example.com")
    owner_client = _auth_client(owner)

    org = _create_org(owner_client, name="Env Scope Isolation Org", slug="env-scope-iso-org")
    member_rel = _add_member(org, member)
    svc = create_service(organization=org, actor=owner, name="Ingress Gateway")
    dev = create_environment(
        organization=org,
        actor=owner,
        service_id=svc.id,
        name="Development",
        environment_type=Environment.EnvironmentType.DEVELOPMENT,
    )
    prod = create_environment(
        organization=org,
        actor=owner,
        service_id=svc.id,
        name="Production",
        environment_type=Environment.EnvironmentType.PRODUCTION,
    )
    assert dev.is_restricted is False
    assert prod.is_restricted is True

    broad_svc_role = create_custom_role(
        organization=org,
        actor=owner,
        name="Broad Service Role",
        scope_type=ScopeType.SERVICE,
        permission_codes=[
            "service.view",
            "service.update",
            "service.delete",
            "service.access.manage",
            "environment.create",
            "environment.view",
        ],
    )
    grant_service_access(
        organization=org,
        actor=owner,
        service_id=svc.id,
        organization_membership_id=member_rel.id,
        role_ids=[broad_svc_role.id],
    )

    # At Service level, SERVICE + environment.create + environment.view are present.
    assert set(get_effective_permissions(member, org, resource=svc)) == {
        "environment.create",
        "environment.view",
        "service.access.manage",
        "service.delete",
        "service.update",
        "service.view",
    }

    # On unrestricted Development environment, ONLY ENVIRONMENT-scoped permissions apply.
    assert evaluate_permission(member, "environment.view", org, resource=svc, environment=dev).allowed is True
    assert get_effective_permissions(member, org, resource=svc, environment=dev) == ["environment.view"]
    for svc_code in (
        "service.view",
        "service.update",
        "service.delete",
        "service.access.manage",
        "environment.create",
        "environment.update",
    ):
        decision = evaluate_permission(member, svc_code, org, resource=svc, environment=dev)
        assert decision.allowed is False
        assert decision.code == "permission_denied"

    # Explicit ENVIRONMENT role on dev extends dev without affecting restricted prod.
    dev_edit_role = create_custom_role(
        organization=org,
        actor=owner,
        name="Dev Updater",
        scope_type=ScopeType.ENVIRONMENT,
        permission_codes=["environment.update"],
    )
    grant_environment_access(
        organization=org,
        actor=owner,
        environment_id=dev.id,
        organization_membership_id=member_rel.id,
        role_ids=[dev_edit_role.id],
    )
    assert get_effective_permissions(member, org, resource=svc, environment=dev) == [
        "environment.update",
        "environment.view",
    ]
    assert evaluate_permission(member, "environment.view", org, resource=svc, environment=prod).code == "resource_access_denied"


@pytest.mark.django_db
def test_owner_first_grant_administration_and_regrant_role_isolation() -> None:
    """Owner issues/administers initial grants cleanly; revoked/parent-revoked grants block new roles and re-grants stay clean."""
    sync_permission_catalog()
    owner = _create_verified_user(email="firstg.own@example.com")
    member = _create_verified_user(email="firstg.mem@example.com")
    owner_client = _auth_client(owner)

    org = _create_org(owner_client, name="First Grant Org", slug="first-grant-org")
    member_rel = _add_member(org, member)
    svc = create_service(organization=org, actor=owner, name="Order Processor")
    prod = create_environment(
        organization=org,
        actor=owner,
        service_id=svc.id,
        name="Production",
        environment_type=Environment.EnvironmentType.PRODUCTION,
    )
    assert ServiceAccessGrant.objects.filter(service=svc).count() == 0
    assert EnvironmentAccessGrant.objects.filter(environment=prod).count() == 0

    svc_role = create_custom_role(
        organization=org,
        actor=owner,
        name="First Svc Role",
        scope_type=ScopeType.SERVICE,
        permission_codes=["service.view"],
    )
    env_role = create_custom_role(
        organization=org,
        actor=owner,
        name="First Env Role",
        scope_type=ScopeType.ENVIRONMENT,
        permission_codes=["environment.view"],
    )

    # Owner issues initial grants without holding any prior grant rows.
    svc_grant_resp = owner_client.post(
        f"/api/v1/organizations/first-grant-org/services/{svc.id}/access-grants/",
        {"organization_membership_id": str(member_rel.id)},
        format="json",
    )
    assert svc_grant_resp.status_code == 201
    svc_grant_id = svc_grant_resp.json()["access_grant"]["id"]

    env_grant_resp = owner_client.post(
        f"/api/v1/organizations/first-grant-org/environments/{prod.id}/access-grants/",
        {"organization_membership_id": str(member_rel.id)},
        format="json",
    )
    assert env_grant_resp.status_code == 201
    env_grant_id = env_grant_resp.json()["access_grant"]["id"]

    assert (
        owner_client.post(
            f"/api/v1/organizations/first-grant-org/services/{svc.id}/access-grants/{svc_grant_id}/roles/",
            {"role_id": str(svc_role.id)},
            format="json",
        ).status_code
        == 201
    )
    assert (
        owner_client.post(
            f"/api/v1/organizations/first-grant-org/environments/{prod.id}/access-grants/{env_grant_id}/roles/",
            {"role_id": str(env_role.id)},
            format="json",
        ).status_code
        == 201
    )

    # Revoking parent ServiceAccessGrant immediately blocks assigning new roles to child EnvironmentAccessGrant.
    assert (
        owner_client.post(
            f"/api/v1/organizations/first-grant-org/services/{svc.id}/access-grants/{svc_grant_id}/revoke/",
            format="json",
        ).status_code
        == 200
    )
    extra_env_role = create_custom_role(
        organization=org,
        actor=owner,
        name="Extra Env Role",
        scope_type=ScopeType.ENVIRONMENT,
        permission_codes=["environment.update"],
    )
    assert (
        owner_client.post(
            f"/api/v1/organizations/first-grant-org/environments/{prod.id}/access-grants/{env_grant_id}/roles/",
            {"role_id": str(extra_env_role.id)},
            format="json",
        ).status_code
        == 400
    )

    # Re-granting service access cleanly without role_ids leaves old svc_role isolated on revoked grant.
    regrant_svc_resp = owner_client.post(
        f"/api/v1/organizations/first-grant-org/services/{svc.id}/access-grants/",
        {"organization_membership_id": str(member_rel.id)},
        format="json",
    )
    assert regrant_svc_resp.status_code == 201
    assert regrant_svc_resp.json()["access_grant"]["role_assignments"] == []
    assert has_permission(member, "service.view", org, resource=svc) is False


@pytest.mark.django_db
def test_resource_grant_services_call_full_clean_explicitly(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Mutating resource-grant services explicitly invoke full_clean() rather than assuming save() alone."""
    sync_permission_catalog()
    owner = _create_verified_user(email="fc.own@example.com")
    member = _create_verified_user(email="fc.mem@example.com")
    org = _create_org(_auth_client(owner), name="Full Clean Org", slug="full-clean-org")
    member_rel = _add_member(org, member)
    svc = create_service(organization=org, actor=owner, name="Validation Bus")
    prod = create_environment(
        organization=org,
        actor=owner,
        service_id=svc.id,
        name="Production",
        environment_type=Environment.EnvironmentType.PRODUCTION,
    )
    svc_role = create_custom_role(
        organization=org,
        actor=owner,
        name="FC Svc Role",
        scope_type=ScopeType.SERVICE,
        permission_codes=["service.view"],
    )
    env_role = create_custom_role(
        organization=org,
        actor=owner,
        name="FC Env Role",
        scope_type=ScopeType.ENVIRONMENT,
        permission_codes=["environment.view"],
    )

    calls: dict[str, int] = {"svc_grant": 0, "env_grant": 0, "res_role": 0}
    orig_svc_fc = ServiceAccessGrant.full_clean
    orig_env_fc = EnvironmentAccessGrant.full_clean
    orig_role_fc = ResourceMembershipRole.full_clean

    def _spy_svc(self, *args, **kwargs):
        calls["svc_grant"] += 1
        return orig_svc_fc(self, *args, **kwargs)

    def _spy_env(self, *args, **kwargs):
        calls["env_grant"] += 1
        return orig_env_fc(self, *args, **kwargs)

    def _spy_role(self, *args, **kwargs):
        calls["res_role"] += 1
        return orig_role_fc(self, *args, **kwargs)

    monkeypatch.setattr(ServiceAccessGrant, "full_clean", _spy_svc)
    monkeypatch.setattr(EnvironmentAccessGrant, "full_clean", _spy_env)
    monkeypatch.setattr(ResourceMembershipRole, "full_clean", _spy_role)

    sg = grant_service_access(
        organization=org,
        actor=owner,
        service_id=svc.id,
        organization_membership_id=member_rel.id,
    )
    eg = grant_environment_access(
        organization=org,
        actor=owner,
        environment_id=prod.id,
        organization_membership_id=member_rel.id,
    )
    assign_role_to_service_grant(
        organization=org,
        actor=owner,
        service_id=svc.id,
        grant_id=sg.id,
        role_id=svc_role.id,
    )
    assign_role_to_environment_grant(
        organization=org,
        actor=owner,
        environment_id=prod.id,
        grant_id=eg.id,
        role_id=env_role.id,
    )
    revoke_environment_access(
        organization=org,
        actor=owner,
        environment_id=prod.id,
        grant_id=eg.id,
    )
    revoke_service_access(
        organization=org,
        actor=owner,
        service_id=svc.id,
        grant_id=sg.id,
    )

    assert calls["svc_grant"] == 2  # grant + revoke
    assert calls["env_grant"] == 2  # grant + revoke
    assert calls["res_role"] == 2  # svc role assign + env role assign


@pytest.mark.django_db(transaction=True)
def test_concurrent_expired_grant_renewal_and_role_assignment_locking() -> None:
    """Concurrent expired grant replacement allows exactly one replacement and parent revocation serializes safely."""
    sync_permission_catalog()
    owner = _create_verified_user(email="concr.own@example.com")
    member = _create_verified_user(email="concr.mem@example.com")
    org = _create_org(_auth_client(owner), name="Concurrent Renewal Org", slug="conc-renewal-org")
    member_rel = _add_member(org, member)
    svc = create_service(organization=org, actor=owner, name="Concurrent Queue")
    prod = create_environment(
        organization=org,
        actor=owner,
        service_id=svc.id,
        name="Production",
        environment_type=Environment.EnvironmentType.PRODUCTION,
    )
    env_role = create_custom_role(
        organization=org,
        actor=owner,
        name="Conc Env Role",
        scope_type=ScopeType.ENVIRONMENT,
        permission_codes=["environment.view"],
    )

    expired_svc = grant_service_access(
        organization=org,
        actor=owner,
        service_id=svc.id,
        organization_membership_id=member_rel.id,
        expires_at=timezone.now() + timedelta(minutes=10),
    )
    ServiceAccessGrant.objects.filter(pk=expired_svc.id).update(
        expires_at=timezone.now() - timedelta(minutes=1)
    )

    if connection.vendor != "postgresql":
        renewed = grant_service_access(
            organization=org,
            actor=owner,
            service_id=svc.id,
            organization_membership_id=member_rel.id,
        )
        with pytest.raises(DRFValidationError):
            grant_service_access(
                organization=org,
                actor=owner,
                service_id=svc.id,
                organization_membership_id=member_rel.id,
            )
        eg = grant_environment_access(
            organization=org,
            actor=owner,
            environment_id=prod.id,
            organization_membership_id=member_rel.id,
        )
        revoke_service_access(
            organization=org,
            actor=owner,
            service_id=svc.id,
            grant_id=renewed.id,
        )
        with pytest.raises(DRFValidationError):
            assign_role_to_environment_grant(
                organization=org,
                actor=owner,
                environment_id=prod.id,
                grant_id=eg.id,
                role_id=env_role.id,
            )
        return

    barrier = Barrier(2)

    def _renew_expired() -> bool:
        close_old_connections()
        barrier.wait()
        try:
            grant_service_access(
                organization=org,
                actor=owner,
                service_id=svc.id,
                organization_membership_id=member_rel.id,
            )
            return True
        except DRFValidationError:
            return False
        finally:
            close_old_connections()

    with ThreadPoolExecutor(max_workers=2) as pool:
        r1 = pool.submit(_renew_expired)
        r2 = pool.submit(_renew_expired)
        outcomes = [r1.result(), r2.result()]

    assert outcomes.count(True) == 1
    assert outcomes.count(False) == 1
    assert (
        ServiceAccessGrant.objects.filter(
            organization_membership=member_rel,
            service=svc,
            revoked_at__isnull=True,
        ).count()
        == 1
    )
    assert (
        ServiceAccessGrant.objects.filter(
            organization_membership=member_rel,
            service=svc,
        ).count()
        == 2
    )

    active_svc = ServiceAccessGrant.objects.get(
        organization_membership=member_rel,
        service=svc,
        revoked_at__isnull=True,
    )
    active_env = grant_environment_access(
        organization=org,
        actor=owner,
        environment_id=prod.id,
        organization_membership_id=member_rel.id,
    )
    role_barrier = Barrier(2)

    def _revoke_parent_svc() -> str:
        close_old_connections()
        role_barrier.wait()
        try:
            revoke_service_access(
                organization=org,
                actor=owner,
                service_id=svc.id,
                grant_id=active_svc.id,
            )
            return "revoked"
        finally:
            close_old_connections()

    def _assign_env_role() -> str:
        close_old_connections()
        role_barrier.wait()
        try:
            assign_role_to_environment_grant(
                organization=org,
                actor=owner,
                environment_id=prod.id,
                grant_id=active_env.id,
                role_id=env_role.id,
            )
            return "assigned"
        except DRFValidationError:
            return "rejected"
        finally:
            close_old_connections()

    with ThreadPoolExecutor(max_workers=2) as pool:
        p_res = pool.submit(_revoke_parent_svc)
        a_res = pool.submit(_assign_env_role)
        assert p_res.result() == "revoked"
        assert a_res.result() in {"assigned", "rejected"}

    assert has_permission(member, "environment.view", org, resource=svc, environment=prod) is False


@pytest.mark.django_db
def test_expiration_boundary_conditions() -> None:
    """Exact expires_at == now boundary counts as expired immediately while future timestamp stays active."""
    sync_permission_catalog()
    owner = _create_verified_user(email="bnd.own@example.com")
    member = _create_verified_user(email="bnd.mem@example.com")
    owner_client = _auth_client(owner)

    org = _create_org(owner_client, name="Boundary Org", slug="boundary-org")
    member_rel = _add_member(org, member)
    svc = create_service(organization=org, actor=owner, name="Boundary API")
    prod = create_environment(
        organization=org,
        actor=owner,
        service_id=svc.id,
        name="Production",
        environment_type=Environment.EnvironmentType.PRODUCTION,
    )

    boundary_now = timezone.now()
    svc_grant = grant_service_access(
        organization=org,
        actor=owner,
        service_id=svc.id,
        organization_membership_id=member_rel.id,
        expires_at=boundary_now + timedelta(seconds=60),
    )
    env_grant = grant_environment_access(
        organization=org,
        actor=owner,
        environment_id=prod.id,
        organization_membership_id=member_rel.id,
        expires_at=boundary_now + timedelta(seconds=60),
    )

    # 1 microsecond before expiration is still effective.
    exact_env_expiry = env_grant.expires_at
    assert exact_env_expiry is not None
    assert env_grant.is_expired_at(at=exact_env_expiry - timedelta(microseconds=1)) is False
    assert env_grant.is_effective_at(at=exact_env_expiry - timedelta(microseconds=1)) is True

    # Exact expires_at == at boundary is expired and ineffective immediately.
    assert svc_grant.is_expired_at(at=svc_grant.expires_at) is True
    assert svc_grant.is_effective_at(at=svc_grant.expires_at) is False
    assert env_grant.is_expired_at(at=exact_env_expiry) is True
    assert env_grant.is_effective_at(at=exact_env_expiry) is False

    # Issuing with exact current timestamp (expires_at <= now) fails API validation with 400.
    ServiceAccessGrant.objects.filter(pk=svc_grant.id).update(
        expires_at=timezone.now() - timedelta(seconds=5)
    )
    bad_resp = owner_client.post(
        f"/api/v1/organizations/boundary-org/services/{svc.id}/access-grants/",
        {
            "organization_membership_id": str(member_rel.id),
            "expires_at": timezone.now().isoformat(),
        },
        format="json",
    )
    assert bad_resp.status_code == 400


@pytest.mark.django_db
def test_integrity_error_returns_controlled_400_and_rolls_back_atomically(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Database IntegrityError during save returns 400 cleanly via savepoints and rolls back expired archival atomically."""
    sync_permission_catalog()
    owner = _create_verified_user(email="int.own@example.com")
    member = _create_verified_user(email="int.mem@example.com")
    owner_client = _auth_client(owner)

    org = _create_org(owner_client, name="Integrity Guard Org", slug="integrity-guard-org")
    member_rel = _add_member(org, member)
    svc = create_service(organization=org, actor=owner, name="Integrity Service")
    prod = create_environment(
        organization=org,
        actor=owner,
        service_id=svc.id,
        name="Production",
        environment_type=Environment.EnvironmentType.PRODUCTION,
    )
    svc_role = create_custom_role(
        organization=org,
        actor=owner,
        name="Int Svc Role",
        scope_type=ScopeType.SERVICE,
        permission_codes=["service.view"],
    )

    # Create an expiring grant and let it expire.
    expired_svc = grant_service_access(
        organization=org,
        actor=owner,
        service_id=svc.id,
        organization_membership_id=member_rel.id,
        expires_at=timezone.now() + timedelta(minutes=10),
    )
    ServiceAccessGrant.objects.filter(pk=expired_svc.id).update(
        expires_at=timezone.now() - timedelta(minutes=1)
    )
    before_revoked_audits = AuthorizationAuditLog.objects.filter(
        organization=org,
        action="service_access.revoked",
        outcome=AuthorizationAuditLog.Outcome.SUCCESS,
    ).count()

    orig_svc_save = ServiceAccessGrant.save

    def _raise_on_new_svc_save(self, *args, **kwargs):
        if self._state.adding:
            raise IntegrityError("Simulated uniq_active_service_access_grant violation")
        return orig_svc_save(self, *args, **kwargs)

    monkeypatch.setattr(ServiceAccessGrant, "save", _raise_on_new_svc_save)
    conflict_resp = owner_client.post(
        f"/api/v1/organizations/integrity-guard-org/services/{svc.id}/access-grants/",
        {"organization_membership_id": str(member_rel.id)},
        format="json",
    )
    assert conflict_resp.status_code == 400
    assert "organization_membership_id" in conflict_resp.json()["error"]["details"]

    # Outer transaction / test DB connection remains clean, expired_svc rollback preserved revoked_at=None!
    expired_svc.refresh_from_db()
    assert expired_svc.revoked_at is None
    assert (
        AuthorizationAuditLog.objects.filter(
            organization=org,
            action="service_access.revoked",
            outcome=AuthorizationAuditLog.Outcome.SUCCESS,
        ).count()
        == before_revoked_audits
    )

    # Restore normal save, issue valid service + environment grants, then test IntegrityError on role assignment.
    monkeypatch.undo()
    valid_svc = grant_service_access(
        organization=org,
        actor=owner,
        service_id=svc.id,
        organization_membership_id=member_rel.id,
    )
    valid_env = grant_environment_access(
        organization=org,
        actor=owner,
        environment_id=prod.id,
        organization_membership_id=member_rel.id,
    )

    orig_env_save = EnvironmentAccessGrant.save

    def _raise_on_env_save(self, *args, **kwargs):
        if self._state.adding:
            raise IntegrityError("Simulated uniq_active_environment_access_grant violation")
        return orig_env_save(self, *args, **kwargs)

    # Expire valid_env and verify failed replacement rolls back archival cleanly too.
    EnvironmentAccessGrant.objects.filter(pk=valid_env.id).update(
        expires_at=timezone.now() - timedelta(minutes=1)
    )
    monkeypatch.setattr(EnvironmentAccessGrant, "save", _raise_on_env_save)
    env_conflict_resp = owner_client.post(
        f"/api/v1/organizations/integrity-guard-org/environments/{prod.id}/access-grants/",
        {"organization_membership_id": str(member_rel.id)},
        format="json",
    )
    assert env_conflict_resp.status_code == 400
    valid_env.refresh_from_db()
    assert valid_env.revoked_at is None

    monkeypatch.undo()

    def _raise_on_role_save(self, *args, **kwargs):
        raise IntegrityError("Simulated uniq_resource_role_service_grant violation")

    monkeypatch.setattr(ResourceMembershipRole, "save", _raise_on_role_save)
    role_conflict_resp = owner_client.post(
        f"/api/v1/organizations/integrity-guard-org/services/{svc.id}/access-grants/{valid_svc.id}/roles/",
        {"role_id": str(svc_role.id)},
        format="json",
    )
    assert role_conflict_resp.status_code == 400
    assert ResourceMembershipRole.objects.filter(service_access_grant=valid_svc).count() == 0


@pytest.mark.django_db(transaction=True)
def test_concurrent_environment_grant_first_creation_and_expired_renewal() -> None:
    """Concurrent first-time EnvironmentAccessGrant creation and expired-grant replacement allow strictly one active grant."""
    sync_permission_catalog()
    owner = _create_verified_user(email="conenv.own@example.com")
    member = _create_verified_user(email="conenv.mem@example.com")
    org = _create_org(_auth_client(owner), name="Concurrent Env Org", slug="conc-env-org")
    member_rel = _add_member(org, member)
    svc = create_service(organization=org, actor=owner, name="Concurrent Env Gateway")
    prod = create_environment(
        organization=org,
        actor=owner,
        service_id=svc.id,
        name="Production",
        environment_type=Environment.EnvironmentType.PRODUCTION,
    )
    grant_service_access(
        organization=org,
        actor=owner,
        service_id=svc.id,
        organization_membership_id=member_rel.id,
    )

    if connection.vendor != "postgresql":
        first = grant_environment_access(
            organization=org,
            actor=owner,
            environment_id=prod.id,
            organization_membership_id=member_rel.id,
        )
        with pytest.raises(DRFValidationError):
            grant_environment_access(
                organization=org,
                actor=owner,
                environment_id=prod.id,
                organization_membership_id=member_rel.id,
            )
        EnvironmentAccessGrant.objects.filter(pk=first.id).update(
            expires_at=timezone.now() - timedelta(minutes=1)
        )
        second = grant_environment_access(
            organization=org,
            actor=owner,
            environment_id=prod.id,
            organization_membership_id=member_rel.id,
        )
        assert second.id != first.id
        first.refresh_from_db()
        assert first.revoked_at is not None
        assert (
            EnvironmentAccessGrant.objects.filter(
                organization_membership=member_rel,
                environment=prod,
                revoked_at__isnull=True,
            ).count()
            == 1
        )
        return

    def _create_env_grant(sync_barrier: Barrier) -> bool:
        close_old_connections()
        sync_barrier.wait()
        try:
            grant_environment_access(
                organization=org,
                actor=owner,
                environment_id=prod.id,
                organization_membership_id=member_rel.id,
            )
            return True
        except DRFValidationError:
            return False
        finally:
            close_old_connections()

    first_barrier = Barrier(2)
    with ThreadPoolExecutor(max_workers=2) as pool:
        f1 = pool.submit(_create_env_grant, first_barrier)
        f2 = pool.submit(_create_env_grant, first_barrier)
        first_outcomes = [f1.result(), f2.result()]

    assert first_outcomes.count(True) == 1
    assert first_outcomes.count(False) == 1
    active_env = EnvironmentAccessGrant.objects.get(
        organization_membership=member_rel,
        environment=prod,
        revoked_at__isnull=True,
    )

    EnvironmentAccessGrant.objects.filter(pk=active_env.id).update(
        expires_at=timezone.now() - timedelta(minutes=1)
    )
    renew_barrier = Barrier(2)
    with ThreadPoolExecutor(max_workers=2) as pool:
        r1 = pool.submit(_create_env_grant, renew_barrier)
        r2 = pool.submit(_create_env_grant, renew_barrier)
        renew_outcomes = [r1.result(), r2.result()]

    assert renew_outcomes.count(True) == 1
    assert renew_outcomes.count(False) == 1
    assert (
        EnvironmentAccessGrant.objects.filter(
            organization_membership=member_rel,
            environment=prod,
            revoked_at__isnull=True,
        ).count()
        == 1
    )
    assert (
        EnvironmentAccessGrant.objects.filter(
            organization_membership=member_rel,
            environment=prod,
        ).count()
        == 2
    )


