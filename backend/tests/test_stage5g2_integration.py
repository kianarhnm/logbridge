"""Stage 5G.2 integration & hardening contract tests (pure-Python + AST, zero Django/PG16 required).

Verifies:
1. Live Policy Engine (`evaluate_incident_policy_obligations`) is wired into BOTH
   `IncidentEvaluateActionAuthorizationView` and `RemediationExecutionDryRunView`.
2. `_resolve_policy_control_mapping` enforces tenant scoping, excludes SUPERSEDED
   regulatory sources, orders deterministically (`-created_at`), and fails closed
   when a linked `RegulatorySource` is unverified even if `policy.source_verified=True`.
3. `IncidentSocWorkflowView` enriches `policy_traceability` with mapped compliance
   fields (`framework_code`, `control_code`, `control_applicable`, `source_verified`)
   instead of hardcoding `"Organization Policy"`.
4. `list_incident_timeline` and `list_incident_timeline_page` exclude
   `INTERNAL_OUTBOX_EVENT_KINDS` using PostgreSQL JSONB-safe `metadata__has_key="event_kind"`
   so ordinary timeline rows without `event_kind` are never silently dropped.
5. `OutboxEvent.consumer_idempotency_key` is tenant-scoped and `INTERNAL_OUTBOX_EVENT_KINDS`
   matches every transition emitted by `outbox.py`.
6. `TechnicalCase` workflow enforces strict 64-char hex SHA-256 digests, rejects
   cross-incident and inactive `EvidenceShare` attachments, and blocks lifecycle regressions.
"""

from __future__ import annotations

import ast
import re
import sys
import unittest
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from apps.incidents.outbox import INTERNAL_OUTBOX_EVENT_KINDS, OutboxEvent  # noqa: E402
from apps.policies.governance import (  # noqa: E402
    ThreeStateResult,
    evaluate_incident_policy_obligations,
)


def _read_backend(rel_path: str) -> str:
    return (BACKEND_DIR / rel_path).read_text(encoding="utf-8")


