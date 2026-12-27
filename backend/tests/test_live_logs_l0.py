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
from django.conf import settings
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
    TAIL_CURSOR_VERSION,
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
    assert empty_body["truncated"] is False
    assert empty_body["scan_limit"] == 50
    assert empty_body["data_completeness"] == "complete"
    assert empty_body["retrieval_window"]["mode"] == "history"
    assert empty_body["cursor_state"]["used_cursor"] is False
    assert empty_body["cursor_state"]["next_cursor_present"] is False
    assert empty_body["cursor_state"]["tail_cursor_present"] is False
    assert empty_body["request_id"] == empty_resp.headers.get("X-Correlation-ID") or empty_body["request_id"] is None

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
        **settings.REST_FRAMEWORK,
        "DEFAULT_THROTTLE_RATES": {
            **settings.REST_FRAMEWORK["DEFAULT_THROTTLE_RATES"],
            "telemetry_logs_read": "2/minute",
        },
    }
)
def test_stream_endpoint_read_side_throttling() -> None:
    """Read-side throttle returns 429 with Retry-After once rate is exceeded."""
    cache.clear()
    sync_permission_catalog()
    owner = _create_verified_user(email="l0.rate@example.com")
    other_owner = _create_verified_user(email="l0.rate.other@example.com")
    org, _, _, _ = _setup_org_service_env(owner=owner, org_slug="l0-rate-org")
    other_org, _, _, _ = _setup_org_service_env(owner=other_owner, org_slug="l0-rate-other-org")
    client = _auth_client(owner)
    other_client = _auth_client(other_owner)

    url = f"/api/v1/organizations/{org.slug}/telemetry/logs/stream/"
    assert client.get(url).status_code == 200
    assert client.get(url).status_code == 200
    throttled = client.get(url)
    assert throttled.status_code == 429
    assert "Retry-After" in throttled.headers
    # Different user + org bucket remains unaffected by the first bucket's limit.
    assert (
        other_client.get(f"/api/v1/organizations/{other_org.slug}/telemetry/logs/stream/").status_code
        == 200
    )


@pytest.mark.django_db
def test_l1_tail_identical_timestamps_tie_breaking_without_drops_or_dupes() -> None:
    """L1 composite (created_at, id) drains identical-timestamp bursts deterministically."""
    cache.clear()
    sync_permission_catalog()
    owner = _create_verified_user(email="l1.ties@example.com")
    org, svc, env, raw = _setup_org_service_env(owner=owner, org_slug="l1-ties-org")
    client = _auth_client(owner)

    now = timezone.now()
    seed_ts = now - timedelta(seconds=3)
    burst_ts = now - timedelta(seconds=2)

    _mk_log(
        org=org,
        svc=svc,
        env=env,
        raw=raw,
        msg="seed-before-burst",
        occurred_at=seed_ts,
        created_at=seed_ts,
    )
    init_resp = client.get(
        f"/api/v1/organizations/{org.slug}/telemetry/logs/stream/",
        {"mode": "history", "limit": 5},
    )
    assert init_resp.status_code == 200
    cursor = init_resp.json()["tail_cursor"]
    assert cursor is not None

    burst_ids: list[str] = []
    for idx in range(7):
        ev = _mk_log(
            org=org,
            svc=svc,
            env=env,
            raw=raw,
            msg=f"same-ts-burst-{idx}",
            occurred_at=burst_ts,
            created_at=burst_ts,
        )
        burst_ids.append(str(ev.id))

    seen_in_backlog: list[str] = []
    states: list[str] = []
    pages = 0
    while True:
        pages += 1
        assert pages <= 10, "Infinite tail pagination loop detected"
        resp = client.get(
            f"/api/v1/organizations/{org.slug}/telemetry/logs/stream/",
            {"mode": "tail", "cursor": cursor, "limit": 2},
        )
        assert resp.status_code == 200
        body = resp.json()
        states.append(body["tail_state"])
        assert body["backlog_pages_remaining"] is None
        assert body["cursor_state"]["version"] == TAIL_CURSOR_VERSION
        batch_ids = [item["id"] for item in body["results"]]
        if pages > 1:
            # Strict composite keyset paging produces zero boundary overlap.
            assert set(batch_ids).isdisjoint(seen_in_backlog)
        seen_in_backlog.extend(batch_ids)
        cursor = body["tail_cursor"]
        if not body["backlog_remaining"]:
            assert body["tail_truncated"] is False
            assert body["data_completeness"] == "best_effort_complete"
            break
        assert body["tail_truncated"] is True
        assert body["data_completeness"] == "partial"

    assert states[0] == "backlog_detected"
    assert "backlog_paging" in states
    assert states[-1] == "backlog_drained"
    assert set(burst_ids).issubset(set(seen_in_backlog))
    assert seen_in_backlog == sorted(seen_in_backlog, key=lambda eid: (burst_ts if eid in burst_ids else seed_ts, eid))

    # Post-drain poll must advance forward without re-reading the drained burst.
    post_resp = client.get(
        f"/api/v1/organizations/{org.slug}/telemetry/logs/stream/",
        {"mode": "tail", "cursor": cursor, "limit": 2},
    )
    assert post_resp.status_code == 200
    post_body = post_resp.json()
    assert post_body["results"] == []
    assert post_body["tail_state"] == "late_arrival_recovery"
    assert post_body["backlog_remaining"] is False


