"""Strict allowlisted configuration validators for OpenTelemetry ServiceIntegrations."""

from __future__ import annotations

from typing import Any

from django.core.exceptions import ValidationError

OPENTELEMETRY_DEFINITION_CODE = "opentelemetry_otlp"

OTEL_CONFIG_ALLOWED_KEYS: frozenset[str] = frozenset(
    {
        "expected_service_name",
        "expected_deployment_environment",
        "strict_resource_match",
        "enable_logs",
        "enable_metrics",
        "enable_traces",
        "max_attribute_count",
    }
)

DEFAULT_OTEL_ATTRIBUTE_LIMIT = 32
MAX_OTEL_ATTRIBUTE_LIMIT = 64
MIN_OTEL_ATTRIBUTE_LIMIT = 1


def validate_otel_integration_config(raw_config: Any) -> dict[str, Any]:
    """Validate and normalize allowlisted OpenTelemetry integration configuration."""
    if raw_config is None:
        raw_config = {}
    if not isinstance(raw_config, dict):
        raise ValidationError({"config": "Integration configuration must be a JSON object."})

    unknown_keys = sorted(set(raw_config.keys()) - OTEL_CONFIG_ALLOWED_KEYS)
    if unknown_keys:
        raise ValidationError(
            {"config": f"Unsupported configuration key(s): {', '.join(unknown_keys)}."}
        )

    normalized: dict[str, Any] = {
        "expected_service_name": "",
        "expected_deployment_environment": "",
        "strict_resource_match": False,
        "enable_logs": True,
        "enable_metrics": True,
        "enable_traces": True,
        "max_attribute_count": DEFAULT_OTEL_ATTRIBUTE_LIMIT,
    }

    for str_key in ("expected_service_name", "expected_deployment_environment"):
        if str_key in raw_config and raw_config[str_key] is not None:
            val = raw_config[str_key]
            if not isinstance(val, str):
                raise ValidationError({"config": f"'{str_key}' must be a string."})
            cleaned = val.strip()
            if len(cleaned) > 160:
                raise ValidationError(
                    {"config": f"'{str_key}' exceeds maximum length of 160 characters."}
                )
            normalized[str_key] = cleaned

    for bool_key in ("strict_resource_match", "enable_logs", "enable_metrics", "enable_traces"):
        if bool_key in raw_config and raw_config[bool_key] is not None:
            val = raw_config[bool_key]
            if not isinstance(val, bool):
                raise ValidationError({"config": f"'{bool_key}' must be a boolean."})
            normalized[bool_key] = val

    if (
        not normalized["enable_logs"]
        and not normalized["enable_metrics"]
        and not normalized["enable_traces"]
    ):
        raise ValidationError(
            {
                "config": (
                    "At least one OpenTelemetry signal "
                    "('enable_logs', 'enable_metrics', or 'enable_traces') must be enabled."
                )
            }
        )

    if "max_attribute_count" in raw_config and raw_config["max_attribute_count"] is not None:
        val = raw_config["max_attribute_count"]
        if isinstance(val, bool) or not isinstance(val, int):
            raise ValidationError({"config": "'max_attribute_count' must be an integer."})
        if val < MIN_OTEL_ATTRIBUTE_LIMIT or val > MAX_OTEL_ATTRIBUTE_LIMIT:
            raise ValidationError(
                {
                    "config": (
                        f"'max_attribute_count' must be between {MIN_OTEL_ATTRIBUTE_LIMIT} "
                        f"and {MAX_OTEL_ATTRIBUTE_LIMIT}."
                    )
                }
            )
        normalized["max_attribute_count"] = val

    return normalized
