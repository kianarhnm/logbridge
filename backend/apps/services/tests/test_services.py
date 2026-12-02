"""Phase 5.1 comprehensive tests for Service Registry, Environments, Dependencies, and Fail-Closed RBAC."""

from __future__ import annotations

import uuid
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import IntegrityError, close_old_connections, connection, transaction
from django.http import Http404
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied
from rest_framework.exceptions import ValidationError as DRFValidationError
from rest_framework.test import APIClient

from apps.accounts.models import User as AccountUser
from apps.accounts.tokens import issue_token_pair_for_user
from apps.organizations.models import Organization, OrganizationMembership, Team, TeamMembership
from apps.rbac.catalog import PERMISSION_CATALOG_BY_CODE, ScopeType
from apps.rbac.engine import evaluate_permission, get_effective_permissions, has_permission
from apps.rbac.models import AuthorizationAuditLog, Permission, Role
from apps.rbac.resource_access import DefaultResourceAccessPolicy
from apps.rbac.resource_grant_services import grant_service_access
from apps.rbac.services import (
    assign_role_to_membership,
    create_custom_role,
    sync_permission_catalog,
)
from apps.services.models import Environment, Service, ServiceDependency
from apps.services.services import (
    archive_environment,
    archive_service,
    create_environment,
    create_service,
    create_service_dependency,
    delete_service_dependency,
    get_environment,
    get_service,
    list_environments,
    list_service_dependencies,
    list_services,
    update_environment,
    update_service,
)

User = get_user_model()



def _create_verified_user(*, email: str, password: str = "StrongSvcPass!2026") -> AccountUser:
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
def test_service_creation_uniqueness_and_owner_team_tenant_boundary() -> None:
    """Services enforce org-scoped uniqueness, optional same-org owner_team, and cross-org slug reuse."""
    sync_permission_catalog()
    owner = _create_verified_user(email="svc.owner@example.com")
    other_owner = _create_verified_user(email="svc.other@example.com")
    member = _create_verified_user(email="svc.member@example.com")

    owner_client = _auth_client(owner)
    other_client = _auth_client(other_owner)
    member_client = _auth_client(member)

    org_a = _create_org_via_api(owner_client, name="Alpha Ops", slug="alpha-ops")
    org_b = _create_org_via_api(other_client, name="Beta Ops", slug="beta-ops")
    _add_member(org_a, member)

    team_a = Team.objects.create(organization=org_a, name="Core Platform", slug="core-platform")
    team_b = Team.objects.create(organization=org_b, name="External Team", slug="external-team")

    # Active member without service.create is denied (403).
    denied_create = member_client.post(
        "/api/v1/organizations/alpha-ops/services/",
        {"name": "Billing API"},
        format="json",
    )
    assert denied_create.status_code == 403

    # Owner creates service with same-org owner_team.
    create_resp = owner_client.post(
        "/api/v1/organizations/alpha-ops/services/",
        {
            "name": "Billing API",
            "description": "Handles invoices and payments.",
            "service_type": Service.ServiceType.API,
            "criticality": Service.Criticality.TIER_1_CRITICAL,
            "owner_team_id": str(team_a.id),
        },
        HTTP_X_CORRELATION_ID="corr-svc-create-1",
        format="json",
    )
    assert create_resp.status_code == 201
    svc_data = create_resp.json()["service"]
    assert svc_data["slug"] == "billing-api"
    assert svc_data["organization"] == str(org_a.id)
    assert svc_data["owner_team"] == str(team_a.id)
    assert svc_data["owner_team_name"] == "Core Platform"
    assert svc_data["lifecycle_status"] == Service.LifecycleStatus.ACTIVE

    # Duplicate name or slug within the same organization is rejected (400).
    dup_name_resp = owner_client.post(
        "/api/v1/organizations/alpha-ops/services/",
        {"name": "Billing API", "slug": "billing-api-v2"},
        format="json",
    )
    assert dup_name_resp.status_code == 400

    dup_slug_resp = owner_client.post(
        "/api/v1/organizations/alpha-ops/services/",
        {"name": "Billing Gateway", "slug": "billing-api"},
        format="json",
    )
    assert dup_slug_resp.status_code == 400

    # Same name and slug are allowed in a different organization.
    org_b_resp = other_client.post(
        "/api/v1/organizations/beta-ops/services/",
        {"name": "Billing API", "slug": "billing-api"},
        format="json",
    )
    assert org_b_resp.status_code == 201

    # Cross-tenant owner_team is rejected cleanly at service layer and model.clean().
    cross_team_resp = owner_client.post(
        "/api/v1/organizations/alpha-ops/services/",
        {"name": "Auth Gateway", "owner_team_id": str(team_b.id)},
        format="json",
    )
    assert cross_team_resp.status_code == 400

    bad_service = Service(
        organization=org_a,
        name="Direct Model Check",
        slug="direct-model-check",
        owner_team=team_b,
        created_by=owner,
    )
    with pytest.raises(DjangoValidationError):
        bad_service.full_clean()

    # Audit log recorded for service.created, and failed attempts did not emit success logs.
    assert AuthorizationAuditLog.objects.filter(
        organization=org_a,
        action="service.created",
        target_id=svc_data["id"],
        outcome=AuthorizationAuditLog.Outcome.SUCCESS,
        correlation_id="corr-svc-create-1",
    ).exists()
    assert AuthorizationAuditLog.objects.filter(
        organization=org_a,
        action="service.created",
        outcome=AuthorizationAuditLog.Outcome.SUCCESS,
    ).count() == 1


