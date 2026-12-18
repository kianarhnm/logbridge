"""Spec-compliant OpenTelemetry OTLP/HTTP decoder, normalizer, and response serializer.

Supports:
- `application/x-protobuf` via official `opentelemetry-proto` + `protobuf` messages
- `application/json` following the official OTLP/HTTP JSON Protobuf mapping
- Bounded gzip decompression (`MAX_OTLP_PAYLOAD_BYTES` guard)
- Nanosecond timestamp validation within LogBridge bounded replay/skew windows
- OTLP severity number & text normalization into LogEvent.Severity
- Gauge & Sum (Counter) metric data point normalization, plus explicit reporting
  of unsupported metric aggregation types (Histogram, ExponentialHistogram, Summary)
  via OTLP `partialSuccess`.
"""

from __future__ import annotations

import base64
import hashlib
import json
import math
import re
import zlib
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

from rest_framework import status as drf_status
from rest_framework.exceptions import APIException, ValidationError

from apps.integrations.validators import MAX_OTEL_ATTRIBUTE_LIMIT
from apps.telemetry.models import (
    MAX_LOG_MESSAGE_LENGTH,
    MAX_METRIC_ATTRIBUTES,
    MAX_METRIC_NAME_LENGTH,
    MAX_METRIC_UNIT_LENGTH,
    MAX_OTLP_JSON_KEYS,
    MAX_OTLP_PAYLOAD_BYTES,
    MAX_TIMESTAMP_FUTURE_SKEW_SECONDS,
    MAX_TIMESTAMP_PAST_AGE_DAYS,
    LogEvent,
    MetricSeries,
    TraceSpan,
)
from apps.telemetry.services import _reject_nonstandard_json_constant, _sanitize_attributes

MAX_OTLP_JSON_DEPTH = 24
MAX_OTLP_LOGS_PER_BATCH = 500
MAX_OTLP_METRICS_PER_BATCH = 200
MAX_OTLP_POINTS_PER_BATCH = 2000
MAX_OTLP_SPANS_PER_BATCH = 500

OTLP_PROTOBUF_CT = "application/x-protobuf"
OTLP_PROTOBUF_CT_ALIASES = frozenset({"application/x-protobuf", "application/protobuf"})
OTLP_JSON_CT = "application/json"
_HEX_RE = re.compile(r"^[0-9a-fA-F]+$")


class OtlpPayloadTooLargeError(APIException):
    status_code = drf_status.HTTP_413_REQUEST_ENTITY_TOO_LARGE
    default_detail = f"OTLP payload exceeds maximum allowed size of {MAX_OTLP_PAYLOAD_BYTES} bytes."
    default_code = "payload_too_large"


class OtlpUnsupportedMediaTypeError(APIException):
    status_code = drf_status.HTTP_415_UNSUPPORTED_MEDIA_TYPE
    default_detail = (
        "Unsupported Content-Type or Content-Encoding; 'application/x-protobuf' "
        "or 'application/json' (optionally gzip-encoded) is required."
    )
    default_code = "unsupported_media_type"


@dataclass(slots=True)
class NormalizedOtlpLogRecord:
    occurred_at: datetime
    severity: str
    message: str
    event_type: str
    source_event_id: str
    attributes: dict[str, Any]
    resource_attributes: dict[str, Any]
    scope_info: dict[str, Any]
    trace_id: str = ""
    span_id: str = ""


@dataclass(slots=True)
class NormalizedOtlpMetricPoint:
    metric_name: str
    description: str
    unit: str
    metric_type: str
    temporality: str
    is_monotonic: bool
    timestamp: datetime
    start_timestamp: datetime | None
    value: float
    value_type: str
    attributes: dict[str, Any]
    resource_attributes: dict[str, Any]
    scope_info: dict[str, Any]


@dataclass(slots=True)
class DecodedOtlpLogsBatch:
    content_type: str
    payload_bytes: int
    payload_hash: str
    records: list[NormalizedOtlpLogRecord] = field(default_factory=list)
    rejected_count: int = 0
    rejection_reasons: list[str] = field(default_factory=list)
    summary_payload: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class DecodedOtlpMetricsBatch:
    content_type: str
    payload_bytes: int
    payload_hash: str
    points: list[NormalizedOtlpMetricPoint] = field(default_factory=list)
    rejected_count: int = 0
    rejection_reasons: list[str] = field(default_factory=list)
    summary_payload: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class NormalizedOtlpTraceSpan:
    trace_id: str
    span_id: str
    parent_span_id: str
    name: str
    kind: str
    status_code: str
    status_message: str
    started_at: datetime
    ended_at: datetime
    duration_ms: float
    attributes: dict[str, Any]
    resource_attributes: dict[str, Any]
    scope_info: dict[str, Any]


@dataclass(slots=True)
class DecodedOtlpTracesBatch:
    content_type: str
    payload_bytes: int
    payload_hash: str
    spans: list[NormalizedOtlpTraceSpan] = field(default_factory=list)
    rejected_count: int = 0
    rejection_reasons: list[str] = field(default_factory=list)
    summary_payload: dict[str, Any] = field(default_factory=dict)


def _decode_request_bytes(
    *,
    content_type: str,
    raw_body: bytes,
    content_encoding: str = "",
) -> tuple[str, bytes, int, str]:
    normalized_ct = (content_type or "").split(";", 1)[0].strip().lower()
    if normalized_ct in OTLP_PROTOBUF_CT_ALIASES:
        normalized_ct = OTLP_PROTOBUF_CT
    elif normalized_ct != OTLP_JSON_CT:
        raise OtlpUnsupportedMediaTypeError()

    if raw_body is None or len(raw_body) == 0:
        raise ValidationError({"payload": ["OTLP request body cannot be empty."]})
    if len(raw_body) > MAX_OTLP_PAYLOAD_BYTES:
        raise OtlpPayloadTooLargeError()

    encoding = (content_encoding or "").strip().lower()
    decoded_bytes = raw_body
    if encoding == "gzip":
        decompressor = zlib.decompressobj(16 + zlib.MAX_WBITS)
        try:
            chunk = decompressor.decompress(raw_body, MAX_OTLP_PAYLOAD_BYTES + 1)
            if len(chunk) > MAX_OTLP_PAYLOAD_BYTES or decompressor.unconsumed_tail:
                raise OtlpPayloadTooLargeError()
            tail = decompressor.flush(MAX_OTLP_PAYLOAD_BYTES - len(chunk) + 1)
            decoded_bytes = chunk + tail
            if len(decoded_bytes) > MAX_OTLP_PAYLOAD_BYTES:
                raise OtlpPayloadTooLargeError()
        except zlib.error as exc:
            raise ValidationError(
                {"payload": [f"Malformed gzip OTLP request body: {exc}"]},
                code="invalid_gzip_payload",
            ) from exc
    elif encoding and encoding != "identity":
        raise OtlpUnsupportedMediaTypeError()

    if len(decoded_bytes) == 0:
        raise ValidationError({"payload": ["OTLP request body cannot be empty."]})

    payload_hash = hashlib.sha256(decoded_bytes).hexdigest()
    return normalized_ct, decoded_bytes, len(decoded_bytes), payload_hash


