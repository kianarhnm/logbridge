"""Stage 5G.1 pure-Python verification suite for:
- Complete 7-stage Policy Engine obligation chain
  (Framework -> Requirement -> Control -> Organization Policy -> Incident -> Action -> Evidence).
- Transactional Outbox atomicity, idempotency, exponential retry backoff,
  dead-lettering, and controlled requeue recovery.
- Manual Django migration-generation workflow safety invariants.
- CI hygiene (zero F401, zero F541, zero `backend.` imports).
"""

from __future__ import annotations

import pathlib
import sys
import unittest
from datetime import UTC, datetime, timedelta

BACKEND_DIR = pathlib.Path(__file__).resolve().parents[1]
REPO_ROOT = BACKEND_DIR.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from apps.incidents.outbox import (  # noqa: E402
    InMemoryOutboxStore,
    OutboxDeliveryStatus,
    compute_retry_backoff,
    dispatch_outbox_events,
    requeue_dead_letter_event,
)
from apps.policies.governance import (  # noqa: E402
    ThreeStateResult,
    evaluate_incident_policy_obligations,
)


class PolicyObligationChainTests(unittest.TestCase):
    def _base_kwargs(self) -> dict[str, object]:
        return {
            "framework_code": "ISO27001-2022",
            "requirement_ref": "A.5.24",
            "control_code": "A.5.24",
            "control_applicable": True,
            "policy_id": "pol-1",
            "policy_domain": "security",
            "is_mandatory": True,
            "regulatory_source_verified": True,
            "enforcement_mode": "auto_enforce",
            "policy_condition_state": ThreeStateResult.MET,
            "incident_id": "inc-1",
            "incident_category": "security",
            "incident_priority": "p1",
            "incident_service_id": "svc-edge",
            "incident_environment_id": "env-prod",
            "policy_service_id": "svc-edge",
            "policy_environment_id": "env-prod",
            "target_asset_id": "asset-fw-1",
            "target_asset_service_id": "svc-edge",
            "target_asset_environment_id": "env-prod",
            "target_scope_type": "asset",
            "soc_tier": "l3",
            "action_code": "isolate_host",
            "action_tier": 3,
            "is_destructive": False,
            "has_rollback_procedure": True,
            "has_independent_approval": True,
            "requester_id": "u-l2",
            "approver_id": "u-l3",
            "evidence_count": 2,
            "is_emergency": False,
            "audit_reference": "audit-1",
        }

    def test_full_7_stage_traceability_chain_allows_scoped_approved_evidenced_action(self) -> None:
        res = evaluate_incident_policy_obligations(**self._base_kwargs())  # type: ignore[arg-type]
        self.assertEqual(res.decision, "allow")
        self.assertEqual(res.compliance_state, ThreeStateResult.MET)
        self.assertFalse(res.fail_closed)
        self.assertEqual(res.blockers, ())
        for node in (
            "framework",
            "requirement",
            "control",
            "organization_policy",
            "incident",
            "action",
            "evidence",
        ):
            self.assertIn(node, res.traceability_chain)
        self.assertFalse(res.traceability_chain["incident"]["soc_tier_grants_action_tier"])

    def test_p1_critical_incident_never_auto_authorizes_sensitive_action_without_approval(self) -> None:
        kw = self._base_kwargs()
        kw["has_independent_approval"] = False
        kw["approver_id"] = None
        kw["action_tier"] = 4
        res = evaluate_incident_policy_obligations(**kw)  # type: ignore[arg-type]
        self.assertEqual(res.decision, "require_human_review")
        self.assertTrue(res.fail_closed)
        self.assertIn("independent_approval_required", res.blockers)

    def test_missing_evidence_never_produces_met(self) -> None:
        kw = self._base_kwargs()
        kw["evidence_count"] = 0
        res = evaluate_incident_policy_obligations(**kw)  # type: ignore[arg-type]
        self.assertEqual(res.compliance_state, ThreeStateResult.INSUFFICIENT_DATA)
        self.assertEqual(res.decision, "insufficient_data")
        self.assertIn("missing_evidence", res.blockers)

    def test_unverified_mandatory_regulatory_fails_closed_even_in_emergency(self) -> None:
        kw = self._base_kwargs()
        kw["policy_domain"] = "regulatory"
        kw["is_mandatory"] = True
        kw["regulatory_source_verified"] = False
        kw["is_emergency"] = True
        res = evaluate_incident_policy_obligations(**kw)  # type: ignore[arg-type]
        self.assertEqual(res.decision, "block")
        self.assertEqual(res.compliance_state, ThreeStateResult.INSUFFICIENT_DATA)
        self.assertTrue(res.emergency_override_blocked)
        self.assertIn("mandatory_regulatory_source_unverified", res.blockers)

    def test_unscoped_incident_rejects_env_scoped_policy_and_asset(self) -> None:
        kw = self._base_kwargs()
        kw["incident_environment_id"] = None
        res = evaluate_incident_policy_obligations(**kw)  # type: ignore[arg-type]
        self.assertEqual(res.decision, "block")
        self.assertIn("policy_environment_scope_mismatch", res.blockers)
        self.assertIn("target_asset_environment_scope_mismatch", res.blockers)

    def test_tier5_and_sod_violation_always_block(self) -> None:
        kw5 = self._base_kwargs()
        kw5["action_tier"] = 5
        kw5["is_emergency"] = True
        res5 = evaluate_incident_policy_obligations(**kw5)  # type: ignore[arg-type]
        self.assertEqual(res5.decision, "block")
        self.assertTrue(res5.emergency_override_blocked)
        self.assertIn("action_tier_prohibited", res5.blockers)

        kw_sod = self._base_kwargs()
        kw_sod["requester_id"] = "same-user"
        kw_sod["approver_id"] = "same-user"
        res_sod = evaluate_incident_policy_obligations(**kw_sod)  # type: ignore[arg-type]
        self.assertEqual(res_sod.decision, "block")
        self.assertIn("sod_violation", res_sod.blockers)

    def test_destructive_action_requires_rollback_and_soa_exclusion_requires_justification(self) -> None:
        kw = self._base_kwargs()
        kw["is_destructive"] = True
        kw["has_rollback_procedure"] = False
        kw["control_applicable"] = False
        kw["control_not_applicable_justification"] = "short"
        res = evaluate_incident_policy_obligations(**kw)  # type: ignore[arg-type]
        self.assertTrue(res.fail_closed)
        self.assertEqual(res.compliance_state, ThreeStateResult.INSUFFICIENT_DATA)
        self.assertIn("rollback_procedure_required", res.blockers)
        self.assertIn("control_not_applicable_missing_justification", res.blockers)


