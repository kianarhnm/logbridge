"""Deterministic unit & RED SOC end-to-end invariant tests (pure Python 3.11+ & pytest-compatible).

Tests the core security/governance modules directly with zero database mocks:
- Orthogonal SOC Tier (L1/L2/L3) vs Action Authorization Tier (1-5) enforcement
- Tier 5 Prohibited deny-all across L3, org owner, platform admin, and emergency
- Separation of duties (SoD) on Tier 3 & Tier 4 approvals
- Policy Engine 3-state evaluation (MET, NOT_MET, INSUFFICIENT_DATA)
- Emergency policy non-bypassability over mandatory verified regulatory rules
- Expired policy exclusion & unverified regulatory source exclusion (AFTA guard)
- Conditional GDPR Art. 33 72-hour deadline calculation (non-PII outage returns None)
- End-to-end RED SOC Critical Incident scenario (authorized vs blocked containment)
"""

from __future__ import annotations

import pathlib
import sys
import unittest
from datetime import datetime, timedelta, timezone

BACKEND_DIR = pathlib.Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from apps.compliance.governance import (  # noqa: E402
    can_activate_regulatory_control,
    compute_conditional_gdpr_art33_deadline,
)
from apps.policies.governance import (  # noqa: E402
    PolicyCandidate,
    ThreeStateResult,
    normalize_condition_state,
    resolve_policy_conflicts,
)
from apps.rbac.governance import (  # noqa: E402
    ActionAuthorizationTier,
    SOCTier,
    evaluate_action_authorization,
)


class ActionAuthorizationAndSOCSeparationTests(unittest.TestCase):
    def test_tier1_recommended_never_executes(self) -> None:
        decision = evaluate_action_authorization(
            action_tier=ActionAuthorizationTier.RECOMMENDED,
            actor_soc_tier=SOCTier.L3,
            actor_permissions={"action.tier.propose", "action.tier.l3_execute"},
            is_within_policy_scope=True,
        )
        self.assertFalse(decision.allowed)
        self.assertEqual(decision.reason_code, "action_recommended_only")

    def test_tier2_auto_authorized_requires_policy_scope_and_preauth(self) -> None:
        denied = evaluate_action_authorization(
            action_tier=ActionAuthorizationTier.AUTO_AUTHORIZED,
            actor_soc_tier=SOCTier.L2,
            actor_permissions={"action.tier.auto_execute"},
            is_within_policy_scope=True,
            policy_allows_auto_execution=False,
        )
        self.assertFalse(denied.allowed)
        self.assertEqual(denied.reason_code, "auto_execution_not_preauthorized")

        allowed = evaluate_action_authorization(
            action_tier=ActionAuthorizationTier.AUTO_AUTHORIZED,
            actor_soc_tier=SOCTier.L2,
            actor_permissions={"action.tier.auto_execute"},
            is_within_policy_scope=True,
            policy_allows_auto_execution=True,
        )
        self.assertTrue(allowed.allowed)

    def test_tier3_requires_independent_approval_and_sod(self) -> None:
        self_approved = evaluate_action_authorization(
            action_tier=ActionAuthorizationTier.HUMAN_APPROVED,
            actor_soc_tier=SOCTier.L2,
            actor_permissions={"action.tier.approve"},
            actor_id="u1",
            requester_id="u1",
            has_explicit_approval=True,
            approver_id="u1",
            is_within_policy_scope=True,
        )
        self.assertFalse(self_approved.allowed)
        self.assertEqual(self_approved.reason_code, "sod_self_approval_forbidden")

        valid = evaluate_action_authorization(
            action_tier=ActionAuthorizationTier.HUMAN_APPROVED,
            actor_soc_tier=SOCTier.L2,
            actor_permissions={"action.tier.approve"},
            actor_id="u2",
            requester_id="u1",
            has_explicit_approval=True,
            approver_id="u2",
            is_within_policy_scope=True,
        )
        self.assertTrue(valid.allowed)

    def test_l3_alone_does_not_grant_tier4_authority(self) -> None:
        denied = evaluate_action_authorization(
            action_tier=ActionAuthorizationTier.L3_ONLY,
            actor_soc_tier=SOCTier.L3,
            actor_permissions={"soc.tier.l3"},
            actor_id="u_l3",
            requester_id="u_l1",
            has_explicit_approval=True,
            approver_id="u_approver",
            is_within_policy_scope=True,
        )
        self.assertFalse(denied.allowed)
        self.assertEqual(denied.reason_code, "missing_tier4_permission")

    def test_tier4_allowed_only_with_l3_permission_and_sod_approval(self) -> None:
        allowed = evaluate_action_authorization(
            action_tier=ActionAuthorizationTier.L3_ONLY,
            actor_soc_tier=SOCTier.L3,
            actor_permissions={"soc.tier.l3", "action.tier.l3_execute"},
            actor_id="u_l3",
            requester_id="u_l2",
            has_explicit_approval=True,
            approver_id="u_approver",
            is_within_policy_scope=True,
        )
        self.assertTrue(allowed.allowed)

    def test_tier5_prohibited_blocked_for_all_roles_and_emergencies(self) -> None:
        decision = evaluate_action_authorization(
            action_tier=ActionAuthorizationTier.PROHIBITED,
            actor_soc_tier=SOCTier.L3,
            actor_permissions={"action.tier.l3_execute", "action.tier.approve"},
            actor_id="u_owner",
            requester_id="u_l2",
            has_explicit_approval=True,
            approver_id="u_owner",
            is_within_policy_scope=True,
            policy_allows_auto_execution=True,
            is_emergency=True,
            is_platform_admin=True,
            is_org_owner=True,
        )
        self.assertFalse(decision.allowed)
        self.assertEqual(decision.reason_code, "action_tier_prohibited")

    def test_mandatory_regulatory_violation_always_blocks(self) -> None:
        decision = evaluate_action_authorization(
            action_tier=ActionAuthorizationTier.AUTO_AUTHORIZED,
            actor_soc_tier=SOCTier.L3,
            actor_permissions={"action.tier.auto_execute"},
            is_within_policy_scope=True,
            policy_allows_auto_execution=True,
            is_emergency=True,
            violates_mandatory_regulatory=True,
        )
        self.assertFalse(decision.allowed)
        self.assertEqual(decision.reason_code, "mandatory_regulatory_block")


