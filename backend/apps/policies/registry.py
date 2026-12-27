"""Validated condition registry, real-data evaluators, and controlled action registry for L8.

Invariants:
- Strictly bounded to the 7 PolicyCategory values and 7 PolicyActionType values.
- NO arbitrary Python, SQL, regex-eval, shell commands, or dynamic code execution.
- Missing/empty/zero-denominator telemetry returns `insufficient_data` with
  `condition_result=None` (NEVER fabricated zero or false success).
- Unsupported conditions return `unsupported` with `condition_result=None`.
- Source references contain only IDs, counts, and bounded scalar summaries
  (never raw log payloads, credentials, or secrets).
"""

from __future__ import annotations

import math
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from django.db.models import Avg, Count, Max, Sum
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from apps.alerts.intelligence import compute_alert_escalation_state
from apps.alerts.models import Alert
from apps.incidents.models import Incident, IncidentActionItem
from apps.organizations.models import Organization
from apps.policies.models import (
    PolicyActionType,
    PolicyCategory,
    PolicyEvaluation,
)
from apps.services.models import Environment, Service
from apps.slos.models import ServiceLevelObjective, SLOEvaluationSnapshot
from apps.telemetry.models import LogEvent, MetricPoint, MetricSeries

MAX_WINDOW_MINUTES = 43200  # 30 days
DEFAULT_WINDOW_MINUTES = 60
MAX_RESPONSE_ACTIONS = 5


@dataclass(frozen=True, slots=True)
class ConditionSpec:
    condition_type: str
    categories: tuple[str, ...]
    label_en: str
    label_fa: str
    description_en: str
    threshold_key: str
    threshold_unit: str
    default_threshold: float
    min_threshold: float
    max_threshold: float
    data_source: str


CONDITION_REGISTRY: dict[str, ConditionSpec] = {
    "availability_below_threshold": ConditionSpec(
        condition_type="availability_below_threshold",
        categories=(PolicyCategory.AVAILABILITY, PolicyCategory.RELIABILITY_SLO),
        label_en="Availability Below Threshold",
        label_fa="دسترس‌پذیری کمتر از آستانه",
        description_en="Evaluates latest real availability SLO evaluation snapshot against a minimum percentage.",
        threshold_key="threshold_pct",
        threshold_unit="%",
        default_threshold=99.5,
        min_threshold=0.01,
        max_threshold=100.0,
        data_source="slos.SLOEvaluationSnapshot",
    ),
    "slo_burn_rate_exceeded": ConditionSpec(
        condition_type="slo_burn_rate_exceeded",
        categories=(PolicyCategory.RELIABILITY_SLO,),
        label_en="SLO Burn Rate Exceeded",
        label_fa="عبور نرخ مصرف بودجه خطای SLO",
        description_en="Evaluates real SLO evaluation snapshots for error-budget burn rate above threshold.",
        threshold_key="threshold",
        threshold_unit="x",
        default_threshold=2.0,
        min_threshold=0.1,
        max_threshold=1000.0,
        data_source="slos.SLOEvaluationSnapshot",
    ),
    "error_rate_exceeded": ConditionSpec(
        condition_type="error_rate_exceeded",
        categories=(PolicyCategory.ERROR_RATE,),
        label_en="Error Rate Exceeded",
        label_fa="نرخ خطا بیشتر از آستانه",
        description_en="Evaluates error/critical LogEvent ratio over the configured window. Returns insufficient_data if total events = 0.",
        threshold_key="threshold_pct",
        threshold_unit="%",
        default_threshold=5.0,
        min_threshold=0.01,
        max_threshold=100.0,
        data_source="telemetry.LogEvent",
    ),
    "latency_exceeded": ConditionSpec(
        condition_type="latency_exceeded",
        categories=(PolicyCategory.LATENCY,),
        label_en="Latency Exceeded",
        label_fa="تأخیر بیشتر از آستانه",
        description_en="Evaluates average numeric latency MetricPoint values over the window.",
        threshold_key="threshold_ms",
        threshold_unit="ms",
        default_threshold=500.0,
        min_threshold=1.0,
        max_threshold=600000.0,
        data_source="telemetry.MetricPoint",
    ),
    "resource_utilization_exceeded": ConditionSpec(
        condition_type="resource_utilization_exceeded",
        categories=(PolicyCategory.RESOURCE_UTILIZATION,),
        label_en="Resource Utilization Exceeded",
        label_fa="مصرف منابع بیشتر از آستانه",
        description_en="Evaluates real cpu/memory/disk MetricPoint series only if trustworthy telemetry exists; otherwise returns insufficient_data.",
        threshold_key="threshold_pct",
        threshold_unit="%",
        default_threshold=85.0,
        min_threshold=1.0,
        max_threshold=100.0,
        data_source="telemetry.MetricPoint",
    ),
    "alert_unacknowledged_overdue": ConditionSpec(
        condition_type="alert_unacknowledged_overdue",
        categories=(PolicyCategory.ALERT_MANAGEMENT,),
        label_en="Alert Unacknowledged Beyond SLA",
        label_fa="هشدار بدون تأیید فراتر از SLA",
        description_en="Detects open/reopened alerts exceeding their acknowledgment SLA using L7 escalation computation.",
        threshold_key="threshold_minutes",
        threshold_unit="min",
        default_threshold=30.0,
        min_threshold=1.0,
        max_threshold=10080.0,
        data_source="alerts.Alert",
    ),
    "repeated_alert_frequency": ConditionSpec(
        condition_type="repeated_alert_frequency",
        categories=(PolicyCategory.ALERT_MANAGEMENT,),
        label_en="Repeated Alert Frequency",
        label_fa="تکرار هشدار فراتر از آستانه",
        description_en="Detects repeated alert occurrences inside the configured window.",
        threshold_key="threshold_count",
        threshold_unit="occurrences",
        default_threshold=5.0,
        min_threshold=2.0,
        max_threshold=10000.0,
        data_source="alerts.Alert",
    ),
    "incident_unresolved_duration": ConditionSpec(
        condition_type="incident_unresolved_duration",
        categories=(PolicyCategory.INCIDENT_RESPONSE,),
        label_en="Incident Unresolved Beyond Duration",
        label_fa="رخداد حل‌نشده فراتر از مدت مجاز",
        description_en="Detects active incidents remaining unresolved beyond the configured duration.",
        threshold_key="threshold_minutes",
        threshold_unit="min",
        default_threshold=60.0,
        min_threshold=1.0,
        max_threshold=43200.0,
        data_source="incidents.Incident",
    ),
    "action_item_overdue": ConditionSpec(
        condition_type="action_item_overdue",
        categories=(PolicyCategory.INCIDENT_RESPONSE,),
        label_en="Action Item Overdue",
        label_fa="اقدام اصلاحی عقب‌افتاده",
        description_en="Detects open/in-progress/blocked incident action items past their due_at timestamp.",
        threshold_key="threshold_count",
        threshold_unit="items",
        default_threshold=1.0,
        min_threshold=1.0,
        max_threshold=1000.0,
        data_source="incidents.IncidentActionItem",
    ),
}


