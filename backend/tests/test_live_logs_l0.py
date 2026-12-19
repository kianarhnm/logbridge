"""L0 Live Logs & Real-Time Telemetry Foundation backend tests.

Covers:
1. Deterministic historical keyset pagination ordered by (occurred_at DESC, id DESC)
   including identical occurred_at tie-breaking without skipped or duplicated rows.
2. Live-tail insertion progression ordered by (created_at ASC, id ASC) with bounded
   overlap recovery for late-arriving events (best-effort semantics documented).
3. Signed, expiring cursors bound to (organization, mode, filter_hash): rejects
   expired, tampered, cross-tenant, wrong-mode, and filter-mismatched cursors.
4. Strict structured attribute filter validation: blocks reserved, sensitive,
   unpaired, and ORM-lookup ('__') injection keys.
5. request_id and correlation_id search across structured attributes & source_event_id.
6. Freshness metadata honesty: no_data returns null timestamps/lag; delayed vs live.
7. Permission revocation and restricted Production scope revalidation on every poll.
8. Cross-tenant 404 isolation and read-side rate throttling (429 + Retry-After).
9. Full backward compatibility of legacy GET /telemetry/logs/.
"""

from __future__ import annotations

import hashlib
import json
from datetime import timedelta

import pytest
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.signing import TimestampSigner
from django.test import override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.models import User as AccountUser
from apps.accounts.tokens import issue_token_pair_for_user
from apps.monitoring.services import (
    activate_organization_module,
    assign_service_monitoring_module,
)
from apps.organizations.models import Organization, OrganizationMembership
from apps.rbac.catalog import CanonicalModule, ScopeType
from apps.rbac.resource_grant_services import (
    grant_environment_access,
    grant_service_access,
    revoke_environment_access,
)
from apps.rbac.services import (
    assign_role_to_membership,
    create_custom_role,
    sync_permission_catalog,
)
from apps.services.models import Environment, Service
from apps.services.services import create_environment, create_service
from apps.telemetry.live_logs import (
    CURSOR_SALT,
    CURSOR_VERSION,
    DELIVERY_SEMANTICS,
    TAIL_OVERLAP_SECONDS,
)
from apps.telemetry.models import LogEvent, RawTelemetryRecord
from apps.telemetry.services import create_ingestion_credential

User = get_user_model()


def _create_verified_user(*, email: str, password: str = "StrongLiveLog!2026") -> AccountUser:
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


def _setup_org_service_env(
    *,
    owner: AccountUser,
    org_slug: str,
    svc_slug: str = "payments-api",
    env_slug: str = "staging",
    env_type: str = Environment.EnvironmentType.STAGING,
    is_restricted: bool = False,
) -> tuple[Organization, Service, Environment, RawTelemetryRecord]:
    client = _auth_client(owner)
    org = Organization.objects.filter(slug=org_slug).first()
    if org is None:
        resp = client.post(
            "/api/v1/organizations/",
            {"name": org_slug.replace("-", " ").title(), "slug": org_slug},
            format="json",
        )
        assert resp.status_code == 201
        org = Organization.objects.get(slug=org_slug)
        activate_organization_module(
            organization=org,
            actor=owner,
            module_code=CanonicalModule.SOFTWARE,
        )

    svc = Service.objects.filter(organization=org, slug=svc_slug).first()
    if svc is None:
        svc = create_service(
            organization=org,
            actor=owner,
            name=svc_slug.replace("-", " ").title(),
            slug=svc_slug,
        )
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
        name=env_slug.title(),
        slug=env_slug,
        environment_type=env_type,
        is_restricted=is_restricted,
    )
    cred, _ = create_ingestion_credential(
        organization=org,
        actor=owner,
        service_id=svc.id,
        environment_id=env.id,
        name=f"{svc_slug}-{env_slug}-cred",
    )
    raw_bytes = json.dumps({"event": "seed"}).encode("utf-8")
    raw = RawTelemetryRecord.objects.create(
        organization=org,
        credential=cred,
        monitoring_module=CanonicalModule.SOFTWARE,
        service=svc,
        environment=env,
        source_identifier="generic_webhook",
        received_at=timezone.now(),
        payload_bytes=len(raw_bytes),
        payload={"event": "seed"},
        payload_hash=hashlib.sha256(raw_bytes).hexdigest(),
        processing_status=RawTelemetryRecord.ProcessingStatus.PROCESSED,
    )
    return org, svc, env, raw


