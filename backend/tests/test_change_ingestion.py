"""Tests for Phase 4.8 CI/CD Change Event Ingestion (auth, idempotency, RBAC, API, core)."""

from __future__ import annotations

import json
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta

import pytest
from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import connections
from django.test import override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.models import User as AccountUser
from apps.accounts.tokens import issue_token_pair_for_user
from apps.changes.ingestion_core import (
    MAX_CHANGE_WEBHOOK_PAYLOAD_BYTES,
    ChangeIngestionValidationError,
    compute_webhook_signature,
    derive_webhook_signing_secret,
    hash_signing_secret,
    normalize_webhook_payload,
    sanitize_change_metadata,
    validate_deployment_url,
    verify_signing_secret_hash,
    verify_webhook_signature,
)
from apps.changes.models import (
    ChangeEvent,
    ChangeEventService,
    ChangeImpactAnalysis,
    ChangeIngestionCredential,
)
from apps.incidents.models import Incident
from apps.incidents.services import create_incident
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
from apps.rbac.services import (
    assign_role_to_membership,
    create_custom_role,
    sync_permission_catalog,
)
from apps.services.models import Environment, Service
from apps.services.services import create_environment, create_service
from apps.telemetry.models import LogEvent

User = get_user_model()
WEBHOOK_URL = "/api/v1/changes/webhooks/ingest/"


def _create_verified_user(*, email: str, password: str = "StrongIngestPass!2026") -> AccountUser:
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


def _sign_and_post(
    client: APIClient,
    *,
    key_id: str,
    signing_secret: str,
    payload: dict | bytes,
    timestamp: str | None = None,
    signature_override: str | None = None,
    content_type: str = "application/json",
    query: str = "",
):
    raw_body = payload if isinstance(payload, bytes) else json.dumps(payload).encode("utf-8")
    ts = timestamp if timestamp is not None else str(int(timezone.now().timestamp()))
    sig = (
        signature_override
        if signature_override is not None
        else compute_webhook_signature(
            signing_secret=signing_secret,
            timestamp_header=ts,
            raw_body=raw_body,
        )
    )
    return client.post(
        f"{WEBHOOK_URL}{query}",
        data=raw_body,
        content_type=content_type,
        HTTP_X_LOGBRIDGE_KEY_ID=key_id,
        HTTP_X_LOGBRIDGE_TIMESTAMP=ts,
        HTTP_X_LOGBRIDGE_SIGNATURE=sig,
    )


def test_ingestion_core_hmac_replay_and_hkdf_derivation() -> None:
    now = datetime(2026, 12, 18, 12, 0, 0, tzinfo=UTC)
    secret_a = derive_webhook_signing_secret(
        master_key="master-key-alpha",
        organization_id="org-1",
        key_id="lbc_1234",
        secret_salt="00" * 32,
    )
    secret_b = derive_webhook_signing_secret(
        master_key="master-key-alpha",
        organization_id="org-1",
        key_id="lbc_1234",
        secret_salt="ff" * 32,
    )
    assert secret_a != secret_b
    digest = hash_signing_secret(secret_a)
    assert verify_signing_secret_hash(secret_a, digest) is True
    assert verify_signing_secret_hash(secret_b, digest) is False

    body = b'{"event_id":"evt-1"}'
    ts = str(int(now.timestamp()))
    sig = compute_webhook_signature(signing_secret=secret_a, timestamp_header=ts, raw_body=body)
    assert verify_webhook_signature(
        signing_secret=secret_a,
        timestamp_header=ts,
        signature_header=sig,
        raw_body=body,
        now=now,
    ) == (True, "ok")

    # Tampered body rejected
    assert verify_webhook_signature(
        signing_secret=secret_a,
        timestamp_header=ts,
        signature_header=sig,
        raw_body=b'{"event_id":"evt-2"}',
        now=now,
    ) == (False, "invalid_signature")

    # Stale and future timestamps rejected
    for offset in (-301, 301):
        skewed_ts = str(int((now + timedelta(seconds=offset)).timestamp()))
        skewed_sig = compute_webhook_signature(
            signing_secret=secret_a,
            timestamp_header=skewed_ts,
            raw_body=body,
        )
        assert verify_webhook_signature(
            signing_secret=secret_a,
            timestamp_header=skewed_ts,
            signature_header=skewed_sig,
            raw_body=body,
            now=now,
        ) == (False, "timestamp_out_of_window")


def test_ingestion_core_url_metadata_and_payload_validation() -> None:
    now = datetime(2026, 12, 18, 12, 0, 0, tzinfo=UTC)
    assert validate_deployment_url("https://github.com/org/repo/actions/runs/42") == (
        "https://github.com/org/repo/actions/runs/42"
    )
    assert validate_deployment_url("http://ci.internal.local/job/7") == (
        "http://ci.internal.local/job/7"
    )
    assert validate_deployment_url("") == ""

    for bad_url in (
        "javascript:alert(1)",
        "data:text/html,<h1>x</h1>",
        "ftp://example.com/file",
        "//evil.example/path",
        "https://user:pass@example.com/run",
        "https://example.com/run with space",
    ):
        with pytest.raises(ChangeIngestionValidationError):
            validate_deployment_url(bad_url)

    scrubbed = sanitize_change_metadata(
        {
            "workflow": "deploy-prod",
            "api_key": "must-strip",
            "nested": {
                "password_hint": "must-strip",
                "db_token": "must-strip",
                "region": "eu-central-1",
            },
            "organization_id": "must-strip",
        }
    )
    assert scrubbed == {"workflow": "deploy-prod", "nested": {"region": "eu-central-1"}}

    # NaN / Infinity rejected
    with pytest.raises(ChangeIngestionValidationError):
        normalize_webhook_payload(
            raw_bytes=b'{"provider":"github_actions","event_id":"1","started_at":"2026-12-18T11:59:00Z","metadata":{"x":NaN}}',
            content_type="application/json",
            now=now,
        )

    # Oversized payload rejected with 413
    with pytest.raises(ChangeIngestionValidationError) as exc_info:
        normalize_webhook_payload(
            raw_bytes=b"x" * (MAX_CHANGE_WEBHOOK_PAYLOAD_BYTES + 1),
            content_type="application/json",
            now=now,
        )
    assert exc_info.value.status_code == 413

    # Wrong Content-Type rejected with 415
    with pytest.raises(ChangeIngestionValidationError) as exc_info:
        normalize_webhook_payload(
            raw_bytes=b"{}",
            content_type="text/plain",
            now=now,
        )
    assert exc_info.value.status_code == 415

    # Excessive nesting depth rejected
    deep = {"a": 1}
    for _ in range(20):
        deep = {"n": deep}
    with pytest.raises(ChangeIngestionValidationError):
        normalize_webhook_payload(
            raw_bytes=json.dumps(deep).encode("utf-8"),
            content_type="application/json",
            now=now,
        )


