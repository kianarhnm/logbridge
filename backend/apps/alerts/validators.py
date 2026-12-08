"""Strict allowlisted condition_config validators for AlertRule types.

Security invariants:
- No arbitrary code, SQL, regex, template, or expression evaluation is supported.
- Every rule_type enforces an explicit allowlisted schema with exact allowed keys,
  strict scalar types (including rejecting Python bools as ints), and finite bounds.
- Reserved routing keys and sensitive secret-like attribute names are forbidden
  inside condition_config matchers.
"""

from __future__ import annotations

import math
import re
import uuid
from typing import Any

from django.core.exceptions import ValidationError

from apps.telemetry.models import (
    RESERVED_ATTRIBUTE_KEYS,
    SENSITIVE_ATTRIBUTE_SUBSTRINGS,
    LogEvent,
)

MAX_EVALUATION_WINDOW_SECONDS = 86400
MIN_EVALUATION_WINDOW_SECONDS = 10
MAX_COOLDOWN_SECONDS = 86400
MAX_THRESHOLD_COUNT = 100000
MAX_ATTRIBUTE_MATCH_PAIRS = 5

_ATTRIBUTE_KEY_PATTERN = re.compile(r"^[a-zA-Z0-9_.-]{1,64}$")
_METRIC_NAME_PATTERN = re.compile(r"^[a-zA-Z0-9_.:/-]{1,255}$")

EVENT_MATCH_ALLOWED_KEYS: frozenset[str] = frozenset(
    {"event_type", "severity_in", "source", "attribute_match"}
)
EVENT_THRESHOLD_ALLOWED_KEYS: frozenset[str] = frozenset(
    {"threshold_count", "event_type", "severity_in", "source", "attribute_match"}
)
ERROR_RATE_ALLOWED_KEYS: frozenset[str] = frozenset(
    {"threshold_percent", "min_events", "numerator_severities", "event_type", "source"}
)
METRIC_THRESHOLD_ALLOWED_KEYS: frozenset[str] = frozenset(
    {"metric_name", "metric_type", "operator", "threshold", "min_samples", "attribute_match"}
)
SLO_BURN_RATE_ALLOWED_KEYS: frozenset[str] = frozenset(
    {"slo_id", "burn_rate_threshold", "short_window_seconds", "long_window_seconds", "min_events"}
)

METRIC_GAUGE_OPERATORS: frozenset[str] = frozenset({"gt", "gte", "lt", "lte"})
METRIC_SUM_OPERATORS: frozenset[str] = frozenset({"increase_gt", "increase_gte"})

ERROR_RATE_ELIGIBLE_SEVERITIES: frozenset[str] = frozenset(
    {
        LogEvent.Severity.WARNING,
        LogEvent.Severity.ERROR,
        LogEvent.Severity.CRITICAL,
    }
)


def _validate_non_empty_str(value: Any, *, field_name: str, max_length: int) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValidationError(
            {"condition_config": f"'{field_name}' must be a non-empty string."}
        )
    cleaned = value.strip()
    if len(cleaned) > max_length:
        raise ValidationError(
            {
                "condition_config": (
                    f"'{field_name}' exceeds maximum length of {max_length} characters."
                )
            }
        )
    return cleaned


def _validate_severity_list(
    value: Any,
    *,
    field_name: str,
    allowed_values: set[str] | frozenset[str],
) -> list[str]:
    if not isinstance(value, list) or not value:
        raise ValidationError(
            {"condition_config": f"'{field_name}' must be a non-empty list of severities."}
        )
    normalized: list[str] = []
    seen: set[str] = set()
    for entry in value:
        if not isinstance(entry, str):
            raise ValidationError(
                {"condition_config": f"All entries in '{field_name}' must be strings."}
            )
        cand = entry.strip().lower()
        if cand not in allowed_values:
            raise ValidationError(
                {"condition_config": f"Unsupported severity '{entry}' in '{field_name}'."}
            )
        if cand not in seen:
            seen.add(cand)
            normalized.append(cand)
    return normalized