@pytest.mark.django_db
def test_phase_5_1_fail_closed_http_policy_team_non_grant_and_tenant_404s() -> None:
    """Resource-scoped endpoints fail closed under DefaultResourceAccessPolicy; TeamMembership grants zero permissions; non-members get 404."""
    sync_permission_catalog()
    assert PERMISSION_CATALOG_BY_CODE["service.create"].is_implemented is True
    assert PERMISSION_CATALOG_BY_CODE["environment.view"].is_implemented is True
    assert PERMISSION_CATALOG_BY_CODE["service.access.manage"].is_implemented is True
    assert PERMISSION_CATALOG_BY_CODE["environment.access.manage"].is_implemented is True
    assert PERMISSION_CATALOG_BY_CODE["monitoring.view"].is_implemented is False
    assert PERMISSION_CATALOG_BY_CODE["evidence.view"].is_implemented is True

    owner = _create_verified_user(email="fc.owner@example.com")
    teammate = _create_verified_user(email="fc.teammate@example.com")
    suspended_user = _create_verified_user(email="fc.suspended@example.com")
    removed_user = _create_verified_user(email="fc.removed@example.com")
    outsider = _create_verified_user(email="fc.outsider@example.com")

    owner_client = _auth_client(owner)
    teammate_client = _auth_client(teammate)
    suspended_client = _auth_client(suspended_user)
    removed_client = _auth_client(removed_user)
    outsider_client = _auth_client(outsider)

    org = _create_org_via_api(owner_client, name="FailClosed Org", slug="failclosed-org")
    teammate_membership = _add_member(org, teammate)
    _add_member(org, suspended_user, status=OrganizationMembership.Status.SUSPENDED)
    _add_member(org, removed_user, status=OrganizationMembership.Status.REMOVED)

    # Attempting to assign unimplemented permissions (e.g. monitoring.view) is rejected.
    role_resp = owner_client.post(
        "/api/v1/organizations/failclosed-org/roles/",
        {"name": "Illegal Future Role", "permission_codes": ["monitoring.view"]},
        format="json",
    )
    assert role_resp.status_code == 400

    team = Team.objects.create(organization=org, name="Checkout Squad", slug="checkout-squad")
    TeamMembership.objects.create(
        organization=org,
        team=team,
        organization_membership=teammate_membership,
    )

    svc = create_service(
        organization=org,
        actor=owner,
        name="Checkout Service",
        owner_team_id=team.id,
    )
    env = create_environment(
        organization=org,
        actor=owner,
        service_id=svc.id,
        name="Production",
        environment_type=Environment.EnvironmentType.PRODUCTION,
    )

    # TeamMembership on svc.owner_team MUST grant zero RBAC or resource permissions.
    assert has_permission(teammate, "service.view", org) is False
    assert has_permission(teammate, "service.view", org, resource=svc) is False
    assert has_permission(teammate, "service.update", org, resource=svc) is False
    assert teammate_client.get("/api/v1/organizations/failclosed-org/services/").status_code == 403

    # Non-members, suspended, and removed memberships ALWAYS receive 404 across all service endpoints.
    for client in (outsider_client, suspended_client, removed_client):
        assert client.get("/api/v1/organizations/failclosed-org/services/").status_code == 404
        assert client.get(f"/api/v1/organizations/failclosed-org/services/{svc.id}/").status_code == 404
        assert client.get(
            f"/api/v1/organizations/failclosed-org/services/{svc.id}/environments/"
        ).status_code == 404

    # Direct DefaultResourceAccessPolicy remains fail-closed when evaluated standalone.
    owner_membership = OrganizationMembership.objects.get(organization=org, user=owner, is_owner=True)
    assert (
        DefaultResourceAccessPolicy().has_resource_access(
            membership=owner_membership,
            permission_code="service.view",
            resource=svc,
        )
        is False
    )

    # Centralized engine grants active Organization Owner implicit access to own-org Service & restricted Production env.
    assert evaluate_permission(owner, "service.view", org, resource=svc).code == "owner_authorized"
    assert (
        evaluate_permission(owner, "environment.view", org, resource=svc, environment=env).code
        == "owner_authorized"
    )
    owner_list_resp = owner_client.get("/api/v1/organizations/failclosed-org/services/")
    assert owner_list_resp.status_code == 200
    assert [item["id"] for item in owner_list_resp.json()["results"]] == [str(svc.id)]
    assert owner_client.get(f"/api/v1/organizations/failclosed-org/services/{svc.id}/").status_code == 200
    assert (
        owner_client.get(
            f"/api/v1/organizations/failclosed-org/services/{svc.id}/environments/{env.id}/"
        ).status_code
        == 200
    )

    # Non-owner member granted service/environment permissions STILL fails closed on resource-scoped endpoints (403).
    viewer_role = create_custom_role(
        organization=org,
        actor=owner,
        name="Service Env Viewer",
        permission_codes=["service.view", "service.update", "environment.view", "environment.update"],
    )
    teammate_membership = OrganizationMembership.objects.get(organization=org, user=teammate)
    assign_role_to_membership(
        organization=org,
        actor=owner,
        membership_id=teammate_membership.id,
        role_id=viewer_role.id,
    )

    # Collection check passes (200) for permitted member, but filters out ungranted services -> [].
    member_list_resp = teammate_client.get("/api/v1/organizations/failclosed-org/services/")
    assert member_list_resp.status_code == 200
    assert member_list_resp.json()["results"] == []
    assert list_services(organization=org, actor=teammate) == []

    # Resource-scoped endpoints fail closed (403 resource_access_denied) for non-owner members without Phase 5.2 grants.
    assert evaluate_permission(teammate, "service.view", org, resource=svc).code == "resource_access_denied"
    assert teammate_client.get(f"/api/v1/organizations/failclosed-org/services/{svc.id}/").status_code == 403
    assert teammate_client.patch(
        f"/api/v1/organizations/failclosed-org/services/{svc.id}/",
        {"description": "blocked"},
        format="json",
    ).status_code == 403
    assert teammate_client.post(
        f"/api/v1/organizations/failclosed-org/services/{svc.id}/archive/",
        format="json",
    ).status_code == 403
    assert teammate_client.get(
        f"/api/v1/organizations/failclosed-org/services/{svc.id}/environments/"
    ).status_code == 403
    assert teammate_client.post(
        f"/api/v1/organizations/failclosed-org/services/{svc.id}/environments/",
        {"name": "Staging"},
        format="json",
    ).status_code == 403
    assert teammate_client.get(
        f"/api/v1/organizations/failclosed-org/services/{svc.id}/environments/{env.id}/"
    ).status_code == 403
    assert teammate_client.get(
        f"/api/v1/organizations/failclosed-org/services/{svc.id}/dependencies/"
    ).status_code == 403

    # Unknown org or missing service_id resolves to 404 before/during lookup.
    assert owner_client.get("/api/v1/organizations/nonexistent-org/services/").status_code == 404
    assert owner_client.get(f"/api/v1/organizations/failclosed-org/services/{uuid.uuid4()}/").status_code == 404


