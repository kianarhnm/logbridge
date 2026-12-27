"""Comprehensive pytest tests for L8 Operational Policy Engine.

NOTE: Running pytest/Django against PostgreSQL 16 requires the external CI/runtime
environment (not installed in this sandbox). These tests are verified syntactically
via AST/compileall here and executed in PostgreSQL CI.
"""

from __future__ import annotations

import hashlib
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.test import APIClient

from apps.accounts.models import User
from apps.alerts.models import Alert, AlertRule
from apps.incidents.models import Incident, IncidentActionItem
from apps.organizations.models import Organization, OrganizationMembership
from apps.policies.models import (
    OperationalPolicy,
    PolicyActionType,
    PolicyCategory,
    PolicyEvaluation,
    PolicyExecution,
    PolicyRevision,
)
from apps.policies.services import (
    create_policy,
    decide_policy_execution,
    evaluate_policy,
    retry_policy_execution,
    set_policy_status,
    update_policy,
)
from apps.rbac.catalog import CanonicalModule
from apps.services.models import Environment, Service
from apps.telemetry.models import IngestionCredential, LogEvent, RawTelemetryRecord

pytestmark = pytest.mark.django_db


def _make_org_context(slug_prefix: str = "l8org"):
    suffix = uuid.uuid4().hex[:6]
    verified_at = datetime.now(tz=UTC)
    owner = User.objects.create_user(
        email=f"owner-{slug_prefix}-{suffix}@example.com",
        password="StrongPassword!123",
        is_email_verified=True,
        email_verified_at=verified_at,
    )
    outsider = User.objects.create_user(
        email=f"outsider-{slug_prefix}-{suffix}@example.com",
        password="StrongPassword!123",
        is_email_verified=True,
        email_verified_at=verified_at,
    )
    org = Organization.objects.create(
        name=f"Org {slug_prefix} {suffix}",
        slug=f"{slug_prefix}-{suffix}",
        status=Organization.Status.ACTIVE,
        created_by=owner,
    )
    membership = OrganizationMembership.objects.create(
        organization=org,
        user=owner,
        is_owner=True,
        status=OrganizationMembership.Status.ACTIVE,
        joined_at=verified_at,
    )
    service = Service.objects.create(
        organization=org,
        name="Checkout API",
        slug="checkout-api",
        created_by=owner,
    )
    env = Environment.objects.create(
        service=service,
        name="Production",
        slug="production",
        environment_type=Environment.EnvironmentType.PRODUCTION,
    )
    return {
        "owner": owner,
        "outsider": outsider,
        "org": org,
        "membership": membership,
        "service": service,
        "env": env,
    }


def _seed_logs(ctx, *, total: int, errors: int):
    cred = IngestionCredential.objects.create(
        organization=ctx["org"],
        service=ctx["service"],
        environment=ctx["env"],
        name=f"cred-{uuid.uuid4().hex[:6]}",
        key_id=f"lbi_{uuid.uuid4().hex[:24]}",
        secret_hash=hashlib.sha256(b"test-secret").hexdigest(),
        created_by=ctx["owner"],
    )
    raw = RawTelemetryRecord.objects.create(
        organization=ctx["org"],
        credential=cred,
        service=ctx["service"],
        environment=ctx["env"],
        payload_bytes=32,
        payload={"ok": True},
        payload_hash=hashlib.sha256(b'{"ok":true}').hexdigest(),
    )
    now = datetime.now(tz=UTC)
    for i in range(total):
        sev = LogEvent.Severity.ERROR if i < errors else LogEvent.Severity.INFO
        fp = hashlib.sha256(f"{uuid.uuid4().hex}:{i}".encode()).hexdigest()
        LogEvent.objects.create(
            organization=ctx["org"],
            service=ctx["service"],
            environment=ctx["env"],
            raw_record=raw,
            monitoring_module=CanonicalModule.SOFTWARE,
            event_type="http_request",
            severity=sev,
            message=f"sample log {i}",
            occurred_at=now - timedelta(minutes=2),
            received_at=now - timedelta(minutes=1),
            fingerprint=fp,
        )