class Stage5G2IntegrationTests(unittest.TestCase):
    def test_policy_engine_wired_into_live_governance_and_remediation_apis(self) -> None:
        gov_src = _read_backend("apps/incidents/governance_api.py")
        rem_src = _read_backend("apps/remediation/api.py")

        self.assertIn("def _resolve_policy_control_mapping(", gov_src)
        self.assertIn("RegulatorySource.VerificationStatus.VERIFIED", gov_src)
        self.assertIn("exclude(verification_status=RegulatorySource.VerificationStatus.SUPERSEDED)", gov_src)
        self.assertIn('.order_by("-created_at")', gov_src)
        self.assertNotIn('.order_by("-verified_at", "-created_at")', gov_src)
        self.assertIn("evaluate_incident_policy_obligations(", gov_src)
        self.assertIn('"policy_obligation_evaluation": obligation_payload', gov_src)
        self.assertIn('"framework_code": cmap["framework_code"] or "UNMAPPED"', gov_src)
        self.assertIn('"control_code": cmap["control_code"] or "UNMAPPED"', gov_src)
        self.assertIn('"source_verified": cmap["regulatory_source_verified"]', gov_src)
        self.assertNotIn('"framework": "Organization Policy"', gov_src)

        self.assertIn("evaluate_incident_policy_obligations(", rem_src)
        self.assertIn("_resolve_policy_control_mapping(org, pol)", rem_src)
        self.assertIn("resource=execution.incident.service", rem_src)
        self.assertIn("environment=target_env or execution.incident.environment", rem_src)
        self.assertIn("not dry_run and obligation_eval.decision == \"insufficient_data\"", rem_src)

        # Ensure both files parse cleanly.
        ast.parse(gov_src)
        ast.parse(rem_src)

    def test_stale_policy_verified_flag_fails_closed_via_obligation_engine(self) -> None:
        # Simulates _resolve_policy_control_mapping combining policy.source_verified=True
        # with RegulatorySource.verification_status="unverified" -> False.
        combined_verified = True and ("unverified" == "verified")
        result = evaluate_incident_policy_obligations(
            framework_code="GDPR",
            requirement_ref="Art. 33",
            control_code="GDPR-33",
            policy_id="pol-reg-1",
            policy_domain="regulatory",
            is_mandatory=True,
            regulatory_source_verified=combined_verified,
            enforcement_mode="enforce_block",
            policy_condition_state=ThreeStateResult.MET,
            incident_id="inc-1",
            incident_category="security_privacy",
            incident_priority="P1",
            incident_service_id="svc-1",
            incident_environment_id="env-prod",
            target_asset_id="asset-1",
            target_asset_service_id="svc-1",
            target_asset_environment_id="env-prod",
            action_code="isolate_host",
            action_tier=3,
            evidence_count=2,
            is_emergency=True,
        )
        self.assertEqual(result.decision, "block")
        self.assertEqual(result.compliance_state, ThreeStateResult.INSUFFICIENT_DATA)
        self.assertTrue(result.fail_closed)
        self.assertTrue(result.emergency_override_blocked)
        self.assertIn("mandatory_regulatory_source_unverified", result.blockers)

    def test_outbox_timeline_exclusion_uses_pg_safe_has_key(self) -> None:
        services_src = _read_backend("apps/incidents/services.py")
        outbox_src = _read_backend("apps/incidents/outbox.py")

        self.assertIn("include_internal_outbox: bool = False", services_src)
        # Must appear twice: once in list_incident_timeline and once in list_incident_timeline_page.
        self.assertGreaterEqual(services_src.count('Q(metadata__has_key="event_kind")'), 2)
        self.assertGreaterEqual(
            services_src.count("Q(metadata__event_kind__in=list(INTERNAL_OUTBOX_EVENT_KINDS))"),
            2,
        )

        # Every transition kind referenced in outbox.py must be in INTERNAL_OUTBOX_EVENT_KINDS.
        for kind in (
            "outbox_enqueued",
            "outbox_delivered",
            "outbox_failed",
            "outbox_dead_letter",
            "outbox_requeued",
        ):
            self.assertIn(kind, INTERNAL_OUTBOX_EVENT_KINDS)
        self.assertIn("metadata__event_kind__in=list(INTERNAL_OUTBOX_EVENT_KINDS)", outbox_src)
        self.assertIn("AT-LEAST-ONCE", outbox_src)
        self.assertIn("SKIP LOCKED", outbox_src)

    def test_outbox_consumer_idempotency_key_is_tenant_scoped(self) -> None:
        ev_a = OutboxEvent(
            outbox_id="1",
            organization_id="org-a",
            incident_id="inc-1",
            event_type="incident.status_changed",
            idempotency_key="inc-1:closed",
        )
        ev_b = OutboxEvent(
            outbox_id="2",
            organization_id="org-b",
            incident_id="inc-1",
            event_type="incident.status_changed",
            idempotency_key="inc-1:closed",
        )
        self.assertNotEqual(ev_a.consumer_idempotency_key, ev_b.consumer_idempotency_key)
        self.assertEqual(ev_a.consumer_idempotency_key, "org-a:inc-1:closed")

    def test_technical_case_workflow_guards_and_hex_validation(self) -> None:
        tc_src = _read_backend("apps/collaboration/technical_case_api.py")
        tree = ast.parse(tc_src)

        # Ensure no E402 import-after-code violations in technical_case_api.py.
        seen_non_import = False
        for node in tree.body:
            if isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant) and isinstance(node.value.value, str):
                continue  # module docstring
            if isinstance(node, (ast.Import, ast.ImportFrom)):
                self.assertFalse(seen_non_import, f"Import after executable statement at line {node.lineno}")
            else:
                seen_non_import = True

        self.assertIn("_SHA256_HEX_RE = re.compile(r\"^[0-9a-fA-F]{64}$\")", tc_src)
        self.assertIn("share.incident_id != tc.incident_id", tc_src)
        self.assertIn("evidence_share_incident_mismatch", tc_src)
        self.assertIn("if not share.is_active:", tc_src)
        self.assertIn("evidence_share_inactive", tc_src)
        self.assertIn("Cannot revert a '{tc.status}' TechnicalCase", tc_src)
        self.assertIn("Cannot approve sanitization on a '{tc.status}' TechnicalCase", tc_src)
        self.assertIn("Cannot start a collaboration from a '{tc.status}' TechnicalCase", tc_src)
        self.assertIn("Cannot resolve a TechnicalCase that is already closed", tc_src)

        # Verify regex rejects non-hex 64-char strings and accepts valid SHA-256 hex.
        sha_re = re.compile(r"^[0-9a-fA-F]{64}$")
        self.assertIsNotNone(sha_re.fullmatch("a" * 64))
        self.assertIsNotNone(sha_re.fullmatch("0123456789ABCDEF" * 4))
        self.assertIsNone(sha_re.fullmatch("g" * 64))
        self.assertIsNone(sha_re.fullmatch("a" * 63))


if __name__ == "__main__":
    unittest.main()