def _validate_otlp_json_structure(
    value: Any,
    *,
    depth: int = 1,
    key_budget: list[int] | None = None,
) -> None:
    if key_budget is None:
        key_budget = [MAX_OTLP_JSON_KEYS]
    if depth > MAX_OTLP_JSON_DEPTH:
        raise ValidationError(
            {"payload": [f"OTLP JSON depth exceeds maximum of {MAX_OTLP_JSON_DEPTH}."]}
        )
    if isinstance(value, dict):
        key_budget[0] -= len(value)
        if key_budget[0] < 0:
            raise ValidationError(
                {"payload": [f"OTLP JSON key count exceeds maximum of {MAX_OTLP_JSON_KEYS}."]}
            )
        for child in value.values():
            _validate_otlp_json_structure(child, depth=depth + 1, key_budget=key_budget)
    elif isinstance(value, list):
        for child in value:
            _validate_otlp_json_structure(child, depth=depth + 1, key_budget=key_budget)


def _extract_json_any_value(raw_val: Any) -> Any:
    if not isinstance(raw_val, dict):
        return raw_val
    if "stringValue" in raw_val:
        return str(raw_val["stringValue"])
    if "boolValue" in raw_val:
        return bool(raw_val["boolValue"])
    if "intValue" in raw_val:
        raw_int = raw_val["intValue"]
        try:
            return int(raw_int)
        except (TypeError, ValueError):
            return str(raw_int)
    if "doubleValue" in raw_val:
        val = float(raw_val["doubleValue"])
        return val if math.isfinite(val) else None
    if "bytesValue" in raw_val:
        raw_b64 = raw_val["bytesValue"]
        if not isinstance(raw_b64, str):
            return ""
        try:
            return base64.b64decode(raw_b64.encode("ascii"), validate=True).hex()
        except Exception:
            return str(raw_b64)
    if "arrayValue" in raw_val and isinstance(raw_val["arrayValue"], dict):
        return [_extract_json_any_value(v) for v in raw_val["arrayValue"].get("values", [])]
    if "kvlistValue" in raw_val and isinstance(raw_val["kvlistValue"], dict):
        return _extract_json_kv_list(raw_val["kvlistValue"].get("values", []))
    return ""


def _normalize_otel_hex_id(raw_id: Any, *, max_len: int, strict: bool = False) -> str:
    """Normalize Protobuf bytes or OTLP JSON hex trace/span IDs, dropping empty or all-zero IDs."""
    if raw_id is None or raw_id == "" or raw_id == b"" or raw_id == bytearray():
        return ""
    if not strict and not raw_id:
        return ""
    if isinstance(raw_id, bytes | bytearray):
        if strict and len(raw_id) != max_len // 2:
            raise ValueError(
                f"Invalid OTLP trace/span ID byte length {len(raw_id)}; expected {max_len // 2} bytes."
            )
        if all(b == 0 for b in raw_id):
            return ""
        return bytes(raw_id).hex().lower()[:max_len]
    if strict and not isinstance(raw_id, str):
        raise ValueError("Invalid OTLP trace/span ID; expected hex string or bytes.")
    cleaned = str(raw_id).strip()
    if not cleaned:
        return ""
    if _HEX_RE.match(cleaned):
        if strict and len(cleaned) > max_len:
            raise ValueError(
                f"Invalid OTLP trace/span ID length {len(cleaned)}; expected at most {max_len} hex characters."
            )
        lowered = cleaned.lower()[:max_len]
        return "" if set(lowered) <= {"0"} else lowered
    # ProtoJSON emitters may occasionally send base64 for bytes fields
    try:
        decoded = base64.b64decode(cleaned.encode("ascii"), validate=True)
        if strict and len(decoded) != max_len // 2:
            raise ValueError(
                f"Invalid OTLP trace/span ID base64 length; expected {max_len // 2} bytes."
            )
        if not decoded or all(b == 0 for b in decoded):
            return ""
        return decoded.hex().lower()[:max_len]
    except Exception as exc:
        if strict:
            raise ValueError("Invalid OTLP trace/span ID; expected hex or base64 bytes.") from exc
        return cleaned[:max_len]


def _extract_json_kv_list(kv_items: Any) -> dict[str, Any]:
    if not isinstance(kv_items, list):
        return {}
    result: dict[str, Any] = {}
    for entry in kv_items:
        if not isinstance(entry, dict):
            continue
        key = str(entry.get("key") or "").strip()
        if not key:
            continue
        result[key] = _extract_json_any_value(entry.get("value"))
    return result


def _extract_proto_any_value(any_val: Any) -> Any:
    which = any_val.WhichOneof("value")
    if which == "string_value":
        return any_val.string_value
    if which == "bool_value":
        return bool(any_val.bool_value)
    if which == "int_value":
        return int(any_val.int_value)
    if which == "double_value":
        val = float(any_val.double_value)
        return val if math.isfinite(val) else None
    if which == "bytes_value":
        return any_val.bytes_value.hex()
    if which == "array_value":
        return [_extract_proto_any_value(v) for v in any_val.array_value.values]
    if which == "kvlist_value":
        return _extract_proto_kv_list(any_val.kvlist_value.values)
    return ""


def _extract_proto_kv_list(kv_items: Any) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for entry in kv_items:
        key = (entry.key or "").strip()
        if key:
            result[key] = _extract_proto_any_value(entry.value)
    return result


def _bound_attributes(
    raw_attrs: dict[str, Any],
    *,
    max_count: int = MAX_METRIC_ATTRIBUTES,
) -> dict[str, Any]:
    sanitized = _sanitize_attributes(raw_attrs)
    bounded: dict[str, Any] = {}
    for key in sorted(sanitized.keys()):
        if len(bounded) >= max_count:
            break
        clean_key = key[:64]
        val = sanitized[key]
        if isinstance(val, str):
            bounded[clean_key] = val[:256]
        elif isinstance(val, int | bool):
            bounded[clean_key] = val
        elif isinstance(val, float):
            if math.isfinite(val):
                bounded[clean_key] = val
        elif isinstance(val, list | dict):
            serialized = json.dumps(val, sort_keys=True, ensure_ascii=True)[:256]
            bounded[clean_key] = serialized
    return bounded


