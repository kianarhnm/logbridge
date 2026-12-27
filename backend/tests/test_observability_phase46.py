"""Phase 4.6 regression and feature tests for Observability, Golden Signals, Tracing, Metrics Explorer & Anomalies."""

from __future__ import annotations

import hashlib
import json
import math
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta

import pytest
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from opentelemetry.proto.collector.trace.v1.trace_service_pb2 import (
    ExportTraceServiceRequest,
)
from opentelemetry.proto.common.v1.common_pb2 import AnyValue, KeyValue
from opentelemetry.proto.resource.v1.resource_pb2 import Resource
from opentelemetry.proto.trace.v1.trace_pb2 import ResourceSpans, ScopeSpans, Span, Status
from rest_framework.test import APIClient

from apps.accounts.models import User as AccountUser
from apps.accounts.tokens import issue_token_pair_for_user
from apps.alerts.models import Alert, AlertRule, AlertRuleEvaluation
from apps.alerts.services import create_alert_rule, evaluate_organization_alert_rules
from apps.integrations.models import IntegrationCredential, ServiceIntegration
from apps.integrations.services import create_opentelemetry_integration
from apps.integrations.validators import OPENTELEMETRY_DEFINITION_CODE
from apps.monitoring.models import OrganizationModule
from apps.monitoring.services import (
    activate_organization_module,
    assign_service_monitoring_module,
)
from apps.organizations.models import Organization, OrganizationMembership
from apps.organizations.operations_overview import get_unified_operations_overview
from apps.rbac.catalog import CanonicalModule, ScopeType
from apps.rbac.resource_access import DatabaseResourceAccessPolicy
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
from apps.services.models import Environment, Service
from apps.services.services import (
    create_environment,
    create_service,
    create_service_dependency,
)
from apps.slos.services import create_slo
from apps.telemetry.models import (
    LogEvent,
    MetricPoint,
    MetricSeries,
    RawTelemetryRecord,
    TraceSpan,
)
from apps.telemetry.observability import _evaluate_series_anomaly
from apps.telemetry.services import list_log_events, list_metric_series

User = get_user_model()


def _create_verified_user(*, email: str, password: str = "StrongPhase46Pass!2026") -> AccountUser:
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


def _sha256(seed: str) -> str:
    return hashlib.sha256(seed.encode("utf-8")).hexdigest()


def _owner_membership(org: Organization, owner: AccountUser) -> OrganizationMembership:
    return OrganizationMembership.objects.get(organization=org, user=owner)


@dataclass(frozen=True)
class _OtelServiceFixture:
    service: Service
    staging: Environment
    prod: Environment
    stg_token: str
    prd_token: str
    stg_integration: ServiceIntegration
    stg_credential: IntegrationCredential
    prd_integration: ServiceIntegration
    prd_credential: IntegrationCredential


def _create_raw_record(
    *,
    org: Organization,
    service: Service,
    environment: Environment,
    integration: ServiceIntegration,
    credential: IntegrationCredential,
    seed: str,
) -> RawTelemetryRecord:
    payload = {"seed": seed}
    encoded = json.dumps(payload, sort_keys=True).encode("utf-8")
    return RawTelemetryRecord.objects.create(
        organization=org,
        service=service,
        environment=environment,
        integration=integration,
        integration_credential=credential,
        content_type="application/json",
        payload_bytes=len(encoded),
        payload=payload,
        payload_hash=_sha256(f"raw:{seed}"),
    )


def _create_log_event(
    *,
    org: Organization,
    service: Service,
    environment: Environment,
    integration: ServiceIntegration,
    credential: IntegrationCredential,
    seed: str,
    event_type: str,
    severity: str,
    message: str,
    occurred_at: datetime,
    source_event_id: str | None = None,
    attributes: dict[str, object] | None = None,
    source: str = OPENTELEMETRY_DEFINITION_CODE,
) -> LogEvent:
    raw_record = _create_raw_record(
        org=org,
        service=service,
        environment=environment,
        integration=integration,
        credential=credential,
        seed=seed,
    )
    return LogEvent.objects.create(
        organization=org,
        service=service,
        environment=environment,
        raw_record=raw_record,
        integration=integration,
        monitoring_module=CanonicalModule.SOFTWARE,
        source=source,
        source_event_id=source_event_id or seed,
        event_type=event_type,
        severity=severity,
        message=message,
        occurred_at=occurred_at,
        received_at=occurred_at,
        attributes=attributes or {},
        fingerprint=_sha256(f"log:{seed}"),
    )


def _setup_service_with_otel(
    *,
    owner: AccountUser,
    org: Organization,
    service_name: str,
) -> _OtelServiceFixture:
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
    if not OrganizationModule.objects.filter(
        organization=org,
        module_code=CanonicalModule.SOFTWARE,
        is_active=True,
    ).exists():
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
    stg_integration, stg_cred, stg_secret = create_opentelemetry_integration(
        organization=org,
        actor=owner,
        service_id=service.id,
        environment_id=staging.id,
        name=f"{service.slug}-stg-otel",
        config={"enable_logs": True, "enable_metrics": True, "enable_traces": True},
        create_credential=True,
    )
    prd_integration, prd_cred, prd_secret = create_opentelemetry_integration(
        organization=org,
        actor=owner,
        service_id=service.id,
        environment_id=prod.id,
        name=f"{service.slug}-prd-otel",
        config={"enable_logs": True, "enable_metrics": True, "enable_traces": True},
        create_credential=True,
    )
    assert stg_cred is not None and stg_secret
    assert prd_cred is not None and prd_secret
    return _OtelServiceFixture(
        service=service,
        staging=staging,
        prod=prod,
        stg_token=f"{stg_cred.key_id}.{stg_secret}",
        prd_token=f"{prd_cred.key_id}.{prd_secret}",
        stg_integration=stg_integration,
        stg_credential=stg_cred,
        prd_integration=prd_integration,
        prd_credential=prd_cred,
    )


def _build_trace_protobuf_bytes(
    *,
    trace_id_hex: str,
    root_span_hex: str,
    child_span_hex: str,
    start_ns: int,
    root_dur_ns: int,
    child_dur_ns: int,
    service_name: str = "checkout-api",
    child_error: bool = False,
) -> bytes:
    req = ExportTraceServiceRequest(
        resource_spans=[
            ResourceSpans(
                resource=Resource(
                    attributes=[
                        KeyValue(key="service.name", value=AnyValue(string_value=service_name))
                    ]
                ),
                scope_spans=[
                    ScopeSpans(
                        spans=[
                            Span(
                                trace_id=bytes.fromhex(trace_id_hex),
                                span_id=bytes.fromhex(root_span_hex),
                                name="POST /v1/checkout",
                                kind=Span.SPAN_KIND_SERVER,
                                start_time_unix_nano=start_ns,
                                end_time_unix_nano=start_ns + root_dur_ns,
                                status=Status(code=Status.STATUS_CODE_OK),
                                attributes=[
                                    KeyValue(key="http.route", value=AnyValue(string_value="/v1/checkout"))
                                ],
                            ),
                            Span(
                                trace_id=bytes.fromhex(trace_id_hex),
                                span_id=bytes.fromhex(child_span_hex),
                                parent_span_id=bytes.fromhex(root_span_hex),
                                name="postgres.query orders",
                                kind=Span.SPAN_KIND_CLIENT,
                                start_time_unix_nano=start_ns + 10_000_000,
                                end_time_unix_nano=start_ns + 10_000_000 + child_dur_ns,
                                status=Status(
                                    code=(
                                        Status.STATUS_CODE_ERROR
                                        if child_error
                                        else Status.STATUS_CODE_OK
                                    ),
                                    message="deadlock detected" if child_error else "",
                                ),
                                attributes=[
                                    KeyValue(key="db.system", value=AnyValue(string_value="postgresql"))
                                ],
                            ),
                        ]
                    )
                ],
            )
        ]
    )
    return req.SerializeToString()


