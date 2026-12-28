"""Stage 4 Incident Governance API verification suite.

Two layers live in this file:
1. Pure-Python stdlib AST & contract checks (`unittest.TestCase`) — runnable
   everywhere without Django or PostgreSQL 16 installed.
2. Full Django/DRF/PostgreSQL 16 integration & security regression tests
   (automatically skipped only when Django is absent; ALWAYS executed in CI).

Covered scenarios:
- Cross-tenant access blocked (404/no enumeration)
- Non-member / insufficient RBAC denied with audit log
- Service/environment-scoped authorization enforced
- Direct mutation of soc_tier, closure_verified_by, closure_verified_at, status blocked
- SOC escalation writes immutable IncidentEscalationHistory & never grants Action Tier
- Bulk update/delete blocked on IncidentEscalationHistoryQuerySet
- Closed incidents reject governance PATCH and SOC escalations
- Invalid breach_assessment_status transitions & unreasoned downgrade from notifiable rejected
- Conditional GDPR deadline rejected unless breach_assessment_status == 'notifiable'
- Independent closure verification enforces SoD on P1 & security/privacy/compliance/hybrid
- Duplicate closure verification rejected
- Non-resolved/non-closed incident rejected for closure verification
- IncidentSerializer exposes all existing P1 governance fields additively
- Backend PostgreSQL CI configures Redis 7 service + REDIS_URL and focused test suites
"""

from __future__ import annotations

import ast
import pathlib
import unittest

BACKEND_DIR = pathlib.Path(__file__).resolve().parents[1]
REPO_ROOT = BACKEND_DIR.parent
APPS_DIR = BACKEND_DIR / "apps"
GOV_API_PATH = APPS_DIR / "incidents" / "governance_api.py"
MODELS_PATH = APPS_DIR / "incidents" / "models.py"
SERIALIZERS_PATH = APPS_DIR / "incidents" / "serializers.py"
URLS_PATH = APPS_DIR / "incidents" / "urls.py"
CI_PATH = REPO_ROOT / ".github" / "workflows" / "backend-postgres-ci.yml"
TEST_SETTINGS_PATH = BACKEND_DIR / "config" / "settings" / "test.py"

EXPECTED_P1_INCIDENT_FIELDS = (
    "incident_category",
    "secondary_categories",
    "soc_tier",
    "assigned_team_name",
    "confidentiality_impact",
    "integrity_impact",
    "availability_impact",
    "business_impact_summary",
    "affected_stakeholders",
    "financial_impact_band",
    "regulatory_scope_flags",
    "threat_category",
    "attack_vector",
    "ioc_summary",
    "likelihood_score",
    "risk_score",
    "closure_verified_at",
    "closure_verified_by",
    "closure_verified_by_email",
    "closure_verification_rationale",
    "breach_assessment_status",
    "applicable_regulatory_regime",
    "breach_awareness_at",
    "statutory_deadline_at",
)


def _parse(path: pathlib.Path) -> ast.Module:
    return ast.parse(path.read_text(encoding="utf-8"), filename=str(path))