@pytest.mark.django_db
def test_change_ingestion_credential_lifecycle_rbac_and_isolation() -> None:
    sync_permission_catalog()
    owner_a = _create_verified_user(email="owner-a-ing@example.com")
    owner_b = _create_verified_user(email="owner-b-ing@example.com")
    member_a = _create_verified_user(email="member-a-ing@example.com")
    client_a = _auth_client(owner_a)
    client_b = _auth_client(owner_b)
    client_m = _auth_client(member_a)

    org_a = _create_org(client_a, name="Ingest Org A", slug="ingest-org-a")
    _create_org(client_b, name="Ingest Org B", slug="ingest-org-b")
    svc_a, _, prod_a = _setup_service(owner=owner_a, org=org_a, name="Checkout API")
    owner_a_mem = OrganizationMembership.objects.get(organization=org_a, user=owner_a)
    member_a_mem = _add_member(org_a, member_a)

    base_url = f"/api/v1/organizations/{org_a.slug}/changes/ingestion-credentials/"

    # Member without permissions is denied (403)
    assert client_m.get(base_url).status_code == 403
    assert client_m.post(base_url, {"name": "Blocked"}, format="json").status_code == 403

    # Role with only change.create (missing integration.secret.manage) is still denied
    create_only = create_custom_role(
        organization=org_a,
        actor=owner_a,
        actor_membership=owner_a_mem,
        name="Change Only",
        scope_type=ScopeType.ORGANIZATION,
        permission_codes=["change.view", "change.create"],
    )
    assign_role_to_membership(
        organization=org_a,
        actor=owner_a,
        actor_membership=owner_a_mem,
        membership_id=member_a_mem.id,
        role_id=create_only.id,
    )
    assert client_m.post(base_url, {"name": "Still Blocked"}, format="json").status_code == 403

    # Owner creates credential -> secret returned once, never persisted in plaintext
    create_resp = client_a.post(
        base_url,
        {
            "name": "GitHub Actions Prod",
            "provider": "github_actions",
            "service_id": str(svc_a.id),
            "environment_id": str(prod_a.id),
        },
        format="json",
    )
    assert create_resp.status_code == 201, create_resp.data
    secret_1 = create_resp.data["signing_secret"]
    cred_1_id = create_resp.data["credential"]["id"]
    assert secret_1 and len(secret_1) >= 32
    assert "secret_hash" not in create_resp.data["credential"]
    assert "secret_salt" not in create_resp.data["credential"]

    cred_obj = ChangeIngestionCredential.objects.get(pk=cred_1_id)
    assert cred_obj.secret_hash != secret_1
    assert cred_obj.secret_salt != secret_1
    with pytest.raises(DjangoValidationError):
        cred_obj.delete()

    # Audit log never contains raw secret
    audit_entries = list(
        AuthorizationAuditLog.objects.filter(
            organization=org_a,
            action="change.ingestion_credential_created",
        )
    )
    assert audit_entries
    assert secret_1 not in json.dumps(audit_entries[0].metadata)

    # List returns metadata only (no secret/salt/hash)
    list_resp = client_a.get(base_url)
    assert list_resp.status_code == 200
    assert len(list_resp.data["results"]) == 1
    row = list_resp.data["results"][0]
    for forbidden in ("signing_secret", "secret", "secret_hash", "secret_salt"):
        assert forbidden not in row

    # Service-scoped viewer with change.view + integration.view sees scoped cred only
    svc_role = create_custom_role(
        organization=org_a,
        actor=owner_a,
        actor_membership=owner_a_mem,
        name="Svc Cred Viewer",
        scope_type=ScopeType.SERVICE,
        permission_codes=["change.view", "integration.view"],
    )
    grant = grant_service_access(
        organization=org_a,
        actor=owner_a,
        service_id=svc_a.id,
        organization_membership_id=member_a_mem.id,
    )
    assign_role_to_service_grant(
        organization=org_a,
        actor=owner_a,
        service_id=svc_a.id,
        grant_id=grant.id,
        role_id=svc_role.id,
    )
    # Restricted Production credential stays concealed from a service-only viewer (no env grant).
    member_list_ungranted = client_m.get(base_url)
    assert member_list_ungranted.status_code == 200
    assert member_list_ungranted.data["results"] == []

    # After granting an explicit Environment-scoped role on restricted Production, viewer sees it.
    env_role = create_custom_role(
        organization=org_a,
        actor=owner_a,
        actor_membership=owner_a_mem,
        name="Env Cred Viewer",
        scope_type=ScopeType.ENVIRONMENT,
        permission_codes=["change.view", "integration.view"],
    )
    env_grant = grant_environment_access(
        organization=org_a,
        actor=owner_a,
        environment_id=prod_a.id,
        organization_membership_id=member_a_mem.id,
    )
    assign_role_to_environment_grant(
        organization=org_a,
        actor=owner_a,
        environment_id=prod_a.id,
        grant_id=env_grant.id,
        role_id=env_role.id,
    )
    member_list = client_m.get(base_url)
    assert member_list.status_code == 200
    assert [c["id"] for c in member_list.data["results"]] == [cred_1_id]

    # Cross-tenant owner gets 404
    assert client_b.get(base_url).status_code == 404
    assert client_b.post(f"{base_url}{cred_1_id}/revoke/").status_code == 404

    # Rotate credential atomically
    rot_resp = client_a.post(f"{base_url}{cred_1_id}/rotate/")
    assert rot_resp.status_code == 201, rot_resp.data
    cred_2_id = rot_resp.data["credential"]["id"]
    secret_2 = rot_resp.data["signing_secret"]
    assert cred_2_id != cred_1_id
    assert secret_2 != secret_1
    assert rot_resp.data["credential"]["rotated_from_id"] == cred_1_id
    cred_obj.refresh_from_db()
    assert cred_obj.status == ChangeIngestionCredential.Status.ROTATED

    # Revoke rotated successor
    rev_resp = client_a.post(f"{base_url}{cred_2_id}/revoke/")
    assert rev_resp.status_code == 200
    assert rev_resp.data["status"] == "revoked"


