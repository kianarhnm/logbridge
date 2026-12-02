"""PostgreSQL-specific runtime verification tests for constraints, locking, and concurrency.

These tests exercise real PostgreSQL semantics that SQLite cannot enforce faithfully:
- Database-level UniqueConstraint & partial UniqueConstraint enforcement via bulk/ORM inserts
- Database-level CheckConstraint enforcement bypassing model `.clean()`
- Savepoint & outer transaction rollback semantics
- Real `select_for_update()` row-level locking serialization across concurrent connections
- Concurrent IntegrationCredential rotation & revocation races
- Concurrent duplicate OTLP LogEvent & MetricPoint ingestion deduplication
- Concurrent MetricSeries creation respecting `MAX_METRIC_SERIES_PER_ENVIRONMENT`
- Concurrent Alert creation & atomic `occurrence_count` deduplication (Logs & Metrics)
- Cross-tenant query isolation & PostgreSQL `PROTECT` foreign-key integrity
"""

from __future__ import annotations

import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from threading import Barrier

import pytest
from django.contrib.auth import get_user_model
from django.db import (
    IntegrityError,
    close_old_connections,
    connection,
    transaction,
)
from django.db.models.deletion import ProtectedError
from django.utils import timezone
from opentelemetry.proto.collector.logs.v1 import logs_service_pb2
from opentelemetry.proto.collector.metrics.v1 import metrics_service_pb2
from opentelemetry.proto.common.v1 import common_pb2
from opentelemetry.proto.logs.v1 import logs_pb2
from opentelemetry.proto.metrics.v1 import metrics_pb2
from opentelemetry.proto.resource.v1 import resource_pb2
from rest_framework.exceptions import ValidationError as DRFValidationError
from rest_framework.test import APIClient

from apps.accounts.models import User as AccountUser
from apps.alerts.models import Alert, AlertRule, AlertRuleEvaluation
from apps.alerts.services import create_alert_rule
from apps.incidents.models import Incident, IncidentAlert, IncidentTimelineEvent
from apps.integrations.models import (
    IntegrationCredential,
    IntegrationDefinition,
    ServiceIntegration,
    generate_integration_key_id,
    hash_integration_secret,
)
from apps.integrations.services import (
    create_opentelemetry_integration,
    ensure_opentelemetry_definition,
    revoke_integration_credential,
    rotate_integration_credential,
)
from apps.monitoring.models import OrganizationModule
from apps.monitoring.services import (
    activate_organization_module,
    assign_service_monitoring_module,
)
from apps.organizations.models import Organization, OrganizationMembership
from apps.organizations.services import create_organization
from apps.rbac.catalog import CanonicalModule
from apps.rbac.models import ServiceAccessGrant
from apps.rbac.services import sync_permission_catalog
from apps.services.models import Environment, Service
from apps.services.services import create_environment, create_service
from apps.telemetry.models import (
    MAX_METRIC_SERIES_PER_ENVIRONMENT,
    LogEvent,
    MetricPoint,
    MetricSeries,
    RawTelemetryRecord,
)

User = get_user_model()


def _require_postgresql() -> None:
    if connection.vendor != "postgresql":
        pytest.skip("PostgreSQL runtime concurrency/constraint check requires TEST_USE_POSTGRES=true.")


def _create_verified_user(*, email: str, password: str = "StrongPgPass!2026") -> AccountUser:
    return User.objects.create_user(
        email=email,
        password=password,
        account_status=AccountUser.AccountStatus.ACTIVE,
        is_email_verified=True,
        email_verified_at=timezone.now(),
    )


