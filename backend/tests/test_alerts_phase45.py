"""Phase 4.5 comprehensive tests for Advanced Alerting & Intelligent Alert Management."""

from __future__ import annotations

import hashlib
import json
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

import pytest
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import IntegrityError, connection, connections, transaction
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from rest_framework.exceptions import ValidationError as DRFValidationError
from rest_framework.test import APIClient

from apps.accounts.models import User as AccountUser
from apps.accounts.tokens import issue_token_pair_for_user
from apps.alerts.models import (
    Alert,
    AlertRule,
    AlertRuleEvaluation,
    AlertSuppressionRule,
)
from apps.alerts.services import (
    assign_alert,
    create_alert_rule,
    escalate_alert,
    evaluate_alerts_for_log_event,
    evaluate_alerts_for_metric_series,
    evaluate_organization_alert_rules,
    list_alert_evaluations,
    list_alert_groups,
    list_alerts,
)
from apps.incidents.models import Incident
from apps.incidents.services import correlate_alert_to_incident
from apps.monitoring.models import OrganizationModule
from apps.monitoring.services import (
    activate_organization_module,
    assign_service_monitoring_module,
)
from apps.organizations.models import Organization, OrganizationMembership
from apps.organizations.services import create_team
from apps.rbac.catalog import CanonicalModule, ScopeType
from apps.rbac.models import AuthorizationAuditLog, Role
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
    create_service_dependency,
)
from apps.slos.services import create_slo, evaluate_slo
from apps.telemetry.models import (
    IngestionCredential,
    LogEvent,
    MetricPoint,
    MetricSeries,
    RawTelemetryRecord,
)
from apps.telemetry.services import create_ingestion_credential

User = get_user_model()


def _create_verified_user(*, email: str, password: str = "StrongPhase45Pass!2026") -> AccountUser:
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
    modules: tuple[str, ...] = (CanonicalModule.SOFTWARE,),
) -> tuple[Service, Environment, Environment, str, str, str, str]:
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
    for mod in modules:
        if not OrganizationModule.objects.filter(
            organization=org,
            module_code=mod,
            is_active=True,
        ).exists():
            activate_organization_module(
                organization=org,
                actor=owner,
                module_code=mod,
            )
        assign_service_monitoring_module(
            organization=org,
            actor=owner,
            service_id=service.id,
            module_code=mod,
        )
    stg_cred, stg_sec = create_ingestion_credential(
        organization=org,
        actor=owner,
        service_id=service.id,
        environment_id=staging.id,
        name=f"{service.slug}-staging-hook",
    )
    prd_cred, prd_sec = create_ingestion_credential(
        organization=org,
        actor=owner,
        service_id=service.id,
        environment_id=prod.id,
        name=f"{service.slug}-prod-hook",
    )
    return service, staging, prod, stg_cred.key_id, stg_sec, prd_cred.key_id, prd_sec


def _post_webhook(
    *,
    key_id: str,
    secret: str,
    payload: dict[str, object],
) -> tuple[int, dict[str, object]]:
    client = APIClient()
    resp = client.post(
        "/api/v1/telemetry/webhooks/generic/",
        data=json.dumps(payload),
        content_type="application/json",
        HTTP_AUTHORIZATION=f"Bearer {key_id}.{secret}",
    )
    return resp.status_code, resp.json()


@pytest.mark.django_db
def test_sustained_consecutive_and_multi_window_noise_reduction() -> None:
    """Noise reduction conditions prevent transient spikes and require sustained/consecutive/multi-window breaches."""
    sync_permission_catalog()
    owner = _create_verified_user(email="noise.owner@example.com")
    owner_client = _auth_client(owner)
    org = _create_org_via_api(owner_client, name="Noise Ops", slug="noise-ops")
    service, staging, _, key_id, secret, _, _ = _setup_service_with_envs(owner=owner, org=org)

    # 1) Sustained + Consecutive + Multi-window threshold rule
    rule = create_alert_rule(
        organization=org,
        actor=owner,
        service_id=service.id,
        environment_id=staging.id,
        name="Sustained Multi-Window 5xx",
        rule_type=AlertRule.RuleType.EVENT_THRESHOLD,
        condition_config={
            "event_type": "http_500",
            "threshold_count": 2,
            "sustained_seconds": 30,
            "consecutive_breaches": 2,
            "multi_window": {
                "short_window_seconds": 60,
                "long_window_seconds": 600,
                "short_threshold": 2,
                "long_threshold": 3,
            },
        },
        severity=LogEvent.Severity.ERROR,
        evaluation_window_seconds=300,
    )

    now = timezone.now()
    # Event 1 at t-50s: only 1 event -> does not fire
    code, _ = _post_webhook(
        key_id=key_id,
        secret=secret,
        payload={
            "source_event_id": "mw-1",
            "event_type": "http_500",
            "severity": "error",
            "message": "err 1",
            "occurred_at": (now - timedelta(seconds=50)).isoformat(),
        },
    )
    assert code == 201
    assert Alert.objects.filter(organization=org, rule=rule).count() == 0

    # Event 2 at t-10s: span=40s >= 30s, count=2, short=2, but long=2 < long_threshold(3) -> not matched
    code, _ = _post_webhook(
        key_id=key_id,
        secret=secret,
        payload={
            "source_event_id": "mw-2",
            "event_type": "http_500",
            "severity": "error",
            "message": "err 2",
            "occurred_at": (now - timedelta(seconds=10)).isoformat(),
        },
    )
    assert code == 201
    assert Alert.objects.filter(organization=org, rule=rule).count() == 0

    # Event 3 at t-5s: raw breach met (streak=1), but consecutive_breaches=2 required -> still held
    code, _ = _post_webhook(
        key_id=key_id,
        secret=secret,
        payload={
            "source_event_id": "mw-3",
            "event_type": "http_500",
            "severity": "error",
            "message": "err 3",
            "occurred_at": (now - timedelta(seconds=5)).isoformat(),
        },
    )
    assert code == 201
    assert Alert.objects.filter(organization=org, rule=rule).count() == 0

    # Event 4 at t-1s: second consecutive evaluation satisfying sustained + multi_window -> fires!
    code, _ = _post_webhook(
        key_id=key_id,
        secret=secret,
        payload={
            "source_event_id": "mw-4",
            "event_type": "http_500",
            "severity": "error",
            "message": "err 4",
            "occurred_at": (now - timedelta(seconds=1)).isoformat(),
        },
    )
    assert code == 201
    assert Alert.objects.filter(organization=org, rule=rule).count() == 1


@pytest.mark.django_db
def test_metric_non_finite_and_negative_values_fail_closed() -> None:
    """Non-finite (NaN) or negative counter values fail closed with INSUFFICIENT_TELEMETRY and zero false alerts."""
    sync_permission_catalog()
    owner = _create_verified_user(email="nan.owner@example.com")
    owner_client = _auth_client(owner)
    org = _create_org_via_api(owner_client, name="NaN Ops", slug="nan-ops")
    service, staging, _, _, _, _, _ = _setup_service_with_envs(owner=owner, org=org)

    rule = create_alert_rule(
        organization=org,
        actor=owner,
        service_id=service.id,
        environment_id=staging.id,
        name="Latency Gauge Breach",
        rule_type=AlertRule.RuleType.METRIC_THRESHOLD,
        condition_config={
            "metric_name": "api_latency_ms",
            "operator": "gt",
            "threshold": 500,
        },
        severity=LogEvent.Severity.ERROR,
    )

    series = MetricSeries.objects.create(
        organization=org,
        service=service,
        environment=staging,
        monitoring_module=CanonicalModule.SOFTWARE,
        name="api_latency_ms",
        metric_type=MetricSeries.MetricType.GAUGE,
        unit="ms",
        series_fingerprint=hashlib.sha256(
            f"{org.id}:{service.id}:{staging.id}:api_latency_ms".encode()
        ).hexdigest(),
    )
    pt = MetricPoint.objects.bulk_create(
        [
            MetricPoint(
                organization=org,
                service=service,
                environment=staging,
                series=series,
                value=float("nan"),
                timestamp=timezone.now(),
                point_fingerprint=hashlib.sha256(f"{series.id}:nan-1".encode()).hexdigest(),
            )
        ]
    )[0]
    evals = evaluate_alerts_for_metric_series(
        organization=org,
        service=service,
        environment=staging,
        series=series,
        latest_point=pt,
    )
    assert len(evals) == 1
    assert evals[0].outcome == AlertRuleEvaluation.Outcome.INSUFFICIENT_TELEMETRY
    assert evals[0].matched is False
    assert Alert.objects.filter(organization=org, rule=rule).count() == 0