@pytest.mark.django_db
def test_webhook_ingest_end_to_end_filters_and_incident_integration() -> None:
    sync_permission_catalog()
    owner = _create_verified_user(email="owner-e2e-ing@example.com")
    client = _auth_client(owner)
    anon = APIClient()
    org = _create_org(client, name="Ingest E2E Org", slug="ingest-e2e-org")
    svc, _, prod = _setup_service(owner=owner, org=org, name="Billing API")

    cred_resp = client.post(
        f"/api/v1/organizations/{org.slug}/changes/ingestion-credentials/",
        {"name": "Org CI Runner"},
        format="json",
    )
    assert cred_resp.status_code == 201
    key_id = cred_resp.data["credential"]["key_id"]
    signing_secret = cred_resp.data["signing_secret"]

    started_at = (timezone.now() - timedelta(minutes=15)).replace(microsecond=0)
    payload = {
        "source": "github_actions",
        "deployment_id": "gha-run-9001",
        "type": "deploy",
        "status": "success",
        "service": svc.slug,
        "environment": prod.slug,
        "release": "v2.4.0",
        "commit_sha": "a1b2c3d4e5f60718293a",
        "deployment_url": "https://github.com/acme/billing/actions/runs/9001",
        "started_at": started_at.isoformat(),
        "completed_at": (started_at + timedelta(minutes=2)).isoformat(),
        "actor": "release-bot",
        "metadata": {"workflow": "prod-deploy", "api_key": "should-be-stripped"},
    }
    resp = _sign_and_post(anon, key_id=key_id, signing_secret=signing_secret, payload=payload)
    assert resp.status_code == 201, resp.data
    assert resp.data["status"] == "created"
    assert resp.data["idempotent_replay"] is False
    assert resp.data["provider"] == "github_actions"
    assert resp.data["external_event_id"] == "gha-run-9001"
    assert resp.data["change_type"] == "deployment"
    assert resp.data["change_status"] == "completed"
    assert resp.data["ingestion_source"] == "webhook"
    assert resp.data["verification_status"] == "verified"
    assert resp.data["analysis_id"] is not None

    change_id = resp.data["change_event_id"]
    change = ChangeEvent.objects.get(pk=change_id)
    assert change.metadata == {"workflow": "prod-deploy"}
    assert ChangeEventService.objects.filter(change_event=change, service=svc, environment=prod).exists()
    assert ChangeImpactAnalysis.objects.filter(change_event=change).count() == 1

    # Idempotent replay returns 200 and does not duplicate
    replay_resp = _sign_and_post(anon, key_id=key_id, signing_secret=signing_secret, payload=payload)
    assert replay_resp.status_code == 200, replay_resp.data
    assert replay_resp.data["idempotent_replay"] is True
    assert replay_resp.data["status"] == "duplicate"
    assert replay_resp.data["change_event_id"] == change_id
    assert ChangeEvent.objects.filter(organization=org, external_event_id="gha-run-9001").count() == 1

    # Also register a manual change and verify ingestion_source & provider filters + search
    manual_resp = client.post(
        f"/api/v1/organizations/{org.slug}/changes/",
        {
            "title": "Manual hotfix",
            "change_type": "configuration",
            "status": "completed",
            "started_at": (started_at - timedelta(minutes=10)).isoformat(),
            "affected_services": [{"service_id": str(svc.id), "environment_id": str(prod.id)}],
            "auto_analyze": False,
        },
        format="json",
    )
    assert manual_resp.status_code == 201

    wh_list = client.get(
        f"/api/v1/organizations/{org.slug}/changes/?ingestion_source=webhook&provider=github_actions"
    )
    assert wh_list.status_code == 200
    assert [row["id"] for row in wh_list.data["results"]] == [change_id]
    assert wh_list.data["results"][0]["verification_status"] == "verified"
    assert wh_list.data["results"][0]["commit_sha"] == "a1b2c3d4e5f60718293a"

    man_list = client.get(f"/api/v1/organizations/{org.slug}/changes/?ingestion_source=manual")
    assert man_list.status_code == 200
    assert [row["id"] for row in man_list.data["results"]] == [manual_resp.data["id"]]
    assert man_list.data["results"][0]["verification_status"] == "manual"

    search_list = client.get(f"/api/v1/organizations/{org.slug}/changes/?search=gha-run-9001")
    assert search_list.status_code == 200
    assert [row["id"] for row in search_list.data["results"]] == [change_id]

    # Integrates into Incident reverse related-changes lookup
    inc = create_incident(
        organization=org,
        actor=owner,
        service_id=svc.id,
        environment_id=prod.id,
        title="Billing 5xx elevated",
        severity=LogEvent.Severity.CRITICAL,
        priority=Incident.Priority.P1,
    )
    Incident.objects.filter(pk=inc.pk).update(first_detected_at=started_at + timedelta(minutes=5))
    rel_resp = client.get(
        f"/api/v1/organizations/{org.slug}/incidents/{inc.id}/changes/?include_candidates=true"
    )
    assert rel_resp.status_code == 200
    candidate_ids = {item["id"] for item in rel_resp.data["candidate_changes"]}
    assert change_id in candidate_ids
    matched = next(item for item in rel_resp.data["candidate_changes"] if item["id"] == change_id)
    assert matched["ingestion_source"] == "webhook"
    assert matched["provider"] == "github_actions"