def _mk_log(
    *,
    org: Organization,
    svc: Service,
    env: Environment,
    raw: RawTelemetryRecord,
    msg: str,
    occurred_at,
    created_at=None,
    severity: str = LogEvent.Severity.INFO,
    event_type: str = "app.log",
    source_event_id: str = "",
    attributes: dict | None = None,
) -> LogEvent:
    fp = hashlib.sha256(f"{org.id}:{svc.id}:{env.id}:{msg}:{occurred_at.isoformat()}".encode()).hexdigest()
    ev = LogEvent.objects.create(
        organization=org,
        service=svc,
        environment=env,
        raw_record=raw,
        monitoring_module=CanonicalModule.SOFTWARE,
        source="generic_webhook",
        source_event_id=source_event_id,
        event_type=event_type,
        severity=severity,
        message=msg,
        occurred_at=occurred_at,
        received_at=created_at or occurred_at,
        attributes=attributes or {},
        fingerprint=fp,
    )
    if created_at is not None:
        LogEvent.objects.filter(pk=ev.pk).update(created_at=created_at)
        ev.refresh_from_db()
    return ev


@pytest.mark.django_db
def test_history_pagination_is_deterministic_with_identical_timestamps() -> None:
    """History mode paginates strictly by (occurred_at DESC, id DESC) without drops or duplicates."""
    cache.clear()
    sync_permission_catalog()
    owner = _create_verified_user(email="l0.hist@example.com")
    org, svc, env, raw = _setup_org_service_env(owner=owner, org_slug="l0-hist-org")
    client = _auth_client(owner)

    same_ts = timezone.now() - timedelta(minutes=5)
    created_ids: list[str] = []
    for idx in range(5):
        ev = _mk_log(
            org=org,
            svc=svc,
            env=env,
            raw=raw,
            msg=f"tie-event-{idx}",
            occurred_at=same_ts,
            created_at=same_ts + timedelta(seconds=idx),
        )
        created_ids.append(str(ev.id))

    collected: list[str] = []
    cursor: str | None = None
    pages = 0
    while True:
        params = {"mode": "history", "limit": 2}
        if cursor:
            params["cursor"] = cursor
        resp = client.get(f"/api/v1/organizations/{org.slug}/telemetry/logs/stream/", params)
        assert resp.status_code == 200
        body = resp.json()
        assert body["delivery_semantics"] == DELIVERY_SEMANTICS
        assert body["mode"] == "history"
        collected.extend(item["id"] for item in body["results"])
        pages += 1
        if not body["has_more"]:
            assert body["next_cursor"] is None
            break
        cursor = body["next_cursor"]
        assert cursor is not None

    assert pages == 3
    assert len(collected) == 5
    assert set(collected) == set(created_ids)
    assert collected == sorted(created_ids, reverse=True)


@pytest.mark.django_db
def test_live_tail_recovers_late_arriving_events_via_overlap() -> None:
    """Live tail polls (created_at, id) with bounded overlap so older occurred_at inserts are surfaced."""
    cache.clear()
    sync_permission_catalog()
    owner = _create_verified_user(email="l0.tail@example.com")
    org, svc, env, raw = _setup_org_service_env(owner=owner, org_slug="l0-tail-org")
    client = _auth_client(owner)

    now = timezone.now()
    e1 = _mk_log(
        org=org,
        svc=svc,
        env=env,
        raw=raw,
        msg="initial-event",
        occurred_at=now - timedelta(seconds=10),
        created_at=now - timedelta(seconds=3),
    )

    init_resp = client.get(
        f"/api/v1/organizations/{org.slug}/telemetry/logs/stream/",
        {"mode": "history", "limit": 10},
    )
    assert init_resp.status_code == 200
    init_body = init_resp.json()
    assert init_body["tail_cursor"] is not None
    assert init_body["freshness"]["status"] == "live"
    assert init_body["freshness"]["newest_created_at"] is not None
    assert init_body["freshness"]["ingestion_lag_seconds"] is not None

    # Late-arriving event: occurred 2 minutes ago, inserted right now
    e_late = _mk_log(
        org=org,
        svc=svc,
        env=env,
        raw=raw,
        msg="late-arriving-event",
        occurred_at=now - timedelta(minutes=2),
        created_at=now - timedelta(seconds=1),
        severity=LogEvent.Severity.ERROR,
    )

    tail_resp = client.get(
        f"/api/v1/organizations/{org.slug}/telemetry/logs/stream/",
        {"mode": "tail", "cursor": init_body["tail_cursor"], "limit": 50},
    )
    assert tail_resp.status_code == 200
    tail_body = tail_resp.json()
    assert tail_body["overlap_seconds"] == TAIL_OVERLAP_SECONDS
    returned_ids = [item["id"] for item in tail_body["results"]]
    assert str(e_late.id) in returned_ids
    # Bounded overlap may also include e1; client deduplicates by ID
    assert str(e1.id) in returned_ids