@pytest.mark.django_db
def test_correlation_dimensions_dedup_and_isolate_distinct_dimensions() -> None:
    """correlation_dimensions separates alerts by dimension tuple while deduplicating same-dimension triggers."""
    sync_permission_catalog()
    owner = _create_verified_user(email="dims.owner@example.com")
    owner_client = _auth_client(owner)
    org = _create_org_via_api(owner_client, name="Dims Ops", slug="dims-ops")
    service, staging, _, key_id, secret, _, _ = _setup_service_with_envs(owner=owner, org=org)

    rule = create_alert_rule(
        organization=org,
        actor=owner,
        service_id=service.id,
        environment_id=staging.id,
        name="Endpoint 5xx",
        rule_type=AlertRule.RuleType.EVENT_MATCH,
        condition_config={
            "event_type": "http_error",
            "correlation_dimensions": ["route", "region"],
        },
        severity=LogEvent.Severity.ERROR,
    )

    for idx, route in enumerate(["/checkout", "/checkout", "/refund"]):
        code, _ = _post_webhook(
            key_id=key_id,
            secret=secret,
            payload={
                "source_event_id": f"dim-{idx}",
                "event_type": "http_error",
                "severity": "error",
                "message": f"failed {route}",
                "attributes": {"route": route, "region": "eu-central-1"},
            },
        )
        assert code == 201

    alerts = list(Alert.objects.filter(organization=org, rule=rule).order_by("created_at"))
    assert len(alerts) == 2
    assert sorted(a.occurrence_count for a in alerts) == [1, 2]
    assert all("route=" in a.group_key and "region=eu-central-1" in a.group_key for a in alerts)


@pytest.mark.django_db
def test_suppression_window_lifecycle_expired_critical_and_security_guardrails() -> None:
    """Active suppression silences eligible alerts, respects critical/security guardrails, ignores expired windows, and stops on revoke."""
    sync_permission_catalog()
    owner = _create_verified_user(email="supp.owner@example.com")
    owner_client = _auth_client(owner)
    org = _create_org_via_api(owner_client, name="Supp Ops", slug="supp-ops")
    service, staging, _, key_id, secret, _, _ = _setup_service_with_envs(
        owner=owner,
        org=org,
        modules=(CanonicalModule.SOFTWARE, CanonicalModule.SECURITY),
    )

    sw_rule = create_alert_rule(
        organization=org,
        actor=owner,
        service_id=service.id,
        environment_id=staging.id,
        monitoring_module=CanonicalModule.SOFTWARE,
        name="Software Error",
        rule_type=AlertRule.RuleType.EVENT_MATCH,
        condition_config={"event_type": "app_err"},
        severity=LogEvent.Severity.ERROR,
    )
    sec_rule = create_alert_rule(
        organization=org,
        actor=owner,
        service_id=service.id,
        environment_id=staging.id,
        monitoring_module=CanonicalModule.SECURITY,
        name="Security Intrusion",
        rule_type=AlertRule.RuleType.EVENT_MATCH,
        condition_config={"event_type": "auth_bypass"},
        severity=LogEvent.Severity.CRITICAL,
    )

    now = timezone.now()
    # Guardrail: critical max_severity without allow_critical_suppression=True and >=8 char reason rejected
    bad_resp = owner_client.post(
        f"/api/v1/organizations/{org.slug}/alert-suppressions/",
        {
            "name": "Unsafe Critical Window",
            "service_id": str(service.id),
            "max_severity": "critical",
            "allow_critical_suppression": False,
            "starts_at": (now - timedelta(minutes=5)).isoformat(),
            "ends_at": (now + timedelta(minutes=30)).isoformat(),
            "reason": "short",
        },
        format="json",
    )
    assert bad_resp.status_code == 400

    # Create active wildcard window (no monitoring_module specified) with critical allowed
    ok_resp = owner_client.post(
        f"/api/v1/organizations/{org.slug}/alert-suppressions/",
        {
            "name": "Planned Release Window",
            "service_id": str(service.id),
            "environment_id": str(staging.id),
            "max_severity": "critical",
            "allow_critical_suppression": True,
            "starts_at": (now - timedelta(minutes=10)).isoformat(),
            "ends_at": (now + timedelta(minutes=30)).isoformat(),
            "reason": "CHG-1001 Scheduled zero-downtime service rollout",
        },
        format="json",
    )
    assert ok_resp.status_code == 201
    supp_id = ok_resp.json()["alert_suppression"]["id"]

    # Hard-delete protection on AlertSuppressionRule
    supp_obj = AlertSuppressionRule.objects.get(pk=supp_id)
    with pytest.raises(DjangoValidationError):
        supp_obj.delete()

    # 1) Software error signal is suppressed
    code, _ = _post_webhook(
        key_id=key_id,
        secret=secret,
        payload={
            "source_event_id": "sup-sw-1",
            "event_type": "app_err",
            "severity": "error",
            "message": "suppressed error during deploy",
        },
    )
    assert code == 201
    assert Alert.objects.filter(organization=org, rule=sw_rule).count() == 0
    assert AlertRuleEvaluation.objects.filter(
        organization=org,
        rule=sw_rule,
        outcome=AlertRuleEvaluation.Outcome.MAINTENANCE_SUPPRESSED,
    ).exists()
    assert AuthorizationAuditLog.objects.filter(
        organization=org,
        action="alert.maintenance_suppressed",
    ).exists()

    # 2) Critical SECURITY signal CANNOT be silenced by wildcard (non-security) window!
    # Generic webhook ingestion intentionally pins monitoring_module to 'software', so seed a
    # persisted security-module LogEvent directly and evaluate alert rules against it.
    stg_cred = IngestionCredential.objects.get(key_id=key_id)
    sec_raw = RawTelemetryRecord.objects.create(
        organization=org,
        credential=stg_cred,
        service=service,
        environment=staging,
        payload_bytes=128,
        payload={"source_event_id": "sup-sec-1", "event_type": "auth_bypass"},
        payload_hash=hashlib.sha256(b"sup-sec-1-raw").hexdigest(),
        processing_status=RawTelemetryRecord.ProcessingStatus.PROCESSED,
    )
    sec_event = LogEvent.objects.create(
        organization=org,
        service=service,
        environment=staging,
        raw_record=sec_raw,
        monitoring_module=CanonicalModule.SECURITY,
        source_event_id="sup-sec-1",
        event_type="auth_bypass",
        severity=LogEvent.Severity.CRITICAL,
        message="critical security signal must bypass wildcard window",
        occurred_at=now,
        received_at=now,
        fingerprint=hashlib.sha256(f"{service.id}:sup-sec-1".encode()).hexdigest(),
    )
    evaluate_alerts_for_log_event(sec_event)
    assert Alert.objects.filter(organization=org, rule=sec_rule).count() == 1

    # 3) Revoke window -> software error immediately fires alert
    rev_resp = owner_client.post(
        f"/api/v1/organizations/{org.slug}/alert-suppressions/{supp_id}/revoke/",
        {},
        format="json",
    )
    assert rev_resp.status_code == 200
    assert rev_resp.json()["alert_suppression"]["is_revoked"] is True

    code, _ = _post_webhook(
        key_id=key_id,
        secret=secret,
        payload={
            "source_event_id": "sup-sw-2",
            "event_type": "app_err",
            "severity": "error",
            "message": "post-revoke alert fires",
        },
    )
    assert code == 201
    assert Alert.objects.filter(organization=org, rule=sw_rule).count() == 1

    # 4) Expired window (`ends_at <= now`) NEVER suppresses alerts
    AlertSuppressionRule.objects.create(
        organization=org,
        name="Already Expired Window",
        service=service,
        environment=staging,
        max_severity=LogEvent.Severity.ERROR,
        starts_at=now - timedelta(hours=2),
        ends_at=now - timedelta(minutes=1),
        reason="Old maintenance",
        created_by=owner,
    )
    Alert.objects.filter(organization=org, rule=sw_rule).update(
        status=Alert.Status.RESOLVED,
        resolved_at=now - timedelta(minutes=10),
    )
    sw_rule.reopen_on_recurrence = True
    sw_rule.save(update_fields=["reopen_on_recurrence"])
    code, _ = _post_webhook(
        key_id=key_id,
        secret=secret,
        payload={
            "source_event_id": "sup-sw-3",
            "event_type": "app_err",
            "severity": "error",
            "message": "expired window does not suppress",
        },
    )
    assert code == 201
    assert Alert.objects.get(organization=org, rule=sw_rule).status == Alert.Status.REOPENED


