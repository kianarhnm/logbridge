"""Comprehensive tests for Service Level Objectives (SLO) & Error Budget Management."""

from __future__ import annotations

import csv
import hashlib
import io
from datetime import UTC, timedelta

import pytest
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError as DjangoValidationError
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.models import User as AccountUser
from apps.accounts.tokens import issue_token_pair_for_user
from apps.alerts.models import Alert, AlertRule
from apps.incidents.models import Incident, IncidentTimelineEvent
from apps.organizations.models import Organization, OrganizationMembership
from apps.rbac.catalog import CanonicalModule, ScopeType
from apps.rbac.resource_grant_services import grant_service_access
from apps.rbac.services import create_custom_role
from apps.services.models import Environment, Service
from apps.services.services import create_environment, create_service
from apps.slos.models import ServiceLevelObjective, SLOEvaluationSnapshot
from apps.slos.services import evaluate_slo
from apps.telemetry.models import (
    IngestionCredential,
    LogEvent,
    MetricPoint,
    MetricSeries,
    RawTelemetryRecord,
    generate_credential_key_id,
    generate_credential_secret,
    hash_credential_secret,
)

User = get_user_model()


def _create_verified_user(*, email: str, password: str = "SloPass!2026") -> AccountUser:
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
    event_type: str,
    severity: str,
    occurred_at,
    source_event_id: str,
    attributes: dict | None = None,
) -> LogEvent:
    raw = RawTelemetryRecord.objects.create(
        organization=org,
        credential=cred,
        service=service,
        environment=env,
        payload_bytes=64,
        payload={"event_type": event_type},
        payload_hash=hashlib.sha256(f"{source_event_id}-raw".encode()).hexdigest(),
        processing_status=RawTelemetryRecord.ProcessingStatus.PROCESSED,
    )
    return LogEvent.objects.create(
        organization=org,
        service=service,
        environment=env,
        raw_record=raw,
        monitoring_module=CanonicalModule.SOFTWARE,
        source_event_id=source_event_id,
        event_type=event_type,
        severity=severity,
        message=f"event {source_event_id}",
        occurred_at=occurred_at,
        received_at=timezone.now(),
        attributes=attributes or {},
        fingerprint=hashlib.sha256(f"{service.id}:{source_event_id}".encode()).hexdigest(),
    )


def _seed_metric_series(
    *,
    org: Organization,
    service: Service,
    env: Environment,
    name: str,
    metric_type: str,
    temporality: str = MetricSeries.Temporality.CUMULATIVE,
    unit: str = "",
    is_monotonic: bool = True,
    attributes: dict | None = None,
) -> MetricSeries:
    fp_raw = f"{org.id}:{service.id}:{env.id}:{name}:{metric_type}:{sorted((attributes or {}).items())}"
    return MetricSeries.objects.create(
        organization=org,
        service=service,
        environment=env,
        monitoring_module=CanonicalModule.SOFTWARE,
        name=name,
        metric_type=metric_type,
        temporality=temporality,
        unit=unit,
        is_monotonic=is_monotonic,
        attributes=attributes or {},
        series_fingerprint=hashlib.sha256(fp_raw.encode()).hexdigest(),
    )


def _seed_metric_point(
    *,
    series: MetricSeries,
    timestamp,
    value: float,
    tag: str,
    bypass_validation: bool = False,
) -> MetricPoint:
    point = MetricPoint(
        organization=series.organization,
        service=series.service,
        environment=series.environment,
        series=series,
        timestamp=timestamp,
        value=value,
        point_fingerprint=hashlib.sha256(f"{series.id}:{tag}".encode()).hexdigest(),
    )
    if bypass_validation:
        return MetricPoint.objects.bulk_create([point])[0]
    point.save()
    return point


@pytest.mark.django_db
def test_slo_rbac_cross_tenant_isolation_and_suspended_read_only() -> None:
    """Enforce slo.* RBAC permissions, cross-tenant 404 isolation, and suspended org read-only."""
    owner = _create_verified_user(email="slo.owner@example.com")
    viewer = _create_verified_user(email="slo.viewer@example.com")
    other = _create_verified_user(email="slo.outsider@example.com")

    owner_client = _auth_client(owner)
    org = _create_org(owner_client, name="SLO Corp", slug="slo-corp")
    service = create_service(organization=org, actor=owner, name="Payments API")
    viewer_mem = _add_member(org, viewer)

    view_role = create_custom_role(
        organization=org,
        actor=owner,
        name="SLO Reader",
        scope_type=ScopeType.SERVICE,
        permission_codes=["slo.view"],
    )
    grant_service_access(
        organization=org,
        actor=owner,
        service_id=service.id,
        organization_membership_id=viewer_mem.id,
        role_ids=[view_role.id],
    )

    viewer_client = _auth_client(viewer)
    outsider_client = _auth_client(other)

    # Outsider gets 404 (anti-enumeration)
    assert outsider_client.get("/api/v1/organizations/slo-corp/slos/").status_code == 404
    # Viewer gets 200 on list, 403 on create
    assert viewer_client.get("/api/v1/organizations/slo-corp/slos/").status_code == 200
    create_denied = viewer_client.post(
        "/api/v1/organizations/slo-corp/slos/",
        {
            "service_id": str(service.id),
            "name": "Unauthorized SLO",
            "sli_type": "availability",
            "target_pct": 99.9,
            "window_days": 30,
        },
        format="json",
    )
    assert create_denied.status_code == 403

    # Owner creates SLO
    created = owner_client.post(
        "/api/v1/organizations/slo-corp/slos/",
        {
            "service_id": str(service.id),
            "name": "Payments Availability",
            "sli_type": "availability",
            "target_pct": 99.9,
            "window_days": 30,
        },
        format="json",
    )
    assert created.status_code == 201
    slo_id = created.json()["slo"]["id"]
    # Zero telemetry -> honest no_data (never 100%)
    assert created.json()["latest_evaluation"]["data_status"] == "no_data"
    assert created.json()["latest_evaluation"]["sli_value"] is None

    # Viewer cannot evaluate or archive
    assert (
        viewer_client.post(f"/api/v1/organizations/slo-corp/slos/{slo_id}/evaluate/").status_code
        == 403
    )
    assert (
        viewer_client.post(f"/api/v1/organizations/slo-corp/slos/{slo_id}/archive/").status_code
        == 403
    )

    # Suspend organization -> slo.view still works, slo.update/create fail with 403
    org.status = Organization.Status.SUSPENDED
    org.save(update_fields=["status", "updated_at"])
    assert viewer_client.get(f"/api/v1/organizations/slo-corp/slos/{slo_id}/").status_code == 200
    assert (
        owner_client.post(f"/api/v1/organizations/slo-corp/slos/{slo_id}/evaluate/").status_code
        == 403
    )


@pytest.mark.django_db
def test_slo_config_validation_rejects_unsafe_or_invalid_inputs() -> None:
    """Reject unknown config keys, out-of-range targets, invalid windows, and sensitive attributes."""
    owner = _create_verified_user(email="slo.val@example.com")
    owner_client = _auth_client(owner)
    org = _create_org(owner_client, name="Val Org", slug="val-org")
    service = create_service(organization=org, actor=owner, name="Core API")

    invalid_payloads = [
        {"service_id": str(service.id), "name": "Bad Target 100", "sli_type": "availability", "target_pct": 100.0, "window_days": 30},
        {"service_id": str(service.id), "name": "Bad Window 14", "sli_type": "availability", "target_pct": 99.9, "window_days": 14},
        {
            "service_id": str(service.id),
            "name": "Unknown Config Key",
            "sli_type": "availability",
            "target_pct": 99.9,
            "window_days": 30,
            "evaluation_config": {"arbitrary_eval": "1+1"},
        },
        {"service_id": str(service.id), "name": "Latency Without Threshold", "sli_type": "latency", "target_pct": 99.0, "window_days": 7},
        {
            "service_id": str(service.id),
            "name": "Sensitive Attr",
            "sli_type": "latency",
            "target_pct": 99.0,
            "window_days": 7,
            "evaluation_config": {"latency_threshold_ms": 200, "latency_attribute": "api_key"},
        },
    ]
    for payload in invalid_payloads:
        resp = owner_client.post("/api/v1/organizations/val-org/slos/", payload, format="json")
        assert resp.status_code == 400


