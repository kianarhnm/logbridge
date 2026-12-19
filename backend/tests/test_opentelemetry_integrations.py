"""Phase 5.7 comprehensive tests for OpenTelemetry Integration, OTLP Ingestion & Metric Alerts.

Covers:
1. Integration registration scoped to (Org, Service, Environment) + active SOFTWARE module gate
2. RBAC, Production restriction, Org Admin non-escalation & strict cross-tenant isolation
3. Credential issuance (one-time secret), rotation, revocation, and expiration
4. Wire security: no query-param auth, Content-Type/Encoding checks, size/gzip-bomb guard, strict OTLP JSON & Protobuf validation
5. OTLP/HTTP Logs ingestion (JSON + Protobuf + gzip), severity mapping, trace/span correlation attributes, sensitive stripping, retry deduplication
6. OTLP/HTTP Metrics ingestion (JSON + Protobuf) for Gauge & Sum (Cumulative + Delta), retry deduplication, unsupported aggregation partialSuccess reporting, cardinality cap
7. Connection check (`IntegrationCheckRun`) & health timestamps (`last_success_at` / `last_failure_at`)
8. Alert Engine integration for OTLP Logs (`event_match`) and OTLP Metrics (`metric_threshold` Gauge + Sum counter reset)
9. Hard-delete protection on all integration and metric models
"""

from __future__ import annotations

import gzip
import json
from datetime import UTC, datetime, timedelta

import pytest
from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.exceptions import ValidationError as DjangoValidationError
from django.test import override_settings
from django.utils import timezone
from opentelemetry.proto.collector.logs.v1 import logs_service_pb2
from opentelemetry.proto.collector.metrics.v1 import metrics_service_pb2
from opentelemetry.proto.common.v1 import common_pb2
from opentelemetry.proto.logs.v1 import logs_pb2
from opentelemetry.proto.metrics.v1 import metrics_pb2
from opentelemetry.proto.resource.v1 import resource_pb2
from rest_framework.test import APIClient

from apps.accounts.models import User as AccountUser
from apps.accounts.tokens import issue_token_pair_for_user
from apps.alerts.models import Alert, AlertRule, AlertRuleEvaluation
from apps.alerts.services import create_alert_rule
from apps.integrations.models import (
    IntegrationCheckRun,
    IntegrationCredential,
    ServiceIntegration,
)
from apps.integrations.services import (
    create_opentelemetry_integration,
    ensure_opentelemetry_definition,
)
from apps.monitoring.services import (
    activate_organization_module,
    assign_service_monitoring_module,
    deactivate_service_monitoring_module,
)
from apps.organizations.models import Organization, OrganizationMembership
from apps.rbac.catalog import CanonicalModule, ScopeType
from apps.rbac.models import Role
from apps.rbac.resource_grant_services import (
    assign_role_to_environment_grant,
    assign_role_to_service_grant,
    grant_environment_access,
    grant_service_access,
)
from apps.rbac.services import create_custom_role, sync_permission_catalog
from apps.services.models import Environment, Service
from apps.services.services import (
    create_environment,
    create_service,
)
from apps.telemetry.models import (
    MAX_METRIC_SERIES_PER_ENVIRONMENT,
    MAX_OTLP_PAYLOAD_BYTES,
    LogEvent,
    MetricSeries,
)

User = get_user_model()


def _create_verified_user(*, email: str, password: str = "StrongOtelPass!2026") -> AccountUser:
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


def _add_member(org: Organization, user: AccountUser) -> OrganizationMembership:
    return OrganizationMembership.objects.create(
        organization=org,
        user=user,
        status=OrganizationMembership.Status.ACTIVE,
        is_owner=False,
        joined_at=timezone.now(),
    )


def _setup_service_with_envs(
    *,
    owner: AccountUser,
    org: Organization,
    service_name: str = "Checkout API",
    activate_software: bool = True,
) -> tuple[Service, Environment, Environment]:
    service = create_service(
        organization=org,
        actor=owner,
        name=service_name,
        service_type=Service.ServiceType.API,
    )
    staging = create_environment(
        organization=org,
        actor=owner,
        service_id=service.id,
        name="Staging",
        environment_type=Environment.EnvironmentType.STAGING,
    )
    prod = create_environment(
        organization=org,
        actor=owner,
        service_id=service.id,
        name="Production",
        environment_type=Environment.EnvironmentType.PRODUCTION,
    )
    if activate_software:
        activate_organization_module(
            organization=org,
            actor=owner,
            module_code=CanonicalModule.SOFTWARE,
        )
        assign_service_monitoring_module(
            organization=org,
            actor=owner,
            service_id=service.id,
            module_code=CanonicalModule.SOFTWARE,
        )
    return service, staging, prod


def _make_otlp_logs_json(
    *,
    service_name: str = "checkout-api",
    env_name: str = "staging",
    message: str = "Payment gateway timeout",
    severity_number: int = 17,
    severity_text: str = "ERROR",
    timestamp_dt: datetime | None = None,
    trace_id: str = "4bf92f3577b34da6a3ce929d0e0e4736",
    span_id: str = "00f067aa0ba902b7",
    extra_attributes: list[dict[str, object]] | None = None,
) -> dict[str, object]:
    dt = (timestamp_dt or timezone.now()).astimezone(UTC)
    ns = str(int(dt.timestamp() * 1_000_000_000))
    attrs: list[dict[str, object]] = [
        {"key": "http.route", "value": {"stringValue": "/api/checkout"}},
    ]
    if extra_attributes:
        attrs.extend(extra_attributes)
    return {
        "resourceLogs": [
            {
                "resource": {
                    "attributes": [
                        {"key": "service.name", "value": {"stringValue": service_name}},
                        {
                            "key": "deployment.environment.name",
                            "value": {"stringValue": env_name},
                        },
                    ]
                },
                "scopeLogs": [
                    {
                        "scope": {"name": "checkout.http", "version": "1.2.0"},
                        "logRecords": [
                            {
                                "timeUnixNano": ns,
                                "severityNumber": severity_number,
                                "severityText": severity_text,
                                "body": {"stringValue": message},
                                "attributes": attrs,
                                "traceId": trace_id,
                                "spanId": span_id,
                            }
                        ],
                    }
                ],
            }
        ]
    }


def _make_otlp_gauge_json(
    *,
    metric_name: str = "http.server.active_requests",
    value: float = 42.0,
    unit: str = "1",
    timestamp_dt: datetime | None = None,
    service_name: str = "checkout-api",
    env_name: str = "staging",
    route: str = "/api/checkout",
) -> dict[str, object]:
    dt = (timestamp_dt or timezone.now()).astimezone(UTC)
    ns = str(int(dt.timestamp() * 1_000_000_000))
    return {
        "resourceMetrics": [
            {
                "resource": {
                    "attributes": [
                        {"key": "service.name", "value": {"stringValue": service_name}},
                        {"key": "deployment.environment.name", "value": {"stringValue": env_name}},
                    ]
                },
                "scopeMetrics": [
                    {
                        "scope": {"name": "checkout.metrics", "version": "1.0.0"},
                        "metrics": [
                            {
                                "name": metric_name,
                                "description": "Active HTTP requests",
                                "unit": unit,
                                "gauge": {
                                    "dataPoints": [
                                        {
                                            "timeUnixNano": ns,
                                            "asDouble": value,
                                            "attributes": [
                                                {"key": "http.route", "value": {"stringValue": route}}
                                            ],
                                        }
                                    ]
                                },
                            }
                        ],
                    }
                ],
            }
        ]
    }