@dataclass(frozen=True, slots=True)
class ActionSpec:
    action_type: str
    label_en: str
    label_fa: str
    description_en: str
    consequential: bool
    requires_approval_default: bool
    advisory_only: bool


ACTION_REGISTRY: dict[str, ActionSpec] = {
    PolicyActionType.CREATE_ALERT: ActionSpec(
        action_type=PolicyActionType.CREATE_ALERT,
        label_en="Create Alert",
        label_fa="ایجاد هشدار",
        description_en="Creates an idempotent alert when a valid AlertRule and service scope are configured.",
        consequential=True,
        requires_approval_default=True,
        advisory_only=False,
    ),
    PolicyActionType.CREATE_INCIDENT_FROM_ALERT: ActionSpec(
        action_type=PolicyActionType.CREATE_INCIDENT_FROM_ALERT,
        label_en="Create Incident from Alert",
        label_fa="ایجاد رخداد از هشدار",
        description_en="Reuses L7 transactional create_incident_from_alert (requires human approval).",
        consequential=True,
        requires_approval_default=True,
        advisory_only=False,
    ),
    PolicyActionType.LINK_EXISTING_INCIDENT: ActionSpec(
        action_type=PolicyActionType.LINK_EXISTING_INCIDENT,
        label_en="Link Existing Incident",
        label_fa="اتصال به رخداد موجود",
        description_en="Reuses L7 idempotent link_alert_to_incident (requires human approval).",
        consequential=True,
        requires_approval_default=True,
        advisory_only=False,
    ),
    PolicyActionType.CREATE_ACTION_ITEM: ActionSpec(
        action_type=PolicyActionType.CREATE_ACTION_ITEM,
        label_en="Create Action Item",
        label_fa="ایجاد اقدام اصلاحی",
        description_en="Reuses L4 IncidentActionItem creation when incident scope & permissions permit (requires approval).",
        consequential=True,
        requires_approval_default=True,
        advisory_only=False,
    ),
    PolicyActionType.RECOMMEND_ACTION_ITEM: ActionSpec(
        action_type=PolicyActionType.RECOMMEND_ACTION_ITEM,
        label_en="Recommend Action Item",
        label_fa="پیشنهاد اقدام اصلاحی",
        description_en="Records an advisory action-item recommendation only (never reported as executed).",
        consequential=False,
        requires_approval_default=False,
        advisory_only=True,
    ),
    PolicyActionType.REQUIRE_HUMAN_REVIEW: ActionSpec(
        action_type=PolicyActionType.REQUIRE_HUMAN_REVIEW,
        label_en="Require Human Review",
        label_fa="نیاز به بررسی انسانی",
        description_en="Queues a pending_approval review item for operator sign-off.",
        consequential=True,
        requires_approval_default=True,
        advisory_only=False,
    ),
    PolicyActionType.RECORD_OPERATIONAL_RECOMMENDATION: ActionSpec(
        action_type=PolicyActionType.RECORD_OPERATIONAL_RECOMMENDATION,
        label_en="Record Operational Recommendation",
        label_fa="ثبت توصیه عملیاتی",
        description_en="Stores an explainable operational recommendation without mutating domain records.",
        consequential=False,
        requires_approval_default=False,
        advisory_only=True,
    ),
}

RESOURCE_UTILIZATION_DEFAULT_METRICS: tuple[str, ...] = (
    "cpu_utilization",
    "system.cpu.utilization",
    "memory_utilization",
    "system.memory.utilization",
    "disk_utilization",
    "system.filesystem.utilization",
)

LATENCY_DEFAULT_METRICS: tuple[str, ...] = (
    "http_request_duration_ms",
    "http.server.request.duration",
    "latency_ms",
    "request_latency_ms",
)


