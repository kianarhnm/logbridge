"""L0/L1 Live Logs & Reliable Live Tail query engine.

Design invariants:
- Tenant & RBAC isolation: every request resolves organization scope and revalidates
  `telemetry.logs.view` (including restricted Production environment grants) using
  the existing `ScopedPermissionEvaluator` / `_resolve_allowed_telemetry_environment_ids`.
- Two distinct deterministic modes:
  - `history`: keyset pagination ordered by `(occurred_at DESC, id DESC)` (cursor v1).
  - `tail`: composite cursor pagination ordered by `(created_at ASC, id ASC)` (cursor v2,
    backward-compatible with v1 tail cursors) with:
    1. Bounded overlap recovery (`TAIL_OVERLAP_SECONDS`) in `steady` phase so late-visible
       or slightly clock-skewed inserts are recovered and deduplicated by event `id`.
    2. Strict composite keyset draining `(created_at, id) > (anchor_ts, anchor_id)` during
       `backlog` phase whenever a burst exceeds `limit` inside the overlap window — zero
       boundary duplicates, zero skipped rows, zero starvation on identical timestamps.
    3. Frozen recovery watermark (`wm`) while draining a backlog; advances only after
       drainage completes.
    4. Bounded `late_recovery` phase that advances forward past a freshly drained burst
       without livelocking on the same burst window, transitioning back to `steady` once
       the burst ages past `TAIL_OVERLAP_SECONDS`.
    5. Hard per-cycle scan budgets (`MAX_TAIL_BACKLOG_PAGES_PER_CYCLE`,
       `MAX_TAIL_BURST_SCAN_ROWS`) returning truthful partial metadata and a resumable
       continuation cursor.
- Delivery guarantee: **bounded at-least-once composite overlap retrieval** with stable
  event `id` deduplication. True exactly-once delivery and zero-miss recovery across
  unbounded clock skew, long-running uncommitted DB transactions, or arbitrary historical
  inserts during an active burst are NOT claimed.
- Signed, expiring cursors bound to `(organization_id, mode, filter_hash)` using
  Django's HMAC-SHA256 `TimestampSigner`. Tampered, expired, cross-tenant, wrong-mode,
  wrong-version, or filter-mismatched cursors fail closed with HTTP 400 ValidationError.
- Freshness metadata never fabricates timestamps; empty scopes report `status="no_data"`
  and `null` timestamp/lag fields.
"""

from __future__ import annotations

import hashlib
import json
import re
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from django.core import signing
from django.db.models import Q, QuerySet
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from apps.accounts.models import User
from apps.organizations.models import Organization
from apps.rbac.engine import ScopedPermissionEvaluator
from apps.rbac.resource_access import ResourceAccessPolicy
from apps.telemetry.models import (
    MAX_TIMESTAMP_PAST_AGE_DAYS,
    RESERVED_ATTRIBUTE_KEYS,
    SENSITIVE_ATTRIBUTE_SUBSTRINGS,
    LogEvent,
)
from apps.telemetry.services import (
    _resolve_allowed_telemetry_environment_ids,
    _resolve_optional_telemetry_scope_filter,
)

CURSOR_VERSION = 1
TAIL_CURSOR_VERSION = 2
SUPPORTED_TAIL_CURSOR_VERSIONS: frozenset[int] = frozenset(
    {CURSOR_VERSION, TAIL_CURSOR_VERSION}
)
CURSOR_SALT = "telemetry.live_logs.cursor.v1"
CURSOR_MAX_AGE_SECONDS = 3600
TAIL_OVERLAP_SECONDS = 5
MAX_TAIL_LOOKBACK_MINUTES = 60
LIVE_FRESHNESS_THRESHOLD_SECONDS = 60
DEFAULT_STREAM_LIMIT = 50
MAX_STREAM_LIMIT = 200
MAX_TAIL_BACKLOG_PAGES_PER_CYCLE = 10
MAX_TAIL_BURST_SCAN_ROWS = 1000
MAX_SEARCH_TERM_LENGTH = 120
MAX_ID_FILTER_LENGTH = 128
MAX_ATTR_VALUE_LENGTH = 128

TAIL_PHASES: frozenset[str] = frozenset({"steady", "backlog", "late_recovery"})

_ATTR_KEY_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9_.\-]{0,62}[a-zA-Z0-9]$|^[a-zA-Z0-9]$")

DELIVERY_SEMANTICS = "bounded_at_least_once_composite_overlap"
DELIVERY_NOTE = (
    "Live-tail uses a signed composite (created_at, id) cursor with bounded overlap lookback "
    "in steady mode and strict keyset draining during bursts. Delivery is bounded at-least-once "
    "with client event-ID deduplication; it does not claim exactly-once delivery under clock skew, "
    "long-running uncommitted transactions, or out-of-order inserts older than the drained burst window."
)