@pytest.mark.django_db
def test_alert_snooze_unsnooze_and_expired_auto_reopen() -> None:
    """Snooze silences notifications without losing occurrence counts and auto-reopens cleanly upon expiry."""
    sync_permission_catalog()
    owner = _create_verified_user(email="snooze.owner@example.com")
    owner_client = _auth_client(owner)
    org = _create_org_via_api(owner_client, name="Snooze Ops", slug="snooze-ops")
    service, staging, _, key_id, secret, _, _ = _setup_service_with_envs(owner=owner, org=org)

    rule = create_alert_rule(
        organization=org,
        actor=owner,
        service_id=service.id,
        environment_id=staging.id,
        name="Snooze Test Rule",
        rule_type=AlertRule.RuleType.EVENT_MATCH,
        condition_config={"event_type": "worker_crash"},
        severity=LogEvent.Severity.ERROR,
    )
    code, _ = _post_webhook(
        key_id=key_id,
        secret=secret,
        payload={"source_event_id": "snz-1", "event_type": "worker_crash", "severity": "error", "message": "crash 1"},
    )
    assert code == 201
    alert = Alert.objects.get(organization=org, rule=rule)

    # Snooze for 60 minutes via API
    snz_resp = owner_client.post(
        f"/api/v1/organizations/{org.slug}/alerts/{alert.id}/snooze/",
        {"duration_minutes": 60, "reason": "Investigating upstream queue backlog"},
        format="json",
    )
    assert snz_resp.status_code == 200
    assert snz_resp.json()["alert"]["status"] == "snoozed"

    # Recurring signal while snoozed -> increments count, stays snoozed, records SNOOZE_SUPPRESSED
    code, _ = _post_webhook(
        key_id=key_id,
        secret=secret,
        payload={"source_event_id": "snz-2", "event_type": "worker_crash", "severity": "error", "message": "crash 2"},
    )
    assert code == 201
    alert.refresh_from_db()
    assert alert.status == Alert.Status.SNOOZED
    assert alert.occurrence_count == 2
    assert Alert.objects.filter(organization=org, rule=rule).count() == 1
    assert AlertRuleEvaluation.objects.filter(
        organization=org,
        alert=alert,
        outcome=AlertRuleEvaluation.Outcome.SNOOZE_SUPPRESSED,
    ).exists()

    # Manual unsnooze transitions to REOPENED
    unsnz_resp = owner_client.post(
        f"/api/v1/organizations/{org.slug}/alerts/{alert.id}/unsnooze/",
        {},
        format="json",
    )
    assert unsnz_resp.status_code == 200
    assert unsnz_resp.json()["alert"]["status"] == "reopened"

    # Snooze again, force snoozed_until into the past, verify next signal auto-reopens
    snz2 = owner_client.post(
        f"/api/v1/organizations/{org.slug}/alerts/{alert.id}/snooze/",
        {"duration_minutes": 30},
        format="json",
    )
    assert snz2.status_code == 200
    Alert.objects.filter(pk=alert.id).update(snoozed_until=timezone.now() - timedelta(minutes=1))

    code, _ = _post_webhook(
        key_id=key_id,
        secret=secret,
        payload={"source_event_id": "snz-3", "event_type": "worker_crash", "severity": "error", "message": "crash 3"},
    )
    assert code == 201
    alert.refresh_from_db()
    assert alert.status == Alert.Status.REOPENED
    assert alert.snoozed_until is None
    assert alert.occurrence_count == 3


@pytest.mark.django_db
def test_alert_routing_assignment_validation_and_overdue_escalation() -> None:
    """Alert routing assigns owner_team, validates assignee RBAC, and supports manual + overdue escalation."""
    sync_permission_catalog()
    owner = _create_verified_user(email="route.owner@example.com")
    responder = _create_verified_user(email="route.responder@example.com")
    no_access_member = _create_verified_user(email="route.noaccess@example.com")
    outsider = _create_verified_user(email="route.outsider@example.com")

    owner_client = _auth_client(owner)
    org = _create_org_via_api(owner_client, name="Route Ops", slug="route-ops")
    other_org = _create_org_via_api(_auth_client(outsider), name="Other Route", slug="other-route")

    responder_mem = _add_member(org, responder)
    no_access_mem = _add_member(org, no_access_member)
    outsider_team = create_team(organization=other_org, name="Other Team")
    primary_team = create_team(organization=org, name="Payments On-Call")
    escalation_team = create_team(organization=org, name="SRE Escalation")

    service, staging, _, key_id, secret, _, _ = _setup_service_with_envs(owner=owner, org=org)

    viewer_role = create_custom_role(
        organization=org,
        actor=owner,
        name="Alert Responder",
        scope_type=ScopeType.SERVICE,
        permission_codes=["alerts.view", "alerts.manage"],
    )
    responder_grant = grant_service_access(
        organization=org,
        actor=owner,
        service_id=service.id,
        organization_membership_id=responder_mem.id,
    )
    assign_role_to_service_grant(
        organization=org,
        actor=owner,
        service_id=service.id,
        grant_id=responder_grant.id,
        role_id=viewer_role.id,
    )

    rule = create_alert_rule(
        organization=org,
        actor=owner,
        service_id=service.id,
        environment_id=staging.id,
        name="Routed Failure",
        rule_type=AlertRule.RuleType.EVENT_MATCH,
        condition_config={"event_type": "payment_fail"},
        severity=LogEvent.Severity.ERROR,
        owner_team_id=primary_team.id,
        routing_config={
            "escalate_after_minutes": 10,
            "max_escalation_level": 2,
            "escalation_team_id": str(escalation_team.id),
            "escalation_membership_id": str(responder_mem.id),
        },
    )

    code, _ = _post_webhook(
        key_id=key_id,
        secret=secret,
        payload={"source_event_id": "rt-1", "event_type": "payment_fail", "severity": "error", "message": "fail"},
    )
    assert code == 201
    alert = Alert.objects.get(organization=org, rule=rule)
    assert alert.assigned_team_id == primary_team.id
    assert alert.escalation_level == 0

    # Reject assigning member without alerts.view
    bad_assign = owner_client.post(
        f"/api/v1/organizations/{org.slug}/alerts/{alert.id}/assign/",
        {"membership_id": str(no_access_mem.id)},
        format="json",
    )
    assert bad_assign.status_code == 400

    # Cross-tenant team rejected as 404
    cross_assign = owner_client.post(
        f"/api/v1/organizations/{org.slug}/alerts/{alert.id}/assign/",
        {"team_id": str(outsider_team.id)},
        format="json",
    )
    assert cross_assign.status_code == 404

    # Valid assignment to responder
    ok_assign = owner_client.post(
        f"/api/v1/organizations/{org.slug}/alerts/{alert.id}/assign/",
        {"membership_id": str(responder_mem.id)},
        format="json",
    )
    assert ok_assign.status_code == 200
    assert ok_assign.json()["alert"]["assigned_membership"] == str(responder_mem.id)

    # Backdate first_detected_at and trigger overdue escalation sweep
    Alert.objects.filter(pk=alert.id).update(
        first_detected_at=timezone.now() - timedelta(minutes=25),
    )
    eval_resp = owner_client.post(
        f"/api/v1/organizations/{org.slug}/alert-rules/evaluate/",
        {"service_id": str(service.id)},
        format="json",
    )
    assert eval_resp.status_code == 200
    assert eval_resp.json()["escalated_alerts_count"] == 1
    alert.refresh_from_db()
    assert alert.escalation_level == 1
    assert alert.assigned_team_id == escalation_team.id

    # Manual escalate advances to level 2, then blocks at max_escalation_level=2
    esc_resp = owner_client.post(
        f"/api/v1/organizations/{org.slug}/alerts/{alert.id}/escalate/",
        {"reason": "Immediate paging"},
        format="json",
    )
    assert esc_resp.status_code == 200
    assert esc_resp.json()["alert"]["escalation_level"] == 2

    esc_cap_resp = owner_client.post(
        f"/api/v1/organizations/{org.slug}/alerts/{alert.id}/escalate/",
        {"reason": "Over cap"},
        format="json",
    )
    assert esc_cap_resp.status_code == 400


