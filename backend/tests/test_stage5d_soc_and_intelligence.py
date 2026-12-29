"""Stage 5D pure-Python verification suite for SOC Operations & Operational Intelligence.

All tests in this module run via `python3 -m unittest` without requiring Django or PG16.
Also validates URL wiring, security contracts, and zero single-literal Ruff F541 issues.
"""

from __future__ import annotations

import ast
import io
import pathlib
import re
import sys
import tokenize
import unittest
from datetime import UTC, datetime, timedelta

BACKEND_DIR = pathlib.Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from apps.incidents.operational_intelligence import (  # noqa: E402
    IncidentSignalSnapshot,
    KnowledgeTag,
    build_operational_intelligence_bundle,
    compute_explainable_prioritization,
    correlate_related_incidents,
    summarize_dependency_impact,
)
from apps.incidents.soc_operations import (  # noqa: E402
    ActionLifecycleState,
    SOCLifecycleStage,
    assess_action_risk,
    assess_incident_risk,
    build_gdpr_assessment_breakdown,
    evaluate_closure_readiness,
    evaluate_soc_workflow,
    map_execution_to_lifecycle_state,
)

URLS_PATH = BACKEND_DIR / "apps" / "incidents" / "urls.py"
GOV_API_PATH = BACKEND_DIR / "apps" / "incidents" / "governance_api.py"
INTEL_API_PATH = BACKEND_DIR / "apps" / "incidents" / "intelligence_api.py"


