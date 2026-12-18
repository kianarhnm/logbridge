"""Comprehensive tests for Change Impact Analysis (models, constraints, RBAC, scoring, API)."""

from __future__ import annotations

import hashlib
import json
import uuid
from datetime import datetime, timedelta
from datetime import timezone as dt_timezone

import pytest
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import IntegrityError, transaction
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.models import User as AccountUser
from apps.accounts.tokens import issue_token_pair_for_user
from apps.alerts.models import Alert, AlertRule
from apps.alerts.services import create_alert_rule
from apps.changes.models import (
    AssociationLevel,
    ChangeEvent,
    ChangeEventService,
    ChangeImpactAnalysis,
    ChangeIncidentLink,
)
from apps.changes.scoring import (
    INSUFFICIENT_EVIDENCE,
    POTENTIALLY_RELATED,
    STRONGLY_ASSOCIATED,
    TEMPORAL_AFTER,
    TEMPORAL_BEFORE,
    TEMPORAL_DURING,
    TEMPORALLY_CORRELATED,
    build_metric_delta,
    classify_change_impact,
    classify_change_temporal_position,
)
from apps.incidents.models import Incident, IncidentAffectedService, IncidentTimelineEvent
from apps.incidents.services import create_incident
from apps.integrations.models import IntegrationCredential, ServiceIntegration
from apps.integrations.services import create_opentelemetry_integration
from apps.integrations.validators import OPENTELEMETRY_DEFINITION_CODE
from apps.monitoring.models import OrganizationModule
from apps.monitoring.services import (
    activate_organization_module,
    assign_service_monitoring_module,
)
from apps.organizations.models import Organization, OrganizationMembership
from apps.rbac.catalog import CanonicalModule, ScopeType
from apps.rbac.models import AuthorizationAuditLog
from apps.rbac.resource_grant_services import (
    assign_role_to_environment_grant,
    assign_role_to_service_grant,
    grant_environment_access,
    grant_service_access,
)
from apps.rbac.services import create_custom_role, sync_permission_catalog
from apps.services.models import Environment, Service, ServiceDependency
from apps.services.services import (
    create_environment,
    create_service,
    create_service_dependency,
)
from apps.slos.models import ServiceLevelObjective, SLOEvaluationSnapshot
from apps.telemetry.models import (
    LogEvent,
    MetricPoint,
    MetricSeries,
    RawTelemetryRecord,
)

User = get_user_model()


def _sha256(seed: str) -> str:
    return hashlib.sha256(seed.encode("utf-8")).hexdigest()


def _create_verified_user(*, email: str, password: str = "StrongChangePass!2026") -> AccountUser:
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
    assert resp.status_code == 201, resp.data
    return Organization.objects.get(slug=slug)


def _add_member(org: Organization, user: AccountUser) -> OrganizationMembership:
    return OrganizationMembership.objects.create(
        organization=org,
        user=user,
        status=OrganizationMembership.Status.ACTIVE,
        is_owner=False,
        joined_at=timezone.now(),
    )


def _owner_membership(org: Organization, owner: AccountUser) -> OrganizationMembership:
    return OrganizationMembership.objects.get(organization=org, user=owner)