@pytest.mark.django_db
def test_regression_operations_overview_policy_and_telemetry_rbac_pagination() -> None:
    """Covers Bug #1 (resource_access_policy in operations_overview) and Bug #3 (SQL RBAC before slicing)."""
    sync_permission_catalog()
    owner = _create_verified_user(email="bugreg.owner@example.com")
    stg_user = _create_verified_user(email="bugreg.stg@example.com")

    owner_client = _auth_client(owner)
    org = _create_org_via_api(owner_client, name="BugReg Org", slug="bugreg-org")
    owner_mem = _owner_membership(org, owner)
    stg_mem = _add_member(org, stg_user)

    fx = _setup_service_with_otel(
        owner=owner,
        org=org,
        service_name="Orders API",
    )
    svc, stg, prd = fx.service, fx.staging, fx.prod

    # Grant stg_user service.view on svc (parent grant required before environment grant)
    # and telemetry view ONLY on staging (production is restricted by default)
    svc_role = create_custom_role(
        organization=org,
        actor=owner,
        actor_membership=owner_mem,
        name="Orders Service Reader",
        scope_type=ScopeType.SERVICE,
        permission_codes=["service.view"],
    )
    svc_grant = grant_service_access(
        organization=org,
        actor=owner,
        service_id=svc.id,
        organization_membership_id=stg_mem.id,
    )
    assign_role_to_service_grant(
        organization=org,
        actor=owner,
        service_id=svc.id,
        grant_id=svc_grant.id,
        role_id=svc_role.id,
    )
    env_role = create_custom_role(
        organization=org,
        actor=owner,
        actor_membership=owner_mem,
        name="Staging Telemetry Reader",
        scope_type=ScopeType.ENVIRONMENT,
        permission_codes=[
            "environment.view",
            "telemetry.logs.view",
            "telemetry.metrics.view",
        ],
    )
    grant = grant_environment_access(
        organization=org,
        actor=owner,
        environment_id=stg.id,
        organization_membership_id=stg_mem.id,
    )
    assign_role_to_environment_grant(
        organization=org,
        actor=owner,
        environment_id=stg.id,
        grant_id=grant.id,
        role_id=env_role.id,
    )

    # Seed 2 permitted staging logs/series and 5 NEWER restricted production logs/series
    now = timezone.now()
    for idx in range(2):
        _create_log_event(
            org=org,
            service=svc,
            environment=stg,
            integration=fx.stg_integration,
            credential=fx.stg_credential,
            seed=f"bugreg-stg-{idx}",
            source_event_id=f"stg-{idx}",
            event_type="http.log",
            severity=LogEvent.Severity.INFO,
            message=f"staging ok {idx}",
            occurred_at=now - timedelta(minutes=20 + idx),
        )
        MetricSeries.objects.create(
            organization=org,
            service=svc,
            environment=stg,
            monitoring_module=CanonicalModule.SOFTWARE,
            source=OPENTELEMETRY_DEFINITION_CODE,
            name=f"stg.metric.{idx}",
            metric_type=MetricSeries.MetricType.GAUGE,
            series_fingerprint=_sha256(f"stg-sfp-{idx}"),
            last_point_at=now - timedelta(minutes=20 + idx),
            last_value=10.0,
        )

    for idx in range(5):
        _create_log_event(
            org=org,
            service=svc,
            environment=prd,
            integration=fx.prd_integration,
            credential=fx.prd_credential,
            seed=f"bugreg-prd-{idx}",
            source_event_id=f"prd-{idx}",
            event_type="http.log",
            severity=LogEvent.Severity.ERROR,
            message=f"secret prod failure {idx}",
            occurred_at=now - timedelta(minutes=idx),
        )
        MetricSeries.objects.create(
            organization=org,
            service=svc,
            environment=prd,
            monitoring_module=CanonicalModule.SOFTWARE,
            source=OPENTELEMETRY_DEFINITION_CODE,
            name=f"prd.metric.{idx}",
            metric_type=MetricSeries.MetricType.GAUGE,
            series_fingerprint=_sha256(f"prd-sfp-{idx}"),
            last_point_at=now - timedelta(minutes=idx),
            last_value=99.0,
        )

    # Bug #3: Even with limit=2, stg_user still gets both permitted staging rows instead of 0!
    logs_visible = list_log_events(organization=org, actor=stg_user, limit=2)
    assert len(logs_visible) == 2
    assert all(ev.environment_id == stg.id for ev in logs_visible)

    series_visible = list_metric_series(organization=org, actor=stg_user, limit=2)
    assert len(series_visible) == 2
    assert all(s.environment_id == stg.id for s in series_visible)

    # Bug #1: get_unified_operations_overview with explicit DatabaseResourceAccessPolicy runs cleanly
    org_view_role = create_custom_role(
        organization=org,
        actor=owner,
        actor_membership=owner_mem,
        name="Org Ops Viewer",
        scope_type=ScopeType.ORGANIZATION,
        permission_codes=["organization.view"],
    )
    assign_role_to_membership(
        organization=org,
        actor=owner,
        actor_membership=owner_mem,
        membership_id=stg_mem.id,
        role_id=org_view_role.id,
    )
    policy = DatabaseResourceAccessPolicy()
    overview = get_unified_operations_overview(
        organization=org,
        actor=stg_user,
        range_key="24h",
        resource_access_policy=policy,
    )
    assert overview["telemetry"]["log_events_count"] == 2
    assert overview["telemetry"]["error_log_events_count"] == 0


@pytest.mark.django_db
def test_regression_interleaved_multi_slo_consecutive_breaches_not_starved() -> None:
    """Covers Bug #2: 30 interleaved evaluations for another SLO must not mask target SLO's consecutive breach streak."""
    sync_permission_catalog()
    owner = _create_verified_user(email="consec.owner@example.com")
    owner_client = _auth_client(owner)
    org = _create_org_via_api(owner_client, name="Consec Ops", slug="consec-ops")
    fx = _setup_service_with_otel(owner=owner, org=org, service_name="Pay Core")
    svc, stg = fx.service, fx.staging

    slo_a = create_slo(
        organization=org,
        actor=owner,
        service_id=svc.id,
        environment_id=stg.id,
        name="SLO A",
        sli_type="availability",
        target_pct=99.0,
        window_days=7,
        evaluation_config={"alerting_enabled": False, "telemetry_source": "logs"},
    )["slo"]
    slo_b = create_slo(
        organization=org,
        actor=owner,
        service_id=svc.id,
        environment_id=stg.id,
        name="SLO B",
        sli_type="availability",
        target_pct=99.0,
        window_days=7,
        evaluation_config={"alerting_enabled": False, "telemetry_source": "logs"},
    )["slo"]

    rule = create_alert_rule(
        organization=org,
        actor=owner,
        service_id=svc.id,
        environment_id=stg.id,
        name="Consecutive SLO Breach",
        rule_type=AlertRule.RuleType.SLO_COMPLIANCE,
        condition_config={
            "slo_id": str(slo_a.id),
            "breach_statuses": ["breaching", "exhausted"],
            "min_events": 1,
            "consecutive_breaches": 2,
        },
        severity=LogEvent.Severity.ERROR,
    )

    now = timezone.now()
    # Prior matching breach for SLO A
    prior_a = AlertRuleEvaluation.objects.create(
        organization=org,
        rule=rule,
        evaluation_source=AlertRuleEvaluation.EvaluationSource.SLO_EVALUATION,
        outcome=AlertRuleEvaluation.Outcome.NOT_MATCHED,
        matched=False,
        metric_snapshot={"scope_key": f"slo:{slo_a.id}", "condition_met": True},
    )
    AlertRuleEvaluation.objects.filter(pk=prior_a.pk).update(created_at=now - timedelta(minutes=15))

    # 30 interleaved evaluations for SLO B (noise/other scopes)
    for i in range(30):
        noise_ev = AlertRuleEvaluation.objects.create(
            organization=org,
            rule=rule,
            evaluation_source=AlertRuleEvaluation.EvaluationSource.SLO_EVALUATION,
            outcome=AlertRuleEvaluation.Outcome.NOT_MATCHED,
            matched=False,
            metric_snapshot={"scope_key": f"slo:{slo_b.id}", "condition_met": False},
        )
        AlertRuleEvaluation.objects.filter(pk=noise_ev.pk).update(
            created_at=now - timedelta(minutes=10) + timedelta(seconds=i)
        )

    # Seed 20 real logs (15 INFO, 5 ERROR -> 75% < 99% target -> live exhausted evaluation)
    for i in range(20):
        is_err = i >= 15
        _create_log_event(
            org=org,
            service=svc,
            environment=stg,
            integration=fx.stg_integration,
            credential=fx.stg_credential,
            seed=f"consec-log-{i}",
            event_type="http.request",
            severity=LogEvent.Severity.ERROR if is_err else LogEvent.Severity.INFO,
            message=f"payment {'error' if is_err else 'ok'} {i}",
            occurred_at=now - timedelta(minutes=5) + timedelta(seconds=i),
        )

    summary = evaluate_organization_alert_rules(organization=org, actor=owner, rule_id=rule.id)
    assert summary["outcome_counts"].get(AlertRuleEvaluation.Outcome.CREATED_ALERT) == 1
    assert Alert.objects.filter(organization=org, rule=rule).count() == 1