def get_policy_catalog_payload() -> dict[str, Any]:
    """Return bounded categories, conditions, actions, and explicit execution limitations."""
    return {
        "execution_mode": "on_demand",
        "scheduler_enabled": False,
        "scheduled_evaluation_note": (
            "Background/scheduled policy evaluation is not deployed in this environment. "
            "Policies are evaluated safely on demand via authorized API endpoints."
        ),
        "categories": [
            {"value": choice.value, "label": choice.label}
            for choice in PolicyCategory
        ],
        "conditions": [
            {
                "condition_type": spec.condition_type,
                "categories": list(spec.categories),
                "label_en": spec.label_en,
                "label_fa": spec.label_fa,
                "description_en": spec.description_en,
                "threshold_key": spec.threshold_key,
                "threshold_unit": spec.threshold_unit,
                "default_threshold": spec.default_threshold,
                "min_threshold": spec.min_threshold,
                "max_threshold": spec.max_threshold,
                "data_source": spec.data_source,
            }
            for spec in CONDITION_REGISTRY.values()
        ],
        "actions": [
            {
                "action_type": spec.action_type,
                "label_en": spec.label_en,
                "label_fa": spec.label_fa,
                "description_en": spec.description_en,
                "consequential": spec.consequential,
                "requires_approval_default": spec.requires_approval_default,
                "advisory_only": spec.advisory_only,
            }
            for spec in ACTION_REGISTRY.values()
        ],
        "forbidden_actions": [
            "auto_close_incident",
            "auto_resolve_unrelated_alerts",
            "delete_historical_records",
            "execute_shell_command",
            "modify_infrastructure_or_production_config",
            "arbitrary_code_or_sql_execution",
        ],
    }


def _to_finite_float(value: Any, *, field_name: str) -> float:
    if isinstance(value, bool) or value is None:
        raise ValidationError({field_name: [f"{field_name} must be a finite number."]})
    try:
        num = float(value)
    except (TypeError, ValueError) as exc:
        raise ValidationError({field_name: [f"{field_name} must be a finite number."]}) from exc
    if not math.isfinite(num):
        raise ValidationError({field_name: [f"{field_name} must be a finite number."]})
    return num


def _validate_optional_uuid_str(value: Any, *, field_name: str) -> str:
    raw = str(value or "").strip()
    if not raw:
        return ""
    try:
        return str(uuid.UUID(raw))
    except ValueError as exc:
        raise ValidationError({field_name: [f"{field_name} must be a valid UUID."]}) from exc


def validate_condition_config(category: str, condition_config: Any) -> dict[str, Any]:
    """Validate condition_config strictly against the bounded CONDITION_REGISTRY."""
    if not isinstance(condition_config, dict):
        raise ValidationError({"condition_config": ["condition_config must be a JSON object."]})
    condition_type = str(condition_config.get("condition_type") or "").strip()
    if not condition_type:
        raise ValidationError({"condition_config": ["condition_type is required."]})
    spec = CONDITION_REGISTRY.get(condition_type)
    if spec is None:
        raise ValidationError(
            {
                "condition_config": [
                    f"Unsupported condition_type '{condition_type}'. Arbitrary code, SQL, or shell conditions are not allowed."
                ]
            }
        )
    if category not in spec.categories:
        raise ValidationError(
            {
                "condition_config": [
                    f"Condition '{condition_type}' is not valid for category '{category}'. "
                    f"Supported categories: {', '.join(spec.categories)}."
                ]
            }
        )

    raw_threshold = condition_config.get(spec.threshold_key, condition_config.get("threshold"))
    if raw_threshold is None:
        threshold = spec.default_threshold
    else:
        threshold = _to_finite_float(raw_threshold, field_name=f"condition_config.{spec.threshold_key}")
    if threshold < spec.min_threshold or threshold > spec.max_threshold:
        raise ValidationError(
            {
                "condition_config": [
                    f"{spec.threshold_key} must be between {spec.min_threshold} and {spec.max_threshold}."
                ]
            }
        )

    normalized: dict[str, Any] = {
        "condition_type": condition_type,
        spec.threshold_key: round(threshold, 4),
    }

    if "min_samples" in condition_config and condition_config["min_samples"] is not None:
        min_samples = int(_to_finite_float(condition_config["min_samples"], field_name="condition_config.min_samples"))
        if min_samples < 1 or min_samples > 100000:
            raise ValidationError({"condition_config": ["min_samples must be between 1 and 100000."]})
        normalized["min_samples"] = min_samples

    metric_name = str(condition_config.get("metric_name") or "").strip()
    if metric_name:
        if len(metric_name) > 160:
            raise ValidationError({"condition_config": ["metric_name must be <= 160 characters."]})
        normalized["metric_name"] = metric_name

    slo_id = _validate_optional_uuid_str(condition_config.get("slo_id"), field_name="condition_config.slo_id")
    if slo_id:
        normalized["slo_id"] = slo_id

    severity_in = condition_config.get("severity_in")
    if severity_in is not None:
        if not isinstance(severity_in, list):
            raise ValidationError({"condition_config": ["severity_in must be a list."]})
        allowed = set(LogEvent.Severity.values)
        cleaned_sev = [str(s).strip().lower() for s in severity_in if str(s).strip()]
        invalid = [s for s in cleaned_sev if s not in allowed]
        if invalid:
            raise ValidationError({"condition_config": [f"Invalid severities: {', '.join(invalid)}."]})
        if cleaned_sev:
            normalized["severity_in"] = cleaned_sev

    return normalized


