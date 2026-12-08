"""Comprehensive verification tests for Advanced Incident Correlation & Root Cause Analysis.

Covers Scenarios A–H and security/isolation invariants:
- Scenario A: 3-tier dependency cascade (frontend -> checkout-api -> postgres-db) alert + telemetry correlation;
  postgres-db ranked top candidate with downstream impact & affected SLOs (`direct` vs `indirect_dependency`)
  without falsely marking SLOs breached or auto-confirming hypotheses.
- Scenario B: Two independent services failing within seconds -> NOT correlated by timestamp proximity alone
  (zero cross-service links, independent assessments).
- Scenario C: Late-arriving / delayed upstream alert triggers automatic re-evaluation updating downstream incident
  correlation links, v2 assessment snapshot, and CORRELATION_UPDATED timeline event.
- Scenario D: Duplicate / repeated alert webhooks are idempotent (zero duplicate Incident or IncidentCorrelationLink rows)
  and duplicate active incidents on same service surface duplicate_incident_candidates for accept/dismiss decisions.
- Scenario E: Degraded upstream dependency while dependent service has healthy telemetry -> dependent service retains
  its own `observed_health_status == "healthy"` across RCA & downstream impact payloads.
- Scenario F: Cross-organization tenant isolation (`org2` cannot view, link, re-evaluate, or decide on `org1` resources -> 404).
- Scenario G: Operator rejects inferred root cause, confirms alternative, accepts/dismisses links & duplicates ->
  append-only IncidentCorrelationDecision records saved, ranking honors rejection/confirmation, ROOT_CAUSE_DECISION
  timeline event + AuthorizationAuditLog persisted.
- Scenario H: New upstream evidence arrives after operator confirmation shifting top-ranked evidence candidate ->
  `evidence_shift_detected=True`, prior assessment version snapshot & prior confirmation remain intact.
- Cross-environment isolation (staging DB fault vs production API incident do NOT correlate), circular dependency
  graph (`A -> B -> A`) traversal safety, trace/correlation ID peer linking, missing/insufficient telemetry honesty,
  strict RBAC & restricted-environment filtering, and CLOSED-incident immutability.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from datetime import timedelta

import pytest
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError as DjangoValidationError
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.models import User as AccountUser
from apps.accounts.tokens import issue_token_pair_for_user
from apps.alerts.models import Alert, AlertRule
from apps.alerts.services import create_alert_rule
from apps.incidents.models import (
    Incident,
    IncidentCorrelationDecision,
    IncidentCorrelationLink,
    IncidentRootCauseAssessment,
    IncidentTimelineEvent,
)
from apps.incidents.services import (
    correlate_alert_to_incident,
    create_incident,
    get_incident_correlation_and_rca,
)
from apps.monitoring.services import activate_organization_module, assign_service_monitoring_module
from apps.organizations.models import Organization, OrganizationMembership
from apps.rbac.catalog import CanonicalModule, ScopeType
from apps.rbac.models import AuthorizationAuditLog, Role
from apps.rbac.resource_grant_services import (
    assign_role_to_environment_grant,
    grant_environment_access,
    grant_service_access,
)
from apps.rbac.services import (
    assign_role_to_membership,
    create_custom_role,
    sync_permission_catalog,
)
from apps.services.models import Environment, Service, ServiceDependency
from apps.services.services import create_environment, create_service
from apps.slos.models import ServiceLevelObjective, SLOEvaluationSnapshot
from apps.slos.services import create_slo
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
from apps.telemetry.services import create_ingestion_credential

User = get_user_model()


def _create_verified_user(*, email: str, password: str = "StrongRcaPass!2026") -> AccountUser:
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


def _setup_service_with_env(
    *,
    org: Organization,
    owner: AccountUser,
    name: str,
    slug: str,
    env_name: str = "Production",
    env_slug: str = "prod",
    env_type: str = Environment.EnvironmentType.PRODUCTION,
    is_restricted: bool = False,
) -> tuple[Service, Environment]:
    svc = create_service(organization=org, actor=owner, name=name, slug=slug)
    assign_service_monitoring_module(
        organization=org,
        service_id=svc.id,
        actor=owner,
        module_code=CanonicalModule.SOFTWARE,
    )
    env = create_environment(
        organization=org,
        actor=owner,
        service_id=svc.id,
        name=env_name,
        slug=env_slug,
        environment_type=env_type,
        is_restricted=is_restricted,
    )
    return svc, env


def _create_raw_record_and_log(
    *,
    org: Organization,
    owner: AccountUser,
    service: Service,
    environment: Environment,
    severity: str,
    message: str,
    occurred_at,
    event_type: str = "service.error",
    source: str | None = None,
    attributes: dict | None = None,
) -> LogEvent:
    cred = IngestionCredential.objects.filter(
        organization=org,
        service=service,
        environment=environment,
        status=IngestionCredential.Status.ACTIVE,
    ).first()
    if cred is None:
        cred = IngestionCredential.objects.create(
            organization=org,
            service=service,
            environment=environment,
            name=f"test-cred-{service.slug}-{uuid.uuid4().hex[:6]}",
            key_id=generate_credential_key_id(),
            secret_hash=hash_credential_secret(generate_credential_secret()),
            created_by=owner,
        )
    raw = RawTelemetryRecord.objects.create(
        organization=org,
        credential=cred,
        service=service,
        environment=environment,
        received_at=occurred_at,
        payload_bytes=64,
        payload={"message": message},
        payload_hash=hashlib.sha256(f"{uuid.uuid4()}:{message}".encode()).hexdigest(),
        processing_status=RawTelemetryRecord.ProcessingStatus.PROCESSED,
    )
    return LogEvent.objects.create(
        organization=org,
        service=service,
        environment=environment,
        raw_record=raw,
        monitoring_module=CanonicalModule.SOFTWARE,
        severity=severity,
        source=source or f"{service.slug}-worker",
        event_type=event_type,
        message=message,
        occurred_at=occurred_at,
        received_at=occurred_at,
        attributes=attributes or {},
        fingerprint=hashlib.sha256(f"fp-{uuid.uuid4()}-{message}".encode()).hexdigest(),
    )


def _create_direct_alert_and_correlate(
    *,
    org: Organization,
    owner: AccountUser,
    service: Service,
    environment: Environment,
    title: str,
    description: str = "",
    severity: str = LogEvent.Severity.CRITICAL,
    detected_at=None,
    rule_name: str | None = None,
) -> tuple[Alert, Incident]:
    when = detected_at or timezone.now()
    rule = create_alert_rule(
        organization=org,
        actor=owner,
        service_id=service.id,
        environment_id=environment.id,
        name=rule_name or f"Rule {service.slug} {uuid.uuid4().hex[:6]}",
        rule_type=AlertRule.RuleType.EVENT_MATCH,
        severity=severity,
        condition_config={"severity_in": [severity]},
    )
    log = _create_raw_record_and_log(
        org=org,
        owner=owner,
        service=service,
        environment=environment,
        severity=severity,
        message=title,
        occurred_at=when,
    )
    alert = Alert.objects.create(
        organization=org,
        rule=rule,
        service=service,
        environment=environment,
        monitoring_module=CanonicalModule.SOFTWARE,
        fingerprint=hashlib.sha256(f"cfp-{uuid.uuid4()}-{title}".encode()).hexdigest(),
        title=title,
        description=description,
        severity=severity,
        status=Alert.Status.OPEN,
        occurrence_count=1,
        first_detected_at=when,
        last_detected_at=when,
        last_log_event=log,
    )
    incident = correlate_alert_to_incident(alert=alert, rule=rule)
    assert incident is not None
    return alert, incident


@pytest.mark.django_db
def test_scenario_a_three_tier_cascade_rca_and_slo_impact() -> None:
    """Scenario A: 3-tier chain (frontend -> checkout-api -> postgres-db) ranks postgres-db top potential cause
    with downstream impact & affected SLOs without auto-confirming or falsely marking SLOs breached."""
    sync_permission_catalog()
    owner = _create_verified_user(email="rca.a.owner@logbridge.dev")
    client = _auth_client(owner)
    org = _create_org(client, name="Scenario A Org", slug="rca-scenario-a")
    activate_organization_module(
        organization=org, actor=owner, module_code=CanonicalModule.SOFTWARE
    )

    frontend, fe_env = _setup_service_with_env(org=org, owner=owner, name="Web Frontend", slug="frontend")
    checkout, co_env = _setup_service_with_env(org=org, owner=owner, name="Checkout API", slug="checkout-api")
    postgres, pg_env = _setup_service_with_env(org=org, owner=owner, name="Postgres DB", slug="postgres-db")

    ServiceDependency.objects.create(
        source_service=frontend,
        target_service=checkout,
        dependency_type=ServiceDependency.DependencyType.HARD,
        protocol=ServiceDependency.Protocol.HTTP,
        created_by=owner,
    )
    ServiceDependency.objects.create(
        source_service=checkout,
        target_service=postgres,
        dependency_type=ServiceDependency.DependencyType.HARD,
        protocol=ServiceDependency.Protocol.SQL,
        created_by=owner,
    )

    fe_slo_res = create_slo(
        organization=org,
        actor=owner,
        service_id=frontend.id,
        environment_id=fe_env.id,
        name="Frontend Checkout Availability",
        target_pct=99.9,
        evaluation_config={"alerting_enabled": False},
    )
    co_slo_res = create_slo(
        organization=org,
        actor=owner,
        service_id=checkout.id,
        environment_id=co_env.id,
        name="Checkout API Error Rate",
        sli_type=ServiceLevelObjective.SLIType.ERROR_RATE,
        target_pct=1.0,
        evaluation_config={"alerting_enabled": False},
    )
    fe_slo = fe_slo_res["slo"]
    co_slo = co_slo_res["slo"]

    now = timezone.now()
    SLOEvaluationSnapshot.objects.create(
        organization=org,
        slo=fe_slo,
        window_start=now - timedelta(days=30),
        window_end=now,
        evaluated_at=now,
        data_status=SLOEvaluationSnapshot.DataStatus.HEALTHY,
        sli_value=99.95,
        target_pct=99.9,
        allowed_error_budget_pct=0.1,
        remaining_budget_share_pct=82.0,
        burn_rate=0.4,
    )
    SLOEvaluationSnapshot.objects.create(
        organization=org,
        slo=co_slo,
        window_start=now - timedelta(days=30),
        window_end=now,
        evaluated_at=now,
        data_status=SLOEvaluationSnapshot.DataStatus.WARNING,
        sli_value=0.8,
        target_pct=1.0,
        allowed_error_budget_pct=1.0,
        remaining_budget_share_pct=35.0,
        burn_rate=2.4,
    )

    # Postgres fails first (-120s), then Checkout (-60s), then Frontend (0s)
    pg_alert, _ = _create_direct_alert_and_correlate(
        org=org,
        owner=owner,
        service=postgres,
        environment=pg_env,
        title="Postgres connection pool lock exhaustion and slow queries",
        description="Deadlock wait latency > 3000ms",
        severity=LogEvent.Severity.CRITICAL,
        detected_at=now - timedelta(seconds=120),
    )
    _co_alert, _ = _create_direct_alert_and_correlate(
        org=org,
        owner=owner,
        service=checkout,
        environment=co_env,
        title="Checkout API HTTP 504 timeout error spike",
        description="Upstream postgres query timed out",
        severity=LogEvent.Severity.CRITICAL,
        detected_at=now - timedelta(seconds=60),
    )
    _fe_alert, fe_inc = _create_direct_alert_and_correlate(
        org=org,
        owner=owner,
        service=frontend,
        environment=fe_env,
        title="Frontend 502 error spike during checkout",
        description="Downstream checkout request failed",
        severity=LogEvent.Severity.ERROR,
        detected_at=now,
    )

    resp = client.get(
        f"/api/v1/organizations/{org.slug}/incidents/{fe_inc.id}/correlation/"
    )
    assert resp.status_code == 200
    data = resp.json()

    # Postgres DB should be top-ranked candidate, but remain potential_cause (never auto-confirmed)
    assert data["confirmed_root_cause"] is None
    assert len(data["candidates"]) >= 2
    top = data["candidates"][0]
    assert top["service_id"] == str(postgres.id)
    assert top["classification"] == "potential_cause"
    assert top["score"] > data["candidates"][-1]["score"]
    assert str(pg_alert.id) in top["related_alert_ids"]
    assert len(top["supporting_evidence"]) >= 2
    assert any(
        d["service_id"] == str(frontend.id) and d["impact_type"] == "indirect"
        for d in top["affected_downstream_services"]
    )
    assert len(data["inferred_relationships"]) >= 1
    assert len(data["observed_facts"]) >= 3

    # SLOs are surfaced cleanly without mutating their stored DataStatus
    affected_by_id = {s["slo_id"]: s for s in data["affected_slos"]}
    assert str(fe_slo.id) in affected_by_id
    assert affected_by_id[str(fe_slo.id)]["impact_type"] == "direct"
    assert affected_by_id[str(fe_slo.id)]["current_data_status"] == "healthy"
    assert str(co_slo.id) in affected_by_id
    assert affected_by_id[str(co_slo.id)]["impact_type"] == "upstream_dependency"
    assert IncidentCorrelationLink.objects.filter(
        incident=fe_inc, related_alert=pg_alert
    ).exists()


@pytest.mark.django_db
def test_scenario_b_and_cross_env_no_proximity_only_correlation() -> None:
    """Scenario B & Env Isolation: Independent services failing simultaneously and staging/prod faults do NOT correlate."""
    sync_permission_catalog()
    owner = _create_verified_user(email="rca.b.owner@logbridge.dev")
    client = _auth_client(owner)
    org = _create_org(client, name="Scenario B Org", slug="rca-scenario-b")
    activate_organization_module(
        organization=org, actor=owner, module_code=CanonicalModule.SOFTWARE
    )

    svc_a, env_a = _setup_service_with_env(org=org, owner=owner, name="Billing Worker", slug="billing-worker")
    svc_b, env_b = _setup_service_with_env(org=org, owner=owner, name="Search Indexer", slug="search-indexer")

    now = timezone.now()
    # Both fail within 3 seconds of each other, no topology edge, no shared traces
    _, inc_a = _create_direct_alert_and_correlate(
        org=org,
        owner=owner,
        service=svc_a,
        environment=env_a,
        title="Billing invoice PDF timeout",
        detected_at=now - timedelta(seconds=3),
    )
    _alert_b, inc_b = _create_direct_alert_and_correlate(
        org=org,
        owner=owner,
        service=svc_b,
        environment=env_b,
        title="Search index shard timeout",
        detected_at=now,
    )

    corr_b = get_incident_correlation_and_rca(organization=org, actor=owner, incident_id=inc_b.id)
    assert all(lnk["related_incident"] is None or lnk["related_incident"]["id"] != str(inc_a.id) for lnk in corr_b["correlation_links"])
    assert all(lnk["related_alert"] is None or lnk["related_alert"]["service_id"] != str(svc_a.id) for lnk in corr_b["correlation_links"])
    assert [c["service_id"] for c in corr_b["candidates"]] == [str(svc_b.id)]

    # Cross-environment mismatch: connected services in DIFFERENT env types (staging vs prod) do not correlate
    api_svc, api_prod = _setup_service_with_env(
        org=org, owner=owner, name="Orders API", slug="orders-api", env_name="Prod", env_slug="prod", env_type=Environment.EnvironmentType.PRODUCTION
    )
    db_svc, db_staging = _setup_service_with_env(
        org=org, owner=owner, name="Orders DB", slug="orders-db", env_name="Staging", env_slug="staging", env_type=Environment.EnvironmentType.STAGING
    )
    ServiceDependency.objects.create(
        source_service=api_svc,
        target_service=db_svc,
        dependency_type=ServiceDependency.DependencyType.HARD,
        created_by=owner,
    )
    _create_direct_alert_and_correlate(
        org=org,
        owner=owner,
        service=db_svc,
        environment=db_staging,
        title="Staging Orders DB slow query",
        detected_at=now - timedelta(seconds=20),
    )
    _, api_inc = _create_direct_alert_and_correlate(
        org=org,
        owner=owner,
        service=api_svc,
        environment=api_prod,
        title="Prod Orders API 500 error",
        detected_at=now,
    )
    api_corr = get_incident_correlation_and_rca(organization=org, actor=owner, incident_id=api_inc.id)
    assert all(c["service_id"] != str(db_svc.id) for c in api_corr["candidates"])


@pytest.mark.django_db
def test_scenario_c_d_h_late_upstream_idempotent_webhooks_and_evidence_shift() -> None:
    """Scenarios C, D, H: Late-arriving upstream alert updates downstream RCA (v2 + timeline),
    duplicate webhooks stay idempotent, and late evidence shifts ranking while preserving prior operator decision."""
    sync_permission_catalog()
    owner = _create_verified_user(email="rca.c.owner@logbridge.dev")
    client = _auth_client(owner)
    org = _create_org(client, name="Scenario C Org", slug="rca-scenario-c")
    activate_organization_module(
        organization=org, actor=owner, module_code=CanonicalModule.SOFTWARE
    )

    gw, gw_env = _setup_service_with_env(org=org, owner=owner, name="API Gateway", slug="api-gateway")
    auth_svc, auth_env = _setup_service_with_env(org=org, owner=owner, name="Auth Service", slug="auth-service")
    redis_svc, redis_env = _setup_service_with_env(org=org, owner=owner, name="Session Redis", slug="session-redis")

    ServiceDependency.objects.create(
        source_service=gw, target_service=auth_svc, dependency_type=ServiceDependency.DependencyType.HARD, created_by=owner
    )
    ServiceDependency.objects.create(
        source_service=auth_svc, target_service=redis_svc, dependency_type=ServiceDependency.DependencyType.HARD, created_by=owner
    )

    now = timezone.now()
    # Gateway fails first with an incident, then Auth fails, and operator confirms Auth as root cause
    _, gw_inc = _create_direct_alert_and_correlate(
        org=org, owner=owner, service=gw, environment=gw_env,
        title="Gateway 503 downstream timeout", detected_at=now,
    )
    assert IncidentRootCauseAssessment.objects.filter(incident=gw_inc).count() == 1

    # Confirm Gateway temporarily or wait for Auth alert
    _create_direct_alert_and_correlate(
        org=org, owner=owner, service=auth_svc, environment=auth_env,
        title="Auth token validation timeout", detected_at=now - timedelta(seconds=30),
    )

    # Confirm Auth as root cause via API (Scenario G/H baseline)
    dec_resp = client.post(
        f"/api/v1/organizations/{org.slug}/incidents/{gw_inc.id}/correlation/decisions/",
        {
            "target_type": "root_cause_candidate",
            "decision": "confirmed",
            "candidate_service_id": str(auth_svc.id),
            "reason": "Confirmed Auth pods timing out first",
        },
        format="json",
    )
    assert dec_resp.status_code == 201
    assert dec_resp.json()["confirmed_root_cause"]["service_id"] == str(auth_svc.id)

    # Scenario C + H: Late-arriving alert from Session Redis (preceding Auth at -90s!)
    # automatically triggers refresh_connected_incidents_for_signal on Auth & Gateway!
    _create_direct_alert_and_correlate(
        org=org, owner=owner, service=redis_svc, environment=redis_env,
        title="Redis connection pool saturation and command timeout",
        detected_at=now - timedelta(seconds=90),
    )

    gw_after = client.get(
        f"/api/v1/organizations/{org.slug}/incidents/{gw_inc.id}/correlation/"
    )
    assert gw_after.status_code == 200
    after_data = gw_after.json()
    # Prior operator confirmation MUST remain intact, while system_top shifts and evidence_shift_detected becomes True
    assert after_data["confirmed_root_cause"]["service_id"] == str(auth_svc.id)
    assert after_data["system_top_candidate_service_id"] == str(redis_svc.id)
    assert after_data["evidence_shift_detected"] is True
    assert len(after_data["assessment_history"]) >= 3
    assert any(
        ev["event_type"] == IncidentTimelineEvent.EventType.CORRELATION_UPDATED
        for ev in client.get(f"/api/v1/organizations/{org.slug}/incidents/{gw_inc.id}/timeline/").json()["results"]
    )

    # Scenario D: Duplicate webhook replay on Redis is strictly idempotent
    cred, secret = create_ingestion_credential(
        organization=org, actor=owner, service_id=redis_svc.id, environment_id=redis_env.id, name="redis-hook"
    )
    create_alert_rule(
        organization=org,
        actor=owner,
        service_id=redis_svc.id,
        environment_id=redis_env.id,
        name="Redis Webhook Failure Rule",
        rule_type=AlertRule.RuleType.EVENT_MATCH,
        severity=LogEvent.Severity.ERROR,
        condition_config={"event_type": "redis.timeout", "severity_in": ["error"]},
    )
    ingester = APIClient()
    webhook_payload = {
        "source_event_id": "dup-redis-evt-1",
        "event_type": "redis.timeout",
        "severity": "error",
        "message": "Redis ping timeout",
        "occurred_at": now.isoformat(),
    }
    r1 = ingester.post(
        "/api/v1/telemetry/webhooks/generic/",
        data=json.dumps(webhook_payload),
        content_type="application/json",
        HTTP_AUTHORIZATION=f"Bearer {cred.key_id}.{secret}",
    )
    assert r1.status_code == 201
    count_before = Incident.objects.filter(organization=org).count()
    links_before = IncidentCorrelationLink.objects.filter(incident=gw_inc).count()

    r2 = ingester.post(
        "/api/v1/telemetry/webhooks/generic/",
        data=json.dumps(webhook_payload),
        content_type="application/json",
        HTTP_AUTHORIZATION=f"Bearer {cred.key_id}.{secret}",
    )
    assert r2.status_code == 200
    assert Incident.objects.filter(organization=org).count() == count_before
    assert IncidentCorrelationLink.objects.filter(incident=gw_inc).count() == links_before

    # Duplicate incident detection on same service (2 active incidents with matching keywords)
    manual_dup = create_incident(
        organization=org,
        actor=owner,
        service_id=gw.id,
        environment_id=gw_env.id,
        title="Gateway 503 downstream timeout secondary alert",
    )
    gw_dup_view = client.get(f"/api/v1/organizations/{org.slug}/incidents/{gw_inc.id}/correlation/")
    assert any(d["incident_id"] == str(manual_dup.id) for d in gw_dup_view.json()["duplicate_incident_candidates"])

    # Dismiss duplicate candidate and verify it disappears from active duplicate warning list
    dismiss_resp = client.post(
        f"/api/v1/organizations/{org.slug}/incidents/{gw_inc.id}/correlation/decisions/",
        {
            "target_type": "duplicate_incident",
            "decision": "dismissed",
            "related_incident_id": str(manual_dup.id),
            "reason": "Tracked separately for edge POP",
        },
        format="json",
    )
    assert dismiss_resp.status_code == 201
    assert all(d["incident_id"] != str(manual_dup.id) for d in dismiss_resp.json()["duplicate_incident_candidates"])


@pytest.mark.django_db
def test_scenario_e_f_g_and_circular_trace_missing_telemetry_rbac_isolation() -> None:
    """Scenarios E, F, G + Cycle safety, Shared Trace link, Insufficient telemetry, RBAC & Closed immutability."""
    sync_permission_catalog()
    owner1 = _create_verified_user(email="rca.e.owner1@logbridge.dev")
    client1 = _auth_client(owner1)
    org1 = _create_org(client1, name="Org One RCA", slug="org-one-rca")
    activate_organization_module(
        organization=org1, actor=owner1, module_code=CanonicalModule.SOFTWARE
    )

    owner2 = _create_verified_user(email="rca.e.owner2@logbridge.dev")
    client2 = _auth_client(owner2)
    _create_org(client2, name="Org Two RCA", slug="org-two-rca")

    # Scenario E: Upstream degraded while dependent stays healthy (observed_health_status == "healthy")
    billing, billing_prod = _setup_service_with_env(
        org=org1, owner=owner1, name="Billing Service", slug="billing-svc", env_name="Prod", env_slug="prod", env_type=Environment.EnvironmentType.PRODUCTION, is_restricted=True
    )
    ledger, ledger_prod = _setup_service_with_env(
        org=org1, owner=owner1, name="Ledger Service", slug="ledger-svc", env_name="Prod", env_slug="prod", env_type=Environment.EnvironmentType.PRODUCTION, is_restricted=True
    )
    ledger_staging = create_environment(
        organization=org1, actor=owner1, service_id=ledger.id, name="Staging", slug="staging", environment_type=Environment.EnvironmentType.STAGING
    )
    ServiceDependency.objects.create(
        source_service=billing, target_service=ledger, dependency_type=ServiceDependency.DependencyType.HARD, created_by=owner1
    )

    now = timezone.now()
    # Billing has healthy recent telemetry and ZERO alerts
    billing_series = MetricSeries.objects.create(
        organization=org1,
        service=billing,
        environment=billing_prod,
        name="http.server.availability",
        metric_type=MetricSeries.MetricType.GAUGE,
        unit="ratio",
        series_fingerprint=hashlib.sha256(b"billing-http-avail").hexdigest(),
        last_value=1.0,
        last_point_at=now,
    )
    MetricPoint.objects.create(
        organization=org1,
        service=billing,
        environment=billing_prod,
        series=billing_series,
        value=1.0,
        timestamp=now,
        point_fingerprint=hashlib.sha256(b"billing-http-avail-pt1").hexdigest(),
    )

    # Ledger has active alert & incident in prod + staging
    _, ledger_prod_inc = _create_direct_alert_and_correlate(
        org=org1, owner=owner1, service=ledger, environment=ledger_prod,
        title="Ledger write lock timeout", detected_at=now,
    )
    _create_direct_alert_and_correlate(
        org=org1, owner=owner1, service=ledger, environment=ledger_staging,
        title="Ledger staging write timeout", detected_at=now,
    )

    ledger_corr = client1.get(
        f"/api/v1/organizations/{org1.slug}/incidents/{ledger_prod_inc.id}/correlation/"
    ).json()
    top_ledger = ledger_corr["candidates"][0]
    downstream_billing = next(
        d for d in top_ledger["affected_downstream_services"] if d["service_id"] == str(billing.id)
    )
    assert downstream_billing["observed_health_status"] == "healthy"
    assert downstream_billing["has_window_fault"] is False

    # Scenario F: Cross-org isolation (org2 cannot access org1 incident correlation/reevaluate/decision)
    assert client2.get(
        f"/api/v1/organizations/{org1.slug}/incidents/{ledger_prod_inc.id}/correlation/"
    ).status_code == 404
    assert client2.post(
        f"/api/v1/organizations/{org1.slug}/incidents/{ledger_prod_inc.id}/correlation/reevaluate/",
        {},
        format="json",
    ).status_code == 404
    assert client2.get(
        f"/api/v1/organizations/{org1.slug}/incidents/correlation-overview/"
    ).status_code == 404

    # Scenario G: Operator rejects candidate and verifies decision + timeline + audit + append-only
    reject_resp = client1.post(
        f"/api/v1/organizations/{org1.slug}/incidents/{ledger_prod_inc.id}/correlation/decisions/",
        {
            "target_type": "root_cause_candidate",
            "decision": "rejected",
            "candidate_service_id": str(ledger.id),
            "reason": "False hypothesis during maintenance window",
        },
        format="json",
    )
    assert reject_resp.status_code == 201
    rej_data = reject_resp.json()
    assert rej_data["candidates"][0]["classification"] == "rejected_by_operator"
    assert IncidentCorrelationDecision.objects.filter(incident=ledger_prod_inc).count() == 1
    assert AuthorizationAuditLog.objects.filter(
        organization=org1, action="incident.correlation_decision_recorded"
    ).exists()
    # Decisions & assessments cannot be deleted or mutated via queryset
    with pytest.raises(DjangoValidationError):
        IncidentCorrelationDecision.objects.filter(incident=ledger_prod_inc).delete()
    with pytest.raises(DjangoValidationError):
        IncidentRootCauseAssessment.objects.filter(incident=ledger_prod_inc).delete()

    # RBAC & Restricted Environment Isolation:
    # Staging-only incident viewer cannot see restricted prod links or re-evaluate/decide
    viewer = _create_verified_user(email="rca.viewer@logbridge.dev")
    viewer_member = _add_member(org1, viewer)
    viewer_role = Role.objects.filter(organization=org1, slug="viewer", is_system=True).first()
    assert viewer_role is not None
    svc_viewer_role = create_custom_role(
        organization=org1,
        actor=owner1,
        name="Ledger Service Viewer",
        slug="ledger-service-viewer",
        scope_type=ScopeType.SERVICE,
        permission_codes=["service.view"],
    )
    staging_viewer_role = create_custom_role(
        organization=org1,
        actor=owner1,
        name="Ledger Env Viewer",
        slug="ledger-env-viewer",
        scope_type=ScopeType.ENVIRONMENT,
        permission_codes=["incident.view", "incident.timeline.view"],
    )
    grant_service_access(
        organization=org1,
        actor=owner1,
        service_id=ledger.id,
        organization_membership_id=viewer_member.id,
        role_ids=[svc_viewer_role.id],
    )
    grant_obj = grant_environment_access(
        organization=org1,
        actor=owner1,
        organization_membership_id=viewer_member.id,
        environment_id=ledger_staging.id,
    )
    assign_role_to_environment_grant(
        organization=org1,
        actor=owner1,
        environment_id=ledger_staging.id,
        grant_id=grant_obj.id,
        role_id=staging_viewer_role.id,
    )
    assign_role_to_membership(
        organization=org1,
        membership_id=viewer_member.id,
        role_id=viewer_role.id,
        actor=owner1,
    )
    viewer_client = _auth_client(viewer)
    # Restricted production incident is forbidden for staging-only / non-restricted viewer
    assert viewer_client.get(
        f"/api/v1/organizations/{org1.slug}/incidents/{ledger_prod_inc.id}/correlation/"
    ).status_code in (403, 404)
    # Staging incident is viewable, but viewer lacks incident.investigate & incident.update -> 403 on mutations
    stg_inc = Incident.objects.get(organization=org1, service=ledger, environment=ledger_staging)
    stg_corr = viewer_client.get(
        f"/api/v1/organizations/{org1.slug}/incidents/{stg_inc.id}/correlation/"
    )
    assert stg_corr.status_code == 200
    assert viewer_client.post(
        f"/api/v1/organizations/{org1.slug}/incidents/{stg_inc.id}/correlation/reevaluate/",
        {"window_minutes": 60},
        format="json",
    ).status_code == 403
    assert viewer_client.post(
        f"/api/v1/organizations/{org1.slug}/incidents/{stg_inc.id}/correlation/decisions/",
        {
            "target_type": "root_cause_candidate",
            "decision": "confirmed",
            "candidate_service_id": str(ledger.id),
        },
        format="json",
    ).status_code == 403

    # Organization correlation overview lists visible clusters cleanly
    ov_resp = client1.get(f"/api/v1/organizations/{org1.slug}/incidents/correlation-overview/")
    assert ov_resp.status_code == 200
    assert ov_resp.json()["summary"]["total_incidents"] >= 2

    # Circular dependency cycle safety (A -> B -> A) + Shared Trace ID peer correlation + Insufficient telemetry honesty
    svc_x, env_x = _setup_service_with_env(org=org1, owner=owner1, name="Cycle Node X", slug="cycle-x")
    svc_y, env_y = _setup_service_with_env(org=org1, owner=owner1, name="Cycle Node Y", slug="cycle-y")
    ServiceDependency.objects.bulk_create([
        ServiceDependency(
            source_service=svc_x,
            target_service=svc_y,
            dependency_type=ServiceDependency.DependencyType.HARD,
            created_by=owner1,
        ),
        ServiceDependency(
            source_service=svc_y,
            target_service=svc_x,
            dependency_type=ServiceDependency.DependencyType.SOFT,
            created_by=owner1,
        ),
    ])
    _create_raw_record_and_log(
        org=org1,
        owner=owner1,
        service=svc_x,
        environment=env_x,
        severity=LogEvent.Severity.ERROR,
        source="x",
        message="Distributed call error",
        occurred_at=now,
        attributes={"trace_id": "trace-shared-999"},
    )
    _create_raw_record_and_log(
        org=org1,
        owner=owner1,
        service=svc_y,
        environment=env_y,
        severity=LogEvent.Severity.ERROR,
        source="y",
        message="Distributed peer error",
        occurred_at=now,
        attributes={"trace_id": "trace-shared-999"},
    )
    _, inc_x = _create_direct_alert_and_correlate(
        org=org1, owner=owner1, service=svc_x, environment=env_x, title="Cycle X failure", detected_at=now
    )
    _, inc_y = _create_direct_alert_and_correlate(
        org=org1, owner=owner1, service=svc_y, environment=env_y, title="Cycle Y failure", detected_at=now
    )
    x_corr = client1.get(f"/api/v1/organizations/{org1.slug}/incidents/{inc_x.id}/correlation/").json()
    assert any(c["service_id"] == str(svc_y.id) for c in x_corr["candidates"])

    # Missing telemetry incident reports honest confidence / telemetry gaps
    bare_svc, bare_env = _setup_service_with_env(org=org1, owner=owner1, name="Bare Service", slug="bare-svc")
    bare_inc = create_incident(
        organization=org1, actor=owner1, service_id=bare_svc.id, environment_id=bare_env.id, title="Manual report with no metrics"
    )
    bare_corr = client1.get(f"/api/v1/organizations/{org1.slug}/incidents/{bare_inc.id}/correlation/").json()
    assert bare_corr["telemetry_gaps"]

    # Closed incidents lock reevaluation and correlation decisions
    assert client1.post(
        f"/api/v1/organizations/{org1.slug}/incidents/{bare_inc.id}/resolve/",
        {"resolution_summary": "Mitigated manually."},
        format="json",
    ).status_code == 200
    assert client1.post(
        f"/api/v1/organizations/{org1.slug}/incidents/{bare_inc.id}/close/",
        {},
        format="json",
    ).status_code == 200
    assert client1.post(
        f"/api/v1/organizations/{org1.slug}/incidents/{bare_inc.id}/correlation/reevaluate/",
        {},
        format="json",
    ).status_code == 400
    assert client1.post(
        f"/api/v1/organizations/{org1.slug}/incidents/{bare_inc.id}/correlation/decisions/",
        {
            "target_type": "root_cause_candidate",
            "decision": "confirmed",
            "candidate_service_id": str(bare_svc.id),
        },
        format="json",
    ).status_code == 400
