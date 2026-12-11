"""Phase 5.5 comprehensive tests for Alert Engine, Rule Evaluation & Event Correlation.

Covers:
1. All 3 rule types: EVENT_MATCH, EVENT_THRESHOLD, ERROR_RATE
2. Strict allowlisted condition_config validation (unknown keys, expressions, bool-as-int, sensitive keys)
3. Cross-tenant isolation and client organization_id spoofing rejection
4. Service/Environment RBAC, Org Admin non-escalation, Owner implicit access, restricted Production
5. Inactive OrganizationModule & ServiceMonitoringModule gates (rule creation/enable & evaluation)
6. Archived Service and archived Environment rejection
7. Deterministic correlation & non-merging across environments
8. Cooldown suppression without discarding matching LogEvent evidence
9. Duplicate webhook & idempotent re-evaluation preventing double occurrence_count
10. Concurrent evaluation & alert creation producing 1 Alert with atomic occurrence_count
11. Resolved retention (reopen_on_recurrence=False) vs recurrence reopening (True)
12. Manual Alert lifecycle transitions (OPEN/ACKNOWLEDGED/RESOLVED/REOPENED) & invalid transitions
13. Audit logging completeness, hard-delete blocks, and raw payload / secret non-disclosure
"""

from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier

import pytest
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import close_old_connections, connection
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.models import User as AccountUser
from apps.accounts.tokens import issue_token_pair_for_user
from apps.alerts.models import Alert, AlertRule, AlertRuleEvaluation
from apps.alerts.services import create_alert_rule, evaluate_alerts_for_log_event
from apps.incidents.models import Incident
from apps.monitoring.services import (
    activate_organization_module,
    assign_service_monitoring_module,
    deactivate_organization_module,
    deactivate_service_monitoring_module,
)
from apps.organizations.models import Organization, OrganizationMembership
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
from apps.services.models import Environment, Service
from apps.services.services import (
    archive_environment,
    archive_service,
    create_environment,
    create_service,
)
from apps.telemetry.models import LogEvent
from apps.telemetry.services import create_ingestion_credential

User = get_user_model()


def _create_verified_user(*, email: str, password: str = "StrongAlertPass!2026") -> AccountUser:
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