@dataclass(frozen=True)
class TailCursorState:
    """Validated, decoded state extracted from a signed tail cursor."""

    version: int
    timestamp: datetime
    event_id: uuid.UUID
    watermark: datetime
    phase: str
    burst_pages: int
    burst_rows: int


def _parse_iso_utc(raw_value: Any, *, field_label: str) -> datetime:
    if not isinstance(raw_value, str) or not raw_value.strip():
        raise ValidationError(
            {"cursor": [f"Malformed cursor {field_label}."]},
            code="cursor_invalid",
        )
    text = raw_value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError as exc:
        raise ValidationError(
            {"cursor": [f"Malformed cursor {field_label}."]},
            code="cursor_invalid",
        ) from exc
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


def _parse_non_negative_int(raw_value: Any, *, field_label: str, upper_bound: int) -> int:
    if isinstance(raw_value, bool) or not isinstance(raw_value, int):
        raise ValidationError(
            {"cursor": [f"Malformed cursor {field_label}."]},
            code="cursor_invalid",
        )
    if raw_value < 0 or raw_value > upper_bound:
        raise ValidationError(
            {"cursor": [f"Out-of-range cursor {field_label}."]},
            code="cursor_invalid",
        )
    return raw_value


def validate_structured_attribute_filter(
    attr_key: str | None,
    attr_value: str | None,
) -> tuple[str | None, str | None]:
    """Validate paired structured attribute filter keys/values strictly and reject sensitive keys."""
    raw_key = (attr_key or "").strip()
    raw_val = (attr_value or "").strip()

    if not raw_key and not raw_val:
        return None, None
    if not raw_key or not raw_val:
        raise ValidationError(
            {
                "attr_key": [
                    "Both 'attr_key' and 'attr_value' must be provided together."
                ]
            }
        )

    lower_key = raw_key.lower()
    if (
        len(raw_key) > 64
        or "__" in raw_key
        or ".." in raw_key
        or not _ATTR_KEY_RE.fullmatch(raw_key)
    ):
        raise ValidationError(
            {
                "attr_key": [
                    "Attribute key must contain only letters, digits, '_', '-', or '.' (no '__' or '..')."
                ]
            }
        )

    if lower_key in RESERVED_ATTRIBUTE_KEYS or any(
        sub in lower_key for sub in SENSITIVE_ATTRIBUTE_SUBSTRINGS
    ):
        raise ValidationError(
            {"attr_key": [f"Filtering by reserved or sensitive attribute '{raw_key}' is not allowed."]}
        )

    if len(raw_val) > MAX_ATTR_VALUE_LENGTH:
        raise ValidationError(
            {"attr_value": [f"Attribute value must be <= {MAX_ATTR_VALUE_LENGTH} characters."]}
        )

    return raw_key, raw_val


def apply_common_log_filters(
    qs: QuerySet[LogEvent],
    *,
    severity: str | None = None,
    event_type: str | None = None,
    source: str | None = None,
    trace_id: str | None = None,
    request_id: str | None = None,
    correlation_id: str | None = None,
    search: str | None = None,
    attr_key: str | None = None,
    attr_value: str | None = None,
) -> tuple[QuerySet[LogEvent], dict[str, str]]:
    """Apply validated common filters to a scoped LogEvent queryset and return canonical values."""
    canonical: dict[str, str] = {}

    if severity:
        norm_sev = severity.strip().lower()
        if norm_sev not in LogEvent.Severity.values:
            raise ValidationError({"severity": [f"Unsupported severity '{severity}'."]})
        qs = qs.filter(severity=norm_sev)
        canonical["severity"] = norm_sev

    if event_type:
        cleaned_et = event_type.strip()[:120]
        if cleaned_et:
            qs = qs.filter(event_type__iexact=cleaned_et)
            canonical["event_type"] = cleaned_et.lower()

    if source:
        cleaned_src = source.strip()[:64]
        if cleaned_src:
            qs = qs.filter(source=cleaned_src)
            canonical["source"] = cleaned_src

    if trace_id:
        cleaned_trace = trace_id.strip()[:MAX_ID_FILTER_LENGTH]
        if cleaned_trace:
            qs = qs.filter(
                Q(**{"attributes__otel.trace_id__iexact": cleaned_trace})
                | Q(attributes__trace_id__iexact=cleaned_trace)
                | Q(attributes__correlation_id__iexact=cleaned_trace)
            )
            canonical["trace_id"] = cleaned_trace.lower()

    if request_id:
        cleaned_req = request_id.strip()[:MAX_ID_FILTER_LENGTH]
        if cleaned_req:
            qs = qs.filter(
                Q(source_event_id__iexact=cleaned_req)
                | Q(attributes__request_id__iexact=cleaned_req)
                | Q(**{"attributes__http.request_id__iexact": cleaned_req})
                | Q(attributes__x_request_id__iexact=cleaned_req)
            )
            canonical["request_id"] = cleaned_req.lower()

    if correlation_id:
        cleaned_corr = correlation_id.strip()[:MAX_ID_FILTER_LENGTH]
        if cleaned_corr:
            qs = qs.filter(
                Q(attributes__correlation_id__iexact=cleaned_corr)
                | Q(**{"attributes__otel.correlation_id__iexact": cleaned_corr})
                | Q(**{"attributes__otel.trace_id__iexact": cleaned_corr})
                | Q(attributes__trace_id__iexact=cleaned_corr)
            )
            canonical["correlation_id"] = cleaned_corr.lower()

    clean_key, clean_val = validate_structured_attribute_filter(attr_key, attr_value)
    if clean_key is not None and clean_val is not None:
        qs = qs.filter(**{f"attributes__{clean_key}": clean_val})
        canonical["attr_key"] = clean_key
        canonical["attr_value"] = clean_val

    if search:
        term = search.strip()[:MAX_SEARCH_TERM_LENGTH]
        if term:
            qs = qs.filter(
                Q(message__icontains=term)
                | Q(event_type__icontains=term)
                | Q(source_event_id__icontains=term)
                | Q(**{"attributes__otel.trace_id__icontains": term})
                | Q(attributes__trace_id__icontains=term)
                | Q(attributes__request_id__icontains=term)
                | Q(attributes__correlation_id__icontains=term)
            )
            canonical["search"] = term.lower()

    return qs, canonical