@pytest.mark.django_db
def test_environment_lifecycle_defaults_uniqueness_and_cross_tenant_isolation() -> None:
    """Environments derive organization from parent service, default production is_restricted=True, enforce uniqueness, and respect archival."""
    sync_permission_catalog()
    owner_a = _create_verified_user(email="env.a@example.com")
    owner_b = _create_verified_user(email="env.b@example.com")
    org_a = _create_org_via_api(_auth_client(owner_a), name="Env Org A", slug="env-org-a")
    org_b = _create_org_via_api(_auth_client(owner_b), name="Env Org B", slug="env-org-b")

    svc_a = create_service(organization=org_a, actor=owner_a, name="Orders API")
    svc_b = create_service(organization=org_b, actor=owner_b, name="Inventory API")

    # Production defaults is_restricted=True when omitted; development defaults False; both configurable.
    prod = create_environment(
        organization=org_a,
        actor=owner_a,
        service_id=svc_a.id,
        name="Production",
        environment_type=Environment.EnvironmentType.PRODUCTION,
        correlation_id="corr-env-create",
    )
    assert prod.is_restricted is True
    assert prod.organization == org_a
    assert prod.organization_id == org_a.id

    dev = create_environment(
        organization=org_a,
        actor=owner_a,
        service_id=svc_a.id,
        name="Development",
        environment_type=Environment.EnvironmentType.DEVELOPMENT,
    )
    assert dev.is_restricted is False

    custom_restricted = create_environment(
        organization=org_a,
        actor=owner_a,
        service_id=svc_a.id,
        name="Sandbox Restricted",
        environment_type=Environment.EnvironmentType.CUSTOM,
        is_restricted=True,
    )
    assert custom_restricted.is_restricted is True

    # Duplicate name or slug within same service rejected.
    with pytest.raises(DRFValidationError):
        create_environment(
            organization=org_a,
            actor=owner_a,
            service_id=svc_a.id,
            name="Production",
            slug="prod-2",
        )
    with pytest.raises(DRFValidationError):
        create_environment(
            organization=org_a,
            actor=owner_a,
            service_id=svc_a.id,
            name="Prod Copy",
            slug="production",
        )

    # Cross-tenant access to svc_b from org_a or env of svc_a via svc_b fails with Http404.
    with pytest.raises(Http404):
        get_environment(
            organization=org_a,
            actor=owner_a,
            service_id=svc_b.id,
            environment_id=prod.id,
        )
    env_b = create_environment(
        organization=org_b,
        actor=owner_b,
        service_id=svc_b.id,
        name="Production",
        environment_type=Environment.EnvironmentType.PRODUCTION,
    )
    with pytest.raises(Http404):
        get_environment(
            organization=org_a,
            actor=owner_a,
            service_id=svc_a.id,
            environment_id=env_b.id,
        )

    # Update and archive environment + hard-delete protection.
    updated_env = update_environment(
        organization=org_a,
        actor=owner_a,
        service_id=svc_a.id,
        environment_id=dev.id,
        data={"lifecycle_status": Environment.LifecycleStatus.FROZEN, "is_restricted": True},
        correlation_id="corr-env-upd",
    )
    assert updated_env.lifecycle_status == Environment.LifecycleStatus.FROZEN
    assert updated_env.is_restricted is True

    archived_env = archive_environment(
        organization=org_a,
        actor=owner_a,
        service_id=svc_a.id,
        environment_id=dev.id,
        correlation_id="corr-env-arch",
    )
    assert archived_env.is_archived is True

    # Archived environments cannot be updated or re-archived, nor hard-deleted.
    with pytest.raises(DRFValidationError):
        update_environment(
            organization=org_a,
            actor=owner_a,
            service_id=svc_a.id,
            environment_id=dev.id,
            data={"description": "should fail"},
        )
    with pytest.raises(DRFValidationError):
        archive_environment(
            organization=org_a,
            actor=owner_a,
            service_id=svc_a.id,
            environment_id=dev.id,
        )
    with pytest.raises(DjangoValidationError):
        archived_env.delete()

    # Archiving parent service blocks new environments and environment updates.
    update_service(
        organization=org_a,
        actor=owner_a,
        service_id=svc_a.id,
        data={"criticality": Service.Criticality.TIER_2_CORE},
        correlation_id="corr-svc-upd",
    )
    archived_svc = archive_service(
        organization=org_a,
        actor=owner_a,
        service_id=svc_a.id,
        correlation_id="corr-svc-arch",
    )
    assert archived_svc.is_archived is True

    with pytest.raises(DRFValidationError):
        create_environment(
            organization=org_a,
            actor=owner_a,
            service_id=svc_a.id,
            name="QA",
        )
    with pytest.raises(DRFValidationError):
        update_environment(
            organization=org_a,
            actor=owner_a,
            service_id=svc_a.id,
            environment_id=prod.id,
            data={"description": "blocked by archived service"},
        )
    with pytest.raises(DRFValidationError):
        update_service(
            organization=org_a,
            actor=owner_a,
            service_id=svc_a.id,
            data={"description": "blocked"},
        )
    with pytest.raises(DjangoValidationError):
        archived_svc.delete()

    assert len(
        list_environments(
            organization=org_a,
            actor=owner_a,
            service_id=svc_a.id,
        )
    ) == 3

    for expected_action in (
        "service.updated",
        "service.archived",
        "environment.created",
        "environment.updated",
        "environment.archived",
    ):
        assert AuthorizationAuditLog.objects.filter(
            organization=org_a,
            action=expected_action,
            outcome=AuthorizationAuditLog.Outcome.SUCCESS,
        ).exists()