def validate_evaluation_config(evaluation_config: Any) -> dict[str, Any]:
    """Validate bounded evaluation configuration (on-demand only)."""
    if evaluation_config is None:
        return {"window_minutes": DEFAULT_WINDOW_MINUTES, "evaluation_mode": "on_demand"}
    if not isinstance(evaluation_config, dict):
        raise ValidationError({"evaluation_config": ["evaluation_config must be a JSON object."]})
    mode = str(evaluation_config.get("evaluation_mode") or "on_demand").strip().lower()
    if mode != "on_demand":
        raise ValidationError(
            {
                "evaluation_config": [
                    "Only 'on_demand' evaluation_mode is supported. Scheduled background execution is not available."
                ]
            }
        )
    raw_window = evaluation_config.get("window_minutes", DEFAULT_WINDOW_MINUTES)
    if isinstance(raw_window, bool):
        raise ValidationError({"evaluation_config": ["window_minutes must be an integer."]})
    try:
        window_minutes = int(raw_window)
    except (TypeError, ValueError) as exc:
        raise ValidationError({"evaluation_config": ["window_minutes must be an integer."]}) from exc
    if window_minutes < 1 or window_minutes > MAX_WINDOW_MINUTES:
        raise ValidationError(
            {"evaluation_config": [f"window_minutes must be between 1 and {MAX_WINDOW_MINUTES}."]}
        )
    return {
        "window_minutes": window_minutes,
        "evaluation_mode": "on_demand",
    }


def validate_response_config(response_config: Any) -> dict[str, Any]:
    """Validate controlled response actions strictly against ACTION_REGISTRY."""
    if response_config is None:
        return {
            "actions": [
                {
                    "action_type": PolicyActionType.RECORD_OPERATIONAL_RECOMMENDATION,
                    "requires_approval": False,
                    "summary": "",
                }
            ],
            "require_approval": True,
        }
    if not isinstance(response_config, dict):
        raise ValidationError({"response_config": ["response_config must be a JSON object."]})

    raw_actions = response_config.get("actions")
    if not isinstance(raw_actions, list) or len(raw_actions) == 0:
        raise ValidationError({"response_config": ["response_config.actions must be a non-empty list."]})
    if len(raw_actions) > MAX_RESPONSE_ACTIONS:
        raise ValidationError(
            {"response_config": [f"At most {MAX_RESPONSE_ACTIONS} actions are permitted per policy."]}
        )

    cleaned_actions: list[dict[str, Any]] = []
    for idx, item in enumerate(raw_actions):
        if not isinstance(item, dict):
            raise ValidationError(
                {"response_config": [f"Action at index {idx} must be a JSON object."]}
            )
        action_type = str(item.get("action_type") or "").strip()
        spec = ACTION_REGISTRY.get(action_type)
        if spec is None:
            raise ValidationError(
                {
                    "response_config": [
                        f"Unsupported action_type '{action_type}'. Destructive or arbitrary actions are forbidden."
                    ]
                }
            )
        requires_approval = bool(item.get("requires_approval", spec.requires_approval_default))
        if spec.consequential:
            # Consequential actions must always enforce human approval.
            requires_approval = True
        entry: dict[str, Any] = {
            "action_type": action_type,
            "requires_approval": requires_approval,
        }
        for key in ("alert_rule_id", "alert_id", "incident_id"):
            val = item.get(key)
            if val is not None and str(val).strip():
                entry[key] = _validate_optional_uuid_str(val, field_name=f"response_config.{key}")
        for key in ("priority", "category", "title", "summary"):
            val = item.get(key)
            if val is not None and str(val).strip():
                entry[key] = str(val).strip()[:240]
        cleaned_actions.append(entry)

    return {
        "actions": cleaned_actions,
        "require_approval": bool(response_config.get("require_approval", True)),
    }


@dataclass(slots=True)
class EvaluationOutcome:
    evaluation_status: str
    condition_result: bool | None
    source_references: dict[str, Any]
    data_completeness: dict[str, Any]
    explanation: str


def evaluate_policy_condition(
    *,
    organization: Organization,
    service: Service | None,
    environment: Environment | None,
    condition_config: dict[str, Any],
    evaluation_config: dict[str, Any],
    now: datetime | None = None,
) -> EvaluationOutcome:
    """Evaluate a single policy condition against real persisted LogBridge data."""
    ref_now = now or timezone.now()
    condition_type = str((condition_config or {}).get("condition_type") or "").strip()
    spec = CONDITION_REGISTRY.get(condition_type)
    if spec is None:
        return EvaluationOutcome(
            evaluation_status=PolicyEvaluation.EvaluationStatus.UNSUPPORTED,
            condition_result=None,
            source_references={"condition_type": condition_type or "missing"},
            data_completeness={"status": "unsupported", "samples_found": 0},
            explanation=(
                f"Condition type '{condition_type or 'missing'}' is not supported by the "
                "bounded Operational Policy Engine."
            ),
        )

    window_minutes = int((evaluation_config or {}).get("window_minutes") or DEFAULT_WINDOW_MINUTES)
    window_start = ref_now - timedelta(minutes=window_minutes)
    threshold = float(
        condition_config.get(spec.threshold_key, condition_config.get("threshold", spec.default_threshold))
    )

    try:
        if condition_type == "availability_below_threshold":
            return _eval_availability_slo(
                organization=organization,
                service=service,
                environment=environment,
                condition_config=condition_config,
                threshold_pct=threshold,
            )
        if condition_type == "slo_burn_rate_exceeded":
            return _eval_slo_burn_rate(
                organization=organization,
                service=service,
                environment=environment,
                condition_config=condition_config,
                threshold=threshold,
            )
        if condition_type == "error_rate_exceeded":
            return _eval_error_rate(
                organization=organization,
                service=service,
                environment=environment,
                condition_config=condition_config,
                window_start=window_start,
                window_minutes=window_minutes,
                threshold_pct=threshold,
            )
        if condition_type == "latency_exceeded":
            return _eval_metric_threshold(
                organization=organization,
                service=service,
                environment=environment,
                condition_config=condition_config,
                window_start=window_start,
                window_minutes=window_minutes,
                threshold=threshold,
                default_names=LATENCY_DEFAULT_METRICS,
                unit="ms",
                metric_label="latency",
            )
        if condition_type == "resource_utilization_exceeded":
            return _eval_metric_threshold(
                organization=organization,
                service=service,
                environment=environment,
                condition_config=condition_config,
                window_start=window_start,
                window_minutes=window_minutes,
                threshold=threshold,
                default_names=RESOURCE_UTILIZATION_DEFAULT_METRICS,
                unit="%",
                metric_label="resource utilization",
            )
        if condition_type == "alert_unacknowledged_overdue":
            return _eval_alert_unacknowledged_overdue(
                organization=organization,
                service=service,
                environment=environment,
                condition_config=condition_config,
                threshold_minutes=threshold,
                now=ref_now,
            )
        if condition_type == "repeated_alert_frequency":
            return _eval_repeated_alert_frequency(
                organization=organization,
                service=service,
                environment=environment,
                condition_config=condition_config,
                window_start=window_start,
                window_minutes=window_minutes,
                threshold_count=threshold,
            )
        if condition_type == "incident_unresolved_duration":
            return _eval_incident_unresolved_duration(
                organization=organization,
                service=service,
                environment=environment,
                condition_config=condition_config,
                threshold_minutes=threshold,
                now=ref_now,
            )
        if condition_type == "action_item_overdue":
            return _eval_action_item_overdue(
                organization=organization,
                service=service,
                environment=environment,
                threshold_count=threshold,
                now=ref_now,
            )
    except Exception as exc:  # noqa: BLE001 — fail safely as evaluation_error
        return EvaluationOutcome(
            evaluation_status=PolicyEvaluation.EvaluationStatus.EVALUATION_ERROR,
            condition_result=None,
            source_references={"condition_type": condition_type},
            data_completeness={"status": "error", "samples_found": 0},
            explanation=f"Condition evaluation failed safely: {type(exc).__name__}.",
        )

    return EvaluationOutcome(
        evaluation_status=PolicyEvaluation.EvaluationStatus.UNSUPPORTED,
        condition_result=None,
        source_references={"condition_type": condition_type},
        data_completeness={"status": "unsupported", "samples_found": 0},
        explanation=f"Condition '{condition_type}' has no registered evaluator.",
    )