@pytest.mark.django_db
def test_l1_tail_large_burst_within_overlap_window_drains_completely() -> None:
    """Burst exceeding max response limit inside TAIL_OVERLAP_SECONDS drains across pages without looping."""
    cache.clear()
    sync_permission_catalog()
    owner = _create_verified_user(email="l1.burst@example.com")
    org, svc, env, raw = _setup_org_service_env(owner=owner, org_slug="l1-burst-org")
    client = _auth_client(owner)

    now = timezone.now()
    base_ts = now - timedelta(seconds=4)
    expected_ids: set[str] = set()
    for idx in range(25):
        ts = base_ts + timedelta(milliseconds=idx * 100)
        ev = _mk_log(
            org=org,
            svc=svc,
            env=env,
            raw=raw,
            msg=f"burst-item-{idx}",
            occurred_at=ts,
            created_at=ts,
        )
        expected_ids.add(str(ev.id))

    cursor: str | None = None
    collected: list[str] = []
    pages = 0
    while True:
        pages += 1
        assert pages <= 10, "Burst drain exceeded expected page bound"
        params = {"mode": "tail", "limit": 10}
        if cursor:
            params["cursor"] = cursor
        resp = client.get(f"/api/v1/organizations/{org.slug}/telemetry/logs/stream/", params)
        assert resp.status_code == 200
        body = resp.json()
        collected.extend(item["id"] for item in body["results"])
        cursor = body["tail_cursor"]
        if not body["backlog_remaining"]:
            assert body["tail_state"] == "backlog_drained"
            break

    assert len(collected) == 25
    assert len(set(collected)) == 25
    assert set(collected) == expected_ids
    assert pages == 3


@pytest.mark.django_db
def test_l1_tail_recovers_late_arriving_older_created_at_in_steady_mode() -> None:
    """Late-inserted event with older created_at inside TAIL_OVERLAP_SECONDS is recovered in steady phase."""
    cache.clear()
    sync_permission_catalog()
    owner = _create_verified_user(email="l1.late@example.com")
    org, svc, env, raw = _setup_org_service_env(owner=owner, org_slug="l1-late-org")
    client = _auth_client(owner)

    now = timezone.now()
    e_newer = _mk_log(
        org=org,
        svc=svc,
        env=env,
        raw=raw,
        msg="already-delivered-newer",
        occurred_at=now - timedelta(seconds=1),
        created_at=now - timedelta(seconds=1),
    )
    init_body = client.get(
        f"/api/v1/organizations/{org.slug}/telemetry/logs/stream/",
        {"mode": "history", "limit": 10},
    ).json()
    tail_cursor = init_body["tail_cursor"]

    # Insert event with created_at 2s earlier than cursor watermark (within 5s overlap).
    e_older_skew = _mk_log(
        org=org,
        svc=svc,
        env=env,
        raw=raw,
        msg="late-skewed-older-created-at",
        occurred_at=now - timedelta(seconds=3),
        created_at=now - timedelta(seconds=3),
    )
    resp = client.get(
        f"/api/v1/organizations/{org.slug}/telemetry/logs/stream/",
        {"mode": "tail", "cursor": tail_cursor, "limit": 50},
    )
    assert resp.status_code == 200
    body = resp.json()
    returned_ids = {item["id"] for item in body["results"]}
    assert str(e_older_skew.id) in returned_ids
    assert str(e_newer.id) in returned_ids


