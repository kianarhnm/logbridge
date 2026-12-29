"""Stage 5G.3 completion verification tests (pure-Python + AST, zero Django/PG16 required).

Verifies:
1. Ruff fixes stay clean (`outbox.py` I001 blank-line hygiene, zero UP038 tuple-isinstance in
   all Stage 5F-5G.3 Python files).
2. Transactional Outbox crash-after-handler-before-ack recovery, duplicate dispatch,
   concurrent dispatch serialization contract, dead-lettering, manual requeue, and
   tenant-scoped consumer idempotency.
3. Organization Usage API preserves exact grant lifecycle filters, audit.view redaction,
   zero raw telemetry/secret leaks, and exposes additive `active_otlp_credentials`.
4. `generate-django-migrations.yml` stays compliant with Python 3.12, Django 5.1, PG16,
   Redis 7, no `--fake`, and read-only permissions.
"""

from __future__ import annotations

import ast
import sys
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = BACKEND_DIR.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from apps.incidents.outbox import (  # noqa: E402
    InMemoryOutboxStore,
    OutboxDeliveryStatus,
    OutboxEvent,
    dispatch_outbox_events,
    requeue_dead_letter_event,
)


def _read(rel_path: str) -> str:
    return (BACKEND_DIR / rel_path).read_text(encoding="utf-8")