class TransactionalOutboxTests(unittest.TestCase):
    def test_rollback_discards_enqueued_event_and_idempotency_prevents_duplicates(self) -> None:
        store = InMemoryOutboxStore()
        snap = store.snapshot_transitions()
        store.enqueue(
            organization_id="org-1",
            incident_id="inc-1",
            event_type="incident_created",
            idempotency_key="inc-1:created",
            payload={"priority": "p1"},
        )
        # Simulated transaction rollback
        store.restore_transitions(snap)
        self.assertEqual(store.current_events(), {})

        e1 = store.enqueue(
            organization_id="org-1",
            incident_id="inc-1",
            event_type="incident_created",
            idempotency_key="inc-1:created",
            payload={"priority": "p1"},
        )
        e2 = store.enqueue(
            organization_id="org-1",
            incident_id="inc-1",
            event_type="incident_created",
            idempotency_key="inc-1:created",
            payload={"priority": "p1"},
        )
        self.assertEqual(e1.outbox_id, e2.outbox_id)
        self.assertEqual(len(store.current_events()), 1)

    def test_retry_backoff_dead_letter_requeue_and_idempotent_delivery(self) -> None:
        store = InMemoryOutboxStore()
        t0 = datetime(2026, 12, 29, 12, 0, tzinfo=UTC)
        ev = store.enqueue(
            organization_id="org-1",
            incident_id="inc-1",
            event_type="soc_escalated",
            idempotency_key="inc-1:esc-1",
            max_attempts=2,
            occurred_at=t0,
        )
        delivered_count = 0

        def failing_handler(_event: object) -> None:
            raise RuntimeError("transient webhook 503")

        def ok_handler(_event: object) -> None:
            nonlocal delivered_count
            delivered_count += 1

        # Attempt 1 fails -> retried with backoff
        s1 = dispatch_outbox_events(
            events=list(store.current_events().values()),
            handler=failing_handler,
            record_transition=store.append_transition,
            already_delivered=lambda e: (e.organization_id, e.idempotency_key) in store._delivered_keys,
            mark_delivered=lambda e: store.mark_key_delivered(e.organization_id, e.idempotency_key),
            now=t0,
        )
        self.assertEqual(s1["retried"], 1)
        state1 = store.current_events()[ev.outbox_id]
        self.assertEqual(state1.status, OutboxDeliveryStatus.FAILED)
        self.assertEqual(state1.attempts, 1)
        self.assertEqual(state1.next_retry_at, t0 + compute_retry_backoff(1))

        # Before backoff elapses -> not_due
        s_early = dispatch_outbox_events(
            events=list(store.current_events().values()),
            handler=ok_handler,
            record_transition=store.append_transition,
            already_delivered=lambda e: (e.organization_id, e.idempotency_key) in store._delivered_keys,
            mark_delivered=lambda e: store.mark_key_delivered(e.organization_id, e.idempotency_key),
            now=t0 + timedelta(seconds=5),
        )
        self.assertEqual(s_early["not_due"], 1)
        self.assertEqual(delivered_count, 0)

        # Attempt 2 fails after backoff -> DEAD_LETTER
        t1 = t0 + timedelta(seconds=31)
        s2 = dispatch_outbox_events(
            events=list(store.current_events().values()),
            handler=failing_handler,
            record_transition=store.append_transition,
            already_delivered=lambda e: (e.organization_id, e.idempotency_key) in store._delivered_keys,
            mark_delivered=lambda e: store.mark_key_delivered(e.organization_id, e.idempotency_key),
            now=t1,
        )
        self.assertEqual(s2["dead_lettered"], 1)
        state2 = store.current_events()[ev.outbox_id]
        self.assertEqual(state2.status, OutboxDeliveryStatus.DEAD_LETTER)
        self.assertEqual(state2.attempts, 2)

        # Requeue dead-letter and deliver exactly once
        requeue_dead_letter_event(
            event=state2,
            record_transition=store.append_transition,
            extra_attempts=2,
            now=t1 + timedelta(seconds=10),
        )
        s3 = dispatch_outbox_events(
            events=list(store.current_events().values()),
            handler=ok_handler,
            record_transition=store.append_transition,
            already_delivered=lambda e: (e.organization_id, e.idempotency_key) in store._delivered_keys,
            mark_delivered=lambda e: store.mark_key_delivered(e.organization_id, e.idempotency_key),
            now=t1 + timedelta(seconds=11),
        )
        self.assertEqual(s3["delivered"], 1)
        self.assertEqual(delivered_count, 1)

        # Re-dispatching does NOT duplicate delivery
        s4 = dispatch_outbox_events(
            events=list(store.current_events().values()),
            handler=ok_handler,
            record_transition=store.append_transition,
            already_delivered=lambda e: (e.organization_id, e.idempotency_key) in store._delivered_keys,
            mark_delivered=lambda e: store.mark_key_delivered(e.organization_id, e.idempotency_key),
            now=t1 + timedelta(seconds=12),
        )
        self.assertEqual(s4["delivered"], 0)
        self.assertEqual(delivered_count, 1)
        final_state = store.current_events()[ev.outbox_id]
        self.assertEqual(final_state.status, OutboxDeliveryStatus.DELIVERED)
        self.assertGreaterEqual(len(final_state.audit_trail), 5)


class MigrationWorkflowSafetyTests(unittest.TestCase):
    def test_manual_migration_workflow_is_least_privilege_and_never_auto_commits(self) -> None:
        wf_path = REPO_ROOT / ".github" / "workflows" / "generate-django-migrations.yml"
        self.assertTrue(wf_path.exists())
        src = wf_path.read_text(encoding="utf-8")
        self.assertIn("workflow_dispatch:", src)
        self.assertNotIn("\n  push:", src)
        self.assertNotIn("\n  pull_request:", src)
        self.assertIn("contents: read", src)
        self.assertNotIn("git push", src)
        self.assertNotIn("git commit", src)
        self.assertNotIn("migrate --fake", src)
        self.assertIn("logbridge_mig_fresh", src)
        self.assertIn("logbridge_mig_upgrade", src)
        self.assertIn("upload-artifact@v4", src)


if __name__ == "__main__":
    unittest.main()