@pytest.mark.django_db
def test_l1_tail_cursor_integrity_cross_service_and_v1_upgrade() -> None:
    """Rejects tampered/cross-service/malformed v2 cursors and upgrades valid legacy v1 tail cursors."""
    cache.clear()
    sync_permission_catalog()
    owner = _create_verified_user(email="l1.sec@example.com")
    org, svc_a, env_a, raw_a = _setup_org_service_env(
        owner=owner, org_slug="l1-sec-org", svc_slug="svc-alpha"
    )
    svc_b = create_service(organization=org, actor=owner, name="Svc Beta", slug="svc-beta")
    client = _auth_client(owner)

    now = timezone.now()
    ev = _mk_log(
        org=org,
        svc=svc_a,
        env=env_a,
        raw=raw_a,
        msg="scoped-log",
        occurred_at=now - timedelta(seconds=2),
        created_at=now - timedelta(seconds=2),
    )
    init = client.get(
        f"/api/v1/organizations/{org.slug}/telemetry/logs/stream/",
        {"mode": "history", "service_id": str(svc_a.id)},
    ).json()
    scoped_cursor = init["tail_cursor"]
    assert scoped_cursor is not None

    # Cross-service replay rejected (filter_hash mismatch).
    assert (
        client.get(
            f"/api/v1/organizations/{org.slug}/telemetry/logs/stream/",
            {"mode": "tail", "service_id": str(svc_b.id), "cursor": scoped_cursor},
        ).status_code
        == 400
    )

    signer = TimestampSigner(salt=CURSOR_SALT)
    filter_hash_empty = hashlib.sha256(
        json.dumps(
            {"environment_id": "", "filters": {}, "service_id": "", "since": "", "until": ""},
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
    ).hexdigest()

    # Invalid phase and boolean burst_pages rejected.
    bad_phase = signer.sign_object(
        {
            "v": TAIL_CURSOR_VERSION,
            "org": str(org.id),
            "mode": "tail",
            "fh": filter_hash_empty,
            "ts": now.isoformat(),
            "id": str(ev.id),
            "wm": now.isoformat(),
            "phase": "bogus",
            "bp": 0,
            "br": 0,
        }
    )
    assert (
        client.get(
            f"/api/v1/organizations/{org.slug}/telemetry/logs/stream/",
            {"mode": "tail", "cursor": bad_phase},
        ).status_code
        == 400
    )
    bool_bp = signer.sign_object(
        {
            "v": TAIL_CURSOR_VERSION,
            "org": str(org.id),
            "mode": "tail",
            "fh": filter_hash_empty,
            "ts": now.isoformat(),
            "id": str(ev.id),
            "wm": now.isoformat(),
            "phase": "backlog",
            "bp": True,
            "br": 0,
        }
    )
    assert (
        client.get(
            f"/api/v1/organizations/{org.slug}/telemetry/logs/stream/",
            {"mode": "tail", "cursor": bool_bp},
        ).status_code
        == 400
    )

    # Legacy v1 tail cursor is accepted and upgraded to v2.
    legacy_v1 = signer.sign_object(
        {
            "v": CURSOR_VERSION,
            "org": str(org.id),
            "mode": "tail",
            "fh": filter_hash_empty,
            "ts": ev.created_at.isoformat(),
            "id": str(ev.id),
        }
    )
    upgraded_resp = client.get(
        f"/api/v1/organizations/{org.slug}/telemetry/logs/stream/",
        {"mode": "tail", "cursor": legacy_v1},
    )
    assert upgraded_resp.status_code == 200
    assert upgraded_resp.json()["cursor_state"]["version"] == TAIL_CURSOR_VERSION


@pytest.mark.django_db
def test_l1_tail_scan_budget_exhaustion_is_resumable_and_truthful(monkeypatch) -> None:
    """When per-cycle scan budget is reached, reports partial honestly and preserves continuation."""
    import apps.telemetry.live_logs as live_logs_mod

    cache.clear()
    sync_permission_catalog()
    owner = _create_verified_user(email="l1.budget@example.com")
    org, svc, env, raw = _setup_org_service_env(owner=owner, org_slug="l1-budget-org")
    client = _auth_client(owner)

    monkeypatch.setattr(live_logs_mod, "MAX_TAIL_BACKLOG_PAGES_PER_CYCLE", 2)
    monkeypatch.setattr(live_logs_mod, "MAX_TAIL_BURST_SCAN_ROWS", 100)

    now = timezone.now()
    base_ts = now - timedelta(seconds=4)
    expected_ids: set[str] = set()
    for idx in range(7):
        ts = base_ts + timedelta(milliseconds=idx * 100)
        ev = _mk_log(
            org=org,
            svc=svc,
            env=env,
            raw=raw,
            msg=f"budget-ev-{idx}",
            occurred_at=ts,
            created_at=ts,
        )
        expected_ids.add(str(ev.id))

    p1 = client.get(
        f"/api/v1/organizations/{org.slug}/telemetry/logs/stream/",
        {"mode": "tail", "limit": 2},
    ).json()
    assert p1["tail_state"] == "backlog_detected"
    assert p1["scan_budget_exhausted"] is False
    assert p1["backlog_remaining"] is True

    p2 = client.get(
        f"/api/v1/organizations/{org.slug}/telemetry/logs/stream/",
        {"mode": "tail", "cursor": p1["tail_cursor"], "limit": 2},
    ).json()
    assert p2["tail_state"] == "scan_limit_reached"
    assert p2["scan_budget_exhausted"] is True
    assert p2["backlog_remaining"] is True
    assert p2["data_completeness"] == "partial"

    # Resume safely from continuation cursor and retrieve remaining records.
    collected = [item["id"] for item in p1["results"]] + [item["id"] for item in p2["results"]]
    cursor = p2["tail_cursor"]
    for _ in range(5):
        resp = client.get(
            f"/api/v1/organizations/{org.slug}/telemetry/logs/stream/",
            {"mode": "tail", "cursor": cursor, "limit": 2},
        ).json()
        collected.extend(item["id"] for item in resp["results"])
        cursor = resp["tail_cursor"]
        if not resp["backlog_remaining"]:
            assert resp["tail_state"] == "backlog_drained"
            break

    assert set(collected) == expected_ids
    assert len(collected) == 7


@pytest.mark.django_db
def test_l1_tail_burst_exceeding_max_stream_limit_drains_completely() -> None:
    """Burst > MAX_STREAM_LIMIT (220 rows within 5s) drains across pages with zero drops/dupes."""
    from apps.telemetry.live_logs import MAX_STREAM_LIMIT

    cache.clear()
    sync_permission_catalog()
    owner = _create_verified_user(email="l1.maxburst@example.com")
    org, svc, env, raw = _setup_org_service_env(owner=owner, org_slug="l1-maxburst-org")
    client = _auth_client(owner)

    now = timezone.now()
    base_ts = now - timedelta(seconds=4)
    total_events = MAX_STREAM_LIMIT + 20
    to_create: list[LogEvent] = []
    for idx in range(total_events):
        ts = base_ts + timedelta(milliseconds=idx * 10)
        fp = hashlib.sha256(f"{org.id}:maxburst:{idx}".encode()).hexdigest()
        to_create.append(
            LogEvent(
                organization=org,
                service=svc,
                environment=env,
                raw_record=raw,
                monitoring_module=CanonicalModule.SOFTWARE,
                source="generic_webhook",
                event_type="app.log",
                severity=LogEvent.Severity.INFO,
                message=f"max-burst-{idx}",
                occurred_at=ts,
                received_at=ts,
                attributes={},
                fingerprint=fp,
            )
        )
    created = LogEvent.objects.bulk_create(to_create)
    for idx, ev in enumerate(created):
        ts = base_ts + timedelta(milliseconds=idx * 10)
        LogEvent.objects.filter(pk=ev.pk).update(created_at=ts)
    expected_ids = {str(ev.id) for ev in created}

    p1 = client.get(
        f"/api/v1/organizations/{org.slug}/telemetry/logs/stream/",
        {"mode": "tail", "limit": MAX_STREAM_LIMIT},
    ).json()
    assert len(p1["results"]) == MAX_STREAM_LIMIT
    assert p1["tail_state"] == "backlog_detected"
    assert p1["tail_truncated"] is True
    assert p1["backlog_remaining"] is True
    assert p1["data_completeness"] == "partial"

    p2 = client.get(
        f"/api/v1/organizations/{org.slug}/telemetry/logs/stream/",
        {"mode": "tail", "cursor": p1["tail_cursor"], "limit": MAX_STREAM_LIMIT},
    ).json()
    assert len(p2["results"]) == 20
    assert p2["tail_state"] == "backlog_drained"
    assert p2["tail_truncated"] is False
    assert p2["backlog_remaining"] is False
    assert p2["data_completeness"] == "best_effort_complete"

    ids_p1 = [item["id"] for item in p1["results"]]
    ids_p2 = [item["id"] for item in p2["results"]]
    assert set(ids_p1).isdisjoint(ids_p2)
    assert set(ids_p1) | set(ids_p2) == expected_ids


@pytest.mark.django_db
def test_l1_tail_v2_cursor_rejects_tamper_cross_org_filter_drift_version_and_expiry() -> None:
    """Explicitly covers tamper, cross-org, incompatible filter, unsupported version, and age expiry."""
    cache.clear()
    sync_permission_catalog()
    owner_a = _create_verified_user(email="l1.mat.a@example.com")
    owner_b = _create_verified_user(email="l1.mat.b@example.com")
    org_a, svc_a, env_a, raw_a = _setup_org_service_env(owner=owner_a, org_slug="l1-mat-a")
    org_b, _, _, _ = _setup_org_service_env(owner=owner_b, org_slug="l1-mat-b")
    client_a = _auth_client(owner_a)
    client_b = _auth_client(owner_b)

    now = timezone.now()
    ev = _mk_log(
        org=org_a,
        svc=svc_a,
        env=env_a,
        raw=raw_a,
        msg="matrix-event",
        occurred_at=now - timedelta(seconds=2),
        created_at=now - timedelta(seconds=2),
    )
    cursor_a = client_a.get(
        f"/api/v1/organizations/{org_a.slug}/telemetry/logs/stream/",
        {"mode": "history", "limit": 10},
    ).json()["tail_cursor"]
    assert cursor_a is not None

    # 1. Modified signature
    assert (
        client_a.get(
            f"/api/v1/organizations/{org_a.slug}/telemetry/logs/stream/",
            {"mode": "tail", "cursor": cursor_a + "X"},
        ).status_code
        == 400
    )
    # 2. Cross-organization replay
    assert (
        client_b.get(
            f"/api/v1/organizations/{org_b.slug}/telemetry/logs/stream/",
            {"mode": "tail", "cursor": cursor_a},
        ).status_code
        == 400
    )
    # 3. Incompatible filter drift
    assert (
        client_a.get(
            f"/api/v1/organizations/{org_a.slug}/telemetry/logs/stream/",
            {"mode": "tail", "cursor": cursor_a, "severity": "error"},
        ).status_code
        == 400
    )
    # 4. Unsupported version on tail mode
    signer = TimestampSigner(salt=CURSOR_SALT)
    bad_ver = signer.sign_object({"v": TAIL_CURSOR_VERSION + 97, "org": str(org_a.id), "mode": "tail"})
    assert (
        client_a.get(
            f"/api/v1/organizations/{org_a.slug}/telemetry/logs/stream/",
            {"mode": "tail", "cursor": bad_ver},
        ).status_code
        == 400
    )
    # 5. Anchor older than MAX_TAIL_LOOKBACK_MINUTES (60m) fails closed with cursor_expired
    stale_ts = now - timedelta(minutes=90)
    empty_fh = hashlib.sha256(
        json.dumps(
            {"environment_id": "", "filters": {}, "service_id": "", "since": "", "until": ""},
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
    ).hexdigest()
    old_cursor = signer.sign_object(
        {
            "v": TAIL_CURSOR_VERSION,
            "org": str(org_a.id),
            "mode": "tail",
            "fh": empty_fh,
            "ts": stale_ts.isoformat(),
            "id": str(ev.id),
            "wm": stale_ts.isoformat(),
            "phase": "steady",
            "bp": 0,
            "br": 0,
        }
    )
    expired_resp = client_a.get(
        f"/api/v1/organizations/{org_a.slug}/telemetry/logs/stream/",
        {"mode": "tail", "cursor": old_cursor},
    )
    assert expired_resp.status_code == 400