@pytest.mark.django_db
def test_slo_compliance_and_service_health_rules_fail_closed_and_recover() -> None:
    """slo_compliance and service_health fail closed without telemetry, fire on breach/degraded, and auto-resolve on recovery."""
    sync_permission_catalog()
    owner = _create_verified_user(email="eval.owner@example.com")
    owner_client = _auth_client(owner)
    org = _create_org_via_api(owner_client, name="Eval Ops", slug="eval-ops")
    service, staging, _, key_id, secret, _, _ = _setup_service_with_envs(owner=owner, org=org)

    slo_bundle = create_slo(
        organization=org,
        actor=owner,
        service_id=service.id,
        environment_id=staging.id,
        name="Checkout Availability",
        sli_type="availability",
        target_pct=99.0,
        window_days=7,
        evaluation_config={"alerting_enabled": False, "min_events": 2},
    )
    slo_id = slo_bundle["slo"].id

    slo_rule = create_alert_rule(
        organization=org,
        actor=owner,
        service_id=service.id,
        environment_id=staging.id,
        name="SLO Breach Policy",
        rule_type=AlertRule.RuleType.SLO_COMPLIANCE,
        condition_config={"slo_id": str(slo_id), "breach_statuses": ["breaching", "exhausted"], "min_events": 2},
        severity=LogEvent.Severity.ERROR,
    )
    health_rule = create_alert_rule(
        organization=org,
        actor=owner,
        service_id=service.id,
        environment_id=staging.id,
        name="Service Degraded Policy",
        rule_type=AlertRule.RuleType.SERVICE_HEALTH,
        condition_config={"target_health_statuses": ["degraded"], "consecutive_checks": 1},
        severity=LogEvent.Severity.ERROR,
    )

    # 1) No telemetry -> both fail closed with INSUFFICIENT_TELEMETRY and zero alerts
    summary = evaluate_organization_alert_rules(organization=org, actor=owner)
    assert summary["outcome_counts"].get(AlertRuleEvaluation.Outcome.INSUFFICIENT_TELEMETRY) == 2
    assert Alert.objects.filter(organization=org).count() == 0

    # 2) Seed high error logs (degraded health & breaching SLO) -> both rules create alerts
    for idx in range(5):
        code, _ = _post_webhook(
            key_id=key_id,
            secret=secret,
            payload={
                "source_event_id": f"eval-err-{idx}",
                "event_type": "http_request",
                "severity": "critical" if idx < 2 else "error",
                "message": "request failed",
            },
        )
        assert code == 201

    evaluate_slo(organization=org, actor=owner, slo_id=slo_id)
    summary2 = evaluate_organization_alert_rules(organization=org, actor=owner)
    assert summary2["outcome_counts"].get(AlertRuleEvaluation.Outcome.CREATED_ALERT) == 2
    slo_alert = Alert.objects.get(organization=org, rule=slo_rule)
    health_alert = Alert.objects.get(organization=org, rule=health_rule)
    assert slo_alert.status == Alert.Status.OPEN
    assert health_alert.status == Alert.Status.OPEN

    # Correlate incident to ensure recovery auto-resolves alert without corrupting incident
    inc = correlate_alert_to_incident(alert=slo_alert, rule=slo_rule, triggered_at=timezone.now())
    assert inc is not None

    # Evaluation history API returns snapshot for alert
    evals_resp = owner_client.get(f"/api/v1/organizations/{org.slug}/alerts/{slo_alert.id}/evaluations/")
    assert evals_resp.status_code == 200
    assert len(evals_resp.json()["results"]) >= 1

    # Seed healthy logs so service & SLO recover (use high volume info events)
    LogEvent.objects.filter(organization=org, service=service).update(severity=LogEvent.Severity.INFO)
    # Mark incident resolved so health engine returns healthy
    Incident.objects.filter(organization=org).update(
        status=Incident.Status.RESOLVED,
        resolved_at=timezone.now(),
    )
    evaluate_slo(organization=org, actor=owner, slo_id=slo_id)
    summary3 = evaluate_organization_alert_rules(organization=org, actor=owner)
    assert summary3["outcome_counts"].get(AlertRuleEvaluation.Outcome.AUTO_RESOLVED) == 2
    slo_alert.refresh_from_db()
    health_alert.refresh_from_db()
    assert slo_alert.status == Alert.Status.RESOLVED
    assert health_alert.status == Alert.Status.RESOLVED