class Stage5DSocOperationsTests(unittest.TestCase):
    """Tests for 14-stage SOC lifecycle, 13-state action mapping, risk separation, GDPR, and closure gates."""

    def test_action_lifecycle_mapping_never_marks_dry_run_or_tier5_as_executed(self) -> None:
        dry = map_execution_to_lifecycle_state(
            status="dry_run_completed",
            action_tier=3,
            is_dry_run=True,
            has_independent_approval=True,
        )
        self.assertEqual(dry["lifecycle_state"], ActionLifecycleState.EXECUTION_PENDING.value)
        self.assertFalse(dry["is_executed"])
        self.assertTrue(dry["is_simulated"])

        tier5 = map_execution_to_lifecycle_state(
            status="executed_live",
            action_tier=5,
            is_dry_run=False,
            has_independent_approval=True,
        )
        self.assertEqual(tier5["lifecycle_state"], ActionLifecycleState.REJECTED.value)
        self.assertFalse(tier5["is_executed"])

        tier1 = map_execution_to_lifecycle_state(
            status="proposed",
            action_tier=1,
            is_dry_run=True,
        )
        self.assertEqual(tier1["lifecycle_state"], ActionLifecycleState.RECOMMENDED.value)
        self.assertFalse(tier1["is_executed"])

        live_verified = map_execution_to_lifecycle_state(
            status="executed_live",
            action_tier=3,
            is_dry_run=False,
            has_independent_approval=True,
            verified=True,
        )
        self.assertEqual(live_verified["lifecycle_state"], ActionLifecycleState.VERIFIED.value)
        self.assertTrue(live_verified["is_executed"])

    def test_incident_risk_returns_insufficient_data_when_inputs_missing(self) -> None:
        risk = assess_incident_risk(
            severity="critical",
            incident_category="security",
            confidentiality_impact="",
            integrity_impact="",
            availability_impact="",
            likelihood_score=None,
            linked_asset_count=0,
            has_dependency_data=False,
            downstream_impacted_count=0,
            mandatory_policy_issues=0,
            evidence_count=0,
            breach_assessment_status="not_applicable",
        )
        self.assertEqual(risk["risk_level"], "INSUFFICIENT_DATA")
        self.assertIsNone(risk["numeric_score"])
        self.assertEqual(risk["evidence_confidence"], "LOW")
        self.assertTrue(len(risk["missing_evidence"]) >= 4)

    def test_incident_risk_separates_severity_and_computes_documented_score(self) -> None:
        risk = assess_incident_risk(
            severity="warning",
            incident_category="privacy",
            confidentiality_impact="critical",
            integrity_impact="high",
            availability_impact="low",
            likelihood_score=5,
            linked_asset_count=2,
            has_dependency_data=True,
            downstream_impacted_count=3,
            mandatory_policy_issues=1,
            evidence_count=2,
            breach_assessment_status="notifiable",
        )
        self.assertEqual(risk["incident_severity"], "WARNING")
        self.assertEqual(risk["risk_level"], "CRITICAL")
        self.assertEqual(risk["numeric_score"], 24)
        self.assertEqual(risk["evidence_confidence"], "HIGH")

    def test_action_risk_prohibits_tier5_and_flags_insufficient_policy_evidence(self) -> None:
        t5 = assess_action_risk(
            action_tier=5,
            is_destructive=True,
            has_rollback_procedure=True,
            has_target_asset=True,
            target_scope_type="asset",
            violates_mandatory_regulatory=False,
            policy_state="MET",
        )
        self.assertEqual(t5["action_risk_level"], "PROHIBITED")

        insuff = assess_action_risk(
            action_tier=3,
            is_destructive=False,
            has_rollback_procedure=False,
            has_target_asset=False,
            target_scope_type="asset",
            violates_mandatory_regulatory=False,
            policy_state="INSUFFICIENT_DATA",
        )
        self.assertEqual(insuff["action_risk_level"], "INSUFFICIENT_DATA")
        self.assertIn("rollback_procedure", insuff["missing_evidence"])

    def test_closure_readiness_requires_all_7_gates_not_just_resolved_status(self) -> None:
        blocked = evaluate_closure_readiness(
            incident_status="resolved",
            resolution_recorded=True,
            evidence_count=0,
            pending_approval_count=1,
            policy_evaluation_count=0,
            unresolved_mandatory_control_count=1,
            closure_verified=False,
            pending_rollback_count=1,
        )
        self.assertFalse(blocked["ready_to_close"])
        self.assertEqual(len(blocked["checks"]), 7)
        self.assertEqual(len(blocked["blockers"]), 6)

        ready = evaluate_closure_readiness(
            incident_status="resolved",
            resolution_recorded=True,
            evidence_count=2,
            pending_approval_count=0,
            policy_evaluation_count=3,
            unresolved_mandatory_control_count=0,
            closure_verified=True,
            pending_rollback_count=0,
        )
        self.assertTrue(ready["ready_to_close"])
        self.assertEqual(ready["blockers"], [])

    def test_gdpr_breakdown_separates_art33_5_art33_and_art34_without_fake_clauses(self) -> None:
        ops = build_gdpr_assessment_breakdown(
            incident_category="operational",
            breach_assessment_status="not_applicable",
            applicable_regulatory_regime="",
            breach_awareness_at=None,
            statutory_deadline_at="2026-12-31T00:00:00Z",
            breach_record_present=False,
        )
        self.assertFalse(ops["is_privacy_relevant"])
        self.assertIsNone(ops["art_33_notification_assessment"]["statutory_deadline_at"])
        self.assertFalse(ops["art_33_notification_assessment"]["clock_active"])
        self.assertTrue(ops["unverified_clauses_excluded"])

    def test_soc_workflow_tracks_all_14_stages_and_ownership_gaps(self) -> None:
        closure = evaluate_closure_readiness(
            incident_status="investigating",
            resolution_recorded=False,
            evidence_count=1,
            pending_approval_count=1,
            policy_evaluation_count=1,
            unresolved_mandatory_control_count=0,
            closure_verified=False,
            pending_rollback_count=0,
        )
        wf = evaluate_soc_workflow(
            incident_status="investigating",
            incident_category="security",
            soc_tier="l2",
            has_assignee=False,
            assigned_team_name="",
            has_risk_inputs=True,
            linked_asset_count=1,
            technical_case_count=1,
            policy_evaluation_count=1,
            action_states=[ActionLifecycleState.AWAITING_APPROVAL.value],
            has_approved_action=False,
            has_live_execution=False,
            evidence_count=1,
            escalation_count=2,
            acknowledged_escalation_count=1,
            closure_readiness=closure,
        )
        self.assertEqual(len(wf["stages"]), len(SOCLifecycleStage))
        self.assertEqual(wf["ownership_status"]["unresolved_escalation_count"], 1)
        self.assertFalse(wf["invariants"]["soc_tier_grants_action_tier"])
        self.assertTrue(wf["invariants"]["tier_5_always_prohibited"])
        self.assertFalse(wf["invariants"]["simulated_is_executed"])
        self.assertGreaterEqual(len(wf["ownership_status"]["ownership_gaps"]), 2)


