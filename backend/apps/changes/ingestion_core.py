"""Pure-Python validation, normalization, and HMAC helpers for CI/CD change ingestion.

This module intentionally has zero Django or DRF imports so it can be unit-tested
in isolation and shared cleanly between domain services and model validators.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import math
import re
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import urlsplit

MAX_CHANGE_WEBHOOK_PAYLOAD_BYTES = 65_536
DEFAULT_CHANGE_WEBHOOK_MAX_SKEW_SECONDS = 300
MAX_EVENT_PAST_DAYS = 30
MAX_EVENT_FUTURE_SECONDS = 300
MAX_AFFECTED_SERVICES_PER_EVENT = 25
MAX_METADATA_TOP_KEYS = 32
MAX_METADATA_TOTAL_KEYS = 128
MAX_METADATA_DEPTH = 8
MAX_METADATA_STRING_LEN = 1024
MAX_JSON_DEPTH = 16
MAX_PROVIDER_LEN = 64
MAX_EXTERNAL_EVENT_ID_LEN = 160
MAX_COMMIT_SHA_LEN = 64
MAX_RELEASE_IDENTIFIER_LEN = 128
MAX_TITLE_LEN = 200
MAX_DESCRIPTION_LEN = 8000
MAX_INITIATOR_LABEL_LEN = 160
MAX_DEPLOYMENT_URL_LEN = 500
MAX_ROLLBACK_REFERENCE_LEN = 160

PROVIDER_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{0,63}$")
COMMIT_SHA_RE = re.compile(r"^[0-9A-Za-z._/@-]{4,64}$")
SIGNATURE_HEX_RE = re.compile(r"^[0-9a-f]{64}$")
CONTROL_CHAR_RE = re.compile(r"[\x00-\x1f\x7f]")

FORBIDDEN_QUERY_CREDENTIAL_KEYS: frozenset[str] = frozenset(
    {
        "key_id",
        "secret",
        "signing_secret",
        "token",
        "signature",
        "api_key",
        "access_token",
        "credential",
    }
)

RESERVED_METADATA_KEYS: frozenset[str] = frozenset(
    {
        "organization_id",
        "organization_slug",
        "service_id",
        "service_slug",
        "environment_id",
        "environment_slug",
        "tenant_id",
        "credential_id",
        "key_id",
        "secret",
        "secret_hash",
        "secret_salt",
        "signing_secret",
        "key_secret",
        "signature",
        "token",
    }
)

SENSITIVE_METADATA_SUBSTRINGS: tuple[str, ...] = (
    "password",
    "secret",
    "token",
    "credential",
    "authorization",
    "cookie",
    "private_key",
    "api_key",
    "signature",
    "passphrase",
)

CANONICAL_CHANGE_TYPES: frozenset[str] = frozenset(
    {
        "deployment",
        "release",
        "configuration",
        "infrastructure",
        "database_migration",
        "network",
        "security_policy",
        "maintenance",
    }
)

CHANGE_TYPE_ALIASES: dict[str, str] = {
    "deploy": "deployment",
    "deployment": "deployment",
    "rollout": "deployment",
    "rollback": "deployment",
    "release": "release",
    "config": "configuration",
    "configuration": "configuration",
    "config_change": "configuration",
    "infra": "infrastructure",
    "infrastructure": "infrastructure",
    "terraform": "infrastructure",
    "migration": "database_migration",
    "db_migration": "database_migration",
    "database_migration": "database_migration",
    "schema_migration": "database_migration",
    "network": "network",
    "security": "security_policy",
    "security_policy": "security_policy",
    "maintenance": "maintenance",
}

CANONICAL_CHANGE_STATUSES: frozenset[str] = frozenset(
    {
        "planned",
        "in_progress",
        "completed",
        "rolled_back",
        "failed",
        "cancelled",
    }
)

CHANGE_STATUS_ALIASES: dict[str, str] = {
    "planned": "planned",
    "queued": "planned",
    "scheduled": "planned",
    "in_progress": "in_progress",
    "in-progress": "in_progress",
    "running": "in_progress",
    "started": "in_progress",
    "deploying": "in_progress",
    "pending": "in_progress",
    "completed": "completed",
    "complete": "completed",
    "success": "completed",
    "succeeded": "completed",
    "deployed": "completed",
    "finished": "completed",
    "passed": "completed",
    "rolled_back": "rolled_back",
    "rolled-back": "rolled_back",
    "rollback": "rolled_back",
    "reverted": "rolled_back",
    "failed": "failed",
    "failure": "failed",
    "error": "failed",
    "errored": "failed",
    "cancelled": "cancelled",
    "canceled": "cancelled",
    "aborted": "cancelled",
}

_HKDF_DOMAIN_INFO = b"logbridge.change_webhook.signing_secret.v1"


class ChangeIngestionValidationError(ValueError):
    """Raised when a webhook payload or field violates the ingestion contract."""

    def __init__(self, field: str, message: str, *, status_code: int = 400, code: str = "invalid"):
        super().__init__(message)
        self.field = field
        self.message = message
        self.status_code = status_code
        self.code = code


@dataclass(frozen=True)
class NormalizedServiceTarget:
    """Normalized service (and optional environment) selector from a webhook."""

    service: str
    environment: str | None = None


@dataclass(frozen=True)
class NormalizedChangeWebhookEvent:
    """Validated, provider-neutral change event extracted from a webhook request."""

    provider: str
    external_event_id: str
    title: str
    description: str
    change_type: str
    status: str
    started_at: datetime
    completed_at: datetime | None
    rolled_back_at: datetime | None
    event_timestamp: datetime
    release_identifier: str
    commit_sha: str
    deployment_url: str
    initiator_label: str
    rollback_reference: str
    affected_services: tuple[NormalizedServiceTarget, ...]
    auto_analyze: bool
    metadata: dict[str, Any]


def _hkdf_sha256(*, ikm: bytes, salt: bytes, info: bytes, length: int = 32) -> bytes:
    """Derive key material using RFC 5869 HKDF-SHA256 from Python stdlib only."""
    if not ikm:
        raise ValueError("Input keying material must not be empty.")
    prk = hmac.new(salt or (b"\x00" * 32), ikm, hashlib.sha256).digest()
    okm = bytearray()
    block = b""
    counter = 1
    while len(okm) < length:
        block = hmac.new(prk, block + info + bytes([counter]), hashlib.sha256).digest()
        okm.extend(block)
        counter += 1
    return bytes(okm[:length])


def derive_webhook_signing_secret(
    *,
    master_key: str,
    organization_id: str,
    key_id: str,
    secret_salt: str,
) -> str:
    """Deterministically derive a per-credential signing secret without storing plaintext.

    Each credential carries a unique random 32-byte ``secret_salt`` and stores only
    the SHA-256 digest of the returned secret (``secret_hash``) so rotation or key
    mismatch fails closed immediately.
    """
    if not master_key or not master_key.strip():
        raise ValueError("Master signing key must be configured.")
    if not secret_salt or not secret_salt.strip():
        raise ValueError("Credential secret_salt must not be empty.")
    try:
        salt_bytes = bytes.fromhex(secret_salt.strip())
    except ValueError:
        salt_bytes = secret_salt.strip().encode("utf-8")
    info = _HKDF_DOMAIN_INFO + f"|{organization_id}|{key_id}".encode()
    derived = _hkdf_sha256(
        ikm=master_key.encode("utf-8"),
        salt=salt_bytes,
        info=info,
        length=32,
    )
    return base64.urlsafe_b64encode(derived).decode("ascii").rstrip("=")


def hash_signing_secret(signing_secret: str) -> str:
    """Return the SHA-256 hex digest of a signing secret."""
    return hashlib.sha256(signing_secret.encode("utf-8")).hexdigest()


def verify_signing_secret_hash(signing_secret: str, stored_hash: str) -> bool:
    """Compare a candidate signing secret digest against ``stored_hash`` in constant time."""
    if not signing_secret or not stored_hash:
        return False
    return hmac.compare_digest(hash_signing_secret(signing_secret), stored_hash)


def compute_webhook_signature(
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


def parse_timestamp_value(raw_value: Any, *, field: str) -> datetime:
    """Parse an ISO-8601 datetime string or Unix epoch seconds into a UTC datetime."""
    if isinstance(raw_value, bool) or raw_value is None:
        raise ChangeIngestionValidationError(field, f"'{field}' must be a valid timestamp.")

    if isinstance(raw_value, int | float):
        if not math.isfinite(float(raw_value)):
            raise ChangeIngestionValidationError(field, f"'{field}' must be a finite timestamp.")
        epoch_seconds = float(raw_value)
        if abs(epoch_seconds) > 1e11:
            raise ChangeIngestionValidationError(
                field,
                f"'{field}' epoch timestamp must be in seconds, not milliseconds.",
            )
        try:
            return datetime.fromtimestamp(epoch_seconds, tz=UTC)
        except (OverflowError, OSError, ValueError) as exc:
            raise ChangeIngestionValidationError(
                field, f"'{field}' is out of supported timestamp range."
            ) from exc

    if isinstance(raw_value, str):
        cleaned = raw_value.strip()
        if not cleaned or len(cleaned) > 64:
            raise ChangeIngestionValidationError(field, f"'{field}' must be a valid timestamp.")
        if cleaned.isascii() and cleaned.isdigit():
            return parse_timestamp_value(int(cleaned), field=field)
        iso_candidate = cleaned[:-1] + "+00:00" if cleaned.endswith(("Z", "z")) else cleaned
        try:
            parsed = datetime.fromisoformat(iso_candidate)
        except ValueError as exc:
            raise ChangeIngestionValidationError(
                field,
                f"'{field}' must be a valid ISO-8601 timestamp or Unix epoch seconds.",
            ) from exc
        if parsed.tzinfo is None:
            raise ChangeIngestionValidationError(
                field,
                f"'{field}' ISO-8601 timestamp must include an explicit timezone offset (e.g. 'Z').",
            )
        return parsed.astimezone(UTC)

    raise ChangeIngestionValidationError(field, f"'{field}' must be a valid timestamp.")


def verify_webhook_signature(
    *,
    signing_secret: str,
    timestamp_header: str,
    signature_header: str,
    raw_body: bytes,
    now: datetime | None = None,
    max_skew_seconds: int = DEFAULT_CHANGE_WEBHOOK_MAX_SKEW_SECONDS,
) -> tuple[bool, str]:
    """Verify replay window and constant-time HMAC-SHA256 signature.

    Returns ``(is_valid, reason_code)``.
    """
    ts_clean = (timestamp_header or "").strip()
    sig_clean = (signature_header or "").strip()
    if not ts_clean or not sig_clean:
        return False, "missing_signature_headers"

    if not sig_clean.lower().startswith("sha256="):
        return False, "invalid_signature_format"
    provided_hex = sig_clean[7:].strip().lower()
    if not SIGNATURE_HEX_RE.fullmatch(provided_hex):
        return False, "invalid_signature_format"

    try:
        header_dt = parse_timestamp_value(ts_clean, field="X-LogBridge-Timestamp")
    except ChangeIngestionValidationError:
        return False, "invalid_timestamp_header"

    reference_now = (now or datetime.now(UTC)).astimezone(UTC)
    skew = abs((reference_now - header_dt).total_seconds())
    if skew > max(1, int(max_skew_seconds)):
        return False, "timestamp_out_of_window"

    expected = compute_webhook_signature(
        signing_secret=signing_secret,
        timestamp_header=ts_clean,
        raw_body=raw_body,
    )
    if not hmac.compare_digest(f"sha256={provided_hex}", expected):
        return False, "invalid_signature"
    return True, "ok"


def normalize_provider(raw_provider: Any, *, field: str = "provider") -> str:
    """Validate and normalize a provider/source identifier slug."""
    if not isinstance(raw_provider, str):
        raise ChangeIngestionValidationError(field, f"'{field}' must be a string.")
    cleaned = raw_provider.strip().lower().replace(" ", "_")
    if not cleaned or not PROVIDER_RE.fullmatch(cleaned):
        raise ChangeIngestionValidationError(
            field,
            (
                f"'{field}' must be 1-{MAX_PROVIDER_LEN} lowercase alphanumeric characters "
                "(may include '.', '_', '-')."
            ),
        )
    return cleaned


def validate_deployment_url(raw_url: Any, *, field: str = "deployment_url") -> str:
    """Validate an optional deployment URL strictly limited to http/https without userinfo."""
    if raw_url is None:
        return ""
    if not isinstance(raw_url, str):
        raise ChangeIngestionValidationError(field, f"'{field}' must be a string.")
    if CONTROL_CHAR_RE.search(raw_url):
        raise ChangeIngestionValidationError(
            field,
            f"'{field}' must not contain control characters.",
        )
    cleaned = raw_url.strip()
    if not cleaned:
        return ""
    if len(cleaned) > MAX_DEPLOYMENT_URL_LEN:
        raise ChangeIngestionValidationError(
            field,
            f"'{field}' must not exceed {MAX_DEPLOYMENT_URL_LEN} characters.",
        )
    if any(ch.isspace() for ch in cleaned):
        raise ChangeIngestionValidationError(
            field,
            f"'{field}' must not contain whitespace or control characters.",
        )
    parsed = urlsplit(cleaned)
    if parsed.scheme.lower() not in {"http", "https"}:
        raise ChangeIngestionValidationError(
            field,
            f"'{field}' must use the 'http' or 'https' scheme.",
        )
    if not parsed.netloc or not parsed.hostname:
        raise ChangeIngestionValidationError(field, f"'{field}' must include a valid hostname.")
    if parsed.username is not None or parsed.password is not None or "@" in parsed.netloc:
        raise ChangeIngestionValidationError(
            field,
            f"'{field}' must not contain embedded credentials.",
        )
    return cleaned


def normalize_change_type(raw_type: Any, *, field: str = "change_type") -> tuple[str, bool]:
    """Normalize a provider change type or alias.

    Returns ``(canonical_type, is_rollback_alias)``.
    """
    if raw_type is None or (isinstance(raw_type, str) and not raw_type.strip()):
        return "deployment", False
    if not isinstance(raw_type, str):
        raise ChangeIngestionValidationError(field, f"'{field}' must be a string.")
    key = raw_type.strip().lower().replace("-", "_").replace(" ", "_")
    canonical = CHANGE_TYPE_ALIASES.get(key)
    if canonical is None or canonical not in CANONICAL_CHANGE_TYPES:
        raise ChangeIngestionValidationError(
            field,
            f"Unsupported change_type '{raw_type}'.",
        )
    return canonical, key == "rollback"


def normalize_change_status(
    raw_status: Any,
    *,
    default_status: str = "completed",
    field: str = "status",
) -> str:
    """Normalize a provider deployment status or alias into a canonical ChangeEvent status."""
    if raw_status is None or (isinstance(raw_status, str) and not raw_status.strip()):
        return default_status
    if not isinstance(raw_status, str):
        raise ChangeIngestionValidationError(field, f"'{field}' must be a string.")
    key = raw_status.strip().lower().replace(" ", "_")
    canonical = CHANGE_STATUS_ALIASES.get(key) or CHANGE_STATUS_ALIASES.get(key.replace("-", "_"))
    if canonical is None or canonical not in CANONICAL_CHANGE_STATUSES:
        raise ChangeIngestionValidationError(
            field,
            f"Unsupported status '{raw_status}'.",
        )
    return canonical


def _check_json_depth(value: Any, depth: int = 0) -> None:
    if depth > MAX_JSON_DEPTH:
        raise ChangeIngestionValidationError(
            "payload",
            f"JSON payload exceeds maximum nesting depth of {MAX_JSON_DEPTH}.",
        )
    if isinstance(value, dict):
        for child in value.values():
            _check_json_depth(child, depth + 1)
    elif isinstance(value, list):
        for child in value:
            _check_json_depth(child, depth + 1)


def _is_sensitive_key(key: str) -> bool:
    lowered = key.strip().lower()
    if lowered in RESERVED_METADATA_KEYS:
        return True
    return any(marker in lowered for marker in SENSITIVE_METADATA_SUBSTRINGS)


def sanitize_change_metadata(raw_metadata: Any) -> dict[str, Any]:
    """Recursively sanitize webhook metadata, stripping sensitive and reserved keys."""
    if raw_metadata is None:
        return {}
    if not isinstance(raw_metadata, dict):
        raise ChangeIngestionValidationError("metadata", "'metadata' must be a JSON object.")
    if len(raw_metadata) > MAX_METADATA_TOP_KEYS:
        raise ChangeIngestionValidationError(
            "metadata",
            f"'metadata' cannot contain more than {MAX_METADATA_TOP_KEYS} top-level keys.",
        )

    counter = {"keys": 0}

    def _walk(node: Any, depth: int) -> Any:
        if depth > MAX_METADATA_DEPTH:
            raise ChangeIngestionValidationError(
                "metadata",
                f"'metadata' exceeds maximum depth of {MAX_METADATA_DEPTH}.",
            )
        if isinstance(node, dict):
            cleaned: dict[str, Any] = {}
            for raw_k, raw_v in node.items():
                if not isinstance(raw_k, str):
                    continue
                k = raw_k.strip()
                if not k or _is_sensitive_key(k):
                    continue
                counter["keys"] += 1
                if counter["keys"] > MAX_METADATA_TOTAL_KEYS:
                    raise ChangeIngestionValidationError(
                        "metadata",
                        f"'metadata' exceeds maximum total key count of {MAX_METADATA_TOTAL_KEYS}.",
                    )
                cleaned[k[:128]] = _walk(raw_v, depth + 1)
            return cleaned
        if isinstance(node, list):
            return [_walk(item, depth + 1) for item in node[:50]]
        if isinstance(node, bool) or node is None or isinstance(node, int):
            return node
        if isinstance(node, float):
            if not math.isfinite(node):
                raise ChangeIngestionValidationError(
                    "metadata",
                    "'metadata' cannot contain non-finite floating-point values.",
                )
            return node
        if isinstance(node, str):
            sanitized_str = CONTROL_CHAR_RE.sub("", node)
            return sanitized_str[:MAX_METADATA_STRING_LEN]
        return str(node)[:MAX_METADATA_STRING_LEN]

    return _walk(raw_metadata, 0)


def _clean_optional_str(
    value: Any,
    *,
    field: str,
    max_len: int,
    allow_newlines: bool = False,
) -> str:
    if value is None:
        return ""
    if not isinstance(value, str):
        raise ChangeIngestionValidationError(field, f"'{field}' must be a string.")
    cleaned = value.strip()
    if allow_newlines:
        cleaned = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", "", cleaned)
    else:
        cleaned = CONTROL_CHAR_RE.sub("", cleaned)
    if len(cleaned) > max_len:
        raise ChangeIngestionValidationError(
            field,
            f"'{field}' must not exceed {max_len} characters.",
        )
    return cleaned


def _parse_targets(data: dict[str, Any]) -> tuple[NormalizedServiceTarget, ...]:
    raw_list = data.get("affected_services")
    if raw_list is not None:
        if not isinstance(raw_list, list) or not raw_list:
            raise ChangeIngestionValidationError(
                "affected_services",
                "'affected_services' must be a non-empty JSON array.",
            )
        if len(raw_list) > MAX_AFFECTED_SERVICES_PER_EVENT:
            raise ChangeIngestionValidationError(
                "affected_services",
                f"'affected_services' cannot exceed {MAX_AFFECTED_SERVICES_PER_EVENT} entries.",
            )
        targets: list[NormalizedServiceTarget] = []
        seen: set[tuple[str, str | None]] = set()
        for idx, entry in enumerate(raw_list):
            if not isinstance(entry, dict):
                raise ChangeIngestionValidationError(
                    f"affected_services[{idx}]",
                    "Each entry in 'affected_services' must be a JSON object.",
                )
            raw_svc = entry.get("service") or entry.get("service_id") or entry.get("service_slug")
            svc = _clean_optional_str(raw_svc, field=f"affected_services[{idx}].service", max_len=128)
            if not svc:
                raise ChangeIngestionValidationError(
                    f"affected_services[{idx}].service",
                    "Each affected service entry must specify 'service' (slug or UUID).",
                )
            raw_env = (
                entry.get("environment")
                or entry.get("environment_id")
                or entry.get("environment_slug")
            )
            env = _clean_optional_str(
                raw_env,
                field=f"affected_services[{idx}].environment",
                max_len=128,
            ) or None
            pair = (svc.lower(), env.lower() if env else None)
            if pair not in seen:
                seen.add(pair)
                targets.append(NormalizedServiceTarget(service=svc, environment=env))
        return tuple(targets)

    raw_svc = data.get("service") or data.get("service_id") or data.get("service_slug")
    svc = _clean_optional_str(raw_svc, field="service", max_len=128)
    raw_env = data.get("environment") or data.get("environment_id") or data.get("environment_slug")
    env = _clean_optional_str(raw_env, field="environment", max_len=128) or None
    if not svc:
        if env:
            raise ChangeIngestionValidationError(
                "service",
                "'service' is required when 'environment' is specified.",
            )
        return ()
    return (NormalizedServiceTarget(service=svc, environment=env),)


def _validate_timestamp_bounds(dt: datetime, *, field: str, now: datetime) -> None:
    earliest = now - timedelta(days=MAX_EVENT_PAST_DAYS)
    latest = now + timedelta(seconds=MAX_EVENT_FUTURE_SECONDS)
    if dt < earliest or dt > latest:
        raise ChangeIngestionValidationError(
            field,
            (
                f"'{field}' must be within the last {MAX_EVENT_PAST_DAYS} days and "
                f"no more than {MAX_EVENT_FUTURE_SECONDS} seconds in the future."
            ),
        )


def _reject_non_finite_constant(token: str) -> Any:
    raise ChangeIngestionValidationError(
        "payload",
        f"Non-standard JSON constant '{token}' is not permitted.",
    )


def normalize_webhook_payload(
    *,
    raw_bytes: bytes,
    content_type: str,
    now: datetime | None = None,
    max_bytes: int = MAX_CHANGE_WEBHOOK_PAYLOAD_BYTES,
) -> NormalizedChangeWebhookEvent:
    """Validate and normalize a raw CI/CD webhook request body."""
    media_type = (content_type or "").split(";", 1)[0].strip().lower()
    if media_type != "application/json":
        raise ChangeIngestionValidationError(
            "content_type",
            "Unsupported Content-Type; 'application/json' is required.",
            status_code=415,
            code="unsupported_media_type",
        )

    if len(raw_bytes) > max_bytes:
        raise ChangeIngestionValidationError(
            "payload",
            f"Webhook payload exceeds maximum allowed size of {max_bytes} bytes.",
            status_code=413,
            code="payload_too_large",
        )
    if not raw_bytes or not raw_bytes.strip():
        raise ChangeIngestionValidationError("payload", "Request body must not be empty.")

    try:
        decoded = raw_bytes.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ChangeIngestionValidationError(
            "payload",
            "Request body must be valid UTF-8 encoded JSON.",
        ) from exc

    try:
        data = json.loads(decoded, parse_constant=_reject_non_finite_constant)
    except ChangeIngestionValidationError:
        raise
    except (ValueError, TypeError) as exc:
        raise ChangeIngestionValidationError("payload", "Malformed JSON payload.") from exc

    if not isinstance(data, dict):
        raise ChangeIngestionValidationError("payload", "JSON payload root must be an object.")
    _check_json_depth(data)

    reference_now = (now or datetime.now(UTC)).astimezone(UTC)

    raw_provider = data.get("provider") if "provider" in data else data.get("source")
    if raw_provider is None:
        raise ChangeIngestionValidationError(
            "provider",
            "'provider' (or 'source') is required.",
        )
    provider = normalize_provider(raw_provider, field="provider")

    raw_event_id = (
        data.get("external_event_id")
        if data.get("external_event_id") is not None
        else data.get("event_id")
        if data.get("event_id") is not None
        else data.get("deployment_id")
        if data.get("deployment_id") is not None
        else data.get("delivery_id")
    )
    external_event_id = _clean_optional_str(
        raw_event_id,
        field="event_id",
        max_len=MAX_EXTERNAL_EVENT_ID_LEN,
    )
    if not external_event_id:
        raise ChangeIngestionValidationError(
            "event_id",
            "'event_id' (or 'external_event_id' / 'deployment_id' / 'delivery_id') is required.",
        )

    change_type, is_rollback = normalize_change_type(data.get("change_type") or data.get("type"))
    default_status = "rolled_back" if is_rollback else "completed"
    change_status = normalize_change_status(data.get("status"), default_status=default_status)

    raw_event_ts = (
        data.get("event_timestamp")
        if data.get("event_timestamp") is not None
        else data.get("timestamp")
        if data.get("timestamp") is not None
        else data.get("occurred_at")
    )
    raw_started_at = data.get("started_at")
    if raw_started_at is None and raw_event_ts is None:
        raise ChangeIngestionValidationError(
            "started_at",
            "'started_at' (or 'timestamp' / 'event_timestamp' / 'occurred_at') is required.",
        )

    started_at = (
        parse_timestamp_value(raw_started_at, field="started_at")
        if raw_started_at is not None
        else parse_timestamp_value(raw_event_ts, field="timestamp")
    )
    event_timestamp = (
        parse_timestamp_value(raw_event_ts, field="event_timestamp")
        if raw_event_ts is not None
        else started_at
    )
    _validate_timestamp_bounds(started_at, field="started_at", now=reference_now)
    _validate_timestamp_bounds(event_timestamp, field="event_timestamp", now=reference_now)

    completed_at = (
        parse_timestamp_value(data["completed_at"], field="completed_at")
        if data.get("completed_at") is not None
        else None
    )
    rolled_back_at = (
        parse_timestamp_value(data["rolled_back_at"], field="rolled_back_at")
        if data.get("rolled_back_at") is not None
        else None
    )
    if completed_at is not None:
        if completed_at < started_at:
            raise ChangeIngestionValidationError(
                "completed_at",
                "'completed_at' must be greater than or equal to 'started_at'.",
            )
        _validate_timestamp_bounds(completed_at, field="completed_at", now=reference_now)
    if rolled_back_at is not None:
        if rolled_back_at < started_at:
            raise ChangeIngestionValidationError(
                "rolled_back_at",
                "'rolled_back_at' must be greater than or equal to 'started_at'.",
            )
        _validate_timestamp_bounds(rolled_back_at, field="rolled_back_at", now=reference_now)

    release_identifier = _clean_optional_str(
        data.get("release_identifier") or data.get("release") or data.get("version"),
        field="release_identifier",
        max_len=MAX_RELEASE_IDENTIFIER_LEN,
    )
    commit_sha = _clean_optional_str(
        data.get("commit_sha") or data.get("commit") or data.get("revision"),
        field="commit_sha",
        max_len=MAX_COMMIT_SHA_LEN,
    )
    if commit_sha and not COMMIT_SHA_RE.fullmatch(commit_sha):
        raise ChangeIngestionValidationError(
            "commit_sha",
            f"'commit_sha' must be 4-{MAX_COMMIT_SHA_LEN} valid revision characters.",
        )

    raw_url = (
        data.get("deployment_url")
        if data.get("deployment_url") is not None
        else data.get("url")
        if data.get("url") is not None
        else data.get("run_url")
    )
    deployment_url = validate_deployment_url(raw_url, field="deployment_url")

    targets = _parse_targets(data)

    raw_title = data.get("title")
    title = _clean_optional_str(raw_title, field="title", max_len=MAX_TITLE_LEN)
    if not title:
        target_label = targets[0].service if targets else provider
        ref_label = release_identifier or (commit_sha[:12] if commit_sha else external_event_id[:24])
        pretty_type = change_type.replace("_", " ").title()
        title = f"{pretty_type}: {target_label} ({ref_label})"[:MAX_TITLE_LEN]

    description = _clean_optional_str(
        data.get("description") or data.get("summary"),
        field="description",
        max_len=MAX_DESCRIPTION_LEN,
        allow_newlines=True,
    )
    initiator_label = _clean_optional_str(
        data.get("initiator_label") or data.get("initiator") or data.get("actor"),
        field="initiator_label",
        max_len=MAX_INITIATOR_LABEL_LEN,
    ) or f"{provider} (webhook)"[:MAX_INITIATOR_LABEL_LEN]

    rollback_reference = _clean_optional_str(
        data.get("rollback_reference"),
        field="rollback_reference",
        max_len=MAX_ROLLBACK_REFERENCE_LEN,
    )

    raw_auto_analyze = data.get("auto_analyze", True)
    if not isinstance(raw_auto_analyze, bool):
        raise ChangeIngestionValidationError(
            "auto_analyze",
            "'auto_analyze' must be a boolean.",
        )

    metadata = sanitize_change_metadata(data.get("metadata"))

    return NormalizedChangeWebhookEvent(
        provider=provider,
        external_event_id=external_event_id,
        title=title,
        description=description,
        change_type=change_type,
        status=change_status,
        started_at=started_at,
        completed_at=completed_at,
        rolled_back_at=rolled_back_at,
        event_timestamp=event_timestamp,
        release_identifier=release_identifier,
        commit_sha=commit_sha,
        deployment_url=deployment_url,
        initiator_label=initiator_label,
        rollback_reference=rollback_reference,
        affected_services=targets,
        auto_analyze=raw_auto_analyze,
        metadata=metadata,
    )