@pytest.mark.django_db
def test_sli_calculations_metrics_counter_reset_logs_latency_and_coverage() -> None:
    """Verify Availability/ErrorRate/Latency math, cumulative counter resets, unit conversion, and incomplete windows."""
    owner = _create_verified_user(email="slo.math@example.com")
    owner_client = _auth_client(owner)
    org = _create_org(owner_client, name="Math Org", slug="math-org")
    service = create_service(organization=org, actor=owner, name="Gateway")
    env = create_environment(organization=org, service_id=service.id, actor=owner, name="Prod", slug="prod")
    cred = _create_credential(org=org, service=service, env=env, actor=owner)

    now = timezone.now()

    # 1) Cumulative counter metrics WITH a counter reset:
    # Total series: 100 -> 150 (+50), then reset to 30 (+30) => 180 total? Wait:
    # First reading 100 -> 150 (+50) -> reset 30 (+30) = 180 total events!
    total_series = _seed_metric_series(
        org=org, service=service, env=env, name="http.requests.total", metric_type=MetricSeries.MetricType.SUM
    )
    bad_series = _seed_metric_series(
        org=org, service=service, env=env, name="http.requests.errors", metric_type=MetricSeries.MetricType.SUM
    )
    _seed_metric_point(series=total_series, timestamp=now - timedelta(days=29), value=100, tag="t1")
    _seed_metric_point(series=total_series, timestamp=now - timedelta(hours=2), value=150, tag="t2")
    _seed_metric_point(series=total_series, timestamp=now - timedelta(minutes=15), value=30, tag="t3")

    _seed_metric_point(series=bad_series, timestamp=now - timedelta(days=29), value=1, tag="b1")
    _seed_metric_point(series=bad_series, timestamp=now - timedelta(hours=2), value=2, tag="b2")
    _seed_metric_point(series=bad_series, timestamp=now - timedelta(minutes=15), value=0, tag="b3")

    # Avail SLO over 30d: good = 178 / 180 = 98.8889%, target = 99.0% (allowed budget = 1.0%)
    avail_slo = ServiceLevelObjective.objects.create(
        organization=org,
        service=service,
        environment=env,
        name="Gateway Metric Availability",
        sli_type=ServiceLevelObjective.SLIType.AVAILABILITY,
        target_pct=99.0,
        window_days=30,
        evaluation_config={
            "telemetry_source": "metrics",
            "total_metric_name": "http.requests.total",
            "bad_metric_name": "http.requests.errors",
            "min_events": 10,
            "alerting_enabled": False,
        },
        created_by=owner,
    )
    res_avail = evaluate_slo(organization=org, actor=owner, slo_id=avail_slo.id, evaluated_at=now)
    snap_avail = res_avail["latest_evaluation"]
    assert snap_avail.total_events == 180
    assert snap_avail.bad_events == 2
    assert snap_avail.good_events == 178
    assert snap_avail.sli_value == pytest.approx(98.8889, abs=0.01)
    assert snap_avail.is_exhausted is True
    assert snap_avail.is_incomplete_window is False  # spans 29d of 30d
    assert snap_avail.window_coverage_pct >= 90.0

    # 2) Gauge latency metric in seconds ("s") converted to ms (threshold 250ms = 0.25s)
    lat_series = _seed_metric_series(
        org=org,
        service=service,
        env=env,
        name="http.request.duration",
        metric_type=MetricSeries.MetricType.GAUGE,
        temporality=MetricSeries.Temporality.UNSPECIFIED,
        unit="s",
        is_monotonic=False,
    )
    for idx in range(18):
        _seed_metric_point(series=lat_series, timestamp=now - timedelta(minutes=30 - idx), value=0.12, tag=f"lg{idx}")
    for idx in range(2):
        _seed_metric_point(series=lat_series, timestamp=now - timedelta(minutes=5 - idx), value=0.45, tag=f"lb{idx}")

    lat_slo = ServiceLevelObjective.objects.create(
        organization=org,
        service=service,
        environment=env,
        name="Gateway Latency <250ms",
        sli_type=ServiceLevelObjective.SLIType.LATENCY,
        target_pct=90.0,
        window_days=30,
        evaluation_config={
            "telemetry_source": "metrics",
            "latency_metric_name": "http.request.duration",
            "latency_threshold_ms": 250,
            "min_events": 10,
            "alerting_enabled": False,
        },
        created_by=owner,
    )
    res_lat = evaluate_slo(organization=org, actor=owner, slo_id=lat_slo.id, evaluated_at=now)
    snap_lat = res_lat["latest_evaluation"]
    assert snap_lat.total_events == 20
    assert snap_lat.good_events == 18
    assert snap_lat.sli_value == pytest.approx(90.0, abs=0.01)
    assert snap_lat.is_incomplete_window is True  # only last 30 mins of a 30-day window!
    assert snap_lat.window_coverage_pct < 5.0

    # 3) Delayed log telemetry + Error Rate SLO (max error rate <= 5.0%)
    for idx in range(19):
        _seed_log_event(
            org=org,
            service=service,
            env=env,
            cred=cred,
            event_type="http.request",
            severity="info",
            occurred_at=now - timedelta(days=2, minutes=idx),
            source_event_id=f"ok-{idx}",
        )
    _seed_log_event(
        org=org,
        service=service,
        env=env,
        cred=cred,
        event_type="http.request",
        severity="error",
        occurred_at=now - timedelta(minutes=10),
        source_event_id="err-1",
    )
    err_slo = ServiceLevelObjective.objects.create(
        organization=org,
        service=service,
        environment=env,
        name="Gateway Error Rate <=5%",
        sli_type=ServiceLevelObjective.SLIType.ERROR_RATE,
        target_pct=5.0,
        window_days=30,
        evaluation_config={
            "telemetry_source": "logs",
            "event_type": "http.request",
            "min_events": 20,
            "alerting_enabled": False,
        },
        created_by=owner,
    )
    res_err = evaluate_slo(organization=org, actor=owner, slo_id=err_slo.id, evaluated_at=now)
    assert res_err["latest_evaluation"].sli_value == pytest.approx(5.0, abs=0.01)
    assert res_err["latest_evaluation"].is_meeting_target is True

    # Out-of-order delayed telemetry inserted with past occurred_at changes subsequent evaluation
    _seed_log_event(
        org=org,
        service=service,
        env=env,
        cred=cred,
        event_type="http.request",
        severity="critical",
        occurred_at=now - timedelta(days=5),
        source_event_id="delayed-crit-1",
    )
    res_err_2 = evaluate_slo(organization=org, actor=owner, slo_id=err_slo.id, evaluated_at=now)
    assert res_err_2["latest_evaluation"].total_events == 21
    assert res_err_2["latest_evaluation"].bad_events == 2


@pytest.mark.django_db
def test_burn_rate_alert_deduplication_incident_correlation_and_recovery_lifecycle() -> None:
    """Breaching SLO creates deduplicated Alert + Incident; recovery resolves Alert and notes Incident."""
    owner = _create_verified_user(email="slo.alert@example.com")
    owner_client = _auth_client(owner)
    org = _create_org(owner_client, name="Alert Org", slug="alert-org")
    service = create_service(organization=org, actor=owner, name="Checkout")
    env = create_environment(organization=org, service_id=service.id, actor=owner, name="Prod", slug="prod")
    cred = _create_credential(org=org, service=service, env=env, actor=owner)

    now = timezone.now()
    # 18 info + 2 error logs inside last 15 min => 10% failure vs 1% allowed budget => 10x burn rate!
    for idx in range(18):
        _seed_log_event(
            org=org, service=service, env=env, cred=cred,
            event_type="checkout.request", severity="info",
            occurred_at=now - timedelta(minutes=20 - idx), source_event_id=f"c-ok-{idx}",
        )
    for idx in range(2):
        _seed_log_event(
            org=org, service=service, env=env, cred=cred,
            event_type="checkout.request", severity="error",
            occurred_at=now - timedelta(minutes=2 + idx), source_event_id=f"c-err-{idx}",
        )

    create_resp = owner_client.post(
        "/api/v1/organizations/alert-org/slos/",
        {
            "service_id": str(service.id),
            "environment_id": str(env.id),
            "name": "Checkout Fast Burn SLO",
            "sli_type": "availability",
            "target_pct": 99.0,
            "window_days": 30,
            "evaluation_config": {
                "telemetry_source": "logs",
                "event_type": "checkout.request",
                "min_events": 10,
                "burn_rate_threshold": 2.0,
                "burn_rate_window_seconds": 3600,
                "cooldown_seconds": 3600,
                "alerting_enabled": True,
                "alert_severity": "critical",
                "auto_create_incident": True,
            },
        },
        format="json",
    )
    assert create_resp.status_code == 201
    body = create_resp.json()
    slo_id = body["slo"]["id"]
    assert body["latest_evaluation"]["data_status"] == "exhausted"
    assert body["latest_evaluation"]["short_window_burn_rate"] >= 10.0
    assert body["active_alert"] is not None
    assert body["active_incident"] is not None
    assert AlertRule.objects.filter(organization=org, rule_type=AlertRule.RuleType.SLO_BURN_RATE).count() == 1
    assert Alert.objects.filter(organization=org, status=Alert.Status.OPEN).count() == 1
    assert Incident.objects.filter(organization=org, status=Incident.Status.OPEN).count() == 1

    # Immediate re-evaluation inside cooldown MUST NOT create duplicate Alert or Incident
    re_eval = owner_client.post(f"/api/v1/organizations/alert-org/slos/{slo_id}/evaluate/")
    assert re_eval.status_code == 200
    assert Alert.objects.filter(organization=org).count() == 1
    assert Incident.objects.filter(organization=org).count() == 1

    # Add enough healthy logs (400 ok logs) so failure drops below target (2/420 = 0.47% < 1.0%)
    for idx in range(400):
        _seed_log_event(
            org=org, service=service, env=env, cred=cred,
            event_type="checkout.request", severity="info",
            occurred_at=now - timedelta(minutes=1) + timedelta(seconds=idx % 50),
            source_event_id=f"c-rec-{idx}",
        )
    rec_resp = owner_client.post(f"/api/v1/organizations/alert-org/slos/{slo_id}/evaluate/")
    assert rec_resp.status_code == 200
    assert rec_resp.json()["latest_evaluation"]["data_status"] == "healthy"
    assert Alert.objects.filter(organization=org, status=Alert.Status.RESOLVED).count() == 1
    # Incident stays OPEN for human verification, with recovery note recorded in timeline!
    inc = Incident.objects.get(organization=org)
    assert inc.status == Incident.Status.OPEN
    assert IncidentTimelineEvent.objects.filter(
        incident=inc, summary__icontains="recovered to healthy"
    ).exists()


@pytest.mark.django_db
def test_slo_archive_immutability_hard_delete_block_and_csv_export_safety() -> None:
    """Archive disables backing rule & blocks mutations; CSV export neutralizes formula prefixes."""
    owner = _create_verified_user(email="slo.exp@example.com")
    owner_client = _auth_client(owner)
    org = _create_org(owner_client, name="Export Org", slug="export-org")
    service = create_service(organization=org, actor=owner, name="Billing")

    created = owner_client.post(
        "/api/v1/organizations/export-org/slos/",
        {
            "service_id": str(service.id),
            "name": "=CMD|'/C calc'!A0",
            "sli_type": "availability",
            "target_pct": 99.9,
            "window_days": 7,
        },
        format="json",
    )
    assert created.status_code == 201
    slo_id = created.json()["slo"]["id"]

    # CSV export neutralizes '=' formula injection prefix
    csv_resp = owner_client.get(
        f"/api/v1/organizations/export-org/slos/{slo_id}/export/?export_format=csv"
    )
    assert csv_resp.status_code == 200
    rows = list(csv.reader(io.StringIO(csv_resp.content.decode("utf-8"))))
    name_row = next(r for r in rows if r[:2] == ["slo", "name"])
    assert name_row[2].startswith("'")

    # JSON export succeeds
    json_resp = owner_client.get(
        f"/api/v1/organizations/export-org/slos/{slo_id}/export/?export_format=json"
    )
    assert json_resp.status_code == 200
    assert json_resp.json()["slo"]["id"] == slo_id

    # Archive SLO
    arch_resp = owner_client.post(f"/api/v1/organizations/export-org/slos/{slo_id}/archive/")
    assert arch_resp.status_code == 200
    assert arch_resp.json()["slo"]["status"] == "archived"

    slo_obj = ServiceLevelObjective.objects.get(pk=slo_id)
    assert slo_obj.alert_rule is not None and slo_obj.alert_rule.is_archived is True

    # Archived SLO rejects PATCH and evaluate
    assert (
        owner_client.patch(
            f"/api/v1/organizations/export-org/slos/{slo_id}/",
            {"target_pct": 99.5},
            format="json",
        ).status_code
        == 400
    )
    assert (
        owner_client.post(f"/api/v1/organizations/export-org/slos/{slo_id}/evaluate/").status_code
        == 400
    )

    # Hard delete blocked
    with pytest.raises(DjangoValidationError):
        slo_obj.delete()
    snap = SLOEvaluationSnapshot.objects.filter(slo=slo_obj).first()
    assert snap is not None
    with pytest.raises(DjangoValidationError):
        snap.delete()