@pytest.mark.django_db
def test_rbac_filtered_alert_grouping_and_n_plus_one_query_bounds() -> None:
    """Alert grouping hides unauthorized Production alerts, hidden dependency services, and unauthorized incidents, with bounded SQL queries."""
    sync_permission_catalog()
    owner = _create_verified_user(email="grp.owner@example.com")
    stg_user = _create_verified_user(email="grp.stg@example.com")

    owner_client = _auth_client(owner)
    stg_client = _auth_client(stg_user)
    org = _create_org_via_api(owner_client, name="Group Ops", slug="group-ops")
    stg_mem = _add_member(org, stg_user)

    svc_a, stg_a, _, key_stg_a, sec_stg_a, key_prd_a, sec_prd_a = _setup_service_with_envs(
        owner=owner,
        org=org,
        service_name="Frontend Gateway",
    )
    svc_b, _, _, key_stg_b, sec_stg_b, _, _ = _setup_service_with_envs(
        owner=owner,
        org=org,
        service_name="Hidden Ledger",
    )
    # Dependency: Frontend Gateway -> Hidden Ledger
    create_service_dependency(
        organization=org,
        actor=owner,
        source_service_id=svc_a.id,
        target_service_id=svc_b.id,
    )

    # Grant stg_user alerts.view ONLY on svc_a / stg_a (NOT prod_a, NOT svc_b, NOT incident.view)
    env_alert_role = create_custom_role(
        organization=org,
        actor=owner,
        name="Env Alert Viewer",
        scope_type=ScopeType.ENVIRONMENT,
        permission_codes=["alerts.view"],
    )
    grant_service_access(
        organization=org,
        actor=owner,
        service_id=svc_a.id,
        organization_membership_id=stg_mem.id,
    )
    grant = grant_environment_access(
        organization=org,
        actor=owner,
        environment_id=stg_a.id,
        organization_membership_id=stg_mem.id,
    )
    assign_role_to_environment_grant(
        organization=org,
        actor=owner,
        environment_id=stg_a.id,
        grant_id=grant.id,
        role_id=env_alert_role.id,
    )

    rule_a = create_alert_rule(
        organization=org,
        actor=owner,
        service_id=svc_a.id,
        name="GW 5xx",
        rule_type=AlertRule.RuleType.EVENT_MATCH,
        condition_config={"event_type": "gw_err"},
        severity=LogEvent.Severity.CRITICAL,
    )
    rule_b = create_alert_rule(
        organization=org,
        actor=owner,
        service_id=svc_b.id,
        name="Ledger 5xx",
        rule_type=AlertRule.RuleType.EVENT_MATCH,
        condition_config={"event_type": "ledger_err"},
        severity=LogEvent.Severity.CRITICAL,
    )

    _post_webhook(
        key_id=key_stg_a,
        secret=sec_stg_a,
        payload={"source_event_id": "g-stg-a", "event_type": "gw_err", "severity": "critical", "message": "stg a"},
    )
    _post_webhook(
        key_id=key_prd_a,
        secret=sec_prd_a,
        payload={"source_event_id": "g-prd-a", "event_type": "gw_err", "severity": "critical", "message": "secret prod alert"},
    )
    _post_webhook(
        key_id=key_stg_b,
        secret=sec_stg_b,
        payload={"source_event_id": "g-stg-b", "event_type": "ledger_err", "severity": "critical", "message": "secret ledger alert"},
    )

    # Correlate incident on stg_a alert; stg_user lacks incident.view
    stg_a_alert = Alert.objects.get(organization=org, service=svc_a, environment=stg_a, rule=rule_a)
    correlate_alert_to_incident(alert=stg_a_alert, rule=rule_a, triggered_at=timezone.now())
    assert Alert.objects.filter(organization=org).count() == 3
    assert Alert.objects.filter(organization=org, rule=rule_b).count() == 1

    # Dependency cluster grouping for stg_user sees ONLY svc_a / stg_a, zero leakage of Hidden Ledger or Production
    dep_grp = stg_client.get(
        f"/api/v1/organizations/{org.slug}/alerts/groups/?group_by=dependency_cluster"
    )
    assert dep_grp.status_code == 200
    groups = dep_grp.json()["results"]
    assert len(groups) == 1
    assert groups[0]["total_alerts"] == 1
    assert groups[0]["service_slugs"] == [svc_a.slug]
    assert groups[0]["correlated_incidents"] == []
    assert "hidden-ledger" not in json.dumps(groups)
    assert "production" not in json.dumps(groups).lower()

    # Owner sees dependency cluster merging svc_a + svc_b and correlated incident
    owner_grp = owner_client.get(
        f"/api/v1/organizations/{org.slug}/alerts/groups/?group_by=dependency_cluster"
    )
    assert owner_grp.status_code == 200
    owner_groups = owner_grp.json()["results"]
    assert len(owner_groups) == 1
    assert owner_groups[0]["total_alerts"] == 3
    assert sorted(owner_groups[0]["service_slugs"]) == sorted([svc_a.slug, svc_b.slug])
    # Each of the 3 distinct critical alerts (svc_a/stg_a, svc_a/prod_a, svc_b/stg_b)
    # auto-correlates into its own incident keyed by (org, service, env, rule, fingerprint).
    assert len(owner_groups[0]["correlated_incidents"]) == 3

    # N+1 query bounds check
    with CaptureQueriesContext(connection) as ctx_list:
        visible = list_alerts(organization=org, actor=owner)
    assert len(visible) == 3
    assert len(ctx_list) <= 25

    with CaptureQueriesContext(connection) as ctx_groups:
        grp_rows = list_alert_groups(
            organization=org,
            actor=owner,
            group_by="dependency_cluster",
        )
    assert len(grp_rows) == 1
    assert len(ctx_groups) <= 30

    with CaptureQueriesContext(connection) as ctx_evals:
        list_alert_evaluations(organization=org, actor=owner, alert_id=stg_a_alert.id)
    assert len(ctx_evals) <= 10

    # Also test service-grant RBAC check on list_alerts
    svc_role = create_custom_role(
        organization=org,
        actor=owner,
        name="Service Alert Viewer",
        scope_type=ScopeType.SERVICE,
        permission_codes=["alerts.view"],
    )
    svc_viewer = _create_verified_user(email="grp.svc@example.com")
    svc_mem = _add_member(org, svc_viewer)
    svc_grant = grant_service_access(
        organization=org,
        actor=owner,
        service_id=svc_b.id,
        organization_membership_id=svc_mem.id,
    )
    assign_role_to_service_grant(
        organization=org,
        actor=owner,
        service_id=svc_b.id,
        grant_id=svc_grant.id,
        role_id=svc_role.id,
    )
    assert len(list_alerts(organization=org, actor=svc_viewer)) == 1

    # Unused warning prevention
    assert Role.objects.filter(organization=org).exists()


@pytest.mark.django_db
def test_alert_routing_and_assignment_enforce_account_eligibility_and_verification() -> None:
    """Alert rule routing and alert assignment use is_account_eligible_for_auth consistently."""
    sync_permission_catalog()
    owner = _create_verified_user(email="route.owner@example.com")
    eligible_user = _create_verified_user(email="route.eligible@example.com")
    unverified_user = _create_verified_user(email="route.unverified@example.com")
    unverified_user.is_email_verified = False
    unverified_user.email_verified_at = None
    unverified_user.save(update_fields=["is_email_verified", "email_verified_at"])
    disabled_user = _create_verified_user(email="route.disabled@example.com")
    disabled_user.is_active = False
    disabled_user.save(update_fields=["is_active"])

    owner_client = _auth_client(owner)
    org = _create_org_via_api(owner_client, name="Route Ops", slug="route-ops")
    service, staging, _, _, _, _, _ = _setup_service_with_envs(owner=owner, org=org)

    role = create_custom_role(
        organization=org,
        actor=owner,
        name="Alert Responder",
        scope_type=ScopeType.SERVICE,
        permission_codes=["alerts.view"],
    )
    memberships = {}
    for key, u in (
        ("eligible", eligible_user),
        ("unverified", unverified_user),
        ("disabled", disabled_user),
    ):
        m = _add_member(org, u)
        g = grant_service_access(
            organization=org,
            actor=owner,
            service_id=service.id,
            organization_membership_id=m.id,
        )
        assign_role_to_service_grant(
            organization=org,
            actor=owner,
            service_id=service.id,
            grant_id=g.id,
            role_id=role.id,
        )
        memberships[key] = m

    # Eligible & verified assignee + escalation target succeed
    rule = create_alert_rule(
        organization=org,
        actor=owner,
        service_id=service.id,
        environment_id=staging.id,
        name="Eligible Routing Rule",
        rule_type=AlertRule.RuleType.EVENT_MATCH,
        condition_config={"event_type": "route_err"},
        severity=LogEvent.Severity.ERROR,
        assigned_membership_id=memberships["eligible"].id,
        routing_config={"escalation_membership_id": str(memberships["eligible"].id)},
    )
    assert rule.assigned_membership_id == memberships["eligible"].id

    # Ineligible (disabled) assignee rejected
    with pytest.raises(DRFValidationError):
        create_alert_rule(
            organization=org,
            actor=owner,
            service_id=service.id,
            environment_id=staging.id,
            name="Disabled Assignee Rule",
            rule_type=AlertRule.RuleType.EVENT_MATCH,
            condition_config={"event_type": "route_err_2"},
            severity=LogEvent.Severity.ERROR,
            assigned_membership_id=memberships["disabled"].id,
        )

    # Unverified assignee rejected
    with pytest.raises(DRFValidationError):
        create_alert_rule(
            organization=org,
            actor=owner,
            service_id=service.id,
            environment_id=staging.id,
            name="Unverified Assignee Rule",
            rule_type=AlertRule.RuleType.EVENT_MATCH,
            condition_config={"event_type": "route_err_3"},
            severity=LogEvent.Severity.ERROR,
            assigned_membership_id=memberships["unverified"].id,
        )

    # Missing, disabled, or unverified escalation membership rejected
    for bad_esc_id in (
        uuid.uuid4(),
        memberships["disabled"].id,
        memberships["unverified"].id,
    ):
        with pytest.raises(DRFValidationError):
            create_alert_rule(
                organization=org,
                actor=owner,
                service_id=service.id,
                environment_id=staging.id,
                name=f"Bad Escalation {bad_esc_id}",
                rule_type=AlertRule.RuleType.EVENT_MATCH,
                condition_config={"event_type": f"route_esc_{bad_esc_id}"},
                severity=LogEvent.Severity.ERROR,
                routing_config={"escalation_membership_id": str(bad_esc_id)},
            )

    # Direct alert assignment accepts eligible verified target and rejects disabled/unverified
    alert = Alert.objects.create(
        organization=org,
        service=service,
        environment=staging,
        rule=rule,
        monitoring_module=CanonicalModule.SOFTWARE,
        title="Routing Test Alert",
        severity=LogEvent.Severity.ERROR,
        status=Alert.Status.OPEN,
        first_detected_at=timezone.now(),
        last_detected_at=timezone.now(),
        fingerprint=hashlib.sha256(b"routing-eligibility-alert").hexdigest(),
    )
    assigned = assign_alert(
        organization=org,
        actor=owner,
        alert_id=alert.id,
        membership_id=memberships["eligible"].id,
    )
    assert assigned.assigned_membership_id == memberships["eligible"].id
    with pytest.raises(DRFValidationError):
        assign_alert(
            organization=org,
            actor=owner,
            alert_id=alert.id,
            membership_id=memberships["disabled"].id,
        )
    with pytest.raises(DRFValidationError):
        assign_alert(
            organization=org,
            actor=owner,
            alert_id=alert.id,
            membership_id=memberships["unverified"].id,
        )
    # Clearing assignment leaves zero targets cleanly
    cleared = assign_alert(
        organization=org,
        actor=owner,
        alert_id=alert.id,
        clear_membership=True,
    )
    assert cleared.assigned_membership_id is None

    # Escalation skips membership that later becomes ineligible while still advancing team/level
    esc_team = create_team(organization=org, name="SRE Escalation")
    esc_target = _create_verified_user(email="route.esctarget@example.com")
    esc_target_mem = _add_member(org, esc_target)
    esc_grant = grant_service_access(
        organization=org,
        actor=owner,
        service_id=service.id,
        organization_membership_id=esc_target_mem.id,
    )
    assign_role_to_service_grant(
        organization=org,
        actor=owner,
        service_id=service.id,
        grant_id=esc_grant.id,
        role_id=role.id,
    )
    multi_target_rule = create_alert_rule(
        organization=org,
        actor=owner,
        service_id=service.id,
        environment_id=staging.id,
        name="Multi Target Escalation Rule",
        rule_type=AlertRule.RuleType.EVENT_MATCH,
        condition_config={"event_type": "route_multi_esc"},
        severity=LogEvent.Severity.ERROR,
        routing_config={
            "escalation_team_id": str(esc_team.id),
            "escalation_membership_id": str(esc_target_mem.id),
        },
    )
    esc_target.is_active = False
    esc_target.save(update_fields=["is_active"])
    esc_alert = Alert.objects.create(
        organization=org,
        service=service,
        environment=staging,
        rule=multi_target_rule,
        monitoring_module=CanonicalModule.SOFTWARE,
        title="Escalation Ineligible Target Alert",
        severity=LogEvent.Severity.ERROR,
        status=Alert.Status.OPEN,
        first_detected_at=timezone.now(),
        last_detected_at=timezone.now(),
        fingerprint=hashlib.sha256(b"routing-esc-ineligible-alert").hexdigest(),
    )
    escalated = escalate_alert(
        organization=org,
        actor=owner,
        alert_id=esc_alert.id,
        reason="Test ineligible escalation member",
    )
    assert escalated.escalation_level == 1
    assert escalated.assigned_team_id == esc_team.id
    assert escalated.assigned_membership_id is None