def _validate_attribute_match(value: Any) -> dict[str, Any]:
    if not isinstance(value, dict) or not value:
        raise ValidationError(
            {"condition_config": "'attribute_match' must be a non-empty JSON object."}
        )
    if len(value) > MAX_ATTRIBUTE_MATCH_PAIRS:
        raise ValidationError(
            {
                "condition_config": (
                    f"'attribute_match' supports at most {MAX_ATTRIBUTE_MATCH_PAIRS} keys."
                )
            }
        )
    cleaned: dict[str, Any] = {}
    for raw_key, raw_val in value.items():
        if not isinstance(raw_key, str):
            raise ValidationError(
                {"condition_config": "'attribute_match' keys must be strings."}
            )
        key = raw_key.strip()
        if not _ATTRIBUTE_KEY_PATTERN.match(key):
            raise ValidationError(
                {
                    "condition_config": (
                        f"Attribute matcher key '{key}' contains unsupported characters."
                    )
                }
            )
        lowered = key.lower()
        if lowered in RESERVED_ATTRIBUTE_KEYS or any(
            marker in lowered for marker in SENSITIVE_ATTRIBUTE_SUBSTRINGS
        ):
            raise ValidationError(
                {
                    "condition_config": (
                        f"Attribute matcher key '{key}' references a reserved or sensitive field."
                    )
                }
            )
        if isinstance(raw_val, bool):
            cleaned[key] = raw_val
        elif isinstance(raw_val, int):
            cleaned[key] = raw_val
        elif isinstance(raw_val, float):
            if not math.isfinite(raw_val):
                raise ValidationError(
                    {"condition_config": f"Attribute value for '{key}' must be finite."}
                )
            cleaned[key] = raw_val
        elif isinstance(raw_val, str):
            if len(raw_val) > 256:
                raise ValidationError(
                    {
                        "condition_config": (
                            f"Attribute value for '{key}' exceeds 256 characters."
                        )
                    }
                )
            cleaned[key] = raw_val
        else:
            raise ValidationError(
                {
                    "condition_config": (
                        f"Attribute matcher '{key}' value must be a scalar (string, number, or boolean)."
                    )
                }
            )
    return cleaned