def _parse_unix_nano(raw_nano: Any, *, now: datetime, fallback: datetime | None = None) -> datetime:
    if raw_nano is None or raw_nano == "" or raw_nano == 0 or raw_nano == "0":
        if fallback is not None:
            return fallback
        raise ValueError("Missing OTLP nanosecond timestamp.")
    if isinstance(raw_nano, bool):
        raise ValueError("Invalid boolean nanosecond timestamp.")
    try:
        ns = int(raw_nano)
    except (TypeError, ValueError) as exc:
        raise ValueError("OTLP timestamp must be an integer nanosecond epoch.") from exc
    if ns <= 0:
        if fallback is not None:
            return fallback
        raise ValueError("OTLP timestamp must be positive.")

    sec, rem_ns = divmod(ns, 1_000_000_000)
    try:
        parsed = datetime.fromtimestamp(sec, tz=UTC).replace(
            microsecond=rem_ns // 1_000
        )
    except (OverflowError, OSError, ValueError) as exc:
        raise ValueError("OTLP nanosecond timestamp out of valid range.") from exc

    min_allowed = now - timedelta(days=MAX_TIMESTAMP_PAST_AGE_DAYS)
    max_allowed = now + timedelta(seconds=MAX_TIMESTAMP_FUTURE_SKEW_SECONDS)
    if parsed < min_allowed or parsed > max_allowed:
        raise ValueError(
            f"OTLP timestamp falls outside allowed window (-{MAX_TIMESTAMP_PAST_AGE_DAYS}d to +{MAX_TIMESTAMP_FUTURE_SKEW_SECONDS}s)."
        )
    return parsed


def _map_otlp_severity(*, severity_number: Any, severity_text: Any) -> str:
    text = (str(severity_text).strip().lower() if isinstance(severity_text, str) else "")
    if text:
        if text in {"fatal", "critical", "crit", "emerg", "alert"}:
            return LogEvent.Severity.CRITICAL
        if text.startswith("err"):
            return LogEvent.Severity.ERROR
        if text.startswith("warn"):
            return LogEvent.Severity.WARNING
        if text.startswith("info"):
            return LogEvent.Severity.INFO
        if text.startswith("debug") or text.startswith("trace"):
            return LogEvent.Severity.DEBUG

    num: int | None = None
    if isinstance(severity_number, int) and not isinstance(severity_number, bool):
        num = severity_number
    elif isinstance(severity_number, str):
        upper = severity_number.strip().upper()
        if upper.isdigit():
            num = int(upper)
        elif "FATAL" in upper:
            return LogEvent.Severity.CRITICAL
        elif "ERROR" in upper:
            return LogEvent.Severity.ERROR
        elif "WARN" in upper:
            return LogEvent.Severity.WARNING
        elif "INFO" in upper:
            return LogEvent.Severity.INFO
        elif "DEBUG" in upper or "TRACE" in upper:
            return LogEvent.Severity.DEBUG

    if num is not None and num > 0:
        if num >= 21:
            return LogEvent.Severity.CRITICAL
        if num >= 17:
            return LogEvent.Severity.ERROR
        if num >= 13:
            return LogEvent.Severity.WARNING
        if num >= 9:
            return LogEvent.Severity.INFO
        return LogEvent.Severity.DEBUG

    return LogEvent.Severity.INFO


def _stringify_log_body(body_val: Any) -> str:
    if body_val is None:
        return ""
    if isinstance(body_val, str):
        return body_val.strip()
    if isinstance(body_val, int | float | bool):
        return str(body_val)
    return json.dumps(body_val, sort_keys=True, ensure_ascii=True)


def _normalize_temporality(raw_temp: Any) -> str:
    if isinstance(raw_temp, int) and not isinstance(raw_temp, bool):
        if raw_temp == 1:
            return MetricSeries.Temporality.DELTA
        if raw_temp == 2:
            return MetricSeries.Temporality.CUMULATIVE
        return MetricSeries.Temporality.UNSPECIFIED
    if isinstance(raw_temp, str):
        upper = raw_temp.strip().upper()
        if "DELTA" in upper:
            return MetricSeries.Temporality.DELTA
        if "CUMULATIVE" in upper:
            return MetricSeries.Temporality.CUMULATIVE
    return MetricSeries.Temporality.UNSPECIFIED


def _get_protobuf_modules() -> tuple[Any, Any]:
    """Import official OpenTelemetry Protobuf classes strictly on demand."""
    try:
        from google.protobuf.message import DecodeError
        from opentelemetry.proto.collector.logs.v1 import logs_service_pb2
        from opentelemetry.proto.collector.metrics.v1 import metrics_service_pb2
    except ImportError as exc:
        raise APIException(
            detail=(
                "OpenTelemetry Protobuf runtime dependencies ('opentelemetry-proto' and 'protobuf') "
                "are not installed in this environment."
            ),
            code="protobuf_runtime_unavailable",
        ) from exc
    return DecodeError, (logs_service_pb2, metrics_service_pb2)