@pytest.mark.django_db
def test_alert_to_incident_correlation_identity_and_isolation() -> None:
    """correlate_alert_to_incident groups by (org, service, env, rule, alert_fp) and isolates scopes/tenants."""
    sync_permission_catalog()
    owner_a = _create_verified_user(email="corr.owner.a@example.com")
    owner_b = _create_verified_user(email="corr.owner.b@example.com")
    client_a = _auth_client(owner_a)
    client_b = _auth_client(owner_b)

    org_a = _create_org_via_api(client_a, name="Corr Org A", slug="corr-org-a")
    org_b = _create_org_via_api(client_b, name="Corr Org B", slug="corr-org-b")

    svc_a1, stg_a1, prod_a1, _, _, _, _ = _setup_service_with_envs(
        owner=owner_a,
        org=org_a,
        service_name="Shared API",
    )
    svc_a2, stg_a2, _, _, _, _, _ = _setup_service_with_envs(
        owner=owner_a,
        org=org_a,
        service_name="Worker API",
    )
    svc_b1, stg_b1, _, _, _, _, _ = _setup_service_with_envs(
        owner=owner_b,
        org=org_b,
        service_name="Shared API",
    )

    rule_a1 = create_alert_rule(
        organization=org_a,
        actor=owner_a,
        service_id=svc_a1.id,
        name="Rule One",
        rule_type=AlertRule.RuleType.EVENT_MATCH,
        condition_config={"event_type": "corr_evt_1"},
        severity=LogEvent.Severity.ERROR,
    )
    rule_a2 = create_alert_rule(
        organization=org_a,
        actor=owner_a,
        service_id=svc_a1.id,
        name="Rule Two",
        rule_type=AlertRule.RuleType.EVENT_MATCH,
        condition_config={"event_type": "corr_evt_2"},
        severity=LogEvent.Severity.ERROR,
    )
    rule_svc2 = create_alert_rule(
        organization=org_a,
        actor=owner_a,
        service_id=svc_a2.id,
        name="Rule Worker",
        rule_type=AlertRule.RuleType.EVENT_MATCH,
        condition_config={"event_type": "corr_evt_1"},
        severity=LogEvent.Severity.ERROR,
    )
    rule_b1 = create_alert_rule(
        organization=org_b,
        actor=owner_b,
        service_id=svc_b1.id,
        name="Rule One",
        rule_type=AlertRule.RuleType.EVENT_MATCH,
        condition_config={"event_type": "corr_evt_1"},
        severity=LogEvent.Severity.ERROR,
    )

    now = timezone.now()
    fp_shared = hashlib.sha256(b"shared-fp").hexdigest()

    def _mk_alert(org, svc, env, rule, fp, occurrences=1):
        return Alert.objects.create(
            organization=org,
            service=svc,
            environment=env,
            rule=rule,
            monitoring_module=CanonicalModule.SOFTWARE,
            title=f"Alert {rule.name}",
            severity=LogEvent.Severity.ERROR,
            status=Alert.Status.OPEN,
            occurrence_count=occurrences,
            first_detected_at=now,
            last_detected_at=now,
            fingerprint=fp,
        )

    # 1) Same correlation key + repeated occurrence -> single Incident, incremented occurrence_count
    alert_same = _mk_alert(org_a, svc_a1, stg_a1, rule_a1, fp_shared, occurrences=1)
    inc1 = correlate_alert_to_incident(alert=alert_same, rule=rule_a1, triggered_at=now)
    assert inc1 is not None
    alert_same.occurrence_count = 2
    alert_same.save(update_fields=["occurrence_count"])
    inc1_repeat = correlate_alert_to_incident(alert=alert_same, rule=rule_a1, triggered_at=now)
    assert inc1_repeat is not None and inc1_repeat.id == inc1.id
    assert inc1_repeat.occurrence_count == 2

    # Alert active uniqueness is scoped to (organization, service, fingerprint);
    # resolve the active Alert while keeping inc1 ACTIVE before testing a second
    # environment with the same fingerprint.
    alert_same.status = Alert.Status.RESOLVED
    alert_same.resolved_at = now
    alert_same.save(update_fields=["status", "resolved_at", "updated_at"])

    # 2) Different environment (same org/service/rule/fingerprint) -> distinct Incident
    alert_diff_env = _mk_alert(org_a, svc_a1, prod_a1, rule_a1, fp_shared)
    inc_env = correlate_alert_to_incident(alert=alert_diff_env, rule=rule_a1, triggered_at=now)
    assert inc_env is not None and inc_env.id != inc1.id

    # Resolve the second active Alert while keeping inc_env ACTIVE before testing
    # a different rule on the same org/service/environment/fingerprint.
    alert_diff_env.status = Alert.Status.RESOLVED
    alert_diff_env.resolved_at = now
    alert_diff_env.save(update_fields=["status", "resolved_at", "updated_at"])

    # 3) Different rule / correlation key -> distinct Incident
    alert_diff_rule = _mk_alert(org_a, svc_a1, stg_a1, rule_a2, fp_shared)
    inc_rule = correlate_alert_to_incident(alert=alert_diff_rule, rule=rule_a2, triggered_at=now)
    assert inc_rule is not None and inc_rule.id not in {inc1.id, inc_env.id}

    # 4) Different service (allowed concurrently with same fingerprint) -> distinct Incident
    alert_diff_svc = _mk_alert(org_a, svc_a2, stg_a2, rule_svc2, fp_shared)
    inc_svc = correlate_alert_to_incident(alert=alert_diff_svc, rule=rule_svc2, triggered_at=now)
    assert inc_svc is not None and inc_svc.id not in {inc1.id, inc_env.id, inc_rule.id}

    # 5) Different tenant (same service name, rule name, fingerprint) -> isolated Incident
    alert_org_b = _mk_alert(org_b, svc_b1, stg_b1, rule_b1, fp_shared)
    inc_b = correlate_alert_to_incident(alert=alert_org_b, rule=rule_b1, triggered_at=now)
    assert inc_b is not None and inc_b.organization_id == org_b.id

    for inc_obj in (inc1, inc_env, inc_rule, inc_svc, inc_b):
        inc_obj.refresh_from_db()
        assert inc_obj.status in Incident.ACTIVE_STATUSES
    assert Incident.objects.filter(organization=org_a, status__in=Incident.ACTIVE_STATUSES).count() == 4
    assert Incident.objects.filter(organization=org_b, status__in=Incident.ACTIVE_STATUSES).count() == 1


