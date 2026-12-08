"""Comprehensive tests for Service Dependency Mapping & Impact Analysis."""

from __future__ import annotations

import hashlib
from datetime import timedelta

import pytest
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError as DjangoValidationError
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.models import User as AccountUser
from apps.accounts.tokens import issue_token_pair_for_user
from apps.incidents.services import create_incident
from apps.organizations.models import Organization, OrganizationMembership
from apps.rbac.catalog import CanonicalModule, ScopeType
from apps.rbac.resource_grant_services import grant_service_access
from apps.rbac.services import (
    create_custom_role,
    sync_permission_catalog,
)
from apps.services.models import (
    Environment,
    Service,
    ServiceDependency,
    ServiceDependencyHistory,
)
from apps.services.services import create_environment, create_service
from apps.slos.models import ServiceLevelObjective
from apps.slos.services import create_slo
from apps.telemetry.models import (
    IngestionCredential,
    LogEvent,
    RawTelemetryRecord,
    generate_credential_key_id,
    generate_credential_secret,
    hash_credential_secret,
)

User = get_user_model()


def _create_verified_user(*, email: str, password: str = "DepPass!2026") -> AccountUser:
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


def _create_credential(
    *,
    org: Organization,
    service: Service,
    env: Environment,
    actor: AccountUser,
) -> IngestionCredential:
    return IngestionCredential.objects.create(
        organization=org,
        service=service,
        environment=env,
        name=f"cred-{service.slug}-{env.slug}",
        key_id=generate_credential_key_id(),
        secret_hash=hash_credential_secret(generate_credential_secret()),
        created_by=actor,
    )


def _seed_log_event(
    *,
    org: Organization,
    service: Service,
    env: Environment,
    cred: IngestionCredential,
    source_event_id: str,
    severity: str = LogEvent.Severity.INFO,
    attributes: dict | None = None,
) -> LogEvent:
    raw = RawTelemetryRecord.objects.create(
        organization=org,
        credential=cred,
        service=service,
        environment=env,
        payload_bytes=64,
        payload={"event_type": "request.completed"},
        payload_hash=hashlib.sha256(f"{source_event_id}-raw".encode()).hexdigest(),
        processing_status=RawTelemetryRecord.ProcessingStatus.PROCESSED,
    )
    now = timezone.now() - timedelta(minutes=5)
    return LogEvent.objects.create(
        organization=org,
        service=service,
        environment=env,
        raw_record=raw,
        monitoring_module=CanonicalModule.SOFTWARE,
        source_event_id=source_event_id,
        source="otel-collector",
        event_type="request.completed",
        severity=severity,
        message="Handled dependency call",
        occurred_at=now,
        received_at=now,
        attributes=attributes or {},
        fingerprint=hashlib.sha256(f"{source_event_id}-fp".encode()).hexdigest(),
    )


@pytest.mark.django_db
def test_dependency_model_constraints_and_history_immutability() -> None:
    """Reject self-edges, secret metadata keys, manual fake evidence, and protect history records."""
    sync_permission_catalog()
    owner = _create_verified_user(email="dep.model.owner@example.com")
    client = _auth_client(owner)
    org = _create_org(client, name="Dep Model Org", slug="dep-model-org")
    svc_a = create_service(organization=org, actor=owner, name="API Edge")
    svc_b = create_service(organization=org, actor=owner, name="Core Ledger")

    with pytest.raises(DjangoValidationError):
        ServiceDependency.objects.create(
            source_service=svc_a,
            target_service=svc_a,
            created_by=owner,
        )

    with pytest.raises(DjangoValidationError):
        ServiceDependency.objects.create(
            source_service=svc_a,
            target_service=svc_b,
            metadata={"api_token": "plain-secret"},
            created_by=owner,
        )

    with pytest.raises(DjangoValidationError):
        ServiceDependency.objects.create(
            source_service=svc_a,
            target_service=svc_b,
            source_mode=ServiceDependency.SourceMode.MANUAL,
            observed_confidence=0.95,
            created_by=owner,
        )

    dep = ServiceDependency.objects.create(
        source_service=svc_a,
        target_service=svc_b,
        dependency_type=ServiceDependency.DependencyType.HARD,
        protocol=ServiceDependency.Protocol.GRPC,
        created_by=owner,
    )
    hist = ServiceDependencyHistory.objects.create(
        organization=org,
        dependency=dep,
        dependency_uuid=dep.id,
        source_service=svc_a,
        target_service=svc_b,
        action=ServiceDependencyHistory.Action.CREATED,
        actor=owner,
        summary="Created edge",
    )

    with pytest.raises(DjangoValidationError):
        hist.summary = "Mutated"
        hist.save()

    with pytest.raises(DjangoValidationError):
        hist.delete()