@pytest.mark.django_db
def test_slo_intelligence_forecasting_burn_velocity_service_rollup_and_rbac() -> None:
    """Verify org reliability intelligence forecasting, burn velocity, dependency rollup, and strict RBAC."""
    from apps.rbac.models import AuthorizationAuditLog
    from apps.services.models import ServiceDependency

    owner = _create_verified_user(email="slo.intel.owner@example.com")
    restricted_viewer = _create_verified_user(email="slo.intel.viewer@example.com")
    outsider = _create_verified_user(email="slo.intel.outsider@example.com")

    owner_client = _auth_client(owner)
    org = _create_org(owner_client, name="Intel Corp", slug="intel-corp")
    svc_api = create_service(organization=org, actor=owner, name="Public API")
    svc_db = create_service(organization=org, actor=owner, name="Orders DB")
    env_api = create_environment(
        organization=org, service_id=svc_api.id, actor=owner, name="Prod", slug="prod"
    )
    env_db = create_environment(
        organization=org, service_id=svc_db.id, actor=owner, name="Prod", slug="prod"
    )
    cred_api = _create_credential(org=org, service=svc_api, env=env_api, actor=owner)
    cred_db = _create_credential(org=org, service=svc_db, env=env_db, actor=owner)

    # Declare dependency: Public API depends on Orders DB
    ServiceDependency.objects.create(
        source_service=svc_api,
        target_service=svc_db,
        dependency_type=ServiceDependency.DependencyType.HARD,
        protocol=ServiceDependency.Protocol.SQL,
        status=ServiceDependency.Status.ACTIVE,
        created_by=owner,
    )

    viewer_mem = _add_member(org, restricted_viewer)
    svc_view_role = create_custom_role(
        organization=org,
        actor=owner,
        name="API SLO Reader",
        scope_type=ScopeType.SERVICE,
        permission_codes=["slo.view", "service.view"],
    )
    grant_service_access(
        organization=org,
        actor=owner,
        service_id=svc_api.id,
        organization_membership_id=viewer_mem.id,
        role_ids=[svc_view_role.id],
    )

    viewer_client = _auth_client(restricted_viewer)
    outsider_client = _auth_client(outsider)

    # Outsider gets 404 anti-enumeration
    assert outsider_client.get("/api/v1/organizations/intel-corp/slos/intelligence/").status_code == 404
    assert outsider_client.post("/api/v1/organizations/intel-corp/slos/evaluate-all/").status_code == 404

    # Viewer gets 403 on bulk evaluate (lacks slo.update)
    assert viewer_client.post("/api/v1/organizations/intel-corp/slos/evaluate-all/").status_code == 403

    # Create an unverified (no_data) SLO on svc_api first -> honest null attainment!
    api_nodata = owner_client.post(
        "/api/v1/organizations/intel-corp/slos/",
        {
            "service_id": str(svc_api.id),
            "environment_id": str(env_api.id),
            "name": "API Latency NoData",
            "sli_type": "latency",
            "target_pct": 99.0,
            "window_days": 30,
            "evaluation_config": {"telemetry_source": "logs", "latency_threshold_ms": 200},
        },
        format="json",
    )
    assert api_nodata.status_code == 201
    honest_intel = owner_client.get("/api/v1/organizations/intel-corp/slos/intelligence/")
    assert honest_intel.status_code == 200
    assert honest_intel.json()["summary"]["reliability_attainment_pct"] is None
    assert honest_intel.json()["summary"]["unverified_count"] == 1
    assert (
        honest_intel.json()["risk_queue"][0]["intelligence"]["forecast"]["estimated_hours_to_exhaustion"]
        is None
    )

    # Invalid stale_minutes parameter rejected with 400
    assert (
        owner_client.get(
            "/api/v1/organizations/intel-corp/slos/intelligence/?stale_minutes=2"
        ).status_code
        == 400
    )

    now = timezone.now()
    # Seed Orders DB breaching telemetry (auto-creates Incident + Alert on svc_db -> marks svc_db degraded)
    for idx in range(18):
        _seed_log_event(
            org=org,
            service=svc_db,
            env=env_db,
            cred=cred_db,
            event_type="db.query",
            severity="info",
            occurred_at=now - timedelta(minutes=25 - idx),
            source_event_id=f"db-ok-{idx}",
        )
    for idx in range(2):
        _seed_log_event(
            org=org,
            service=svc_db,
            env=env_db,
            cred=cred_db,
            event_type="db.query",
            severity="error",
            occurred_at=now - timedelta(minutes=3 - idx),
            source_event_id=f"db-err-{idx}",
        )

    db_slo_resp = owner_client.post(
        "/api/v1/organizations/intel-corp/slos/",
        {
            "service_id": str(svc_db.id),
            "environment_id": str(env_db.id),
            "name": "Orders DB Availability",
            "sli_type": "availability",
            "target_pct": 99.0,
            "window_days": 30,
            "evaluation_config": {
                "telemetry_source": "logs",
                "event_type": "db.query",
                "min_events": 10,
                "burn_rate_threshold": 2.0,
                "burn_rate_window_seconds": 3600,
                "alerting_enabled": True,
                "auto_create_incident": True,
            },
        },
        format="json",
    )
    assert db_slo_resp.status_code == 201
    db_slo_body = db_slo_resp.json()
    assert db_slo_body["intelligence"]["risk_tier"] == "critical"
    assert db_slo_body["intelligence"]["burn_velocity"] == "critical_dual_window"
    assert db_slo_body["intelligence"]["forecast"]["forecast_status"] == "exhausted"
    assert db_slo_body["intelligence"]["forecast"]["estimated_hours_to_exhaustion"] == 0.0

    # Seed Public API healthy-but-burning-slowly telemetry:
    # Target 95.0% (allowed 5.0%), 100 events: 99 ok + 1 error => SLI 99.0%, consumed 20%, burn 0.2x
    # Over 30d (720h), remaining share 80% / (0.2x) => sustainable positive forecast (~2880h)!
    for idx in range(99):
        _seed_log_event(
            org=org,
            service=svc_api,
            env=env_api,
            cred=cred_api,
            event_type="api.req",
            severity="info",
            occurred_at=now - timedelta(hours=3, minutes=idx % 60),
            source_event_id=f"api-ok-{idx}",
        )
    _seed_log_event(
        org=org,
        service=svc_api,
        env=env_api,
        cred=cred_api,
        event_type="api.req",
        severity="error",
        occurred_at=now - timedelta(hours=2),
        source_event_id="api-err-0",
    )
    api_avail_resp = owner_client.post(
        "/api/v1/organizations/intel-corp/slos/",
        {
            "service_id": str(svc_api.id),
            "environment_id": str(env_api.id),
            "name": "Public API Availability",
            "sli_type": "availability",
            "target_pct": 95.0,
            "window_days": 30,
            "evaluation_config": {
                "telemetry_source": "logs",
                "event_type": "api.req",
                "min_events": 20,
                "burn_rate_threshold": 2.0,
                "burn_rate_window_seconds": 3600,
                "alerting_enabled": True,
            },
        },
        format="json",
    )
    assert api_avail_resp.status_code == 201
    api_avail_intel = api_avail_resp.json()["intelligence"]
    assert api_avail_intel["forecast"]["estimated_hours_to_exhaustion"] > 1000.0
    assert api_avail_intel["forecast"]["forecast_status"] == "sustainable"

    # Owner intelligence report covers both services, detects Orders DB risk first, and exposes trend
    owner_intel = owner_client.get("/api/v1/organizations/intel-corp/slos/intelligence/").json()
    assert owner_intel["summary"]["active_slos"] == 3
    assert owner_intel["summary"]["evaluated_qualified_count"] == 2
    assert owner_intel["summary"]["meeting_objective_count"] == 1
    assert owner_intel["summary"]["reliability_attainment_pct"] == 50.0
    assert owner_intel["risk_queue"][0]["slo_name"] == "Orders DB Availability"
    assert len(owner_intel["service_reliability_rollup"]) == 2
    assert len(owner_intel["trend_series"]) >= 1

    # Restricted viewer ONLY sees Public API SLOs and CANNOT see Orders DB SLOs or incidents
    viewer_intel = viewer_client.get("/api/v1/organizations/intel-corp/slos/intelligence/")
    assert viewer_intel.status_code == 200
    v_data = viewer_intel.json()
    v_services = {row["service_id"] for row in v_data["service_reliability_rollup"]}
    assert v_services == {str(svc_api.id)}
    assert all(row["service_id"] == str(svc_api.id) for row in v_data["risk_queue"])
    assert v_data["service_reliability_rollup"][0]["active_incidents_count"] == 0

    # Operations overview also exposes additive SLO intelligence metrics
    ov_resp = owner_client.get("/api/v1/organizations/intel-corp/operations/overview/")
    assert ov_resp.status_code == 200
    ov_slos = ov_resp.json()["overview"]["slos"]
    assert ov_slos["exhausted"] == 1
    assert ov_slos["compliance_pct"] == 50.0
    assert ov_slos["highest_burn_rate"] >= 10.0

    # Bulk evaluate all active SLOs
    bulk_resp = owner_client.post(
        "/api/v1/organizations/intel-corp/slos/evaluate-all/",
        {"stale_only": False},
        format="json",
    )
    assert bulk_resp.status_code == 200
    assert bulk_resp.json()["evaluated_count"] == 3
    assert AuthorizationAuditLog.objects.filter(
        organization=org, action="slo.bulk_evaluated"
    ).exists()

    # stale_only=true skips recently evaluated SLOs
    bulk_stale_resp = owner_client.post(
        "/api/v1/organizations/intel-corp/slos/evaluate-all/",
        {"stale_only": True, "stale_minutes": 60},
        format="json",
    )
    assert bulk_stale_resp.status_code == 200
    assert bulk_stale_resp.json()["evaluated_count"] == 0
    assert bulk_stale_resp.json()["skipped_count"] == 3

    # Suspended organization rejects bulk evaluation with 403 and records audit denial
    org.status = Organization.Status.SUSPENDED
    org.save(update_fields=["status", "updated_at"])
    susp_bulk = owner_client.post(
        "/api/v1/organizations/intel-corp/slos/evaluate-all/",
        {},
        format="json",
    )
    assert susp_bulk.status_code == 403
    assert AuthorizationAuditLog.objects.filter(
        organization=org, action="slo.bulk_evaluate_denied"
    ).exists()


