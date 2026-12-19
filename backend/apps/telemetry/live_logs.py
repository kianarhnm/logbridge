"""L0 Live Logs & Real-Time Telemetry Foundation query engine.

Design invariants:
- Tenant & RBAC isolation: every request resolves organization scope and revalidates
  `telemetry.logs.view` (including restricted Production environment grants) using
  the existing `ScopedPermissionEvaluator` / `_resolve_allowed_telemetry_environment_ids`.
- Two distinct deterministic modes:
  - `history`: keyset pagination ordered by `(occurred_at DESC, id DESC)`.
  - `tail`: insertion-progression polling ordered by `(created_at ASC, id ASC)`
    with a bounded overlap window (`TAIL_OVERLAP_SECONDS`) to recover late-visible
    inserts. Callers MUST deduplicate by event `id`.
- Best-effort delivery semantics: timestamp/ID polling with bounded overlap cannot
  mathematically guarantee zero-miss delivery under clock skew, long-running
  uncommitted database transactions, or delayed ingestion.
- Signed, expiring cursors bound to `(organization_id, mode, filter_hash)` using
  Django's HMAC-SHA256 `TimestampSigner`. Tampered, expired, cross-tenant, wrong-mode,
  or filter-mismatched cursors fail closed with HTTP 400 ValidationError.
- Freshness metadata never fabricates timestamps; empty scopes report `status="no_data"`
  and `null` timestamp/lag fields.
"""

from __future__ import annotations

import hashlib
import json
import re
import uuid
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
CURSOR_SALT = "telemetry.live_logs.cursor.v1"
CURSOR_MAX_AGE_SECONDS = 3600
TAIL_OVERLAP_SECONDS = 5
MAX_TAIL_LOOKBACK_MINUTES = 60
LIVE_FRESHNESS_THRESHOLD_SECONDS = 60
DEFAULT_STREAM_LIMIT = 50
MAX_STREAM_LIMIT = 200
MAX_SEARCH_TERM_LENGTH = 120
MAX_ID_FILTER_LENGTH = 128
MAX_ATTR_VALUE_LENGTH = 128

_ATTR_KEY_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9_.\-]{0,62}[a-zA-Z0-9]$|^[a-zA-Z0-9]$")

DELIVERY_SEMANTICS = "best_effort_insertion_overlap"
DELIVERY_NOTE = (
    "Live-tail uses (created_at, id) with a bounded overlap lookback and ID deduplication. "
    "Delivery is best-effort and cannot guarantee zero-miss ordering under clock skew or "
    "long-running uncommitted transactions."
)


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
) -> str:
    """Sign and encode a bounded, expiring cursor bound to org, mode, and filter hash."""
    signer = signing.TimestampSigner(salt=CURSOR_SALT)
    body = {
        "v": CURSOR_VERSION,
        "org": str(organization_id),
        "mode": mode,
        "fh": filter_hash,
        "ts": timestamp.astimezone(UTC).isoformat(),
        "id": str(event_id),
    }
    return signer.sign_object(body)