def decode_otlp_logs_request(
    *,
    content_type: str,
    raw_body: bytes,
    content_encoding: str = "",
    now: datetime | None = None,
    max_attributes: int = 32,
) -> DecodedOtlpLogsBatch:
    """Decode an OTLP/HTTP Logs export request (Protobuf or official OTLP JSON)."""
    resolved_now = (now or datetime.now(tz=UTC)).astimezone(UTC)
    normalized_ct, decoded_bytes, payload_bytes, payload_hash = _decode_request_bytes(
        content_type=content_type,
        raw_body=raw_body,
        content_encoding=content_encoding,
    )

    batch = DecodedOtlpLogsBatch(
        content_type=normalized_ct,
        payload_bytes=payload_bytes,
        payload_hash=payload_hash,
    )

    total_seen = 0
    if normalized_ct == OTLP_PROTOBUF_CT:
        DecodeError, (logs_service_pb2, _) = _get_protobuf_modules()
        pb_req = logs_service_pb2.ExportLogsServiceRequest()
        try:
            pb_req.ParseFromString(decoded_bytes)
        except DecodeError as exc:
            raise ValidationError(
                {"payload": [f"Malformed OTLP Protobuf logs payload: {exc}"]},
                code="invalid_otlp_protobuf",
            ) from exc

        for res_logs in pb_req.resource_logs:
            res_attrs = _bound_attributes(
                _extract_proto_kv_list(res_logs.resource.attributes),
                max_count=max_attributes,
            )
            for scope_logs in res_logs.scope_logs:
                scope_info = {
                    "name": (scope_logs.scope.name or "")[:120],
                    "version": (scope_logs.scope.version or "")[:64],
                }
                for rec in scope_logs.log_records:
                    total_seen += 1
                    if total_seen > MAX_OTLP_LOGS_PER_BATCH:
                        raise ValidationError(
                            {"payload": [f"OTLP logs batch exceeds limit of {MAX_OTLP_LOGS_PER_BATCH} records."]},
                            code="batch_limit_exceeded",
                        )
                    try:
                        occurred_at = _parse_unix_nano(
                            rec.time_unix_nano or rec.observed_time_unix_nano,
                            now=resolved_now,
                            fallback=resolved_now,
                        )
                        body_str = _stringify_log_body(_extract_proto_any_value(rec.body))
                        if not body_str:
                            raise ValueError("Log record body cannot be empty.")
                        if len(body_str) > MAX_LOG_MESSAGE_LENGTH:
                            body_str = body_str[:MAX_LOG_MESSAGE_LENGTH]

                        rec_attrs = _bound_attributes(
                            _extract_proto_kv_list(rec.attributes),
                            max_count=max_attributes,
                        )
                        trace_hex = _normalize_otel_hex_id(rec.trace_id, max_len=32)
                        span_hex = _normalize_otel_hex_id(rec.span_id, max_len=16)
                        if trace_hex:
                            rec_attrs["otel.trace_id"] = trace_hex
                        if span_hex:
                            rec_attrs["otel.span_id"] = span_hex
                        if scope_info["name"]:
                            rec_attrs.setdefault("otel.scope.name", scope_info["name"])
                        if res_attrs:
                            rec_attrs["otel.resource"] = res_attrs

                        event_type = (
                            str(rec_attrs.get("event.name") or scope_info["name"] or "otel.log").strip()[:120]
                            or "otel.log"
                        )
                        severity = _map_otlp_severity(
                            severity_number=int(rec.severity_number),
                            severity_text=rec.severity_text,
                        )
                        source_event_id = (
                            str(rec_attrs.get("log.id") or rec_attrs.get("event.id") or "")[:255]
                        )
                        batch.records.append(
                            NormalizedOtlpLogRecord(
                                occurred_at=occurred_at,
                                severity=severity,
                                message=body_str,
                                event_type=event_type,
                                source_event_id=source_event_id,
                                attributes=rec_attrs,
                                resource_attributes=res_attrs,
                                scope_info=scope_info,
                                trace_id=trace_hex,
                                span_id=span_hex,
                            )
                        )
                    except ValueError as exc:
                        batch.rejected_count += 1
                        if len(batch.rejection_reasons) < 5:
                            batch.rejection_reasons.append(str(exc))

        batch.summary_payload = {
            "protocol": "otlp_http_protobuf",
            "signal": "logs",
            "resource_logs_count": len(pb_req.resource_logs),
            "accepted_log_records": len(batch.records),
            "rejected_log_records": batch.rejected_count,
        }
        return batch

    # OTLP JSON
    try:
        parsed = json.loads(
            decoded_bytes.decode("utf-8"),
            parse_constant=_reject_nonstandard_json_constant,
        )
    except (UnicodeDecodeError, ValueError) as exc:
        raise ValidationError(
            {"payload": [f"Malformed OTLP JSON payload: {exc}"]},
            code="malformed_otlp_json",
        ) from exc

    if not isinstance(parsed, dict) or not isinstance(parsed.get("resourceLogs"), list):
        raise ValidationError(
            {
                "payload": [
                    "Invalid OTLP JSON logs schema: root object must include a 'resourceLogs' list."
                ]
            },
            code="invalid_otlp_schema",
        )
    _validate_otlp_json_structure(parsed)

    resource_logs = parsed["resourceLogs"]
    for res_entry in resource_logs:
        if not isinstance(res_entry, dict):
            batch.rejected_count += 1
            batch.rejection_reasons.append("Malformed resourceLogs entry.")
            continue
        res_obj = res_entry.get("resource") if isinstance(res_entry.get("resource"), dict) else {}
        res_attrs = _bound_attributes(
            _extract_json_kv_list(res_obj.get("attributes", [])),
            max_count=max_attributes,
        )
        scope_logs = res_entry.get("scopeLogs")
        if not isinstance(scope_logs, list):
            continue
        for scope_entry in scope_logs:
            if not isinstance(scope_entry, dict):
                continue
            scope_obj = scope_entry.get("scope") if isinstance(scope_entry.get("scope"), dict) else {}
            scope_info = {
                "name": str(scope_obj.get("name") or "")[:120],
                "version": str(scope_obj.get("version") or "")[:64],
            }
            log_records = scope_entry.get("logRecords")
            if not isinstance(log_records, list):
                continue
            for rec in log_records:
                total_seen += 1
                if total_seen > MAX_OTLP_LOGS_PER_BATCH:
                    raise ValidationError(
                        {"payload": [f"OTLP logs batch exceeds limit of {MAX_OTLP_LOGS_PER_BATCH} records."]},
                        code="batch_limit_exceeded",
                    )
                if not isinstance(rec, dict):
                    batch.rejected_count += 1
                    batch.rejection_reasons.append("Malformed logRecord object.")
                    continue
                try:
                    raw_ts = rec.get("timeUnixNano") or rec.get("observedTimeUnixNano")
                    occurred_at = _parse_unix_nano(raw_ts, now=resolved_now, fallback=resolved_now)
                    body_str = _stringify_log_body(_extract_json_any_value(rec.get("body")))
                    if not body_str:
                        raise ValueError("Log record body cannot be empty.")
                    if len(body_str) > MAX_LOG_MESSAGE_LENGTH:
                        body_str = body_str[:MAX_LOG_MESSAGE_LENGTH]

                    rec_attrs = _bound_attributes(
                        _extract_json_kv_list(rec.get("attributes", [])),
                        max_count=max_attributes,
                    )
                    trace_hex = _normalize_otel_hex_id(rec.get("traceId"), max_len=32)
                    span_hex = _normalize_otel_hex_id(rec.get("spanId"), max_len=16)
                    if trace_hex:
                        rec_attrs["otel.trace_id"] = trace_hex
                    if span_hex:
                        rec_attrs["otel.span_id"] = span_hex
                    if scope_info["name"]:
                        rec_attrs.setdefault("otel.scope.name", scope_info["name"])
                    if res_attrs:
                        rec_attrs["otel.resource"] = res_attrs

                    event_type = (
                        str(rec_attrs.get("event.name") or scope_info["name"] or "otel.log").strip()[:120]
                        or "otel.log"
                    )
                    severity = _map_otlp_severity(
                        severity_number=rec.get("severityNumber"),
                        severity_text=rec.get("severityText"),
                    )
                    source_event_id = str(
                        rec_attrs.get("log.id") or rec_attrs.get("event.id") or ""
                    )[:255]
                    batch.records.append(
                        NormalizedOtlpLogRecord(
                            occurred_at=occurred_at,
                            severity=severity,
                            message=body_str,
                            event_type=event_type,
                            source_event_id=source_event_id,
                            attributes=rec_attrs,
                            resource_attributes=res_attrs,
                            scope_info=scope_info,
                            trace_id=trace_hex,
                            span_id=span_hex,
                        )
                    )
                except ValueError as exc:
                    batch.rejected_count += 1
                    if len(batch.rejection_reasons) < 5:
                        batch.rejection_reasons.append(str(exc))

    batch.summary_payload = {
        "protocol": "otlp_http_json",
        "signal": "logs",
        "resource_logs_count": len(resource_logs),
        "accepted_log_records": len(batch.records),
        "rejected_log_records": batch.rejected_count,
    }
    return batch