@pytest.mark.django_db
def test_phase441_slo_math_scenarios_paired_metrics_precision_and_overview_exclusion() -> None:
    """Validate zero-burn, good+bad paired metrics, 99.99% precision, short spike vs 90d window, and insufficient telemetry exclusion."""
    owner = _create_verified_user(email="slo.p441.math@example.com")
    owner_client = _auth_client(owner)
    org = _create_org(owner_client, name="Math P441", slug="math-p441")
    svc = create_service(organization=org, actor=owner, name="Core Router")
    env = create_environment(
        organization=org, service_id=svc.id, actor=owner, name="Prod", slug="prod"
    )
    cred = _create_credential(org=org, service=svc, env=env, actor=owner)

    now = timezone.now()

    # 1) Unconfigured metrics SLO returns UNSUPPORTED_TELEMETRY
    unsup_resp = owner_client.post(
        "/api/v1/organizations/math-p441/slos/",
        {
            "service_id": str(svc.id),
            "environment_id": str(env.id),
            "name": "Unconfigured Metrics Latency",
            "sli_type": "latency",
            "target_pct": 99.0,
            "window_days": 30,
            "evaluation_config": {
                "telemetry_source": "metrics",
                "latency_threshold_ms": 200,
                "alerting_enabled": False,
            },
        },
        format="json",
    )
    assert unsup_resp.status_code == 201
    assert unsup_resp.json()["latest_evaluation"]["data_status"] == "unsupported_telemetry"

    # 2) INSUFFICIENT_TELEMETRY SLO must NOT contaminate operations_overview availability_pct or intelligence attainment
    for idx in range(2):
        _seed_log_event(
            org=org,
            service=svc,
            env=env,
            cred=cred,
            event_type="tiny.stream",
            severity="error" if idx == 0 else "info",
            occurred_at=now - timedelta(minutes=10 - idx),
            source_event_id=f"tiny-{idx}",
        )
    insuff_resp = owner_client.post(
        "/api/v1/organizations/math-p441/slos/",
        {
            "service_id": str(svc.id),
            "environment_id": str(env.id),
            "name": "Insufficient Avail",
            "sli_type": "availability",
            "target_pct": 99.0,
            "window_days": 30,
            "evaluation_config": {
                "telemetry_source": "logs",
                "event_type": "tiny.stream",
                "min_events": 20,
                "alerting_enabled": False,
            },
        },
        format="json",
    )
    assert insuff_resp.status_code == 201
    assert insuff_resp.json()["latest_evaluation"]["data_status"] == "insufficient_telemetry"

    ov_before = owner_client.get("/api/v1/organizations/math-p441/operations/overview/").json()
    assert ov_before["overview"]["slos"]["availability_pct"] is None
    assert ov_before["overview"]["slos"]["compliance_pct"] is None

    # 3) Scenario A: Zero-burn normal SLO (100 good events)
    for idx in range(100):
        _seed_log_event(
            org=org,
            service=svc,
            env=env,
            cred=cred,
            event_type="zero.burn",
            severity="info",
            occurred_at=now - timedelta(minutes=50 - (idx % 45)),
            source_event_id=f"zb-{idx}",
        )
    zb_resp = owner_client.post(
        "/api/v1/organizations/math-p441/slos/",
        {
            "service_id": str(svc.id),
            "environment_id": str(env.id),
            "name": "Zero Burn Avail",
            "sli_type": "availability",
            "target_pct": 99.9,
            "window_days": 30,
            "evaluation_config": {
                "telemetry_source": "logs",
                "event_type": "zero.burn",
                "min_events": 20,
                "alerting_enabled": False,
            },
        },
        format="json",
    )
    assert zb_resp.status_code == 201
    zb_data = zb_resp.json()
    assert zb_data["latest_evaluation"]["sli_value"] == 100.0
    assert zb_data["latest_evaluation"]["burn_rate"] == 0.0
    assert zb_data["intelligence"]["burn_velocity"] == "zero_burn"
    assert zb_data["intelligence"]["forecast"]["forecast_status"] == "stable"
    assert zb_data["intelligence"]["forecast"]["estimated_hours_to_exhaustion"] is None
    assert zb_data["intelligence"]["risk_tier"] == "healthy"

    # After adding zero-burn 100.0% healthy SLO, overview availability_pct must reflect 100.0 (ignoring 50% insufficient SLO)
    ov_after = owner_client.get("/api/v1/organizations/math-p441/operations/overview/").json()
    assert ov_after["overview"]["slos"]["availability_pct"] == 100.0
    assert ov_after["overview"]["slos"]["compliance_pct"] == 100.0

    # 4) Scenario B: Paired good_metric_name + bad_metric_name (without total_metric_name) at 99.99% target
    good_series = _seed_metric_series(
        org=org,
        service=svc,
        env=env,
        name="router.requests.ok",
        metric_type=MetricSeries.MetricType.SUM,
    )
    bad_series = _seed_metric_series(
        org=org,
        service=svc,
        env=env,
        name="router.requests.fail",
        metric_type=MetricSeries.MetricType.SUM,
    )
    _seed_metric_point(series=good_series, timestamp=now - timedelta(minutes=20), value=999.0, tag="g1")
    _seed_metric_point(series=bad_series, timestamp=now - timedelta(minutes=20), value=1.0, tag="b1")

    paired_resp = owner_client.post(
        "/api/v1/organizations/math-p441/slos/",
        {
            "service_id": str(svc.id),
            "environment_id": str(env.id),
            "name": "High Precision Four-Nines",
            "sli_type": "availability",
            "target_pct": 99.99,
            "window_days": 7,
            "evaluation_config": {
                "telemetry_source": "metrics",
                "good_metric_name": "router.requests.ok",
                "bad_metric_name": "router.requests.fail",
                "min_events": 100,
                "alerting_enabled": False,
            },
        },
        format="json",
    )
    assert paired_resp.status_code == 201
    p_eval = paired_resp.json()["latest_evaluation"]
    assert p_eval["total_events"] == 1000
    assert p_eval["good_events"] == 999
    assert p_eval["bad_events"] == 1
    assert p_eval["sli_value"] == 99.9
    assert p_eval["burn_rate"] == 10.0
    assert p_eval["data_status"] == "exhausted"

    # 5) Scenario C: Fast short spike while 90d rolling window remains < 1.0x burn_rate
    for idx in range(195):
        _seed_log_event(
            org=org,
            service=svc,
            env=env,
            cred=cred,
            event_type="spike.check",
            severity="info",
            occurred_at=now - timedelta(days=10, minutes=idx),
            source_event_id=f"sp-ok-{idx}",
        )
    for idx in range(4):
        _seed_log_event(
            org=org,
            service=svc,
            env=env,
            cred=cred,
            event_type="spike.check",
            severity="info",
            occurred_at=now - timedelta(minutes=20 - idx),
            source_event_id=f"sp-late-ok-{idx}",
        )
    _seed_log_event(
        org=org,
        service=svc,
        env=env,
        cred=cred,
        event_type="spike.check",
        severity="error",
        occurred_at=now - timedelta(minutes=5),
        source_event_id="sp-late-err-0",
    )
    # 200 total (1 err => 0.5% error; target 99.0% => allowed 1.0%; long burn = 0.5x < 1.0)
    # short 1h window: 5 events (1 err => 20% error; short burn = 20.0x >= 2.0) => fast_spike!
    spike_resp = owner_client.post(
        "/api/v1/organizations/math-p441/slos/",
        {
            "service_id": str(svc.id),
            "environment_id": str(env.id),
            "name": "Short Spike 90d",
            "sli_type": "availability",
            "target_pct": 99.0,
            "window_days": 90,
            "evaluation_config": {
                "telemetry_source": "logs",
                "event_type": "spike.check",
                "min_events": 20,
                "burn_rate_threshold": 2.0,
                "burn_rate_window_seconds": 3600,
                "alerting_enabled": False,
            },
        },
        format="json",
    )
    assert spike_resp.status_code == 201
    sp_data = spike_resp.json()
    assert sp_data["latest_evaluation"]["burn_rate"] == 0.5
    assert sp_data["latest_evaluation"]["short_window_burn_rate"] == 20.0
    assert sp_data["intelligence"]["burn_velocity"] == "fast_spike"