@pytest.mark.django_db
def test_signed_cursor_rejects_tamper_cross_tenant_mode_and_filter_mismatch() -> None:
    """Cursors fail closed on tampering, cross-org replay, mode mismatch, and filter drift."""
    cache.clear()
    sync_permission_catalog()
    owner_a = _create_verified_user(email="l0.cur.a@example.com")
    owner_b = _create_verified_user(email="l0.cur.b@example.com")
    org_a, svc_a, env_a, raw_a = _setup_org_service_env(owner=owner_a, org_slug="l0-cur-a")
    org_b, _, _, _ = _setup_org_service_env(owner=owner_b, org_slug="l0-cur-b")
    client_a = _auth_client(owner_a)
    client_b = _auth_client(owner_b)

    now = timezone.now()
    for i in range(3):
        _mk_log(
            org=org_a,
            svc=svc_a,
            env=env_a,
            raw=raw_a,
            msg=f"cur-ev-{i}",
            occurred_at=now - timedelta(seconds=10 - i),
            created_at=now - timedelta(seconds=10 - i),
        )

    resp = client_a.get(
        f"/api/v1/organizations/{org_a.slug}/telemetry/logs/stream/",
        {"mode": "history", "limit": 1},
    )
    assert resp.status_code == 200
    hist_cursor = resp.json()["next_cursor"]
    tail_cursor = resp.json()["tail_cursor"]
    assert hist_cursor and tail_cursor

    # 1. Tampered cursor
    assert (
        client_a.get(
            f"/api/v1/organizations/{org_a.slug}/telemetry/logs/stream/",
            {"mode": "history", "cursor": hist_cursor + "tamper"},
        ).status_code
        == 400
    )
    # 2. Cross-tenant cursor replay
    assert (
        client_b.get(
            f"/api/v1/organizations/{org_b.slug}/telemetry/logs/stream/",
            {"mode": "history", "cursor": hist_cursor},
        ).status_code
        == 400
    )
    # 3. Wrong mode (history cursor used in tail mode)
    assert (
        client_a.get(
            f"/api/v1/organizations/{org_a.slug}/telemetry/logs/stream/",
            {"mode": "tail", "cursor": hist_cursor},
        ).status_code
        == 400
    )
    # 4. Filter mismatch
    assert (
        client_a.get(
            f"/api/v1/organizations/{org_a.slug}/telemetry/logs/stream/",
            {"mode": "history", "cursor": hist_cursor, "severity": "error"},
        ).status_code
        == 400
    )
    # 5. Malformed cursor version signed with valid key
    signer = TimestampSigner(salt=CURSOR_SALT)
    bad_ver_cursor = signer.sign_object({"v": CURSOR_VERSION + 99, "org": str(org_a.id)})
    assert (
        client_a.get(
            f"/api/v1/organizations/{org_a.slug}/telemetry/logs/stream/",
            {"mode": "history", "cursor": bad_ver_cursor},
        ).status_code
        == 400
    )


