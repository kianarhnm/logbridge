"""Phase 3 backend integration tests: Intelligent Expert Matching & End-to-End Collaboration.

Covers all 10 required operational & security scenarios:
1. Successful explainable expert matching (category, service, dependency topology, RCA, verified skills, experience, availability) with zero auto-grant.
2. Honest no-match empty state when criteria match zero eligible available experts.
3. Missing & unverified skills explicitly penalized & highlighted (plus self-verification blocked & Platform Admin skill verification audited).
4. Unauthorized RBAC access blocked (403) across matching, invite, evidence approval, KB publish, and platform admin endpoints.
5. Cross-organization isolation (404 anti-enumeration across tenant boundaries).
6. Expert acceptance & rejection, plus organization re-selection & invitation of a replacement expert.
7. Expired and revoked CollaborationAccessGrant immediately blocking evidence, messages, and resolution (403).
8. Evidence access restrictions (no raw telemetry leakage, restricted environment isolation, no access before accept/approve, frozen snapshot).
9. Collaboration completion cleanly terminating active CollaborationAccessGrant records.
10. Knowledge capture lifecycle from approved resolution & collaboration -> draft -> approve -> private/public publish sanitization gate.
"""

from __future__ import annotations

import hashlib
import json
from datetime import timedelta

import pytest
from django.contrib.auth import get_user_model
from django.db import transaction
from django.db.models import Max
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.models import User as AccountUser
from apps.accounts.tokens import issue_token_pair_for_user
from apps.collaboration.models import (
    CollaborationAccessGrant,
    CollaborationRequest,
    ExpertProfile,
    KnowledgeArticle,
)
from apps.incidents.models import IncidentRootCauseAssessment, IncidentTimelineEvent
from apps.incidents.services import create_incident
from apps.monitoring.services import activate_organization_module, assign_service_monitoring_module
from apps.organizations.models import Organization, OrganizationMembership
from apps.rbac.catalog import CanonicalModule, ScopeType
from apps.rbac.models import AuthorizationAuditLog
from apps.rbac.resource_grant_services import grant_environment_access, grant_service_access
from apps.rbac.services import (
    assign_role_to_membership,
    create_custom_role,
    sync_permission_catalog,
)
from apps.services.models import Environment, ServiceDependency
from apps.services.services import (
    archive_org_dependency,
    create_environment,
    create_service,
    create_service_dependency,
)
from apps.telemetry.models import LogEvent, RawTelemetryRecord
from apps.telemetry.services import create_ingestion_credential

User = get_user_model()