def test_policy_creation_validation_and_rejection_of_unsafe_inputs():
    ctx = _make_org_context("val")
    pol = create_policy(
        organization=ctx["org"],
        actor=ctx["owner"],
        name="High Error Rate Guard",
        category=PolicyCategory.ERROR_RATE,
        service_id=ctx["service"].id,
        environment_id=ctx["env"].id,
        condition_config={"condition_type": "error_rate_exceeded", "threshold_pct": 10.0},
        response_config={
            "actions": [
                {
                    "action_type": PolicyActionType.RECORD_OPERATIONAL_RECOMMENDATION,
                    "summary": "Check upstream dependencies.",
                }
            ]
        },
    )
    assert pol.current_version == 1
    assert pol.revisions.count() == 1

    with pytest.raises(ValidationError):
        create_policy(
            organization=ctx["org"],
            actor=ctx["owner"],
            name="Unsafe Condition",
            category=PolicyCategory.ERROR_RATE,
            condition_config={"condition_type": "execute_sql", "query": "DROP TABLE users"},
        )

    with pytest.raises(ValidationError):
        create_policy(
            organization=ctx["org"],
            actor=ctx["owner"],
            name="Unsafe Action",
            category=PolicyCategory.INCIDENT_RESPONSE,
            condition_config={"condition_type": "incident_unresolved_duration", "threshold_minutes": 30},
            response_config={"actions": [{"action_type": "auto_close_incident"}]},
        )


def test_enable_disable_archive_and_immutable_revisions():
    ctx = _make_org_context("rev")
    pol = create_policy(
        organization=ctx["org"],
        actor=ctx["owner"],
        name="Latency Guard",
        category=PolicyCategory.LATENCY,
        condition_config={"condition_type": "latency_exceeded", "threshold_ms": 400},
    )
    v1 = PolicyRevision.objects.get(policy=pol, version=1)

    updated = update_policy(
        organization=ctx["org"],
        actor=ctx["owner"],
        policy_id=pol.id,
        payload={
            "condition_config": {"condition_type": "latency_exceeded", "threshold_ms": 250},
            "change_summary": "Tighten latency SLA",
        },
    )
    assert updated.current_version == 2
    assert PolicyRevision.objects.filter(policy=pol).count() == 2

    v1.refresh_from_db()
    assert v1.condition_config["threshold_ms"] == 400
    with pytest.raises(DjangoValidationError):
        PolicyRevision.objects.filter(pk=v1.pk).update(name="tampered")
    with pytest.raises(DjangoValidationError):
        v1.delete()

    disabled = set_policy_status(
        organization=ctx["org"],
        actor=ctx["owner"],
        policy_id=pol.id,
        target_status=OperationalPolicy.Status.DISABLED,
    )
    assert disabled.status == OperationalPolicy.Status.DISABLED
    with pytest.raises(ValidationError):
        evaluate_policy(organization=ctx["org"], actor=ctx["owner"], policy_id=pol.id)

    archived = set_policy_status(
        organization=ctx["org"],
        actor=ctx["owner"],
        policy_id=pol.id,
        target_status=OperationalPolicy.Status.ARCHIVED,
    )
    assert archived.status == OperationalPolicy.Status.ARCHIVED
    with pytest.raises(ValidationError):
        set_policy_status(
            organization=ctx["org"],
            actor=ctx["owner"],
            policy_id=pol.id,
            target_status=OperationalPolicy.Status.ENABLED,
        )


def test_real_evaluation_insufficient_data_and_idempotency():
    ctx = _make_org_context("eval")
    pol = create_policy(
        organization=ctx["org"],
        actor=ctx["owner"],
        name="Error Rate Policy",
        category=PolicyCategory.ERROR_RATE,
        service_id=ctx["service"].id,
        environment_id=ctx["env"].id,
        condition_config={"condition_type": "error_rate_exceeded", "threshold_pct": 10.0},
        response_config={
            "actions": [
                {
                    "action_type": PolicyActionType.RECOMMEND_ACTION_ITEM,
                    "summary": "Review error spike logs.",
                }
            ]
        },
    )

    # Zero logs -> MUST be insufficient_data with condition_result=None
    empty_eval, empty_execs, created = evaluate_policy(
        organization=ctx["org"], actor=ctx["owner"], policy_id=pol.id
    )
    assert created is True
    assert empty_eval.evaluation_status == PolicyEvaluation.EvaluationStatus.INSUFFICIENT_DATA
    assert empty_eval.condition_result is None
    assert empty_execs == []

    # Seed 10 logs with 3 errors (30% > 10%) -> matched + recommendation (NOT executed!)
    _seed_logs(ctx, total=10, errors=3)
    matched_eval, execs, created = evaluate_policy(
        organization=ctx["org"],
        actor=ctx["owner"],
        policy_id=pol.id,
        idempotency_key="eval-key-1",
    )
    assert created is True
    assert matched_eval.evaluation_status == PolicyEvaluation.EvaluationStatus.MATCHED
    assert matched_eval.condition_result is True
    assert len(execs) == 1
    assert execs[0].status == PolicyExecution.Status.RECOMMENDED

    # Duplicate idempotency key returns original evaluation without duplicate executions
    dup_eval, dup_execs, created_again = evaluate_policy(
        organization=ctx["org"],
        actor=ctx["owner"],
        policy_id=pol.id,
        idempotency_key="eval-key-1",
    )
    assert created_again is False
    assert dup_eval.id == matched_eval.id
    assert len(dup_execs) == 1


