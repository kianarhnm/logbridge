"""Phase 2 comprehensive tests for Incident Management, Lifecycle, Correlation, RBAC & Isolation.

Covers:
1. Incident creation, validation, cross-service/env mismatches, archived service/env rejection
2. Search, filtering (status, severity, service, environment, module, assignee, since, until), ordering, pagination
3. Strict lifecycle state machine (OPEN -> ACKNOWLEDGED -> INVESTIGATING -> RESOLVED -> CLOSED)
4. Invalid transition rejection, resolution_summary enforcement, CLOSED immutability, PATCH tampering blocked
5. Append-only IncidentTimelineEvent immutability, secret/raw-payload key rejection, hard-delete blocks
6. Assignment validation (org membership, active status, verified email, scope incident.view access, no implicit grants)
7. RBAC, multi-tenancy 404/403 anti-enumeration, restricted Production grants, Org Admin exclusion, team non-grant, suspended org read-only
8. Safe operational evidence & service health context (omits RawTelemetryRecord & restricted Production data)
9. Automated Alert-to-Incident correlation (log + metric alerts, INFO/DEBUG skip, active correlation, cooldown & idempotency, RESOLVED/CLOSED never reopened)
"""

from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier

import pytest
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import close_old_connections
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.models import User as AccountUser
from apps.accounts.tokens import issue_token_pair_for_user
from apps.alerts.models import Alert, AlertRule
from apps.alerts.services import create_alert_rule, evaluate_alerts_for_log_event, resolve_alert
from apps.incidents.models import (
    Incident,
    IncidentAffectedService,
    IncidentAlert,
    IncidentTimelineEvent,
    PostIncidentReview,
)
from apps.integrations.services import create_opentelemetry_integration
from apps.monitoring.services import activate_organization_module, assign_service_monitoring_module
from apps.organizations.models import Organization, OrganizationMembership, Team, TeamMembership
from apps.rbac.catalog import CanonicalModule, ScopeType
from apps.rbac.models import AuthorizationAuditLog, Role
from apps.rbac.resource_grant_services import (
    assign_role_to_environment_grant,
    assign_role_to_service_grant,
    grant_environment_access,
    grant_service_access,
)
from apps.rbac.services import (
    assign_role_to_membership,
    create_custom_role,
    sync_permission_catalog,
)
from apps.services.models import Environment, ServiceDependency
from apps.services.services import (
    archive_environment,
    archive_service,
    create_environment,
    create_service,
)
from apps.telemetry.models import LogEvent, MetricPoint, MetricSeries, RawTelemetryRecord
from apps.telemetry.services import create_ingestion_credential

User = get_user_model()


def _create_verified_user(*, email: str, password: str = "StrongIncPass!2026") -> AccountUser:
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