class Stage5DOperationalIntelligenceTests(unittest.TestCase):
    """Tests for cross-incident correlation, blast radius, explainable priority, and safety invariants."""

    def test_correlation_uses_structured_signals_and_never_asserts_causation(self) -> None:
        now = datetime(2026, 12, 28, 12, 0, tzinfo=UTC)
        target = IncidentSignalSnapshot(
            incident_id="inc-1",
            title="Auth Gateway 503",
            status="investigating",
            priority="p1",
            severity="critical",
            incident_category="security",
            service_id="svc-auth",
            service_name="auth-api",
            asset_ids=frozenset({"asset-1", "asset-2"}),
            canonical_modules=frozenset({"security"}),
            dependency_service_ids=frozenset({"svc-db"}),
            failure_signatures=frozenset({"credential_abuse"}),
            change_ids=frozenset({"chg-9"}),
            occurred_at=now,
        )
        related = IncidentSignalSnapshot(
            incident_id="inc-2",
            title="Token Service Latency",
            status="open",
            priority="p2",
            severity="error",
            incident_category="security",
            service_id="svc-auth",
            service_name="auth-api",
            asset_ids=frozenset({"asset-1"}),
            canonical_modules=frozenset({"security"}),
            dependency_service_ids=frozenset({"svc-db"}),
            failure_signatures=frozenset({"credential_abuse"}),
            change_ids=frozenset({"chg-9"}),
            occurred_at=now - timedelta(hours=3),
        )
        unrelated = IncidentSignalSnapshot(
            incident_id="inc-3",
            title="Billing PDF Styling",
            status="open",
            priority="p4",
            severity="info",
            incident_category="operational",
            service_id="svc-pdf",
            service_name="pdf-worker",
            occurred_at=now - timedelta(days=10),
        )

        matches = correlate_related_incidents(target, [target, related, unrelated])
        self.assertEqual(len(matches), 1)
        self.assertEqual(matches[0]["incident_id"], "inc-2")
        self.assertFalse(matches[0]["is_causation_asserted"])
        self.assertEqual(matches[0]["knowledge_tag"], KnowledgeTag.CORRELATION.value)
        reason_types = {r["type"] for r in matches[0]["reasons"]}
        self.assertIn("shared_asset", reason_types)
        self.assertIn("shared_service", reason_types)
        self.assertIn("related_change", reason_types)
        self.assertIn("failure_signature", reason_types)

    def test_dependency_impact_returns_insufficient_data_without_cmdb_edges(self) -> None:
        impact = summarize_dependency_impact(
            target_service_id="svc-auth",
            target_service_name="auth-api",
            upstream_dependencies=[],
            downstream_consumers=[],
            has_dependency_graph_data=False,
            linked_asset_count=0,
        )
        self.assertEqual(impact["status"], "INSUFFICIENT_DATA")
        self.assertEqual(impact["blast_radius_band"], "UNKNOWN")
        self.assertEqual(impact["knowledge_tag"], KnowledgeTag.MISSING_DATA.value)
        self.assertIn("does not invent", impact["missing_data_warning"])

    def test_prioritization_never_authorizes_actions_and_flags_missing_info(self) -> None:
        prio = compute_explainable_prioritization(
            severity="critical",
            current_priority="p2",
            risk_level="CRITICAL",
            incident_category="security",
            blast_radius_band="WIDE",
            recurrence_count=2,
            reopened_count=1,
            related_change_count=1,
            policy_violation_count=1,
            insufficient_policy_count=1,
            evidence_count=0,
            linked_asset_count=0,
            has_dependency_data=True,
        )
        self.assertEqual(prio["recommended_priority"], "p1")
        self.assertTrue(prio["l3_review_recommended"])
        self.assertFalse(prio["can_authorize_actions"])
        self.assertGreaterEqual(len(prio["missing_information"]), 3)
        tags = {f["tag"] for f in prio["contributing_factors"]}
        self.assertIn(KnowledgeTag.FACT.value, tags)
        self.assertIn(KnowledgeTag.CORRELATION.value, tags)
        self.assertIn(KnowledgeTag.HYPOTHESIS.value, tags)

    def test_bundle_preserves_all_honesty_and_safety_invariants(self) -> None:
        target = IncidentSignalSnapshot(
            incident_id="inc-1",
            title="API Degradation",
            status="open",
            priority="p2",
            severity="error",
            incident_category="operational",
            service_id="svc-api",
            service_name="core-api",
        )
        dep = summarize_dependency_impact(
            target_service_id="svc-api",
            target_service_name="core-api",
            upstream_dependencies=[],
            downstream_consumers=[],
            has_dependency_graph_data=False,
            linked_asset_count=0,
        )
        bundle = build_operational_intelligence_bundle(
            target=target,
            candidates=[],
            dependency_impact=dep,
            risk_level="INSUFFICIENT_DATA",
            recurrence_items=[],
            related_changes=[],
            policy_violation_count=0,
            insufficient_policy_count=0,
            evidence_count=0,
        )
        self.assertFalse(bundle["invariants"]["can_authorize_actions"])
        self.assertFalse(bundle["invariants"]["is_causation_asserted"])
        self.assertFalse(bundle["invariants"]["simulated_is_executed"])
        self.assertFalse(bundle["invariants"]["fabricates_dependencies"])