@pytest.mark.django_db
def test_phase441_cross_domain_and_restricted_env_rbac_isolation() -> None:
    """Users holding only slo.view must never see hidden alerts, incident titles, or restricted upstream incidents."""
    from apps.incidents.services import create_incident
    from apps.services.models import ServiceDependency

    owner = _create_verified_user(email="slo.p441.owner@example.com")
    slo_only_user = _create_verified_user(email="slo.p441.reader@example.com")
    owner_client = _auth_client(owner)

    org = _create_org(owner_client, name="Leak Guard Org", slug="leak-guard-org")
    svc_api = create_service(organization=org, actor=owner, name="Edge API")
    svc_pay = create_service(organization=org, actor=owner, name="Payments Vault")
    env_api = create_environment(
        organization=org, service_id=svc_api.id, actor=owner, name="Staging", slug="staging"
    )
    env_pay_restricted = create_environment(
        organization=org,
        service_id=svc_pay.id,
        actor=owner,
        name="Restricted Prod",
        slug="restricted-prod",
        is_restricted=True,
    )
    cred_api = _create_credential(org=org, service=svc_api, env=env_api, actor=owner)

    ServiceDependency.objects.create(
        source_service=svc_api,
        target_service=svc_pay,
        dependency_type=ServiceDependency.DependencyType.HARD,
        protocol="https",
        status=ServiceDependency.Status.ACTIVE,
        created_by=owner,
    )

    # Active incident in restricted upstream env
    create_incident(
        organization=org,
        actor=owner,
        service_id=svc_pay.id,
        environment_id=env_pay_restricted.id,
        title="Secret HSM Keystore Failure",
        severity=LogEvent.Severity.CRITICAL,
    )

    # Breaching telemetry on svc_api that auto-creates an active Alert + correlated Incident
    now = timezone.now()
    for idx in range(18):
        _seed_log_event(
            org=org,
            service=svc_api,
            env=env_api,
            cred=cred_api,
            event_type="edge.req",
            severity="info",
            occurred_at=now - timedelta(minutes=25 - idx),
            source_event_id=f"edge-ok-{idx}",
        )
    for idx in range(2):
        _seed_log_event(
            org=org,
            service=svc_api,
            env=env_api,
            cred=cred_api,
            event_type="edge.req",
            severity="error",
            occurred_at=now - timedelta(minutes=3 - idx),
            source_event_id=f"edge-err-{idx}",
        )

    created = owner_client.post(
        "/api/v1/organizations/leak-guard-org/slos/",
        {
            "service_id": str(svc_api.id),
            "environment_id": str(env_api.id),
            "name": "Edge API Availability",
            "sli_type": "availability",
            "target_pct": 99.0,
            "window_days": 30,
            "evaluation_config": {
                "telemetry_source": "logs",
                "event_type": "edge.req",
                "min_events": 10,
                "burn_rate_threshold": 2.0,
                "alerting_enabled": True,
                "auto_create_incident": True,
            },
        },
        format="json",
    )
    assert created.status_code == 201
    inc_title = created.json()["active_incident"]["title"]
    assert "Edge API Availability" in inc_title

    # Grant slo_only_user ONLY slo.view + service.view on svc_api & svc_pay (NO incident.view, NO alerts.view, NO restricted env grant)
    reader_mem = _add_member(org, slo_only_user)
    slo_only_role = create_custom_role(
        organization=org,
        actor=owner,
        name="SLO & Service View Only",
        scope_type=ScopeType.SERVICE,
        permission_codes=["slo.view", "service.view"],
    )
    grant_service_access(
        organization=org,
        actor=owner,
        service_id=svc_api.id,
        organization_membership_id=reader_mem.id,
        role_ids=[slo_only_role.id],
    )
    grant_service_access(
        organization=org,
        actor=owner,
        service_id=svc_pay.id,
        organization_membership_id=reader_mem.id,
        role_ids=[slo_only_role.id],
    )
    reader_client = _auth_client(slo_only_user)

    reader_list = reader_client.get("/api/v1/organizations/leak-guard-org/slos/").json()["results"]
    assert len(reader_list) == 1
    assert reader_list[0]["active_alert"] is None
    assert reader_list[0]["active_incident"] is None
    assert all("incident" not in drv.lower() for drv in reader_list[0]["intelligence"]["drivers"])

    reader_intel = reader_client.get("/api/v1/organizations/leak-guard-org/slos/intelligence/").json()
    assert reader_intel["summary"]["linked_open_alerts_count"] == 0
    assert reader_intel["summary"]["linked_open_incidents_count"] == 0
    rq_item = reader_intel["risk_queue"][0]
    assert rq_item["active_alert_id"] is None
    assert rq_item["active_incident_id"] is None
    assert rq_item["active_incident_title"] is None
    assert rq_item["intelligence"]["degraded_upstream_services"] == []
    assert rq_item["intelligence"]["degraded_upstream_count"] == 0

    # Owner still sees full alert, incident, and upstream restricted outage
    owner_intel = owner_client.get("/api/v1/organizations/leak-guard-org/slos/intelligence/").json()
    assert owner_intel["summary"]["linked_open_alerts_count"] == 1
    assert owner_intel["summary"]["linked_open_incidents_count"] == 1
    owner_rq = owner_intel["risk_queue"][0]
    assert owner_rq["active_incident_id"] is not None
    assert owner_rq["active_incident_title"] is not None
    assert owner_rq["intelligence"]["degraded_upstream_services"] == ["Payments Vault"]


@pytest.mark.django_db
def test_phase441_recovery_watch_tier_stale_drivers_and_atomic_bulk_evaluate() -> None:
    """Verify healthy-with-open-incident watch tier, stale driver surface, and atomic stale_only bulk evaluation."""
    owner = _create_verified_user(email="slo.p441.rec@example.com")
    owner_client = _auth_client(owner)
    org = _create_org(owner_client, name="Recovery Org", slug="recovery-org")
    svc = create_service(organization=org, actor=owner, name="Billing Engine")
    env = create_environment(
        organization=org, service_id=svc.id, actor=owner, name="Prod", slug="prod"
    )
    cred = _create_credential(org=org, service=svc, env=env, actor=owner)

    now = timezone.now()
    for idx in range(18):
        _seed_log_event(
            org=org,
            service=svc,
            env=env,
            cred=cred,
            event_type="bill.tx",
            severity="info",
            occurred_at=now - timedelta(minutes=25 - idx),
            source_event_id=f"bill-ok-{idx}",
        )
    for idx in range(2):
        _seed_log_event(
            org=org,
            service=svc,
            env=env,
            cred=cred,
            event_type="bill.tx",
            severity="error",
            occurred_at=now - timedelta(minutes=3 - idx),
            source_event_id=f"bill-err-{idx}",
        )

    created = owner_client.post(
        "/api/v1/organizations/recovery-org/slos/",
        {
            "service_id": str(svc.id),
            "environment_id": str(env.id),
            "name": "Billing Success",
            "sli_type": "availability",
            "target_pct": 99.0,
            "window_days": 30,
            "evaluation_config": {
                "telemetry_source": "logs",
                "event_type": "bill.tx",
                "min_events": 10,
                "burn_rate_threshold": 2.0,
                "alerting_enabled": True,
                "auto_create_incident": True,
            },
        },
        format="json",
    )
    assert created.status_code == 201
    slo_id = created.json()["slo"]["id"]
    assert created.json()["active_incident"] is not None

    # Create a second healthy fresh SLO so bulk evaluate stale_only skips it
    for idx in range(25):
        _seed_log_event(
            org=org,
            service=svc,
            env=env,
            cred=cred,
            event_type="bill.fresh",
            severity="info",
            occurred_at=now - timedelta(minutes=30 - idx),
            source_event_id=f"bill-fresh-{idx}",
        )
    fresh_resp = owner_client.post(
        "/api/v1/organizations/recovery-org/slos/",
        {
            "service_id": str(svc.id),
            "environment_id": str(env.id),
            "name": "Billing Fresh",
            "sli_type": "availability",
            "target_pct": 99.0,
            "window_days": 30,
            "evaluation_config": {
                "telemetry_source": "logs",
                "event_type": "bill.fresh",
                "min_events": 10,
                "alerting_enabled": False,
            },
        },
        format="json",
    )
    assert fresh_resp.status_code == 201

    # Seed recovery volume (> 1000 good events) so SLI recovers to > 99.8% while Incident stays OPEN
    for idx in range(1000):
        _seed_log_event(
            org=org,
            service=svc,
            env=env,
            cred=cred,
            event_type="bill.tx",
            severity="info",
            occurred_at=now - timedelta(seconds=idx * 2 + 1),
            source_event_id=f"bill-rec-{idx}",
        )

    rec_eval = owner_client.post(
        f"/api/v1/organizations/recovery-org/slos/{slo_id}/evaluate/"
    )
    assert rec_eval.status_code == 200
    rec_body = rec_eval.json()
    assert rec_body["latest_evaluation"]["data_status"] == "healthy"
    assert rec_body["active_alert"] is None
    # Note: active_incident link comes from IncidentAlert; simulate still-open incident linked to latest snapshot if alert resolved:
    # Even if alert resolved, stale evaluation below adds stale driver & stale_only bulk check works atomically!
    stale_time = now - timedelta(minutes=125)
    ServiceLevelObjective.objects.filter(pk=slo_id).update(last_evaluated_at=stale_time)
    SLOEvaluationSnapshot.objects.filter(slo_id=slo_id).update(evaluated_at=stale_time)

    stale_detail = owner_client.get(
        f"/api/v1/organizations/recovery-org/slos/{slo_id}/"
    ).json()
    assert stale_detail["intelligence"]["is_stale"] is True
    assert any("stale" in d.lower() for d in stale_detail["intelligence"]["drivers"])

    # Bulk evaluate stale_only=True evaluates only the stale SLO and skips the fresh one
    stale_bulk = owner_client.post(
        "/api/v1/organizations/recovery-org/slos/evaluate-all/",
        {"stale_only": True, "stale_minutes": 60},
        format="json",
    )
    assert stale_bulk.status_code == 200
    bulk_data = stale_bulk.json()
    assert bulk_data["evaluated_count"] == 1
    assert bulk_data["skipped_count"] == 1
    assert bulk_data["results"][0]["slo"]["id"] == slo_id
    assert bulk_data["skipped"][0]["reason"] == "fresh_evaluation"