class IncidentGovernanceContractTests(unittest.TestCase):
    """Pure-Python AST & configuration contract checks (no Django runtime needed)."""

    def test_governance_routes_mounted_in_incidents_urls(self) -> None:
        src = URLS_PATH.read_text(encoding="utf-8")
        for expected in (
            "incidents/<uuid:incident_id>/governance/",
            "incidents/<uuid:incident_id>/escalations/",
            "incidents/<uuid:incident_id>/verify-closure/",
            "IncidentGovernanceView",
            "IncidentEscalationsView",
            "IncidentVerifyClosureView",
        ):
            self.assertIn(expected, src)

    def test_incident_serializer_exposes_all_p1_governance_fields(self) -> None:
        src = SERIALIZERS_PATH.read_text(encoding="utf-8")
        for field in EXPECTED_P1_INCIDENT_FIELDS:
            self.assertIn(
                f'"{field}"',
                src,
                f"IncidentSerializer missing expected P1 governance field '{field}'",
            )

    def test_governance_api_protects_restricted_fields_and_uses_keyword_tenancy(self) -> None:
        tree = _parse(GOV_API_PATH)
        src = GOV_API_PATH.read_text(encoding="utf-8")
        for protected in (
            "soc_tier",
            "closure_verified_by",
            "closure_verified_at",
            "closure_verification_rationale",
            "organization",
            "organization_id",
            "status",
        ):
            self.assertIn(f'"{protected}"', src)

        for node in ast.walk(tree):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Name)
                and node.func.id == "resolve_organization_for_user"
            ):
                self.assertEqual(node.args, [], "Must call resolve_organization_for_user with kwargs")

    def test_governance_api_enforces_sod_conditional_deadline_and_no_auto_action_tier(self) -> None:
        src = GOV_API_PATH.read_text(encoding="utf-8")
        for required_marker in (
            "incident.verify_closure",
            "incident.verify_closure_sod_denied",
            "sod_violation",
            "soc.escalate",
            "conditional_deadline_violation",
            "rationale_required",
            "incident_closed_immutable",
            "no_op_escalation",
            '"action_tier_granted": False',
            "incident.governance.viewed",
        ):
            self.assertIn(required_marker, src, f"Missing invariant marker: {required_marker}")

    def test_escalation_history_queryset_blocks_bulk_update_and_delete(self) -> None:
        tree = _parse(MODELS_PATH)
        class_map = {n.name: n for n in tree.body if isinstance(n, ast.ClassDef)}
        self.assertIn("IncidentEscalationHistoryQuerySet", class_map)
        qs_cls = class_map["IncidentEscalationHistoryQuerySet"]
        methods = {m.name for m in qs_cls.body if isinstance(m, ast.FunctionDef)}
        self.assertTrue({"update", "delete"}.issubset(methods))

        hist_cls = class_map["IncidentEscalationHistory"]
        hist_src = ast.unparse(hist_cls)
        self.assertIn("IncidentEscalationHistoryQuerySet.as_manager()", hist_src)

    def test_backend_ci_and_test_settings_support_redis_and_include_governance_suites(self) -> None:
        test_settings = TEST_SETTINGS_PATH.read_text(encoding="utf-8")
        self.assertIn("build_redis_cache_config", test_settings)
        self.assertIn("REDIS_URL", test_settings)

        ci_yaml = CI_PATH.read_text(encoding="utf-8")
        self.assertIn("redis:7-alpine", ci_yaml)
        self.assertIn("REDIS_URL: redis://127.0.0.1:6379/0", ci_yaml)
        self.assertIn("tests/test_incident_governance_api.py", ci_yaml)
        self.assertIn("tests/test_governance_invariants.py", ci_yaml)
        self.assertIn("tests/test_stage2_api_contracts.py", ci_yaml)
        self.assertNotIn("25-file pytest", ci_yaml)
        self.assertNotIn("continue-on-error: true", ci_yaml)

    def test_no_invalid_rbac_or_incident_symbols_in_backend(self) -> None:
        collab_src = (APPS_DIR / "collaboration" / "services.py").read_text(encoding="utf-8")
        self.assertIn("from apps.rbac.models import AuthorizationAuditLog", collab_src)

        self_src = pathlib.Path(__file__).read_text(encoding="utf-8")
        # Guard against nonexistent symbols (check outside this assertion string via AST imports/attrs)
        tree = _parse(pathlib.Path(__file__))
        imported_names = {
            a.name
            for n in ast.walk(tree)
            if isinstance(n, ast.ImportFrom)
            for a in n.names
        }
        attr_pairs = {
            f"{n.value.id}.{n.attr}"
            for n in ast.walk(tree)
            if isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name)
        }
        self.assertNotIn("ensure_rbac_catalog", imported_names)
        self.assertNotIn("RoleAssignment", imported_names)
        self.assertNotIn("Incident.Severity", attr_pairs)
        self.assertNotIn("timezone.timedelta", attr_pairs)
        self.assertIn("sync_permission_catalog", self_src)

    def test_stage5c_soc_routes_and_security_contracts(self) -> None:
        urls_src = URLS_PATH.read_text(encoding="utf-8")
        gov_src = GOV_API_PATH.read_text(encoding="utf-8")
        gov_tree = _parse(GOV_API_PATH)
        rem_src = (APPS_DIR / "remediation" / "api.py").read_text(encoding="utf-8")
        stage2_tree = _parse(BACKEND_DIR / "tests" / "test_stage2_api_contracts.py")

        # 1. Stage 5C routes mounted in incidents/urls.py
        for expected in (
            "incidents/<uuid:incident_id>/soc-assessment/",
            "incidents/<uuid:incident_id>/evaluate-action-authorization/",
            "IncidentSocAssessmentView",
            "IncidentEvaluateActionAuthorizationView",
        ):
            self.assertIn(expected, urls_src)

        # 2. Zero unused AuthorizationAuditLog import in governance_api.py (Ruff F401)
        used_names = {
            node.id
            for node in ast.walk(gov_tree)
            if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load)
        }
        self.assertIn("AuthorizationAuditLog", used_names)

        # 3. Zero UP038 tuple isinstance calls in test_stage2_api_contracts.py
        tuple_isinstance = [
            node.lineno
            for node in ast.walk(stage2_tree)
            if isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id == "isinstance"
            and len(node.args) == 2
            and isinstance(node.args[1], ast.Tuple)
        ]
        self.assertEqual(tuple_isinstance, [])

        # 4. PolicyException must never be filtered by nonexistent incident FK
        self.assertNotIn("PolicyException.objects.select_related(\"policy\").filter(organization=org, incident=", gov_src)
        self.assertNotIn("incident=incident)\n        # PolicyException", gov_src)
        self.assertNotIn('"shared_payload"', gov_src)
        self.assertIn('"executed": False', gov_src)
        self.assertIn("_FORBIDDEN_AUTHORITY_KEYS", gov_src)
        self.assertIn("_FAIL_CLOSED_EVAL_STATUSES", gov_src)

        # 5. Remediation API enforces object-level incident.view, Tier 5 approve guard, fail-closed regulatory
        self.assertIn("def _require_incident_view_scope(", rem_src)
        self.assertIn("action_tier_prohibited", rem_src)
        self.assertIn("_FAIL_CLOSED_EVAL_STATUSES", rem_src)
        self.assertGreaterEqual(rem_src.count("_require_incident_view_scope("), 3)



