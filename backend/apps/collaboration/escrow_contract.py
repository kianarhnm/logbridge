"""Provider-agnostic escrow settlement contract, webhook verifier & audit ledger.

This module implements the credential-independent domain contract required before
connecting a licensed Payment Service Provider (PSP) for live escrow settlement:

- Integer minor-unit monetary arithmetic (zero floating-point rounding drift)
- Fail-closed escrow state machine preventing unfunded/double-release and bogus refunds
- Constant-time HMAC-SHA256 webhook signature & replay-skew verification
- Strict raw-body JSON parsing bound to the HMAC-verified payload
- Thread-safe reference idempotent webhook processor keyed by ``(provider, event_id)``
- Append-only immutable audit trail without secret material
- Explicit PSP adapter Protocol (`EscrowProviderPort`)

NOTE: `LIVE_SETTLEMENT_ENABLED` is `False`. This module is a credential-independent
contract layer and NOT a production-ready payment integration. A future PostgreSQL
adapter MUST enforce row-level locking (`select_for_update()`), `transaction.atomic()`,
unique constraints on `(provider, event_id)`, and durable audit persistence.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import math
import re
import threading
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum
from typing import Protocol

LIVE_SETTLEMENT_ENABLED = False
DEFAULT_WEBHOOK_MAX_SKEW_SECONDS = 300
MAX_PLATFORM_FEE_BPS = 5000  # 50.00% hard ceiling

_CURRENCY_RE = re.compile(r"^[A-Z]{3}$")
_SIGNATURE_HEX_RE = re.compile(r"^[0-9a-f]{64}$")


class EscrowError(Exception):
    """Base error for escrow settlement contract failures."""


class EscrowValidationError(EscrowError):
    """Raised when monetary inputs, currencies, or event payloads are invalid."""


class EscrowStateError(EscrowError):
    """Raised when a requested escrow state transition is forbidden."""


class EscrowNotFoundError(EscrowError):
    """Raised when a webhook references an unknown escrow intent."""


class EscrowConflictError(EscrowError):
    """Raised when a duplicate webhook event_id carries a conflicting payload."""


class EscrowSignatureError(EscrowError):
    """Raised when a PSP webhook signature or timestamp fails verification."""


class EscrowState(StrEnum):
    """Canonical lifecycle states for an escrow-backed engagement."""

    DRAFT = "draft"
    PENDING_FUNDING = "pending_funding"
    FUNDED_HELD = "funded_held"
    RELEASE_PENDING = "release_pending"
    RELEASED = "released"
    REFUND_PENDING = "refund_pending"
    REFUNDED = "refunded"
    CANCELLED = "cancelled"
    DISPUTED = "disputed"


TERMINAL_STATES: frozenset[EscrowState] = frozenset(
    {EscrowState.RELEASED, EscrowState.REFUNDED, EscrowState.CANCELLED}
)

ALLOWED_TRANSITIONS: dict[EscrowState, frozenset[EscrowState]] = {
    EscrowState.DRAFT: frozenset({EscrowState.PENDING_FUNDING, EscrowState.CANCELLED}),
    EscrowState.PENDING_FUNDING: frozenset({EscrowState.FUNDED_HELD, EscrowState.CANCELLED}),
    EscrowState.FUNDED_HELD: frozenset(
        {EscrowState.RELEASE_PENDING, EscrowState.REFUND_PENDING, EscrowState.DISPUTED}
    ),
    EscrowState.RELEASE_PENDING: frozenset({EscrowState.RELEASED, EscrowState.DISPUTED}),
    EscrowState.REFUND_PENDING: frozenset({EscrowState.REFUNDED, EscrowState.DISPUTED}),
    EscrowState.DISPUTED: frozenset({EscrowState.RELEASE_PENDING, EscrowState.REFUND_PENDING}),
    EscrowState.RELEASED: frozenset(),
    EscrowState.REFUNDED: frozenset(),
    EscrowState.CANCELLED: frozenset(),
}


def _is_strict_int(value: object) -> bool:
    return type(value) is int


def _normalize_utc(value: datetime, *, field_name: str) -> datetime:
    if value.tzinfo is None:
        raise EscrowValidationError(f"{field_name} must include timezone information.")
    return value.astimezone(UTC)


@dataclass(frozen=True)
class EscrowAmount:
    """Exact minor-unit monetary breakdown (e.g., cents/rials) with no floats."""

    amount_minor: int
    currency: str
    platform_fee_bps: int = 1200  # Default 12.00% platform commission

    def __post_init__(self) -> None:
        if not _is_strict_int(self.amount_minor) or self.amount_minor <= 0:
            raise EscrowValidationError("amount_minor must be a strictly positive integer.")
        if not isinstance(self.currency, str) or not _CURRENCY_RE.fullmatch(self.currency):
            raise EscrowValidationError("currency must be an uppercase 3-letter ISO-4217 code.")
        if not _is_strict_int(self.platform_fee_bps) or not (
            0 <= self.platform_fee_bps <= MAX_PLATFORM_FEE_BPS
        ):
            raise EscrowValidationError(
                f"platform_fee_bps must be an integer between 0 and {MAX_PLATFORM_FEE_BPS}."
            )

    @property
    def platform_fee_minor(self) -> int:
        """Floor division avoids overcharging the expert by a fractional minor unit."""
        return (self.amount_minor * self.platform_fee_bps) // 10_000

    @property
    def expert_net_minor(self) -> int:
        """Guaranteed exact conservation: platform_fee_minor + expert_net_minor == amount_minor."""
        return self.amount_minor - self.platform_fee_minor


@dataclass(frozen=True)
class EscrowAuditEntry:
    """Immutable audit record emitted for every escrow lifecycle event."""

    action: str
    escrow_id: str
    outcome: str
    occurred_at: datetime
    provider: str = "default"
    event_id: str | None = None
    previous_state: EscrowState | None = None
    new_state: EscrowState | None = None
    reason: str = ""
    payload_sha256: str = ""


@dataclass(frozen=True)
class EscrowRecord:
    """Immutable state snapshot of an escrow-backed collaboration payment intent."""

    escrow_id: str
    organization_id: str
    proposal_id: str
    amount: EscrowAmount
    state: EscrowState
    provider: str = "default"
    provider_reference: str | None = None
    updated_at: datetime | None = None


@dataclass(frozen=True)
class EscrowWebhookEvent:
    """Normalized PSP webhook event parsed from HMAC-verified raw payload bytes."""

    event_id: str
    event_type: str
    escrow_id: str
    amount_minor: int
    currency: str
    occurred_at: datetime
    provider_reference: str | None = None


@dataclass(frozen=True)
class EscrowWebhookResult:
    """Result returned by idempotent webhook processing."""

    status: str  # "processed" | "duplicate"
    idempotent_replay: bool
    escrow: EscrowRecord
    audit_entry: EscrowAuditEntry


WEBHOOK_EVENT_TARGET_STATE: dict[str, EscrowState] = {
    "escrow.funding_initiated": EscrowState.PENDING_FUNDING,
    "escrow.funded": EscrowState.FUNDED_HELD,
    "escrow.release_initiated": EscrowState.RELEASE_PENDING,
    "escrow.released": EscrowState.RELEASED,
    "escrow.refund_initiated": EscrowState.REFUND_PENDING,
    "escrow.refunded": EscrowState.REFUNDED,
    "escrow.cancelled": EscrowState.CANCELLED,
    "escrow.disputed": EscrowState.DISPUTED,
}


class EscrowProviderPort(Protocol):
    """Port interface for future licensed PSP adapters (no fake gateway shipped)."""

    def create_escrow_intent(self, record: EscrowRecord, *, idempotency_key: str) -> str: ...

    def request_release(self, record: EscrowRecord, *, idempotency_key: str) -> str: ...

    def request_refund(self, record: EscrowRecord, *, idempotency_key: str) -> str: ...

    def fetch_settlement_status(self, provider_reference: str) -> EscrowState: ...


def validate_state_transition(current: EscrowState, target: EscrowState) -> None:
    """Fail closed on any disallowed or terminal-state escrow transition."""
    if current in TERMINAL_STATES:
        raise EscrowStateError(
            f"Escrow in terminal state '{current}' cannot transition to '{target}'."
        )
    if target not in ALLOWED_TRANSITIONS.get(current, frozenset()):
        raise EscrowStateError(f"Disallowed escrow transition from '{current}' to '{target}'.")


def compute_psp_webhook_signature(
    *,
    signing_secret: str,
    timestamp_header: str,
    raw_body: bytes,
) -> str:
    """Compute ``sha256=<hex>`` over ``<timestamp>.<raw_body>``."""
    signed_payload = timestamp_header.strip().encode("utf-8") + b"." + raw_body
    digest = hmac.new(
        signing_secret.encode("utf-8"),
        signed_payload,
        hashlib.sha256,
    ).hexdigest()
    return f"sha256={digest}"


def _parse_utc_timestamp(raw_value: str) -> datetime:
    cleaned = raw_value.strip()
    if not cleaned:
        raise EscrowSignatureError("Missing webhook timestamp header.")
    try:
        numeric = float(cleaned)
    except ValueError:
        try:
            parsed = datetime.fromisoformat(cleaned.replace("Z", "+00:00"))
        except ValueError as exc:
            raise EscrowSignatureError("Invalid webhook timestamp format.") from exc
        if parsed.tzinfo is None:
            raise EscrowSignatureError("Webhook timestamp must include timezone offset.") from None
        return parsed.astimezone(UTC)
    if not math.isfinite(numeric):
        raise EscrowSignatureError("Invalid numeric webhook timestamp.")
    try:
        return datetime.fromtimestamp(numeric, tz=UTC)
    except (OverflowError, OSError, ValueError) as exc:
        raise EscrowSignatureError("Webhook timestamp out of valid range.") from exc


def verify_psp_webhook_signature(
    *,
    signing_secret: str,
    timestamp_header: str,
    signature_header: str,
    raw_body: bytes,
    now: datetime | None = None,
    max_skew_seconds: int = DEFAULT_WEBHOOK_MAX_SKEW_SECONDS,
) -> tuple[bool, str]:
    """Verify replay window and constant-time HMAC-SHA256 webhook signature."""
    if not _is_strict_int(max_skew_seconds) or max_skew_seconds < 0:
        raise EscrowValidationError("max_skew_seconds must be a non-negative integer.")
    if not signing_secret:
        return False, "missing_signing_secret"
    ts_clean = (timestamp_header or "").strip()
    sig_clean = (signature_header or "").strip()
    if not ts_clean or not sig_clean:
        return False, "missing_signature_headers"
    if not sig_clean.lower().startswith("sha256="):
        return False, "invalid_signature_format"
    provided_hex = sig_clean[7:].strip().lower()
    if not _SIGNATURE_HEX_RE.fullmatch(provided_hex):
        return False, "invalid_signature_format"

    try:
        ts_dt = _parse_utc_timestamp(ts_clean)
    except EscrowSignatureError:
        return False, "invalid_timestamp"

    ref_now = _normalize_utc(now or datetime.now(UTC), field_name="now")
    if abs((ref_now - ts_dt).total_seconds()) > max_skew_seconds:
        return False, "timestamp_out_of_window"

    expected = compute_psp_webhook_signature(
        signing_secret=signing_secret,
        timestamp_header=ts_clean,
        raw_body=raw_body,
    )
    if not hmac.compare_digest(f"sha256={provided_hex}", expected):
        return False, "signature_mismatch"
    return True, "ok"


def parse_webhook_event(raw_body: bytes, *, occurred_at: datetime) -> EscrowWebhookEvent:
    """Strictly parse a signed JSON webhook payload into an ``EscrowWebhookEvent``."""
    ts = _normalize_utc(occurred_at, field_name="occurred_at")
    try:
        payload = json.loads(raw_body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise EscrowValidationError("Webhook body must be valid UTF-8 JSON.") from exc
    if not isinstance(payload, dict):
        raise EscrowValidationError("Webhook JSON payload must be an object.")

    def _req_str(key: str) -> str:
        val = payload.get(key)
        if not isinstance(val, str) or not val.strip():
            raise EscrowValidationError(f"Webhook field '{key}' must be a non-empty string.")
        return val.strip()

    event_id = _req_str("event_id")
    event_type = _req_str("event_type")
    escrow_id = _req_str("escrow_id")
    currency = _req_str("currency")
    if not _CURRENCY_RE.fullmatch(currency):
        raise EscrowValidationError("Webhook currency must be a 3-letter uppercase ISO-4217 code.")

    amount_minor = payload.get("amount_minor")
    if not _is_strict_int(amount_minor) or amount_minor <= 0:
        raise EscrowValidationError("Webhook 'amount_minor' must be a strictly positive integer.")

    raw_ref = payload.get("provider_reference")
    if raw_ref is not None and not isinstance(raw_ref, str):
        raise EscrowValidationError("Webhook 'provider_reference' must be a string or null.")
    provider_reference = raw_ref.strip() or None if isinstance(raw_ref, str) else None

    return EscrowWebhookEvent(
        event_id=event_id,
        event_type=event_type,
        escrow_id=escrow_id,
        amount_minor=amount_minor,
        currency=currency,
        occurred_at=ts,
        provider_reference=provider_reference,
    )


def compute_payload_sha256(raw_body: bytes) -> str:
    """Return canonical lowercase SHA-256 hex digest of raw webhook payload bytes."""
    return hashlib.sha256(raw_body).hexdigest()


class EscrowLedgerProcessor:
    """Thread-safe reference idempotent processor for escrow state & webhook events.

    Production PostgreSQL adapters MUST replace this in-memory store with
    ``transaction.atomic()`` + ``select_for_update()`` on the escrow row, a database
    unique constraint on ``(provider, event_id)``, and append-only audit persistence.
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._records: dict[str, EscrowRecord] = {}
        # (provider, event_id) -> (escrow_id, payload_sha256)
        self._seen_events: dict[tuple[str, str], tuple[str, str]] = {}
        self._audit_log: list[EscrowAuditEntry] = []

    @property
    def audit_log(self) -> tuple[EscrowAuditEntry, ...]:
        with self._lock:
            return tuple(self._audit_log)

    def get_record(self, escrow_id: str) -> EscrowRecord:
        with self._lock:
            record = self._records.get(escrow_id)
            if record is None:
                raise EscrowNotFoundError(f"Unknown escrow_id '{escrow_id}'.")
            return record

    def register_escrow(
        self,
        *,
        escrow_id: str,
        organization_id: str,
        proposal_id: str,
        amount: EscrowAmount,
        provider: str = "default",
        now: datetime | None = None,
    ) -> EscrowRecord:
        if (
            not escrow_id.strip()
            or not organization_id.strip()
            or not proposal_id.strip()
            or not provider.strip()
        ):
            raise EscrowValidationError(
                "escrow_id, organization_id, proposal_id, and provider are required."
            )
        ts = _normalize_utc(now or datetime.now(UTC), field_name="now")
        with self._lock:
            if escrow_id in self._records:
                raise EscrowConflictError(f"Escrow '{escrow_id}' already exists.")
            record = EscrowRecord(
                escrow_id=escrow_id,
                organization_id=organization_id,
                proposal_id=proposal_id,
                amount=amount,
                state=EscrowState.DRAFT,
                provider=provider.strip(),
                updated_at=ts,
            )
            self._records[escrow_id] = record
            self._audit_log.append(
                EscrowAuditEntry(
                    action="escrow.created",
                    escrow_id=escrow_id,
                    provider=record.provider,
                    outcome="allowed",
                    occurred_at=ts,
                    new_state=EscrowState.DRAFT,
                )
            )
            return record

    def _events_match(self, parsed: EscrowWebhookEvent, supplied: EscrowWebhookEvent) -> bool:
        return (
            parsed.event_id == supplied.event_id
            and parsed.event_type == supplied.event_type
            and parsed.escrow_id == supplied.escrow_id
            and _is_strict_int(supplied.amount_minor)
            and parsed.amount_minor == supplied.amount_minor
            and parsed.currency == supplied.currency
            and parsed.provider_reference == supplied.provider_reference
        )

    def process_signed_webhook(
        self,
        *,
        signing_secret: str,
        timestamp_header: str,
        signature_header: str,
        raw_body: bytes,
        event: EscrowWebhookEvent | None = None,
        provider: str = "default",
        now: datetime | None = None,
        max_skew_seconds: int = DEFAULT_WEBHOOK_MAX_SKEW_SECONDS,
    ) -> EscrowWebhookResult:
        provider_key = (provider or "").strip()
        if not provider_key:
            raise EscrowValidationError("provider must be a non-empty string.")
        ts = _normalize_utc(now or datetime.now(UTC), field_name="now")
        digest = compute_payload_sha256(raw_body)

        is_valid, reason = verify_psp_webhook_signature(
            signing_secret=signing_secret,
            timestamp_header=timestamp_header,
            signature_header=signature_header,
            raw_body=raw_body,
            now=ts,
            max_skew_seconds=max_skew_seconds,
        )
        if not is_valid:
            with self._lock:
                self._audit_log.append(
                    EscrowAuditEntry(
                        action="escrow.webhook_rejected",
                        escrow_id=event.escrow_id if event is not None else "",
                        provider=provider_key,
                        event_id=event.event_id if event is not None else None,
                        outcome="denied",
                        occurred_at=ts,
                        reason=reason,
                        payload_sha256=digest,
                    )
                )
            raise EscrowSignatureError(f"Webhook signature verification failed: {reason}.")

        # Always derive semantic fields from the HMAC-verified raw_body bytes.
        try:
            parsed_event = parse_webhook_event(raw_body, occurred_at=ts)
        except EscrowValidationError:
            with self._lock:
                self._audit_log.append(
                    EscrowAuditEntry(
                        action="escrow.webhook_rejected",
                        escrow_id=event.escrow_id if event is not None else "",
                        provider=provider_key,
                        event_id=event.event_id if event is not None else None,
                        outcome="denied",
                        occurred_at=ts,
                        reason="invalid_payload",
                        payload_sha256=digest,
                    )
                )
            raise

        if event is not None and not self._events_match(parsed_event, event):
            with self._lock:
                self._audit_log.append(
                    EscrowAuditEntry(
                        action="escrow.webhook_rejected",
                        escrow_id=parsed_event.escrow_id,
                        provider=provider_key,
                        event_id=parsed_event.event_id,
                        outcome="denied",
                        occurred_at=ts,
                        reason="payload_event_mismatch",
                        payload_sha256=digest,
                    )
                )
            raise EscrowValidationError(
                "Supplied event object does not match HMAC-verified raw_body payload."
            )

        with self._lock:
            record = self._records.get(parsed_event.escrow_id)
            if record is None:
                raise EscrowNotFoundError(f"Unknown escrow_id '{parsed_event.escrow_id}'.")

            if record.provider != provider_key:
                self._audit_log.append(
                    EscrowAuditEntry(
                        action="escrow.webhook_rejected",
                        escrow_id=record.escrow_id,
                        provider=provider_key,
                        event_id=parsed_event.event_id,
                        outcome="denied",
                        occurred_at=ts,
                        previous_state=record.state,
                        reason="provider_mismatch",
                        payload_sha256=digest,
                    )
                )
                raise EscrowValidationError("Webhook provider does not match escrow provider.")

            # Idempotent replay / conflict detection keyed by (provider, event_id)
            dedup_key = (provider_key, parsed_event.event_id)
            seen = self._seen_events.get(dedup_key)
            if seen is not None:
                seen_escrow_id, seen_digest = seen
                if seen_escrow_id != parsed_event.escrow_id or seen_digest != digest:
                    entry = EscrowAuditEntry(
                        action="escrow.webhook_conflict",
                        escrow_id=parsed_event.escrow_id,
                        provider=provider_key,
                        event_id=parsed_event.event_id,
                        outcome="denied",
                        occurred_at=ts,
                        previous_state=record.state,
                        new_state=record.state,
                        reason="idempotency_conflict",
                        payload_sha256=digest,
                    )
                    self._audit_log.append(entry)
                    raise EscrowConflictError("Webhook event_id reused with conflicting payload.")
                entry = EscrowAuditEntry(
                    action="escrow.webhook_duplicate",
                    escrow_id=parsed_event.escrow_id,
                    provider=provider_key,
                    event_id=parsed_event.event_id,
                    outcome="allowed",
                    occurred_at=ts,
                    previous_state=record.state,
                    new_state=record.state,
                    reason="idempotent_replay",
                    payload_sha256=digest,
                )
                self._audit_log.append(entry)
                return EscrowWebhookResult(
                    status="duplicate",
                    idempotent_replay=True,
                    escrow=record,
                    audit_entry=entry,
                )

            # Verify monetary integrity (prevent underpayment / currency swap / bool coercion)
            if (
                not _is_strict_int(parsed_event.amount_minor)
                or parsed_event.amount_minor != record.amount.amount_minor
                or parsed_event.currency != record.amount.currency
            ):
                self._audit_log.append(
                    EscrowAuditEntry(
                        action="escrow.webhook_rejected",
                        escrow_id=parsed_event.escrow_id,
                        provider=provider_key,
                        event_id=parsed_event.event_id,
                        outcome="denied",
                        occurred_at=ts,
                        previous_state=record.state,
                        reason="amount_or_currency_mismatch",
                        payload_sha256=digest,
                    )
                )
                raise EscrowValidationError(
                    "Webhook amount or currency does not match escrow record."
                )

            target_state = WEBHOOK_EVENT_TARGET_STATE.get(parsed_event.event_type)
            if target_state is None:
                self._audit_log.append(
                    EscrowAuditEntry(
                        action="escrow.webhook_rejected",
                        escrow_id=parsed_event.escrow_id,
                        provider=provider_key,
                        event_id=parsed_event.event_id,
                        outcome="denied",
                        occurred_at=ts,
                        previous_state=record.state,
                        reason="unsupported_event_type",
                        payload_sha256=digest,
                    )
                )
                raise EscrowValidationError(
                    f"Unsupported escrow webhook event '{parsed_event.event_type}'."
                )

            try:
                validate_state_transition(record.state, target_state)
            except EscrowStateError:
                self._audit_log.append(
                    EscrowAuditEntry(
                        action="escrow.webhook_rejected",
                        escrow_id=parsed_event.escrow_id,
                        provider=provider_key,
                        event_id=parsed_event.event_id,
                        outcome="denied",
                        occurred_at=ts,
                        previous_state=record.state,
                        reason="invalid_state_transition",
                        payload_sha256=digest,
                    )
                )
                raise

            # Commit state update + idempotency key + audit entry atomically under lock
            updated = EscrowRecord(
                escrow_id=record.escrow_id,
                organization_id=record.organization_id,
                proposal_id=record.proposal_id,
                amount=record.amount,
                state=target_state,
                provider=record.provider,
                provider_reference=parsed_event.provider_reference or record.provider_reference,
                updated_at=ts,
            )
            self._records[record.escrow_id] = updated
            self._seen_events[dedup_key] = (record.escrow_id, digest)
            entry = EscrowAuditEntry(
                action="escrow.transitioned",
                escrow_id=record.escrow_id,
                provider=provider_key,
                event_id=parsed_event.event_id,
                outcome="allowed",
                occurred_at=ts,
                previous_state=record.state,
                new_state=target_state,
                reason=parsed_event.event_type,
                payload_sha256=digest,
            )
            self._audit_log.append(entry)
            return EscrowWebhookResult(
                status="processed",
                idempotent_replay=False,
                escrow=updated,
                audit_entry=entry,
            )