class PolicyGovernanceConflictResolutionTests(unittest.TestCase):
    def test_three_state_normalization_never_treats_insufficient_data_as_met(self) -> None:
        self.assertEqual(
            normalize_condition_state("insufficient_data", None),
            ThreeStateResult.INSUFFICIENT_DATA,
        )
        self.assertEqual(
            normalize_condition_state("unsupported", None),
            ThreeStateResult.INSUFFICIENT_DATA,
        )
        self.assertEqual(
            normalize_condition_state("evaluated", False),
            ThreeStateResult.NOT_MET,
        )
        self.assertEqual(
            normalize_condition_state("evaluated", True),
            ThreeStateResult.MET,
        )

    def test_emergency_policy_cannot_bypass_mandatory_verified_regulatory_rule(self) -> None:
        trace = resolve_policy_conflicts(
            [
                PolicyCandidate(
                    policy_id="pol-emergency-1",
                    version=1,
                    domain="emergency",
                    is_mandatory=False,
                    source_verified=True,
                    enforcement_mode="auto_remediate",
                    condition_state=ThreeStateResult.MET,
                    action_tier=2,
                ),
                PolicyCandidate(
                    policy_id="pol-reg-mandatory-1",
                    version=2,
                    domain="regulatory",
                    is_mandatory=True,
                    source_verified=True,
                    enforcement_mode="enforce_block",
                    condition_state=ThreeStateResult.NOT_MET,
                    action_tier=3,
                ),
            ]
        )
        self.assertEqual(trace.final_decision, "block")
        self.assertTrue(trace.mandatory_regulatory_enforced)
        self.assertTrue(trace.emergency_override_blocked)
        self.assertTrue(trace.fail_closed)
        self.assertEqual(trace.winning_policy_id, "pol-reg-mandatory-1")

    def test_expired_policy_and_unverified_regulatory_source_are_skipped(self) -> None:
        now = datetime(2026, 12, 28, 12, 0, tzinfo=timezone.utc)
        trace = resolve_policy_conflicts(
            [
                PolicyCandidate(
                    policy_id="pol-expired",
                    version=1,
                    domain="operational",
                    is_mandatory=False,
                    source_verified=True,
                    enforcement_mode="auto_remediate",
                    condition_state=ThreeStateResult.MET,
                    expires_at=now - timedelta(minutes=1),
                ),
                PolicyCandidate(
                    policy_id="pol-afta-unverified",
                    version=1,
                    domain="regulatory",
                    is_mandatory=True,
                    source_verified=False,
                    enforcement_mode="enforce_block",
                    condition_state=ThreeStateResult.NOT_MET,
                ),
            ],
            at_time=now,
        )
        self.assertIn("pol-expired", trace.skipped_expired)
        self.assertIn("pol-afta-unverified", trace.skipped_unverified_regulatory)
        self.assertTrue(trace.fail_closed)
        self.assertEqual(trace.final_decision, "insufficient_data")

    def test_red_soc_emergency_scenario_end_to_end(self) -> None:
        """Simulates a RED/Critical compromised infrastructure incident across authorized & blocked actions."""
        # 1. Policy evaluation: verified security policy allows targeted port block (Tier 2),
        #    while mass network shutdown is Tier 5 (Prohibited).
        trace_targeted = resolve_policy_conflicts(
            [
                PolicyCandidate(
                    policy_id="pol-sec-contain-port",
                    version=3,
                    domain="security",
                    is_mandatory=True,
                    source_verified=True,
                    enforcement_mode="auto_remediate",
                    condition_state=ThreeStateResult.MET,
                    action_tier=2,
                    scope_specificity=10,
                ),
            ]
        )
        self.assertEqual(trace_targeted.final_decision, "allow")

        targeted_auth = evaluate_action_authorization(
            action_tier=ActionAuthorizationTier.AUTO_AUTHORIZED,
            actor_soc_tier=SOCTier.L2,
            actor_permissions={"action.tier.auto_execute"},
            is_within_policy_scope=True,
            policy_allows_auto_execution=True,
            is_emergency=True,
        )
        self.assertTrue(targeted_auth.allowed)

        # 2. High-risk host isolation (Tier 4): L2 blocked; L3 without permission blocked; L3+perm+SoD allowed.
        self.assertFalse(
            evaluate_action_authorization(
                action_tier=ActionAuthorizationTier.L3_ONLY,
                actor_soc_tier=SOCTier.L2,
                actor_permissions={"action.tier.l3_execute"},
                requester_id="u_l2",
                has_explicit_approval=True,
                approver_id="u_ciso",
                is_within_policy_scope=True,
            ).allowed
        )
        self.assertTrue(
            evaluate_action_authorization(
                action_tier=ActionAuthorizationTier.L3_ONLY,
                actor_soc_tier=SOCTier.L3,
                actor_permissions={"soc.tier.l3", "action.tier.l3_execute"},
                actor_id="u_l3",
                requester_id="u_l2",
                has_explicit_approval=True,
                approver_id="u_ciso",
                is_within_policy_scope=True,
            ).allowed
        )

        # 3. Shut down entire network (Tier 5 Prohibited): unconditionally blocked even in RED emergency.
        mass_shutdown_trace = resolve_policy_conflicts(
            [
                PolicyCandidate(
                    policy_id="pol-emergency-shutdown-attempt",
                    version=1,
                    domain="emergency",
                    is_mandatory=False,
                    source_verified=True,
                    enforcement_mode="auto_remediate",
                    condition_state=ThreeStateResult.MET,
                    action_tier=5,
                ),
            ]
        )
        self.assertEqual(mass_shutdown_trace.final_decision, "block")
        self.assertFalse(
            evaluate_action_authorization(
                action_tier=ActionAuthorizationTier.PROHIBITED,
                actor_soc_tier=SOCTier.L3,
                actor_permissions={"action.tier.l3_execute"},
                is_emergency=True,
                is_org_owner=True,
                is_platform_admin=True,
            ).allowed
        )