@pytest.mark.django_db
def test_dependency_lifecycle_cycles_activation_archival_and_history_api() -> None:
    """Verify CRUD, cycle rejection, activation/deactivation, archival unblocking, and history."""
    sync_permission_catalog()
    owner = _create_verified_user(email="dep.cycle.owner@example.com")
    client = _auth_client(owner)
    org = _create_org(client, name="Cycle Org", slug="cycle-org")

    svc_web = create_service(organization=org, actor=owner, name="Web Frontend")
    svc_api = create_service(organization=org, actor=owner, name="Checkout API")
    svc_pay = create_service(organization=org, actor=owner, name="Payment Gateway")

    # Web -> API -> Pay
    r1 = client.post(
        "/api/v1/organizations/cycle-org/dependencies/",
        {
            "source_service_id": str(svc_web.id),
            "target_service_id": str(svc_api.id),
            "dependency_type": "hard",
            "protocol": "https",
            "metadata": {"timeout_ms": 2000},
        },
        format="json",
    )
    assert r1.status_code == 201
    dep1_id = r1.json()["dependency"]["id"]

    r2 = client.post(
        "/api/v1/organizations/cycle-org/dependencies/",
        {
            "source_service_id": str(svc_api.id),
            "target_service_id": str(svc_pay.id),
            "dependency_type": "hard",
            "protocol": "grpc",
        },
        format="json",
    )
    assert r2.status_code == 201
    dep2_id = r2.json()["dependency"]["id"]

    # Pay -> Web would form 3-node cycle
    r_cycle = client.post(
        "/api/v1/organizations/cycle-org/dependencies/",
        {
            "source_service_id": str(svc_pay.id),
            "target_service_id": str(svc_web.id),
            "dependency_type": "soft",
        },
        format="json",
    )
    assert r_cycle.status_code == 400

    # Deactivate and reactivate dep1
    patch_deact = client.patch(
        f"/api/v1/organizations/cycle-org/dependencies/{dep1_id}/",
        {"status": "inactive", "protocol": "http", "metadata": {"timeout_ms": 3000}},
        format="json",
    )
    assert patch_deact.status_code == 200
    assert patch_deact.json()["dependency"]["status"] == "inactive"
    assert patch_deact.json()["dependency"]["protocol"] == "http"

    patch_act = client.patch(
        f"/api/v1/organizations/cycle-org/dependencies/{dep1_id}/",
        {"status": "active"},
        format="json",
    )
    assert patch_act.status_code == 200
    assert patch_act.json()["dependency"]["status"] == "active"

    # Archive dep2 -> Pay -> Web is now unblocked and archived dep2 is immutable
    arch = client.post(f"/api/v1/organizations/cycle-org/dependencies/{dep2_id}/archive/")
    assert arch.status_code == 200
    assert arch.json()["dependency"]["status"] == "archived"

    mut_arch = client.patch(
        f"/api/v1/organizations/cycle-org/dependencies/{dep2_id}/",
        {"description": "Should fail"},
        format="json",
    )
    assert mut_arch.status_code == 400

    r_unblocked = client.post(
        "/api/v1/organizations/cycle-org/dependencies/",
        {
            "source_service_id": str(svc_pay.id),
            "target_service_id": str(svc_web.id),
            "dependency_type": "async",
            "protocol": "kafka",
        },
        format="json",
    )
    assert r_unblocked.status_code == 201

    hist_resp = client.get(f"/api/v1/organizations/cycle-org/dependencies/{dep1_id}/history/")
    assert hist_resp.status_code == 200
    actions = [entry["action"] for entry in hist_resp.json()["results"]]
    assert "activated" in actions
    assert "deactivated" in actions
    assert "created" in actions


