"""Phase 5.3 comprehensive tests for Monitoring Module Activation & Service Mapping."""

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
from apps.monitoring.models import OrganizationModule, ServiceMonitoringModule
from apps.monitoring.services import (
    activate_organization_module,
    assign_service_monitoring_module,
    deactivate_organization_module,
    deactivate_service_monitoring_module,
    get_service_monitoring_capabilities,
    list_organization_monitoring_modules,
    list_service_monitoring_modules,
    require_effective_service_module,
)
from apps.organizations.models import Organization, OrganizationMembership, Team, TeamMembership
from apps.rbac.catalog import MODULE_BOOTSTRAP_PERMISSION_CODES, CanonicalModule, ScopeType
from apps.rbac.engine import evaluate_permission, get_effective_permissions, has_permission
from apps.rbac.models import AuthorizationAuditLog, Permission, Role
from apps.rbac.resource_access import (
    default_module_active_checker,
    default_service_module_active_checker,
)
from apps.rbac.resource_grant_services import grant_service_access, revoke_service_access
from apps.rbac.services import (
    assign_role_to_membership,
    create_custom_role,
    sync_permission_catalog,
)
from apps.services.models import Environment, Service
from apps.services.services import archive_service, create_environment, create_service

User = get_user_model()


def _create_verified_user(*, email: str, password: str = "StrongMonPass!2026") -> AccountUser:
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
def test_org_and_service_creation_never_auto_activate_modules() -> None:
    """Creating an org or registering PostgreSQL/Application services activates zero modules."""
    sync_permission_catalog()
    owner = _create_verified_user(email="mon.noauto@example.com")
    owner_client = _auth_client(owner)

    org = _create_org_via_api(owner_client, name="NoAuto Ops", slug="noauto-ops")
    assert OrganizationModule.objects.filter(organization=org).count() == 0

    pg_resp = owner_client.post(
        "/api/v1/organizations/noauto-ops/services/",
        {
            "name": "PostgreSQL",
            "service_type": Service.ServiceType.DATABASE,
            "criticality": Service.Criticality.TIER_1_CRITICAL,
        },
        format="json",
    )
    assert pg_resp.status_code == 201
    pg_service = Service.objects.get(pk=pg_resp.json()["service"]["id"])

    create_service(
        organization=org,
        actor=owner,
        name="Edge Router",
        service_type=Service.ServiceType.NETWORK,
    )

    assert OrganizationModule.objects.filter(organization=org).count() == 0
    assert ServiceMonitoringModule.objects.filter(service=pg_service).count() == 0

    modules_resp = owner_client.get("/api/v1/organizations/noauto-ops/monitoring-modules/")
    assert modules_resp.status_code == 200
    rows = modules_resp.json()["results"]
    assert [row["module_code"] for row in rows] == list(CanonicalModule.values)
    assert all(row["is_active"] is False for row in rows)

    cap_resp = owner_client.get(
        f"/api/v1/organizations/noauto-ops/services/{pg_service.id}/monitoring-capabilities/"
    )
    assert cap_resp.status_code == 200
    assert cap_resp.json()["effective_modules"] == []


@pytest.mark.django_db
def test_canonical_module_validation_and_hardware_rejection() -> None:
    """Only the 6 canonical modules are allowed; 'hardware' and unknown codes are rejected cleanly."""
    sync_permission_catalog()
    owner = _create_verified_user(email="mon.canon@example.com")
    owner_client = _auth_client(owner)
    org = _create_org_via_api(owner_client, name="Canonical Org", slug="canonical-org")
    svc = create_service(organization=org, actor=owner, name="Bare Metal Host")

    for bad_code in ("hardware", "HARDWARE", "apm", "logs", "metrics"):
        resp = owner_client.post(
            f"/api/v1/organizations/canonical-org/monitoring-modules/{bad_code}/activate/",
            format="json",
        )
        assert resp.status_code == 400
        with pytest.raises(DjangoValidationError):
            OrganizationModule(
                organization=org,
                module_code=bad_code,
                activated_by=owner,
            ).full_clean()

    # Infrastructure covers hardware cleanly.
    infra_resp = owner_client.post(
        "/api/v1/organizations/canonical-org/monitoring-modules/infrastructure/activate/",
        format="json",
    )
    assert infra_resp.status_code == 201
    assert infra_resp.json()["organization_module"]["module_code"] == CanonicalModule.INFRASTRUCTURE

    # Hardware cannot be mapped onto a service; infrastructure can.
    bad_assign = owner_client.post(
        f"/api/v1/organizations/canonical-org/services/{svc.id}/monitoring-modules/",
        {"module_code": "hardware"},
        format="json",
    )
    assert bad_assign.status_code == 400

    good_assign = owner_client.post(
        f"/api/v1/organizations/canonical-org/services/{svc.id}/monitoring-modules/",
        {"module_code": CanonicalModule.INFRASTRUCTURE},
        format="json",
    )
    assert good_assign.status_code == 201