@pytest.mark.django_db
def test_service_dependency_graph_invariants_cycles_and_audit() -> None:
    """ServiceDependency blocks self-edges, duplicates, cross-org edges, archived services, and transitive cycles."""
    sync_permission_catalog()
    owner_a = _create_verified_user(email="dep.a@example.com")
    owner_b = _create_verified_user(email="dep.b@example.com")
    org_a = _create_org_via_api(_auth_client(owner_a), name="Dep Org A", slug="dep-org-a")
    org_b = _create_org_via_api(_auth_client(owner_b), name="Dep Org B", slug="dep-org-b")

    svc_a = create_service(organization=org_a, actor=owner_a, name="Gateway")
    svc_b = create_service(organization=org_a, actor=owner_a, name="Auth")
    svc_c = create_service(organization=org_a, actor=owner_a, name="Users DB")
    svc_ext = create_service(organization=org_b, actor=owner_b, name="External Service")

    # Self-dependency rejected at service & DB constraint levels.
    with pytest.raises(DRFValidationError):
        create_service_dependency(
            organization=org_a,
            actor=owner_a,
            source_service_id=svc_a.id,
            target_service_id=svc_a.id,
        )
    with pytest.raises(DjangoValidationError):
        ServiceDependency(
            source_service=svc_a,
            target_service=svc_a,
            created_by=owner_a,
        ).save()
    with pytest.raises(IntegrityError), transaction.atomic():
        ServiceDependency.objects.bulk_create(
            [ServiceDependency(source_service=svc_a, target_service=svc_a, created_by=owner_a)]
        )

    # Cross-org target rejected.
    with pytest.raises(DRFValidationError):
        create_service_dependency(
            organization=org_a,
            actor=owner_a,
            source_service_id=svc_a.id,
            target_service_id=svc_ext.id,
        )

    # Build directed chain: Gateway (A) -> Auth (B) -> Users DB (C)
    dep_ab = create_service_dependency(
        organization=org_a,
        actor=owner_a,
        source_service_id=svc_a.id,
        target_service_id=svc_b.id,
        dependency_type=ServiceDependency.DependencyType.HARD,
        correlation_id="corr-dep-ab",
    )
    dep_bc = create_service_dependency(
        organization=org_a,
        actor=owner_a,
        source_service_id=svc_b.id,
        target_service_id=svc_c.id,
        dependency_type=ServiceDependency.DependencyType.SOFT,
        correlation_id="corr-dep-bc",
    )

    # Duplicate rejected.
    with pytest.raises(DRFValidationError):
        create_service_dependency(
            organization=org_a,
            actor=owner_a,
            source_service_id=svc_a.id,
            target_service_id=svc_b.id,
        )

    # Direct reverse (B -> A) and transitive cycle (C -> A) rejected.
    with pytest.raises(DRFValidationError):
        create_service_dependency(
            organization=org_a,
            actor=owner_a,
            source_service_id=svc_b.id,
            target_service_id=svc_a.id,
        )
    with pytest.raises(DRFValidationError):
        create_service_dependency(
            organization=org_a,
            actor=owner_a,
            source_service_id=svc_c.id,
            target_service_id=svc_a.id,
        )

    # Archived service cannot participate in new dependency.
    svc_d = create_service(organization=org_a, actor=owner_a, name="Legacy Cache")
    archive_service(
        organization=org_a,
        actor=owner_a,
        service_id=svc_d.id,
    )
    with pytest.raises(DRFValidationError):
        create_service_dependency(
            organization=org_a,
            actor=owner_a,
            source_service_id=svc_a.id,
            target_service_id=svc_d.id,
        )

    # List and delete outgoing dependency + verify audit log.
    assert [d.id for d in list_service_dependencies(
        organization=org_a,
        actor=owner_a,
        service_id=svc_a.id,
    )] == [dep_ab.id]

    delete_service_dependency(
        organization=org_a,
        actor=owner_a,
        service_id=svc_b.id,
        dependency_id=dep_bc.id,
        correlation_id="corr-dep-del",
    )
    assert not ServiceDependency.objects.filter(pk=dep_bc.id).exists()

    assert AuthorizationAuditLog.objects.filter(
        organization=org_a,
        action="service_dependency.created",
        target_id=dep_ab.id,
        correlation_id="corr-dep-ab",
    ).exists()
    assert AuthorizationAuditLog.objects.filter(
        organization=org_a,
        action="service_dependency.deleted",
        target_id=dep_bc.id,
        correlation_id="corr-dep-del",
    ).exists()

    # Now that B -> C was removed, C -> A no longer forms a cycle and succeeds.
    dep_ca = create_service_dependency(
        organization=org_a,
        actor=owner_a,
        source_service_id=svc_c.id,
        target_service_id=svc_a.id,
    )
    assert dep_ca.source_service_id == svc_c.id
    assert dep_ca.target_service_id == svc_a.id