@pytest.mark.django_db
def test_otlp_traces_protobuf_json_dedup_disable_and_hard_delete_protection() -> None:
    """OTLP v1/traces ingests Protobuf & JSON TraceSpans, deduplicates retries, enforces enable_traces, and blocks delete."""
    sync_permission_catalog()
    owner = _create_verified_user(email="trace.owner@example.com")
    owner_client = _auth_client(owner)
    org = _create_org_via_api(owner_client, name="Trace Ops", slug="trace-ops")
    fx = _setup_service_with_otel(
        owner=owner,
        org=org,
        service_name="Checkout API",
    )
    svc, stg, stg_token, integration = fx.service, fx.staging, fx.stg_token, fx.stg_integration

    now = timezone.now()
    start_ns = int(now.timestamp() * 1_000_000_000) - 2_000_000_000
    pb_bytes = _build_trace_protobuf_bytes(
        trace_id_hex="0102030405060708090a0b0c0d0e0f10",
        root_span_hex="1112131415161718",
        child_span_hex="2122232425262728",
        start_ns=start_ns,
        root_dur_ns=850_000_000,
        child_dur_ns=650_000_000,
        child_error=True,
    )

    machine = APIClient()
    # Protobuf request
    pb_resp = machine.post(
        "/api/v1/otlp/v1/traces",
        data=pb_bytes,
        content_type="application/x-protobuf",
        HTTP_AUTHORIZATION=f"Bearer {stg_token}",
    )
    assert pb_resp.status_code == 200
    assert TraceSpan.objects.filter(organization=org, service=svc, environment=stg).count() == 2

    # Retry identical Protobuf batch -> idempotent deduplication
    retry_resp = machine.post(
        "/api/v1/otlp/v1/traces",
        data=pb_bytes,
        content_type="application/x-protobuf",
        HTTP_AUTHORIZATION=f"Bearer {stg_token}",
    )
    assert retry_resp.status_code == 200
    assert TraceSpan.objects.filter(organization=org).count() == 2

    # JSON OTLP trace batch
    json_payload = {
        "resourceSpans": [
            {
                "resource": {
                    "attributes": [{"key": "service.name", "value": {"stringValue": "checkout-api"}}]
                },
                "scopeSpans": [
                    {
                        "spans": [
                            {
                                "traceId": "abcdefabcdefabcdefabcdefabcdef01",
                                "spanId": "aaaabbbbccccdddd",
                                "name": "GET /health",
                                "kind": 2,
                                "startTimeUnixNano": str(start_ns),
                                "endTimeUnixNano": str(start_ns + 25_000_000),
                                "status": {"code": 1},
                            }
                        ]
                    }
                ],
            }
        ]
    }
    json_resp = machine.post(
        "/api/v1/otlp/v1/traces",
        data=json.dumps(json_payload),
        content_type="application/json",
        HTTP_AUTHORIZATION=f"Bearer {stg_token}",
    )
    assert json_resp.status_code == 200
    assert TraceSpan.objects.filter(organization=org).count() == 3

    # Hard-delete protection
    span = TraceSpan.objects.filter(organization=org).first()
    assert span is not None
    with pytest.raises(DjangoValidationError):
        span.delete()

    # Disabling enable_traces rejects trace ingestion with 403
    integration.config = {**(integration.config or {}), "enable_traces": False}
    integration.save(update_fields=["config"])
    disabled_resp = machine.post(
        "/api/v1/otlp/v1/traces",
        data=pb_bytes,
        content_type="application/x-protobuf",
        HTTP_AUTHORIZATION=f"Bearer {stg_token}",
    )
    assert disabled_resp.status_code == 403