class Stage5DRoutesAndRuffHygieneTests(unittest.TestCase):
    """Contract checks for Stage 5D routes, invariants, and zero single-literal Ruff F541."""

    def test_stage5d_routes_mounted_and_safe(self) -> None:
        urls_src = URLS_PATH.read_text(encoding="utf-8")
        gov_src = GOV_API_PATH.read_text(encoding="utf-8")
        intel_src = INTEL_API_PATH.read_text(encoding="utf-8")
        for expected in (
            "incidents/<uuid:incident_id>/soc-workflow/",
            "incidents/<uuid:incident_id>/escalations/acknowledge/",
            "incidents/<uuid:incident_id>/actions/<uuid:execution_id>/assess/",
            "incidents/<uuid:incident_id>/operational-intelligence/",
            "IncidentSocWorkflowView",
            "IncidentEscalationAcknowledgeView",
            "IncidentActionAssessmentView",
            "IncidentOperationalIntelligenceView",
        ):
            self.assertIn(expected, urls_src)
        self.assertIn('"executed": False', gov_src)
        self.assertIn('"action_tier_granted": False', gov_src)
        self.assertIn("has_permission(", intel_src)

    def test_zero_single_literal_f541_across_backend(self) -> None:
        prefix_re = re.compile(r'^([rRuUbBfF]+)(["\'])')
        hits: list[str] = []
        for path in sorted(BACKEND_DIR.rglob("*.py")):
            src = path.read_text(encoding="utf-8")
            ast.parse(src, filename=str(path))
            for tok in tokenize.generate_tokens(io.StringIO(src).readline):
                if tok.type != tokenize.STRING:
                    continue
                m = prefix_re.match(tok.string)
                if not m or "f" not in m.group(1).lower():
                    continue
                body = tok.string[len(m.group(1)) :].replace("{{", "").replace("}}", "")
                if "{" not in body:
                    hits.append(f"{path.relative_to(BACKEND_DIR)}:{tok.start[0]}")
        self.assertEqual(hits, [], f"Found redundant f-string prefix(es): {hits}")
