"""Strict allowlisted validators for ServiceLevelObjective configuration."""

from __future__ import annotations

import math
import re
from typing import Any

from django.core.exceptions import ValidationError

from apps.alerts.validators import (
    MAX_COOLDOWN_SECONDS,
    MAX_THRESHOLD_COUNT,
    _validate_attribute_match,
    _validate_non_empty_str,
    _validate_severity_list,
    _validate_strict_int,
)
from apps.telemetry.models import (
    RESERVED_ATTRIBUTE_KEYS,
    SENSITIVE_ATTRIBUTE_SUBSTRINGS,
    LogEvent,
)

SLO_ALLOWED_WINDOW_DAYS: frozenset[int] = frozenset({7, 30, 90})
SLO_TELEMETRY_SOURCES: frozenset[str] = frozenset({"auto", "metrics", "logs"})
SLO_ALERT_SEVERITIES: frozenset[str] = frozenset(
    {
        LogEvent.Severity.WARNING,
        LogEvent.Severity.ERROR,
        LogEvent.Severity.CRITICAL,
    }
)

SLO_EVALUATION_CONFIG_ALLOWED_KEYS: frozenset[str] = frozenset(
    {
        "telemetry_source",
        "good_metric_name",
        "bad_metric_name",
        "total_metric_name",
        "latency_metric_name",
        "latency_threshold_ms",
        "latency_attribute",
        "event_type",
        "source",
        "good_severities",
        "bad_severities",
        "attribute_match",
        "min_events",
        "burn_rate_threshold",
        "burn_rate_window_seconds",
        "alerting_enabled",
        "alert_severity",
        "cooldown_seconds",
        "auto_create_incident",
    }
)

_METRIC_NAME_PATTERN = re.compile(r"^[a-zA-Z0-9_.:/-]{1,255}$")
_ATTRIBUTE_KEY_PATTERN = re.compile(r"^[a-zA-Z0-9_.-]{1,64}$")

DEFAULT_BAD_SEVERITIES: list[str] = [
    LogEvent.Severity.ERROR,
    LogEvent.Severity.CRITICAL,
]


def validate_slo_target_pct(raw_target: Any, *, sli_type: str) -> float:
    """Validate finite target_pct strictly inside (0, 100) so error budget > 0."""
    if isinstance(raw_target, bool) or not isinstance(raw_target, int | float):
        raise ValidationError({"target_pct": "target_pct must be a numeric percentage."})
    value = float(raw_target)
    if not math.isfinite(value) or value <= 0.0 or value >= 100.0:
        raise ValidationError(
            {
                "target_pct": (
                    f"target_pct for '{sli_type}' must be strictly greater than 0 and less than 100."
                )
            }
        )
    return round(value, 6)


def validate_slo_window_days(raw_days: Any) -> int:
    """Validate rolling compliance window days against supported presets (7, 30, 90)."""
    if isinstance(raw_days, bool) or not isinstance(raw_days, int):
        raise ValidationError({"window_days": "window_days must be an integer (7, 30, or 90)."})
    if raw_days not in SLO_ALLOWED_WINDOW_DAYS:
        raise ValidationError({"window_days": "window_days must be one of: 7, 30, or 90."})
    return raw_days


def _validate_metric_name_field(raw_val: Any, *, field_name: str) -> str:
    cleaned = _validate_non_empty_str(raw_val, field_name=field_name, max_length=255)
    if not _METRIC_NAME_PATTERN.match(cleaned):
        raise ValidationError(
            {"evaluation_config": f"'{field_name}' contains unsupported characters."}
        )
    return cleaned


def _validate_latency_attribute(raw_val: Any) -> str:
    cleaned = _validate_non_empty_str(raw_val, field_name="latency_attribute", max_length=64)
    if not _ATTRIBUTE_KEY_PATTERN.match(cleaned):
        raise ValidationError(
            {"evaluation_config": "'latency_attribute' contains unsupported characters."}
        )
    lowered = cleaned.lower()
    if lowered in RESERVED_ATTRIBUTE_KEYS or any(
        marker in lowered for marker in SENSITIVE_ATTRIBUTE_SUBSTRINGS
    ):
        raise ValidationError(
            {"evaluation_config": "'latency_attribute' references a reserved or sensitive field."}
        )
    return cleaned