def _setup_org_stack(*, prefix: str):
    sync_permission_catalog()
    owner = _create_verified_user(email=f"{prefix}.owner@logbridge.dev")
    owner_client = _auth_client(owner)
    org = _create_org_via_api(owner_client, name=f"{prefix.title()} Org", slug=f"{prefix}-org")
    activate_organization_module(
        organization=org,
        actor=owner,
        module_code=CanonicalModule.SOFTWARE,
    )
    svc = create_service(
        organization=org,
        actor=owner,
        name="Checkout API",
        slug="checkout-api",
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
    staging_cred, raw_secret = create_ingestion_credential(
        organization=org,
        actor=owner,
        service_id=svc.id,
        environment_id=staging.id,
        name=f"{prefix}-staging-hook",
    )
    return owner, owner_client, org, svc, staging, prod, f"{staging_cred.key_id}.{raw_secret}"


@pytest.mark.django_db
def test_incident_crud_lifecycle_filtering_and_terminal_immutability() -> None:
    """Manual creation, query filters, strict transitions, resolution_summary, and CLOSED immutability."""
    _, owner_client, org, svc, staging, prod, _ = _setup_org_stack(prefix="inc-life")

    # Create service-level & environment-scoped incidents
    create_resp = owner_client.post(
        f"/api/v1/organizations/{org.slug}/incidents/",
        {
            "service_id": str(svc.id),
            "environment_id": str(staging.id),
            "monitoring_module": CanonicalModule.SOFTWARE,
            "title": "Checkout 502 spike on staging",
            "description": "Upstream gateway timing out under load.",
            "severity": LogEvent.Severity.ERROR,
        },
        format="json",
    )
    assert create_resp.status_code == 201
    inc_data = create_resp.json()["incident"]
    inc_id = inc_data["id"]
    assert inc_data["status"] == Incident.Status.OPEN
    assert inc_data["severity"] == LogEvent.Severity.ERROR
    assert inc_data["service_slug"] == "checkout-api"
    assert inc_data["environment_slug"] == "staging"

    # Second incident (CRITICAL in prod) for filter/ordering checks
    create_prod = owner_client.post(
        f"/api/v1/organizations/{org.slug}/incidents/",
        {
            "service_id": str(svc.id),
            "environment_id": str(prod.id),
            "title": "Database pool exhausted",
            "severity": LogEvent.Severity.CRITICAL,
        },
        format="json",
    )
    assert create_prod.status_code == 201
    prod_inc_id = create_prod.json()["incident"]["id"]

    # Filtering & search & invalid query params
    list_all = owner_client.get(f"/api/v1/organizations/{org.slug}/incidents/")
    assert list_all.status_code == 200
    assert list_all.json()["count"] == 2

    list_search = owner_client.get(
        f"/api/v1/organizations/{org.slug}/incidents/",
        {"search": "502", "severity": "error", "environment_id": str(staging.id)},
    )
    assert list_search.status_code == 200
    assert [row["id"] for row in list_search.json()["results"]] == [inc_id]

    assert (
        owner_client.get(
            f"/api/v1/organizations/{org.slug}/incidents/",
            {"ordering": "invalid_field"},
        ).status_code
        == 400
    )

    # Cannot skip directly from OPEN -> CLOSED
    bad_close = owner_client.post(
        f"/api/v1/organizations/{org.slug}/incidents/{inc_id}/close/",
        {},
        format="json",
    )
    assert bad_close.status_code == 400

    # Metadata PATCH allows title/description without silently accepting status/severity tampering
    patch_resp = owner_client.patch(
        f"/api/v1/organizations/{org.slug}/incidents/{inc_id}/",
        {"title": "Checkout 502 spike on staging (updated)", "status": "closed", "severity": "info"},
        format="json",
    )
    assert patch_resp.status_code == 200
    assert patch_resp.json()["incident"]["title"] == "Checkout 502 spike on staging (updated)"
    assert patch_resp.json()["incident"]["status"] == Incident.Status.OPEN
    assert patch_resp.json()["incident"]["severity"] == LogEvent.Severity.ERROR

    # Severity change endpoint
    sev_resp = owner_client.post(
        f"/api/v1/organizations/{org.slug}/incidents/{inc_id}/severity/",
        {"severity": LogEvent.Severity.CRITICAL, "reason": "Customer checkout blocked"},
        format="json",
    )
    assert sev_resp.status_code == 200
    assert sev_resp.json()["incident"]["severity"] == LogEvent.Severity.CRITICAL

    # Strict lifecycle: OPEN -> ACKNOWLEDGED -> INVESTIGATING -> RESOLVED -> CLOSED
    ack_resp = owner_client.post(
        f"/api/v1/organizations/{org.slug}/incidents/{inc_id}/acknowledge/",
        {"note": "On-call acknowledged"},
        format="json",
    )
    assert ack_resp.status_code == 200
    assert ack_resp.json()["incident"]["status"] == Incident.Status.ACKNOWLEDGED
    assert ack_resp.json()["incident"]["acknowledged_at"] is not None

    inv_resp = owner_client.post(
        f"/api/v1/organizations/{org.slug}/incidents/{inc_id}/investigate/",
        {"note": "Inspecting upstream proxy saturation"},
        format="json",
    )
    assert inv_resp.status_code == 200
    assert inv_resp.json()["incident"]["status"] == Incident.Status.INVESTIGATING
    assert inv_resp.json()["incident"]["investigating_started_at"] is not None

    # Investigation note
    note_resp = owner_client.post(
        f"/api/v1/organizations/{org.slug}/incidents/{inc_id}/notes/",
        {"note": "Identified keepalive exhaustion on worker pool."},
        format="json",
    )
    assert note_resp.status_code == 201
    assert note_resp.json()["timeline_event"]["event_type"] == IncidentTimelineEvent.EventType.NOTE_ADDED

    # Resolve requires non-empty resolution_summary
    empty_res = owner_client.post(
        f"/api/v1/organizations/{org.slug}/incidents/{inc_id}/resolve/",
        {"resolution_summary": "   "},
        format="json",
    )
    assert empty_res.status_code == 400

    res_resp = owner_client.post(
        f"/api/v1/organizations/{org.slug}/incidents/{inc_id}/resolve/",
        {"resolution_summary": "Increased upstream worker pool and tuned keepalive timeout."},
        format="json",
    )
    assert res_resp.status_code == 200
    assert res_resp.json()["incident"]["status"] == Incident.Status.RESOLVED
    assert res_resp.json()["incident"]["resolved_at"] is not None

    # Resolved incident cannot regress to ACKNOWLEDGED or INVESTIGATING
    assert (
        owner_client.post(
            f"/api/v1/organizations/{org.slug}/incidents/{inc_id}/acknowledge/",
            {},
            format="json",
        ).status_code
        == 400
    )

    # Close permanently
    close_resp = owner_client.post(
        f"/api/v1/organizations/{org.slug}/incidents/{inc_id}/close/",
        {"note": "Verified stable for 30m."},
        format="json",
    )
    assert close_resp.status_code == 200
    assert close_resp.json()["incident"]["status"] == Incident.Status.CLOSED
    assert close_resp.json()["incident"]["closed_at"] is not None

    # Closed incident is terminal & immutable
    assert (
        owner_client.patch(
            f"/api/v1/organizations/{org.slug}/incidents/{inc_id}/",
            {"title": "Illegal edit after close"},
            format="json",
        ).status_code
        == 400
    )
    assert (
        owner_client.post(
            f"/api/v1/organizations/{org.slug}/incidents/{inc_id}/notes/",
            {"note": "Illegal note after close"},
            format="json",
        ).status_code
        == 400
    )
    assert (
        owner_client.post(
            f"/api/v1/organizations/{org.slug}/incidents/{inc_id}/severity/",
            {"severity": "warning"},
            format="json",
        ).status_code
        == 400
    )

    # Timeline contains full chronological history
    tl_resp = owner_client.get(f"/api/v1/organizations/{org.slug}/incidents/{inc_id}/timeline/")
    assert tl_resp.status_code == 200
    event_types = [ev["event_type"] for ev in tl_resp.json()["results"]]
    assert event_types == [
        IncidentTimelineEvent.EventType.INCIDENT_CREATED,
        IncidentTimelineEvent.EventType.NOTE_ADDED,
        IncidentTimelineEvent.EventType.SEVERITY_CHANGED,
        IncidentTimelineEvent.EventType.STATUS_CHANGED,
        IncidentTimelineEvent.EventType.STATUS_CHANGED,
        IncidentTimelineEvent.EventType.NOTE_ADDED,
        IncidentTimelineEvent.EventType.RESOLUTION_RECORDED,
        IncidentTimelineEvent.EventType.INCIDENT_CLOSED,
    ]
    assert Incident.objects.filter(organization=org, pk=prod_inc_id).exists()


@pytest.mark.django_db
def test_incident_rbac_restricted_production_grants_and_tenant_isolation() -> None:
    """Enforce Org Admin exclusion without grant, Service/Environment grant gates, team non-grant, suspended org, and 404 anti-enumeration."""
    owner, owner_client, org, svc, staging, prod, _ = _setup_org_stack(prefix="inc-rbac")
    admin_user = _create_verified_user(email="inc.admin@logbridge.dev")
    responder = _create_verified_user(email="inc.responder@logbridge.dev")
    outsider = _create_verified_user(email="inc.outsider@logbridge.dev")

    admin_rel = _add_member(org, admin_user)
    admin_role = Role.objects.get(organization=org, slug="organization-admin")
    assign_role_to_membership(
        organization=org,
        actor=owner,
        membership_id=admin_rel.id,
        role_id=admin_role.id,
    )

    responder_rel = _add_member(org, responder)
    team = Team.objects.create(organization=org, name="SRE Core", slug="sre-core")
    TeamMembership.objects.create(organization=org, team=team, organization_membership=responder_rel)

    staging_inc = owner_client.post(
        f"/api/v1/organizations/{org.slug}/incidents/",
        {"service_id": str(svc.id), "environment_id": str(staging.id), "title": "Staging issue"},
        format="json",
    ).json()["incident"]
    prod_inc = owner_client.post(
        f"/api/v1/organizations/{org.slug}/incidents/",
        {"service_id": str(svc.id), "environment_id": str(prod.id), "title": "Prod restricted outage"},
        format="json",
    ).json()["incident"]

    admin_client = _auth_client(admin_user)
    responder_client = _auth_client(responder)
    outsider_client = _auth_client(outsider)

    # Non-member receives 404 anti-enumeration
    assert outsider_client.get(f"/api/v1/organizations/{org.slug}/incidents/").status_code == 404
    assert (
        outsider_client.get(
            f"/api/v1/organizations/{org.slug}/incidents/{prod_inc['id']}/"
        ).status_code
        == 404
    )

    # Org Admin has NO implicit access to resource-scoped incidents without Service/Environment grant
    assert admin_client.get(f"/api/v1/organizations/{org.slug}/incidents/").status_code == 403
    assert (
        admin_client.get(
            f"/api/v1/organizations/{org.slug}/incidents/{prod_inc['id']}/"
        ).status_code
        == 403
    )

    # TeamMembership alone grants ZERO incident permissions
    assert responder_client.get(f"/api/v1/organizations/{org.slug}/incidents/").status_code == 403

    # Grant Service-scoped responder role (NO Production Environment grant) -> sees Staging ONLY
    svc_inc_role = create_custom_role(
        organization=org,
        actor=owner,
        name="Incident Service Responder",
        scope_type=ScopeType.SERVICE,
        permission_codes=[
            "incident.view",
            "incident.create",
            "incident.acknowledge",
            "incident.timeline.view",
            "incident.timeline.create",
        ],
    )
    svc_grant = grant_service_access(
        organization=org,
        actor=owner,
        organization_membership_id=responder_rel.id,
        service_id=svc.id,
    )
    assign_role_to_service_grant(
        organization=org,
        actor=owner,
        service_id=svc.id,
        grant_id=svc_grant.id,
        role_id=svc_inc_role.id,
    )

    list_resp = responder_client.get(f"/api/v1/organizations/{org.slug}/incidents/")
    assert list_resp.status_code == 200
    assert [row["id"] for row in list_resp.json()["results"]] == [staging_inc["id"]]

    # Restricted Production incident remains 403 even with Service grant
    assert (
        responder_client.get(
            f"/api/v1/organizations/{org.slug}/incidents/{prod_inc['id']}/"
        ).status_code
        == 403
    )
    assert (
        responder_client.post(
            f"/api/v1/organizations/{org.slug}/incidents/{prod_inc['id']}/acknowledge/",
            {},
            format="json",
        ).status_code
        == 403
    )
    assert AuthorizationAuditLog.objects.filter(
        organization=org,
        actor=responder,
        action="incident.acknowledge_denied",
        outcome=AuthorizationAuditLog.Outcome.DENIED,
    ).exists()

    # Grant Production view role -> responder can view Production incident, still cannot resolve without incident.resolve
    prod_view_role = create_custom_role(
        organization=org,
        actor=owner,
        name="Prod Incident Viewer",
        scope_type=ScopeType.ENVIRONMENT,
        permission_codes=["incident.view", "incident.timeline.view"],
    )
    env_grant = grant_environment_access(
        organization=org,
        actor=owner,
        organization_membership_id=responder_rel.id,
        environment_id=prod.id,
    )
    assign_role_to_environment_grant(
        organization=org,
        actor=owner,
        environment_id=prod.id,
        grant_id=env_grant.id,
        role_id=prod_view_role.id,
    )
    assert (
        responder_client.get(
            f"/api/v1/organizations/{org.slug}/incidents/{prod_inc['id']}/"
        ).status_code
        == 200
    )
    assert (
        responder_client.post(
            f"/api/v1/organizations/{org.slug}/incidents/{prod_inc['id']}/resolve/",
            {"resolution_summary": "Unauthorized attempt"},
            format="json",
        ).status_code
        == 403
    )

    # Cross-org tenant check: second org cannot view first org incidents
    owner2 = _create_verified_user(email="inc.org2@logbridge.dev")
    owner2_client = _auth_client(owner2)
    org2 = _create_org_via_api(owner2_client, name="Other Org", slug="other-inc-org")
    assert (
        owner2_client.get(
            f"/api/v1/organizations/{org2.slug}/incidents/{prod_inc['id']}/"
        ).status_code
        == 404
    )

    # Archived service/env rejects new manual incidents
    svc2 = create_service(organization=org, actor=owner, name="Legacy", slug="legacy")
    env2 = create_environment(organization=org, actor=owner, service_id=svc2.id, name="Dev", slug="dev")
    archive_environment(organization=org, actor=owner, service_id=svc2.id, environment_id=env2.id)
    assert (
        owner_client.post(
            f"/api/v1/organizations/{org.slug}/incidents/",
            {"service_id": str(svc2.id), "environment_id": str(env2.id), "title": "Should fail"},
            format="json",
        ).status_code
        == 400
    )
    archive_service(organization=org, actor=owner, service_id=svc2.id)
    assert (
        owner_client.post(
            f"/api/v1/organizations/{org.slug}/incidents/",
            {"service_id": str(svc2.id), "title": "Should fail on archived svc"},
            format="json",
        ).status_code
        == 400
    )

    # Suspended org preserves read-only inspection (incident.view + incident.timeline.view) & blocks mutations
    org.status = Organization.Status.SUSPENDED
    org.save(update_fields=["status", "updated_at"])
    assert (
        owner_client.get(
            f"/api/v1/organizations/{org.slug}/incidents/{staging_inc['id']}/"
        ).status_code
        == 200
    )
    assert (
        owner_client.get(
            f"/api/v1/organizations/{org.slug}/incidents/{staging_inc['id']}/timeline/"
        ).status_code
        == 200
    )
    assert (
        owner_client.post(
            f"/api/v1/organizations/{org.slug}/incidents/{staging_inc['id']}/acknowledge/",
            {},
            format="json",
        ).status_code
        == 403
    )


@pytest.mark.django_db
def test_incident_assignment_validates_membership_and_scope_without_mutating_grants() -> None:
    """Assign checks org membership, active verified account, and target scope incident.view without adding grants."""
    owner, owner_client, org, svc, staging, prod, _ = _setup_org_stack(prefix="inc-asgn")
    permitted_user = _create_verified_user(email="asgn.ok@logbridge.dev")
    ungranted_user = _create_verified_user(email="asgn.nogrant@logbridge.dev")
    suspended_user = _create_verified_user(email="asgn.susp@logbridge.dev")
    outsider = _create_verified_user(email="asgn.out@logbridge.dev")

    permitted_rel = _add_member(org, permitted_user)
    ungranted_rel = _add_member(org, ungranted_user)
    suspended_rel = _add_member(org, suspended_user, status=OrganizationMembership.Status.SUSPENDED)
    outsider_org = _create_org_via_api(_auth_client(outsider), name="Foreign", slug="foreign-asgn-org")
    foreign_rel = OrganizationMembership.objects.get(organization=outsider_org, user=outsider)

    # Give permitted_user Service-scoped incident.view ONLY (still cannot view restricted Production!)
    view_role = create_custom_role(
        organization=org,
        actor=owner,
        name="Scoped Viewer",
        scope_type=ScopeType.SERVICE,
        permission_codes=["incident.view"],
    )
    grant = grant_service_access(
        organization=org,
        actor=owner,
        organization_membership_id=permitted_rel.id,
        service_id=svc.id,
    )
    assign_role_to_service_grant(
        organization=org,
        actor=owner,
        service_id=svc.id,
        grant_id=grant.id,
        role_id=view_role.id,
    )

    staging_inc_id = owner_client.post(
        f"/api/v1/organizations/{org.slug}/incidents/",
        {"service_id": str(svc.id), "environment_id": str(staging.id), "title": "Staging assign test"},
        format="json",
    ).json()["incident"]["id"]
    prod_inc_id = owner_client.post(
        f"/api/v1/organizations/{org.slug}/incidents/",
        {"service_id": str(svc.id), "environment_id": str(prod.id), "title": "Prod assign test"},
        format="json",
    ).json()["incident"]["id"]

    # Rejects foreign org membership, suspended membership, and ungranted member
    for bad_rel_id in (foreign_rel.id, suspended_rel.id, ungranted_rel.id):
        resp = owner_client.post(
            f"/api/v1/organizations/{org.slug}/incidents/{staging_inc_id}/assign/",
            {"assigned_membership_id": str(bad_rel_id)},
            format="json",
        )
        assert resp.status_code == 400

    # Rejects assigning permitted_user to restricted Production incident when they lack Prod Environment grant
    assert (
        owner_client.post(
            f"/api/v1/organizations/{org.slug}/incidents/{prod_inc_id}/assign/",
            {"assigned_membership_id": str(permitted_rel.id)},
            format="json",
        ).status_code
        == 400
    )

    # Assigning to Staging incident succeeds and does NOT grant Production access implicitly
    ok_resp = owner_client.post(
        f"/api/v1/organizations/{org.slug}/incidents/{staging_inc_id}/assign/",
        {"assigned_membership_id": str(permitted_rel.id)},
        format="json",
    )
    assert ok_resp.status_code == 200
    assert ok_resp.json()["incident"]["assigned_to_email"] == "asgn.ok@logbridge.dev"
    assert (
        _auth_client(permitted_user)
        .get(f"/api/v1/organizations/{org.slug}/incidents/{prod_inc_id}/")
        .status_code
        == 403
    )

    # Unassign cleanly
    unassign_resp = owner_client.post(
        f"/api/v1/organizations/{org.slug}/incidents/{staging_inc_id}/assign/",
        {"assigned_membership_id": None},
        format="json",
    )
    assert unassign_resp.status_code == 200
    assert unassign_resp.json()["incident"]["assigned_membership"] is None


@pytest.mark.django_db
def test_alert_to_incident_correlation_severity_filter_and_never_reopen_closed() -> None:
    """WARNING/ERROR/CRITICAL alerts correlate into 1 active Incident; INFO skips; RESOLVED/CLOSED never reopened."""
    owner, owner_client, org, svc, staging, _, raw_secret = _setup_org_stack(prefix="inc-corr")

    err_rule = create_alert_rule(
        organization=org,
        actor=owner,
        service_id=svc.id,
        environment_id=staging.id,
        name="Checkout Error Rule",
        rule_type=AlertRule.RuleType.EVENT_MATCH,
        severity=LogEvent.Severity.ERROR,
        condition_config={"event_type": "checkout.failed"},
        cooldown_seconds=60,
        reopen_on_recurrence=False,
    )
    info_rule = create_alert_rule(
        organization=org,
        actor=owner,
        service_id=svc.id,
        environment_id=staging.id,
        name="Info Trace Rule",
        rule_type=AlertRule.RuleType.EVENT_MATCH,
        severity=LogEvent.Severity.INFO,
        condition_config={"event_type": "checkout.info"},
    )

    client = APIClient()
    now = timezone.now()

    # 1. INFO alert must NOT auto-create an Incident
    info_resp = client.post(
        "/api/v1/telemetry/webhooks/generic/",
        data=json.dumps(
            {
                "source_event_id": "info-evt-1",
                "event_type": "checkout.info",
                "severity": "info",
                "message": "Checkout cache warm",
                "occurred_at": (now - timedelta(seconds=30)).isoformat(),
            }
        ),
        content_type="application/json",
        HTTP_AUTHORIZATION=f"Bearer {raw_secret}",
    )
    assert info_resp.status_code == 201
    assert Alert.objects.filter(rule=info_rule).count() == 1
    assert Incident.objects.filter(organization=org).count() == 0

    # 2. First ERROR webhook creates Alert + OPEN Incident (occurrence=1)
    err1 = client.post(
        "/api/v1/telemetry/webhooks/generic/",
        data=json.dumps(
            {
                "source_event_id": "err-evt-1",
                "event_type": "checkout.failed",
                "severity": "error",
                "message": "Gateway timeout 1",
                "occurred_at": (now - timedelta(seconds=20)).isoformat(),
            }
        ),
        content_type="application/json",
        HTTP_AUTHORIZATION=f"Bearer {raw_secret}",
    )
    assert err1.status_code == 201
    assert Incident.objects.filter(organization=org).count() == 1
    inc = Incident.objects.get(organization=org)
    assert inc.status == Incident.Status.OPEN
    assert inc.occurrence_count == 1
    assert inc.source_rule_id == err_rule.id
    assert IncidentAlert.objects.filter(incident=inc, is_primary=True).count() == 1

    # 3. Duplicate webhook replay is idempotent (no duplicate occurrence or timeline)
    dup = client.post(
        "/api/v1/telemetry/webhooks/generic/",
        data=json.dumps(
            {
                "source_event_id": "err-evt-1",
                "event_type": "checkout.failed",
                "severity": "error",
                "message": "Gateway timeout 1",
                "occurred_at": (now - timedelta(seconds=20)).isoformat(),
            }
        ),
        content_type="application/json",
        HTTP_AUTHORIZATION=f"Bearer {raw_secret}",
    )
    assert dup.status_code == 200
    inc.refresh_from_db()
    assert inc.occurrence_count == 1

    # 4. Second matching event correlates into SAME active Incident
    err2 = client.post(
        "/api/v1/telemetry/webhooks/generic/",
        data=json.dumps(
            {
                "source_event_id": "err-evt-2",
                "event_type": "checkout.failed",
                "severity": "error",
                "message": "Gateway timeout 2",
                "occurred_at": (now - timedelta(seconds=10)).isoformat(),
            }
        ),
        content_type="application/json",
        HTTP_AUTHORIZATION=f"Bearer {raw_secret}",
    )
    assert err2.status_code == 201
    assert Incident.objects.filter(organization=org).count() == 1
    inc.refresh_from_db()
    assert inc.occurrence_count == 2

    # 5. Linked alerts API returns correlated alert without raw payloads
    linked_alerts_resp = owner_client.get(
        f"/api/v1/organizations/{org.slug}/incidents/{inc.id}/alerts/"
    )
    assert linked_alerts_resp.status_code == 200
    assert len(linked_alerts_resp.json()["results"]) == 1

    # 6. Resolve and Close Incident #1, then resolve the Alert and trigger a brand-new Alert:
    #    Incident #1 MUST stay CLOSED forever; a brand-new Incident #2 MUST open!
    assert (
        owner_client.post(
            f"/api/v1/organizations/{org.slug}/incidents/{inc.id}/resolve/",
            {"resolution_summary": "Restarted checkout workers."},
            format="json",
        ).status_code
        == 200
    )
    assert (
        owner_client.post(
            f"/api/v1/organizations/{org.slug}/incidents/{inc.id}/close/",
            {},
            format="json",
        ).status_code
        == 200
    )

    resolve_alert(organization=org, actor=owner, alert_id=inc.source_alert_id)
    err_rule.cooldown_seconds = 0
    err_rule.save(update_fields=["cooldown_seconds", "updated_at"])

    err3 = client.post(
        "/api/v1/telemetry/webhooks/generic/",
        data=json.dumps(
            {
                "source_event_id": "err-evt-3",
                "event_type": "checkout.failed",
                "severity": "error",
                "message": "Regression after close",
                "occurred_at": now.isoformat(),
            }
        ),
        content_type="application/json",
        HTTP_AUTHORIZATION=f"Bearer {raw_secret}",
    )
    assert err3.status_code == 201
    inc.refresh_from_db()
    assert inc.status == Incident.Status.CLOSED
    assert inc.occurrence_count == 2
    assert Incident.objects.filter(organization=org).count() == 2
    newest = Incident.objects.filter(organization=org, status=Incident.Status.OPEN).get()
    assert newest.id != inc.id
    assert newest.occurrence_count == 1


@pytest.mark.django_db
def test_metric_alert_correlation_and_safe_evidence_health_context_redacts_raw_payloads() -> None:
    """OTLP metrics alert triggers Incident, and evidence endpoint omits RawTelemetryRecord & restricted Prod data."""
    owner, owner_client, org, svc, staging, prod, staging_webhook_bearer = _setup_org_stack(
        prefix="inc-ev"
    )
    downstream = create_service(organization=org, actor=owner, name="Ledger DB", slug="ledger-db")
    ServiceDependency.objects.create(
        source_service=svc,
        target_service=downstream,
        dependency_type=ServiceDependency.DependencyType.HARD,
        created_by=owner,
    )
    _, cred, secret = create_opentelemetry_integration(
        organization=org,
        actor=owner,
        service_id=svc.id,
        environment_id=staging.id,
        create_credential=True,
    )
    assert cred is not None and secret is not None

    create_alert_rule(
        organization=org,
        actor=owner,
        service_id=svc.id,
        environment_id=staging.id,
        name="High Error Ratio",
        rule_type=AlertRule.RuleType.METRIC_THRESHOLD,
        severity=LogEvent.Severity.CRITICAL,
        condition_config={
            "metric_name": "http.server.error_rate",
            "metric_type": "gauge",
            "operator": "gt",
            "threshold": 0.1,
            "min_samples": 1,
        },
    )

    prod_cred, prod_secret = create_ingestion_credential(
        organization=org,
        actor=owner,
        service_id=svc.id,
        environment_id=prod.id,
        name="inc-ev-prod-hook",
    )

    raw_secret_marker = "SUPER_SECRET_RAW_PAYLOAD_TOKEN_9988"
    ingester = APIClient()
    now = timezone.now()

    # Ingest staging log containing raw payload secret marker that must NEVER leak in evidence API
    stg_log_resp = ingester.post(
        "/api/v1/telemetry/webhooks/generic/",
        data=json.dumps(
            {
                "source_event_id": "norm-log-1",
                "event_type": "app.timeout",
                "severity": "error",
                "message": "Normalized upstream timeout error",
                "occurred_at": (now - timedelta(minutes=1)).isoformat(),
                "attributes": {"authorization": f"Bearer {raw_secret_marker}", "route": "/checkout"},
            }
        ),
        content_type="application/json",
        HTTP_AUTHORIZATION=f"Bearer {staging_webhook_bearer}",
    )
    assert stg_log_resp.status_code == 201
    assert RawTelemetryRecord.objects.filter(organization=org).exists()

    # Ingest restricted Production log to verify service-level incidents filter out unpermitted prod data
    prd_log_resp = ingester.post(
        "/api/v1/telemetry/webhooks/generic/",
        data=json.dumps(
            {
                "source_event_id": "prod-secret-log",
                "event_type": "prod.err",
                "severity": "error",
                "message": "RESTRICTED_PROD_ONLY_MESSAGE",
                "occurred_at": (now - timedelta(minutes=1)).isoformat(),
            }
        ),
        content_type="application/json",
        HTTP_AUTHORIZATION=f"Bearer {prod_cred.key_id}.{prod_secret}",
    )
    assert prd_log_resp.status_code == 201

    # Ingest OTLP metric crossing threshold -> auto-creates Incident
    now_ns = str(int(now.timestamp() * 1_000_000_000))
    otlp_resp = ingester.post(
        "/api/v1/otlp/v1/metrics",
        data=json.dumps(
            {
                "resourceMetrics": [
                    {
                        "resource": {
                            "attributes": [{"key": "service.name", "value": {"stringValue": "checkout-api"}}]
                        },
                        "scopeMetrics": [
                            {
                                "metrics": [
                                    {
                                        "name": "http.server.error_rate",
                                        "gauge": {
                                            "dataPoints": [
                                                {"timeUnixNano": now_ns, "asDouble": 0.25}
                                            ]
                                        },
                                    }
                                ]
                            }
                        ],
                    }
                ]
            }
        ),
        content_type="application/json",
        HTTP_AUTHORIZATION=f"Bearer {cred.key_id}.{secret}",
    )
    assert otlp_resp.status_code == 200
    assert MetricSeries.objects.filter(organization=org, name="http.server.error_rate").exists()
    assert MetricPoint.objects.filter(series__organization=org).count() == 1
    assert Incident.objects.filter(organization=org, severity=LogEvent.Severity.CRITICAL).count() == 1

    # Also test a service-level incident (environment=None) viewed by a user WITHOUT restricted Production access
    service_level_inc = owner_client.post(
        f"/api/v1/organizations/{org.slug}/incidents/",
        {"service_id": str(svc.id), "title": "Service wide latency"},
        format="json",
    ).json()["incident"]

    scoped_user = _create_verified_user(email="ev.scoped@logbridge.dev")
    scoped_rel = _add_member(org, scoped_user)
    scoped_role = create_custom_role(
        organization=org,
        actor=owner,
        name="Scoped Evidence Reader",
        scope_type=ScopeType.SERVICE,
        permission_codes=["incident.view"],
    )
    g = grant_service_access(
        organization=org,
        actor=owner,
        organization_membership_id=scoped_rel.id,
        service_id=svc.id,
    )
    assign_role_to_service_grant(
        organization=org,
        actor=owner,
        service_id=svc.id,
        grant_id=g.id,
        role_id=scoped_role.id,
    )

    ev_resp = _auth_client(scoped_user).get(
        f"/api/v1/organizations/{org.slug}/incidents/{service_level_inc['id']}/evidence/"
    )
    assert ev_resp.status_code == 200
    body_text = json.dumps(ev_resp.json())
    assert "Normalized upstream timeout error" in body_text
    assert raw_secret_marker not in body_text
    assert "RESTRICTED_PROD_ONLY_MESSAGE" not in body_text
    assert ev_resp.json()["service_health"]["dependencies"]["depends_on"][0]["service_slug"] == "ledger-db"
    assert len(ev_resp.json()["service_health"]["integrations"]) == 1


@pytest.mark.django_db
def test_incident_timeline_immutability_secret_rejection_and_hard_delete_blocked() -> None:
    """Timeline is append-only, rejects secret metadata keys, and hard-delete is blocked across all Incident models."""
    _, owner_client, org, svc, staging, _, _ = _setup_org_stack(prefix="inc-immut")
    inc_id = owner_client.post(
        f"/api/v1/organizations/{org.slug}/incidents/",
        {"service_id": str(svc.id), "environment_id": str(staging.id), "title": "Immutability check"},
        format="json",
    ).json()["incident"]["id"]
    incident = Incident.objects.get(pk=inc_id)
    timeline_ev = IncidentTimelineEvent.objects.filter(incident=incident).first()
    assert timeline_ev is not None

    # Update & delete blocked on timeline instance & queryset
    with pytest.raises(DjangoValidationError):
        timeline_ev.summary = "Tampered summary"
        timeline_ev.save()
    with pytest.raises(DjangoValidationError):
        IncidentTimelineEvent.objects.filter(pk=timeline_ev.pk).update(summary="Tampered bulk")
    with pytest.raises(DjangoValidationError):
        IncidentTimelineEvent.objects.filter(pk=timeline_ev.pk).delete()

    # Secret metadata key rejected by model clean()
    bad_ev = IncidentTimelineEvent(
        organization=org,
        incident=incident,
        event_type=IncidentTimelineEvent.EventType.NOTE_ADDED,
        summary="Unsafe note",
        metadata={"access_token": "leaked-secret"},
    )
    with pytest.raises(DjangoValidationError):
        bad_ev.full_clean()

    # Hard delete blocked on Incident itself
    with pytest.raises(DjangoValidationError):
        incident.delete()
    with pytest.raises(DjangoValidationError):
        Incident.objects.filter(pk=incident.pk).delete()


@pytest.mark.django_db(transaction=True)
def test_concurrent_alert_evaluation_correlates_single_incident_cleanly() -> None:
    """Parallel alert evaluation threads correlate matching alerts into exactly 1 active Incident."""
    owner, _, org, svc, staging, _, _ = _setup_org_stack(prefix="inc-conc")
    staging_cred = org.ingestion_credentials.filter(environment=staging).first()
    raw_rec = RawTelemetryRecord.objects.create(
        organization=org,
        service=svc,
        environment=staging,
        credential=staging_cred,
        monitoring_module=CanonicalModule.SOFTWARE,
        source_identifier="generic_webhook",
        payload_bytes=16,
        payload={"batch": "conc"},
        payload_hash="e" * 64,
    )
    rule = create_alert_rule(
        organization=org,
        actor=owner,
        service_id=svc.id,
        environment_id=staging.id,
        name="Concurrent Incident Rule",
        rule_type=AlertRule.RuleType.EVENT_MATCH,
        severity=LogEvent.Severity.ERROR,
        condition_config={"event_type": "conc.boom"},
        cooldown_seconds=0,
    )
    now = timezone.now()
    log_events = [
        LogEvent.objects.create(
            organization=org,
            service=svc,
            environment=staging,
            raw_record=raw_rec,
            monitoring_module=CanonicalModule.SOFTWARE,
            source="generic_webhook",
            source_event_id=f"conc-ev-{i}",
            event_type="conc.boom",
            severity=LogEvent.Severity.ERROR,
            message=f"Boom {i}",
            occurred_at=now - timedelta(seconds=10 - i),
            received_at=now,
            fingerprint=f"{i:064x}",
        )
        for i in range(4)
    ]

    barrier = Barrier(4)

    def _run_eval(le: LogEvent) -> int:
        close_old_connections()
        try:
            barrier.wait(timeout=5)
            evals = evaluate_alerts_for_log_event(log_event=le)
            return len(evals)
        finally:
            close_old_connections()

    with ThreadPoolExecutor(max_workers=4) as pool:
        counts = list(pool.map(_run_eval, log_events))

    assert counts == [1, 1, 1, 1]
    assert Incident.objects.filter(organization=org, source_rule=rule).count() == 1
    inc = Incident.objects.get(organization=org, source_rule=rule)
    assert inc.occurrence_count == 4


@pytest.mark.django_db
def test_incident_reopen_lifecycle_rbac_and_correlation_guard() -> None:
    """Authorized members can reopen resolved or closed incidents with reason; RBAC & correlation uniqueness hold."""
    owner, owner_client, org, svc, staging, _, _ = _setup_org_stack(prefix="inc-reopen")
    responder = _create_verified_user(email="reopen.responder@logbridge.dev")
    responder_rel = _add_member(org, responder)
    responder_client = _auth_client(responder)

    view_only_role = create_custom_role(
        organization=org,
        actor=owner,
        name="Incident Viewer Only",
        scope_type=ScopeType.SERVICE,
        permission_codes=["incident.view", "incident.timeline.view"],
    )
    svc_grant = grant_service_access(
        organization=org,
        actor=owner,
        organization_membership_id=responder_rel.id,
        service_id=svc.id,
    )
    assign_role_to_service_grant(
        organization=org,
        actor=owner,
        service_id=svc.id,
        grant_id=svc_grant.id,
        role_id=view_only_role.id,
    )

    inc_id = owner_client.post(
        f"/api/v1/organizations/{org.slug}/incidents/",
        {
            "service_id": str(svc.id),
            "environment_id": str(staging.id),
            "title": "Regression test incident",
            "severity": LogEvent.Severity.ERROR,
        },
        format="json",
    ).json()["incident"]["id"]

    assert (
        owner_client.post(
            f"/api/v1/organizations/{org.slug}/incidents/{inc_id}/resolve/",
            {"resolution_summary": "Initial mitigation deployed."},
            format="json",
        ).status_code
        == 200
    )
    assert (
        owner_client.post(
            f"/api/v1/organizations/{org.slug}/incidents/{inc_id}/close/",
            {"note": "Closed cleanly"},
            format="json",
        ).status_code
        == 200
    )

    # User without incident.reopen gets 403 and audit trail
    deny_resp = responder_client.post(
        f"/api/v1/organizations/{org.slug}/incidents/{inc_id}/reopen/",
        {"reason": "Unauthorized reopen"},
        format="json",
    )
    assert deny_resp.status_code == 403
    assert AuthorizationAuditLog.objects.filter(
        organization=org,
        actor=responder,
        action="incident.reopen_denied",
        outcome=AuthorizationAuditLog.Outcome.DENIED,
    ).exists()

    # Missing or short reason fails 400
    assert (
        owner_client.post(
            f"/api/v1/organizations/{org.slug}/incidents/{inc_id}/reopen/",
            {"reason": "no"},
            format="json",
        ).status_code
        == 400
    )

    # Owner reopens closed incident directly into investigating
    reopen_resp = owner_client.post(
        f"/api/v1/organizations/{org.slug}/incidents/{inc_id}/reopen/",
        {"reason": "Error rate spiked again after deploy", "target_status": "investigating"},
        format="json",
    )
    assert reopen_resp.status_code == 200
    reopened = reopen_resp.json()["incident"]
    assert reopened["status"] == Incident.Status.INVESTIGATING
    assert reopened["closed_at"] is None
    assert reopened["resolved_at"] is None
    assert reopened["resolution_summary"] == ""

    # Correlation uniqueness collision guard prevents 500 IntegrityError
    corr_key = "a" * 64
    closed_inc = Incident.objects.create(
        organization=org,
        service=svc,
        environment=staging,
        title="Older correlated incident",
        severity=LogEvent.Severity.ERROR,
        status=Incident.Status.CLOSED,
        correlation_key=corr_key,
        resolved_at=timezone.now(),
        resolved_by=owner,
        resolution_summary="Resolved earlier",
        closed_at=timezone.now(),
        closed_by=owner,
    )
    Incident.objects.create(
        organization=org,
        service=svc,
        environment=staging,
        title="Current active correlated incident",
        severity=LogEvent.Severity.ERROR,
        status=Incident.Status.OPEN,
        correlation_key=corr_key,
    )
    conflict_resp = owner_client.post(
        f"/api/v1/organizations/{org.slug}/incidents/{closed_inc.id}/reopen/",
        {"reason": "Check duplicate active correlation conflict"},
        format="json",
    )
    assert conflict_resp.status_code == 400


@pytest.mark.django_db
def test_incident_priority_affected_services_manual_alert_linking_and_audit_logs() -> None:
    """Phase 4.3: priority updates & filters, affected services CRUD, manual alert linking, and audit logs RBAC."""
    owner, owner_client, org, svc, staging, _, _ = _setup_org_stack(prefix="inc-p43")
    downstream_svc = create_service(
        organization=org,
        actor=owner,
        name="Notifications Worker",
        slug="notifications-worker",
    )
    assign_service_monitoring_module(
        organization=org,
        service_id=downstream_svc.id,
        actor=owner,
        module_code=CanonicalModule.SOFTWARE,
    )

    _, _, foreign_org, foreign_svc, _, _, _ = _setup_org_stack(prefix="inc-p43-foreign")
    foreign_rule = create_alert_rule(
        organization=foreign_org,
        actor=foreign_org.memberships.get(is_owner=True).user,
        service_id=foreign_svc.id,
        name="Foreign Rule",
        rule_type=AlertRule.RuleType.EVENT_MATCH,
        condition_config={"event_type": "foreign.err"},
        severity=LogEvent.Severity.ERROR,
    )
    now = timezone.now()
    foreign_alert = Alert.objects.create(
        organization=foreign_org,
        service=foreign_svc,
        rule=foreign_rule,
        monitoring_module=CanonicalModule.SOFTWARE,
        title="Foreign Alert",
        severity=LogEvent.Severity.ERROR,
        status=Alert.Status.OPEN,
        first_detected_at=now,
        last_detected_at=now,
        fingerprint="f" * 64,
    )

    # Create incident with severity=warning -> defaults to priority P3
    create_resp = owner_client.post(
        f"/api/v1/organizations/{org.slug}/incidents/",
        {
            "service_id": str(svc.id),
            "environment_id": str(staging.id),
            "monitoring_module": CanonicalModule.SOFTWARE,
            "title": "Latency degradation on checkout staging",
            "severity": LogEvent.Severity.WARNING,
        },
        format="json",
    )
    assert create_resp.status_code == 201
    inc = create_resp.json()["incident"]
    assert inc["priority"] == Incident.Priority.P3

    # Update priority via dedicated endpoint + check timeline/audit log
    pri_resp = owner_client.post(
        f"/api/v1/organizations/{org.slug}/incidents/{inc['id']}/priority/",
        {"priority": Incident.Priority.P1, "reason": "Customer checkout impacted"},
        format="json",
    )
    assert pri_resp.status_code == 200
    assert pri_resp.json()["incident"]["priority"] == Incident.Priority.P1

    # Filter & order by priority
    filter_resp = owner_client.get(
        f"/api/v1/organizations/{org.slug}/incidents/?priority=P1&ordering=priority"
    )
    assert filter_resp.status_code == 200
    assert [row["id"] for row in filter_resp.json()["results"]] == [inc["id"]]

    # Add secondary affected service, reject primary service and cross-tenant service
    add_aff_resp = owner_client.post(
        f"/api/v1/organizations/{org.slug}/incidents/{inc['id']}/affected-services/",
        {
            "service_id": str(downstream_svc.id),
            "impact_role": IncidentAffectedService.ImpactRole.DOWNSTREAM,
            "notes": "Receipt notifications delayed behind checkout pool.",
        },
        format="json",
    )
    assert add_aff_resp.status_code == 201
    assert add_aff_resp.json()["affected_service"]["impact_role"] == "downstream"

    assert (
        owner_client.post(
            f"/api/v1/organizations/{org.slug}/incidents/{inc['id']}/affected-services/",
            {"service_id": str(svc.id), "impact_role": "impacted"},
            format="json",
        ).status_code
        == 400
    )
    assert (
        owner_client.post(
            f"/api/v1/organizations/{org.slug}/incidents/{inc['id']}/affected-services/",
            {"service_id": str(foreign_svc.id), "impact_role": "impacted"},
            format="json",
        ).status_code
        == 404
    )

    # Manual alert linking escalates severity when linked alert is higher severity & exposes correlated_incidents
    local_rule = create_alert_rule(
        organization=org,
        actor=owner,
        service_id=svc.id,
        environment_id=staging.id,
        name="Checkout Critical Burst",
        rule_type=AlertRule.RuleType.EVENT_MATCH,
        condition_config={"event_type": "checkout.502"},
        severity=LogEvent.Severity.CRITICAL,
    )
    local_alert = Alert.objects.create(
        organization=org,
        service=svc,
        environment=staging,
        rule=local_rule,
        monitoring_module=CanonicalModule.SOFTWARE,
        title="Checkout 502 Critical Surge",
        severity=LogEvent.Severity.CRITICAL,
        status=Alert.Status.OPEN,
        occurrence_count=3,
        first_detected_at=now,
        last_detected_at=now,
        fingerprint="1" * 64,
    )
    link_resp = owner_client.post(
        f"/api/v1/organizations/{org.slug}/incidents/{inc['id']}/alerts/link/",
        {"alert_id": str(local_alert.id)},
        format="json",
    )
    assert link_resp.status_code == 201
    assert link_resp.json()["linked"] is True
    assert link_resp.json()["incident"]["severity"] == LogEvent.Severity.CRITICAL

    # Cross-tenant alert link returns 404
    assert (
        owner_client.post(
            f"/api/v1/organizations/{org.slug}/incidents/{inc['id']}/alerts/link/",
            {"alert_id": str(foreign_alert.id)},
            format="json",
        ).status_code
        == 404
    )

    # Alert list exposes correlated_incidents
    alerts_resp = owner_client.get(f"/api/v1/organizations/{org.slug}/alerts/")
    assert alerts_resp.status_code == 200
    matched_alert = next(a for a in alerts_resp.json()["results"] if a["id"] == str(local_alert.id))
    assert any(ci["id"] == inc["id"] for ci in matched_alert["correlated_incidents"])

    # Remove secondary affected service succeeds (204)
    del_aff_resp = owner_client.delete(
        f"/api/v1/organizations/{org.slug}/incidents/{inc['id']}/affected-services/{downstream_svc.id}/"
    )
    assert del_aff_resp.status_code == 204

    # Audit logs endpoint requires audit.view (viewer without audit.view gets 403, owner gets 200)
    viewer = _create_verified_user(email="p43.viewer@logbridge.dev")
    viewer_mem = _add_member(org, viewer)
    view_role = create_custom_role(
        organization=org,
        actor=owner,
        name="Incident No Audit",
        permission_codes=["incident.view", "alerts.view"],
    )
    assign_role_to_membership(
        organization=org,
        actor=owner,
        membership_id=viewer_mem.id,
        role_id=view_role.id,
    )
    viewer_client = _auth_client(viewer)
    assert (
        viewer_client.get(
            f"/api/v1/organizations/{org.slug}/incidents/{inc['id']}/audit-logs/"
        ).status_code
        == 403
    )
    assert (
        viewer_client.post(
            f"/api/v1/organizations/{org.slug}/incidents/{inc['id']}/alerts/link/",
            {"alert_id": str(local_alert.id)},
            format="json",
        ).status_code
        == 403
    )

    audit_resp = owner_client.get(
        f"/api/v1/organizations/{org.slug}/incidents/{inc['id']}/audit-logs/"
    )
    assert audit_resp.status_code == 200
    actions = {entry["action"] for entry in audit_resp.json()["results"]}
    assert "incident.priority_changed" in actions
    assert "incident.alert_linked" in actions


@pytest.mark.django_db
def test_post_incident_review_draft_publish_rbac_and_isolation() -> None:
    """Phase 4.3: structured Post-Incident Review draft, validation gates, publish workflow, and RBAC."""
    owner, owner_client, org, svc, staging, _, _ = _setup_org_stack(prefix="inc-pir")
    owner_mem = org.memberships.get(user=owner)

    viewer = _create_verified_user(email="pir.viewer@logbridge.dev")
    viewer_mem = _add_member(org, viewer)
    view_role = create_custom_role(
        organization=org,
        actor=owner,
        name="PIR Viewer",
        scope_type=ScopeType.SERVICE,
        permission_codes=["incident.view"],
    )
    viewer_grant = grant_service_access(
        organization=org,
        actor=owner,
        service_id=svc.id,
        organization_membership_id=viewer_mem.id,
    )
    assign_role_to_service_grant(
        organization=org,
        actor=owner,
        service_id=svc.id,
        grant_id=viewer_grant.id,
        role_id=view_role.id,
    )
    viewer_client = _auth_client(viewer)

    responder = _create_verified_user(email="pir.responder@logbridge.dev")
    responder_mem = _add_member(org, responder)
    resp_role = create_custom_role(
        organization=org,
        actor=owner,
        name="PIR Editor",
        scope_type=ScopeType.SERVICE,
        permission_codes=["incident.view", "incident.update", "service.view"],
    )
    resp_grant = grant_service_access(
        organization=org,
        actor=owner,
        service_id=svc.id,
        organization_membership_id=responder_mem.id,
    )
    assign_role_to_service_grant(
        organization=org,
        actor=owner,
        service_id=svc.id,
        grant_id=resp_grant.id,
        role_id=resp_role.id,
    )
    responder_client = _auth_client(responder)

    _, _, _, foreign_svc, _, _, _ = _setup_org_stack(prefix="inc-pir-foreign")
    foreign_owner_mem = foreign_svc.organization.memberships.get(is_owner=True)

    inc_id = owner_client.post(
        f"/api/v1/organizations/{org.slug}/incidents/",
        {
            "service_id": str(svc.id),
            "environment_id": str(staging.id),
            "title": "Checkout DB pool saturation",
            "severity": LogEvent.Severity.ERROR,
        },
        format="json",
    ).json()["incident"]["id"]

    owner_client.post(
        f"/api/v1/organizations/{org.slug}/incidents/{inc_id}/resolve/",
        {"resolution_summary": "Increased PgBouncer max_client_conn."},
        format="json",
    )

    # Initial GET returns review=None and persisted incident_facts
    initial_get = viewer_client.get(
        f"/api/v1/organizations/{org.slug}/incidents/{inc_id}/postmortem/"
    )
    assert initial_get.status_code == 200
    assert initial_get.json()["review"] is None
    assert initial_get.json()["incident_facts"]["incident_id"] == inc_id
    assert len(initial_get.json()["incident_facts"]["suggested_timeline"]) >= 2

    # Viewer cannot edit or publish
    assert (
        viewer_client.put(
            f"/api/v1/organizations/{org.slug}/incidents/{inc_id}/postmortem/",
            {"summary": "Unauthorized edit"},
            format="json",
        ).status_code
        == 403
    )

    # Reject foreign organization follow-up owner membership or foreign service
    bad_owner_resp = responder_client.put(
        f"/api/v1/organizations/{org.slug}/incidents/{inc_id}/postmortem/",
        {
            "summary": "Draft summary",
            "follow_up_tasks": [
                {
                    "title": "Add saturation alert",
                    "owner_membership_id": str(foreign_owner_mem.id),
                    "status": "open",
                    "priority": "P1",
                }
            ],
        },
        format="json",
    )
    assert bad_owner_resp.status_code == 400

    # Save incomplete draft (missing root_cause) -> publish must fail 400
    draft_resp = responder_client.put(
        f"/api/v1/organizations/{org.slug}/incidents/{inc_id}/postmortem/",
        {
            "status": PostIncidentReview.Status.IN_REVIEW,
            "summary": "PgBouncer saturation delayed checkout requests for 14 minutes.",
            "root_cause": "",
            "contributing_factors": ["Spike in retry storms from mobile client v4.2"],
            "detection_and_response_timeline": [
                {
                    "timestamp": "2026-12-12T10:00:00Z",
                    "event_type": "detected",
                    "summary": "Alert triggered on p95 checkout latency.",
                }
            ],
            "follow_up_tasks": [
                {
                    "title": "Enforce jittered client backoff",
                    "description": "Cap retries to 2 attempts with exponential jitter.",
                    "owner_membership_id": str(owner_mem.id),
                    "status": "open",
                    "priority": "P1",
                }
            ],
            "affected_service_ids": [str(svc.id)],
        },
        format="json",
    )
    assert draft_resp.status_code == 200
    draft_data = draft_resp.json()["review"]
    assert draft_data["status"] == PostIncidentReview.Status.IN_REVIEW
    assert draft_data["follow_up_tasks"][0]["description"] == "Cap retries to 2 attempts with exponential jitter."

    assert (
        responder_client.post(
            f"/api/v1/organizations/{org.slug}/incidents/{inc_id}/postmortem/publish/",
            {},
            format="json",
        ).status_code
        == 400
    )

    # Complete root_cause then publish succeeds
    assert (
        responder_client.patch(
            f"/api/v1/organizations/{org.slug}/incidents/{inc_id}/postmortem/",
            {"root_cause": "Unbounded connection pool exhaustion under retry storm."},
            format="json",
        ).status_code
        == 200
    )
    publish_resp = responder_client.post(
        f"/api/v1/organizations/{org.slug}/incidents/{inc_id}/postmortem/publish/",
        {},
        format="json",
    )
    assert publish_resp.status_code == 200
    pub = publish_resp.json()["review"]
    assert pub["status"] == PostIncidentReview.Status.PUBLISHED
    assert pub["published_at"] is not None
    assert pub["published_by_email"] == responder.email


@pytest.mark.django_db
def test_pir_affected_services_rbac_filtered_and_patch_denied_audited() -> None:
    """Phase 4.3 regression: PIR affected_services must not leak restricted services; PATCH 403 logs audit."""
    owner, owner_client, org, svc, staging, _, _ = _setup_org_stack(prefix="inc-pir-rbac")
    restricted_svc = create_service(
        organization=org,
        actor=owner,
        name="Secret Vault",
        slug="secret-vault",
    )

    scoped_viewer = _create_verified_user(email="pir.scoped.viewer@logbridge.dev")
    scoped_mem = _add_member(org, scoped_viewer)
    svc_role = create_custom_role(
        organization=org,
        actor=owner,
        name="Single Service Incident Viewer",
        scope_type=ScopeType.SERVICE,
        permission_codes=["incident.view"],
    )
    grant = grant_service_access(
        organization=org,
        actor=owner,
        organization_membership_id=scoped_mem.id,
        service_id=svc.id,
    )
    assign_role_to_service_grant(
        organization=org,
        actor=owner,
        service_id=svc.id,
        grant_id=grant.id,
        role_id=svc_role.id,
    )
    scoped_client = _auth_client(scoped_viewer)

    inc_id = owner_client.post(
        f"/api/v1/organizations/{org.slug}/incidents/",
        {
            "service_id": str(svc.id),
            "environment_id": str(staging.id),
            "title": "Checkout cache stampede",
            "severity": LogEvent.Severity.ERROR,
        },
        format="json",
    ).json()["incident"]["id"]

    # Owner links both primary svc and restricted_svc to the Post-Incident Review
    save_resp = owner_client.put(
        f"/api/v1/organizations/{org.slug}/incidents/{inc_id}/postmortem/",
        {
            "summary": "Cache invalidation caused vault lookup spike.",
            "root_cause": "Missing negative cache TTL.",
            "affected_service_ids": [str(svc.id), str(restricted_svc.id)],
        },
        format="json",
    )
    assert save_resp.status_code == 200
    assert {s["id"] for s in save_resp.json()["review"]["affected_services"]} == {
        str(svc.id),
        str(restricted_svc.id),
    }

    # Scoped viewer only sees primary svc in PIR affected_services (restricted_svc is filtered)
    viewer_get = scoped_client.get(
        f"/api/v1/organizations/{org.slug}/incidents/{inc_id}/postmortem/"
    )
    assert viewer_get.status_code == 200
    visible_ids = [s["id"] for s in viewer_get.json()["review"]["affected_services"]]
    assert visible_ids == [str(svc.id)]

    # Unauthorized PATCH (even with invalid payload) must return 403 and record incident.update_denied
    denied_patch = scoped_client.patch(
        f"/api/v1/organizations/{org.slug}/incidents/{inc_id}/",
        {"priority": "INVALID_PRIORITY"},
        format="json",
    )
    assert denied_patch.status_code == 403
    assert AuthorizationAuditLog.objects.filter(
        organization=org,
        actor=scoped_viewer,
        action="incident.update_denied",
        target_id=inc_id,
        outcome=AuthorizationAuditLog.Outcome.DENIED,
    ).exists()

    # Scoped editor updating PIR with only visible affected_service_ids must preserve hidden restricted_svc
    scoped_editor = _create_verified_user(email="pir.scoped.editor@logbridge.dev")
    editor_mem = _add_member(org, scoped_editor)
    editor_role = create_custom_role(
        organization=org,
        actor=owner,
        name="Single Service Incident Editor",
        scope_type=ScopeType.SERVICE,
        permission_codes=["incident.view", "incident.update"],
    )
    editor_grant = grant_service_access(
        organization=org,
        actor=owner,
        organization_membership_id=editor_mem.id,
        service_id=svc.id,
    )
    assign_role_to_service_grant(
        organization=org,
        actor=owner,
        service_id=svc.id,
        grant_id=editor_grant.id,
        role_id=editor_role.id,
    )
    editor_client = _auth_client(scoped_editor)

    editor_put = editor_client.put(
        f"/api/v1/organizations/{org.slug}/incidents/{inc_id}/postmortem/",
        {
            "summary": "Updated summary by scoped editor.",
            "root_cause": "Missing negative cache TTL.",
            "affected_service_ids": [str(svc.id)],
        },
        format="json",
    )
    assert editor_put.status_code == 200
    assert [s["id"] for s in editor_put.json()["review"]["affected_services"]] == [str(svc.id)]

    owner_get_after = owner_client.get(
        f"/api/v1/organizations/{org.slug}/incidents/{inc_id}/postmortem/"
    )
    assert owner_get_after.status_code == 200
    assert {s["id"] for s in owner_get_after.json()["review"]["affected_services"]} == {
        str(svc.id),
        str(restricted_svc.id),
    }