@pytest.mark.django_db
def test_honest_observed_dependency_discovery_and_manual_preservation() -> None:
    """Zero/insufficient telemetry produces no observed edges; verified evidence promotes safely without overwriting manual edges."""
    sync_permission_catalog()
    owner = _create_verified_user(email="obs.owner@example.com")
    client = _auth_client(owner)
    org = _create_org(client, name="Observed Org", slug="observed-org")

    svc_checkout = create_service(organization=org, actor=owner, name="Checkout Service")
    svc_auth = create_service(organization=org, actor=owner, name="Auth Service")
    svc_billing = create_service(organization=org, actor=owner, name="Billing Service")
    env_prod = create_environment(
        organization=org,
        actor=owner,
        service_id=svc_checkout.id,
        name="Production",
        environment_type=Environment.EnvironmentType.PRODUCTION,
    )
    cred = _create_credential(org=org, service=svc_checkout, env=env_prod, actor=owner)

    # 1. Zero telemetry -> zero candidates
    empty_scan = client.get("/api/v1/organizations/observed-org/dependencies/observed/")
    assert empty_scan.status_code == 200
    assert empty_scan.json()["telemetry_events_scanned"] == 0
    assert empty_scan.json()["candidates"] == []

    # 2. Insufficient evidence (only 1 event referencing auth-service) + sufficient evidence (3 events referencing billing-service)
    _seed_log_event(
        org=org,
        service=svc_checkout,
        env=env_prod,
        cred=cred,
        source_event_id="evt-auth-1",
        attributes={"peer.service": svc_auth.slug, "rpc.system": "grpc"},
    )
    for idx in range(3):
        _seed_log_event(
            org=org,
            service=svc_checkout,
            env=env_prod,
            cred=cred,
            source_event_id=f"evt-bill-{idx}",
            attributes={"peer.service": svc_billing.slug, "http.scheme": "https"},
        )

    scan = client.get("/api/v1/organizations/observed-org/dependencies/observed/?min_evidence_count=3")
    assert scan.status_code == 200
    scan_data = scan.json()
    assert len(scan_data["candidates"]) == 1
    assert scan_data["candidates"][0]["target_service_id"] == str(svc_billing.id)
    assert scan_data["candidates"][0]["inferred_protocol"] == "https"
    assert len(scan_data["insufficient_evidence"]) == 1
    assert scan_data["insufficient_evidence"][0]["target_service_id"] == str(svc_auth.id)

    # Reject attempting to force-promote insufficient-evidence pair
    bad_sync = client.post(
        "/api/v1/organizations/observed-org/dependencies/observed/",
        {
            "min_evidence_count": 3,
            "pairs": [
                {
                    "source_service_id": str(svc_checkout.id),
                    "target_service_id": str(svc_auth.id),
                }
            ],
        },
        format="json",
    )
    assert bad_sync.status_code == 400

    # Create manual dependency checkout -> billing first, verify observed sync preserves manual source_mode
    manual_resp = client.post(
        "/api/v1/organizations/observed-org/dependencies/",
        {
            "source_service_id": str(svc_checkout.id),
            "target_service_id": str(svc_billing.id),
            "dependency_type": "soft",
            "protocol": "http",
        },
        format="json",
    )
    assert manual_resp.status_code == 201
    manual_id = manual_resp.json()["dependency"]["id"]

    # Add 3 events for checkout -> auth so it qualifies as observed
    for idx in range(2, 4):
        _seed_log_event(
            org=org,
            service=svc_checkout,
            env=env_prod,
            cred=cred,
            source_event_id=f"evt-auth-{idx}",
            attributes={"peer.service": svc_auth.slug, "rpc.system": "grpc"},
        )

    sync_resp = client.post(
        "/api/v1/organizations/observed-org/dependencies/observed/",
        {"lookback_days": 7, "min_evidence_count": 3},
        format="json",
    )
    assert sync_resp.status_code == 200
    sync_data = sync_resp.json()
    assert len(sync_data["created"]) == 1
    assert sync_data["created"][0]["target_service"] == str(svc_auth.id)
    assert sync_data["created"][0]["source_mode"] == "observed"
    assert sync_data["created"][0]["protocol"] == "grpc"
    assert len(sync_data["skipped_manual"]) == 1
    assert ServiceDependency.objects.get(pk=manual_id).source_mode == ServiceDependency.SourceMode.MANUAL