def decode_log_cursor(
    raw_cursor: str,
    *,
    organization_id: uuid.UUID,
    expected_mode: str,
    expected_filter_hash: str,
) -> tuple[datetime, uuid.UUID]:
    """Verify signature, TTL, tenant binding, mode, and filter hash of a log stream cursor."""
    token = (raw_cursor or "").strip()
    if not token:
        raise ValidationError({"cursor": ["Cursor cannot be empty."]})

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

    if not isinstance(payload, dict) or payload.get("v") != CURSOR_VERSION:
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

    try:
        raw_ts = str(payload["ts"])
        if raw_ts.endswith("Z"):
            raw_ts = raw_ts[:-1] + "+00:00"
        parsed_ts = datetime.fromisoformat(raw_ts)
        if parsed_ts.tzinfo is None:
            parsed_ts = parsed_ts.replace(tzinfo=UTC)
        else:
            parsed_ts = parsed_ts.astimezone(UTC)
        parsed_id = uuid.UUID(str(payload["id"]))
    except (KeyError, ValueError, TypeError) as exc:
        raise ValidationError({"cursor": ["Malformed cursor coordinates."]}, code="cursor_invalid") from exc

    return parsed_ts, parsed_id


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
    """Retrieve deterministic historical log pages or best-effort insertion-ordered live-tail batches."""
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

    # Note: bind tail cursors to filter identity without `since`/`until` changing across polls;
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

    if not allowed_env_ids:
        return {
            "mode": normalized_mode,
            "events": [],
            "next_cursor": None,
            "tail_cursor": None,
            "has_more": False,
            "overlap_seconds": TAIL_OVERLAP_SECONDS if normalized_mode == "tail" else 0,
            "delivery_semantics": DELIVERY_SEMANTICS,
            "delivery_note": DELIVERY_NOTE,
            "freshness": _build_freshness_metadata(now=now, latest_row=None),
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
        if cursor:
            anchor_ts, anchor_id = decode_log_cursor(
                cursor,
                organization_id=organization.id,
                expected_mode="history",
                expected_filter_hash=filter_hash,
            )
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

        # Seed a tail cursor directly from the single freshness query row (or None when empty).
        tail_cursor: str | None = None
        if latest_row is not None:
            tail_cursor = encode_log_cursor(
                organization_id=organization.id,
                mode="tail",
                filter_hash=tail_filter_hash,
                timestamp=latest_row["created_at"],
                event_id=latest_row["id"],
            )

        return {
            "mode": "history",
            "events": events,
            "next_cursor": next_cursor,
            "tail_cursor": tail_cursor,
            "has_more": has_more,
            "overlap_seconds": 0,
            "delivery_semantics": DELIVERY_SEMANTICS,
            "delivery_note": DELIVERY_NOTE,
            "freshness": _build_freshness_metadata(now=now, latest_row=latest_row),
            "filters_applied": canonical_filters,
            "scope": {
                "service_id": str(filter_service.id) if filter_service is not None else None,
                "environment_id": str(filter_env.id) if filter_env is not None else None,
            },
        }

    # mode == "tail": insertion-progression polling ordered by (created_at ASC, id ASC)
    min_tail_created_at = now - timedelta(minutes=MAX_TAIL_LOOKBACK_MINUTES)
    tail_qs = filtered_qs

    if cursor:
        anchor_ts, _anchor_id = decode_log_cursor(
            cursor,
            organization_id=organization.id,
            expected_mode="tail",
            expected_filter_hash=tail_filter_hash,
        )
        if anchor_ts < min_tail_created_at:
            raise ValidationError(
                {"cursor": ["Tail cursor is too old. Restart from a fresh history snapshot."]},
                code="cursor_expired",
            )
        overlap_start = max(
            min_tail_created_at,
            anchor_ts - timedelta(seconds=TAIL_OVERLAP_SECONDS),
        )
        tail_qs = tail_qs.filter(created_at__gte=overlap_start)
    else:
        overlap_start = now - timedelta(seconds=TAIL_OVERLAP_SECONDS)
        tail_qs = tail_qs.filter(created_at__gte=overlap_start)

    rows = list(tail_qs.order_by("created_at", "id")[: bounded_limit + 1])
    has_more = len(rows) > bounded_limit
    events = rows[:bounded_limit]

    if events:
        newest_returned = events[-1]
        out_tail_cursor: str | None = encode_log_cursor(
            organization_id=organization.id,
            mode="tail",
            filter_hash=tail_filter_hash,
            timestamp=newest_returned.created_at,
            event_id=newest_returned.id,
        )
    else:
        out_tail_cursor = cursor or None

    return {
        "mode": "tail",
        "events": events,
        "next_cursor": None,
        "tail_cursor": out_tail_cursor,
        "has_more": has_more,
        "overlap_seconds": TAIL_OVERLAP_SECONDS,
        "delivery_semantics": DELIVERY_SEMANTICS,
        "delivery_note": DELIVERY_NOTE,
        "freshness": _build_freshness_metadata(now=now, latest_row=latest_row),
        "filters_applied": canonical_filters,
        "scope": {
            "service_id": str(filter_service.id) if filter_service is not None else None,
            "environment_id": str(filter_env.id) if filter_env is not None else None,
        },
    }