@pytest.mark.django_db
def test_active_alert_uniqueness_constraint_rejects_duplicate_active_fp() -> None:
    """uniq_active_alert_correlation_fp rejects two simultaneously active Alerts on (org, service, fp)."""
    sync_permission_catalog()
    owner = _create_verified_user(email="uniq.alert@example.com")
    client = _auth_client(owner)
    org = _create_org_via_api(client, name="Unique Alert Org", slug="uniq-alert-org")
    svc, stg, prod, _, _, _, _ = _setup_service_with_envs(
        owner=owner,
        org=org,
        service_name="Edge API",
    )
    rule_1 = create_alert_rule(
        organization=org,
        actor=owner,
        service_id=svc.id,
        name="Unique Rule One",
        rule_type=AlertRule.RuleType.EVENT_MATCH,
        condition_config={"event_type": "uniq_evt_1"},
        severity=LogEvent.Severity.ERROR,
    )
    rule_2 = create_alert_rule(
        organization=org,
        actor=owner,
        service_id=svc.id,
        name="Unique Rule Two",
        rule_type=AlertRule.RuleType.EVENT_MATCH,
        condition_config={"event_type": "uniq_evt_2"},
        severity=LogEvent.Severity.ERROR,
    )
    now = timezone.now()
    fp = hashlib.sha256(b"active-uniq-fp").hexdigest()

    first_alert = Alert.objects.create(
        organization=org,
        service=svc,
        environment=stg,
        rule=rule_1,
        monitoring_module=CanonicalModule.SOFTWARE,
        title="First Active Alert",
        severity=LogEvent.Severity.ERROR,
        status=Alert.Status.OPEN,
        first_detected_at=now,
        last_detected_at=now,
        fingerprint=fp,
    )

    # Even with a different environment and rule, a second active Alert with the
    # same (organization, service, fingerprint) must violate uniq_active_alert_correlation_fp.
    with pytest.raises(IntegrityError, match="uniq_active_alert_correlation_fp"):
        with transaction.atomic():
            Alert.objects.create(
                organization=org,
                service=svc,
                environment=prod,
                rule=rule_2,
                monitoring_module=CanonicalModule.SOFTWARE,
                title="Duplicate Active Alert",
                severity=LogEvent.Severity.ERROR,
                status=Alert.Status.OPEN,
                first_detected_at=now,
                last_detected_at=now,
                fingerprint=fp,
            )

    # Resolving the first Alert allows a new active Alert with the same fingerprint.
    first_alert.status = Alert.Status.RESOLVED
    first_alert.resolved_at = now
    first_alert.save(update_fields=["status", "resolved_at", "updated_at"])
    second_alert = Alert.objects.create(
        organization=org,
        service=svc,
        environment=prod,
        rule=rule_2,
        monitoring_module=CanonicalModule.SOFTWARE,
        title="Sequential Active Alert",
        severity=LogEvent.Severity.ERROR,
        status=Alert.Status.OPEN,
        first_detected_at=now,
        last_detected_at=now,
        fingerprint=fp,
    )
    assert second_alert.status == Alert.Status.OPEN
    assert Alert.objects.filter(organization=org, service=svc, fingerprint=fp).count() == 2


@pytest.mark.django_db(transaction=True)
def test_alert_to_incident_correlation_concurrent_creation() -> None:
    """Concurrent correlation calls for the same correlation key yield exactly one active Incident."""
    sync_permission_catalog()
    owner = _create_verified_user(email="corr.conc@example.com")
    client = _auth_client(owner)
    org = _create_org_via_api(client, name="Corr Concurrent Org", slug="corr-conc-org")
    svc, stg, _, _, _, _, _ = _setup_service_with_envs(
        owner=owner,
        org=org,
        service_name="Concurrent API",
    )
    rule = create_alert_rule(
        organization=org,
        actor=owner,
        service_id=svc.id,
        environment_id=stg.id,
        name="Concurrent Corr Rule",
        rule_type=AlertRule.RuleType.EVENT_MATCH,
        condition_config={"event_type": "corr_conc_evt"},
        severity=LogEvent.Severity.ERROR,
    )
    now = timezone.now()
    fp = hashlib.sha256(b"concurrent-corr-fp").hexdigest()
    alert = Alert.objects.create(
        organization=org,
        service=svc,
        environment=stg,
        rule=rule,
        monitoring_module=CanonicalModule.SOFTWARE,
        title="Concurrent Correlation Alert",
        severity=LogEvent.Severity.ERROR,
        status=Alert.Status.OPEN,
        occurrence_count=1,
        first_detected_at=now,
        last_detected_at=now,
        fingerprint=fp,
    )

    def _run_corr(_: int) -> str:
        connections.close_all()
        try:
            with transaction.atomic():
                locked_alert = Alert.objects.select_for_update(of=("self",), no_key=True).get(pk=alert.id)
                locked_rule = AlertRule.objects.select_for_update(of=("self",), no_key=True).get(pk=rule.id)
                inc = correlate_alert_to_incident(
                    alert=locked_alert,
                    rule=locked_rule,
                    triggered_at=now,
                )
            return str(inc.id) if inc is not None else ""
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=4) as pool:
        incident_ids = list(pool.map(_run_corr, range(4)))

    non_empty = {iid for iid in incident_ids if iid}
    assert len(non_empty) == 1
    assert Incident.objects.filter(organization=org, service=svc, status__in=Incident.ACTIVE_STATUSES).count() == 1


# ---------------------------------------------------------------------------
# L7 Alert Intelligence, Correlation, Dedup & Incident Coordination Tests
# ---------------------------------------------------------------------------