@pytest.mark.django_db
def test_phase46_golden_signals_metrics_logs_traces_anomalies_and_rbac_isolation() -> None:
    """Comprehensive Phase 4.6 API validation covering Golden Signals, Explorer, Logs, Traces, Anomalies & RBAC."""
    sync_permission_catalog()
    owner = _create_verified_user(email="obs46.owner@example.com")
    stg_viewer = _create_verified_user(email="obs46.stg@example.com")
    outsider = _create_verified_user(email="obs46.out@example.com")

    owner_client = _auth_client(owner)
    stg_client = _auth_client(stg_viewer)
    outsider_client = _auth_client(outsider)

    org = _create_org_via_api(owner_client, name="Obs 46 Org", slug="obs-46")
    _create_org_via_api(outsider_client, name="Outsider Org", slug="outsider-46")
    owner_mem = _owner_membership(org, owner)
    stg_mem = _add_member(org, stg_viewer)

    fx_api = _setup_service_with_otel(
        owner=owner,
        org=org,
        service_name="Gateway API",
    )
    svc_api, stg_env, _prd_env, stg_token, prd_token = (
        fx_api.service,
        fx_api.staging,
        fx_api.prod,
        fx_api.stg_token,
        fx_api.prd_token,
    )
    svc_hidden = _setup_service_with_otel(
        owner=owner,
        org=org,
        service_name="Secret Vault",
    ).service
    create_service_dependency(
        organization=org,
        actor=owner,
        source_service_id=svc_api.id,
        target_service_id=svc_hidden.id,
    )

    # Grant stg_viewer service.view on svc_api (parent grant) and observability permissions ONLY on stg_env
    svc_view_role = create_custom_role(
        organization=org,
        actor=owner,
        actor_membership=owner_mem,
        name="Gateway Service Viewer",
        scope_type=ScopeType.SERVICE,
        permission_codes=["service.view"],
    )
    svc_grant = grant_service_access(
        organization=org,
        actor=owner,
        service_id=svc_api.id,
        organization_membership_id=stg_mem.id,
    )
    assign_role_to_service_grant(
        organization=org,
        actor=owner,
        service_id=svc_api.id,
        grant_id=svc_grant.id,
        role_id=svc_view_role.id,
    )
    env_role = create_custom_role(
        organization=org,
        actor=owner,
        actor_membership=owner_mem,
        name="Gateway Staging Observability",
        scope_type=ScopeType.ENVIRONMENT,
        permission_codes=[
            "environment.view",
            "telemetry.logs.view",
            "telemetry.metrics.view",
            "alerts.view",
        ],
    )
    env_grant = grant_environment_access(
        organization=org,
        actor=owner,
        environment_id=stg_env.id,
        organization_membership_id=stg_mem.id,
    )
    assign_role_to_environment_grant(
        organization=org,
        actor=owner,
        environment_id=stg_env.id,
        grant_id=env_grant.id,
        role_id=env_role.id,
    )

    # 1) No telemetry -> Golden Signals returns "unavailable" (NOT synthetic 0%)
    empty_gs = owner_client.get(
        f"/api/v1/organizations/{org.slug}/observability/services/{svc_api.id}/golden-signals/?range=24h"
    )
    assert empty_gs.status_code == 200
    assert empty_gs.json()["signals"]["error_rate"]["status"] == "unavailable"
    assert empty_gs.json()["signals"]["error_rate"]["error_rate_pct"] is None
    assert empty_gs.json()["signals"]["latency"]["status"] == "unavailable"

    # Insufficient history -> anomalies return analysis_status="insufficient_history"
    empty_anom = owner_client.get(
        f"/api/v1/organizations/{org.slug}/observability/anomalies/?service_id={svc_api.id}&range=24h"
    )
    assert empty_anom.status_code == 200
    assert empty_anom.json()["analysis_status"] == "insufficient_history"

    # 2) Seed 6 hourly buckets of latency metrics (5 normal ~100ms, latest spike 650ms) + healthy 0% error logs
    now = timezone.now()
    lat_series = MetricSeries.objects.create(
        organization=org,
        service=svc_api,
        environment=stg_env,
        monitoring_module=CanonicalModule.SOFTWARE,
        source=OPENTELEMETRY_DEFINITION_CODE,
        name="http.server.duration",
        unit="ms",
        metric_type=MetricSeries.MetricType.GAUGE,
        attributes={"http.route": "/checkout"},
        series_fingerprint=_sha256("lat-stg-fp"),
        last_point_at=now,
        last_value=650.0,
    )
    sat_series = MetricSeries.objects.create(
        organization=org,
        service=svc_api,
        environment=stg_env,
        monitoring_module=CanonicalModule.SOFTWARE,
        source=OPENTELEMETRY_DEFINITION_CODE,
        name="process.cpu.utilization",
        unit="ratio",
        metric_type=MetricSeries.MetricType.GAUGE,
        series_fingerprint=_sha256("cpu-stg-fp"),
        last_point_at=now,
        last_value=0.45,
    )
    for idx, val in enumerate([100.0, 102.0, 98.0, 104.0, 101.0]):
        MetricPoint.objects.create(
            organization=org,
            service=svc_api,
            environment=stg_env,
            series=lat_series,
            value=val,
            timestamp=now - timedelta(hours=6 - idx),
            point_fingerprint=_sha256(f"lat-base-{idx}"),
        )
    MetricPoint.objects.create(
        organization=org,
        service=svc_api,
        environment=stg_env,
        series=lat_series,
        value=650.0,
        timestamp=now - timedelta(minutes=10),
        point_fingerprint=_sha256("lat-spike"),
    )
    MetricPoint.objects.create(
        organization=org,
        service=svc_api,
        environment=stg_env,
        series=sat_series,
        value=0.45,
        timestamp=now - timedelta(minutes=10),
        point_fingerprint=_sha256("cpu-sample"),
    )

    # Healthy logs in staging carrying trace_id (0 errors -> real 0.0% error rate)
    stg_trace_id = "0102030405060708090a0b0c0d0e0f10"
    for idx in range(3):
        _create_log_event(
            org=org,
            service=svc_api,
            environment=stg_env,
            integration=fx_api.stg_integration,
            credential=fx_api.stg_credential,
            seed=f"ok-log-{idx}",
            source_event_id=f"ok-log-{idx}",
            event_type="otlp.log",
            severity=LogEvent.Severity.INFO,
            message=f"Checkout completed step {idx}",
            occurred_at=now - timedelta(minutes=5 + idx),
            attributes={"otel.trace_id": stg_trace_id, "order_id": f"ord-{idx}"},
        )

    # Restricted production trace & error log (must remain completely invisible to stg_viewer)
    prd_trace_id = "ffeeddccbbaa99887766554433221100"
    machine = APIClient()
    stg_pb = _build_trace_protobuf_bytes(
        trace_id_hex=stg_trace_id,
        root_span_hex="1111222233334444",
        child_span_hex="5555666677778888",
        start_ns=int((now - timedelta(minutes=6)).timestamp() * 1_000_000_000),
        root_dur_ns=420_000_000,
        child_dur_ns=300_000_000,
    )
    prd_pb = _build_trace_protobuf_bytes(
        trace_id_hex=prd_trace_id,
        root_span_hex="9999aaaabbbbcccc",
        child_span_hex="ddddeeeeffff0000",
        start_ns=int((now - timedelta(minutes=3)).timestamp() * 1_000_000_000),
        root_dur_ns=900_000_000,
        child_dur_ns=700_000_000,
        child_error=True,
    )
    assert (
        machine.post(
            "/api/v1/otlp/v1/traces",
            data=stg_pb,
            content_type="application/x-protobuf",
            HTTP_AUTHORIZATION=f"Bearer {stg_token}",
        ).status_code
        == 200
    )
    assert (
        machine.post(
            "/api/v1/otlp/v1/traces",
            data=prd_pb,
            content_type="application/x-protobuf",
            HTTP_AUTHORIZATION=f"Bearer {prd_token}",
        ).status_code
        == 200
    )

    # Golden signals on staging shows 0.0% real error rate + saturation 45% + latency metrics
    stg_gs = stg_client.get(
        f"/api/v1/organizations/{org.slug}/observability/services/{svc_api.id}/golden-signals/?range=24h"
    )
    assert stg_gs.status_code == 200
    sigs = stg_gs.json()["signals"]
    assert sigs["error_rate"]["status"] == "available"
    assert sigs["error_rate"]["error_rate_pct"] == 0.0
    assert sigs["latency"]["status"] == "available"
    assert sigs["saturation"]["status"] == "available"
    assert math.isclose(sigs["saturation"]["avg_value"], 45.0, rel_tol=1e-2)
    assert sigs["saturation"]["dimensions"]["cpu"]["unit"] == "%"

    # Metrics Explorer: attribute grouping + period comparison
    exp_resp = stg_client.get(
        f"/api/v1/organizations/{org.slug}/observability/metrics/explorer/?service_id={svc_api.id}&aggregation=max&group_by=attribute:http.route&compare=previous_period&range=24h"
    )
    assert exp_resp.status_code == 200
    exp_body = exp_resp.json()
    assert exp_body["status"] == "available"
    assert exp_body["aggregation"] == "max"
    assert any(g["group_key"] == "http.route=/checkout" for g in exp_body["groups"])
    assert exp_body["comparison"]["enabled"] is True

    # Log Intelligence: owner seeds repeating error pattern in staging & checks clustering
    for idx in range(3):
        _create_log_event(
            org=org,
            service=svc_api,
            environment=stg_env,
            integration=fx_api.stg_integration,
            credential=fx_api.stg_credential,
            seed=f"err-pat-{idx}",
            source_event_id=f"err-pat-{idx}",
            event_type="db.timeout",
            severity=LogEvent.Severity.ERROR,
            message=f"Connection timeout after {300 + idx}ms on shard {idx}",
            occurred_at=now - timedelta(minutes=2 + idx),
        )
    intel_resp = stg_client.get(
        f"/api/v1/organizations/{org.slug}/observability/logs/intelligence/?service_id={svc_api.id}&range=24h"
    )
    assert intel_resp.status_code == 200
    intel_body = intel_resp.json()
    assert intel_body["severity_breakdown"]["error"] == 3
    assert intel_body["error_signatures"][0]["count"] == 3
    assert "raw_record" not in json.dumps(intel_body).lower()

    # Distributed Tracing: stg_viewer sees ONLY stg_trace_id, gets 403 on prd_trace_id
    traces_list = stg_client.get(
        f"/api/v1/organizations/{org.slug}/observability/traces/?range=24h"
    )
    assert traces_list.status_code == 200
    returned_tids = [t["trace_id"] for t in traces_list.json()["traces"]]
    assert stg_trace_id in returned_tids
    assert prd_trace_id not in returned_tids

    detail_ok = stg_client.get(
        f"/api/v1/organizations/{org.slug}/observability/traces/{stg_trace_id}/"
    )
    assert detail_ok.status_code == 200
    assert detail_ok.json()["span_count"] == 2
    assert detail_ok.json()["log_count"] == 3

    detail_forbidden = stg_client.get(
        f"/api/v1/organizations/{org.slug}/observability/traces/{prd_trace_id}/"
    )
    assert detail_forbidden.status_code == 403

    # Anomaly detection identifies the 650ms spike cleanly and distinguishes from confirmed incident
    anom_resp = stg_client.get(
        f"/api/v1/organizations/{org.slug}/observability/anomalies/?service_id={svc_api.id}&range=24h"
    )
    assert anom_resp.status_code == 200
    anom_body = anom_resp.json()
    assert anom_body["analysis_status"] == "evaluated"
    assert len(anom_body["anomalies"]) >= 1
    first_anom = anom_body["anomalies"][0]
    assert first_anom["classification"] == "statistical_anomaly"
    assert first_anom["is_confirmed_incident"] is False
    assert first_anom["direction"] == "spike"
    assert first_anom["z_score"] >= 2.2

    # Service Observability Workspace enforces dependency non-leakage (Secret Vault hidden for stg_viewer)
    svc_role = create_custom_role(
        organization=org,
        actor=owner,
        actor_membership=owner_mem,
        name="Dep View Gateway",
        scope_type=ScopeType.SERVICE,
        permission_codes=["dependency.view"],
    )
    assign_role_to_service_grant(
        organization=org,
        actor=owner,
        service_id=svc_api.id,
        grant_id=svc_grant.id,
        role_id=svc_role.id,
    )

    ws_resp = stg_client.get(
        f"/api/v1/organizations/{org.slug}/observability/services/{svc_api.id}/workspace/?range=24h"
    )
    assert ws_resp.status_code == 200
    ws_body = ws_resp.json()
    assert ws_body["dependencies"]["visible"] is True
    assert ws_body["dependencies"]["upstream"] == []
    assert "secret-vault" not in json.dumps(ws_body)

    # Cross-tenant isolation -> 404
    cross = outsider_client.get(
        f"/api/v1/organizations/{org.slug}/observability/golden-signals/"
    )
    assert cross.status_code == 404

    # Query-count bound check on service workspace
    with CaptureQueriesContext(connection) as ctx_ws:
        bounded_resp = owner_client.get(
            f"/api/v1/organizations/{org.slug}/observability/services/{svc_api.id}/workspace/?range=24h"
        )
        assert bounded_resp.status_code == 200
    assert len(ctx_ws) <= 65