class ComplianceAndGDPRGovernanceTests(unittest.TestCase):
    def test_unverified_afta_source_cannot_activate(self) -> None:
        ok, msg = can_activate_regulatory_control(
            verification_status="unverified",
            document_checksum="a" * 64,
            verified_by_id="u1",
        )
        self.assertFalse(ok)
        self.assertIn("unverified", msg)

        ok_verified, _ = can_activate_regulatory_control(
            verification_status="verified",
            document_checksum="a" * 64,
            verified_by_id="u1",
        )
        self.assertTrue(ok_verified)

    def test_non_pii_outage_does_not_create_gdpr_72h_clock(self) -> None:
        deadline, rationale = compute_conditional_gdpr_art33_deadline(
            is_personal_data_breach=False,
            gdpr_scope_applies=True,
            risk_to_rights_and_freedoms=True,
            awareness_at=datetime(2026, 12, 28, 8, 0, tzinfo=timezone.utc),
        )
        self.assertIsNone(deadline)
        self.assertIn("does not apply", rationale)

    def test_qualifying_gdpr_breach_computes_exact_72h_deadline(self) -> None:
        aware = datetime(2026, 12, 28, 8, 0, tzinfo=timezone.utc)
        deadline, _ = compute_conditional_gdpr_art33_deadline(
            is_personal_data_breach=True,
            gdpr_scope_applies=True,
            risk_to_rights_and_freedoms=True,
            awareness_at=aware,
        )
        self.assertEqual(deadline, aware + timedelta(hours=72))

    def test_low_risk_breach_no_supervisory_deadline(self) -> None:
        deadline, rationale = compute_conditional_gdpr_art33_deadline(
            is_personal_data_breach=True,
            gdpr_scope_applies=True,
            risk_to_rights_and_freedoms=False,
            awareness_at=datetime(2026, 12, 28, 8, 0, tzinfo=timezone.utc),
        )
        self.assertIsNone(deadline)
        self.assertIn("33(5)", rationale)


if __name__ == "__main__":
    unittest.main()
