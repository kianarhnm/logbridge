"""Deterministic SLO & Error Budget Reliability Intelligence calculations.

Design invariants:
- Zero fabricated numbers or telemetry: missing, insufficient, or unsupported telemetry
  always yields null attainment/forecast metrics and explicit 'unavailable' status.
- Exhaustion forecasts strictly derive from observed remaining error budget share and
  observed window/short-window burn rates over the configured rolling window.
- Observed facts are strictly separated from projected estimates.
- Unsupported, stale, and insufficient-data states never silently appear healthy.
- All organization-wide rollups respect tenant isolation and resource-scoped RBAC.
"""

from __future__ import annotations

import math
import uuid
from collections import defaultdict, deque
from datetime import datetime, timedelta
from typing import Any

from django.db.models import Q
from django.utils import timezone

from apps.incidents.models import Incident
from apps.organizations.models import Organization
from apps.rbac.engine import has_permission
from apps.rbac.resource_access import ResourceAccessPolicy
from apps.services.dependency_engine import compute_services_health_map
from apps.services.models import Environment, Service, ServiceDependency
from apps.slos.engine import ensure_utc_aware
from apps.slos.models import ServiceLevelObjective, SLOEvaluationSnapshot

UNVERIFIED_DATA_STATUSES: frozenset[str] = frozenset(
    {
        SLOEvaluationSnapshot.DataStatus.NO_DATA,
        SLOEvaluationSnapshot.DataStatus.INSUFFICIENT_TELEMETRY,
        SLOEvaluationSnapshot.DataStatus.UNSUPPORTED_TELEMETRY,
    }
)

RISK_TIER_RANK: dict[str, int] = {
    "critical": 0,
    "high": 1,
    "elevated": 2,
    "watch": 3,
    "unverified": 4,
    "healthy": 5,
    "archived": 6,
}

PRIORITY_RANK: dict[str, int] = {
    "P1": 0,
    "P2": 1,
    "P3": 2,
}