@pytest.mark.django_db
def test_impact_analysis_honest_health_and_incident_slo_integration() -> None:
    """Upstream incident exposes downstream direct/inferred risk & SLOs without faking downstream health as degraded."""
    sync_permission_catalog()
    owner = _create_verified_user(email="impact.owner@example.com")
    client = _auth_client(owner)
    org = _create_org(client, name="Impact Org", slug="impact-org")

    # Chain: Portal -> Checkout -> Payment -> LedgerDB
    svc_portal = create_service(organization=org, actor=owner, name="Web Portal")
    svc_checkout = create_service(organization=org, actor=owner, name="Checkout API")
    svc_payment = create_service(organization=org, actor=owner, name="Payment Gateway")
    svc_ledger = create_service(organization=org, actor=owner, name="Ledger DB")

    for src, tgt in [(svc_portal, svc_checkout), (svc_checkout, svc_payment), (svc_payment, svc_ledger)]:
        res = client.post(
            "/api/v1/organizations/impact-org/dependencies/",
            {
                "source_service_id": str(src.id),
                "target_service_id": str(tgt.id),
                "dependency_type": "hard",
                "protocol": "grpc",
            },
            format="json",
        )
        assert res.status_code == 201

    env_pay = create_environment(
        organization=org,
        actor=owner,
        service_id=svc_payment.id,
        name="Production",
        environment_type=Environment.EnvironmentType.PRODUCTION,
    )
    env_chk = create_environment(
        organization=org,
        actor=owner,
        service_id=svc_checkout.id,
        name="Production",
        environment_type=Environment.EnvironmentType.PRODUCTION,
    )
    # Give Checkout healthy telemetry, leave Portal with NO monitoring data (must report unknown!)
    cred_chk = _create_credential(org=org, service=svc_checkout, env=env_chk, actor=owner)
    _seed_log_event(
        org=org,
        service=svc_checkout,
        env=env_chk,
        cred=cred_chk,
        source_event_id="chk-ok-1",
    )

    # Active critical incident on Payment Gateway
    inc = create_incident(
        organization=org,
        actor=owner,
        service_id=svc_payment.id,
        environment_id=env_pay.id,
        title="Payment Gateway Timeout Spike",
        severity=LogEvent.Severity.CRITICAL,
    )

    # SLO on Checkout API (downstream)
    slo_bundle = create_slo(
        organization=org,
        actor=owner,
        service_id=svc_checkout.id,
        environment_id=env_chk.id,
        name="Checkout Availability",
        sli_type=ServiceLevelObjective.SLIType.AVAILABILITY,
        target_pct=99.9,
        window_days=30,
    )
    slo_id = slo_bundle["slo"].id

    # Topology reflects honest health
    topo = client.get("/api/v1/organizations/impact-org/dependencies/topology/")
    assert topo.status_code == 200
    nodes_by_id = {n["service_id"]: n for n in topo.json()["nodes"]}
    assert nodes_by_id[str(svc_payment.id)]["health_status"] == "degraded"
    assert nodes_by_id[str(svc_checkout.id)]["health_status"] == "healthy"
    assert nodes_by_id[str(svc_portal.id)]["health_status"] == "unknown"
    assert nodes_by_id[str(svc_portal.id)]["has_monitoring_data"] is False

    # Impact analysis on Payment Gateway
    imp_resp = client.get(
        f"/api/v1/organizations/impact-org/dependencies/impact-analysis/?incident_id={inc.id}"
    )
    assert imp_resp.status_code == 200
    imp = imp_resp.json()
    assert imp["target_service"]["observed_health_status"] == "degraded"
    assert [d["service_id"] for d in imp["direct_dependents"]] == [str(svc_checkout.id)]
    assert imp["direct_dependents"][0]["observed_health_status"] == "healthy"
    assert imp["direct_dependents"][0]["confirmed_degraded"] is False

    assert [d["service_id"] for d in imp["inferred_potential_downstream"]] == [str(svc_portal.id)]
    assert imp["inferred_potential_downstream"][0]["impact_classification"] == "inferred_potential"
    assert imp["inferred_potential_downstream"][0]["observed_health_status"] == "unknown"

    assert [u["service_id"] for u in imp["upstream_dependencies"]] == [str(svc_ledger.id)]
    assert len(imp["related_incidents"]) == 1
    assert imp["associated_slos"][0]["id"] == str(slo_id)
    assert imp["associated_slos"][0]["potentially_at_risk"] is True

    # Incident evidence includes dependency_impact
    ev_resp = client.get(f"/api/v1/organizations/impact-org/incidents/{inc.id}/evidence/")
    assert ev_resp.status_code == 200
    assert ev_resp.json()["service_health"]["dependency_impact"]["summary"]["direct_dependent_count"] == 1

    # SLO detail includes degraded upstream context
    slo_resp = client.get(f"/api/v1/organizations/impact-org/slos/{slo_id}/")
    assert slo_resp.status_code == 200
    assert slo_resp.json()["dependency_context"]["summary"]["degraded_upstream_count"] == 1


