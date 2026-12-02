"""Phase 2.1 End-to-End Operational Workflow, RBAC Boundary, Correlation & Ordering Tests.

Verifies the complete LogBridge incident operations lifecycle against real PostgreSQL:
1. Canonical Northstar Commerce (`northstar-commerce`) end-to-end flow:
   - OTLP integration `health_state` progression: configured_no_telemetry -> healthy -> failing -> disabled
   - OTLP/HTTP logs & metrics ingestion with `ORDER_PROCESSING_FAILURE`
   - AlertRule evaluation -> Alert -> automatic OPEN Incident #1 creation
   - Active incident correlation (`occurrence_count` increments without duplicating incidents)
   - Tenant, service, and environment isolation (Production / billing-worker / other-commerce never merge)
   - Evidence endpoint sanitization (secret attributes & restricted Production telemetry omitted for Staging operator)
   - Full lifecycle via HTTP: acknowledge -> investigate -> assign -> notes -> resolve -> close
   - Closed immutability & post-close regression alert opening Incident #2 cleanly
2. All 8 HTTP authorization and isolation boundaries:
   1. Authorized scoped member -> 200/201
   2. Member lacking action permission -> 403
   3. Non-member -> 404 anti-enumeration
   4. Member without service grant & Org Admin without resource grant -> 403
   5. Service grant without restricted Production env grant -> 403 on Prod, 200 on Staging
   6. Cross-org user -> 404 anti-enumeration
   7. Suspended organization -> 200 read-only inspection, 403 on mutations
   8. Unverified or suspended user accounts -> 403 / 401 rejected
3. Ordering, filtering, timeline metadata sanitization, escalation, and concurrency edge cases (G2, G3, G5):
   - `?ordering=open_first` and numeric `?ordering=severity` / `?ordering=-severity`
   - `?assignee_membership_id=<uuid>` filtering & pagination
   - Service-level (`environment=None`) vs environment-scoped incident correlation isolation
   - Alert severity escalation (`warning` -> `critical`) upgrading active Incident severity
   - `_sanitize_timeline_metadata` recursive stripping of secrets and raw payloads
   - Multi-thread OTLP/HTTP concurrent burst converging onto exactly 1 active Incident
"""

from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier
from uuid import UUID

import pytest
from django.contrib.auth import get_user_model
from django.db import close_old_connections
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.models import User as AccountUser
from apps.accounts.tokens import issue_token_pair_for_user
from apps.alerts.models import Alert, AlertRule
from apps.alerts.services import create_alert_rule, resolve_alert
from apps.incidents.models import Incident, IncidentAlert, IncidentTimelineEvent
from apps.incidents.services import _sanitize_timeline_metadata
from apps.integrations.models import ServiceIntegration
from apps.integrations.services import create_opentelemetry_integration
from apps.monitoring.services import activate_organization_module, assign_service_monitoring_module
from apps.organizations.models import Organization, OrganizationMembership
from apps.rbac.catalog import CanonicalModule, ScopeType
from apps.rbac.models import Role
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
from apps.services.services import create_environment, create_service
from apps.telemetry.models import LogEvent, MetricSeries

User = get_user_model()


def _create_verified_user(*, email: str, password: str = "StrongPhase21Pass!2026") -> AccountUser:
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


def _otlp_logs_payload(
    *,
    service_name: str,
    event_name: str,
    message: str,
    source_id: str,
    severity_text: str = "ERROR",
    extra_attributes: list[dict[str, object]] | None = None,
    now_ns: str | None = None,
) -> dict[str, object]:
    resolved_ns = now_ns or str(int(timezone.now().timestamp() * 1_000_000_000))
    attrs: list[dict[str, object]] = [
        {"key": "event.name", "value": {"stringValue": event_name}},
        {"key": "log.id", "value": {"stringValue": source_id}},
    ]
    if extra_attributes:
        attrs.extend(extra_attributes)
    return {
        "resourceLogs": [
            {
                "resource": {
                    "attributes": [{"key": "service.name", "value": {"stringValue": service_name}}]
                },
                "scopeLogs": [
                    {
                        "scope": {"name": "northstar.orders", "version": "2.1.0"},
                        "logRecords": [
                            {
                                "timeUnixNano": resolved_ns,
                                "severityText": severity_text,
                                "body": {"stringValue": message},
                                "attributes": attrs,
                            }
                        ],
                    }
                ],
            }
        ]
    }


