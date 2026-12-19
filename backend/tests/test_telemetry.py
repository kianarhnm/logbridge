"""Phase 5.4 comprehensive tests for Telemetry Ingestion Foundation.

Covers:
1. Credential creation & one-time secret non-disclosure afterward
2. Credential listing per-resource authorization filtering & org admin non-privilege-escalation
3. Credential creation denied on ungranted service & restricted production environments
4. Credential revocation immediately rejecting subsequent webhooks
5. Credential rotation issuing new key_id/secret & invalidating previous secret
6. Valid generic software webhook creating RawTelemetryRecord + LogEvent (201 Created)
7. Both header auth schemes (`Authorization: Bearer <key_id>.<secret>` and `X-LogBridge-Key-Id` + `X-LogBridge-Secret`)
8. Rejection of query-parameter credentials (401)
9. Cross-organization credential & payload tenant/service/environment spoofing prevention
10. Organization `software` module inactive rejecting webhook (403) + FAILED RawTelemetryRecord
11. Service `software` module mapping missing/inactive rejecting webhook (403) + FAILED RawTelemetryRecord
12. Archived Service / Archived Environment rejecting webhook (403) & credential creation (400)
13. Suspended / Closed Organization rejecting webhook (403) & credential management (403)
14. Invalid Content-Type (415), malformed/non-object JSON (400), and oversized payload (413)
15. Invalid timestamp format & replay/skew out-of-bounds rejection (400) with FAILED RawTelemetryRecord
16. Deterministic fingerprinting with and without `event_id`
17. Sequential & concurrent duplicate webhook delivery deduplicating cleanly via DB constraint
18. Retryable vs non-retryable `reprocess_raw_telemetry_record` behavior
19. Attribute reserved-key & sensitive-key stripping, non-disclosure of secrets, audit metadata sanitization
20. Telemetry webhook rate throttling (429) and hard-delete protection on all models
"""

from __future__ import annotations

import hashlib
import json
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier

import pytest
from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import close_old_connections, connection
from django.test import override_settings
from django.utils import timezone
from rest_framework.exceptions import ValidationError as DRFValidationError
from rest_framework.test import APIClient

from apps.accounts.models import User as AccountUser
from apps.accounts.tokens import issue_token_pair_for_user
from apps.alerts.models import Alert, AlertRule
from apps.alerts.services import create_alert_rule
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
from apps.telemetry.models import (
    MAX_TELEMETRY_PAYLOAD_BYTES,
    IngestionCredential,
    LogEvent,
    MetricPoint,
    MetricSeries,
    RawTelemetryRecord,
)
from apps.telemetry.services import (
    NormalizationError,
    compute_event_fingerprint,
    create_ingestion_credential,
    normalize_generic_webhook_payload,
    reprocess_raw_telemetry_record,
)

User = get_user_model()


def _create_verified_user(*, email: str, password: str = "StrongTelPass!2026") -> AccountUser:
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