def _compute_filter_hash(
    *,
    service_id: uuid.UUID | None,
    environment_id: uuid.UUID | None,
    filters: dict[str, str],
    since: datetime | None,
    until: datetime | None,
) -> str:
    payload = {
        "service_id": str(service_id) if service_id is not None else "",
        "environment_id": str(environment_id) if environment_id is not None else "",
        "filters": filters,
        "since": since.astimezone(UTC).isoformat() if since is not None else "",
        "until": until.astimezone(UTC).isoformat() if until is not None else "",
    }
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def encode_log_cursor(
    *,
    organization_id: uuid.UUID,
    mode: str,
    filter_hash: str,
    timestamp: datetime,
    event_id: uuid.UUID,
    watermark: datetime | None = None,
    phase: str = "steady",
    burst_pages: int = 0,
    burst_rows: int = 0,
) -> str:
    """Sign and encode a bounded, expiring cursor bound to org, mode, and filter hash.

    - `history` cursors use version 1 (`CURSOR_VERSION`).
    - `tail` cursors use version 2 (`TAIL_CURSOR_VERSION`) with recovery watermark and phase.
    """
    signer = signing.TimestampSigner(salt=CURSOR_SALT)
    ts_iso = timestamp.astimezone(UTC).isoformat()
    if mode == "tail":
        safe_phase = phase if phase in TAIL_PHASES else "steady"
        wm_iso = (watermark or timestamp).astimezone(UTC).isoformat()
        body: dict[str, Any] = {
            "v": TAIL_CURSOR_VERSION,
            "org": str(organization_id),
            "mode": "tail",
            "fh": filter_hash,
            "ts": ts_iso,
            "id": str(event_id),
            "wm": wm_iso,
            "phase": safe_phase,
            "bp": max(0, int(burst_pages)),
            "br": max(0, int(burst_rows)),
        }
    else:
        body = {
            "v": CURSOR_VERSION,
            "org": str(organization_id),
            "mode": mode,
            "fh": filter_hash,
            "ts": ts_iso,
            "id": str(event_id),
        }
    return signer.sign_object(body)


def _unsign_and_validate_cursor_envelope(
    raw_cursor: str,
    *,
    organization_id: uuid.UUID,
    expected_mode: str,
    expected_filter_hash: str,
    allowed_versions: frozenset[int],
) -> dict[str, Any]:
    token = (raw_cursor or "").strip()
    if not token:
        raise ValidationError({"cursor": ["Cursor cannot be empty."]}, code="cursor_invalid")

    signer = signing.TimestampSigner(salt=CURSOR_SALT)
    try:
        payload = signer.unsign_object(token, max_age=CURSOR_MAX_AGE_SECONDS)
    except signing.SignatureExpired as exc:
        raise ValidationError(
            {"cursor": ["Cursor has expired. Restart from a fresh history snapshot."]},
            code="cursor_expired",
        ) from exc
    except signing.BadSignature as exc:
        raise ValidationError(
            {"cursor": ["Invalid or tampered cursor."]},
            code="cursor_invalid",
        ) from exc

    if (
        not isinstance(payload, dict)
        or isinstance(payload.get("v"), bool)
        or payload.get("v") not in allowed_versions
    ):
        raise ValidationError({"cursor": ["Unsupported cursor version."]}, code="cursor_invalid")

    if payload.get("org") != str(organization_id):
        raise ValidationError(
            {"cursor": ["Cursor does not belong to this organization."]},
            code="cursor_scope_mismatch",
        )

    if payload.get("mode") != expected_mode:
        raise ValidationError(
            {"cursor": [f"Cursor mode mismatch; expected '{expected_mode}'."]},
            code="cursor_mode_mismatch",
        )

    if payload.get("fh") != expected_filter_hash:
        raise ValidationError(
            {"cursor": ["Cursor does not match the current query filters."]},
            code="cursor_filter_mismatch",
        )

    return payload