@pytest.mark.django_db
def test_webhook_security_rejections_and_scope_pinning() -> None:
    sync_permission_catalog()
    owner_a = _create_verified_user(email="sec-a-ing@example.com")
    owner_b = _create_verified_user(email="sec-b-ing@example.com")
    client_a = _auth_client(owner_a)
    client_b = _auth_client(owner_b)
    anon = APIClient()

    org_a = _create_org(client_a, name="Sec Org A", slug="sec-org-a")
    org_b = _create_org(client_b, name="Sec Org B", slug="sec-org-b")
    svc_a1, stg_a1, prod_a1 = _setup_service(owner=owner_a, org=org_a, name="Auth API")
    svc_a2, _, _ = _setup_service(owner=owner_a, org=org_a, name="Search API")
    svc_b, _, _ = _setup_service(owner=owner_b, org=org_b, name="Foreign API")

    cred_resp = client_a.post(
        f"/api/v1/organizations/{org_a.slug}/changes/ingestion-credentials/",
        {
            "name": "Pinned Auth Prod",
            "provider": "gitlab_ci",
            "service_id": str(svc_a1.id),
            "environment_id": str(prod_a1.id),
        },
        format="json",
    )
    assert cred_resp.status_code == 201
    cred_id = cred_resp.data["credential"]["id"]
    key_id = cred_resp.data["credential"]["key_id"]
    secret = cred_resp.data["signing_secret"]

    now = timezone.now()
    base_payload = {
        "provider": "gitlab_ci",
        "event_id": "gl-100",
        "started_at": now.isoformat(),
        "auto_analyze": False,
    }

    # Missing headers -> 401
    assert anon.post(WEBHOOK_URL, data=b"{}", content_type="application/json").status_code == 401

    # Query-param secret forbidden -> 401
    assert (
        _sign_and_post(
            anon,
            key_id=key_id,
            signing_secret=secret,
            payload=base_payload,
            query="?secret=leaked",
        ).status_code
        == 401
    )

    # Invalid signature -> 401
    assert (
        _sign_and_post(
            anon,
            key_id=key_id,
            signing_secret=secret,
            payload=base_payload,
            signature_override="sha256=" + "0" * 64,
        ).status_code
        == 401
    )

    # Expired timestamp -> 401
    old_ts = str(int((now - timedelta(seconds=600)).timestamp()))
    assert (
        _sign_and_post(
            anon,
            key_id=key_id,
            signing_secret=secret,
            payload=base_payload,
            timestamp=old_ts,
        ).status_code
        == 401
    )

    # Future timestamp -> 401
    future_ts = str(int((now + timedelta(seconds=600)).timestamp()))
    assert (
        _sign_and_post(
            anon,
            key_id=key_id,
            signing_secret=secret,
            payload=base_payload,
            timestamp=future_ts,
        ).status_code
        == 401
    )

    # Wrong content-type -> 415
    assert (
        _sign_and_post(
            anon,
            key_id=key_id,
            signing_secret=secret,
            payload=b'{"x":1}',
            content_type="text/plain",
        ).status_code
        == 415
    )

    # Oversized payload -> 413
    assert (
        _sign_and_post(
            anon,
            key_id=key_id,
            signing_secret=secret,
            payload=b"a" * (MAX_CHANGE_WEBHOOK_PAYLOAD_BYTES + 1),
        ).status_code
        == 413
    )

    # Unsafe deployment_url -> 400
    assert (
        _sign_and_post(
            anon,
            key_id=key_id,
            signing_secret=secret,
            payload={**base_payload, "event_id": "gl-bad-url", "deployment_url": "javascript:alert(1)"},
        ).status_code
        == 400
    )

    # Provider pin mismatch -> 403
    assert (
        _sign_and_post(
            anon,
            key_id=key_id,
            signing_secret=secret,
            payload={**base_payload, "event_id": "gl-bad-prov", "provider": "github_actions"},
        ).status_code
        == 403
    )

    # Service pin mismatch -> 403
    assert (
        _sign_and_post(
            anon,
            key_id=key_id,
            signing_secret=secret,
            payload={**base_payload, "event_id": "gl-bad-svc", "service": svc_a2.slug},
        ).status_code
        == 403
    )

    # Environment pin mismatch -> 403
    assert (
        _sign_and_post(
            anon,
            key_id=key_id,
            signing_secret=secret,
            payload={
                **base_payload,
                "event_id": "gl-bad-env",
                "service": svc_a1.slug,
                "environment": stg_a1.slug,
            },
        ).status_code
        == 403
    )

    # Cross-tenant service UUID -> 404 (no leak)
    assert (
        _sign_and_post(
            anon,
            key_id=key_id,
            signing_secret=secret,
            payload={**base_payload, "event_id": "gl-foreign", "service": str(svc_b.id)},
        ).status_code
        == 404
    )

    # Unknown service -> 404
    assert (
        _sign_and_post(
            anon,
            key_id=key_id,
            signing_secret=secret,
            payload={**base_payload, "event_id": "gl-missing", "service": str(uuid.uuid4())},
        ).status_code
        == 404
    )

    # Omitted service defaults to pinned (svc_a1, prod_a1) -> 201
    ok_resp = _sign_and_post(anon, key_id=key_id, signing_secret=secret, payload=base_payload)
    assert ok_resp.status_code == 201, ok_resp.data
    assert ok_resp.data["affected_services"][0]["service_id"] == str(svc_a1.id)
    assert ok_resp.data["affected_services"][0]["environment_id"] == str(prod_a1.id)

    # Master signing key mismatch fails closed -> 401
    with override_settings(CHANGE_WEBHOOK_SIGNING_KEY="rotated-master-key-mismatch"):
        mismatch_resp = _sign_and_post(
            anon,
            key_id=key_id,
            signing_secret=secret,
            payload={**base_payload, "event_id": "gl-key-mismatch"},
        )
        assert mismatch_resp.status_code == 401

    # Suspended org -> 403
    org_a.status = Organization.Status.SUSPENDED
    org_a.save(update_fields=["status"])
    assert (
        _sign_and_post(
            anon,
            key_id=key_id,
            signing_secret=secret,
            payload={**base_payload, "event_id": "gl-suspended"},
        ).status_code
        == 403
    )
    org_a.status = Organization.Status.ACTIVE
    org_a.save(update_fields=["status"])

    # Revoked credential -> 401
    assert (
        client_a.post(
            f"/api/v1/organizations/{org_a.slug}/changes/ingestion-credentials/{cred_id}/revoke/"
        ).status_code
        == 200
    )
    assert (
        _sign_and_post(
            anon,
            key_id=key_id,
            signing_secret=secret,
            payload={**base_payload, "event_id": "gl-revoked"},
        ).status_code
        == 401
    )