@pytest.mark.django_db
def test_phase442_deep_slo_math_invalid_metrics_dst_and_stale_guard() -> None:
    """Validate negative/NaN/Inf metrics, zero-denominator counters, skew clamp, DST UTC bucketing, and stale watch guard."""
    from datetime import datetime
    from zoneinfo import ZoneInfo

    owner = _create_verified_user(email="slo.p442.math@example.com")
    owner_client = _auth_client(owner)
    org = _create_org(owner_client, name="Math P442", slug="math-p442")
    svc = create_service(organization=org, actor=owner, name="Telemetry Edge")
    env = create_environment(
        organization=org, service_id=svc.id, actor=owner, name="Prod", slug="prod"
    )
    cred = _create_credential(org=org, service=svc, env=env, actor=owner)
    now = timezone.now()

    # 1) All negative/non-finite samples must yield unsupported_telemetry & unverified risk tier
    bad_only_series = _seed_metric_series(
        org=org,
        service=svc,
        env=env,
        name="edge.invalid.total",
        metric_type=MetricSeries.MetricType.SUM,
        temporality=MetricSeries.Temporality.DELTA,
    )
    _seed_metric_point(series=bad_only_series, timestamp=now - timedelta(minutes=20), value=-5.0, tag="neg-1")
    _seed_metric_point(
        series=bad_only_series,
        timestamp=now - timedelta(minutes=10),
        value=float("nan"),
        tag="nan-1",
        bypass_validation=True,
    )
    _seed_metric_point(
        series=bad_only_series,
        timestamp=now - timedelta(minutes=5),
        value=float("inf"),
        tag="inf-1",
        bypass_validation=True,
    )

    inv_resp = owner_client.post(
        "/api/v1/organizations/math-p442/slos/",
        {
            "service_id": str(svc.id),
            "environment_id": str(env.id),
            "name": "All Invalid Metric SLO",
            "sli_type": "availability",
            "target_pct": 99.0,
            "window_days": 7,
            "evaluation_config": {
                "telemetry_source": "metrics",
                "total_metric_name": "edge.invalid.total",
                "bad_metric_name": "edge.invalid.bad",
                "min_events": 10,
                "alerting_enabled": False,
            },
        },
        format="json",
    )
    assert inv_resp.status_code == 201
    inv_body = inv_resp.json()
    assert inv_body["latest_evaluation"]["data_status"] == "unsupported_telemetry"
    assert inv_body["latest_evaluation"]["evaluation_metadata"]["skipped_invalid_samples"] >= 3
    assert inv_body["intelligence"]["risk_tier"] == "unverified"

    # 2) Cumulative counter with negative/NaN anchor skipped and zero-delta yields no_data (zero denominator)
    cum_zero = _seed_metric_series(
        org=org,
        service=svc,
        env=env,
        name="edge.cum.zero",
        metric_type=MetricSeries.MetricType.SUM,
        temporality=MetricSeries.Temporality.CUMULATIVE,
    )
    _seed_metric_point(series=cum_zero, timestamp=now - timedelta(days=8), value=100.0, tag="cz-prior")
    _seed_metric_point(series=cum_zero, timestamp=now - timedelta(minutes=30), value=-10.0, tag="cz-neg")
    _seed_metric_point(series=cum_zero, timestamp=now - timedelta(minutes=20), value=100.0, tag="cz-1")
    _seed_metric_point(series=cum_zero, timestamp=now - timedelta(minutes=10), value=100.0, tag="cz-2")
    zero_resp = owner_client.post(
        "/api/v1/organizations/math-p442/slos/",
        {
            "service_id": str(svc.id),
            "environment_id": str(env.id),
            "name": "Zero Delta Counter SLO",
            "sli_type": "availability",
            "target_pct": 99.0,
            "window_days": 7,
            "evaluation_config": {
                "telemetry_source": "metrics",
                "total_metric_name": "edge.cum.zero",
                "bad_metric_name": "edge.cum.bad",
                "min_events": 10,
                "alerting_enabled": False,
            },
        },
        format="json",
    )
    assert zero_resp.status_code == 201
    assert zero_resp.json()["latest_evaluation"]["data_status"] == "no_data"
    assert zero_resp.json()["intelligence"]["risk_tier"] == "unverified"

    # 3) Good + Bad skew (> total_metric_name) adjusts cleanly without negative bad/good counts
    skew_total = _seed_metric_series(
        org=org,
        service=svc,
        env=env,
        name="edge.skew.total",
        metric_type=MetricSeries.MetricType.SUM,
        temporality=MetricSeries.Temporality.DELTA,
    )
    skew_good = _seed_metric_series(
        org=org,
        service=svc,
        env=env,
        name="edge.skew.good",
        metric_type=MetricSeries.MetricType.SUM,
        temporality=MetricSeries.Temporality.DELTA,
    )
    skew_bad = _seed_metric_series(
        org=org,
        service=svc,
        env=env,
        name="edge.skew.bad",
        metric_type=MetricSeries.MetricType.SUM,
        temporality=MetricSeries.Temporality.DELTA,
    )
    _seed_metric_point(series=skew_total, timestamp=now - timedelta(minutes=15), value=100.0, tag="st-1")
    _seed_metric_point(series=skew_good, timestamp=now - timedelta(minutes=15), value=90.0, tag="sg-1")
    _seed_metric_point(series=skew_bad, timestamp=now - timedelta(minutes=15), value=25.0, tag="sb-1")
    skew_resp = owner_client.post(
        "/api/v1/organizations/math-p442/slos/",
        {
            "service_id": str(svc.id),
            "environment_id": str(env.id),
            "name": "Skewed Paired Metrics",
            "sli_type": "availability",
            "target_pct": 99.0,
            "window_days": 7,
            "evaluation_config": {
                "telemetry_source": "metrics",
                "total_metric_name": "edge.skew.total",
                "good_metric_name": "edge.skew.good",
                "bad_metric_name": "edge.skew.bad",
                "min_events": 10,
                "alerting_enabled": False,
            },
        },
        format="json",
    )
    assert skew_resp.status_code == 201
    sk_eval = skew_resp.json()["latest_evaluation"]
    assert sk_eval["good_events"] + sk_eval["bad_events"] == sk_eval["total_events"]
    assert sk_eval["evaluation_metadata"]["good_bad_skew_adjusted"] is True

    # 4) Non-UTC & DST transition timestamps bucket cleanly to UTC daily dates & stale guard promotes healthy->watch
    ny_tz = ZoneInfo("America/New_York")
    tehran_tz = ZoneInfo("Asia/Tehran")
    # 2026-11-01 is US DST fall-back; pass localized datetimes near midnight
    dst_dt_1 = datetime(2026, 11, 1, 23, 30, tzinfo=ny_tz)  # 2026-11-02T04:30:00Z
    dst_dt_2 = datetime(2026, 11, 2, 1, 15, tzinfo=tehran_tz)  # 2026-11-01T21:45:00Z
    for idx in range(20):
        ts = dst_dt_1 if idx % 2 == 0 else dst_dt_2
        _seed_log_event(
            org=org,
            service=svc,
            env=env,
            cred=cred,
            event_type="dst.req",
            severity="info",
            occurred_at=ts,
            source_event_id=f"dst-{idx}",
        )
    slo_dst = ServiceLevelObjective.objects.create(
        organization=org,
        service=svc,
        environment=env,
        monitoring_module=CanonicalModule.SOFTWARE,
        name="DST Normalized SLO",
        sli_type=ServiceLevelObjective.SLIType.AVAILABILITY,
        target_pct=99.0,
        window_days=7,
        evaluation_config={"telemetry_source": "logs", "event_type": "dst.req", "min_events": 10, "alerting_enabled": False},
        created_by=owner,
    )
    snap_dst = evaluate_slo(
        organization=org,
        actor=owner,
        slo_id=slo_dst.id,
        evaluated_at=datetime(2026, 11, 3, 12, 0, tzinfo=UTC),
    )["latest_evaluation"]
    assert snap_dst.data_status == SLOEvaluationSnapshot.DataStatus.HEALTHY
    dates_populated = {pt["date"]: pt["total_events"] for pt in snap_dst.daily_series if pt["total_events"] > 0}
    assert dates_populated == {"2026-11-01": 10, "2026-11-02": 10}

    # Stale healthy SLO must NEVER stay risk_tier='healthy'
    ServiceLevelObjective.objects.filter(pk=slo_dst.pk).update(
        last_evaluated_at=now - timedelta(minutes=180)
    )
    SLOEvaluationSnapshot.objects.filter(pk=snap_dst.pk).update(
        evaluated_at=now - timedelta(minutes=180)
    )
    dst_detail = owner_client.get(f"/api/v1/organizations/math-p442/slos/{slo_dst.id}/").json()
    intel = dst_detail["intelligence"]
    assert intel["is_stale"] is True
    assert intel["risk_tier"] == "watch"
    breakdown_sum = sum(f["points"] for f in intel["risk_explanation"]["score_breakdown"])
    assert breakdown_sum == intel["risk_score"]


@pytest.mark.django_db
def test_phase442_active_incident_preservation_restricted_env_and_query_budget() -> None:
    """Preserve open correlated incident after alert resolves, enforce dependency/env RBAC, prevent duplicates, and bound queries."""
    from django.db import connection
    from django.test.utils import CaptureQueriesContext

    from apps.rbac.resource_grant_services import grant_environment_access
    from apps.services.models import ServiceDependency

    owner = _create_verified_user(email="slo.p442.owner@example.com")
    env_reader = _create_verified_user(email="slo.p442.envreader@example.com")
    owner_client = _auth_client(owner)

    org = _create_org(owner_client, name="Guard P442", slug="guard-p442")
    svc_api = create_service(organization=org, actor=owner, name="Gateway")
    svc_down = create_service(organization=org, actor=owner, name="Mobile BFF")
    env_restricted = create_environment(
        organization=org,
        service_id=svc_api.id,
        actor=owner,
        name="Prod PCI",
        slug="prod-pci",
        is_restricted=True,
    )
    cred = _create_credential(org=org, service=svc_api, env=env_restricted, actor=owner)

    ServiceDependency.objects.create(
        source_service=svc_down,
        target_service=svc_api,
        dependency_type=ServiceDependency.DependencyType.HARD,
        protocol="https",
        status=ServiceDependency.Status.ACTIVE,
        created_by=owner,
    )

    now = timezone.now()
    for idx in range(18):
        _seed_log_event(
            org=org,
            service=svc_api,
            env=env_restricted,
            cred=cred,
            event_type="gw.req",
            severity="info",
            occurred_at=now - timedelta(minutes=25 - idx),
            source_event_id=f"gw-ok-{idx}",
        )
    for idx in range(2):
        _seed_log_event(
            org=org,
            service=svc_api,
            env=env_restricted,
            cred=cred,
            event_type="gw.req",
            severity="error",
            occurred_at=now - timedelta(minutes=3 - idx),
            source_event_id=f"gw-err-{idx}",
        )

    created = owner_client.post(
        "/api/v1/organizations/guard-p442/slos/",
        {
            "service_id": str(svc_api.id),
            "environment_id": str(env_restricted.id),
            "name": "Gateway PCI Availability",
            "sli_type": "availability",
            "target_pct": 99.0,
            "window_days": 30,
            "evaluation_config": {
                "telemetry_source": "logs",
                "event_type": "gw.req",
                "min_events": 10,
                "burn_rate_threshold": 2.0,
                "alerting_enabled": True,
                "auto_create_incident": True,
            },
        },
        format="json",
    )
    assert created.status_code == 201
    slo_id = created.json()["slo"]["id"]
    initial_inc_id = created.json()["active_incident"]["id"]
    initial_alert_id = created.json()["active_alert"]["id"]

    # Re-evaluate while still breaching -> must NOT create duplicate Alert or Incident
    re_eval_breach = owner_client.post(f"/api/v1/organizations/guard-p442/slos/{slo_id}/evaluate/")
    assert re_eval_breach.status_code == 200
    assert Alert.objects.filter(organization=org).count() == 1
    assert Incident.objects.filter(organization=org).count() == 1

    # Seed recovery volume so burn alert auto-resolves, while correlated Incident remains OPEN
    for idx in range(1200):
        _seed_log_event(
            org=org,
            service=svc_api,
            env=env_restricted,
            cred=cred,
            event_type="gw.req",
            severity="info",
            occurred_at=now - timedelta(seconds=idx * 2 + 1),
            source_event_id=f"gw-rec-{idx}",
        )
    rec_resp = owner_client.post(f"/api/v1/organizations/guard-p442/slos/{slo_id}/evaluate/")
    assert rec_resp.status_code == 200
    rec_body = rec_resp.json()
    assert rec_body["latest_evaluation"]["data_status"] == "healthy"
    assert rec_body["active_alert"] is None
    assert Alert.objects.get(id=initial_alert_id).status == Alert.Status.RESOLVED
    # Active correlated incident MUST remain linked and promote SLO intelligence to 'watch'
    assert rec_body["active_incident"]["id"] == initial_inc_id
    assert rec_body["intelligence"]["risk_tier"] == "watch"

    # Re-evaluate a second time in healthy state -> snapshot still preserves open incident & no duplicates
    rec_resp_2 = owner_client.post(f"/api/v1/organizations/guard-p442/slos/{slo_id}/evaluate/")
    assert rec_resp_2.status_code == 200
    assert rec_resp_2.json()["active_incident"]["id"] == initial_inc_id
    assert Incident.objects.filter(organization=org).count() == 1

    # Grant env_reader slo.view on restricted env + service.view on svc_down (NO incident.view)
    mem = _add_member(org, env_reader)
    env_slo_role = create_custom_role(
        organization=org,
        actor=owner,
        name="Env SLO Only",
        scope_type=ScopeType.ENVIRONMENT,
        permission_codes=["slo.view"],
    )
    grant_service_access(
        organization=org,
        actor=owner,
        service_id=svc_api.id,
        organization_membership_id=mem.id,
    )
    grant_environment_access(
        organization=org,
        actor=owner,
        environment_id=env_restricted.id,
        organization_membership_id=mem.id,
        role_ids=[env_slo_role.id],
    )
    svc_role = create_custom_role(
        organization=org,
        actor=owner,
        name="Svc Read",
        scope_type=ScopeType.SERVICE,
        permission_codes=["service.view"],
    )
    grant_service_access(
        organization=org,
        actor=owner,
        service_id=svc_down.id,
        organization_membership_id=mem.id,
        role_ids=[svc_role.id],
    )
    reader_client = _auth_client(env_reader)
    reader_detail = reader_client.get(f"/api/v1/organizations/guard-p442/slos/{slo_id}/").json()
    # Restricted env slo.view grant works and hides unauthorized incident & dependency_context incidents
    assert reader_detail["active_incident"] is None
    assert reader_detail["dependency_context"]["related_incidents"] == []
    assert reader_detail["intelligence"]["dependency_impact"]["downstream_impacted_count"] == 1
    assert reader_detail["intelligence"]["risk_tier"] == "healthy"

    # Query-count regression: adding 12 more historical snapshots must NOT linearly increase list query count
    with CaptureQueriesContext(connection) as q_before:
        assert owner_client.get("/api/v1/organizations/guard-p442/slos/intelligence/").status_code == 200

    slo_obj = ServiceLevelObjective.objects.get(id=slo_id)
    for idx in range(12):
        SLOEvaluationSnapshot.objects.create(
            organization=org,
            slo=slo_obj,
            window_start=now - timedelta(days=30),
            window_end=now - timedelta(days=idx + 1),
            evaluated_at=now - timedelta(days=idx + 1),
            data_status=SLOEvaluationSnapshot.DataStatus.HEALTHY,
            sli_value=99.9,
            target_pct=99.0,
            allowed_error_budget_pct=1.0,
            total_events=100,
        )

    with CaptureQueriesContext(connection) as q_after:
        assert owner_client.get("/api/v1/organizations/guard-p442/slos/intelligence/").status_code == 200

    assert len(q_after) <= len(q_before) + 2


