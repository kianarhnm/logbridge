"""Strict allowlisted condition_config, routing, grouping, and suppression validators for AlertRule.

Security invariants:
- No arbitrary code, SQL, regex, template, or expression evaluation is supported.
- Every rule_type enforces an explicit allowlisted schema with exact allowed keys,
  strict scalar types (including rejecting Python bools as ints), and finite bounds.
- Reserved routing keys and sensitive secret-like attribute names are forbidden
  inside condition_config matchers and correlation dimensions.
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
MAX_CORRELATION_DIMENSIONS = 3
MAX_ESCALATION_MINUTES = 10080
MAX_ESCALATION_LEVEL = 5

_ATTRIBUTE_KEY_PATTERN = re.compile(r"^[a-zA-Z0-9_.-]{1,64}$")
_METRIC_NAME_PATTERN = re.compile(r"^[a-zA-Z0-9_.:/-]{1,255}$")
_GROUP_KEY_PATTERN = re.compile(r"^[a-zA-Z0-9_.:/-]{1,96}$")

_ADVANCED_EVAL_KEYS: frozenset[str] = frozenset(
    {
        "sustained_seconds",
        "consecutive_breaches",
        "correlation_dimensions",
        "multi_window",
    }
)

EVENT_MATCH_ALLOWED_KEYS: frozenset[str] = frozenset(
    {"event_type", "severity_in", "source", "attribute_match", "correlation_dimensions"}
)
EVENT_THRESHOLD_ALLOWED_KEYS: frozenset[str] = frozenset(
    {"threshold_count", "event_type", "severity_in", "source", "attribute_match"}
) | _ADVANCED_EVAL_KEYS
ERROR_RATE_ALLOWED_KEYS: frozenset[str] = frozenset(
    {"threshold_percent", "min_events", "numerator_severities", "event_type", "source"}
) | _ADVANCED_EVAL_KEYS
METRIC_THRESHOLD_ALLOWED_KEYS: frozenset[str] = frozenset(
    {"metric_name", "metric_type", "operator", "threshold", "min_samples", "attribute_match"}
) | _ADVANCED_EVAL_KEYS
SLO_BURN_RATE_ALLOWED_KEYS: frozenset[str] = frozenset(
    {"slo_id", "burn_rate_threshold", "short_window_seconds", "long_window_seconds", "min_events"}
)
SLO_COMPLIANCE_ALLOWED_KEYS: frozenset[str] = frozenset(
    {"slo_id", "breach_statuses", "target_sli_min", "min_events", "consecutive_breaches"}
)
SERVICE_HEALTH_ALLOWED_KEYS: frozenset[str] = frozenset(
    {"target_health_statuses", "consecutive_checks", "include_upstream_degradation"}
)

ROUTING_CONFIG_ALLOWED_KEYS: frozenset[str] = frozenset(
    {
        "escalate_after_minutes",
        "max_escalation_level",
        "escalation_team_id",
        "escalation_membership_id",
        "auto_assign_owner_team",
    }
)
GROUPING_CONFIG_ALLOWED_KEYS: frozenset[str] = frozenset(
    {"group_key", "correlation_dimensions", "bucket_window_seconds"}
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
SLO_COMPLIANCE_BREACH_STATUSES: frozenset[str] = frozenset(
    {"warning", "breaching", "exhausted"}
)
SERVICE_HEALTH_TARGET_STATUSES: frozenset[str] = frozenset({"warning", "degraded"})


def _validate_non_empty_str(
    value: Any,
    *,
    field_name: str,
    max_length: int,
    error_key: str = "condition_config",
) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValidationError(
            {error_key: f"'{field_name}' must be a non-empty string."}
        )
    cleaned = value.strip()
    if len(cleaned) > max_length:
        raise ValidationError(
            {
                error_key: (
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


def _validate_safe_attribute_key(raw_key: Any, *, field_name: str, error_key: str = "condition_config") -> str:
    if not isinstance(raw_key, str):
        raise ValidationError({error_key: f"'{field_name}' keys must be strings."})
    key = raw_key.strip()
    if not _ATTRIBUTE_KEY_PATTERN.match(key):
        raise ValidationError(
            {
                error_key: (
                    f"Attribute key '{key}' in '{field_name}' contains unsupported characters."
                )
            }
        )
    lowered = key.lower()
    if lowered in RESERVED_ATTRIBUTE_KEYS or any(
        marker in lowered for marker in SENSITIVE_ATTRIBUTE_SUBSTRINGS
    ):
        raise ValidationError(
            {
                error_key: (
                    f"Attribute key '{key}' in '{field_name}' references a reserved or sensitive field."
                )
            }
        )
    return key


def _validate_correlation_dimensions(
    value: Any,
    *,
    error_key: str = "condition_config",
) -> list[str]:
    if not isinstance(value, list) or not value:
        raise ValidationError(
            {error_key: "'correlation_dimensions' must be a non-empty list of attribute keys."}
        )
    if len(value) > MAX_CORRELATION_DIMENSIONS:
        raise ValidationError(
            {
                error_key: (
                    f"'correlation_dimensions' supports at most {MAX_CORRELATION_DIMENSIONS} keys."
                )
            }
        )
    cleaned: list[str] = []
    seen: set[str] = set()
    for raw_key in value:
        key = _validate_safe_attribute_key(
            raw_key,
            field_name="correlation_dimensions",
            error_key=error_key,
        )
        if key not in seen:
            seen.add(key)
            cleaned.append(key)
    return cleaned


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
        key = _validate_safe_attribute_key(raw_key, field_name="attribute_match")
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


def _validate_strict_int(
    value: Any,
    *,
    field_name: str,
    minimum: int,
    maximum: int,
    error_key: str = "condition_config",
) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValidationError(
            {error_key: f"'{field_name}' must be an integer."}
        )
    if value < minimum or value > maximum:
        raise ValidationError(
            {
                error_key: (
                    f"'{field_name}' must be between {minimum} and {maximum}."
                )
            }
        )
    return value


def _validate_multi_window(raw_mw: Any, *, allow_float_threshold: bool) -> dict[str, Any]:
    if not isinstance(raw_mw, dict):
        raise ValidationError(
            {"condition_config": "'multi_window' must be a JSON object."}
        )
    allowed_keys = {"short_window_seconds", "long_window_seconds", "short_threshold", "long_threshold"}
    unknown = sorted(set(raw_mw.keys()) - allowed_keys)
    if unknown:
        raise ValidationError(
            {"condition_config": f"Unsupported key(s) in multi_window: {', '.join(unknown)}."}
        )
    for req_key in ("short_window_seconds", "long_window_seconds", "short_threshold", "long_threshold"):
        if req_key not in raw_mw or raw_mw[req_key] is None:
            raise ValidationError(
                {"condition_config": f"multi_window requires '{req_key}'."}
            )
    short_win = _validate_strict_int(
        raw_mw["short_window_seconds"],
        field_name="short_window_seconds",
        minimum=MIN_EVALUATION_WINDOW_SECONDS,
        maximum=MAX_EVALUATION_WINDOW_SECONDS,
    )
    long_win = _validate_strict_int(
        raw_mw["long_window_seconds"],
        field_name="long_window_seconds",
        minimum=MIN_EVALUATION_WINDOW_SECONDS,
        maximum=MAX_EVALUATION_WINDOW_SECONDS,
    )
    if short_win >= long_win:
        raise ValidationError(
            {
                "condition_config": (
                    "multi_window 'short_window_seconds' must be strictly less than 'long_window_seconds'."
                )
            }
        )
    out: dict[str, Any] = {
        "short_window_seconds": short_win,
        "long_window_seconds": long_win,
    }
    for thr_key in ("short_threshold", "long_threshold"):
        raw_t = raw_mw[thr_key]
        if allow_float_threshold:
            if isinstance(raw_t, bool) or not isinstance(raw_t, int | float):
                raise ValidationError(
                    {"condition_config": f"multi_window '{thr_key}' must be numeric."}
                )
            val = float(raw_t)
            if not math.isfinite(val):
                raise ValidationError(
                    {"condition_config": f"multi_window '{thr_key}' must be finite."}
                )
            out[thr_key] = val
        else:
            out[thr_key] = _validate_strict_int(
                raw_t,
                field_name=f"multi_window.{thr_key}",
                minimum=1,
                maximum=MAX_THRESHOLD_COUNT,
            )
    return out


def _validate_optional_advanced_fields(
    raw_config: dict[str, Any],
    normalized: dict[str, Any],
    *,
    allow_float_mw: bool = False,
    allow_multi_window: bool = True,
    allow_sustained: bool = True,
) -> None:
    if allow_sustained:
        if "sustained_seconds" in raw_config and raw_config["sustained_seconds"] is not None:
            normalized["sustained_seconds"] = _validate_strict_int(
                raw_config["sustained_seconds"],
                field_name="sustained_seconds",
                minimum=MIN_EVALUATION_WINDOW_SECONDS,
                maximum=MAX_EVALUATION_WINDOW_SECONDS,
            )
        if "consecutive_breaches" in raw_config and raw_config["consecutive_breaches"] is not None:
            normalized["consecutive_breaches"] = _validate_strict_int(
                raw_config["consecutive_breaches"],
                field_name="consecutive_breaches",
                minimum=1,
                maximum=100,
            )
    if "correlation_dimensions" in raw_config and raw_config["correlation_dimensions"] is not None:
        normalized["correlation_dimensions"] = _validate_correlation_dimensions(
            raw_config["correlation_dimensions"]
        )
    if allow_multi_window and "multi_window" in raw_config and raw_config["multi_window"] is not None:
        normalized["multi_window"] = _validate_multi_window(
            raw_config["multi_window"],
            allow_float_threshold=allow_float_threshold_flag(allow_float_mw),
        )


def allow_float_threshold_flag(flag: bool) -> bool:
    return bool(flag)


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
        if "correlation_dimensions" in raw_config and raw_config["correlation_dimensions"] is not None:
            normalized["correlation_dimensions"] = _validate_correlation_dimensions(
                raw_config["correlation_dimensions"]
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
        _validate_optional_advanced_fields(raw_config, normalized, allow_float_mw=False)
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
        _validate_optional_advanced_fields(raw_config, normalized, allow_float_mw=True)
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
        _validate_optional_advanced_fields(raw_config, normalized, allow_float_mw=True)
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

    if rule_type == "slo_compliance":
        unknown = sorted(set(raw_config.keys()) - SLO_COMPLIANCE_ALLOWED_KEYS)
        if unknown:
            raise ValidationError(
                {
                    "condition_config": (
                        f"Unsupported key(s) for slo_compliance: {', '.join(unknown)}."
                    )
                }
            )
        raw_statuses = raw_config.get("breach_statuses", ["breaching", "exhausted"])
        if not isinstance(raw_statuses, list) or not raw_statuses:
            raise ValidationError(
                {"condition_config": "'breach_statuses' must be a non-empty list."}
            )
        breach_statuses: list[str] = []
        seen_st: set[str] = set()
        for entry in raw_statuses:
            if not isinstance(entry, str):
                raise ValidationError(
                    {"condition_config": "'breach_statuses' entries must be strings."}
                )
            st = entry.strip().lower()
            if st not in SLO_COMPLIANCE_BREACH_STATUSES:
                raise ValidationError(
                    {
                        "condition_config": (
                            f"Unsupported breach status '{entry}'. "
                            f"Allowed: {', '.join(sorted(SLO_COMPLIANCE_BREACH_STATUSES))}."
                        )
                    }
                )
            if st not in seen_st:
                seen_st.add(st)
                breach_statuses.append(st)

        normalized = {
            "breach_statuses": breach_statuses,
            "min_events": _validate_strict_int(
                raw_config.get("min_events", 20)
                if raw_config.get("min_events") is not None
                else 20,
                field_name="min_events",
                minimum=1,
                maximum=MAX_THRESHOLD_COUNT,
            ),
            "consecutive_breaches": _validate_strict_int(
                raw_config.get("consecutive_breaches", 1)
                if raw_config.get("consecutive_breaches") is not None
                else 1,
                field_name="consecutive_breaches",
                minimum=1,
                maximum=20,
            ),
        }
        if "target_sli_min" in raw_config and raw_config["target_sli_min"] is not None:
            raw_sli_min = raw_config["target_sli_min"]
            if isinstance(raw_sli_min, bool) or not isinstance(raw_sli_min, int | float):
                raise ValidationError(
                    {"condition_config": "'target_sli_min' must be a numeric percentage."}
                )
            sli_min = float(raw_sli_min)
            if not math.isfinite(sli_min) or sli_min <= 0.0 or sli_min > 100.0:
                raise ValidationError(
                    {"condition_config": "'target_sli_min' must be > 0 and <= 100."}
                )
            normalized["target_sli_min"] = sli_min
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

    if rule_type == "service_health":
        unknown = sorted(set(raw_config.keys()) - SERVICE_HEALTH_ALLOWED_KEYS)
        if unknown:
            raise ValidationError(
                {
                    "condition_config": (
                        f"Unsupported key(s) for service_health: {', '.join(unknown)}."
                    )
                }
            )
        raw_targets = raw_config.get("target_health_statuses", ["degraded"])
        if not isinstance(raw_targets, list) or not raw_targets:
            raise ValidationError(
                {"condition_config": "'target_health_statuses' must be a non-empty list."}
            )
        targets: list[str] = []
        seen_t: set[str] = set()
        for entry in raw_targets:
            if not isinstance(entry, str):
                raise ValidationError(
                    {"condition_config": "'target_health_statuses' entries must be strings."}
                )
            cand = entry.strip().lower()
            if cand not in SERVICE_HEALTH_TARGET_STATUSES:
                raise ValidationError(
                    {
                        "condition_config": (
                            f"Unsupported health status '{entry}'. "
                            f"Allowed: {', '.join(sorted(SERVICE_HEALTH_TARGET_STATUSES))}."
                        )
                    }
                )
            if cand not in seen_t:
                seen_t.add(cand)
                targets.append(cand)

        raw_upstream = raw_config.get("include_upstream_degradation", False)
        if not isinstance(raw_upstream, bool):
            raise ValidationError(
                {"condition_config": "'include_upstream_degradation' must be a boolean."}
            )

        return {
            "target_health_statuses": targets,
            "consecutive_checks": _validate_strict_int(
                raw_config.get("consecutive_checks", 1)
                if raw_config.get("consecutive_checks") is not None
                else 1,
                field_name="consecutive_checks",
                minimum=1,
                maximum=20,
            ),
            "include_upstream_degradation": raw_upstream,
        }

    raise ValidationError({"rule_type": f"Unsupported rule_type '{rule_type}'."})


def validate_routing_config(raw_config: Any) -> dict[str, Any]:
    """Validate optional alert rule routing and escalation policy configuration."""
    if raw_config is None:
        return {}
    if not isinstance(raw_config, dict):
        raise ValidationError(
            {"routing_config": "Rule routing_config must be a JSON object."}
        )
    unknown = sorted(set(raw_config.keys()) - ROUTING_CONFIG_ALLOWED_KEYS)
    if unknown:
        raise ValidationError(
            {"routing_config": f"Unsupported key(s) in routing_config: {', '.join(unknown)}."}
        )
    normalized: dict[str, Any] = {}
    if "escalate_after_minutes" in raw_config and raw_config["escalate_after_minutes"] is not None:
        normalized["escalate_after_minutes"] = _validate_strict_int(
            raw_config["escalate_after_minutes"],
            field_name="escalate_after_minutes",
            minimum=1,
            maximum=MAX_ESCALATION_MINUTES,
            error_key="routing_config",
        )
    if "max_escalation_level" in raw_config and raw_config["max_escalation_level"] is not None:
        normalized["max_escalation_level"] = _validate_strict_int(
            raw_config["max_escalation_level"],
            field_name="max_escalation_level",
            minimum=1,
            maximum=MAX_ESCALATION_LEVEL,
            error_key="routing_config",
        )
    for uuid_key in ("escalation_team_id", "escalation_membership_id"):
        if uuid_key in raw_config and raw_config[uuid_key] is not None:
            raw_val = _validate_non_empty_str(
                raw_config[uuid_key],
                field_name=uuid_key,
                max_length=64,
                error_key="routing_config",
            )
            try:
                normalized[uuid_key] = str(uuid.UUID(raw_val))
            except ValueError as exc:
                raise ValidationError(
                    {"routing_config": f"'{uuid_key}' must be a valid UUID string."}
                ) from exc
    if "auto_assign_owner_team" in raw_config and raw_config["auto_assign_owner_team"] is not None:
        raw_bool = raw_config["auto_assign_owner_team"]
        if not isinstance(raw_bool, bool):
            raise ValidationError(
                {"routing_config": "'auto_assign_owner_team' must be a boolean."}
            )
        normalized["auto_assign_owner_team"] = raw_bool
    return normalized


def validate_grouping_config(raw_config: Any) -> dict[str, Any]:
    """Validate optional alert rule grouping configuration."""
    if raw_config is None:
        return {}
    if not isinstance(raw_config, dict):
        raise ValidationError(
            {"grouping_config": "Rule grouping_config must be a JSON object."}
        )
    unknown = sorted(set(raw_config.keys()) - GROUPING_CONFIG_ALLOWED_KEYS)
    if unknown:
        raise ValidationError(
            {"grouping_config": f"Unsupported key(s) in grouping_config: {', '.join(unknown)}."}
        )
    normalized: dict[str, Any] = {}
    if "group_key" in raw_config and raw_config["group_key"] is not None:
        gk = _validate_non_empty_str(
            raw_config["group_key"],
            field_name="group_key",
            max_length=96,
            error_key="grouping_config",
        )
        if not _GROUP_KEY_PATTERN.match(gk):
            raise ValidationError(
                {"grouping_config": "'group_key' contains unsupported characters."}
            )
        normalized["group_key"] = gk
    if "correlation_dimensions" in raw_config and raw_config["correlation_dimensions"] is not None:
        normalized["correlation_dimensions"] = _validate_correlation_dimensions(
            raw_config["correlation_dimensions"],
            error_key="grouping_config",
        )
    if "bucket_window_seconds" in raw_config and raw_config["bucket_window_seconds"] is not None:
        normalized["bucket_window_seconds"] = _validate_strict_int(
            raw_config["bucket_window_seconds"],
            field_name="bucket_window_seconds",
            minimum=60,
            maximum=MAX_EVALUATION_WINDOW_SECONDS,
            error_key="grouping_config",
        )
    return normalized