def decode_log_cursor(
    raw_cursor: str,
    *,
    organization_id: uuid.UUID,
    expected_mode: str,
    expected_filter_hash: str,
) -> tuple[datetime, uuid.UUID]:
    """Verify signature, TTL, tenant binding, mode, and filter hash of a log stream cursor."""
    allowed = (
        SUPPORTED_TAIL_CURSOR_VERSIONS
        if expected_mode == "tail"
        else frozenset({CURSOR_VERSION})
    )
    payload = _unsign_and_validate_cursor_envelope(
        raw_cursor,
        organization_id=organization_id,
        expected_mode=expected_mode,
        expected_filter_hash=expected_filter_hash,
        allowed_versions=allowed,
    )
    parsed_ts = _parse_iso_utc(payload.get("ts"), field_label="timestamp")
    try:
        parsed_id = uuid.UUID(str(payload["id"]))
    except (KeyError, ValueError, TypeError) as exc:
        raise ValidationError(
            {"cursor": ["Malformed cursor coordinates."]},
            code="cursor_invalid",
        ) from exc
    return parsed_ts, parsed_id


def decode_tail_cursor_state(
    raw_cursor: str,
    *,
    organization_id: uuid.UUID,
    expected_filter_hash: str,
) -> TailCursorState:
    """Decode a signed tail cursor (v2 composite or backward-compatible v1)."""
    payload = _unsign_and_validate_cursor_envelope(
        raw_cursor,
        organization_id=organization_id,
        expected_mode="tail",
        expected_filter_hash=expected_filter_hash,
        allowed_versions=SUPPORTED_TAIL_CURSOR_VERSIONS,
    )
    version = int(payload["v"])
    parsed_ts = _parse_iso_utc(payload.get("ts"), field_label="timestamp")
    try:
        parsed_id = uuid.UUID(str(payload["id"]))
    except (KeyError, ValueError, TypeError) as exc:
        raise ValidationError(
            {"cursor": ["Malformed cursor coordinates."]},
            code="cursor_invalid",
        ) from exc

    if version == CURSOR_VERSION:
        # Backward-compatible upgrade for existing L0 v1 tail cursors.
        return TailCursorState(
            version=CURSOR_VERSION,
            timestamp=parsed_ts,
            event_id=parsed_id,
            watermark=parsed_ts,
            phase="steady",
            burst_pages=0,
            burst_rows=0,
        )

    phase = payload.get("phase", "steady")
    if not isinstance(phase, str) or phase not in TAIL_PHASES:
        raise ValidationError({"cursor": ["Malformed cursor phase."]}, code="cursor_invalid")

    watermark = _parse_iso_utc(payload.get("wm"), field_label="watermark")
    burst_pages = _parse_non_negative_int(
        payload.get("bp", 0),
        field_label="burst_pages",
        upper_bound=MAX_TAIL_BACKLOG_PAGES_PER_CYCLE + 1,
    )
    burst_rows = _parse_non_negative_int(
        payload.get("br", 0),
        field_label="burst_rows",
        upper_bound=MAX_TAIL_BURST_SCAN_ROWS + MAX_STREAM_LIMIT + 1,
    )

    return TailCursorState(
        version=TAIL_CURSOR_VERSION,
        timestamp=parsed_ts,
        event_id=parsed_id,
        watermark=watermark,
        phase=phase,
        burst_pages=burst_pages,
        burst_rows=burst_rows,
    )


def _build_freshness_metadata(
    *,
    now: datetime,
    latest_row: dict[str, Any] | None,
) -> dict[str, Any]:
    if latest_row is None:
        return {
            "status": "no_data",
            "server_time": now.astimezone(UTC).isoformat(),
            "newest_occurred_at": None,
            "newest_created_at": None,
            "ingestion_lag_seconds": None,
        }

    newest_occ: datetime = latest_row["occurred_at"].astimezone(UTC)
    newest_crt: datetime = latest_row["created_at"].astimezone(UTC)
    lag = max(0.0, round((now - newest_crt).total_seconds(), 2))
    return {
        "status": "live" if lag <= LIVE_FRESHNESS_THRESHOLD_SECONDS else "delayed",
        "server_time": now.astimezone(UTC).isoformat(),
        "newest_occurred_at": newest_occ.isoformat(),
        "newest_created_at": newest_crt.isoformat(),
        "ingestion_lag_seconds": lag,
    }