def _setup_software_service_and_env(
    *,
    owner: AccountUser,
    org: Organization,
    service_name: str = "Billing API",
    env_name: str = "Production",
    env_type: str = Environment.EnvironmentType.PRODUCTION,
) -> tuple[Service, Environment]:
    service = create_service(
        organization=org,
        actor=owner,
        name=service_name,
        service_type=Service.ServiceType.API,
    )
    environment = create_environment(
        organization=org,
        actor=owner,
        service_id=service.id,
        name=env_name,
        environment_type=env_type,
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
    return service, environment


@pytest.mark.django_db
def test_credential_creation_rotation_revocation_and_secret_non_disclosure() -> None:
    """Creating/rotating returns one-time secret once; list/get/audit never expose secret or hash."""
    sync_permission_catalog()
    owner = _create_verified_user(email="tel.owner@example.com")
    owner_client = _auth_client(owner)
    org = _create_org_via_api(owner_client, name="Tel Ops", slug="tel-ops")
    service, env = _setup_software_service_and_env(owner=owner, org=org)

    create_resp = owner_client.post(
        "/api/v1/organizations/tel-ops/ingestion-credentials/",
        {
            "service_id": str(service.id),
            "environment_id": str(env.id),
            "name": "primary-webhook",
        },
        format="json",
    )
    assert create_resp.status_code == 201
    body = create_resp.json()
    cred_data = body["credential"]
    one_time_secret = body["secret"]
    assert cred_data["key_id"].startswith("lbi_")
    assert cred_data["monitoring_module"] == CanonicalModule.SOFTWARE
    assert cred_data["source_type"] == IngestionCredential.SourceType.GENERIC_WEBHOOK
    assert "secret_hash" not in cred_data
    assert len(one_time_secret) >= 32

    cred = IngestionCredential.objects.get(pk=cred_data["id"])
    assert cred.secret_hash != one_time_secret
    assert cred.verify_secret(one_time_secret)
    assert not cred.verify_secret("wrong-secret")

    list_resp = owner_client.get("/api/v1/organizations/tel-ops/ingestion-credentials/")
    assert list_resp.status_code == 200
    listed = list_resp.json()["results"]
    assert len(listed) == 1
    assert "secret" not in listed[0]
    assert "secret_hash" not in listed[0]

    # Audit log never stores secret or secret_hash
    audit = AuthorizationAuditLog.objects.filter(
        organization=org,
        action="telemetry_credential.created",
    ).first()
    assert audit is not None
    assert one_time_secret not in json.dumps(audit.metadata)
    assert cred.secret_hash not in json.dumps(audit.metadata)

    # Rotate credential atomically
    rotate_resp = owner_client.post(
        f"/api/v1/organizations/tel-ops/ingestion-credentials/{cred.id}/rotate/",
        {},
        format="json",
    )
    assert rotate_resp.status_code == 201
    rot_body = rotate_resp.json()
    new_cred_id = rot_body["credential"]["id"]
    new_secret = rot_body["secret"]
    assert new_cred_id != str(cred.id)
    assert rot_body["credential"]["rotated_from"] == str(cred.id)
    assert rot_body["credential"]["name"] == "primary-webhook"
    assert new_secret != one_time_secret

    cred.refresh_from_db()
    assert cred.status == IngestionCredential.Status.ROTATED
    assert cred.revoked_at is not None

    # Old rotated credential rejected on webhook; new credential accepted
    webhook_client = APIClient()
    old_hook_resp = webhook_client.post(
        "/api/v1/telemetry/webhooks/generic/",
        data=json.dumps({"message": "old secret test", "severity": "info"}),
        content_type="application/json",
        HTTP_AUTHORIZATION=f"Bearer {cred.key_id}.{one_time_secret}",
    )
    assert old_hook_resp.status_code == 401

    new_hook_resp = webhook_client.post(
        "/api/v1/telemetry/webhooks/generic/",
        data=json.dumps({"message": "rotated secret ok", "severity": "info"}),
        content_type="application/json",
        HTTP_AUTHORIZATION=f"Bearer {rot_body['credential']['key_id']}.{new_secret}",
    )
    assert new_hook_resp.status_code == 201

    # Revoke rotated credential and confirm immediate webhook rejection
    revoke_resp = owner_client.post(
        f"/api/v1/organizations/tel-ops/ingestion-credentials/{new_cred_id}/revoke/",
        {},
        format="json",
    )
    assert revoke_resp.status_code == 200
    assert revoke_resp.json()["credential"]["status"] == IngestionCredential.Status.REVOKED

    revoked_hook_resp = webhook_client.post(
        "/api/v1/telemetry/webhooks/generic/",
        data=json.dumps({"message": "revoked secret fail", "severity": "info"}),
        content_type="application/json",
        HTTP_AUTHORIZATION=f"Bearer {rot_body['credential']['key_id']}.{new_secret}",
    )
    assert revoked_hook_resp.status_code == 401


@pytest.mark.django_db
def test_human_rbac_and_resource_grant_gates_on_credential_management() -> None:
    """Org Admin without grants is denied credential creation; granted user succeeds on authorized env only."""
    sync_permission_catalog()
    owner = _create_verified_user(email="tel.rbac.owner@example.com")
    org_admin = _create_verified_user(email="tel.rbac.admin@example.com")
    operator = _create_verified_user(email="tel.rbac.op@example.com")

    owner_client = _auth_client(owner)
    org = _create_org_via_api(owner_client, name="Tel RBAC", slug="tel-rbac")

    admin_membership = _add_member(org, org_admin)
    admin_role = Role.objects.get(organization=org, slug="organization-admin")
    assign_role_to_membership(
        organization=org,
        actor=owner,
        membership_id=admin_membership.id,
        role_id=admin_role.id,
    )

    op_membership = _add_member(org, operator)
    service = create_service(organization=org, actor=owner, name="Core API")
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

    # Organization Admin still has ZERO automatic service/environment access
    admin_client = _auth_client(org_admin)
    denied_admin = admin_client.post(
        "/api/v1/organizations/tel-rbac/ingestion-credentials/",
        {
            "service_id": str(service.id),
            "environment_id": str(staging.id),
            "name": "admin-ungranted",
        },
        format="json",
    )
    assert denied_admin.status_code == 403

    # Grant Operator service-level role with telemetry.credentials.view/manage
    svc_role = create_custom_role(
        organization=org,
        actor=owner,
        name="Service Cred Manager",
        scope_type=ScopeType.SERVICE,
        permission_codes=["telemetry.credentials.view", "telemetry.credentials.manage"],
    )
    svc_grant = grant_service_access(
        organization=org,
        actor=owner,
        organization_membership_id=op_membership.id,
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
    # Operator CAN create credential for unrestricted Staging
    ok_staging = op_client.post(
        "/api/v1/organizations/tel-rbac/ingestion-credentials/",
        {
            "service_id": str(service.id),
            "environment_id": str(staging.id),
            "name": "staging-hook",
        },
        format="json",
    )
    assert ok_staging.status_code == 201

    # Operator CANNOT create credential on restricted Production without EnvironmentAccessGrant
    denied_prod = op_client.post(
        "/api/v1/organizations/tel-rbac/ingestion-credentials/",
        {
            "service_id": str(service.id),
            "environment_id": str(prod.id),
            "name": "prod-hook",
        },
        format="json",
    )
    assert denied_prod.status_code == 403

    # Owner CAN create credential on restricted Production implicitly
    owner_prod = owner_client.post(
        "/api/v1/organizations/tel-rbac/ingestion-credentials/",
        {
            "service_id": str(service.id),
            "environment_id": str(prod.id),
            "name": "owner-prod-hook",
        },
        format="json",
    )
    assert owner_prod.status_code == 201

    # Listing as operator shows Staging credential ONLY, never Production credential
    op_list = op_client.get("/api/v1/organizations/tel-rbac/ingestion-credentials/")
    assert op_list.status_code == 200
    assert [c["name"] for c in op_list.json()["results"]] == ["staging-hook"]

    # After EnvironmentAccessGrant + env role, operator sees & manages Production too
    env_role = create_custom_role(
        organization=org,
        actor=owner,
        name="Prod Cred Viewer",
        scope_type=ScopeType.ENVIRONMENT,
        permission_codes=["telemetry.credentials.view"],
    )
    env_grant = grant_environment_access(
        organization=org,
        actor=owner,
        organization_membership_id=op_membership.id,
        environment_id=prod.id,
    )
    assign_role_to_environment_grant(
        organization=org,
        actor=owner,
        environment_id=prod.id,
        grant_id=env_grant.id,
        role_id=env_role.id,
    )
    op_list_after = op_client.get("/api/v1/organizations/tel-rbac/ingestion-credentials/")
    assert op_list_after.status_code == 200
    assert len(op_list_after.json()["results"]) == 2


@pytest.mark.django_db
def test_webhook_auth_schemes_spoofing_protection_and_cross_org_isolation() -> None:
    """Authenticate via headers, forbid query secrets, and ignore spoofed payload tenant/service/env IDs."""
    sync_permission_catalog()
    owner_a = _create_verified_user(email="tel.orgA@example.com")
    owner_b = _create_verified_user(email="tel.orgB@example.com")
    client_a = _auth_client(owner_a)
    client_b = _auth_client(owner_b)

    org_a = _create_org_via_api(client_a, name="Org A", slug="org-a")
    org_b = _create_org_via_api(client_b, name="Org B", slug="org-b")
    svc_a, env_a = _setup_software_service_and_env(owner=owner_a, org=org_a, service_name="Svc A")
    svc_b, env_b = _setup_software_service_and_env(owner=owner_b, org=org_b, service_name="Svc B")

    cred_a, secret_a = create_ingestion_credential(
        organization=org_a,
        actor=owner_a,
        service_id=svc_a.id,
        environment_id=env_a.id,
        name="hook-a",
    )

    hook_client = APIClient()

    # Query param credential is rejected even if valid
    qp_resp = hook_client.post(
        f"/api/v1/telemetry/webhooks/generic/?key_id={cred_a.key_id}&secret={secret_a}",
        data=json.dumps({"message": "query cred attempt"}),
        content_type="application/json",
    )
    assert qp_resp.status_code == 401

    # X-LogBridge-Key-Id + X-LogBridge-Secret auth with spoofed Org B IDs in payload
    spoof_payload = {
        "event_id": "evt-spoof-1",
        "organization_id": str(org_b.id),
        "service_id": str(svc_b.id),
        "environment_id": str(env_b.id),
        "tenant_id": str(org_b.id),
        "severity": "ERROR",
        "event_type": "http.500",
        "message": "Unhandled payment failure",
        "password": "should-be-stripped",
        "attributes": {
            "order_id": "ord_123",
            "api_key": "leaked-key-should-be-stripped",
            "service_id": str(svc_b.id),
        },
    }
    ok_resp = hook_client.post(
        "/api/v1/telemetry/webhooks/generic/",
        data=json.dumps(spoof_payload),
        content_type="application/json",
        HTTP_X_LOGBRIDGE_KEY_ID=cred_a.key_id,
        HTTP_X_LOGBRIDGE_SECRET=secret_a,
    )
    assert ok_resp.status_code == 201
    event_id = ok_resp.json()["log_event_id"]

    event = LogEvent.objects.get(pk=event_id)
    assert event.organization_id == org_a.id
    assert event.service_id == svc_a.id
    assert event.environment_id == env_a.id
    assert event.severity == LogEvent.Severity.ERROR
    assert event.attributes == {"order_id": "ord_123"}

    # Cross-org revocation attempt by Org B owner returns 404
    cross_revoke = client_b.post(
        f"/api/v1/organizations/org-b/ingestion-credentials/{cred_a.id}/revoke/",
        {},
        format="json",
    )
    assert cross_revoke.status_code == 404


@pytest.mark.django_db
def test_module_and_lifecycle_gates_and_retryable_vs_non_retryable_reprocessing() -> None:
    """Inactive software module or non-operational/archived scopes reject webhook & preserve raw record."""
    sync_permission_catalog()
    owner = _create_verified_user(email="tel.gates@example.com")
    owner_client = _auth_client(owner)
    org = _create_org_via_api(owner_client, name="Gate Ops", slug="gate-ops")
    service = create_service(organization=org, actor=owner, name="Auth Service")
    env = create_environment(
        organization=org,
        actor=owner,
        service_id=service.id,
        name="Staging",
        environment_type=Environment.EnvironmentType.STAGING,
    )
    cred, secret = create_ingestion_credential(
        organization=org,
        actor=owner,
        service_id=service.id,
        environment_id=env.id,
        name="gate-hook",
    )
    hook_client = APIClient()

    # 1. Org software module inactive -> 403, FAILED RawTelemetryRecord, 0 LogEvents
    r1 = hook_client.post(
        "/api/v1/telemetry/webhooks/generic/",
        data=json.dumps({"event_id": "retry-1", "message": "waiting for org module"}),
        content_type="application/json",
        HTTP_AUTHORIZATION=f"Bearer {cred.key_id}.{secret}",
    )
    assert r1.status_code == 403
    assert LogEvent.objects.count() == 0
    raw1 = RawTelemetryRecord.objects.latest("created_at")
    assert raw1.processing_status == RawTelemetryRecord.ProcessingStatus.FAILED
    assert raw1.failure_reason_code == "module_inactive"

    # Activate Org SOFTWARE only -> still fails because Service mapping missing -> 403
    activate_organization_module(
        organization=org,
        actor=owner,
        module_code=CanonicalModule.SOFTWARE,
    )
    r2 = hook_client.post(
        "/api/v1/telemetry/webhooks/generic/",
        data=json.dumps({"event_id": "retry-2", "message": "waiting for svc module"}),
        content_type="application/json",
        HTTP_AUTHORIZATION=f"Bearer {cred.key_id}.{secret}",
    )
    assert r2.status_code == 403
    raw2 = RawTelemetryRecord.objects.latest("created_at")
    assert raw2.processing_status == RawTelemetryRecord.ProcessingStatus.FAILED
    assert raw2.failure_reason_code == "service_module_inactive"

    # Assign Service SOFTWARE module -> now reprocess raw1 & raw2 cleanly!
    assign_service_monitoring_module(
        organization=org,
        actor=owner,
        service_id=service.id,
        module_code=CanonicalModule.SOFTWARE,
    )
    reprocessed_1 = reprocess_raw_telemetry_record(raw_record_id=raw1.id)
    assert reprocessed_1.status == "processed"
    assert reprocessed_1.raw_record.attempt_count == 2
    assert reprocessed_1.raw_record.processing_status == RawTelemetryRecord.ProcessingStatus.PROCESSED

    # Deactivating Service module immediately blocks ingestion again
    deactivate_service_monitoring_module(
        organization=org,
        actor=owner,
        service_id=service.id,
        module_code=CanonicalModule.SOFTWARE,
    )
    r3 = hook_client.post(
        "/api/v1/telemetry/webhooks/generic/",
        data=json.dumps({"message": "blocked after service mapping deactivated"}),
        content_type="application/json",
        HTTP_AUTHORIZATION=f"Bearer {cred.key_id}.{secret}",
    )
    assert r3.status_code == 403

    # Reactivate service module, then test invalid payload failure (non-retryable)
    assign_service_monitoring_module(
        organization=org,
        actor=owner,
        service_id=service.id,
        module_code=CanonicalModule.SOFTWARE,
    )
    bad_sev = hook_client.post(
        "/api/v1/telemetry/webhooks/generic/",
        data=json.dumps({"severity": "nonexistent", "message": "bad severity"}),
        content_type="application/json",
        HTTP_AUTHORIZATION=f"Bearer {cred.key_id}.{secret}",
    )
    assert bad_sev.status_code == 400
    bad_raw = RawTelemetryRecord.objects.latest("created_at")
    assert bad_raw.processing_status == RawTelemetryRecord.ProcessingStatus.FAILED
    assert bad_raw.failure_reason_code == "invalid_severity"
    with pytest.raises(DRFValidationError):
        reprocess_raw_telemetry_record(raw_record_id=bad_raw.id)

    # Deactivate Org module -> blocked
    deactivate_organization_module(
        organization=org,
        actor=owner,
        module_code=CanonicalModule.SOFTWARE,
    )
    assert (
        hook_client.post(
            "/api/v1/telemetry/webhooks/generic/",
            data=json.dumps({"message": "blocked after org deactivation"}),
            content_type="application/json",
            HTTP_AUTHORIZATION=f"Bearer {cred.key_id}.{secret}",
        ).status_code
        == 403
    )
    activate_organization_module(
        organization=org,
        actor=owner,
        module_code=CanonicalModule.SOFTWARE,
    )

    # Archived environment blocks ingestion (and credential creation)
    archive_environment(
        organization=org,
        actor=owner,
        service_id=service.id,
        environment_id=env.id,
    )
    assert (
        hook_client.post(
            "/api/v1/telemetry/webhooks/generic/",
            data=json.dumps({"message": "archived env"}),
            content_type="application/json",
            HTTP_AUTHORIZATION=f"Bearer {cred.key_id}.{secret}",
        ).status_code
        == 403
    )

    # Archived service blocks ingestion
    env2 = create_environment(
        organization=org,
        actor=owner,
        service_id=service.id,
        name="Dev",
        environment_type=Environment.EnvironmentType.DEVELOPMENT,
    )
    cred2, sec2 = create_ingestion_credential(
        organization=org,
        actor=owner,
        service_id=service.id,
        environment_id=env2.id,
        name="dev-hook",
    )
    archive_service(organization=org, actor=owner, service_id=service.id)
    assert (
        hook_client.post(
            "/api/v1/telemetry/webhooks/generic/",
            data=json.dumps({"message": "archived svc"}),
            content_type="application/json",
            HTTP_AUTHORIZATION=f"Bearer {cred2.key_id}.{sec2}",
        ).status_code
        == 403
    )

    # Suspended organization blocks ingestion
    org.status = Organization.Status.SUSPENDED
    org.save(update_fields=["status", "updated_at"])
    assert (
        hook_client.post(
            "/api/v1/telemetry/webhooks/generic/",
            data=json.dumps({"message": "suspended org"}),
            content_type="application/json",
            HTTP_AUTHORIZATION=f"Bearer {cred2.key_id}.{sec2}",
        ).status_code
        == 403
    )


@pytest.mark.django_db
def test_validation_limits_timestamps_and_sequential_deduplication() -> None:
    """Enforce content-type, payload size, JSON validity, timestamp skew bounds, and dedup."""
    sync_permission_catalog()
    owner = _create_verified_user(email="tel.dedup@example.com")
    owner_client = _auth_client(owner)
    org = _create_org_via_api(owner_client, name="Dedup Ops", slug="dedup-ops")
    service, env = _setup_software_service_and_env(owner=owner, org=org)
    cred, secret = create_ingestion_credential(
        organization=org,
        actor=owner,
        service_id=service.id,
        environment_id=env.id,
        name="dedup-hook",
    )
    hook_client = APIClient()
    auth_header = f"Bearer {cred.key_id}.{secret}"

    # Unsupported media type -> 415
    r_ct = hook_client.post(
        "/api/v1/telemetry/webhooks/generic/",
        data="message=hello",
        content_type="text/plain",
        HTTP_AUTHORIZATION=auth_header,
    )
    assert r_ct.status_code == 415

    # Malformed JSON -> 400
    r_malformed = hook_client.post(
        "/api/v1/telemetry/webhooks/generic/",
        data="{invalid-json",
        content_type="application/json",
        HTTP_AUTHORIZATION=auth_header,
    )
    assert r_malformed.status_code == 400

    # Non-object root JSON -> 400
    r_list = hook_client.post(
        "/api/v1/telemetry/webhooks/generic/",
        data=json.dumps([{"message": "list not allowed"}]),
        content_type="application/json",
        HTTP_AUTHORIZATION=auth_header,
    )
    assert r_list.status_code == 400

    # Oversized payload -> 413
    oversized = json.dumps({"message": "x" * (MAX_TELEMETRY_PAYLOAD_BYTES + 100)})
    r_big = hook_client.post(
        "/api/v1/telemetry/webhooks/generic/",
        data=oversized,
        content_type="application/json",
        HTTP_AUTHORIZATION=auth_header,
    )
    assert r_big.status_code == 413

    # Out-of-bounds timestamp (too old / too far in future) -> 400 + FAILED RawTelemetryRecord
    old_ts = (timezone.now() - timedelta(days=45)).isoformat()
    r_old = hook_client.post(
        "/api/v1/telemetry/webhooks/generic/",
        data=json.dumps({"message": "stale event", "occurred_at": old_ts}),
        content_type="application/json",
        HTTP_AUTHORIZATION=auth_header,
    )
    assert r_old.status_code == 400
    assert (
        RawTelemetryRecord.objects.filter(
            organization=org,
            failure_reason_code="timestamp_out_of_bounds",
        ).count()
        == 1
    )

    future_ts = (timezone.now() + timedelta(minutes=20)).isoformat()
    r_future = hook_client.post(
        "/api/v1/telemetry/webhooks/generic/",
        data=json.dumps({"message": "future event", "occurred_at": future_ts}),
        content_type="application/json",
        HTTP_AUTHORIZATION=auth_header,
    )
    assert r_future.status_code == 400

    # Deterministic fingerprint & duplicate delivery with source event_id
    occurred = timezone.now().replace(microsecond=0).isoformat()
    first = hook_client.post(
        "/api/v1/telemetry/webhooks/generic/",
        data=json.dumps(
            {
                "event_id": "evt-unique-42",
                "event_type": "checkout.failed",
                "severity": "error",
                "message": "Card gateway timeout",
                "occurred_at": occurred,
                "attributes": {"region": "us-east-1"},
            }
        ),
        content_type="application/json",
        HTTP_AUTHORIZATION=auth_header,
    )
    assert first.status_code == 201
    assert first.json()["deduplicated"] is False

    dup = hook_client.post(
        "/api/v1/telemetry/webhooks/generic/",
        data=json.dumps(
            {
                "event_id": "evt-unique-42",
                "event_type": "checkout.failed",
                "severity": "error",
                "message": "Card gateway timeout",
                "occurred_at": occurred,
            }
        ),
        content_type="application/json",
        HTTP_AUTHORIZATION=auth_header,
    )
    assert dup.status_code == 200
    assert dup.json()["deduplicated"] is True
    assert dup.json()["status"] == "duplicate"
    assert dup.json()["log_event_id"] == first.json()["log_event_id"]
    assert LogEvent.objects.filter(organization=org, source_event_id="evt-unique-42").count() == 1

    # Deterministic fingerprint WITHOUT event_id
    no_id_payload = {
        "event_type": "worker.retry",
        "severity": "warning",
        "message": "Queue depth high",
        "occurred_at": occurred,
        "attributes": {"queue": "emails"},
    }
    first_noid = hook_client.post(
        "/api/v1/telemetry/webhooks/generic/",
        data=json.dumps(no_id_payload),
        content_type="application/json",
        HTTP_AUTHORIZATION=auth_header,
    )
    assert first_noid.status_code == 201
    dup_noid = hook_client.post(
        "/api/v1/telemetry/webhooks/generic/",
        data=json.dumps(no_id_payload),
        content_type="application/json",
        HTTP_AUTHORIZATION=auth_header,
    )
    assert dup_noid.status_code == 200
    assert dup_noid.json()["log_event_id"] == first_noid.json()["log_event_id"]

    # Fingerprint function is deterministic
    fp1 = compute_event_fingerprint(
        organization_id=org.id,
        service_id=service.id,
        environment_id=env.id,
        source=IngestionCredential.SourceType.GENERIC_WEBHOOK,
        normalized={"source_event_id": "evt-unique-42"},
    )
    assert fp1 == first.json()["fingerprint"]


@pytest.mark.django_db(transaction=True)
def test_concurrent_duplicate_webhook_delivery_produces_single_log_event() -> None:
    """Parallel duplicate webhook deliveries produce exactly one LogEvent via DB constraint."""
    if connection.vendor == "sqlite":
        pytest.skip("Concurrent multi-thread transaction test requires PostgreSQL.")

    sync_permission_catalog()
    owner = _create_verified_user(email="tel.conc@example.com")
    owner_client = _auth_client(owner)
    org = _create_org_via_api(owner_client, name="Conc Ops", slug="conc-ops")
    service, env = _setup_software_service_and_env(owner=owner, org=org)
    cred, secret = create_ingestion_credential(
        organization=org,
        actor=owner,
        service_id=service.id,
        environment_id=env.id,
        name="conc-hook",
    )

    barrier = Barrier(2)
    payload = json.dumps(
        {
            "event_id": "concurrent-evt-99",
            "severity": "critical",
            "message": "Concurrent crash alert",
        }
    )

    def _send() -> int:
        close_old_connections()
        try:
            client = APIClient()
            barrier.wait(timeout=5)
            resp = client.post(
                "/api/v1/telemetry/webhooks/generic/",
                data=payload,
                content_type="application/json",
                HTTP_AUTHORIZATION=f"Bearer {cred.key_id}.{secret}",
            )
            return resp.status_code
        finally:
            close_old_connections()

    with ThreadPoolExecutor(max_workers=2) as pool:
        statuses = sorted(list(pool.map(lambda _: _send(), range(2))))

    assert statuses == [200, 201]
    assert LogEvent.objects.filter(organization=org, source_event_id="concurrent-evt-99").count() == 1


@pytest.mark.django_db
@override_settings(
    CACHES={
        "default": {
            "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
            "LOCATION": "telemetry-throttle-test",
        }
    }
)
def test_webhook_rate_limiting_and_hard_delete_blocks() -> None:
    """Webhook endpoint enforces TelemetryWebhookThrottle and telemetry models forbid hard delete."""
    cache.clear()
    sync_permission_catalog()
    owner = _create_verified_user(email="tel.throttle@example.com")
    owner_client = _auth_client(owner)
    org = _create_org_via_api(owner_client, name="Throttle Ops", slug="throttle-ops")
    service, env = _setup_software_service_and_env(owner=owner, org=org)
    cred, secret = create_ingestion_credential(
        organization=org,
        actor=owner,
        service_id=service.id,
        environment_id=env.id,
        name="throttle-hook",
    )

    hook_client = APIClient()
    from apps.telemetry.views import TelemetryWebhookThrottle

    original_rate = TelemetryWebhookThrottle.rate
    try:
        TelemetryWebhookThrottle.rate = "2/minute"
        for idx in range(2):
            ok = hook_client.post(
                "/api/v1/telemetry/webhooks/generic/",
                data=json.dumps({"event_id": f"thr-{idx}", "message": "ok"}),
                content_type="application/json",
                HTTP_AUTHORIZATION=f"Bearer {cred.key_id}.{secret}",
            )
            assert ok.status_code == 201

        throttled = hook_client.post(
            "/api/v1/telemetry/webhooks/generic/",
            data=json.dumps({"event_id": "thr-3", "message": "too many"}),
            content_type="application/json",
            HTTP_AUTHORIZATION=f"Bearer {cred.key_id}.{secret}",
        )
        assert throttled.status_code == 429
    finally:
        TelemetryWebhookThrottle.rate = original_rate
        cache.clear()

    raw = RawTelemetryRecord.objects.filter(organization=org).first()
    event = LogEvent.objects.filter(organization=org).first()
    assert raw is not None and event is not None

    with pytest.raises(DjangoValidationError):
        cred.delete()
    with pytest.raises(DjangoValidationError):
        raw.delete()
    with pytest.raises(DjangoValidationError):
        event.delete()


@pytest.mark.django_db
def test_digest_and_fingerprint_validators_enforce_normalized_sha256_hex() -> None:
    """Telemetry and alert digest/fingerprint fields normalize hex and reject non-SHA256 values on persistence and API paths."""
    sync_permission_catalog()
    owner = _create_verified_user(email="tel.sha256@example.com")
    owner_client = _auth_client(owner)
    org = _create_org_via_api(owner_client, name="SHA256 Ops", slug="sha256-ops")
    service, env = _setup_software_service_and_env(owner=owner, org=org)
    cred, secret = create_ingestion_credential(
        organization=org,
        actor=owner,
        service_id=service.id,
        environment_id=env.id,
        name="sha256-hook",
    )
    rule = create_alert_rule(
        organization=org,
        actor=owner,
        service_id=service.id,
        environment_id=env.id,
        name="SHA256 Event Rule",
        rule_type=AlertRule.RuleType.EVENT_MATCH,
        condition_config={"event_type": "sha256.api.alert"},
        severity=LogEvent.Severity.ERROR,
        cooldown_seconds=0,
    )

    now = timezone.now()
    valid_upper = hashlib.sha256(b"valid-sha256-seed").hexdigest().upper()
    valid_lower = valid_upper.lower()

    raw = RawTelemetryRecord.objects.create(
        organization=org,
        credential=cred,
        service=service,
        environment=env,
        payload_bytes=2,
        payload={},
        payload_hash=f"  {valid_upper}  ",
    )
    raw.refresh_from_db()
    assert raw.payload_hash == valid_lower

    log_event = LogEvent.objects.create(
        organization=org,
        service=service,
        environment=env,
        raw_record=raw,
        event_type="app.check",
        severity=LogEvent.Severity.ERROR,
        message="Valid fingerprint",
        occurred_at=now,
        received_at=now,
        fingerprint=f"  {valid_upper}  ",
    )
    log_event.refresh_from_db()
    assert log_event.fingerprint == valid_lower

    series = MetricSeries.objects.create(
        organization=org,
        service=service,
        environment=env,
        name="http_requests_total",
        metric_type=MetricSeries.MetricType.SUM,
        series_fingerprint=valid_upper,
    )
    series.refresh_from_db()
    assert series.series_fingerprint == valid_lower

    point = MetricPoint.objects.create(
        organization=org,
        service=service,
        environment=env,
        series=series,
        timestamp=now,
        value=1.0,
        point_fingerprint=valid_upper,
    )
    point.refresh_from_db()
    assert point.point_fingerprint == valid_lower

    persisted_alert = Alert.objects.create(
        organization=org,
        service=service,
        environment=env,
        rule=rule,
        title="Valid hex alert",
        first_detected_at=now,
        last_detected_at=now,
        fingerprint=f"  {valid_upper}  ",
        last_log_event=log_event,
    )
    persisted_alert.refresh_from_db()
    assert persisted_alert.fingerprint == valid_lower

    # Verify invalid digests cannot persist via Model.objects.create()
    invalid_values = ("fp-e2e-1", "a" * 63, "a" * 65, "g" * 64, "   ")
    for idx, bad in enumerate(invalid_values):
        with pytest.raises(DjangoValidationError) as cred_exc:
            IngestionCredential.objects.create(
                organization=org,
                service=service,
                environment=env,
                name=f"bad-cred-{idx}",
                secret_hash=bad,
                created_by=owner,
            )
        assert "secret_hash" in cred_exc.value.message_dict

        with pytest.raises(DjangoValidationError) as raw_exc:
            RawTelemetryRecord.objects.create(
                organization=org,
                credential=cred,
                service=service,
                environment=env,
                payload_bytes=2,
                payload={},
                payload_hash=bad,
            )
        assert "payload_hash" in raw_exc.value.message_dict

        with pytest.raises(DjangoValidationError) as log_exc:
            LogEvent.objects.create(
                organization=org,
                service=service,
                environment=env,
                raw_record=raw,
                event_type="app.check",
                severity=LogEvent.Severity.ERROR,
                message="Bad fingerprint",
                occurred_at=now,
                received_at=now,
                fingerprint=bad,
            )
        assert "fingerprint" in log_exc.value.message_dict

        with pytest.raises(DjangoValidationError) as series_exc:
            MetricSeries.objects.create(
                organization=org,
                service=service,
                environment=env,
                name=f"bad_series_{idx}",
                metric_type=MetricSeries.MetricType.GAUGE,
                series_fingerprint=bad,
            )
        assert "series_fingerprint" in series_exc.value.message_dict

        with pytest.raises(DjangoValidationError) as point_exc:
            MetricPoint.objects.create(
                organization=org,
                service=service,
                environment=env,
                series=series,
                timestamp=now,
                value=2.0,
                point_fingerprint=bad,
            )
        assert "point_fingerprint" in point_exc.value.message_dict

        with pytest.raises(DjangoValidationError) as alert_exc:
            Alert.objects.create(
                organization=org,
                service=service,
                environment=env,
                rule=rule,
                title=f"Bad hex alert {idx}",
                first_detected_at=now,
                last_detected_at=now,
                fingerprint=bad,
            )
        assert "fingerprint" in alert_exc.value.message_dict

    # Verify real HTTP webhook ingestion produces valid lowercase 64-char SHA-256 hex across Raw -> Log -> Alert -> Incident
    hook_client = APIClient()
    api_resp = hook_client.post(
        "/api/v1/telemetry/webhooks/generic/",
        data=json.dumps(
            {
                "event_id": "sha256-api-1",
                "event_type": "sha256.api.alert",
                "severity": "error",
                "message": "Verify end-to-end SHA-256 digests",
            }
        ),
        content_type="application/json",
        HTTP_AUTHORIZATION=f"Bearer {cred.key_id}.{secret}",
    )
    assert api_resp.status_code == 201
    api_body = api_resp.json()
    api_raw = RawTelemetryRecord.objects.get(pk=api_body["raw_record_id"])
    api_log = LogEvent.objects.get(pk=api_body["log_event_id"])
    api_alert = Alert.objects.get(rule=rule, last_log_event=api_log)
    api_incident = Incident.objects.get(organization=org, source_alert=api_alert)
    for digest in (
        api_raw.payload_hash,
        api_log.fingerprint,
        api_alert.fingerprint,
        api_incident.correlation_key,
    ):
        assert len(digest) == 64
        assert digest == digest.lower()
        assert all(ch in "0123456789abcdef" for ch in digest)



@pytest.mark.django_db
def test_webhook_normalization_preserves_all_severities_and_aliases() -> None:
    """Webhook normalization and ingestion preserve canonical severities and supported aliases."""
    now = timezone.now()
    expected_map = {
        "debug": LogEvent.Severity.DEBUG,
        "trace": LogEvent.Severity.DEBUG,
        "info": LogEvent.Severity.INFO,
        "informational": LogEvent.Severity.INFO,
        "warn": LogEvent.Severity.WARNING,
        "warning": LogEvent.Severity.WARNING,
        "err": LogEvent.Severity.ERROR,
        "error": LogEvent.Severity.ERROR,
        "crit": LogEvent.Severity.CRITICAL,
        "critical": LogEvent.Severity.CRITICAL,
        "fatal": LogEvent.Severity.CRITICAL,
    }
    for raw_level, expected_severity in expected_map.items():
        normalized = normalize_generic_webhook_payload(
            payload={
                "event_type": "severity.check",
                "severity": raw_level.upper(),
                "message": f"Check {raw_level}",
            },
            received_at=now,
        )
        assert normalized["severity"] == expected_severity

    with pytest.raises(NormalizationError) as bad_sev:
        normalize_generic_webhook_payload(
            payload={
                "event_type": "severity.check",
                "severity": "unknown-level",
                "message": "Invalid",
            },
            received_at=now,
        )
    assert bad_sev.value.code == "invalid_severity"

    sync_permission_catalog()
    owner = _create_verified_user(email="tel.sev@example.com")
    owner_client = _auth_client(owner)
    org = _create_org_via_api(owner_client, name="Severity Ops", slug="severity-ops")
    service, env = _setup_software_service_and_env(owner=owner, org=org)
    cred, secret = create_ingestion_credential(
        organization=org,
        actor=owner,
        service_id=service.id,
        environment_id=env.id,
        name="severity-hook",
    )

    hook_client = APIClient()
    for idx, (raw_level, expected_severity) in enumerate(
        (
            ("warning", LogEvent.Severity.WARNING),
            ("error", LogEvent.Severity.ERROR),
            ("critical", LogEvent.Severity.CRITICAL),
            ("fatal", LogEvent.Severity.CRITICAL),
        )
    ):
        resp = hook_client.post(
            "/api/v1/telemetry/webhooks/generic/",
            data=json.dumps(
                {
                    "event_id": f"sev-evt-{idx}",
                    "event_type": "billing.check",
                    "severity": raw_level,
                    "message": f"Webhook {raw_level}",
                }
            ),
            content_type="application/json",
            HTTP_AUTHORIZATION=f"Bearer {cred.key_id}.{secret}",
        )
        assert resp.status_code == 201
        event = LogEvent.objects.get(organization=org, source_event_id=f"sev-evt-{idx}")
        assert event.severity == expected_severity


@pytest.mark.django_db
@override_settings(
    CACHES={
        "default": {
            "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
            "LOCATION": "telemetry-webhook-dynamic-throttle-test",
        }
    },
    REST_FRAMEWORK={
        **settings.REST_FRAMEWORK,
        "DEFAULT_THROTTLE_RATES": {
            **settings.REST_FRAMEWORK["DEFAULT_THROTTLE_RATES"],
            "telemetry_webhook": "2/minute",
        },
    },
)
def test_telemetry_webhook_throttle_respects_dynamic_settings_override() -> None:
    """TelemetryWebhookThrottle honors runtime DEFAULT_THROTTLE_RATES overrides."""
    cache.clear()
    client = APIClient()
    for _ in range(2):
        resp = client.post(
            "/api/v1/telemetry/webhooks/generic/",
            data=b"{}",
            content_type="application/json",
        )
        assert resp.status_code == 401
    throttled = client.post(
        "/api/v1/telemetry/webhooks/generic/",
        data=b"{}",
        content_type="application/json",
    )
    assert throttled.status_code == 429
    assert "Retry-After" in throttled.headers