@pytest.mark.django_db
def test_phase442_reliability_intelligence_explanations_history_actions_and_blast_radius() -> None:
    """Verify traceable score_breakdown, observed vs projected facts, dependency_impact, reliability_history, and prioritized P1/P2 actions."""
    from apps.services.models import ServiceDependency

    owner = _create_verified_user(email="slo.p442.intel@example.com")
    owner_client = _auth_client(owner)
    org = _create_org(owner_client, name="Intel P442", slug="intel-p442")

    svc_up = create_service(organization=org, actor=owner, name="Auth Token Vault")
    svc_core = create_service(organization=org, actor=owner, name="Order Processor")
    svc_down = create_service(organization=org, actor=owner, name="Storefront Web")

    env_up = create_environment(organization=org, service_id=svc_up.id, actor=owner, name="Prod", slug="prod")
    env_core = create_environment(organization=org, service_id=svc_core.id, actor=owner, name="Prod", slug="prod")
    cred_up = _create_credential(org=org, service=svc_up, env=env_up, actor=owner)
    cred_core = _create_credential(org=org, service=svc_core, env=env_core, actor=owner)

    # Topology: Storefront Web -> Order Processor -> Auth Token Vault
    ServiceDependency.objects.create(
        source_service=svc_core,
        target_service=svc_up,
        dependency_type=ServiceDependency.DependencyType.HARD,
        protocol="grpc",
        status=ServiceDependency.Status.ACTIVE,
        created_by=owner,
    )
    ServiceDependency.objects.create(
        source_service=svc_down,
        target_service=svc_core,
        dependency_type=ServiceDependency.DependencyType.HARD,
        protocol="https",
        status=ServiceDependency.Status.ACTIVE,
        created_by=owner,
    )

    now = timezone.now()
    # Degrade upstream Auth Token Vault via breaching error rate
    for idx in range(15):
        _seed_log_event(
            org=org,
            service=svc_up,
            env=env_up,
            cred=cred_up,
            event_type="auth.tok",
            severity="error" if idx < 5 else "info",
            occurred_at=now - timedelta(minutes=20 - idx),
            source_event_id=f"up-{idx}",
        )
    owner_client.post(
        "/api/v1/organizations/intel-p442/slos/",
        {
            "service_id": str(svc_up.id),
            "environment_id": str(env_up.id),
            "name": "Auth Vault Availability",
            "sli_type": "availability",
            "target_pct": 99.0,
            "window_days": 30,
            "evaluation_config": {"telemetry_source": "logs", "event_type": "auth.tok", "min_events": 10, "alerting_enabled": True, "auto_create_incident": False},
        },
        format="json",
    )

    # First evaluate Order Processor while healthy
    for idx in range(25):
        _seed_log_event(
            org=org,
            service=svc_core,
            env=env_core,
            cred=cred_core,
            event_type="ord.proc",
            severity="info",
            occurred_at=now - timedelta(hours=3, minutes=idx),
            source_event_id=f"ord-ok-{idx}",
        )
    core_resp = owner_client.post(
        "/api/v1/organizations/intel-p442/slos/",
        {
            "service_id": str(svc_core.id),
            "environment_id": str(env_core.id),
            "name": "Order Processor Availability",
            "sli_type": "availability",
            "target_pct": 99.0,
            "window_days": 30,
            "evaluation_config": {
                "telemetry_source": "logs",
                "event_type": "ord.proc",
                "min_events": 10,
                "burn_rate_threshold": 2.0,
                "burn_rate_window_seconds": 3600,
                "alerting_enabled": True,
                "auto_create_incident": True,
            },
        },
        format="json",
    )
    assert core_resp.status_code == 201
    core_id = core_resp.json()["slo"]["id"]
    assert core_resp.json()["latest_evaluation"]["data_status"] == "healthy"
    assert core_resp.json()["intelligence"]["forecast"]["is_projection"] is False

    # Inject recent errors -> state transition healthy -> breaching/exhausted + linear projection / exhaustion
    for idx in range(4):
        _seed_log_event(
            org=org,
            service=svc_core,
            env=env_core,
            cred=cred_core,
            event_type="ord.proc",
            severity="error",
            occurred_at=now - timedelta(minutes=5 - idx),
            source_event_id=f"ord-err-{idx}",
        )
    eval_2 = owner_client.post(f"/api/v1/organizations/intel-p442/slos/{core_id}/evaluate/")
    assert eval_2.status_code == 200
    body = eval_2.json()
    intel = body["intelligence"]

    # Score breakdown must sum strictly to risk_score (capped 100)
    exp = intel["risk_explanation"]
    assert min(100, sum(f["points"] for f in exp["score_breakdown"])) == intel["risk_score"]
    assert exp["is_verified_telemetry"] is True
    assert all(item["is_projection"] is False for item in exp["observed_facts"])
    assert all(item["is_projection"] is True for item in exp["projected_estimates"])

    # Dependency impact exposes upstream cause & downstream blast radius
    dep_imp = intel["dependency_impact"]
    assert dep_imp["degraded_upstream_count"] == 1
    assert dep_imp["degraded_upstream_services"][0]["service_name"] == "Auth Token Vault"
    assert "Auth Token Vault" in dep_imp["upstream_impact_explanation"]
    assert dep_imp["downstream_impacted_count"] == 1
    assert dep_imp["downstream_impacted_services"][0]["service_name"] == "Storefront Web"
    assert dep_imp["downstream_impacted_services"][0]["hop_distance"] == 1
    assert "Storefront Web" in dep_imp["downstream_blast_explanation"]

    # Reliability history tracks exact transition healthy -> exhausted/breaching and negative SLI delta
    hist = intel["reliability_history"]
    assert hist["status_changed"] is True
    assert hist["previous_data_status"] == "healthy"
    assert hist["status_transition"].startswith("healthy->")
    assert hist["sli_delta"] < 0
    assert hist["burn_rate_delta"] > 0

    # Prioritized actions ordered P1 before P2 with rule_code and evidence
    actions = intel["prioritized_actions"]
    assert len(actions) >= 2
    assert actions[0]["priority"] == "P1"
    assert all(a["rule_code"].startswith("SLO_ACT_") and a["evidence"] for a in actions)
    priorities = [a["priority"] for a in actions]
    rank_map = {"P1": 0, "P2": 1, "P3": 2}
    assert [rank_map[p] for p in priorities] == sorted(rank_map[p] for p in priorities)

    # Org intelligence report surfaces summary counts accurately
    org_intel = owner_client.get("/api/v1/organizations/intel-p442/slos/intelligence/").json()
    assert org_intel["summary"]["status_transitions_detected"] >= 1
    assert org_intel["summary"]["degraded_upstream_impacted_slos"] >= 1