@pytest.mark.django_db(transaction=True)
def test_concurrent_dependency_cycle_prevention() -> None:
    """Opposing edges A->B and B->A created concurrently cannot introduce a cycle."""
    sync_permission_catalog()
    owner = _create_verified_user(email="conc.dep@example.com")
    org = _create_org_via_api(_auth_client(owner), name="Concurrent Dep Org", slug="conc-dep-org")
    svc_a = create_service(organization=org, actor=owner, name="Service One")
    svc_b = create_service(organization=org, actor=owner, name="Service Two")

    if connection.vendor != "postgresql":
        # SQLite lacks multi-connection row locking; verify sequential cycle rejection cleanly.
        create_service_dependency(
            organization=org,
            actor=owner,
            source_service_id=svc_a.id,
            target_service_id=svc_b.id,
        )
        with pytest.raises(DRFValidationError):
            create_service_dependency(
                organization=org,
                actor=owner,
                source_service_id=svc_b.id,
                target_service_id=svc_a.id,
            )
        return

    barrier = Barrier(2)

    def _create_edge(src_id: uuid.UUID, dst_id: uuid.UUID) -> bool:
        close_old_connections()
        barrier.wait()
        try:
            create_service_dependency(
                organization=org,
                actor=owner,
                source_service_id=src_id,
                target_service_id=dst_id,
            )
            return True
        except DRFValidationError:
            return False
        finally:
            close_old_connections()

    with ThreadPoolExecutor(max_workers=2) as pool:
        f1 = pool.submit(_create_edge, svc_a.id, svc_b.id)
        f2 = pool.submit(_create_edge, svc_b.id, svc_a.id)
        results = [f1.result(), f2.result()]

    assert results.count(True) == 1
    assert results.count(False) == 1
    assert ServiceDependency.objects.filter(source_service__organization=org).count() == 1


@pytest.mark.django_db
def test_custom_role_with_service_create_still_respects_resource_policy() -> None:
    """Custom roles can assign Phase 5.1 service permissions, while resource-scoped calls stay governed by ResourceAccessPolicy."""
    sync_permission_catalog()
    owner = _create_verified_user(email="role.owner@example.com")
    operator = _create_verified_user(email="role.op@example.com")
    owner_client = _auth_client(owner)
    op_client = _auth_client(operator)

    org = _create_org_via_api(owner_client, name="Custom Svc Role Org", slug="custom-svc-role-org")
    op_membership = _add_member(org, operator)

    role = create_custom_role(
        organization=org,
        actor=owner,
        name="Service Registrar",
        permission_codes=["service.create", "service.view", "service.update"],
    )
    assign_role_to_membership(
        organization=org,
        actor=owner,
        membership_id=op_membership.id,
        role_id=role.id,
    )

    resp = op_client.post(
        "/api/v1/organizations/custom-svc-role-org/services/",
        {"name": "Telemetry Collector"},
        format="json",
    )
    assert resp.status_code == 201
    svc_id = resp.json()["service"]["id"]

    # Resource-scoped view/update fails closed until Phase 5.2 ServiceAccessGrant exists.
    assert op_client.get(f"/api/v1/organizations/custom-svc-role-org/services/{svc_id}/").status_code == 403
    with pytest.raises(PermissionDenied):
        get_service(organization=org, actor=operator, service_id=uuid.UUID(svc_id))