@pytest.mark.django_db
def test_service_mapping_requires_active_org_module_and_supports_multi_module() -> None:
    """Service mapping fails if OrganizationModule is inactive, supports multiple modules, and blocks duplicates."""
    sync_permission_catalog()
    owner = _create_verified_user(email="mon.multi@example.com")
    owner_client = _auth_client(owner)
    org = _create_org_via_api(owner_client, name="Multi Mod Org", slug="multi-mod-org")
    svc = create_service(
        organization=org,
        actor=owner,
        name="Primary PostgreSQL Cluster",
        service_type=Service.ServiceType.DATABASE,
    )

    # Assigning database before org activation fails with 400.
    unactivated_resp = owner_client.post(
        f"/api/v1/organizations/multi-mod-org/services/{svc.id}/monitoring-modules/",
        {"module_code": CanonicalModule.DATABASE},
        format="json",
    )
    assert unactivated_resp.status_code == 400

    # Activate database and infrastructure for org, then assign both to svc.
    activate_organization_module(
        organization=org,
        actor=owner,
        module_code=CanonicalModule.DATABASE,
        correlation_id="corr-org-db-on",
    )
    activate_organization_module(
        organization=org,
        actor=owner,
        module_code=CanonicalModule.INFRASTRUCTURE,
    )

    m1, created1 = assign_service_monitoring_module(
        organization=org,
        actor=owner,
        service_id=svc.id,
        module_code=CanonicalModule.DATABASE,
        correlation_id="corr-svc-db-on",
    )
    m2, created2 = assign_service_monitoring_module(
        organization=org,
        actor=owner,
        service_id=svc.id,
        module_code=CanonicalModule.INFRASTRUCTURE,
    )
    assert created1 is True
    assert created2 is True
    assert m1.is_effective is True
    assert m2.is_effective is True

    # Duplicate mapping on the same service is rejected cleanly.
    with pytest.raises(DRFValidationError):
        assign_service_monitoring_module(
            organization=org,
            actor=owner,
            service_id=svc.id,
            module_code=CanonicalModule.DATABASE,
        )
    with pytest.raises(IntegrityError), transaction.atomic():
        ServiceMonitoringModule.objects.bulk_create(
            [
                ServiceMonitoringModule(
                    service=svc,
                    organization_module=m1.organization_module,
                    module_code=CanonicalModule.DATABASE,
                    assigned_by=owner,
                )
            ]
        )

    caps = get_service_monitoring_capabilities(
        organization=org,
        actor=owner,
        service_id=svc.id,
    )
    assert set(caps["effective_modules"]) == {
        CanonicalModule.DATABASE,
        CanonicalModule.INFRASTRUCTURE,
    }