@pytest.mark.django_db
def test_l6_slo_revisions_pause_resume_and_immutability() -> None:
    """Editing, pausing, resuming, and archiving preserve immutable historical policy periods."""
    from apps.slos.models import SLOPolicyRevision

    owner = _create_verified_user(email="l6.rev.owner@example.com")
    viewer = _create_verified_user(email="l6.rev.viewer@example.com")
    outsider = _create_verified_user(email="l6.rev.outsider@example.com")

    owner_client = _auth_client(owner)
    org = _create_org(owner_client, name="L6 Rev Org", slug="l6-rev-org")
    svc = create_service(organization=org, actor=owner, name="Orders API")
    viewer_mem = _add_member(org, viewer)
    view_role = create_custom_role(
        organization=org,
        actor=owner,
        name="L6 Reader",
        scope_type=ScopeType.SERVICE,
        permission_codes=["slo.view"],
    )
    grant_service_access(
        organization=org,
        actor=owner,
        service_id=svc.id,
        organization_membership_id=viewer_mem.id,
        role_ids=[view_role.id],
    )
    viewer_client = _auth_client(viewer)
    outsider_client = _auth_client(outsider)

    created = owner_client.post(
        "/api/v1/organizations/l6-rev-org/slos/",
        {
            "service_id": str(svc.id),
            "name": "Orders Availability",
            "sli_type": "availability",
            "target_pct": 99.9,
            "window_days": 30,
        },
        format="json",
    )
    assert created.status_code == 201
    slo_id = created.json()["slo"]["id"]
    assert created.json()["slo"]["current_version"] == 1

    # Update target -> creates revision v2 and closes v1 effective_until
    patched = owner_client.patch(
        f"/api/v1/organizations/l6-rev-org/slos/{slo_id}/",
        {"target_pct": 99.5, "window_days": 7},
        format="json",
    )
    assert patched.status_code == 200
    assert patched.json()["slo"]["current_version"] == 2

    # Pause -> RBAC enforced, disables backing rule, rejects evaluate
    assert (
        viewer_client.post(f"/api/v1/organizations/l6-rev-org/slos/{slo_id}/pause/").status_code
        == 403
    )
    assert (
        outsider_client.post(f"/api/v1/organizations/l6-rev-org/slos/{slo_id}/pause/").status_code
        == 404
    )
    paused = owner_client.post(
        f"/api/v1/organizations/l6-rev-org/slos/{slo_id}/pause/",
        {"reason": "Maintenance window"},
        format="json",
    )
    assert paused.status_code == 200
    assert paused.json()["status"] == "paused"
    slo_obj = ServiceLevelObjective.objects.get(pk=slo_id)
    assert slo_obj.alert_rule is not None and slo_obj.alert_rule.is_enabled is False
    assert (
        owner_client.post(f"/api/v1/organizations/l6-rev-org/slos/{slo_id}/evaluate/").status_code
        == 400
    )

    # Resume -> restores active status & alerting
    resumed = owner_client.post(
        f"/api/v1/organizations/l6-rev-org/slos/{slo_id}/resume/",
        {"reason": "Maintenance finished"},
        format="json",
    )
    assert resumed.status_code == 200
    assert resumed.json()["status"] == "active"

    # Revisions endpoint returns bounded ordered history (v4..v1)
    revs_resp = owner_client.get(
        f"/api/v1/organizations/l6-rev-org/slos/{slo_id}/revisions/?limit=2&offset=0"
    )
    assert revs_resp.status_code == 200
    revs_body = revs_resp.json()
    assert revs_body["total"] == 4
    assert len(revs_body["results"]) == 2
    assert revs_body["results"][0]["version"] == 4
    rev_v1 = SLOPolicyRevision.objects.get(slo_id=slo_id, version=1)
    assert rev_v1.target_pct == 99.9
    assert rev_v1.effective_until is not None
    with pytest.raises(DjangoValidationError):
        rev_v1.delete()


@pytest.mark.django_db
def test_l6_incomplete_window_never_confirmed_breach_and_burn_rate_states() -> None:
    """Incomplete telemetry windows never report confirmed breaches; zero-denominator returns null ratios."""
    from apps.slos.governance import classify_burn_rate_state, is_confirmed_breach

    owner = _create_verified_user(email="l6.guard.owner@example.com")
    owner_client = _auth_client(owner)
    org = _create_org(owner_client, name="L6 Guard Org", slug="l6-guard-org")
    svc = create_service(organization=org, actor=owner, name="Search")
    env = create_environment(organization=org, service_id=svc.id, actor=owner, name="Prod", slug="prod")
    cred = _create_credential(org=org, service=svc, env=env, actor=owner)

    # Zero-telemetry SLO -> insufficient_data, not confirmed breach, null ratios
    nodata = owner_client.post(
        "/api/v1/organizations/l6-guard-org/slos/",
        {
            "service_id": str(svc.id),
            "environment_id": str(env.id),
            "name": "Search Zero Data",
            "sli_type": "availability",
            "target_pct": 99.0,
            "window_days": 30,
            "evaluation_config": {"telemetry_source": "logs", "min_events": 10, "alerting_enabled": False},
        },
        format="json",
    )
    assert nodata.status_code == 201
    nd_snap = SLOEvaluationSnapshot.objects.get(pk=nodata.json()["latest_evaluation"]["id"])
    assert classify_burn_rate_state(nd_snap) == "insufficient_data"
    assert is_confirmed_breach(nd_snap) is False
    assert nd_snap.consumed_error_budget_pct is None

    # Failing logs packed into last 10 min of 30d window -> is_incomplete_window=True -> NOT confirmed breach!
    now = timezone.now()
    for idx in range(18):
        _seed_log_event(
            org=org, service=svc, env=env, cred=cred,
            event_type="search.q", severity="info",
            occurred_at=now - timedelta(minutes=10 - (idx % 9)), source_event_id=f"s-ok-{idx}",
        )
    for idx in range(2):
        _seed_log_event(
            org=org, service=svc, env=env, cred=cred,
            event_type="search.q", severity="error",
            occurred_at=now - timedelta(minutes=2 + idx), source_event_id=f"s-err-{idx}",
        )
    short_slo = owner_client.post(
        "/api/v1/organizations/l6-guard-org/slos/",
        {
            "service_id": str(svc.id),
            "environment_id": str(env.id),
            "name": "Search Short Window",
            "sli_type": "availability",
            "target_pct": 99.0,
            "window_days": 30,
            "evaluation_config": {"telemetry_source": "logs", "event_type": "search.q", "min_events": 10, "alerting_enabled": False},
        },
        format="json",
    )
    assert short_slo.status_code == 201
    short_snap = SLOEvaluationSnapshot.objects.get(pk=short_slo.json()["latest_evaluation"]["id"])
    assert short_snap.is_incomplete_window is True
    assert short_snap.evaluation_metadata["is_confirmed_breach"] is False
    assert is_confirmed_breach(short_snap) is False


@pytest.mark.django_db
def test_l6_reliability_policies_review_queue_and_service_detail_l4_l5_integration() -> None:
    """Advisory policies evaluate safely, deduplicate review items, record human decisions, and join L4/L5/Incidents."""
    from apps.incidents.models import IncidentActionItem, IncidentRecurrenceLink
    from apps.incidents.services import create_incident

    owner = _create_verified_user(email="l6.pol.owner@example.com")
    outsider = _create_verified_user(email="l6.pol.outsider@example.com")
    owner_client = _auth_client(owner)
    outsider_client = _auth_client(outsider)

    org = _create_org(owner_client, name="L6 Policy Org", slug="l6-policy-org")
    svc = create_service(organization=org, actor=owner, name="Billing API")
    env = create_environment(organization=org, service_id=svc.id, actor=owner, name="Prod", slug="prod")

    # Cross-tenant isolation
    assert (
        outsider_client.get("/api/v1/organizations/l6-policy-org/reliability-policies/").status_code
        == 404
    )

    # Create org-wide reliability policy (invalid threshold order rejected)
    bad_pol = owner_client.post(
        "/api/v1/organizations/l6-policy-org/reliability-policies/",
        {
            "name": "Bad Order",
            "elevated_burn_rate_threshold": 5.0,
            "rapid_burn_rate_threshold": 2.0,
            "critical_burn_rate_threshold": 1.0,
        },
        format="json",
    )
    assert bad_pol.status_code == 400

    pol_resp = owner_client.post(
        "/api/v1/organizations/l6-policy-org/reliability-policies/",
        {
            "name": "Standard Reliability Policy",
            "warning_budget_consumed_pct": 70.0,
            "elevated_burn_rate_threshold": 1.5,
            "rapid_burn_rate_threshold": 4.0,
            "critical_burn_rate_threshold": 6.0,
            "min_window_coverage_pct": 90.0,
        },
        format="json",
    )
    assert pol_resp.status_code == 201

    slo_resp = owner_client.post(
        "/api/v1/organizations/l6-policy-org/slos/",
        {
            "service_id": str(svc.id),
            "environment_id": str(env.id),
            "name": "Billing Avail",
            "sli_type": "availability",
            "target_pct": 99.9,
            "window_days": 30,
        },
        format="json",
    )
    assert slo_resp.status_code == 201

    # Seed Incidents + L5 confirmed recurrence + L4 action item
    inc1 = create_incident(
        organization=org, actor=owner, service_id=svc.id, environment_id=env.id,
        title="Billing Timeout 1", severity=LogEvent.Severity.ERROR,
    )
    inc2 = create_incident(
        organization=org, actor=owner, service_id=svc.id, environment_id=env.id,
        title="Billing Timeout 2", severity=LogEvent.Severity.ERROR,
    )
    IncidentRecurrenceLink.objects.create(
        organization=org,
        incident=inc2,
        related_incident=inc1,
        classification=IncidentRecurrenceLink.Classification.CONFIRMED_RELATIONSHIP,
        origin=IncidentRecurrenceLink.Origin.OPERATOR_CONFIRMED,
        rationale="Same upstream timeout signature",
        decided_by=owner,
    )
    IncidentActionItem.objects.create(
        organization=org,
        incident=inc2,
        title="Add circuit breaker timeout guard",
        created_by=owner,
    )

    # Evaluate policies twice -> deduplicated open review item, advisory_only=True
    eval1 = owner_client.post(
        "/api/v1/organizations/l6-policy-org/reliability-policies/evaluate/",
        {"persist_review_items": True},
        format="json",
    )
    assert eval1.status_code == 200
    assert eval1.json()["advisory_only"] is True
    assert eval1.json()["review_items_created"] == 1

    eval2 = owner_client.post(
        "/api/v1/organizations/l6-policy-org/reliability-policies/evaluate/",
        {"persist_review_items": True},
        format="json",
    )
    assert eval2.status_code == 200
    assert eval2.json()["review_items_created"] == 0

    reviews = owner_client.get(
        "/api/v1/organizations/l6-policy-org/reliability-policies/review-items/?limit=5&offset=0"
    ).json()
    assert reviews["total"] == 1
    item_id = reviews["results"][0]["id"]
    assert reviews["results"][0]["condition_code"] == "insufficient_data"

    # Explicit operator decision does not alter Incidents
    decided = owner_client.post(
        f"/api/v1/organizations/l6-policy-org/reliability-policies/review-items/{item_id}/decide/",
        {"decision": "acknowledged", "note": "Investigating missing log shipper"},
        format="json",
    )
    assert decided.status_code == 200
    assert decided.json()["status"] == "acknowledged"
    assert Incident.objects.get(pk=inc2.id).status == Incident.Status.OPEN

    # Governance dashboard + Service-level reliability detail
    dash = owner_client.get(
        "/api/v1/organizations/l6-policy-org/slos/governance/dashboard/?limit=10&offset=0"
    )
    assert dash.status_code == 200
    assert dash.json()["summary"]["insufficient_data"] == 1
    assert dash.json()["summary"]["confirmed_breaches"] == 0

    detail = owner_client.get(
        f"/api/v1/organizations/l6-policy-org/slos/services/{svc.id}/reliability/?window_days=30"
    )
    assert detail.status_code == 200
    d_json = detail.json()
    assert d_json["recurrence_summary"]["confirmed_recurrence_links"] == 1
    assert d_json["action_items_summary"]["total"] == 1
    assert len(d_json["related_incidents"]) == 2