@pytest.mark.django_db
def test_owner_implicit_resource_access_and_security_boundaries() -> None:
    """Owner has implicit same-org Service and restricted Production access while honoring tenant, lifecycle, module, and account gates."""
    sync_permission_catalog()
    owner_a = _create_verified_user(email="own.a@example.com")
    owner_b = _create_verified_user(email="own.b@example.com")
    client_a = _auth_client(owner_a)
    client_b = _auth_client(owner_b)

    org_a = _create_org_via_api(client_a, name="Owner Svc Org A", slug="owner-svc-org-a")
    _create_org_via_api(client_b, name="Owner Svc Org B", slug="owner-svc-org-b")

    # Owner manages services, restricted Production environments, and dependencies end-to-end via HTTP.
    svc_a1_resp = client_a.post(
        "/api/v1/organizations/owner-svc-org-a/services/",
        {"name": "Payments Core"},
        format="json",
    )
    svc_a2_resp = client_a.post(
        "/api/v1/organizations/owner-svc-org-a/services/",
        {"name": "Ledger DB", "service_type": Service.ServiceType.DATABASE},
        format="json",
    )
    svc_b_resp = client_b.post(
        "/api/v1/organizations/owner-svc-org-b/services/",
        {"name": "Tenant B Service"},
        format="json",
    )
    assert svc_a1_resp.status_code == 201
    assert svc_a2_resp.status_code == 201
    assert svc_b_resp.status_code == 201

    svc_a1 = Service.objects.get(pk=svc_a1_resp.json()["service"]["id"])
    svc_a2 = Service.objects.get(pk=svc_a2_resp.json()["service"]["id"])
    svc_b = Service.objects.get(pk=svc_b_resp.json()["service"]["id"])

    prod_resp = client_a.post(
        f"/api/v1/organizations/owner-svc-org-a/services/{svc_a1.id}/environments/",
        {"name": "Production", "environment_type": Environment.EnvironmentType.PRODUCTION},
        format="json",
    )
    assert prod_resp.status_code == 201
    prod_env = Environment.objects.get(pk=prod_resp.json()["environment"]["id"])
    assert prod_env.is_restricted is True

    other_env_resp = client_a.post(
        f"/api/v1/organizations/owner-svc-org-a/services/{svc_a2.id}/environments/",
        {"name": "Production", "environment_type": Environment.EnvironmentType.PRODUCTION},
        format="json",
    )
    assert other_env_resp.status_code == 201
    other_env = Environment.objects.get(pk=other_env_resp.json()["environment"]["id"])

    assert client_a.patch(
        f"/api/v1/organizations/owner-svc-org-a/services/{svc_a1.id}/environments/{prod_env.id}/",
        {"description": "Restricted prod updated by owner"},
        format="json",
    ).status_code == 200

    dep_resp = client_a.post(
        f"/api/v1/organizations/owner-svc-org-a/services/{svc_a1.id}/dependencies/",
        {"target_service_id": str(svc_a2.id)},
        format="json",
    )
    assert dep_resp.status_code == 201
    dep_id = dep_resp.json()["dependency"]["id"]
    assert len(
        client_a.get(
            f"/api/v1/organizations/owner-svc-org-a/services/{svc_a1.id}/dependencies/"
        ).json()["results"]
    ) == 1
    assert client_a.delete(
        f"/api/v1/organizations/owner-svc-org-a/services/{svc_a1.id}/dependencies/{dep_id}/"
    ).status_code == 204

    # Parity between evaluate_permission() and get_effective_permissions() on same-org resources.
    eff_prod = set(get_effective_permissions(owner_a, org_a, resource=svc_a1, environment=prod_env))
    assert {
        "service.view",
        "service.access.manage",
        "environment.view",
        "environment.update",
        "environment.delete",
        "environment.access.manage",
    }.issubset(eff_prod)
    assert "monitoring.view" not in eff_prod
    assert "platform.organizations.manage" not in eff_prod

    # Cross-tenant Service/Environment & mismatched (svc_a1, other_env) NEVER authorize Owner A.
    assert evaluate_permission(owner_a, "service.view", org_a, resource=svc_b).code == "resource_access_denied"
    assert (
        evaluate_permission(owner_a, "environment.view", org_a, resource=svc_a1, environment=other_env).code
        == "resource_access_denied"
    )
    assert get_effective_permissions(owner_a, org_a, resource=svc_b) == []
    assert client_a.get(f"/api/v1/organizations/owner-svc-org-a/services/{svc_b.id}/").status_code == 404
    assert client_a.get(f"/api/v1/organizations/owner-svc-org-b/services/{svc_b.id}/").status_code == 404

    # Module gate still blocks module-bound permissions for Owner even on own-org resource.
    mod_perm = Permission.objects.get(code="service.view")
    mod_perm.module_code = "software"
    mod_perm.save(update_fields=["module_code", "updated_at"])
    assert evaluate_permission(owner_a, "service.view", org_a, resource=svc_a1).code == "module_inactive"
    sync_permission_catalog()

    # Organization lifecycle SUSPENDED blocks operational mutations on Owner's own resources, while allowing reads.
    org_a.status = Organization.Status.SUSPENDED
    org_a.save(update_fields=["status", "updated_at"])
    assert (
        client_a.patch(
            f"/api/v1/organizations/owner-svc-org-a/services/{svc_a1.id}/environments/{prod_env.id}/",
            {"description": "blocked when suspended"},
            format="json",
        ).status_code
        == 403
    )
    assert (
        client_a.post(
            f"/api/v1/organizations/owner-svc-org-a/services/{svc_a1.id}/archive/",
            format="json",
        ).status_code
        == 403
    )
    assert (
        client_a.get(
            f"/api/v1/organizations/owner-svc-org-a/services/{svc_a1.id}/environments/{prod_env.id}/"
        ).status_code
        == 200
    )

    # Unverified or disabled Owner account is blocked immediately.
    owner_a.is_email_verified = False
    owner_a.email_verified_at = None
    owner_a.save(update_fields=["is_email_verified", "email_verified_at"])
    assert (
        evaluate_permission(owner_a, "environment.view", org_a, resource=svc_a1, environment=prod_env).code
        == "email_verification_required"
    )
    assert (
        client_a.get(
            f"/api/v1/organizations/owner-svc-org-a/services/{svc_a1.id}/environments/{prod_env.id}/"
        ).status_code
        == 403
    )