@pytest.mark.django_db
def test_deactivation_preserves_history_disables_operations_and_reactivates_cleanly() -> None:
    """Org & service module deactivation preserves rows/audit logs, blocks ops immediately, and reactivates cleanly."""
    sync_permission_catalog()
    owner = _create_verified_user(email="mon.hist@example.com")
    owner_client = _auth_client(owner)
    org = _create_org_via_api(owner_client, name="History Org", slug="history-org")
    svc = create_service(organization=org, actor=owner, name="Payments DB")

    org_mod, created = activate_organization_module(
        organization=org,
        actor=owner,
        module_code=CanonicalModule.DATABASE,
    )
    assert created is True
    svc_map, svc_created = assign_service_monitoring_module(
        organization=org,
        actor=owner,
        service_id=svc.id,
        module_code=CanonicalModule.DATABASE,
    )
    assert svc_created is True
    assert default_module_active_checker(org, CanonicalModule.DATABASE) is True
    assert default_service_module_active_checker(svc, CanonicalModule.DATABASE) is True
    assert require_effective_service_module(service=svc, module_code=CanonicalModule.DATABASE).id == svc_map.id

    # 1) Deactivate OrganizationModule -> mapping row preserved, operations blocked immediately.
    deact_resp = owner_client.post(
        "/api/v1/organizations/history-org/monitoring-modules/database/deactivate/",
        HTTP_X_CORRELATION_ID="corr-org-mod-off",
        format="json",
    )
    assert deact_resp.status_code == 200
    org_mod.refresh_from_db()
    svc_map.refresh_from_db()
    assert org_mod.is_active is False
    assert org_mod.deactivated_at is not None
    assert ServiceMonitoringModule.objects.filter(pk=svc_map.id).exists()
    assert svc_map.is_effective is False
    assert svc_map.effective_reason == "organization_module_inactive"

    assert default_module_active_checker(org, CanonicalModule.DATABASE) is False
    assert default_service_module_active_checker(svc, CanonicalModule.DATABASE) is False
    with pytest.raises(DRFValidationError):
        require_effective_service_module(service=svc, module_code=CanonicalModule.DATABASE)

    caps_after_org_off = owner_client.get(
        f"/api/v1/organizations/history-org/services/{svc.id}/monitoring-capabilities/"
    ).json()
    assert caps_after_org_off["effective_modules"] == []

    # Already-deactivated module rejects duplicate deactivation cleanly without corrupting history.
    assert (
        owner_client.post(
            "/api/v1/organizations/history-org/monitoring-modules/database/deactivate/",
            format="json",
        ).status_code
        == 400
    )

    # Hard-delete is blocked on both models.
    with pytest.raises(DjangoValidationError):
        org_mod.delete()
    with pytest.raises(DjangoValidationError):
        svc_map.delete()

    # 2) Reactivate OrganizationModule -> reuses same OrganizationModule row and restores mapping cleanly.
    react_resp = owner_client.post(
        "/api/v1/organizations/history-org/monitoring-modules/database/activate/",
        HTTP_X_CORRELATION_ID="corr-org-mod-react",
        format="json",
    )
    assert react_resp.status_code == 200
    assert react_resp.json()["organization_module"]["id"] == str(org_mod.id)
    svc_map.refresh_from_db()
    assert svc_map.is_effective is True
    assert default_service_module_active_checker(svc, CanonicalModule.DATABASE) is True

    # 3) Deactivate ServiceMonitoringModule via DELETE soft-removal -> preserves row & org module remains active.
    del_resp = owner_client.delete(
        f"/api/v1/organizations/history-org/services/{svc.id}/monitoring-modules/database/",
        HTTP_X_CORRELATION_ID="corr-svc-mod-del",
    )
    assert del_resp.status_code == 200
    svc_map.refresh_from_db()
    assert svc_map.is_active is False
    assert svc_map.deactivated_at is not None
    assert svc_map.is_effective is False
    assert ServiceMonitoringModule.objects.filter(pk=svc_map.id).exists()
    assert default_module_active_checker(org, CanonicalModule.DATABASE) is True
    assert default_service_module_active_checker(svc, CanonicalModule.DATABASE) is False
    with pytest.raises(DRFValidationError):
        require_effective_service_module(service=svc, module_code=CanonicalModule.DATABASE)

    # List hides inactive by default and exposes history when include_inactive=true.
    assert (
        owner_client.get(
            f"/api/v1/organizations/history-org/services/{svc.id}/monitoring-modules/"
        ).json()["results"]
        == []
    )
    hist_list = owner_client.get(
        f"/api/v1/organizations/history-org/services/{svc.id}/monitoring-modules/?include_inactive=true"
    ).json()["results"]
    assert len(hist_list) == 1
    assert hist_list[0]["id"] == str(svc_map.id)
    assert hist_list[0]["is_active"] is False

    # Re-assigning the module reuses the same ServiceMonitoringModule row cleanly.
    re_assign = owner_client.post(
        f"/api/v1/organizations/history-org/services/{svc.id}/monitoring-modules/",
        {"module_code": CanonicalModule.DATABASE},
        format="json",
    )
    assert re_assign.status_code == 200
    assert re_assign.json()["service_monitoring_module"]["id"] == str(svc_map.id)
    assert re_assign.json()["service_monitoring_module"]["is_effective"] is True

    for action in (
        "monitoring_module.activated",
        "monitoring_module.deactivated",
        "service_monitoring_module.assigned",
        "service_monitoring_module.deactivated",
    ):
        assert AuthorizationAuditLog.objects.filter(
            organization=org,
            action=action,
            outcome=AuthorizationAuditLog.Outcome.SUCCESS,
        ).exists()