@pytest.mark.django_db
def test_structured_attribute_request_id_correlation_id_and_freshness_no_data() -> None:
    """Validates strict attribute filters, request_id/correlation_id search, and honest no_data freshness."""
    cache.clear()
    sync_permission_catalog()
    owner = _create_verified_user(email="l0.flt@example.com")
    org, svc, env, raw = _setup_org_service_env(owner=owner, org_slug="l0-flt-org")
    client = _auth_client(owner)

    # Honest no_data freshness before any events exist
    empty_resp = client.get(f"/api/v1/organizations/{org.slug}/telemetry/logs/stream/")
    assert empty_resp.status_code == 200
    empty_body = empty_resp.json()
    assert empty_body["results"] == []
    assert empty_body["tail_cursor"] is None
    assert empty_body["freshness"]["status"] == "no_data"
    assert empty_body["freshness"]["newest_occurred_at"] is None
    assert empty_body["freshness"]["newest_created_at"] is None
    assert empty_body["freshness"]["ingestion_lag_seconds"] is None

    now = timezone.now()
    _mk_log(
        org=org,
        svc=svc,
        env=env,
        raw=raw,
        msg="Checkout failed",
        occurred_at=now - timedelta(minutes=1),
        created_at=now - timedelta(minutes=5),
        severity=LogEvent.Severity.ERROR,
        source_event_id="evt-req-1",
        attributes={
            "request_id": "req-abc-123",
            "correlation_id": "corr-xyz-999",
            "http.route": "/api/checkout",
        },
    )

    # Delayed freshness (>60s ingestion lag)
    delayed = client.get(f"/api/v1/organizations/{org.slug}/telemetry/logs/stream/").json()
    assert delayed["freshness"]["status"] == "delayed"

    # request_id, correlation_id, and safe structured attribute filter
    r1 = client.get(
        f"/api/v1/organizations/{org.slug}/telemetry/logs/stream/",
        {"request_id": "req-abc-123"},
    )
    assert r1.status_code == 200 and len(r1.json()["results"]) == 1

    r2 = client.get(
        f"/api/v1/organizations/{org.slug}/telemetry/logs/stream/",
        {"correlation_id": "corr-xyz-999"},
    )
    assert r2.status_code == 200 and len(r2.json()["results"]) == 1

    r3 = client.get(
        f"/api/v1/organizations/{org.slug}/telemetry/logs/stream/",
        {"attr_key": "http.route", "attr_value": "/api/checkout"},
    )
    assert r3.status_code == 200 and len(r3.json()["results"]) == 1

    # Strict rejection of unpaired, reserved, sensitive, and ORM lookup-injection attribute keys
    for bad_params in (
        {"attr_key": "http.route"},
        {"attr_value": "/api/checkout"},
        {"attr_key": "password", "attr_value": "x"},
        {"attr_key": "api_key_hash", "attr_value": "x"},
        {"attr_key": "organization_id", "attr_value": str(org.id)},
        {"attr_key": "foo__iregex", "attr_value": ".*"},
    ):
        assert (
            client.get(
                f"/api/v1/organizations/{org.slug}/telemetry/logs/stream/",
                bad_params,
            ).status_code
            == 400
        )

    # Legacy /telemetry/logs/ endpoint remains backward-compatible with new filters
    legacy = client.get(
        f"/api/v1/organizations/{org.slug}/telemetry/logs/",
        {"request_id": "req-abc-123", "attr_key": "http.route", "attr_value": "/api/checkout"},
    )
    assert legacy.status_code == 200
    assert "results" in legacy.json()
    assert len(legacy.json()["results"]) == 1