def _bootstrap_org_service_env(
    *,
    email: str,
    org_slug: str,
    service_name: str = "Orders API",
) -> tuple[AccountUser, Organization, OrganizationMembership, Service, Environment]:
    sync_permission_catalog()
    owner = _create_verified_user(email=email)
    org, owner_membership = create_organization(
        user=owner,
        name=f"{org_slug.upper()} Org",
        slug=org_slug,
    )
    service = create_service(
        organization=org,
        actor=owner,
        name=service_name,
        service_type=Service.ServiceType.API,
    )
    env = create_environment(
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
    return owner, org, owner_membership, service, env


def _build_otlp_logs_protobuf(
    *,
    message: str,
    timestamp: datetime,
    severity_number: int = logs_pb2.SEVERITY_NUMBER_ERROR,
    severity_text: str = "ERROR",
    trace_hex: str = "4bf92f3577b34da6a3ce929d0e0e4736",
    span_hex: str = "00f067aa0ba902b7",
) -> bytes:
    ns = int(timestamp.astimezone(UTC).timestamp() * 1_000_000_000)
    req = logs_service_pb2.ExportLogsServiceRequest(
        resource_logs=[
            logs_pb2.ResourceLogs(
                resource=resource_pb2.Resource(
                    attributes=[
                        common_pb2.KeyValue(
                            key="service.name",
                            value=common_pb2.AnyValue(string_value="orders-api"),
                        ),
                        common_pb2.KeyValue(
                            key="deployment.environment.name",
                            value=common_pb2.AnyValue(string_value="production"),
                        ),
                    ]
                ),
                scope_logs=[
                    logs_pb2.ScopeLogs(
                        scope=common_pb2.InstrumentationScope(name="pg.test", version="1.0.0"),
                        log_records=[
                            logs_pb2.LogRecord(
                                time_unix_nano=ns,
                                severity_number=severity_number,
                                severity_text=severity_text,
                                body=common_pb2.AnyValue(string_value=message),
                                trace_id=bytes.fromhex(trace_hex),
                                span_id=bytes.fromhex(span_hex),
                            )
                        ],
                    )
                ],
            )
        ]
    )
    return req.SerializeToString()


def _build_otlp_gauge_protobuf(
    *,
    metric_name: str,
    value: float,
    timestamp: datetime,
    route: str = "/api/orders",
) -> bytes:
    ns = int(timestamp.astimezone(UTC).timestamp() * 1_000_000_000)
    req = metrics_service_pb2.ExportMetricsServiceRequest(
        resource_metrics=[
            metrics_pb2.ResourceMetrics(
                resource=resource_pb2.Resource(
                    attributes=[
                        common_pb2.KeyValue(
                            key="service.name",
                            value=common_pb2.AnyValue(string_value="orders-api"),
                        ),
                        common_pb2.KeyValue(
                            key="deployment.environment.name",
                            value=common_pb2.AnyValue(string_value="production"),
                        ),
                    ]
                ),
                scope_metrics=[
                    metrics_pb2.ScopeMetrics(
                        scope=common_pb2.InstrumentationScope(name="pg.metrics", version="1.0.0"),
                        metrics=[
                            metrics_pb2.Metric(
                                name=metric_name,
                                unit="1",
                                gauge=metrics_pb2.Gauge(
                                    data_points=[
                                        metrics_pb2.NumberDataPoint(
                                            time_unix_nano=ns,
                                            as_double=value,
                                            attributes=[
                                                common_pb2.KeyValue(
                                                    key="http.route",
                                                    value=common_pb2.AnyValue(string_value=route),
                                                )
                                            ],
                                        )
                                    ]
                                ),
                            )
                        ],
                    )
                ],
            )
        ]
    )
    return req.SerializeToString()


@pytest.mark.django_db
def test_postgres_unique_partial_unique_and_check_constraints_enforced_at_db_layer() -> None:
    """Bypass model .clean() via bulk_create to prove PostgreSQL enforces constraints natively."""
    _require_postgresql()
    owner, org, owner_membership, service, env = _bootstrap_org_service_env(
        email="pg-constraints@logbridge.dev",
        org_slug="pg-constraints",
    )
    integration, _, _ = create_opentelemetry_integration(
        organization=org,
        actor=owner,
        service_id=service.id,
        environment_id=env.id,
        create_credential=False,
    )

    # 1. Partial unique constraint on IntegrationCredential active names, allowing reused name after revoke
    active_hash = hash_integration_secret("secret-value-1")
    IntegrationCredential.objects.bulk_create(
        [
            IntegrationCredential(
                organization=org,
                integration=integration,
                service=service,
                environment=env,
                name="shared-cred-name",
                key_id=generate_integration_key_id(),
                secret_hash=active_hash,
                status=IntegrationCredential.Status.REVOKED,
                revoked_at=timezone.now(),
                created_by=owner,
            ),
            IntegrationCredential(
                organization=org,
                integration=integration,
                service=service,
                environment=env,
                name="shared-cred-name",
                key_id=generate_integration_key_id(),
                secret_hash=active_hash,
                status=IntegrationCredential.Status.ACTIVE,
                created_by=owner,
            ),
        ]
    )
    with pytest.raises(IntegrityError), transaction.atomic():
        IntegrationCredential.objects.bulk_create(
            [
                IntegrationCredential(
                    organization=org,
                    integration=integration,
                    service=service,
                    environment=env,
                    name="shared-cred-name",
                    key_id=generate_integration_key_id(),
                    secret_hash=active_hash,
                    status=IntegrationCredential.Status.ACTIVE,
                    created_by=owner,
                )
            ]
        )

    # 2. CheckConstraint: accounts_user_email_verification_sync
    with pytest.raises(IntegrityError), transaction.atomic():
        AccountUser.objects.bulk_create(
            [
                AccountUser(
                    email="invalid-sync@logbridge.dev",
                    password="hashed-password",
                    account_status=AccountUser.AccountStatus.ACTIVE,
                    is_email_verified=True,
                    email_verified_at=None,
                )
            ]
        )

    # 3. CheckConstraint: chk_org_module_canonical_code rejects 'hardware'
    with pytest.raises(IntegrityError), transaction.atomic():
        OrganizationModule.objects.bulk_create(
            [
                OrganizationModule(
                    organization=org,
                    module_code="hardware",
                    is_active=True,
                    activated_by=owner,
                )
            ]
        )

    # 4. Partial unique constraint on ServiceAccessGrant allows multiple revoked, blocks 2nd active
    member_user = _create_verified_user(email="pg-member@logbridge.dev")
    member_rel = OrganizationMembership.objects.create(
        organization=org,
        user=member_user,
        status=OrganizationMembership.Status.ACTIVE,
        is_owner=False,
        joined_at=timezone.now(),
    )
    ServiceAccessGrant.objects.bulk_create(
        [
            ServiceAccessGrant(
                organization_membership=member_rel,
                service=service,
                granted_by=owner,
                revoked_at=timezone.now(),
                revoked_by=owner,
            ),
            ServiceAccessGrant(
                organization_membership=member_rel,
                service=service,
                granted_by=owner,
                revoked_at=None,
            ),
        ]
    )
    with pytest.raises(IntegrityError), transaction.atomic():
        ServiceAccessGrant.objects.bulk_create(
            [
                ServiceAccessGrant(
                    organization_membership=member_rel,
                    service=service,
                    granted_by=owner,
                    revoked_at=None,
                )
            ]
        )

    # 5. Partial unique constraint & check constraint on Alert
    rule = create_alert_rule(
        organization=org,
        actor=owner,
        service_id=service.id,
        environment_id=env.id,
        name="PG Constraint Rule",
        rule_type=AlertRule.RuleType.EVENT_MATCH,
        condition_config={"event_type": "pg.err"},
    )
    fp = "a" * 64
    now = timezone.now()
    Alert.objects.bulk_create(
        [
            Alert(
                organization=org,
                service=service,
                environment=env,
                rule=rule,
                monitoring_module=CanonicalModule.SOFTWARE,
                title="Resolved historical alert",
                severity=LogEvent.Severity.ERROR,
                status=Alert.Status.RESOLVED,
                first_detected_at=now - timedelta(minutes=10),
                last_detected_at=now - timedelta(minutes=5),
                occurrence_count=1,
                fingerprint=fp,
            ),
            Alert(
                organization=org,
                service=service,
                environment=env,
                rule=rule,
                monitoring_module=CanonicalModule.SOFTWARE,
                title="Active alert 1",
                severity=LogEvent.Severity.ERROR,
                status=Alert.Status.OPEN,
                first_detected_at=now,
                last_detected_at=now,
                occurrence_count=1,
                fingerprint=fp,
            ),
        ]
    )
    with pytest.raises(IntegrityError), transaction.atomic():
        Alert.objects.bulk_create(
            [
                Alert(
                    organization=org,
                    service=service,
                    environment=env,
                    rule=rule,
                    monitoring_module=CanonicalModule.SOFTWARE,
                    title="Duplicate active alert",
                    severity=LogEvent.Severity.ERROR,
                    status=Alert.Status.ACKNOWLEDGED,
                    first_detected_at=now,
                    last_detected_at=now,
                    occurrence_count=1,
                    fingerprint=fp,
                )
            ]
        )
    with pytest.raises(IntegrityError), transaction.atomic():
        Alert.objects.bulk_create(
            [
                Alert(
                    organization=org,
                    service=service,
                    environment=env,
                    rule=rule,
                    monitoring_module=CanonicalModule.SOFTWARE,
                    title="Zero occurrence alert",
                    severity=LogEvent.Severity.ERROR,
                    status=Alert.Status.OPEN,
                    first_detected_at=now,
                    last_detected_at=now,
                    occurrence_count=0,
                    fingerprint="b" * 64,
                )
            ]
        )

    # Outer transaction remained healthy because all DB IntegrityErrors rolled back via savepoints.
    assert Alert.objects.filter(organization=org, fingerprint=fp).count() == 2


@pytest.mark.django_db(transaction=True)
def test_postgres_transaction_rollback_and_protect_fk_and_tenant_isolation() -> None:
    """Verify full transaction rollback, PROTECT foreign keys, and tenant query isolation."""
    _require_postgresql()
    owner_a, org_a, _, svc_a, env_a = _bootstrap_org_service_env(
        email="pg-iso-a@logbridge.dev",
        org_slug="pg-iso-a",
        service_name="Alpha API",
    )
    owner_b, org_b, _, svc_b, env_b = _bootstrap_org_service_env(
        email="pg-iso-b@logbridge.dev",
        org_slug="pg-iso-b",
        service_name="Beta API",
    )

    # Mid-transaction RuntimeError rolls back ServiceIntegration cleanly
    definition = ensure_opentelemetry_definition()
    with pytest.raises(RuntimeError, match="forced_rollback"):
        with transaction.atomic():
            ServiceIntegration.objects.create(
                organization=org_a,
                service=svc_a,
                environment=env_a,
                definition=definition,
                monitoring_module=CanonicalModule.SOFTWARE,
                name="Should Roll Back",
                created_by=owner_a,
            )
            raise RuntimeError("forced_rollback")

    assert ServiceIntegration.objects.filter(organization=org_a).count() == 0

    # Create valid integration & verify PROTECT blocks parent deletion
    integration_a, cred_a, _ = create_opentelemetry_integration(
        organization=org_a,
        actor=owner_a,
        service_id=svc_a.id,
        environment_id=env_a.id,
        create_credential=True,
    )
    assert cred_a is not None
    with pytest.raises(ProtectedError):
        Organization.objects.filter(pk=org_a.pk).delete()
    with pytest.raises(ProtectedError):
        Service.objects.filter(pk=svc_a.pk).delete()
    with pytest.raises(ProtectedError):
        Environment.objects.filter(pk=env_a.pk).delete()
    with pytest.raises(ProtectedError):
        IntegrationDefinition.objects.filter(pk=definition.pk).delete()

    # Raw PostgreSQL FK constraint also blocks deleting referenced Organization row directly
    with pytest.raises(IntegrityError), transaction.atomic():
        with connection.cursor() as cursor:
            cursor.execute(
                "DELETE FROM organizations_organization WHERE id = %s",
                [str(org_a.pk)],
            )

    # Cross-tenant isolation: org_b cannot see org_a integration
    assert ServiceIntegration.objects.filter(organization=org_b).count() == 0
    assert ServiceIntegration.objects.filter(organization=org_a).count() == 1
    assert ServiceIntegration.objects.filter(pk=integration_a.id, organization=org_b).first() is None
    assert svc_b.organization_id == org_b.id and env_b.organization_id == org_b.id


@pytest.mark.django_db(transaction=True)
def test_postgres_select_for_update_row_locking_serializes_threads() -> None:
    """Prove real PostgreSQL SELECT ... FOR UPDATE blocks competing writers until commit."""
    _require_postgresql()
    owner, org, _, service, env = _bootstrap_org_service_env(
        email="pg-lock@logbridge.dev",
        org_slug="pg-lock",
    )
    integration, _, _ = create_opentelemetry_integration(
        organization=org,
        actor=owner,
        service_id=service.id,
        environment_id=env.id,
        create_credential=False,
    )

    events: list[tuple[str, float]] = []
    barrier = Barrier(2)

    def _holder() -> None:
        close_old_connections()
        try:
            with transaction.atomic():
                row = ServiceIntegration.objects.select_for_update().get(pk=integration.pk)
                events.append(("holder_locked", time.monotonic()))
                barrier.wait(timeout=5)
                time.sleep(0.25)
                row.name = "Holder Updated First"
                row.save(update_fields=["name", "updated_at"])
                events.append(("holder_releasing", time.monotonic()))
        finally:
            close_old_connections()

    def _waiter() -> None:
        close_old_connections()
        try:
            barrier.wait(timeout=5)
            time.sleep(0.05)
            with transaction.atomic():
                row = ServiceIntegration.objects.select_for_update().get(pk=integration.pk)
                events.append(("waiter_locked", time.monotonic()))
                row.name = "Waiter Updated Second"
                row.save(update_fields=["name", "updated_at"])
        finally:
            close_old_connections()

    with ThreadPoolExecutor(max_workers=2) as pool:
        f1 = pool.submit(_holder)
        f2 = pool.submit(_waiter)
        f1.result(timeout=10)
        f2.result(timeout=10)

    ts_by_event = dict(events)
    assert ts_by_event["waiter_locked"] >= ts_by_event["holder_releasing"]
    integration.refresh_from_db()
    assert integration.name == "Waiter Updated Second"


@pytest.mark.django_db(transaction=True)
def test_postgres_concurrent_credential_rotation_and_revocation() -> None:
    """Concurrent rotation vs rotation and rotation vs revocation remain atomic without races."""
    _require_postgresql()
    owner, org, _, service, env = _bootstrap_org_service_env(
        email="pg-cred-race@logbridge.dev",
        org_slug="pg-cred-race",
    )
    integration, cred1, _ = create_opentelemetry_integration(
        organization=org,
        actor=owner,
        service_id=service.id,
        environment_id=env.id,
        create_credential=True,
    )
    assert cred1 is not None

    # Race 1: Concurrent rotate vs rotate on cred1 -> exactly 1 succeeds, 1 raises ValidationError
    barrier1 = Barrier(2)

    def _rotate_worker() -> str:
        close_old_connections()
        try:
            barrier1.wait(timeout=5)
            new_cred, _ = rotate_integration_credential(
                organization=org,
                actor=owner,
                integration_id=integration.id,
                credential_id=cred1.id,
            )
            return f"rotated:{new_cred.id}"
        except DRFValidationError:
            return "rejected"
        finally:
            close_old_connections()

    with ThreadPoolExecutor(max_workers=2) as pool:
        r_results = list(pool.map(lambda _: _rotate_worker(), range(2)))

    assert sum(1 for item in r_results if item.startswith("rotated:")) == 1
    assert r_results.count("rejected") == 1
    active_creds = list(
        IntegrationCredential.objects.filter(
            integration=integration,
            status=IntegrationCredential.Status.ACTIVE,
            revoked_at__isnull=True,
        )
    )
    assert len(active_creds) == 1
    cred2 = active_creds[0]
    cred1.refresh_from_db()
    assert cred1.status == IntegrationCredential.Status.ROTATED

    # Race 2: Concurrent rotate vs revoke on cred2 -> exactly 1 succeeds, 1 raises ValidationError
    barrier2 = Barrier(2)

    def _race_rotate_or_revoke(action: str) -> str:
        close_old_connections()
        try:
            barrier2.wait(timeout=5)
            if action == "rotate":
                new_c, _ = rotate_integration_credential(
                    organization=org,
                    actor=owner,
                    integration_id=integration.id,
                    credential_id=cred2.id,
                )
                return f"rotated:{new_c.id}"
            revoke_integration_credential(
                organization=org,
                actor=owner,
                integration_id=integration.id,
                credential_id=cred2.id,
            )
            return "revoked"
        except DRFValidationError:
            return "rejected"
        finally:
            close_old_connections()

    with ThreadPoolExecutor(max_workers=2) as pool:
        rr_results = list(pool.map(_race_rotate_or_revoke, ["rotate", "revoke"]))

    assert rr_results.count("rejected") == 1
    cred2.refresh_from_db()
    assert cred2.status in {
        IntegrationCredential.Status.ROTATED,
        IntegrationCredential.Status.REVOKED,
    }


@pytest.mark.django_db(transaction=True)
def test_postgres_concurrent_duplicate_otlp_logs_and_metric_points_and_alerts() -> None:
    """Concurrent duplicate OTLP logs, metrics, and alert evaluations deduplicate cleanly."""
    _require_postgresql()
    owner, org, _, service, env = _bootstrap_org_service_env(
        email="pg-otlp-conc@logbridge.dev",
        org_slug="pg-otlp-conc",
    )
    _, cred, secret = create_opentelemetry_integration(
        organization=org,
        actor=owner,
        service_id=service.id,
        environment_id=env.id,
        create_credential=True,
    )
    assert cred is not None and secret is not None
    bearer = f"Bearer {cred.key_id}.{secret}"

    log_rule = create_alert_rule(
        organization=org,
        actor=owner,
        service_id=service.id,
        environment_id=env.id,
        monitoring_module=CanonicalModule.SOFTWARE,
        name="Concurrent OTLP Log Rule",
        rule_type=AlertRule.RuleType.EVENT_MATCH,
        condition_config={"source": "opentelemetry_otlp", "severity_in": ["error"]},
        severity=LogEvent.Severity.ERROR,
        cooldown_seconds=300,
    )
    metric_rule = create_alert_rule(
        organization=org,
        actor=owner,
        service_id=service.id,
        environment_id=env.id,
        monitoring_module=CanonicalModule.SOFTWARE,
        name="Concurrent OTLP Metric Rule",
        rule_type=AlertRule.RuleType.METRIC_THRESHOLD,
        condition_config={
            "metric_name": "pg.conc.latency",
            "metric_type": "gauge",
            "operator": "gt",
            "threshold": 50.0,
            "min_samples": 1,
        },
        severity=LogEvent.Severity.CRITICAL,
        cooldown_seconds=300,
    )

    now = timezone.now().replace(microsecond=0)

    # 1. 4 concurrent identical OTLP Protobuf Log deliveries -> strictly 1 LogEvent & 1 Alert (count=1)
    dup_log_pb = _build_otlp_logs_protobuf(
        message="Concurrent OTLP log retry",
        timestamp=now - timedelta(seconds=10),
    )
    log_barrier = Barrier(4)

    def _send_dup_log() -> int:
        close_old_connections()
        try:
            client = APIClient()
            log_barrier.wait(timeout=5)
            resp = client.post(
                "/api/v1/otlp/v1/logs",
                data=dup_log_pb,
                content_type="application/x-protobuf",
                HTTP_AUTHORIZATION=bearer,
            )
            return resp.status_code
        finally:
            close_old_connections()

    with ThreadPoolExecutor(max_workers=4) as pool:
        log_codes = list(pool.map(lambda _: _send_dup_log(), range(4)))

    assert log_codes == [200, 200, 200, 200]
    assert LogEvent.objects.filter(organization=org, service=service, environment=env).count() == 1
    assert Alert.objects.filter(rule=log_rule).count() == 1
    assert Alert.objects.get(rule=log_rule).occurrence_count == 1

    # 2. 4 concurrent distinct OTLP Protobuf logs matching log_rule -> 1 Alert with occurrence_count=4
    distinct_log_barrier = Barrier(4)

    def _send_distinct_log(idx: int) -> int:
        close_old_connections()
        try:
            pb = _build_otlp_logs_protobuf(
                message=f"Distinct OTLP crash #{idx}",
                timestamp=now - timedelta(seconds=5 - idx),
            )
            client = APIClient()
            distinct_log_barrier.wait(timeout=5)
            resp = client.post(
                "/api/v1/otlp/v1/logs",
                data=pb,
                content_type="application/x-protobuf",
                HTTP_AUTHORIZATION=bearer,
            )
            return resp.status_code
        finally:
            close_old_connections()

    with ThreadPoolExecutor(max_workers=4) as pool:
        d_codes = list(pool.map(_send_distinct_log, range(4)))

    assert d_codes == [200, 200, 200, 200]
    assert LogEvent.objects.filter(organization=org, service=service, environment=env).count() == 5
    log_alert = Alert.objects.get(rule=log_rule)
    assert log_alert.occurrence_count == 5
    assert AlertRuleEvaluation.objects.filter(rule=log_rule, matched=True).count() == 5

    # 3. 4 concurrent identical MetricPoint deliveries + 4 distinct MetricPoint deliveries
    dup_metric_pb = _build_otlp_gauge_protobuf(
        metric_name="pg.conc.latency",
        value=95.0,
        timestamp=now - timedelta(seconds=30),
    )
    m_dup_barrier = Barrier(4)

    def _send_dup_metric() -> int:
        close_old_connections()
        try:
            client = APIClient()
            m_dup_barrier.wait(timeout=5)
            resp = client.post(
                "/api/v1/otlp/v1/metrics",
                data=dup_metric_pb,
                content_type="application/x-protobuf",
                HTTP_AUTHORIZATION=bearer,
            )
            return resp.status_code
        finally:
            close_old_connections()

    with ThreadPoolExecutor(max_workers=4) as pool:
        m_dup_codes = list(pool.map(lambda _: _send_dup_metric(), range(4)))

    assert m_dup_codes == [200, 200, 200, 200]
    series = MetricSeries.objects.get(
        organization=org,
        service=service,
        environment=env,
        name="pg.conc.latency",
    )
    assert MetricPoint.objects.filter(series=series).count() == 1
    assert Alert.objects.filter(rule=metric_rule).count() == 1
    assert Alert.objects.get(rule=metric_rule).occurrence_count == 1

    m_distinct_barrier = Barrier(4)

    def _send_distinct_metric(idx: int) -> int:
        close_old_connections()
        try:
            pb = _build_otlp_gauge_protobuf(
                metric_name="pg.conc.latency",
                value=100.0 + idx,
                timestamp=now - timedelta(seconds=20 - idx),
            )
            client = APIClient()
            m_distinct_barrier.wait(timeout=5)
            resp = client.post(
                "/api/v1/otlp/v1/metrics",
                data=pb,
                content_type="application/x-protobuf",
                HTTP_AUTHORIZATION=bearer,
            )
            return resp.status_code
        finally:
            close_old_connections()

    with ThreadPoolExecutor(max_workers=4) as pool:
        m_dist_codes = list(pool.map(_send_distinct_metric, range(4)))

    assert m_dist_codes == [200, 200, 200, 200]
    assert MetricPoint.objects.filter(series=series).count() == 5
    series.refresh_from_db()
    assert series.last_value == 103.0
    metric_alert = Alert.objects.get(rule=metric_rule)
    assert metric_alert.occurrence_count == 5
    assert RawTelemetryRecord.objects.filter(organization=org).count() == 16


@pytest.mark.django_db(transaction=True)
def test_postgres_metric_series_cardinality_cap_under_concurrency() -> None:
    """Concurrent OTLP MetricSeries creation never exceeds MAX_METRIC_SERIES_PER_ENVIRONMENT."""
    _require_postgresql()
    owner, org, _, service, env = _bootstrap_org_service_env(
        email="pg-card@logbridge.dev",
        org_slug="pg-card",
    )
    integration, cred, secret = create_opentelemetry_integration(
        organization=org,
        actor=owner,
        service_id=service.id,
        environment_id=env.id,
        create_credential=True,
    )
    assert cred is not None and secret is not None
    bearer = f"Bearer {cred.key_id}.{secret}"

    # Pre-seed MAX - 2 existing series directly
    seed_count = MAX_METRIC_SERIES_PER_ENVIRONMENT - 2
    MetricSeries.objects.bulk_create(
        [
            MetricSeries(
                organization=org,
                service=service,
                environment=env,
                integration=integration,
                monitoring_module=CanonicalModule.SOFTWARE,
                source="opentelemetry_otlp",
                name=f"seed.metric.{idx}",
                metric_type=MetricSeries.MetricType.GAUGE,
                temporality=MetricSeries.Temporality.UNSPECIFIED,
                series_fingerprint=f"{idx:064x}",
            )
            for idx in range(seed_count)
        ]
    )

    now = timezone.now()
    workers = 5
    barrier = Barrier(workers)

    def _ingest_new_series(idx: int) -> tuple[int, int]:
        close_old_connections()
        try:
            pb = _build_otlp_gauge_protobuf(
                metric_name=f"concurrent.new.metric.{idx}",
                value=float(idx + 1),
                timestamp=now,
            )
            client = APIClient()
            barrier.wait(timeout=5)
            resp = client.post(
                "/api/v1/otlp/v1/metrics",
                data=pb,
                content_type="application/x-protobuf",
                HTTP_AUTHORIZATION=bearer,
            )
            parsed_resp = metrics_service_pb2.ExportMetricsServiceResponse()
            parsed_resp.ParseFromString(resp.content)
            return resp.status_code, int(parsed_resp.partial_success.rejected_data_points)
        finally:
            close_old_connections()

    with ThreadPoolExecutor(max_workers=workers) as pool:
        results = list(pool.map(_ingest_new_series, range(workers)))

    assert all(code == 200 for code, _ in results)
    final_count = MetricSeries.objects.filter(
        organization=org,
        service=service,
        environment=env,
    ).count()
    assert final_count == MAX_METRIC_SERIES_PER_ENVIRONMENT

    rejected_responses = [rejected for _, rejected in results if rejected > 0]
    assert len(rejected_responses) == workers - 2


@pytest.mark.django_db(transaction=True)
def test_postgres_incident_constraints_and_protect_fk() -> None:
    """Verify PostgreSQL partial unique, check constraints, and PROTECT FKs on Incident models."""
    _require_postgresql()
    owner, org, _, service, env = _bootstrap_org_service_env(
        email="pg-inc-const@logbridge.dev",
        org_slug="pg-inc-const",
    )
    corr_key = "c" * 64
    now = timezone.now()

    # Historical RESOLVED & CLOSED incidents with identical correlation_key are permitted
    resolved_inc, closed_inc, active_inc = Incident.objects.bulk_create(
        [
            Incident(
                organization=org,
                service=service,
                environment=env,
                monitoring_module=CanonicalModule.SOFTWARE,
                title="Historical resolved",
                severity=LogEvent.Severity.ERROR,
                status=Incident.Status.RESOLVED,
                correlation_key=corr_key,
                resolved_at=now - timedelta(hours=2),
                resolution_summary="Fixed earlier",
            ),
            Incident(
                organization=org,
                service=service,
                environment=env,
                monitoring_module=CanonicalModule.SOFTWARE,
                title="Historical closed",
                severity=LogEvent.Severity.ERROR,
                status=Incident.Status.CLOSED,
                correlation_key=corr_key,
                resolved_at=now - timedelta(hours=3),
                closed_at=now - timedelta(hours=1),
                resolution_summary="Closed earlier",
            ),
            Incident(
                organization=org,
                service=service,
                environment=env,
                monitoring_module=CanonicalModule.SOFTWARE,
                title="Current active incident",
                severity=LogEvent.Severity.ERROR,
                status=Incident.Status.OPEN,
                correlation_key=corr_key,
            ),
        ]
    )

    # Partial unique index uniq_active_incident_correlation_key rejects 2nd active incident
    with pytest.raises(IntegrityError), transaction.atomic():
        Incident.objects.bulk_create(
            [
                Incident(
                    organization=org,
                    service=service,
                    environment=env,
                    monitoring_module=CanonicalModule.SOFTWARE,
                    title="Duplicate active incident",
                    severity=LogEvent.Severity.ERROR,
                    status=Incident.Status.ACKNOWLEDGED,
                    correlation_key=corr_key,
                )
            ]
        )

    # chk_incident_resolved_ts: status=resolved requires non-null resolved_at
    with pytest.raises(IntegrityError), transaction.atomic():
        Incident.objects.bulk_create(
            [
                Incident(
                    organization=org,
                    service=service,
                    environment=env,
                    monitoring_module=CanonicalModule.SOFTWARE,
                    title="Invalid resolved without ts",
                    severity=LogEvent.Severity.ERROR,
                    status=Incident.Status.RESOLVED,
                    correlation_key="",
                    resolved_at=None,
                )
            ]
        )

    # chk_incident_closed_ts: status=closed requires non-null closed_at
    with pytest.raises(IntegrityError), transaction.atomic():
        Incident.objects.bulk_create(
            [
                Incident(
                    organization=org,
                    service=service,
                    environment=env,
                    monitoring_module=CanonicalModule.SOFTWARE,
                    title="Invalid closed without ts",
                    severity=LogEvent.Severity.ERROR,
                    status=Incident.Status.CLOSED,
                    correlation_key="",
                    closed_at=None,
                )
            ]
        )

    # chk_incident_assignee_pair: assigned_to without assigned_membership rejected at DB layer
    with pytest.raises(IntegrityError), transaction.atomic():
        Incident.objects.bulk_create(
            [
                Incident(
                    organization=org,
                    service=service,
                    environment=env,
                    monitoring_module=CanonicalModule.SOFTWARE,
                    title="Invalid assignee pair",
                    severity=LogEvent.Severity.ERROR,
                    status=Incident.Status.OPEN,
                    assigned_to=owner,
                    assigned_membership=None,
                )
            ]
        )

    # Timeline event type check constraint
    with pytest.raises(IntegrityError), transaction.atomic():
        IncidentTimelineEvent.objects.bulk_create(
            [
                IncidentTimelineEvent(
                    organization=org,
                    incident=active_inc,
                    event_type="invalid_event_type",
                    summary="Invalid type",
                )
            ]
        )

    # PROTECT blocks deleting parent Service referenced by Incident
    with pytest.raises(ProtectedError):
        Service.objects.filter(pk=service.pk).delete()

    assert resolved_inc.id != closed_inc.id != active_inc.id
    assert Incident.objects.filter(organization=org, correlation_key=corr_key).count() == 3
    assert IncidentAlert.objects.filter(incident=active_inc).count() == 0


@pytest.mark.django_db(transaction=True)
def test_postgres_concurrent_otlp_alerts_correlate_into_single_incident() -> None:
    """Concurrent OTLP ERROR bursts produce 1 Alert and 1 active Incident with atomic counts."""
    _require_postgresql()
    owner, org, _, service, env = _bootstrap_org_service_env(
        email="pg-inc-otlp@logbridge.dev",
        org_slug="pg-inc-otlp",
    )
    integration, cred, secret = create_opentelemetry_integration(
        organization=org,
        actor=owner,
        service_id=service.id,
        environment_id=env.id,
        create_credential=True,
    )
    assert integration is not None and cred is not None and secret is not None
    bearer = f"Bearer {cred.key_id}.{secret}"

    rule = create_alert_rule(
        organization=org,
        actor=owner,
        service_id=service.id,
        environment_id=env.id,
        name="PG Incident Correlation Rule",
        rule_type=AlertRule.RuleType.EVENT_MATCH,
        severity=LogEvent.Severity.CRITICAL,
        condition_config={"source": "opentelemetry_otlp", "severity_in": ["error"]},
        cooldown_seconds=0,
    )

    now = timezone.now()
    workers = 4
    barrier = Barrier(workers)

    def _send_distinct_otlp_error(idx: int) -> int:
        close_old_connections()
        try:
            pb = _build_otlp_logs_protobuf(
                message=f"Concurrent gateway failure #{idx}",
                timestamp=now - timedelta(seconds=30 - idx),
                trace_hex=f"{idx + 1:02x}" * 16,
            )
            client = APIClient()
            barrier.wait(timeout=5)
            resp = client.post(
                "/api/v1/otlp/v1/logs",
                data=pb,
                content_type="application/x-protobuf",
                HTTP_AUTHORIZATION=bearer,
            )
            return resp.status_code
        finally:
            close_old_connections()

    with ThreadPoolExecutor(max_workers=workers) as pool:
        codes = list(pool.map(_send_distinct_otlp_error, range(workers)))

    assert codes == [200, 200, 200, 200]
    assert Alert.objects.filter(rule=rule).count() == 1
    assert Incident.objects.filter(organization=org, source_rule=rule).count() == 1
    incident = Incident.objects.get(organization=org, source_rule=rule)
    assert incident.occurrence_count == workers
    assert IncidentAlert.objects.filter(incident=incident).count() == 1
    assert IncidentTimelineEvent.objects.filter(incident=incident).count() == workers

