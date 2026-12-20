"""Unit tests for the provider-agnostic escrow settlement & webhook contract.

Compatible with both ``python3 -m unittest`` (no Django required) and ``pytest``.
"""

from __future__ import annotations

import json
import unittest
from concurrent.futures import ThreadPoolExecutor
from dataclasses import FrozenInstanceError
from datetime import UTC, datetime, timedelta

from apps.collaboration.escrow_contract import (
    LIVE_SETTLEMENT_ENABLED,
    EscrowAmount,
    EscrowConflictError,
    EscrowLedgerProcessor,
    EscrowSignatureError,
    EscrowState,
    EscrowStateError,
    EscrowValidationError,
    EscrowWebhookEvent,
    compute_psp_webhook_signature,
    parse_webhook_event,
    validate_state_transition,
    verify_psp_webhook_signature,
)


def _signed_event(
    *,
    secret: str,
    event_id: str,
    event_type: str,
    escrow_id: str = "esc-100",
    amount_minor: int = 10_005,
    currency: str = "USD",
    now: datetime,
    ts_header: str | None = None,
    provider_reference: str | None = "psp_ref_123",
) -> tuple[str, str, bytes, EscrowWebhookEvent]:
    payload = {
        "event_id": event_id,
        "event_type": event_type,
        "escrow_id": escrow_id,
        "amount_minor": amount_minor,
        "currency": currency,
        "provider_reference": provider_reference,
    }
    raw_body = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    timestamp_header = ts_header if ts_header is not None else str(int(now.timestamp()))
    signature_header = compute_psp_webhook_signature(
        signing_secret=secret,
        timestamp_header=timestamp_header,
        raw_body=raw_body,
    )
    event = EscrowWebhookEvent(
        event_id=event_id,
        event_type=event_type,
        escrow_id=escrow_id,
        amount_minor=amount_minor,
        currency=currency,
        occurred_at=now,
        provider_reference=provider_reference,
    )
    return timestamp_header, signature_header, raw_body, event