def _make_otlp_sum_json(
    *,
    metric_name: str = "http.server.errors",
    value: int = 5,
    temporality: int = 2,  # CUMULATIVE
    is_monotonic: bool = True,
    timestamp_dt: datetime | None = None,
) -> dict[str, object]:
    dt = (timestamp_dt or timezone.now()).astimezone(UTC)
    ns = str(int(dt.timestamp() * 1_000_000_000))
    return {
        "resourceMetrics": [
            {
                "resource": {
                    "attributes": [
                        {"key": "service.name", "value": {"stringValue": "checkout-api"}}
                    ]
                },
                "scopeMetrics": [
                    {
                        "scope": {"name": "checkout.metrics", "version": "1.0.0"},
                        "metrics": [
                            {
                                "name": metric_name,
                                "unit": "{error}",
                                "sum": {
                                    "aggregationTemporality": temporality,
                                    "isMonotonic": is_monotonic,
                                    "dataPoints": [
                                        {
                                            "timeUnixNano": ns,
                                            "asInt": str(value),
                                            "attributes": [
                                                {"key": "status_class", "value": {"stringValue": "5xx"}}
                                            ],
                                        }
                                    ],
                                },
                            }
                        ],
                    }
                ],
            }
        ]
    }


@pytest.mark.django_db
class TestOpenTelemetryIntegrationLifecycleAndRBAC:
    def test_requires_software_module_and_no_auto_activation(self):
        sync_permission_catalog()
        owner = _create_verified_user(email="otel-owner1@logbridge.dev")
        client = _auth_client(owner)
        org = _create_org_via_api(client, name="Acme OTel", slug="acme-otel")

        service, staging, _ = _setup_service_with_envs(
            owner=owner,
            org=org,
            activate_software=False,
        )

        # Registering a service must never auto-activate SOFTWARE
        resp = client.post(
            f"/api/v1/organizations/{org.slug}/integrations/opentelemetry/",
            {
                "service_id": str(service.id),
                "environment_id": str(staging.id),
                "name": "OTel Staging",
                "create_credential": True,
            },
            format="json",
        )
        assert resp.status_code == 400
        assert ServiceIntegration.objects.filter(organization=org).count() == 0

        # Activate org + service SOFTWARE module and connect cleanly
        activate_organization_module(
            organization=org,
            actor=owner,
            module_code=CanonicalModule.SOFTWARE,
        )
        assign_service_monitoring_module(
            organization=org,
            actor=owner,
            service_id=service.id,
            module_code=CanonicalModule.SOFTWARE,
        )
        resp_ok = client.post(
            f"/api/v1/organizations/{org.slug}/integrations/opentelemetry/",
            {
                "service_id": str(service.id),
                "environment_id": str(staging.id),
                "name": "OTel Staging",
                "config": {
                    "expected_service_name": "checkout-api",
                    "enable_logs": True,
                    "enable_metrics": True,
                },
                "create_credential": True,
                "credential_name": "staging-collector",
            },
            format="json",
        )
        assert resp_ok.status_code == 201
        data = resp_ok.json()
        assert data["integration"]["definition_code"] == "opentelemetry_otlp"
        assert data["integration"]["monitoring_module"] == CanonicalModule.SOFTWARE
        assert data["secret"]
        assert data["bearer_token"].startswith(data["credential"]["key_id"] + ".")

        # Subsequent listing/detail must never expose secret or secret_hash
        list_resp = client.get(f"/api/v1/organizations/{org.slug}/integrations/")
        assert list_resp.status_code == 200
        assert "secret" not in json.dumps(list_resp.json())

        cred_resp = client.get(
            f"/api/v1/organizations/{org.slug}/integrations/{data['integration']['id']}/credentials/"
        )
        assert cred_resp.status_code == 200
        dumped_creds = json.dumps(cred_resp.json())
        assert data["secret"] not in dumped_creds
        assert "secret_hash" not in dumped_creds

    def test_rbac_production_restriction_and_cross_tenant_isolation(self):
        sync_permission_catalog()
        owner_a = _create_verified_user(email="owner-a-otel@logbridge.dev")
        engineer = _create_verified_user(email="eng-a-otel@logbridge.dev")
        org_admin_no_grant = _create_verified_user(email="admin-nogrant@logbridge.dev")
        outsider = _create_verified_user(email="outsider-otel@logbridge.dev")

        owner_a_client = _auth_client(owner_a)
        org_a = _create_org_via_api(owner_a_client, name="Org Alpha", slug="org-alpha-otel")
        svc_a, staging_a, prod_a = _setup_service_with_envs(owner=owner_a, org=org_a)

        eng_membership = _add_member(org_a, engineer)
        _add_member(org_a, org_admin_no_grant)

        # Grant Org Admin org role (should NOT escalate to resource integrations without grant)
        admin_role = Role.objects.get(organization=org_a, slug="organization-admin")
        from apps.rbac.services import assign_role_to_membership

        assign_role_to_membership(
            organization=org_a,
            membership_id=OrganizationMembership.objects.get(
                organization=org_a, user=org_admin_no_grant
            ).id,
            role_id=admin_role.id,
            actor=owner_a,
        )

        # Create Staging & Production integrations as Owner
        stg_int, _, _ = create_opentelemetry_integration(
            organization=org_a,
            actor=owner_a,
            service_id=svc_a.id,
            environment_id=staging_a.id,
            name="Staging OTel",
            create_credential=True,
        )
        prd_int, _, _ = create_opentelemetry_integration(
            organization=org_a,
            actor=owner_a,
            service_id=svc_a.id,
            environment_id=prod_a.id,
            name="Prod OTel",
            create_credential=True,
        )

        # Engineer gets Service role + ServiceAccessGrant ONLY (no Production EnvironmentAccessGrant)
        svc_role = create_custom_role(
            organization=org_a,
            actor=owner_a,
            name="OTel Service Engineer",
            scope_type=ScopeType.SERVICE,
            permission_codes=[
                "service.view",
                "environment.view",
                "integration.view",
                "integration.create",
                "integration.update",
                "integration.secret.manage",
                "telemetry.logs.view",
                "telemetry.metrics.view",
            ],
        )
        svc_grant = grant_service_access(
            organization=org_a,
            service_id=svc_a.id,
            organization_membership_id=eng_membership.id,
            actor=owner_a,
        )
        assign_role_to_service_grant(
            organization=org_a,
            service_id=svc_a.id,
            grant_id=svc_grant.id,
            role_id=svc_role.id,
            actor=owner_a,
        )

        eng_client = _auth_client(engineer)
        # Can view Staging integration
        assert (
            eng_client.get(
                f"/api/v1/organizations/{org_a.slug}/integrations/{stg_int.id}/"
            ).status_code
            == 200
        )
        # Blocked from Production integration, credentials, check, logs, and metrics
        assert (
            eng_client.get(
                f"/api/v1/organizations/{org_a.slug}/integrations/{prd_int.id}/"
            ).status_code
            == 403
        )
        assert (
            eng_client.post(
                f"/api/v1/organizations/{org_a.slug}/integrations/{prd_int.id}/check/",
                {},
                format="json",
            ).status_code
            == 403
        )
        assert (
            eng_client.get(
                f"/api/v1/organizations/{org_a.slug}/telemetry/logs/?environment_id={prod_a.id}"
            ).status_code
            == 403
        )
        assert (
            eng_client.get(
                f"/api/v1/organizations/{org_a.slug}/telemetry/metrics/series/?environment_id={prod_a.id}"
            ).status_code
            == 403
        )

        # Org Admin without resource grant is also denied
        admin_client = _auth_client(org_admin_no_grant)
        assert (
            admin_client.get(
                f"/api/v1/organizations/{org_a.slug}/integrations/{stg_int.id}/"
            ).status_code
            == 403
        )

        # Cross-tenant outsider gets 404
        outsider_client = _auth_client(outsider)
        assert (
            outsider_client.get(
                f"/api/v1/organizations/{org_a.slug}/integrations/"
            ).status_code
            == 404
        )
        assert (
            outsider_client.get(
                f"/api/v1/organizations/{org_a.slug}/telemetry/logs/"
            ).status_code
            == 404
        )

        # Grant Production EnvironmentAccessGrant + Environment role -> engineer now permitted
        env_role = create_custom_role(
            organization=org_a,
            actor=owner_a,
            name="Prod OTel Responder",
            scope_type=ScopeType.ENVIRONMENT,
            permission_codes=[
                "environment.view",
                "integration.view",
                "telemetry.logs.view",
                "telemetry.metrics.view",
            ],
        )
        env_grant = grant_environment_access(
            organization=org_a,
            environment_id=prod_a.id,
            organization_membership_id=eng_membership.id,
            actor=owner_a,
        )
        assign_role_to_environment_grant(
            organization=org_a,
            environment_id=prod_a.id,
            grant_id=env_grant.id,
            role_id=env_role.id,
            actor=owner_a,
        )
        assert (
            eng_client.get(
                f"/api/v1/organizations/{org_a.slug}/integrations/{prd_int.id}/"
            ).status_code
            == 200
        )