def _setup_northstar_stack():
    sync_permission_catalog()
    owner = _create_verified_user(email="northstar.owner@logbridge.dev")
    owner_client = _auth_client(owner)
    org = _create_org_via_api(
        owner_client,
        name="Northstar Commerce",
        slug="northstar-commerce",
    )
    activate_organization_module(
        organization=org,
        actor=owner,
        module_code=CanonicalModule.SOFTWARE,
    )

    order_api = create_service(
        organization=org,
        actor=owner,
        name="Order API",
        slug="order-api",
    )
    payment_gw = create_service(
        organization=org,
        actor=owner,
        name="Payment Gateway",
        slug="payment-gateway",
    )
    billing_worker = create_service(
        organization=org,
        actor=owner,
        name="Billing Worker",
        slug="billing-worker",
    )
    ServiceDependency.objects.create(
        source_service=order_api,
        target_service=payment_gw,
        dependency_type=ServiceDependency.DependencyType.HARD,
        created_by=owner,
    )
    for svc in (order_api, payment_gw, billing_worker):
        assign_service_monitoring_module(
            organization=org,
            service_id=svc.id,
            actor=owner,
            module_code=CanonicalModule.SOFTWARE,
        )

    staging = create_environment(
        organization=org,
        actor=owner,
        service_id=order_api.id,
        name="Staging",
        slug="staging",
        environment_type=Environment.EnvironmentType.STAGING,
    )
    prod = create_environment(
        organization=org,
        actor=owner,
        service_id=order_api.id,
        name="Production",
        slug="production",
        environment_type=Environment.EnvironmentType.PRODUCTION,
        is_restricted=True,
    )
    billing_staging = create_environment(
        organization=org,
        actor=owner,
        service_id=billing_worker.id,
        name="Staging",
        slug="staging",
        environment_type=Environment.EnvironmentType.STAGING,
    )
    return {
        "owner": owner,
        "owner_client": owner_client,
        "org": org,
        "order_api": order_api,
        "payment_gw": payment_gw,
        "billing_worker": billing_worker,
        "staging": staging,
        "prod": prod,
        "billing_staging": billing_staging,
    }