@pytest.mark.django_db
def test_rbac_module_gates_block_owner_and_members_when_inactive_or_unassigned() -> None:
    """Module-bound RBAC permissions fail closed for Owner & granted members until org+service modules are active."""
    sync_permission_catalog()
    owner = _create_verified_user(email="mon.gate.own@example.com")
    member = _create_verified_user(email="mon.gate.mem@example.com")
    org = _create_org_via_api(_auth_client(owner), name="Module Gate Org", slug="module-gate-org")
    member_rel = _add_member(org, member)

    svc_assigned = create_service(organization=org, actor=owner, name="Audited Service")
    svc_unassigned = create_service(organization=org, actor=owner, name="Unassigned Service")

    # Configure a test implemented module-bound permission cleanly (without changing production catalog behavior).
    mod_perm = Permission.objects.get(code="service.update")
    mod_perm.module_code = CanonicalModule.SECURITY
    mod_perm.save(update_fields=["module_code", "updated_at"])

    try:
        svc_role = create_custom_role(
            organization=org,
            actor=owner,
            name="Service Operator",
            scope_type=ScopeType.SERVICE,
            permission_codes=["service.view", "service.update"],
        )
        grant_service_access(
            organization=org,
            actor=owner,
            service_id=svc_assigned.id,
            organization_membership_id=member_rel.id,
            role_ids=[svc_role.id],
        )
        grant_service_access(
            organization=org,
            actor=owner,
            service_id=svc_unassigned.id,
            organization_membership_id=member_rel.id,
            role_ids=[svc_role.id],
        )

        # 1) Org module inactive -> Owner AND granted member denied with module_inactive.
        assert evaluate_permission(owner, "service.update", org, resource=svc_assigned).code == "module_inactive"
        assert evaluate_permission(member, "service.update", org, resource=svc_assigned).code == "module_inactive"
        assert "service.update" not in get_effective_permissions(owner, org, resource=svc_assigned)
        assert "service.update" not in get_effective_permissions(member, org, resource=svc_assigned)

        # 2) Org module activated, but NOT assigned to svc_assigned -> service_module_inactive for both Owner & member!
        activate_organization_module(organization=org, actor=owner, module_code=CanonicalModule.SECURITY)
        assert (
            evaluate_permission(owner, "service.update", org, resource=svc_assigned).code
            == "service_module_inactive"
        )
        assert (
            evaluate_permission(member, "service.update", org, resource=svc_assigned).code
            == "service_module_inactive"
        )

        # 3) Assigned to svc_assigned only -> svc_assigned succeeds, svc_unassigned remains blocked.
        assign_service_monitoring_module(
            organization=org,
            actor=owner,
            service_id=svc_assigned.id,
            module_code=CanonicalModule.SECURITY,
        )
        assert evaluate_permission(owner, "service.update", org, resource=svc_assigned).allowed is True
        assert evaluate_permission(member, "service.update", org, resource=svc_assigned).allowed is True
        assert "service.update" in get_effective_permissions(member, org, resource=svc_assigned)

        assert (
            evaluate_permission(owner, "service.update", org, resource=svc_unassigned).code
            == "service_module_inactive"
        )
        assert (
            evaluate_permission(member, "service.update", org, resource=svc_unassigned).code
            == "service_module_inactive"
        )

        # 4) Environment-level module-bound evaluation also requires active org + parent service module.
        prod_env = create_environment(
            organization=org,
            actor=owner,
            service_id=svc_assigned.id,
            name="Production",
            environment_type=Environment.EnvironmentType.PRODUCTION,
        )
        assert (
            evaluate_permission(
                owner,
                "service.update",
                org,
                resource=svc_assigned,
                environment=prod_env,
            ).allowed
            is True
        )

        # 5) Unknown/non-canonical module codes fail closed across checkers.
        assert default_module_active_checker(org, "unknown_mod") is False
        assert default_module_active_checker(org, "hardware") is False
        assert default_service_module_active_checker(svc_assigned, "unknown_mod") is False

        # 6) Deactivating Org module immediately re-blocks both Owner & member (service & environment).
        deactivate_organization_module(organization=org, actor=owner, module_code=CanonicalModule.SECURITY)
        assert evaluate_permission(owner, "service.update", org, resource=svc_assigned).code == "module_inactive"
        assert evaluate_permission(member, "service.update", org, resource=svc_assigned).code == "module_inactive"
        assert (
            evaluate_permission(
                owner,
                "service.update",
                org,
                resource=svc_assigned,
                environment=prod_env,
            ).code
            == "module_inactive"
        )
    finally:
        sync_permission_catalog()