def _eval_availability_slo(
    *,
    organization: Organization,
    service: Service | None,
    environment: Environment | None,
    condition_config: dict[str, Any],
    threshold_pct: float,
) -> EvaluationOutcome:
    slos_qs = ServiceLevelObjective.objects.filter(
        organization=organization,
        sli_type=ServiceLevelObjective.SLIType.AVAILABILITY,
        status=ServiceLevelObjective.Status.ACTIVE,
    )
    if service is not None:
        slos_qs = slos_qs.filter(service=service)
    if environment is not None:
        slos_qs = slos_qs.filter(environment=environment)
    slo_id = str(condition_config.get("slo_id") or "").strip()
    if slo_id:
        slos_qs = slos_qs.filter(pk=slo_id)

    slo_ids = list(slos_qs.values_list("id", flat=True)[:25])
    if not slo_ids:
        return EvaluationOutcome(
            evaluation_status=PolicyEvaluation.EvaluationStatus.INSUFFICIENT_DATA,
            condition_result=None,
            source_references={"source": "slos.SLOEvaluationSnapshot", "slo_count": 0},
            data_completeness={"status": "no_data", "samples_found": 0, "missing_fields": ["active_availability_slo"]},
            explanation="No active availability SLO exists in scope; cannot evaluate availability threshold.",
        )

    latest_snaps: list[SLOEvaluationSnapshot] = []
    for sid in slo_ids:
        snap = (
            SLOEvaluationSnapshot.objects.filter(organization=organization, slo_id=sid)
            .order_by("-evaluated_at")
            .first()
        )
        if snap is not None and snap.sli_value is not None:
            latest_snaps.append(snap)

    if not latest_snaps:
        return EvaluationOutcome(
            evaluation_status=PolicyEvaluation.EvaluationStatus.INSUFFICIENT_DATA,
            condition_result=None,
            source_references={"source": "slos.SLOEvaluationSnapshot", "slo_ids": [str(s) for s in slo_ids]},
            data_completeness={"status": "insufficient_telemetry", "samples_found": 0, "missing_fields": ["sli_value"]},
            explanation="Availability SLOs have no evaluated snapshot with a measured sli_value.",
        )

    breached = [s for s in latest_snaps if float(s.sli_value) < threshold_pct]
    lowest = min(latest_snaps, key=lambda s: float(s.sli_value))
    matched = len(breached) > 0
    return EvaluationOutcome(
        evaluation_status=(
            PolicyEvaluation.EvaluationStatus.MATCHED
            if matched
            else PolicyEvaluation.EvaluationStatus.NOT_MATCHED
        ),
        condition_result=matched,
        source_references={
            "source": "slos.SLOEvaluationSnapshot",
            "slo_ids": [str(s.slo_id) for s in latest_snaps],
            "snapshot_ids": [str(s.id) for s in latest_snaps],
            "lowest_sli_value": round(float(lowest.sli_value), 4),
            "threshold_pct": threshold_pct,
        },
        data_completeness={
            "status": "complete" if len(latest_snaps) == len(slo_ids) else "partial",
            "samples_found": len(latest_snaps),
            "required_samples": len(slo_ids),
        },
        explanation=(
            f"{len(breached)} of {len(latest_snaps)} availability SLO(s) below {threshold_pct}% "
            f"(lowest measured: {round(float(lowest.sli_value), 4)}%)."
            if matched
            else f"All {len(latest_snaps)} measured availability SLO(s) meet or exceed {threshold_pct}% "
            f"(lowest measured: {round(float(lowest.sli_value), 4)}%)."
        ),
    )