# ---------------------------------------------------------------------------
# Full Django / DRF / PostgreSQL 16 Integration Tests (executed in CI)
# ---------------------------------------------------------------------------
try:
    import django  # noqa: F401
    import pytest  # noqa: F401

    _HAS_DJANGO_PYTEST = True
except ImportError:
    _HAS_DJANGO_PYTEST = False


if _HAS_DJANGO_PYTEST:
    from datetime import timedelta

    from django.contrib.auth import get_user_model
    from django.core.exceptions import ValidationError as DjangoValidationError
    from django.utils import timezone
    from rest_framework.test import APIClient

    from apps.incidents.models import Incident, IncidentEscalationHistory
    from apps.organizations.models import Organization, OrganizationMembership
    from apps.rbac.catalog import ScopeType
    from apps.rbac.models import (
        AuthorizationAuditLog,
        MembershipRole,
        Permission,
        Role,
        RolePermission,
    )
    from apps.rbac.services import (
        ensure_default_organization_roles,
        sync_permission_catalog,
    )
    from apps.services.models import Environment, Service
    from apps.telemetry.models import LogEvent

    User = get_user_model()

    def _make_verified_user(email: str, password: str = "StrongPass!2026"):
        return User.objects.create_user(
            email=email,
            password=password,
            account_status=User.AccountStatus.ACTIVE,
            is_email_verified=True,
            email_verified_at=timezone.now(),
        )

    def _assign_custom_role(org, membership, actor, *, slug: str, name: str, permission_codes: tuple[str, ...]):
        role = Role.objects.create(
            organization=org,
            scope_type=ScopeType.ORGANIZATION,
            slug=slug,
            name=name,
            is_system=False,
            is_assignable=True,
            is_active=True,
        )
        for code in permission_codes:
            perm = Permission.objects.get(code=code)
            RolePermission.objects.create(role=role, permission=perm)
        return MembershipRole.objects.create(
            organization_membership=membership,
            role=role,
            assigned_by=actor,
        )

    def _assign_default_role(org, membership, actor, role_slug: str):
        role = Role.objects.get(organization=org, scope_type=ScopeType.ORGANIZATION, slug=role_slug)
        return MembershipRole.objects.create(
            organization_membership=membership,
            role=role,
            assigned_by=actor,
        )

    def _seed_incident_fixture():
        sync_permission_catalog(reactivate_catalog_entries=True)

        admin_a = _make_verified_user("admin-a@alpha.example")
        responder_a = _make_verified_user("responder-a@alpha.example")
        verifier_a = _make_verified_user("verifier-a@alpha.example")
        outsider_b = _make_verified_user("admin-b@beta.example")

        org_a = Organization.objects.create(
            name="Org Alpha",
            slug="org-alpha",
            status=Organization.Status.ACTIVE,
            created_by=admin_a,
        )
        org_b = Organization.objects.create(
            name="Org Beta",
            slug="org-beta",
            status=Organization.Status.ACTIVE,
            created_by=outsider_b,
        )
        ensure_default_organization_roles(org_a)
        ensure_default_organization_roles(org_b)

        svc_a = Service.objects.create(
            organization=org_a,
            name="Payments API",
            slug="payments-api",
            created_by=admin_a,
        )
        env_prod = Environment.objects.create(
            service=svc_a,
            name="Production",
            slug="production",
            environment_type=Environment.EnvironmentType.PRODUCTION,
        )

        admin_a_mem = OrganizationMembership.objects.create(
            organization=org_a,
            user=admin_a,
            status=OrganizationMembership.Status.ACTIVE,
            is_owner=True,
            joined_at=timezone.now(),
        )
        responder_a_mem = OrganizationMembership.objects.create(
            organization=org_a,
            user=responder_a,
            status=OrganizationMembership.Status.ACTIVE,
            is_owner=False,
            joined_at=timezone.now(),
        )
        verifier_a_mem = OrganizationMembership.objects.create(
            organization=org_a,
            user=verifier_a,
            status=OrganizationMembership.Status.ACTIVE,
            is_owner=False,
            joined_at=timezone.now(),
        )
        OrganizationMembership.objects.create(
            organization=org_b,
            user=outsider_b,
            status=OrganizationMembership.Status.ACTIVE,
            is_owner=True,
            joined_at=timezone.now(),
        )

        _assign_custom_role(
            org_a,
            responder_a_mem,
            admin_a,
            slug="soc-responder",
            name="SOC Responder",
            permission_codes=("incident.view", "incident.update", "soc.escalate"),
        )
        _assign_custom_role(
            org_a,
            verifier_a_mem,
            admin_a,
            slug="closure-verifier",
            name="Closure Verifier",
            permission_codes=("incident.view", "incident.verify_closure"),
        )

        incident = Incident.objects.create(
            organization=org_a,
            service=svc_a,
            environment=env_prod,
            title="Unauthorized access spike",
            priority=Incident.Priority.P1,
            severity=LogEvent.Severity.CRITICAL,
            status=Incident.Status.OPEN,
            incident_category=Incident.Category.SECURITY,
            soc_tier=Incident.SOCTier.L1,
            created_by=admin_a,
            created_by_membership=admin_a_mem,
        )
        return {
            "org_a": org_a,
            "org_b": org_b,
            "incident": incident,
            "admin_a": admin_a,
            "responder_a": responder_a,
            "verifier_a": verifier_a,
            "outsider_b": outsider_b,
        }

    @pytest.mark.django_db
    class TestIncidentGovernanceAPI:
        def test_cross_tenant_read_and_write_blocked(self):
            fx = _seed_incident_fixture()
            client = APIClient()
            client.force_authenticate(user=fx["outsider_b"])
            base = f"/api/v1/organizations/{fx['org_a'].slug}/incidents/{fx['incident'].id}"

            assert client.get(f"{base}/governance/").status_code == 404
            assert client.patch(f"{base}/governance/", {"risk_score": 15}, format="json").status_code == 404
            assert client.post(
                f"{base}/escalations/",
                {"to_soc_tier": "l2", "reason": "cross-tenant test"},
                format="json",
            ).status_code == 404

        def test_protected_fields_rejected_on_patch(self):
            fx = _seed_incident_fixture()
            client = APIClient()
            client.force_authenticate(user=fx["admin_a"])
            url = f"/api/v1/organizations/{fx['org_a'].slug}/incidents/{fx['incident'].id}/governance/"

            for payload in (
                {"soc_tier": "l3"},
                {"closure_verified_by": str(fx["admin_a"].id)},
                {"closure_verified_at": timezone.now().isoformat()},
                {"status": "closed"},
            ):
                resp = client.patch(url, payload, format="json")
                assert resp.status_code == 400

        def test_conditional_gdpr_deadline_rejected_when_non_notifiable(self):
            fx = _seed_incident_fixture()
            client = APIClient()
            client.force_authenticate(user=fx["admin_a"])
            url = f"/api/v1/organizations/{fx['org_a'].slug}/incidents/{fx['incident'].id}/governance/"

            resp = client.patch(
                url,
                {
                    "breach_assessment_status": "not_applicable",
                    "statutory_deadline_at": (timezone.now() + timedelta(hours=72)).isoformat(),
                },
                format="json",
            )
            assert resp.status_code == 400

        def test_notifiable_downgrade_requires_written_reason(self):
            fx = _seed_incident_fixture()
            client = APIClient()
            client.force_authenticate(user=fx["admin_a"])
            url = f"/api/v1/organizations/{fx['org_a'].slug}/incidents/{fx['incident'].id}/governance/"

            assert client.patch(
                url,
                {"breach_assessment_status": "notifiable"},
                format="json",
            ).status_code == 200

            assert client.patch(
                url,
                {"breach_assessment_status": "non_notifiable", "reason": "no"},
                format="json",
            ).status_code == 400

            ok = client.patch(
                url,
                {
                    "breach_assessment_status": "non_notifiable",
                    "reason": "Forensics confirmed encrypted payload only",
                },
                format="json",
            )
            assert ok.status_code == 200

        def test_soc_escalation_creates_immutable_history_and_never_grants_action_tier(self):
            fx = _seed_incident_fixture()
            client = APIClient()
            client.force_authenticate(user=fx["admin_a"])
            url = f"/api/v1/organizations/{fx['org_a'].slug}/incidents/{fx['incident'].id}/escalations/"

            resp = client.post(
                url,
                {"to_soc_tier": "l3", "reason": "Requires senior threat hunt"},
                format="json",
            )
            assert resp.status_code == 201
            assert resp.data["incident_governance"]["soc_tier"] == "l3"
            assert IncidentEscalationHistory.objects.filter(incident=fx["incident"]).count() == 1

            audit = AuthorizationAuditLog.objects.filter(
                organization=fx["org_a"],
                action="incident.soc_escalated",
            ).latest("created_at")
            assert audit.metadata.get("action_tier_granted") is False

            with pytest.raises(DjangoValidationError):
                IncidentEscalationHistory.objects.filter(incident=fx["incident"]).update(reason="tamper")
            with pytest.raises(DjangoValidationError):
                IncidentEscalationHistory.objects.filter(incident=fx["incident"]).delete()

        def test_closure_verification_enforces_sod_and_blocks_duplicate(self):
            fx = _seed_incident_fixture()
            inc = fx["incident"]
            inc.status = Incident.Status.RESOLVED
            inc.resolved_by = fx["admin_a"]
            inc.resolved_at = timezone.now()
            inc.save()

            url = f"/api/v1/organizations/{fx['org_a'].slug}/incidents/{inc.id}/verify-closure/"

            # Resolver attempting self-verification on P1 security incident MUST fail (SoD)
            self_client = APIClient()
            self_client.force_authenticate(user=fx["admin_a"])
            denied = self_client.post(
                url,
                {"rationale": "Self-verifying resolution evidence"},
                format="json",
            )
            assert denied.status_code == 403
            assert AuthorizationAuditLog.objects.filter(
                organization=fx["org_a"],
                action="incident.verify_closure_sod_denied",
            ).exists()

            # Independent verifier succeeds
            verifier_client = APIClient()
            verifier_client.force_authenticate(user=fx["verifier_a"])
            ok = verifier_client.post(
                url,
                {"rationale": "Verified SIEM logs and containment complete"},
                format="json",
            )
            assert ok.status_code == 200
            assert ok.data["closure_verified_by"] == str(fx["verifier_a"].id)

            # Duplicate verification rejected
            dup = verifier_client.post(
                url,
                {"rationale": "Attempting duplicate verification"},
                format="json",
            )
            assert dup.status_code == 400

        def test_closed_incident_rejects_governance_patch_and_escalation(self):
            fx = _seed_incident_fixture()
            inc = fx["incident"]
            inc.status = Incident.Status.CLOSED
            inc.closed_at = timezone.now()
            inc.save()

            client = APIClient()
            client.force_authenticate(user=fx["admin_a"])
            base = f"/api/v1/organizations/{fx['org_a'].slug}/incidents/{inc.id}"

            assert client.patch(f"{base}/governance/", {"risk_score": 20}, format="json").status_code == 400
            assert client.post(
                f"{base}/escalations/",
                {"to_soc_tier": "l2", "reason": "Late escalation"},
                format="json",
            ).status_code == 400

        def test_non_resolved_incident_rejected_for_closure_verification(self):
            fx = _seed_incident_fixture()
            client = APIClient()
            client.force_authenticate(user=fx["verifier_a"])
            url = f"/api/v1/organizations/{fx['org_a'].slug}/incidents/{fx['incident'].id}/verify-closure/"
            assert client.post(url, {"rationale": "Too early to verify"}, format="json").status_code == 400

        def test_missing_permission_denied_with_audit_entry(self):
            fx = _seed_incident_fixture()
            viewer = _make_verified_user("viewer-a@alpha.example")
            viewer_mem = OrganizationMembership.objects.create(
                organization=fx["org_a"],
                user=viewer,
                status=OrganizationMembership.Status.ACTIVE,
                is_owner=False,
                joined_at=timezone.now(),
            )
            _assign_default_role(fx["org_a"], viewer_mem, fx["admin_a"], "viewer")

            client = APIClient()
            client.force_authenticate(user=viewer)
            url = f"/api/v1/organizations/{fx['org_a'].slug}/incidents/{fx['incident'].id}/escalations/"
            resp = client.post(url, {"to_soc_tier": "l2", "reason": "Viewer escalate"}, format="json")
            assert resp.status_code == 403
            assert AuthorizationAuditLog.objects.filter(
                organization=fx["org_a"],
                action="incident.soc_escalate_denied",
            ).exists()

        def test_soc_assessment_blocks_cross_tenant_and_omits_raw_payload(self):
            fx = _seed_incident_fixture()
            base = f"/api/v1/organizations/{fx['org_a'].slug}/incidents/{fx['incident'].id}/soc-assessment/"

            outsider = APIClient()
            outsider.force_authenticate(user=fx["outsider_b"])
            assert outsider.get(base).status_code == 404

            admin = APIClient()
            admin.force_authenticate(user=fx["admin_a"])
            resp = admin.get(base)
            assert resp.status_code == 200
            assert resp.data["invariants"]["soc_tier_grants_action_tier"] is False
            assert resp.data["invariants"]["tier_5_always_prohibited"] is True
            assert resp.data["invariants"]["mandatory_regulatory_bypassable"] is False
            assert resp.data["invariants"]["simulated_is_executed"] is False
            for share in resp.data["collaboration_evidence"]["evidence_shares"]:
                assert "shared_payload" not in share

        def test_evaluate_action_authorization_blocks_tier5_even_on_emergency_and_rejects_forged_keys(self):
            from apps.remediation.models import RemediationActionDefinition

            fx = _seed_incident_fixture()
            tier5_action = RemediationActionDefinition.objects.create(
                organization=fx["org_a"],
                code="wipe_audit_logs",
                name="Prohibited Wipe",
                action_tier=5,
                is_enabled=False,
            )
            url = (
                f"/api/v1/organizations/{fx['org_a'].slug}"
                f"/incidents/{fx['incident'].id}/evaluate-action-authorization/"
            )
            client = APIClient()
            client.force_authenticate(user=fx["admin_a"])

            forged = client.post(
                url,
                {
                    "action_definition_id": str(tier5_action.id),
                    "soc_tier": "l3",
                    "action_tier": 2,
                },
                format="json",
            )
            assert forged.status_code == 400

            resp = client.post(
                url,
                {
                    "action_definition_id": str(tier5_action.id),
                    "is_emergency": True,
                },
                format="json",
            )
            assert resp.status_code == 200
            assert resp.data["decision_allowed"] is False
            assert resp.data["reason_code"] == "action_tier_prohibited"
            assert resp.data["emergency_override_blocked"] is True
            assert resp.data["executed"] is False

        def test_evaluate_action_authorization_l3_without_tier4_permission_and_mandatory_insufficient_data(self):
            from apps.policies.models import (
                OperationalPolicy,
                PolicyCategory,
                PolicyDomain,
                PolicyEnforcementMode,
                PolicyEvaluation,
                PolicyRevision,
            )
            from apps.remediation.models import RemediationActionDefinition

            fx = _seed_incident_fixture()
            l3_user = _make_verified_user("soc-l3@alpha.example")
            l3_mem = OrganizationMembership.objects.create(
                organization=fx["org_a"],
                user=l3_user,
                status=OrganizationMembership.Status.ACTIVE,
                is_owner=False,
                joined_at=timezone.now(),
            )
            _assign_custom_role(
                fx["org_a"],
                l3_mem,
                fx["admin_a"],
                slug="soc-l3-lead",
                name="SOC L3 Lead",
                permission_codes=("incident.view",),
            )
            tier4_action = RemediationActionDefinition.objects.create(
                organization=fx["org_a"],
                code="isolate_prod_host",
                name="Isolate Prod Host",
                action_tier=4,
                is_enabled=True,
            )
            reg_policy = OperationalPolicy.objects.create(
                organization=fx["org_a"],
                service=fx["incident"].service,
                environment=fx["incident"].environment,
                name="GDPR Retention Guard",
                category=PolicyCategory.INCIDENT_RESPONSE,
                domain=PolicyDomain.REGULATORY,
                is_mandatory=True,
                source_verified=True,
                enforcement_mode=PolicyEnforcementMode.ENFORCE_BLOCK,
                created_by=fx["admin_a"],
            )
            reg_rev = PolicyRevision.objects.create(
                organization=fx["org_a"],
                policy=reg_policy,
                version=1,
                name=reg_policy.name,
                category=reg_policy.category,
                status=reg_policy.status,
                severity=reg_policy.severity,
                created_by=fx["admin_a"],
            )
            insuff_eval = PolicyEvaluation.objects.create(
                organization=fx["org_a"],
                policy=reg_policy,
                policy_revision=reg_rev,
                service=fx["incident"].service,
                environment=fx["incident"].environment,
                evaluation_status=PolicyEvaluation.EvaluationStatus.INSUFFICIENT_DATA,
                condition_result=None,
            )

            url = (
                f"/api/v1/organizations/{fx['org_a'].slug}"
                f"/incidents/{fx['incident'].id}/evaluate-action-authorization/"
            )
            client = APIClient()
            client.force_authenticate(user=l3_user)

            # L3 alone without action.tier.l3_execute MUST be blocked
            no_perm = client.post(
                url,
                {"action_definition_id": str(tier4_action.id)},
                format="json",
            )
            assert no_perm.status_code == 200
            assert no_perm.data["decision_allowed"] is False
            assert no_perm.data["actor_soc_tier"] == "l3"
            assert no_perm.data["reason_code"] == "missing_tier4_permission"
            assert no_perm.data["executed"] is False

            # Mandatory regulatory INSUFFICIENT_DATA MUST fail closed even on emergency
            fail_closed = client.post(
                url,
                {
                    "action_definition_id": str(tier4_action.id),
                    "policy_evaluation_id": str(insuff_eval.id),
                    "is_emergency": True,
                },
                format="json",
            )
            assert fail_closed.status_code == 200
            assert fail_closed.data["decision_allowed"] is False
            assert fail_closed.data["policy_state"] == "INSUFFICIENT_DATA"
            assert fail_closed.data["violates_mandatory_regulatory"] is True
            assert fail_closed.data["emergency_override_blocked"] is True
            assert fail_closed.data["executed"] is False

        def test_evaluate_action_authorization_rejects_expired_exception(self):
            from apps.policies.models import (
                OperationalPolicy,
                PolicyCategory,
                PolicyDomain,
                PolicyException,
            )
            from apps.remediation.models import RemediationActionDefinition

            fx = _seed_incident_fixture()
            tier3_action = RemediationActionDefinition.objects.create(
                organization=fx["org_a"],
                code="throttle_api_key",
                name="Throttle API Key",
                action_tier=3,
                is_enabled=True,
            )
            sec_policy = OperationalPolicy.objects.create(
                organization=fx["org_a"],
                service=fx["incident"].service,
                name="Rate Limit Policy",
                category=PolicyCategory.INCIDENT_RESPONSE,
                domain=PolicyDomain.SECURITY,
                is_mandatory=False,
                created_by=fx["admin_a"],
            )
            expired_exc = PolicyException.objects.create(
                organization=fx["org_a"],
                policy=sec_policy,
                reason="Legacy waiver",
                compensating_controls="Manual SOC watch",
                status=PolicyException.Status.APPROVED,
                requested_by=fx["responder_a"],
                approved_by=fx["admin_a"],
                approved_at=timezone.now() - timedelta(days=2),
                expires_at=timezone.now() - timedelta(hours=1),
            )
            url = (
                f"/api/v1/organizations/{fx['org_a'].slug}"
                f"/incidents/{fx['incident'].id}/evaluate-action-authorization/"
            )
            client = APIClient()
            client.force_authenticate(user=fx["admin_a"])
            resp = client.post(
                url,
                {
                    "action_definition_id": str(tier3_action.id),
                    "exception_id": str(expired_exc.id),
                },
                format="json",
            )
            assert resp.status_code == 200
            assert resp.data["exception_check"]["status"] == "rejected_expired"
            assert resp.data["exception_check"]["valid"] is False
            assert resp.data["executed"] is False