def _validate_strict_int(value: Any, *, field_name: str, minimum: int, maximum: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValidationError(
            {"condition_config": f"'{field_name}' must be an integer."}
        )
    if value < minimum or value > maximum:
        raise ValidationError(
            {
                "condition_config": (
                    f"'{field_name}' must be between {minimum} and {maximum}."
                )
            }
        )
    return value


def _validate_optional_common_filters(config: dict[str, Any], normalized: dict[str, Any]) -> None:
    if "event_type" in config and config["event_type"] is not None:
        normalized["event_type"] = _validate_non_empty_str(
            config["event_type"],
            field_name="event_type",
            max_length=120,
        )
    if "source" in config and config["source"] is not None:
        normalized["source"] = _validate_non_empty_str(
            config["source"],
            field_name="source",
            max_length=64,
        )
    if "severity_in" in config and config["severity_in"] is not None:
        normalized["severity_in"] = _validate_severity_list(
            config["severity_in"],
            field_name="severity_in",
            allowed_values=set(LogEvent.Severity.values),
        )
    if "attribute_match" in config and config["attribute_match"] is not None:
        normalized["attribute_match"] = _validate_attribute_match(config["attribute_match"])


def validate_rule_condition_config(rule_type: str, raw_config: Any) -> dict[str, Any]:
    """Strictly validate and normalize rule condition_config against its allowlisted schema."""
    if not isinstance(raw_config, dict):
        raise ValidationError(
            {"condition_config": "Rule condition_config must be a JSON object."}
        )

    if rule_type == "event_match":
        unknown = sorted(set(raw_config.keys()) - EVENT_MATCH_ALLOWED_KEYS)
        if unknown:
            raise ValidationError(
                {
                    "condition_config": (
                        f"Unsupported key(s) for event_match: {', '.join(unknown)}."
                    )
                }
            )
        normalized: dict[str, Any] = {}
        _validate_optional_common_filters(raw_config, normalized)
        if not normalized:
            raise ValidationError(
                {
                    "condition_config": (
                        "event_match rules must specify at least one matcher: "
                        "event_type, severity_in, source, or attribute_match."
                    )
                }
            )
        return normalized

    if rule_type == "event_threshold":
        unknown = sorted(set(raw_config.keys()) - EVENT_THRESHOLD_ALLOWED_KEYS)
        if unknown:
            raise ValidationError(
                {
                    "condition_config": (
                        f"Unsupported key(s) for event_threshold: {', '.join(unknown)}."
                    )
                }
            )
        if "threshold_count" not in raw_config:
            raise ValidationError(
                {"condition_config": "event_threshold requires 'threshold_count'."}
            )
        normalized = {
            "threshold_count": _validate_strict_int(
                raw_config["threshold_count"],
                field_name="threshold_count",
                minimum=1,
                maximum=MAX_THRESHOLD_COUNT,
            )
        }
        _validate_optional_common_filters(raw_config, normalized)
        return normalized

    if rule_type == "error_rate":
        unknown = sorted(set(raw_config.keys()) - ERROR_RATE_ALLOWED_KEYS)
        if unknown:
            raise ValidationError(
                {
                    "condition_config": (
                        f"Unsupported key(s) for error_rate: {', '.join(unknown)}."
                    )
                }
            )
        if "threshold_percent" not in raw_config:
            raise ValidationError(
                {"condition_config": "error_rate requires 'threshold_percent'."}
            )
        if "min_events" not in raw_config:
            raise ValidationError(
                {"condition_config": "error_rate requires 'min_events'."}
            )
        raw_pct = raw_config["threshold_percent"]
        if isinstance(raw_pct, bool) or not isinstance(raw_pct, int | float):
            raise ValidationError(
                {"condition_config": "'threshold_percent' must be a numeric percentage."}
            )
        pct = float(raw_pct)
        if not math.isfinite(pct) or pct <= 0.0 or pct > 100.0:
            raise ValidationError(
                {"condition_config": "'threshold_percent' must be > 0 and <= 100."}
            )

        normalized = {
            "threshold_percent": pct,
            "min_events": _validate_strict_int(
                raw_config["min_events"],
                field_name="min_events",
                minimum=1,
                maximum=MAX_THRESHOLD_COUNT,
            ),
        }
        if (
            "numerator_severities" in raw_config
            and raw_config["numerator_severities"] is not None
        ):
            normalized["numerator_severities"] = _validate_severity_list(
                raw_config["numerator_severities"],
                field_name="numerator_severities",
                allowed_values=ERROR_RATE_ELIGIBLE_SEVERITIES,
            )
        else:
            normalized["numerator_severities"] = [
                LogEvent.Severity.ERROR,
                LogEvent.Severity.CRITICAL,
            ]

        if "event_type" in raw_config and raw_config["event_type"] is not None:
            normalized["event_type"] = _validate_non_empty_str(
                raw_config["event_type"],
                field_name="event_type",
                max_length=120,
            )
        if "source" in raw_config and raw_config["source"] is not None:
            normalized["source"] = _validate_non_empty_str(
                raw_config["source"],
                field_name="source",
                max_length=64,
            )
        return normalized

    if rule_type == "metric_threshold":
        unknown = sorted(set(raw_config.keys()) - METRIC_THRESHOLD_ALLOWED_KEYS)
        if unknown:
            raise ValidationError(
                {
                    "condition_config": (
                        f"Unsupported key(s) for metric_threshold: {', '.join(unknown)}."
                    )
                }
            )
        metric_name = _validate_non_empty_str(
            raw_config.get("metric_name"),
            field_name="metric_name",
            max_length=255,
        )
        if not _METRIC_NAME_PATTERN.match(metric_name):
            raise ValidationError(
                {"condition_config": "'metric_name' contains unsupported characters."}
            )

        raw_metric_type = raw_config.get("metric_type", "gauge")
        if not isinstance(raw_metric_type, str) or raw_metric_type.strip().lower() not in {"gauge", "sum"}:
            raise ValidationError(
                {"condition_config": "'metric_type' must be 'gauge' or 'sum'."}
            )
        metric_type = raw_metric_type.strip().lower()

        raw_op = raw_config.get("operator")
        if not isinstance(raw_op, str):
            raise ValidationError({"condition_config": "'operator' must be a string."})
        operator = raw_op.strip().lower()
        allowed_ops = METRIC_GAUGE_OPERATORS if metric_type == "gauge" else METRIC_SUM_OPERATORS
        if operator not in allowed_ops:
            raise ValidationError(
                {
                    "condition_config": (
                        f"Unsupported operator '{operator}' for metric_type '{metric_type}'. "
                        f"Allowed: {', '.join(sorted(allowed_ops))}."
                    )
                }
            )

        if "threshold" not in raw_config:
            raise ValidationError({"condition_config": "metric_threshold requires 'threshold'."})
        raw_threshold = raw_config["threshold"]
        if isinstance(raw_threshold, bool) or not isinstance(raw_threshold, int | float):
            raise ValidationError({"condition_config": "'threshold' must be numeric."})
        threshold = float(raw_threshold)
        if not math.isfinite(threshold):
            raise ValidationError({"condition_config": "'threshold' must be finite."})
        if metric_type == "sum" and threshold < 0.0:
            raise ValidationError(
                {"condition_config": "'threshold' for counter increase must be >= 0."}
            )

        min_samples_default = 1
        min_samples = _validate_strict_int(
            raw_config.get("min_samples", min_samples_default)
            if raw_config.get("min_samples") is not None
            else min_samples_default,
            field_name="min_samples",
            minimum=1,
            maximum=1000,
        )

        normalized = {
            "metric_name": metric_name,
            "metric_type": metric_type,
            "operator": operator,
            "threshold": threshold,
            "min_samples": min_samples,
        }
        if "attribute_match" in raw_config and raw_config["attribute_match"] is not None:
            normalized["attribute_match"] = _validate_attribute_match(raw_config["attribute_match"])
        return normalized

    if rule_type == "slo_burn_rate":
        unknown = sorted(set(raw_config.keys()) - SLO_BURN_RATE_ALLOWED_KEYS)
        if unknown:
            raise ValidationError(
                {
                    "condition_config": (
                        f"Unsupported key(s) for slo_burn_rate: {', '.join(unknown)}."
                    )
                }
            )
        raw_burn = raw_config.get("burn_rate_threshold", 2.0)
        if isinstance(raw_burn, bool) or not isinstance(raw_burn, int | float):
            raise ValidationError(
                {"condition_config": "'burn_rate_threshold' must be numeric."}
            )
        burn_rate = float(raw_burn)
        if not math.isfinite(burn_rate) or burn_rate <= 0.0 or burn_rate > 1000.0:
            raise ValidationError(
                {"condition_config": "'burn_rate_threshold' must be > 0 and <= 1000."}
            )
        short_window_seconds = _validate_strict_int(
            raw_config.get("short_window_seconds", 3600)
            if raw_config.get("short_window_seconds") is not None
            else 3600,
            field_name="short_window_seconds",
            minimum=60,
            maximum=86400,
        )
        long_window_seconds = _validate_strict_int(
            raw_config.get("long_window_seconds", 30 * 86400)
            if raw_config.get("long_window_seconds") is not None
            else 30 * 86400,
            field_name="long_window_seconds",
            minimum=300,
            maximum=90 * 86400,
        )
        min_events = _validate_strict_int(
            raw_config.get("min_events", 20)
            if raw_config.get("min_events") is not None
            else 20,
            field_name="min_events",
            minimum=1,
            maximum=MAX_THRESHOLD_COUNT,
        )
        normalized = {
            "burn_rate_threshold": burn_rate,
            "short_window_seconds": short_window_seconds,
            "long_window_seconds": long_window_seconds,
            "min_events": min_events,
        }
        if "slo_id" in raw_config and raw_config["slo_id"] is not None:
            raw_slo_id = _validate_non_empty_str(
                raw_config["slo_id"],
                field_name="slo_id",
                max_length=64,
            )
            try:
                normalized["slo_id"] = str(uuid.UUID(raw_slo_id))
            except ValueError as exc:
                raise ValidationError(
                    {"condition_config": "'slo_id' must be a valid UUID string."}
                ) from exc
        return normalized

    raise ValidationError({"rule_type": f"Unsupported rule_type '{rule_type}'."})