@pytest.mark.django_db
class TestOtlpCredentialLifecycleAndWireSecurity:
    def test_rotation_revocation_expiration_and_wire_guards(self):
        sync_permission_catalog()
        owner = _create_verified_user(email="otel-cred@logbridge.dev")
        owner_client = _auth_client(owner)
        org = _create_org_via_api(owner_client, name="Cred Org", slug="cred-org")
        svc, staging, _ = _setup_service_with_envs(owner=owner, org=org)

        integration, cred1, secret1 = create_opentelemetry_integration(
            organization=org,
            actor=owner,
            service_id=svc.id,
            environment_id=staging.id,
            create_credential=True,
            credential_name="primary-key",
        )
        assert cred1 is not None and secret1 is not None
        token1 = f"{cred1.key_id}.{secret1}"

        machine = APIClient()

        # 1. Query-parameter credential attempt must fail with 401
        q_resp = machine.post(
            f"/api/v1/otlp/v1/logs?token={token1}",
            data=json.dumps(_make_otlp_logs_json()),
            content_type="application/json",
        )
        assert q_resp.status_code == 401

        # 2. Unsupported Content-Type -> 415
        ct_resp = machine.post(
            "/api/v1/otlp/v1/logs",
            data=b"plain-text-body",
            content_type="text/plain",
            HTTP_AUTHORIZATION=f"Bearer {token1}",
        )
        assert ct_resp.status_code == 415

        # 3. Proprietary non-OTLP JSON -> 400
        bad_json_resp = machine.post(
            "/api/v1/otlp/v1/logs",
            data=json.dumps({"message": "proprietary webhook payload"}),
            content_type="application/json",
            HTTP_AUTHORIZATION=f"Bearer {token1}",
        )
        assert bad_json_resp.status_code == 400

        # 4. Malformed Protobuf -> 400
        bad_pb_resp = machine.post(
            "/api/v1/otlp/v1/logs",
            data=b"\xff\xff\xff\x00not-valid-protobuf",
            content_type="application/x-protobuf",
            HTTP_AUTHORIZATION=f"Bearer {token1}",
        )
        assert bad_pb_resp.status_code == 400

        # 5. Oversized payload -> 413
        big_resp = machine.post(
            "/api/v1/otlp/v1/logs",
            data=b"x" * (MAX_OTLP_PAYLOAD_BYTES + 10),
            content_type="application/json",
            HTTP_AUTHORIZATION=f"Bearer {token1}",
        )
        assert big_resp.status_code == 413

        # 6. Rotate credential -> old fails (401), new succeeds (200)
        rot_resp = owner_client.post(
            f"/api/v1/organizations/{org.slug}/integrations/{integration.id}/credentials/{cred1.id}/rotate/",
            {},
            format="json",
        )
        assert rot_resp.status_code == 201
        token2 = rot_resp.json()["bearer_token"]
        cred2_id = rot_resp.json()["credential"]["id"]

        old_after_rot = machine.post(
            "/api/v1/otlp/v1/logs",
            data=json.dumps(_make_otlp_logs_json()),
            content_type="application/json",
            HTTP_AUTHORIZATION=f"Bearer {token1}",
        )
        assert old_after_rot.status_code == 401

        new_ok = machine.post(
            "/api/v1/otlp/v1/logs",
            data=json.dumps(_make_otlp_logs_json()),
            content_type="application/json",
            HTTP_AUTHORIZATION=f"Bearer {token2}",
        )
        assert new_ok.status_code == 200

        # 7. Revoke credential -> fails immediately (401)
        rev_resp = owner_client.post(
            f"/api/v1/organizations/{org.slug}/integrations/{integration.id}/credentials/{cred2_id}/revoke/",
            {},
            format="json",
        )
        assert rev_resp.status_code == 200
        after_rev = machine.post(
            "/api/v1/otlp/v1/logs",
            data=json.dumps(_make_otlp_logs_json()),
            content_type="application/json",
            HTTP_AUTHORIZATION=f"Bearer {token2}",
        )
        assert after_rev.status_code == 401

        # 8. Expired credential -> fails (401)
        issue_exp = owner_client.post(
            f"/api/v1/organizations/{org.slug}/integrations/{integration.id}/credentials/",
            {
                "name": "short-lived",
                "expires_at": (timezone.now() + timedelta(hours=1)).isoformat(),
            },
            format="json",
        )
        assert issue_exp.status_code == 201
        exp_id = issue_exp.json()["credential"]["id"]
        exp_token = issue_exp.json()["bearer_token"]
        IntegrationCredential.objects.filter(pk=exp_id).update(
            expires_at=timezone.now() - timedelta(minutes=1)
        )
        expired_resp = machine.post(
            "/api/v1/otlp/v1/logs",
            data=json.dumps(_make_otlp_logs_json()),
            content_type="application/json",
            HTTP_AUTHORIZATION=f"Bearer {exp_token}",
        )
        assert expired_resp.status_code == 401


