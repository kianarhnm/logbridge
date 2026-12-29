"""Stage 5E validation suite: Risk Engine bounds, fail-closed tiers, Operational Intelligence safety, and API atomicity contracts.

NOTE: These pure-Python unittest & AST contract checks supplement—and NEVER substitute for—
Django/DRF/PostgreSQL 16/Redis integration tests in CI.
"""

from __future__ import annotations

import pathlib
import sys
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
    assess_action_risk,
    assess_incident_risk,
    evaluate_closure_readiness,
    map_execution_to_lifecycle_state,
)
from apps.rbac.governance import evaluate_action_authorization  # noqa: E402


class Stage5ERiskEngineValidationTests(unittest.TestCase):
    """Stream C — Strict validation, boundary conditions, and uncalibrated heuristic flags."""

    def test_incident_risk_rejects_out_of_range_bool_string_and_negative_inputs(self) -> None:
        base = dict(
            severity="error",
            incident_category="security",
            confidentiality_impact="high",
            integrity_impact="medium",
            availability_impact="low",
            likelihood_score=3,
            linked_asset_count=1,
            has_dependency_data=True,
            downstream_impacted_count=1,
            mandatory_policy_issues=0,
            evidence_count=1,
            breach_assessment_status="not_applicable",
        )
        for bad_likelihood in (-1, 0, 6, 99, True, False, "3"):
            res = assess_incident_risk(**{**base, "likelihood_score": bad_likelihood})  # type: ignore[arg-type]
            self.assertEqual(res["risk_level"], "INSUFFICIENT_DATA")
            self.assertIsNone(res["numeric_score"])
            self.assertTrue(res["validation_errors"])
            self.assertFalse(res["is_calibrated"])

        for bad_count_key in (
            "linked_asset_count",
            "downstream_impacted_count",
            "mandatory_policy_issues",
            "evidence_count",
        ):
            res = assess_incident_risk(**{**base, bad_count_key: -1})
            self.assertEqual(res["risk_level"], "INSUFFICIENT_DATA")
            self.assertTrue(any(bad_count_key in e for e in res["validation_errors"]))

    def test_incident_risk_min_and_max_boundaries_and_uncalibrated_flag(self) -> None:
        min_res = assess_incident_risk(
            severity="debug",
            incident_category="operational",
            confidentiality_impact="none",
            integrity_impact="none",
            availability_impact="none",
            likelihood_score=1,
            linked_asset_count=1,
            has_dependency_data=True,
            downstream_impacted_count=0,
            mandatory_policy_issues=0,
            evidence_count=1,
            breach_assessment_status="not_applicable",
        )
        self.assertEqual(min_res["numeric_score"], 1)
        self.assertEqual(min_res["risk_level"], "LOW")
        self.assertFalse(min_res["is_calibrated"])
        self.assertEqual(min_res["calibration_status"], "UNVALIDATED_HEURISTIC")

        max_res = assess_incident_risk(
            severity="critical",
            incident_category="privacy",
            confidentiality_impact="critical",
            integrity_impact="critical",
            availability_impact="critical",
            likelihood_score=5,
            linked_asset_count=10,
            has_dependency_data=True,
            downstream_impacted_count=20,
            mandatory_policy_issues=3,
            evidence_count=5,
            breach_assessment_status="notifiable",
        )
        # max_cia=4 -> 12; likelihood=5; exposure=min(4,20)+2+2=8 -> min(25, 25) = 25
        self.assertEqual(max_res["numeric_score"], 25)
        self.assertEqual(max_res["risk_level"], "CRITICAL")
        self.assertFalse(max_res["is_calibrated"])

    def test_action_risk_and_lifecycle_fail_closed_on_invalid_tiers(self) -> None:
        for bad_tier in (-1, 0, 6, 99, True, False, "3"):
            risk = assess_action_risk(
                action_tier=bad_tier,  # type: ignore[arg-type]
                is_destructive=False,
                has_rollback_procedure=True,
                has_target_asset=True,
                target_scope_type="asset",
                violates_mandatory_regulatory=False,
                policy_state="MET",
            )
            self.assertEqual(risk["action_risk_level"], "INVALID_INPUT")
            self.assertFalse(risk["is_calibrated"])

            lc = map_execution_to_lifecycle_state(
                status="executed_live",
                action_tier=bad_tier,  # type: ignore[arg-type]
                is_dry_run=False,
                has_independent_approval=True,
            )
            self.assertEqual(lc["lifecycle_state"], ActionLifecycleState.REJECTED.value)
            self.assertFalse(lc["is_executed"])

    def test_high_severity_low_action_risk_and_tier5_never_authorized(self) -> None:
        # High incident risk does NOT grant Tier 5 or bypass mandatory regulatory obligations
        t5 = evaluate_action_authorization(
            action_tier=5,
            actor_soc_tier="l3",
            actor_permissions=frozenset({"action.tier.l3_execute", "action.tier.approve"}),
            actor_id="u1",
            requester_id="u2",
            has_explicit_approval=True,
            approver_id="u3",
            is_within_policy_scope=True,
            policy_allows_auto_execution=True,
            is_emergency=True,
            violates_mandatory_regulatory=False,
            is_platform_admin=True,
            is_org_owner=True,
        )
        self.assertFalse(t5.allowed)
        self.assertEqual(t5.reason_code, "action_tier_prohibited")

        low_action = assess_action_risk(
            action_tier=1,
            is_destructive=False,
            has_rollback_procedure=False,
            has_target_asset=True,
            target_scope_type="service",
            violates_mandatory_regulatory=False,
            policy_state="MET",
        )
        self.assertEqual(low_action["action_risk_level"], "LOW")

        reg_block = evaluate_action_authorization(
            action_tier=3,
            actor_soc_tier="l3",
            actor_permissions=frozenset({"action.tier.approve"}),
            actor_id="u1",
            requester_id="u2",
            has_explicit_approval=True,
            approver_id="u1",
            is_within_policy_scope=True,
            is_emergency=True,
            violates_mandatory_regulatory=True,
            is_platform_admin=True,
            is_org_owner=True,
        )
        self.assertFalse(reg_block.allowed)
        self.assertEqual(reg_block.reason_code, "mandatory_regulatory_block")

    def test_closure_readiness_requires_explicit_resolution_summary(self) -> None:
        res = evaluate_closure_readiness(
            incident_status="resolved",
            resolution_recorded=False,
            evidence_count=2,
            pending_approval_count=0,
            policy_evaluation_count=1,
            unresolved_mandatory_control_count=0,
            closure_verified=True,
            pending_rollback_count=0,
        )
        self.assertFalse(res["ready_to_close"])
        self.assertIn("resolution_recorded", res["blockers"])


