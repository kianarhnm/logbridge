"""Comprehensive tests for Service Level Objectives (SLO) & Error Budget Management."""

from __future__ import annotations

import csv
import hashlib
import io
from datetime import timedelta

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


def _seed_metric_point(*, series: MetricSeries, timestamp, value: float, tag: str) -> MetricPoint:
    return MetricPoint.objects.create(
        organization=series.organization,
        service=series.service,
        environment=series.environment,
        series=series,
        timestamp=timestamp,
        value=value,
        point_fingerprint=hashlib.sha256(f"{series.id}:{tag}".encode()).hexdigest(),
    )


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