def _compute_daily_trend_delta(
    daily_series: list[dict[str, Any]] | None,
) -> dict[str, Any]:
    if not isinstance(daily_series, list) or not daily_series:
        return {
            "direction": "insufficient_history",
            "populated_days_count": 0,
            "total_days_count": 0,
            "recent_avg_consumed_pct": None,
            "prior_avg_consumed_pct": None,
        }

    populated = [
        pt
        for pt in daily_series
        if isinstance(pt, dict)
        and pt.get("consumed_error_budget_pct") is not None
        and isinstance(pt.get("consumed_error_budget_pct"), (int, float))
        and math.isfinite(float(pt["consumed_error_budget_pct"]))
    ]
    if len(populated) < 2:
        return {
            "direction": "insufficient_history",
            "populated_days_count": len(populated),
            "total_days_count": len(daily_series),
            "recent_avg_consumed_pct": (
                round(float(populated[-1]["consumed_error_budget_pct"]), 2)
                if len(populated) == 1
                else None
            ),
            "prior_avg_consumed_pct": None,
        }

    split = min(3, max(1, len(populated) // 2))
    recent = populated[-split:]
    prior = populated[:-split]
    recent_avg = sum(float(p["consumed_error_budget_pct"]) for p in recent) / len(recent)
    prior_avg = sum(float(p["consumed_error_budget_pct"]) for p in prior) / len(prior)
    delta = recent_avg - prior_avg

    if delta >= 15.0:
        direction = "worsening"
    elif delta <= -15.0:
        direction = "improving"
    else:
        direction = "stable"

    return {
        "direction": direction,
        "populated_days_count": len(populated),
        "total_days_count": len(daily_series),
        "recent_avg_consumed_pct": round(recent_avg, 2),
        "prior_avg_consumed_pct": round(prior_avg, 2),
    }


def _compute_forecast(
    *,
    slo: ServiceLevelObjective,
    snap: SLOEvaluationSnapshot | None,
) -> dict[str, Any]:
    if (
        snap is None
        or snap.data_status in UNVERIFIED_DATA_STATUSES
        or snap.remaining_budget_share_pct is None
    ):
        return {
            "forecast_status": "unavailable",
            "exhaustion_risk": "unknown",
            "estimated_hours_to_exhaustion": None,
            "sustained_hours_to_exhaustion": None,
            "projected_exhaustion_at": None,
            "effective_burn_rate": None,
            "is_projection": False,
            "projection_basis": "insufficient_or_unverified_telemetry",
            "projection_disclaimer": (
                "Forecast withheld because verified telemetry in the active window is missing, "
                "insufficient, or unsupported."
            ),
        }

    remaining_share = float(snap.remaining_budget_share_pct)
    evaluated_at = ensure_utc_aware(snap.evaluated_at)
    window_hours = float(slo.window_days) * 24.0
    cfg = slo.evaluation_config or {}
    burn_threshold = float(cfg.get("burn_rate_threshold", 2.0))

    if snap.is_exhausted or remaining_share <= 0.0:
        effective = max(
            [float(v) for v in (snap.burn_rate, snap.short_window_burn_rate) if v is not None]
            or [0.0]
        )
        return {
            "forecast_status": "exhausted",
            "exhaustion_risk": "critical",
            "estimated_hours_to_exhaustion": 0.0,
            "sustained_hours_to_exhaustion": 0.0,
            "projected_exhaustion_at": evaluated_at.isoformat(),
            "effective_burn_rate": round(effective, 4),
            "is_projection": False,
            "projection_basis": "observed_exhaustion",
            "projection_disclaimer": (
                "Error budget exhaustion (<= 0% remaining) is an observed measurement from "
                "completed telemetry in the rolling window."
            ),
        }

    burn_candidates = [
        float(v)
        for v in (snap.burn_rate, snap.short_window_burn_rate)
        if v is not None and math.isfinite(float(v))
    ]
    effective_burn = max(burn_candidates) if burn_candidates else 0.0
    sustained_burn = (
        float(snap.burn_rate)
        if snap.burn_rate is not None and math.isfinite(float(snap.burn_rate))
        else 0.0
    )

    if effective_burn <= 0.0:
        return {
            "forecast_status": "stable",
            "exhaustion_risk": "low",
            "estimated_hours_to_exhaustion": None,
            "sustained_hours_to_exhaustion": None,
            "projected_exhaustion_at": None,
            "effective_burn_rate": 0.0,
            "is_projection": False,
            "projection_basis": "zero_observed_burn",
            "projection_disclaimer": (
                "Zero failing events observed in evaluated windows; no depletion timeline projected."
            ),
        }

    estimated_hours = round((remaining_share / 100.0) * window_hours / effective_burn, 2)
    sustained_hours = (
        round((remaining_share / 100.0) * window_hours / sustained_burn, 2)
        if sustained_burn > 0.0
        else None
    )
    projected_at = (evaluated_at + timedelta(hours=estimated_hours)).isoformat()

    consumed = float(snap.consumed_error_budget_pct or 0.0)
    if estimated_hours <= 24.0 or effective_burn >= max(burn_threshold * 2.0, 6.0):
        exhaustion_risk = "critical"
        forecast_status = "fast_depletion"
    elif estimated_hours <= 72.0 or effective_burn >= burn_threshold:
        exhaustion_risk = "high"
        forecast_status = "accelerating"
    elif estimated_hours <= window_hours or consumed >= 75.0:
        exhaustion_risk = "elevated"
        forecast_status = "depleting_within_window"
    else:
        exhaustion_risk = "low"
        forecast_status = "sustainable"

    return {
        "forecast_status": forecast_status,
        "exhaustion_risk": exhaustion_risk,
        "estimated_hours_to_exhaustion": estimated_hours,
        "sustained_hours_to_exhaustion": sustained_hours,
        "projected_exhaustion_at": projected_at,
        "effective_burn_rate": round(effective_burn, 4),
        "is_projection": True,
        "projection_basis": "observed_burn_rate_extrapolation",
        "projection_disclaimer": (
            f"Projected linear depletion at effective burn rate {effective_burn:.2f}x over "
            f"remaining {remaining_share:.1f}% budget share; not an observed failure count."
        ),
    }


def _classify_burn_velocity(
    *,
    slo: ServiceLevelObjective,
    snap: SLOEvaluationSnapshot | None,
) -> str:
    if snap is None or snap.data_status in UNVERIFIED_DATA_STATUSES or snap.burn_rate is None:
        return "none"
    cfg = slo.evaluation_config or {}
    burn_threshold = float(cfg.get("burn_rate_threshold", 2.0))
    long_burn = float(snap.burn_rate)
    short_burn = float(snap.short_window_burn_rate) if snap.short_window_burn_rate is not None else None

    if short_burn is not None and short_burn >= burn_threshold and long_burn >= 1.0:
        return "critical_dual_window"
    if short_burn is not None and short_burn >= burn_threshold:
        return "fast_spike"
    if long_burn >= 1.0:
        return "slow_sustained"
    if long_burn > 0.0 or (short_burn is not None and short_burn > 0.0):
        return "normal"
    return "zero_burn"


def _compute_reliability_history(
    *,
    latest_evaluation: SLOEvaluationSnapshot | None,
    previous_evaluation: SLOEvaluationSnapshot | None = None,
    recent_evaluations: list[SLOEvaluationSnapshot] | None = None,
) -> dict[str, Any]:
    ordered: list[SLOEvaluationSnapshot] = []
    if recent_evaluations:
        ordered = list(recent_evaluations)
    elif latest_evaluation is not None:
        ordered = [latest_evaluation]
        if previous_evaluation is not None and previous_evaluation.id != latest_evaluation.id:
            ordered.append(previous_evaluation)

    curr = ordered[0] if ordered else latest_evaluation
    prev = ordered[1] if len(ordered) >= 2 else previous_evaluation

    if curr is None:
        return {
            "snapshot_count": 0,
            "previous_data_status": None,
            "previous_evaluated_at": None,
            "status_transition": None,
            "status_changed": False,
            "sli_delta": None,
            "burn_rate_delta": None,
            "consumed_budget_delta_pct": None,
            "trajectory_summary": "No evaluation snapshots recorded yet.",
            "transitions": [],
        }

    transitions: list[dict[str, Any]] = []
    for idx, snap_item in enumerate(ordered[:6]):
        older = ordered[idx + 1] if (idx + 1) < len(ordered) else None
        sli_d: float | None = None
        burn_d: float | None = None
        if (
            older is not None
            and snap_item.data_status not in UNVERIFIED_DATA_STATUSES
            and older.data_status not in UNVERIFIED_DATA_STATUSES
        ):
            if snap_item.sli_value is not None and older.sli_value is not None:
                sli_d = round(float(snap_item.sli_value) - float(older.sli_value), 4)
            if snap_item.burn_rate is not None and older.burn_rate is not None:
                burn_d = round(float(snap_item.burn_rate) - float(older.burn_rate), 4)
        transitions.append(
            {
                "snapshot_id": str(snap_item.id),
                "evaluated_at": ensure_utc_aware(snap_item.evaluated_at).isoformat(),
                "data_status": snap_item.data_status,
                "previous_status": older.data_status if older is not None else None,
                "status_changed": bool(older is not None and snap_item.data_status != older.data_status),
                "sli_value": snap_item.sli_value,
                "sli_delta": sli_d,
                "burn_rate": snap_item.burn_rate,
                "burn_rate_delta": burn_d,
                "total_events": snap_item.total_events,
            }
        )

    if prev is None:
        return {
            "snapshot_count": len(ordered),
            "previous_data_status": None,
            "previous_evaluated_at": None,
            "status_transition": None,
            "status_changed": False,
            "sli_delta": None,
            "burn_rate_delta": None,
            "consumed_budget_delta_pct": None,
            "trajectory_summary": (
                f"Initial observed snapshot recorded in '{curr.data_status}' state."
            ),
            "transitions": transitions,
        }

    status_changed = curr.data_status != prev.data_status
    transition_label = f"{prev.data_status}->{curr.data_status}"
    sli_delta: float | None = None
    burn_delta: float | None = None
    consumed_delta: float | None = None

    if (
        curr.data_status not in UNVERIFIED_DATA_STATUSES
        and prev.data_status not in UNVERIFIED_DATA_STATUSES
    ):
        if (
            curr.sli_value is not None
            and prev.sli_value is not None
            and math.isfinite(float(curr.sli_value))
            and math.isfinite(float(prev.sli_value))
        ):
            sli_delta = round(float(curr.sli_value) - float(prev.sli_value), 4)
        if (
            curr.burn_rate is not None
            and prev.burn_rate is not None
            and math.isfinite(float(curr.burn_rate))
            and math.isfinite(float(prev.burn_rate))
        ):
            burn_delta = round(float(curr.burn_rate) - float(prev.burn_rate), 4)
        if (
            curr.consumed_error_budget_pct is not None
            and prev.consumed_error_budget_pct is not None
            and math.isfinite(float(curr.consumed_error_budget_pct))
            and math.isfinite(float(prev.consumed_error_budget_pct))
        ):
            consumed_delta = round(
                float(curr.consumed_error_budget_pct) - float(prev.consumed_error_budget_pct), 2
            )

    delta_parts: list[str] = []
    if sli_delta is not None:
        delta_parts.append(f"SLI {sli_delta:+.4f}%")
    if burn_delta is not None:
        delta_parts.append(f"burn {burn_delta:+.2f}x")
    delta_suffix = f" ({', '.join(delta_parts)})" if delta_parts else ""

    if status_changed:
        trajectory_summary = (
            f"State transitioned from '{prev.data_status}' to '{curr.data_status}'{delta_suffix}."
        )
    else:
        trajectory_summary = (
            f"Remained in '{curr.data_status}' since prior evaluation{delta_suffix}."
        )

    return {
        "snapshot_count": len(ordered),
        "previous_data_status": prev.data_status,
        "previous_evaluated_at": ensure_utc_aware(prev.evaluated_at).isoformat(),
        "status_transition": transition_label,
        "status_changed": status_changed,
        "sli_delta": sli_delta,
        "burn_rate_delta": burn_delta,
        "consumed_budget_delta_pct": consumed_delta,
        "trajectory_summary": trajectory_summary,
        "transitions": transitions,
    }


def compute_slo_intelligence(
    *,
    slo: ServiceLevelObjective,
    latest_evaluation: SLOEvaluationSnapshot | None,
    active_alert: Any | None = None,
    active_incident: Any | None = None,
    degraded_upstream_services: list[str] | None = None,
    degraded_upstream_details: list[dict[str, Any]] | None = None,
    downstream_impacted_count: int = 0,
    downstream_impacted_services: list[dict[str, Any]] | None = None,
    previous_evaluation: SLOEvaluationSnapshot | None = None,
    recent_evaluations: list[SLOEvaluationSnapshot] | None = None,
    now: datetime | None = None,
    stale_after_minutes: int = 60,
) -> dict[str, Any]:
    """Build deterministic reliability intelligence for a single SLO bundle."""
    ref_now = ensure_utc_aware(now or timezone.now())
    snap = latest_evaluation
    upstream_details = list(degraded_upstream_details or [])
    upstream_names = (
        list(degraded_upstream_services)
        if degraded_upstream_services is not None
        else [str(d.get("service_name", "")) for d in upstream_details if d.get("service_name")]
    )
    degraded_upstream_count = len(upstream_names)
    downstream_details = list(downstream_impacted_services or [])

    last_eval_at = (
        ensure_utc_aware(slo.last_evaluated_at)
        if slo.last_evaluated_at is not None
        else (ensure_utc_aware(snap.evaluated_at) if snap is not None else None)
    )
    eval_age_minutes: float | None = None
    is_stale = slo.status == ServiceLevelObjective.Status.ACTIVE and last_eval_at is None
    if last_eval_at is not None:
        eval_age_minutes = round(max(0.0, (ref_now - last_eval_at).total_seconds() / 60.0), 1)
        if slo.status == ServiceLevelObjective.Status.ACTIVE and eval_age_minutes > float(stale_after_minutes):
            is_stale = True

    forecast = _compute_forecast(slo=slo, snap=snap)
    burn_velocity = _classify_burn_velocity(slo=slo, snap=snap)
    trend = _compute_daily_trend_delta(snap.daily_series if snap is not None else None)
    reliability_history = _compute_reliability_history(
        latest_evaluation=snap,
        previous_evaluation=previous_evaluation,
        recent_evaluations=recent_evaluations,
    )

    drivers: list[str] = []
    score_breakdown: list[dict[str, Any]] = []
    observed_facts: list[dict[str, Any]] = []
    projected_estimates: list[dict[str, Any]] = []
    prioritized_actions: list[dict[str, Any]] = []

    def _add_action(
        *,
        action_id: str,
        priority: str,
        rule_code: str,
        title: str,
        detail: str,
        evidence: str,
    ) -> None:
        prioritized_actions.append(
            {
                "action_id": action_id,
                "priority": priority,
                "rule_code": rule_code,
                "title": title,
                "detail": detail,
                "evidence": evidence,
            }
        )

    is_verified = False

    if slo.status == ServiceLevelObjective.Status.ARCHIVED:
        risk_tier = "archived"
        risk_score = 0
        drivers.append("SLO is archived and excluded from active reliability scoring.")
        score_breakdown.append(
            {
                "factor": "posture",
                "label": "Archived Objective",
                "points": 0,
                "evidence": "status=archived",
                "kind": "posture",
            }
        )
        observed_facts.append(
            {
                "key": "slo_status",
                "label": "Objective Lifecycle",
                "value": "archived",
                "is_projection": False,
            }
        )
    elif snap is None:
        risk_tier = "unverified"
        score = 20
        drivers.append("No evaluation snapshot has been recorded yet.")
        score_breakdown.append(
            {
                "factor": "unverified_baseline",
                "label": "No Evaluation Snapshot",
                "points": 20,
                "evidence": "0 snapshots recorded",
                "kind": "observed",
            }
        )
        observed_facts.append(
            {
                "key": "snapshot_presence",
                "label": "Evaluation Snapshots",
                "value": "none",
                "is_projection": False,
            }
        )
        _add_action(
            action_id="run_initial_evaluation",
            priority="P2",
            rule_code="SLO_ACT_NO_SNAPSHOT_P2",
            title="Run initial SLO evaluation",
            detail="Run SLO evaluation to inspect telemetry and establish an initial baseline.",
            evidence="latest_evaluation=null",
        )
        risk_score = score
    elif snap.data_status == SLOEvaluationSnapshot.DataStatus.NO_DATA:
        risk_tier = "unverified"
        score = 25
        drivers.append(
            f"Zero qualifying telemetry events or metrics observed in the {slo.window_days}-day window."
        )
        score_breakdown.append(
            {
                "factor": "unverified_baseline",
                "label": "Missing Telemetry (no_data)",
                "points": 25,
                "evidence": f"0 qualifying samples in {slo.window_days}d window",
                "kind": "observed",
            }
        )
        observed_facts.append(
            {
                "key": "sample_volume",
                "label": "Qualifying Samples",
                "value": f"0 events ({slo.window_days}d window)",
                "is_projection": False,
            }
        )
        _add_action(
            action_id="verify_telemetry_ingestion",
            priority="P3",
            rule_code="SLO_ACT_MISSING_TELEMETRY_P3",
            title="Verify telemetry pipeline ingestion",
            detail="Verify OpenTelemetry metric series or structured log ingestion for this service/environment.",
            evidence=f"data_status=no_data, total_events=0 ({slo.window_days}d)",
        )
        risk_score = score
    elif snap.data_status == SLOEvaluationSnapshot.DataStatus.INSUFFICIENT_TELEMETRY:
        risk_tier = "unverified"
        score = 30
        min_ev = int((slo.evaluation_config or {}).get("min_events", 20))
        drivers.append(
            f"Sample volume ({snap.total_events}) is below minimum threshold for statistical reliability."
        )
        score_breakdown.append(
            {
                "factor": "unverified_baseline",
                "label": "Insufficient Sample Volume",
                "points": 30,
                "evidence": f"{snap.total_events} < min_events {min_ev}",
                "kind": "observed",
            }
        )
        observed_facts.append(
            {
                "key": "sample_volume",
                "label": "Sample Volume",
                "value": f"{snap.total_events} / {min_ev} min_events",
                "is_projection": False,
            }
        )
        _add_action(
            action_id="tune_traffic_coverage",
            priority="P3",
            rule_code="SLO_ACT_INSUFFICIENT_SAMPLES_P3",
            title="Increase coverage or adjust min_events",
            detail="Increase traffic coverage or adjust min_events / telemetry filters to cover the service workload.",
            evidence=f"total_events={snap.total_events}, min_events={min_ev}",
        )
        risk_score = score
    elif snap.data_status == SLOEvaluationSnapshot.DataStatus.UNSUPPORTED_TELEMETRY:
        risk_tier = "unverified"
        score = 35
        drivers.append(snap.status_reason or "Telemetry schema does not match the configured SLI definition.")
        score_breakdown.append(
            {
                "factor": "unverified_baseline",
                "label": "Unsupported Telemetry Shape",
                "points": 35,
                "evidence": snap.status_reason or "unsupported_telemetry",
                "kind": "observed",
            }
        )
        observed_facts.append(
            {
                "key": "telemetry_compatibility",
                "label": "Telemetry Compatibility",
                "value": snap.status_reason or "unsupported_telemetry",
                "is_projection": False,
            }
        )
        _add_action(
            action_id="fix_telemetry_schema",
            priority="P2",
            rule_code="SLO_ACT_UNSUPPORTED_TELEMETRY_P2",
            title="Align SLO metric/log configuration",
            detail="Inspect Telemetry Capabilities and align metric names or log latency attributes.",
            evidence=snap.status_reason or "data_status=unsupported_telemetry",
        )
        risk_score = score
    else:
        is_verified = True
        score = 0
        if snap.data_status == SLOEvaluationSnapshot.DataStatus.EXHAUSTED:
            score += 55
            consumed_val = (
                float(snap.consumed_error_budget_pct)
                if snap.consumed_error_budget_pct is not None
                else 100.0
            )
            drivers.append(
                f"Error budget exhausted ({consumed_val:.1f}% consumed; "
                f"{snap.bad_events} bad / {snap.total_events} total events)."
            )
            score_breakdown.append(
                {
                    "factor": "slo_status",
                    "label": "Error Budget Exhausted",
                    "points": 55,
                    "evidence": f"{consumed_val:.1f}% consumed ({snap.bad_events}/{snap.total_events} bad)",
                    "kind": "observed",
                }
            )
        elif snap.data_status == SLOEvaluationSnapshot.DataStatus.BREACHING:
            score += 42
            sli_display = f"{snap.sli_value:.3f}%" if snap.sli_value is not None else "n/a"
            drivers.append(
                f"SLO actively breaching objective or burn-rate threshold "
                f"(SLI {sli_display} vs target {slo.target_pct}%)."
            )
            score_breakdown.append(
                {
                    "factor": "slo_status",
                    "label": "SLO Breaching Threshold",
                    "points": 42,
                    "evidence": f"SLI {sli_display} vs target {slo.target_pct}%",
                    "kind": "observed",
                }
            )
        elif snap.data_status == SLOEvaluationSnapshot.DataStatus.WARNING:
            score += 24
            consumed_val = (
                float(snap.consumed_error_budget_pct)
                if snap.consumed_error_budget_pct is not None
                else 0.0
            )
            drivers.append(f"Error budget warning: {consumed_val:.1f}% consumed.")
            score_breakdown.append(
                {
                    "factor": "slo_status",
                    "label": "Budget Warning Threshold",
                    "points": 24,
                    "evidence": f"{consumed_val:.1f}% budget consumed",
                    "kind": "observed",
                }
            )

        observed_facts.extend(
            [
                {
                    "key": "sli_value",
                    "label": "Observed SLI",
                    "value": (
                        f"{snap.sli_value:.4f}% (target {slo.target_pct}%)"
                        if snap.sli_value is not None
                        else "n/a"
                    ),
                    "is_projection": False,
                },
                {
                    "key": "error_budget_consumed",
                    "label": "Observed Budget Consumed",
                    "value": (
                        f"{snap.consumed_error_budget_pct:.2f}% "
                        f"({snap.bad_events} bad / {snap.total_events} total)"
                        if snap.consumed_error_budget_pct is not None
                        else "n/a"
                    ),
                    "is_projection": False,
                },
                {
                    "key": "window_burn_rate",
                    "label": "Window Burn Rate",
                    "value": f"{snap.burn_rate:.2f}x" if snap.burn_rate is not None else "n/a",
                    "is_projection": False,
                },
                {
                    "key": "short_burn_rate",
                    "label": "Short-Window Burn Rate",
                    "value": (
                        f"{snap.short_window_burn_rate:.2f}x"
                        if snap.short_window_burn_rate is not None
                        else "n/a"
                    ),
                    "is_projection": False,
                },
            ]
        )

        short_b = float(snap.short_window_burn_rate or 0.0)
        long_b = float(snap.burn_rate or 0.0)
        burn_pts = 0
        if short_b >= 4.0:
            burn_pts = 20
        elif short_b >= 2.0 or long_b >= 2.0:
            burn_pts = 14
        elif long_b >= 1.0:
            burn_pts = 8
        if burn_pts > 0:
            score += burn_pts
            score_breakdown.append(
                {
                    "factor": "burn_velocity",
                    "label": f"Burn Velocity ({burn_velocity})",
                    "points": burn_pts,
                    "evidence": f"short={short_b:.2f}x, window={long_b:.2f}x",
                    "kind": "observed",
                }
            )

        if burn_velocity == "critical_dual_window":
            drivers.append(
                f"Dual-window burn detected (short {short_b:.2f}x, window {long_b:.2f}x)."
            )
            _add_action(
                action_id="mitigate_dual_window_burn",
                priority="P1",
                rule_code="SLO_ACT_DUAL_BURN_P1",
                title="Mitigate sustained dual-window burn",
                detail=(
                    f"Mitigate active failure source driving dual-window burn "
                    f"(short {short_b:.2f}x, window {long_b:.2f}x)."
                ),
                evidence=f"burn_velocity=critical_dual_window, short={short_b:.2f}x, long={long_b:.2f}x",
            )
        elif burn_velocity == "fast_spike":
            drivers.append(
                f"Short-window burn spike at {short_b:.2f}x threatens rapid budget exhaustion."
            )
        elif burn_velocity == "slow_sustained":
            drivers.append(
                f"Sustained window burn at {long_b:.2f}x exceeds steady-state budget pace (1.00x)."
            )

        if active_incident is not None:
            score += 12
            drivers.append(
                f"Correlated active incident: {active_incident.title} ({active_incident.status})."
            )
            score_breakdown.append(
                {
                    "factor": "active_incident",
                    "label": "Correlated Active Incident",
                    "points": 12,
                    "evidence": f"{active_incident.title} ({active_incident.status})",
                    "kind": "observed",
                }
            )
            observed_facts.append(
                {
                    "key": "active_incident",
                    "label": "Correlated Active Incident",
                    "value": f"{active_incident.title} ({active_incident.status})",
                    "is_projection": False,
                }
            )
            _add_action(
                action_id="triage_correlated_incident",
                priority="P1",
                rule_code="SLO_ACT_INCIDENT_P1",
                title="Triage correlated active incident",
                detail="Prioritize triage on the correlated active incident.",
                evidence=f"incident='{active_incident.title}' ({active_incident.status})",
            )

        if active_alert is not None:
            score += 6
            drivers.append(f"Open burn-rate alert (x{active_alert.occurrence_count} detections).")
            score_breakdown.append(
                {
                    "factor": "active_alert",
                    "label": "Open Burn-Rate Alert",
                    "points": 6,
                    "evidence": f"{active_alert.status} (x{active_alert.occurrence_count})",
                    "kind": "observed",
                }
            )
            observed_facts.append(
                {
                    "key": "active_alert",
                    "label": "Open Burn Alert",
                    "value": f"{active_alert.title} ({active_alert.status} · x{active_alert.occurrence_count})",
                    "is_projection": False,
                }
            )

        if degraded_upstream_count > 0:
            up_pts = min(10, degraded_upstream_count * 5)
            score += up_pts
            drivers.append(
                f"Degraded upstream dependencies detected: {', '.join(upstream_names[:3])}."
            )
            score_breakdown.append(
                {
                    "factor": "upstream_dependency",
                    "label": "Degraded Upstream Dependencies",
                    "points": up_pts,
                    "evidence": ", ".join(upstream_names[:3]),
                    "kind": "observed",
                }
            )
            observed_facts.append(
                {
                    "key": "degraded_upstream",
                    "label": "Degraded Upstream Services",
                    "value": ", ".join(upstream_names[:5]),
                    "is_projection": False,
                }
            )
            _add_action(
                action_id="check_degraded_upstream",
                priority="P2",
                rule_code="SLO_ACT_UPSTREAM_DEGRADED_P2",
                title="Inspect degraded upstream dependencies",
                detail=f"Check upstream dependency health ({', '.join(upstream_names[:2])}) for cascading failures.",
                evidence=f"degraded_upstream={', '.join(upstream_names[:3])}",
            )

        if trend["direction"] == "worsening":
            score += 5
            drivers.append(
                f"Daily consumption worsened (recent avg {trend['recent_avg_consumed_pct']}% vs prior {trend['prior_avg_consumed_pct']}%)."
            )
            score_breakdown.append(
                {
                    "factor": "daily_trend",
                    "label": "Worsening Daily Trend",
                    "points": 5,
                    "evidence": f"{trend['prior_avg_consumed_pct']}% -> {trend['recent_avg_consumed_pct']}%",
                    "kind": "observed",
                }
            )

        if forecast["estimated_hours_to_exhaustion"] is not None:
            hrs = float(forecast["estimated_hours_to_exhaustion"])
            if forecast["is_projection"]:
                projected_estimates.append(
                    {
                        "key": "projected_exhaustion",
                        "label": "Projected Budget Exhaustion",
                        "value": f"~{hrs:.1f}h at {forecast['effective_burn_rate']}x burn",
                        "is_projection": True,
                    }
                )
            if hrs == 0.0:
                _add_action(
                    action_id="freeze_releases_budget_exhausted",
                    priority="P1",
                    rule_code="SLO_ACT_BUDGET_EXHAUSTED_P1",
                    title="Freeze risky deployments",
                    detail="Freeze risky releases and isolate failing error paths until error budget recovers.",
                    evidence=f"consumed_error_budget_pct={snap.consumed_error_budget_pct}%, remaining_budget_share_pct={snap.remaining_budget_share_pct}%",
                )
            elif hrs <= 24.0:
                _add_action(
                    action_id="respond_fast_exhaustion",
                    priority="P1",
                    rule_code="SLO_ACT_FAST_DEPLETION_P1",
                    title="Engage incident response for fast depletion",
                    detail=f"Projected budget exhaustion in ~{hrs:.1f}h; engage incident response before full depletion.",
                    evidence=f"estimated_hours_to_exhaustion={hrs:.1f}h, effective_burn_rate={forecast['effective_burn_rate']}x",
                )

        if snap.is_incomplete_window:
            drivers.append(
                f"Partial window observation ({snap.window_coverage_pct:.1f}% of {slo.window_days}d window covered)."
            )

        risk_score = int(min(100, max(0, score)))
        if (
            snap.data_status == SLOEvaluationSnapshot.DataStatus.EXHAUSTED
            or forecast["exhaustion_risk"] == "critical"
            or risk_score >= 70
        ):
            risk_tier = "critical"
        elif (
            snap.data_status == SLOEvaluationSnapshot.DataStatus.BREACHING
            or forecast["exhaustion_risk"] == "high"
            or risk_score >= 45
        ):
            risk_tier = "high"
        elif (
            snap.data_status == SLOEvaluationSnapshot.DataStatus.WARNING
            or forecast["exhaustion_risk"] == "elevated"
            or risk_score >= 20
        ):
            risk_tier = "elevated"
        elif degraded_upstream_count > 0 or active_alert is not None or active_incident is not None:
            risk_tier = "watch"
        else:
            risk_tier = "healthy"
            if not drivers and not is_stale:
                drivers.append("SLI is meeting target with sustainable error budget burn.")

    # Stale evaluation posture guarantee: an active stale SLO can never silently appear healthy.
    if is_stale and slo.status == ServiceLevelObjective.Status.ACTIVE:
        stale_points = 15
        risk_score = int(min(100, max(0, risk_score + stale_points)))
        if risk_tier == "healthy":
            risk_tier = "watch"
        age_text = (
            f"{eval_age_minutes:.0f}m old (threshold {stale_after_minutes}m)"
            if eval_age_minutes is not None
            else "never evaluated"
        )
        score_breakdown.append(
            {
                "factor": "staleness",
                "label": "Stale Evaluation Snapshot",
                "points": stale_points,
                "evidence": age_text,
                "kind": "freshness",
            }
        )
        observed_facts.append(
            {
                "key": "snapshot_staleness",
                "label": "Snapshot Freshness",
                "value": f"stale ({age_text})",
                "is_projection": False,
            }
        )
        if eval_age_minutes is not None:
            drivers.append(
                f"Evaluation snapshot is stale ({eval_age_minutes:.0f}m old; threshold {stale_after_minutes}m)."
            )
        _add_action(
            action_id="refresh_stale_evaluation",
            priority="P2",
            rule_code="SLO_ACT_STALE_SNAPSHOT_P2",
            title="Re-evaluate stale SLO",
            detail="Evaluation snapshot is stale; re-evaluate SLO to reflect latest telemetry.",
            evidence=age_text,
        )

    if downstream_impacted_count > 0:
        projected_estimates.append(
            {
                "key": "downstream_reachability",
                "label": "Potential Downstream Blast Radius",
                "value": f"{downstream_impacted_count} structurally dependent service(s)",
                "is_projection": True,
            }
        )
        if risk_tier in {"critical", "high", "elevated"}:
            drivers.append(
                f"{downstream_impacted_count} downstream dependent service(s) may be affected."
            )

    prioritized_actions.sort(
        key=lambda a: (PRIORITY_RANK.get(a["priority"], 9), a["rule_code"])
    )
    recommended_actions = [a["detail"] for a in prioritized_actions[:4]]

    if slo.status == ServiceLevelObjective.Status.ARCHIVED:
        risk_summary = "Objective is archived; historical snapshots remain preserved read-only."
    elif not is_verified:
        risk_summary = (
            f"Classified as unverified (score {risk_score}/100) because observed telemetry is "
            "absent, insufficient, or incompatible."
        )
    elif risk_tier == "healthy":
        risk_summary = (
            f"Objective is healthy (score {risk_score}/100) with sustainable error budget burn."
        )
    else:
        risk_summary = (
            f"Risk tier '{risk_tier}' (score {risk_score}/100) driven by "
            f"{drivers[0] if drivers else snap.status_reason}"
        )

    upstream_svc_label = ", ".join(upstream_names[:4])
    if degraded_upstream_count > 0:
        upstream_explanation = (
            f"{degraded_upstream_count} visible upstream dependency service(s) show active "
            f"degradation/warning ({upstream_svc_label}), which may cascade into this SLO."
        )
    else:
        upstream_explanation = "No visible upstream dependencies currently report degraded or warning health."

    if downstream_impacted_count > 0:
        down_names = ", ".join(
            str(d.get("service_name", "")) for d in downstream_details[:4] if d.get("service_name")
        )
        down_list_note = f" ({down_names})" if down_names else ""
        if risk_tier in {"critical", "high", "elevated", "watch"}:
            downstream_explanation = (
                f"{downstream_impacted_count} visible downstream dependent service(s){down_list_note} "
                "depend on this service in the topology and face potential blast-radius risk."
            )
        else:
            downstream_explanation = (
                f"{downstream_impacted_count} visible downstream service(s){down_list_note} "
                "depend on this service; no current SLO breach threatens downstream consumers."
            )
    else:
        downstream_explanation = "No visible downstream services depend on this service in the active graph."

    blast_radius_level = (
        "none"
        if downstream_impacted_count == 0
        else ("high" if downstream_impacted_count >= 3 else "moderate")
    )

    return {
        "risk_tier": risk_tier,
        "risk_score": risk_score,
        "burn_velocity": burn_velocity,
        "is_stale": is_stale,
        "evaluation_age_minutes": eval_age_minutes,
        "forecast": forecast,
        "trend": trend,
        "degraded_upstream_count": degraded_upstream_count,
        "degraded_upstream_services": upstream_names[:5],
        "downstream_impacted_count": downstream_impacted_count,
        "drivers": drivers[:5],
        "recommended_actions": recommended_actions,
        "prioritized_actions": prioritized_actions[:6],
        "risk_explanation": {
            "risk_tier": risk_tier,
            "risk_score": risk_score,
            "is_verified_telemetry": is_verified,
            "summary": risk_summary,
            "score_breakdown": score_breakdown,
            "observed_facts": observed_facts,
            "projected_estimates": projected_estimates,
        },
        "dependency_impact": {
            "degraded_upstream_count": degraded_upstream_count,
            "degraded_upstream_services": upstream_details[:5],
            "downstream_impacted_count": downstream_impacted_count,
            "downstream_impacted_services": downstream_details[:6],
            "blast_radius_level": blast_radius_level,
            "upstream_impact_explanation": upstream_explanation,
            "downstream_blast_explanation": downstream_explanation,
        },
        "reliability_history": reliability_history,
    }


def _collect_dependency_signals_for_slos(
    *,
    organization: Organization,
    actor: Any,
    slos: list[ServiceLevelObjective],
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> tuple[
    dict[uuid.UUID, list[str]],
    dict[uuid.UUID, list[dict[str, Any]]],
    dict[uuid.UUID, int],
    dict[uuid.UUID, list[dict[str, Any]]],
    dict[uuid.UUID, str],
    dict[uuid.UUID, int],
]:
    """Compute RBAC-filtered upstream degradation, downstream blast counts/details, and active incident counts."""
    if not slos:
        return {}, {}, {}, {}, {}, {}

    slo_service_ids = {slo.service_id for slo in slos}
    visible_services = []
    for svc in Service.objects.filter(organization=organization).order_by("name"):
        if svc.id in slo_service_ids or any(
            has_permission(
                actor,
                perm,
                organization,
                resource=svc,
                resource_access_policy=resource_access_policy,
            )
            for perm in ("slo.view", "service.view", "dependency.view", "dependency.analyze")
        ):
            visible_services.append(svc)

    visible_ids = {svc.id for svc in visible_services}
    svc_by_id = {svc.id: svc for svc in visible_services}
    health_map = compute_services_health_map(
        organization=organization,
        services=visible_services,
        actor=actor,
        resource_access_policy=resource_access_policy,
    )
    health_status_by_svc = {
        sid: health_map[sid].health_status for sid in visible_ids if sid in health_map
    }

    upstream_map: dict[uuid.UUID, set[uuid.UUID]] = defaultdict(set)
    downstream_map: dict[uuid.UUID, set[uuid.UUID]] = defaultdict(set)
    if visible_ids:
        for src_id, tgt_id in ServiceDependency.objects.filter(
            source_service__organization=organization,
            target_service__organization=organization,
            status=ServiceDependency.Status.ACTIVE,
            source_service_id__in=visible_ids,
            target_service_id__in=visible_ids,
        ).values_list("source_service_id", "target_service_id"):
            upstream_map[src_id].add(tgt_id)
            downstream_map[tgt_id].add(src_id)

    degraded_upstream_by_svc: dict[uuid.UUID, list[str]] = {}
    degraded_upstream_details_by_svc: dict[uuid.UUID, list[dict[str, Any]]] = {}
    downstream_count_by_svc: dict[uuid.UUID, int] = {}
    downstream_services_by_svc: dict[uuid.UUID, list[dict[str, Any]]] = {}

    for sid in visible_ids:
        bad_upstreams: list[str] = []
        bad_upstream_details: list[dict[str, Any]] = []
        for up_id in sorted(
            upstream_map.get(sid, set()),
            key=lambda uid: svc_by_id[uid].name if uid in svc_by_id else "",
        ):
            up_summary = health_map.get(up_id)
            up_health = up_summary.health_status if up_summary else "unknown"
            if up_health in {"degraded", "warning"} and up_id in svc_by_id:
                up_svc = svc_by_id[up_id]
                bad_upstreams.append(up_svc.name)
                bad_upstream_details.append(
                    {
                        "service_id": str(up_svc.id),
                        "service_name": up_svc.name,
                        "service_slug": up_svc.slug,
                        "health_status": up_health,
                        "reasons": list(up_summary.health_reasons[:3]) if up_summary else [],
                    }
                )
        degraded_upstream_by_svc[sid] = bad_upstreams
        degraded_upstream_details_by_svc[sid] = bad_upstream_details

        # BFS transitive downstream reachability within permitted services
        visited_hop: dict[uuid.UUID, int] = {}
        bfs_queue: deque[tuple[uuid.UUID, int]] = deque(
            (child_id, 1) for child_id in downstream_map.get(sid, set())
        )
        while bfs_queue:
            cur, hop = bfs_queue.popleft()
            if cur == sid or cur in visited_hop:
                continue
            visited_hop[cur] = hop
            for nxt in downstream_map.get(cur, set()):
                if nxt != sid and nxt not in visited_hop:
                    bfs_queue.append((nxt, hop + 1))

        downstream_count_by_svc[sid] = len(visited_hop)
        down_details: list[dict[str, Any]] = []
        for did, hop in sorted(
            visited_hop.items(),
            key=lambda item: (item[1], svc_by_id[item[0]].name if item[0] in svc_by_id else ""),
        ):
            d_svc = svc_by_id.get(did)
            if d_svc is None:
                continue
            down_details.append(
                {
                    "service_id": str(d_svc.id),
                    "service_name": d_svc.name,
                    "service_slug": d_svc.slug,
                    "health_status": health_status_by_svc.get(did, "unknown"),
                    "hop_distance": hop,
                }
            )
        downstream_services_by_svc[sid] = down_details

    # RBAC-filtered active incidents per permitted service
    inc_svc_ids: set[uuid.UUID] = set()
    inc_env_ids: set[uuid.UUID] = set()
    for svc in visible_services:
        if has_permission(
            actor,
            "incident.view",
            organization,
            resource=svc,
            resource_access_policy=resource_access_policy,
        ):
            inc_svc_ids.add(svc.id)
    for env in Environment.objects.select_related("service").filter(service_id__in=visible_ids):
        parent_svc = svc_by_id.get(env.service_id)
        if parent_svc is not None and has_permission(
            actor,
            "incident.view",
            organization,
            resource=parent_svc,
            environment=env,
            resource_access_policy=resource_access_policy,
        ):
            inc_env_ids.add(env.id)

    active_incidents_by_svc: dict[uuid.UUID, int] = defaultdict(int)
    if inc_svc_ids or inc_env_ids:
        scope_q = Q()
        if inc_svc_ids:
            scope_q |= Q(environment_id__isnull=True, service_id__in=inc_svc_ids)
        if inc_env_ids:
            scope_q |= Q(environment_id__in=inc_env_ids)
        for inc_svc_id in (
            Incident.objects.filter(
                organization=organization,
                status__in=Incident.ACTIVE_STATUSES,
            )
            .filter(scope_q)
            .values_list("service_id", flat=True)
        ):
            active_incidents_by_svc[inc_svc_id] += 1

    return (
        degraded_upstream_by_svc,
        degraded_upstream_details_by_svc,
        downstream_count_by_svc,
        downstream_services_by_svc,
        health_status_by_svc,
        dict(active_incidents_by_svc),
    )


def enrich_bundles_with_intelligence(
    *,
    organization: Organization,
    actor: Any,
    bundles: list[dict[str, Any]],
    resource_access_policy: ResourceAccessPolicy | None = None,
    stale_after_minutes: int = 60,
    now: datetime | None = None,
) -> tuple[
    list[dict[str, Any]],
    dict[uuid.UUID, str],
    dict[uuid.UUID, int],
]:
    """Attach deterministic 'intelligence' metadata onto SLO bundles without N+1 queries."""
    if not bundles:
        return bundles, {}, {}

    ref_now = ensure_utc_aware(now or timezone.now())
    slos = [b["slo"] for b in bundles]
    (
        degraded_upstream_by_svc,
        degraded_upstream_details_by_svc,
        downstream_count_by_svc,
        downstream_services_by_svc,
        health_status_by_svc,
        active_incidents_by_svc,
    ) = _collect_dependency_signals_for_slos(
        organization=organization,
        actor=actor,
        slos=slos,
        resource_access_policy=resource_access_policy,
    )

    alert_perm_cache: dict[tuple[uuid.UUID | None, uuid.UUID | None], bool] = {}
    incident_perm_cache: dict[tuple[uuid.UUID | None, uuid.UUID | None], bool] = {}

    for bundle in bundles:
        slo = bundle["slo"]
        raw_alert = bundle.get("active_alert")
        if raw_alert is not None:
            alt_key = (raw_alert.service_id, raw_alert.environment_id)
            can_alert = alert_perm_cache.get(alt_key)
            if can_alert is None:
                can_alert = has_permission(
                    actor,
                    "alerts.view",
                    organization,
                    resource=raw_alert.service,
                    environment=raw_alert.environment,
                    resource_access_policy=resource_access_policy,
                )
                alert_perm_cache[alt_key] = can_alert
            if not can_alert:
                bundle["active_alert"] = None

        raw_incident = bundle.get("active_incident")
        if raw_incident is not None:
            inc_key = (raw_incident.service_id, raw_incident.environment_id)
            can_incident = incident_perm_cache.get(inc_key)
            if can_incident is None:
                can_incident = has_permission(
                    actor,
                    "incident.view",
                    organization,
                    resource=raw_incident.service,
                    environment=raw_incident.environment,
                    resource_access_policy=resource_access_policy,
                )
                incident_perm_cache[inc_key] = can_incident
            if not can_incident:
                bundle["active_incident"] = None

        bundle["intelligence"] = compute_slo_intelligence(
            slo=slo,
            latest_evaluation=bundle.get("latest_evaluation"),
            active_alert=bundle.get("active_alert"),
            active_incident=bundle.get("active_incident"),
            degraded_upstream_services=degraded_upstream_by_svc.get(slo.service_id, []),
            degraded_upstream_details=degraded_upstream_details_by_svc.get(slo.service_id, []),
            downstream_impacted_count=downstream_count_by_svc.get(slo.service_id, 0),
            downstream_impacted_services=downstream_services_by_svc.get(slo.service_id, []),
            previous_evaluation=bundle.get("previous_evaluation"),
            recent_evaluations=bundle.get("recent_evaluations"),
            now=ref_now,
            stale_after_minutes=stale_after_minutes,
        )

    return bundles, health_status_by_svc, active_incidents_by_svc


def build_slo_intelligence_report(
    *,
    bundles: list[dict[str, Any]],
    health_status_by_svc: dict[uuid.UUID, str],
    active_incidents_by_svc: dict[uuid.UUID, int],
    stale_after_minutes: int = 60,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Build organization-wide SLO & Reliability Intelligence report from visible bundles."""
    ref_now = ensure_utc_aware(now or timezone.now())

    status_counts = {
        "healthy": 0,
        "warning": 0,
        "breaching": 0,
        "exhausted": 0,
        "no_data": 0,
        "insufficient_telemetry": 0,
        "unsupported_telemetry": 0,
        "unevaluated": 0,
    }
    sli_type_breakdown: dict[str, dict[str, int]] = {
        sli_type: {"total": 0, "meeting_objective": 0, "at_risk": 0, "unverified": 0}
        for sli_type in ServiceLevelObjective.SLIType.values
    }

    active_count = 0
    archived_count = 0
    stale_count = 0
    critical_risk_count = 0
    high_risk_count = 0
    status_transitions_detected = 0
    degraded_upstream_impacted_slos = 0
    availability_values: list[float] = []
    consumed_budget_values: list[float] = []
    burn_rates: list[float] = []
    open_alert_ids: set[uuid.UUID] = set()
    open_incident_ids: set[uuid.UUID] = set()

    # Rollup per service (only active SLOs unless only archived exist)
    svc_rollup: dict[uuid.UUID, dict[str, Any]] = {}
    daily_agg: dict[str, dict[str, Any]] = defaultdict(
        lambda: {"consumed_sum": 0.0, "reporting": 0, "breaching_count": 0}
    )

    risk_queue: list[dict[str, Any]] = []

    for bundle in bundles:
        slo: ServiceLevelObjective = bundle["slo"]
        snap: SLOEvaluationSnapshot | None = bundle.get("latest_evaluation")
        intel: dict[str, Any] = bundle.get("intelligence") or {}
        active_alert = bundle.get("active_alert")
        active_incident = bundle.get("active_incident")

        if slo.status == ServiceLevelObjective.Status.ARCHIVED:
            archived_count += 1
            continue

        active_count += 1
        if intel.get("is_stale"):
            stale_count += 1
        if intel.get("risk_tier") == "critical":
            critical_risk_count += 1
        elif intel.get("risk_tier") == "high":
            high_risk_count += 1
        if (intel.get("reliability_history") or {}).get("status_changed"):
            status_transitions_detected += 1
        if (intel.get("degraded_upstream_count") or 0) > 0:
            degraded_upstream_impacted_slos += 1
        if active_alert is not None:
            open_alert_ids.add(active_alert.id)
        if active_incident is not None:
            open_incident_ids.add(active_incident.id)

        ds = snap.data_status if snap is not None else "unevaluated"
        if ds in status_counts:
            status_counts[ds] += 1

        type_bucket = sli_type_breakdown[slo.sli_type]
        type_bucket["total"] += 1
        if ds in {"healthy", "warning"}:
            type_bucket["meeting_objective"] += 1
        elif ds in {"breaching", "exhausted"}:
            type_bucket["at_risk"] += 1
        else:
            type_bucket["unverified"] += 1

        if ds in {"healthy", "warning", "breaching", "exhausted"} and snap is not None:
            if (
                slo.sli_type == ServiceLevelObjective.SLIType.AVAILABILITY
                and snap.sli_value is not None
                and math.isfinite(float(snap.sli_value))
            ):
                availability_values.append(float(snap.sli_value))
            if snap.consumed_error_budget_pct is not None and math.isfinite(
                float(snap.consumed_error_budget_pct)
            ):
                consumed_budget_values.append(float(snap.consumed_error_budget_pct))
            for b_val in (snap.burn_rate, snap.short_window_burn_rate):
                if b_val is not None and math.isfinite(float(b_val)):
                    burn_rates.append(float(b_val))

            for pt in (snap.daily_series or [])[-14:]:
                if isinstance(pt, dict) and pt.get("date") and pt.get("consumed_error_budget_pct") is not None:
                    d_key = str(pt["date"])
                    c_val = float(pt["consumed_error_budget_pct"])
                    if math.isfinite(c_val):
                        daily_agg[d_key]["consumed_sum"] += c_val
                        daily_agg[d_key]["reporting"] += 1
                        if c_val >= 100.0:
                            daily_agg[d_key]["breaching_count"] += 1

        svc_entry = svc_rollup.get(slo.service_id)
        if svc_entry is None:
            svc_entry = {
                "service_id": str(slo.service_id),
                "service_name": slo.service.name,
                "service_slug": slo.service.slug,
                "health_status": health_status_by_svc.get(slo.service_id, "unknown"),
                "total_slos": 0,
                "healthy": 0,
                "warning": 0,
                "breaching": 0,
                "exhausted": 0,
                "unverified": 0,
                "worst_burn_rate": None,
                "min_remaining_budget_share_pct": None,
                "active_incidents_count": active_incidents_by_svc.get(slo.service_id, 0),
                "degraded_upstream_count": int(intel.get("degraded_upstream_count") or 0),
            }
            svc_rollup[slo.service_id] = svc_entry

        svc_entry["total_slos"] += 1
        if ds == "healthy":
            svc_entry["healthy"] += 1
        elif ds == "warning":
            svc_entry["warning"] += 1
        elif ds == "breaching":
            svc_entry["breaching"] += 1
        elif ds == "exhausted":
            svc_entry["exhausted"] += 1
        else:
            svc_entry["unverified"] += 1

        if snap is not None and ds not in UNVERIFIED_DATA_STATUSES:
            for b_val in (snap.burn_rate, snap.short_window_burn_rate):
                if b_val is not None:
                    fb = round(float(b_val), 4)
                    if svc_entry["worst_burn_rate"] is None or fb > svc_entry["worst_burn_rate"]:
                        svc_entry["worst_burn_rate"] = fb
            if snap.remaining_budget_share_pct is not None:
                rem = round(float(snap.remaining_budget_share_pct), 2)
                if (
                    svc_entry["min_remaining_budget_share_pct"] is None
                    or rem < svc_entry["min_remaining_budget_share_pct"]
                ):
                    svc_entry["min_remaining_budget_share_pct"] = rem

        risk_queue.append(
            {
                "slo_id": str(slo.id),
                "slo_name": slo.name,
                "service_id": str(slo.service_id),
                "service_name": slo.service.name,
                "service_slug": slo.service.slug,
                "environment_id": str(slo.environment_id) if slo.environment_id else None,
                "environment_slug": slo.environment.slug if slo.environment_id else None,
                "sli_type": slo.sli_type,
                "target_pct": float(slo.target_pct),
                "window_days": slo.window_days,
                "data_status": ds,
                "sli_value": snap.sli_value if snap else None,
                "consumed_error_budget_pct": snap.consumed_error_budget_pct if snap else None,
                "remaining_budget_share_pct": snap.remaining_budget_share_pct if snap else None,
                "burn_rate": snap.burn_rate if snap else None,
                "short_window_burn_rate": snap.short_window_burn_rate if snap else None,
                "active_alert_id": str(active_alert.id) if active_alert else None,
                "active_alert_title": active_alert.title if active_alert else None,
                "active_incident_id": str(active_incident.id) if active_incident else None,
                "active_incident_title": active_incident.title if active_incident else None,
                "active_incident_status": active_incident.status if active_incident else None,
                "intelligence": intel,
            }
        )

    risk_queue.sort(
        key=lambda item: (
            RISK_TIER_RANK.get(item["intelligence"].get("risk_tier", "unverified"), 9),
            -(item["intelligence"].get("risk_score") or 0),
            item["intelligence"].get("forecast", {}).get("estimated_hours_to_exhaustion")
            if item["intelligence"].get("forecast", {}).get("estimated_hours_to_exhaustion")
            is not None
            else 1e9,
            item["slo_name"],
        )
    )

    service_reliability_rollup = sorted(
        svc_rollup.values(),
        key=lambda row: (
            -(row["exhausted"] * 10 + row["breaching"] * 5 + row["warning"] * 2),
            -(row["worst_burn_rate"] or 0.0),
            row["service_name"],
        ),
    )

    trend_series = [
        {
            "date": d_key,
            "slos_reporting": vals["reporting"],
            "avg_consumed_error_budget_pct": (
                round(vals["consumed_sum"] / vals["reporting"], 2)
                if vals["reporting"] > 0
                else None
            ),
            "breaching_count": vals["breaching_count"],
        }
        for d_key, vals in sorted(daily_agg.items())[-14:]
    ]

    evaluated_qualified = (
        status_counts["healthy"]
        + status_counts["warning"]
        + status_counts["breaching"]
        + status_counts["exhausted"]
    )
    unverified_count = (
        status_counts["no_data"]
        + status_counts["insufficient_telemetry"]
        + status_counts["unsupported_telemetry"]
        + status_counts["unevaluated"]
    )
    meeting_objective = status_counts["healthy"] + status_counts["warning"]
    at_risk_count = (
        status_counts["warning"] + status_counts["breaching"] + status_counts["exhausted"]
    )

    reliability_attainment_pct = (
        round((meeting_objective / evaluated_qualified) * 100.0, 2)
        if evaluated_qualified > 0
        else None
    )

    return {
        "generated_at": ref_now.isoformat(),
        "stale_after_minutes": stale_after_minutes,
        "summary": {
            "total_slos": active_count + archived_count,
            "active_slos": active_count,
            "archived_slos": archived_count,
            "evaluated_qualified_count": evaluated_qualified,
            "unverified_count": unverified_count,
            "meeting_objective_count": meeting_objective,
            "at_risk_count": at_risk_count,
            "reliability_attainment_pct": reliability_attainment_pct,
            "average_availability_sli_pct": (
                round(sum(availability_values) / len(availability_values), 3)
                if availability_values
                else None
            ),
            "average_consumed_budget_pct": (
                round(sum(consumed_budget_values) / len(consumed_budget_values), 2)
                if consumed_budget_values
                else None
            ),
            "highest_burn_rate": round(max(burn_rates), 4) if burn_rates else None,
            "stale_evaluations_count": stale_count,
            "linked_open_alerts_count": len(open_alert_ids),
            "linked_open_incidents_count": len(open_incident_ids),
            "critical_risk_count": critical_risk_count,
            "high_risk_count": high_risk_count,
            "status_transitions_detected": status_transitions_detected,
            "degraded_upstream_impacted_slos": degraded_upstream_impacted_slos,
            "status_counts": status_counts,
        },
        "sli_type_breakdown": sli_type_breakdown,
        "risk_queue": risk_queue,
        "service_reliability_rollup": service_reliability_rollup,
        "trend_series": trend_series,
    }