def test_resource_utilization_missing_telemetry_and_unsupported_condition():
    ctx = _make_org_context("res")
    res_pol = create_policy(
        organization=ctx["org"],
        actor=ctx["owner"],
        name="CPU Utilization",
        category=PolicyCategory.RESOURCE_UTILIZATION,
        service_id=ctx["service"].id,
        condition_config={"condition_type": "resource_utilization_exceeded", "threshold_pct": 85},
    )
    ev, _, _ = evaluate_policy(organization=ctx["org"], actor=ctx["owner"], policy_id=res_pol.id)
    assert ev.evaluation_status == PolicyEvaluation.EvaluationStatus.INSUFFICIENT_DATA
    assert ev.condition_result is None

    # Simulate legacy/corrupt revision containing an unsupported condition type
    PolicyRevision.objects.create(
        organization=ctx["org"],
        policy=res_pol,
        version=99,
        name=res_pol.name,
        category=res_pol.category,
        status=res_pol.status,
        severity=res_pol.severity,
        condition_config={"condition_type": "nonexistent_future_condition"},
        evaluation_config={"window_minutes": 60, "evaluation_mode": "on_demand"},
        response_config={"actions": []},
        created_by=ctx["owner"],
    )
    unsup_ev, _, _ = evaluate_policy(organization=ctx["org"], actor=ctx["owner"], policy_id=res_pol.id)
    assert unsup_ev.evaluation_status == PolicyEvaluation.EvaluationStatus.UNSUPPORTED
    assert unsup_ev.condition_result is None


def test_org_isolation_and_rbac_enforcement():
    ctx_a = _make_org_context("isoa")
    ctx_b = _make_org_context("isob")
    pol_a = create_policy(
        organization=ctx_a["org"],
        actor=ctx_a["owner"],
        name="Tenant A Policy",
        category=PolicyCategory.INCIDENT_RESPONSE,
        condition_config={"condition_type": "action_item_overdue", "threshold_count": 1},
    )

    with pytest.raises(PermissionDenied):
        evaluate_policy(organization=ctx_a["org"], actor=ctx_b["owner"], policy_id=pol_a.id)

    client = APIClient()
    client.force_authenticate(user=ctx_a["outsider"])
    resp = client.get(f"/api/v1/organizations/{ctx_a['org'].slug}/policies/")
    assert resp.status_code in (403, 404)


def test_human_approval_rejection_no_auto_close_and_safe_retry():
    ctx = _make_org_context("app")
    incident = Incident.objects.create(
        organization=ctx["org"],
        service=ctx["service"],
        environment=ctx["env"],
        title="Payment Outage",
        severity=LogEvent.Severity.CRITICAL,
        priority=Incident.Priority.P1,
        status=Incident.Status.OPEN,
        created_by=ctx["owner"],
    )
    # Age incident and create overdue action item
    Incident.objects.filter(pk=incident.pk).update(created_at=datetime.now(tz=UTC) - timedelta(hours=3))
    IncidentActionItem.objects.create(
        organization=ctx["org"],
        incident=incident,
        title="Add circuit breaker",
        status=IncidentActionItem.Status.OPEN,
        due_at=datetime.now(tz=UTC) - timedelta(days=1),
        created_by=ctx["owner"],
    )

    # Action with missing alert_rule_id fails safely on approval -> retry allowed
    pol = create_policy(
        organization=ctx["org"],
        actor=ctx["owner"],
        name="Stale Incident Guard",
        category=PolicyCategory.INCIDENT_RESPONSE,
        service_id=ctx["service"].id,
        condition_config={"condition_type": "incident_unresolved_duration", "threshold_minutes": 60},
        response_config={
            "actions": [
                {"action_type": PolicyActionType.CREATE_ALERT, "title": "Escalated stale incident"},
                {"action_type": PolicyActionType.REQUIRE_HUMAN_REVIEW, "summary": "Confirm on-call handoff"},
            ]
        },
    )
    ev, execs, _ = evaluate_policy(organization=ctx["org"], actor=ctx["owner"], policy_id=pol.id)
    assert ev.evaluation_status == PolicyEvaluation.EvaluationStatus.MATCHED
    assert len(execs) == 2

    # Incident must NEVER be auto-closed
    incident.refresh_from_db()
    assert incident.status == Incident.Status.OPEN

    alert_exec = next(e for e in execs if e.action_type == PolicyActionType.CREATE_ALERT)
    review_exec = next(e for e in execs if e.action_type == PolicyActionType.REQUIRE_HUMAN_REVIEW)

    # Rejection requires rationale >= 5 chars
    with pytest.raises(ValidationError):
        decide_policy_execution(
            organization=ctx["org"],
            actor=ctx["owner"],
            execution_id=review_exec.id,
            decision="reject",
            decision_note="no",
        )
    rejected = decide_policy_execution(
        organization=ctx["org"],
        actor=ctx["owner"],
        execution_id=review_exec.id,
        decision="reject",
        decision_note="Not needed right now",
    )
    assert rejected.status == PolicyExecution.Status.REJECTED

    # Approving alert_exec without alert_rule_id fails safely & becomes retryable
    failed = decide_policy_execution(
        organization=ctx["org"],
        actor=ctx["owner"],
        execution_id=alert_exec.id,
        decision="approve",
        decision_note="Approved to escalate incident",
    )
    assert failed.status == PolicyExecution.Status.FAILED
    assert failed.can_retry is True

    # Attach a real AlertRule and verify safe retry succeeds idempotently
    rule = AlertRule.objects.create(
        organization=ctx["org"],
        service=ctx["service"],
        environment=ctx["env"],
        name="Stale Incident Rule",
        rule_type=AlertRule.RuleType.EVENT_MATCH,
        condition_config={"severity_in": ["error", "critical"]},
        severity=LogEvent.Severity.CRITICAL,
        created_by=ctx["owner"],
    )
    PolicyExecution.objects.filter(pk=failed.pk).update(
        action_config={"action_type": PolicyActionType.CREATE_ALERT, "alert_rule_id": str(rule.id)}
    )
    retried = retry_policy_execution(
        organization=ctx["org"], actor=ctx["owner"], execution_id=failed.id
    )
    assert retried.status == PolicyExecution.Status.EXECUTED
    assert retried.target_type == "alert"
    incident.refresh_from_db()
    assert incident.status == Incident.Status.OPEN