@pytest.mark.django_db(transaction=True)
def test_webhook_concurrent_idempotent_delivery() -> None:
    sync_permission_catalog()
    owner = _create_verified_user(email=f"conc-{uuid.uuid4().hex[:8]}@example.com")
    client = _auth_client(owner)
    org = _create_org(client, name="Concurrent Org", slug=f"conc-org-{uuid.uuid4().hex[:8]}")
    svc, _, prod = _setup_service(owner=owner, org=org, name="Edge Proxy")

    cred_resp = client.post(
        f"/api/v1/organizations/{org.slug}/changes/ingestion-credentials/",
        {"name": "Concurrent Runner", "service_id": str(svc.id), "environment_id": str(prod.id)},
        format="json",
    )
    assert cred_resp.status_code == 201
    key_id = cred_resp.data["credential"]["key_id"]
    secret = cred_resp.data["signing_secret"]

    event_id = f"race-{uuid.uuid4().hex}"
    payload = {
        "provider": "argocd",
        "event_id": event_id,
        "started_at": timezone.now().isoformat(),
        "auto_analyze": False,
    }

    def _deliver() -> tuple[int, str]:
        try:
            worker_client = APIClient()
            resp = _sign_and_post(
                worker_client,
                key_id=key_id,
                signing_secret=secret,
                payload=payload,
            )
            return resp.status_code, str(resp.data.get("change_event_id", ""))
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(lambda _: _deliver(), range(4)))

    statuses = sorted(code for code, _ in results)
    ids = {cid for _, cid in results}
    assert statuses == [200, 200, 200, 201]
    assert len(ids) == 1
    assert ChangeEvent.objects.filter(organization=org, external_event_id=event_id).count() == 1

    # Ordinary sequential duplicate delivery returns 200 with identical change_event_id.
    replay = _sign_and_post(client, key_id=key_id, signing_secret=secret, payload=payload)
    assert replay.status_code == 200
    assert replay.data["idempotent_replay"] is True
    assert str(replay.data["change_event_id"]) == next(iter(ids))

    # Conflicting replay with same event_id returns 409 without creating a duplicate row.
    conflict = _sign_and_post(
        client,
        key_id=key_id,
        signing_secret=secret,
        payload={**payload, "commit_sha": "deadbeefdeadbeef"},
    )
    assert conflict.status_code == 409
    assert ChangeEvent.objects.filter(organization=org, external_event_id=event_id).count() == 1

    # Audit trail must preserve ingestion, duplicates, and the conflict denial.
    assert (
        AuthorizationAuditLog.objects.filter(
            organization=org, action="change.ingested", metadata__external_event_id=event_id
        ).count()
        == 1
    )
    assert (
        AuthorizationAuditLog.objects.filter(
            organization=org,
            action="change.ingestion_duplicate",
            metadata__external_event_id=event_id,
        ).count()
        == 4
    )
    assert (
        AuthorizationAuditLog.objects.filter(
            organization=org,
            action="change.ingestion_denied",
            metadata__external_event_id=event_id,
            metadata__reason="idempotency_conflict",
        ).count()
        == 1
    )