def _setup_service(
    *,
    owner: AccountUser,
    org: Organization,
    name: str,
) -> tuple[Service, Environment, Environment]:
    service = create_service(
        organization=org,
        actor=owner,
        name=name,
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
    return service, staging, prod


def _seed_log(
    *,
    org: Organization,
    service: Service,
    environment: Environment,
    owner: AccountUser,
    seed: str,
    severity: str,
    occurred_at: datetime,
    message: str = "request handled",
) -> LogEvent:
    integration = ServiceIntegration.objects.filter(
        organization=org,
        service=service,
        environment=environment,
    ).first()
    if integration is None:
        integration, cred, _ = create_opentelemetry_integration(
            organization=org,
            actor=owner,
            service_id=service.id,
            environment_id=environment.id,
            name=f"{service.slug}-{environment.slug}-otel",
            config={"enable_logs": True, "enable_metrics": True, "enable_traces": True},
            create_credential=True,
        )
    else:
        cred = IntegrationCredential.objects.filter(integration=integration).first()
    payload = {"seed": seed}
    raw_bytes = json.dumps(payload, sort_keys=True).encode("utf-8")
    raw = RawTelemetryRecord.objects.create(
        organization=org,
        service=service,
        environment=environment,
        integration=integration,
        integration_credential=cred,
        content_type="application/json",
        payload_bytes=len(raw_bytes),
        payload=payload,
        payload_hash=_sha256(f"raw:{seed}"),
    )
    return LogEvent.objects.create(
        organization=org,
        service=service,
        environment=environment,
        raw_record=raw,
        integration=integration,
        monitoring_module=CanonicalModule.SOFTWARE,
        source=OPENTELEMETRY_DEFINITION_CODE,
        source_event_id=seed,
        event_type="http.request",
        severity=severity,
        message=message,
        occurred_at=occurred_at,
        received_at=occurred_at,
        attributes={},
        fingerprint=_sha256(f"log:{seed}"),
    )


def _seed_latency_points(
    *,
    org: Organization,
    service: Service,
    environment: Environment,
    values: list[tuple[datetime, float]],
    seed_prefix: str,
) -> MetricSeries:
    series = MetricSeries.objects.create(
        organization=org,
        service=service,
        environment=environment,
        monitoring_module=CanonicalModule.SOFTWARE,
        name="http_server_latency_ms",
        unit="ms",
        metric_type=MetricSeries.MetricType.GAUGE,
        temporality=MetricSeries.Temporality.UNSPECIFIED,
        series_fingerprint=_sha256(f"series:{seed_prefix}:{service.id}:{environment.id}"),
    )
    for idx, (ts, val) in enumerate(values):
        MetricPoint.objects.create(
            organization=org,
            service=service,
            environment=environment,
            series=series,
            timestamp=ts,
            value=val,
            value_type=MetricPoint.ValueType.DOUBLE,
            point_fingerprint=_sha256(f"pt:{seed_prefix}:{idx}:{ts.isoformat()}"),
        )
    return series


# ---------------------------------------------------------------------------
# Pure-Python Deterministic Scoring & Epistemic Classification Tests
# ---------------------------------------------------------------------------


def test_scoring_empty_returns_insufficient_evidence_and_no_fabricated_numbers() -> None:
    empty_cmp = {
        "error_rate_pct": build_metric_delta(
            baseline_value=None,
            post_value=None,
            baseline_status="unavailable",
            post_status="unavailable",
            baseline_source="none",
            post_source="none",
            unit="%",
            lower_is_better=True,
        ),
        "availability_pct": build_metric_delta(
            baseline_value=None,
            post_value=None,
            baseline_status="unavailable",
            post_status="unavailable",
            baseline_source="none",
            post_source="none",
            unit="%",
            lower_is_better=False,
        ),
        "latency_p95_ms": build_metric_delta(
            baseline_value=None,
            post_value=None,
            baseline_status="unavailable",
            post_status="unavailable",
            baseline_source="none",
            post_source="none",
            unit="ms",
            lower_is_better=True,
        ),
        "traffic_count": build_metric_delta(
            baseline_value=None,
            post_value=None,
            baseline_status="unavailable",
            post_status="unavailable",
            baseline_source="none",
            post_source="none",
            unit="events",
            lower_is_better=None,
        ),
    }
    res = classify_change_impact(
        change_title="Deploy v1.2",
        change_type="deployment",
        started_at_iso="2026-12-17T10:00:00+00:00",
        direct_services=[{"service_id": "s1", "slug": "api"}],
        dependent_services=[],
        telemetry_comparison=empty_cmp,
        alerts=[],
        incidents=[],
        slo_impacts=[],
        concurrent_changes=[],
        telemetry_permitted=True,
        baseline_window_minutes=60,
        post_window_minutes=60,
    )
    assert res["association_level"] == INSUFFICIENT_EVIDENCE
    assert res["confidence_score"] is None
    assert res["has_sufficient_telemetry"] is False
    assert any(f["code"] == "telemetry_absent" for f in res["observed_facts"])
    assert any(h["code"] == "delayed_impact_possible" for h in res["unverified_hypotheses"])


def test_scoring_healthy_deploy_is_not_flagged_as_correlated_degradation() -> None:
    cmp_ok = {
        "error_rate_pct": build_metric_delta(
            baseline_value=0.0,
            post_value=0.0,
            baseline_status="available",
            post_status="available",
            baseline_source="logs",
            post_source="logs",
            unit="%",
            lower_is_better=True,
        ),
        "availability_pct": build_metric_delta(
            baseline_value=100.0,
            post_value=100.0,
            baseline_status="available",
            post_status="available",
            baseline_source="derived_from_logs",
            post_source="derived_from_logs",
            unit="%",
            lower_is_better=False,
        ),
        "latency_p95_ms": build_metric_delta(
            baseline_value=120.0,
            post_value=118.0,
            baseline_status="available",
            post_status="available",
            baseline_source="metrics",
            post_source="metrics",
            unit="ms",
            lower_is_better=True,
        ),
        "traffic_count": build_metric_delta(
            baseline_value=1000.0,
            post_value=1010.0,
            baseline_status="available",
            post_status="available",
            baseline_source="metrics",
            post_source="metrics",
            unit="events",
            lower_is_better=None,
        ),
    }
    res = classify_change_impact(
        change_title="Safe CSS release",
        change_type="release",
        started_at_iso="2026-12-17T10:00:00+00:00",
        direct_services=[{"service_id": "s1", "slug": "web"}],
        dependent_services=[],
        telemetry_comparison=cmp_ok,
        alerts=[],
        incidents=[],
        slo_impacts=[],
        concurrent_changes=[],
        telemetry_permitted=True,
        baseline_window_minutes=60,
        post_window_minutes=60,
    )
    assert res["association_level"] == INSUFFICIENT_EVIDENCE
    assert res["has_sufficient_telemetry"] is True
    assert res["degraded_dimensions"] == []
    assert "No degradation observed" in res["summary"]


def test_scoring_tiers_and_concurrent_change_confounder() -> None:
    weak_alert = classify_change_impact(
        change_title="Config tweak",
        change_type="configuration",
        started_at_iso="2026-12-17T10:00:00+00:00",
        direct_services=[{"service_id": "s1", "slug": "api"}],
        dependent_services=[],
        telemetry_comparison={},
        alerts=[{"title": "Warn GC", "severity": "warning", "service_slug": "api", "impact_scope": "direct", "detected_at": "2026-12-17T10:05:00+00:00"}],
        incidents=[],
        slo_impacts=[],
        concurrent_changes=[],
        telemetry_permitted=True,
        baseline_window_minutes=60,
        post_window_minutes=60,
    )
    assert weak_alert["association_level"] == TEMPORALLY_CORRELATED
    assert 0.0 < weak_alert["confidence_score"] <= 0.42

    potentially = classify_change_impact(
        change_title="Pool update",
        change_type="configuration",
        started_at_iso="2026-12-17T10:00:00+00:00",
        direct_services=[{"service_id": "s1", "slug": "api"}],
        dependent_services=[],
        telemetry_comparison={
            "latency_p95_ms": build_metric_delta(
                baseline_value=100.0,
                post_value=180.0,
                baseline_status="available",
                post_status="available",
                baseline_source="metrics",
                post_source="metrics",
                unit="ms",
                lower_is_better=True,
            ),
        },
        alerts=[{"title": "High latency", "severity": "error", "service_slug": "api", "impact_scope": "direct", "detected_at": "2026-12-17T10:05:00+00:00"}],
        incidents=[],
        slo_impacts=[],
        concurrent_changes=[],
        telemetry_permitted=True,
        baseline_window_minutes=60,
        post_window_minutes=60,
    )
    assert potentially["association_level"] == POTENTIALLY_RELATED

    strong_base_kwargs = dict(
        change_title="Payments v3.0",
        change_type="deployment",
        started_at_iso="2026-12-17T10:00:00+00:00",
        direct_services=[{"service_id": "s1", "slug": "payments"}],
        dependent_services=[{"service_id": "s2", "slug": "checkout", "dependency_type": "hard"}],
        telemetry_comparison={
            "error_rate_pct": build_metric_delta(
                baseline_value=0.2,
                post_value=12.5,
                baseline_status="available",
                post_status="available",
                baseline_source="logs",
                post_source="logs",
                unit="%",
                lower_is_better=True,
            ),
            "traffic_count": build_metric_delta(
                baseline_value=100.0,
                post_value=250.0,
                baseline_status="available",
                post_status="available",
                baseline_source="metrics",
                post_source="metrics",
                unit="events",
                lower_is_better=None,
            ),
        },
        alerts=[{"title": "5xx spike", "severity": "critical", "service_slug": "payments", "impact_scope": "direct", "detected_at": "2026-12-17T10:03:00+00:00"}],
        incidents=[{"title": "Checkout outage", "severity": "critical", "priority": "P1", "service_slug": "payments", "impact_scope": "direct", "first_detected_at": "2026-12-17T10:04:00+00:00"}],
        slo_impacts=[{"slo_name": "Avail", "service_slug": "payments", "impact_scope": "direct", "baseline_status": "healthy", "post_status": "breaching", "regressed": True}],
        telemetry_permitted=True,
        baseline_window_minutes=60,
        post_window_minutes=60,
    )
    strong = classify_change_impact(**strong_base_kwargs, concurrent_changes=[])
    assert strong["association_level"] == STRONGLY_ASSOCIATED
    assert "non-causal" in strong["summary"].lower()
    assert any(p["code"] == "hard_dependency_exposure" for p in strong["potential_relationships"])
    assert any(h["code"] == "traffic_shift_confounder" for h in strong["unverified_hypotheses"])

    strong_confounded = classify_change_impact(
        **strong_base_kwargs,
        concurrent_changes=[{"id": "c2", "title": "DB Migration", "started_at": "2026-12-17T09:58:00+00:00"}],
    )
    assert strong_confounded["confidence_score"] < strong["confidence_score"]
    assert any(h["code"] == "concurrent_changes_confounder" for h in strong_confounded["unverified_hypotheses"])


# ---------------------------------------------------------------------------
# Database Model Validation, Immutability & Constraint Tests
# ---------------------------------------------------------------------------


@pytest.mark.django_db
def test_change_models_validation_constraints_and_immutability() -> None:
    sync_permission_catalog()
    owner = _create_verified_user(email="chg-owner@example.com")
    client = _auth_client(owner)
    org = _create_org_via_api(client, name="Change Alpha", slug="change-alpha")
    svc_a, stg_a, _ = _setup_service(owner=owner, org=org, name="Billing API")
    svc_b, stg_b, _ = _setup_service(owner=owner, org=org, name="Auth API")
    now = timezone.now()

    with pytest.raises(DjangoValidationError):
        ChangeEvent.objects.create(
            organization=org,
            title="   ",
            change_type=ChangeEvent.ChangeType.DEPLOYMENT,
            started_at=now,
            created_by=owner,
        )

    with pytest.raises(DjangoValidationError):
        ChangeEvent.objects.create(
            organization=org,
            title="Bad timeline",
            change_type=ChangeEvent.ChangeType.RELEASE,
            started_at=now,
            completed_at=now - timedelta(minutes=5),
            created_by=owner,
        )

    with pytest.raises(DjangoValidationError):
        ChangeEvent.objects.create(
            organization=org,
            title="Bad rollback",
            change_type=ChangeEvent.ChangeType.RELEASE,
            started_at=now,
            rolled_back_at=now - timedelta(minutes=1),
            created_by=owner,
        )

    change = ChangeEvent.objects.create(
        organization=org,
        title="Release v2.0",
        change_type=ChangeEvent.ChangeType.DEPLOYMENT,
        started_at=now,
        metadata={"commit": "abc123", "api_secret": "should-be-stripped"},
        created_by=owner,
    )
    assert change.metadata == {"commit": "abc123"}

    # Hard delete blocked on instance and queryset
    with pytest.raises(DjangoValidationError):
        change.delete()
    with pytest.raises(DjangoValidationError):
        ChangeEvent.objects.filter(pk=change.pk).delete()

    # Cross-service environment rejected
    with pytest.raises(DjangoValidationError):
        ChangeEventService.objects.create(
            organization=org,
            change_event=change,
            service=svc_a,
            environment=stg_b,
        )

    # DB partial unique constraints for (change, service, env) and (change, service) null env
    ChangeEventService.objects.create(
        organization=org,
        change_event=change,
        service=svc_a,
        environment=stg_a,
    )
    with pytest.raises(IntegrityError), transaction.atomic():
        ChangeEventService.objects.bulk_create(
            [
                ChangeEventService(
                    organization=org,
                    change_event=change,
                    service=svc_a,
                    environment=stg_a,
                )
            ]
        )

    ChangeEventService.objects.create(
        organization=org,
        change_event=change,
        service=svc_b,
        environment=None,
    )
    with pytest.raises(IntegrityError), transaction.atomic():
        ChangeEventService.objects.bulk_create(
            [
                ChangeEventService(
                    organization=org,
                    change_event=change,
                    service=svc_b,
                    environment=None,
                )
            ]
        )

    # Analysis bounds & hard-delete block
    with pytest.raises(DjangoValidationError):
        ChangeImpactAnalysis.objects.create(
            organization=org,
            change_event=change,
            baseline_window_minutes=2,
            post_window_minutes=60,
            baseline_start=now - timedelta(hours=1),
            baseline_end=now,
            post_start=now,
            post_end=now + timedelta(hours=1),
            association_level=AssociationLevel.INSUFFICIENT_EVIDENCE,
        )

    with pytest.raises(DjangoValidationError):
        ChangeImpactAnalysis.objects.create(
            organization=org,
            change_event=change,
            baseline_window_minutes=60,
            post_window_minutes=60,
            baseline_start=now - timedelta(hours=1),
            baseline_end=now,
            post_start=now,
            post_end=now + timedelta(hours=1),
            association_level=AssociationLevel.POTENTIALLY_RELATED,
            confidence_score=float("nan"),
        )

    analysis = ChangeImpactAnalysis.objects.create(
        organization=org,
        change_event=change,
        baseline_window_minutes=60,
        post_window_minutes=60,
        baseline_start=now - timedelta(hours=1),
        baseline_end=now,
        post_start=now,
        post_end=now + timedelta(hours=1),
        association_level=AssociationLevel.INSUFFICIENT_EVIDENCE,
    )
    with pytest.raises(DjangoValidationError):
        analysis.delete()
    with pytest.raises(DjangoValidationError):
        ChangeImpactAnalysis.objects.filter(pk=analysis.pk).delete()


# ---------------------------------------------------------------------------
# End-to-End API: Lifecycle, Dependencies, Correlation, Incidents, Filtering
# ---------------------------------------------------------------------------


@pytest.mark.django_db
def test_end_to_end_change_impact_analysis_and_incident_linking() -> None:
    sync_permission_catalog()
    owner = _create_verified_user(email="e2e-owner@example.com")
    client = _auth_client(owner)
    org = _create_org_via_api(client, name="E2E Org", slug="e2e-org")
    owner_mem = _owner_membership(org, owner)

    db_svc, _, _ = _setup_service(owner=owner, org=org, name="Ledger DB")
    pay_svc, pay_stg, pay_prd = _setup_service(owner=owner, org=org, name="Payments API")
    chk_svc, _, chk_prd = _setup_service(owner=owner, org=org, name="Checkout Web")
    mob_svc, _, _ = _setup_service(owner=owner, org=org, name="Mobile Gateway")

    # pay -> db (upstream of pay), chk -> pay (direct dependent), mob -> chk (transitive dependent)
    create_service_dependency(
        organization=org,
        actor=owner,
        source_service_id=pay_svc.id,
        target_service_id=db_svc.id,
        dependency_type=ServiceDependency.DependencyType.HARD,
        protocol=ServiceDependency.Protocol.SQL,
    )
    create_service_dependency(
        organization=org,
        actor=owner,
        source_service_id=chk_svc.id,
        target_service_id=pay_svc.id,
        dependency_type=ServiceDependency.DependencyType.HARD,
        protocol=ServiceDependency.Protocol.HTTPS,
    )
    create_service_dependency(
        organization=org,
        actor=owner,
        source_service_id=mob_svc.id,
        target_service_id=chk_svc.id,
        dependency_type=ServiceDependency.DependencyType.SOFT,
        protocol=ServiceDependency.Protocol.HTTPS,
    )

    change_start = timezone.now() - timedelta(minutes=90)

    # Baseline telemetry: low latency (100ms), info logs
    _seed_latency_points(
        org=org,
        service=pay_svc,
        environment=pay_prd,
        values=[
            (change_start - timedelta(minutes=40), 95.0),
            (change_start - timedelta(minutes=20), 105.0),
            # Post-change latency jump to 420ms
            (change_start + timedelta(minutes=10), 400.0),
            (change_start + timedelta(minutes=20), 440.0),
        ],
        seed_prefix="pay-lat",
    )
    _seed_log(
        org=org,
        service=pay_svc,
        environment=pay_prd,
        owner=owner,
        seed="base-ok-1",
        severity=LogEvent.Severity.INFO,
        occurred_at=change_start - timedelta(minutes=15),
    )
    _seed_log(
        org=org,
        service=pay_svc,
        environment=pay_prd,
        owner=owner,
        seed="post-err-1",
        severity=LogEvent.Severity.CRITICAL,
        occurred_at=change_start + timedelta(minutes=5),
        message="timeout",
    )

    # Alert on dependent service
    rule = create_alert_rule(
        organization=org,
        actor=owner,
        service_id=chk_svc.id,
        environment_id=chk_prd.id,
        name="Checkout 5xx",
        rule_type=AlertRule.RuleType.EVENT_MATCH,
        condition_config={"severity": "error"},
        severity=LogEvent.Severity.ERROR,
    )
    Alert.objects.create(
        organization=org,
        service=chk_svc,
        environment=chk_prd,
        rule=rule,
        title="Checkout upstream error",
        severity=LogEvent.Severity.ERROR,
        status=Alert.Status.OPEN,
        first_detected_at=change_start + timedelta(minutes=8),
        last_detected_at=change_start + timedelta(minutes=12),
        fingerprint=_sha256("chk-alert-1"),
    )

    # Direct P1 incident detected after change
    inc = create_incident(
        organization=org,
        actor=owner,
        service_id=pay_svc.id,
        environment_id=pay_prd.id,
        title="Payments outage",
        severity=LogEvent.Severity.CRITICAL,
        priority=Incident.Priority.P1,
    )
    Incident.objects.filter(pk=inc.pk).update(first_detected_at=change_start + timedelta(minutes=10))

    # SLO snapshot regression
    slo = ServiceLevelObjective.objects.create(
        organization=org,
        service=pay_svc,
        environment=pay_prd,
        name="Payments Availability",
        sli_type=ServiceLevelObjective.SLIType.AVAILABILITY,
        target_pct=99.9,
        window_days=30,
        created_by=owner,
        created_by_membership=owner_mem,
    )
    SLOEvaluationSnapshot.objects.create(
        organization=org,
        slo=slo,
        window_start=change_start - timedelta(days=30),
        window_end=change_start - timedelta(minutes=10),
        evaluated_at=change_start - timedelta(minutes=10),
        data_status=SLOEvaluationSnapshot.DataStatus.HEALTHY,
        sli_value=99.99,
        target_pct=99.9,
        allowed_error_budget_pct=0.1,
        consumed_error_budget_pct=1.0,
    )
    SLOEvaluationSnapshot.objects.create(
        organization=org,
        slo=slo,
        window_start=change_start - timedelta(days=30),
        window_end=change_start + timedelta(minutes=15),
        evaluated_at=change_start + timedelta(minutes=15),
        data_status=SLOEvaluationSnapshot.DataStatus.BREACHING,
        sli_value=97.5,
        target_pct=99.9,
        allowed_error_budget_pct=0.1,
        consumed_error_budget_pct=25.0,
    )

    # Concurrent change confounder
    other_change = ChangeEvent.objects.create(
        organization=org,
        title="Concurrent TLS rotation",
        change_type=ChangeEvent.ChangeType.SECURITY_POLICY,
        status=ChangeEvent.Status.COMPLETED,
        environment_type=Environment.EnvironmentType.PRODUCTION,
        started_at=change_start - timedelta(minutes=2),
        created_by=owner,
        created_by_membership=owner_mem,
    )
    ChangeEventService.objects.create(
        organization=org,
        change_event=other_change,
        service=pay_svc,
        environment=pay_prd,
    )

    # Create change via API with auto_analyze=True
    create_resp = client.post(
        f"/api/v1/organizations/{org.slug}/changes/",
        {
            "title": "Payments API v4.1.0 rollout",
            "description": "Updated settlement retry pool",
            "change_type": "deployment",
            "status": "completed",
            "started_at": change_start.isoformat(),
            "completed_at": (change_start + timedelta(minutes=5)).isoformat(),
            "initiator_membership_id": str(owner_mem.id),
            "release_identifier": "rel-4.1.0",
            "rollback_plan": "Helm rollback payments-api 41",
            "affected_services": [{"service_id": str(pay_svc.id), "environment_id": str(pay_prd.id)}],
            "auto_analyze": True,
            "baseline_window_minutes": 60,
            "post_window_minutes": 60,
        },
        format="json",
    )
    assert create_resp.status_code == 201, create_resp.data
    body = create_resp.data
    change_id = body["id"]
    assert body["environment_type"] == "production"
    assert body["analyses_count"] == 1
    latest = body["latest_analysis"]
    assert latest["association_level"] == STRONGLY_ASSOCIATED
    assert latest["has_sufficient_telemetry"] is True
    assert latest["telemetry_comparison"]["error_rate_pct"]["baseline"] == 0.0
    assert latest["telemetry_comparison"]["error_rate_pct"]["post"] == 100.0
    assert latest["telemetry_comparison"]["latency_p95_ms"]["direction"] == "degraded"
    assert {n["slug"] for n in latest["upstream_services"]} == {db_svc.slug}
    assert {n["slug"] for n in latest["dependent_services"]} == {chk_svc.slug, mob_svc.slug}
    assert latest["alerts_count"] == 1
    assert latest["incidents_count"] == 1
    assert latest["slo_regressions_count"] == 1
    assert len(latest["concurrent_changes"]) == 1
    assert len(latest["observed_facts"]) > 0
    assert len(latest["temporal_correlations"]) > 0
    assert len(latest["potential_relationships"]) > 0
    assert len(latest["unverified_hypotheses"]) > 0

    # Re-analyze with smaller window retains both historical snapshots
    re_resp = client.post(
        f"/api/v1/organizations/{org.slug}/changes/{change_id}/analyze/",
        {"baseline_window_minutes": 30, "post_window_minutes": 30, "max_depth": 1},
        format="json",
    )
    assert re_resp.status_code == 201
    assert {n["slug"] for n in re_resp.data["dependent_services"]} == {chk_svc.slug}
    hist_resp = client.get(f"/api/v1/organizations/{org.slug}/changes/{change_id}/analyses/")
    assert hist_resp.status_code == 200
    assert hist_resp.data["count"] == 2

    # Link & unlink incident writes immutable IncidentTimelineEvent + audit logs
    link_resp = client.post(
        f"/api/v1/organizations/{org.slug}/changes/{change_id}/incidents/",
        {
            "incident_id": str(inc.id),
            "relationship_label": "strongly_associated",
            "rationale": "Error rate spiked immediately after rollout.",
        },
        format="json",
    )
    assert link_resp.status_code == 201
    dup_resp = client.post(
        f"/api/v1/organizations/{org.slug}/changes/{change_id}/incidents/",
        {"incident_id": str(inc.id)},
        format="json",
    )
    assert dup_resp.status_code == 400

    unlink_resp = client.delete(
        f"/api/v1/organizations/{org.slug}/changes/{change_id}/incidents/{inc.id}/"
    )
    assert unlink_resp.status_code == 204
    timeline_events = list(
        IncidentTimelineEvent.objects.filter(
            incident=inc,
            event_type=IncidentTimelineEvent.EventType.CORRELATION_UPDATED,
        ).order_by("created_at")
    )
    assert len(timeline_events) == 2
    assert timeline_events[0].metadata["action"] == "linked"
    assert timeline_events[1].metadata["action"] == "unlinked"
    assert not ChangeIncidentLink.objects.filter(change_event_id=change_id, incident=inc).exists()

    # Unknown UUID returns 404
    assert client.get(f"/api/v1/organizations/{org.slug}/changes/{uuid.uuid4()}/").status_code == 404

    audit_actions = set(
        AuthorizationAuditLog.objects.filter(organization=org, target_id=change_id).values_list(
            "action", flat=True
        )
    )
    assert {"change.created", "change.incident_linked", "change.incident_unlinked"} <= audit_actions

    # PATCH update status to rolled_back & invalid completed_at rejected
    bad_patch = client.patch(
        f"/api/v1/organizations/{org.slug}/changes/{change_id}/",
        {"completed_at": (change_start - timedelta(minutes=10)).isoformat()},
        format="json",
    )
    assert bad_patch.status_code == 400
    ok_patch = client.patch(
        f"/api/v1/organizations/{org.slug}/changes/{change_id}/",
        {
            "status": "rolled_back",
            "rollback_reference": "helm-rev-41",
            "rolled_back_at": (change_start + timedelta(minutes=25)).isoformat(),
        },
        format="json",
    )
    assert ok_patch.status_code == 200
    assert ok_patch.data["status"] == "rolled_back"

    # Filtering & pagination
    filtered = client.get(
        f"/api/v1/organizations/{org.slug}/changes/",
        {
            "change_type": "deployment",
            "status": "rolled_back",
            "environment_type": "production",
            "service_id": str(pay_svc.id),
            "environment_id": str(pay_prd.id),
            "search": "rel-4.1.0",
            "range": "24h",
            "page": 1,
            "page_size": 10,
        },
    )
    assert filtered.status_code == 200
    assert filtered.data["count"] == 1
    assert filtered.data["results"][0]["id"] == change_id

    staging_empty = client.get(
        f"/api/v1/organizations/{org.slug}/changes/",
        {"environment_id": str(pay_stg.id)},
    )
    assert staging_empty.status_code == 200
    assert staging_empty.data["count"] == 0


# ---------------------------------------------------------------------------
# Tenant Isolation, RBAC, Snapshot Redaction & Suspended Org Tests
# ---------------------------------------------------------------------------


@pytest.mark.django_db
def test_tenant_isolation_rbac_and_snapshot_redaction() -> None:
    sync_permission_catalog()
    owner_a = _create_verified_user(email="iso-a@example.com")
    owner_b = _create_verified_user(email="iso-b@example.com")
    viewer = _create_verified_user(email="iso-viewer@example.com")

    client_a = _auth_client(owner_a)
    client_b = _auth_client(owner_b)
    client_v = _auth_client(viewer)
    anon = APIClient()

    org_a = _create_org_via_api(client_a, name="Tenant A", slug="tenant-a")
    _create_org_via_api(client_b, name="Tenant B", slug="tenant-b")
    owner_a_mem = _owner_membership(org_a, owner_a)
    viewer_mem = _add_member(org_a, viewer)

    svc_pub, stg_pub, prd_pub = _setup_service(owner=owner_a, org=org_a, name="Public Storefront")
    svc_sec, _, prd_sec = _setup_service(owner=owner_a, org=org_a, name="Secret Vault")

    # Viewer gets ONLY change.view on svc_pub (staging, non-restricted) — NO prod, NO svc_sec, NO telemetry, NO writes
    view_role = create_custom_role(
        organization=org_a,
        actor=owner_a,
        actor_membership=owner_a_mem,
        name="Change Viewer",
        scope_type=ScopeType.SERVICE,
        permission_codes=["change.view"],
    )
    svc_grant = grant_service_access(
        organization=org_a,
        actor=owner_a,
        service_id=svc_pub.id,
        organization_membership_id=viewer_mem.id,
    )
    assign_role_to_service_grant(
        organization=org_a,
        actor=owner_a,
        service_id=svc_pub.id,
        grant_id=svc_grant.id,
        role_id=view_role.id,
    )

    now = timezone.now() - timedelta(minutes=30)
    _seed_log(
        org=org_a,
        service=svc_sec,
        environment=prd_sec,
        owner=owner_a,
        seed="sec-err-1",
        severity=LogEvent.Severity.CRITICAL,
        occurred_at=now + timedelta(minutes=2),
    )

    # Multi-service change touching svc_pub/stg AND svc_sec/prd
    created = client_a.post(
        f"/api/v1/organizations/{org_a.slug}/changes/",
        {
            "title": "Shared config rollout",
            "change_type": "configuration",
            "started_at": now.isoformat(),
            "affected_services": [
                {"service_id": str(svc_pub.id), "environment_id": str(stg_pub.id)},
                {"service_id": str(svc_sec.id), "environment_id": str(prd_sec.id)},
            ],
            "auto_analyze": True,
        },
        format="json",
    )
    assert created.status_code == 201
    chg_id = created.data["id"]

    # Unauthenticated -> 401
    assert anon.get(f"/api/v1/organizations/{org_a.slug}/changes/").status_code == 401

    # Cross-tenant -> 404
    assert client_b.get(f"/api/v1/organizations/{org_a.slug}/changes/").status_code == 404
    assert client_b.get(f"/api/v1/organizations/{org_a.slug}/changes/{chg_id}/").status_code == 404
    assert client_b.post(f"/api/v1/organizations/{org_a.slug}/changes/{chg_id}/analyze/", {}, format="json").status_code == 404

    # Viewer can read shared change, but svc_sec and aggregate telemetry are REDACTED
    v_detail = client_v.get(f"/api/v1/organizations/{org_a.slug}/changes/{chg_id}/")
    assert v_detail.status_code == 200
    assert v_detail.data["hidden_services_count"] == 1
    assert {s["service_slug"] for s in v_detail.data["affected_services"]} == {svc_pub.slug}
    assert v_detail.data["capabilities"] == {
        "can_update": False,
        "can_analyze": False,
        "can_link_incident": False,
    }
    snap = v_detail.data["latest_analysis"]
    assert snap["redacted_for_scope"] is True
    assert snap["telemetry_comparison"]["status"] == "redacted"
    assert snap["association_level"] == INSUFFICIENT_EVIDENCE
    assert "Secret Vault" not in json.dumps(v_detail.data)
    assert svc_sec.slug not in json.dumps(v_detail.data)

    # Viewer cannot create, update, or analyze (403 + DENIED audit log)
    assert (
        client_v.post(
            f"/api/v1/organizations/{org_a.slug}/changes/",
            {
                "title": "Unauthorized deploy",
                "change_type": "deployment",
                "started_at": now.isoformat(),
                "affected_services": [{"service_id": str(svc_pub.id), "environment_id": str(stg_pub.id)}],
            },
            format="json",
        ).status_code
        == 403
    )
    assert (
        client_v.patch(
            f"/api/v1/organizations/{org_a.slug}/changes/{chg_id}/",
            {"title": "Tampered"},
            format="json",
        ).status_code
        == 403
    )
    assert (
        client_v.post(
            f"/api/v1/organizations/{org_a.slug}/changes/{chg_id}/analyze/",
            {},
            format="json",
        ).status_code
        == 403
    )
    denied_actions = set(
        AuthorizationAuditLog.objects.filter(
            organization=org_a,
            actor=viewer,
            outcome=AuthorizationAuditLog.Outcome.DENIED,
        ).values_list("action", flat=True)
    )
    assert {"change.create_denied", "change.update_denied", "change.analyze_denied"} <= denied_actions

    # Restricted production change hidden from staging viewer (403)
    prd_only = client_a.post(
        f"/api/v1/organizations/{org_a.slug}/changes/",
        {
            "title": "Prod only release",
            "change_type": "release",
            "started_at": now.isoformat(),
            "affected_services": [{"service_id": str(svc_pub.id), "environment_id": str(prd_pub.id)}],
            "auto_analyze": False,
        },
        format="json",
    )
    assert prd_only.status_code == 201
    assert client_v.get(f"/api/v1/organizations/{org_a.slug}/changes/{prd_only.data['id']}/").status_code == 403

    # Linking incident requires incident.view + incident.update/investigate in addition to change.link_incident
    link_role = create_custom_role(
        organization=org_a,
        actor=owner_a,
        actor_membership=owner_a_mem,
        name="Change Linker Only",
        scope_type=ScopeType.ENVIRONMENT,
        permission_codes=["change.view", "change.link_incident"],
    )
    env_grant = grant_environment_access(
        organization=org_a,
        actor=owner_a,
        environment_id=stg_pub.id,
        organization_membership_id=viewer_mem.id,
    )
    assign_role_to_environment_grant(
        organization=org_a,
        actor=owner_a,
        environment_id=stg_pub.id,
        grant_id=env_grant.id,
        role_id=link_role.id,
    )
    stg_change = client_a.post(
        f"/api/v1/organizations/{org_a.slug}/changes/",
        {
            "title": "Staging deploy",
            "change_type": "deployment",
            "started_at": now.isoformat(),
            "affected_services": [{"service_id": str(svc_pub.id), "environment_id": str(stg_pub.id)}],
            "auto_analyze": False,
        },
        format="json",
    )
    stg_inc = create_incident(
        organization=org_a,
        actor=owner_a,
        service_id=svc_pub.id,
        environment_id=stg_pub.id,
        title="Staging hiccup",
    )
    assert (
        client_v.post(
            f"/api/v1/organizations/{org_a.slug}/changes/{stg_change.data['id']}/incidents/",
            {"incident_id": str(stg_inc.id)},
            format="json",
        ).status_code
        == 403
    )

    # Suspended organization allows read-only change.view, blocks create & analyze
    Organization.objects.filter(pk=org_a.pk).update(status=Organization.Status.SUSPENDED)
    assert client_a.get(f"/api/v1/organizations/{org_a.slug}/changes/{chg_id}/").status_code == 200
    assert (
        client_a.post(
            f"/api/v1/organizations/{org_a.slug}/changes/{chg_id}/analyze/",
            {},
            format="json",
        ).status_code
        == 403
    )


def test_classify_change_temporal_position_pure_python() -> None:
    """Verify deterministic before/during/after classification and timezone normalization."""
    i_start = datetime(2026, 12, 18, 10, 0, 0, tzinfo=dt_timezone.utc)
    i_end = datetime(2026, 12, 18, 11, 0, 0, tzinfo=dt_timezone.utc)

    before = classify_change_temporal_position(
        change_started_at=datetime(2026, 12, 18, 9, 42, 0, tzinfo=dt_timezone.utc),
        change_completed_at=datetime(2026, 12, 18, 9, 45, 0, tzinfo=dt_timezone.utc),
        incident_detected_at=i_start,
        incident_ended_at=i_end,
    )
    assert before == {
        "position": TEMPORAL_BEFORE,
        "offset_minutes": -18.0,
        "overlapped_incident_start": False,
    }

    overlapping = classify_change_temporal_position(
        change_started_at=datetime(2026, 12, 18, 9, 55, 0, tzinfo=dt_timezone.utc),
        change_completed_at=datetime(2026, 12, 18, 10, 5, 0, tzinfo=dt_timezone.utc),
        incident_detected_at=i_start,
        incident_ended_at=i_end,
    )
    assert overlapping == {
        "position": TEMPORAL_BEFORE,
        "offset_minutes": -5.0,
        "overlapped_incident_start": True,
    }

    at_start = classify_change_temporal_position(
        change_started_at=i_start,
        incident_detected_at=i_start,
        incident_ended_at=i_end,
    )
    assert at_start["position"] == TEMPORAL_DURING
    assert at_start["offset_minutes"] == 0.0

    during_open = classify_change_temporal_position(
        change_started_at=datetime(2026, 12, 18, 12, 30, 0, tzinfo=dt_timezone.utc),
        incident_detected_at=i_start,
        incident_ended_at=None,
    )
    assert during_open["position"] == TEMPORAL_DURING
    assert during_open["offset_minutes"] == 150.0

    after_resolved = classify_change_temporal_position(
        change_started_at=datetime(2026, 12, 18, 11, 15, 0, tzinfo=dt_timezone.utc),
        incident_detected_at=i_start,
        incident_ended_at=i_end,
    )
    assert after_resolved["position"] == TEMPORAL_AFTER
    assert after_resolved["offset_minutes"] == 75.0

    # Offset-aware non-UTC input (+03:30) -> 13:15+03:30 == 09:45 UTC (15m before 10:00 UTC)
    tehran = dt_timezone(timedelta(hours=3, minutes=30))
    tz_shifted = classify_change_temporal_position(
        change_started_at=datetime(2026, 12, 18, 13, 15, 0, tzinfo=tehran),
        incident_detected_at=i_start,
    )
    assert tz_shifted["position"] == TEMPORAL_BEFORE
    assert tz_shifted["offset_minutes"] == -15.0


@pytest.mark.django_db
def test_incident_related_changes_reverse_api_rbac_audit_and_redaction() -> None:
    """Validate GET /incidents/<id>/changes/ integration, linking/unlinking, RBAC, and org status."""
    sync_permission_catalog()
    owner_a = _create_verified_user(email="rc-owner-a@example.com")
    owner_b = _create_verified_user(email="rc-owner-b@example.com")
    inc_only = _create_verified_user(email="rc-inc-only@example.com")
    chg_only = _create_verified_user(email="rc-chg-only@example.com")
    scoped_viewer = _create_verified_user(email="rc-viewer@example.com")
    scoped_linker = _create_verified_user(email="rc-linker@example.com")

    client_a = _auth_client(owner_a)
    client_b = _auth_client(owner_b)
    client_inc_only = _auth_client(inc_only)
    client_chg_only = _auth_client(chg_only)
    client_viewer = _auth_client(scoped_viewer)
    client_linker = _auth_client(scoped_linker)
    anon = APIClient()

    org_a = _create_org_via_api(client_a, name="RelChange Org A", slug="rc-org-a")
    _create_org_via_api(client_b, name="RelChange Org B", slug="rc-org-b")
    owner_a_mem = _owner_membership(org_a, owner_a)
    inc_only_mem = _add_member(org_a, inc_only)
    chg_only_mem = _add_member(org_a, chg_only)
    viewer_mem = _add_member(org_a, scoped_viewer)
    linker_mem = _add_member(org_a, scoped_linker)

    svc_a, stg_a, prd_a = _setup_service(owner=owner_a, org=org_a, name="Checkout API")
    svc_b, _, prd_b = _setup_service(owner=owner_a, org=org_a, name="Ledger Secret")
    Environment.objects.filter(pk__in=[prd_a.pk, prd_b.pk]).update(is_restricted=True)

    # Helper to attach a scoped service role
    def _grant_svc_role(member: OrganizationMembership, service: Service, name: str, codes: list[str]) -> None:
        role = create_custom_role(
            organization=org_a,
            actor=owner_a,
            actor_membership=owner_a_mem,
            name=name,
            scope_type=ScopeType.SERVICE,
            permission_codes=codes,
        )
        grant = grant_service_access(
            organization=org_a,
            actor=owner_a,
            service_id=service.id,
            organization_membership_id=member.id,
        )
        assign_role_to_service_grant(
            organization=org_a,
            actor=owner_a,
            service_id=service.id,
            grant_id=grant.id,
            role_id=role.id,
        )

    _grant_svc_role(inc_only_mem, svc_a, "Inc Only", ["incident.view"])
    _grant_svc_role(chg_only_mem, svc_a, "Chg Only", ["change.view"])
    _grant_svc_role(viewer_mem, svc_a, "Dual Viewer", ["incident.view", "change.view"])
    _grant_svc_role(
        linker_mem,
        svc_a,
        "Dual Linker",
        ["incident.view", "incident.investigate", "change.view", "change.link_incident"],
    )

    t0 = timezone.now() - timedelta(hours=2)
    t_end = t0 + timedelta(minutes=45)
    incident = create_incident(
        organization=org_a,
        actor=owner_a,
        service_id=svc_a.id,
        environment_id=stg_a.id,
        title="Checkout staging latency spike",
    )
    Incident.objects.filter(pk=incident.pk).update(
        first_detected_at=t0,
        resolved_at=t_end,
        status=Incident.Status.RESOLVED,
        resolution_summary="Mitigated via rollback.",
    )
    IncidentAffectedService.objects.create(
        organization=org_a,
        incident=incident,
        service=svc_b,
        impact_role=IncidentAffectedService.ImpactRole.DOWNSTREAM,
    )

    _seed_log(
        org=org_a,
        service=svc_b,
        environment=prd_b,
        owner=owner_a,
        seed="rc-sec-err-1",
        severity=LogEvent.Severity.CRITICAL,
        occurred_at=t0 - timedelta(minutes=10),
    )

    # 1. Shared change (before incident) touching visible stg_a AND restricted prd_b
    shared_chg = client_a.post(
        f"/api/v1/organizations/{org_a.slug}/changes/",
        {
            "title": "Shared checkout-ledger release",
            "change_type": "release",
            "started_at": (t0 - timedelta(minutes=15)).isoformat(),
            "affected_services": [
                {"service_id": str(svc_a.id), "environment_id": str(stg_a.id)},
                {"service_id": str(svc_b.id), "environment_id": str(prd_b.id)},
            ],
            "auto_analyze": True,
        },
        format="json",
    )
    assert shared_chg.status_code == 201, shared_chg.data
    shared_id = shared_chg.data["id"]

    # 2. Pure restricted prod change linked to the same incident (must stay hidden from scoped viewer)
    prod_only_chg = client_a.post(
        f"/api/v1/organizations/{org_a.slug}/changes/",
        {
            "title": "Hidden prod ledger secret",
            "change_type": "security_policy",
            "started_at": (t0 + timedelta(minutes=10)).isoformat(),
            "affected_services": [
                {"service_id": str(svc_a.id), "environment_id": str(prd_a.id)},
            ],
            "auto_analyze": False,
        },
        format="json",
    )
    assert prod_only_chg.status_code == 201
    prod_only_id = prod_only_chg.data["id"]

    # 3. Unlinked candidate on stg_a (during incident) + cancelled change (excluded)
    cand_chg = client_a.post(
        f"/api/v1/organizations/{org_a.slug}/changes/",
        {
            "title": "Staging timeout config candidate",
            "change_type": "configuration",
            "started_at": (t0 + timedelta(minutes=20)).isoformat(),
            "affected_services": [
                {"service_id": str(svc_a.id), "environment_id": str(stg_a.id)},
            ],
            "auto_analyze": False,
        },
        format="json",
    )
    assert cand_chg.status_code == 201
    cand_id = cand_chg.data["id"]

    client_a.post(
        f"/api/v1/organizations/{org_a.slug}/changes/",
        {
            "title": "Cancelled staging deploy",
            "change_type": "deployment",
            "status": "cancelled",
            "started_at": (t0 - timedelta(minutes=5)).isoformat(),
            "affected_services": [
                {"service_id": str(svc_a.id), "environment_id": str(stg_a.id)},
            ],
            "auto_analyze": False,
        },
        format="json",
    )

    # 4. Change strictly after incident resolution (after)
    after_chg = client_a.post(
        f"/api/v1/organizations/{org_a.slug}/changes/",
        {
            "title": "Post-resolution cleanup",
            "change_type": "maintenance",
            "started_at": (t_end + timedelta(minutes=30)).isoformat(),
            "affected_services": [
                {"service_id": str(svc_a.id), "environment_id": str(stg_a.id)},
            ],
            "auto_analyze": False,
        },
        format="json",
    )
    assert after_chg.status_code == 201
    after_id = after_chg.data["id"]

    # Link shared, prod-only, and after changes as owner
    for cid in (shared_id, prod_only_id, after_id):
        link_resp = client_a.post(
            f"/api/v1/organizations/{org_a.slug}/changes/{cid}/incidents/",
            {"incident_id": str(incident.id), "relationship_label": "potentially_related"},
            format="json",
        )
        assert link_resp.status_code == 201, link_resp.data

    url = f"/api/v1/organizations/{org_a.slug}/incidents/{incident.id}/changes/"

    # Unauthenticated -> 401; Cross-org -> 404; Unknown incident -> 404
    assert anon.get(url).status_code == 401
    assert client_b.get(url).status_code == 404
    assert (
        client_a.get(
            f"/api/v1/organizations/{org_a.slug}/incidents/{uuid.uuid4()}/changes/"
        ).status_code
        == 404
    )

    # Query validation -> 400
    assert client_a.get(f"{url}?window_hours=999").status_code == 400
    assert client_a.get(f"{url}?include_candidates=maybe").status_code == 400

    # Missing change.view -> 403 + DENIED audit; missing incident.view -> 403 + DENIED audit
    assert client_inc_only.get(url).status_code == 403
    assert client_chg_only.get(url).status_code == 403
    assert AuthorizationAuditLog.objects.filter(
        organization=org_a,
        actor=inc_only,
        action="change.view_denied",
        outcome=AuthorizationAuditLog.Outcome.DENIED,
    ).exists()
    assert AuthorizationAuditLog.objects.filter(
        organization=org_a,
        actor=chg_only,
        action="incident.view_denied",
        outcome=AuthorizationAuditLog.Outcome.DENIED,
    ).exists()

    # Owner sees all 3 linked changes with accurate temporal_position + 1 candidate (cancelled excluded)
    owner_resp = client_a.get(f"{url}?include_candidates=true&window_hours=24")
    assert owner_resp.status_code == 200, owner_resp.data
    assert owner_resp.data["count"] == 3
    by_id = {row["id"]: row for row in owner_resp.data["results"]}
    assert by_id[shared_id]["temporal_position"] == TEMPORAL_BEFORE
    assert by_id[prod_only_id]["temporal_position"] == TEMPORAL_DURING
    assert by_id[after_id]["temporal_position"] == TEMPORAL_AFTER
    assert by_id[shared_id]["latest_analysis_detail"] is None
    cand_ids = [row["id"] for row in owner_resp.data["candidate_changes"]]
    assert cand_ids == [cand_id]
    assert owner_resp.data["capabilities"]["can_link_any_change"] is True
    assert owner_resp.data["capabilities"]["org_is_operational"] is True

    # Scoped viewer: prod_only omitted completely, shared change redacted when include_analysis=true
    v_resp = client_viewer.get(f"{url}?include_candidates=true&include_analysis=true")
    assert v_resp.status_code == 200, v_resp.data
    v_ids = {row["id"] for row in v_resp.data["results"]}
    assert v_ids == {shared_id, after_id}
    assert prod_only_id not in v_ids
    raw_blob = json.dumps(v_resp.data)
    assert "Hidden prod ledger secret" not in raw_blob
    assert "Ledger Secret" not in raw_blob
    assert svc_b.slug not in raw_blob
    v_shared = next(row for row in v_resp.data["results"] if row["id"] == shared_id)
    assert v_shared["hidden_services_count"] == 1
    assert v_shared["can_unlink"] is False
    assert v_shared["latest_analysis"]["redacted_for_scope"] is True
    assert v_shared["latest_analysis_detail"]["redacted_for_scope"] is True
    assert v_shared["latest_analysis_detail"]["telemetry_comparison"]["status"] == "redacted"
    assert v_shared["latest_analysis_detail"]["confidence_score"] is None
    assert v_shared["latest_analysis_detail"]["association_level"] == INSUFFICIENT_EVIDENCE
    assert v_resp.data["capabilities"]["can_link_any_change"] is False

    # Scoped linker: can link stg-only candidate, cannot unlink shared change spanning restricted prd_b
    l_resp = client_linker.get(f"{url}?include_candidates=true")
    assert l_resp.status_code == 200
    l_by_id = {row["id"]: row for row in l_resp.data["results"]}
    assert l_by_id[shared_id]["can_unlink"] is False
    assert l_by_id[after_id]["can_unlink"] is True
    l_cand = next(row for row in l_resp.data["candidate_changes"] if row["id"] == cand_id)
    assert l_cand["can_link"] is True

    # Link candidate -> 201 + audit + timeline; then unlink -> 204 + audit + timeline
    assert (
        client_linker.post(
            f"/api/v1/organizations/{org_a.slug}/changes/{cand_id}/incidents/",
            {"incident_id": str(incident.id), "relationship_label": "temporally_correlated"},
            format="json",
        ).status_code
        == 201
    )
    assert (
        client_linker.delete(
            f"/api/v1/organizations/{org_a.slug}/changes/{cand_id}/incidents/{incident.id}/"
        ).status_code
        == 204
    )
    assert AuthorizationAuditLog.objects.filter(
        organization=org_a,
        actor=scoped_linker,
        action__in=["change.incident_linked", "change.incident_unlinked"],
    ).count() == 2
    assert (
        IncidentTimelineEvent.objects.filter(
            organization=org_a,
            incident=incident,
            actor=scoped_linker,
            event_type=IncidentTimelineEvent.EventType.CORRELATION_UPDATED,
        ).count()
        == 2
    )

    # Linker trying to unlink shared change spanning restricted prd_b -> 403 + DENIED audit
    assert (
        client_linker.delete(
            f"/api/v1/organizations/{org_a.slug}/changes/{shared_id}/incidents/{incident.id}/"
        ).status_code
        == 403
    )

    # Suspended and closed organizations: GET allowed read-only, can_link_any_change=False, mutations 403
    for non_op_status in (Organization.Status.SUSPENDED, Organization.Status.CLOSED):
        Organization.objects.filter(pk=org_a.pk).update(status=non_op_status)
        ro_resp = client_a.get(f"{url}?include_candidates=true")
        assert ro_resp.status_code == 200
        assert ro_resp.data["capabilities"]["org_is_operational"] is False
        assert ro_resp.data["capabilities"]["org_status"] == non_op_status
        assert ro_resp.data["capabilities"]["can_link_any_change"] is False
        assert all(row["can_unlink"] is False for row in ro_resp.data["results"])
        assert (
            client_a.post(
                f"/api/v1/organizations/{org_a.slug}/changes/{cand_id}/incidents/",
                {"incident_id": str(incident.id)},
                format="json",
            ).status_code
            == 403
        )
        assert (
            client_a.delete(
                f"/api/v1/organizations/{org_a.slug}/changes/{after_id}/incidents/{incident.id}/"
            ).status_code
            == 403
        )