def decode_otlp_metrics_request(
    *,
    content_type: str,
    raw_body: bytes,
    content_encoding: str = "",
    now: datetime | None = None,
    max_attributes: int = MAX_METRIC_ATTRIBUTES,
) -> DecodedOtlpMetricsBatch:
    """Decode an OTLP/HTTP Metrics export request (Protobuf or official OTLP JSON)."""
    resolved_now = (now or datetime.now(tz=UTC)).astimezone(UTC)
    normalized_ct, decoded_bytes, payload_bytes, payload_hash = _decode_request_bytes(
        content_type=content_type,
        raw_body=raw_body,
        content_encoding=content_encoding,
    )

    batch = DecodedOtlpMetricsBatch(
        content_type=normalized_ct,
        payload_bytes=payload_bytes,
        payload_hash=payload_hash,
    )
    attr_cap = min(max_attributes, MAX_METRIC_ATTRIBUTES)
    metrics_seen = 0
    points_seen = 0
    resource_metrics_count = 0

    def _add_point(
        *,
        metric_name: str,
        description: str,
        unit: str,
        metric_type: str,
        temporality: str,
        is_monotonic: bool,
        raw_ts: Any,
        raw_start_ts: Any,
        raw_double: Any,
        raw_int: Any,
        raw_attrs: dict[str, Any],
        res_attrs: dict[str, Any],
        scope_info: dict[str, Any],
    ) -> None:
        nonlocal points_seen
        points_seen += 1
        if points_seen > MAX_OTLP_POINTS_PER_BATCH:
            raise ValidationError(
                {"payload": [f"OTLP metrics batch exceeds limit of {MAX_OTLP_POINTS_PER_BATCH} data points."]},
                code="batch_limit_exceeded",
            )
        try:
            clean_name = (metric_name or "").strip()
            if not clean_name:
                raise ValueError("Metric name cannot be empty.")
            clean_name = clean_name[:MAX_METRIC_NAME_LENGTH]
            ts = _parse_unix_nano(raw_ts, now=resolved_now, fallback=resolved_now)
            start_ts = (
                _parse_unix_nano(raw_start_ts, now=resolved_now, fallback=None)
                if raw_start_ts not in (None, "", 0, "0")
                else None
            )
            if raw_double is not None:
                if isinstance(raw_double, bool):
                    raise ValueError("Metric value cannot be boolean.")
                val = float(raw_double)
                if not math.isfinite(val):
                    raise ValueError(f"Metric '{clean_name}' contains non-finite numeric value.")
                val_type = "double"
            elif raw_int is not None:
                if isinstance(raw_int, bool):
                    raise ValueError("Metric value cannot be boolean.")
                val = float(int(raw_int))
                if not math.isfinite(val):
                    raise ValueError(f"Metric '{clean_name}' contains non-finite integer value.")
                val_type = "int"
            else:
                raise ValueError(f"Metric '{clean_name}' data point is missing a numeric value.")

            batch.points.append(
                NormalizedOtlpMetricPoint(
                    metric_name=clean_name,
                    description=(description or "")[:500],
                    unit=(unit or "")[:MAX_METRIC_UNIT_LENGTH],
                    metric_type=metric_type,
                    temporality=temporality,
                    is_monotonic=bool(is_monotonic),
                    timestamp=ts,
                    start_timestamp=start_ts,
                    value=val,
                    value_type=val_type,
                    attributes=_bound_attributes(raw_attrs, max_count=attr_cap),
                    resource_attributes=res_attrs,
                    scope_info=scope_info,
                )
            )
        except (TypeError, ValueError) as exc:
            batch.rejected_count += 1
            if len(batch.rejection_reasons) < 5:
                batch.rejection_reasons.append(str(exc))

    if normalized_ct == OTLP_PROTOBUF_CT:
        DecodeError, (_, metrics_service_pb2) = _get_protobuf_modules()
        pb_req = metrics_service_pb2.ExportMetricsServiceRequest()
        try:
            pb_req.ParseFromString(decoded_bytes)
        except DecodeError as exc:
            raise ValidationError(
                {"payload": [f"Malformed OTLP Protobuf metrics payload: {exc}"]},
                code="invalid_otlp_protobuf",
            ) from exc

        resource_metrics_count = len(pb_req.resource_metrics)
        for res_metrics in pb_req.resource_metrics:
            res_attrs = _bound_attributes(
                _extract_proto_kv_list(res_metrics.resource.attributes),
                max_count=attr_cap,
            )
            for scope_metrics in res_metrics.scope_metrics:
                scope_info = {
                    "name": (scope_metrics.scope.name or "")[:120],
                    "version": (scope_metrics.scope.version or "")[:64],
                }
                for metric in scope_metrics.metrics:
                    metrics_seen += 1
                    if metrics_seen > MAX_OTLP_METRICS_PER_BATCH:
                        raise ValidationError(
                            {"payload": [f"OTLP metrics batch exceeds limit of {MAX_OTLP_METRICS_PER_BATCH} metrics."]},
                            code="batch_limit_exceeded",
                        )
                    data_kind = metric.WhichOneof("data")
                    if data_kind == "gauge":
                        for dp in metric.gauge.data_points:
                            val_kind = dp.WhichOneof("value")
                            _add_point(
                                metric_name=metric.name,
                                description=metric.description,
                                unit=metric.unit,
                                metric_type=MetricSeries.MetricType.GAUGE,
                                temporality=MetricSeries.Temporality.UNSPECIFIED,
                                is_monotonic=False,
                                raw_ts=dp.time_unix_nano,
                                raw_start_ts=dp.start_time_unix_nano,
                                raw_double=dp.as_double if val_kind == "as_double" else None,
                                raw_int=dp.as_int if val_kind == "as_int" else None,
                                raw_attrs=_extract_proto_kv_list(dp.attributes),
                                res_attrs=res_attrs,
                                scope_info=scope_info,
                            )
                    elif data_kind == "sum":
                        temporality = _normalize_temporality(int(metric.sum.aggregation_temporality))
                        for dp in metric.sum.data_points:
                            val_kind = dp.WhichOneof("value")
                            _add_point(
                                metric_name=metric.name,
                                description=metric.description,
                                unit=metric.unit,
                                metric_type=MetricSeries.MetricType.SUM,
                                temporality=temporality,
                                is_monotonic=bool(metric.sum.is_monotonic),
                                raw_ts=dp.time_unix_nano,
                                raw_start_ts=dp.start_time_unix_nano,
                                raw_double=dp.as_double if val_kind == "as_double" else None,
                                raw_int=dp.as_int if val_kind == "as_int" else None,
                                raw_attrs=_extract_proto_kv_list(dp.attributes),
                                res_attrs=res_attrs,
                                scope_info=scope_info,
                            )
                    elif data_kind in {"histogram", "exponential_histogram", "summary"}:
                        unsupported_points = len(getattr(metric, data_kind).data_points) or 1
                        batch.rejected_count += unsupported_points
                        msg = (
                            f"Unsupported metric aggregation '{data_kind}' for '{metric.name}'; "
                            "only gauge and sum are supported."
                        )
                        if msg not in batch.rejection_reasons and len(batch.rejection_reasons) < 5:
                            batch.rejection_reasons.append(msg)
                    else:
                        batch.rejected_count += 1
                        if len(batch.rejection_reasons) < 5:
                            batch.rejection_reasons.append(f"Metric '{metric.name}' has no supported data field.")

        batch.summary_payload = {
            "protocol": "otlp_http_protobuf",
            "signal": "metrics",
            "resource_metrics_count": resource_metrics_count,
            "accepted_data_points": len(batch.points),
            "rejected_data_points": batch.rejected_count,
        }
        return batch

    # OTLP JSON Metrics
    try:
        parsed = json.loads(
            decoded_bytes.decode("utf-8"),
            parse_constant=_reject_nonstandard_json_constant,
        )
    except (UnicodeDecodeError, ValueError) as exc:
        raise ValidationError(
            {"payload": [f"Malformed OTLP JSON payload: {exc}"]},
            code="malformed_otlp_json",
        ) from exc

    if not isinstance(parsed, dict) or not isinstance(parsed.get("resourceMetrics"), list):
        raise ValidationError(
            {
                "payload": [
                    "Invalid OTLP JSON metrics schema: root object must include a 'resourceMetrics' list."
                ]
            },
            code="invalid_otlp_schema",
        )
    _validate_otlp_json_structure(parsed)

    resource_metrics = parsed["resourceMetrics"]
    resource_metrics_count = len(resource_metrics)
    for res_entry in resource_metrics:
        if not isinstance(res_entry, dict):
            batch.rejected_count += 1
            batch.rejection_reasons.append("Malformed resourceMetrics entry.")
            continue
        res_obj = res_entry.get("resource") if isinstance(res_entry.get("resource"), dict) else {}
        res_attrs = _bound_attributes(
            _extract_json_kv_list(res_obj.get("attributes", [])),
            max_count=attr_cap,
        )
        scope_metrics = res_entry.get("scopeMetrics")
        if not isinstance(scope_metrics, list):
            continue
        for scope_entry in scope_metrics:
            if not isinstance(scope_entry, dict):
                continue
            scope_obj = scope_entry.get("scope") if isinstance(scope_entry.get("scope"), dict) else {}
            scope_info = {
                "name": str(scope_obj.get("name") or "")[:120],
                "version": str(scope_obj.get("version") or "")[:64],
            }
            metrics_list = scope_entry.get("metrics")
            if not isinstance(metrics_list, list):
                continue
            for metric in metrics_list:
                if not isinstance(metric, dict):
                    continue
                metrics_seen += 1
                if metrics_seen > MAX_OTLP_METRICS_PER_BATCH:
                    raise ValidationError(
                        {"payload": [f"OTLP metrics batch exceeds limit of {MAX_OTLP_METRICS_PER_BATCH} metrics."]},
                        code="batch_limit_exceeded",
                    )
                metric_name = str(metric.get("name") or "")
                metric_desc = str(metric.get("description") or "")
                metric_unit = str(metric.get("unit") or "")

                if isinstance(metric.get("gauge"), dict):
                    dps = metric["gauge"].get("dataPoints")
                    if not isinstance(dps, list):
                        dps = []
                    for dp in dps:
                        if not isinstance(dp, dict):
                            batch.rejected_count += 1
                            continue
                        _add_point(
                            metric_name=metric_name,
                            description=metric_desc,
                            unit=metric_unit,
                            metric_type=MetricSeries.MetricType.GAUGE,
                            temporality=MetricSeries.Temporality.UNSPECIFIED,
                            is_monotonic=False,
                            raw_ts=dp.get("timeUnixNano"),
                            raw_start_ts=dp.get("startTimeUnixNano"),
                            raw_double=dp.get("asDouble"),
                            raw_int=dp.get("asInt"),
                            raw_attrs=_extract_json_kv_list(dp.get("attributes", [])),
                            res_attrs=res_attrs,
                            scope_info=scope_info,
                        )
                elif isinstance(metric.get("sum"), dict):
                    sum_obj = metric["sum"]
                    temporality = _normalize_temporality(sum_obj.get("aggregationTemporality"))
                    is_mono = bool(sum_obj.get("isMonotonic", False))
                    dps = sum_obj.get("dataPoints")
                    if not isinstance(dps, list):
                        dps = []
                    for dp in dps:
                        if not isinstance(dp, dict):
                            batch.rejected_count += 1
                            continue
                        _add_point(
                            metric_name=metric_name,
                            description=metric_desc,
                            unit=metric_unit,
                            metric_type=MetricSeries.MetricType.SUM,
                            temporality=temporality,
                            is_monotonic=is_mono,
                            raw_ts=dp.get("timeUnixNano"),
                            raw_start_ts=dp.get("startTimeUnixNano"),
                            raw_double=dp.get("asDouble"),
                            raw_int=dp.get("asInt"),
                            raw_attrs=_extract_json_kv_list(dp.get("attributes", [])),
                            res_attrs=res_attrs,
                            scope_info=scope_info,
                        )
                else:
                    unsupported_type = next(
                        (
                            k
                            for k in ("histogram", "exponentialHistogram", "summary")
                            if isinstance(metric.get(k), dict)
                        ),
                        "",
                    )
                    if unsupported_type:
                        dps = metric[unsupported_type].get("dataPoints")
                        cnt = len(dps) if isinstance(dps, list) and len(dps) > 0 else 1
                        batch.rejected_count += cnt
                        msg = (
                            f"Unsupported metric aggregation '{unsupported_type}' for '{metric_name}'; "
                            "only gauge and sum are supported."
                        )
                    else:
                        batch.rejected_count += 1
                        msg = f"Metric '{metric_name}' does not specify a supported 'gauge' or 'sum' payload."
                    if msg not in batch.rejection_reasons and len(batch.rejection_reasons) < 5:
                        batch.rejection_reasons.append(msg)

    batch.summary_payload = {
        "protocol": "otlp_http_json",
        "signal": "metrics",
        "resource_metrics_count": resource_metrics_count,
        "accepted_data_points": len(batch.points),
        "rejected_data_points": batch.rejected_count,
    }
    return batch