@pytest.mark.django_db
def test_webhook_audit_hardening_missing_event_id_conflict_rotation_creator_removal_and_compat() -> None:
    """Verify audit gaps: missing event_id, idempotency conflict, rotation, creator removal, manual compat, throttle, and audits."""
    cache.clear()
    sync_permission_catalog()
    owner = _create_verified_user(email="audit-owner@example.com")
    issuer = _create_verified_user(email="audit-issuer@example.com")
    scoped_viewer = _create_verified_user(email="audit-scoped-viewer@example.com")
    other_owner = _create_verified_user(email="audit-other-owner@example.com")

    owner_client = _auth_client(owner)
    issuer_client = _auth_client(issuer)
    viewer_client = _auth_client(scoped_viewer)
    other_client = _auth_client(other_owner)
    anon = APIClient()

    org = _create_org(owner_client, name="Audit Hardening Org", slug="audit-hardening-org")
    other_org = _create_org(other_client, name="Audit Other Org", slug="audit-other-org")
    svc_a, stg_a, prod_a = _setup_service(owner=owner, org=org, name="Ledger API")
    svc_b, _, _ = _setup_service(owner=owner, org=org, name="Notify API")
    _, _, other_prod = _setup_service(owner=other_owner, org=other_org, name="Foreign Service")

    owner_mem = OrganizationMembership.objects.get(organization=org, user=owner)
    issuer_mem = _add_member(org, issuer)
    viewer_mem = _add_member(org, scoped_viewer)

    # Grant issuer org-wide change + secret permissions
    issuer_role = create_custom_role(
        organization=org,
        actor=owner,
        actor_membership=owner_mem,
        name="CI Issuer Role",
        scope_type=ScopeType.ORGANIZATION,
        permission_codes=[
            "change.view",
            "change.create",
            "change.analyze",
            "integration.view",
            "integration.secret.manage",
        ],
    )
    assign_role_to_membership(
        organization=org,
        actor=owner,
        actor_membership=owner_mem,
        membership_id=issuer_mem.id,
        role_id=issuer_role.id,
    )

    # Grant scoped_viewer service-level view permissions (no creds exist yet -> still 200 [])
    svc_view_role = create_custom_role(
        organization=org,
        actor=owner,
        actor_membership=owner_mem,
        name="Scoped Cred Viewer",
        scope_type=ScopeType.SERVICE,
        permission_codes=["change.view", "integration.view"],
    )
    viewer_grant = grant_service_access(
        organization=org,
        actor=owner,
        service_id=svc_a.id,
        organization_membership_id=viewer_mem.id,
    )
    assign_role_to_service_grant(
        organization=org,
        actor=owner,
        service_id=svc_a.id,
        grant_id=viewer_grant.id,
        role_id=svc_view_role.id,
    )
    cred_base_url = f"/api/v1/organizations/{org.slug}/changes/ingestion-credentials/"
    empty_scoped_list = viewer_client.get(cred_base_url)
    assert empty_scoped_list.status_code == 200
    assert empty_scoped_list.data["results"] == []

    # Scoped viewer denied credential creation -> 403 + denied audit
    assert (
        viewer_client.post(
            cred_base_url,
            {"name": "Unauthorized Cred", "service_id": str(svc_a.id)},
            format="json",
        ).status_code
        == 403
    )
    assert AuthorizationAuditLog.objects.filter(
        organization=org,
        action="change.ingestion_credential_create_denied",
        outcome=AuthorizationAuditLog.Outcome.DENIED,
    ).exists()

    # Cross-org environment UUID rejected on credential creation -> 404
    assert (
        owner_client.post(
            cred_base_url,
            {
                "name": "Cross Env Cred",
                "service_id": str(svc_a.id),
                "environment_id": str(other_prod.id),
            },
            format="json",
        ).status_code
        == 404
    )

    # Issuer creates an org-wide credential
    cred_resp = issuer_client.post(
        cred_base_url,
        {"name": "Issuer CI Cred", "provider": "github_actions"},
        format="json",
    )
    assert cred_resp.status_code == 201
    cred_1_id = cred_resp.data["credential"]["id"]
    key_1 = cred_resp.data["credential"]["key_id"]
    sec_1 = cred_resp.data["signing_secret"]

    # Missing external_event_id via webhook endpoint -> 400 and zero ChangeEvents created
    now = timezone.now().replace(microsecond=0)
    missing_id_resp = _sign_and_post(
        anon,
        key_id=key_1,
        signing_secret=sec_1,
        payload={
            "provider": "github_actions",
            "service": svc_a.slug,
            "environment": prod_a.slug,
            "started_at": now.isoformat(),
        },
    )
    assert missing_id_resp.status_code == 400
    assert ChangeEvent.objects.filter(organization=org).count() == 0

    # Cross-org environment UUID on webhook rejected -> 404
    assert (
        _sign_and_post(
            anon,
            key_id=key_1,
            signing_secret=sec_1,
            payload={
                "provider": "github_actions",
                "event_id": "cross-env-1",
                "service": svc_a.slug,
                "environment": str(other_prod.id),
                "started_at": now.isoformat(),
            },
        ).status_code
        == 404
    )

    # Rotate credential -> old key_id rejected (401), new key_id accepted (201)
    rot_resp = owner_client.post(f"{cred_base_url}{cred_1_id}/rotate/")
    assert rot_resp.status_code == 201
    key_2 = rot_resp.data["credential"]["key_id"]
    sec_2 = rot_resp.data["signing_secret"]

    assert (
        _sign_and_post(
            anon,
            key_id=key_1,
            signing_secret=sec_1,
            payload={
                "provider": "github_actions",
                "event_id": "after-rot-old",
                "service": svc_a.slug,
                "environment": prod_a.slug,
                "started_at": now.isoformat(),
            },
        ).status_code
        == 401
    )

    fixed_ts = str(int(now.timestamp()))
    valid_payload = {
        "provider": "github_actions",
        "event_id": "gha-audit-100",
        "change_type": "deployment",
        "status": "completed",
        "service": svc_a.slug,
        "environment": prod_a.slug,
        "commit_sha": "deadbeef1234",
        "release_identifier": "v1.0.0",
        "deployment_url": "https://github.com/acme/ledger/actions/runs/100",
        "started_at": (now - timedelta(minutes=3)).isoformat(),
        "auto_analyze": False,
    }
    first_ok = _sign_and_post(
        anon,
        key_id=key_2,
        signing_secret=sec_2,
        payload=valid_payload,
        timestamp=fixed_ts,
    )
    assert first_ok.status_code == 201
    chg_id = first_ok.data["change_event_id"]

    # Exact identical replay (same timestamp + signature + body) -> 200 duplicate + audit
    exact_replay = _sign_and_post(
        anon,
        key_id=key_2,
        signing_secret=sec_2,
        payload=valid_payload,
        timestamp=fixed_ts,
    )
    assert exact_replay.status_code == 200
    assert exact_replay.data["idempotent_replay"] is True
    assert exact_replay.data["change_event_id"] == chg_id
    assert AuthorizationAuditLog.objects.filter(
        organization=org,
        action="change.ingestion_duplicate",
        target_id=str(chg_id),
    ).exists()

    # Conflicting payload with same external_event_id -> 409 Conflict + denied audit
    conflict_resp = _sign_and_post(
        anon,
        key_id=key_2,
        signing_secret=sec_2,
        payload={**valid_payload, "service": svc_b.slug, "environment": ""},
    )
    assert conflict_resp.status_code == 409
    assert AuthorizationAuditLog.objects.filter(
        organization=org,
        action="change.ingestion_denied",
        outcome=AuthorizationAuditLog.Outcome.DENIED,
        metadata__reason="idempotency_conflict",
    ).exists()

    # Manual PATCH on webhook change preserves webhook provenance read-only while scrubbing metadata
    patch_resp = owner_client.patch(
        f"/api/v1/organizations/{org.slug}/changes/{chg_id}/",
        {
            "title": "Annotated webhook deployment",
            "ingestion_source": "manual",
            "provider": "forged-provider",
            "external_event_id": "forged-id",
            "metadata": {"note": "verified", "secret_token": "must-strip"},
        },
        format="json",
    )
    assert patch_resp.status_code == 200
    patched_change = ChangeEvent.objects.get(pk=chg_id)
    assert patched_change.title == "Annotated webhook deployment"
    assert patched_change.ingestion_source == ChangeEvent.IngestionSource.WEBHOOK
    assert patched_change.provider == "github_actions"
    assert patched_change.external_event_id == "gha-audit-100"
    assert patched_change.metadata == {"note": "verified"}

    # Manual POST /changes/ keeps backward-compatible manual defaults
    manual_resp = owner_client.post(
        f"/api/v1/organizations/{org.slug}/changes/",
        {
            "title": "Manual DB change",
            "change_type": "database_migration",
            "status": "completed",
            "started_at": now.isoformat(),
            "affected_services": [{"service_id": str(svc_a.id), "environment_id": str(stg_a.id)}],
            "auto_analyze": False,
        },
        format="json",
    )
    assert manual_resp.status_code == 201
    assert manual_resp.data["ingestion_source"] == "manual"
    assert manual_resp.data["verification_status"] == "manual"

    # Credential creator membership removal: org-scoped credential still ingests (created_by_membership=None),
    # while auto_analyze=True is safely skipped (zero privilege escalation).
    issuer_cred_resp = issuer_client.post(
        cred_base_url,
        {"name": "Issuer Offboarded Runner", "provider": "github_actions"},
        format="json",
    )
    assert issuer_cred_resp.status_code == 201
    key_off = issuer_cred_resp.data["credential"]["key_id"]
    sec_off = issuer_cred_resp.data["signing_secret"]

    issuer_mem.status = OrganizationMembership.Status.REMOVED
    issuer_mem.save(update_fields=["status", "updated_at"])

    offboard_resp = _sign_and_post(
        anon,
        key_id=key_off,
        signing_secret=sec_off,
        payload={
            "provider": "github_actions",
            "event_id": "gha-after-offboard-1",
            "service": svc_a.slug,
            "environment": prod_a.slug,
            "started_at": now.isoformat(),
            "auto_analyze": True,
        },
    )
    assert offboard_resp.status_code == 201
    assert offboard_resp.data["analysis_id"] is None
    offboard_change = ChangeEvent.objects.get(pk=offboard_resp.data["change_event_id"])
    assert offboard_change.created_by_id == issuer.id
    assert offboard_change.created_by_membership is None
    assert ChangeImpactAnalysis.objects.filter(change_event=offboard_change).count() == 0

    # Unverified/random key_id headers share one IP throttle bucket (cannot bypass rate limit)
    from apps.changes.views import ChangeWebhookThrottle

    original_rate = ChangeWebhookThrottle.rate
    try:
        cache.clear()
        ChangeWebhookThrottle.rate = "2/minute"
        for idx in range(2):
            r = anon.post(
                WEBHOOK_URL,
                data=b"{}",
                content_type="application/json",
                HTTP_X_LOGBRIDGE_KEY_ID=f"forged-random-{idx}",
            )
            assert r.status_code == 401
        throttled = anon.post(
            WEBHOOK_URL,
            data=b"{}",
            content_type="application/json",
            HTTP_X_LOGBRIDGE_KEY_ID="forged-random-rotated-99",
        )
        assert throttled.status_code == 429
    finally:
        ChangeWebhookThrottle.rate = original_rate
        cache.clear()

    # Verify required audit trail actions were recorded without any secret material
    audit_actions = set(
        AuthorizationAuditLog.objects.filter(organization=org).values_list("action", flat=True)
    )
    for expected_action in (
        "change.ingested",
        "change.ingestion_duplicate",
        "change.ingestion_denied",
        "change.ingestion_credential_created",
        "change.ingestion_credential_rotated",
        "change.ingestion_credential_create_denied",
    ):
        assert expected_action in audit_actions
    for log_row in AuthorizationAuditLog.objects.filter(organization=org):
        dumped = json.dumps(log_row.metadata)
        assert sec_1 not in dumped
        assert sec_2 not in dumped
        assert sec_off not in dumped