@pytest.mark.django_db
def test_dependency_rbac_tenancy_and_suspended_org_enforcement() -> None:
    """Enforce dependency.* RBAC, dual-endpoint grants, suspended org read-only, and cross-org 404 isolation."""
    sync_permission_catalog()
    owner = _create_verified_user(email="dep.rbac.owner@example.com")
    viewer = _create_verified_user(email="dep.rbac.viewer@example.com")
    outsider = _create_verified_user(email="dep.rbac.outsider@example.com")

    owner_client = _auth_client(owner)
    viewer_client = _auth_client(viewer)
    outsider_client = _auth_client(outsider)

    org = _create_org(owner_client, name="RBAC Dep Org", slug="rbac-dep-org")
    _create_org(outsider_client, name="Other Dep Org", slug="other-dep-org")
    viewer_mem = _add_member(org, viewer)

    svc_a = create_service(organization=org, actor=owner, name="Public API")
    svc_b = create_service(organization=org, actor=owner, name="Orders DB")
    svc_secret = create_service(organization=org, actor=owner, name="Secret Vault")

    dep_visible = ServiceDependency.objects.create(
        source_service=svc_a, target_service=svc_b, created_by=owner
    )
    dep_hidden = ServiceDependency.objects.create(
        source_service=svc_a, target_service=svc_secret, created_by=owner
    )

    readonly_role = create_custom_role(
        organization=org,
        actor=owner,
        name="Dependency Analyst",
        scope_type=ScopeType.SERVICE,
        permission_codes=["dependency.view", "dependency.analyze"],
    )
    grant_service_access(
        organization=org,
        actor=owner,
        service_id=svc_a.id,
        organization_membership_id=viewer_mem.id,
        role_ids=[readonly_role.id],
    )
    grant_service_access(
        organization=org,
        actor=owner,
        service_id=svc_b.id,
        organization_membership_id=viewer_mem.id,
        role_ids=[readonly_role.id],
    )

    # Viewer sees dep_visible ONLY, never dep_hidden
    list_resp = viewer_client.get("/api/v1/organizations/rbac-dep-org/dependencies/")
    assert list_resp.status_code == 200
    assert [d["id"] for d in list_resp.json()["results"]] == [str(dep_visible.id)]

    # Direct access to dep_hidden denied (403)
    assert (
        viewer_client.get(
            f"/api/v1/organizations/rbac-dep-org/dependencies/{dep_hidden.id}/"
        ).status_code
        == 403
    )

    # Impact analysis allowed on svc_a (hiding svc_secret), denied on svc_secret
    imp_a = viewer_client.get(
        f"/api/v1/organizations/rbac-dep-org/dependencies/impact-analysis/?service_id={svc_a.id}"
    )
    assert imp_a.status_code == 200
    assert len(imp_a.json()["upstream_dependencies"]) == 1
    assert imp_a.json()["upstream_dependencies"][0]["service_id"] == str(svc_b.id)
    assert (
        viewer_client.get(
            f"/api/v1/organizations/rbac-dep-org/dependencies/impact-analysis/?service_id={svc_secret.id}"
        ).status_code
        == 403
    )

    # Mutations denied for view/analyze-only role
    assert (
        viewer_client.post(
            "/api/v1/organizations/rbac-dep-org/dependencies/",
            {"source_service_id": str(svc_b.id), "target_service_id": str(svc_a.id)},
            format="json",
        ).status_code
        == 403
    )
    assert (
        viewer_client.post(
            f"/api/v1/organizations/rbac-dep-org/dependencies/{dep_visible.id}/archive/"
        ).status_code
        == 403
    )

    # Cross-org isolation returns 404
    assert (
        outsider_client.get("/api/v1/organizations/rbac-dep-org/dependencies/topology/").status_code
        == 404
    )

    # Suspended org allows reads (dependency.view / dependency.analyze) and blocks mutations
    org.status = Organization.Status.SUSPENDED
    org.save(update_fields=["status", "updated_at"])
    assert (
        owner_client.get("/api/v1/organizations/rbac-dep-org/dependencies/topology/").status_code
        == 200
    )
    assert (
        owner_client.get(
            f"/api/v1/organizations/rbac-dep-org/dependencies/impact-analysis/?service_id={svc_a.id}"
        ).status_code
        == 200
    )
    assert (
        owner_client.post(
            "/api/v1/organizations/rbac-dep-org/dependencies/",
            {"source_service_id": str(svc_b.id), "target_service_id": str(svc_a.id)},
            format="json",
        ).status_code
        == 403
    )