@pytest.mark.django_db
def test_org_admin_does_not_get_restricted_production_access() -> None:
    """Organization Admin role (and even custom service/env permissions) never grants implicit restricted Production access."""
    sync_permission_catalog()
    owner = _create_verified_user(email="oadmin.owner@example.com")
    org_admin = _create_verified_user(email="oadmin.user@example.com")
    owner_client = _auth_client(owner)
    admin_client = _auth_client(org_admin)

    org = _create_org_via_api(owner_client, name="Admin Boundary Org", slug="admin-boundary-org")
    admin_membership = _add_member(org, org_admin)

    org_admin_role = Role.objects.get(
        organization=org,
        slug="organization-admin",
        is_system=True,
        scope_type=ScopeType.ORGANIZATION,
    )
    assign_role_to_membership(
        organization=org,
        actor=owner,
        membership_id=admin_membership.id,
        role_id=org_admin_role.id,
    )

    svc = create_service(organization=org, actor=owner, name="Core Ledger")
    prod_env = create_environment(
        organization=org,
        actor=owner,
        service_id=svc.id,
        name="Production",
        environment_type=Environment.EnvironmentType.PRODUCTION,
    )
    assert prod_env.is_restricted is True

    # Default Organization Admin lacks both service/env role perms and resource grants.
    assert admin_client.get("/api/v1/organizations/admin-boundary-org/services/").status_code == 403
    assert (
        admin_client.get(
            f"/api/v1/organizations/admin-boundary-org/services/{svc.id}/environments/{prod_env.id}/"
        ).status_code
        == 403
    )

    # Even if explicitly granted service/environment permissions via an org role, restricted Production remains denied (403).
    svc_role = create_custom_role(
        organization=org,
        actor=owner,
        name="Admin Plus Svc Perms",
        permission_codes=["service.view", "environment.view", "environment.update"],
    )
    assign_role_to_membership(
        organization=org,
        actor=owner,
        membership_id=admin_membership.id,
        role_id=svc_role.id,
    )

    list_resp = admin_client.get("/api/v1/organizations/admin-boundary-org/services/")
    assert list_resp.status_code == 200
    assert list_resp.json()["results"] == []

    assert (
        evaluate_permission(
            org_admin,
            "environment.view",
            org,
            resource=svc,
            environment=prod_env,
        ).code
        == "resource_access_denied"
    )
    assert (
        admin_client.get(
            f"/api/v1/organizations/admin-boundary-org/services/{svc.id}/environments/{prod_env.id}/"
        ).status_code
        == 403
    )
    assert (
        admin_client.patch(
            f"/api/v1/organizations/admin-boundary-org/services/{svc.id}/environments/{prod_env.id}/",
            {"description": "must stay blocked"},
            format="json",
        ).status_code
        == 403
    )