def serialize_otlp_logs_response(
    *,
    content_type: str,
    rejected_log_records: int,
    error_message: str,
) -> tuple[bytes, str]:
    """Serialize standard OTLP ExportLogsServiceResponse matching request wire format."""
    if content_type in OTLP_PROTOBUF_CT_ALIASES:
        _, (logs_service_pb2, _) = _get_protobuf_modules()
        pb_resp = logs_service_pb2.ExportLogsServiceResponse()
        if rejected_log_records > 0:
            pb_resp.partial_success.rejected_log_records = rejected_log_records
            pb_resp.partial_success.error_message = error_message[:500]
        return pb_resp.SerializeToString(), OTLP_PROTOBUF_CT

    payload: dict[str, Any] = {}
    if rejected_log_records > 0:
        payload["partialSuccess"] = {
            "rejectedLogRecords": rejected_log_records,
            "errorMessage": error_message[:500],
        }
    return json.dumps(payload).encode("utf-8"), OTLP_JSON_CT


def serialize_otlp_metrics_response(
    *,
    content_type: str,
    rejected_data_points: int,
    error_message: str,
) -> tuple[bytes, str]:
    """Serialize standard OTLP ExportMetricsServiceResponse matching request wire format."""
    if content_type in OTLP_PROTOBUF_CT_ALIASES:
        _, (_, metrics_service_pb2) = _get_protobuf_modules()
        pb_resp = metrics_service_pb2.ExportMetricsServiceResponse()
        if rejected_data_points > 0:
            pb_resp.partial_success.rejected_data_points = rejected_data_points
            pb_resp.partial_success.error_message = error_message[:500]
        return pb_resp.SerializeToString(), OTLP_PROTOBUF_CT

    payload: dict[str, Any] = {}
    if rejected_data_points > 0:
        payload["partialSuccess"] = {
            "rejectedDataPoints": rejected_data_points,
            "errorMessage": error_message[:500],
        }
    return json.dumps(payload).encode("utf-8"), OTLP_JSON_CT