@pytest.mark.django_db(transaction=True)
def test_change_ingestion_credential_revoke_and_rotate_locking_safety() -> None:
    """Revoke and rotate lock only ChangeIngestionCredential row (no nullable FOR UPDATE outer join)."""
    from apps.changes.ingestion_services import (
        revoke_change_ingestion_credential,
        rotate_change_ingestion_credential,
    )

    sync_permission_catalog()
    owner = _create_verified_user(email="lock-owner@example.com")
    viewer = _create_verified_user(email="lock-viewer@example.com")
    client = _auth_client(owner)
    viewer_client = _auth_client(viewer)
    anon = APIClient()
    org = _create_org(client, name="Lock Test Org", slug="lock-test-org")
    _add_member(org, viewer)
    svc, _, prod = _setup_service(owner=owner, org=org, name="Payments API")
    base_url = f"/api/v1/organizations/{org.slug}/changes/ingestion-credentials/"

    # Unauthorized revoke returns 403 and leaves credential active
    c1 = client.post(
        base_url,
        {"name": "Org Scope Hook", "provider": "github_actions"},
        format="json",
    )
    assert c1.status_code == 201
    c1_id = uuid.UUID(c1.data["credential"]["id"])
    c1_key = c1.data["credential"]["key_id"]
    c1_sec = c1.data["signing_secret"]
    assert viewer_client.post(f"{base_url}{c1_id}/revoke/").status_code == 403
    assert ChangeIngestionCredential.objects.get(pk=c1_id).is_active is True

    # Repeated revoke: exactly one succeeds, second returns 400
    r1 = client.post(f"{base_url}{c1_id}/revoke/")
    assert r1.status_code == 200
    assert r1.data["status"] == "revoked"
    r2 = client.post(f"{base_url}{c1_id}/revoke/")
    assert r2.status_code == 400

    # Revoked credential is rejected immediately with 401
    rejected = _sign_and_post(
        anon,
        key_id=c1_key,
        signing_secret=c1_sec,
        payload={
            "provider": "github_actions",
            "event_id": "after-revoke-1",
            "service": svc.slug,
            "environment": prod.slug,
            "started_at": timezone.now().isoformat(),
        },
    )
    assert rejected.status_code == 401

    # Concurrent revoke vs revoke on nullable service/environment credential (PostgreSQL FOR UPDATE)
    c2 = client.post(
        base_url,
        {"name": "Concurrent Revoke Hook", "provider": "github_actions"},
        format="json",
    )
    assert c2.status_code == 201
    c2_id = uuid.UUID(c2.data["credential"]["id"])

    def _do_revoke() -> str:
        connections.close_all()
        try:
            revoke_change_ingestion_credential(
                organization=org,
                actor=owner,
                credential_id=c2_id,
            )
            return "ok"
        except Exception as exc:  # noqa: BLE001
            return type(exc).__name__
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = list(pool.map(lambda _: _do_revoke(), range(2)))
    assert outcomes.count("ok") == 1
    assert ChangeIngestionCredential.objects.get(pk=c2_id).status == ChangeIngestionCredential.Status.REVOKED

    # Concurrent revoke vs rotate on nullable service/environment credential
    c3 = client.post(
        base_url,
        {"name": "Revoke Vs Rotate Hook", "provider": "github_actions"},
        format="json",
    )
    assert c3.status_code == 201
    c3_id = uuid.UUID(c3.data["credential"]["id"])

    def _do_op(kind: str) -> str:
        connections.close_all()
        try:
            if kind == "revoke":
                revoke_change_ingestion_credential(
                    organization=org,
                    actor=owner,
                    credential_id=c3_id,
                )
            else:
                rotate_change_ingestion_credential(
                    organization=org,
                    actor=owner,
                    credential_id=c3_id,
                )
            return f"{kind}:ok"
        except Exception as exc:  # noqa: BLE001
            return f"{kind}:{type(exc).__name__}"
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2) as pool:
        race_outcomes = list(pool.map(_do_op, ["revoke", "rotate"]))
    ok_results = [item for item in race_outcomes if item.endswith(":ok")]
    assert len(ok_results) == 1
    c3_refreshed = ChangeIngestionCredential.objects.get(pk=c3_id)
    if ok_results[0] == "revoke:ok":
        assert c3_refreshed.status == ChangeIngestionCredential.Status.REVOKED
        assert not ChangeIngestionCredential.objects.filter(rotated_from_id=c3_id).exists()
    else:
        assert c3_refreshed.status == ChangeIngestionCredential.Status.ROTATED
        assert ChangeIngestionCredential.objects.filter(
            rotated_from_id=c3_id,
            status=ChangeIngestionCredential.Status.ACTIVE,
        ).count() == 1