class Stage5EOperationalIntelligenceValidationTests(unittest.TestCase):
    """Stream D — Temporal-only isolation, naive/aware safety, empty/cyclic dependency graphs, non-probability flags."""

    def test_temporal_proximity_alone_never_correlates_or_asserts_causation(self) -> None:
        now = datetime(2026, 12, 29, 10, 0, tzinfo=UTC)
        a = IncidentSignalSnapshot(
            incident_id="a",
            title="DB Latency",
            status="open",
            priority="p2",
            severity="error",
            incident_category="operational",
            service_id="svc-db",
            occurred_at=now,
        )
        b = IncidentSignalSnapshot(
            incident_id="b",
            title="Email Bounce",
            status="open",
            priority="p3",
            severity="warning",
            incident_category="security",
            service_id="svc-mail",
            occurred_at=now - timedelta(minutes=5),
        )
        self.assertEqual(correlate_related_incidents(a, [b]), [])

    def test_naive_vs_aware_datetimes_do_not_crash_correlation(self) -> None:
        target = IncidentSignalSnapshot(
            incident_id="a",
            title="Auth 503",
            status="open",
            priority="p1",
            severity="critical",
            incident_category="security",
            service_id="svc-auth",
            occurred_at=datetime(2026, 12, 29, 10, 0, tzinfo=UTC),
        )
        cand = IncidentSignalSnapshot(
            incident_id="b",
            title="Auth 502",
            status="open",
            priority="p2",
            severity="error",
            incident_category="security",
            service_id="svc-auth",
            occurred_at=datetime(2026, 12, 29, 9, 55),  # naive
        )
        matches = correlate_related_incidents(target, [cand])
        self.assertEqual(len(matches), 1)
        self.assertFalse(matches[0]["score_is_probability"])
        self.assertFalse(matches[0]["is_causation_asserted"])
        self.assertEqual(matches[0]["knowledge_tag"], KnowledgeTag.CORRELATION.value)

    def test_dependency_impact_empty_graph_and_cycle_flags(self) -> None:
        empty = summarize_dependency_impact(
            target_service_id="svc-1",
            target_service_name="svc-one",
            upstream_dependencies=[],
            downstream_consumers=[],
            has_dependency_graph_data=True,
            linked_asset_count=1,
            cycle_detected=False,
            max_depth_reached=0,
        )
        self.assertEqual(empty["status"], "INSUFFICIENT_DATA")
        self.assertEqual(empty["blast_radius_band"], "UNKNOWN")

        cyclic = summarize_dependency_impact(
            target_service_id="svc-1",
            target_service_name="svc-one",
            upstream_dependencies=[{"service_id": "svc-2", "dependency_type": "hard", "criticality": "high", "depth": 1}],
            downstream_consumers=[{"service_id": "svc-2", "dependency_type": "hard", "criticality": "high", "depth": 2}],
            has_dependency_graph_data=True,
            linked_asset_count=1,
            cycle_detected=True,
            max_depth_reached=2,
        )
        self.assertEqual(cyclic["status"], "COMPUTED")
        self.assertTrue(cyclic["cycle_detected"])
        self.assertEqual(cyclic["max_depth_reached"], 2)

    def test_prioritization_and_bundle_mark_non_probability_confidence(self) -> None:
        prio = compute_explainable_prioritization(
            severity="error",
            current_priority="p2",
            risk_level="MEDIUM",
            incident_category="operational",
            blast_radius_band="LOCALIZED",
            recurrence_count=0,
            reopened_count=0,
            related_change_count=0,
            policy_violation_count=0,
            insufficient_policy_count=0,
            evidence_count=1,
            linked_asset_count=1,
            has_dependency_data=True,
        )
        self.assertFalse(prio["confidence_is_probability"])
        self.assertFalse(prio["can_authorize_actions"])

        target = IncidentSignalSnapshot(
            incident_id="inc-x",
            title="Test",
            status="open",
            priority="p3",
            severity="warning",
            incident_category="operational",
            service_id="svc-x",
        )
        bundle = build_operational_intelligence_bundle(
            target=target,
            candidates=[],
            dependency_impact=summarize_dependency_impact(
                target_service_id="svc-x",
                target_service_name="x",
                upstream_dependencies=[],
                downstream_consumers=[],
                has_dependency_graph_data=False,
                linked_asset_count=0,
            ),
            risk_level="INSUFFICIENT_DATA",
            recurrence_items=[],
            related_changes=[],
            policy_violation_count=0,
            insufficient_policy_count=0,
            evidence_count=0,
        )
        self.assertFalse(bundle["invariants"]["can_authorize_actions"])
        self.assertFalse(bundle["invariants"]["is_causation_asserted"])
        self.assertFalse(bundle["invariants"]["fabricates_dependencies"])