def _build_tail_cursor_state_meta(
    *,
    used_cursor: bool,
    tail_cursor_present: bool,
    phase: str | None,
    watermark: datetime | None,
    burst_pages: int,
    burst_rows: int,
) -> dict[str, Any]:
    return {
        "used_cursor": used_cursor,
        "next_cursor_present": False,
        "tail_cursor_present": tail_cursor_present,
        "ttl_seconds": CURSOR_MAX_AGE_SECONDS,
        "version": TAIL_CURSOR_VERSION,
        "phase": phase,
        "watermark": watermark.astimezone(UTC).isoformat() if watermark is not None else None,
        "burst_pages": burst_pages,
        "burst_rows": burst_rows,
        "max_burst_pages": MAX_TAIL_BACKLOG_PAGES_PER_CYCLE,
        "max_burst_rows": MAX_TAIL_BURST_SCAN_ROWS,
    }


def stream_log_events(
    *,
    organization: Organization,
    actor: User,
    mode: str = "history",
    cursor: str | None = None,
    service_id: uuid.UUID | None = None,
    environment_id: uuid.UUID | None = None,
    severity: str | None = None,
    event_type: str | None = None,
    source: str | None = None,
    trace_id: str | None = None,
    request_id: str | None = None,
    correlation_id: str | None = None,
    attr_key: str | None = None,
    attr_value: str | None = None,
    search: str | None = None,
    since: datetime | None = None,
    until: datetime | None = None,
    limit: int = DEFAULT_STREAM_LIMIT,
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> dict[str, Any]:
    """Retrieve deterministic historical log pages or reliable composite-cursor live-tail batches."""
    normalized_mode = (mode or "history").strip().lower()
    if normalized_mode not in {"history", "tail"}:
        raise ValidationError({"mode": ["Query parameter 'mode' must be 'history' or 'tail'."]})

    filter_service, filter_env = _resolve_optional_telemetry_scope_filter(
        organization=organization,
        actor=actor,
        service_id=service_id,
        environment_id=environment_id,
    )

    now = timezone.now()
    max_window = timedelta(days=MAX_TIMESTAMP_PAST_AGE_DAYS)
    if since is not None and until is not None and since > until:
        raise ValidationError({"since": ["'since' must be earlier than or equal to 'until'."]})
    if since is not None and until is not None and (until - since) > max_window:
        raise ValidationError(
            {"since": [f"Query window cannot exceed {MAX_TIMESTAMP_PAST_AGE_DAYS} days."]}
        )

    evaluator = ScopedPermissionEvaluator(
        user=actor,
        organization=organization,
        resource_access_policy=resource_access_policy,
    )
    allowed_env_ids = _resolve_allowed_telemetry_environment_ids(
        actor=actor,
        organization=organization,
        permission_code="telemetry.logs.view",
        filter_service=filter_service,
        filter_env=filter_env,
        resource_access_policy=resource_access_policy,
        permission_evaluator=evaluator,
    )

    bounded_limit = max(1, min(int(limit), MAX_STREAM_LIMIT))
    effective_since = since if since is not None else now - max_window

    base_qs = LogEvent.objects.select_related("service", "environment").filter(
        organization=organization,
        environment_id__in=allowed_env_ids,
    )
    if filter_service is not None:
        base_qs = base_qs.filter(service=filter_service)
    if filter_env is not None:
        base_qs = base_qs.filter(environment=filter_env)

    filtered_qs, canonical_filters = apply_common_log_filters(
        base_qs,
        severity=severity,
        event_type=event_type,
        source=source,
        trace_id=trace_id,
        request_id=request_id,
        correlation_id=correlation_id,
        search=search,
        attr_key=attr_key,
        attr_value=attr_value,
    )

    # Bind tail cursors to filter identity without `since`/`until` drifting across polls;
    # history cursors bind to the exact requested `since`/`until`.
    filter_hash_since = since if normalized_mode == "history" else None
    filter_hash_until = until if normalized_mode == "history" else None
    filter_hash = _compute_filter_hash(
        service_id=filter_service.id if filter_service is not None else None,
        environment_id=filter_env.id if filter_env is not None else None,
        filters=canonical_filters,
        since=filter_hash_since,
        until=filter_hash_until,
    )
    tail_filter_hash = _compute_filter_hash(
        service_id=filter_service.id if filter_service is not None else None,
        environment_id=filter_env.id if filter_env is not None else None,
        filters=canonical_filters,
        since=None,
        until=None,
    )

    min_tail_created_at = now - timedelta(minutes=MAX_TAIL_LOOKBACK_MINUTES)
    history_anchor: tuple[datetime, uuid.UUID] | None = None
    incoming_state: TailCursorState | None = None

    if cursor:
        if normalized_mode == "history":
            history_anchor = decode_log_cursor(
                cursor,
                organization_id=organization.id,
                expected_mode="history",
                expected_filter_hash=filter_hash,
            )
        else:
            incoming_state = decode_tail_cursor_state(
                cursor,
                organization_id=organization.id,
                expected_filter_hash=tail_filter_hash,
            )
            if incoming_state.timestamp < min_tail_created_at:
                raise ValidationError(
                    {"cursor": ["Tail cursor is too old. Restart from a fresh history snapshot."]},
                    code="cursor_expired",
                )

    if not allowed_env_ids:
        empty_window = {
            "mode": normalized_mode,
            "strategy": "history_keyset" if normalized_mode == "history" else "tail_overlap_scan",
            "since": effective_since.astimezone(UTC).isoformat() if normalized_mode == "history" else None,
            "until": until.astimezone(UTC).isoformat() if (normalized_mode == "history" and until is not None) else None,
            "overlap_seconds": TAIL_OVERLAP_SECONDS if normalized_mode == "tail" else 0,
            "max_lookback_minutes": MAX_TAIL_LOOKBACK_MINUTES if normalized_mode == "tail" else None,
            "cursor_max_age_seconds": CURSOR_MAX_AGE_SECONDS,
        }
        return {
            "mode": normalized_mode,
            "events": [],
            "next_cursor": None,
            "tail_cursor": None,
            "has_more": False,
            "truncated": False,
            "tail_truncated": False,
            "tail_state": None if normalized_mode == "history" else "idle",
            "backlog_remaining": False,
            "backlog_pages_remaining": None,
            "scan_budget_exhausted": False,
            "scan_limit": bounded_limit,
            "data_completeness": "no_permitted_scope",
            "overlap_seconds": TAIL_OVERLAP_SECONDS if normalized_mode == "tail" else 0,
            "delivery_semantics": DELIVERY_SEMANTICS,
            "delivery_note": DELIVERY_NOTE,
            "freshness": _build_freshness_metadata(now=now, latest_row=None),
            "retrieval_window": empty_window,
            "cursor_state": {
                "used_cursor": bool(cursor),
                "next_cursor_present": False,
                "tail_cursor_present": False,
                "ttl_seconds": CURSOR_MAX_AGE_SECONDS,
                "version": CURSOR_VERSION if normalized_mode == "history" else TAIL_CURSOR_VERSION,
                "phase": None if normalized_mode == "history" else "steady",
                "watermark": None,
                "burst_pages": 0,
                "burst_rows": 0,
                "max_burst_pages": MAX_TAIL_BACKLOG_PAGES_PER_CYCLE,
                "max_burst_rows": MAX_TAIL_BURST_SCAN_ROWS,
            },
            "filters_applied": canonical_filters,
            "scope": {
                "service_id": str(filter_service.id) if filter_service is not None else None,
                "environment_id": str(filter_env.id) if filter_env is not None else None,
            },
        }

    # Bounded freshness lookup (single indexed query; never fabricates timestamps).
    latest_row = (
        filtered_qs.filter(created_at__gte=effective_since)
        .order_by("-created_at", "-id")
        .values("id", "created_at", "occurred_at")
        .first()
    )

    if normalized_mode == "history":
        hist_qs = filtered_qs.filter(occurred_at__gte=effective_since)
        if until is not None:
            hist_qs = hist_qs.filter(occurred_at__lte=until)
        if history_anchor is not None:
            anchor_ts, anchor_id = history_anchor
            hist_qs = hist_qs.filter(
                Q(occurred_at__lt=anchor_ts)
                | (Q(occurred_at=anchor_ts) & Q(id__lt=anchor_id))
            )

        rows = list(hist_qs.order_by("-occurred_at", "-id")[: bounded_limit + 1])
        has_more = len(rows) > bounded_limit
        events = rows[:bounded_limit]

        next_cursor = (
            encode_log_cursor(
                organization_id=organization.id,
                mode="history",
                filter_hash=filter_hash,
                timestamp=events[-1].occurred_at,
                event_id=events[-1].id,
            )
            if has_more and events
            else None
        )

        # Seed a v2 tail cursor directly from the single freshness query row (or None when empty).
        tail_cursor: str | None = None
        if latest_row is not None:
            tail_cursor = encode_log_cursor(
                organization_id=organization.id,
                mode="tail",
                filter_hash=tail_filter_hash,
                timestamp=latest_row["created_at"],
                event_id=latest_row["id"],
                watermark=latest_row["created_at"],
                phase="steady",
                burst_pages=0,
                burst_rows=0,
            )

        return {
            "mode": "history",
            "events": events,
            "next_cursor": next_cursor,
            "tail_cursor": tail_cursor,
            "has_more": has_more,
            "truncated": has_more,
            "tail_truncated": False,
            "tail_state": None,
            "backlog_remaining": False,
            "backlog_pages_remaining": None,
            "scan_budget_exhausted": False,
            "scan_limit": bounded_limit,
            "data_completeness": "partial" if has_more else "complete",
            "overlap_seconds": 0,
            "delivery_semantics": DELIVERY_SEMANTICS,
            "delivery_note": DELIVERY_NOTE,
            "freshness": _build_freshness_metadata(now=now, latest_row=latest_row),
            "retrieval_window": {
                "mode": "history",
                "strategy": "history_keyset",
                "since": effective_since.astimezone(UTC).isoformat(),
                "until": until.astimezone(UTC).isoformat() if until is not None else None,
                "overlap_seconds": 0,
                "max_lookback_minutes": None,
                "cursor_max_age_seconds": CURSOR_MAX_AGE_SECONDS,
            },
            "cursor_state": {
                "used_cursor": bool(cursor),
                "next_cursor_present": bool(next_cursor),
                "tail_cursor_present": bool(tail_cursor),
                "ttl_seconds": CURSOR_MAX_AGE_SECONDS,
                "version": CURSOR_VERSION,
                "phase": None,
                "watermark": (
                    latest_row["created_at"].astimezone(UTC).isoformat()
                    if latest_row is not None
                    else None
                ),
                "burst_pages": 0,
                "burst_rows": 0,
                "max_burst_pages": MAX_TAIL_BACKLOG_PAGES_PER_CYCLE,
                "max_burst_rows": MAX_TAIL_BURST_SCAN_ROWS,
            },
            "filters_applied": canonical_filters,
            "scope": {
                "service_id": str(filter_service.id) if filter_service is not None else None,
                "environment_id": str(filter_env.id) if filter_env is not None else None,
            },
        }

    # -------------------------------------------------------------------------
    # mode == "tail": L1 composite cursor + burst recovery + bounded overlap
    # -------------------------------------------------------------------------
    tail_qs = filtered_qs

    if incoming_state is None:
        # Initial cursor-less tail poll: scan bounded overlap window from `now`.
        strategy = "tail_overlap_scan"
        overlap_start = now - timedelta(seconds=TAIL_OVERLAP_SECONDS)
        window_since = overlap_start
        tail_qs = tail_qs.filter(created_at__gte=overlap_start)
    elif incoming_state.phase == "backlog":
        # Strict composite keyset draining: zero boundary duplicates, zero starvation on ties.
        strategy = "tail_composite_backlog"
        window_since = max(min_tail_created_at, incoming_state.watermark)
        tail_qs = tail_qs.filter(created_at__gte=min_tail_created_at).filter(
            Q(created_at__gt=incoming_state.timestamp)
            | (Q(created_at=incoming_state.timestamp) & Q(id__gt=incoming_state.event_id))
        )
    elif incoming_state.phase == "late_recovery":
        # Post-drain forward progression: prevents re-reading the drained burst window.
        strategy = "tail_late_recovery_forward"
        window_since = max(min_tail_created_at, incoming_state.watermark)
        tail_qs = tail_qs.filter(created_at__gte=min_tail_created_at).filter(
            Q(created_at__gt=incoming_state.timestamp)
            | (Q(created_at=incoming_state.timestamp) & Q(id__gt=incoming_state.event_id))
        )
    else:
        # phase == "steady": bounded overlap lookback from recovery watermark for late arrivals.
        strategy = "tail_overlap_scan"
        overlap_start = max(
            min_tail_created_at,
            incoming_state.watermark - timedelta(seconds=TAIL_OVERLAP_SECONDS),
        )
        window_since = overlap_start
        tail_qs = tail_qs.filter(created_at__gte=overlap_start)

    rows = list(tail_qs.order_by("created_at", "id")[: bounded_limit + 1])
    has_more = len(rows) > bounded_limit
    events = rows[:bounded_limit]

    # Determine next cursor state & explicit L1 burst-recovery state machine label.
    scan_budget_exhausted = False
    backlog_remaining = False
    out_phase = "steady"
    out_watermark: datetime | None = incoming_state.watermark if incoming_state else None
    out_burst_pages = 0
    out_burst_rows = 0
    tail_state = "idle"
    out_anchor_ts: datetime | None = incoming_state.timestamp if incoming_state else None
    out_anchor_id: uuid.UUID | None = incoming_state.event_id if incoming_state else None

    if has_more and events:
        newest_returned = events[-1]
        out_anchor_ts = newest_returned.created_at
        out_anchor_id = newest_returned.id
        backlog_remaining = True

        prev_pages = incoming_state.burst_pages if (incoming_state and incoming_state.phase == "backlog") else 0
        prev_rows = incoming_state.burst_rows if (incoming_state and incoming_state.phase == "backlog") else 0
        next_pages = prev_pages + 1
        next_rows = prev_rows + len(events)

        # Freeze recovery watermark while draining an unprocessed backlog.
        out_watermark = (
            incoming_state.watermark
            if incoming_state is not None
            else window_since
        )
        out_phase = "backlog"

        if (
            next_pages >= MAX_TAIL_BACKLOG_PAGES_PER_CYCLE
            or next_rows >= MAX_TAIL_BURST_SCAN_ROWS
        ):
            scan_budget_exhausted = True
            tail_state = "scan_limit_reached"
            # Reset per-cycle counters on the resumable continuation cursor so the next
            # bounded cycle can continue safely from the exact (created_at, id) position.
            out_burst_pages = 0
            out_burst_rows = 0
        else:
            tail_state = (
                "backlog_paging"
                if (incoming_state is not None and incoming_state.phase == "backlog")
                else "backlog_detected"
            )
            out_burst_pages = next_pages
            out_burst_rows = next_rows
    elif incoming_state is not None and incoming_state.phase == "backlog":
        # Final page of a backlog drain completed.
        if events:
            newest_returned = events[-1]
            out_anchor_ts = newest_returned.created_at
            out_anchor_id = newest_returned.id
            out_watermark = newest_returned.created_at
        else:
            out_watermark = incoming_state.timestamp
        # Move into bounded late_recovery so subsequent steady polls do not re-loop over the burst.
        out_phase = "late_recovery"
        tail_state = "backlog_drained"
        out_burst_pages = 0
        out_burst_rows = 0
    elif incoming_state is not None and incoming_state.phase == "late_recovery":
        if events:
            newest_returned = events[-1]
            out_anchor_ts = newest_returned.created_at
            out_anchor_id = newest_returned.id
            if newest_returned.created_at >= incoming_state.watermark + timedelta(
                seconds=TAIL_OVERLAP_SECONDS
            ):
                # The drained burst has aged completely past the overlap window.
                out_phase = "steady"
                out_watermark = newest_returned.created_at
                tail_state = "new_events_available"
            else:
                out_phase = "late_recovery"
                out_watermark = incoming_state.watermark
                tail_state = "late_arrival_recovery"
        else:
            out_phase = "late_recovery"
            out_watermark = incoming_state.watermark
            tail_state = "late_arrival_recovery"
    else:
        # Normal steady poll (or initial cursor-less tail poll) with no remaining backlog.
        if events:
            newest_returned = events[-1]
            out_anchor_ts = newest_returned.created_at
            out_anchor_id = newest_returned.id
            out_watermark = newest_returned.created_at
            tail_state = "new_events_available"
        else:
            out_phase = "steady"
            tail_state = "idle"

    if out_anchor_ts is not None and out_anchor_id is not None:
        out_tail_cursor: str | None = encode_log_cursor(
            organization_id=organization.id,
            mode="tail",
            filter_hash=tail_filter_hash,
            timestamp=out_anchor_ts,
            event_id=out_anchor_id,
            watermark=out_watermark or out_anchor_ts,
            phase=out_phase,
            burst_pages=out_burst_pages,
            burst_rows=out_burst_rows,
        )
    else:
        out_tail_cursor = None

    return {
        "mode": "tail",
        "events": events,
        "next_cursor": None,
        "tail_cursor": out_tail_cursor,
        "has_more": has_more,
        "truncated": has_more,
        "tail_truncated": has_more,
        "tail_state": tail_state,
        "backlog_remaining": backlog_remaining,
        "backlog_pages_remaining": None,
        "scan_budget_exhausted": scan_budget_exhausted,
        "scan_limit": bounded_limit,
        "data_completeness": "partial" if has_more else "best_effort_complete",
        "overlap_seconds": TAIL_OVERLAP_SECONDS,
        "delivery_semantics": DELIVERY_SEMANTICS,
        "delivery_note": DELIVERY_NOTE,
        "freshness": _build_freshness_metadata(now=now, latest_row=latest_row),
        "retrieval_window": {
            "mode": "tail",
            "strategy": strategy,
            "since": window_since.astimezone(UTC).isoformat(),
            "until": now.astimezone(UTC).isoformat(),
            "overlap_seconds": TAIL_OVERLAP_SECONDS,
            "max_lookback_minutes": MAX_TAIL_LOOKBACK_MINUTES,
            "cursor_max_age_seconds": CURSOR_MAX_AGE_SECONDS,
        },
        "cursor_state": _build_tail_cursor_state_meta(
            used_cursor=bool(cursor),
            tail_cursor_present=bool(out_tail_cursor),
            phase=out_phase,
            watermark=out_watermark,
            burst_pages=out_burst_pages,
            burst_rows=out_burst_rows,
        ),
        "filters_applied": canonical_filters,
        "scope": {
            "service_id": str(filter_service.id) if filter_service is not None else None,
            "environment_id": str(filter_env.id) if filter_env is not None else None,
        },
    }