@pytest.mark.django_db
def test_l7_alert_transition_history_preserved_on_reopen_and_resolve_never_closes_incident() -> None:
    from apps.alerts.intelligence import (
        create_incident_from_alert,
        get_alert_history_timeline,
    )
    from apps.alerts.models import AlertStateTransition
    from apps.alerts.services import acknowledge_alert, reopen_alert, resolve_alert

    owner = _create_verified_user(email="l7-owner@example.com")
    owner_client = _auth_client(owner)
    org = _create_org_via_api(owner_client, name="L7 Lifecycle", slug="l7-lifecycle")
    svc = create_service(organization=org, actor=owner, name="Payments", slug="payments")
    now = timezone.now()
    rule = AlertRule.objects.create(
        organization=org,
        service=svc,
        monitoring_module=CanonicalModule.SOFTWARE,
        name="High 5xx",
        rule_type=AlertRule.RuleType.EVENT_MATCH,
        condition_config={"severity_in": ["error", "critical"]},
        severity=LogEvent.Severity.ERROR,
        created_by=owner,
    )
    alert = Alert.objects.create(
        organization=org,
        service=svc,
        rule=rule,
        monitoring_module=CanonicalModule.SOFTWARE,
        title="Payments 5xx spike",
        severity=LogEvent.Severity.ERROR,
        status=Alert.Status.OPEN,
        fingerprint="a" * 64,
        first_detected_at=now - timedelta(minutes=20),
        last_detected_at=now,
    )

    incident, created = create_incident_from_alert(
        organization=org,
        actor=owner,
        alert_id=alert.id,
        title="Payments Outage",
        priority="P2",
    )
    assert created is True
    # Idempotency: calling again returns the same active incident without duplicating
    same_incident, created_again = create_incident_from_alert(
        organization=org,
        actor=owner,
        alert_id=alert.id,
    )
    assert created_again is False
    assert same_incident.id == incident.id

    acknowledge_alert(organization=org, actor=owner, alert_id=alert.id)
    resolve_alert(organization=org, actor=owner, alert_id=alert.id)
    incident.refresh_from_db()
    assert incident.status == Incident.Status.OPEN  # NEVER auto-resolved!

    reopen_alert(organization=org, actor=owner, alert_id=alert.id)
    actions = list(
        AlertStateTransition.objects.filter(organization=org, alert=alert)
        .order_by("occurred_at")
        .values_list("action", flat=True)
    )
    assert AlertStateTransition.Action.INCIDENT_CREATED in actions
    assert AlertStateTransition.Action.ACKNOWLEDGED in actions
    assert AlertStateTransition.Action.RESOLVED in actions
    assert AlertStateTransition.Action.REOPENED in actions

    timeline = get_alert_history_timeline(organization=org, actor=owner, alert_id=alert.id)
    assert timeline["escalation"]["on_demand_calculated"] is True
    assert timeline["escalation"]["external_notification_delivered"] is False


@pytest.mark.django_db
def test_l7_correlation_never_confirms_from_title_only_and_dedup_fp_requires_rationale() -> None:
    from django.core.exceptions import ValidationError as DjangoValidationError

    from apps.alerts.intelligence import (
        compute_alert_correlation_signals,
        record_duplicate_or_fp_decision,
    )
    from apps.alerts.models import AlertDuplicateLink, AlertGroupMembership

    owner = _create_verified_user(email="l7-corr-owner@example.com")
    owner_client = _auth_client(owner)
    org = _create_org_via_api(owner_client, name="L7 Corr", slug="l7-corr")
    svc_a = create_service(organization=org, actor=owner, name="Checkout", slug="checkout")
    svc_b = create_service(organization=org, actor=owner, name="Billing", slug="billing")
    now = timezone.now()
    rule_a = AlertRule.objects.create(
        organization=org,
        service=svc_a,
        monitoring_module=CanonicalModule.SOFTWARE,
        name="Latency rule A",
        rule_type=AlertRule.RuleType.EVENT_MATCH,
        condition_config={"severity_in": ["error"]},
        severity=LogEvent.Severity.ERROR,
        created_by=owner,
    )
    rule_b = AlertRule.objects.create(
        organization=org,
        service=svc_b,
        monitoring_module=CanonicalModule.INFRASTRUCTURE,
        name="Latency rule B",
        rule_type=AlertRule.RuleType.EVENT_MATCH,
        condition_config={"severity_in": ["error"]},
        severity=LogEvent.Severity.ERROR,
        created_by=owner,
    )
    alert_a = Alert.objects.create(
        organization=org,
        service=svc_a,
        rule=rule_a,
        monitoring_module=CanonicalModule.SOFTWARE,
        title="Database timeout spike",
        description="Identical description text",
        severity=LogEvent.Severity.ERROR,
        status=Alert.Status.OPEN,
        fingerprint="b" * 64,
        first_detected_at=now,
        last_detected_at=now,
    )
    alert_b = Alert.objects.create(
        organization=org,
        service=svc_b,
        rule=rule_b,
        monitoring_module=CanonicalModule.INFRASTRUCTURE,
        title="Database timeout spike",
        description="Identical description text",
        severity=LogEvent.Severity.ERROR,
        status=Alert.Status.OPEN,
        fingerprint="c" * 64,
        first_detected_at=now,
        last_detected_at=now,
    )

    corr = compute_alert_correlation_signals(alert_a, alert_b)
    assert corr["classification"] != AlertGroupMembership.RelationshipClassification.CONFIRMED_RELATIONSHIP

    # Model invariant: false positive cannot be auto-confirmed
    fp_link = AlertDuplicateLink(
        organization=org,
        source_alert=alert_a,
        target_alert=alert_b,
        classification=AlertDuplicateLink.Classification.POTENTIAL_DUPLICATE,
        origin=AlertDuplicateLink.Origin.SYSTEM_PROPOSED,
        is_false_positive_confirmed=True,
        operator_note="Trying automatic FP",
    )
    with pytest.raises(DjangoValidationError):
        fp_link.full_clean()

    # Valid explicit operator confirmation preserves both Alert records
    saved = record_duplicate_or_fp_decision(
        organization=org,
        actor=owner,
        source_alert_id=alert_a.id,
        target_alert_id=alert_b.id,
        classification=AlertDuplicateLink.Classification.RELATED_DISTINCT,
        is_false_positive_confirmed=True,
        operator_note="Verified synthetic canary probe noise.",
    )
    assert saved.is_false_positive_confirmed is True
    assert Alert.objects.filter(id__in=[alert_a.id, alert_b.id]).count() == 2


@pytest.mark.django_db
def test_l7_dashboard_zero_denominators_and_on_demand_overdue_escalation() -> None:
    from apps.alerts.intelligence import get_alert_intelligence_dashboard

    owner = _create_verified_user(email="l7-dash-owner@example.com")
    owner_client = _auth_client(owner)
    org = _create_org_via_api(owner_client, name="L7 Dash", slug="l7-dash")

    empty = get_alert_intelligence_dashboard(organization=org, actor=owner, window_days=30)
    assert empty["summary"]["total_alerts"] == 0
    assert empty["summary"]["alert_to_incident_conversion_rate"] is None
    assert empty["summary"]["mean_ack_seconds"] is None
    assert empty["summary"]["median_resolution_seconds"] is None
    assert empty["on_demand_calculated"] is True
    assert empty["external_notification_delivered"] is False

    svc = create_service(organization=org, actor=owner, name="Auth", slug="auth")
    rule = AlertRule.objects.create(
        organization=org,
        service=svc,
        monitoring_module=CanonicalModule.SOFTWARE,
        name="Critical auth errors",
        rule_type=AlertRule.RuleType.EVENT_MATCH,
        condition_config={"severity_in": ["critical"]},
        severity=LogEvent.Severity.CRITICAL,
        created_by=owner,
    )
    Alert.objects.create(
        organization=org,
        service=svc,
        rule=rule,
        monitoring_module=CanonicalModule.SOFTWARE,
        title="Auth outage",
        severity=LogEvent.Severity.CRITICAL,
        status=Alert.Status.OPEN,
        fingerprint="d" * 64,
        first_detected_at=timezone.now() - timedelta(minutes=45),
        last_detected_at=timezone.now() - timedelta(minutes=2),
    )

    populated = get_alert_intelligence_dashboard(organization=org, actor=owner, window_days=30)
    assert populated["summary"]["overdue_ack_count"] == 1
    assert populated["overdue_alerts"][0]["escalation"]["is_ack_overdue"] is True
    assert populated["overdue_alerts"][0]["escalation"]["external_notification_delivered"] is False