def _eval_slo_burn_rate(
    *,
    organization: Organization,
    service: Service | None,
    environment: Environment | None,
    condition_config: dict[str, Any],
    threshold: float,
) -> EvaluationOutcome:
    slos_qs = ServiceLevelObjective.objects.filter(
        organization=organization,
        status=ServiceLevelObjective.Status.ACTIVE,
    )
    if service is not None:
        slos_qs = slos_qs.filter(service=service)
    if environment is not None:
        slos_qs = slos_qs.filter(environment=environment)
    slo_id = str(condition_config.get("slo_id") or "").strip()
    if slo_id:
        slos_qs = slos_qs.filter(pk=slo_id)

    slo_ids = list(slos_qs.values_list("id", flat=True)[:25])
    if not slo_ids:
        return EvaluationOutcome(
            evaluation_status=PolicyEvaluation.EvaluationStatus.INSUFFICIENT_DATA,
            condition_result=None,
            source_references={"source": "slos.SLOEvaluationSnapshot", "slo_count": 0},
            data_completeness={"status": "no_data", "samples_found": 0, "missing_fields": ["active_slo"]},
            explanation="No active SLOs found in scope for burn-rate evaluation.",
        )

    measured: list[SLOEvaluationSnapshot] = []
    for sid in slo_ids:
        snap = (
            SLOEvaluationSnapshot.objects.filter(organization=organization, slo_id=sid)
            .order_by("-evaluated_at")
            .first()
        )
        if snap is not None and snap.burn_rate is not None:
            measured.append(snap)

    if not measured:
        return EvaluationOutcome(
            evaluation_status=PolicyEvaluation.EvaluationStatus.INSUFFICIENT_DATA,
            condition_result=None,
            source_references={"source": "slos.SLOEvaluationSnapshot", "slo_ids": [str(s) for s in slo_ids]},
            data_completeness={"status": "insufficient_telemetry", "samples_found": 0, "missing_fields": ["burn_rate"]},
            explanation="No SLO evaluation snapshots with a computed burn_rate are available.",
        )

    breached = [s for s in measured if float(s.burn_rate) > threshold]
    peak = max(measured, key=lambda s: float(s.burn_rate))
    matched = len(breached) > 0
    return EvaluationOutcome(
        evaluation_status=(
            PolicyEvaluation.EvaluationStatus.MATCHED
            if matched
            else PolicyEvaluation.EvaluationStatus.NOT_MATCHED
        ),
        condition_result=matched,
        source_references={
            "source": "slos.SLOEvaluationSnapshot",
            "slo_ids": [str(s.slo_id) for s in measured],
            "snapshot_ids": [str(s.id) for s in measured],
            "max_burn_rate": round(float(peak.burn_rate), 4),
            "threshold": threshold,
        },
        data_completeness={
            "status": "complete" if len(measured) == len(slo_ids) else "partial",
            "samples_found": len(measured),
            "required_samples": len(slo_ids),
        },
        explanation=(
            f"{len(breached)} of {len(measured)} SLO(s) exceed burn-rate threshold {threshold}x "
            f"(peak: {round(float(peak.burn_rate), 4)}x)."
            if matched
            else f"All {len(measured)} measured SLO(s) are at or below burn-rate threshold {threshold}x "
            f"(peak: {round(float(peak.burn_rate), 4)}x)."
        ),
    )


def _eval_error_rate(
    *,
    organization: Organization,
    service: Service | None,
    environment: Environment | None,
    condition_config: dict[str, Any],
    window_start: datetime,
    window_minutes: int,
    threshold_pct: float,
) -> EvaluationOutcome:
    qs = LogEvent.objects.filter(organization=organization, occurred_at__gte=window_start)
    if service is not None:
        qs = qs.filter(service=service)
    if environment is not None:
        qs = qs.filter(environment=environment)

    total_events = qs.count()
    min_samples = int(condition_config.get("min_samples") or 1)
    if total_events == 0 or total_events < min_samples:
        return EvaluationOutcome(
            evaluation_status=PolicyEvaluation.EvaluationStatus.INSUFFICIENT_DATA,
            condition_result=None,
            source_references={
                "source": "telemetry.LogEvent",
                "window_minutes": window_minutes,
                "total_events": total_events,
            },
            data_completeness={
                "status": "no_data" if total_events == 0 else "insufficient_telemetry",
                "samples_found": total_events,
                "required_samples": min_samples,
            },
            explanation=(
                f"Insufficient log telemetry ({total_events} event(s) in {window_minutes}m; "
                f"minimum required: {min_samples}). Missing data is never treated as 0% error rate."
            ),
        )

    error_events = qs.filter(
        severity__in=[LogEvent.Severity.ERROR, LogEvent.Severity.CRITICAL]
    ).count()
    rate_pct = round((error_events / total_events) * 100.0, 4)
    matched = rate_pct > threshold_pct
    return EvaluationOutcome(
        evaluation_status=(
            PolicyEvaluation.EvaluationStatus.MATCHED
            if matched
            else PolicyEvaluation.EvaluationStatus.NOT_MATCHED
        ),
        condition_result=matched,
        source_references={
            "source": "telemetry.LogEvent",
            "window_minutes": window_minutes,
            "total_events": total_events,
            "error_events": error_events,
            "error_rate_pct": rate_pct,
            "threshold_pct": threshold_pct,
        },
        data_completeness={
            "status": "complete",
            "samples_found": total_events,
            "required_samples": min_samples,
        },
        explanation=(
            f"Measured error rate is {rate_pct}% ({error_events}/{total_events} events in {window_minutes}m), "
            f"exceeding threshold {threshold_pct}%."
            if matched
            else f"Measured error rate is {rate_pct}% ({error_events}/{total_events} events in {window_minutes}m), "
            f"within threshold {threshold_pct}%."
        ),
    )