@pytest.mark.django_db
def test_northstar_commerce_full_e2e_telemetry_to_incident_closure() -> None:
    """Exercise full canonical E2E workflow: OTLP ingestion, health states, correlation, isolation, lifecycle, regression."""
    ctx = _setup_northstar_stack()
    owner = ctx["owner"]
    owner_client: APIClient = ctx["owner_client"]
    org: Organization = ctx["org"]
    order_api = ctx["order_api"]
    billing_worker = ctx["billing_worker"]
    staging: Environment = ctx["staging"]
    prod: Environment = ctx["prod"]
    billing_staging: Environment = ctx["billing_staging"]

    # Register OTLP integrations via HTTP API for order-api Staging
    stg_int_resp = owner_client.post(
        f"/api/v1/organizations/{org.slug}/integrations/opentelemetry/",
        {
            "service_id": str(order_api.id),
            "environment_id": str(staging.id),
            "name": "Order API Staging OTLP",
            "config": {
                "strict_resource_match": True,
                "expected_service_name": "order-api",
            },
            "create_credential": True,
            "credential_name": "order-api-stg-collector",
        },
        format="json",
    )
    assert stg_int_resp.status_code == 201
    stg_int_id = stg_int_resp.json()["integration"]["id"]
    stg_token = f"{stg_int_resp.json()['credential']['key_id']}.{stg_int_resp.json()['secret']}"

    prod_int, prod_cred, prod_secret = create_opentelemetry_integration(
        organization=org,
        actor=owner,
        service_id=order_api.id,
        environment_id=prod.id,
        name="Order API Prod OTLP",
        create_credential=True,
    )
    assert prod_cred is not None and prod_secret is not None
    prod_token = f"{prod_cred.key_id}.{prod_secret}"

    billing_int, billing_cred, billing_secret = create_opentelemetry_integration(
        organization=org,
        actor=owner,
        service_id=billing_worker.id,
        environment_id=billing_staging.id,
        name="Billing Staging OTLP",
        create_credential=True,
    )
    assert billing_cred is not None and billing_secret is not None
    billing_token = f"{billing_cred.key_id}.{billing_secret}"

    # Secondary isolated tenant
    other_owner = _create_verified_user(email="other.owner@logbridge.dev")
    other_client = _auth_client(other_owner)
    other_org = _create_org_via_api(other_client, name="Other Commerce", slug="other-commerce")
    activate_organization_module(organization=other_org, actor=other_owner, module_code=CanonicalModule.SOFTWARE)
    other_svc = create_service(organization=other_org, actor=other_owner, name="Order API", slug="order-api")
    assign_service_monitoring_module(
        organization=other_org,
        service_id=other_svc.id,
        actor=other_owner,
        module_code=CanonicalModule.SOFTWARE,
    )
    other_env = create_environment(
        organization=other_org,
        actor=other_owner,
        service_id=other_svc.id,
        name="Staging",
        slug="staging",
        environment_type=Environment.EnvironmentType.STAGING,
    )
    _, other_cred, other_secret = create_opentelemetry_integration(
        organization=other_org,
        actor=other_owner,
        service_id=other_svc.id,
        environment_id=other_env.id,
        create_credential=True,
    )
    assert other_cred is not None and other_secret is not None
    other_token = f"{other_cred.key_id}.{other_secret}"

    # Create service-scoped Staging responder (NO Production grant!) for scoping & assignment verification
    responder = _create_verified_user(email="northstar.sre@logbridge.dev")
    responder_rel = _add_member(org, responder)
    responder_role = create_custom_role(
        organization=org,
        actor=owner,
        name="Staging Order Operator",
        scope_type=ScopeType.ENVIRONMENT,
        permission_codes=[
            "incident.view",
            "incident.acknowledge",
            "incident.investigate",
            "incident.timeline.view",
            "incident.timeline.create",
        ],
    )
    grant_service_access(
        organization=org,
        actor=owner,
        organization_membership_id=responder_rel.id,
        service_id=order_api.id,
    )
    env_grant = grant_environment_access(
        organization=org,
        actor=owner,
        organization_membership_id=responder_rel.id,
        environment_id=staging.id,
    )
    assign_role_to_environment_grant(
        organization=org,
        actor=owner,
        environment_id=staging.id,
        grant_id=env_grant.id,
        role_id=responder_role.id,
    )
    responder_client = _auth_client(responder)

    # Verify initial health_state == "configured_no_telemetry" before any OTLP batch arrives
    stg_integration_obj = ServiceIntegration.objects.get(pk=stg_int_id)
    assert stg_integration_obj.get_health_state() == "configured_no_telemetry"

    # Configure alert rules matching ORDER_PROCESSING_FAILURE across Staging, Prod, Billing, OtherOrg
    stg_rule = create_alert_rule(
        organization=org,
        actor=owner,
        service_id=order_api.id,
        environment_id=staging.id,
        name="Order Processing Failure (Staging)",
        rule_type=AlertRule.RuleType.EVENT_MATCH,
        severity=LogEvent.Severity.ERROR,
        condition_config={"event_type": "ORDER_PROCESSING_FAILURE"},
        cooldown_seconds=60,
        reopen_on_recurrence=False,
    )
    create_alert_rule(
        organization=org,
        actor=owner,
        service_id=order_api.id,
        environment_id=prod.id,
        name="Order Processing Failure (Prod)",
        rule_type=AlertRule.RuleType.EVENT_MATCH,
        severity=LogEvent.Severity.CRITICAL,
        condition_config={"event_type": "ORDER_PROCESSING_FAILURE"},
    )
    create_alert_rule(
        organization=org,
        actor=owner,
        service_id=billing_worker.id,
        environment_id=billing_staging.id,
        name="Order Processing Failure (Billing)",
        rule_type=AlertRule.RuleType.EVENT_MATCH,
        severity=LogEvent.Severity.ERROR,
        condition_config={"event_type": "ORDER_PROCESSING_FAILURE"},
    )
    create_alert_rule(
        organization=other_org,
        actor=other_owner,
        service_id=other_svc.id,
        environment_id=other_env.id,
        name="Order Processing Failure (Other)",
        rule_type=AlertRule.RuleType.EVENT_MATCH,
        severity=LogEvent.Severity.ERROR,
        condition_config={"event_type": "ORDER_PROCESSING_FAILURE"},
    )

    secret_marker = "NORTHSTAR_RAW_OTLP_SECRET_7744"
    otlp_client = APIClient()

    # 1. Ingest Production, Billing Worker, and Other Org OTLP logs to verify strict isolation
    for tok, msg, sid in (
        (prod_token, "RESTRICTED_PROD_ORDER_FAILURE", "prod-order-1"),
        (billing_token, "Billing worker failure", "bill-order-1"),
        (other_token, "Other tenant failure", "other-order-1"),
    ):
        r = otlp_client.post(
            "/api/v1/otlp/v1/logs",
            data=json.dumps(
                _otlp_logs_payload(
                    service_name="order-api",
                    event_name="ORDER_PROCESSING_FAILURE",
                    message=msg,
                    source_id=sid,
                )
            ),
            content_type="application/json",
            HTTP_AUTHORIZATION=f"Bearer {tok}",
        )
        assert r.status_code == 200

    # 2. Ingest Staging order-api OTLP Log #1 -> triggers Alert + opens Incident #1 (occurrence_count=1)
    r1 = otlp_client.post(
        "/api/v1/otlp/v1/logs",
        data=json.dumps(
            _otlp_logs_payload(
                service_name="order-api",
                event_name="ORDER_PROCESSING_FAILURE",
                message="Order checkout pipeline returned 502 from payment-gateway",
                source_id="stg-order-1",
                extra_attributes=[
                    {"key": "authorization", "value": {"stringValue": f"Bearer {secret_marker}"}},
                    {"key": "order.id", "value": {"stringValue": "ORD-9001"}},
                ],
            )
        ),
        content_type="application/json",
        HTTP_AUTHORIZATION=f"Bearer {stg_token}",
    )
    assert r1.status_code == 200

    # Also send an OTLP Metric for order-api Staging so evidence surfaces real MetricSeries
    now_ns = str(int(timezone.now().timestamp() * 1_000_000_000))
    m1 = otlp_client.post(
        "/api/v1/otlp/v1/metrics",
        data=json.dumps(
            {
                "resourceMetrics": [
                    {
                        "resource": {
                            "attributes": [{"key": "service.name", "value": {"stringValue": "order-api"}}]
                        },
                        "scopeMetrics": [
                            {
                                "metrics": [
                                    {
                                        "name": "order.processing.latency_ms",
                                        "unit": "ms",
                                        "gauge": {
                                            "dataPoints": [{"timeUnixNano": now_ns, "asDouble": 1420.5}]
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
        HTTP_AUTHORIZATION=f"Bearer {stg_token}",
    )
    assert m1.status_code == 200
    assert MetricSeries.objects.filter(organization=org, service=order_api, environment=staging).count() == 1

    # Verify Staging Incident #1 opened cleanly and isolated from Prod/Billing/OtherOrg incidents
    stg_inc = Incident.objects.get(
        organization=org,
        service=order_api,
        environment=staging,
        source_rule=stg_rule,
    )
    assert stg_inc.status == Incident.Status.OPEN
    assert stg_inc.occurrence_count == 1
    assert Incident.objects.filter(organization=org).count() == 3  # 1 stg order, 1 prod order, 1 billing
    assert Incident.objects.filter(organization=other_org).count() == 1

    # 3. Ingest Staging order-api OTLP Log #2 -> correlates into SAME Incident #1 (occurrence_count=2)
    r2 = otlp_client.post(
        "/api/v1/otlp/v1/logs",
        data=json.dumps(
            _otlp_logs_payload(
                service_name="order-api",
                event_name="ORDER_PROCESSING_FAILURE",
                message="Order checkout pipeline returned 502 retry failed",
                source_id="stg-order-2",
            )
        ),
        content_type="application/json",
        HTTP_AUTHORIZATION=f"Bearer {stg_token}",
    )
    assert r2.status_code == 200
    stg_inc.refresh_from_db()
    assert stg_inc.occurrence_count == 2
    assert IncidentAlert.objects.filter(incident=stg_inc).count() == 1

    # 4. Evidence & health context for Staging-only responder:
    #    - health_state == "healthy"
    #    - normalized log + metric + payment-gateway dependency present
    #    - secret marker & RESTRICTED_PROD_ORDER_FAILURE completely absent
    ev_resp = responder_client.get(
        f"/api/v1/organizations/{org.slug}/incidents/{stg_inc.id}/evidence/"
    )
    assert ev_resp.status_code == 200
    ev_json = ev_resp.json()
    ev_text = json.dumps(ev_json)
    assert secret_marker not in ev_text
    assert "RESTRICTED_PROD_ORDER_FAILURE" not in ev_text
    assert "Order checkout pipeline returned 502" in ev_text
    assert ev_json["service_health"]["integrations"][0]["health_state"] == "healthy"
    assert ev_json["service_health"]["dependencies"]["depends_on"][0]["service_slug"] == "payment-gateway"
    assert ev_json["metric_series"][0]["series"]["name"] == "order.processing.latency_ms"

    # 5. Verify failing & disabled health_state transitions surface truthfully in Evidence API
    bad_otlp = otlp_client.post(
        "/api/v1/otlp/v1/logs",
        data=json.dumps(
            _otlp_logs_payload(
                service_name="wrong-service-name",
                event_name="ORDER_PROCESSING_FAILURE",
                message="Should fail strict resource match",
                source_id="stg-bad-svc",
            )
        ),
        content_type="application/json",
        HTTP_AUTHORIZATION=f"Bearer {stg_token}",
    )
    assert bad_otlp.status_code == 200
    failing_ev = responder_client.get(
        f"/api/v1/organizations/{org.slug}/incidents/{stg_inc.id}/evidence/"
    ).json()
    assert failing_ev["service_health"]["integrations"][0]["health_state"] == "failing"
    assert failing_ev["service_health"]["integrations"][0]["last_error_code"] == "otlp_records_rejected"
    assert "does not match expected 'order-api'" in failing_ev["service_health"]["integrations"][0]["last_error_summary"]

    disable_resp = owner_client.patch(
        f"/api/v1/organizations/{org.slug}/integrations/{stg_int_id}/",
        {"status": ServiceIntegration.Status.DISABLED},
        format="json",
    )
    assert disable_resp.status_code == 200
    disabled_ev = responder_client.get(
        f"/api/v1/organizations/{org.slug}/incidents/{stg_inc.id}/evidence/"
    ).json()
    assert disabled_ev["service_health"]["integrations"][0]["health_state"] == "disabled"

    # Re-enable before post-close regression test
    assert (
        owner_client.patch(
            f"/api/v1/organizations/{org.slug}/integrations/{stg_int_id}/",
            {"status": ServiceIntegration.Status.ACTIVE},
            format="json",
        ).status_code
        == 200
    )

    # 6. Complete HTTP Incident Lifecycle:
    #    acknowledge -> investigate -> assign (scoped responder ok, ungranted Prod rejected) -> notes -> resolve -> close
    assert (
        responder_client.post(
            f"/api/v1/organizations/{org.slug}/incidents/{stg_inc.id}/acknowledge/",
            {"note": "Acked by Northstar Staging SRE"},
            format="json",
        ).status_code
        == 200
    )
    assert (
        responder_client.post(
            f"/api/v1/organizations/{org.slug}/incidents/{stg_inc.id}/investigate/",
            {"note": "Tracing payment-gateway upstream TLS timeouts"},
            format="json",
        ).status_code
        == 200
    )

    prod_inc = Incident.objects.get(organization=org, service=order_api, environment=prod)
    # Assigning Staging-only responder to Production incident is rejected (400)
    assert (
        owner_client.post(
            f"/api/v1/organizations/{org.slug}/incidents/{prod_inc.id}/assign/",
            {"assigned_membership_id": str(responder_rel.id)},
            format="json",
        ).status_code
        == 400
    )
    # Assigning to Staging incident succeeds
    assign_resp = owner_client.post(
        f"/api/v1/organizations/{org.slug}/incidents/{stg_inc.id}/assign/",
        {"assigned_membership_id": str(responder_rel.id)},
        format="json",
    )
    assert assign_resp.status_code == 200
    assert assign_resp.json()["incident"]["assigned_to_email"] == "northstar.sre@logbridge.dev"

    assert (
        responder_client.post(
            f"/api/v1/organizations/{org.slug}/incidents/{stg_inc.id}/notes/",
            {"note": "Recycled stale payment-gateway connection pool"},
            format="json",
        ).status_code
        == 201
    )

    # Responder lacks incident.resolve -> 403; Owner resolves with summary
    assert (
        responder_client.post(
            f"/api/v1/organizations/{org.slug}/incidents/{stg_inc.id}/resolve/",
            {"resolution_summary": "Should not be allowed without permission"},
            format="json",
        ).status_code
        == 403
    )
    assert (
        owner_client.post(
            f"/api/v1/organizations/{org.slug}/incidents/{stg_inc.id}/resolve/",
            {"resolution_summary": "   "},
            format="json",
        ).status_code
        == 400
    )
    res_resp = owner_client.post(
        f"/api/v1/organizations/{org.slug}/incidents/{stg_inc.id}/resolve/",
        {"resolution_summary": "Increased payment-gateway pool timeout and verified checkout 200 OK."},
        format="json",
    )
    assert res_resp.status_code == 200
    assert res_resp.json()["incident"]["status"] == Incident.Status.RESOLVED

    close_resp = owner_client.post(
        f"/api/v1/organizations/{org.slug}/incidents/{stg_inc.id}/close/",
        {"note": "Closed after post-fix monitoring window"},
        format="json",
    )
    assert close_resp.status_code == 200
    assert close_resp.json()["incident"]["status"] == Incident.Status.CLOSED

    # Verify terminal CLOSED immutability
    for method, suffix, body in (
        ("patch", "", {"title": "Post-close tamper"}),
        ("post", "notes/", {"note": "Post-close note"}),
        ("post", "resolve/", {"resolution_summary": "Double resolve"}),
        ("post", "assign/", {"assigned_membership_id": None}),
        ("post", "severity/", {"severity": "critical"}),
    ):
        req_fn = getattr(owner_client, method)
        r = req_fn(
            f"/api/v1/organizations/{org.slug}/incidents/{stg_inc.id}/{suffix}",
            body,
            format="json",
        )
        assert r.status_code == 400

    # 7. Post-close regression isolation: new OTLP alert opens Incident #2 while Incident #1 stays CLOSED
    resolve_alert(organization=org, actor=owner, alert_id=stg_inc.source_alert_id)
    stg_rule.cooldown_seconds = 0
    stg_rule.save(update_fields=["cooldown_seconds", "updated_at"])

    r3 = otlp_client.post(
        "/api/v1/otlp/v1/logs",
        data=json.dumps(
            _otlp_logs_payload(
                service_name="order-api",
                event_name="ORDER_PROCESSING_FAILURE",
                message="Order checkout regression after close",
                source_id="stg-order-3",
            )
        ),
        content_type="application/json",
        HTTP_AUTHORIZATION=f"Bearer {stg_token}",
    )
    assert r3.status_code == 200

    stg_inc.refresh_from_db()
    assert stg_inc.status == Incident.Status.CLOSED
    assert stg_inc.occurrence_count == 2

    reopened_inc = Incident.objects.get(
        organization=org,
        service=order_api,
        environment=staging,
        source_rule=stg_rule,
        status=Incident.Status.OPEN,
    )
    assert reopened_inc.id != stg_inc.id
    assert reopened_inc.occurrence_count == 1
    assert UUID(str(reopened_inc.id))


@pytest.mark.django_db
def test_all_eight_authorization_and_isolation_boundaries_over_http() -> None:
    """Enforce all 8 security boundaries cleanly over real HTTP endpoints."""
    ctx = _setup_northstar_stack()
    owner = ctx["owner"]
    owner_client: APIClient = ctx["owner_client"]
    org: Organization = ctx["org"]
    order_api = ctx["order_api"]
    staging: Environment = ctx["staging"]
    prod: Environment = ctx["prod"]

    stg_inc = owner_client.post(
        f"/api/v1/organizations/{org.slug}/incidents/",
        {"service_id": str(order_api.id), "environment_id": str(staging.id), "title": "Boundary Staging Inc"},
        format="json",
    ).json()["incident"]
    prod_inc = owner_client.post(
        f"/api/v1/organizations/{org.slug}/incidents/",
        {"service_id": str(order_api.id), "environment_id": str(prod.id), "title": "Boundary Prod Inc"},
        format="json",
    ).json()["incident"]

    # Boundary 1 & 2 & 5: Service-scoped member with view + acknowledge ONLY (lacks resolve, lacks Prod env grant)
    scoped_user = _create_verified_user(email="b1.scoped@logbridge.dev")
    scoped_rel = _add_member(org, scoped_user)
    scoped_role = create_custom_role(
        organization=org,
        actor=owner,
        name="Boundary Service Viewer",
        scope_type=ScopeType.SERVICE,
        permission_codes=["incident.view", "incident.timeline.view", "incident.acknowledge"],
    )
    svc_grant = grant_service_access(
        organization=org,
        actor=owner,
        organization_membership_id=scoped_rel.id,
        service_id=order_api.id,
    )
    assign_role_to_service_grant(
        organization=org,
        actor=owner,
        service_id=order_api.id,
        grant_id=svc_grant.id,
        role_id=scoped_role.id,
    )
    scoped_client = _auth_client(scoped_user)

    # 1. Authorized scoped member -> 200
    assert scoped_client.get(f"/api/v1/organizations/{org.slug}/incidents/{stg_inc['id']}/").status_code == 200
    assert (
        scoped_client.post(
            f"/api/v1/organizations/{org.slug}/incidents/{stg_inc['id']}/acknowledge/",
            {},
            format="json",
        ).status_code
        == 200
    )
    # 2. Member lacking required action permission (`incident.resolve`) -> 403
    assert (
        scoped_client.post(
            f"/api/v1/organizations/{org.slug}/incidents/{stg_inc['id']}/resolve/",
            {"resolution_summary": "Unauthorized"},
            format="json",
        ).status_code
        == 403
    )
    # 5. Service grant without restricted Production environment grant -> 403 on Prod, 200 on Staging
    assert scoped_client.get(f"/api/v1/organizations/{org.slug}/incidents/{prod_inc['id']}/").status_code == 403

    # 3. Non-member -> 404 anti-enumeration
    outsider = _create_verified_user(email="b3.outsider@logbridge.dev")
    outsider_client = _auth_client(outsider)
    assert outsider_client.get(f"/api/v1/organizations/{org.slug}/incidents/").status_code == 404
    assert outsider_client.get(f"/api/v1/organizations/{org.slug}/incidents/{stg_inc['id']}/").status_code == 404

    # 4. Member without service grant & Org Admin without resource grant -> 403
    plain_member = _create_verified_user(email="b4.plain@logbridge.dev")
    _add_member(org, plain_member)
    assert _auth_client(plain_member).get(f"/api/v1/organizations/{org.slug}/incidents/").status_code == 403

    org_admin = _create_verified_user(email="b4.admin@logbridge.dev")
    admin_rel = _add_member(org, org_admin)
    admin_role = Role.objects.get(organization=org, slug="organization-admin")
    assign_role_to_membership(
        organization=org,
        actor=owner,
        membership_id=admin_rel.id,
        role_id=admin_role.id,
    )
    assert _auth_client(org_admin).get(f"/api/v1/organizations/{org.slug}/incidents/").status_code == 403

    # 6. Cross-org user -> 404 anti-enumeration
    tenant2_user = _create_verified_user(email="b6.tenant2@logbridge.dev")
    tenant2_client = _auth_client(tenant2_user)
    tenant2_org = _create_org_via_api(tenant2_client, name="Tenant Two", slug="tenant-two")
    assert (
        tenant2_client.get(f"/api/v1/organizations/{tenant2_org.slug}/incidents/{stg_inc['id']}/").status_code
        == 404
    )
    assert tenant2_client.get(f"/api/v1/organizations/{org.slug}/incidents/{stg_inc['id']}/").status_code == 404

    # 7. Suspended org -> 200 read-only inspection, 403 on mutations
    org.status = Organization.Status.SUSPENDED
    org.save(update_fields=["status", "updated_at"])
    assert owner_client.get(f"/api/v1/organizations/{org.slug}/incidents/").status_code == 200
    assert owner_client.get(f"/api/v1/organizations/{org.slug}/incidents/{stg_inc['id']}/").status_code == 200
    assert owner_client.get(f"/api/v1/organizations/{org.slug}/incidents/{stg_inc['id']}/timeline/").status_code == 200
    assert owner_client.get(f"/api/v1/organizations/{org.slug}/incidents/{stg_inc['id']}/alerts/").status_code == 200
    assert owner_client.get(f"/api/v1/organizations/{org.slug}/incidents/{stg_inc['id']}/evidence/").status_code == 200
    assert (
        owner_client.post(
            f"/api/v1/organizations/{org.slug}/incidents/{stg_inc['id']}/investigate/",
            {},
            format="json",
        ).status_code
        == 403
    )
    assert (
        owner_client.post(
            f"/api/v1/organizations/{org.slug}/incidents/",
            {"service_id": str(order_api.id), "title": "Blocked under suspension"},
            format="json",
        ).status_code
        == 403
    )

    # Restore operational status to verify Boundary 8 cleanly
    org.status = Organization.Status.ACTIVE
    org.save(update_fields=["status", "updated_at"])

    # 8. Unverified or suspended user accounts -> rejected cleanly (403 / 401)
    unverified_user = User.objects.create_user(
        email="b8.unverified@logbridge.dev",
        password="StrongPhase21Pass!2026",
        account_status=AccountUser.AccountStatus.PENDING_VERIFICATION,
        is_email_verified=False,
        email_verified_at=None,
    )
    unverified_rel = _add_member(org, unverified_user)
    unverified_grant = grant_service_access(
        organization=org,
        actor=owner,
        organization_membership_id=unverified_rel.id,
        service_id=order_api.id,
    )
    assign_role_to_service_grant(
        organization=org,
        actor=owner,
        service_id=order_api.id,
        grant_id=unverified_grant.id,
        role_id=scoped_role.id,
    )
    assert (
        _auth_client(unverified_user)
        .get(f"/api/v1/organizations/{org.slug}/incidents/{stg_inc['id']}/")
        .status_code
        == 403
    )

    # Suspended user JWT is rejected at authentication layer with 401
    suspended_user = _create_verified_user(email="b8.suspended@logbridge.dev")
    _add_member(org, suspended_user)
    suspended_client = _auth_client(suspended_user)
    suspended_user.account_status = AccountUser.AccountStatus.SUSPENDED
    suspended_user.save(update_fields=["account_status", "updated_at"])
    assert (
        suspended_client.get(f"/api/v1/organizations/{org.slug}/incidents/").status_code == 401
    )


@pytest.mark.django_db
def test_ordering_assignee_filter_metadata_sanitization_and_escalation_edge_cases() -> None:
    """Verify G2/G3/G5: open_first + numeric severity ranking, assignee filter, timeline sanitization, and severity escalation."""
    ctx = _setup_northstar_stack()
    owner = ctx["owner"]
    owner_client: APIClient = ctx["owner_client"]
    org: Organization = ctx["org"]
    order_api = ctx["order_api"]
    staging: Environment = ctx["staging"]

    # Prepare assignee user with Staging access
    assignee_user = _create_verified_user(email="order.assignee@logbridge.dev")
    assignee_rel = _add_member(org, assignee_user)
    view_role = create_custom_role(
        organization=org,
        actor=owner,
        name="Order Assignee Viewer",
        scope_type=ScopeType.ENVIRONMENT,
        permission_codes=["incident.view"],
    )
    grant_service_access(
        organization=org,
        actor=owner,
        organization_membership_id=assignee_rel.id,
        service_id=order_api.id,
    )
    g = grant_environment_access(
        organization=org,
        actor=owner,
        organization_membership_id=assignee_rel.id,
        environment_id=staging.id,
    )
    assign_role_to_environment_grant(
        organization=org,
        actor=owner,
        environment_id=staging.id,
        grant_id=g.id,
        role_id=view_role.id,
    )

    # G3: _sanitize_timeline_metadata recursively strips secret keys and raw payload markers
    sanitized = _sanitize_timeline_metadata(
        {
            "rule_id": "123",
            "payload": {"leak": "no"},
            "raw_payload": {"secret": "yes"},
            "raw_record_id": "drop-me",
            "nested": {"access_token": "jwt-secret", "raw_payload": "nope", "safe_tag": "ok"},
        }
    )
    assert sanitized == {"rule_id": "123", "nested": {"safe_tag": "ok"}}

    # Create incidents with non-alphabetical severities and mixed lifecycle states
    # Alphabetical order would be critical < debug < error < info < warning;
    # numeric severity rank must be debug(1) < info(2) < warning(3) < error(4) < critical(5).
    inc_warn = owner_client.post(
        f"/api/v1/organizations/{org.slug}/incidents/",
        {
            "service_id": str(order_api.id),
            "environment_id": str(staging.id),
            "title": "Warning Open Incident",
            "severity": LogEvent.Severity.WARNING,
            "assigned_membership_id": str(assignee_rel.id),
        },
        format="json",
    ).json()["incident"]
    inc_crit_closed = owner_client.post(
        f"/api/v1/organizations/{org.slug}/incidents/",
        {
            "service_id": str(order_api.id),
            "environment_id": str(staging.id),
            "title": "Critical Resolved Incident",
            "severity": LogEvent.Severity.CRITICAL,
        },
        format="json",
    ).json()["incident"]
    owner_client.post(
        f"/api/v1/organizations/{org.slug}/incidents/{inc_crit_closed['id']}/resolve/",
        {"resolution_summary": "Mitigated"},
        format="json",
    )
    owner_client.post(
        f"/api/v1/organizations/{org.slug}/incidents/{inc_crit_closed['id']}/close/",
        {},
        format="json",
    )

    inc_err_open = owner_client.post(
        f"/api/v1/organizations/{org.slug}/incidents/",
        {
            "service_id": str(order_api.id),
            "environment_id": str(staging.id),
            "title": "Error Open Incident",
            "severity": LogEvent.Severity.ERROR,
        },
        format="json",
    ).json()["incident"]
    inc_debug_ack = owner_client.post(
        f"/api/v1/organizations/{org.slug}/incidents/",
        {
            "service_id": str(order_api.id),
            "environment_id": str(staging.id),
            "title": "Debug Ack Incident",
            "severity": LogEvent.Severity.DEBUG,
            "assigned_membership_id": str(assignee_rel.id),
        },
        format="json",
    ).json()["incident"]
    owner_client.post(
        f"/api/v1/organizations/{org.slug}/incidents/{inc_debug_ack['id']}/acknowledge/",
        {},
        format="json",
    )

    # Numeric severity descending: CRITICAL > ERROR > WARNING > DEBUG
    sev_desc = owner_client.get(
        f"/api/v1/organizations/{org.slug}/incidents/",
        {"ordering": "-severity"},
    )
    assert sev_desc.status_code == 200
    assert [row["severity"] for row in sev_desc.json()["results"]] == [
        "critical",
        "error",
        "warning",
        "debug",
    ]

    # Numeric severity ascending: DEBUG < WARNING < ERROR < CRITICAL
    sev_asc = owner_client.get(
        f"/api/v1/organizations/{org.slug}/incidents/",
        {"ordering": "severity"},
    )
    assert sev_asc.status_code == 200
    assert [row["severity"] for row in sev_asc.json()["results"]] == [
        "debug",
        "warning",
        "error",
        "critical",
    ]

    # Operational open_first: OPEN (ERROR, WARNING) -> ACKNOWLEDGED (DEBUG) -> CLOSED (CRITICAL)
    open_first = owner_client.get(
        f"/api/v1/organizations/{org.slug}/incidents/",
        {"ordering": "open_first"},
    )
    assert open_first.status_code == 200
    assert [row["id"] for row in open_first.json()["results"]] == [
        inc_err_open["id"],
        inc_warn["id"],
        inc_debug_ack["id"],
        inc_crit_closed["id"],
    ]

    # Assignee filter + pagination
    by_assignee = owner_client.get(
        f"/api/v1/organizations/{org.slug}/incidents/",
        {
            "assignee_membership_id": str(assignee_rel.id),
            "ordering": "open_first",
            "page_size": 1,
        },
    )
    assert by_assignee.status_code == 200
    assert by_assignee.json()["count"] == 2
    assert len(by_assignee.json()["results"]) == 1
    assert by_assignee.json()["results"][0]["id"] == inc_warn["id"]

    # G2 Edge cases: Service-level manual incident (environment=None) NEVER prevents env-scoped correlation,
    # AND severity escalates when matching alert severity increases during active correlation.
    manual_svc_inc = owner_client.post(
        f"/api/v1/organizations/{org.slug}/incidents/",
        {"service_id": str(order_api.id), "title": "Service-wide manual incident"},
        format="json",
    ).json()["incident"]

    _, cred, secret = create_opentelemetry_integration(
        organization=org,
        actor=owner,
        service_id=order_api.id,
        environment_id=staging.id,
        create_credential=True,
    )
    assert cred is not None and secret is not None
    token = f"{cred.key_id}.{secret}"

    esc_rule = create_alert_rule(
        organization=org,
        actor=owner,
        service_id=order_api.id,
        environment_id=staging.id,
        name="Latency Spike Escalation",
        rule_type=AlertRule.RuleType.EVENT_MATCH,
        severity=LogEvent.Severity.WARNING,
        condition_config={"event_type": "ORDER_LATENCY_SPIKE"},
        cooldown_seconds=0,
    )

    otlp = APIClient()
    assert (
        otlp.post(
            "/api/v1/otlp/v1/logs",
            data=json.dumps(
                _otlp_logs_payload(
                    service_name="order-api",
                    event_name="ORDER_LATENCY_SPIKE",
                    message="Latency crossed 1s",
                    source_id="lat-1",
                    severity_text="WARN",
                )
            ),
            content_type="application/json",
            HTTP_AUTHORIZATION=f"Bearer {token}",
        ).status_code
        == 200
    )
    corr_inc = Incident.objects.get(organization=org, source_rule=esc_rule)
    assert corr_inc.id != manual_svc_inc["id"]
    assert corr_inc.severity == LogEvent.Severity.WARNING

    # Escalate rule severity from WARNING -> CRITICAL before next matching alert occurrence
    esc_rule.severity = LogEvent.Severity.CRITICAL
    esc_rule.save(update_fields=["severity", "updated_at"])
    Alert.objects.filter(rule=esc_rule).update(severity=LogEvent.Severity.CRITICAL)

    assert (
        otlp.post(
            "/api/v1/otlp/v1/logs",
            data=json.dumps(
                _otlp_logs_payload(
                    service_name="order-api",
                    event_name="ORDER_LATENCY_SPIKE",
                    message="Latency crossed 5s critical",
                    source_id="lat-2",
                    severity_text="FATAL",
                )
            ),
            content_type="application/json",
            HTTP_AUTHORIZATION=f"Bearer {token}",
        ).status_code
        == 200
    )
    corr_inc.refresh_from_db()
    assert corr_inc.occurrence_count == 2
    assert corr_inc.severity == LogEvent.Severity.CRITICAL


@pytest.mark.django_db(transaction=True)
def test_concurrent_otlp_http_ingestion_converges_on_single_incident() -> None:
    """Multi-thread HTTP OTLP log burst triggers concurrent alert correlation into exactly 1 Incident."""
    ctx = _setup_northstar_stack()
    owner = ctx["owner"]
    org: Organization = ctx["org"]
    order_api = ctx["order_api"]
    staging: Environment = ctx["staging"]

    _, cred, secret = create_opentelemetry_integration(
        organization=org,
        actor=owner,
        service_id=order_api.id,
        environment_id=staging.id,
        create_credential=True,
    )
    assert cred is not None and secret is not None
    bearer = f"Bearer {cred.key_id}.{secret}"

    rule = create_alert_rule(
        organization=org,
        actor=owner,
        service_id=order_api.id,
        environment_id=staging.id,
        name="Concurrent OTLP Burst Rule",
        rule_type=AlertRule.RuleType.EVENT_MATCH,
        severity=LogEvent.Severity.ERROR,
        condition_config={"event_type": "ORDER_PROCESSING_FAILURE"},
        cooldown_seconds=0,
    )

    barrier = Barrier(4)
    now_ns = str(int((timezone.now() - timedelta(seconds=5)).timestamp() * 1_000_000_000))

    def _send_otlp(idx: int) -> int:
        close_old_connections()
        try:
            client = APIClient()
            payload = _otlp_logs_payload(
                service_name="order-api",
                event_name="ORDER_PROCESSING_FAILURE",
                message=f"Concurrent OTLP burst failure #{idx}",
                source_id=f"conc-otlp-{idx}",
                now_ns=now_ns,
            )
            barrier.wait(timeout=10)
            resp = client.post(
                "/api/v1/otlp/v1/logs",
                data=json.dumps(payload),
                content_type="application/json",
                HTTP_AUTHORIZATION=bearer,
            )
            return resp.status_code
        finally:
            close_old_connections()

    with ThreadPoolExecutor(max_workers=4) as pool:
        statuses = list(pool.map(_send_otlp, range(4)))

    assert statuses == [200, 200, 200, 200]
    assert Incident.objects.filter(organization=org, source_rule=rule).count() == 1
    inc = Incident.objects.get(organization=org, source_rule=rule)
    assert inc.occurrence_count == 4
    assert IncidentTimelineEvent.objects.filter(incident=inc).count() == 4