class Stage5ESecurityAndAtomicityContractsTests(unittest.TestCase):
    """Static verification of Stage 5E atomicity, tenant defense-in-depth, and closed-incident guards."""

    def test_remediation_and_exception_apis_use_select_for_update_and_safe_audit_ordering(self) -> None:
        rem = (BACKEND_DIR / "apps" / "remediation" / "api.py").read_text(encoding="utf-8")
        self.assertIn("select_for_update()", rem)
        self.assertIn("idempotency_key_conflict", rem)
        self.assertIn("denied_payload", rem)

        exc = (BACKEND_DIR / "apps" / "policies" / "exception_api.py").read_text(encoding="utf-8")
        self.assertGreaterEqual(exc.count("select_for_update()"), 2)
        self.assertIn("denied_payload", exc)

    def test_governance_and_intelligence_apis_enforce_real_deps_and_cross_tenant_filters(self) -> None:
        gov = (BACKEND_DIR / "apps" / "incidents" / "governance_api.py").read_text(encoding="utf-8")
        self.assertIn("from apps.services.models import Asset, ServiceDependency", gov)
        self.assertIn("source_service__organization=org", gov)
        self.assertIn("target_service__organization=org", gov)
        self.assertIn("asset__organization=org", gov)
        self.assertIn("incident_closed_immutable", gov)

        intel = (BACKEND_DIR / "apps" / "incidents" / "intelligence_api.py").read_text(encoding="utf-8")
        self.assertIn("asset__organization=org", intel)
        self.assertIn("related_incident__organization=org", intel)
        self.assertIn("change_event__organization=org", intel)
        self.assertIn("cycle_detected", intel)
        self.assertIn("max_depth_reached", intel)