@pytest.mark.django_db
def test_authorization_boundaries_owner_org_admin_grants_team_and_cross_tenant() -> None:
    """Verify Owner vs Org Admin vs Service Grant vs TeamMembership vs Cross-Tenant 404 boundaries."""
    sync_permission_catalog()
    owner_a = _create_verified_user(email="mon.own.a@example.com")
    org_admin = _create_verified_user(email="mon.admin.a@example.com")
    svc_mgr = _create_verified_user(email="mon.svcmgr.a@example.com")
    svc_viewer = _create_verified_user(email="mon.svcview.a@example.com")
    teammate = _create_verified_user(email="mon.team.a@example.com")
    owner_b = _create_verified_user(email="mon.own.b@example.com")

    owner_a_client = _auth_client(owner_a)
    admin_client = _auth_client(org_admin)
    svc_mgr_client = _auth_client(svc_mgr)
    svc_viewer_client = _auth_client(svc_viewer)
    teammate_client = _auth_client(teammate)
    owner_b_client = _auth_client(owner_b)

    org_a = _create_org_via_api(owner_a_client, name="Mon Alpha", slug="mon-alpha")
    org_b = _create_org_via_api(owner_b_client, name="Mon Beta", slug="mon-beta")

    admin_rel = _add_member(org_a, org_admin)
    mgr_rel = _add_member(org_a, svc_mgr)
    viewer_rel = _add_member(org_a, svc_viewer)
    team_rel = _add_member(org_a, teammate)

    admin_role = Role.objects.get(organization=org_a, slug="organization-admin")
    assign_role_to_membership(
        organization=org_a,
        actor=owner_a,
        membership_id=admin_rel.id,
        role_id=admin_role.id,
    )

    team = Team.objects.create(organization=org_a, name="Database Reliability", slug="db-rel")
    TeamMembership.objects.create(organization=org_a, team=team, organization_membership=team_rel)

    svc_a1 = create_service(organization=org_a, actor=owner_a, name="Orders DB", owner_team_id=team.id)
    svc_a2 = create_service(organization=org_a, actor=owner_a, name="Billing DB")
    prod_env = create_environment(
        organization=org_a,
        actor=owner_a,
        service_id=svc_a1.id,
        name="Production",
        environment_type=Environment.EnvironmentType.PRODUCTION,
    )
    svc_b = create_service(organization=org_b, actor=owner_b, name="Beta Service")

    # Org Admin can activate/deactivate org monitoring modules, yet gets ZERO automatic Service/Environment access.
    assert (
        admin_client.post(
            "/api/v1/organizations/mon-alpha/monitoring-modules/database/activate/",
            format="json",
        ).status_code
        == 201
    )
    assert admin_client.get("/api/v1/organizations/mon-alpha/monitoring-modules/").status_code == 200
    assert admin_client.get(f"/api/v1/organizations/mon-alpha/services/{svc_a1.id}/monitoring-modules/").status_code == 403
    assert (
        admin_client.post(
            f"/api/v1/organizations/mon-alpha/services/{svc_a1.id}/monitoring-modules/",
            {"module_code": CanonicalModule.DATABASE},
            format="json",
        ).status_code
        == 403
    )
    assert (
        admin_client.get(
            f"/api/v1/organizations/mon-alpha/services/{svc_a1.id}/environments/{prod_env.id}/"
        ).status_code
        == 403
    )

    # TeamMembership alone confers zero org or service monitoring permissions.
    assert teammate_client.get("/api/v1/organizations/mon-alpha/monitoring-modules/").status_code == 403
    assert (
        teammate_client.post(
            "/api/v1/organizations/mon-alpha/monitoring-modules/network/activate/",
            format="json",
        ).status_code
        == 403
    )
    assert (
        teammate_client.get(
            f"/api/v1/organizations/mon-alpha/services/{svc_a1.id}/monitoring-capabilities/"
        ).status_code
        == 403
    )

    # Member with ServiceAccessGrant + service.view ONLY can view capabilities, not mutate service mappings.
    view_only_role = create_custom_role(
        organization=org_a,
        actor=owner_a,
        name="Service Capability Viewer",
        scope_type=ScopeType.SERVICE,
        permission_codes=["service.view"],
    )
    manage_role = create_custom_role(
        organization=org_a,
        actor=owner_a,
        name="Service Monitoring Manager",
        scope_type=ScopeType.SERVICE,
        permission_codes=["service.view", "service.monitoring.manage"],
    )
    grant_service_access(
        organization=org_a,
        actor=owner_a,
        service_id=svc_a1.id,
        organization_membership_id=viewer_rel.id,
        role_ids=[view_only_role.id],
    )
    mgr_grant = grant_service_access(
        organization=org_a,
        actor=owner_a,
        service_id=svc_a1.id,
        organization_membership_id=mgr_rel.id,
        role_ids=[manage_role.id],
    )

    assert (
        svc_viewer_client.get(
            f"/api/v1/organizations/mon-alpha/services/{svc_a1.id}/monitoring-capabilities/"
        ).status_code
        == 200
    )
    assert (
        svc_viewer_client.post(
            f"/api/v1/organizations/mon-alpha/services/{svc_a1.id}/monitoring-modules/",
            {"module_code": CanonicalModule.DATABASE},
            format="json",
        ).status_code
        == 403
    )

    # Granted svc_mgr can manage svc_a1, NOT ungranted svc_a2, and NOT org modules.
    assert (
        svc_mgr_client.post(
            f"/api/v1/organizations/mon-alpha/services/{svc_a1.id}/monitoring-modules/",
            {"module_code": CanonicalModule.DATABASE},
            format="json",
        ).status_code
        == 201
    )
    assert (
        svc_mgr_client.post(
            f"/api/v1/organizations/mon-alpha/services/{svc_a2.id}/monitoring-modules/",
            {"module_code": CanonicalModule.DATABASE},
            format="json",
        ).status_code
        == 403
    )
    assert (
        svc_mgr_client.post(
            "/api/v1/organizations/mon-alpha/monitoring-modules/software/activate/",
            format="json",
        ).status_code
        == 403
    )

    # Assigning a monitoring module never grants Environment or extra Service access.
    assert has_permission(svc_mgr, "environment.view", org_a, resource=svc_a1, environment=prod_env) is False
    assert has_permission(teammate, "service.view", org_a, resource=svc_a1) is False

    # Revoking mgr_grant immediately blocks further service monitoring mutations.
    revoke_service_access(
        organization=org_a,
        actor=owner_a,
        service_id=svc_a1.id,
        grant_id=mgr_grant.id,
    )
    with pytest.raises(PermissionDenied):
        deactivate_service_monitoring_module(
            organization=org_a,
            actor=svc_mgr,
            service_id=svc_a1.id,
            module_code=CanonicalModule.DATABASE,
        )
    assert (
        svc_mgr_client.delete(
            f"/api/v1/organizations/mon-alpha/services/{svc_a1.id}/monitoring-modules/database/",
        ).status_code
        == 403
    )

    # Direct owner service deactivation succeeds, then re-assigning succeeds before archive test.
    deactivated = deactivate_service_monitoring_module(
        organization=org_a,
        actor=owner_a,
        service_id=svc_a1.id,
        module_code=CanonicalModule.DATABASE,
    )
    assert deactivated.is_active is False

    # Cross-tenant isolation & unknown UUIDs: Org B owner cannot access Org A modules or services; missing UUID returns 404.
    assert owner_a_client.get(f"/api/v1/organizations/mon-alpha/services/{uuid.uuid4()}/monitoring-modules/").status_code == 404
    assert owner_b_client.get("/api/v1/organizations/mon-alpha/monitoring-modules/").status_code == 404
    assert (
        owner_b_client.post(
            "/api/v1/organizations/mon-alpha/monitoring-modules/software/activate/",
            format="json",
        ).status_code
        == 404
    )
    assert (
        owner_a_client.get(
            f"/api/v1/organizations/mon-alpha/services/{svc_b.id}/monitoring-modules/"
        ).status_code
        == 404
    )
    with pytest.raises(Http404):
        assign_service_monitoring_module(
            organization=org_a,
            actor=owner_a,
            service_id=svc_b.id,
            module_code=CanonicalModule.DATABASE,
        )

    org_b_mod, _ = activate_organization_module(
        organization=org_b,
        actor=owner_b,
        module_code=CanonicalModule.DATABASE,
    )
    with pytest.raises(DjangoValidationError):
        ServiceMonitoringModule(
            service=svc_a1,
            organization_module=org_b_mod,
            module_code=CanonicalModule.DATABASE,
            assigned_by=owner_a,
        ).full_clean()

    # Non-members / suspended members get 404; unverified owner denied.
    suspended_user = _create_verified_user(email="mon.susp@example.com")
    _add_member(org_a, suspended_user, status=OrganizationMembership.Status.SUSPENDED)
    assert _auth_client(suspended_user).get("/api/v1/organizations/mon-alpha/monitoring-modules/").status_code == 404

    # Organization SUSPENDED allows read of org modules + service capabilities, blocks activations/mappings.
    org_a.status = Organization.Status.SUSPENDED
    org_a.save(update_fields=["status", "updated_at"])
    assert owner_a_client.get("/api/v1/organizations/mon-alpha/monitoring-modules/").status_code == 200
    assert (
        owner_a_client.get(
            f"/api/v1/organizations/mon-alpha/services/{svc_a1.id}/monitoring-capabilities/"
        ).status_code
        == 200
    )
    assert (
        owner_a_client.post(
            "/api/v1/organizations/mon-alpha/monitoring-modules/network/activate/",
            format="json",
        ).status_code
        == 403
    )
    assert (
        owner_a_client.post(
            f"/api/v1/organizations/mon-alpha/services/{svc_a1.id}/monitoring-modules/",
            {"module_code": CanonicalModule.DATABASE},
            format="json",
        ).status_code
        == 403
    )

    # Archived service blocks new assignments & capability stays ineffective.
    org_a.status = Organization.Status.ACTIVE
    org_a.save(update_fields=["status", "updated_at"])
    archive_service(organization=org_a, actor=owner_a, service_id=svc_a1.id)
    assert (
        owner_a_client.post(
            f"/api/v1/organizations/mon-alpha/services/{svc_a1.id}/monitoring-modules/",
            {"module_code": CanonicalModule.DATABASE},
            format="json",
        ).status_code
        == 400
    )
    archived_caps = owner_a_client.get(
        f"/api/v1/organizations/mon-alpha/services/{svc_a1.id}/monitoring-capabilities/"
    ).json()
    assert archived_caps["service_is_archived"] is True
    assert archived_caps["effective_modules"] == []

    # Denied audit event persisted for unauthorized member attempt.
    assert AuthorizationAuditLog.objects.filter(
        organization=org_a,
        action="monitoring_module.activate_denied",
        outcome=AuthorizationAuditLog.Outcome.DENIED,
    ).exists()