def _eval_metric_threshold(
    *,
    organization: Organization,
    service: Service | None,
    environment: Environment | None,
    condition_config: dict[str, Any],
    window_start: datetime,
    window_minutes: int,
    threshold: float,
    default_names: tuple[str, ...],
    unit: str,
    metric_label: str,
) -> EvaluationOutcome:
    configured_name = str(condition_config.get("metric_name") or "").strip()
    candidate_names = (configured_name,) if configured_name else default_names

    series_qs = MetricSeries.objects.filter(
        organization=organization,
        name__in=list(candidate_names),
    )
    if service is not None:
        series_qs = series_qs.filter(service=service)
    if environment is not None:
        series_qs = series_qs.filter(environment=environment)

    series_ids = list(series_qs.values_list("id", flat=True)[:25])
    if not series_ids:
        return EvaluationOutcome(
            evaluation_status=PolicyEvaluation.EvaluationStatus.INSUFFICIENT_DATA,
            condition_result=None,
            source_references={
                "source": "telemetry.MetricSeries",
                "candidate_metrics": list(candidate_names),
                "window_minutes": window_minutes,
            },
            data_completeness={
                "status": "no_data",
                "samples_found": 0,
                "missing_fields": ["metric_series"],
            },
            explanation=(
                f"No trustworthy {metric_label} telemetry series found for "
                f"{', '.join(candidate_names)}. Policy engine never fabricates metrics."
            ),
        )

    points_qs = MetricPoint.objects.filter(
        organization=organization,
        series_id__in=series_ids,
        timestamp__gte=window_start,
    )
    agg = points_qs.aggregate(avg_val=Avg("value"), max_val=Max("value"), sample_count=Count("id"))
    sample_count = int(agg.get("sample_count") or 0)
    min_samples = int(condition_config.get("min_samples") or 1)
    if sample_count == 0 or sample_count < min_samples or agg.get("avg_val") is None:
        return EvaluationOutcome(
            evaluation_status=PolicyEvaluation.EvaluationStatus.INSUFFICIENT_DATA,
            condition_result=None,
            source_references={
                "source": "telemetry.MetricPoint",
                "series_ids": [str(s) for s in series_ids],
                "window_minutes": window_minutes,
            },
            data_completeness={
                "status": "insufficient_telemetry",
                "samples_found": sample_count,
                "required_samples": min_samples,
            },
            explanation=(
                f"Insufficient {metric_label} metric samples ({sample_count} point(s) in {window_minutes}m; "
                f"minimum required: {min_samples})."
            ),
        )

    avg_val = round(float(agg["avg_val"]), 4)
    max_val = round(float(agg["max_val"]), 4) if agg.get("max_val") is not None else avg_val
    matched = avg_val > threshold
    return EvaluationOutcome(
        evaluation_status=(
            PolicyEvaluation.EvaluationStatus.MATCHED
            if matched
            else PolicyEvaluation.EvaluationStatus.NOT_MATCHED
        ),
        condition_result=matched,
        source_references={
            "source": "telemetry.MetricPoint",
            "series_ids": [str(s) for s in series_ids],
            "window_minutes": window_minutes,
            "avg_value": avg_val,
            "max_value": max_val,
            "threshold": threshold,
            "unit": unit,
        },
        data_completeness={
            "status": "complete",
            "samples_found": sample_count,
            "required_samples": min_samples,
        },
        explanation=(
            f"Average {metric_label} is {avg_val}{unit} (max {max_val}{unit}) across {sample_count} sample(s), "
            f"exceeding threshold {threshold}{unit}."
            if matched
            else f"Average {metric_label} is {avg_val}{unit} (max {max_val}{unit}) across {sample_count} sample(s), "
            f"within threshold {threshold}{unit}."
        ),
    )


def _eval_alert_unacknowledged_overdue(
    *,
    organization: Organization,
    service: Service | None,
    environment: Environment | None,
    condition_config: dict[str, Any],
    threshold_minutes: float,
    now: datetime,
) -> EvaluationOutcome:
    qs = Alert.objects.select_related("rule").filter(
        organization=organization,
        status__in=[Alert.Status.OPEN, Alert.Status.REOPENED],
    )
    if service is not None:
        qs = qs.filter(service=service)
    if environment is not None:
        qs = qs.filter(environment=environment)
    severity_in = condition_config.get("severity_in")
    if isinstance(severity_in, list) and severity_in:
        qs = qs.filter(severity__in=severity_in)

    alerts = list(qs.order_by("first_detected_at")[:100])
    overdue_ids: list[str] = []
    for alert in alerts:
        esc_state = compute_alert_escalation_state(alert, now=now)
        baseline = alert.reopened_at or alert.first_detected_at or alert.created_at
        if baseline.tzinfo is None:
            baseline = baseline.replace(tzinfo=UTC)
        ref_now = now.replace(tzinfo=UTC) if now.tzinfo is None else now
        unack_age = (ref_now - baseline).total_seconds() / 60.0
        if (
            esc_state.get("is_escalation_due")
            or esc_state.get("is_ack_overdue")
            or unack_age >= threshold_minutes
        ):
            overdue_ids.append(str(alert.id))

    matched = len(overdue_ids) > 0
    return EvaluationOutcome(
        evaluation_status=(
            PolicyEvaluation.EvaluationStatus.MATCHED
            if matched
            else PolicyEvaluation.EvaluationStatus.NOT_MATCHED
        ),
        condition_result=matched,
        source_references={
            "source": "alerts.Alert",
            "checked_alerts": len(alerts),
            "overdue_alert_ids": overdue_ids[:25],
            "overdue_count": len(overdue_ids),
            "threshold_minutes": threshold_minutes,
        },
        data_completeness={
            "status": "complete",
            "samples_found": len(alerts),
            "required_samples": 0,
        },
        explanation=(
            f"{len(overdue_ids)} unacknowledged alert(s) exceed SLA or {threshold_minutes}m threshold."
            if matched
            else f"Checked {len(alerts)} unacknowledged alert(s); none exceed SLA or {threshold_minutes}m threshold."
        ),
    )