class EscrowContractTests(unittest.TestCase):
    def setUp(self) -> None:
        self.now = datetime(2026, 12, 20, 12, 0, 0, tzinfo=UTC)
        self.secret = "unit-test-hmac-secret-do-not-use-in-prod"
        self.amount = EscrowAmount(amount_minor=10_005, currency="USD", platform_fee_bps=1200)
        self.processor = EscrowLedgerProcessor()
        self.processor.register_escrow(
            escrow_id="esc-100",
            organization_id="org-1",
            proposal_id="prop-1",
            amount=self.amount,
            provider="psp_alpha",
            now=self.now,
        )

    def test_live_settlement_flag_is_explicitly_false(self) -> None:
        self.assertFalse(LIVE_SETTLEMENT_ENABLED)

    def test_exact_integer_minor_unit_split_and_validation(self) -> None:
        # 10005 * 1200 // 10000 == 1200, expert gets remainder 8805
        self.assertEqual(self.amount.platform_fee_minor, 1200)
        self.assertEqual(self.amount.expert_net_minor, 8805)
        self.assertEqual(
            self.amount.platform_fee_minor + self.amount.expert_net_minor,
            self.amount.amount_minor,
        )
        # Edge case: tiny amount (1 minor unit) with max fee 50%
        tiny = EscrowAmount(amount_minor=1, currency="IRR", platform_fee_bps=5000)
        self.assertEqual(tiny.platform_fee_minor, 0)
        self.assertEqual(tiny.expert_net_minor, 1)
        for bad_kwargs in (
            {"amount_minor": 0, "currency": "USD"},
            {"amount_minor": -5, "currency": "USD"},
            {"amount_minor": True, "currency": "USD"},
            {"amount_minor": 1.5, "currency": "USD"},
            {"amount_minor": 100, "currency": "usd"},
            {"amount_minor": 100, "currency": "USD", "platform_fee_bps": 5001},
            {"amount_minor": 100, "currency": "USD", "platform_fee_bps": -1},
            {"amount_minor": 100, "currency": "USD", "platform_fee_bps": True},
        ):
            with self.assertRaises(EscrowValidationError):
                EscrowAmount(**bad_kwargs)  # type: ignore[arg-type]

    def test_only_release_pending_can_transition_to_released_and_unfunded_cannot_refund(
        self,
    ) -> None:
        for state in EscrowState:
            if state is EscrowState.RELEASE_PENDING:
                validate_state_transition(state, EscrowState.RELEASED)
            else:
                with self.assertRaises(EscrowStateError):
                    validate_state_transition(state, EscrowState.RELEASED)

        # Unfunded intents may cancel, never falsely transition to REFUNDED.
        validate_state_transition(EscrowState.DRAFT, EscrowState.CANCELLED)
        validate_state_transition(EscrowState.PENDING_FUNDING, EscrowState.CANCELLED)
        with self.assertRaises(EscrowStateError):
            validate_state_transition(EscrowState.PENDING_FUNDING, EscrowState.REFUNDED)
        with self.assertRaises(EscrowStateError):
            validate_state_transition(EscrowState.CANCELLED, EscrowState.FUNDED_HELD)

    def test_webhook_signature_replay_window_and_timestamp_validation(self) -> None:
        ts, sig, body, _ = _signed_event(
            secret=self.secret,
            event_id="evt-sig-1",
            event_type="escrow.funding_initiated",
            now=self.now,
        )
        self.assertEqual(
            verify_psp_webhook_signature(
                signing_secret=self.secret,
                timestamp_header=ts,
                signature_header=sig,
                raw_body=body,
                now=self.now,
            ),
            (True, "ok"),
        )
        self.assertEqual(
            verify_psp_webhook_signature(
                signing_secret="wrong-secret",
                timestamp_header=ts,
                signature_header=sig,
                raw_body=body,
                now=self.now,
            ),
            (False, "signature_mismatch"),
        )
        self.assertEqual(
            verify_psp_webhook_signature(
                signing_secret=self.secret,
                timestamp_header=ts,
                signature_header="md5=deadbeef",
                raw_body=body,
                now=self.now,
            ),
            (False, "invalid_signature_format"),
        )
        self.assertEqual(
            verify_psp_webhook_signature(
                signing_secret=self.secret,
                timestamp_header=ts,
                signature_header=sig,
                raw_body=body,
                now=self.now + timedelta(seconds=301),
            ),
            (False, "timestamp_out_of_window"),
        )
        self.assertEqual(
            verify_psp_webhook_signature(
                signing_secret=self.secret,
                timestamp_header="nan",
                signature_header=sig,
                raw_body=body,
                now=self.now,
            ),
            (False, "invalid_timestamp"),
        )
        self.assertEqual(
            verify_psp_webhook_signature(
                signing_secret=self.secret,
                timestamp_header="2026-12-20T12:00:00",
                signature_header=sig,
                raw_body=body,
                now=self.now,
            ),
            (False, "invalid_timestamp"),
        )
        with self.assertRaises(EscrowValidationError):
            verify_psp_webhook_signature(
                signing_secret=self.secret,
                timestamp_header=ts,
                signature_header=sig,
                raw_body=body,
                now=self.now,
                max_skew_seconds=-1,
            )

    def test_hmac_binding_rejects_mismatched_caller_event_and_bool_amount_bypass(self) -> None:
        ts, sig, body, _ = _signed_event(
            secret=self.secret,
            event_id="evt-bind-1",
            event_type="escrow.funding_initiated",
            now=self.now,
        )
        spoofed = EscrowWebhookEvent(
            event_id="evt-bind-1",
            event_type="escrow.released",
            escrow_id="esc-100",
            amount_minor=10_005,
            currency="USD",
            occurred_at=self.now,
            provider_reference="psp_ref_123",
        )
        with self.assertRaises(EscrowValidationError):
            self.processor.process_signed_webhook(
                signing_secret=self.secret,
                timestamp_header=ts,
                signature_header=sig,
                raw_body=body,
                event=spoofed,
                provider="psp_alpha",
                now=self.now,
            )
        self.assertEqual(self.processor.get_record("esc-100").state, EscrowState.DRAFT)

        # Boolean True in JSON must never match integer amount_minor=1.
        bool_body = json.dumps(
            {
                "event_id": "evt-bool",
                "event_type": "escrow.funding_initiated",
                "escrow_id": "esc-one",
                "amount_minor": True,
                "currency": "USD",
            }
        ).encode("utf-8")
        with self.assertRaises(EscrowValidationError):
            parse_webhook_event(bool_body, occurred_at=self.now)

    def test_concurrent_duplicate_webhook_delivery_is_idempotent(self) -> None:
        ts, sig, body, _ = _signed_event(
            secret=self.secret,
            event_id="evt-conc-1",
            event_type="escrow.funding_initiated",
            now=self.now,
        )

        def _deliver(_: int) -> str:
            res = self.processor.process_signed_webhook(
                signing_secret=self.secret,
                timestamp_header=ts,
                signature_header=sig,
                raw_body=body,
                provider="psp_alpha",
                now=self.now,
            )
            return res.status

        with ThreadPoolExecutor(max_workers=6) as pool:
            statuses = sorted(pool.map(_deliver, range(6)))

        self.assertEqual(statuses, ["duplicate"] * 5 + ["processed"])
        self.assertEqual(self.processor.get_record("esc-100").state, EscrowState.PENDING_FUNDING)

    def test_full_release_lifecycle_replay_conflict_provider_isolation_and_audit_immutability(
        self,
    ) -> None:
        steps = [
            ("evt-1", "escrow.funding_initiated", EscrowState.PENDING_FUNDING),
            ("evt-2", "escrow.funded", EscrowState.FUNDED_HELD),
            ("evt-3", "escrow.release_initiated", EscrowState.RELEASE_PENDING),
            ("evt-4", "escrow.released", EscrowState.RELEASED),
        ]
        for event_id, event_type, expected_state in steps:
            ts, sig, body, _ = _signed_event(
                secret=self.secret,
                event_id=event_id,
                event_type=event_type,
                now=self.now,
            )
            res = self.processor.process_signed_webhook(
                signing_secret=self.secret,
                timestamp_header=ts,
                signature_header=sig,
                raw_body=body,
                provider="psp_alpha",
                now=self.now,
            )
            self.assertEqual(res.status, "processed")
            self.assertFalse(res.idempotent_replay)
            self.assertEqual(res.escrow.state, expected_state)

        # Wrong provider rejected even with valid signature.
        ts_p, sig_p, body_p, _ = _signed_event(
            secret=self.secret,
            event_id="evt-wrong-provider",
            event_type="escrow.refunded",
            now=self.now,
        )
        with self.assertRaises(EscrowValidationError):
            self.processor.process_signed_webhook(
                signing_secret=self.secret,
                timestamp_header=ts_p,
                signature_header=sig_p,
                raw_body=body_p,
                provider="psp_beta",
                now=self.now,
            )

        # Duplicate replay of final event returns idempotent_replay=True with no state change.
        ts, sig, body, _ = _signed_event(
            secret=self.secret,
            event_id="evt-4",
            event_type="escrow.released",
            now=self.now,
        )
        dup = self.processor.process_signed_webhook(
            signing_secret=self.secret,
            timestamp_header=ts,
            signature_header=sig,
            raw_body=body,
            provider="psp_alpha",
            now=self.now,
        )
        self.assertEqual(dup.status, "duplicate")
        self.assertTrue(dup.idempotent_replay)
        self.assertEqual(dup.escrow.state, EscrowState.RELEASED)

        # Conflicting replay with same event_id raises EscrowConflictError and keeps audit entry.
        ts_c, sig_c, body_c, _ = _signed_event(
            secret=self.secret,
            event_id="evt-4",
            event_type="escrow.refunded",
            now=self.now,
        )
        with self.assertRaises(EscrowConflictError):
            self.processor.process_signed_webhook(
                signing_secret=self.secret,
                timestamp_header=ts_c,
                signature_header=sig_c,
                raw_body=body_c,
                provider="psp_alpha",
                now=self.now,
            )

        # Ensure audit records are immutable snapshots and never leak signing secret.
        log = self.processor.audit_log
        self.assertIsInstance(log, tuple)
        with self.assertRaises(FrozenInstanceError):
            log[0].outcome = "tampered"  # type: ignore[misc]
        actions = [e.action for e in log]
        self.assertIn("escrow.created", actions)
        self.assertEqual(actions.count("escrow.transitioned"), 4)
        self.assertIn("escrow.webhook_duplicate", actions)
        self.assertIn("escrow.webhook_conflict", actions)
        self.assertNotIn(self.secret, str(log))

    def test_tampered_signature_amount_mismatch_and_dispute_refund(self) -> None:
        ts, sig, body, event = _signed_event(
            secret=self.secret,
            event_id="evt-bad-sig",
            event_type="escrow.funding_initiated",
            now=self.now,
        )
        with self.assertRaises(EscrowSignatureError):
            self.processor.process_signed_webhook(
                signing_secret=self.secret,
                timestamp_header=ts,
                signature_header=sig,
                raw_body=body + b" ",
                event=event,
                provider="psp_alpha",
                now=self.now,
            )

        # Move to funded_held, then test underpayment rejection and dispute->refund path.
        for eid, etype in (
            ("evt-f1", "escrow.funding_initiated"),
            ("evt-f2", "escrow.funded"),
        ):
            t, s, b, _ = _signed_event(
                secret=self.secret,
                event_id=eid,
                event_type=etype,
                now=self.now,
            )
            self.processor.process_signed_webhook(
                signing_secret=self.secret,
                timestamp_header=t,
                signature_header=s,
                raw_body=b,
                provider="psp_alpha",
                now=self.now,
            )

        t_m, s_m, b_m, _ = _signed_event(
            secret=self.secret,
            event_id="evt-underpay",
            event_type="escrow.release_initiated",
            amount_minor=1,
            now=self.now,
        )
        with self.assertRaises(EscrowValidationError):
            self.processor.process_signed_webhook(
                signing_secret=self.secret,
                timestamp_header=t_m,
                signature_header=s_m,
                raw_body=b_m,
                provider="psp_alpha",
                now=self.now,
            )
        self.assertEqual(self.processor.get_record("esc-100").state, EscrowState.FUNDED_HELD)

        for eid, etype, expected in (
            ("evt-d1", "escrow.disputed", EscrowState.DISPUTED),
            ("evt-r1", "escrow.refund_initiated", EscrowState.REFUND_PENDING),
            ("evt-r2", "escrow.refunded", EscrowState.REFUNDED),
        ):
            t, s, b, _ = _signed_event(
                secret=self.secret,
                event_id=eid,
                event_type=etype,
                now=self.now,
            )
            res = self.processor.process_signed_webhook(
                signing_secret=self.secret,
                timestamp_header=t,
                signature_header=s,
                raw_body=b,
                provider="psp_alpha",
                now=self.now,
            )
            self.assertEqual(res.escrow.state, expected)

        reasons = [e.reason for e in self.processor.audit_log if e.outcome == "denied"]
        self.assertIn("signature_mismatch", reasons)
        self.assertIn("amount_or_currency_mismatch", reasons)


if __name__ == "__main__":
    unittest.main()