@pytest.mark.django_db
class TestOtlpLogsAndMetricsIngestionAndAlerts:
    def test_otlp_logs_json_and_protobuf_gzip_dedup_and_event_alert(self):
        sync_permission_catalog()
        owner = _create_verified_user(email="otel-logs@logbridge.dev")
        owner_client = _auth_client(owner)
        org = _create_org_via_api(owner_client, name="Logs Org", slug="logs-org")
        svc, staging, prod = _setup_service_with_envs(owner=owner, org=org)

        # Create an EVENT_MATCH alert rule targeting OTLP error logs
        rule = create_alert_rule(
            organization=org,
            actor=owner,
            service_id=svc.id,
            environment_id=staging.id,
            monitoring_module=CanonicalModule.SOFTWARE,
            name="Checkout OTLP Errors",
            rule_type=AlertRule.RuleType.EVENT_MATCH,
            condition_config={
                "source": "opentelemetry_otlp",
                "severity_in": ["error", "critical"],
            },
            severity=LogEvent.Severity.ERROR,
        )

        integration, cred, secret = create_opentelemetry_integration(
            organization=org,
            actor=owner,
            service_id=svc.id,
            environment_id=staging.id,
            create_credential=True,
        )
        assert cred is not None and secret is not None
        bearer = f"Bearer {cred.key_id}.{secret}"
        machine = APIClient()

        ts = timezone.now() - timedelta(seconds=15)
        log_payload = _make_otlp_logs_json(
            service_name="spoofed-other-service",
            env_name="production",  # spoofed resource env must NOT redirect staging credential!
            message="Unhandled DB deadlock during checkout",
            severity_number=17,
            severity_text="ERROR",
            timestamp_dt=ts,
            extra_attributes=[
                {"key": "api_key", "value": {"stringValue": "super-secret-value"}},
                {"key": "order.id", "value": {"stringValue": "ord_991"}},
            ],
        )

        # First JSON delivery + immediate duplicate retry
        resp1 = machine.post(
            "/api/v1/otlp/v1/logs",
            data=json.dumps(log_payload),
            content_type="application/json",
            HTTP_AUTHORIZATION=bearer,
        )
        assert resp1.status_code == 200
        assert resp1.json() == {}

        resp_dup = machine.post(
            "/api/v1/otlp/v1/logs",
            data=json.dumps(log_payload),
            content_type="application/json",
            HTTP_AUTHORIZATION=bearer,
        )
        assert resp_dup.status_code == 200

        # Strictly bound to staging; production untouched; duplicate skipped; secret stripped
        assert LogEvent.objects.filter(organization=org, environment=staging).count() == 1
        assert LogEvent.objects.filter(organization=org, environment=prod).count() == 0
        ev = LogEvent.objects.get(organization=org, environment=staging)
        assert ev.source == "opentelemetry_otlp"
        assert ev.severity == LogEvent.Severity.ERROR
        assert ev.integration_id == integration.id
        assert ev.attributes.get("otel.trace_id") == "4bf92f3577b34da6a3ce929d0e0e4736"
        assert ev.attributes.get("order.id") == "ord_991"
        assert "api_key" not in ev.attributes
        assert "super-secret-value" not in json.dumps(ev.attributes)

        # Verify Alert Engine fired cleanly for OTLP LogEvent despite raw_record.credential=None
        assert Alert.objects.filter(organization=org, rule=rule, status=Alert.Status.OPEN).count() == 1
        alert = Alert.objects.get(organization=org, rule=rule)
        assert alert.last_log_event_id == ev.id
        assert alert.occurrence_count == 1

        # Second log via OTLP Protobuf + gzip sharing the SAME trace_id must NOT collide
        pb_req = logs_service_pb2.ExportLogsServiceRequest(
            resource_logs=[
                logs_pb2.ResourceLogs(
                    resource=resource_pb2.Resource(
                        attributes=[
                            common_pb2.KeyValue(
                                key="service.name",
                                value=common_pb2.AnyValue(string_value="checkout-api"),
                            )
                        ]
                    ),
                    scope_logs=[
                        logs_pb2.ScopeLogs(
                            scope=common_pb2.InstrumentationScope(name="checkout.worker", version="2.0"),
                            log_records=[
                                logs_pb2.LogRecord(
                                    time_unix_nano=int((ts + timedelta(seconds=2)).timestamp() * 1_000_000_000),
                                    severity_number=logs_pb2.SEVERITY_NUMBER_WARN,
                                    severity_text="WARN",
                                    body=common_pb2.AnyValue(string_value="Retry queued after deadlock"),
                                    trace_id=bytes.fromhex("4bf92f3577b34da6a3ce929d0e0e4736"),
                                    span_id=bytes.fromhex("00f067aa0ba902b8"),
                                )
                            ],
                        )
                    ],
                )
            ]
        )
        gz_bytes = gzip.compress(pb_req.SerializeToString())
        pb_resp = machine.post(
            "/api/v1/otlp/v1/logs",
            data=gz_bytes,
            content_type="application/x-protobuf",
            HTTP_CONTENT_ENCODING="gzip",
            HTTP_AUTHORIZATION=bearer,
        )
        assert pb_resp.status_code == 200
        assert LogEvent.objects.filter(organization=org, environment=staging).count() == 2

        # Organization logs query endpoint returns sanitized LogEvents without raw_record payload
        logs_api = owner_client.get(
            f"/api/v1/organizations/{org.slug}/telemetry/logs/?service_id={svc.id}&environment_id={staging.id}"
        )
        assert logs_api.status_code == 200
        results = logs_api.json()["results"]
        assert len(results) == 2
        assert "raw_record" not in json.dumps(results)

    def test_otlp_metrics_json_protobuf_partial_success_and_metric_alerts(self):
        sync_permission_catalog()
        owner = _create_verified_user(email="otel-metrics@logbridge.dev")
        owner_client = _auth_client(owner)
        org = _create_org_via_api(owner_client, name="Metrics Org", slug="metrics-org")
        svc, staging, _ = _setup_service_with_envs(owner=owner, org=org)

        # Create gauge threshold rule & cumulative counter increase rule
        gauge_rule = create_alert_rule(
            organization=org,
            actor=owner,
            service_id=svc.id,
            environment_id=staging.id,
            monitoring_module=CanonicalModule.SOFTWARE,
            name="High CPU / Active Requests",
            rule_type=AlertRule.RuleType.METRIC_THRESHOLD,
            condition_config={
                "metric_name": "http.server.active_requests",
                "metric_type": "gauge",
                "operator": "gt",
                "threshold": 50.0,
                "min_samples": 1,
            },
            severity=LogEvent.Severity.WARNING,
        )
        sum_rule = create_alert_rule(
            organization=org,
            actor=owner,
            service_id=svc.id,
            environment_id=staging.id,
            monitoring_module=CanonicalModule.SOFTWARE,
            name="5xx Error Surge",
            rule_type=AlertRule.RuleType.METRIC_THRESHOLD,
            condition_config={
                "metric_name": "http.server.errors",
                "metric_type": "sum",
                "operator": "increase_gte",
                "threshold": 20.0,
                "min_samples": 2,
                "attribute_match": {"status_class": "5xx"},
            },
            severity=LogEvent.Severity.CRITICAL,
        )

        integration, cred, secret = create_opentelemetry_integration(
            organization=org,
            actor=owner,
            service_id=svc.id,
            environment_id=staging.id,
            create_credential=True,
        )
        assert cred is not None and secret is not None
        bearer = f"Bearer {cred.key_id}.{secret}"
        machine = APIClient()

        now = timezone.now()
        # 1. Below-threshold Gauge (42.0 <= 50.0) -> no alert
        g1 = machine.post(
            "/api/v1/otlp/v1/metrics",
            data=json.dumps(_make_otlp_gauge_json(value=42.0, timestamp_dt=now - timedelta(seconds=30))),
            content_type="application/json",
            HTTP_AUTHORIZATION=bearer,
        )
        assert g1.status_code == 200
        assert Alert.objects.filter(rule=gauge_rule).count() == 0

        # 2. Breach Gauge (75.0 > 50.0) + retry dedup -> single alert with occurrence_count == 1
        g2_payload = _make_otlp_gauge_json(value=75.0, timestamp_dt=now - timedelta(seconds=20))
        assert (
            machine.post(
                "/api/v1/otlp/v1/metrics",
                data=json.dumps(g2_payload),
                content_type="application/json",
                HTTP_AUTHORIZATION=bearer,
            ).status_code
            == 200
        )
        assert (
            machine.post(
                "/api/v1/otlp/v1/metrics",
                data=json.dumps(g2_payload),
                content_type="application/json",
                HTTP_AUTHORIZATION=bearer,
            ).status_code
            == 200
        )
        assert Alert.objects.filter(rule=gauge_rule, status=Alert.Status.OPEN).count() == 1
        gauge_alert = Alert.objects.get(rule=gauge_rule)
        assert gauge_alert.occurrence_count == 1
        assert gauge_alert.last_metric_point is not None
        assert gauge_alert.last_metric_point.value == 75.0

        # 3. Cumulative Sum counter with reset: 100 -> 115 (delta 15 < 20) -> reset 12 (total increase = 15 + 12 = 27 >= 20!)
        for val, offset in [(100, 25), (115, 15), (12, 5)]:
            resp = machine.post(
                "/api/v1/otlp/v1/metrics",
                data=json.dumps(
                    _make_otlp_sum_json(
                        value=val,
                        temporality=2,
                        is_monotonic=True,
                        timestamp_dt=now - timedelta(seconds=offset),
                    )
                ),
                content_type="application/json",
                HTTP_AUTHORIZATION=bearer,
            )
            assert resp.status_code == 200

        assert Alert.objects.filter(rule=sum_rule, status=Alert.Status.OPEN).count() == 1
        assert AlertRuleEvaluation.objects.filter(rule=sum_rule, matched=True).count() == 1

        # 4. Protobuf request mixing Gauge + unsupported Histogram -> explicit OTLP partialSuccess
        pb_metrics = metrics_service_pb2.ExportMetricsServiceRequest(
            resource_metrics=[
                metrics_pb2.ResourceMetrics(
                    scope_metrics=[
                        metrics_pb2.ScopeMetrics(
                            metrics=[
                                metrics_pb2.Metric(
                                    name="jvm.memory.used",
                                    unit="By",
                                    gauge=metrics_pb2.Gauge(
                                        data_points=[
                                            metrics_pb2.NumberDataPoint(
                                                time_unix_nano=int(now.timestamp() * 1_000_000_000),
                                                as_double=256000000.0,
                                            )
                                        ]
                                    ),
                                ),
                                metrics_pb2.Metric(
                                    name="http.server.duration",
                                    unit="ms",
                                    histogram=metrics_pb2.Histogram(
                                        data_points=[
                                            metrics_pb2.HistogramDataPoint(
                                                time_unix_nano=int(now.timestamp() * 1_000_000_000),
                                                count=10,
                                                sum=120.0,
                                            )
                                        ]
                                    ),
                                ),
                            ]
                        )
                    ]
                )
            ]
        )
        pb_m_resp = machine.post(
            "/api/v1/otlp/v1/metrics",
            data=pb_metrics.SerializeToString(),
            content_type="application/x-protobuf",
            HTTP_AUTHORIZATION=bearer,
        )
        assert pb_m_resp.status_code == 200
        parsed_pb_resp = metrics_service_pb2.ExportMetricsServiceResponse()
        parsed_pb_resp.ParseFromString(pb_m_resp.content)
        assert parsed_pb_resp.partial_success.rejected_data_points == 1
        assert MetricSeries.objects.filter(organization=org, name="jvm.memory.used").count() == 1
        assert MetricSeries.objects.filter(organization=org, name="http.server.duration").count() == 0

        # Verify series & points APIs plus Alert last_metric_point_summary
        series_resp = owner_client.get(
            f"/api/v1/organizations/{org.slug}/telemetry/metrics/series/?service_id={svc.id}"
        )
        assert series_resp.status_code == 200
        series_items = series_resp.json()["results"]
        assert len(series_items) == 3

        gauge_series_id = next(s["id"] for s in series_items if s["name"] == "http.server.active_requests")
        pts_resp = owner_client.get(
            f"/api/v1/organizations/{org.slug}/telemetry/metrics/series/{gauge_series_id}/points/"
        )
        assert pts_resp.status_code == 200
        assert len(pts_resp.json()["results"]) == 2

        alerts_resp = owner_client.get(f"/api/v1/organizations/{org.slug}/alerts/")
        assert alerts_resp.status_code == 200
        gauge_alert_payload = next(
            a for a in alerts_resp.json()["results"] if a["rule"] == str(gauge_rule.id)
        )
        assert gauge_alert_payload["last_metric_point_summary"]["metric_name"] == "http.server.active_requests"
        assert gauge_alert_payload["last_metric_point_summary"]["value"] == 75.0

        # Integration health timestamps updated
        integration.refresh_from_db()
        assert integration.last_success_at is not None

        # Connection check succeeds, then fails cleanly if SOFTWARE module deactivated
        ok_check = owner_client.post(
            f"/api/v1/organizations/{org.slug}/integrations/{integration.id}/check/",
            {},
            format="json",
        )
        assert ok_check.status_code == 201
        assert ok_check.json()["check_run"]["status"] == IntegrationCheckRun.Status.SUCCESS

        deactivate_service_monitoring_module(
            organization=org,
            actor=owner,
            service_id=svc.id,
            module_code=CanonicalModule.SOFTWARE,
        )
        fail_check = owner_client.post(
            f"/api/v1/organizations/{org.slug}/integrations/{integration.id}/check/",
            {},
            format="json",
        )
        assert fail_check.status_code == 201
        assert fail_check.json()["check_run"]["status"] == IntegrationCheckRun.Status.FAILURE
        assert fail_check.json()["check_run"]["failure_code"] == "service_module_inactive"

        # Machine ingestion also blocked (403) when module inactive
        blocked = machine.post(
            "/api/v1/otlp/v1/metrics",
            data=json.dumps(_make_otlp_gauge_json(value=99.0)),
            content_type="application/json",
            HTTP_AUTHORIZATION=bearer,
        )
        assert blocked.status_code == 403