@pytest.mark.django_db
def test_phase461_validation_sanitization_and_tracespan_scope_guards() -> None:
    """Phase 4.6.1: finite query params, strict OTLP trace IDs, nested list redaction & TraceSpan.clean() guards."""
    sync_permission_catalog()
    owner = _create_verified_user(email="p461.val.owner@example.com")
    owner_client = _auth_client(owner)
    org = _create_org_via_api(owner_client, name="P461 Val Org", slug="p461-val")
    fx = _setup_service_with_otel(owner=owner, org=org, service_name="Ingress API")

    # Non-finite min_duration_ms and empty group_by=attribute: must return 400
    for bad_dur in ("nan", "inf"):
        resp = owner_client.get(
            f"/api/v1/organizations/{org.slug}/observability/traces/?min_duration_ms={bad_dur}"
        )
        assert resp.status_code == 400

    empty_group = owner_client.get(
        f"/api/v1/organizations/{org.slug}/observability/metrics/explorer/?group_by=attribute:"
    )
    assert empty_group.status_code == 400

    # OTLP JSON batch: 3 malformed IDs rejected, 1 valid span accepted with nested list secret stripped
    now = timezone.now()
    start_ns = int((now - timedelta(minutes=1)).timestamp() * 1_000_000_000)
    end_ns = start_ns + 50_000_000
    batch_payload = {
        "resourceSpans": [
            {
                "scopeSpans": [
                    {
                        "spans": [
                            {
                                "traceId": "not-hex!",
                                "spanId": "1111111111111111",
                                "name": "bad-1",
                                "startTimeUnixNano": str(start_ns),
                                "endTimeUnixNano": str(end_ns),
                            },
                            {
                                "traceId": "<script>",
                                "spanId": "2222222222222222",
                                "name": "bad-2",
                                "startTimeUnixNano": str(start_ns),
                                "endTimeUnixNano": str(end_ns),
                            },
                            {
                                "traceId": "0" * 32,
                                "spanId": "3333333333333333",
                                "name": "bad-zero",
                                "startTimeUnixNano": str(start_ns),
                                "endTimeUnixNano": str(end_ns),
                            },
                            {
                                "traceId": "1234567890abcdef1234567890abcdef",
                                "spanId": "fedcba9876543210",
                                "name": "valid-span",
                                "kind": 2,
                                "startTimeUnixNano": str(start_ns),
                                "endTimeUnixNano": str(end_ns),
                                "status": {"code": 1},
                                "attributes": [
                                    {
                                        "key": "items",
                                        "value": {
                                            "arrayValue": {
                                                "values": [
                                                    {
                                                        "kvlistValue": {
                                                            "values": [
                                                                {
                                                                    "key": "password",
                                                                    "value": {"stringValue": "secret"},
                                                                },
                                                                {
                                                                    "key": "ok",
                                                                    "value": {"stringValue": "yes"},
                                                                },
                                                            ]
                                                        }
                                                    }
                                                ]
                                            }
                                        },
                                    }
                                ],
                            },
                        ]
                    }
                ]
            }
        ]
    }
    ingest_resp = APIClient().post(
        "/api/v1/otlp/v1/traces",
        data=json.dumps(batch_payload),
        content_type="application/json",
        HTTP_AUTHORIZATION=f"Bearer {fx.stg_token}",
    )
    assert ingest_resp.status_code == 200
    assert ingest_resp.json()["partialSuccess"]["rejectedSpans"] == 3
    assert TraceSpan.objects.filter(organization=org).count() == 1
    stored = TraceSpan.objects.get(organization=org)
    serialized_attrs = json.dumps(stored.attributes).lower()
    assert "password" not in serialized_attrs
    assert "secret" not in serialized_attrs
    assert "ok" in serialized_attrs and "yes" in serialized_attrs

    # TraceSpan.clean() guards
    prd_raw = _create_raw_record(
        org=org,
        service=fx.service,
        environment=fx.prod,
        integration=fx.prd_integration,
        credential=fx.prd_credential,
        seed="p461-prd-raw",
    )
    base_kwargs = {
        "organization": org,
        "service": fx.service,
        "environment": fx.staging,
        "trace_id": "a" * 32,
        "span_id": "b" * 16,
        "name": "span-check",
        "started_at": now - timedelta(seconds=2),
        "ended_at": now - timedelta(seconds=1),
        "duration_ms": 1000.0,
        "fingerprint": _sha256("p461-span-clean"),
    }
    for overrides in (
        {"trace_id": "not-hex!"},
        {"span_id": "0" * 16},
        {"resource_attributes": ["not-a-dict"]},
        {"raw_record": prd_raw},
        {"integration": fx.prd_integration},
    ):
        with pytest.raises(DjangoValidationError):
            TraceSpan(**(base_kwargs | overrides)).clean()