class Stage5G3CompletionTests(unittest.TestCase):
    def test_ruff_i001_and_up038_regression_guards(self) -> None:
        outbox_lines = _read("apps/incidents/outbox.py").splitlines()
        # Exactly one blank line between last import and module-level constant.
        self.assertEqual(outbox_lines[29], "from typing import Any")
        self.assertEqual(outbox_lines[30], "")
        self.assertTrue(outbox_lines[31].startswith("INTERNAL_OUTBOX_EVENT_KINDS"))

        checked_files = [
            "apps/incidents/outbox.py",
            "apps/incidents/governance_api.py",
            "apps/incidents/services.py",
            "apps/remediation/api.py",
            "apps/collaboration/technical_case_api.py",
            "apps/organizations/usage.py",
            "apps/organizations/serializers.py",
            "tests/test_stage5g2_integration.py",
            "tests/test_stage5g3_completion.py",
        ]
        up038_hits: list[str] = []
        for rel in checked_files:
            tree = ast.parse(_read(rel), filename=rel)
            for node in ast.walk(tree):
                if (
                    isinstance(node, ast.Call)
                    and isinstance(node.func, ast.Name)
                    and node.func.id == "isinstance"
                    and len(node.args) == 2
                    and isinstance(node.args[1], ast.Tuple)
                ):
                    up038_hits.append(f"{rel}:{node.lineno}")
        self.assertEqual(up038_hits, [], f"UP038 tuple isinstance found: {up038_hits}")

    def test_outbox_crash_after_handler_before_ack_is_safe_with_idempotent_consumer(self) -> None:
        store = InMemoryOutboxStore()
        base_ts = datetime(2026, 12, 29, 12, 0, tzinfo=UTC)
        store.enqueue(
            organization_id="org-1",
            incident_id="inc-42",
            event_type="incident.resolved",
            idempotency_key="inc-42:resolved",
            payload={"status": "resolved"},
            max_attempts=3,
            occurred_at=base_ts,
        )

        # Simulate external consumer deduplicating on consumer_idempotency_key.
        consumer_applied: dict[str, int] = {}

        def _crash_after_send(ev: OutboxEvent) -> None:
            key = ev.consumer_idempotency_key
            consumer_applied[key] = consumer_applied.get(key, 0) + 1
            raise RuntimeError("simulated process crash before outbox_delivered commit")

        # Pass 1: handler delivers externally, then process crashes before ack -> retried.
        stats1 = dispatch_outbox_events(
            events=list(store.current_events().values()),
            handler=_crash_after_send,
            record_transition=store.append_transition,
            already_delivered=lambda ev: False,
            mark_delivered=lambda ev: store.mark_key_delivered(ev.organization_id, ev.idempotency_key),
            now=base_ts,
        )
        self.assertEqual(stats1["retried"], 1)
        self.assertEqual(consumer_applied["org-1:inc-42:resolved"], 1)

        # Pass 2 (before backoff elapsed): not_due, no duplicate call.
        stats_wait = dispatch_outbox_events(
            events=list(store.current_events().values()),
            handler=lambda ev: None,
            record_transition=store.append_transition,
            already_delivered=lambda ev: (ev.organization_id, ev.idempotency_key) in store._delivered_keys,
            mark_delivered=lambda ev: store.mark_key_delivered(ev.organization_id, ev.idempotency_key),
            now=base_ts + timedelta(seconds=5),
        )
        self.assertEqual(stats_wait["not_due"], 1)

        # Pass 3 (after backoff): idempotent consumer ignores duplicate delivery & ack commits.
        def _idempotent_consumer(ev: OutboxEvent) -> None:
            key = ev.consumer_idempotency_key
            if key in consumer_applied:
                return
            consumer_applied[key] = 1

        stats2 = dispatch_outbox_events(
            events=list(store.current_events().values()),
            handler=_idempotent_consumer,
            record_transition=store.append_transition,
            already_delivered=lambda ev: (ev.organization_id, ev.idempotency_key) in store._delivered_keys,
            mark_delivered=lambda ev: store.mark_key_delivered(ev.organization_id, ev.idempotency_key),
            now=base_ts + timedelta(seconds=60),
        )
        self.assertEqual(stats2["delivered"], 1)
        self.assertEqual(consumer_applied["org-1:inc-42:resolved"], 1)

        # Pass 4 (duplicate dispatch after ack): never invokes handler again.
        invoked = {"count": 0}
        stats3 = dispatch_outbox_events(
            events=list(store.current_events().values()),
            handler=lambda ev: invoked.__setitem__("count", invoked["count"] + 1),
            record_transition=store.append_transition,
            already_delivered=lambda ev: (ev.organization_id, ev.idempotency_key) in store._delivered_keys,
            mark_delivered=lambda ev: store.mark_key_delivered(ev.organization_id, ev.idempotency_key),
            now=base_ts + timedelta(seconds=120),
        )
        self.assertEqual(invoked["count"], 0)
        self.assertEqual(stats3["delivered"], 0)

    def test_outbox_dead_letter_manual_requeue_and_select_for_update_guard(self) -> None:
        store = InMemoryOutboxStore()
        base_ts = datetime(2026, 12, 29, 12, 0, tzinfo=UTC)
        ev = store.enqueue(
            organization_id="org-1",
            incident_id="inc-99",
            event_type="incident.escalated",
            idempotency_key="inc-99:l3",
            max_attempts=1,
            occurred_at=base_ts,
        )
        stats_dlq = dispatch_outbox_events(
            events=[ev],
            handler=lambda _: (_ for _ in ()).throw(TimeoutError("webhook timeout")),
            record_transition=store.append_transition,
            already_delivered=lambda _: False,
            mark_delivered=lambda _: None,
            now=base_ts,
        )
        self.assertEqual(stats_dlq["dead_lettered"], 1)
        dlq_ev = store.current_events()[ev.outbox_id]
        self.assertEqual(dlq_ev.status, OutboxDeliveryStatus.DEAD_LETTER)

        requeue_dead_letter_event(
            event=dlq_ev,
            record_transition=store.append_transition,
            extra_attempts=2,
            now=base_ts + timedelta(minutes=1),
        )
        requeued_ev = store.current_events()[ev.outbox_id]
        self.assertEqual(requeued_ev.status, OutboxDeliveryStatus.PENDING)
        self.assertEqual(requeued_ev.max_attempts, 3)

        outbox_src = _read("apps/incidents/outbox.py")
        self.assertIn("Incident.objects.select_for_update().filter(", outbox_src)

    def test_organization_usage_grant_rules_audit_gate_and_otlp_field(self) -> None:
        usage_src = _read("apps/organizations/usage.py")
        ser_src = _read("apps/organizations/serializers.py")

        self.assertIn("ALLOWED_USAGE_WINDOW_DAYS: tuple[int, ...] = (7, 30, 90)", usage_src)
        self.assertIn("status=CollaborationAccessGrant.Status.ACTIVE", usage_src)
        self.assertIn("revoked_at__isnull=True", usage_src)
        self.assertIn("filter=Q(starts_at__lte=now, expires_at__gt=now)", usage_src)
        self.assertIn("filter=Q(expires_at__lte=now)", usage_src)
        self.assertIn('can_view_audit = has_permission(actor, "audit.view", organization)', usage_src)
        self.assertIn('"active_otlp_credentials": active_otlp_creds', usage_src)
        self.assertIn("active_otlp_credentials = serializers.IntegerField()", ser_src)
        # Never select/expose raw telemetry payload or user email fields inside usage aggregation.
        self.assertNotIn('"email"', usage_src)
        self.assertNotIn("raw_payload", usage_src)

    def test_migration_workflow_contract(self) -> None:
        wf_src = (REPO_ROOT / ".github/workflows/generate-django-migrations.yml").read_text(encoding="utf-8")
        py_ver = (BACKEND_DIR / ".python-version").read_text(encoding="utf-8").strip()
        base_req = (BACKEND_DIR / "requirements/base.txt").read_text(encoding="utf-8")
        self.assertEqual(py_ver, "3.12")
        self.assertIn("Django>=5.1,<5.2", base_req)
        self.assertIn("postgres:16-alpine", wf_src)
        self.assertIn("redis:7-alpine", wf_src)
        self.assertIn("python manage.py makemigrations --check --dry-run", wf_src)
        self.assertIn("logbridge_mig_fresh", wf_src)
        self.assertIn("logbridge_mig_upgrade", wf_src)
        self.assertIn("permissions:\n  contents: read", wf_src)
        self.assertNotIn("--fake", wf_src.replace("Never uses --fake", "").replace("never --fake", ""))


if __name__ == "__main__":
    unittest.main()