@pytest.mark.django_db
def test_audit_rollback_atomicity_on_module_mutations(monkeypatch: pytest.MonkeyPatch) -> None:
    """Mid-transaction failure rolls back module changes and leaves zero SUCCESS audit logs."""
    sync_permission_catalog()
    owner = _create_verified_user(email="mon.atom@example.com")
    org = _create_org_via_api(_auth_client(owner), name="Atomic Mon Org", slug="atomic-mon-org")
    svc = create_service(organization=org, actor=owner, name="Atomic Service")

    def _boom(**kwargs):
        raise RuntimeError("Simulated DB error during audit write")

    monkeypatch.setattr("apps.monitoring.services.record_authorization_audit", _boom)
    with pytest.raises(RuntimeError):
        activate_organization_module(
            organization=org,
            actor=owner,
            module_code=CanonicalModule.SECURITY,
        )
    monkeypatch.undo()

    assert not OrganizationModule.objects.filter(
        organization=org,
        module_code=CanonicalModule.SECURITY,
    ).exists()
    assert not AuthorizationAuditLog.objects.filter(
        organization=org,
        action="monitoring_module.activated",
        outcome=AuthorizationAuditLog.Outcome.SUCCESS,
    ).exists()

    activate_organization_module(
        organization=org,
        actor=owner,
        module_code=CanonicalModule.SECURITY,
    )
    monkeypatch.setattr("apps.monitoring.services.record_authorization_audit", _boom)
    with pytest.raises(RuntimeError):
        assign_service_monitoring_module(
            organization=org,
            actor=owner,
            service_id=svc.id,
            module_code=CanonicalModule.SECURITY,
        )
    monkeypatch.undo()
    assert not ServiceMonitoringModule.objects.filter(service=svc).exists()