@pytest.mark.django_db
def test_webhook_auto_analysis_skips_when_creator_account_ineligible_or_missing_analyze() -> None:
    """auto_analyze=true still ingests the change but skips analysis if creator is ineligible or lacks change.analyze."""
    sync_permission_catalog()
    owner = _create_verified_user(email="aa-owner@example.com")
    issuer = _create_verified_user(email="aa-issuer@example.com")
    owner_client = _auth_client(owner)
    issuer_client = _auth_client(issuer)
    anon = APIClient()

    org = _create_org(owner_client, name="AutoAnalyze Sec Org", slug="aa-sec-org")
    owner_mem = OrganizationMembership.objects.get(organization=org, user=owner)
    issuer_mem = _add_member(org, issuer)
    svc, _, prod = _setup_service(owner=owner, org=org, name="Ledger API")

    # Role allows change.create + integration.secret.manage + change.view (NO change.analyze)
    no_analyze_role = create_custom_role(
        organization=org,
        actor=owner,
        actor_membership=owner_mem,
        name="CI Hook No Analyze",
        scope_type=ScopeType.ORGANIZATION,
        permission_codes=["change.view", "change.create", "integration.secret.manage"],
    )
    assign_role_to_membership(
        organization=org,
        actor=owner,
        actor_membership=owner_mem,
        membership_id=issuer_mem.id,
        role_id=no_analyze_role.id,
    )
    base_url = f"/api/v1/organizations/{org.slug}/changes/ingestion-credentials/"
    cred_no_an = issuer_client.post(base_url, {"name": "No Analyze Hook"}, format="json")
    assert cred_no_an.status_code == 201

    resp_no_an = _sign_and_post(
        anon,
        key_id=cred_no_an.data["credential"]["key_id"],
        signing_secret=cred_no_an.data["signing_secret"],
        payload={
            "provider": "github_actions",
            "event_id": "aa-no-analyze-1",
            "service": svc.slug,
            "environment": prod.slug,
            "started_at": timezone.now().isoformat(),
            "auto_analyze": True,
        },
    )
    assert resp_no_an.status_code == 201
    assert resp_no_an.data["analysis_id"] is None

    # Now create credential with owner, then mark owner account inactive -> auto_analyze must skip
    issuer_with_an = _create_verified_user(email="aa-disabled@example.com")
    issuer_an_mem = _add_member(org, issuer_with_an)
    with_an_role = create_custom_role(
        organization=org,
        actor=owner,
        actor_membership=owner_mem,
        name="CI Hook With Analyze",
        scope_type=ScopeType.ORGANIZATION,
        permission_codes=[
            "change.view",
            "change.create",
            "change.analyze",
            "integration.secret.manage",
        ],
    )
    assign_role_to_membership(
        organization=org,
        actor=owner,
        actor_membership=owner_mem,
        membership_id=issuer_an_mem.id,
        role_id=with_an_role.id,
    )
    cred_dis = _auth_client(issuer_with_an).post(base_url, {"name": "Disabled Hook"}, format="json")
    assert cred_dis.status_code == 201
    issuer_with_an.is_active = False
    issuer_with_an.save(update_fields=["is_active"])

    resp_dis = _sign_and_post(
        anon,
        key_id=cred_dis.data["credential"]["key_id"],
        signing_secret=cred_dis.data["signing_secret"],
        payload={
            "provider": "github_actions",
            "event_id": "aa-disabled-1",
            "service": svc.slug,
            "environment": prod.slug,
            "started_at": timezone.now().isoformat(),
            "auto_analyze": True,
        },
    )
    assert resp_dis.status_code == 201
    assert resp_dis.data["analysis_id"] is None


@pytest.mark.django_db
@override_settings(
    CACHES={
        "default": {
            "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
            "LOCATION": "change-webhook-dynamic-throttle-test",
        }
    },
    REST_FRAMEWORK={
        **settings.REST_FRAMEWORK,
        "DEFAULT_THROTTLE_RATES": {
            **settings.REST_FRAMEWORK["DEFAULT_THROTTLE_RATES"],
            "change_webhook": "2/minute",
        },
    },
)
def test_change_webhook_throttle_respects_dynamic_settings_override() -> None:
    """ChangeWebhookThrottle honors runtime DEFAULT_THROTTLE_RATES overrides."""
    cache.clear()
    anon = APIClient()
    for idx in range(2):
        resp = anon.post(
            WEBHOOK_URL,
            data=b"{}",
            content_type="application/json",
            HTTP_X_LOGBRIDGE_KEY_ID=f"unverified-{idx}",
        )
        assert resp.status_code == 401
    throttled = anon.post(
        WEBHOOK_URL,
        data=b"{}",
        content_type="application/json",
        HTTP_X_LOGBRIDGE_KEY_ID="unverified-3",
    )
    assert throttled.status_code == 429
    assert "Retry-After" in throttled.headers