def _eval_repeated_alert_frequency(
    *,
    organization: Organization,
    service: Service | None,
    environment: Environment | None,
    condition_config: dict[str, Any],
    window_start: datetime,
    window_minutes: int,
    threshold_count: float,
) -> EvaluationOutcome:
    qs = Alert.objects.filter(
        organization=organization,
        last_detected_at__gte=window_start,
    )
    if service is not None:
        qs = qs.filter(service=service)
    if environment is not None:
        qs = qs.filter(environment=environment)
    severity_in = condition_config.get("severity_in")
    if isinstance(severity_in, list) and severity_in:
        qs = qs.filter(severity__in=severity_in)

    agg = qs.aggregate(
        alert_count=Count("id"),
        total_occurrences=Sum("occurrence_count"),
        max_occurrences=Max("occurrence_count"),
    )
    total_occ = int(agg.get("total_occurrences") or 0)
    alert_count = int(agg.get("alert_count") or 0)
    matched = total_occ >= int(threshold_count)
    return EvaluationOutcome(
        evaluation_status=(
            PolicyEvaluation.EvaluationStatus.MATCHED
            if matched
            else PolicyEvaluation.EvaluationStatus.NOT_MATCHED
        ),
        condition_result=matched,
        source_references={
            "source": "alerts.Alert",
            "window_minutes": window_minutes,
            "alert_count": alert_count,
            "total_occurrences": total_occ,
            "threshold_count": int(threshold_count),
        },
        data_completeness={
            "status": "complete",
            "samples_found": alert_count,
            "required_samples": 0,
        },
        explanation=(
            f"Detected {total_occ} alert occurrence(s) across {alert_count} alert(s) in {window_minutes}m "
            f"(threshold: {int(threshold_count)})."
            if matched
            else f"Detected {total_occ} alert occurrence(s) across {alert_count} alert(s) in {window_minutes}m, "
            f"below threshold {int(threshold_count)}."
        ),
    )


def _eval_incident_unresolved_duration(
    *,
    organization: Organization,
    service: Service | None,
    environment: Environment | None,
    condition_config: dict[str, Any],
    threshold_minutes: float,
    now: datetime,
) -> EvaluationOutcome:
    cutoff = now - timedelta(minutes=threshold_minutes)
    qs = Incident.objects.filter(
        organization=organization,
        status__in=Incident.ACTIVE_STATUSES,
    )
    if service is not None:
        qs = qs.filter(service=service)
    if environment is not None:
        qs = qs.filter(environment=environment)
    severity_in = condition_config.get("severity_in")
    if isinstance(severity_in, list) and severity_in:
        qs = qs.filter(severity__in=severity_in)

    total_active = qs.count()
    stale_ids = list(
        qs.filter(created_at__lte=cutoff).order_by("created_at").values_list("id", flat=True)[:25]
    )
    matched = len(stale_ids) > 0
    return EvaluationOutcome(
        evaluation_status=(
            PolicyEvaluation.EvaluationStatus.MATCHED
            if matched
            else PolicyEvaluation.EvaluationStatus.NOT_MATCHED
        ),
        condition_result=matched,
        source_references={
            "source": "incidents.Incident",
            "active_incidents": total_active,
            "unresolved_overdue_ids": [str(i) for i in stale_ids],
            "unresolved_overdue_count": len(stale_ids),
            "threshold_minutes": threshold_minutes,
        },
        data_completeness={
            "status": "complete",
            "samples_found": total_active,
            "required_samples": 0,
        },
        explanation=(
            f"{len(stale_ids)} active incident(s) unresolved for at least {threshold_minutes}m."
            if matched
            else f"Checked {total_active} active incident(s); none unresolved past {threshold_minutes}m."
        ),
    )


def _eval_action_item_overdue(
    *,
    organization: Organization,
    service: Service | None,
    environment: Environment | None,
    threshold_count: float,
    now: datetime,
) -> EvaluationOutcome:
    qs = IncidentActionItem.objects.select_related("incident").filter(
        organization=organization,
        status__in=list(IncidentActionItem.ACTIVE_STATUSES),
        due_at__isnull=False,
        due_at__lt=now,
    )
    if service is not None:
        qs = qs.filter(incident__service=service)
    if environment is not None:
        qs = qs.filter(incident__environment=environment)

    overdue_ids = list(qs.order_by("due_at").values_list("id", flat=True)[:25])
    overdue_count = qs.count()
    matched = overdue_count >= int(threshold_count)
    return EvaluationOutcome(
        evaluation_status=(
            PolicyEvaluation.EvaluationStatus.MATCHED
            if matched
            else PolicyEvaluation.EvaluationStatus.NOT_MATCHED
        ),
        condition_result=matched,
        source_references={
            "source": "incidents.IncidentActionItem",
            "overdue_action_item_ids": [str(i) for i in overdue_ids],
            "overdue_count": overdue_count,
            "threshold_count": int(threshold_count),
        },
        data_completeness={
            "status": "complete",
            "samples_found": overdue_count,
            "required_samples": 0,
        },
        explanation=(
            f"{overdue_count} active corrective action item(s) are overdue (threshold: {int(threshold_count)})."
            if matched
            else f"{overdue_count} active corrective action item(s) are overdue (below threshold {int(threshold_count)})."
        ),
    )