def test_l7_escalation_key_integration_and_uuid_validation():
    ctx = _make_org_context("l7sync")
    # Invalid UUIDs in condition_config / response_config must fail upfront
    with pytest.raises(ValidationError):
        create_policy(
            organization=ctx["org"],
            actor=ctx["owner"],
            name="Bad SLO UUID",
            category=PolicyCategory.AVAILABILITY,
            condition_config={"condition_type": "availability_below_threshold", "slo_id": "not-a-uuid"},
        )
    with pytest.raises(ValidationError):
        create_policy(
            organization=ctx["org"],
            actor=ctx["owner"],
            name="Bad AlertRule UUID",
            category=PolicyCategory.ALERT_MANAGEMENT,
            condition_config={"condition_type": "alert_unacknowledged_overdue", "threshold_minutes": 120},
            response_config={
                "actions": [{"action_type": PolicyActionType.CREATE_ALERT, "alert_rule_id": "bad-id"}]
            },
        )

    rule = AlertRule.objects.create(
        organization=ctx["org"],
        service=ctx["service"],
        environment=ctx["env"],
        name="Ack SLA Rule",
        rule_type=AlertRule.RuleType.EVENT_MATCH,
        condition_config={"severity_in": ["critical"]},
        severity=LogEvent.Severity.CRITICAL,
        routing_config={"escalate_after_minutes": 5, "max_escalation_level": 3},
        created_by=ctx["owner"],
    )
    now = datetime.now(tz=UTC)
    alert = Alert.objects.create(
        organization=ctx["org"],
        service=ctx["service"],
        environment=ctx["env"],
        rule=rule,
        monitoring_module=CanonicalModule.SOFTWARE,
        title="Unacked Critical Alert",
        severity=LogEvent.Severity.CRITICAL,
        status=Alert.Status.OPEN,
        first_detected_at=now - timedelta(minutes=15),
        last_detected_at=now - timedelta(minutes=1),
        occurrence_count=1,
        fingerprint=hashlib.sha256(b"l7-escalation-test").hexdigest(),
    )
    # threshold_minutes=1440 is far above 15m, so only L7's is_escalation_due/is_ack_overdue matches it
    pol = create_policy(
        organization=ctx["org"],
        actor=ctx["owner"],
        name="L7 Ack SLA Policy",
        category=PolicyCategory.ALERT_MANAGEMENT,
        service_id=ctx["service"].id,
        condition_config={"condition_type": "alert_unacknowledged_overdue", "threshold_minutes": 1440},
    )
    ev, _, _ = evaluate_policy(organization=ctx["org"], actor=ctx["owner"], policy_id=pol.id, now=now)
    assert ev.evaluation_status == PolicyEvaluation.EvaluationStatus.MATCHED
    assert str(alert.id) in ev.source_references["overdue_alert_ids"]