def validate_slo_evaluation_config(sli_type: str, raw_config: Any) -> dict[str, Any]:
    """Strictly validate and normalize SLO evaluation_config against allowlisted keys."""
    if raw_config is None:
        raw_config = {}
    if not isinstance(raw_config, dict):
        raise ValidationError(
            {"evaluation_config": "evaluation_config must be a JSON object."}
        )

    unknown = sorted(set(raw_config.keys()) - SLO_EVALUATION_CONFIG_ALLOWED_KEYS)
    if unknown:
        raise ValidationError(
            {
                "evaluation_config": (
                    f"Unsupported key(s) in evaluation_config: {', '.join(unknown)}."
                )
            }
        )

    raw_source = raw_config.get("telemetry_source", "auto")
    if not isinstance(raw_source, str) or raw_source.strip().lower() not in SLO_TELEMETRY_SOURCES:
        raise ValidationError(
            {"evaluation_config": "'telemetry_source' must be one of: auto, metrics, logs."}
        )
    telemetry_source = raw_source.strip().lower()

    normalized: dict[str, Any] = {
        "telemetry_source": telemetry_source,
    }

    for metric_key in ("good_metric_name", "bad_metric_name", "total_metric_name", "latency_metric_name"):
        if metric_key in raw_config and raw_config[metric_key] is not None and str(raw_config[metric_key]).strip():
            normalized[metric_key] = _validate_metric_name_field(
                raw_config[metric_key], field_name=metric_key
            )

    if "bad_metric_name" in normalized and "total_metric_name" not in normalized and "good_metric_name" not in normalized:
        raise ValidationError(
            {"evaluation_config": "'bad_metric_name' requires 'total_metric_name' or 'good_metric_name' to compute total events."}
        )
    if "good_metric_name" in normalized and "total_metric_name" not in normalized and "bad_metric_name" not in normalized:
        raise ValidationError(
            {"evaluation_config": "'good_metric_name' requires 'total_metric_name' or 'bad_metric_name'."}
        )

    if "event_type" in raw_config and raw_config["event_type"] is not None and str(raw_config["event_type"]).strip():
        normalized["event_type"] = _validate_non_empty_str(
            raw_config["event_type"], field_name="event_type", max_length=120
        )

    if "source" in raw_config and raw_config["source"] is not None and str(raw_config["source"]).strip():
        normalized["source"] = _validate_non_empty_str(
            raw_config["source"], field_name="source", max_length=64
        )

    if "attribute_match" in raw_config and raw_config["attribute_match"] is not None:
        normalized["attribute_match"] = _validate_attribute_match(raw_config["attribute_match"])

    if "good_severities" in raw_config and raw_config["good_severities"] is not None:
        normalized["good_severities"] = _validate_severity_list(
            raw_config["good_severities"],
            field_name="good_severities",
            allowed_values=set(LogEvent.Severity.values),
        )

    if "bad_severities" in raw_config and raw_config["bad_severities"] is not None:
        normalized["bad_severities"] = _validate_severity_list(
            raw_config["bad_severities"],
            field_name="bad_severities",
            allowed_values=set(LogEvent.Severity.values),
        )
    else:
        normalized["bad_severities"] = list(DEFAULT_BAD_SEVERITIES)

    if "latency_threshold_ms" in raw_config and raw_config["latency_threshold_ms"] is not None:
        raw_lat = raw_config["latency_threshold_ms"]
        if isinstance(raw_lat, bool) or not isinstance(raw_lat, int | float):
            raise ValidationError(
                {"evaluation_config": "'latency_threshold_ms' must be a positive number."}
            )
        lat_ms = float(raw_lat)
        if not math.isfinite(lat_ms) or lat_ms <= 0.0 or lat_ms > 600_000.0:
            raise ValidationError(
                {"evaluation_config": "'latency_threshold_ms' must be > 0 and <= 600000."}
            )
        normalized["latency_threshold_ms"] = lat_ms
    elif sli_type == "latency":
        raise ValidationError(
            {"evaluation_config": "Latency SLOs require 'latency_threshold_ms'."}
        )

    if "latency_attribute" in raw_config and raw_config["latency_attribute"] is not None and str(raw_config["latency_attribute"]).strip():
        normalized["latency_attribute"] = _validate_latency_attribute(raw_config["latency_attribute"])
    elif sli_type == "latency":
        normalized["latency_attribute"] = "duration_ms"

    min_events_raw = raw_config.get("min_events", 20)
    normalized["min_events"] = _validate_strict_int(
        20 if min_events_raw is None else min_events_raw,
        field_name="min_events",
        minimum=1,
        maximum=MAX_THRESHOLD_COUNT,
    )

    raw_burn = raw_config.get("burn_rate_threshold", 2.0)
    burn_val = 2.0 if raw_burn is None else raw_burn
    if isinstance(burn_val, bool) or not isinstance(burn_val, int | float):
        raise ValidationError(
            {"evaluation_config": "'burn_rate_threshold' must be numeric."}
        )
    burn_rate = float(burn_val)
    if not math.isfinite(burn_rate) or burn_rate <= 0.0 or burn_rate > 1000.0:
        raise ValidationError(
            {"evaluation_config": "'burn_rate_threshold' must be > 0 and <= 1000."}
        )
    normalized["burn_rate_threshold"] = burn_rate

    raw_short_win = raw_config.get("burn_rate_window_seconds", 3600)
    normalized["burn_rate_window_seconds"] = _validate_strict_int(
        3600 if raw_short_win is None else raw_short_win,
        field_name="burn_rate_window_seconds",
        minimum=60,
        maximum=86400,
    )

    alerting_enabled = raw_config.get("alerting_enabled", True)
    if not isinstance(alerting_enabled, bool):
        raise ValidationError(
            {"evaluation_config": "'alerting_enabled' must be a boolean."}
        )
    normalized["alerting_enabled"] = alerting_enabled

    raw_sev = raw_config.get("alert_severity", LogEvent.Severity.ERROR)
    if not isinstance(raw_sev, str) or raw_sev.strip().lower() not in SLO_ALERT_SEVERITIES:
        raise ValidationError(
            {"evaluation_config": "'alert_severity' must be one of: warning, error, critical."}
        )
    normalized["alert_severity"] = raw_sev.strip().lower()

    raw_cooldown = raw_config.get("cooldown_seconds", 300)
    normalized["cooldown_seconds"] = _validate_strict_int(
        300 if raw_cooldown is None else raw_cooldown,
        field_name="cooldown_seconds",
        minimum=0,
        maximum=MAX_COOLDOWN_SECONDS,
    )

    auto_inc = raw_config.get("auto_create_incident", True)
    if not isinstance(auto_inc, bool):
        raise ValidationError(
            {"evaluation_config": "'auto_create_incident' must be a boolean."}
        )
    normalized["auto_create_incident"] = auto_inc

    return normalized