@pytest.mark.django_db
def test_phase461_rbac_slicing_and_golden_signal_math_regressions() -> None:
    """Phase 4.6.1: workspace env 403, correlation_id 403, golden signals math, SQL RBAC slicing, 404 vs 403 & anomaly bounds."""
    sync_permission_catalog()
    owner = _create_verified_user(email="p461.math.owner@example.com")
    stg_viewer = _create_verified_user(email="p461.math.stg@example.com")
    owner_client = _auth_client(owner)
    stg_client = _auth_client(stg_viewer)

    org = _create_org_via_api(owner_client, name="P461 Math Org", slug="p461-math")
    owner_mem = _owner_membership(org, owner)
    stg_mem = _add_member(org, stg_viewer)

    fx = _setup_service_with_otel(owner=owner, org=org, service_name="Billing API")
    fx_math = _setup_service_with_otel(owner=owner, org=org, service_name="Math Probe")

    svc_role = create_custom_role(
        organization=org,
        actor=owner,
        actor_membership=owner_mem,
        name="Billing Service Reader",
        scope_type=ScopeType.SERVICE,
        permission_codes=["service.view"],
    )
    svc_grant = grant_service_access(
        organization=org,
        actor=owner,
        service_id=fx.service.id,
        organization_membership_id=stg_mem.id,
    )
    assign_role_to_service_grant(
        organization=org,
        actor=owner,
        service_id=fx.service.id,
        grant_id=svc_grant.id,
        role_id=svc_role.id,
    )
    env_role = create_custom_role(
        organization=org,
        actor=owner,
        actor_membership=owner_mem,
        name="Billing Staging Obs",
        scope_type=ScopeType.ENVIRONMENT,
        permission_codes=[
            "environment.view",
            "telemetry.logs.view",
            "telemetry.metrics.view",
            "alerts.view",
        ],
    )
    env_grant = grant_environment_access(
        organization=org,
        actor=owner,
        environment_id=fx.staging.id,
        organization_membership_id=stg_mem.id,
    )
    assign_role_to_environment_grant(
        organization=org,
        actor=owner,
        environment_id=fx.staging.id,
        grant_id=env_grant.id,
        role_id=env_role.id,
    )

    # Unauthorized environment_id on service workspace -> 403
    ws_denied = stg_client.get(
        f"/api/v1/organizations/{org.slug}/observability/services/{fx.service.id}/workspace/?environment_id={fx.prod.id}"
    )
    assert ws_denied.status_code == 403

    # correlation_id-only log in restricted prod -> 403 (not 404)
    now = timezone.now()
    corr_id = "corr-restricted-prod-461"
    _create_log_event(
        org=org,
        service=fx.service,
        environment=fx.prod,
        integration=fx.prd_integration,
        credential=fx.prd_credential,
        seed="p461-corr-prd",
        event_type="http.request",
        severity=LogEvent.Severity.ERROR,
        message="restricted prod correlation log",
        occurred_at=now - timedelta(minutes=3),
        attributes={"correlation_id": corr_id},
    )
    corr_resp = stg_client.get(
        f"/api/v1/organizations/{org.slug}/observability/traces/{corr_id}/"
    )
    assert corr_resp.status_code == 403

    # Dedicated math probe service (no logs/spans so fallback cannot mask metrics)
    neg_traffic = MetricSeries.objects.create(
        organization=org,
        service=fx_math.service,
        environment=fx_math.staging,
        monitoring_module=CanonicalModule.SOFTWARE,
        source=OPENTELEMETRY_DEFINITION_CODE,
        name="http.requests.total",
        metric_type=MetricSeries.MetricType.GAUGE,
        series_fingerprint=_sha256("p461-neg-traffic"),
    )
    MetricPoint.objects.create(
        organization=org,
        service=fx_math.service,
        environment=fx_math.staging,
        series=neg_traffic,
        value=-5.0,
        timestamp=now - timedelta(minutes=5),
        point_fingerprint=_sha256("p461-neg-traffic-pt"),
    )
    sum_latency = MetricSeries.objects.create(
        organization=org,
        service=fx_math.service,
        environment=fx_math.staging,
        monitoring_module=CanonicalModule.SOFTWARE,
        source=OPENTELEMETRY_DEFINITION_CODE,
        name="http.server.duration",
        unit="ms",
        metric_type=MetricSeries.MetricType.SUM,
        series_fingerprint=_sha256("p461-sum-latency"),
    )
    MetricPoint.objects.create(
        organization=org,
        service=fx_math.service,
        environment=fx_math.staging,
        series=sum_latency,
        value=250.0,
        timestamp=now - timedelta(minutes=5),
        point_fingerprint=_sha256("p461-sum-latency-pt"),
    )
    cpu_ratio = MetricSeries.objects.create(
        organization=org,
        service=fx_math.service,
        environment=fx_math.staging,
        monitoring_module=CanonicalModule.SOFTWARE,
        source=OPENTELEMETRY_DEFINITION_CODE,
        name="process.cpu.utilization",
        unit="ratio",
        metric_type=MetricSeries.MetricType.GAUGE,
        series_fingerprint=_sha256("p461-cpu-ratio"),
    )
    for idx, val in enumerate((0.4, 1.2)):
        MetricPoint.objects.create(
            organization=org,
            service=fx_math.service,
            environment=fx_math.staging,
            series=cpu_ratio,
            value=val,
            timestamp=now - timedelta(minutes=4 + idx),
            point_fingerprint=_sha256(f"p461-cpu-ratio-{idx}"),
        )
    mem_unit_one = MetricSeries.objects.create(
        organization=org,
        service=fx_math.service,
        environment=fx_math.staging,
        monitoring_module=CanonicalModule.SOFTWARE,
        source=OPENTELEMETRY_DEFINITION_CODE,
        name="process.memory.usage",
        unit="1",
        metric_type=MetricSeries.MetricType.GAUGE,
        series_fingerprint=_sha256("p461-mem-one"),
    )
    for idx, val in enumerate((0.5, 5.0)):
        MetricPoint.objects.create(
            organization=org,
            service=fx_math.service,
            environment=fx_math.staging,
            series=mem_unit_one,
            value=val,
            timestamp=now - timedelta(minutes=4 + idx),
            point_fingerprint=_sha256(f"p461-mem-one-{idx}"),
        )

    math_gs = owner_client.get(
        f"/api/v1/organizations/{org.slug}/observability/services/{fx_math.service.id}/golden-signals/?range=24h"
    )
    assert math_gs.status_code == 200
    math_sigs = math_gs.json()["signals"]
    assert math_sigs["traffic"]["status"] == "unavailable"
    assert math_sigs["traffic"]["total_requests_or_events"] is None
    assert math_sigs["latency"]["status"] == "unavailable"
    assert math.isclose(math_sigs["saturation"]["dimensions"]["cpu"]["avg"], 80.0, rel_tol=1e-2)
    assert math_sigs["saturation"]["dimensions"]["cpu"]["unit"] == "%"
    assert math.isclose(math_sigs["saturation"]["dimensions"]["memory"]["avg"], 2.75, rel_tol=1e-2)
    assert math_sigs["saturation"]["dimensions"]["memory"]["unit"] == "1"

    # SQL-level RBAC before slicing on log intelligence correlated alerts
    rule = create_alert_rule(
        organization=org,
        actor=owner,
        service_id=fx.service.id,
        environment_id=None,
        name="Billing Errors",
        rule_type=AlertRule.RuleType.EVENT_MATCH,
        condition_config={"severity_in": ["error"]},
        severity=LogEvent.Severity.ERROR,
    )
    stg_alert = Alert.objects.create(
        organization=org,
        service=fx.service,
        environment=fx.staging,
        rule=rule,
        title="Older staging alert",
        status=Alert.Status.OPEN,
        first_detected_at=now - timedelta(minutes=45),
        last_detected_at=now - timedelta(minutes=40),
        fingerprint=_sha256("p461-stg-alert"),
    )
    for idx in range(26):
        Alert.objects.create(
            organization=org,
            service=fx.service,
            environment=fx.prod,
            rule=rule,
            title=f"Newer prod alert {idx}",
            status=Alert.Status.OPEN,
            first_detected_at=now - timedelta(minutes=2, seconds=idx),
            last_detected_at=now - timedelta(minutes=1, seconds=idx),
            fingerprint=_sha256(f"p461-prd-alert-{idx}"),
        )
    _create_log_event(
        org=org,
        service=fx.service,
        environment=fx.staging,
        integration=fx.stg_integration,
        credential=fx.stg_credential,
        seed="p461-stg-log",
        event_type="billing.error",
        severity=LogEvent.Severity.ERROR,
        message="staging billing error",
        occurred_at=now - timedelta(minutes=2),
    )
    intel_resp = stg_client.get(
        f"/api/v1/organizations/{org.slug}/observability/logs/intelligence/?service_id={fx.service.id}&range=24h"
    )
    assert intel_resp.status_code == 200
    correlated_ids = [a["id"] for a in intel_resp.json()["correlated_alerts"]]
    assert correlated_ids == [str(stg_alert.id)]

    # explore_metrics: permitted series outside environment filter -> 404 (not 403); unauthorized -> 403
    prd_series = MetricSeries.objects.create(
        organization=org,
        service=fx.service,
        environment=fx.prod,
        monitoring_module=CanonicalModule.SOFTWARE,
        source=OPENTELEMETRY_DEFINITION_CODE,
        name="billing.prod.latency",
        metric_type=MetricSeries.MetricType.GAUGE,
        series_fingerprint=_sha256("p461-prd-series"),
    )
    owner_mismatch = owner_client.get(
        f"/api/v1/organizations/{org.slug}/observability/metrics/explorer/?series_id={prd_series.id}&environment_id={fx.staging.id}&range=24h"
    )
    assert owner_mismatch.status_code == 404
    stg_forbidden_series = stg_client.get(
        f"/api/v1/organizations/{org.slug}/observability/metrics/explorer/?series_id={prd_series.id}&range=24h"
    )
    assert stg_forbidden_series.status_code == 403

    # Direct _evaluate_series_anomaly checks: bool/NaN/inf filtering, overflow safety, scoped IDs
    noisy_pts: list[tuple[datetime, float]] = [
        (now - timedelta(hours=7), True),  # type: ignore[list-item]
        (now - timedelta(hours=6), float("nan")),
        (now - timedelta(hours=5), float("inf")),
        (now - timedelta(hours=4), 10.0),
        (now - timedelta(hours=3), 11.0),
        (now - timedelta(hours=2), 12.0),
        (now - timedelta(hours=1), 13.0),
    ]
    filtered_res = _evaluate_series_anomaly(
        signal_name="http.server.duration",
        signal_category="latency",
        unit="ms",
        values_with_ts=noisy_pts,
        service_id=fx.service.id,
        service_slug=fx.service.slug,
        environment_id=fx.staging.id,
        environment_slug=fx.staging.slug,
    )
    assert filtered_res["evaluated"] is False
    assert filtered_res["insufficient_history"] is True
    assert filtered_res["sample_buckets"] == 4
    assert filtered_res["anomaly"] is None

    huge_pts = [
        (now - timedelta(hours=5 - idx), val)
        for idx, val in enumerate((1e200, -1e200, 1e200, -1e200, 1e200))
    ]
    overflow_res = _evaluate_series_anomaly(
        signal_name="http.server.duration",
        signal_category="latency",
        unit="ms",
        values_with_ts=huge_pts,
        service_id=fx.service.id,
        service_slug=fx.service.slug,
        environment_id=fx.staging.id,
        environment_slug=fx.staging.slug,
    )
    assert overflow_res["evaluated"] is False
    assert overflow_res["anomaly"] is None

    spike_pts = [
        (now - timedelta(hours=6 - idx), val)
        for idx, val in enumerate((100.0, 101.0, 99.0, 100.5, 99.5, 600.0))
    ]
    res_a = _evaluate_series_anomaly(
        signal_name="http.server.duration",
        signal_category="latency",
        unit="ms",
        values_with_ts=spike_pts,
        service_id=fx.service.id,
        service_slug=fx.service.slug,
        environment_id=fx.staging.id,
        environment_slug=fx.staging.slug,
        series_id=uuid.uuid4(),
    )
    res_b = _evaluate_series_anomaly(
        signal_name="http.server.duration",
        signal_category="latency",
        unit="ms",
        values_with_ts=spike_pts,
        service_id=fx.service.id,
        service_slug=fx.service.slug,
        environment_id=fx.staging.id,
        environment_slug=fx.staging.slug,
        series_id=uuid.uuid4(),
    )
    assert res_a["anomaly"] is not None and res_b["anomaly"] is not None
    assert res_a["anomaly"]["id"] != res_b["anomaly"]["id"]