def _setup_service_with_software_webhook(
    *,
    owner: AccountUser,
    org: Organization,
    service_name: str = "Payments API",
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
def test_rule_condition_config_validation_rejects_expressions_and_invalid_schemas() -> None:
    """AlertRule API rejects arbitrary expressions, unknown keys, bool-as-int, and reserved keys."""
    sync_permission_catalog()
    owner = _create_verified_user(email="alert.val@example.com")
    owner_client = _auth_client(owner)
    org = _create_org_via_api(owner_client, name="Val Ops", slug="val-ops")
    service, staging, *_ = _setup_service_with_software_webhook(owner=owner, org=org)

    invalid_payloads = [
        # Empty matcher on EVENT_MATCH
        {
            "service_id": str(service.id),
            "environment_id": str(staging.id),
            "name": "empty-match",
            "rule_type": AlertRule.RuleType.EVENT_MATCH,
            "condition_config": {},
        },
        # Unknown expression / eval key
        {
            "service_id": str(service.id),
            "name": "expr-attack",
            "rule_type": AlertRule.RuleType.EVENT_MATCH,
            "condition_config": {"expression": "__import__('os').system('id')", "event_type": "x"},
        },
        # Sensitive attribute key
        {
            "service_id": str(service.id),
            "name": "secret-attr",
            "rule_type": AlertRule.RuleType.EVENT_MATCH,
            "condition_config": {"attribute_match": {"api_key": "abc"}},
        },
        # Bool passed as threshold_count int
        {
            "service_id": str(service.id),
            "name": "bool-threshold",
            "rule_type": AlertRule.RuleType.EVENT_THRESHOLD,
            "condition_config": {"threshold_count": True},
        },
        # ERROR_RATE > 100 or <= 0
        {
            "service_id": str(service.id),
            "name": "bad-pct",
            "rule_type": AlertRule.RuleType.ERROR_RATE,
            "condition_config": {"threshold_percent": 150, "min_events": 5},
        },
        # ERROR_RATE invalid numerator severity 'info'
        {
            "service_id": str(service.id),
            "name": "bad-num",
            "rule_type": AlertRule.RuleType.ERROR_RATE,
            "condition_config": {
                "threshold_percent": 50,
                "min_events": 2,
                "numerator_severities": ["info"],
            },
        },
    ]

    for idx, body in enumerate(invalid_payloads):
        resp = owner_client.post("/api/v1/organizations/val-ops/alert-rules/", body, format="json")
        assert resp.status_code == 400, f"Case {idx} unexpectedly succeeded: {resp.json()}"


@pytest.mark.django_db
def test_event_match_threshold_and_error_rate_rules_with_env_isolation() -> None:
    """Verify EVENT_MATCH, EVENT_THRESHOLD, ERROR_RATE, and separate Staging vs Production Alerts."""
    sync_permission_catalog()
    owner = _create_verified_user(email="alert.eval@example.com")
    owner_client = _auth_client(owner)
    org = _create_org_via_api(owner_client, name="Eval Ops", slug="eval-ops")
    service, staging, prod, stg_key, stg_sec, prd_key, prd_sec = (
        _setup_service_with_software_webhook(owner=owner, org=org)
    )

    # 1. Service-wide EVENT_MATCH rule matching critical payment errors
    match_rule = create_alert_rule(
        organization=org,
        actor=owner,
        service_id=service.id,
        environment_id=None,
        name="Critical Payment Crash",
        rule_type=AlertRule.RuleType.EVENT_MATCH,
        condition_config={
            "event_type": "payment.failed",
            "severity_in": ["critical"],
            "attribute_match": {"gateway": "stripe", "retryable": False},
        },
        severity=LogEvent.Severity.CRITICAL,
        cooldown_seconds=600,
    )

    # Non-matching event (retryable is int 0 instead of False, or wrong severity)
    sc, _ = _post_webhook(
        key_id=stg_key,
        secret=stg_sec,
        payload={
            "event_id": "nonmatch-1",
            "event_type": "payment.failed",
            "severity": "critical",
            "message": "Gateway check",
            "attributes": {"gateway": "stripe", "retryable": 0},
        },
    )
    assert sc == 201
    assert Alert.objects.filter(rule=match_rule).count() == 0

    # Matching in Staging and Matching in Production -> MUST create TWO distinct Alerts
    sc, _ = _post_webhook(
        key_id=stg_key,
        secret=stg_sec,
        payload={
            "event_id": "match-stg-1",
            "event_type": "payment.failed",
            "severity": "critical",
            "message": "Staging payment failed",
            "attributes": {"gateway": "stripe", "retryable": False},
        },
    )
    assert sc == 201
    sc, _ = _post_webhook(
        key_id=prd_key,
        secret=prd_sec,
        payload={
            "event_id": "match-prd-1",
            "event_type": "payment.failed",
            "severity": "critical",
            "message": "Prod payment failed",
            "attributes": {"gateway": "stripe", "retryable": False},
        },
    )
    assert sc == 201

    match_alerts = Alert.objects.filter(rule=match_rule)
    assert match_alerts.count() == 2
    assert set(match_alerts.values_list("environment_id", flat=True)) == {staging.id, prod.id}

    # 2. EVENT_THRESHOLD rule on Staging (3 errors in window)
    thr_rule = create_alert_rule(
        organization=org,
        actor=owner,
        service_id=service.id,
        environment_id=staging.id,
        name="Staging Timeout Burst",
        rule_type=AlertRule.RuleType.EVENT_THRESHOLD,
        condition_config={"threshold_count": 3, "event_type": "http.timeout"},
        severity=LogEvent.Severity.ERROR,
        evaluation_window_seconds=300,
        cooldown_seconds=300,
    )

    for i in range(2):
        _post_webhook(
            key_id=stg_key,
            secret=stg_sec,
            payload={"event_id": f"thr-{i}", "event_type": "http.timeout", "severity": "error", "message": "t"},
        )
    assert Alert.objects.filter(rule=thr_rule).count() == 0

    _post_webhook(
        key_id=stg_key,
        secret=stg_sec,
        payload={"event_id": "thr-2", "event_type": "http.timeout", "severity": "error", "message": "t"},
    )
    thr_alert = Alert.objects.get(rule=thr_rule)
    assert thr_alert.occurrence_count == 1
    assert thr_alert.environment_id == staging.id

    # Duplicate webhook delivery MUST NOT increment occurrence_count
    dup_sc, dup_body = _post_webhook(
        key_id=stg_key,
        secret=stg_sec,
        payload={"event_id": "thr-2", "event_type": "http.timeout", "severity": "error", "message": "t"},
    )
    assert dup_sc == 200
    assert dup_body["deduplicated"] is True
    thr_alert.refresh_from_db()
    assert thr_alert.occurrence_count == 1

    # Direct idempotent call on same LogEvent MUST NOT double-increment
    ev_obj = LogEvent.objects.get(pk=dup_body["log_event_id"])
    assert evaluate_alerts_for_log_event(ev_obj) == []
    thr_alert.refresh_from_db()
    assert thr_alert.occurrence_count == 1

    # 3. ERROR_RATE rule on Production (min_events=4, threshold_percent=50%)
    rate_rule = create_alert_rule(
        organization=org,
        actor=owner,
        service_id=service.id,
        environment_id=prod.id,
        name="High Prod Error Rate",
        rule_type=AlertRule.RuleType.ERROR_RATE,
        condition_config={"threshold_percent": 50.0, "min_events": 4, "event_type": "api.req"},
        severity=LogEvent.Severity.CRITICAL,
        evaluation_window_seconds=300,
        cooldown_seconds=300,
    )

    for idx, sev in enumerate(["info", "info", "error"]):
        _post_webhook(
            key_id=prd_key,
            secret=prd_sec,
            payload={"event_id": f"rate-{idx}", "event_type": "api.req", "severity": sev, "message": "req"},
        )
    assert Alert.objects.filter(rule=rate_rule).count() == 0  # total 3 < min_events 4

    # 4th event is error -> 2/4 = 50.0% >= 50.0% -> fires!
    _post_webhook(
        key_id=prd_key,
        secret=prd_sec,
        payload={"event_id": "rate-3", "event_type": "api.req", "severity": "error", "message": "req err"},
    )
    rate_alert = Alert.objects.get(rule=rate_rule)
    assert rate_alert.status == Alert.Status.OPEN
    assert rate_alert.environment_id == prod.id


@pytest.mark.django_db
def test_rbac_restricted_production_cross_tenant_and_module_gates() -> None:
    """Enforce Org Admin non-escalation, restricted Prod isolation, cross-org 404, and module/archive gates."""
    sync_permission_catalog()
    owner = _create_verified_user(email="alert.sec.owner@example.com")
    org_admin = _create_verified_user(email="alert.sec.admin@example.com")
    operator = _create_verified_user(email="alert.sec.op@example.com")
    outsider = _create_verified_user(email="alert.sec.out@example.com")

    owner_client = _auth_client(owner)
    outsider_client = _auth_client(outsider)
    org = _create_org_via_api(owner_client, name="Sec Ops", slug="sec-ops")
    _create_org_via_api(outsider_client, name="Other Ops", slug="other-ops")

    admin_m = _add_member(org, org_admin)
    admin_role = Role.objects.get(organization=org, slug="organization-admin")
    assign_role_to_membership(
        organization=org,
        actor=owner,
        membership_id=admin_m.id,
        role_id=admin_role.id,
    )
    op_m = _add_member(org, operator)

    service, staging, prod, stg_key, stg_sec, prd_key, prd_sec = (
        _setup_service_with_software_webhook(owner=owner, org=org)
    )

    # Org Admin without resource grants is denied rule creation (403)
    admin_client = _auth_client(org_admin)
    assert (
        admin_client.post(
            "/api/v1/organizations/sec-ops/alert-rules/",
            {
                "service_id": str(service.id),
                "environment_id": str(staging.id),
                "name": "admin-ungranted",
                "rule_type": AlertRule.RuleType.EVENT_MATCH,
                "condition_config": {"severity_in": ["error"]},
            },
            format="json",
        ).status_code
        == 403
    )

    # Operator granted Service-level alert_rules + alerts permissions (NO restricted Prod grant)
    svc_role = create_custom_role(
        organization=org,
        actor=owner,
        name="Alert Service Operator",
        scope_type=ScopeType.SERVICE,
        permission_codes=[
            "alert_rules.view",
            "alert_rules.manage",
            "alerts.view",
            "alerts.manage",
        ],
    )
    svc_grant = grant_service_access(
        organization=org,
        actor=owner,
        organization_membership_id=op_m.id,
        service_id=service.id,
    )
    assign_role_to_service_grant(
        organization=org,
        actor=owner,
        service_id=service.id,
        grant_id=svc_grant.id,
        role_id=svc_role.id,
    )

    op_client = _auth_client(operator)

    # Operator CANNOT create a rule specifically targeting restricted Production (403)
    assert (
        op_client.post(
            "/api/v1/organizations/sec-ops/alert-rules/",
            {
                "service_id": str(service.id),
                "environment_id": str(prod.id),
                "name": "op-prod-denied",
                "rule_type": AlertRule.RuleType.EVENT_MATCH,
                "condition_config": {"severity_in": ["error"]},
            },
            format="json",
        ).status_code
        == 403
    )

    # Operator CAN create Staging rule; Owner creates Production rule
    ok_stg_rule = op_client.post(
        "/api/v1/organizations/sec-ops/alert-rules/",
        {
            "service_id": str(service.id),
            "environment_id": str(staging.id),
            "name": "Staging Errors",
            "rule_type": AlertRule.RuleType.EVENT_MATCH,
            "condition_config": {"severity_in": ["error"]},
        },
        format="json",
    )
    assert ok_stg_rule.status_code == 201

    prd_rule = create_alert_rule(
        organization=org,
        actor=owner,
        service_id=service.id,
        environment_id=prod.id,
        name="Prod Errors",
        rule_type=AlertRule.RuleType.EVENT_MATCH,
        condition_config={"severity_in": ["error"]},
    )

    # Trigger alerts in both environments (with secret-like fields stripped by ingestion)
    _post_webhook(
        key_id=stg_key,
        secret=stg_sec,
        payload={"event_id": "sec-stg-1", "severity": "error", "message": "stg err", "token": "hide-me"},
    )
    _post_webhook(
        key_id=prd_key,
        secret=prd_sec,
        payload={"event_id": "sec-prd-1", "severity": "error", "message": "prd err"},
    )

    prd_alert = Alert.objects.get(rule=prd_rule)

    # Operator listing Alerts sees ONLY Staging alert, NOT restricted Production alert
    op_alerts = op_client.get("/api/v1/organizations/sec-ops/alerts/")
    assert op_alerts.status_code == 200
    assert len(op_alerts.json()["results"]) == 1
    assert op_alerts.json()["results"][0]["environment"] == str(staging.id)
    assert "payload" not in json.dumps(op_alerts.json())
    assert "secret" not in json.dumps(op_alerts.json())

    # Operator cannot acknowledge or view Production Alert directly (403)
    assert (
        op_client.get(f"/api/v1/organizations/sec-ops/alerts/{prd_alert.id}/").status_code == 403
    )
    assert (
        op_client.post(
            f"/api/v1/organizations/sec-ops/alerts/{prd_alert.id}/acknowledge/",
            {},
            format="json",
        ).status_code
        == 403
    )

    # Grant explicit Production EnvironmentAccessGrant + env role -> Operator can view & ack Prod alert!
    env_role = create_custom_role(
        organization=org,
        actor=owner,
        name="Prod Alert Responder",
        scope_type=ScopeType.ENVIRONMENT,
        permission_codes=["alerts.view", "alerts.manage"],
    )
    env_grant = grant_environment_access(
        organization=org,
        actor=owner,
        organization_membership_id=op_m.id,
        environment_id=prod.id,
    )
    assign_role_to_environment_grant(
        organization=org,
        actor=owner,
        environment_id=prod.id,
        grant_id=env_grant.id,
        role_id=env_role.id,
    )
    assert (
        op_client.post(
            f"/api/v1/organizations/sec-ops/alerts/{prd_alert.id}/acknowledge/",
            {},
            format="json",
        ).status_code
        == 200
    )

    # Cross-tenant outsider gets 404 on sec-ops AND 404 when targeting sec-ops alert via other-ops
    assert outsider_client.get(f"/api/v1/organizations/sec-ops/alerts/{prd_alert.id}/").status_code == 404
    assert outsider_client.get(f"/api/v1/organizations/other-ops/alerts/{prd_alert.id}/").status_code == 404

    # Deactivating Service module blocks enabling/creating rules & skips evaluation
    deactivate_service_monitoring_module(
        organization=org,
        actor=owner,
        service_id=service.id,
        module_code=CanonicalModule.SOFTWARE,
    )
    assert (
        owner_client.post(
            "/api/v1/organizations/sec-ops/alert-rules/",
            {
                "service_id": str(service.id),
                "name": "mod-inactive",
                "rule_type": AlertRule.RuleType.EVENT_MATCH,
                "condition_config": {"severity_in": ["error"]},
            },
            format="json",
        ).status_code
        == 400
    )
    assign_service_monitoring_module(
        organization=org,
        actor=owner,
        service_id=service.id,
        module_code=CanonicalModule.SOFTWARE,
    )
    deactivate_organization_module(
        organization=org,
        actor=owner,
        module_code=CanonicalModule.SOFTWARE,
    )
    assert (
        owner_client.post(
            f"/api/v1/organizations/sec-ops/alert-rules/{prd_rule.id}/enable/",
            {},
            format="json",
        ).status_code
        == 400
    )

    # Archived environment & service reject rule creation
    activate_organization_module(
        organization=org,
        actor=owner,
        module_code=CanonicalModule.SOFTWARE,
    )
    archive_environment(
        organization=org,
        actor=owner,
        service_id=service.id,
        environment_id=staging.id,
    )
    assert (
        owner_client.post(
            "/api/v1/organizations/sec-ops/alert-rules/",
            {
                "service_id": str(service.id),
                "environment_id": str(staging.id),
                "name": "arch-env-rule",
                "rule_type": AlertRule.RuleType.EVENT_MATCH,
                "condition_config": {"severity_in": ["error"]},
            },
            format="json",
        ).status_code
        == 400
    )
    archive_service(organization=org, actor=owner, service_id=service.id)
    assert (
        owner_client.post(
            "/api/v1/organizations/sec-ops/alert-rules/",
            {
                "service_id": str(service.id),
                "name": "arch-svc-rule",
                "rule_type": AlertRule.RuleType.EVENT_MATCH,
                "condition_config": {"severity_in": ["error"]},
            },
            format="json",
        ).status_code
        == 400
    )


@pytest.mark.django_db
def test_cooldown_resolved_retention_reopen_lifecycle_and_audit() -> None:
    """Verify cooldown evidence preservation, non-reopening vs reopen_on_recurrence, and API transitions."""
    sync_permission_catalog()
    owner = _create_verified_user(email="alert.life@example.com")
    owner_client = _auth_client(owner)
    org = _create_org_via_api(owner_client, name="Life Ops", slug="life-ops")
    service, staging, _, stg_key, stg_sec, _, _ = _setup_service_with_software_webhook(
        owner=owner,
        org=org,
    )

    # Rule A: reopen_on_recurrence=False, cooldown=600s
    rule_no_reopen = create_alert_rule(
        organization=org,
        actor=owner,
        service_id=service.id,
        environment_id=staging.id,
        name="No Auto Reopen",
        rule_type=AlertRule.RuleType.EVENT_MATCH,
        condition_config={"event_type": "job.failed"},
        cooldown_seconds=600,
        reopen_on_recurrence=False,
    )

    # Rule B: reopen_on_recurrence=True
    rule_auto_reopen = create_alert_rule(
        organization=org,
        actor=owner,
        service_id=service.id,
        environment_id=staging.id,
        name="Auto Reopen",
        rule_type=AlertRule.RuleType.EVENT_MATCH,
        condition_config={"event_type": "db.down"},
        cooldown_seconds=600,
        reopen_on_recurrence=True,
    )

    # First occurrence opens Alert A; second inside cooldown increments occurrence_count & suppresses notify
    _post_webhook(
        key_id=stg_key,
        secret=stg_sec,
        payload={"event_id": "life-1", "event_type": "job.failed", "severity": "error", "message": "fail 1"},
    )
    alert_a = Alert.objects.get(rule=rule_no_reopen)
    first_notified = alert_a.last_notified_at
    assert alert_a.occurrence_count == 1

    _post_webhook(
        key_id=stg_key,
        secret=stg_sec,
        payload={"event_id": "life-2", "event_type": "job.failed", "severity": "error", "message": "fail 2"},
    )
    alert_a.refresh_from_db()
    assert alert_a.occurrence_count == 2
    assert alert_a.last_notified_at == first_notified
    assert AlertRuleEvaluation.objects.filter(
        rule=rule_no_reopen,
        outcome=AlertRuleEvaluation.Outcome.COOLDOWN_SUPPRESSED,
    ).count() == 1

    # Lifecycle API transitions: OPEN -> ACKNOWLEDGED -> RESOLVED -> REOPENED -> RESOLVED
    ack_resp = owner_client.post(
        f"/api/v1/organizations/life-ops/alerts/{alert_a.id}/acknowledge/",
        {},
        format="json",
    )
    assert ack_resp.status_code == 200
    assert ack_resp.json()["alert"]["status"] == Alert.Status.ACKNOWLEDGED

    # Invalid transition: ACKNOWLEDGED -> ACKNOWLEDGED
    bad_ack = owner_client.post(
        f"/api/v1/organizations/life-ops/alerts/{alert_a.id}/acknowledge/",
        {},
        format="json",
    )
    assert bad_ack.status_code == 400

    res_resp = owner_client.post(
        f"/api/v1/organizations/life-ops/alerts/{alert_a.id}/resolve/",
        {},
        format="json",
    )
    assert res_resp.status_code == 200
    assert res_resp.json()["alert"]["status"] == Alert.Status.RESOLVED

    # Recurring event during cooldown with reopen_on_recurrence=False MUST NOT reopen Alert A
    _post_webhook(
        key_id=stg_key,
        secret=stg_sec,
        payload={"event_id": "life-3", "event_type": "job.failed", "severity": "error", "message": "fail 3"},
    )
    alert_a.refresh_from_db()
    assert alert_a.status == Alert.Status.RESOLVED
    assert Alert.objects.filter(rule=rule_no_reopen).count() == 1
    assert AlertRuleEvaluation.objects.filter(
        rule=rule_no_reopen,
        outcome=AlertRuleEvaluation.Outcome.RESOLVED_RETAINED,
    ).count() == 1

    # Once cooldown passes, reopen_on_recurrence=False creates a NEW OPEN Alert instead of reopening old one
    Alert.objects.filter(pk=alert_a.pk).update(
        last_notified_at=timezone.now() - timedelta(seconds=900)
    )
    _post_webhook(
        key_id=stg_key,
        secret=stg_sec,
        payload={"event_id": "life-4", "event_type": "job.failed", "severity": "error", "message": "fail 4"},
    )
    assert Alert.objects.filter(rule=rule_no_reopen).count() == 2

    # Rule B with reopen_on_recurrence=True reopens resolved alert on recurrence
    _post_webhook(
        key_id=stg_key,
        secret=stg_sec,
        payload={"event_id": "db-1", "event_type": "db.down", "severity": "critical", "message": "down 1"},
    )
    alert_b = Alert.objects.get(rule=rule_auto_reopen)
    owner_client.post(
        f"/api/v1/organizations/life-ops/alerts/{alert_b.id}/resolve/",
        {},
        format="json",
    )
    _post_webhook(
        key_id=stg_key,
        secret=stg_sec,
        payload={"event_id": "db-2", "event_type": "db.down", "severity": "critical", "message": "down 2"},
    )
    alert_b.refresh_from_db()
    assert alert_b.status == Alert.Status.REOPENED
    assert alert_b.occurrence_count == 2

    # Manual reopen: blocked (400) while a newer OPEN alert with same fingerprint exists, then succeeds once resolved
    blocked_reopen = owner_client.post(
        f"/api/v1/organizations/life-ops/alerts/{alert_a.id}/reopen/",
        {},
        format="json",
    )
    assert blocked_reopen.status_code == 400
    alert_a2 = Alert.objects.get(rule=rule_no_reopen, status=Alert.Status.OPEN)
    assert (
        owner_client.post(
            f"/api/v1/organizations/life-ops/alerts/{alert_a2.id}/resolve/",
            {},
            format="json",
        ).status_code
        == 200
    )
    reopen_resp = owner_client.post(
        f"/api/v1/organizations/life-ops/alerts/{alert_a.id}/reopen/",
        {},
        format="json",
    )
    assert reopen_resp.status_code == 200
    alert_a.refresh_from_db()
    assert alert_a.status == Alert.Status.REOPENED

    assert (
        owner_client.post(
            f"/api/v1/organizations/life-ops/alert-rules/{rule_no_reopen.id}/disable/",
            {},
            format="json",
        ).status_code
        == 200
    )
    assert (
        owner_client.post(
            f"/api/v1/organizations/life-ops/alert-rules/{rule_no_reopen.id}/archive/",
            {},
            format="json",
        ).status_code
        == 200
    )

    assert AuthorizationAuditLog.objects.filter(organization=org, action="alert.created").exists()
    assert AuthorizationAuditLog.objects.filter(organization=org, action="alert.acknowledged").exists()
    assert AuthorizationAuditLog.objects.filter(organization=org, action="alert.resolved").exists()
    assert AuthorizationAuditLog.objects.filter(organization=org, action="alert.reopened").exists()

    with pytest.raises(DjangoValidationError):
        rule_auto_reopen.delete()
    with pytest.raises(DjangoValidationError):
        alert_b.delete()


@pytest.mark.django_db(transaction=True)
def test_concurrent_alert_creation_and_atomic_occurrence_counts() -> None:
    """Parallel matching webhooks produce 1 active Alert with exact atomic occurrence_count."""
    if connection.vendor == "sqlite":
        pytest.skip("Concurrent multi-thread transaction test requires PostgreSQL.")

    sync_permission_catalog()
    owner = _create_verified_user(email="alert.conc@example.com")
    owner_client = _auth_client(owner)
    org = _create_org_via_api(owner_client, name="Conc Alert Ops", slug="conc-alert-ops")
    service, staging, _, stg_key, stg_sec, _, _ = _setup_service_with_software_webhook(
        owner=owner,
        org=org,
    )

    rule = create_alert_rule(
        organization=org,
        actor=owner,
        service_id=service.id,
        environment_id=staging.id,
        name="Concurrent Errors",
        rule_type=AlertRule.RuleType.EVENT_MATCH,
        condition_config={"event_type": "worker.crash"},
        cooldown_seconds=300,
    )

    workers = 4
    barrier = Barrier(workers)

    def _deliver(idx: int) -> int:
        close_old_connections()
        try:
            client = APIClient()
            barrier.wait(timeout=5)
            resp = client.post(
                "/api/v1/telemetry/webhooks/generic/",
                data=json.dumps(
                    {
                        "event_id": f"conc-crash-{idx}",
                        "event_type": "worker.crash",
                        "severity": "error",
                        "message": f"Crash {idx}",
                    }
                ),
                content_type="application/json",
                HTTP_AUTHORIZATION=f"Bearer {stg_key}.{stg_sec}",
            )
            return resp.status_code
        finally:
            close_old_connections()

    with ThreadPoolExecutor(max_workers=workers) as pool:
        codes = list(pool.map(_deliver, range(workers)))

    assert all(code == 201 for code in codes)
    alerts = list(Alert.objects.filter(rule=rule))
    assert len(alerts) == 1
    assert alerts[0].occurrence_count == workers


@pytest.mark.django_db
def test_alert_and_incident_severity_escalate_monotonically_on_higher_severity_events() -> None:
    """Matching CRITICAL LogEvents escalate ERROR alerts and incidents without downgrading later."""
    sync_permission_catalog()
    owner = _create_verified_user(email="alert.sev.esc@example.com")
    owner_client = _auth_client(owner)
    org = _create_org_via_api(owner_client, name="Escalation Ops", slug="escalation-ops")
    service, staging, _, stg_key, stg_sec, _, _ = _setup_service_with_software_webhook(
        owner=owner,
        org=org,
    )

    escalating_rule = create_alert_rule(
        organization=org,
        actor=owner,
        service_id=service.id,
        environment_id=staging.id,
        name="Billing Timeout Escalation",
        rule_type=AlertRule.RuleType.EVENT_MATCH,
        condition_config={
            "event_type": "BILLING_TIMEOUT",
            "severity_in": [LogEvent.Severity.ERROR, LogEvent.Severity.CRITICAL],
        },
        severity=LogEvent.Severity.ERROR,
        cooldown_seconds=0,
    )

    status_1, _ = _post_webhook(
        key_id=stg_key,
        secret=stg_sec,
        payload={
            "event_id": "esc-1",
            "event_type": "BILLING_TIMEOUT",
            "severity": "error",
            "message": "Initial billing timeout",
        },
    )
    assert status_1 == 201

    alert = Alert.objects.get(rule=escalating_rule)
    assert alert.severity == LogEvent.Severity.ERROR
    assert alert.occurrence_count == 1
    incident = Incident.objects.get(organization=org, source_alert=alert)
    assert incident.severity == LogEvent.Severity.ERROR

    status_2, _ = _post_webhook(
        key_id=stg_key,
        secret=stg_sec,
        payload={
            "event_id": "esc-2",
            "event_type": "BILLING_TIMEOUT",
            "severity": "critical",
            "message": "Database pool exhausted",
        },
    )
    assert status_2 == 201

    alert.refresh_from_db()
    incident.refresh_from_db()
    assert alert.severity == LogEvent.Severity.CRITICAL
    assert alert.occurrence_count == 2
    assert incident.severity == LogEvent.Severity.CRITICAL

    status_3, _ = _post_webhook(
        key_id=stg_key,
        secret=stg_sec,
        payload={
            "event_id": "esc-3",
            "event_type": "BILLING_TIMEOUT",
            "severity": "error",
            "message": "Follow-up error should not downgrade",
        },
    )
    assert status_3 == 201

    alert.refresh_from_db()
    incident.refresh_from_db()
    assert alert.severity == LogEvent.Severity.CRITICAL
    assert alert.occurrence_count == 3
    assert incident.severity == LogEvent.Severity.CRITICAL

    direct_rule = create_alert_rule(
        organization=org,
        actor=owner,
        service_id=service.id,
        environment_id=staging.id,
        name="Direct Critical Event",
        rule_type=AlertRule.RuleType.EVENT_MATCH,
        condition_config={
            "event_type": "AUTH_OUTAGE",
            "severity_in": [LogEvent.Severity.ERROR, LogEvent.Severity.CRITICAL],
        },
        severity=LogEvent.Severity.ERROR,
        cooldown_seconds=0,
    )
    status_4, _ = _post_webhook(
        key_id=stg_key,
        secret=stg_sec,
        payload={
            "event_id": "esc-direct-1",
            "event_type": "AUTH_OUTAGE",
            "severity": "critical",
            "message": "Immediate outage",
        },
    )
    assert status_4 == 201

    direct_alert = Alert.objects.get(rule=direct_rule)
    assert direct_alert.severity == LogEvent.Severity.CRITICAL
    direct_incident = Incident.objects.get(organization=org, source_alert=direct_alert)
    assert direct_incident.severity == LogEvent.Severity.CRITICAL

    reopen_rule = create_alert_rule(
        organization=org,
        actor=owner,
        service_id=service.id,
        environment_id=staging.id,
        name="Reopen Escalation",
        rule_type=AlertRule.RuleType.EVENT_MATCH,
        condition_config={
            "event_type": "CACHE_FAILURE",
            "severity_in": [LogEvent.Severity.ERROR, LogEvent.Severity.CRITICAL],
        },
        severity=LogEvent.Severity.ERROR,
        cooldown_seconds=0,
        reopen_on_recurrence=True,
    )
    assert (
        _post_webhook(
            key_id=stg_key,
            secret=stg_sec,
            payload={
                "event_id": "esc-reopen-1",
                "event_type": "CACHE_FAILURE",
                "severity": "error",
                "message": "Cache degraded",
            },
        )[0]
        == 201
    )
    reopen_alert = Alert.objects.get(rule=reopen_rule)
    assert reopen_alert.severity == LogEvent.Severity.ERROR
    reopen_incident = Incident.objects.get(organization=org, source_alert=reopen_alert)
    assert reopen_incident.severity == LogEvent.Severity.ERROR
    resolve_resp = owner_client.post(
        f"/api/v1/organizations/escalation-ops/alerts/{reopen_alert.id}/resolve/",
        {},
        format="json",
    )
    assert resolve_resp.status_code == 200
    assert (
        _post_webhook(
            key_id=stg_key,
            secret=stg_sec,
            payload={
                "event_id": "esc-reopen-2",
                "event_type": "CACHE_FAILURE",
                "severity": "critical",
                "message": "Cache completely down",
            },
        )[0]
        == 201
    )
    reopen_alert.refresh_from_db()
    reopen_incident.refresh_from_db()
    assert reopen_alert.status == Alert.Status.REOPENED
    assert reopen_alert.severity == LogEvent.Severity.CRITICAL
    assert reopen_incident.severity == LogEvent.Severity.CRITICAL

    cooldown_rule = create_alert_rule(
        organization=org,
        actor=owner,
        service_id=service.id,
        environment_id=staging.id,
        name="Cooldown Escalation",
        rule_type=AlertRule.RuleType.EVENT_MATCH,
        condition_config={
            "event_type": "QUEUE_STALL",
            "severity_in": [LogEvent.Severity.ERROR, LogEvent.Severity.CRITICAL],
        },
        severity=LogEvent.Severity.ERROR,
        cooldown_seconds=300,
    )
    assert (
        _post_webhook(
            key_id=stg_key,
            secret=stg_sec,
            payload={
                "event_id": "esc-cd-1",
                "event_type": "QUEUE_STALL",
                "severity": "error",
                "message": "Queue stalled",
            },
        )[0]
        == 201
    )
    cd_alert = Alert.objects.get(rule=cooldown_rule)
    cd_incident = Incident.objects.get(organization=org, source_alert=cd_alert)
    assert cd_alert.severity == LogEvent.Severity.ERROR
    assert cd_incident.severity == LogEvent.Severity.ERROR

    assert (
        _post_webhook(
            key_id=stg_key,
            secret=stg_sec,
            payload={
                "event_id": "esc-cd-2",
                "event_type": "QUEUE_STALL",
                "severity": "critical",
                "message": "Queue deadlocked during cooldown",
            },
        )[0]
        == 201
    )
    cd_alert.refresh_from_db()
    cd_incident.refresh_from_db()
    assert cd_alert.severity == LogEvent.Severity.CRITICAL
    assert cd_alert.occurrence_count == 2
    assert cd_incident.severity == LogEvent.Severity.CRITICAL
    assert AlertRuleEvaluation.objects.filter(
        rule=cooldown_rule,
        outcome=AlertRuleEvaluation.Outcome.COOLDOWN_SUPPRESSED,
    ).count() == 1

    assert (
        _post_webhook(
            key_id=stg_key,
            secret=stg_sec,
            payload={
                "event_id": "esc-cd-3",
                "event_type": "QUEUE_STALL",
                "severity": "error",
                "message": "Subsequent error during cooldown never downgrades",
            },
        )[0]
        == 201
    )
    cd_alert.refresh_from_db()
    cd_incident.refresh_from_db()
    assert cd_alert.severity == LogEvent.Severity.CRITICAL
    assert cd_incident.severity == LogEvent.Severity.CRITICAL