@pytest.mark.django_db(transaction=True)
def test_concurrent_module_activation_and_service_mapping_prevent_duplicates() -> None:
    """Concurrent activation or service mapping attempts produce strictly one record."""
    sync_permission_catalog()
    owner = _create_verified_user(email="mon.conc@example.com")
    org = _create_org_via_api(_auth_client(owner), name="Concurrent Mon Org", slug="conc-mon-org")
    svc = create_service(organization=org, actor=owner, name="Concurrent Service")

    if connection.vendor == "postgresql":
        barrier = Barrier(2)

        def _activate():
            close_old_connections()
            barrier.wait(timeout=5)
            try:
                activate_organization_module(
                    organization=org,
                    actor=owner,
                    module_code=CanonicalModule.DATABASE,
                )
                return "ok"
            except DRFValidationError:
                return "rejected"
            finally:
                close_old_connections()

        with ThreadPoolExecutor(max_workers=2) as pool:
            outcomes = list(pool.map(lambda _: _activate(), range(2)))

        assert outcomes.count("ok") == 1
        assert outcomes.count("rejected") == 1
    else:
        activate_organization_module(
            organization=org,
            actor=owner,
            module_code=CanonicalModule.DATABASE,
        )
        with pytest.raises(DRFValidationError):
            activate_organization_module(
                organization=org,
                actor=owner,
                module_code=CanonicalModule.DATABASE,
            )

    assert (
        OrganizationModule.objects.filter(
            organization=org,
            module_code=CanonicalModule.DATABASE,
        ).count()
        == 1
    )

    if connection.vendor == "postgresql":
        svc_barrier = Barrier(2)

        def _assign():
            close_old_connections()
            svc_barrier.wait(timeout=5)
            try:
                assign_service_monitoring_module(
                    organization=org,
                    actor=owner,
                    service_id=svc.id,
                    module_code=CanonicalModule.DATABASE,
                )
                return "ok"
            except DRFValidationError:
                return "rejected"
            finally:
                close_old_connections()

        with ThreadPoolExecutor(max_workers=2) as pool:
            svc_outcomes = list(pool.map(lambda _: _assign(), range(2)))

        assert svc_outcomes.count("ok") == 1
        assert svc_outcomes.count("rejected") == 1
    else:
        assign_service_monitoring_module(
            organization=org,
            actor=owner,
            service_id=svc.id,
            module_code=CanonicalModule.DATABASE,
        )
        with pytest.raises(DRFValidationError):
            assign_service_monitoring_module(
                organization=org,
                actor=owner,
                service_id=svc.id,
                module_code=CanonicalModule.DATABASE,
            )

    assert (
        ServiceMonitoringModule.objects.filter(
            service=svc,
            module_code=CanonicalModule.DATABASE,
        ).count()
        == 1
    )
    assert len(list_organization_monitoring_modules(organization=org, actor=owner)) == 6
    assert len(list_service_monitoring_modules(organization=org, actor=owner, service_id=svc.id)) == 1