def test_normalize_error_signature_collapses_unit_suffixed_numbers() -> None:
    """Error signature clustering collapses telemetry-unit numbers while keeping tokens like 5xx/v4.1."""
    from apps.telemetry.observability import _normalize_error_signature

    sig_a = _normalize_error_signature("Connection timeout after 300ms on shard 0")
    sig_b = _normalize_error_signature("Connection timeout after 302ms on shard 4")
    assert sig_a == sig_b == "Connection timeout after <n>ms on shard <n>"
    assert _normalize_error_signature("HTTP 5xx from TLS v4 http_500") == (
        "HTTP 5xx from TLS v4 http_500"
    )
    assert _normalize_error_signature("Payload 12.5MB took 0.45s") == "Payload <n>MB took <n>s"


@pytest.mark.django_db
def test_scoped_permission_evaluator_isolation_and_query_reduction() -> None:
    """ScopedPermissionEvaluator preserves strict RBAC/tenant isolation and avoids repeated SQL."""
    from apps.rbac.engine import ScopedPermissionEvaluator, evaluate_permission

    sync_permission_catalog()
    owner_a = _create_verified_user(email="scope.owner.a@example.com")
    owner_b = _create_verified_user(email="scope.owner.b@example.com")
    metrics_user = _create_verified_user(email="scope.metrics@example.com")
    logs_user = _create_verified_user(email="scope.logs@example.com")
    outsider = _create_verified_user(email="scope.outsider@example.com")

    org_a = _create_org_via_api(_auth_client(owner_a), name="Scope Org A", slug="scope-org-a")
    org_b = _create_org_via_api(_auth_client(owner_b), name="Scope Org B", slug="scope-org-b")
    fx_a = _setup_service_with_otel(owner=owner_a, org=org_a, service_name="Orders API")
    fx_b = _setup_service_with_otel(owner=owner_b, org=org_b, service_name="Billing API")

    m_mem = _add_member(org_a, metrics_user)
    l_mem = _add_member(org_a, logs_user)
    m_role = create_custom_role(
        organization=org_a,
        actor=owner_a,
        name="Metrics Only Role",
        scope_type=ScopeType.SERVICE,
        permission_codes=["telemetry.metrics.view"],
    )
    l_role = create_custom_role(
        organization=org_a,
        actor=owner_a,
        name="Logs Only Role",
        scope_type=ScopeType.SERVICE,
        permission_codes=["telemetry.logs.view"],
    )
    m_grant = grant_service_access(
        organization=org_a,
        actor=owner_a,
        service_id=fx_a.service.id,
        organization_membership_id=m_mem.id,
    )
    assign_role_to_service_grant(
        organization=org_a,
        actor=owner_a,
        service_id=fx_a.service.id,
        grant_id=m_grant.id,
        role_id=m_role.id,
    )
    l_grant = grant_service_access(
        organization=org_a,
        actor=owner_a,
        service_id=fx_a.service.id,
        organization_membership_id=l_mem.id,
    )
    assign_role_to_service_grant(
        organization=org_a,
        actor=owner_a,
        service_id=fx_a.service.id,
        grant_id=l_grant.id,
        role_id=l_role.id,
    )

    ev_m = ScopedPermissionEvaluator(user=metrics_user, organization=org_a)
    ev_l = ScopedPermissionEvaluator(user=logs_user, organization=org_a)
    ev_out = ScopedPermissionEvaluator(user=outsider, organization=org_a)
    ev_owner_a_in_b = ScopedPermissionEvaluator(user=owner_a, organization=org_b)

    # Metrics-only vs logs-only stay strictly isolated
    assert ev_m.has_permission("telemetry.metrics.view", resource=fx_a.service, environment=fx_a.staging) is True
    assert ev_m.has_permission("telemetry.logs.view", resource=fx_a.service, environment=fx_a.staging) is False
    assert ev_l.has_permission("telemetry.logs.view", resource=fx_a.service, environment=fx_a.staging) is True
    assert ev_l.has_permission("telemetry.metrics.view", resource=fx_a.service, environment=fx_a.staging) is False

    # Restricted Production requires explicit environment grant
    assert ev_m.has_permission("telemetry.metrics.view", resource=fx_a.service, environment=fx_a.prod) is False
    assert ev_l.has_permission("telemetry.logs.view", resource=fx_a.service, environment=fx_a.prod) is False

    # Cross-org & non-member always fail closed identically to evaluate_permission
    assert ev_out.evaluate("service.view", resource=fx_a.service).code == "not_active_member"
    assert ev_owner_a_in_b.evaluate("service.view", resource=fx_b.service).code == "not_active_member"
    assert (
        ev_m.evaluate("telemetry.metrics.view", resource=fx_b.service).allowed
        == evaluate_permission(metrics_user, "telemetry.metrics.view", org_a, resource=fx_b.service).allowed
        is False
    )

    # Repeated identical checks execute zero additional SQL queries
    with CaptureQueriesContext(connection) as ctx_repeat:
        assert ev_m.has_permission("telemetry.metrics.view", resource=fx_a.service, environment=fx_a.staging) is True
        assert ev_m.has_permission("telemetry.logs.view", resource=fx_a.service, environment=fx_a.staging) is False
        assert ev_m.has_permission("telemetry.metrics.view", resource=fx_a.service, environment=fx_a.prod) is False
    assert len(ctx_repeat) == 0

    # Batch grant prefetch keeps query count flat as environment count grows
    for idx in range(4):
        create_environment(
            organization=org_a,
            actor=owner_a,
            service_id=fx_a.service.id,
            name=f"Preview {idx}",
            environment_type=Environment.EnvironmentType.DEVELOPMENT,
        )
    all_envs = list(Environment.objects.select_related("service").filter(service=fx_a.service))
    ev_m_bulk = ScopedPermissionEvaluator(user=metrics_user, organization=org_a)
    with CaptureQueriesContext(connection) as ctx_bulk:
        ev_m_bulk.prefetch_permissions(("telemetry.metrics.view", "telemetry.logs.view", "service.view"))
        ev_m_bulk.prefetch_resource_grants(services=[fx_a.service], environments=all_envs)
        for env_obj in all_envs:
            ev_m_bulk.has_permission("telemetry.metrics.view", resource=fx_a.service, environment=env_obj)
            ev_m_bulk.has_permission("telemetry.logs.view", resource=fx_a.service, environment=env_obj)
    assert len(ctx_bulk) <= 10