def _get_trace_protobuf_modules() -> tuple[Any, Any]:
    """Import official OpenTelemetry Trace Protobuf classes on demand."""
    try:
        from google.protobuf.message import DecodeError
        from opentelemetry.proto.collector.trace.v1 import trace_service_pb2
    except ImportError as exc:
        raise APIException(
            detail=(
                "OpenTelemetry Protobuf runtime dependencies ('opentelemetry-proto' and 'protobuf') "
                "are not installed in this environment."
            ),
            code="protobuf_runtime_unavailable",
        ) from exc
    return DecodeError, trace_service_pb2


def _map_otlp_span_kind(raw_kind: Any) -> str:
    if isinstance(raw_kind, int) and not isinstance(raw_kind, bool):
        return {
            1: TraceSpan.SpanKind.INTERNAL,
            2: TraceSpan.SpanKind.SERVER,
            3: TraceSpan.SpanKind.CLIENT,
            4: TraceSpan.SpanKind.PRODUCER,
            5: TraceSpan.SpanKind.CONSUMER,
        }.get(raw_kind, TraceSpan.SpanKind.UNSPECIFIED)
    if isinstance(raw_kind, str):
        upper = raw_kind.strip().upper()
        for label in ("INTERNAL", "SERVER", "CLIENT", "PRODUCER", "CONSUMER"):
            if label in upper:
                return label.lower()
    return TraceSpan.SpanKind.UNSPECIFIED


def _map_otlp_span_status(raw_code: Any) -> str:
    if isinstance(raw_code, int) and not isinstance(raw_code, bool):
        if raw_code == 1:
            return TraceSpan.StatusCode.OK
        if raw_code == 2:
            return TraceSpan.StatusCode.ERROR
        return TraceSpan.StatusCode.UNSET
    if isinstance(raw_code, str):
        upper = raw_code.strip().upper()
        if "ERROR" in upper:
            return TraceSpan.StatusCode.ERROR
        if "OK" in upper:
            return TraceSpan.StatusCode.OK
    return TraceSpan.StatusCode.UNSET