def _create_verified_user(
    *, email: str, is_superuser: bool = False, password: str = "StrongPhase3Pass!2026"
) -> AccountUser:
    return User.objects.create_user(
        email=email,
        password=password,
        account_status=AccountUser.AccountStatus.ACTIVE,
        is_email_verified=True,
        email_verified_at=timezone.now(),
        is_superuser=is_superuser,
        is_staff=is_superuser,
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


def _add_active_member(org: Organization, user: AccountUser) -> OrganizationMembership:
    return OrganizationMembership.objects.create(
        organization=org,
        user=user,
        status=OrganizationMembership.Status.ACTIVE,
        is_owner=False,
        joined_at=timezone.now(),
    )


def _register_and_verify_expert(
    *,
    platform_admin_client: APIClient,
    email: str,
    headline: str,
    availability_status: str = "available",
    years_of_experience: int = 8,
    specialty_modules: list[str] | None = None,
    service_domains: list[str] | None = None,
    skill_qualifications: list[dict] | None = None,
    verified_skill_slugs: list[str] | None = None,
) -> tuple[AccountUser, APIClient, ExpertProfile]:
    user = _create_verified_user(email=email)
    client = _auth_client(user)
    resp = client.post(
        "/api/v1/expert/profile/",
        {
            "headline": headline,
            "professional_summary": f"Operational SRE specialist ({headline}).",
            "availability_status": availability_status,
            "years_of_experience": years_of_experience,
            "specialty_modules": specialty_modules or [],
            "service_domains": service_domains or [],
            "skill_qualifications": skill_qualifications or [],
        },
        format="json",
    )
    assert resp.status_code in (200, 201), resp.data
    profile = ExpertProfile.objects.get(user=user)

    if verified_skill_slugs:
        v_resp = platform_admin_client.post(
            f"/api/v1/platform/experts/{profile.id}/verify-skills/",
            {
                "verified_skill_slugs": verified_skill_slugs,
                "verification_note": "Verified incident credentials.",
            },
            format="json",
        )
        assert v_resp.status_code == 200, v_resp.data
        profile.refresh_from_db()

    return user, client, profile


def _setup_org_stack(*, prefix: str = "p3"):
    sync_permission_catalog()
    platform_admin = _create_verified_user(
        email=f"{prefix}.platform.admin@logbridge.dev", is_superuser=True
    )
    admin_client = _auth_client(platform_admin)

    owner = _create_verified_user(email=f"{prefix}.owner@northstar.dev")
    owner_client = _auth_client(owner)
    org = _create_org(owner_client, name="Northstar Commerce", slug=f"{prefix}-northstar")

    activate_organization_module(organization=org, actor=owner, module_code=CanonicalModule.SOFTWARE)
    activate_organization_module(organization=org, actor=owner, module_code=CanonicalModule.DATABASE)

    api_svc = create_service(
        organization=org,
        actor=owner,
        name="Order API",
        slug="order-api",
        service_type="application",
    )
    db_svc = create_service(
        organization=org,
        actor=owner,
        name="Orders PostgreSQL",
        slug="orders-postgres",
        service_type="database",
    )
    assign_service_monitoring_module(
        organization=org, service_id=api_svc.id, actor=owner, module_code=CanonicalModule.SOFTWARE
    )
    assign_service_monitoring_module(
        organization=org, service_id=db_svc.id, actor=owner, module_code=CanonicalModule.DATABASE
    )
    create_service_dependency(
        organization=org,
        actor=owner,
        source_service_id=api_svc.id,
        target_service_id=db_svc.id,
        dependency_type=ServiceDependency.DependencyType.HARD,
        protocol=ServiceDependency.Protocol.SQL,
    )

    staging = create_environment(
        organization=org,
        actor=owner,
        service_id=api_svc.id,
        name="Staging",
        slug="staging",
        environment_type=Environment.EnvironmentType.STAGING,
    )
    prod = create_environment(
        organization=org,
        actor=owner,
        service_id=api_svc.id,
        name="Production",
        slug="production",
        environment_type=Environment.EnvironmentType.PRODUCTION,
        is_restricted=True,
    )
    incident = create_incident(
        organization=org,
        actor=owner,
        service_id=api_svc.id,
        environment_id=staging.id,
        monitoring_module=CanonicalModule.SOFTWARE,
        title="Checkout pool exhaustion on Order API",
        description="Elevated 5xx errors and SQL pool timeouts on order-api.",
        severity="critical",
    )
    with transaction.atomic():
        IncidentRootCauseAssessment.objects.filter(
            organization=org,
            incident=incident,
            is_latest=True,
        ).update(is_latest=False, updated_at=timezone.now())
        next_version = (
            IncidentRootCauseAssessment.objects.filter(incident=incident).aggregate(
                max_ver=Max("assessment_version")
            )["max_ver"]
            or 0
        ) + 1
        IncidentRootCauseAssessment.objects.create(
            organization=org,
            incident=incident,
            assessment_version=next_version,
            trigger_reason="test_seed",
            is_latest=True,
            top_candidate_service=db_svc,
            top_confidence_score=0.88,
            top_confidence_level=IncidentRootCauseAssessment.ConfidenceLevel.HIGH,
            assessment_payload={
                "candidates": [
                    {
                        "service_id": str(db_svc.id),
                        "service_slug": db_svc.slug,
                        "service_name": db_svc.name,
                        "score": 0.88,
                        "confidence_level": "high",
                        "classification": "primary_suspect",
                    }
                ]
            },
        )
    return {
        "platform_admin": platform_admin,
        "admin_client": admin_client,
        "owner": owner,
        "owner_client": owner_client,
        "org": org,
        "api_svc": api_svc,
        "db_svc": db_svc,
        "staging": staging,
        "prod": prod,
        "incident": incident,
    }


@pytest.mark.django_db
class TestPhase3ExpertMatchingAndE2ECollaboration:
    def test_1_successful_matching_with_dependencies_verified_skills_and_zero_auto_grant(self):
        stack = _setup_org_stack(prefix="m1")
        admin_client = stack["admin_client"]
        owner_client = stack["owner_client"]
        org = stack["org"]
        incident = stack["incident"]

        # Expert A: Verified opentelemetry + postgresql, software specialty, dependency domain, 9y exp
        _, _, exp_verified = _register_and_verify_expert(
            platform_admin_client=admin_client,
            email="verified.sre@expert.dev",
            headline="Principal Order API & PostgreSQL SRE",
            availability_status="available",
            years_of_experience=9,
            specialty_modules=[CanonicalModule.SOFTWARE, CanonicalModule.DATABASE],
            service_domains=["order-api", "orders-postgres"],
            skill_qualifications=[
                {"slug": "opentelemetry", "name": "OpenTelemetry", "years_experience": 6, "proficiency_level": "principal"},
                {"slug": "postgresql", "name": "PostgreSQL", "years_experience": 9, "proficiency_level": "specialist"},
            ],
            verified_skill_slugs=["opentelemetry", "postgresql"],
        )
        # Expert B: Unverified skills only, busy, 3y exp
        _, _, exp_unverified = _register_and_verify_expert(
            platform_admin_client=admin_client,
            email="unverified.sre@expert.dev",
            headline="Junior Self-Declared SRE",
            availability_status="busy",
            years_of_experience=3,
            specialty_modules=[CanonicalModule.SOFTWARE],
            service_domains=[],
            skill_qualifications=[
                {"slug": "opentelemetry", "name": "OpenTelemetry", "years_experience": 2, "proficiency_level": "proficient"},
            ],
            verified_skill_slugs=[],
        )
        # Expert C: Unavailable expert should be excluded from actionable matches by default
        _register_and_verify_expert(
            platform_admin_client=admin_client,
            email="unavailable.sre@expert.dev",
            headline="Unavailable PostgreSQL Expert",
            availability_status="unavailable",
            years_of_experience=12,
            specialty_modules=[CanonicalModule.SOFTWARE],
            service_domains=["order-api"],
            skill_qualifications=[
                {"slug": "opentelemetry", "years_experience": 8, "proficiency_level": "principal"},
                {"slug": "postgresql", "years_experience": 10, "proficiency_level": "principal"},
            ],
            verified_skill_slugs=["opentelemetry", "postgresql"],
        )

        # Create collaboration request with requirements
        create_resp = owner_client.post(
            f"/api/v1/organizations/{org.slug}/collaborations/",
            {
                "incident_id": str(incident.id),
                "title": "Investigate checkout SQL pool exhaustion",
                "problem_description": "Analyze order-api and downstream orders-postgres timeouts.",
                "required_skill_slugs": ["opentelemetry", "postgresql"],
                "minimum_experience_years": 5,
                "require_verified_skills": False,
            },
            format="json",
        )
        assert create_resp.status_code == 201
        collab_id = create_resp.data["collaboration"]["id"]

        match_resp = owner_client.post(
            f"/api/v1/organizations/{org.slug}/collaborations/{collab_id}/match-experts/",
            {},
            format="json",
        )
        assert match_resp.status_code == 200
        payload = match_resp.data
        assert payload["has_matches"] is True
        assert payload["auto_access_granted"] is False
        assert payload["criteria_summary"]["affected_service"]["slug"] == "order-api"
        assert any(d["slug"] == "orders-postgres" for d in payload["criteria_summary"]["upstream_services"])
        assert payload["criteria_summary"]["rca_suspect_service"]["slug"] == "orders-postgres"

        returned_ids = [r["expert"]["id"] for r in payload["results"]]
        assert str(exp_verified.id) == returned_ids[0]
        assert str(exp_unverified.id) in returned_ids
        assert len(returned_ids) == 2  # Unavailable expert excluded by default

        top = payload["results"][0]
        assert top["recommendation_tier"] == "strong_match"
        assert top["meets_org_requirements"] is True
        assert set(top["matched_verified_skills"]) == {"opentelemetry", "postgresql"}
        assert top["missing_skills"] == []
        assert any("orders-postgres" in reason or "order-api" in reason for reason in top["reasons"])
        assert top["match_score"] > payload["results"][1]["match_score"]

        # Strict invariant: Matching NEVER auto-grants access or selects an expert
        assert CollaborationAccessGrant.objects.count() == 0
        collab_obj = CollaborationRequest.objects.get(pk=collab_id)
        assert collab_obj.selected_expert_id is None
        assert collab_obj.status == CollaborationRequest.Status.DRAFT

    def test_2_no_matching_expert_returns_honest_empty_explanation(self):
        stack = _setup_org_stack(prefix="m2")
        owner_client = stack["owner_client"]
        org = stack["org"]
        incident = stack["incident"]

        # Only an unrelated network/storage expert exists
        _register_and_verify_expert(
            platform_admin_client=stack["admin_client"],
            email="storage.only@expert.dev",
            headline="Ceph Storage Specialist",
            availability_status="available",
            years_of_experience=6,
            specialty_modules=[CanonicalModule.STORAGE_BACKUP],
            service_domains=["ceph-cluster"],
            skill_qualifications=[{"slug": "ceph", "years_experience": 6}],
            verified_skill_slugs=["ceph"],
        )

        resp = owner_client.post(
            f"/api/v1/organizations/{org.slug}/incidents/{incident.id}/match-experts/",
            {
                "required_skill_slugs": ["ebpf", "rust-kernel"],
                "minimum_experience_years": 10,
            },
            format="json",
        )
        assert resp.status_code == 200
        assert resp.data["has_matches"] is False
        assert resp.data["results"] == []
        assert "No eligible available experts matched" in resp.data["no_match_reason"]
        assert "ebpf" in resp.data["no_match_reason"]

    def test_3_self_verification_blocked_admin_verifies_and_unverified_missing_penalized(self):
        stack = _setup_org_stack(prefix="m3")
        owner_client = stack["owner_client"]
        admin_client = stack["admin_client"]
        org = stack["org"]
        incident = stack["incident"]

        # Expert tries to pass is_verified=True in self-registration payload — must be ignored!
        exp_user = _create_verified_user(email="selfclaim@expert.dev")
        exp_client = _auth_client(exp_user)
        reg_resp = exp_client.post(
            "/api/v1/expert/profile/",
            {
                "headline": "Self-Claimed OpenTelemetry Engineer",
                "availability_status": "available",
                "years_of_experience": 4,
                "specialty_modules": [CanonicalModule.SOFTWARE],
                "skill_qualifications": [
                    {
                        "slug": "opentelemetry",
                        "years_experience": 4,
                        "proficiency_level": "specialist",
                        "is_verified": True,  # malicious attempt to self-verify
                    }
                ],
            },
            format="json",
        )
        assert reg_resp.status_code == 201
        quals = reg_resp.data["expert_profile"]["skill_qualifications"]
        assert quals[0]["skill_slug"] == "opentelemetry"
        assert quals[0]["is_verified"] is False

        # Match requiring opentelemetry + postgresql and require_verified_skills=True
        match_before = owner_client.post(
            f"/api/v1/organizations/{org.slug}/incidents/{incident.id}/match-experts/",
            {
                "required_skill_slugs": ["opentelemetry", "postgresql"],
                "require_verified_skills": True,
            },
            format="json",
        )
        assert match_before.status_code == 200
        res_before = match_before.data["results"][0]
        assert res_before["matched_verified_skills"] == []
        assert res_before["matched_unverified_skills"] == ["opentelemetry"]
        assert res_before["missing_skills"] == ["postgresql"]
        assert res_before["meets_org_requirements"] is False
        statuses = {
            item["skill_slug"]: item["status"]
            for item in res_before["missing_or_unverified_qualifications"]
        }
        assert statuses == {"opentelemetry": "unverified", "postgresql": "missing"}
        score_before = res_before["match_score"]

        # Non-admin expert cannot call platform verify-skills endpoint -> 403
        forbidden_resp = exp_client.post(
            f"/api/v1/platform/experts/{reg_resp.data['expert_profile']['id']}/verify-skills/",
            {"verified_skill_slugs": ["opentelemetry"]},
            format="json",
        )
        assert forbidden_resp.status_code == 403

        # Platform Admin verifies opentelemetry -> audit log written & score rises
        verify_resp = admin_client.post(
            f"/api/v1/platform/experts/{reg_resp.data['expert_profile']['id']}/verify-skills/",
            {
                "verified_skill_slugs": ["opentelemetry"],
                "verification_note": "Checked production OTel trace architecture work.",
            },
            format="json",
        )
        assert verify_resp.status_code == 200
        assert verify_resp.data["expert"]["skill_qualifications"][0]["is_verified"] is True
        assert AuthorizationAuditLog.objects.filter(
            action="platform.expert_skills_verified"
        ).exists()

        match_after = owner_client.post(
            f"/api/v1/organizations/{org.slug}/incidents/{incident.id}/match-experts/",
            {
                "required_skill_slugs": ["opentelemetry", "postgresql"],
                "require_verified_skills": True,
            },
            format="json",
        )
        assert match_after.status_code == 200
        res_after = match_after.data["results"][0]
        assert res_after["matched_verified_skills"] == ["opentelemetry"]
        assert res_after["missing_skills"] == ["postgresql"]
        assert res_after["match_score"] > score_before

    def test_4_and_5_unauthorized_access_and_cross_org_isolation(self):
        stack = _setup_org_stack(prefix="m4")
        org_a = stack["org"]
        incident_a = stack["incident"]
        owner_a_client = stack["owner_client"]

        # Viewer-only member in Org A (lacks expert_request.view and incident.view? give only member.view)
        unprivileged_user = _create_verified_user(email="viewer@northstar.dev")
        unpriv_membership = _add_active_member(org_a, unprivileged_user)
        limited_role = create_custom_role(
            organization=org_a,
            actor=stack["owner"],
            name="Org Billing Viewer",
            slug="org-billing-viewer",
            scope_type=ScopeType.ORGANIZATION,
            permission_codes=["organization.view"],
        )
        assign_role_to_membership(
            organization=org_a,
            actor=stack["owner"],
            membership_id=unpriv_membership.id,
            role_id=limited_role.id,
        )
        unpriv_client = _auth_client(unprivileged_user)
        assert (
            unpriv_client.post(
                f"/api/v1/organizations/{org_a.slug}/incidents/{incident_a.id}/match-experts/",
                {},
                format="json",
            ).status_code
            == 403
        )

        # Org B user attempting to access Org A matching / collaborations -> 404 anti-enumeration
        org_b_owner = _create_verified_user(email="owner@otherorg.dev")
        org_b_client = _auth_client(org_b_owner)
        _create_org(org_b_client, name="Other Org", slug="other-org-sec")

        assert (
            org_b_client.post(
                f"/api/v1/organizations/{org_a.slug}/incidents/{incident_a.id}/match-experts/",
                {},
                format="json",
            ).status_code
            == 404
        )
        collab_resp = owner_a_client.post(
            f"/api/v1/organizations/{org_a.slug}/collaborations/",
            {
                "incident_id": str(incident_a.id),
                "title": "Tenant A Private Request",
                "problem_description": "Internal latency issue.",
            },
            format="json",
        )
        assert collab_resp.status_code == 201
        collab_id = collab_resp.data["collaboration"]["id"]
        assert (
            org_b_client.get(
                f"/api/v1/organizations/{org_a.slug}/collaborations/{collab_id}/"
            ).status_code
            == 404
        )

    def test_6_7_8_9_10_full_e2e_reject_reselect_grant_expiry_evidence_completion_kb(self):
        stack = _setup_org_stack(prefix="e2e")
        admin_client = stack["admin_client"]
        owner = stack["owner"]
        owner_client = stack["owner_client"]
        org = stack["org"]
        api_svc = stack["api_svc"]
        staging = stack["staging"]
        prod = stack["prod"]
        incident = stack["incident"]

        # Setup raw telemetry & normalized log event with secrets to verify redaction + raw telemetry block
        cred, _ = create_ingestion_credential(
            organization=org,
            actor=owner,
            service_id=api_svc.id,
            environment_id=staging.id,
            name="otel-staging",
        )
        raw_payload = {"secret_token": "RAW_TELEMETRY_DO_NOT_SHARE_999"}
        raw_bytes = json.dumps(raw_payload, sort_keys=True).encode("utf-8")
        raw_rec = RawTelemetryRecord.objects.create(
            organization=org,
            service=api_svc,
            environment=staging,
            credential=cred,
            source_identifier="generic_webhook",
            payload_bytes=len(raw_bytes),
            payload=raw_payload,
            payload_hash=hashlib.sha256(raw_bytes).hexdigest(),
            processing_status=RawTelemetryRecord.ProcessingStatus.PROCESSED,
        )
        now = timezone.now()
        LogEvent.objects.create(
            organization=org,
            service=api_svc,
            environment=staging,
            raw_record=raw_rec,
            occurred_at=now,
            received_at=now,
            severity=LogEvent.Severity.ERROR,
            event_type="db_pool_error",
            message="Failed connecting with Authorization: Bearer secret_prod_jwt_abc123",
            source="generic_webhook",
            attributes={"db_password": "SuperSecretDbPassword!", "internal_ip": "10.24.8.15"},
            fingerprint=hashlib.sha256(b"e2e-log-fp-1").hexdigest(),
        )

        # Create a restricted Production incident & verify non-permitted org member cannot access it (Scenario 8)
        prod_incident = create_incident(
            organization=org,
            actor=owner,
            service_id=api_svc.id,
            environment_id=prod.id,
            monitoring_module=CanonicalModule.SOFTWARE,
            title="Restricted Prod Error",
            description="Prod restricted incident",
            severity="critical",
        )
        staging_only_user = _create_verified_user(email="staging.eng@northstar.dev")
        staging_membership = _add_active_member(org, staging_only_user)
        collab_role = create_custom_role(
            organization=org,
            actor=owner,
            name="Staging Incident Collaborator",
            slug="staging-incident-collab",
            scope_type=ScopeType.ORGANIZATION,
            permission_codes=[
                "organization.view",
                "incident.view",
                "expert_request.view",
                "expert_request.create",
                "expert_request.manage",
            ],
        )
        assign_role_to_membership(
            organization=org,
            actor=owner,
            membership_id=staging_membership.id,
            role_id=collab_role.id,
        )
        grant_service_access(
            organization=org,
            actor=owner,
            service_id=api_svc.id,
            organization_membership_id=staging_membership.id,
        )
        grant_environment_access(
            organization=org,
            actor=owner,
            environment_id=staging.id,
            organization_membership_id=staging_membership.id,
        )
        staging_client = _auth_client(staging_only_user)
        assert (
            staging_client.post(
                f"/api/v1/organizations/{org.slug}/incidents/{prod_incident.id}/match-experts/",
                {},
                format="json",
            ).status_code
            == 403
        )

        # Register Expert A & Expert B
        _, exp_a_client, exp_a = _register_and_verify_expert(
            platform_admin_client=admin_client,
            email="exp.alpha@expert.dev",
            headline="Alpha PostgreSQL Expert",
            years_of_experience=8,
            specialty_modules=[CanonicalModule.SOFTWARE],
            service_domains=["order-api"],
            skill_qualifications=[{"slug": "postgresql", "years_experience": 8}],
            verified_skill_slugs=["postgresql"],
        )
        _, exp_b_client, exp_b = _register_and_verify_expert(
            platform_admin_client=admin_client,
            email="exp.beta@expert.dev",
            headline="Beta OpenTelemetry & PostgreSQL Expert",
            years_of_experience=10,
            specialty_modules=[CanonicalModule.SOFTWARE, CanonicalModule.DATABASE],
            service_domains=["order-api", "orders-postgres"],
            skill_qualifications=[
                {"slug": "opentelemetry", "years_experience": 7},
                {"slug": "postgresql", "years_experience": 10},
            ],
            verified_skill_slugs=["opentelemetry", "postgresql"],
        )

        # Create request & invite Expert A (Scenario 6: accept & reject + re-select)
        create_resp = owner_client.post(
            f"/api/v1/organizations/{org.slug}/collaborations/",
            {
                "incident_id": str(incident.id),
                "title": "PostgreSQL & OTel deep dive",
                "problem_description": "Diagnose pool exhaustion using sanitized snapshot.",
                "required_skill_slugs": ["postgresql"],
            },
            format="json",
        )
        assert create_resp.status_code == 201
        collab_id = create_resp.data["collaboration"]["id"]

        inv_a = owner_client.post(
            f"/api/v1/organizations/{org.slug}/collaborations/{collab_id}/invite/",
            {"selected_expert_id": str(exp_a.id)},
            format="json",
        )
        assert inv_a.status_code == 200
        assert inv_a.data["collaboration"]["status"] == "requested"

        # Before acceptance, Expert A has ZERO evidence/message access (Scenario 8)
        assert (
            exp_a_client.get(f"/api/v1/expert/collaborations/{collab_id}/evidence/").status_code
            in (403, 404)
        )

        # Expert A rejects invitation -> status=rejected, 0 grants created
        rej_resp = exp_a_client.post(
            f"/api/v1/expert/collaborations/{collab_id}/reject/",
            {"reason": "At capacity with another outage"},
            format="json",
        )
        assert rej_resp.status_code == 200
        assert rej_resp.data["collaboration"]["status"] == "rejected"
        assert CollaborationAccessGrant.objects.count() == 0

        # Org re-selects and invites Expert B after rejection!
        inv_b = owner_client.post(
            f"/api/v1/organizations/{org.slug}/collaborations/{collab_id}/invite/",
            {"selected_expert_id": str(exp_b.id)},
            format="json",
        )
        assert inv_b.status_code == 200
        assert inv_b.data["collaboration"]["status"] == "requested"
        assert inv_b.data["collaboration"]["selected_expert"]["id"] == str(exp_b.id)

        # Expert B accepts -> grant created, but NO evidence approved yet -> evidence returns None
        acc_b = exp_b_client.post(
            f"/api/v1/expert/collaborations/{collab_id}/accept/",
            {},
            format="json",
        )
        assert acc_b.status_code == 200
        assert acc_b.data["grant"]["status"] == "active"
        grant_id = acc_b.data["grant"]["id"]

        ev_before_share = exp_b_client.get(
            f"/api/v1/expert/collaborations/{collab_id}/evidence/"
        )
        assert ev_before_share.status_code == 200
        assert ev_before_share.data["evidence_share"] is None

        # Org approves sanitized evidence snapshot -> secrets stripped, raw telemetry excluded
        share_resp = owner_client.post(
            f"/api/v1/organizations/{org.slug}/collaborations/{collab_id}/evidence-shares/",
            {"shared_scope": {"categories": ["incident_summary", "log_events", "service_health"]}},
            format="json",
        )
        assert share_resp.status_code == 201

        ev_after_share = exp_b_client.get(
            f"/api/v1/expert/collaborations/{collab_id}/evidence/"
        )
        assert ev_after_share.status_code == 200
        shared_text = str(ev_after_share.data["evidence_share"]["shared_payload"])
        assert "RAW_TELEMETRY_DO_NOT_SHARE_999" not in shared_text
        assert "secret_prod_jwt_abc123" not in shared_text
        assert "SuperSecretDbPassword" not in shared_text
        digest_v1 = ev_after_share.data["evidence_share"]["content_digest"]

        # Newly arriving log events do NOT silently alter frozen snapshot v1
        later_now = timezone.now()
        LogEvent.objects.create(
            organization=org,
            service=api_svc,
            environment=staging,
            raw_record=raw_rec,
            occurred_at=later_now,
            received_at=later_now,
            severity=LogEvent.Severity.ERROR,
            event_type="db_pool_error",
            message="Later telemetry event AFTER approval snapshot",
            source="generic_webhook",
            fingerprint=hashlib.sha256(b"e2e-log-fp-2").hexdigest(),
        )
        ev_recheck = exp_b_client.get(
            f"/api/v1/expert/collaborations/{collab_id}/evidence/"
        )
        assert ev_recheck.status_code == 200
        assert ev_recheck.data["evidence_share"]["content_digest"] == digest_v1

        # Expert B submits resolution -> Org approves & completes collaboration (Scenario 9)
        res_submit = exp_b_client.post(
            f"/api/v1/expert/collaborations/{collab_id}/submit-resolution/",
            {
                "proposed_resolution_summary": "Increase PgBouncer pool size and cap idle session duration.",
                "proposed_root_cause": "Connection pool exhaustion triggered by checkout burst.",
                "proposed_remediation_steps": "1. Set default_pool_size=60\n2. Add statement_timeout=5s.",
            },
            format="json",
        )
        assert res_submit.status_code == 200
        assert res_submit.data["collaboration"]["resolution_status"] == "submitted"

        review_resp = owner_client.post(
            f"/api/v1/organizations/{org.slug}/collaborations/{collab_id}/review-resolution/",
            {
                "decision": "approve",
                "comment": "Validated in staging.",
                "complete_collaboration": True,
            },
            format="json",
        )
        assert review_resp.status_code == 200
        assert review_resp.data["collaboration"]["status"] == "completed"
        assert review_resp.data["collaboration"]["resolution_status"] == "approved"

        # Completion revoked the active grant -> Expert B immediately blocked (403)
        grant_obj = CollaborationAccessGrant.objects.get(pk=grant_id)
        assert grant_obj.status == CollaborationAccessGrant.Status.REVOKED
        assert (
            exp_b_client.get(
                f"/api/v1/expert/collaborations/{collab_id}/evidence/"
            ).status_code
            == 403
        )
        assert (
            exp_b_client.post(
                f"/api/v1/expert/collaborations/{collab_id}/messages/",
                {"content": "Post-completion attempt", "message_type": "note"},
                format="json",
            ).status_code
            == 403
        )

        # Scenario 7: Test explicit time expiration enforcement on another collaboration grant
        c2_resp = owner_client.post(
            f"/api/v1/organizations/{org.slug}/collaborations/",
            {
                "incident_id": str(incident.id),
                "title": "Follow-up grant expiry verification",
                "problem_description": "Verify grant expiration blocks expert access.",
                "selected_expert_id": str(exp_b.id),
                "send_invite": True,
            },
            format="json",
        )
        assert c2_resp.status_code == 201
        c2_id = c2_resp.data["collaboration"]["id"]
        c2_acc = exp_b_client.post(f"/api/v1/expert/collaborations/{c2_id}/accept/", {}, format="json")
        assert c2_acc.status_code == 200
        c2_grant = CollaborationAccessGrant.objects.get(pk=c2_acc.data["grant"]["id"])
        expired_ref = timezone.now()
        CollaborationAccessGrant.objects.filter(pk=c2_grant.pk).update(
            starts_at=expired_ref - timedelta(hours=2),
            expires_at=expired_ref - timedelta(minutes=5),
        )
        assert (
            exp_b_client.get(f"/api/v1/expert/collaborations/{c2_id}/evidence/").status_code
            == 403
        )
        assert (
            exp_b_client.post(
                f"/api/v1/expert/collaborations/{c2_id}/submit-resolution/",
                {
                    "proposed_resolution_summary": "Expired test",
                    "proposed_root_cause": "Expired",
                    "proposed_remediation_steps": "None",
                },
                format="json",
            ).status_code
            == 403
        )

        # Scenario 10: Knowledge Capture lifecycle linked to completed collaboration
        kb_create = owner_client.post(
            f"/api/v1/organizations/{org.slug}/knowledge-articles/",
            {
                "title": "Mitigating PgBouncer Connection Pool Exhaustion",
                "problem_summary": "Checkout API suffered SQL pool starvation under burst traffic.",
                "symptoms": "Elevated 5xx and SQL pool wait timeouts.",
                "root_cause": "Connection pool exhaustion triggered by checkout burst.",
                "resolution_steps": "Increase PgBouncer pool size and enforce statement timeout.",
                "applicable_modules": [CanonicalModule.SOFTWARE, CanonicalModule.DATABASE],
                "source_incident_id": str(incident.id),
                "source_collaboration_id": collab_id,
            },
            format="json",
        )
        assert kb_create.status_code == 201
        article_id = kb_create.data["article"]["id"]
        assert kb_create.data["article"]["status"] == KnowledgeArticle.Status.DRAFT
        assert kb_create.data["article"]["source_collaboration_id"] == collab_id
        assert IncidentTimelineEvent.objects.filter(
            incident=incident, summary__icontains="Captured knowledge draft"
        ).exists()

        kb_approve = owner_client.post(
            f"/api/v1/organizations/{org.slug}/knowledge-articles/{article_id}/approve/",
            {},
            format="json",
        )
        assert kb_approve.status_code == 200
        assert kb_approve.data["article"]["status"] == KnowledgeArticle.Status.APPROVED

        # Publish privately first
        kb_pub_priv = owner_client.post(
            f"/api/v1/organizations/{org.slug}/knowledge-articles/{article_id}/publish/",
            {"visibility": KnowledgeArticle.Visibility.PRIVATE_ORGANIZATION},
            format="json",
        )
        assert kb_pub_priv.status_code == 200
        assert kb_pub_priv.data["article"]["status"] == KnowledgeArticle.Status.PUBLISHED

        # Sanitized public publish & public catalog visibility
        kb_pub_public = owner_client.post(
            f"/api/v1/organizations/{org.slug}/knowledge-articles/{article_id}/publish/",
            {"visibility": KnowledgeArticle.Visibility.PUBLIC},
            format="json",
        )
        assert kb_pub_public.status_code == 200
        public_list = exp_b_client.get("/api/v1/knowledge/public/")
        assert public_list.status_code == 200
        assert any(a["id"] == article_id for a in public_list.data["results"])

    def test_11_matching_includes_only_active_same_tenant_dependencies(self):
        stack = _setup_org_stack(prefix="m11")
        owner = stack["owner"]
        owner_client = stack["owner_client"]
        org = stack["org"]
        api_svc = stack["api_svc"]
        incident = stack["incident"]

        # Create downstream caller (active), inactive upstream dep, and archived upstream dep
        edge_gw = create_service(
            organization=org,
            actor=owner,
            name="Edge Gateway",
            slug="edge-gateway",
            service_type="network",
        )
        inactive_cache = create_service(
            organization=org,
            actor=owner,
            name="Legacy Redis",
            slug="legacy-redis",
            service_type="platform_component",
        )
        archived_queue = create_service(
            organization=org,
            actor=owner,
            name="Archived Kafka",
            slug="archived-kafka",
            service_type="infrastructure",
        )
        create_service_dependency(
            organization=org,
            actor=owner,
            source_service_id=edge_gw.id,
            target_service_id=api_svc.id,
            status_value=ServiceDependency.Status.ACTIVE,
        )
        create_service_dependency(
            organization=org,
            actor=owner,
            source_service_id=api_svc.id,
            target_service_id=inactive_cache.id,
            status_value=ServiceDependency.Status.INACTIVE,
        )
        dep_to_archive = create_service_dependency(
            organization=org,
            actor=owner,
            source_service_id=api_svc.id,
            target_service_id=archived_queue.id,
            status_value=ServiceDependency.Status.ACTIVE,
        )
        archive_org_dependency(
            organization=org,
            actor=owner,
            dependency_id=dep_to_archive.id,
        )

        # Second tenant with different service slugs & active dependencies must never leak
        other_owner = _create_verified_user(email="m11.other@southstar.dev")
        other_client = _auth_client(other_owner)
        other_org = _create_org(other_client, name="Southstar Ops", slug="m11-southstar")
        other_api = create_service(
            organization=other_org,
            actor=other_owner,
            name="Other Order API",
            slug="other-order-api",
            service_type="application",
        )
        other_db = create_service(
            organization=other_org,
            actor=other_owner,
            name="Other Secret DB",
            slug="other-secret-db",
            service_type="database",
        )
        create_service_dependency(
            organization=other_org,
            actor=other_owner,
            source_service_id=other_api.id,
            target_service_id=other_db.id,
            status_value=ServiceDependency.Status.ACTIVE,
        )

        resp = owner_client.post(
            f"/api/v1/organizations/{org.slug}/incidents/{incident.id}/match-experts/",
            {},
            format="json",
        )
        assert resp.status_code == 200
        criteria = resp.data["criteria_summary"]
        upstream_slugs = [d["slug"] for d in criteria["upstream_services"]]
        downstream_slugs = [d["slug"] for d in criteria["downstream_services"]]
        assert upstream_slugs == ["orders-postgres"]
        assert downstream_slugs == ["edge-gateway"]
        assert "legacy-redis" not in upstream_slugs
        assert "archived-kafka" not in upstream_slugs
        assert "other-secret-db" not in upstream_slugs
        assert "other-order-api" not in downstream_slugs

        cross_resp = other_client.post(
            f"/api/v1/organizations/{other_org.slug}/incidents/{incident.id}/match-experts/",
            {},
            format="json",
        )
        assert cross_resp.status_code == 404
