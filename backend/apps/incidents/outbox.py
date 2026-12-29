"""Transactional Outbox engine with strict idempotency, retry backoff, dead-lettering, and auditability.

Design invariants:
- Introduces ZERO new database models or unapplied migrations: the Django adapter
  reuses the existing append-only `IncidentTimelineEvent` table (`event_type=NOTE_ADDED`)
  with structured `metadata.event_kind` lifecycle transitions:
    * `outbox_enqueued`
    * `outbox_delivered`
    * `outbox_failed`
    * `outbox_dead_letter`
    * `outbox_requeued`
- Atomicity: `enqueue_incident_outbox_event` runs inside the caller's `transaction.atomic()`.
  If the Incident transaction rolls back, neither the Incident mutation nor the Outbox
  event is persisted.
- Idempotency: duplicate `idempotency_key` values never enqueue duplicate events and
  already-delivered events are never delivered twice by retries.
- Observability & Recovery: delivery attempts, `last_error`, exponential backoff
  `next_retry_at`, and `dead_letter` states are reconstructed deterministically from
  append-only events and can be safely requeued by an operator.
- No Celery, Kafka, Redis queue, or microservices required.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from typing import Any


INTERNAL_OUTBOX_EVENT_KINDS: tuple[str, ...] = (
    "outbox_enqueued",
    "outbox_delivered",
    "outbox_failed",
    "outbox_dead_letter",
    "outbox_requeued",
)


class OutboxDeliveryStatus(StrEnum):
    PENDING = "pending"
    DELIVERED = "delivered"
    FAILED = "failed"
    DEAD_LETTER = "dead_letter"


@dataclass(frozen=True, slots=True)
class OutboxEvent:
    outbox_id: str
    organization_id: str
    incident_id: str
    event_type: str
    idempotency_key: str
    payload: dict[str, Any] = field(default_factory=dict)
    status: OutboxDeliveryStatus = OutboxDeliveryStatus.PENDING
    attempts: int = 0
    max_attempts: int = 5
    last_error: str = ""
    next_retry_at: datetime | None = None
    created_at: datetime = field(default_factory=lambda: datetime.now(tz=UTC))
    updated_at: datetime = field(default_factory=lambda: datetime.now(tz=UTC))
    delivered_at: datetime | None = None
    audit_trail: tuple[dict[str, Any], ...] = ()

    @property
    def consumer_idempotency_key(self) -> str:
        """Tenant-scoped key consumers must deduplicate on for at-least-once delivery safety."""
        return f"{self.organization_id}:{self.idempotency_key}"


def compute_retry_backoff(attempts: int, *, base_seconds: int = 30, max_seconds: int = 3600) -> timedelta:
    """Compute bounded exponential retry backoff after a failed delivery attempt."""
    exponent = max(0, min(attempts - 1, 10))
    delay = min(base_seconds * (2**exponent), max_seconds)
    return timedelta(seconds=delay)


def fold_outbox_state(transitions: list[dict[str, Any]]) -> dict[str, OutboxEvent]:
    """Deterministically reconstruct current OutboxEvent state from append-only transitions."""
    events: dict[str, OutboxEvent] = {}
    for entry in transitions:
        kind = str(entry.get("event_kind") or "")
        outbox_id = str(entry.get("outbox_id") or "")
        if not outbox_id:
            continue
        ts_raw = entry.get("occurred_at")
        ts = ts_raw if isinstance(ts_raw, datetime) else datetime.now(tz=UTC)
        if ts.tzinfo is None:
            ts = ts.replace(tzinfo=UTC)

        if kind == "outbox_enqueued":
            if outbox_id in events:
                continue
            events[outbox_id] = OutboxEvent(
                outbox_id=outbox_id,
                organization_id=str(entry.get("organization_id") or ""),
                incident_id=str(entry.get("incident_id") or ""),
                event_type=str(entry.get("outbox_event_type") or ""),
                idempotency_key=str(entry.get("idempotency_key") or ""),
                payload=dict(entry.get("payload") or {}),
                status=OutboxDeliveryStatus.PENDING,
                attempts=0,
                max_attempts=max(1, int(entry.get("max_attempts") or 5)),
                last_error="",
                next_retry_at=None,
                created_at=ts,
                updated_at=ts,
                audit_trail=({"event_kind": kind, "occurred_at": ts.isoformat()},),
            )
            continue

        current = events.get(outbox_id)
        if current is None:
            continue

        trail = (*current.audit_trail, {"event_kind": kind, "occurred_at": ts.isoformat(), "error": str(entry.get("last_error") or "")[:300]})
        if kind == "outbox_delivered":
            events[outbox_id] = OutboxEvent(
                outbox_id=current.outbox_id,
                organization_id=current.organization_id,
                incident_id=current.incident_id,
                event_type=current.event_type,
                idempotency_key=current.idempotency_key,
                payload=current.payload,
                status=OutboxDeliveryStatus.DELIVERED,
                attempts=max(current.attempts, int(entry.get("attempts") or current.attempts + 1)),
                max_attempts=current.max_attempts,
                last_error="",
                next_retry_at=None,
                created_at=current.created_at,
                updated_at=ts,
                delivered_at=ts,
                audit_trail=trail,
            )
        elif kind == "outbox_failed":
            attempts = max(current.attempts + 1, int(entry.get("attempts") or current.attempts + 1))
            next_retry_raw = entry.get("next_retry_at")
            next_retry = (
                next_retry_raw
                if isinstance(next_retry_raw, datetime)
                else ts + compute_retry_backoff(attempts)
            )
            events[outbox_id] = OutboxEvent(
                outbox_id=current.outbox_id,
                organization_id=current.organization_id,
                incident_id=current.incident_id,
                event_type=current.event_type,
                idempotency_key=current.idempotency_key,
                payload=current.payload,
                status=OutboxDeliveryStatus.FAILED,
                attempts=attempts,
                max_attempts=current.max_attempts,
                last_error=str(entry.get("last_error") or "")[:500],
                next_retry_at=next_retry,
                created_at=current.created_at,
                updated_at=ts,
                delivered_at=None,
                audit_trail=trail,
            )
        elif kind == "outbox_dead_letter":
            attempts = max(current.attempts + 1, int(entry.get("attempts") or current.attempts + 1))
            events[outbox_id] = OutboxEvent(
                outbox_id=current.outbox_id,
                organization_id=current.organization_id,
                incident_id=current.incident_id,
                event_type=current.event_type,
                idempotency_key=current.idempotency_key,
                payload=current.payload,
                status=OutboxDeliveryStatus.DEAD_LETTER,
                attempts=attempts,
                max_attempts=current.max_attempts,
                last_error=str(entry.get("last_error") or "")[:500],
                next_retry_at=None,
                created_at=current.created_at,
                updated_at=ts,
                delivered_at=None,
                audit_trail=trail,
            )
        elif kind == "outbox_requeued":
            events[outbox_id] = OutboxEvent(
                outbox_id=current.outbox_id,
                organization_id=current.organization_id,
                incident_id=current.incident_id,
                event_type=current.event_type,
                idempotency_key=current.idempotency_key,
                payload=current.payload,
                status=OutboxDeliveryStatus.PENDING,
                attempts=current.attempts,
                max_attempts=current.max_attempts + int(entry.get("extra_attempts") or 3),
                last_error="",
                next_retry_at=None,
                created_at=current.created_at,
                updated_at=ts,
                delivered_at=None,
                audit_trail=trail,
            )
    return events


class InMemoryOutboxStore:
    """Pure-Python transactional outbox store for deterministic unit testing."""

    def __init__(self) -> None:
        self._transitions: list[dict[str, Any]] = []
        self._delivered_keys: set[tuple[str, str]] = set()

    def current_events(self) -> dict[str, OutboxEvent]:
        return fold_outbox_state(self._transitions)

    def snapshot_transitions(self) -> list[dict[str, Any]]:
        return [dict(item) for item in self._transitions]

    def restore_transitions(self, snapshot: list[dict[str, Any]]) -> None:
        self._transitions = [dict(item) for item in snapshot]

    def enqueue(
        self,
        *,
        organization_id: str,
        incident_id: str,
        event_type: str,
        idempotency_key: str,
        payload: dict[str, Any] | None = None,
        max_attempts: int = 5,
        occurred_at: datetime | None = None,
    ) -> OutboxEvent:
        key = idempotency_key.strip()
        if not key:
            raise ValueError("idempotency_key must be non-empty.")
        existing = next(
            (
                ev
                for ev in self.current_events().values()
                if ev.organization_id == organization_id and ev.idempotency_key == key
            ),
            None,
        )
        if existing is not None:
            return existing

        outbox_id = str(uuid.uuid4())
        ts = occurred_at or datetime.now(tz=UTC)
        self._transitions.append(
            {
                "event_kind": "outbox_enqueued",
                "outbox_id": outbox_id,
                "organization_id": organization_id,
                "incident_id": incident_id,
                "outbox_event_type": event_type,
                "idempotency_key": key,
                "payload": dict(payload or {}),
                "max_attempts": max(1, int(max_attempts)),
                "occurred_at": ts,
            }
        )
        return self.current_events()[outbox_id]

    def append_transition(self, transition: dict[str, Any]) -> None:
        self._transitions.append(dict(transition))

    def mark_key_delivered(self, organization_id: str, idempotency_key: str) -> bool:
        pair = (organization_id, idempotency_key)
        if pair in self._delivered_keys:
            return False
        self._delivered_keys.add(pair)
        return True


def dispatch_outbox_events(
    *,
    events: list[OutboxEvent],
    handler: Callable[[OutboxEvent], None],
    record_transition: Callable[[dict[str, Any]], None],
    already_delivered: Callable[[OutboxEvent], bool],
    mark_delivered: Callable[[OutboxEvent], None],
    now: datetime | None = None,
) -> dict[str, int]:
    """Safely dispatch due pending/failed OutboxEvent entries with idempotency & dead-lettering."""
    ts = now or datetime.now(tz=UTC)
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=UTC)

    stats = {"delivered": 0, "skipped_idempotent": 0, "retried": 0, "dead_lettered": 0, "not_due": 0}
    for event in sorted(events, key=lambda e: (e.created_at, e.outbox_id)):
        if event.status in {OutboxDeliveryStatus.DELIVERED, OutboxDeliveryStatus.DEAD_LETTER}:
            continue
        if event.next_retry_at is not None and event.next_retry_at > ts:
            stats["not_due"] += 1
            continue
        if already_delivered(event):
            record_transition(
                {
                    "event_kind": "outbox_delivered",
                    "outbox_id": event.outbox_id,
                    "organization_id": event.organization_id,
                    "incident_id": event.incident_id,
                    "idempotency_key": event.idempotency_key,
                    "attempts": event.attempts,
                    "occurred_at": ts,
                }
            )
            stats["skipped_idempotent"] += 1
            continue

        try:
            handler(event)
        except Exception as exc:
            next_attempt = event.attempts + 1
            error_msg = f"{type(exc).__name__}: {exc}"[:500]
            if next_attempt >= event.max_attempts:
                record_transition(
                    {
                        "event_kind": "outbox_dead_letter",
                        "outbox_id": event.outbox_id,
                        "organization_id": event.organization_id,
                        "incident_id": event.incident_id,
                        "idempotency_key": event.idempotency_key,
                        "attempts": next_attempt,
                        "last_error": error_msg,
                        "occurred_at": ts,
                    }
                )
                stats["dead_lettered"] += 1
            else:
                record_transition(
                    {
                        "event_kind": "outbox_failed",
                        "outbox_id": event.outbox_id,
                        "organization_id": event.organization_id,
                        "incident_id": event.incident_id,
                        "idempotency_key": event.idempotency_key,
                        "attempts": next_attempt,
                        "last_error": error_msg,
                        "next_retry_at": ts + compute_retry_backoff(next_attempt),
                        "occurred_at": ts,
                    }
                )
                stats["retried"] += 1
        else:
            mark_delivered(event)
            record_transition(
                {
                    "event_kind": "outbox_delivered",
                    "outbox_id": event.outbox_id,
                    "organization_id": event.organization_id,
                    "incident_id": event.incident_id,
                    "idempotency_key": event.idempotency_key,
                    "attempts": event.attempts + 1,
                    "occurred_at": ts,
                }
            )
            stats["delivered"] += 1
    return stats


def requeue_dead_letter_event(
    *,
    event: OutboxEvent,
    record_transition: Callable[[dict[str, Any]], None],
    extra_attempts: int = 3,
    now: datetime | None = None,
) -> None:
    """Explicitly requeue a DEAD_LETTER outbox event for controlled operator retry."""
    if event.status != OutboxDeliveryStatus.DEAD_LETTER:
        raise ValueError(f"Only DEAD_LETTER events can be requeued (got '{event.status.value}').")
    ts = now or datetime.now(tz=UTC)
    record_transition(
        {
            "event_kind": "outbox_requeued",
            "outbox_id": event.outbox_id,
            "organization_id": event.organization_id,
            "incident_id": event.incident_id,
            "idempotency_key": event.idempotency_key,
            "extra_attempts": max(1, int(extra_attempts)),
            "occurred_at": ts,
        }
    )


def enqueue_incident_outbox_event(
    *,
    organization: Any,
    incident: Any,
    event_type: str,
    idempotency_key: str,
    payload: dict[str, Any] | None = None,
    actor: Any = None,
    actor_membership: Any = None,
    max_attempts: int = 5,
    occurred_at: datetime | None = None,
) -> Any:
    """Persist an outbox_enqueued record inside the caller's active transaction using IncidentTimelineEvent.

    Reuses the existing migrated append-only `incidents_timeline_event` table with zero schema drift.
    Must be invoked inside `transaction.atomic()` alongside the Incident state change.
    """
    from django.utils import timezone

    from apps.incidents.models import IncidentTimelineEvent

    key = idempotency_key.strip()[:180]
    if not key:
        raise ValueError("idempotency_key must be non-empty.")

    existing = (
        IncidentTimelineEvent.objects.filter(
            organization=organization,
            incident=incident,
            event_type=IncidentTimelineEvent.EventType.NOTE_ADDED,
            metadata__event_kind="outbox_enqueued",
            metadata__idempotency_key=key,
        )
        .order_by("occurred_at", "created_at")
        .first()
    )
    if existing is not None:
        return existing

    ts = occurred_at or timezone.now()
    outbox_id = str(uuid.uuid4())
    return IncidentTimelineEvent.objects.create(
        organization=organization,
        incident=incident,
        actor=actor,
        actor_membership=actor_membership,
        event_type=IncidentTimelineEvent.EventType.NOTE_ADDED,
        summary=f"Outbox event queued: {event_type}"[:500],
        metadata={
            "event_kind": "outbox_enqueued",
            "outbox_id": outbox_id,
            "outbox_event_type": event_type[:80],
            "idempotency_key": key,
            "max_attempts": max(1, int(max_attempts)),
            "payload": dict(payload or {}),
        },
        occurred_at=ts,
    )


def dispatch_incident_outbox_events(
    *,
    organization: Any,
    incident: Any,
    handler: Callable[[OutboxEvent], None],
    now: datetime | None = None,
) -> dict[str, int]:
    """Dispatch due outbox events for one tenant-scoped incident using append-only timeline transitions.

    Delivery semantics & known Stage 5G.2 limitations:
    - Guarantees AT-LEAST-ONCE delivery inside PostgreSQL when paired with an idempotent consumer
      keyed by ``event.consumer_idempotency_key`` (``organization_id:idempotency_key``).
    - A process crash AFTER ``handler(event)`` succeeds against an external system and BEFORE the
      ``outbox_delivered`` row commits will roll back the transition and retry the handler on the
      next dispatch pass. External consumers MUST therefore deduplicate on
      ``event.consumer_idempotency_key``.
    - Holds ``select_for_update()`` on the parent ``Incident`` row for the duration of the dispatch
      batch to serialize concurrent dispatchers; acceptable only for short, bounded in-process
      handlers. Once Django migrations can run on PostgreSQL 16 (Stage 5H+), migrate to a dedicated
      ``OutboxEvent`` table with ``status="processing"``, ``locked_until``, and ``SKIP LOCKED`` so
      external I/O executes outside database row locks.
    """
    from django.db import transaction
    from django.utils import timezone

    from apps.incidents.models import Incident, IncidentTimelineEvent

    ts = now or timezone.now()
    with transaction.atomic():
        # Serialize concurrent dispatchers per incident so retries never race each other.
        Incident.objects.select_for_update().filter(organization=organization, pk=incident.id).first()
        rows = list(
            IncidentTimelineEvent.objects.filter(
                organization=organization,
                incident=incident,
                event_type=IncidentTimelineEvent.EventType.NOTE_ADDED,
                metadata__event_kind__in=list(INTERNAL_OUTBOX_EVENT_KINDS),
            ).order_by("occurred_at", "created_at", "id")
        )
        transitions: list[dict[str, Any]] = []
        for row in rows:
            meta = row.metadata if isinstance(row.metadata, dict) else {}
            entry = dict(meta)
            entry["organization_id"] = str(row.organization_id)
            entry["incident_id"] = str(row.incident_id)
            entry["occurred_at"] = row.occurred_at
            next_retry_iso = meta.get("next_retry_at")
            if isinstance(next_retry_iso, str) and next_retry_iso:
                try:
                    entry["next_retry_at"] = datetime.fromisoformat(next_retry_iso)
                except ValueError:
                    entry["next_retry_at"] = None
            transitions.append(entry)

        state_map = fold_outbox_state(transitions)
        delivered_keys = {
            ev.idempotency_key
            for ev in state_map.values()
            if ev.status == OutboxDeliveryStatus.DELIVERED
        }

        def _record(transition: dict[str, Any]) -> None:
            meta_out = {
                k: (v.isoformat() if isinstance(v, datetime) else v)
                for k, v in transition.items()
                if k not in {"organization_id", "incident_id", "occurred_at"}
            }
            IncidentTimelineEvent.objects.create(
                organization=organization,
                incident=incident,
                event_type=IncidentTimelineEvent.EventType.NOTE_ADDED,
                summary=f"Outbox transition: {transition['event_kind']}"[:500],
                metadata=meta_out,
                occurred_at=transition.get("occurred_at") or ts,
            )

        return dispatch_outbox_events(
            events=list(state_map.values()),
            handler=handler,
            record_transition=_record,
            already_delivered=lambda ev: ev.idempotency_key in delivered_keys,
            mark_delivered=lambda ev: delivered_keys.add(ev.idempotency_key),
            now=ts,
        )