@pytest.mark.django_db
def test_dependency_requires_both_endpoint_access_and_collection_filtering() -> None:
    """Dependency list, creation, and deletion require access to BOTH source_service and target_service; collections filter unauthorized resources."""
    sync_permission_catalog()
    owner = _create_verified_user(email="dual.owner@example.com")
    member = _create_verified_user(email="dual.member@example.com")
    org = _create_org_via_api(_auth_client(owner), name="Dual Endpoint Org", slug="dual-endpoint-org")
    member_rel = _add_member(org, member)

    svc_role = create_custom_role(
        organization=org,
        actor=owner,
        name="Partial Service Operator",
        scope_type=ScopeType.SERVICE,
        permission_codes=["service.view", "service.update"],
    )

    svc_a = create_service(organization=org, actor=owner, name="Service Alpha")
    svc_b = create_service(organization=org, actor=owner, name="Service Beta")
    svc_secret = create_service(organization=org, actor=owner, name="Service Secret")

    dep_visible = create_service_dependency(
        organization=org,
        actor=owner,
        source_service_id=svc_a.id,
        target_service_id=svc_b.id,
    )
    dep_hidden = create_service_dependency(
        organization=org,
        actor=owner,
        source_service_id=svc_a.id,
        target_service_id=svc_secret.id,
    )

    # Grant member access ONLY to svc_a and svc_b via real Phase 5.2 ServiceAccessGrant + SERVICE role.
    grant_service_access(
        organization=org,
        actor=owner,
        service_id=svc_a.id,
        organization_membership_id=member_rel.id,
        role_ids=[svc_role.id],
    )
    grant_service_access(
        organization=org,
        actor=owner,
        service_id=svc_b.id,
        organization_membership_id=member_rel.id,
        role_ids=[svc_role.id],
    )

    # Collection filtering exposes ONLY svc_a and svc_b, never svc_secret.
    visible_services = list_services(organization=org, actor=member)
    assert {s.id for s in visible_services} == {svc_a.id, svc_b.id}

    # Dependency listing hides svc_a -> svc_secret because member lacks access to svc_secret.
    visible_deps = list_service_dependencies(
        organization=org,
        actor=member,
        service_id=svc_a.id,
    )
    assert [d.id for d in visible_deps] == [dep_visible.id]

    # Creating a dependency to unauthorized target svc_secret is denied (403 PermissionDenied).
    with pytest.raises(PermissionDenied):
        create_service_dependency(
            organization=org,
            actor=member,
            source_service_id=svc_b.id,
            target_service_id=svc_secret.id,
        )
    assert not ServiceDependency.objects.filter(source_service=svc_b, target_service=svc_secret).exists()

    # Deleting svc_a -> svc_secret while lacking access to svc_secret is denied (403 PermissionDenied).
    with pytest.raises(PermissionDenied):
        delete_service_dependency(
            organization=org,
            actor=member,
            service_id=svc_a.id,
            dependency_id=dep_hidden.id,
        )
    assert ServiceDependency.objects.filter(pk=dep_hidden.id).exists()

    # Once ServiceAccessGrant exists on svc_secret too, creation and deletion succeed cleanly.
    grant_service_access(
        organization=org,
        actor=owner,
        service_id=svc_secret.id,
        organization_membership_id=member_rel.id,
        role_ids=[svc_role.id],
    )
    created = create_service_dependency(
        organization=org,
        actor=member,
        source_service_id=svc_b.id,
        target_service_id=svc_secret.id,
    )
    assert created.target_service_id == svc_secret.id
    delete_service_dependency(
        organization=org,
        actor=member,
        service_id=svc_a.id,
        dependency_id=dep_hidden.id,
    )
    assert not ServiceDependency.objects.filter(pk=dep_hidden.id).exists()


@pytest.mark.django_db
def test_audit_rollback_atomicity_and_append_only_protection(monkeypatch: pytest.MonkeyPatch) -> None:
    """Failed or rolled-back service mutations leave zero SUCCESS audit logs, and audit records stay append-only."""
    sync_permission_catalog()
    owner = _create_verified_user(email="audit.atom@example.com")
    org = _create_org_via_api(_auth_client(owner), name="Audit Atom Org", slug="audit-atom-org")

    svc = create_service(organization=org, actor=owner, name="Billing Service")
    baseline_success_count = AuthorizationAuditLog.objects.filter(
        organization=org,
        outcome=AuthorizationAuditLog.Outcome.SUCCESS,
    ).count()

    # 1. Validation failure during service creation leaves no service or audit event.
    with pytest.raises(DRFValidationError):
        create_service(organization=org, actor=owner, name="Billing Service")
    assert (
        AuthorizationAuditLog.objects.filter(
            organization=org,
            outcome=AuthorizationAuditLog.Outcome.SUCCESS,
        ).count()
        == baseline_success_count
    )

    # 2. Failure after audit write inside transaction.atomic() rolls back BOTH the mutation and the audit entry.
    def _failing_audit(**kwargs):
        AuthorizationAuditLog.objects.create(
            organization=kwargs["organization"],
            actor=kwargs["actor"],
            action=kwargs["action"],
            target_type=kwargs["target_type"],
            target_id=str(kwargs["target_id"]),
            outcome=AuthorizationAuditLog.Outcome.SUCCESS,
        )
        raise RuntimeError("Simulated mid-transaction failure after audit write")

    monkeypatch.setattr("apps.services.services.record_authorization_audit", _failing_audit)
    with pytest.raises(RuntimeError):
        archive_service(organization=org, actor=owner, service_id=svc.id)

    svc.refresh_from_db()
    assert svc.lifecycle_status == Service.LifecycleStatus.ACTIVE
    assert (
        AuthorizationAuditLog.objects.filter(
            organization=org,
            action="service.archived",
        ).count()
        == 0
    )

    # 3. Existing audit log records remain strictly append-only.
    existing_log = AuthorizationAuditLog.objects.filter(organization=org).first()
    assert existing_log is not None
    with pytest.raises(DjangoValidationError):
        existing_log.action = "tampered"
        existing_log.save()
    with pytest.raises(DjangoValidationError):
        existing_log.delete()