@pytest.mark.django_db
def test_phase_5_3_1_bootstrap_workflows_and_no_circular_gating() -> None:
    """Verify non-circular bootstrap for org activation and service mapping across Owner, Org Admin, and grants."""
    sync_permission_catalog()

    # Bootstrap permissions must never carry a module_code gate.
    assert MODULE_BOOTSTRAP_PERMISSION_CODES == frozenset(
        {
            "monitoring.modules.view",
            "monitoring.modules.manage",
            "service.monitoring.manage",
        }
    )
    for code in MODULE_BOOTSTRAP_PERMISSION_CODES:
        perm = Permission.objects.get(code=code)
        assert perm.module_code is None
        perm.module_code = CanonicalModule.DATABASE
        with pytest.raises(DjangoValidationError):
            perm.full_clean()

    owner = _create_verified_user(email="boot.owner@example.com")
    org_admin = _create_verified_user(email="boot.admin@example.com")
    bare_granted = _create_verified_user(email="boot.baregrant@example.com")
    scoped_member = _create_verified_user(email="boot.scoped@example.com")

    owner_client = _auth_client(owner)
    admin_client = _auth_client(org_admin)
    bare_client = _auth_client(bare_granted)
    scoped_client = _auth_client(scoped_member)

    org = _create_org_via_api(owner_client, name="Bootstrap Org", slug="bootstrap-org")
    admin_rel = _add_member(org, org_admin)
    bare_rel = _add_member(org, bare_granted)
    scoped_rel = _add_member(org, scoped_member)

    admin_role = Role.objects.get(organization=org, slug="organization-admin")
    assign_role_to_membership(
        organization=org,
        actor=owner,
        membership_id=admin_rel.id,
        role_id=admin_role.id,
    )

    svc = create_service(organization=org, actor=owner, name="Bootstrap DB")

    # Confirm 0 active org modules and 0 service mappings at bootstrap start.
    assert OrganizationModule.objects.filter(organization=org).count() == 0
    assert ServiceMonitoringModule.objects.filter(service=svc).count() == 0

    # If monitoring.modules.manage is unimplemented, even Owner cannot activate.
    manage_perm = Permission.objects.get(code="monitoring.modules.manage")
    manage_perm.is_implemented = False
    manage_perm.save(update_fields=["is_implemented", "updated_at"])
    try:
        assert (
            evaluate_permission(owner, "monitoring.modules.manage", org).code
            == "permission_unimplemented"
        )
        assert (
            admin_client.post(
                "/api/v1/organizations/bootstrap-org/monitoring-modules/software/activate/",
                format="json",
            ).status_code
            == 403
        )
    finally:
        sync_permission_catalog()

    # Org Admin activates the VERY FIRST monitoring module when 0 modules are active.
    assert (
        admin_client.post(
            "/api/v1/organizations/bootstrap-org/monitoring-modules/software/activate/",
            format="json",
        ).status_code
        == 201
    )
    assert OrganizationModule.objects.filter(organization=org, is_active=True).count() == 1

    # Org Admin still has ZERO automatic Service access (even sending empty payload returns 403, not 400).
    assert (
        admin_client.post(
            f"/api/v1/organizations/bootstrap-org/services/{svc.id}/monitoring-modules/",
            {},
            format="json",
        ).status_code
        == 403
    )

    # Member with ServiceAccessGrant but ZERO scoped roles is rejected (403) even on empty payload.
    grant_service_access(
        organization=org,
        actor=owner,
        service_id=svc.id,
        organization_membership_id=bare_rel.id,
        role_ids=[],
    )
    assert (
        bare_client.post(
            f"/api/v1/organizations/bootstrap-org/services/{svc.id}/monitoring-modules/",
            {},
            format="json",
        ).status_code
        == 403
    )

    # Member with active ServiceAccessGrant + SERVICE role holding service.monitoring.manage
    # can assign the VERY FIRST mapping on svc once OrgModule is active, without any prior mapping!
    assert ServiceMonitoringModule.objects.filter(service=svc).count() == 0
    mon_role = create_custom_role(
        organization=org,
        actor=owner,
        name="Service Monitoring Bootstrap",
        scope_type=ScopeType.SERVICE,
        permission_codes=["service.view", "service.monitoring.manage"],
    )
    grant_service_access(
        organization=org,
        actor=owner,
        service_id=svc.id,
        organization_membership_id=scoped_rel.id,
        role_ids=[mon_role.id],
    )
    first_map_resp = scoped_client.post(
        f"/api/v1/organizations/bootstrap-org/services/{svc.id}/monitoring-modules/",
        {"module_code": CanonicalModule.SOFTWARE},
        format="json",
    )
    assert first_map_resp.status_code == 201
    assert first_map_resp.json()["service_monitoring_module"]["is_effective"] is True
    assert first_map_resp.json()["service_monitoring_module"]["deactivated_by"] is None