@pytest.mark.django_db
def test_stream_revalidates_restricted_production_revocation_and_cross_tenant_404() -> None:
    """Every tail poll revalidates RBAC and restricted Production grants; revoked access fails closed."""
    cache.clear()
    sync_permission_catalog()
    owner = _create_verified_user(email="l0.sec.owner@example.com")
    member = _create_verified_user(email="l0.sec.member@example.com")
    outsider = _create_verified_user(email="l0.sec.out@example.com")

    org, svc, prod_env, raw = _setup_org_service_env(
        owner=owner,
        org_slug="l0-sec-org",
        svc_slug="billing-api",
        env_slug="production",
        env_type=Environment.EnvironmentType.PRODUCTION,
        is_restricted=True,
    )
    now = timezone.now()
    _mk_log(
        org=org,
        svc=svc,
        env=prod_env,
        raw=raw,
        msg="prod-secret-op",
        occurred_at=now - timedelta(seconds=2),
        created_at=now - timedelta(seconds=2),
    )

    mem = OrganizationMembership.objects.create(
        organization=org,
        user=member,
        status=OrganizationMembership.Status.ACTIVE,
        is_owner=False,
        joined_at=now,
    )
    org_role = create_custom_role(
        organization=org,
        actor=owner,
        name="L0 Org Viewer",
        permission_codes=["organization.view"],
    )
    assign_role_to_membership(organization=org, actor=owner, membership_id=mem.id, role_id=org_role.id)

    svc_role = create_custom_role(
        organization=org,
        actor=owner,
        name="L0 Svc Logs",
        scope_type=ScopeType.SERVICE,
        permission_codes=["service.view", "telemetry.logs.view"],
    )
    grant_service_access(
        organization=org,
        actor=owner,
        service_id=svc.id,
        organization_membership_id=mem.id,
        role_ids=[svc_role.id],
    )
    env_role = create_custom_role(
        organization=org,
        actor=owner,
        name="L0 Prod Logs",
        scope_type=ScopeType.ENVIRONMENT,
        permission_codes=["environment.view", "telemetry.logs.view"],
    )
    env_grant = grant_environment_access(
        organization=org,
        actor=owner,
        environment_id=prod_env.id,
        organization_membership_id=mem.id,
        role_ids=[env_role.id],
    )

    mem_client = _auth_client(member)
    ok_resp = mem_client.get(
        f"/api/v1/organizations/{org.slug}/telemetry/logs/stream/",
        {"service_id": str(svc.id), "environment_id": str(prod_env.id)},
    )
    assert ok_resp.status_code == 200
    assert len(ok_resp.json()["results"]) == 1
    saved_tail_cursor = ok_resp.json()["tail_cursor"]

    # Revoke restricted production grant -> next poll MUST be denied immediately
    revoke_environment_access(
        organization=org,
        actor=owner,
        environment_id=prod_env.id,
        grant_id=env_grant.id,
    )
    denied_resp = mem_client.get(
        f"/api/v1/organizations/{org.slug}/telemetry/logs/stream/",
        {
            "mode": "tail",
            "cursor": saved_tail_cursor,
            "service_id": str(svc.id),
            "environment_id": str(prod_env.id),
        },
    )
    assert denied_resp.status_code == 403

    # Outsider gets 404 (no tenant enumeration)
    assert (
        _auth_client(outsider)
        .get(f"/api/v1/organizations/{org.slug}/telemetry/logs/stream/")
        .status_code
        == 404
    )


@pytest.mark.django_db
@override_settings(
    REST_FRAMEWORK={
        "DEFAULT_SCHEMA_CLASS": "drf_spectacular.openapi.AutoSchema",
        "DEFAULT_PAGINATION_CLASS": "apps.core.pagination.StandardResultsSetPagination",
        "PAGE_SIZE": 25,
        "EXCEPTION_HANDLER": "apps.core.exceptions.logbridge_exception_handler",
        "DEFAULT_AUTHENTICATION_CLASSES": [
            "apps.accounts.authentication.LogBridgeJWTAuthentication",
        ],
        "DEFAULT_PERMISSION_CLASSES": [
            "rest_framework.permissions.IsAuthenticated",
        ],
        "DEFAULT_RENDERER_CLASSES": [
            "rest_framework.renderers.JSONRenderer",
        ],
        "DEFAULT_THROTTLE_RATES": {
            "telemetry_logs_read": "2/minute",
        },
    }
)
def test_stream_endpoint_read_side_throttling() -> None:
    """Read-side throttle returns 429 with Retry-After once rate is exceeded."""
    cache.clear()
    sync_permission_catalog()
    owner = _create_verified_user(email="l0.rate@example.com")
    org, _, _, _ = _setup_org_service_env(owner=owner, org_slug="l0-rate-org")
    client = _auth_client(owner)

    url = f"/api/v1/organizations/{org.slug}/telemetry/logs/stream/"
    assert client.get(url).status_code == 200
    assert client.get(url).status_code == 200
    throttled = client.get(url)
    assert throttled.status_code == 429
    assert "Retry-After" in throttled.headers