@pytest.mark.django_db
def test_l2_trace_correlation_metadata_orphans_validation_and_bounds() -> None:
    """L2: trace detail validation, orphan span flags, log/span correlation metadata, overlap reasons, and isolation."""
    from apps.incidents.models import Incident

    sync_permission_catalog()
    owner = _create_verified_user(email="l2.owner@example.com")
    outsider = _create_verified_user(email="l2.outsider@example.com")
    owner_client = _auth_client(owner)
    outsider_client = _auth_client(outsider)
    org = _create_org_via_api(owner_client, name="L2 Obs Org", slug="l2-obs-org")
    other_org = _create_org_via_api(outsider_client, name="L2 Other Org", slug="l2-other-org")
    fx = _setup_service_with_otel(owner=owner, org=org, service_name="Checkout API")
    other_fx = _setup_service_with_otel(owner=outsider, org=other_org, service_name="Other API")
    now = timezone.now()

    # Invalid trace_id (whitespace / oversized) -> 400
    bad_len_tid = "a" * 65
    assert (
        owner_client.get(
            f"/api/v1/organizations/{org.slug}/observability/traces/{bad_len_tid}/"
        ).status_code
        == 400
    )
    assert (
        owner_client.get(
            f"/api/v1/organizations/{org.slug}/observability/traces/bad%20trace/"
        ).status_code
        == 400
    )

    # Nonexistent trace_id -> 404
    assert (
        owner_client.get(
            f"/api/v1/organizations/{org.slug}/observability/traces/deadbeef00001111/"
        ).status_code
        == 404
    )

    # Cross-org service_id context param -> 404
    mixed_tid = "aaaa1111bbbb2222cccc3333dddd4444"
    TraceSpan.objects.create(
        organization=org,
        service=fx.service,
        environment=fx.staging,
        integration=fx.stg_integration,
        trace_id=mixed_tid,
        span_id="1111111100000001",
        parent_span_id="",
        name="POST /checkout",
        kind=TraceSpan.SpanKind.SERVER,
        status_code=TraceSpan.StatusCode.OK,
        started_at=now - timedelta(minutes=5),
        ended_at=now - timedelta(minutes=5) + timedelta(milliseconds=900),
        duration_ms=900.0,
        attributes={"request_id": "req-l2-shared-01"},
        fingerprint=_sha256("l2-sp-root"),
    )
    TraceSpan.objects.create(
        organization=org,
        service=fx.service,
        environment=fx.staging,
        integration=fx.stg_integration,
        trace_id=mixed_tid,
        span_id="2222222200000002",
        parent_span_id="1111111100000001",
        name="db.charge",
        kind=TraceSpan.SpanKind.CLIENT,
        status_code=TraceSpan.StatusCode.ERROR,
        status_message="connection reset",
        started_at=now - timedelta(minutes=5) + timedelta(milliseconds=50),
        ended_at=now - timedelta(minutes=5) + timedelta(milliseconds=700),
        duration_ms=650.0,
        attributes={"db.system": "postgresql"},
        fingerprint=_sha256("l2-sp-child"),
    )
    TraceSpan.objects.create(
        organization=org,
        service=fx.service,
        environment=fx.staging,
        integration=fx.stg_integration,
        trace_id=mixed_tid,
        span_id="3333333300000003",
        parent_span_id="9999999900000009",
        name="async.worker",
        kind=TraceSpan.SpanKind.CONSUMER,
        status_code=TraceSpan.StatusCode.OK,
        started_at=now - timedelta(minutes=5) + timedelta(milliseconds=100),
        ended_at=now - timedelta(minutes=5) + timedelta(milliseconds=250),
        duration_ms=150.0,
        attributes={},
        fingerprint=_sha256("l2-sp-orphan"),
    )

    _create_log_event(
        org=org,
        service=fx.service,
        environment=fx.staging,
        integration=fx.stg_integration,
        credential=fx.stg_credential,
        seed="l2-log-otel",
        event_type="http.error",
        severity=LogEvent.Severity.ERROR,
        message="charge failed on shard 3",
        occurred_at=now - timedelta(minutes=5) + timedelta(milliseconds=300),
        attributes={
            "otel.trace_id": mixed_tid,
            "otel.span_id": "2222222200000002",
            "request_id": "req-l2-shared-01",
        },
    )
    _create_log_event(
        org=org,
        service=fx.service,
        environment=fx.staging,
        integration=fx.stg_integration,
        credential=fx.stg_credential,
        seed="l2-log-corr",
        event_type="audit.retry",
        severity=LogEvent.Severity.INFO,
        message="retry queued",
        occurred_at=now - timedelta(minutes=5) + timedelta(milliseconds=400),
        attributes={"correlation_id": mixed_tid},
    )

    Incident.objects.create(
        organization=org,
        service=fx.service,
        environment=fx.staging,
        title="Checkout payment failures",
        severity=LogEvent.Severity.ERROR,
        status=Incident.Status.OPEN,
        correlation_key=_sha256("l2-inc-key"),
        first_detected_at=now - timedelta(minutes=8),
    )

    resp = owner_client.get(
        f"/api/v1/organizations/{org.slug}/observability/traces/{mixed_tid}/"
        f"?service_id={fx.service.id}&environment_id={fx.staging.id}&request_id=req-l2-shared-01"
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["correlation_source"] == "mixed"
    assert body["span_count"] == 3
    assert body["log_count"] == 2
    assert body["has_missing_parents"] is True
    assert body["orphan_span_count"] == 1
    assert body["spans_truncated"] is False
    assert body["logs_truncated"] is False
    assert body["error_span_count"] == 1
    assert body["error_log_count"] == 1
    assert body["slow_span_count"] >= 1
    assert "req-l2-shared-01" in body["shared_request_ids"]
    assert body["requested_context"]["service_id"] == str(fx.service.id)
    assert body["requested_context"]["request_id"] == "req-l2-shared-01"

    spans_by_id = {sp["span_id"]: sp for sp in body["spans"]}
    assert spans_by_id["1111111100000001"]["depth"] == 0
    assert spans_by_id["1111111100000001"]["is_missing_parent"] is False
    assert spans_by_id["2222222200000002"]["depth"] == 1
    assert spans_by_id["2222222200000002"]["is_slow"] is True
    assert spans_by_id["3333333300000003"]["is_missing_parent"] is True

    logs_by_key_src = {lg["event_type"]: lg["correlation_key_source"] for lg in body["logs"]}
    assert logs_by_key_src["http.error"] == "otel.trace_id"
    assert logs_by_key_src["audit.retry"] == "correlation_id"

    assert len(body["correlated_incidents"]) == 1
    assert body["correlated_incidents"][0]["correlation_reason"] == "time_window_service_overlap"

    # Cross-org isolation on trace_id and foreign service_id
    assert (
        outsider_client.get(
            f"/api/v1/organizations/{org.slug}/observability/traces/{mixed_tid}/"
        ).status_code
        == 404
    )
    assert (
        owner_client.get(
            f"/api/v1/organizations/{org.slug}/observability/traces/{mixed_tid}/?service_id={other_fx.service.id}"
        ).status_code
        == 404
    )

    # Span-only trace (empty logs)
    span_only_tid = "11112222333344445555666677778888"
    TraceSpan.objects.create(
        organization=org,
        service=fx.service,
        environment=fx.staging,
        integration=fx.stg_integration,
        trace_id=span_only_tid,
        span_id="4444444400000004",
        parent_span_id="",
        name="GET /healthz",
        kind=TraceSpan.SpanKind.SERVER,
        status_code=TraceSpan.StatusCode.OK,
        started_at=now - timedelta(hours=3),
        ended_at=now - timedelta(hours=3) + timedelta(milliseconds=15),
        duration_ms=15.0,
        attributes={},
        fingerprint=_sha256("l2-sp-only"),
    )
    so_resp = owner_client.get(
        f"/api/v1/organizations/{org.slug}/observability/traces/{span_only_tid}/"
    )
    assert so_resp.status_code == 200
    so_body = so_resp.json()
    assert so_body["correlation_source"] == "otlp_traces"
    assert so_body["logs"] == []
    assert so_body["correlated_incidents"] == []

    # Log-only trace (empty spans)
    log_only_tid = "99998888777766665555444433332222"
    _create_log_event(
        org=org,
        service=fx.service,
        environment=fx.staging,
        integration=fx.stg_integration,
        credential=fx.stg_credential,
        seed="l2-log-only",
        event_type="job.done",
        severity=LogEvent.Severity.INFO,
        message="background sync completed",
        occurred_at=now - timedelta(hours=4),
        attributes={"trace_id": log_only_tid},
    )
    lo_resp = owner_client.get(
        f"/api/v1/organizations/{org.slug}/observability/traces/{log_only_tid}/"
    )
    assert lo_resp.status_code == 200
    lo_body = lo_resp.json()
    assert lo_body["correlation_source"] == "log_correlation"
    assert lo_body["spans"] == []
    assert lo_body["log_count"] == 1
    assert lo_body["logs"][0]["correlation_key_source"] == "trace_id"

    # Invalid time window (since >= until) -> 400
    bad_since = (now + timedelta(hours=1)).isoformat()
    bad_until = now.isoformat()
    assert (
        owner_client.get(
            f"/api/v1/organizations/{org.slug}/observability/traces/{mixed_tid}/",
            {"since": bad_since, "until": bad_until},
        ).status_code
        == 400
    )