@pytest.mark.django_db
class TestOtlpCardinalityAndDeleteProtection:
    def test_cardinality_cap_and_hard_delete_blocks(self):
        sync_permission_catalog()
        owner = _create_verified_user(email="otel-cap@logbridge.dev")
        owner_client = _auth_client(owner)
        org = _create_org_via_api(owner_client, name="Cap Org", slug="cap-org")
        svc, staging, _ = _setup_service_with_envs(owner=owner, org=org)

        integration, cred, secret = create_opentelemetry_integration(
            organization=org,
            actor=owner,
            service_id=svc.id,
            environment_id=staging.id,
            create_credential=True,
        )
        assert cred is not None and secret is not None

        # Pre-seed MAX_METRIC_SERIES_PER_ENVIRONMENT distinct series in staging
        base_series = []
        for idx in range(MAX_METRIC_SERIES_PER_ENVIRONMENT):
            base_series.append(
                MetricSeries(
                    organization=org,
                    service=svc,
                    environment=staging,
                    integration=integration,
                    monitoring_module=CanonicalModule.SOFTWARE,
                    source="opentelemetry_otlp",
                    name=f"synthetic.series.{idx}",
                    metric_type=MetricSeries.MetricType.GAUGE,
                    temporality=MetricSeries.Temporality.UNSPECIFIED,
                    series_fingerprint=f"{idx:064x}",
                )
            )
        MetricSeries.objects.bulk_create(base_series)

        machine = APIClient()
        resp = machine.post(
            "/api/v1/otlp/v1/metrics",
            data=json.dumps(_make_otlp_gauge_json(metric_name="overflow.series")),
            content_type="application/json",
            HTTP_AUTHORIZATION=f"Bearer {cred.key_id}.{secret}",
        )
        assert resp.status_code == 200
        assert resp.json()["partialSuccess"]["rejectedDataPoints"] == 1
        assert not MetricSeries.objects.filter(organization=org, name="overflow.series").exists()

        # Hard delete blocked on all integration/metric models
        definition = ensure_opentelemetry_definition()
        with pytest.raises(DjangoValidationError):
            definition.delete()
        with pytest.raises(DjangoValidationError):
            integration.delete()
        with pytest.raises(DjangoValidationError):
            cred.delete()
        with pytest.raises(DjangoValidationError):
            MetricSeries.objects.filter(organization=org).first().delete()