def decode_otlp_traces_request(
    *,
    content_type: str,
    raw_body: bytes,
    content_encoding: str = "",
    now: datetime | None = None,
    max_attributes: int = 32,
) -> DecodedOtlpTracesBatch:
    """Decode an OTLP/HTTP Traces export request (Protobuf or official OTLP JSON)."""
    resolved_now = (now or datetime.now(tz=UTC)).astimezone(UTC)
    normalized_ct, decoded_bytes, payload_bytes, payload_hash = _decode_request_bytes(
        content_type=content_type,
        raw_body=raw_body,
        content_encoding=content_encoding,
    )

    batch = DecodedOtlpTracesBatch(
        content_type=normalized_ct,
        payload_bytes=payload_bytes,
        payload_hash=payload_hash,
    )
    attr_cap = max(1, min(int(max_attributes), MAX_OTEL_ATTRIBUTE_LIMIT))
    spans_seen = 0

    def _append_span(
        *,
        raw_trace_id: Any,
        raw_span_id: Any,
        raw_parent_span_id: Any,
        raw_name: Any,
        raw_kind: Any,
        raw_status_code: Any,
        raw_status_msg: Any,
        raw_start_ns: Any,
        raw_end_ns: Any,
        raw_attrs: dict[str, Any],
        res_attrs: dict[str, Any],
        scope_info: dict[str, Any],
    ) -> None:
        nonlocal spans_seen
        spans_seen += 1
        if spans_seen > MAX_OTLP_SPANS_PER_BATCH:
            raise ValidationError(
                {"payload": [f"OTLP traces batch exceeds limit of {MAX_OTLP_SPANS_PER_BATCH} spans."]},
                code="batch_limit_exceeded",
            )
        try:
            trace_hex = _normalize_otel_hex_id(raw_trace_id, max_len=32, strict=True)
            span_hex = _normalize_otel_hex_id(raw_span_id, max_len=16, strict=True)
            parent_hex = _normalize_otel_hex_id(raw_parent_span_id, max_len=16, strict=True)
            if not trace_hex or not span_hex:
                raise ValueError("Trace span requires non-empty trace_id and span_id.")
            span_name = str(raw_name or "").strip()[:255]
            if not span_name:
                raise ValueError("Trace span name cannot be blank.")

            started_at = _parse_unix_nano(raw_start_ns, now=resolved_now, fallback=None)
            ended_at = _parse_unix_nano(raw_end_ns, now=resolved_now, fallback=started_at)
            if ended_at < started_at:
                raise ValueError("Span end_time_unix_nano cannot precede start_time_unix_nano.")
            duration_ms = round(max((ended_at - started_at).total_seconds() * 1000.0, 0.0), 3)

            bounded_attrs = _bound_attributes(raw_attrs, max_count=attr_cap)
            if scope_info.get("name"):
                bounded_attrs.setdefault("otel.scope.name", scope_info["name"])

            batch.spans.append(
                NormalizedOtlpTraceSpan(
                    trace_id=trace_hex,
                    span_id=span_hex,
                    parent_span_id=parent_hex,
                    name=span_name,
                    kind=_map_otlp_span_kind(raw_kind),
                    status_code=_map_otlp_span_status(raw_status_code),
                    status_message=str(raw_status_msg or "").strip()[:512],
                    started_at=started_at,
                    ended_at=ended_at,
                    duration_ms=duration_ms,
                    attributes=bounded_attrs,
                    resource_attributes=res_attrs,
                    scope_info=scope_info,
                )
            )
        except ValueError as exc:
            batch.rejected_count += 1
            if len(batch.rejection_reasons) < 5:
                batch.rejection_reasons.append(str(exc))

    if normalized_ct == OTLP_PROTOBUF_CT:
        DecodeError, trace_service_pb2 = _get_trace_protobuf_modules()
        pb_req = trace_service_pb2.ExportTraceServiceRequest()
        try:
            pb_req.ParseFromString(decoded_bytes)
        except DecodeError as exc:
            raise ValidationError(
                {"payload": [f"Malformed OTLP Protobuf traces payload: {exc}"]},
                code="invalid_otlp_protobuf",
            ) from exc

        for res_spans in pb_req.resource_spans:
            res_attrs = _bound_attributes(
                _extract_proto_kv_list(res_spans.resource.attributes),
                max_count=attr_cap,
            )
            for scope_spans in res_spans.scope_spans:
                scope_info = {
                    "name": (scope_spans.scope.name or "")[:120],
                    "version": (scope_spans.scope.version or "")[:64],
                }
                for sp in scope_spans.spans:
                    _append_span(
                        raw_trace_id=sp.trace_id,
                        raw_span_id=sp.span_id,
                        raw_parent_span_id=sp.parent_span_id,
                        raw_name=sp.name,
                        raw_kind=int(sp.kind),
                        raw_status_code=int(sp.status.code),
                        raw_status_msg=sp.status.message,
                        raw_start_ns=sp.start_time_unix_nano,
                        raw_end_ns=sp.end_time_unix_nano,
                        raw_attrs=_extract_proto_kv_list(sp.attributes),
                        res_attrs=res_attrs,
                        scope_info=scope_info,
                    )

        batch.summary_payload = {
            "protocol": "otlp_http_protobuf",
            "signal": "traces",
            "resource_spans_count": len(pb_req.resource_spans),
            "accepted_spans": len(batch.spans),
            "rejected_spans": batch.rejected_count,
        }
        return batch

    # OTLP JSON Traces
    try:
        parsed = json.loads(
            decoded_bytes.decode("utf-8"),
            parse_constant=_reject_nonstandard_json_constant,
        )
    except (UnicodeDecodeError, ValueError) as exc:
        raise ValidationError(
            {"payload": [f"Malformed OTLP JSON payload: {exc}"]},
            code="malformed_otlp_json",
        ) from exc

    if not isinstance(parsed, dict) or not isinstance(parsed.get("resourceSpans"), list):
        raise ValidationError(
            {
                "payload": [
                    "Invalid OTLP JSON traces schema: root object must include a 'resourceSpans' list."
                ]
            },
            code="invalid_otlp_schema",
        )
    _validate_otlp_json_structure(parsed)

    resource_spans = parsed["resourceSpans"]
    for res_entry in resource_spans:
        if not isinstance(res_entry, dict):
            batch.rejected_count += 1
            if len(batch.rejection_reasons) < 5:
                batch.rejection_reasons.append("Malformed resourceSpans entry.")
            continue
        res_obj = res_entry.get("resource") if isinstance(res_entry.get("resource"), dict) else {}
        res_attrs = _bound_attributes(
            _extract_json_kv_list(res_obj.get("attributes", [])),
            max_count=attr_cap,
        )
        scope_spans = res_entry.get("scopeSpans")
        if not isinstance(scope_spans, list):
            continue
        for scope_entry in scope_spans:
            if not isinstance(scope_entry, dict):
                continue
            scope_obj = scope_entry.get("scope") if isinstance(scope_entry.get("scope"), dict) else {}
            scope_info = {
                "name": str(scope_obj.get("name") or "")[:120],
                "version": str(scope_obj.get("version") or "")[:64],
            }
            spans_list = scope_entry.get("spans")
            if not isinstance(spans_list, list):
                continue
            for sp in spans_list:
                if not isinstance(sp, dict):
                    batch.rejected_count += 1
                    continue
                status_obj = sp.get("status") if isinstance(sp.get("status"), dict) else {}
                _append_span(
                    raw_trace_id=sp.get("traceId"),
                    raw_span_id=sp.get("spanId"),
                    raw_parent_span_id=sp.get("parentSpanId"),
                    raw_name=sp.get("name"),
                    raw_kind=sp.get("kind"),
                    raw_status_code=status_obj.get("code"),
                    raw_status_msg=status_obj.get("message"),
                    raw_start_ns=sp.get("startTimeUnixNano"),
                    raw_end_ns=sp.get("endTimeUnixNano"),
                    raw_attrs=_extract_json_kv_list(sp.get("attributes", [])),
                    res_attrs=res_attrs,
                    scope_info=scope_info,
                )

    batch.summary_payload = {
        "protocol": "otlp_http_json",
        "signal": "traces",
        "resource_spans_count": len(resource_spans),
        "accepted_spans": len(batch.spans),
        "rejected_spans": batch.rejected_count,
    }
    return batch


def serialize_otlp_traces_response(
    *,
    content_type: str,
    rejected_spans: int,
    error_message: str,
) -> tuple[bytes, str]:
    """Serialize standard OTLP ExportTraceServiceResponse matching request wire format."""
    if content_type in OTLP_PROTOBUF_CT_ALIASES:
        _, trace_service_pb2 = _get_trace_protobuf_modules()
        pb_resp = trace_service_pb2.ExportTraceServiceResponse()
        if rejected_spans > 0:
            pb_resp.partial_success.rejected_spans = rejected_spans
            pb_resp.partial_success.error_message = error_message[:500]
        return pb_resp.SerializeToString(), OTLP_PROTOBUF_CT

    payload: dict[str, Any] = {}
    if rejected_spans > 0:
        payload["partialSuccess"] = {
            "rejectedSpans": rejected_spans,
            "errorMessage": error_message[:500],
        }
    return json.dumps(payload).encode("utf-8"), OTLP_JSON_CT