@pytest.mark.django_db
class TestPhase571AuditHardening:
    def test_credential_uses_salted_pbkdf2_sha256_and_rejects_plain_sha256(self):
        sync_permission_catalog()
        owner = _create_verified_user(email="otel-pbkdf2@logbridge.dev")
        owner_client = _auth_client(owner)
        org = _create_org_via_api(owner_client, name="Hash Org", slug="hash-org")
        svc, staging, _ = _setup_service_with_envs(owner=owner, org=org)

        _, cred, secret = create_opentelemetry_integration(
            organization=org,
            actor=owner,
            service_id=svc.id,
            environment_id=staging.id,
            create_credential=True,
        )
        assert cred is not None and secret is not None
        assert cred.secret_hash.startswith("pbkdf2_sha256$")
        assert len(cred.secret_hash) > 64
        assert cred.verify_secret(secret) is True
        assert cred.verify_secret("wrong-secret") is False

        # Rejects unsalted 64-char SHA-256 hex digest
        from apps.integrations.models import verify_integration_secret

        assert verify_integration_secret(secret, "a" * 64) is False
        cred.secret_hash = "a" * 64
        with pytest.raises(DjangoValidationError):
            cred.full_clean()

    def test_nanosecond_precision_bytes_value_and_application_protobuf_ct(self):
        sync_permission_catalog()
        owner = _create_verified_user(email="otel-nano@logbridge.dev")
        owner_client = _auth_client(owner)
        org = _create_org_via_api(owner_client, name="Nano Org", slug="nano-org")
        svc, staging, _ = _setup_service_with_envs(owner=owner, org=org)

        _, cred, secret = create_opentelemetry_integration(
            organization=org,
            actor=owner,
            service_id=svc.id,
            environment_id=staging.id,
            create_credential=True,
        )
        assert cred is not None and secret is not None
        bearer = f"Bearer {cred.key_id}.{secret}"
        machine = APIClient()

        now = timezone.now().astimezone(UTC).replace(microsecond=123456)
        exact_sec = int(now.timestamp())
        exact_ns = str(exact_sec * 1_000_000_000 + 123_456_789)
        import base64

        payload = {
            "resourceLogs": [
                {
                    "resource": {"attributes": []},
                    "scopeLogs": [
                        {
                            "scope": {"name": "nano.logger"},
                            "logRecords": [
                                {
                                    "timeUnixNano": exact_ns,
                                    "severityText": "INFO",
                                    "body": {"stringValue": "Precision timestamp check"},
                                    "traceId": "00000000000000000000000000000000",
                                    "spanId": "0000000000000000",
                                    "attributes": [
                                        {
                                            "key": "payload.bin",
                                            "value": {
                                                "bytesValue": base64.b64encode(b"\xde\xad\xbe\xef").decode("ascii")
                                            },
                                        }
                                    ],
                                }
                            ],
                        }
                    ],
                }
            ]
        }
        resp = machine.post(
            "/api/v1/otlp/v1/logs",
            data=json.dumps(payload),
            content_type="application/json",
            HTTP_AUTHORIZATION=bearer,
        )
        assert resp.status_code == 200
        ev = LogEvent.objects.get(organization=org, environment=staging)
        assert ev.occurred_at.microsecond == 123456
        assert ev.attributes.get("payload.bin") == "deadbeef"
        assert "otel.trace_id" not in ev.attributes
        assert "otel.span_id" not in ev.attributes

        # Accept canonical alternative content-type application/protobuf cleanly
        pb_req = logs_service_pb2.ExportLogsServiceRequest(
            resource_logs=[
                logs_pb2.ResourceLogs(
                    scope_logs=[
                        logs_pb2.ScopeLogs(
                            log_records=[
                                logs_pb2.LogRecord(
                                    time_unix_nano=exact_sec * 1_000_000_000 + 654_321_000,
                                    severity_number=logs_pb2.SEVERITY_NUMBER_INFO,
                                    body=common_pb2.AnyValue(string_value="Alias protobuf CT"),
                                )
                            ]
                        )
                    ]
                )
            ]
        )
        pb_resp = machine.post(
            "/api/v1/otlp/v1/logs",
            data=pb_req.SerializeToString(),
            content_type="application/protobuf",
            HTTP_AUTHORIZATION=bearer,
        )
        assert pb_resp.status_code == 200
        ev_pb = LogEvent.objects.get(organization=org, message="Alias protobuf CT")
        assert ev_pb.occurred_at.microsecond == 654321

    def test_health_state_honesty_empty_batches_and_unresolved_failures(self):
        sync_permission_catalog()
        owner = _create_verified_user(email="otel-health@logbridge.dev")
        owner_client = _auth_client(owner)
        org = _create_org_via_api(owner_client, name="Health Org", slug="health-org")
        svc, staging, _ = _setup_service_with_envs(owner=owner, org=org)

        integration, cred, secret = create_opentelemetry_integration(
            organization=org,
            actor=owner,
            service_id=svc.id,
            environment_id=staging.id,
            create_credential=True,
        )
        assert cred is not None and secret is not None
        bearer = f"Bearer {cred.key_id}.{secret}"
        machine = APIClient()

        # 1. Newly registered integration is configured_no_telemetry (not falsely healthy)
        chk1 = owner_client.post(
            f"/api/v1/organizations/{org.slug}/integrations/{integration.id}/check/",
            {},
            format="json",
        )
        assert chk1.status_code == 201
        assert chk1.json()["check_run"]["status"] == IntegrationCheckRun.Status.SUCCESS
        assert chk1.json()["check_run"]["details"]["health_state"] == "configured_no_telemetry"
        assert chk1.json()["check_run"]["details"]["telemetry_received"] is False

        # 2. Empty OTLP batches must NOT fabricate last_success_at or flip to healthy
        assert (
            machine.post(
                "/api/v1/otlp/v1/logs",
                data=json.dumps({"resourceLogs": []}),
                content_type="application/json",
                HTTP_AUTHORIZATION=bearer,
            ).status_code
            == 200
        )
        assert (
            machine.post(
                "/api/v1/otlp/v1/metrics",
                data=json.dumps({"resourceMetrics": []}),
                content_type="application/json",
                HTTP_AUTHORIZATION=bearer,
            ).status_code
            == 200
        )
        integration.refresh_from_db()
        assert integration.last_success_at is None
        assert integration.get_health_state() == "configured_no_telemetry"

        # 3. Malformed payload failure must NOT be wiped by running readiness /check/
        bad = machine.post(
            "/api/v1/otlp/v1/logs",
            data=b"{bad-json",
            content_type="application/json",
            HTTP_AUTHORIZATION=bearer,
        )
        assert bad.status_code == 400
        chk2 = owner_client.post(
            f"/api/v1/organizations/{org.slug}/integrations/{integration.id}/check/",
            {},
            format="json",
        )
        assert chk2.status_code == 201
        assert chk2.json()["check_run"]["status"] == IntegrationCheckRun.Status.FAILURE
        assert chk2.json()["check_run"]["details"]["health_state"] == "failing"
        integration.refresh_from_db()
        assert integration.last_error_code == "malformed_otlp_json"
        assert integration.get_health_state() == "failing"

        # 4. Real telemetry delivery promotes integration to genuine healthy state
        ok = machine.post(
            "/api/v1/otlp/v1/logs",
            data=json.dumps(_make_otlp_logs_json(message="Real log arrives")),
            content_type="application/json",
            HTTP_AUTHORIZATION=bearer,
        )
        assert ok.status_code == 200
        chk3 = owner_client.post(
            f"/api/v1/organizations/{org.slug}/integrations/{integration.id}/check/",
            {},
            format="json",
        )
        assert chk3.status_code == 201
        assert chk3.json()["check_run"]["status"] == IntegrationCheckRun.Status.SUCCESS
        assert chk3.json()["check_run"]["details"]["health_state"] == "healthy"
        assert chk3.json()["check_run"]["details"]["telemetry_received"] is True

    def test_multi_resource_series_isolation_non_monotonic_sum_and_out_of_order(self):
        sync_permission_catalog()
        owner = _create_verified_user(email="otel-series@logbridge.dev")
        owner_client = _auth_client(owner)
        org = _create_org_via_api(owner_client, name="Series Org", slug="series-org")
        svc, staging, _ = _setup_service_with_envs(owner=owner, org=org)

        _, cred, secret = create_opentelemetry_integration(
            organization=org,
            actor=owner,
            service_id=svc.id,
            environment_id=staging.id,
            create_credential=True,
        )
        assert cred is not None and secret is not None
        bearer = f"Bearer {cred.key_id}.{secret}"
        machine = APIClient()

        now = timezone.now()
        # Non-monotonic sum rule: decrease must NOT be misclassified as counter reset!
        updown_rule = create_alert_rule(
            organization=org,
            actor=owner,
            service_id=svc.id,
            environment_id=staging.id,
            monitoring_module=CanonicalModule.SOFTWARE,
            name="Queue Net Growth",
            rule_type=AlertRule.RuleType.METRIC_THRESHOLD,
            condition_config={
                "metric_name": "queue.depth.sum",
                "metric_type": "sum",
                "operator": "increase_gte",
                "threshold": 10.0,
                "min_samples": 2,
            },
            severity=LogEvent.Severity.WARNING,
        )
        gauge_rule = create_alert_rule(
            organization=org,
            actor=owner,
            service_id=svc.id,
            environment_id=staging.id,
            monitoring_module=CanonicalModule.SOFTWARE,
            name="Gauge Order Safety",
            rule_type=AlertRule.RuleType.METRIC_THRESHOLD,
            condition_config={
                "metric_name": "order.gauge",
                "metric_type": "gauge",
                "operator": "gt",
                "threshold": 10.0,
                "min_samples": 1,
            },
            severity=LogEvent.Severity.WARNING,
        )

        # Two instances emit the same metric name & attributes with distinct service.instance.id
        for instance_id, val in [("pod-a", 100), ("pod-b", 50)]:
            res = machine.post(
                "/api/v1/otlp/v1/metrics",
                data=json.dumps(
                    {
                        "resourceMetrics": [
                            {
                                "resource": {
                                    "attributes": [
                                        {"key": "service.name", "value": {"stringValue": "checkout-api"}},
                                        {"key": "service.instance.id", "value": {"stringValue": instance_id}},
                                    ]
                                },
                                "scopeMetrics": [
                                    {
                                        "scope": {"name": "worker"},
                                        "metrics": [
                                            {
                                                "name": "http.server.errors",
                                                "sum": {
                                                    "aggregationTemporality": 2,
                                                    "isMonotonic": True,
                                                    "dataPoints": [
                                                        {
                                                            "timeUnixNano": str(
                                                                int((now - timedelta(seconds=10)).timestamp() * 1_000_000_000)
                                                            ),
                                                            "asInt": str(val),
                                                        }
                                                    ],
                                                },
                                            }
                                        ],
                                    }
                                ],
                            }
                        ]
                    }
                ),
                content_type="application/json",
                HTTP_AUTHORIZATION=bearer,
            )
            assert res.status_code == 200
        assert (
            MetricSeries.objects.filter(
                organization=org,
                service=svc,
                environment=staging,
                name="http.server.errors",
            ).count()
            == 2
        )

        # Non-monotonic sum: 50 -> 30 (net change -20, NOT +30) must NOT fire increase_gte >= 10
        for val, offset in [(50, 20), (30, 10)]:
            machine.post(
                "/api/v1/otlp/v1/metrics",
                data=json.dumps(
                    _make_otlp_sum_json(
                        metric_name="queue.depth.sum",
                        value=val,
                        temporality=2,
                        is_monotonic=False,
                        timestamp_dt=now - timedelta(seconds=offset),
                    )
                ),
                content_type="application/json",
                HTTP_AUTHORIZATION=bearer,
            )
        assert Alert.objects.filter(rule=updown_rule).count() == 0

        # Out-of-order late metric point: newer point (90.0 @ t-5s) arrives first, then late older point (60.0 @ t-25s)
        machine.post(
            "/api/v1/otlp/v1/metrics",
            data=json.dumps(
                _make_otlp_gauge_json(
                    metric_name="order.gauge",
                    value=90.0,
                    timestamp_dt=now - timedelta(seconds=5),
                )
            ),
            content_type="application/json",
            HTTP_AUTHORIZATION=bearer,
        )
        machine.post(
            "/api/v1/otlp/v1/metrics",
            data=json.dumps(
                _make_otlp_gauge_json(
                    metric_name="order.gauge",
                    value=60.0,
                    timestamp_dt=now - timedelta(seconds=25),
                )
            ),
            content_type="application/json",
            HTTP_AUTHORIZATION=bearer,
        )
        order_alert = Alert.objects.get(rule=gauge_rule)
        assert order_alert.last_metric_point is not None
        assert order_alert.last_metric_point.value == 90.0

    def test_archive_include_archived_and_restore_integration_lifecycle(self):
        sync_permission_catalog()
        owner = _create_verified_user(email="otel-restore-owner@logbridge.dev")
        viewer = _create_verified_user(email="otel-restore-viewer@logbridge.dev")
        owner_client = _auth_client(owner)
        viewer_client = _auth_client(viewer)

        org = _create_org_via_api(owner_client, name="Restore Org", slug="restore-org")
        svc, staging, _ = _setup_service_with_envs(owner=owner, org=org)

        viewer_membership = _add_member(org, viewer)
        viewer_role = create_custom_role(
            organization=org,
            actor=owner,
            name="OTel Integration Viewer",
            scope_type=ScopeType.SERVICE,
            permission_codes=["service.view", "environment.view", "integration.view"],
        )
        svc_grant = grant_service_access(
            organization=org,
            organization_membership_id=viewer_membership.id,
            service_id=svc.id,
            actor=owner,
        )
        assign_role_to_service_grant(
            organization=org,
            service_id=svc.id,
            grant_id=svc_grant.id,
            role_id=viewer_role.id,
            actor=owner,
        )

        integration, cred, raw_secret = create_opentelemetry_integration(
            organization=org,
            actor=owner,
            service_id=svc.id,
            environment_id=staging.id,
            name="Checkout OTLP Restore",
            create_credential=True,
        )
        assert cred is not None and raw_secret is not None
        old_bearer = f"Bearer {cred.key_id}.{raw_secret}"

        # PATCH integration config & name cleanly
        patch_resp = owner_client.patch(
            f"/api/v1/organizations/{org.slug}/integrations/{integration.id}/",
            {
                "name": "Checkout OTLP Updated",
                "config": {
                    "expected_service_name": "checkout-api",
                    "strict_resource_match": True,
                    "enable_logs": True,
                    "enable_metrics": False,
                },
            },
            format="json",
        )
        assert patch_resp.status_code == 200
        assert patch_resp.json()["integration"]["name"] == "Checkout OTLP Updated"
        assert patch_resp.json()["integration"]["config"]["strict_resource_match"] is True

        # Non-archived restore fails cleanly
        non_archived_resp = owner_client.post(
            f"/api/v1/organizations/{org.slug}/integrations/{integration.id}/restore/",
            {"status": "disabled"},
            format="json",
        )
        assert non_archived_resp.status_code == 400

        # Archive (soft-delete) integration -> hidden from default list, visible with include_archived=true
        del_resp = owner_client.delete(
            f"/api/v1/organizations/{org.slug}/integrations/{integration.id}/"
        )
        assert del_resp.status_code == 200
        assert del_resp.json()["integration"]["status"] == ServiceIntegration.Status.ARCHIVED

        default_list = owner_client.get(f"/api/v1/organizations/{org.slug}/integrations/")
        assert default_list.status_code == 200
        assert len(default_list.json()["results"]) == 0

        archived_list = owner_client.get(
            f"/api/v1/organizations/{org.slug}/integrations/?include_archived=true"
        )
        assert archived_list.status_code == 200
        assert [row["id"] for row in archived_list.json()["results"]] == [str(integration.id)]

        # Viewer cannot restore archived integration
        viewer_restore = viewer_client.post(
            f"/api/v1/organizations/{org.slug}/integrations/{integration.id}/restore/",
            {"status": "disabled"},
            format="json",
        )
        assert viewer_restore.status_code == 403

        # Restore archived integration cleanly; old revoked credential must stay revoked
        restore_resp = owner_client.post(
            f"/api/v1/organizations/{org.slug}/integrations/{integration.id}/restore/",
            {"status": "active"},
            format="json",
        )
        assert restore_resp.status_code == 200
        assert restore_resp.json()["integration"]["status"] == ServiceIntegration.Status.ACTIVE

        cred.refresh_from_db()
        assert cred.status == IntegrationCredential.Status.REVOKED
        assert cred.revoked_at is not None

        machine = APIClient()
        old_ingest = machine.post(
            "/api/v1/otlp/v1/logs",
            data=json.dumps(_make_otlp_logs_json(message="Should fail with revoked key")),
            content_type="application/json",
            HTTP_AUTHORIZATION=old_bearer,
        )
        assert old_ingest.status_code == 401

        # Archiving the integration again and creating a replacement blocks duplicate restore
        assert (
            owner_client.delete(
                f"/api/v1/organizations/{org.slug}/integrations/{integration.id}/"
            ).status_code
            == 200
        )
        replacement, _, _ = create_opentelemetry_integration(
            organization=org,
            actor=owner,
            service_id=svc.id,
            environment_id=staging.id,
            name="Replacement OTLP",
            create_credential=False,
        )
        dup_restore = owner_client.post(
            f"/api/v1/organizations/{org.slug}/integrations/{integration.id}/restore/",
            {"status": "disabled"},
            format="json",
        )
        assert dup_restore.status_code == 400

        # Clean up replacement and verify archived service blocks restore
        assert (
            owner_client.delete(
                f"/api/v1/organizations/{org.slug}/integrations/{replacement.id}/"
            ).status_code
            == 200
        )
        assert (
            owner_client.post(
                f"/api/v1/organizations/{org.slug}/services/{svc.id}/archive/",
                {},
                format="json",
            ).status_code
            == 200
        )
        svc_archived_restore = owner_client.post(
            f"/api/v1/organizations/{org.slug}/integrations/{integration.id}/restore/",
            {"status": "disabled"},
            format="json",
        )
        assert svc_archived_restore.status_code == 400


@pytest.mark.django_db
@override_settings(
    CACHES={
        "default": {
            "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
            "LOCATION": "otlp-dynamic-throttle-test",
        }
    },
    REST_FRAMEWORK={
        **settings.REST_FRAMEWORK,
        "DEFAULT_THROTTLE_RATES": {
            **settings.REST_FRAMEWORK["DEFAULT_THROTTLE_RATES"],
            "telemetry_otlp": "2/minute",
        },
    },
)
def test_otlp_ingestion_throttle_respects_dynamic_settings_override() -> None:
    """OtlpIngestionThrottle honors runtime DEFAULT_THROTTLE_RATES overrides."""
    cache.clear()
    client = APIClient()
    for _ in range(2):
        resp = client.post(
            "/api/v1/otlp/v1/logs",
            data=b"{}",
            content_type="application/json",
        )
        assert resp.status_code == 401
    throttled = client.post(
        "/api/v1/otlp/v1/logs",
        data=b"{}",
        content_type="application/json",
    )
    assert throttled.status_code == 429
    assert "Retry-After" in throttled.headers

